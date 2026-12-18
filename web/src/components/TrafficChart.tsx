import { memo } from "react";
import type { SamplesRange } from "@/api/client";
import { formatBps } from "@/features/interfaces";
import type { InterfaceSampleOut } from "@/types";

const W = 600;
const H = 120;
const BAR_H = 14; // strip for errors + discards at the bottom
const LINE_H = H - BAR_H - 4;
const GAP_MS = 90_000;
const RANGE_MS: Record<SamplesRange, number> = { "1h": 3_600_000, "24h": 86_400_000, "7d": 604_800_000 };

type Point = { t: number; in: number; out: number; problems: number };

// One path per run of samples that are at most 90 s apart; a lone sample becomes a dot.
function segments(points: Point[]): Point[][] {
  const out: Point[][] = [];
  for (const p of points) {
    const last = out[out.length - 1];
    if (last && p.t - last[last.length - 1].t <= GAP_MS) last.push(p);
    else out.push([p]);
  }
  return out;
}

// `now` anchors the right edge of the axis, so a device that went quiet leaves empty space there.
function TrafficChart({
  samples,
  range,
  now,
}: {
  samples: InterfaceSampleOut[];
  range: SamplesRange;
  now: number;
}) {
  if (samples.length === 0) {
    return <p className="text-sm text-muted-foreground">No traffic recorded in this period</p>;
  }
  const all: Point[] = samples
    .map((s) => ({
      t: new Date(s.ts).getTime(),
      in: s.in_bps,
      out: s.out_bps,
      problems: s.in_err + s.out_err + s.in_disc + s.out_disc,
    }))
    .filter((p) => Number.isFinite(p.t));
  // Never drop a sample for being "in the future" (client clock behind the server's).
  const end = Math.max(now, ...all.map((p) => p.t));
  const start = end - RANGE_MS[range];
  const points = all.filter((p) => p.t >= start).sort((a, b) => a.t - b.t);
  const peakIn = Math.max(0, ...points.map((p) => p.in));
  const peakOut = Math.max(0, ...points.map((p) => p.out));
  const peak = Math.max(1, peakIn, peakOut);
  const maxProblems = Math.max(1, ...points.map((p) => p.problems));
  const x = (t: number) => ((t - start) / (end - start)) * W;
  const y = (v: number) => LINE_H - (v / peak) * (LINE_H - 4) + 2;
  const segs = segments(points);
  const pathOf = (seg: Point[], key: "in" | "out") =>
    seg.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(p[key]).toFixed(1)}`).join(" ");
  const colours = { in: "stroke-emerald-500", out: "stroke-sky-500" } as const;

  return (
    <div className="grid gap-1">
      <div className="flex gap-3 text-xs text-muted-foreground">
        <span className="flex items-center gap-1">
          <span aria-hidden className="inline-block h-0.5 w-3 bg-emerald-500" />
          In
        </span>
        <span className="flex items-center gap-1">
          <span aria-hidden className="inline-block h-0.5 w-3 bg-sky-500" />
          Out
        </span>
        <span className="flex items-center gap-1">
          <span aria-hidden className="inline-block h-2 w-1 bg-red-500" />
          Errors and discards
        </span>
      </div>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="none"
        width="100%"
        height={H}
        overflow="visible"
        role="img"
        aria-label={`Traffic: peak in ${formatBps(peakIn)}, peak out ${formatBps(peakOut)}`}
      >
        {(["in", "out"] as const).map((key) =>
          segs.map((seg, i) =>
            seg.length > 1 ? (
              <path
                key={`${key}${i}`}
                data-line={key}
                d={pathOf(seg, key)}
                fill="none"
                className={colours[key]}
                strokeWidth={2}
                vectorEffect="non-scaling-stroke"
              />
            ) : (
              // A zero-length round-capped stroke stays a circle under the non-uniform scaling.
              <path
                key={`${key}${i}`}
                data-dot={key}
                d={`M${x(seg[0].t).toFixed(1)},${y(seg[0][key]).toFixed(1)} h0`}
                fill="none"
                strokeLinecap="round"
                strokeWidth={5}
                className={colours[key]}
                vectorEffect="non-scaling-stroke"
              />
            ),
          ),
        )}
        {points.map(
          (p) =>
            p.problems > 0 && (
              <rect
                key={p.t}
                data-bar
                x={Math.max(0, x(p.t) - 1)}
                width={2}
                y={H - Math.max(2, (p.problems / maxProblems) * BAR_H)}
                height={Math.max(2, (p.problems / maxProblems) * BAR_H)}
                className="fill-red-500"
              />
            ),
        )}
      </svg>
    </div>
  );
}

export default memo(TrafficChart);
