"""
Write test in $TMP (local objects, no transport):
create -> activate -> syntax check (bad and good draft) -> update -> activate -> read back.

WARNING: this creates / changes a program in the SAP system. Use a development system.

    python test_write.py [PROGRAM_NAME] [--env path\\to\\SYSTEM.env]
"""

import json
import sys

import server

args = [a for a in sys.argv[1:] if not a.startswith("--env")]
if "--env" in sys.argv:
    env_value = sys.argv[sys.argv.index("--env") + 1]
    args = [a for a in args if a != env_value]
NAME = (args[0] if args else "ZCLAUDE_RFC_TEST").upper()

SRC_V1 = f"""REPORT {NAME.lower()}.
* Created by sap-rfc-mcp (ADT over RFC/SAProuter) - version 1
WRITE / 'Hello from Claude via SAProuter - v1'.
"""

SRC_BAD = f"""REPORT {NAME.lower()}.
DATA lv_x TYPE i.
lv_y = 1.
"""

SRC_V2 = f"""REPORT {NAME.lower()}.
* Created by sap-rfc-mcp (ADT over RFC/SAProuter) - version 2
DATA lv_count TYPE i VALUE 3.
DO lv_count TIMES.
  WRITE / |Hello from Claude via SAProuter - v2, line {{ sy-index }}|.
ENDDO.
"""


def show(title, value):
    print(f"\n=== {title} ===")
    print(value if isinstance(value, str) else json.dumps(value, indent=2, ensure_ascii=False))


exists = any(o["name"] == NAME and o["type"].startswith("PROG") for o in server.search_objects(NAME, 5))
if exists:
    show("1. program exists -> update to v1 + activate", server.update_source(NAME, SRC_V1))
else:
    show("1. create_program + source v1 + activate",
         server.create_program(NAME, "sap-rfc-mcp test (RFC/SAProuter)", package="$TMP", source=SRC_V1))
show("2. syntax_check on a BAD draft (expect an error)", server.syntax_check(NAME, source=SRC_BAD))
show("3. syntax_check on draft v2 (expect no errors)", server.syntax_check(NAME, source=SRC_V2))
show("4. update_source v2 + activate", server.update_source(NAME, SRC_V2))
src = server.read_source(NAME)
show("5. read_source (what is in the system)", src)
print("\nVERIFY:", "OK - source v2 stored" if "version 2" in src else "MISMATCH with what was written!")
server.S.close()
