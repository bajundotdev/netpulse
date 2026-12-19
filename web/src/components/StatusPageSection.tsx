import StatusBadge from "@/components/StatusBadge";
import type { Variant } from "@/features/format";
import { formatEventTime } from "@/features/format";
import { partStatusWords, safeLink, statusPageValue, type StatusNotice } from "@/features/statusPage";
import type { LiveDevice } from "@/types";

// Same levels as the backend: only a major outage is danger, what is merely off is a warning.
function partTone(status: string): Variant {
  if (status === "operational" || status === "under_maintenance") return "success";
  return status === "major_outage" ? "danger" : "warning";
}

const LINK = "underline underline-offset-2";

function Notices({ title, items }: { title: string; items: StatusNotice[] }) {
  if (items.length === 0) return null;
  return (
    <section className="grid gap-1">
      <h4 className="text-sm font-medium">{title}</h4>
      <ul className="grid gap-2 text-sm">
        {items.map((n, i) => {
          const href = safeLink(n.url);
          const when = formatEventTime(n.updated_at);
          return (
            <li key={`${i}-${n.name}`} className="min-w-0 break-words">
              <span className="font-medium">
                {href ? (
                  <a href={href} target="_blank" rel="noreferrer" className={LINK}>
                    {n.name}
                  </a>
                ) : (
                  n.name
                )}
              </span>{" "}
              <span className="text-muted-foreground">({n.status.replace(/_/g, " ")})</span>
              {n.update && <p className="break-words">{n.update}</p>}
              {when && <p className="text-muted-foreground">{when}</p>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

// What a vendor's status page says: parts, open incidents and maintenance. Only for third-party services.
export default function StatusPageSection({ device }: { device: LiveDevice }) {
  if (device.kind !== "thirdparty") return null;
  const value = statusPageValue(device);
  const link = safeLink(device.url);
  return (
    <section className="grid min-w-0 gap-2">
      <h3 className="text-sm font-medium">Status page</h3>
      {value?.reachable && value.description && <p className="text-sm break-words">{value.description}</p>}
      {value && !value.reachable && (
        <p className="text-sm text-muted-foreground">The status page could not be reached.</p>
      )}
      {value?.reachable && value.parts.length > 0 && (
        <section className="grid gap-1">
          <h4 className="text-sm font-medium">Parts</h4>
          <ul className="grid gap-1 text-sm">
            {value.parts.map((p) => (
              <li key={p.id} className="flex min-w-0 items-center justify-between gap-2">
                <span className="min-w-0 break-words">{p.name}</span>
                <StatusBadge tone={partTone(p.status)} className="shrink-0 font-normal">
                  {partStatusWords(p.status)}
                </StatusBadge>
              </li>
            ))}
          </ul>
          {value.more_parts > 0 && <p className="text-sm text-muted-foreground">{`and ${value.more_parts} more`}</p>}
        </section>
      )}
      {value?.reachable && <Notices title="Incidents" items={value.incidents} />}
      {value?.reachable && <Notices title="Maintenance" items={value.maintenances} />}
      {link && (
        <p className="text-sm">
          <a href={link} target="_blank" rel="noreferrer" className={LINK}>
            Open status page
          </a>
        </p>
      )}
    </section>
  );
}
