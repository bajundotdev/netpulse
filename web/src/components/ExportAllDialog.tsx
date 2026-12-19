import { type RefObject, useState } from "react";
import Radio from "@/components/Radio";
import { buttonVariants } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { attachScrollbars } from "@/features/scrollbars";
import { exportAllUrl, type Part } from "@/features/exportAll";
import { cn } from "cn";

type Span = "24h" | "7d" | "30d" | "90d" | "custom";

const HOUR = 3_600_000;
// The server accepts dates from 1970-01-02 to 2100-01-01 (UTC).
const MIN_MS = Date.UTC(1970, 0, 2);
const MAX_MS = Date.UTC(2100, 0, 1);
const outOfLimits = (value: string) => {
  const t = new Date(value).getTime();
  return !!value && (t < MIN_MS || t > MAX_MS);
};
const SPAN_HOURS: Record<Exclude<Span, "custom">, number> = { "24h": 24, "7d": 168, "30d": 720, "90d": 2160 };
const SPANS: [Span, string][] = [
  ["24h", "Last 24 hours"],
  ["7d", "Last 7 days"],
  ["30d", "Last 30 days"],
  ["90d", "Last 90 days"],
  ["custom", "Custom"],
];
// Fixed order: it is the order of `include` in the link.
const PARTS: [Part, string][] = [
  ["events", "Events"],
  ["status", "Status history"],
  ["changes", "Interface changes"],
  ["traffic", "Interface traffic"],
  ["devices", "Devices"],
];

export default function ExportAllDialog({
  open,
  onOpenChange,
  returnFocusRef,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  /** Where keyboard focus goes when the dialog closes; omit to keep the default. */
  returnFocusRef?: RefObject<HTMLElement | null>;
}) {
  const [span, setSpan] = useState<Span>("24h");
  const [parts, setParts] = useState<Set<Part>>(() => new Set(["events", "status", "changes", "devices"]));
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [now, setNow] = useState(() => Date.now());

  // "now" is taken whenever the dialog opens or an option changes.
  const change = <T,>(set: (v: T) => void) => (v: T) => {
    setNow(Date.now());
    set(v);
  };

  const chosen = PARTS.map(([p]) => p).filter((p) => parts.has(p));
  const badLimits = span === "custom" && (outOfLimits(from) || outOfLimits(to));
  const badRange =
    span === "custom" && !badLimits && !!from && !!to && new Date(from).getTime() >= new Date(to).getTime();
  const build = (at: number): string | undefined => {
    if (chosen.length === 0) return undefined;
    let range: [Date, Date] | null = null;
    if (span === "custom") {
      if (badLimits) return undefined;
      const a = new Date(from);
      const b = new Date(to);
      if (from && to && a.getTime() < b.getTime()) range = [a, b];
    } else {
      range = [new Date(at - SPAN_HOURS[span] * HOUR), new Date(at)];
    }
    return range ? exportAllUrl(range[0], range[1], chosen) : undefined;
  };
  const href = build(now);

  const toggle = (p: Part) => {
    setNow(Date.now());
    setParts((cur) => {
      const next = new Set(cur);
      if (!next.delete(p)) next.add(p);
      return next;
    });
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        ref={attachScrollbars}
        aria-describedby={undefined}
        className="max-h-[90vh] overflow-y-auto sm:max-w-lg"
        onCloseAutoFocus={
          returnFocusRef
            ? (e) => {
                e.preventDefault();
                returnFocusRef.current?.focus();
              }
            : undefined
        }
      >
        <DialogHeader>
          <DialogTitle className="text-lg">Export all</DialogTitle>
        </DialogHeader>
        <form aria-label="Export all" className="grid gap-3" onSubmit={(e) => e.preventDefault()}>
          <fieldset className="flex flex-wrap items-center gap-3">
            <legend className="sr-only">Period</legend>
            {SPANS.map(([v, label]) => (
              <Radio key={v} name="span" value={v} current={span} label={label} onChange={change(setSpan)} />
            ))}
            {span === "custom" && (
              <>
                <label className="flex items-center gap-1 text-sm">
                  From
                  <Input
                    type="datetime-local"
                    className="h-7 w-auto"
                    value={from}
                    onChange={(e) => setFrom(e.target.value)}
                  />
                </label>
                <label className="flex items-center gap-1 text-sm">
                  To
                  <Input
                    type="datetime-local"
                    className="h-7 w-auto"
                    value={to}
                    onChange={(e) => setTo(e.target.value)}
                  />
                </label>
              </>
            )}
          </fieldset>
          <fieldset className="grid gap-1.5">
            <legend className="sr-only">What to include</legend>
            {PARTS.map(([p, label]) => (
              <div key={p} className="flex flex-wrap items-center gap-2">
                <label className="flex items-center gap-1.5 text-sm">
                  <input type="checkbox" checked={parts.has(p)} onChange={() => toggle(p)} />
                  {label}
                </label>
                {p === "traffic" && (
                  <span className="text-xs text-muted-foreground">Large: about 3 MB per busy port for 14 days</span>
                )}
              </div>
            ))}
          </fieldset>
          <div className="flex flex-wrap items-center gap-2">
            <a
              href={href}
              download
              // Re-take "now" at click time so a dialog left open exports a current window.
              onClick={(e) => {
                const fresh = build(Date.now());
                if (!fresh) {
                  e.preventDefault();
                  return;
                }
                e.currentTarget.setAttribute("href", fresh);
              }}
              aria-disabled={href ? undefined : true}
              className={cn(buttonVariants({ size: "sm" }), !href && "pointer-events-none opacity-50")}
            >
              Download ZIP
            </a>
            {chosen.length === 0 && (
              <span role="status" className="text-xs text-amber-600 dark:text-amber-400">
                Tick at least one log to export
              </span>
            )}
            {badLimits && (
              <span role="status" className="text-xs text-amber-600 dark:text-amber-400">
                Use dates between 1970 and 2100
              </span>
            )}
            {badRange && (
              <span role="status" className="text-xs text-amber-600 dark:text-amber-400">
                From must be before To
              </span>
            )}
          </div>
          <p className="text-xs text-muted-foreground">
            The download starts when the file is ready. Traffic can take a few minutes.
          </p>
        </form>
      </DialogContent>
    </Dialog>
  );
}
