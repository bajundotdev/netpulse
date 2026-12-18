import { useEffect, useState } from "react";
import { interfaceChanges, interfaceSamples, type SamplesRange } from "@/api/client";
import TrafficChart from "@/components/TrafficChart";
import { Button } from "@/components/ui/button";
import { durationText } from "@/features/interfaces";
import type { InterfaceChangeOut, InterfaceSampleOut } from "@/types";

const RANGES: SamplesRange[] = ["1h", "24h", "7d"];
const pad = (n: number) => String(n).padStart(2, "0");

function localTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

type Loaded = { key: string; at: number; changes: InterfaceChangeOut[]; samples: InterfaceSampleOut[] } | "failed";

export default function InterfaceHistory({ deviceId, ifIndex }: { deviceId: number; ifIndex: number }) {
  const [range, setRange] = useState<SamplesRange>("24h");
  const [data, setData] = useState<Loaded | null>(null);
  const key = `${deviceId}/${ifIndex}/${range}`;

  useEffect(() => {
    let alive = true;
    Promise.all([interfaceChanges(deviceId, ifIndex, range), interfaceSamples(deviceId, ifIndex, range)]).then(
      ([changes, samples]) => alive && setData({ key, at: Date.now(), changes, samples }),
      () => alive && setData("failed"),
    );
    return () => {
      alive = false;
    };
  }, [deviceId, ifIndex, range, key]);

  const ready = data && data !== "failed" && data.key === key ? data : null;
  const changes = ready ? [...ready.changes].sort((a, b) => (Date.parse(b.ts) || -Infinity) - (Date.parse(a.ts) || -Infinity)) : [];

  return (
    <div className="grid gap-3 p-2">
      <div className="flex gap-1">
        {RANGES.map((r) => (
          <Button
            key={r}
            size="xs"
            variant={range === r ? "default" : "outline"}
            aria-pressed={range === r}
            onClick={() => {
              setData(null);
              setRange(r);
            }}
          >
            {r}
          </Button>
        ))}
      </div>
      {data === "failed" && (
        <p role="status" className="text-sm text-amber-600 dark:text-amber-400">
          Couldn't load history
        </p>
      )}
      {!data && <p className="text-sm text-muted-foreground">Loading…</p>}
      {ready && (
        <>
          {/* Snapshot as of load: the right edge only moves when the range changes or the dialog reopens. */}
          <TrafficChart samples={ready.samples} range={range} now={ready.at} />
          {changes.length === 0 ? (
            <p className="text-sm text-muted-foreground">No changes in this period</p>
          ) : (
            <ul className="grid gap-1 text-sm">
              {changes.map((c) => (
                <li key={`${c.ts}-${c.from_status}-${c.to_status}`} className="flex flex-wrap gap-x-3">
                  <span className="font-mono">{localTime(c.ts)}</span>
                  <span>
                    {c.from_status} → {c.to_status}
                  </span>
                  <span className="text-muted-foreground">{durationText(c.duration_prev_s)}</span>
                  {c.note && <em className="text-muted-foreground">{c.note}</em>}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}
