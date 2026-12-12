# Installation Guide — sap-rfc-mcp

Connect Claude (Claude Code / Claude Desktop) to an SAP ABAP system **through a SAProuter / RFC**,
without an HTTP URL. Claude can then search objects, read source code, create and change programs,
run syntax checks, activate objects and create transport requests.

> How it works: ADT (ABAP Development Tools) REST requests are wrapped into the RFC function module
> `SADT_REST_RFC_ENDPOINT` — the same mechanism Eclipse ADT uses when it connects through a SAProuter.

---

## 1. Prerequisites

| # | Requirement | Notes |
|---|---|---|
| 1 | Windows 10/11, 64-bit | No administrator rights needed |
| 2 | **Python 3.10 or newer, 64-bit** | https://www.python.org/downloads/windows/ — tick **"Add python.exe to PATH"** during setup |
| 3 | **SAP NW RFC SDK 7.50** (Windows x64) | See [1a](#1a-sap-nw-rfc-sdk). Often already present if SAP GUI is installed |
| 4 | Microsoft Visual C++ Redistributable x64 | 2015–2022 (usually already installed). Required by the RFC SDK |
| 5 | **Claude Code** and/or **Claude Desktop** | At least one |
| 6 | SAP connection data | Same as your SAP Logon entry: Application Server, Instance Number, System ID, SAProuter String |
| 7 | SAP user + authorizations | See [1b](#1b-sap-authorizations) |
| 8 | Internet access | For `pip install` during installation |

### 1a. SAP NW RFC SDK

Check whether it is already there — open PowerShell and run:

```powershell
where.exe sapnwrfc.dll
```

If a path is printed (e.g. `C:\Windows\System32\sapnwrfc.dll`), skip this step.

Otherwise:
1. Open the **SAP Software Center** (https://me.sap.com/softwarecenter, S-user required).
2. Search for **"SAP NW RFC SDK"** → version **7.50**, platform **Windows on x64 64bit** (see SAP Note 2573790).
3. Extract the `.SAR`/`.zip` file, e.g. to `C:\nwrfcsdk`, so that `C:\nwrfcsdk\lib\sapnwrfc.dll` exists.
4. The installer finds `C:\nwrfcsdk` automatically, or asks you for the location.

> The SDK is licensed by SAP and is **not** included in this project.

### 1b. SAP authorizations

Ask your Basis/Security team to make sure your user has:

| Authorization object | Needed for |
|---|---|
| `S_RFC` — function groups `SADT_REST`, `SYST`, `RFC1` | RFC logon + ADT endpoint |
| `S_ADT_RES` | ADT resources |
| `S_DEVELOP` | Creating / changing objects |
| `S_TRANSPRT`, `S_CTS_ADMI` | Creating / using transport requests |
| Developer key (SSCR) | Only if the system still uses developer keys |

Network side: the SAProuter route table (`saprouttab`) must allow your IP to reach the gateway port
`33<instance>` (e.g. `3300`). If SAP GUI can log on through the same SAProuter, this is usually already fine.

---

## 2. Installation

### Step 1 — Download and extract
Download `sap-rfc-mcp-installer-vX.Y.Z.zip` from the
[Releases](../../releases) page and extract it anywhere (e.g. `Downloads`). Contents:

```
install.cmd           <- run this
uninstall.cmd
install.ps1 / uninstall.ps1
INSTALL.md
app\                  <- the server program
```

### Step 2 — Run the installer
**Double-click `install.cmd`.**
If Windows SmartScreen appears: click **More info → Run anyway**.

### Step 3 — Answer the installer's questions

The installer runs in 6 stages. You are only asked questions in stage 4:

| Question | Example | Where to find it |
|---|---|---|
| System name | `DEV` | Free text; used for the MCP server name (`sap-dev-rfc`) |
| Connection type | `1` | `1` = *Custom Application Server*, `2` = *Message Server / Group* |
| Application Server | `10.0.0.10` | SAP Logon → Properties |
| Instance Number | `00` | SAP Logon |
| System ID | `DEV` | SAP Logon |
| SAProuter String | `/H/saprouter.example.com/S/3299/H/` | SAP Logon → *SAProuter String* (copy it exactly) |
| Client | `100` | See below |
| SAP user | `DEVUSER` | See below |
| SAP password | *(hidden while typing)* | See below |
| Read-only mode? | `N` | `Y` = Claude can only read, never change |
| Register with Claude Code / Desktop? | `Y` | |

#### Entering the Client, SAP user and password

These three values are **exactly what you type on the SAP GUI logon screen**.

```
    Client (e.g. 100): 100
    SAP user: devuser
    SAP password: ********           <- nothing is shown while typing
    Repeat password: ********
```

**Client**
- The 3-digit number in the *Client* field of the SAP GUI logon screen, e.g. `100`, `200`, `300`.
- Not sure? Log on with SAP GUI → menu **System → Status** → look at the *Client* field.
- Always enter all 3 digits, including leading zeros (`010`, not `10`).
- One configuration = one client. For another client of the same system, run the installer again
  with a different system name (e.g. `DEV-200`).

**SAP user**
- The same user you use in SAP GUI, e.g. `DEVUSER`. Lower case is converted to upper case.
- Must be a **Dialog** user that can log on with a password (SSO/SNC-only users are not supported).
- Every change Claude makes is recorded under this user.

**SAP password**
- Type your SAP GUI password, then type it again to confirm.
  **Nothing is displayed while typing** — this is normal. Pasting with right-click also works.
- SAP passwords are **case-sensitive**.
- The password is stored **encrypted** (Windows DPAPI), never as plain text.
- Be careful with repeated wrong passwords: the SAP user may get **locked** after a few failed
  attempts. If the connection test fails because of the password, check it in SAP GUI before retrying.
- If the password was just reset / is *initial* / has *expired*, **log on once with SAP GUI and change it
  first**. An RFC logon cannot show the change-password screen.
- After you change your SAP password, run `install.cmd` again with the same system name to update
  the stored password.

Example output:

```
[1/6] Looking for Python 3.10+ (64-bit)
    OK  Python 3.13: C:\Python313\python.exe
[2/6] Copying program files and installing libraries (virtualenv)
    OK  MCP library installed
[3/6] Checking the SAP NW RFC SDK (sapnwrfc.dll)
    OK  RFC SDK 7.53.1414 (system PATH)
[4/6] SAP connection data (same as your SAP Logon entry)
    System name (e.g. DEV, DEV100): DEV
    ...
[5/6] Connection test (read only)
        "system_id": "DEV", "release": "750", "adt_discovery": "HTTP 200"
    OK  Connection works
[6/6] Registering with Claude
    OK  Claude Code: sap-dev-rfc
=== Done ===
```

### Step 4 — Activate it in Claude
- **Claude Code**: start a **new session**. Check in a terminal: `claude mcp list` → `sap-dev-rfc ... Connected`.
- **Claude Desktop**: **quit** completely (right-click the tray icon → Quit) and start it again.

### Step 5 — Try it
Ask Claude, for example:
- *"Check the connection to SAP DEV"*
- *"Find Z programs starting with ZSD in DEV"*
- *"Read the source of program ZSD_REPORT01 and explain it"*
- *"Create report ZTEST_CLAUDE in $TMP that lists 10 rows of table T001, then activate it"*
- *"Create a transport request for package ZSD, then change ZSD_REPORT01 …"*

---

## 3. Available tools

| Tool | What it does |
|---|---|
| `test_connection` | System info + ADT endpoint check |
| `search_objects` | Search repository objects (wildcard `*`) |
| `read_source` | Read source (PROG, INCL, CLAS, INTF) |
| `syntax_check` | Syntax check of stored source or an unsaved draft |
| `update_source` | Lock → write → unlock → activate |
| `create_program` | Create a new report / include |
| `activate` | Activate an object |
| `create_transport` | Create a Workbench transport request |
| `adt_request` | Any other ADT request (advanced) |

Objects outside `$TMP` need a transport request number.

---

## 4. Adding another SAP system
Run `install.cmd` again and enter a different system name (e.g. `QAS`).
Each system becomes its own MCP server (`sap-dev-rfc`, `sap-qas-rfc`, …).

## 5. Changing the password / connection
Run `install.cmd` again with the **same system name** → answer `Y` to overwrite.

## 6. Updating
Extract the new release, run `install.cmd`, and re-enter the existing system.

## 7. Uninstalling
- Everything: double-click `uninstall.cmd`
- One system only: open PowerShell in the extracted folder and run
  `.\uninstall.cmd -SystemName DEV`

---

## 8. File locations

| What | Where |
|---|---|
| Program | `%USERPROFILE%\sap-rfc-mcp\` |
| Configuration per system | `%USERPROFILE%\sap-rfc-mcp\systems\<SYSTEM>.env` |
| RFC trace logs | `%USERPROFILE%\sap-rfc-mcp\logs\dev_rfc*.log` |
| Claude Code MCP list | `%USERPROFILE%\.claude.json` |
| Claude Desktop MCP list | `%APPDATA%\Claude\claude_desktop_config.json` (or the MSIX package folder) |

Re-test a connection at any time:

```powershell
cd $env:USERPROFILE\sap-rfc-mcp
.\.venv\Scripts\python.exe test_connection.py --env systems\DEV.env
```

---

## 9. Troubleshooting

| Symptom / message | Cause & fix |
|---|---|
| `Python 3.10+ 64-bit not found` | Install 64-bit Python from python.org, tick *Add to PATH*, run the installer again |
| `pip install failed` | No internet / behind a proxy. Set the proxy: `$env:HTTPS_PROXY="http://proxy:8080"`, then run `install.ps1` from the same PowerShell window |
| `sapnwrfc.dll cannot be loaded` / `DLL load failed` | RFC SDK missing, or Visual C++ Redistributable x64 not installed |
| `RFC COMMUNICATION_FAILURE ... route permission denied` | Your IP is not allowed in `saprouttab` → contact Basis |
| `RFC COMMUNICATION_FAILURE ... partner not reached` | Wrong host/instance or SAProuter string. Copy it exactly from SAP Logon |
| `RFC LOGON_FAILURE` / `Name or password is incorrect` | Wrong user/password/client → run `install.cmd` again for the same system |
| `RFC CLOSED ... error during logon` | Logon rejected (user locked / password expired). Log on once with SAP GUI to fix it |
| `SADT_REST_RFC_ENDPOINT NOT found` | System too old for ADT (needs NetWeaver 7.31 SP4+), or missing `S_RFC` authorization |
| `HTTP 403` on create/change | Missing `S_DEVELOP` / `S_ADT_RES`, or a developer key is required |
| `Package is not $TMP: the transport parameter is required` | Ask Claude to create a transport request first, or give it a request number |
| `Cannot decrypt SAP_PASSWD_DPAPI` | The configuration was created by another Windows user. Run `install.cmd` as yourself |
| Server not visible in Claude | Claude Code: start a new session, check `claude mcp list`. Claude Desktop: Quit from the tray and restart |

---

## 10. Security

- The password is stored **DPAPI-encrypted** in the `.env` file: only the Windows user who ran the
  installer, on the same computer, can decrypt it. Do not copy the `systems\` folder to other people.
- Use **read-only mode** (`SAP_READ_ONLY=true`) for QAS/PRD systems.
- All changes are recorded under your own SAP user, exactly as when working in SE38/Eclipse.
- Always review code generated by Claude before releasing a transport.
