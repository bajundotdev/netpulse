# Interface Table and Traffic Log Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the interfaces comma list with a per-interface table, record every interface change and
per-minute traffic/errors, and export both to CSV.

**Architecture:** The 5 s interfaces check reads all interfaces plus admin status; a bus subscriber
(`InterfaceRecorder`) turns its results into persisted state and change rows. A separate once-a-minute
`TrafficSampler` per SNMP device reads IF-MIB counters, computes rates once (pure domain function) and
hands rows to the recorder. Four GET endpoints serve the table, changes, samples and a streamed CSV; the
web adds an `InterfacesSection` inside the lazily loaded device dialog.

**Tech Stack:** FastAPI, SQLAlchemy 2 + SQLite, pysnmp (existing `PysnmpClient`), pytest; React 19,
TypeScript 7 strict, Tailwind 4, shadcn/ui, Vitest 5, Oxlint.

**Spec:** `docs/superpowers/specs/2026-12-18-interface-table-and-traffic-log-design.md`

**Branch:** `feat/interface-table-and-traffic-log` from `main`. Commit messages carry no AI attribution.

## Global Constraints

- Change log retention 90 days; traffic samples 14 days by default, `NETPULSE_TRAFFIC_DAYS` (1–365).
- Statuses shown: Up, Down, Disabled (admin down), and the switch's other words (testing, dormant, …).
- CSV: UTF-8 with BOM, comma separated, header row; `time_local` = `YYYY-MM-DD HH:MM:SS` in the admin
  PC's time zone, `time_utc` = ISO 8601 with `Z`; text starting with `=`, `+`, `-`, `@`, tab or CR is
  prefixed with `'`.
- Changes CSV columns: `time_local, time_utc, device, interface, description, if_index, from_status, to_status, duration_in_previous_s, note`
- Traffic CSV columns: `time_local, time_utc, device, interface, description, if_index, status, in_bps, out_bps, in_util_pct, out_util_pct, in_errors, out_errors, in_discards, out_discards, speed_bps`
- Restart note text: `changed while NetPulse was stopped`.
- Skip a minute when: no previous read; sysUpTime went backwards; a 64-bit delta is negative; elapsed > 150 s.
- Idle rows not stored: down in this and the previous read and all deltas zero.
- Watched interfaces (`if_indexes`) still alone decide the check's ok/reason and alerts.
- 50 devices at 5 s under 5 % CPU (`scripts/perf_check.py`); main JS ≤ 127 kB gzip; no chart library.
- New tables via `Base.metadata.create_all` (existing databases upgrade in place); timestamps stored
  naive UTC, returned aware UTC (as `StatusHistoryRepository` does).
- Plan call (not in spec): the interfaces check walks **all** interfaces every cycle (3 columns, GETBULK
  25 rows per round trip) so the table and the change log cover every port even when only some are
  watched.

## Review Focus

1. **Switch reboots between two samples** → no row for that minute, never a multi-Gb/s spike (Task 2 test).
2. **Device unreachable for 3+ minutes, then back** → a gap in chart and CSV, not one smeared rate (Task 2 test).
3. **Descriptions with commas, quotes, accents or a leading `=`** → the CSV opens in Excel with one
   field per column and no formula (Task 7 test).
4. **NetPulse restarted while a port changed, and restarted with no change** → one change with the note,
   then no duplicate (Task 4 test).
5. **Device deleted while its sampler runs, or export asked for it** → sampler stops, rows gone (cascade),
   API answers 404 (Tasks 5 and 7 tests).

---

### Task 1: Interfaces check reads every interface and its admin status

**Files:**
- Modify: `backend/app/monitoring/checkers/snmp.py`
- Test: `backend/tests/monitoring/test_snmp_checkers.py`

**Interfaces:**
- Produces: `IF_ADMIN_STATUS = "1.3.6.1.2.1.2.2.1.7"`; `SnmpIfChecker.check()` result `value:
  dict[int, {"name": str, "status": str, "admin": str}]` for **every** interface; `status == "disabled"`
  when admin is down (2); `ok`/`reason` computed from watched indexes only (unchanged meaning).

- [ ] **Step 1: Write the failing tests**

```python
async def test_if_checker_marks_admin_down_as_disabled(): ...
    # walk returns descr {1:"Gi1/0/1",2:"Gi1/0/2"}, oper {1:1,2:2}, admin {1:1,2:2}
    # assert result.value[2] == {"name": "Gi1/0/2", "status": "disabled", "admin": "down"}
    # assert result.value[1]["status"] == "up"

async def test_if_checker_reports_all_interfaces_but_judges_only_watched(): ...
    # if_indexes=[1]; interface 2 down → result.ok is True, 2 in result.value
    # interface 1 down → result.ok is False, result.reason == "Gi1/0/1 down"
```

- [ ] **Step 2: Run** `cd backend && .venv/bin/pytest tests/monitoring/test_snmp_checkers.py -v` — expect the two new tests to FAIL.
- [ ] **Step 3: Implement** — `_fetch` always walks ifDescr, ifOperStatus and ifAdminStatus with
  `asyncio.gather`; admin map `{1: "up", 2: "down", 3: "testing"}`. Update existing tests that relied on
  the GET-only watched path.
- [ ] **Step 4: Run** the file — PASS; then `.venv/bin/pytest -q` — all pass (detector messages now say `disabled` where applicable).
- [ ] **Step 5: Commit** `feat: interfaces check reads all interfaces and admin status`

### Task 2: Pure interface logic (change diff, rates, CSV guard)

**Files:**
- Create: `backend/app/domain/interfaces.py`
- Test: `backend/tests/domain/test_interfaces.py`

**Interfaces:**
- Produces (all frozen dataclasses / pure functions):
  - `IfState(name: str, status: str, since: datetime)`
  - `IfChange(if_index: int, name: str, ts: datetime, from_status: str, to_status: str, duration_prev_s: float | None, note: str | None)`
  - `RESTART_NOTE = "changed while NetPulse was stopped"`
  - `diff_states(prev: dict[int, IfState], observed: dict[int, tuple[str, str]], now: datetime, restored: bool) -> tuple[dict[int, IfState], list[IfChange]]`
    — `observed` is index → (name, status); new index: state with `since=now`, no change; same status:
    keep `since`; different: change with `duration_prev_s = (now - prev.since).total_seconds()`, and
    `note=RESTART_NOTE` when `restored` (first observation after a restart).
  - `CounterRead(ts: datetime, uptime_ticks: int, rows: dict[int, IfCounters])`
  - `IfCounters(status: str, in_octets: int, out_octets: int, hc: bool, in_err: int, out_err: int, in_disc: int, out_disc: int, speed_bps: int | None)`
  - `IfSample(if_index: int, ts: datetime, status: str, in_bps: float, out_bps: float, in_err: int, out_err: int, in_disc: int, out_disc: int, speed_bps: int | None)` with `util_pct(bps) -> float | None`
  - `rates(prev: CounterRead | None, cur: CounterRead) -> list[IfSample]` — `ts` = `cur.ts` floored to the minute.
  - `csv_safe(text: str | None) -> str`

- [ ] **Step 1: Write the failing tests** (names and assertions):

```python
def test_diff_new_interface_has_no_change(): ...            # changes == [], state.since == now
def test_diff_change_carries_duration(): ...                # since 10:00, now 10:05 → duration_prev_s == 300.0, note None
def test_diff_after_restart_notes_it(): ...                 # restored=True → note == "changed while NetPulse was stopped"
def test_diff_after_restart_without_change_is_silent(): ... # restored=True, same status → []
def test_rates_basic(): ...       # 60 s apart, in +7_500_000 octets → in_bps == 1_000_000.0; err delta 3 → in_err == 3
def test_rates_no_previous(): ... # rates(None, cur) == []
def test_rates_skip_on_reboot(): ...          # cur.uptime_ticks < prev.uptime_ticks → []
def test_rates_skip_negative_hc_delta(): ...  # hc=True and in_octets decreased → that interface absent
def test_rates_skip_long_gap(): ...           # 151 s apart → []
def test_rates_32bit_wrap(): ...              # hc=False, prev 2**32-1000, cur 500, speed 1e9 → in_bps == (1500*8)/60
def test_rates_32bit_wrap_implausible(): ...  # wrapped rate > speed → interface absent
def test_rates_idle_down_rows_skipped(): ...  # status down in both, all deltas 0 → absent
def test_util_pct(): ...                      # 500 Mb/s on 1 Gb/s → 50.0; speed None or 0 → None
def test_csv_safe(): ...                      # "=1+1" → "'=1+1"; "-x" → "'-x"; "Server A" unchanged; None → ""
```

- [ ] **Step 2: Run** `.venv/bin/pytest tests/domain/test_interfaces.py -v` — FAIL (module missing).
- [ ] **Step 3: Implement** in `app/domain/interfaces.py` (no I/O, no SQLAlchemy). Elapsed = `(cur.ts - prev.ts).total_seconds()`; bps = delta × 8 / elapsed.
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `feat: pure interface change and traffic rate logic`

### Task 3: Storage — tables, repository, retention

**Files:**
- Modify: `backend/app/infra/db.py` (three models), `backend/app/config.py`, `backend/app/main.py` (`_prune`), `README.md` (settings table row)
- Create: `backend/app/infra/interface_repo.py`
- Test: `backend/tests/infra/test_interface_repo.py`, `backend/tests/test_config.py` (create if absent; else add to the existing config tests)

**Interfaces:**
- Consumes: `IfState`, `IfChange`, `IfSample` (Task 2).
- Produces:
  - Models `InterfaceRow` (`interfaces`: device_id FK cascade, if_index, name, alias, speed_bps, status, status_since, updated_at; unique (device_id, if_index)), `InterfaceChangeRow` (`interface_changes`: id, device_id FK cascade, if_index, name, ts, from_status, to_status, duration_prev_s, note; index (device_id, ts)), `InterfaceSampleRow` (`interface_samples`: device_id FK cascade, if_index, ts, status, in_bps, out_bps, in_err, out_err, in_disc, out_disc, speed_bps; unique (device_id, if_index, ts); index (device_id, ts)).
  - `InterfaceRepository(session_factory)` with:
    - `load_states() -> dict[int, dict[int, IfState]]`
    - `save_states(device_id: int, states: dict[int, IfState], now: datetime) -> None`
    - `add_changes(device_id: int, changes: list[IfChange]) -> None`
    - `add_samples(device_id: int, samples: list[IfSample], meta: dict[int, tuple[str, str | None, int | None]]) -> None` — inserts, ignoring duplicates on the unique key (keep first); updates `name`, `alias`, `speed_bps` from `meta` (index → (name, alias, speed)).
    - `current(device_id: int) -> list[dict]` — one dict per interface: if_index, name, alias, speed_bps, status, status_since, plus the newest sample's in_bps, out_bps, in_err, out_err, in_disc, out_disc (None when no sample).
    - `changes(device_id: int, if_indexes: list[int] | None, start: datetime, end: datetime) -> list[dict]` newest first
    - `iter_samples(device_id: int, if_indexes: list[int] | None, start: datetime, end: datetime, chunk: int = 5000) -> Iterator[dict]` oldest first, fetched in chunks
    - `prune(changes_before: datetime, samples_before: datetime) -> None`
  - `Settings.traffic_days: int = 14`, from `NETPULSE_TRAFFIC_DAYS`; non-integer or outside 1–365 → 14 with a logged warning.
  - `CHANGES_RETENTION = timedelta(days=90)` in `main.py`; `_prune` also calls `InterfaceRepository.prune`.

- [ ] **Step 1: Write the failing tests:** `test_states_round_trip`, `test_changes_filtered_by_index_and_range_newest_first`, `test_samples_duplicate_minute_keeps_first`, `test_current_includes_latest_sample`, `test_prune_removes_old_rows_only`, `test_rows_cascade_with_device_delete`, `test_existing_database_gains_tables` (open a db created without them, then `make_session_factory` → tables exist, devices kept), `test_traffic_days_env` (`"30"` → 30; `"0"`, `"abc"`, `"999"` → 14).
- [ ] **Step 2: Run** `.venv/bin/pytest tests/infra/test_interface_repo.py tests/test_config.py -v` — FAIL.
- [ ] **Step 3: Implement** models, repository (pattern of `StatusHistoryRepository`: `_naive_utc` in, aware UTC out), settings, prune; add the `NETPULSE_TRAFFIC_DAYS` row to the README settings table (`14` | days of per-minute interface traffic to keep, 1–365).
- [ ] **Step 4: Run** the two files, then `.venv/bin/pytest -q` — PASS.
- [ ] **Step 5: Commit** `feat: interface state, change and traffic tables with retention`

### Task 4: InterfaceRecorder — change log from the 5 s check

**Files:**
- Create: `backend/app/services/interfaces.py`
- Modify: `backend/app/main.py` (container field `interfaces: InterfaceService`, subscribe recorder to `"result"`, `await recorder.load()` in lifespan before the monitor starts)
- Test: `backend/tests/services/test_interface_recorder.py`

**Interfaces:**
- Consumes: `diff_states` (Task 2), `InterfaceRepository` (Task 3), `DbRunner`.
- Produces: `InterfaceRecorder(repo, db, clock)` with `async load() -> None`, `async handle(payload: dict) -> None` (bus `"result"` handler; acts only on results with `type == "snmp_if"` and a dict `value`; failed reads are ignored), `async record_samples(device_id: int, samples: list[IfSample], meta: dict) -> None`. `restored=True` is passed for a device's first observation after `load()` found stored states for it.

- [ ] **Step 1: Write the failing tests:** `test_first_result_saves_states_without_changes`, `test_status_change_writes_change_and_state`, `test_restart_with_changed_port_records_note`, `test_restart_without_change_records_nothing`, `test_failed_interfaces_result_is_ignored`, `test_other_check_types_ignored`.
- [ ] **Step 2: Run** `.venv/bin/pytest tests/services/test_interface_recorder.py -v` — FAIL.
- [ ] **Step 3: Implement**; keep per-device states in memory, persist with `db(repo.save_states, …)` and `db(repo.add_changes, …)` only when something changed or on first sight.
- [ ] **Step 4: Run** — PASS; full suite PASS.
- [ ] **Step 5: Commit** `feat: record interface changes from the interfaces check`

### Task 5: TrafficSampler — once a minute per SNMP device

**Files:**
- Create: `backend/app/monitoring/traffic.py`
- Modify: `backend/app/monitoring/monitor.py` (optional `sampler` parameter; `upsert`, `remove`, `stop` delegate), `backend/app/main.py` (build sampler with the shared `PysnmpClient`, sink = `recorder.record_samples`)
- Test: `backend/tests/monitoring/test_traffic_sampler.py`

**Interfaces:**
- Consumes: `CounterRead`, `IfCounters`, `rates` (Task 2); `SnmpClient.walk/get`; `InterfaceRecorder.record_samples` (Task 4).
- Produces: `TrafficSampler(client: SnmpClient, sink: Callable[[int, list[IfSample], dict], Awaitable[None]], resolver, clock, interval_s: float = 60.0, stagger_s: float = 30.0)` with `async upsert(device: DeviceConfig)`, `async remove(device_id: int)`, `async stop()`, and `async sample_once(device: DeviceConfig, host: str) -> None` (one read + sink; used by tests). OIDs as constants: `IF_NAME 1.3.6.1.2.1.31.1.1.1.1`, `IF_ALIAS …31.1.1.1.18`, `IF_HIGH_SPEED …31.1.1.1.15`, `IF_HC_IN …31.1.1.1.6`, `IF_HC_OUT …31.1.1.1.10`, `IF_IN …2.2.1.10`, `IF_OUT …2.2.1.16`, `IF_IN_DISC …2.2.1.13`, `IF_IN_ERR …2.2.1.14`, `IF_OUT_DISC …2.2.1.19`, `IF_OUT_ERR …2.2.1.20`, `SYS_UPTIME 1.3.6.1.2.1.1.3.0`, plus oper/admin status.
- A device is sampled when `enabled`, `snmp` set, and it has an enabled `snmp_if` check; otherwise `upsert` stops its task. SNMP errors are logged at debug and skipped (the 5 s check already reports reachability).

- [ ] **Step 1: Write the failing tests** with the existing `FakeSnmpClient` pattern: `test_two_samples_produce_rates`, `test_falls_back_to_32bit_when_hc_missing`, `test_snmp_error_skips_without_raising`, `test_device_without_if_check_is_not_sampled`, `test_remove_stops_task`, `test_monitor_upsert_and_remove_drive_sampler` (fake sampler records calls).
- [ ] **Step 2: Run** `.venv/bin/pytest tests/monitoring/test_traffic_sampler.py -v` — FAIL.
- [ ] **Step 3: Implement**; walks in parallel with `asyncio.gather`; keep the previous `CounterRead` per device; reset it on `upsert`.
- [ ] **Step 4: Run** — PASS; full suite PASS; `.venv/bin/python scripts/perf_check.py` stays under budget (add samplers for the 50 fake devices if the script builds its own monitor).
- [ ] **Step 5: Commit** `feat: per-minute interface traffic sampler`

### Task 6: API — table, changes, samples, CSV export

**Files:**
- Modify: `backend/app/schemas.py`, `backend/app/api/routes.py`, `backend/app/services/interfaces.py` (add `InterfaceService` query/export methods)
- Test: `backend/tests/api/test_interfaces_api.py`; then regenerate `web/src/api/schema.d.ts`

**Interfaces:**
- Consumes: `InterfaceRepository` (Task 3), device lookup via `DeviceService` (404 → `NotFoundError`).
- Produces (response models for `gen:api`): `InterfaceOut` (if_index, name, alias, speed_bps, status, status_since, in_bps, out_bps, in_err, out_err, in_disc, out_disc), `InterfaceChangeOut` (if_index, name, ts, from_status, to_status, duration_prev_s, note), `InterfaceSampleOut` (if_index, ts, status, in_bps, out_bps, in_err, out_err, in_disc, out_disc, speed_bps).
  - `GET /api/devices/{device_id}/interfaces` → `list[InterfaceOut]`
  - `GET /api/devices/{device_id}/interfaces/{if_index}/changes?range=1h|24h|7d|30d|90d` → `list[InterfaceChangeOut]`
  - `GET /api/devices/{device_id}/interfaces/{if_index}/samples?range=1h|24h|7d` → `list[InterfaceSampleOut]`
  - `GET /api/devices/{device_id}/interfaces/export.csv?what=changes|traffic&start=<iso>&end=<iso>&if_index=<n>` (repeatable) → `StreamingResponse`, `text/csv; charset=utf-8`, `Content-Disposition: attachment; filename="<device>-interfaces-<what>-<YYYYMMDD-HHMM>-<YYYYMMDD-HHMM>.csv"` (device name made filename-safe). `start >= end` → 422; window clamped to the retention for `what`.
  - `InterfaceService.export_rows(device, what, if_indexes, start, end, tz) -> Iterator[str]` yields BOM + header, then lines via `csv.writer`, text through `csv_safe`; `tz` defaults to the local zone (`datetime.now().astimezone().tzinfo`).

- [ ] **Step 1: Write the failing tests:** `test_interfaces_table`, `test_changes_and_samples_ranges`, `test_unknown_device_404` (all four endpoints), `test_export_changes_columns_and_bom`, `test_export_traffic_columns`, `test_export_guards_formula_and_quotes` (alias `=cmd|' /C calc'!A0` and `Uplink, "core"` round-trip through `csv.reader` as one guarded field each), `test_export_bad_range_422`, `test_export_filename_safe` (device `dc01/core` → no `/` in filename).
- [ ] **Step 2: Run** `.venv/bin/pytest tests/api/test_interfaces_api.py -v` — FAIL.
- [ ] **Step 3: Implement**; route the export before `/{if_index}` paths so `export.csv` is not parsed as an index.
- [ ] **Step 4: Run** — PASS; full suite PASS; `cd ../web && npm run gen:api` then `npm test` (staleness test) PASS.
- [ ] **Step 5: Commit** `feat: interface table, history and CSV export API`

### Task 7: Web — formatting helpers and API client

**Files:**
- Create: `web/src/features/interfaces.ts`, `web/src/features/interfaces.test.ts`
- Modify: `web/src/api/client.ts` (functions + `ApiEndpointChecks` entries), `web/src/types.ts` (re-export the three generated types)

**Interfaces:**
- Produces:
  - `formatBps(bps: number | null | undefined): string` — `"—"`, `"950 b/s"`, `"12.0 kb/s"`, `"12.0 Mb/s"`, `"1.20 Gb/s"`
  - `formatSpeed(bps: number | null | undefined): string` — `"1 Gb/s"`, `"10 Gb/s"`, `"100 Mb/s"`, `"—"`
  - `summarize(rows: {status: string}[]): string` — `"8 up · 19 down · 1 disabled"`; other statuses counted under their own word; zero groups omitted
  - `sinceText(since: string, now: number): string` — today: `"14:32 (3 h)"`; older: `"2 d 4 h"`
  - `filterInterfaces(rows, filter: "all" | "up" | "down" | "disabled", query: string)` — query matches name or alias, case-insensitive
  - `mergeLiveStatus(rows: InterfaceOut[], live: Record<string, {status: string}> | undefined)` — the newest 5 s check value overrides `status`
  - `exportUrl(deviceId: number, what: "changes" | "traffic", start: Date, end: Date, ifIndexes: number[]): string`
  - client: `listInterfaces(id)`, `interfaceChanges(id, ifIndex, range)`, `interfaceSamples(id, ifIndex, range)`
- [ ] **Step 1: Write the failing tests** for each helper with the exact strings above.
- [ ] **Step 2: Run** `cd web && npx vitest run src/features/interfaces.test.ts` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS; `npm run typecheck` clean.
- [ ] **Step 5: Commit** `feat: interface formatting helpers and API client`

### Task 8: Web — InterfacesSection table in the device dialog

**Files:**
- Create: `web/src/components/InterfacesSection.tsx`, `web/src/components/InterfacesSection.test.tsx`
- Modify: `web/src/components/DeviceDetail.tsx` (render the section when the device has an `snmp_if` check; ResultsTable Detail for `snmp_if` shows `summarize(...)` instead of the list)

**Interfaces:**
- Consumes: Task 7 helpers and client.
- Produces: `InterfacesSection({ device }: { device: LiveDevice })` — loads `listInterfaces` on mount and every 60 s while mounted; statuses from `mergeLiveStatus` with the live `snmp_if` result; columns Name, Description, Status, Speed, In, Out, Errors, Since; watched interfaces tagged "alert"; filter select + search box; header shows the summary.
- [ ] **Step 1: Write the failing tests:** renders rows with Up/Down/Disabled tones; summary text; filter and search narrow rows; live result overrides a stale status; watched tag shown; the check row's Detail shows the summary, not the comma list.
- [ ] **Step 2: Run** `npx vitest run src/components/InterfacesSection.test.tsx` — FAIL.
- [ ] **Step 3: Implement** with existing ui components (`Input`, `StatusBadge`, toggle or select); table scrolls inside the dialog.
- [ ] **Step 4: Run** — PASS; whole web suite PASS.
- [ ] **Step 5: Commit** `feat: interface table in the device dialog`

### Task 9: Web — row history, traffic chart and CSV export form

**Files:**
- Create: `web/src/components/InterfaceHistory.tsx`, `web/src/components/TrafficChart.tsx`, `web/src/components/ExportInterfaces.tsx`, tests beside each
- Modify: `web/src/components/InterfacesSection.tsx`

**Interfaces:**
- Produces: `InterfaceHistory({ deviceId, ifIndex })` (range 1h / 24h / 7d, default 24h; changes list newest first with time to the second, `from → to`, duration); `TrafficChart({ samples, range })` hand-drawn SVG with in/out lines, a bar row for errors+discards, gaps where minutes are missing, `role="img"` with an aria-label summarising peak in/out; `ExportInterfaces({ deviceId, selected })` form: what, range (24 h, 7 d, custom from–to), all or ticked interfaces → navigates to `exportUrl(...)`.
- [ ] **Step 1: Write the failing tests:** clicking a row expands it and loads changes and samples; chart breaks the line at a missing minute; aria-label text; export form builds the expected URL for 24 h and for custom from–to; custom with from ≥ to disables the button.
- [ ] **Step 2: Run** the three test files — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS; `npm run typecheck`, `npm run lint`, `npm run build`: main JS ≤ 127 kB gzip (these components live in the lazy DeviceDetail chunk).
- [ ] **Step 5: Commit** `feat: interface history, traffic chart and CSV export`

### Task 10: Whole-branch verification and docs

**Files:**
- Modify: `README.md` (Using it → interfaces table, history, export; Data, backup and reset → new tables and sizes)

- [ ] **Step 1:** Backend `.venv/bin/pytest -q`, web `npm test`, `npm run typecheck`, `npm run lint`, `npm run build` — all pass; record counts and gzip sizes.
- [ ] **Step 2:** Run the built app against the demo data with a fake SNMP agent or recorded walk (or on the Windows PC against the real switch): table matches `display interface brief`; shut a test port → Disabled + change row; after two minutes a traffic row exists; CSV opens in Excel with correct columns and local times.
- [ ] **Step 3:** README updates; commit `docs: interface table, traffic log and export`.
