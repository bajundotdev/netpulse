# Third-party Status Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a device kind **Third-party service** that shows a vendor's own status (GitHub, Cloudflare, Zoom…) with the same statuses, alerts, history and event log as every other device.

**Architecture:**
- A pure module parses the vendor's `/api/v2/summary.json` and turns it into a verdict.
- A new liveness type, `status_page`, fetches that JSON through the existing `HttpClientPool` and returns the verdict as a `CheckResult`.
- The chosen parts are stored on the device row. A preview endpoint reads a page before it is saved.
- The web form gets presets and a parts picker; the card, row and Details window show incidents and maintenance.

**Tech Stack:** Python 3.12+, FastAPI, SQLAlchemy 2.1 (SQLite), httpx2, pytest · React 19, TypeScript strict, Vitest + Testing Library, shadcn/ui.

**Spec:** `docs/superpowers/specs/2026-12-18-third-party-status-design.md`

## Global Constraints

- **Names:** kind `thirdparty`, label `Third-party service`; liveness and `CheckType` value `status_page`; result label `Service status`.
- **Whole service** uses the page's `status.indicator`:

  | indicator | vendor's own words | NetPulse |
  |---|---|---|
  | `none`, `maintenance` | operational, under maintenance | Up |
  | `minor` | partially degraded | Degraded |
  | `major` | **partial** system outage | Degraded |
  | `critical` | major outage | Down |
  | anything else | – | Degraded |

- **Chosen parts** ignore the indicator; the worst chosen part wins: `operational`, `under_maintenance` → Up; `degraded_performance`, `partial_outage` → Degraded; `major_outage` → Down; any other word → Degraded; a chosen part the page no longer lists → Degraded.
- **Never Down because of us:** an unreachable, refused, slow, oversized or unreadable page is Degraded, with `unknown, couldn't reach status page (<why>)` or `unknown, couldn't read status page (<why>)`.
- **Maintenance** is shown as a grey chip and raises no alert or event. Only notices whose status is `in_progress` or `verifying` count.
- **Defaults:** interval 120 s, timeout 10000 ms, fail threshold 1 (the vendor has already confirmed the outage). Interval floor for this kind: 30 s.
- **Network:** every request goes through `HttpClientPool.get(True, True)`. The host name is never resolved locally first, because a proxy may be the only thing that can resolve it.
- **Vendor text is untrusted:** strip HTML tags, cut names at 200 and update text at 500 characters, keep only `http(s)` links, render as plain text.
- **No extra checks:** a third-party service has no ports, HTTP checks or SNMP, and an existing device cannot change to or from this kind.
- **Bundle:** main JS at or under 127 kB gzip. No new dependencies. New scrolling areas use `ref={attachScrollbars}`.
- **Attribution:** no AI attribution in code, commits or docs.

## Facts checked on 2026-12-19

- Read successfully: GitHub, Cloudflare, Atlassian, Zoom, Canva, Claude, Docker, Dropbox, Duo, OpenAI. Slack, GitLab and Webex do not serve this format.
- Cloudflare lists 479 parts and is often `minor` because of a few of them. Zoom and Duo repeat part names across groups, so the group name must be shown. Atlassian's page lists no parts.
- OpenAI and Docker send no `incidents` or `scheduled_maintenances` keys, and no `group` key on parts.
- The largest file seen is 194 kB; the existing 1 MB body cap is enough.

## Review Focus

1. Our own internet or proxy fails while a service is Up: it turns Degraded, never Down, including when the checker itself crashes or overruns (Task 2).
2. The address is pasted with a path, or is the JSON address itself: it is reduced to the site (Task 1).
3. A chosen part disappears from the vendor's page: Degraded and named, not silently Up (Task 1).
4. A device is paused or renamed while the vendor's page is unreachable: the save still works (Task 3).
5. The address changes while parts are still loading: the late answer is ignored (Task 5).

---

### Task 1: Read a status page and decide

**Files:**
- Create: `backend/app/domain/status_page.py`
- Test: `backend/tests/domain/test_status_page.py`

**Interfaces — Produces:**
```python
class NotAStatusPage(ValueError): ...

@dataclass(frozen=True)
class Part: id: str; name: str; group: str | None; status: str
@dataclass(frozen=True)
class Notice: name: str; status: str; update: str | None; updated_at: str | None; url: str | None; part_ids: frozenset[str]
@dataclass(frozen=True)
class StatusPage: name: str; indicator: str; description: str; parts: tuple[Part, ...]; incidents: tuple[Notice, ...]; maintenances: tuple[Notice, ...]
@dataclass(frozen=True)
class Verdict: level: Literal["up", "degraded", "down"]; reason: str | None; value: dict[str, Any]

def page_base(url: str) -> str
def parse_summary(doc: Any) -> StatusPage
def decide(page: StatusPage, picked: Sequence[Mapping[str, str]] = ()) -> Verdict   # picked: {"id", "name"}
```

- [ ] **Step 1: Write the failing tests.** Build documents with a `summary(**overrides)` helper shaped like the live feeds.
  - `test_page_base`: `https://www.githubstatus.com/`, `…/history?x=1` and `…/api/v2/summary.json` all give `https://www.githubstatus.com`; a port is kept.
  - `test_indicator_mapping` (parametrized): the Global Constraints table, including `"weird"` → `degraded`.
  - `test_part_mapping` (parametrized): every part status above, with an indicator of `critical` that must not matter.
  - `test_worst_chosen_part_wins`: Actions `major_outage` and Pages `operational` → `down`, reason `Actions major outage`.
  - `test_unchosen_parts_do_not_matter`: Pages `major_outage`, only Actions chosen → `up`, reason `None`.
  - `test_chosen_part_missing_from_page`: → `degraded`, reason `Actions is no longer listed`.
  - `test_reason_names_the_incident`: whole service, `minor`, description `Partially Degraded Service`, incident `WARP geolocation` → `Partially Degraded Service – WARP geolocation`.
  - `test_reason_lists_three_parts_then_counts`: five chosen parts degraded → three named, then `+2 more`.
  - `test_incidents_and_maintenance_filtered_to_chosen_parts`: a notice for another part is absent from `value`.
  - `test_scheduled_maintenance_is_not_current`: `scheduled` is dropped; `in_progress` and `verifying` are kept; the level stays `up`.
  - `test_missing_incident_and_group_keys`: an OpenAI-shaped document parses, with empty notices.
  - `test_groups_are_not_parts`: an entry with `group: true` is not a part, and its name is the `group` of its children.
  - `test_vendor_text_is_cleaned`: `<p>Fix &amp; <b>deploy</b></p>` → `Fix & deploy`; a 900-character body is cut to 500; a `javascript:` shortlink → `None`.
  - `test_not_a_status_page` (parametrized): `[]`, `{}`, `{"status": "ok"}`, `"text"` raise `NotAStatusPage`.

- [ ] **Step 2: Run** `cd backend && .venv/bin/python -m pytest tests/domain/test_status_page.py -q`. Expected: FAIL, module not found.

- [ ] **Step 3: Implement the module.** A document needs `page.name` and a string `status.indicator`; a malformed entry in any list is skipped, not fatal. The latest update is `incident_updates[0].body`. `value` is:
```python
{"reachable": True, "page_name": str, "description": str,
 "parts": [{"id", "name", "status"}],       # chosen parts; for the whole service the first 10 not operational
 "more_parts": int,                          # how many more were left out
 "incidents": [{"name", "status", "update", "updated_at", "url"}],     # at most 5
 "maintenances": [same shape]}                                          # at most 5
```

- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: read a vendor status page and decide its status`.

---

### Task 2: The status page check in the monitor

**Files:**
- Create: `backend/app/monitoring/checkers/status_page.py`
- Modify: `backend/app/domain/models.py`, `backend/app/domain/state.py`, `backend/app/monitoring/factory.py`, `backend/app/monitoring/monitor.py`, `backend/app/schemas.py` (`ResultOut` only)
- Test: `backend/tests/monitoring/test_status_page_checker.py`, `backend/tests/domain/test_state.py`, `backend/tests/monitoring/test_monitor.py`

**Interfaces:**
- Consumes: Task 1; `HttpClientPool`, `check_error_reason`, `_read_capped`, `USER_AGENT` from `checkers/http.py` (rename `_read_capped` to `read_capped`, since it is now shared).
- Produces:
```python
class StatusPageError(Exception): reason: str; reached: bool
async def fetch_status_page(pool: HttpClientPool, url: str, timeout_ms: int) -> StatusPage
class StatusPageChecker:  # __init__(url, parts, pool, clock=time.perf_counter); check(host, timeout_ms)
STATUS_LABEL = "Service status"
def unknown_result(error: StatusPageError) -> CheckResult
# models: CheckType.STATUS_PAGE = "status_page"; CheckResult.degraded: bool = False
#         DeviceConfig.status_parts: tuple[dict[str, str], ...] = ()
# schemas: ResultOut.degraded: bool = False
```

- [ ] **Step 1: Write the failing tests** (checker tests use `httpx2.MockTransport`).
  - Checker: the request goes to `https://www.githubstatus.com/api/v2/summary.json` with `User-Agent: NetPulse/1.0`.
  - Checker: `none` → `ok`, not `degraded`, latency set; `minor` → `ok` and `degraded`; `critical` → not `ok`.
  - Checker, parametrized: connect error, timeout, HTTP 404, 407 and 503, an HTML body, a body over 1 MB → `ok=True, degraded=True, latency_ms=None`, `value == {"reachable": False}`. Reasons include `unknown, couldn't reach status page (timeout)`, `unknown, couldn't reach status page (status 404)` and `unknown, couldn't read status page (not a supported format)`.
  - State: an `ok` and `degraded` liveness gives `DEGRADED`, message `GitHub DEGRADED: Service status Partially Degraded Service`, and resets the failure count.
  - Monitor: a resolver that raises `ResolveError` is never called for a `status_page` device, and the device reaches `UP`.
  - Monitor: a `status_page` checker that raises, one that overruns the cycle limit and a factory that cannot build it each give `DEGRADED`, never `DOWN`, with `fail_threshold=1`.
  - Monitor: `critical` with `fail_threshold=1` gives `DOWN` in the first cycle.

- [ ] **Step 2: Run** the three test files. Expected: the new tests FAIL.

- [ ] **Step 3: Implement.**
  - `DeviceConfig.liveness_check()` returns `CheckConfig(None, CheckType.STATUS_PAGE, {"url": self.url, "parts": list(self.status_parts)})` for liveness `status_page`.
  - `next_state` treats `slow or degraded` alike for liveness and other results.
  - `_run_checks` sends `STATUS_PAGE` down the path HTTP liveness uses, without a local name lookup.
  - `_run_one` turns any failure of a `STATUS_PAGE` check into `unknown_result(...)`.

- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q` in `backend`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: status page check that never reports Down for our own network trouble`.

---

### Task 3: Store it, validate it, preview it

**Files:**
- Modify: `backend/app/infra/db.py`, `backend/app/infra/migrate.py`, `backend/app/infra/repositories.py` (`to_config`), `backend/app/schemas.py`, `backend/app/services/devices.py`, `backend/app/api/routes.py`, `backend/app/main.py`, `web/src/api/schema.d.ts` (generated)
- Test: `backend/tests/infra/test_migrate.py`, `backend/tests/test_schemas.py`, `backend/tests/api/test_status_page_api.py`

**Interfaces:**
- Consumes: `page_base`, `fetch_status_page`, `StatusPageError`.
- Produces:
  - column `devices.status_parts JSON NULL`
  - `StatusPartIn {id, name}` (id 1-100, name 1-200 characters); `status_parts: list[StatusPartIn] | None` (1-100 items) on `DeviceIn`, `DeviceUpdate`, `DeviceOut`; `null` means the whole service
  - `DeviceIn.fail_threshold` becomes optional: 1 for this kind, else 2
  - `POST /api/status-page` with `{"url"}` → `StatusPageOut {url, name, description, parts: [{id, name, group}]}`
  - `create_app(..., http_pool: HttpClientPool | None = None)`, used for the container's pool so tests can supply a transport

- [ ] **Step 1: Write the failing tests.**
  - Migration: an old database gains `status_parts`; running it twice changes nothing.
  - Schema: `{"name": "GitHub", "kind": "thirdparty", "url": "https://www.githubstatus.com/history"}` gives url `https://www.githubstatus.com`, host `www.githubstatus.com`, liveness `status_page`, interval 120, timeout 10000, threshold 1.
  - Schema, each rejected: no url; interval 29; another liveness; `checks` or `snmp` present; `status_parts` or liveness `status_page` on another kind; an empty `status_parts` list.
  - Schema: other kinds still default to threshold 2.
  - API preview: returns the parts with group names and no groups; an unreadable page gives 422, `Couldn't read a status page at https://x.example (status 404)`.
  - API create: 201 with the parts stored and returned; an unreadable page gives 422 and stores nothing; a part id the page does not list gives 422.
  - API update: `{"enabled": false}`, a rename, and a full body with an unchanged url and parts all work while the page is unreachable, and make no request.
  - API update: a new url without `status_parts` clears the stored parts and updates the host.
  - API update: changing the kind to or from `thirdparty` gives 422, `A third-party service can't be changed into another kind, or the reverse. Add a new device instead.`
  - API: adding a check or SNMP settings to a third-party service gives 422.

- [ ] **Step 2: Run** the three test files. Expected: the new tests FAIL.

- [ ] **Step 3: Implement.** The page is read before the first database write, and only when the url or the parts differ from what is stored. The preview and the save use a 10000 ms timeout.

- [ ] **Step 4: Regenerate the schema:** `cd web && npm run gen:api`, then run the backend suite and `npm run typecheck && npm test`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: store third-party services and preview their status page`.

---

### Task 4: Show it

**Files:**
- Create: `web/src/features/statusPage.ts`, `web/src/components/StatusPageChips.tsx`, `web/src/components/StatusPageSection.tsx`
- Modify: `web/src/types.ts`, `web/src/api/client.ts`, `web/src/features/format.ts`, `web/src/features/deviceView.ts`, `web/src/components/{KindIcon,DeviceCard,DeviceRow,DeviceDetail}.tsx`
- Test: `web/src/features/statusPage.test.ts`, `web/src/features/deviceView.test.ts`, `web/src/components/{DeviceCard,DeviceDetail}.test.tsx`

**Interfaces — Produces:**
```ts
export type StatusNotice = { name: string; status: string; update: string | null; updated_at: string | null; url: string | null };
export type StatusPageValue =
  | { reachable: false }
  | { reachable: true; page_name: string; description: string; parts: { id: string; name: string; status: string }[];
      more_parts: number; incidents: StatusNotice[]; maintenances: StatusNotice[] };
export function statusPageValue(device: Pick<LiveDevice, "results">): StatusPageValue | null; // null when absent or malformed
export function partStatusWords(status: string): string;                  // "partial_outage" → "Partial outage"
export function statusChips(device: LiveDevice): { text: string; tone: ChipTone; title?: string }[];
export function safeLink(url: string | null | undefined): string | null;  // http(s) only
export const readStatusPage: (url: string) => Promise<StatusPageOut>;     // client.ts
```

- [ ] **Step 1: Write the failing tests.**
  - `statusChips`: maintenance → one neutral chip `Maintenance`, with the notice's name as its title; an incident → its name, `warn` when Degraded and `bad` when Down; unreachable → `Status page unreachable` in `warn`; nothing to report → `[]`.
  - `problemLine`: a degraded liveness gives `DEGRADED: Service status Partially Degraded Service`; existing cases are unchanged.
  - Card: shows `Third-party service` and the maintenance chip while the badge stays `UP`.
  - Details: lists each part with its status in words, `and 3 more` when parts were left out, and the incident's name, latest update and time; `Open status page` links to the device url with `target="_blank"` and `rel="noreferrer"`.
  - Details: the liveness line reads `Status page, read every 120s, 10000 ms timeout`; the result row reads `WARN` in the warning tone when `degraded`; a vendor update containing `<img onerror>` appears as text.

- [ ] **Step 2: Run** `npx vitest run` on the four files. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** Icon: lucide `Cloud`. `StatusPageSection` renders nothing for other kinds. Reuse the `Chip` look from `HttpChips` by exporting it.
- [ ] **Step 4: Run** `npm test && npm run typecheck && npm run lint`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: show vendor incidents, parts and maintenance`.

---

### Task 5: Add and edit it

**Files:**
- Create: `web/src/components/StatusPartsTab.tsx`
- Modify: `web/src/components/DeviceForm.tsx`, `web/src/features/statusPage.ts`
- Test: `web/src/components/StatusPartsTab.test.tsx`, `web/src/components/DeviceForm.test.tsx`

**Interfaces — Produces:**
```ts
export const PRESETS: readonly { name: string; url: string }[];
export function withScheme(url: string): string; // "githubstatus.com" → "https://githubstatus.com"
type PartsChoice = { mode: "whole" | "parts"; picked: { id: string; name: string }[] };
// StatusPartsTab props: { url: string; value: PartsChoice; onChange: (v: PartsChoice) => void; error: string | null }
```
`PRESETS`, in this order: GitHub `https://www.githubstatus.com`, Cloudflare `https://www.cloudflarestatus.com`, Atlassian `https://status.atlassian.com`, Canva `https://www.canvastatus.com`, Claude `https://status.claude.com`, Docker `https://www.dockerstatus.com`, Dropbox `https://status.dropbox.com`, Duo `https://status.duo.com`, OpenAI `https://status.openai.com`, Zoom `https://www.zoomstatus.com`.

- [ ] **Step 1: Write the failing tests.**
  - Form: choosing the kind shows `Service` (presets, then `Other status page`) and `Status page address`, only the tabs `General` and `Parts`, and placeholders 120, 1 and 10000.
  - Form: choosing the GitHub preset fills the address, and the name only when it is empty.
  - Form: saving sends `{name, kind: "thirdparty", url, liveness: "status_page", status_parts: null}` with no `checks` or `snmp`, even when ports were typed before the kind was changed.
  - Form: editing a third-party service disables `Kind`; editing another device does not offer it.
  - Form: the server's 422 text is shown and the dialog stays open.
  - Parts: opening the tab loads the parts under their group names; the search box filters by part and group.
  - Parts: `Only these parts` with none ticked blocks saving with `Tick at least one part, or choose Whole service.`
  - Parts: a page with no parts says `This page doesn't list separate parts, so the whole service is watched.`
  - Parts: a load failure shows the server's text and a `Try again` button; parts saved earlier stay ticked.
  - Parts: changing the address clears the ticks, and a late answer for the old address is ignored.

- [ ] **Step 2: Run** both test files. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** The list is one scroll area (`max-h-64`, `ref={attachScrollbars}`) of labelled checkboxes; with the whole service chosen, the list is hidden. Under the whole-service choice, show: `Large vendors often have a small part degraded. Choose parts to be told only about what you use.`
- [ ] **Step 4: Run** `npm test && npm run typecheck && npm run lint && npm run build`. Expected: all PASS, main JS at or under 127 kB gzip.
- [ ] **Step 5: Commit** `feat: add a third-party service from a preset or any status page`.

---

### Task 6: README and a check in the real app

**Files:** Modify `README.md` (feature list and *Using it*).

- [ ] **Step 1:** Document the kind, the presets, the mapping table, the 2-minute interval, that an unreachable page is Degraded, and that Microsoft 365, Azure, AWS, Google Workspace and Slack are not covered.
- [ ] **Step 2:** Run the backend suite and the web suite, typecheck, lint and build at the same time, as separate processes. Expected: all PASS.
- [ ] **Step 3:** Start a throwaway server on a port `~/.claude/bin/docker-ports free 8771 1` reports free, with a data folder in the scratch directory. In the browser, light and dark, narrow and wide:
  - add GitHub from the preset, Cloudflare as a whole, and Cloudflare with two parts;
  - add an address that is not a status page, and see it refused;
  - check the card, row, Details window, event log and Export all;
  - point one service at a local stand-in page that can switch between `none`, `major`, `critical`, maintenance and switched off, and see Up, Degraded, Down with the alarm, Up with the chip, and Degraded.
- [ ] **Step 4:** Stop that server, delete its data folder, and commit `docs: third-party status in the README`.
