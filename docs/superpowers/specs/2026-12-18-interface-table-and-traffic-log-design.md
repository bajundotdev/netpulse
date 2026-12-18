# Interface table, change log and per-minute traffic log — design

Date: 2026-12-18 · Status: draft for approval · Follows: 2026-11-12 TypeScript, Tailwind and HTTP checks

## Intent

On a real switch (a Comware-style stack with GigabitEthernet1/0/1–24, Ten-GigabitEthernet1/0/25–28 and
VLAN interfaces) the interfaces check shows one long comma list in the Detail column of the device
dialog. It is hard to see which ports are up, and nothing is kept for later.

Bajun wants to:

1. see each interface's state clearly;
2. have every change recorded with its exact time, kept apart from the event log;
3. have each interface's traffic and errors logged every minute;
4. export both to CSV for later analysis (Excel first).

Why: to look back at what a port did and when — a link that dropped, a port that flaps, an uplink that
was saturated or logging errors — without having watched it live.

## Goals

- An interface table in the device dialog: name, description, status (Up / Down / Disabled), speed,
  "down since …", last-minute traffic in/out and errors, with a status summary, filter and search.
- A per-interface view: every change (to the second) and a traffic chart for a chosen range.
- A change log per interface, kept 90 days, independent of the event log (clearing the log keeps it).
- A per-minute traffic log per interface: bits/s in and out, in/out errors, in/out discards,
  utilisation %, kept 14 days by default (configurable).
- CSV export of changes and of the per-minute log, by device, interface (optional) and time range.

## Non-goals

- NetFlow/sFlow, per-second rates, top talkers, cross-device traffic dashboards.
- Alerts on traffic or error thresholds (a later brick; today's alerts stay as they are).
- Other export formats (Prometheus, Grafana, JSON, PCAP). CSV only.
- Changing which interfaces raise alerts: "watched interfaces" keep deciding Degraded and alerts.

## Anti-goals

- Turning NetPulse into Zabbix/LibreNMS (risks R6/R7): no SNMP MIB browser, no graph builder.
- Loading the switches: no extra polling on the 5-second check beyond one column (admin status).
- A database that silently fills the disk: retention is enforced hourly and its size is predictable.

## Constraints

- Runs on the admin PC (Windows), SQLite, localhost only, no login (unchanged).
- SNMP v2c or v3 only (already true), so 64-bit counters (IF-MIB ifXTable) are available.
- CPU budget: 50 devices at 5 s under 5 % CPU must still hold.
- Main JS bundle cap: 127 kB gzip (108.25 kB today). The interface view goes in the lazily loaded
  device-detail chunk; no chart library (hand-drawn SVG, like ProblemsChart).
- Existing databases upgrade in place (new tables via `create_all`; no data loss).

## Approaches considered

| Approach | Trade-off | Verdict |
|---|---|---|
| **A. Separate once-a-minute sampler per device, apart from the 5 s check** | One more task per SNMP device; clean minute rates; switch load unchanged | **Chosen** |
| B. Read counters on every 5 s check and average into minutes | 12× the SNMP traffic for the same per-minute numbers | Rejected |
| C. Store raw counters, compute rates when viewing/exporting | Every reader must handle resets and wraps | Rejected |

Bajun left the how to the builder; A was stated as the call.

## Design

### What the person sees

Device dialog, Interfaces section (replaces the comma list; the check row's Detail becomes the
summary, e.g. `8 up · 19 down · 1 disabled`):

```
Interfaces            8 up · 19 down · 1 disabled     [All ▾] [search…]   [Export CSV]
Name                      Description    Status     Speed     In        Out      Errors  Since
GigabitEthernet1/0/2      Server A       ● Up       1 Gb/s    12 Mb/s   3 Mb/s   0       2 d 4 h
GigabitEthernet1/0/3      —              ● Down     —         —         —        —       14:32 (3 h)
Ten-GigabitEthernet1/0/26 Uplink core    ● Up       10 Gb/s   1.2 Gb/s  800 Mb/s 2       5 d
GigabitEthernet1/0/24     —              ○ Disabled —         —         —        —       —
```

- Status: Up (green), Down (red), Disabled (grey: admin down, shut on purpose), Unknown/other.
- Watched interfaces are marked (e.g. a small "alert" tag) so it is clear which ones raise alerts.
- In/Out/Errors are from the latest recorded minute; "—" when there is none.
- Sorting: by name order as the switch reports (ifIndex), status first optional via the filter.
- Live: status updates with each 5 s check (pushed as today). Traffic columns refresh once a minute
  while the dialog is open.

Click a row → it expands:

- **Changes**: list of changes, newest first: time (local, to the second), old → new, how long it was
  in the old state. Range follows the chart range.
- **Traffic**: SVG chart of in/out bits/s per minute for 1 h / 24 h / 7 d (default 24 h), errors and
  discards as a second small row of bars; gaps where no sample exists (device unreachable, counter
  reset, NetPulse stopped).

**Export CSV** opens a small form: what (Changes / Per-minute traffic), range (last 24 h, last 7 d,
or from–to date-times), interfaces (all, or the ones ticked in the table). Download starts as
`<device>-interfaces-changes-<from>-<to>.csv` or `...-traffic-...csv`.

### CSV columns

Both files: UTF-8 with BOM (so Excel opens it correctly), comma separated, header row, one row per item.

Changes:
`time_local, time_utc, device, interface, description, if_index, from_status, to_status, duration_in_previous_s, note`

Per-minute traffic:
`time_local, time_utc, device, interface, description, if_index, status, in_bps, out_bps, in_util_pct, out_util_pct, in_errors, out_errors, in_discards, out_discards, speed_bps`

- `time_local` = `YYYY-MM-DD HH:MM:SS` in the admin PC's time zone (Excel parses it); `time_utc` = ISO 8601 with `Z`.
- Errors/discards are counts within that minute.
- Text fields (names, descriptions come from the device) are guarded against formula injection: a
  value starting with `=`, `+`, `-`, `@`, tab or CR is prefixed with `'`.

### Data read from the switch (IF-MIB, standard OIDs)

5 s interfaces check (existing; one column added):
- ifDescr `1.3.6.1.2.1.2.2.1.2`, ifOperStatus `…2.2.1.8` (today), **+ ifAdminStatus `…2.2.1.7`**.

Once-a-minute sampler (new), one GETBULK walk per column:
- ifName `1.3.6.1.2.1.31.1.1.1.1`, ifAlias `…31.1.1.1.18`, ifHighSpeed `…31.1.1.1.15` (Mb/s)
- ifHCInOctets `…31.1.1.1.6`, ifHCOutOctets `…31.1.1.1.10`
  (fallback when absent: ifInOctets `…2.2.1.10`, ifOutOctets `…2.2.1.16`, 32-bit)
- ifInDiscards `…2.2.1.13`, ifInErrors `…2.2.1.14`, ifOutDiscards `…2.2.1.19`, ifOutErrors `…2.2.1.20`
- sysUpTime `1.3.6.1.2.1.1.3.0` (to detect a reboot between samples)

Display name: ifName when present, else ifDescr. Description: ifAlias.

### Rate calculation (once, at sampling time)

- rate = delta(counter) × 8 / elapsed seconds (octets → bits); counts = delta for errors/discards.
- Elapsed is measured between the two reads, not assumed 60 s.
- Skip the minute (no row, i.e. a gap) when: no previous sample; sysUpTime went backwards (reboot);
  any delta of a 64-bit counter is negative; elapsed > 150 s (a missed sample would smear a burst).
- 32-bit fallback: a negative delta is treated as one wrap (+2³²) only if the resulting rate is at
  most the interface speed; otherwise skip.
- Utilisation % = bps / (ifHighSpeed × 10⁶) × 100, empty when speed is 0 or unknown.
- Idle rows are not stored: an interface that is down in this sample and the previous one, with all
  deltas zero, produces no row (keeps the database small; 19 of 28 physical ports are down on the
  example switch).

### Which devices and interfaces are sampled

- A device is sampled when it is enabled and has an enabled `snmp_if` check (the interfaces check).
- All interfaces the switch reports are sampled, even when the check watches only some (watched still
  only controls alerts). *Builder's call — see "Calls made".*
- Paused or deleted device: its sampler stops; deleting a device deletes its rows (cascade).

### Change log

- Written from the 5 s check, at the same place the interface event is raised today (detectors),
  into its own table, with the previous status's start time so `duration_in_previous_s` is exact.
- The last known status per interface is persisted. On start, the first check compares against it:
  a change that happened while NetPulse was stopped is recorded with `note = "changed while NetPulse
  was stopped"`, time = when NetPulse saw it (or the switch's ifLastChange when that can be
  converted; builder may choose the first only).
- New statuses include `disabled` (admin down) so a deliberate shutdown is distinguishable.
- The event log keeps its existing interface lines; they now say `disabled` where the port was shut
  on purpose (same severity as `down`).
- Interfaces are keyed by ifIndex; the name is stored with each change, so a renumbered port after a
  switch firmware change still reads correctly in old records.

### Storage

New tables (SQLAlchemy models in `infra/db.py`, created by `create_all`):

- `interfaces` — device_id, if_index, name, alias, speed_bps, status, status_since, updated_at;
  unique (device_id, if_index). Current state for the table; also the persisted "last known".
- `interface_changes` — id, device_id, if_index, name, ts, from_status, to_status,
  duration_prev_s, note; index (device_id, ts).
- `interface_samples` — device_id, if_index, ts (minute start, UTC), status, in_bps, out_bps,
  in_err, out_err, in_disc, out_disc, speed_bps; index (device_id, ts) and unique
  (device_id, if_index, ts). Two samples in the same minute (e.g. after a restart): keep the first.

Retention, enforced by the existing hourly prune task:
- changes: 90 days;
- samples: 14 days by default, `NETPULSE_TRAFFIC_DAYS` (1–365) to change it (README settings table).

Size estimate: ~20 active interfaces × 1,440 minutes × 14 days ≈ 400 k rows ≈ 30–40 MB per switch.

### API (new)

- `GET /api/devices/{id}/interfaces` — current table rows incl. last-minute traffic.
- `GET /api/devices/{id}/interfaces/{if_index}/changes?from&to`
- `GET /api/devices/{id}/interfaces/{if_index}/samples?range=1h|24h|7d`
- `GET /api/devices/{id}/interfaces/export.csv?what=changes|traffic&from&to&if_index=…` (repeatable)
  — streamed, `Content-Disposition: attachment`.
- Pydantic response models so `npm run gen:api` types the frontend.
- GET only; existing Host/Origin guard applies. Range limit on export: up to the retention window.

### Where it lives in the code

- `monitoring/checkers/snmp.py`: SnmpIfChecker also reads ifAdminStatus; value per interface gets
  `admin` and the derived status `disabled`.
- `monitoring/traffic.py` (new): sampler loop per device + pure rate function (unit-tested).
- `domain/detectors.py`: interface changes also produce change records (or a sibling detector).
- `infra/repositories.py` + `services/interfaces.py` (new): writes, queries, CSV export.
- Monitor lifecycle: the sampler starts/stops with the device's loop (upsert/remove), staggered.
- Web: `components/InterfacesSection.tsx` (table, row expand, export form) used by DeviceDetail;
  `features/interfaces.ts` (pure formatting: bps, durations, summary) with tests.

## Testing

- Pure functions: rate maths (normal, reboot, wrap, negative delta, long gap, zero speed), idle-row
  skip, CSV escaping and columns, summary text.
- Checker: admin status → `disabled`.
- Change log: change, restart with persisted state, duration.
- API: endpoints, export headers and content, range validation, cascade on delete.
- Web: table renders statuses and summary, filter/search, row expand, export form builds the URL.
- Perf: `scripts/perf_check.py` with samplers running for 50 devices stays under budget.
- Real switch on the Windows PC: the table matches the switch's own `display interface brief`.

## Calls made (builder's, correctable)

1. Sample all interfaces, not only watched ones.
2. 14-day default traffic retention (configurable), 90 days for changes.
3. Idle down interfaces store no rows.
4. Admin-down shown as "Disabled"; it still alerts like "down" if that interface is watched.
5. CSV with BOM, local + UTC time columns, formula-injection guard.
6. No traffic/error alerts in this brick.

## Left to the builder

Exact component layout and copy, chart drawing details, SQL query shapes, sampler stagger, whether
ifLastChange is used for "since" on first sight.
