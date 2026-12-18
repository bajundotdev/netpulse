# Third-party status — design (short)

Date: 2026-12-18 · Status: approved by Bajun as proposed · Order: after the interface table and
traffic log · Source: wish-list items 2 and 4 in the vault note "Future features - Web, API,
third-party, incidents and dependencies".

## Intent

Show whether the outside services Bajun depends on are up, so that when something breaks during AD
work he can tell at a glance whether it is his network or the vendor.

## Goals / non-goals

- Goal: watch vendors that publish an Atlassian Statuspage (GitHub, Cloudflare, Atlassian, Zoom and
  many more) through its public JSON (`/api/v2/summary.json`), with the same statuses, alerts, event
  log and 30-day history as devices.
- Non-goals (later bricks): RSS/Atom feeds (Azure, Google Workspace, AWS) and the Microsoft 365
  admin-center connection (Graph API, app registration and admin consent in the tenant). No public
  Microsoft 365 feed was found.
- Anti-goal: claiming a vendor is down when only our own internet or proxy is.

## Approaches

| Approach | Trade-off | Verdict |
|---|---|---|
| **New device kind "Third-party service" whose liveness reads the status page** | Reuses statuses, alerts, history, event log, SSE, proxy and certificate handling | **Chosen** |
| Separate "services" panel with its own model | Duplicates history, alerts and UI | Rejected |
| Plain HTTP keyword check on the status page | Possible today, but cannot tell partial from major outage or name the incident | Rejected |

## Design (as approved)

- **Add device → kind "Third-party service".** Pick from a short preset list (GitHub, Cloudflare,
  Atlassian, Zoom, …) or paste any status-page address; NetPulse checks that it can read it before
  saving.
- **Parts:** optionally tick only the components that matter (e.g. GitHub Actions); default is the
  whole service.
- **Status mapping:**
  - all operational, or under planned maintenance → **Up** (maintenance shown as a grey chip, no alert);
  - degraded performance or partial outage → **Degraded**;
  - major outage → **Down**;
  - status page unreachable → **Degraded** with "couldn't reach status page", never Down.
- **Card and details:** the vendor's own incident title and latest update, and a link to the status page.
- **Polling:** every 2 minutes by default (status pages change slowly; vendors rate-limit).
- **Network:** requests go through the existing HTTP client pool (proxy variables, Windows
  certificate store), so it works behind the corporate proxy.

## Calls made (correctable)

Mapping above; 2-minute default; unreachable = Degraded; preset list kept short and editable in code.

## Left to the builder

Preset list contents and URLs (verify each is a Statuspage), component picker UI, how the indicator
and component statuses combine when only some parts are ticked, incident text length.
