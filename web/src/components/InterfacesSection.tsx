import { Fragment, useEffect, useMemo, useState } from "react";
import { listInterfaces } from "@/api/client";
import ExportInterfaces from "@/components/ExportInterfaces";
import InterfaceHistory from "@/components/InterfaceHistory";
import StatusBadge from "@/components/StatusBadge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { Variant } from "@/features/format";
import {
  filterInterfaces,
  formatBps,
  formatSpeed,
  mergeLiveStatus,
  sinceText,
  summarize,
  type InterfaceFilter,
} from "@/features/interfaces";
import { attachScrollbars } from "@/features/scrollbars";
import type { CheckOut, InterfaceOut, LiveDevice } from "@/types";

const REFRESH_MS = 60_000;
const FILTERS: [InterfaceFilter, string][] = [
  ["all", "All"],
  ["up", "Up"],
  ["down", "Down"],
  ["disabled", "Disabled"],
];

function toneOf(status: string): Variant {
  if (status === "up") return "success";
  if (status === "down") return "danger";
  if (status === "disabled") return "secondary";
  return "warning";
}

const capitalise = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

type LiveValue = Record<string, { status: string }>;

// Renders only for a device with an enabled snmp_if check; keyed so a different device starts clean.
export default function InterfacesSection({ device }: { device: LiveDevice }) {
  const check = device.checks?.find((c) => c.type === "snmp_if" && c.enabled);
  if (!check) return null;
  return <InterfacesTable key={device.id} device={device} check={check} />;
}

function InterfacesTable({ device, check }: { device: LiveDevice; check: CheckOut }) {
  const [rows, setRows] = useState<InterfaceOut[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [filter, setFilter] = useState<InterfaceFilter>("all");
  const [query, setQuery] = useState("");
  const [now, setNow] = useState(() => Date.now());
  const [expanded, setExpanded] = useState<number | null>(null);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const data = await listInterfaces(device.id);
        if (!alive) return;
        setRows(data);
        setFailed(false);
        setNow(Date.now());
      } catch {
        if (alive) setFailed(true);
      }
    };
    void load();
    const timer = setInterval(() => void load(), REFRESH_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [device.id]);

  const watched = useMemo(
    () => new Set(check?.type === "snmp_if" ? (check.params.if_indexes ?? []) : []),
    [check],
  );
  const live = device.results?.find((r) => r.type === "snmp_if")?.value as LiveValue | undefined;
  const merged = useMemo(() => (rows ? mergeLiveStatus(rows, live) : null), [rows, live]);
  const shown = useMemo(() => (merged ? filterInterfaces(merged, filter, query) : []), [merged, filter, query]);
  const shownIndexes = useMemo(() => shown.map((r) => r.if_index), [shown]);

  return (
    <section className="grid gap-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-medium">Interfaces</h3>
        {merged && <span className="text-xs text-muted-foreground">{summarize(merged)}</span>}
        {merged && <ExportInterfaces deviceId={device.id} selected={shownIndexes} total={merged.length} />}
      </div>
      {failed && <p role="status" className="text-xs text-amber-600 dark:text-amber-400">Couldn't refresh interfaces</p>}
      {merged && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex gap-1">
              {FILTERS.map(([key, label]) => (
                <Button
                  key={key}
                  size="xs"
                  variant={filter === key ? "default" : "outline"}
                  aria-pressed={filter === key}
                  onClick={() => setFilter(key)}
                >
                  {label}
                </Button>
              ))}
            </div>
            <Input
              className="h-7 max-w-56 flex-1"
              placeholder="Search name or description"
              aria-label="Search interfaces"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <div ref={attachScrollbars} role="region" aria-label="Interface list" tabIndex={0} className="max-h-72 overflow-auto rounded-md border">
            <table aria-label="Interfaces" className="w-full text-sm">
              <thead className="sticky top-0 bg-background">
                <tr className="border-b text-left text-muted-foreground">
                  <th className="px-2 py-1 font-medium">Name</th>
                  <th className="px-2 py-1 font-medium">Description</th>
                  <th className="px-2 py-1 font-medium">Status</th>
                  <th className="px-2 py-1 text-right font-medium">Speed</th>
                  <th className="px-2 py-1 text-right font-medium">In</th>
                  <th className="px-2 py-1 text-right font-medium">Out</th>
                  <th className="px-2 py-1 text-right font-medium">Errors</th>
                  <th className="px-2 py-1 font-medium">Since</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((r) => {
                  const hasErr = r.in_err != null && r.out_err != null;
                  const isOpen = expanded === r.if_index;
                  return (
                    <Fragment key={r.if_index}>
                    <tr className="border-b last:border-0">
                      <td className="px-2 py-1 font-mono">
                        <button
                          type="button"
                          aria-expanded={isOpen}
                          aria-label={`${r.name} history`}
                          className="cursor-pointer text-left underline-offset-2 hover:underline"
                          onClick={() => setExpanded(isOpen ? null : r.if_index)}
                        >
                          {r.name}
                        </button>
                        {watched.has(r.if_index) && (
                          <span className="ml-1 rounded border px-1 text-[10px] font-normal text-muted-foreground">
                            alert
                          </span>
                        )}
                      </td>
                      <td className="px-2 py-1">{r.alias ?? ""}</td>
                      <td className="px-2 py-1">
                        <StatusBadge tone={toneOf(r.status)}>{capitalise(r.status)}</StatusBadge>
                      </td>
                      <td className="px-2 py-1 text-right font-mono">{formatSpeed(r.speed_bps)}</td>
                      <td className="px-2 py-1 text-right font-mono">{formatBps(r.in_bps)}</td>
                      <td className="px-2 py-1 text-right font-mono">{formatBps(r.out_bps)}</td>
                      <td
                        className="px-2 py-1 text-right font-mono"
                        title={`in errors ${r.in_err ?? "—"}, out errors ${r.out_err ?? "—"}, in discards ${r.in_disc ?? "—"}, out discards ${r.out_disc ?? "—"}`}
                      >
                        {hasErr ? (r.in_err ?? 0) + (r.out_err ?? 0) : "—"}
                      </td>
                      <td className="px-2 py-1 whitespace-nowrap">{sinceText(r.status_since, now)}</td>
                    </tr>
                    {isOpen && (
                      <tr className="border-b bg-muted/30 last:border-0">
                        <td colSpan={8}>
                          <InterfaceHistory deviceId={device.id} ifIndex={r.if_index} />
                        </td>
                      </tr>
                    )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
            {shown.length === 0 && <p className="p-2 text-sm text-muted-foreground">No interfaces match</p>}
          </div>
        </>
      )}
    </section>
  );
}
