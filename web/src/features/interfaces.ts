import type { InterfaceOut } from "@/types";

export type InterfaceFilter = "all" | "up" | "down" | "disabled";

const NONE = "—";

export function formatBps(bps: number | null | undefined): string {
  if (bps === null || bps === undefined) return NONE;
  if (bps < 1_000) return `${Math.round(bps)} b/s`;
  if (bps < 1_000_000) return `${(bps / 1_000).toFixed(1)} kb/s`;
  if (bps < 1_000_000_000) return `${(bps / 1_000_000).toFixed(1)} Mb/s`;
  return `${(bps / 1_000_000_000).toFixed(2)} Gb/s`;
}

// The link speed, without a trailing ".0": "1 Gb/s", "2.5 Gb/s".
export function formatSpeed(bps: number | null | undefined): string {
  if (!bps) return NONE;
  const trim = (n: number) => String(Number(n.toFixed(1)));
  if (bps < 1_000_000) return `${trim(bps / 1_000)} kb/s`;
  if (bps < 1_000_000_000) return `${trim(bps / 1_000_000)} Mb/s`;
  return `${trim(bps / 1_000_000_000)} Gb/s`;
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

const pad = (n: number) => String(n).padStart(2, "0");

// "14:32 (3 h)" when the change happened today (local time), else just "2 d 4 h".
export function sinceText(since: string, now: number): string {
  const start = new Date(since);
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
