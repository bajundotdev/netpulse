import type { InterfaceOut } from "@/types";

export type InterfaceFilter = "all" | "up" | "down" | "disabled";

const NONE = "—";

// Rounds first, then picks the unit, so 999_999 reads "1.0 Mb/s", never "1000.0 kb/s".
function scaled(bps: number, decimals: [number, number, number]): string {
  const round = (v: number, d: number) => Math.round(v * 10 ** d) / 10 ** d;
  const [kd, md, gd] = decimals;
  const k = round(bps / 1e3, kd);
  if (k < 1_000) return `${k.toFixed(kd)} kb/s`;
  const m = round(bps / 1e6, md);
  if (m < 1_000) return `${m.toFixed(md)} Mb/s`;
  return `${round(bps / 1e9, gd).toFixed(gd)} Gb/s`;
}

const usable = (bps: number | null | undefined): bps is number =>
  typeof bps === "number" && Number.isFinite(bps) && bps >= 0;

export function formatBps(bps: number | null | undefined): string {
  if (!usable(bps)) return NONE;
  if (Math.round(bps) < 1_000) return `${Math.round(bps)} b/s`;
  return scaled(bps, [1, 1, 2]);
}

// The link speed, without a trailing ".0": "1 Gb/s", "2.5 Gb/s".
export function formatSpeed(bps: number | null | undefined): string {
  if (!usable(bps) || bps === 0) return NONE;
  const text = Math.round(bps) < 1_000 ? `${Math.round(bps)} b/s` : scaled(bps, [1, 1, 1]);
  return text.replace(/\.0 /, " ");
}

// "8 up · 19 down · 1 disabled": up, down, disabled first, other words alphabetically.
export function summarize(rows: { status: string }[]): string {
  const counts = new Map<string, number>();
  for (const r of rows) counts.set(r.status, (counts.get(r.status) ?? 0) + 1);
  const first = ["up", "down", "disabled"];
  const others = [...counts.keys()].filter((s) => !first.includes(s)).sort();
  return [...first, ...others]
    .filter((s) => counts.has(s))
    .map((s) => `${counts.get(s)} ${s}`)
    .join(" · ");
}

function duration(ms: number): string {
  const min = Math.max(0, Math.floor(ms / 60_000));
  if (min < 60) return `${min} min`;
  const hours = Math.floor(min / 60);
  if (hours < 24) return `${hours} h`;
  return `${Math.floor(hours / 24)} d ${hours % 24} h`;
}

// How long the previous status lasted, from the API's seconds: "12 min", "3 h", "2 d 4 h"; "—" when unknown.
export function durationText(seconds: number | null | undefined): string {
  return typeof seconds === "number" && Number.isFinite(seconds) ? duration(seconds * 1000) : NONE;
}

const pad = (n: number) => String(n).padStart(2, "0");

// "14:32 (3 h)" when the change happened today (local time), else just "2 d 4 h".
export function sinceText(since: string, now: number): string {
  const start = new Date(since);
  if (Number.isNaN(start.getTime())) return NONE;
  const dur = duration(now - start.getTime());
  const today = new Date(now);
  const sameDay =
    start.getFullYear() === today.getFullYear() &&
    start.getMonth() === today.getMonth() &&
    start.getDate() === today.getDate();
  return sameDay ? `${pad(start.getHours())}:${pad(start.getMinutes())} (${dur})` : dur;
}

export function filterInterfaces(
  rows: InterfaceOut[],
  filter: InterfaceFilter,
  query: string,
): InterfaceOut[] {
  const q = query.trim().toLowerCase();
  return rows.filter(
    (r) =>
      (filter === "all" || r.status === filter) &&
      (q === "" || r.name.toLowerCase().includes(q) || (r.alias ?? "").toLowerCase().includes(q)),
  );
}

// The newest 5 s check value (keys are if_index as a string, from JSON) overrides the stored status.
export function mergeLiveStatus(
  rows: InterfaceOut[],
  live: Record<string, { status: string }> | undefined,
): InterfaceOut[] {
  return rows.map((r) => {
    const entry = live?.[String(r.if_index)];
    return entry ? { ...r, status: entry.status } : { ...r };
  });
}

export function exportUrl(
  deviceId: number,
  what: "changes" | "traffic",
  start: Date,
  end: Date,
  ifIndexes: number[],
): string {
  const q = new URLSearchParams({ what, start: start.toISOString(), end: end.toISOString() });
  for (const i of ifIndexes) q.append("if_index", String(i));
  return `/api/devices/${deviceId}/interfaces/export.csv?${q.toString()}`;
}
