# Master Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** an **Export all** button that downloads one ZIP of CSV files: events, status
history, interface changes, interface traffic and devices, plus a README.

**Architecture:**
- **Repository readers:** new readers return events and status history for a period, in
  chunks.
- **ExportService:** a new `ExportService` writes the chosen CSV files and `README.txt` into
  a ZIP. It reuses `InterfaceService` for the interface rows.
- **Endpoint:** `GET /api/export.zip` builds the ZIP in a temporary file, sends it, and
  deletes the file afterwards.
- **Web:** a lazy-loaded dialog in the top bar builds the download link.

**Tech Stack:** Python 3.12+, FastAPI, SQLAlchemy 2.1 (SQLite), stdlib `zipfile`/`csv`/`tempfile`, pytest · React 19, TypeScript strict, Vitest + Testing Library, shadcn/ui.

**Spec:** `docs/superpowers/specs/2026-12-18-master-export-design.md`

## Global Constraints

- **Files and columns** (headers exactly as listed):
  - `events.csv`: `time_local, time_utc, device, severity, kind, status, previous_status,
    message, acknowledged`
  - `status-history.csv`: `time_local, time_utc, device, status`, ordered by device, then
    time
  - `interface-changes.csv` / `interface-traffic.csv`: exactly `CHANGES_COLUMNS` /
    `TRAFFIC_COLUMNS` from `app/services/interfaces.py`, for every device, ordered by
    device, then time
  - `devices.csv`: `name, host, kind, enabled, interval_s, fail_threshold, timeout_ms,
    liveness, liveness_port, snmp_version, snmp_port, snmp_user, snmp_auth_proto,
    snmp_priv_proto, snmp_secrets, url, notes, checks, created_utc`
    - `snmp_secrets` is `set` or `not set`.
    - `checks` lists the enabled check types joined with `; `.
    - All devices are listed; the period does not apply.
  - `README.txt` is always included.
- **CSV format:**
  - UTF-8 with BOM (`CSV_BOM`).
  - `time_local` is in the server's time zone and `time_utc` ends in `Z`, both via `_times`.
  - Every text cell goes through `csv_safe`.
- **ZIP name:** `netpulse-export-<start>-<end>.zip`, with UTC stamps `YYYYMMDD-HHMM`.
- **Include keys:** `events`, `status`, `changes`, `traffic`, `devices`. The web form ticks
  all of them except `traffic` by default.
- **Retention clamp:** each log is clamped to its own retention:
  - status history: 30 days (`RETENTION`);
  - interface changes: 90 days;
  - traffic: `traffic_days`;
  - events: no clamp.
- **Validation:** `start >= end`, or no include key, gives `422` with a plain message.
- **No secrets:** no SNMP community or keys, no HTTP auth secrets or header values.
- **Event loop:** DB reads go through the existing DB runner in chunks, so no session is held
  across awaits. ZIP writes of each chunk go through `asyncio.to_thread`.
- **Temporary file:** the ZIP is built in a temporary file, which is deleted after the
  response is sent and on any build error.
- **Bundle:** main JS stays at or under 127 kB gzip, and the dialog is lazy-loaded. No new
  dependencies.
- **Attribution:** no AI attribution in code, commits or docs.

## Review Focus

1. **A period older than retention:** each file holds only what still exists, and
   `README.txt` states each retention. Owned by Task 2, test
   `test_traffic_clamped_to_retention`.
2. **A device deleted after its events were logged:** its events still export with `device`
   empty and the message intact. Owned by Task 2, test `test_event_of_deleted_device`.
3. **Device names or messages with `=`, commas, quotes or newlines:** they are quoted and
   neutralised, never treated as formulas. Owned by Task 2, test
   `test_cells_are_formula_safe`.
4. **More rows than one read chunk:** every row arrives exactly once and in order. Owned by
   Task 2, test `test_rows_span_chunks`, using `export_chunk=2`.
5. **The temporary ZIP:** it is gone after a normal download and after a failed build.
   Owned by Task 3, test `test_temp_file_removed`.

---

### Task 1: Period readers for events and status history

**Files:**
- Modify: `backend/app/infra/repositories.py`
- Test: `backend/tests/infra/test_repositories.py`, `backend/tests/infra/test_history_repo.py`

**Interfaces:**
- Produces:
  - `EventRepository.page(start: datetime, end: datetime, after_id: int, limit: int) -> list[dict]`:
    events with `start <= ts < end` and `id > after_id`, ordered by `id`, at most `limit`.
    Each dict has `id, ts (aware UTC), device_id, severity, kind, message, status,
    previous_status, acknowledged`.
  - `StatusHistoryRepository.page(start: datetime, end: datetime, after: tuple[int, datetime, int] | None, limit: int) -> list[dict]`:
    rows with `start <= ts < end`, ordered by `(device_id, ts, id)`, strictly after the
    `after` key, at most `limit`. Each dict has `id, device_id, ts (aware UTC), status`.
- Keyset paging means every call is a short session.

- [ ] **Step 1: Write failing tests:**
  - `test_event_page_window_and_paging`: insert events at t0, t1 and t2. Check that
    `page(t0, t2, 0, 1)` returns `[t0]`, and that paging on with the last id returns
    `[t1]`, then `[]`. The event at `t2` is excluded, because the end is exclusive.
  - `test_history_page_orders_by_device_then_time`: rows for devices 2 and 1, interleaved in
    time. Paging with `limit=1` yields device 1's rows in time order, then device 2's.
- [ ] **Step 2:** Run `cd backend && .venv/bin/pytest tests/infra -k "page" -v`. Expected:
  FAIL (no attribute `page`).
- [ ] **Step 3:** Implement both `page` methods. Use the existing naive-UTC conversion helpers
  for comparisons and return aware UTC. The history keyset uses
  `tuple_(device_id, ts, id) > after`.
- [ ] **Step 4:** Run the same command. Expected: PASS. Then run the full
  `.venv/bin/pytest -q`. Expected: all pass.
- [ ] **Step 5:** Commit `feat: period readers for events and status history`.

### Task 2: ExportService writes the ZIP

**Files:**
- Create: `backend/app/services/export.py`
- Modify: `backend/app/services/interfaces.py`, to expose reusable pieces without changing
  current output
- Modify: `backend/app/main.py`, adding `export_service` to the `Container` and building it
  in `_build_container`
- Test: `backend/tests/services/test_export.py`

**Interfaces:**
- Consumes: Task 1's `page` methods; `DeviceRepository.list()` and `secret_flags(row)`;
  `CheckRepository.list_for_device(id)`; and these from `app/services/interfaces.py`:
  `CSV_BOM`, `CHANGES_COLUMNS`, `TRAFFIC_COLUMNS`, `_line`, `_times` and `csv_safe`.
- Produces, in `app/services/interfaces.py`:
  - `InterfaceService.retention(what: ExportKind) -> timedelta`.
  - `InterfaceService.lines(device_id: int, device_name: str, what: ExportKind, start: datetime, end: datetime) -> AsyncIterator[str]`:
    data lines only, with no BOM and no header.
  - `_rows` and `export` use these, so the per-switch CSV is byte-for-byte unchanged.
- Produces, in `app/services/export.py`:
  - `Part = Literal["events", "status", "changes", "traffic", "devices"]` and
    `PARTS: tuple[Part, ...]` in that order.
  - `class ExportService.__init__(self, events: EventRepository, history: StatusHistoryRepository, devices: DeviceRepository, checks: CheckRepository, interfaces: InterfaceService, run: RunDb, history_retention: timedelta, tz: tzinfo | None = None, clock = lambda: datetime.now(UTC), export_chunk: int = 2000)`.
  - `def filename(self, start: datetime, end: datetime) -> str`.
  - `async def write_zip(self, out: BinaryIO, start: datetime, end: datetime, include: set[Part]) -> dict[str, int]`:
    writes the ZIP (`ZIP_DEFLATED`) and returns the row count per CSV file name.

- [ ] **Step 1: Write failing tests.** The fixture builds the service on a temporary DB with
  seeded rows; open the result with `zipfile.ZipFile(io.BytesIO(...))`.
  - `test_zip_holds_chosen_files_and_readme`: `include={"events","devices"}` gives exactly
    `{"events.csv","devices.csv","README.txt"}`.
  - `test_headers_and_bom`: each CSV starts with `"\ufeff"` plus its header from Global
    Constraints.
  - `test_interface_files_match_per_switch_export`: for one device, the rows of
    `interface-changes.csv` equal the data rows of `InterfaceService.export(...)` for the
    same window.
  - `test_devices_csv_has_no_secrets`: with an SNMP v2c device whose community is
    `"s3cret"`, and an HTTP check with a token, `"s3cret"` and the token appear nowhere in
    the ZIP. The device row has `snmp_secrets == "set"`.
  - `test_traffic_clamped_to_retention`: with `traffic_days=14`, a 90-day period returns
    no sample older than 14 days. `README.txt` contains `"traffic: 14 days"`,
    `"status history: 30 days"`, `"interface changes: 90 days"` and
    `"events: until cleared"`.
  - `test_event_of_deleted_device`: an event for a device that is then deleted exports with
    `device == ""` and its original message.
  - `test_cells_are_formula_safe`: a device named `=HYPERLINK("x")` and an event message
    `a,"b"\nc` read back via `csv.reader` as `csv_safe` of each value.
  - `test_rows_span_chunks`: with `export_chunk=2` and 5 events plus 5 history rows, all 5
    of each appear once, in order.
  - `test_counts_and_readme_rows`: the returned dict holds each file's row count, and
    `README.txt` lists the same counts and the requested period.
  - `test_filename`: `filename(2026-12-01T00:00Z, 2026-12-18T14:05Z)` returns
    `"netpulse-export-20261201-0000-20261218-1405.zip"`.
- [ ] **Step 2:** Run `.venv/bin/pytest tests/services/test_export.py -v`. Expected: FAIL
  (module not found).
- [ ] **Step 3:** Implement as described in the spec.
  - Write each file through `zf.open(name, "w")`.
  - Encode each chunk of lines and write it with `await asyncio.to_thread(fh.write, data)`.
  - Map event and history `device_id` to a name with one `devices.list()` read up front.
    A missing id gives an empty name.
  - For the interface files, loop over devices in name order and call
    `interfaces.lines(...)` with that file's clamped start.
  - `README.txt` is plain text, with these sections in order:
    - the period, in local and UTC;
    - the generation time;
    - the time zone name;
    - retention lines exactly as tested;
    - a note that a longer period only holds what still exists;
    - files with their row counts;
    - one column line per file.
- [ ] **Step 4:** Run the same test file, then `.venv/bin/pytest -q`. Expected: all pass,
  and the existing interface export tests are unchanged.
- [ ] **Step 5:** Commit `feat: master export service writes all logs to a ZIP`.

### Task 3: `GET /api/export.zip`

**Files:**
- Modify: `backend/app/api/routes.py`
- Test: `backend/tests/api/test_export_api.py`

**Interfaces:**
- Consumes: `ExportService.filename`, `ExportService.write_zip`, `PARTS`.
- Produces: `GET /api/export.zip`:
  - **Query:** `start`, `end` (ISO datetimes; naive is read as UTC via `_utc`) and
    `include`, repeatable, each one of `PARTS`.
  - **Response:** `application/zip` with
    `Content-Disposition: attachment; filename="<filename>"`.

- [ ] **Step 1: Write failing tests**, following `tests/api/test_interfaces_api.py`:
  - `test_export_zip_download`: returns 200, the content type is `application/zip`, the
    filename matches, and the body opens as a ZIP containing `README.txt`.
  - `test_export_needs_a_part`: no `include` gives 422.
  - `test_export_bad_range`: `start >= end` gives 422, with detail
    `"start must be before end"`.
  - `test_export_unknown_part`: `include=passwords` gives 422.
  - `test_temp_file_removed`:
    - Monkeypatch `tempfile` to record the paths it creates. After one normal download,
      none of them exist.
    - Then monkeypatch `write_zip` to raise. The request returns 500 and the temporary path
      is gone.
  - `test_export_rejects_foreign_host`: `Host: evil.example` gives 400. This proves the
    guard covers the route.
- [ ] **Step 2:** Run `.venv/bin/pytest tests/api/test_export_api.py -v`. Expected: FAIL
  (404).
- [ ] **Step 3:** Implement the route.
  - Use `tempfile.NamedTemporaryFile(suffix=".zip", delete=False)`.
  - Call `await write_zip(f, ...)` inside `try`; on exception, unlink the file and re-raise.
  - Return `FileResponse(path, media_type="application/zip", filename=...,
    background=BackgroundTask(os.unlink, path))`.
  - Register the route before any `/{...}` catch-alls.
- [ ] **Step 4:** Run the same test file, then `.venv/bin/pytest -q`. Expected: all pass.
- [ ] **Step 5:** Commit `feat: GET /api/export.zip`.

### Task 4: Export all dialog, README and a check in the app

**Files:**
- Create: `web/src/features/exportAll.ts`, `web/src/components/ExportAllDialog.tsx`
- Modify: `web/src/components/LazyDialogs.tsx`, `web/src/components/TopBar.tsx`, `README.md`
- Test: `web/src/features/exportAll.test.ts`, `web/src/components/ExportAllDialog.test.tsx`,
  `web/src/components/TopBar.test.tsx`

**Interfaces:**
- Consumes: Task 3's endpoint.
- Produces:
  - `export type Part = "events" | "status" | "changes" | "traffic" | "devices"`.
  - `exportAllUrl(start: Date, end: Date, parts: Part[]): string`, which returns
    `/api/export.zip?start=…&end=…&include=…` with ISO times, in the order given.
  - `ExportAllDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void })`,
    the default export, lazy-loaded via `LazyDialogs`. Its loader is added to
    `preloadDialogs`.

- [ ] **Step 1: Write failing tests:**
  - `exportAllUrl`: given dates and `["events","devices"]`, it returns exactly
    `/api/export.zip?start=2026-12-01T00%3A00%3A00.000Z&end=…&include=events&include=devices`.
  - **Dialog defaults:**
    - Period radios read "Last 24 hours", "Last 7 days", "Last 30 days", "Last 90 days" and
      "Custom", with 24 hours selected.
    - Every checkbox is ticked except "Interface traffic".
    - Next to traffic, the size note "Large: about 3 MB per busy port for 14 days" is
      shown.
    - The download link is an `<a>` with the `download` attribute, labelled "Download ZIP",
      whose `href` equals `exportAllUrl(...)` for the current choices. Use fake timers for
      "now".
  - **Dialog guards:** unticking every box disables the link (`aria-disabled="true"` and no
    `href`). In "Custom", from ≥ to disables it and shows "From must be before To".
  - **TopBar:** an "Export all" button opens the dialog. Mock `LazyDialogs`.
- [ ] **Step 2:** Run `cd web && npx vitest run src/features/exportAll.test.ts src/components/ExportAllDialog.test.tsx src/components/TopBar.test.tsx`.
  Expected: FAIL.
- [ ] **Step 3:** Implement, styling it like `ExportInterfaces.tsx`:
  - the radio pattern;
  - `datetime-local` inputs for Custom;
  - a link styled with `buttonVariants`;
  - the existing `Dialog` component.

  The "Export all" button uses the `Download` icon from lucide-react and sits before
  "Add device".
- [ ] **Step 4:** Run the same tests, then `npm test`, `npm run typecheck`, `npm run lint`
  and `npm run build`. Expected: all pass, and the main `index-*.js` gzip is ≤ 127 kB.
  Report it.
- [ ] **Step 5: README.** Under "Using it", add a short "Export all" paragraph: what the ZIP
  holds, the traffic size note, and that secrets are never included. Under "Data, backup
  and reset", add one line pointing to it.
- [ ] **Step 6: Browser check** on a free port from `~/.claude/bin/docker-ports free 8771 1`,
  never 8765 or 8770:
  - Start the app with a fresh `NETPULSE_DATA_DIR` in the scratchpad and add one device.
  - Open Export all and download with the defaults.
  - Confirm the ZIP opens and holds `events.csv`, `status-history.csv`,
    `interface-changes.csv`, `devices.csv` and `README.txt`.
  - Stop the server you started and delete the scratch data.
- [ ] **Step 7:** Commit `feat: Export all dialog` and `docs: master export in the README`.
