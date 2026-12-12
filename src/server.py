"""
SAP ADT-over-RFC MCP server.

Calls the ABAP Development Tools (ADT) REST API over RFC through the function
module SADT_REST_RFC_ENDPOINT (the same mechanism Eclipse ADT uses). Because the
transport is RFC, the connection can go through a SAProuter - no HTTP URL needed.

Configuration via environment variables / an env file (see .env.example).
"""

from __future__ import annotations

import base64
import html
import os
import re
import sys
import threading
from urllib.parse import quote, urlencode
from xml.sax.saxutils import escape

try:  # mcp >= 2.0
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server


_HERE = os.path.dirname(os.path.abspath(__file__))


def _env_file_path() -> str:
    """Config file: --env <file> argument, then SAP_ENV_FILE, then .env next to server.py."""
    argv = sys.argv[1:]
    for i, arg in enumerate(argv):
        if arg == "--env" and i + 1 < len(argv):
            return os.path.abspath(argv[i + 1])
        if arg.startswith("--env="):
            return os.path.abspath(arg.split("=", 1)[1])
    return os.getenv("SAP_ENV_FILE") or os.path.join(_HERE, ".env")


def _dpapi_decrypt(hex_blob: str) -> str:
    """Decrypt the output of PowerShell ConvertFrom-SecureString (Windows DPAPI, per user)."""
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    data = bytes.fromhex(hex_blob.strip())
    buf = ctypes.create_string_buffer(data, len(data))
    inp = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)
    ):
        raise OSError(
            "Cannot decrypt SAP_PASSWD_DPAPI. The password can only be decrypted by the Windows "
            "user who ran the installer; run install.cmd again to re-enter it."
        )
    try:
        return ctypes.string_at(out.pbData, out.cbData).decode("utf-16-le")
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def _load_env_file() -> None:
    """Load the config file (does not override variables that are already set)."""
    path = _env_file_path()
    os.environ.setdefault("SAP_ENV_FILE", path)
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))
    if not os.getenv("SAP_PASSWD") and os.getenv("SAP_PASSWD_DPAPI"):
        os.environ["SAP_PASSWD"] = _dpapi_decrypt(os.environ["SAP_PASSWD_DPAPI"])
    # dev_rfc.log (RFC SDK trace) is written to the working directory; send it to logs/.
    logs = os.path.join(_HERE, "logs")
    os.makedirs(logs, exist_ok=True)
    os.chdir(logs)


_load_env_file()

if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

try:
    from nwrfc import Connection, sdk_version
except OSError as exc:  # pragma: no cover
    raise SystemExit(
        "sapnwrfc.dll (SAP NW RFC SDK) not found. Set SAPNWRFC_HOME "
        "or put the DLL on PATH. See README.md.\n" + str(exc)
    )

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

READ_ONLY = os.getenv("SAP_READ_ONLY", "false").strip().lower() in ("1", "true", "yes")
ENDPOINT_FM = os.getenv("SAP_ADT_FM", "SADT_REST_RFC_ENDPOINT")

_CONN_KEYS = {
    "SAP_ASHOST": "ashost",
    "SAP_SYSNR": "sysnr",
    "SAP_CLIENT": "client",
    "SAP_USER": "user",
    "SAP_PASSWD": "passwd",
    "SAP_LANG": "lang",
    "SAP_SAPROUTER": "saprouter",
    # Load balancing (optional, instead of ASHOST/SYSNR)
    "SAP_MSHOST": "mshost",
    "SAP_MSSERV": "msserv",
    "SAP_SYSID": "sysid",
    "SAP_GROUP": "group",
    # Or use an entry in sapnwrfc.ini
    "SAP_DEST": "dest",
}

OBJECT_PATHS = {
    "PROG": "/sap/bc/adt/programs/programs/{}",
    "INCL": "/sap/bc/adt/programs/includes/{}",
    "CLAS": "/sap/bc/adt/oo/classes/{}",
    "INTF": "/sap/bc/adt/oo/interfaces/{}",
}

_NAME_RE = re.compile(r"^[A-Z0-9_/]{1,40}$")


class AdtError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# RFC session + ADT caller
# ---------------------------------------------------------------------------


class SapSession:
    """One stateful RFC connection. ADT locks belong to this session, so all
    calls are serialized with an RLock."""

    def __init__(self) -> None:
        self._conn: Connection | None = None
        self._csrf: str | None = None
        self.lock = threading.RLock()

    @staticmethod
    def params() -> dict:
        p = {v: os.environ[k] for k, v in _CONN_KEYS.items() if os.getenv(k)}
        if "dest" not in p and not ("ashost" in p or "mshost" in p):
            raise AdtError("Set SAP_ASHOST/SAP_SYSNR (or SAP_MSHOST, or SAP_DEST).")
        return p

    @property
    def user(self) -> str:
        return os.getenv("SAP_USER", "").upper()

    @property
    def lang(self) -> str:
        return os.getenv("SAP_LANG", "EN").upper()

    def conn(self) -> Connection:
        if self._conn is None or not getattr(self._conn, "alive", True):
            self._conn = Connection(**self.params())
            self._csrf = None
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None

    def _raw(self, method: str, uri: str, body: bytes, headers: dict) -> tuple[int, dict, str]:
        req = {
            "REQUEST_LINE": {"METHOD": method, "URI": uri, "VERSION": "HTTP/1.1"},
            "HEADER_FIELDS": [{"NAME": k, "VALUE": v} for k, v in headers.items()],
            "MESSAGE_BODY": body,
        }
        with self.conn().call(ENDPOINT_FM, {"REQUEST": req}) as f:
            res = f.structure("RESPONSE")
            status = int(f.string("STATUS_CODE", f.structure("STATUS_LINE", res)).strip() or 0)
            hdrs = {
                f.string("NAME", row).lower(): f.string("VALUE", row)
                for row in f.rows("HEADER_FIELDS", res)
            }
            raw = f.xstring("MESSAGE_BODY", res)
        return status, hdrs, raw.decode("utf-8", errors="replace")

    def adt(
        self,
        method: str,
        uri: str,
        body: bytes | str = b"",
        headers: dict | None = None,
        params: dict | None = None,
        ok: tuple = (200, 201, 202, 204),
    ) -> tuple[int, dict, str]:
        if params:
            uri += ("&" if "?" in uri else "?") + urlencode(params)
        if isinstance(body, str):
            body = body.encode("utf-8")
        hdrs = {"User-Agent": "sap-rfc-mcp", "X-sap-adt-sessiontype": "stateful"}
        hdrs.update(headers or {})
        with self.lock:
            if method != "GET" and self._csrf:
                hdrs["x-csrf-token"] = self._csrf
            status, rh, text = self._raw(method, uri, body, hdrs)
            # RFC normally needs no CSRF token, but handle it if the system asks for one.
            if status == 403 and rh.get("x-csrf-token", "").lower() == "required":
                _, dh, _ = self._raw("GET", "/sap/bc/adt/discovery", b"", {"x-csrf-token": "fetch"})
                self._csrf = dh.get("x-csrf-token")
                hdrs["x-csrf-token"] = self._csrf or ""
                status, rh, text = self._raw(method, uri, body, hdrs)
        if ok and status not in ok:
            raise AdtError(f"ADT {method} {uri} -> HTTP {status}: {_adt_error_text(text)}")
        return status, rh, text


S = SapSession()
mcp = _Server("sap-rfc-adt")


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _adt_error_text(xml: str) -> str:
    for tag in ("localizedMessage", "message", "txt"):
        m = re.search(rf"<(?:\w+:)?{tag}\b[^>]*>(.*?)</(?:\w+:)?{tag}>", xml, re.S)
        if m and m.group(1).strip():
            return html.unescape(m.group(1).strip())
    return xml[:500]


def _tag(xml: str, tag: str) -> str:
    m = re.search(rf"<{tag}>(.*?)</{tag}>", xml, re.S)
    return html.unescape(m.group(1)) if m else ""


def _attrs(fragment: str) -> dict:
    return {k: html.unescape(v) for _, k, v in re.findall(r'(\w+:)?(\w+)="([^"]*)"', fragment)}


def _xattr(value: str) -> str:
    return escape(value, {'"': "&quot;"})


def _name(name: str) -> str:
    n = name.strip().upper()
    if not _NAME_RE.match(n):
        raise AdtError(f"Invalid object name: {name!r}")
    return n


def _obj_uri(name: str, object_type: str) -> str:
    t = object_type.strip().upper()
    if t not in OBJECT_PATHS:
        raise AdtError(f"object_type must be one of {sorted(OBJECT_PATHS)}")
    return OBJECT_PATHS[t].format(quote(_name(name).lower(), safe=""))


def _require_write() -> None:
    if READ_ONLY:
        raise AdtError("Server runs with SAP_READ_ONLY=true; write operations are blocked.")


def _lock(objuri: str) -> tuple[str, str]:
    _, _, body = S.adt(
        "POST",
        objuri,
        params={"_action": "LOCK", "accessMode": "MODIFY"},
        headers={"Accept": "application/*,application/vnd.sap.as+xml;charset=UTF-8;dataname=com.sap.adt.lock.result"},
    )
    handle = _tag(body, "LOCK_HANDLE")
    if not handle:
        raise AdtError("Lock failed: no LOCK_HANDLE in response. " + body[:300])
    return handle, _tag(body, "CORRNR")


def _unlock(objuri: str, handle: str) -> None:
    S.adt("POST", objuri, params={"_action": "UNLOCK", "lockHandle": handle}, ok=())


def _activate(objuri: str, name: str) -> dict:
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<adtcore:objectReferences xmlns:adtcore="http://www.sap.com/adt/core">'
        f'<adtcore:objectReference adtcore:uri="{_xattr(objuri)}" adtcore:name="{_xattr(name)}"/>'
        "</adtcore:objectReferences>"
    )
    _, _, text = S.adt(
        "POST",
        "/sap/bc/adt/activation",
        body,
        headers={"Content-Type": "application/xml", "Accept": "application/xml"},
        params={"method": "activate", "preauditRequested": "true"},
    )
    messages = []
    for attrs, inner in re.findall(r"<msg\b([^>]*)>(.*?)</msg>", text, re.S):
        a = _attrs(attrs)
        txt = re.findall(r"<txt>(.*?)</txt>", inner, re.S)
        messages.append({"type": a.get("type", ""), "line": a.get("line", ""), "text": html.unescape(" ".join(txt))})
    failed = 'activationExecuted="false"' in text or any(m["type"] in ("E", "A") for m in messages)
    return {"activated": not failed, "messages": messages}


def _write_source(objuri: str, source: str, transport: str) -> dict:
    handle, corr = _lock(objuri)
    corrnr = transport.strip().upper() or corr
    try:
        params = {"lockHandle": handle}
        if corrnr:
            params["corrNr"] = corrnr
        S.adt(
            "PUT",
            objuri + "/source/main",
            source,
            headers={"Content-Type": "text/plain; charset=utf-8", "Accept": "text/plain"},
            params=params,
        )
    finally:
        _unlock(objuri, handle)
    return {"written": True, "transport": corrnr or "(none / $TMP)"}


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@mcp.tool()
def test_connection() -> dict:
    """Check the RFC connection (via SAProuter) and that SADT_REST_RFC_ENDPOINT is available."""
    with S.lock:
        conn = S.conn()
        with conn.call("RFC_SYSTEM_INFO") as f:
            si = f.structure("RFCSI_EXPORT")
            info = {k: f.string(k, si).strip() for k in ("RFCSYSID", "RFCHOST", "RFCSAPRL", "RFCDBSYS")}
        fm_ok = conn.function_exists(ENDPOINT_FM)
        adt_probe = None
        if fm_ok:
            try:
                status, _, _ = S.adt("GET", "/sap/bc/adt/discovery", headers={"Accept": "application/atomsvc+xml"}, ok=())
                adt_probe = f"HTTP {status}"
            except Exception as exc:  # noqa: BLE001
                adt_probe = f"failed: {exc}"
    return {
        "system_id": info["RFCSYSID"],
        "host": info["RFCHOST"],
        "release": info["RFCSAPRL"],
        "database": info["RFCDBSYS"],
        "rfc_sdk": sdk_version(),
        "adt_endpoint_fm": ENDPOINT_FM if fm_ok else f"{ENDPOINT_FM} NOT found",
        "adt_discovery": adt_probe,
        "read_only": READ_ONLY,
    }


@mcp.tool()
def search_objects(query: str, max_results: int = 50) -> list[dict]:
    """Search ABAP repository objects. Wildcard * supported, e.g. ZSD_*"""
    _, _, text = S.adt(
        "GET",
        "/sap/bc/adt/repository/informationsystem/search",
        params={"operation": "quickSearch", "query": query, "maxResults": str(max_results)},
        headers={"Accept": "application/xml"},
    )
    out = []
    for frag in re.findall(r"<(?:\w+:)?objectReference\b([^>]*?)/?>", text):
        a = _attrs(frag)
        out.append({k: a.get(k, "") for k in ("name", "type", "packageName", "description", "uri")})
    return out


@mcp.tool()
def read_source(name: str, object_type: str = "PROG") -> str:
    """Read source code. object_type: PROG, INCL, CLAS, INTF."""
    _, _, text = S.adt("GET", _obj_uri(name, object_type) + "/source/main", headers={"Accept": "text/plain"})
    return text


@mcp.tool()
def syntax_check(name: str, object_type: str = "PROG", source: str = "") -> list[dict]:
    """Syntax check. If `source` is given, that (unsaved) source is checked;
    otherwise the source stored in the system."""
    objuri = _obj_uri(name, object_type)
    if not source:
        source = read_source(name, object_type)
    content = base64.b64encode(source.encode("utf-8")).decode("ascii")
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<chkrun:checkObjectList xmlns:chkrun="http://www.sap.com/adt/checkrun" '
        'xmlns:adtcore="http://www.sap.com/adt/core">'
        f'<chkrun:checkObject adtcore:uri="{_xattr(objuri)}" chkrun:version="inactive">'
        "<chkrun:artifacts>"
        f'<chkrun:artifact chkrun:contentType="text/plain; charset=utf-8" chkrun:uri="{_xattr(objuri)}/source/main">'
        f"<chkrun:content>{content}</chkrun:content>"
        "</chkrun:artifact></chkrun:artifacts></chkrun:checkObject></chkrun:checkObjectList>"
    )
    _, _, text = S.adt(
        "POST",
        "/sap/bc/adt/checkruns",
        body,
        headers={"Content-Type": "application/*", "Accept": "application/vnd.sap.adt.checkmessages+xml"},
        params={"reporters": "abapCheckRun"},
    )
    msgs = []
    for frag in re.findall(r"<chkrun:checkMessage\b([^>]*?)/?>", text):
        a = _attrs(frag)
        m = re.search(r"#start=(\d+)", a.get("uri", ""))
        msgs.append({"type": a.get("type", ""), "line": m.group(1) if m else "", "text": a.get("shortText", "")})
    return msgs


@mcp.tool()
def update_source(
    name: str,
    source: str,
    object_type: str = "PROG",
    transport: str = "",
    activate: bool = True,
) -> dict:
    """Change the source of an existing object: lock -> write -> unlock -> (activate).
    `transport` is required for objects outside $TMP, unless the object is already
    locked in a transport request (then that request is used automatically)."""
    _require_write()
    objuri = _obj_uri(name, object_type)
    with S.lock:
        result = _write_source(objuri, source, transport)
        if activate:
            result["activation"] = _activate(objuri, _name(name))
    return result


@mcp.tool()
def create_program(
    name: str,
    description: str,
    package: str = "$TMP",
    transport: str = "",
    source: str = "",
    program_type: str = "executable",
    activate: bool = True,
) -> dict:
    """Create a new program. program_type: 'executable' (report) or 'include'.
    Packages other than $TMP need a `transport` (create one with create_transport)."""
    _require_write()
    n = _name(name)
    pkg = package.strip().upper()
    corr = transport.strip().upper()
    if pkg != "$TMP" and not corr:
        raise AdtError("Package is not $TMP: the transport parameter is required.")
    if program_type == "include":
        object_type, coll = "INCL", "/sap/bc/adt/programs/includes"
        root = ('<include:abapInclude xmlns:include="http://www.sap.com/adt/programs/includes" '
                'xmlns:adtcore="http://www.sap.com/adt/core"')
        close, adt_type = "</include:abapInclude>", "PROG/I"
    else:
        object_type, coll = "PROG", "/sap/bc/adt/programs/programs"
        root = ('<program:abapProgram xmlns:program="http://www.sap.com/adt/programs/programs" '
                'xmlns:adtcore="http://www.sap.com/adt/core"')
        close, adt_type = "</program:abapProgram>", "PROG/P"
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'{root} adtcore:description="{_xattr(description[:70])}" adtcore:name="{_xattr(n)}" '
        f'adtcore:type="{adt_type}" adtcore:masterLanguage="{S.lang}" adtcore:responsible="{_xattr(S.user)}">'
        f'<adtcore:packageRef adtcore:name="{_xattr(pkg)}"/>{close}'
    )
    objuri = _obj_uri(n, object_type)
    with S.lock:
        S.adt(
            "POST",
            coll,
            body,
            headers={"Content-Type": "application/*"},
            params={"corrNr": corr} if corr else None,
        )
        result: dict = {"created": True, "name": n, "package": pkg, "transport": corr or "(local)"}
        if source:
            result["source"] = _write_source(objuri, source, corr)
        if activate:
            result["activation"] = _activate(objuri, n)
    return result


@mcp.tool()
def activate(name: str, object_type: str = "PROG") -> dict:
    """Activate an object."""
    _require_write()
    with S.lock:
        return _activate(_obj_uri(name, object_type), _name(name))


@mcp.tool()
def create_transport(package: str, description: str, object_name: str, object_type: str = "PROG") -> str:
    """Create a new Workbench transport request for an object in a package.
    Returns the request number (e.g. DEVK900123)."""
    _require_write()
    body = (
        '<?xml version="1.0" encoding="ASCII"?>'
        '<asx:abap xmlns:asx="http://www.sap.com/abapxml" version="1.0"><asx:values><DATA>'
        f"<OPERATION>I</OPERATION><DEVCLASS>{escape(package.strip().upper())}</DEVCLASS>"
        f"<REQUEST_TEXT>{escape(description[:60])}</REQUEST_TEXT>"
        f"<REF>{escape(_obj_uri(object_name, object_type))}</REF>"
        "</DATA></asx:values></asx:abap>"
    )
    _, _, text = S.adt(
        "POST",
        "/sap/bc/adt/cts/transports",
        body,
        headers={
            "Content-Type": "application/vnd.sap.as+xml; charset=UTF-8; dataname=com.sap.adt.CreateCorrectionRequest",
            "Accept": "text/plain",
        },
    )
    return text.strip().rsplit("/", 1)[-1]


@mcp.tool()
def adt_request(method: str, uri: str, body: str = "", content_type: str = "", accept: str = "") -> dict:
    """Raw ADT request (for endpoints without a dedicated tool).
    Anything but GET is blocked when SAP_READ_ONLY=true."""
    method = method.strip().upper()
    if method != "GET":
        _require_write()
    if not uri.startswith("/sap/bc/adt/"):
        raise AdtError("uri must start with /sap/bc/adt/")
    headers = {}
    if content_type:
        headers["Content-Type"] = content_type
    if accept:
        headers["Accept"] = accept
    status, rh, text = S.adt(method, uri, body, headers=headers, ok=())
    return {"status": status, "headers": rh, "body": text[:200_000]}


if __name__ == "__main__":
    mcp.run()
