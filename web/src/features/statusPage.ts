import type { ChipTone } from "@/features/http";
import type { LiveDevice, ResultOut, StatusPageOut, StatusPart } from "@/types";

export type StatusNotice = {
  name: string;
  status: string;
  update: string | null;
  updated_at: string | null;
  url: string | null;
};
export type StatusPageValue =
  | { reachable: false }
  | {
      reachable: true;
      page_name: string;
      description: string;
      parts: { id: string; name: string; status: string }[];
      more_parts: number;
      incidents: StatusNotice[];
      maintenances: StatusNotice[];
      // Whether the vendor reports maintenance, notice or not.
      maintenance: boolean;
    };

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const strOrNull = (v: unknown): string | null => (typeof v === "string" ? v : null);

function notice(v: unknown): StatusNotice | null {
  if (!isRecord(v) || typeof v.name !== "string" || typeof v.status !== "string") return null;
  return { name: v.name, status: v.status, update: strOrNull(v.update), updated_at: strOrNull(v.updated_at), url: strOrNull(v.url) };
}

function part(v: unknown): { id: string; name: string; status: string } | null {
  if (!isRecord(v) || typeof v.id !== "string" || typeof v.name !== "string" || typeof v.status !== "string") return null;
  return { id: v.id, name: v.name, status: v.status };
}

// Keeps what parses and drops the rest; null when the value is not a list at all.
function list<T>(v: unknown, read: (x: unknown) => T | null): T[] | null {
  if (!Array.isArray(v)) return null;
  return v.map(read).filter((x): x is T => x !== null);
}

const statusPageResult = (device: Pick<LiveDevice, "results">): ResultOut | undefined =>
  (device.results ?? []).find((r) => r.check_id == null && r.type === "status_page");

// The value of the status-page result, checked at run time; null when absent or malformed.
export function statusPageValue(device: Pick<LiveDevice, "results">): StatusPageValue | null {
  const v = statusPageResult(device)?.value;
  if (!isRecord(v)) return null;
  if (v.reachable === false) return { reachable: false };
  if (v.reachable !== true) return null;
  const parts = list(v.parts, part);
  const incidents = list(v.incidents, notice);
  const maintenances = list(v.maintenances, notice);
  if (typeof v.page_name !== "string" || typeof v.description !== "string" || typeof v.more_parts !== "number") return null;
  if (!parts || !incidents || !maintenances) return null;
  // Results stored before the field existed fall back to the notices.
  const maintenance = typeof v.maintenance === "boolean" ? v.maintenance : maintenances.length > 0;
  return { reachable: true, page_name: v.page_name, description: v.description, parts, more_parts: v.more_parts, incidents, maintenances, maintenance };
}

const PART_WORDS: Record<string, string> = {
  operational: "Operational",
  under_maintenance: "Under maintenance",
  missing: "No longer listed",
};

// "partial_outage" → "Partial outage"
export function partStatusWords(status: string): string {
  if (PART_WORDS[status]) return PART_WORDS[status];
  const words = status.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

// Only http(s) links are followed; vendor text can hold anything.
export function safeLink(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const u = new URL(url);
    return u.protocol === "http:" || u.protocol === "https:" ? url : null;
  } catch {
    return null;
  }
}

const noticeTitle = (n: StatusNotice): string => (n.update ? `${n.name}: ${n.update}` : n.name);

const MAX_INCIDENT_CHIPS = 2;

export function statusChips(device: LiveDevice): { text: string; tone: ChipTone; title?: string }[] {
  if (device.kind !== "thirdparty") return [];
  const value = statusPageValue(device);
  if (!value) return [];
  if (!value.reachable) return [{ text: "Status page unreachable", tone: "warn" }];
  const tone: ChipTone = device.status === "DOWN" ? "bad" : "warn";
  const chips: { text: string; tone: ChipTone; title?: string }[] = value.incidents
    .slice(0, MAX_INCIDENT_CHIPS)
    .map((n) => ({ text: n.name, tone, title: noticeTitle(n) }));
  if (value.maintenance) {
    const parts = value.parts.filter((p) => p.status === "under_maintenance").map((p) => p.name);
    const title = value.maintenances.length > 0 ? value.maintenances.map(noticeTitle).join("; ") : parts.length > 0 ? parts.join("; ") : value.description;
    chips.push({ text: "Maintenance", tone: "neutral", title });
  }
  return chips;
}

export const PRESETS: readonly { name: string; url: string }[] = [
  { name: "GitHub", url: "https://www.githubstatus.com" },
  { name: "Cloudflare", url: "https://www.cloudflarestatus.com" },
  { name: "Atlassian", url: "https://status.atlassian.com" },
  { name: "Canva", url: "https://www.canvastatus.com" },
  { name: "Claude", url: "https://status.claude.com" },
  { name: "Docker", url: "https://www.dockerstatus.com" },
  { name: "Dropbox", url: "https://status.dropbox.com" },
  { name: "Duo", url: "https://status.duo.com" },
  { name: "OpenAI", url: "https://status.openai.com" },
  { name: "Zoom", url: "https://www.zoomstatus.com" },
];

// "githubstatus.com" → "https://githubstatus.com". An existing scheme is kept: the server refuses a wrong one.
export function withScheme(url: string): string {
  const text = url.trim();
  if (text === "") return "";
  return /^[a-z][a-z0-9+.-]*:\/\//i.test(text) ? text : `https://${text}`;
}

const withoutSlash = (url: string) => (url.endsWith("/") ? url.slice(0, -1) : url);

// What the server keeps of an address: scheme://host[:port], any case. Text that is no address stays as typed.
function site(url: string): string {
  const text = withScheme(url);
  try {
    const u = new URL(text);
    return `${u.protocol}//${u.host}`;
  } catch {
    return withoutSlash(text);
  }
}

export const sameAddress = (a: string, b: string): boolean => site(a) === site(b);

export const presetFor = (url: string): { name: string; url: string } | undefined =>
  withScheme(url) === "" ? undefined : PRESETS.find((p) => sameAddress(p.url, url));

// Which parts of the page a service watches: all of it, or only the ticked ones.
export type PartsChoice = { mode: "whole" | "parts"; picked: StatusPart[] };

// What the server accepts.
export const MAX_PARTS = 100;

export type PartSection = { heading: string | null; parts: StatusPart[] };

const NO_LONGER_LISTED = "No longer listed";

// The page's parts: those without a group first, then the groups in the page's order. Picked parts
// the page no longer lists end up last, so they can still be unticked.
export function partSections(listed: StatusPageOut["parts"], picked: StatusPart[]): PartSection[] {
  const ungrouped: StatusPart[] = [];
  const groups = new Map<string, StatusPart[]>();
  const known = new Set<string>();
  for (const p of listed) {
    known.add(p.id);
    const part = { id: p.id, name: p.name };
    if (p.group == null) ungrouped.push(part);
    else groups.set(p.group, [...(groups.get(p.group) ?? []), part]);
  }
  const sections: PartSection[] = [];
  if (ungrouped.length > 0) sections.push({ heading: null, parts: ungrouped });
  for (const [heading, parts] of groups) sections.push({ heading, parts });
  const gone = picked.filter((p) => !known.has(p.id));
  if (gone.length > 0) sections.push({ heading: NO_LONGER_LISTED, parts: gone });
  return sections;
}

// Keeps the parts whose name, or whose group's name, contains the text (any case).
export function filterSections(sections: PartSection[], query: string): PartSection[] {
  const q = query.trim().toLowerCase();
  if (q === "") return sections;
  const out: PartSection[] = [];
  for (const s of sections) {
    const parts = s.heading?.toLowerCase().includes(q) ? s.parts : s.parts.filter((p) => p.name.toLowerCase().includes(q));
    if (parts.length > 0) out.push({ heading: s.heading, parts });
  }
  return out;
}
