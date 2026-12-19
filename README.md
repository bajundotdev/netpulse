# NetPulse

A small, single-user web app that watches the devices you depend on while you work
through Windows Server / Active Directory procedures (promoting or demoting a domain
controller, rebooting hosts, moving DNS/DHCP, changing VLANs). You add devices by hand
(name + IP or hostname), pick what to check, and NetPulse polls them continuously and
pushes every change to a live dashboard and an event log, with a browser notification,
a beep and a flashing tab title when something drops, degrades or reboots.

**Relation to Zabbix.** NetPulse does not replace Zabbix, the long-term operations
monitor planned for the AD project. It is a lightweight companion for the duration of a
procedure: set up in a minute, no agents, no templates.

## What it checks

- **Liveness:** ICMP ping (default) or a chosen TCP port, for hosts whose firewall drops ICMP.
- **TCP port checks:** any number of ports, plus a one-click *Domain Controller* preset
  (53, 88, 135, 389, 445, 636, 3268, 3389).
- **SNMP v2c or v3, per device (optional):** uptime (reboot detection), interface
  operational status, custom OIDs (alert on change or on threshold).
- **Website / API monitoring:** add a device of kind *Website / API* with a URL. Its
  liveness is an HTTP request to that URL (30 s interval and 10 s timeout by default).
  You can also add HTTP checks to any device. An HTTP check can assert:
  - the expected status (default `200-399`);
  - response time: slower than 2000 ms (default) marks the device `DEGRADED`;
  - a keyword that must be present or absent in the body;
  - a value in a JSON response (for example `data.status == ok`);
  - certificate expiry: a warning event at 14 days or fewer (default), a critical event
    when it has expired, an info event once it is renewed.

  Full API checks are supported: method, headers, body, and bearer, basic or header auth.
- **Third-party services:** add a device of kind *Third-party service* to follow what a
  vendor says about itself on its public status page (GitHub, Cloudflare, Zoom and others).
  See [Third-party services](#third-party-services).
- **Statuses:** `UNKNOWN`, `UP`, `DEGRADED` (liveness fine, another check failing, or a
  vendor reporting trouble),
  `DOWN` (liveness failed `fail_threshold` times in a row), `PAUSED`.
  Defaults: poll every 5 s, `DOWN` after 2 consecutive failures, 1000 ms timeout.
- **Event log:** persistent, with filter, acknowledge and clear. Events are written only
  when something changes, never on every poll. Restarting NetPulse does not log devices
  again unless their status differs from before the restart. Info events (a device coming
  up, a pause) arrive already acknowledged; only warnings and critical events wait for **Ack**.
- **Status history:** every status change is kept for 30 days and drawn on the dashboard
  (see below).

Out of scope for v1: login, multiple users, running as a Windows service, email/chat
alerts, SNMP traps, auto-discovery, topology maps, long-term metric history (only the
last 60 latency samples per device, in memory; status changes are kept for 30 days, see
*Status history*).

## Architecture

```mermaid
flowchart LR
  UI["React + TypeScript + Tailwind (shadcn/ui)"] -- "REST: devices, checks, events" --> API["FastAPI routers"]
  API -- "SSE /api/stream" --> UI
  API --> SVC["Services"]
  SVC --> REPO[("SQLite via repositories")]
  SCHED["Monitor scheduler (asyncio)"] --> CHK{{"Checker strategies"}}
  CHK --> PING["Ping: Windows ping.exe"]
  CHK --> TCP["TCP connect"]
  CHK --> HTTP["HTTP / TLS (httpx2)"]
  CHK --> SNMP["SNMP v2c/v3 adapter (pysnmp)"]
  CHK --> VENDOR["Vendor status page (httpx2)"]
  SCHED --> SM["Device state machine"]
  SM -- "domain events" --> BUS(("Event bus"))
  BUS --> LOG["Event log writer"]
  BUS --> PUSH["SSE broadcaster"]
  LOG --> REPO
```

Backend: FastAPI + an asyncio scheduler (one task per device) + SQLite. REST for CRUD,
Server-Sent Events for live push. Frontend: React with TypeScript, Tailwind CSS and
shadcn/ui components, built once into `web/dist` and served
by the backend itself, so a normal run needs only one process.

## Requirements

- Windows 10/11 (the ping checker parses the output of Windows `ping.exe`).
- **Python 3.12 or newer** on PATH (the `py` launcher or `python`).
- **Node.js 22 LTS** (20.19+ minimum to build) to build the web UI. `run.bat` builds it on
  the first run and again after each update, so keep Node.js installed.
- No admin rights needed.

## Running NetPulse

NetPulse runs in one of two modes. **Production** is how you use it day to day.
**Development** is for changing the code.

| | Production | Development |
|---|---|---|
| Start | `run.bat` | the backend with `NETPULSE_DEBUG=1`, plus `npm run dev` |
| Open | <http://localhost:8765> | <http://localhost:5173> |
| Web UI | built into `web\dist` by `run.bat`, served by the backend | Vite dev server, reloads on every save |
| Debug | **off** (`run.bat` always turns it off) | on |
| API docs (`/docs`, `/redoc`, `/openapi.json`) | not served | served |
| Unexpected server error | plain `Internal Server Error` | the traceback, in the response |
| Console | startup, warnings and errors | also debug messages and one line per request |

## Production (normal use)

### Start and stop

Double-click **`run.bat`**. On the first run it creates `backend\.venv`, installs the
Python dependencies, builds the UI (`npm ci`, `npm run build`), then starts the server and
opens <http://localhost:8765> (or the port in `NETPULSE_PORT`). If the browser opens before
the server is ready, refresh. If the dependency install fails (for example no internet),
fix the cause and run `run.bat` again: it retries the install until one succeeds.

After pulling a new version, back up `data\` first, then run `run.bat` as usual: it
reinstalls the Python dependencies when `backend\requirements.txt` changed and rebuilds
the UI when `web\package-lock.json` or the git commit changed (Node.js is needed for that
rebuild). Without git, only `package-lock.json` is compared; after a source-only update
delete `web\dist` (`rmdir /s /q web\dist`) so the UI is rebuilt. This applies to an install updated by copying files (no git): `run.bat` only rebuilds when `package-lock.json` changes, so run `npm ci && npm run build` in `web\` (or delete `web\dist`) after every update.

To stop, press `Ctrl+C` in the console window or close it.

Manual start, from the repository root (debug stays off as long as `NETPULSE_DEBUG` is not
set; `run.bat` clears it for you):

```bat
cd backend
.venv\Scripts\python -m app
```

### Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `NETPULSE_HOST` | `127.0.0.1` | Address to bind. |
| `NETPULSE_PORT` | `8765` | Port to listen on. |
| `NETPULSE_DATA_DIR` | `<repo>/data` | Folder for the database and key. |
| `NETPULSE_DEBUG` | off | `1`, `true`, `yes` or `on` turns on debug mode (development only, see below). `run.bat` always turns it off. |
| `NETPULSE_ALLOWED_HOSTS` | (empty) | Extra host names, comma separated, the server answers to when `NETPULSE_HOST` is not a loopback address (for example `netpulse.corp.local`). |
| `NETPULSE_TRAFFIC_DAYS` | `14` | Days of per-minute interface traffic to keep, 1–365. |

> **Warning:** NetPulse has no login. Keep `NETPULSE_HOST` at `127.0.0.1`. Binding to
> `0.0.0.0` or a LAN address lets anyone who can reach the port read your device list,
> change checks and clear the log.

The server only answers requests whose `Host` header is `localhost`, `127.0.0.1` or
`[::1]` (plus, when bound beyond loopback, the bind address and `NETPULSE_ALLOWED_HOSTS`);
anything else gets `400`. This stops a malicious web page from reaching the API through
DNS rebinding. Writes (`POST`/`PUT`/`DELETE`) that carry an `Origin` header from any other
site get `403`.

### Run in Docker (optional)

Docker builds the web app and runs the server in one container, so it needs no Python or
Node on the machine. From the repo folder:

```bash
docker compose up -d --build
```

Open http://localhost:8770. The port is published on `127.0.0.1` only. Data lives in the
`netpulse-data` volume and survives rebuilds.

- Another port: `NETPULSE_PORT=8771 docker compose up -d`. The same number is used inside the
  container, because write requests must come from NetPulse's own address and port.
- Time zone: local times in the CSV exports use `Asia/Manila`. For another zone:
  `NETPULSE_TZ=Australia/Brisbane docker compose up -d`.
- Stop: `docker compose down`. Your data stays. `docker compose down -v` also deletes it.
- Ping and SNMP leave through Docker's network. On Docker Desktop that works for the
  internet and the LAN, but a device that only accepts the host's own IP will see the
  Docker VM's address instead.

## Development

Debug mode is for your own machine while you change the code. Never turn it on for normal
use, and never together with a `NETPULSE_HOST` other than `127.0.0.1`: tracebacks and the
API docs would be visible to anyone who can reach the port.

### One-time setup

Same requirements as production. From the repository root:

```bat
rem Windows (or run run.bat once, which creates backend\.venv)
py -3 -m venv backend\.venv
backend\.venv\Scripts\python -m pip install -r backend\requirements-dev.txt
cd web
npm install
```

```sh
# macOS / Linux
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements-dev.txt
cd web && npm install
```

`requirements-dev.txt` is the app's requirements plus the test tools. Run the install again
after pulling a change to either file.

### Run in development mode

Two terminals. First the backend, in debug mode:

```powershell
# Windows PowerShell, from backend\
$env:NETPULSE_DEBUG = "1"
.venv\Scripts\python -m app
```

```bat
rem Windows Command Prompt, from backend\
set NETPULSE_DEBUG=1
.venv\Scripts\python -m app
```

```sh
# macOS / Linux, from backend/
NETPULSE_DEBUG=1 .venv/bin/python -m app
```

It prints a warning that debug mode is on. Then the web UI, from `web/`:

```sh
npm run dev
```

Open <http://localhost:5173>. Vite forwards `/api` to the backend at `127.0.0.1:8765`, so
keep the backend on the default port. Changes to the UI show up as soon as you save. After
a backend change, stop the backend with `Ctrl+C` and start it again. The API docs are at
<http://localhost:8765/docs>.

The backend uses the same `data` folder as production. To keep test devices out of it, set
`NETPULSE_DATA_DIR` to another folder before starting the backend, for example
`$env:NETPULSE_DATA_DIR = "$PWD\..\data\dev"` in PowerShell or
`NETPULSE_DATA_DIR=../data/dev` on macOS / Linux (git ignores everything under `data`).

In PowerShell and Command Prompt, `NETPULSE_DEBUG` stays set in that window until you close
it. Use a fresh window, or `run.bat`, to go back to production mode.

### Try the production build locally

From `web/`, run `npm run build`. Then start the backend **without** `NETPULSE_DEBUG` and open
<http://localhost:8765>: the backend serves the built UI exactly as `run.bat` does.

### Tests and checks

- Backend tests: `cd backend && .venv/bin/pytest` (Windows: `.venv\Scripts\pytest`).
- Frontend tests: `cd web && npm test`.
- Frontend checks, from `web/`: `npm run lint` (Oxlint) and `npm run typecheck` (TypeScript).
- `npm run gen:api` regenerates `src/api/schema.d.ts` from the backend's OpenAPI schema.
  It needs `backend/.venv` with the current requirements, and network access on the first
  run, because it fetches pinned `typescript@5.9.3` and `openapi-typescript@7.13.0` through
  `npx`. Run it after you change an API model and commit the result: the frontend test
  fails if the committed file is stale. It works in either mode, because it builds the
  schema directly rather than downloading `/openapi.json`.
- CPU budget check (no network used): `cd backend && .venv/bin/python scripts/perf_check.py`.

## Using it

1. Click **Add device**, enter a name and an IP or hostname. Leave liveness on *ping*, or
   choose *TCP port* for hosts that block ICMP.
2. For a domain controller, use the **Domain Controller preset** on the Ports tab: it adds
   the checks for 53, 88, 135, 389, 445, 636, 3268 and 3389 in one click. If LDAP (389)
   stops while ping still answers, the card turns `DEGRADED` and the log names the port.
3. For SNMP, open the SNMP tab, pick v2c or v3 and tick what to watch (uptime/reboot,
   interfaces, custom OIDs).
4. To watch a website or API, click **Add device**, choose kind *Website / API* and enter
   the URL. Open the HTTP tab to add checks (status, keyword, JSON value, certificate
   days, auth). **Test** on an HTTP check works after the device is saved.
5. To follow a vendor's service, click **Add device**, choose kind *Third-party service*
   and pick the service, or paste the address of its status page. Open the **Parts** tab to
   watch only the parts you use.
6. Allow browser notifications when asked. Use *Pause* to silence a device during planned
   work and *Test now* to run its checks immediately.
   While a device is down the alarm repeats: a beep every 15 s and a flashing tab title
   (`⚠ 1 down – NetPulse`). The **Sound** button silences the beep for every device (the
   title keeps flashing). **Mute alarm** on a down device's card, list row or Details
   window silences just that one until it recovers; mutes are kept per browser and through a
   NetPulse restart. The first click, tap or key press on the page arms the sound.
7. For a switch with the SNMP *interfaces* check on, open **Details**. The **Interfaces**
   section lists every port with its name, description, status (Up, Down, Disabled when
   an admin has shut it, or the switch's own word such as testing), speed, current
   in/out rate, errors and how long it has been in that state. Use the filter and the
   search box to narrow it down. Watched ports (the ones ticked on the SNMP tab) are
   marked: only they raise alerts and event-log lines. Every other port still appears in the table and the interface change log, but never raises an alert or an event-log line. The name is the switch's ifDescr (for example `GigabitEthernet1/0/1`) and the description is its ifAlias.
8. Scrollbars show while you scroll or move the mouse, and hide after a second.

### Third-party services

NetPulse reads the vendor's public status page every 2 minutes (30 s is the shortest
interval you can set) and shows it like any other device: same list, alarm, history and
event log. It needs internet access, directly or through `HTTPS_PROXY`, but no account.

**Ready to pick:** GitHub, Cloudflare, Atlassian, Canva, Claude, Docker, Dropbox, Duo,
OpenAI and Zoom. For another vendor, choose *Other status page* and paste its address. It
works when the page offers the Atlassian Statuspage format (`/api/v2/summary.json`).
NetPulse reads the page before saving and tells you if it can't.

| Whole service: the vendor reports | Chosen parts: the worst one is | NetPulse shows |
|---|---|---|
| operational, or under maintenance | operational, or under maintenance | `UP` |
| minor trouble, or a *partial* outage | degraded, or a partial outage | `DEGRADED` |
| a major outage | a major outage | `DOWN`, with the alarm |

- **Whole service or parts:** large vendors often have some small part degraded. Cloudflare,
  for example, lists hundreds. On the **Parts** tab, choose *Only these parts* and tick what
  you use. A chosen part that the vendor removes from its page shows as `DEGRADED`.
- **Can't read the page:** the service shows `DEGRADED` with the reason, never `DOWN`. The
  trouble may be your own internet connection, not the vendor.
- **Incidents and maintenance:** open incidents and maintenance in progress appear as chips
  on the card and in the opened list row. **Details** has the latest update, each part's
  status and a link to the vendor's page. Maintenance alone raises no alert.
- **One outage report is enough:** the fail threshold is 1, because the vendor has already
  confirmed the outage.
- **Not covered:** Microsoft 365, Azure, AWS, Google Workspace and Slack. They don't offer
  this format.
- A third-party service has no ports, HTTP or SNMP checks, and its kind can't be changed
  later. Add a new device instead.

### Interface history, chart and CSV export

Click a port name in the Interfaces section to open its history: the list of status
changes (when, from → to, and how long it was in the old state) and a chart of in/out
traffic per minute over **1h**, **24h** or **7d**, with errors and discards underneath.
Gaps in the chart mean no data (device unreachable, counters reset by a reboot, or
NetPulse stopped). If NetPulse was stopped while a port changed, the change is logged
with the note `changed while NetPulse was stopped`.

**Export CSV** (top right of the section) downloads changes or per-minute traffic for a
time range, for all ports or only the ones shown. The file is UTF-8 with a BOM and comma
separated, so Excel opens it directly. Every row has the time twice: `time_local` (the
time zone of the PC running NetPulse, `YYYY-MM-DD HH:MM:SS`) and `time_utc` (ISO 8601
with `Z`). Text that starts with `=`, `+`, `-`, `@`, a tab or a carriage return (line break) gets a leading `'` so Excel does
not run it as a formula.

- Changes: `time_local, time_utc, device, interface, description, if_index, from_status,
  to_status, duration_in_previous_s, note`
- Traffic: `time_local, time_utc, device, interface, description, if_index, status,
  in_bps, out_bps, in_util_pct, out_util_pct, in_errors, out_errors, in_discards,
  out_discards, speed_bps`. Rates are bits per second averaged over the minute;
  utilisation is in percent of the port speed (one decimal); errors and discards are
  counts within that minute.

A port that stays down and silent is not written every minute, so idle ports add no rows.

### Export all

**Export all** (top bar, before *Add device*) downloads one ZIP of CSV files. Pick a
period (last 24 hours, 7, 30 or 90 days, or a custom range) and tick what to include:

- `events.csv`: the event log.
- `status-history.csv`: every status change.
- `interface-changes.csv` and `interface-traffic.csv`: for every device. Traffic is off by
  default because it is large: about 3 MB per busy port for 14 days.
- `devices.csv`: all devices, whatever the period.
- `README.txt`: always included. It lists what each file holds and how long each log is kept.

Each log only holds what NetPulse still keeps, so a period older than that gives fewer rows.
The files use the same format as the interface export. Secrets are never included. In
`devices.csv`, only the `snmp_secrets` column is `set` or `not set`. The SNMP user name and
protocols, the device addresses and the notes are included. There are no HTTP auth secrets
or header values, and no passwords in URLs.

## Dashboard

The top of the page is a status panel:

- a **headline** with the overall state and how many devices are down or degraded (or that all are up);
- **problems in the last hour**, as a count;
- a **timeline chart** of problems over time and a **status strip** with one slot per
  time bucket, coloured by the worst status in it;
- a range switch: **1h**, **24h** or **7d**.

Below it, the devices come in two views, chosen with the toggle in the toolbar:

- **List** (compact rows) and **Cards** (the original grid).
- **Search** matches name, IP or host, kind, status, notes and port numbers, so typing
  `389` finds every device with an LDAP check.
- **Sort** by *Problems first*, *Name*, *Host* or *Latency*.
- In the list, click a row to expand it: a history bar for the chosen range, the uptime
  percentage, the port checks and a **Details** button that opens the full device view.

The **theme toggle** in the top bar switches between light and dark.

### Status history

Status changes are stored for 30 days in their own table, separate from the event log:
clearing the event log does not erase the history. Periods when NetPulse itself was
stopped cleanly are shown as *no data*, not as up or down. If NetPulse crashes (power
loss, killed process), it cannot record that it stopped, so the gap is drawn with the
last known status of each device.

API: `GET /api/history?range=1h|24h|7d` returns the history for all devices in that range.

## Windows notes

### Firewall and ping

Windows Server blocks inbound ICMP echo by default, which makes a healthy server look
`DOWN`. Either allow echo on the target (elevated PowerShell on that server):

```powershell
Enable-NetFirewallRule -Name FPS-ICMP4-ERQ-In
```

or set the device's liveness to **TCP port** (for example 445 or 3389) instead of ping.

### SNMP on Windows Server

SNMP is an optional, deprecated feature and is usually not installed. On the target:

```powershell
Install-WindowsFeature SNMP-Service -IncludeManagementTools
```

Then open **Services > SNMP Service > Properties > Security**: add a community with read
only rights and add the NetPulse PC under *Accept SNMP packets from these hosts*. On
network gear prefer **SNMP v3 with authPriv**; v2c sends the community in clear text.

### HTTPS, internal CAs and proxies

- Certificates are verified against the Windows certificate store. A site signed by your
  domain CA therefore verifies on a domain-joined PC without skipping verification. When
  `SSL_CERT_FILE` or `SSL_CERT_DIR` is set, that file or folder is used instead of the
  Windows store.
- Switching **Verify TLS** off on a check only skips verification. NetPulse still reads
  the certificate expiry.
- Certificate warnings are remembered in memory only. After a restart of NetPulse, or an
  edit of the device, a certificate that is already inside the warning window is reported
  once more: a reminder, not a new problem.
- `HTTP_PROXY`, `HTTPS_PROXY` and `NO_PROXY` are honoured for the HTTP requests. A
  website's liveness request looks up the name itself (or leaves that to the proxy), so a
  site whose name only resolves through the proxy can still be `UP`.
- The certificate expiry is read with a separate, direct connection to the site. Behind a
  proxy, on a PC without direct access, the certificate days may therefore be missing (no
  certificate chip and no certificate events); the checks themselves still work.

## Data, backup and reset

`data/` (or `NETPULSE_DATA_DIR`) holds:

- `netpulse.db`: devices, checks, the event log, 30 days of status history, the interface
  change log (90 days) and per-minute interface traffic (14 days by default).
- `secret.key`: encrypts the SNMP secrets and the HTTP auth secrets in the database.
  HTTP headers are stored unencrypted: put tokens in *Auth*, not in headers.

Back them up **together**. If you lose `secret.key`, a new key is made on the next start
and the stored SNMP communities and keys and the HTTP auth secrets (tokens, passwords,
header values) can no longer be read: NetPulse still starts, logs a warning, shows those
secrets as not set, and you must re-enter them. The key sits beside the database, so the
PC itself is the trust boundary: do not copy `data/` to shared locations. Secrets are
write-only through the API and never logged.

**Interface tables.** `interface_changes` holds one row per port status change and is kept
90 days. `interface_samples` holds one row per port per minute and is kept for
`NETPULSE_TRAFFIC_DAYS` days (default 14, 1–365); older rows are removed hourly. Measured
on the real schema, a traffic row takes about 140 bytes including its index, so one port
at one row a minute is about 0.2 MB a day: roughly 3 MB for 14 days, or 75 MB for a
year. A 48-port switch with every port busy needs about 140 MB at 14 days. Ports that are
down and silent are not stored, so real use is usually less. Changes are rarer and take
about 100 bytes each. Deleting a device deletes its interface rows.

On start, NetPulse adds any new columns to an older `netpulse.db` automatically and keeps
your devices, checks, events and history. Back up `data/` before upgrading.

If you go back to a version without third-party services, NetPulse would ping those
vendors' status pages as ordinary hosts and could show a false `DOWN`. Pause or delete
the third-party services first.

To keep a readable copy of the logs, use **Export all** (see above). It is not a backup:
it leaves out secrets and cannot be restored.

**Reset:** stop NetPulse, delete the `data/` folder, start again. This removes all
devices, history and the key.

## Troubleshooting

- **Everything is `DOWN`:** check the admin PC itself first (network cable, VPN, correct
  VLAN). If only ping-based devices are down, see the firewall note above.
- **A device is `DEGRADED`:** open its detail and read the log message; it names the
  failing check (a port, an SNMP query).
- **A third-party service says `couldn't reach status page`:** the PC running NetPulse can't
  open the vendor's page. Check the internet connection and `HTTPS_PROXY`. It says nothing
  about the vendor's own service.
- **SNMP checks fail with `timeout`:** the SNMP service is not running, the community or
  v3 credentials are wrong, or the NetPulse PC is not in the allowed hosts list.
- **Port already in use:** set `NETPULSE_PORT` to another value.
- **`run.bat` says Node.js is needed:** install Node 22 LTS (20.19+) and run `run.bat`
  again. It is needed whenever the UI has to be rebuilt: the first run and after each update.
- **`/docs` shows `404 Not Found`:** the API docs are only served in debug mode, see
  [Development](#development).
- **`400 Invalid host header`:** you opened NetPulse by a name it does not know. Use
  `http://localhost:8765`, or add the name to `NETPULSE_ALLOWED_HOSTS` when bound to a LAN
  address.

## Security

Single user on localhost, so there is no authentication. The server binds to `127.0.0.1`
by default. SNMP and HTTP auth secrets are encrypted at rest (Fernet), write-only through
the API and never written to logs. Prefer SNMP v3 authPriv over v2c. Production runs with
debug mode off: no API docs and no tracebacks in error responses (`run.bat` enforces it).

## Known risks

| # | Risk | Mitigation |
|---|---|---|
| R1 | ICMP blocked by Windows Firewall on servers gives a false `DOWN`. | `liveness = TCP port` option; firewall rule above. |
| R2 | The SNMP feature is not installed on Windows Server. | SNMP is per device and optional; install steps above. |
| R14 | Internal certificates are not trusted, so HTTPS checks fail with a TLS error. | Verification uses the Windows certificate store; per-check *Verify TLS* switch. |

## First-run checklist on Windows

These checks need a real Windows PC and a real LAN, so they are not covered by the
automated tests. Run them once before relying on NetPulse:

- [ ] `run.bat` on a clean checkout: creates the venv, builds the UI, opens the browser.
      Run it again: it starts straight away.
- [ ] `run.bat` with Python missing from PATH shows a clear message and pauses.
- [ ] Add a LAN host with ping liveness: card goes `UP` and latency looks plausible
      (validates `ping.exe` output parsing, including a localised Windows).
- [ ] Unplug or firewall that host: `DOWN` and the alert appear within about 12 s at the
      defaults (interval x threshold + 2 s); `UP` again within one interval of recovery.
- [ ] Add a domain controller with the preset (under a minute); stop LDAP or block 389:
      the card shows `DEGRADED` and the log names the port.
- [ ] SNMP against a real Windows Server and a network device: uptime, interface and OID
      values appear; reboot the Windows host and see a `reboot` event.
- [ ] Browser notification, beep and flashing tab title fire on a `DOWN` event, and the beep repeats every 15 s until muted or recovered.
- [ ] Started with `run.bat`, <http://localhost:8765/docs> shows `404 Not Found` (debug is off).
- [ ] CPU under 5 % with 50 ping devices.
- [ ] A switch with 50+ interfaces: the interfaces check finishes under the timeout (no
      `interfaces timeout` and no `DEGRADED` from it).
- [ ] Two SNMPv3 devices sharing a username with different keys both answer.
- [ ] A public HTTPS site shows `UP` with a response time and certificate days.
- [ ] An internal HTTPS site signed by the domain CA verifies without skipping verification.
- [ ] An API check with a bearer token passes, and the token never appears in the UI or
      the event log.
- [ ] A wrong keyword turns the device `DEGRADED`.
- [ ] Upgrading with an existing `data/` keeps all devices, checks, events and history.
- [ ] On a PC running the previous version, `git pull` then `run.bat`: it says "Updating
      the Python dependencies..." and "Rebuilding the web UI...", then starts; run it again
      and it starts straight away.
- [ ] `npm test` in `web/` passes (the schema drift test needs network once, for `npx`).
