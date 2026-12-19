import { Chip } from "@/components/HttpChips";
import { statusChips } from "@/features/statusPage";
import type { LiveDevice } from "@/types";

// A third-party service's open incidents and maintenance, as chips beside the port and HTTP ones.
export default function StatusPageChips({ device }: { device: LiveDevice }) {
  const chips = statusChips(device);
  if (chips.length === 0) return null;
  return (
    <div className="mt-2 flex flex-wrap gap-1">
      {chips.map((chip, i) => (
        <Chip key={`${i}-${chip.text}`} {...chip} />
      ))}
    </div>
  );
}
