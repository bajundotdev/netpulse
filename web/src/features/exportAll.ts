export type Part = "events" | "status" | "changes" | "traffic" | "devices";

/** The master export link: one `include` per part, in the order given. */
export function exportAllUrl(start: Date, end: Date, parts: Part[]): string {
  const q = new URLSearchParams({ start: start.toISOString(), end: end.toISOString() });
  for (const p of parts) q.append("include", p);
  return `/api/export.zip?${q.toString()}`;
}
