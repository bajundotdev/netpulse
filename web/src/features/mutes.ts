export const MUTED_KEY = "netpulse.muted";

const defaultStorage = (): Storage | undefined => (typeof localStorage === "undefined" ? undefined : localStorage);

export function parseMuted(raw: string | null | undefined): Set<number> {
  if (raw == null) return new Set();
  try {
    const value: unknown = JSON.parse(raw);
    if (!Array.isArray(value)) return new Set();
    return new Set(value.filter((v): v is number => Number.isInteger(v)));
  } catch {
    return new Set();
  }
}

export function readMuted(storage: Pick<Storage, "getItem"> | undefined = defaultStorage()): Set<number> {
  try {
    return parseMuted(storage?.getItem(MUTED_KEY));
  } catch {
    return new Set();
  }
}

export function writeMuted(
  ids: Iterable<number>,
  storage: Pick<Storage, "setItem"> | undefined = defaultStorage(),
): void {
  try {
    storage?.setItem(MUTED_KEY, JSON.stringify([...ids]));
  } catch {
    /* storage unavailable */
  }
}
