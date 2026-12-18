import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { createAlarm } from "./alarm";

const WARN = (n: number) => `⚠ ${n} down – NetPulse`;

function setup(soundOn = true) {
  const beep = vi.fn();
  const setTitle = vi.fn();
  const alarm = createAlarm({ beep, setTitle, soundOn: () => soundOn });
  const last = () => setTitle.mock.calls.at(-1)?.[0];
  return { alarm, beep, setTitle, last };
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("createAlarm", () => {
  test("beeps every 15 s while ringing", () => {
    const { alarm, beep } = setup();
    alarm.update(1);
    vi.advanceTimersByTime(14_999);
    expect(beep).toHaveBeenCalledTimes(0);
    vi.advanceTimersByTime(1);
    expect(beep).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(15_000);
    expect(beep).toHaveBeenCalledTimes(2);
  });

  test("does not beep when sound is off but still flashes", () => {
    const { alarm, beep, setTitle } = setup(false);
    alarm.update(1);
    vi.advanceTimersByTime(30_000);
    expect(beep).not.toHaveBeenCalled();
    expect(setTitle).toHaveBeenCalledWith(WARN(1));
    expect(setTitle).toHaveBeenCalledWith("NetPulse");
  });

  test("flashes the count every second", () => {
    const { alarm, last } = setup();
    alarm.update(2);
    vi.advanceTimersByTime(1000);
    expect(last()).toBe(WARN(2));
    vi.advanceTimersByTime(1000);
    expect(last()).toBe("NetPulse");
  });

  test("stops and restores the normal title when nothing rings", () => {
    const { alarm, beep, setTitle, last } = setup();
    alarm.update(1);
    vi.advanceTimersByTime(1000);
    alarm.update(0);
    expect(last()).toBe("NetPulse");
    const beeps = beep.mock.calls.length;
    const titles = setTitle.mock.calls.length;
    vi.advanceTimersByTime(60_000);
    expect(beep).toHaveBeenCalledTimes(beeps);
    expect(setTitle).toHaveBeenCalledTimes(titles);
  });

  test("focus resets the normal title but flashing continues", () => {
    const { alarm, last } = setup();
    alarm.update(1);
    vi.advanceTimersByTime(1000);
    expect(last()).toBe(WARN(1));
    alarm.setNormalTitle("NetPulse"); // focus, while the warning shows
    vi.advanceTimersByTime(1000);
    expect(last()).toBe("NetPulse");
    vi.advanceTimersByTime(1000);
    expect(last()).toBe(WARN(1));
  });

  test("a new normal title is used by the next off phase", () => {
    const { alarm, last } = setup();
    alarm.update(1);
    alarm.setNormalTitle("(1) x – NetPulse");
    vi.advanceTimersByTime(1000);
    expect(last()).toBe(WARN(1));
    vi.advanceTimersByTime(1000);
    expect(last()).toBe("(1) x – NetPulse");
  });

  test("setNormalTitle while idle applies at once", () => {
    const { alarm, last } = setup();
    alarm.setNormalTitle("(2) sw down – NetPulse");
    expect(last()).toBe("(2) sw down – NetPulse");
  });

  test("update with the same count does not restart the timers", () => {
    const { alarm, beep } = setup();
    alarm.update(1);
    vi.advanceTimersByTime(10_000);
    alarm.update(1);
    vi.advanceTimersByTime(5000);
    expect(beep).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(5000);
    expect(beep).toHaveBeenCalledTimes(1);
  });

  test("count change updates the text without restarting the repeat", () => {
    const { alarm, beep, last } = setup();
    alarm.update(1);
    vi.advanceTimersByTime(5000);
    alarm.update(3);
    vi.advanceTimersByTime(10_000);
    expect(beep).toHaveBeenCalledTimes(1);
    expect(last()).toBe(WARN(3)); // t = 15 s is a warning tick
  });
});
