import { useState } from "react";

// Stateful stand-in for useMutes, for component tests that mock "@/state/MuteContext".
export function useMutes() {
  const [muted, setMuted] = useState<Set<number>>(new Set());
  return {
    isMuted: (id: number) => muted.has(id),
    toggle: (id: number) =>
      setMuted((prev) => {
        const next = new Set(prev);
        if (!next.delete(id)) next.add(id);
        return next;
      }),
  };
}
