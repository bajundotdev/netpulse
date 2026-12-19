# Master export: all recorded logs in one ZIP

Approved 2026-12-18 ("comply the export as zip as suggested").

## Why

Today only interface data can be exported, one switch at a time. The operator wants everything
NetPulse has recorded in one download, to hand to someone (incident reports, audits), analyse
in Excel, or keep before NetPulse deletes old data.

## Goals

- One **Export all** button in the top bar. It opens a small form:
  - **Period:** last 24 hours, 7 days, 30 days, 90 days, or custom from–to.
  - **What to include:** tick boxes for:
    - **Events:** the event log;
    - **Status history:** status changes per device;
    - **Interface changes:** the port up/down log for all SNMP devices;
    - **Interface traffic:** per-minute traffic and errors for all SNMP devices;
    - **Devices:** the device list and its settings.
  - Every box is ticked by default except **Interface traffic**, which is large. The form
    shows a one-line size warning next to it.
- **Download:** clicking it downloads one ZIP named
  `netpulse-export-<start>-<end>.zip` (UTC stamps `YYYYMMDD-HHMM`). The ZIP holds only the
  chosen files:
  - `events.csv`
  - `status-history.csv`
  - `interface-changes.csv`
  - `interface-traffic.csv`
  - `devices.csv`
  - `README.txt` (always included)

## CSV files

All files follow the rules of the existing interface CSVs:
- UTF-8 with BOM, so Excel opens them directly.
- `time_local` and `time_utc` columns. Local time is the server's time zone, as today.
- Every text cell goes through `csv_safe`, which guards against formulas.
- Every row names its device, so it can be filtered in Excel.

Columns, in order:
- **events.csv:** `time_local, time_utc, device, severity, kind, status, previous_status,
  message, acknowledged`.
  - Events whose device was deleted keep their rows, because the database sets their device
    to null on delete. Those rows, and events with no device, have `device` empty. Their
    message still names the device.
- **status-history.csv:** `time_local, time_utc, device, status`, ordered by device, then time.
- **interface-changes.csv:** the same columns as today's per-switch changes export, for every
  device, ordered by device, then time.
- **interface-traffic.csv:** the same columns as today's per-switch traffic export, for every
  device, ordered by device, then time.
- **devices.csv:** one row per device, with these columns:
  - `name, host, kind, enabled, interval_s, fail_threshold, timeout_ms, liveness,
    liveness_port, snmp_version, snmp_port, snmp_user, snmp_auth_proto, snmp_priv_proto,
    snmp_secrets, url, notes, checks, created_utc`
  - `snmp_secrets` is `set` or `not set`.
  - `checks` lists the enabled check types, for example `http; snmp_if`.
  - The period does not apply: all devices are listed.

## README.txt

- The period asked for, the time the export was made (local and UTC), and the server's time
  zone.
- How long each log is kept:
  - events: until cleared;
  - status history: 30 days;
  - interface changes: 90 days;
  - traffic: `NETPULSE_TRAFFIC_DAYS`, 14 by default.
- It notes that a period reaching further back only contains what still exists.
- The files included, with a row count for each.
- One line per file describing its columns.

## Rules

- **Secrets are never exported:** no SNMP community or keys, no HTTP auth secrets or header
  values, nothing from `secret.key`.
- **Period clamping:** each log is clamped to its own retention, as the per-switch export does
  today. Events have no retention, so the period alone limits them.
- **Validation:** `start` must be before `end`, and at least one file must be chosen. Anything
  else gets `422` with a plain message.
- **Building the ZIP:**
  - The server builds the ZIP in a temporary file, then streams it, and the temporary file
    is removed afterwards, even on error.
  - Database reads happen in chunks off the event loop. Monitoring keeps running while a
    large export builds.
- **Security:** the endpoint is a GET under `/api`, so the existing Host checks apply. It
  writes nothing.
- **Bundle:** the form is lazy-loaded, like the other dialogs. The main JS stays under its
  127 kB gzip limit.

## Non-goals

- Scheduled or automatic exports. The operator chose a one-off button over a daily archive.
- Filtering by device. Excel does that.
- Storing ping or HTTP check results, which are not recorded today.
- Formats other than CSV in a ZIP, such as Excel workbooks or JSON.

## Approaches considered

- **A. One ZIP of CSV files from a new server endpoint (chosen).** It works in Excel, keeps
  each log's own columns, and handles large traffic data because the server builds and
  compresses it.
- **B. One combined CSV.** The logs have different columns, so it would be a wide, mostly
  empty sheet that is hard to read.
- **C. The browser calling the existing endpoints and zipping the results.** It would need
  a ZIP library in the browser, would hold everything in memory, and has no endpoint for
  events or status history anyway.

## Left to the builder

- **Endpoint shape:** for example `GET /api/export.zip?start=&end=&include=events,status,...`.
- **Where the form sits:** a dialog or popover, matching the existing UI.
- **Download method:** a plain link, as the per-switch export uses. The browser's own
  download indicator shows progress.
- **Code reuse:** how the interface CSV code is shared, as long as the columns stay identical.
