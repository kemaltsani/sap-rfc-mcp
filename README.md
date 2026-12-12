# sap-rfc-mcp

**MCP server that lets Claude work with SAP ABAP systems through a SAProuter — no HTTP URL needed.**

Most ABAP MCP servers talk to the ADT REST API over HTTP(S), which requires a reachable ICM URL.
Many on-premise systems are only reachable from outside through a **SAProuter**, which speaks the
SAP NI protocol (RFC / SAP GUI), not HTTP.

`sap-rfc-mcp` sends ADT requests **over RFC** through the function module `SADT_REST_RFC_ENDPOINT` —
the same mechanism Eclipse ADT uses when it connects via a SAProuter. So anything your SAP GUI can reach,
Claude can reach.

```
Claude ──MCP(stdio)──> sap-rfc-mcp ──RFC──> SAProuter ──> SAP AS ABAP ──> ADT REST handlers
```

## Features

| Tool | What it does |
|---|---|
| `test_connection` | System info + ADT endpoint check |
| `search_objects` | Search repository objects (wildcard `*`) |
| `read_source` | Read source of programs, includes, classes, interfaces |
| `syntax_check` | Syntax check of stored source or an unsaved draft |
| `update_source` | Lock → write → unlock → activate |
| `create_program` | Create a new report / include (with source, activation) |
| `activate` | Activate an object |
| `create_transport` | Create a Workbench transport request |
| `adt_request` | Any other ADT REST call (advanced) |

- Works through **SAProuter route strings** (including route passwords `/W/...`) and message-server logon.
- **Windows installer**: no admin rights, per-user virtualenv, registers with Claude Code and Claude Desktop.
- Password stored **encrypted with Windows DPAPI**.
- **Read-only mode** per system (`SAP_READ_ONLY=true`).
- **No pyrfc needed**: a small `ctypes` binding (`nwrfc.py`) calls the SAP NW RFC SDK directly,
  so it runs on current Python versions.

Tested against SAP NetWeaver 7.50 (AS ABAP, DB6) with SAP NW RFC SDK 7.53 and Python 3.15.

## Quick start (Windows)

1. Download `sap-rfc-mcp-installer-vX.Y.Z.zip` from [Releases](../../releases) and extract it.
2. Double-click **`install.cmd`** and answer the questions (same data as your SAP Logon entry).
3. Start a new Claude Code session (or restart Claude Desktop) and ask:
   *"Check the connection to SAP DEV"*.

**Full step-by-step guide: [docs/INSTALL.md](docs/INSTALL.md)**

### Requirements

- Windows 10/11 64-bit, Python 3.10+ 64-bit
- [SAP NW RFC SDK 7.50](https://me.sap.com/softwarecenter) (`sapnwrfc.dll`, S-user required; often already installed with SAP GUI). Not included — licensed by SAP.
- An SAP user with `S_RFC` (`SADT_REST`, `SYST`, `RFC1`), `S_ADT_RES`, `S_DEVELOP`, and transport authorizations
- AS ABAP with ADT support (NetWeaver 7.31 SP4 or later)

## Manual setup (any OS with the RFC SDK)

```bash
pip install -r src/requirements.txt
cp src/.env.example src/.env       # fill in host, client, user, password
python src/test_connection.py      # read-only check
claude mcp add sap-dev-rfc --scope user -- python /path/to/src/server.py --env /path/to/src/.env
```

Configuration lookup order: `--env <file>` argument → `SAP_ENV_FILE` → `.env` next to `server.py`.
The password can be given as `SAP_PASSWD` (plain text) or `SAP_PASSWD_DPAPI` (Windows only).

## Repository layout

```
src/                 MCP server (server.py), RFC binding (nwrfc.py), test scripts
installer/           install.cmd / install.ps1, uninstall.cmd / uninstall.ps1
docs/INSTALL.md      step-by-step installation guide
build-package.ps1    builds dist/sap-rfc-mcp-installer-v<version>.zip
```

Build the installer ZIP:

```powershell
.\build-package.ps1
```

## Security notes

- Changes are made under **your SAP user**, exactly as in SE38 / Eclipse ADT. Review generated code before releasing transports.
- Use read-only mode for QAS/PRD.
- Never commit `.env` files — `.gitignore` excludes them.

## Disclaimer

This is an independent community project. It is not affiliated with, endorsed by, or supported by SAP SE.
SAP, ABAP, SAP NetWeaver and SAProuter are trademarks of SAP SE.

## License

[MIT](LICENSE)
