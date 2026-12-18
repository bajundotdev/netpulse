import { BellOff } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useMutes } from "@/state/MuteContext";
import type { LiveDevice } from "@/types";

type Props = { device: LiveDevice; compact?: boolean };

export default function MuteButton({ device, compact = false }: Props) {
  const { isMuted, toggle } = useMutes();
  if (device.status !== "DOWN") return null;
  const muted = isMuted(device.id);
  const label = muted ? "Unmute alarm" : "Mute alarm";
  return (
    <Button
      type="button"
      size={compact ? "icon-sm" : "default"}
      variant={muted ? "secondary" : "outline"}
      aria-pressed={muted}
      aria-label={compact ? label : undefined}
      title={compact ? label : undefined}
      onClick={(e) => {
        e.stopPropagation();
        toggle(device.id);
      }}
    >
      <BellOff aria-hidden="true" />
      {!compact && label}
    </Button>
  );
}
