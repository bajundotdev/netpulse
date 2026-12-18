import { beep, readSoundSetting, setDocumentTitle } from "./alerts";

export interface AlarmOptions {
  beep?: () => void;
  soundOn?: () => boolean;
  setTitle?: (t: string) => void;
  repeatMs?: number;
  flashMs?: number;
}

export interface Alarm {
  update(ringing: number): void;
  setNormalTitle(t: string): void;
  stop(): void;
}

const DEFAULT_TITLE = "NetPulse";

// Repeats the beep and flashes the tab title while `ringing` devices are Down and unmuted.
// It is the only writer of the title while ringing; the alerter reports its own title through
// setNormalTitle so the two never fight.
export function createAlarm({
  beep: beepFn = beep,
  soundOn = readSoundSetting,
  setTitle = setDocumentTitle,
  repeatMs = 15_000,
  flashMs = 1000,
}: AlarmOptions = {}): Alarm {
  let count = 0;
  let normal = DEFAULT_TITLE;
  let showingWarning = false;
  let repeatTimer: ReturnType<typeof setInterval> | undefined;
  let flashTimer: ReturnType<typeof setInterval> | undefined;

  const warning = () => `⚠ ${count} down – ${DEFAULT_TITLE}`;

  const halt = () => {
    clearInterval(repeatTimer);
    clearInterval(flashTimer);
    repeatTimer = flashTimer = undefined;
    showingWarning = false;
  };

  return {
    update(ringing) {
      const was = count;
      count = ringing;
      if (ringing > 0 && was === 0) {
        repeatTimer = setInterval(() => {
          if (soundOn()) beepFn();
        }, repeatMs);
        flashTimer = setInterval(() => {
          showingWarning = !showingWarning;
          setTitle(showingWarning ? warning() : normal);
        }, flashMs);
      } else if (ringing === 0 && was > 0) {
        halt();
        setTitle(normal);
      } else if (ringing > 0 && showingWarning) {
        setTitle(warning());
      }
    },
    setNormalTitle(t) {
      normal = t;
      if (count === 0) setTitle(t);
      else if (!showingWarning) setTitle(t);
    },
    stop() {
      if (count > 0) setTitle(normal);
      count = 0;
      halt();
    },
  };
}
