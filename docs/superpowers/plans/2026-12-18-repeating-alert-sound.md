# Repeating Alert Sound Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep beeping every 15 s and flashing the tab title while any unmuted device is Down, with a per-device Mute that lasts for one outage.

**Architecture:**
- A small framework-free `Alarm` in `features/alarm.ts` owns the repeat timer and `document.title`. The existing alerter writes its title through the alarm, so the two never fight.
- A `MuteProvider` inside `MonitorProvider` holds the muted ids. It saves them to `localStorage`, clears a mute once its device is no longer Down, and tells the alarm how many devices are ringing.
- A `MuteButton` appears on cards, list rows and the detail window.

**Tech Stack:** React 19, TypeScript (strict), Vitest + Testing Library, Tailwind 4, lucide-react. Web client only, no backend change.

**Spec:** `docs/superpowers/specs/2026-12-18-repeating-alert-sound-design.md`

## Global Constraints

- **Repeat:** every **15 s** while the ringing set is non-empty and Sound is on. The existing immediate beep on the DOWN event stays as it is, so the first repeat comes 15 s after it.
- **Ringing set:** devices whose live status is `DOWN` and whose id is not muted.
- **Title:**
  - While the ringing set is non-empty, it alternates every **1 s** between `⚠ N down – NetPulse` (N = size of the set; the dash is an en dash, as in the existing title) and the normal title.
  - When the set empties, the normal title is restored. The normal title is `NetPulse`, or the alerter's `(n) …` unseen-count title while the tab is hidden.
- **Sound off** silences the beep only; the title keeps flashing.
- **Mute storage:** `localStorage` key `netpulse.muted`, holding a JSON array of device ids. It is read defensively: bad or missing JSON → empty. Tabs stay in sync through the `storage` event.
- **When a mute clears:**
  - when its device's status is anything other than `DOWN`;
  - when its device no longer exists.
  - Never before the first snapshot has loaded.
- **Only `DOWN` repeats.** Degraded, critical events and the recovery beep stay one-off.
- **Arming the sound:** the first `pointerdown` or `keydown` anywhere on the page calls `primeAudio()` once.
- **MuteButton:**
  - It shows only while the device is `DOWN`.
  - It is a toggle with `aria-pressed`. Its label is `Mute alarm` when unmuted and `Unmute alarm` when muted. The icon is `BellOff` from lucide-react.
  - On cards and rows it must not open or expand the device, and must not be nested inside another interactive element.
- **Bundle:** main JS stays ≤ 127 kB gzip (108.32 kB now). No new dependencies.

## Review Focus

1. **Reload with a muted Down device.** Mutes must survive the empty state before the first snapshot. Pruning before `SNAPSHOT` would wipe every mute on each reload. Pinned in Task 2, test `keeps mutes until the first snapshot`.
2. **The tab is focused while a device is still Down.** Focusing must not stop the flashing. Today `alerter.focus()` resets the title. Pinned in Task 1, test `focus resets the normal title but flashing continues`.
3. **Two tabs open.** Muting in one tab silences the other. Pinned in Task 2, test `syncs mutes from another tab`.
4. **Device deleted while muted and Down.** Its mute is dropped, and the ringing count falls. Pinned in Task 2, test `drops the mute of a deleted device`.
5. **Clicking Mute on a card or row.** It must not open the detail window or expand the row. Pinned in Task 3, tests `card mute does not open the device` and `row mute does not expand the row`.

---

### Task 1: Alarm — repeat timer and title flashing

**Files:**
- Create: `web/src/features/alarm.ts`
- Test: `web/src/features/alarm.test.ts`
- Modify: `web/src/main.tsx`. Create the alarm and pass `alarm.setNormalTitle` as the alerter's `setTitle`. Arm audio on the first `pointerdown`/`keydown` with `{ once: true }`, calling `primeAudio`.

**Interfaces:**
- Consumes:
  - `beep()`, `readSoundSetting()`, `setDocumentTitle()` and `primeAudio()` from `features/alerts.ts`, unchanged.
  - The alerter's `setTitle` option.
- Produces:
  - `createAlarm(opts?: AlarmOptions): Alarm`
  - `interface AlarmOptions { beep?: () => void; soundOn?: () => boolean; setTitle?: (t: string) => void; repeatMs?: number /* 15000 */; flashMs?: number /* 1000 */ }`
  - `interface Alarm { update(ringing: number): void; setNormalTitle(t: string): void; stop(): void }`

- [ ] **Step 1: Write the failing tests** in `alarm.test.ts`. Use `vi.useFakeTimers()` with spies for `beep` and `setTitle`.
  - `beeps every 15 s while ringing`: after `update(1)`, no beep at 14 999 ms; 1 beep at 15 000 ms; 2 beeps at 30 000 ms.
  - `does not beep when sound is off but still flashes`: with `soundOn: () => false` and `update(1)`, after 30 s there are 0 beeps. `setTitle` has been called with `⚠ 1 down – NetPulse` and with `NetPulse`.
  - `flashes the count every second`: `update(2)`. At 1 000 ms the last title is `⚠ 2 down – NetPulse`; at 2 000 ms it is `NetPulse`.
  - `stops and restores the normal title when nothing rings`: `update(1)`, advance 1 000 ms, `update(0)`. The last title is `NetPulse`. After another 60 s there are no more beeps or title calls.
  - `focus resets the normal title but flashing continues`: `update(1)`, then `setNormalTitle("NetPulse")` (what `alerter.focus()` calls). Advance 1 000 ms; the title is `⚠ 1 down – NetPulse` again.
  - `setNormalTitle while idle applies at once`: `setNormalTitle("(2) sw down – NetPulse")` with nothing ringing sets that title immediately.
  - `update with the same count does not restart the timers`: `update(1)` at 0, `update(1)` at 10 000 ms → 1 beep at 15 000 ms, not at 25 000 ms.
  - `count change updates the text without restarting the repeat`: `update(1)` at 0, `update(3)` at 5 000 ms → 1 beep at 15 000 ms, and the flash text shows `⚠ 3 down – NetPulse`.

- [ ] **Step 2: Run** `cd web && npx vitest run src/features/alarm.test.ts`. Expected: FAIL, because the module is not found.

- [ ] **Step 3: Implement** `createAlarm` in `web/src/features/alarm.ts`.
  - Use one `setInterval` for the repeat and one for the flash.
  - Start both when the count goes from 0 to >0, and clear both when it returns to 0.
  - Keep `normal` (default `"NetPulse"`). `setNormalTitle` stores it and applies it at once only when idle; while flashing it is used for the "off" phase.
  - The defaults wire to `beep`, `readSoundSetting` and `setDocumentTitle`.

- [ ] **Step 4: Wire `main.tsx`.**
  - Add `const alarm = createAlarm(); const alerter = createAlerter({ setTitle: alarm.setNormalTitle });`, module-local. Task 2 connects `alarm.update`; until then nothing calls it.
  - Add `window.addEventListener("pointerdown", primeAudio, { once: true })` and the same for `"keydown"`.

- [ ] **Step 5: Run** `npx vitest run src/features/alarm.test.ts`, then `npm test`, `npm run typecheck` and `npm run lint`. Expected: all pass.

- [ ] **Step 6: Commit** `feat: repeating alarm with flashing title`.

---

### Task 2: Mutes — storage, provider, ringing count

**Files:**
- Create: `web/src/features/mutes.ts`, `web/src/features/mutes.test.ts`
- Create: `web/src/state/MuteContext.tsx`, `web/src/state/MuteContext.test.tsx`
- Modify:
  - `web/src/types.ts`: add `loaded: boolean` to `MonitorState`.
  - `web/src/state/monitorReducer.ts`: `initialState.loaded = false`; `SNAPSHOT` sets `true`.
  - `web/src/state/monitorReducer.test.ts`.
  - `web/src/main.tsx`: render `<MuteProvider onRinging={alarm.update}>` inside `MonitorProvider`, around `<App />`.

**Interfaces:**
- Consumes: `createAlarm().update` from Task 1, and `useMonitor()` from `state/MonitorContext`.
- Produces:
  - `readMuted(storage?: Pick<Storage,"getItem">): Set<number>`
  - `writeMuted(ids: Iterable<number>, storage?: Pick<Storage,"setItem">): void`
  - `MUTED_KEY = "netpulse.muted"`
  - `MuteProvider({ children, onRinging }: { children: ReactNode; onRinging?: (count: number) => void })`
  - `useMutes(): { isMuted(id: number): boolean; toggle(id: number): void }`

- [ ] **Step 1: Write the failing tests.**
  - `mutes.test.ts`:
    - `readMuted returns an empty set for missing, invalid or non-array JSON`, with cases `null`, `"{"`, `'{"a":1}'` and `'["x"]'`; non-integers are ignored.
    - `round-trips ids`: `writeMuted([3, 7])` then `readMuted()` gives `{3, 7}`.
  - `MuteContext.test.tsx`: render the provider inside a test `MonitorContext` value, as other state tests do, with a mocked `onRinging`.
    - `counts Down devices that are not muted`: devices 1 DOWN, 2 DOWN, 3 UP → `onRinging(2)`; after `toggle(1)` → `onRinging(1)`.
    - `clears the mute when the device leaves Down`: 1 is DOWN and muted. Moving 1 to UP removes it from storage; when 1 goes DOWN again, it rings.
    - `drops the mute of a deleted device`: 1 is DOWN and muted; device 1 is removed from state → `netpulse.muted` no longer has 1.
    - `keeps mutes until the first snapshot`: storage has `[1]`, state is `loaded: false` with no devices → storage still has `[1]`.
    - `syncs mutes from another tab`: dispatch a `StorageEvent` with key `netpulse.muted` and newValue `"[2]"` → `isMuted(2)` is true and `onRinging` drops by one.
    - `a paused device does not ring`: status PAUSED gives a ringing count of 0.
  - `monitorReducer.test.ts`: `SNAPSHOT sets loaded`.

- [ ] **Step 2: Run** `npx vitest run src/features/mutes.test.ts src/state/MuteContext.test.tsx src/state/monitorReducer.test.ts`. Expected: FAIL.

- [ ] **Step 3: Implement.**
  - `readMuted` and `writeMuted` follow `state/prefs.ts`'s defensive style.
  - `MuteProvider` keeps a `Set<number>` in state, initialised from `readMuted()`. `toggle` writes through to storage. A `storage` listener re-reads storage.
  - Prune in an effect: when `state.loaded`, drop the ids whose device is missing or whose status is not `DOWN`, and write back only if something changed.
  - The ringing count is computed with `useMemo` from `state.order`/`state.devices` and the set, and passed to `onRinging` in an effect when it changes.

- [ ] **Step 4: Run** the same tests, then `npm test`, `npm run typecheck` and `npm run lint`. Expected: all pass.

- [ ] **Step 5: Commit** `feat: per-device alarm mutes saved in the browser`.

---

### Task 3: Mute button on cards, rows and the detail window; README

**Files:**
- Create: `web/src/components/MuteButton.tsx`, `web/src/components/MuteButton.test.tsx`
- Modify:
  - `web/src/components/DeviceCard.tsx`: wrap the existing `role="button"` card in a `relative` container and render the MuteButton as a sibling in the top-right corner, not inside the card element.
  - `web/src/components/DeviceRow.tsx`: render the MuteButton as a sibling of the header `<button>` inside the same flex line, not inside it.
  - `web/src/components/DeviceDetail.tsx`: render the MuteButton next to the existing action buttons.
  - Their tests: `DeviceCard.test.tsx` (create it if missing), `DeviceRow.test.tsx` and `DeviceDetail.test.tsx`.
  - `README.md`: in "Using it", describe the alarm in a few plain lines: it repeats every 15 s while a device is down; the Sound button silences all; Mute on a device silences that one until it recovers; mutes are per browser; the first click arms the sound. Update the checklist line about the beep firing on a `DOWN` event, around line 428, to add "and repeats every 15 s until muted or recovered".

**Interfaces:**
- Consumes: `useMutes()` from Task 2.
- Produces: `MuteButton({ device }: { device: LiveDevice })`. It renders nothing unless `device.status === "DOWN"`.

- [ ] **Step 1: Write the failing tests.** Wrap renders in `MuteProvider` with a test monitor state, or mock `useMutes`.
  - `MuteButton.test.tsx`:
    - `hidden unless the device is Down`: UP renders nothing.
    - `toggles mute`: DOWN shows a button with name `Mute alarm` and `aria-pressed="false"`. Clicking it changes the name to `Unmute alarm` and `aria-pressed="true"`.
  - `DeviceCard.test.tsx`: `card mute does not open the device`. Clicking `Mute alarm` on a DOWN card leaves the `onOpen` mock uncalled. Also check the button is not a descendant of the element with `role="button"`.
  - `DeviceRow.test.tsx`: `row mute does not expand the row`. Clicking `Mute alarm` leaves `onToggle` uncalled, and the button is not inside the header button.
  - `DeviceDetail.test.tsx`: `detail shows Mute alarm for a Down device`.

- [ ] **Step 2: Run** `npx vitest run src/components/MuteButton.test.tsx src/components/DeviceCard.test.tsx src/components/DeviceRow.test.tsx src/components/DeviceDetail.test.tsx`. Expected: FAIL.

- [ ] **Step 3: Implement.**
  - `MuteButton` uses the existing `Button` at a small/icon size with the `BellOff` icon.
  - Its visible text is the label on the detail window; it is icon-only with an `aria-label` on cards and rows. A `compact?: boolean` prop picks between the two.
  - Its click handler calls `e.stopPropagation()` as a belt-and-braces guard.

- [ ] **Step 4: Run** the same tests, then `npm test`, `npm run typecheck`, `npm run lint` and `npm run build`. Expected: all pass, and main JS gzip is ≤ 127 kB; record the number.

- [ ] **Step 5: Browser check.** Run the built app locally against demo data, on a free port: check with `lsof -i :<port>`, and do not use 8765, the running demo. Make a device go DOWN, for example by pointing it at an unused IP.
  - Beeps repeat every 15 s and the title flashes.
  - Mute stops both, and the mute survives a reload.
  - Sound off stops the beep while the title keeps flashing.
  - Recovery clears the mute.

- [ ] **Step 6: Commit** `feat: mute button for the repeating alarm` and `docs: repeating alert sound`.
