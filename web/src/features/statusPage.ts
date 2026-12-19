import type { ChipTone } from "@/features/http";
import type { LiveDevice, ResultOut } from "@/types";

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

export const statusPageResult = (device: Pick<LiveDevice, "results">): ResultOut | undefined =>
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
  return { reachable: true, page_name: v.page_name, description: v.description, parts, more_parts: v.more_parts, incidents, maintenances };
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

export const noticeTitle = (n: StatusNotice): string => (n.update ? `${n.name}: ${n.update}` : n.name);

const MAX_INCIDENT_CHIPS = 2;

export function statusChips(device: LiveDevice): { text: string; tone: ChipTone; title?: string }[] {
  if (device.kind !== "thirdparty") return [];
  const value = statusPageValue(device);
  if (!value) return [];
  if (!value.reachable) return [{ text: "Status page unreachable", tone: "warn", title: undefined }];
  const tone: ChipTone = device.status === "DOWN" ? "bad" : "warn";
  const chips: { text: string; tone: ChipTone; title?: string }[] = value.incidents
    .slice(0, MAX_INCIDENT_CHIPS)
    .map((n) => ({ text: n.name, tone, title: noticeTitle(n) }));
  if (value.maintenances.length > 0) {
    chips.push({ text: "Maintenance", tone: "neutral", title: value.maintenances.map(noticeTitle).join("; ") });
  }
  return chips;
}
