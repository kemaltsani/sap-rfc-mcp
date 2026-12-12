"""
Minimal ctypes binding for the SAP NW RFC SDK (sapnwrfc.dll / libsapnwrfc.so).

Replacement for pyrfc (which no longer ships wheels for current Python versions).
Only what the MCP server needs: open a connection, set parameters (string,
xstring, structure, table), invoke, read results.

SAP_UC is UTF-16 (2 bytes) on every platform, so encoding is done by hand
(not via wchar_t, which is 4 bytes on Linux).
"""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import POINTER, byref, c_int, c_uint, c_void_p

U16 = ctypes.c_uint16


class RFC_ERROR_INFO(ctypes.Structure):
    _fields_ = [
        ("code", c_int),
        ("group", c_int),
        ("key", U16 * 128),
        ("message", U16 * 512),
        ("abapMsgClass", U16 * 21),
        ("abapMsgType", U16 * 2),
        ("abapMsgNumber", U16 * 4),
        ("abapMsgV1", U16 * 51),
        ("abapMsgV2", U16 * 51),
        ("abapMsgV3", U16 * 51),
        ("abapMsgV4", U16 * 51),
    ]


class RFC_CONNECTION_PARAMETER(ctypes.Structure):
    _fields_ = [("name", c_void_p), ("value", c_void_p)]


RC_NAMES = {
    1: "COMMUNICATION_FAILURE", 2: "LOGON_FAILURE", 3: "ABAP_RUNTIME_FAILURE",
    4: "ABAP_MESSAGE", 5: "ABAP_EXCEPTION", 6: "CLOSED", 7: "CANCELED", 8: "TIMEOUT",
    9: "MEMORY_INSUFFICIENT", 13: "INVALID_HANDLE", 17: "NOT_FOUND",
    20: "INVALID_PARAMETER", 22: "CONVERSION_FAILURE", 23: "BUFFER_TOO_SMALL",
}


class RfcError(RuntimeError):
    def __init__(self, err: RFC_ERROR_INFO):
        self.code = err.code
        self.key = _dec(err.key)
        self.message = _dec(err.message)
        self.abap_msg = " ".join(
            x for x in (_dec(err.abapMsgClass), _dec(err.abapMsgType), _dec(err.abapMsgNumber)) if x
        )
        name = RC_NAMES.get(self.code, str(self.code))
        super().__init__(f"RFC {name} [{self.key}] {self.message}".strip())


def _enc(s: str) -> ctypes.Array:
    """str -> null-terminated UTF-16LE buffer (SAP_UC*)."""
    return ctypes.create_string_buffer(s.encode("utf-16-le") + b"\0\0")


def _ulen(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def _dec(arr) -> str:
    raw = bytes(arr)
    return raw.decode("utf-16-le", errors="replace").split("\0", 1)[0].strip()


def _load() -> ctypes.CDLL:
    home = os.getenv("SAPNWRFC_HOME")
    libname = "sapnwrfc.dll" if sys.platform == "win32" else "libsapnwrfc.so"
    if home:
        libdir = os.path.join(home, "lib")
        if sys.platform == "win32" and os.path.isdir(libdir):
            os.add_dll_directory(libdir)
        path = os.path.join(libdir, libname)
        if os.path.exists(path):
            return ctypes.CDLL(path)
    return ctypes.CDLL(libname)


_lib = _load()

_E = POINTER(RFC_ERROR_INFO)
_SIGS = {
    "RfcOpenConnection": (c_void_p, [POINTER(RFC_CONNECTION_PARAMETER), c_uint, _E]),
    "RfcCloseConnection": (c_int, [c_void_p, _E]),
    "RfcIsConnectionHandleValid": (c_int, [c_void_p, POINTER(c_int), _E]),
    "RfcGetFunctionDesc": (c_void_p, [c_void_p, c_void_p, _E]),
    "RfcCreateFunction": (c_void_p, [c_void_p, _E]),
    "RfcDestroyFunction": (c_int, [c_void_p, _E]),
    "RfcInvoke": (c_int, [c_void_p, c_void_p, _E]),
    "RfcGetStructure": (c_int, [c_void_p, c_void_p, POINTER(c_void_p), _E]),
    "RfcGetTable": (c_int, [c_void_p, c_void_p, POINTER(c_void_p), _E]),
    "RfcAppendNewRow": (c_void_p, [c_void_p, _E]),
    "RfcGetRowCount": (c_int, [c_void_p, POINTER(c_uint), _E]),
    "RfcMoveTo": (c_int, [c_void_p, c_uint, _E]),
    "RfcGetCurrentRow": (c_void_p, [c_void_p, _E]),
    "RfcSetString": (c_int, [c_void_p, c_void_p, c_void_p, c_uint, _E]),
    "RfcSetXString": (c_int, [c_void_p, c_void_p, c_void_p, c_uint, _E]),
    "RfcGetStringLength": (c_int, [c_void_p, c_void_p, POINTER(c_uint), _E]),
    "RfcGetString": (c_int, [c_void_p, c_void_p, c_void_p, c_uint, POINTER(c_uint), _E]),
    "RfcGetXString": (c_int, [c_void_p, c_void_p, c_void_p, c_uint, POINTER(c_uint), _E]),
    "RfcGetVersion": (c_void_p, [POINTER(c_uint), POINTER(c_uint), POINTER(c_uint)]),
}
for _n, (_res, _args) in _SIGS.items():
    _f = getattr(_lib, _n)
    _f.restype, _f.argtypes = _res, _args


def sdk_version() -> str:
    a, b, c = c_uint(), c_uint(), c_uint()
    _lib.RfcGetVersion(byref(a), byref(b), byref(c))
    return f"{a.value}.{b.value}.{c.value}"


def _check(rc: int, err: RFC_ERROR_INFO) -> None:
    if rc != 0:
        raise RfcError(err)


def _handle(h, err: RFC_ERROR_INFO) -> int:
    if not h:
        raise RfcError(err)
    return h


# ---------------------------------------------------------------------------
# Data container access (function / structure / table row)
# ---------------------------------------------------------------------------


def _set(container: int, name: str, value) -> None:
    err = RFC_ERROR_INFO()
    n = _enc(name)
    if isinstance(value, dict):
        h = c_void_p()
        _check(_lib.RfcGetStructure(container, n, byref(h), byref(err)), err)
        for k, v in value.items():
            _set(h.value, k, v)
    elif isinstance(value, list):
        t = c_void_p()
        _check(_lib.RfcGetTable(container, n, byref(t), byref(err)), err)
        for row in value:
            r = _handle(_lib.RfcAppendNewRow(t.value, byref(err)), err)
            for k, v in row.items():
                _set(r, k, v)
    elif isinstance(value, (bytes, bytearray)):
        buf = ctypes.create_string_buffer(bytes(value), len(value) or 1)
        _check(_lib.RfcSetXString(container, n, buf, len(value), byref(err)), err)
    else:
        s = str(value)
        _check(_lib.RfcSetString(container, n, _enc(s), _ulen(s), byref(err)), err)


def get_structure(container: int, name: str) -> int:
    err = RFC_ERROR_INFO()
    h = c_void_p()
    _check(_lib.RfcGetStructure(container, _enc(name), byref(h), byref(err)), err)
    return h.value


def get_table_rows(container: int, name: str) -> list[int]:
    """One handle per row. Row handles stay valid until the table changes; read them right away."""
    err = RFC_ERROR_INFO()
    t = c_void_p()
    _check(_lib.RfcGetTable(container, _enc(name), byref(t), byref(err)), err)
    count = c_uint()
    _check(_lib.RfcGetRowCount(t.value, byref(count), byref(err)), err)
    rows = []
    for i in range(count.value):
        _check(_lib.RfcMoveTo(t.value, i, byref(err)), err)
        rows.append(_handle(_lib.RfcGetCurrentRow(t.value, byref(err)), err))
    return rows


def get_string(container: int, name: str) -> str:
    """Read any field (CHAR, NUM, INT, STRING) as str."""
    err = RFC_ERROR_INFO()
    n = _enc(name)
    length = c_uint()
    # RfcGetStringLength only works for STRING/XSTRING; CHAR/NUM/INT fields start with a fixed buffer.
    if _lib.RfcGetStringLength(container, n, byref(length), byref(err)) == 0:
        size = length.value + 1
    else:
        size = 512
    for _ in range(3):
        buf = (U16 * size)()
        out = c_uint()
        rc = _lib.RfcGetString(container, n, buf, size, byref(out), byref(err))
        if rc == 23 and out.value + 1 > size:  # BUFFER_TOO_SMALL
            size = out.value + 1
            continue
        _check(rc, err)
        return bytes(buf)[: out.value * 2].decode("utf-16-le", errors="replace")
    raise RfcError(err)


def get_xstring(container: int, name: str) -> bytes:
    err = RFC_ERROR_INFO()
    n = _enc(name)
    length = c_uint()
    _check(_lib.RfcGetStringLength(container, n, byref(length), byref(err)), err)
    size = max(length.value, 1)
    for _ in range(2):
        buf = ctypes.create_string_buffer(size)
        out = c_uint()
        rc = _lib.RfcGetXString(container, n, buf, size, byref(out), byref(err))
        if rc == 23 and out.value > size:
            size = out.value
            continue
        _check(rc, err)
        return buf.raw[: out.value]
    raise RfcError(err)


# ---------------------------------------------------------------------------
# Connection + function call
# ---------------------------------------------------------------------------


class FunctionCall:
    """Result of an RFC call. Release with close() (or use `with`)."""

    def __init__(self, handle: int):
        self.handle = handle

    def structure(self, name: str, container: int | None = None) -> int:
        return get_structure(container or self.handle, name)

    def rows(self, name: str, container: int | None = None) -> list[int]:
        return get_table_rows(container or self.handle, name)

    def string(self, name: str, container: int | None = None) -> str:
        return get_string(container or self.handle, name)

    def xstring(self, name: str, container: int | None = None) -> bytes:
        return get_xstring(container or self.handle, name)

    def close(self) -> None:
        if self.handle:
            _lib.RfcDestroyFunction(self.handle, byref(RFC_ERROR_INFO()))
            self.handle = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class Connection:
    def __init__(self, **params: str):
        items = [(k, str(v)) for k, v in params.items() if v not in (None, "")]
        self._bufs = [(_enc(k), _enc(v)) for k, v in items]  # keep alive while opening
        arr = (RFC_CONNECTION_PARAMETER * len(items))()
        for i, (kb, vb) in enumerate(self._bufs):
            arr[i].name = ctypes.cast(kb, c_void_p)
            arr[i].value = ctypes.cast(vb, c_void_p)
        err = RFC_ERROR_INFO()
        self.handle = _handle(_lib.RfcOpenConnection(arr, len(items), byref(err)), err)
        self._descs: dict[str, int] = {}

    @property
    def alive(self) -> bool:
        if not self.handle:
            return False
        valid = c_int()
        _lib.RfcIsConnectionHandleValid(self.handle, byref(valid), byref(RFC_ERROR_INFO()))
        return bool(valid.value)

    def function_exists(self, fm: str) -> bool:
        try:
            self._desc(fm)
            return True
        except RfcError:
            return False

    def _desc(self, fm: str) -> int:
        if fm not in self._descs:
            err = RFC_ERROR_INFO()
            self._descs[fm] = _handle(_lib.RfcGetFunctionDesc(self.handle, _enc(fm), byref(err)), err)
        return self._descs[fm]

    def call(self, fm: str, params: dict | None = None) -> FunctionCall:
        err = RFC_ERROR_INFO()
        fh = _handle(_lib.RfcCreateFunction(self._desc(fm), byref(err)), err)
        fc = FunctionCall(fh)
        try:
            for k, v in (params or {}).items():
                _set(fh, k, v)
            _check(_lib.RfcInvoke(self.handle, fh, byref(err)), err)
        except Exception:
            fc.close()
            raise
        return fc

    def close(self) -> None:
        if self.handle:
            _lib.RfcCloseConnection(self.handle, byref(RFC_ERROR_INFO()))
            self.handle = 0
            self._descs.clear()
