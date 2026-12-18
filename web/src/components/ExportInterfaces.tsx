import { useState } from "react";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { exportUrl } from "@/features/interfaces";
import { cn } from "cn";

type What = "changes" | "traffic";
type Span = "24h" | "7d" | "custom";

const HOUR = 3_600_000;

function Radio<T extends string>({
  name,
  value,
  current,
  label,
  onChange,
}: {
  name: string;
  value: T;
  current: T;
  label: string;
  onChange: (v: T) => void;
}) {
  return (
    <label className="flex items-center gap-1.5 text-sm">
      <input type="radio" name={name} checked={current === value} onChange={() => onChange(value)} />
      {label}
    </label>
  );
}

// Fragment: the toggle button goes in the section header, the form takes the full row below it.
export default function ExportInterfaces({ deviceId, selected }: { deviceId: number; selected: number[] }) {
  const [open, setOpen] = useState(false);
  const [what, setWhat] = useState<What>("changes");
  const [span, setSpan] = useState<Span>("24h");
  const [scope, setScope] = useState<"all" | "shown">("all");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [now, setNow] = useState(() => Date.now());

  // "now" is taken whenever the form opens or an option changes.
  const change = <T,>(set: (v: T) => void) => (v: T) => {
    setNow(Date.now());
    set(v);
  };

  // "Only the N shown" with N = 0 must never fall back to an unfiltered export.
  const build = (at: number): string | undefined => {
    if (scope === "shown" && selected.length === 0) return undefined;
    let range: [Date, Date] | null = null;
    if (span === "custom") {
      const a = new Date(from);
      const b = new Date(to);
      if (from && to && a.getTime() < b.getTime()) range = [a, b];
    } else {
      range = [new Date(at - (span === "24h" ? 24 : 168) * HOUR), new Date(at)];
    }
    return range
      ? exportUrl(deviceId, what, range[0], range[1], scope === "shown" ? selected : [])
      : undefined;
  };
  const href = build(now);

  return (
    <>
      <Button
        size="xs"
        variant="outline"
        aria-expanded={open}
        onClick={() => {
          setNow(Date.now());
          setOpen((o) => !o);
        }}
      >
        Export CSV
      </Button>
      {open && (
        <form
          aria-label="Export interfaces"
          className="grid basis-full gap-2 rounded-md border p-2"
          onSubmit={(e) => e.preventDefault()}
        >
          <fieldset className="flex flex-wrap items-center gap-3">
            <legend className="sr-only">What to export</legend>
            <Radio name="what" value="changes" current={what} label="Changes" onChange={change(setWhat)} />
            <Radio name="what" value="traffic" current={what} label="Traffic" onChange={change(setWhat)} />
          </fieldset>
          <fieldset className="flex flex-wrap items-center gap-3">
            <legend className="sr-only">Period</legend>
            <Radio name="span" value="24h" current={span} label="Last 24 hours" onChange={change(setSpan)} />
            <Radio name="span" value="7d" current={span} label="Last 7 days" onChange={change(setSpan)} />
            <Radio name="span" value="custom" current={span} label="Custom" onChange={change(setSpan)} />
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
          <fieldset className="flex flex-wrap items-center gap-3">
            <legend className="sr-only">Interfaces</legend>
            <Radio name="scope" value="all" current={scope} label="All interfaces" onChange={change(setScope)} />
            <Radio
              name="scope"
              value="shown"
              current={scope}
              label={`Only the ${selected.length} shown`}
              onChange={change(setScope)}
            />
          </fieldset>
          <div>
            <a
              href={href}
              download
              // Re-take "now" at click time so a form left open exports a current window.
              onClick={(e) => {
                const fresh = build(Date.now());
                if (fresh) e.currentTarget.setAttribute("href", fresh);
              }}
              aria-disabled={href ? undefined : true}
              className={cn(
                buttonVariants({ size: "xs" }),
                !href && "pointer-events-none opacity-50",
              )}
            >
              Download
            </a>
          </div>
        </form>
      )}
    </>
  );
}
