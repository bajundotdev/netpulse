import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, readStatusPage } from "@/api/client";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { MAX_PARTS, filterSections, partSections, withScheme, type PartsChoice } from "@/features/statusPage";
import { attachScrollbars } from "@/features/scrollbars";
import type { StatusPageOut, StatusPart } from "@/types";

type Props = {
  url: string;
  value: PartsChoice;
  onChange: (value: PartsChoice) => void;
  error: string | null;
};

type Outcome = { status: "error"; message: string } | { status: "ready"; parts: StatusPageOut["parts"] };
type Load = { status: "idle" } | { status: "loading" } | Outcome;

const failure = (caught: unknown): string =>
  caught instanceof ApiError && typeof caught.detail === "string" ? caught.detail : caught instanceof Error ? caught.message : String(caught);

type RowProps = { part: StatusPart; checked: boolean; disabled: boolean; onToggle: (part: StatusPart, on: boolean) => void };

// One checkbox; memoised so that ticking one of hundreds of parts redraws only that row.
const PartRow = memo(function PartRow({ part, checked, disabled, onToggle }: RowProps) {
  return (
    <label className="flex items-start gap-2 py-0.5 text-sm">
      <input
        type="checkbox"
        className="mt-0.5 size-4 accent-primary"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onToggle(part, e.target.checked)}
      />
      <span className="min-w-0 break-words">{part.name}</span>
    </label>
  );
});

// Whole service, or the parts of the vendor's page to watch. The page is read when the tab is shown.
export default function StatusPartsTab({ url, value, onChange, error }: Props) {
  const address = withScheme(url);
  // The answer, with the address it belongs to: one for another address counts as not arrived.
  const [answer, setAnswer] = useState<{ address: string; outcome: Outcome } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [query, setQuery] = useState("");
  const latest = useRef(value);
  const notify = useRef(onChange);
  useEffect(() => {
    latest.current = value;
    notify.current = onChange;
  });

  useEffect(() => {
    if (address === "") return;
    // An answer for an older address, or after the tab closed, must not land.
    let current = true;
    readStatusPage(address).then(
      (page) => {
        if (!current) return;
        setAnswer({ address, outcome: { status: "ready", parts: page.parts } });
        // Nothing to pick from and nothing picked earlier: whole service, so that saving works.
        if (page.parts.length === 0 && latest.current.mode === "parts" && latest.current.picked.length === 0) {
          notify.current({ mode: "whole", picked: [] });
        }
      },
      (caught: unknown) => {
        if (current) setAnswer({ address, outcome: { status: "error", message: failure(caught) } });
      },
    );
    return () => {
      current = false;
    };
  }, [address, attempt]);

  const load = useMemo<Load>(
    () => (address === "" ? { status: "idle" } : answer?.address === address ? answer.outcome : { status: "loading" }),
    [address, answer],
  );

  const toggle = useCallback((part: StatusPart, on: boolean) => {
    const { mode, picked } = latest.current;
    const rest = picked.filter((p) => p.id !== part.id);
    notify.current({ mode, picked: on ? [...rest, { id: part.id, name: part.name }] : rest });
  }, []);

  const sections = useMemo(() => (load.status === "ready" ? partSections(load.parts, value.picked) : []), [load, value.picked]);
  const shown = useMemo(() => filterSections(sections, query), [sections, query]);
  const pickedIds = useMemo(() => new Set(value.picked.map((p) => p.id)), [value.picked]);
  const full = value.picked.length >= MAX_PARTS;
  const parts = value.mode === "parts";
  const listed = load.status === "ready" && load.parts.length > 0;

  const row = (part: StatusPart) => {
    const checked = pickedIds.has(part.id);
    return <PartRow key={part.id} part={part} checked={checked} disabled={full && !checked} onToggle={toggle} />;
  };

  return (
    <div className="grid gap-3">
      <fieldset className="grid gap-1.5">
        <legend className="mb-1.5 text-sm font-medium">Parts to watch</legend>
        {(
          [
            ["whole", "Whole service"],
            ["parts", "Only these parts"],
          ] as const
        ).map(([mode, label]) => (
          <label key={mode} className="flex items-center gap-2 text-sm">
            <input
              type="radio"
              name="status-parts-mode"
              className="size-4 accent-primary"
              checked={value.mode === mode}
              onChange={() => onChange({ mode, picked: value.picked })}
            />
            {label}
          </label>
        ))}
      </fieldset>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {!parts && (
        <p className="text-sm text-muted-foreground">
          Large vendors often have a small part degraded. Choose parts to be told only about what you use.
        </p>
      )}
      {address === "" && <p className="text-sm text-muted-foreground">Enter the status page address on the General tab first.</p>}
      {parts && load.status === "loading" && (
        <p role="status" className="text-sm text-muted-foreground">
          Reading the status page…
        </p>
      )}
      {parts && load.status === "error" && (
        <Alert variant="destructive">
          <AlertDescription className="grid gap-2">
            <span>{load.message}</span>
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="w-fit"
              onClick={() => {
                setAnswer(null);
                setAttempt((n) => n + 1);
              }}
            >
              Try again
            </Button>
          </AlertDescription>
        </Alert>
      )}
      {load.status === "ready" && load.parts.length === 0 && (
        <p className="text-sm text-muted-foreground">This page doesn't list separate parts, so the whole service is watched.</p>
      )}
      {parts && (
        <div className="grid gap-2">
          <p className="text-sm text-muted-foreground">{`${value.picked.length} ticked`}</p>
          {full && <p className="text-sm text-muted-foreground">You can tick up to {MAX_PARTS} parts.</p>}
          {(listed || sections.length > 0) && (
            <>
              <Input
                type="search"
                aria-label="Search parts"
                placeholder="Search parts"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") e.preventDefault();
                }}
              />
              <div ref={attachScrollbars} className="grid max-h-64 gap-2 overflow-y-auto rounded-lg border border-input p-2">
                {shown.length === 0 && <p className="text-sm text-muted-foreground">No parts match.</p>}
                {shown.map((s) =>
                  s.heading === null ? (
                    <div key="ungrouped">{s.parts.map(row)}</div>
                  ) : (
                    <fieldset key={s.heading}>
                      <legend className="text-sm font-medium">{s.heading}</legend>
                      {s.parts.map(row)}
                    </fieldset>
                  ),
                )}
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
