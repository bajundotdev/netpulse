# Repeating alert sound — design

Status: approved (2026-12-18)

## Why

Today NetPulse beeps once when a device goes down (and once on recovery). If nobody is at the desk for that one beep, the outage goes unnoticed until someone looks at the screen. The alarm should keep going until someone deals with it: silences it on purpose, or the device comes back.

## What the user gets

- While any device is **Down** and not muted, NetPulse beeps again every **15 seconds** and the browser tab title flashes `⚠ 2 down – NetPulse` / `NetPulse` once a second.
- It stops when:
  - **Sound** in the top bar is turned off — this silences the beep for all devices (the title keeps flashing as a silent reminder);
  - the device is **muted**: a **Mute** button (bell with a line through it) on its card, on its list row, and in its detail window. A muted device neither beeps nor flashes the title;
  - the device **recovers** (any status other than Down) or is **paused**.
- A mute lasts for that outage only: it clears as soon as the device is no longer Down, so the next outage rings again. A mute on a device that is deleted is dropped.
- Only **Down** repeats. Degraded, critical events and the recovery beep stay one-off, as today.
- Mutes are saved in this browser (like the Sound setting), so a reload keeps them; another browser or PC has its own mutes. Open tabs of the same browser share them.
- Browsers block sound until the page has been clicked once. The first click or key press anywhere on the page arms the sound; until then only the title flashes. (The Sound button already does this; every click now does.)

## Approaches considered

- **A. Repeat in the browser, driven by the live device statuses (chosen).** The page already knows every device's status and already owns the beep and the Sound setting. No backend change, no new API, works on every open screen independently. Cost: mutes are per browser, not shared between PCs.
- **B. Mute stored on the server.** One mute silences every screen, and it would show in the event log. Needs a new field, API and migration, and raises who-muted-what questions the app has no users for. Overkill for one operator screen; can be added later if several people watch NetPulse.
- **C. Browser notification that stays until clicked (`requireInteraction`).** Silent on most systems and ignored by Windows focus assist; does not keep making noise.

## Rules for the builder

- The ringing set = devices whose live status is `DOWN` and whose id is not muted. Recompute it whenever statuses change (SNAPSHOT, STATUS, RESULT) and when mutes change.
- One repeating timer: while the set is non-empty, beep every 15 s (if Sound is on) — the immediate beep on the DOWN event stays as today, so the first repeat comes 15 s later. Stop the timer when the set empties.
- Title: while the set is non-empty, alternate every 1 s between `⚠ N down – NetPulse` (N = size of the set) and `NetPulse`; when it empties, restore the normal title (`NetPulse`, or the existing `(n) …` unseen-count title while the tab is hidden). Focusing the tab no longer stops the flashing while devices are still ringing.
- Mutes live in `localStorage` (`netpulse.muted`, a JSON list of ids), read defensively like the Sound setting, and sync between tabs through the `storage` event.
- The Mute button shows only while the device is Down. It is an action button whose label says what it will do (Mute alarm / Unmute alarm); no aria-pressed. On cards and rows it must not open the detail window when clicked, and must not be nested inside another interactive element (accessibility).
- Keep it in the main bundle only if small; main JS stays ≤ 127 kB gzip (108.32 kB now).
- No backend change.

## Not in scope

- Shared (server-side) mutes, mute schedules or snooze timers.
- Repeating for Degraded or for HTTP certificate warnings.
- A different sound or volume setting.
