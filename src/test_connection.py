"""
Connection test without an MCP client. Every step is READ-ONLY.

    python test_connection.py [--env path\\to\\SYSTEM.env]
"""

import json
import sys

import server


def step(title, fn):
    print(f"\n=== {title} ===")
    try:
        result = fn()
        text = result if isinstance(result, str) else json.dumps(result, indent=2, ensure_ascii=False)
        print(text[:1500])
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"FAILED: {exc}")
        return False


missing = [k for k in ("SAP_CLIENT", "SAP_USER", "SAP_PASSWD") if not server.os.getenv(k)]
if missing:
    sys.exit(f"Missing in config file ({server.os.getenv('SAP_ENV_FILE')}): {', '.join(missing)}")

ok = step("1. RFC logon via SAProuter + system info", server.test_connection)
if ok:
    step("2. Search Z* objects (first 5)", lambda: server.search_objects("Z*", 5))
    step("3. Read source of standard program RSPARAM (20 lines)",
         lambda: "\n".join(server.read_source("RSPARAM").splitlines()[:20]))
server.S.close()
sys.exit(0 if ok else 1)
