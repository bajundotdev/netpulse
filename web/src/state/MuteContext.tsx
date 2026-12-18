import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { MUTED_KEY, parseMuted, readMuted, writeMuted } from "@/features/mutes";
import { useMonitor } from "./MonitorContext";

interface MuteContextValue {
  isMuted: (id: number) => boolean;
  toggle: (id: number) => void;
}

const MuteContext = createContext<MuteContextValue | null>(null);

interface MuteProviderProps {
  children: ReactNode;
  onRinging?: (count: number) => void;
}

export function MuteProvider({ children, onRinging }: MuteProviderProps) {
  const { state } = useMonitor();
  const [muted, setMuted] = useState<Set<number>>(readMuted);

  const toggle = useCallback((id: number) => {
    setMuted((prev) => {
      const next = new Set(prev);
      if (!next.delete(id)) next.add(id);
      writeMuted(next);
      return next;
    });
  }, []);

  // Another tab changed the mutes.
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === MUTED_KEY) setMuted(parseMuted(e.newValue));
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  // A mute lasts for one outage. Not before the first snapshot: until then no device is known.
  // Adjusted during render (React re-renders at once), then saved by the effect below.
  if (state.loaded) {
    const keep = [...muted].filter((id) => state.devices[id]?.status === "DOWN");
    if (keep.length !== muted.size) setMuted(new Set(keep));
  }
  useEffect(() => {
    if (state.loaded) writeMuted(muted);
  }, [state.loaded, muted]);

  const ringing = useMemo(
    () => state.order.filter((id) => state.devices[id]?.status === "DOWN" && !muted.has(id)).length,
    [state.order, state.devices, muted],
  );
  useEffect(() => {
    onRinging?.(ringing);
  }, [ringing, onRinging]);

  const value = useMemo<MuteContextValue>(() => ({ isMuted: (id) => muted.has(id), toggle }), [muted, toggle]);
  return <MuteContext.Provider value={value}>{children}</MuteContext.Provider>;
}

export function useMutes(): MuteContextValue {
  const ctx = useContext(MuteContext);
  if (!ctx) throw new Error("useMutes must be used inside MuteProvider");
  return ctx;
}
