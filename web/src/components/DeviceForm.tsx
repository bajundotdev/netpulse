import { useRef, useState, type FormEvent } from "react";
import { ApiError, addCheck, createDevice, deleteCheck, updateCheck, updateDevice } from "@/api/client";
import { OPTION, SelectField, TextAreaField, TextField, pick } from "@/components/Field";
import HttpTab from "@/components/HttpTab";
import PortsTab from "@/components/PortsTab";
import SnmpTab from "@/components/SnmpTab";
import StatusPartsTab from "@/components/StatusPartsTab";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { KIND_LABELS } from "@/features/format";
import { HttpFormError, applyHttpChanges, desiredHttpChecks, httpFormsOf, type HttpSaveError } from "@/features/http";
import { applyPortChanges, portsOf, withPendingPort, type BaselineError } from "@/features/ports";
import { attachScrollbars } from "@/features/scrollbars";
import { PRESETS, presetFor, sameAddress, withScheme, type PartsChoice } from "@/features/statusPage";
import { applySnmpChanges, buildSnmpPayload, desiredSnmpChecks, snmpFormOf } from "@/features/snmp";
import type { CheckOut, DeviceIn, DeviceKind, DeviceOut, Liveness } from "@/types";

interface FormValues {
  name: string;
  host: string;
  url: string;
  kind: DeviceKind;
  liveness: Liveness;
  liveness_port: string;
  interval_s: string;
  fail_threshold: string;
  timeout_ms: string;
  notes: string;
}

type FieldKey = keyof FormValues;
type TextKey = Exclude<FieldKey, "kind" | "liveness">;

const DEFAULTS: FormValues = {
  name: "",
  host: "",
  url: "",
  kind: "other",
  liveness: "ping",
  liveness_port: "",
  interval_s: "5",
  fail_threshold: "2",
  timeout_ms: "1000",
  notes: "",
};

const KINDS = Object.keys(KIND_LABELS) as DeviceKind[];
const OTHER_SERVICE = "other";
// Fields the server may name that the third-party form does not show.
const HIDDEN_FOR_VENDOR: FieldKey[] = ["host", "liveness", "liveness_port"];
const NO_PARTS_PICKED = "Tick at least one part, or choose Whole service.";
const LIVENESS: readonly Liveness[] = ["ping", "tcp"];
// A website's interval and timeout may stay empty: the server then applies 30 s / 10000 ms.
const WEB_INTERVAL_HINT = "30";
const WEB_TIMEOUT_HINT = "10000";

function toForm(device: DeviceOut | undefined): FormValues {
  if (!device) return DEFAULTS;
  return {
    name: device.name,
    host: device.host,
    url: device.url ?? "",
    kind: device.kind,
    liveness: device.liveness,
    liveness_port: device.liveness_port == null ? "" : String(device.liveness_port),
    interval_s: String(device.interval_s),
    fail_threshold: String(device.fail_threshold),
    timeout_ms: String(device.timeout_ms),
    notes: device.notes ?? "",
  };
}

function toBody(f: FormValues, parts: PartsChoice, editing: boolean): Omit<DeviceIn, "checks" | "snmp"> {
  if (f.kind === "thirdparty") {
    // No host, ports or checks: the server derives the host from the address. Empty numbers take its defaults.
    return {
      name: f.name,
      kind: "thirdparty",
      url: withScheme(f.url),
      liveness: "status_page",
      status_parts: parts.mode === "parts" ? parts.picked : null,
      ...(f.interval_s.trim() === "" ? {} : { interval_s: Number(f.interval_s) }),
      ...(f.fail_threshold.trim() === "" ? {} : { fail_threshold: Number(f.fail_threshold) }),
      ...(f.timeout_ms.trim() === "" ? {} : { timeout_ms: Number(f.timeout_ms) }),
      // Clearing the notes of a saved device has to say so; a new one just leaves them out.
      ...(f.notes.trim() !== "" ? { notes: f.notes } : editing ? { notes: null } : {}),
    };
  }
  if (f.kind === "web") {
    // The host is derived from the URL; liveness is the HTTP request itself.
    return {
      name: f.name,
      kind: "web",
      url: f.url.trim(),
      liveness: "http",
      liveness_port: null,
      ...(f.interval_s.trim() === "" ? {} : { interval_s: Number(f.interval_s) }),
      fail_threshold: Number(f.fail_threshold),
      ...(f.timeout_ms.trim() === "" ? {} : { timeout_ms: Number(f.timeout_ms) }),
      notes: f.notes.trim() === "" ? null : f.notes,
    };
  }
  return {
    name: f.name,
    host: f.host.trim(),
    url: null,
    kind: f.kind,
    liveness: f.liveness,
    liveness_port: f.liveness === "tcp" && f.liveness_port !== "" ? Number(f.liveness_port) : null,
    interval_s: Number(f.interval_s),
    fail_threshold: Number(f.fail_threshold),
    timeout_ms: Number(f.timeout_ms),
    notes: f.notes.trim() === "" ? null : f.notes,
  };
}

type Numbers = Pick<FormValues, "interval_s" | "fail_threshold" | "timeout_ms">;

// What the three numbers hold, untouched, for each kind. A website or third-party service may leave
// them empty: the server then applies its own defaults.
function defaultsOf(kind: DeviceKind): Numbers {
  if (kind === "thirdparty") return { interval_s: "", fail_threshold: "", timeout_ms: "" };
  if (kind === "web") return { interval_s: "", fail_threshold: DEFAULTS.fail_threshold, timeout_ms: "" };
  return DEFAULTS;
}

// Kinds "web" and "thirdparty" have no host or liveness choice; the numbers still at the previous
// kind's default move to the new kind's default, and typed ones stay.
function changeKind(f: FormValues, kind: DeviceKind): FormValues {
  if (kind === f.kind) return f;
  const from = defaultsOf(f.kind);
  const to = defaultsOf(kind);
  const move = (key: keyof Numbers) => (f[key] === from[key] ? to[key] : f[key]);
  // A status page address and a website's URL are not interchangeable, and a preset's name goes with it.
  const dropAddress = kind === "thirdparty" || f.kind === "thirdparty";
  const name = dropAddress && f.name === presetFor(f.url)?.name ? "" : f.name;
  const liveness: Liveness = kind === "web" ? "http" : kind === "thirdparty" ? "status_page" : f.liveness === "http" || f.liveness === "status_page" ? "ping" : f.liveness;
  return { ...f, kind, liveness, name, url: dropAddress ? "" : f.url, interval_s: move("interval_s"), fail_threshold: move("fail_threshold"), timeout_ms: move("timeout_ms") };
}

interface FormErrors {
  fields: Partial<Record<FieldKey, string>>;
  general: string | null;
}

const isFieldKey = (key: string): key is FieldKey => key in DEFAULTS;

// Splits a FastAPI error into per-field messages and a general message.
function parseError(err: unknown): FormErrors {
  if (!(err instanceof ApiError)) return { fields: {}, general: err instanceof Error ? err.message : String(err) };
  if (Array.isArray(err.detail)) {
    const fields: Partial<Record<FieldKey, string>> = {};
    const general: string[] = [];
    for (const item of err.detail as { loc?: unknown; msg?: unknown }[]) {
      const loc = Array.isArray(item.loc) ? item.loc : [];
      // An error inside the chosen parts belongs to no single field, whatever its last word is.
      const field: unknown = loc.length > 1 && !loc.includes("status_parts") ? loc[loc.length - 1] : null;
      const msg = String(item.msg ?? "Invalid value").replace(/^Value error, /, "");
      if (typeof field === "string" && isFieldKey(field)) {
        const prev = fields[field];
        fields[field] = prev ? `${prev}; ${msg}` : msg;
      } else general.push(msg);
    }
    return { fields, general: general.join("; ") || null };
  }
  return { fields: {}, general: typeof err.detail === "string" ? err.detail : err.message };
}

type Props = {
  device?: DeviceOut;
  onSaved: (saved: DeviceOut) => void | Promise<void>;
  onClose: () => void;
};

export default function DeviceForm({ device, onSaved, onClose }: Props) {
  const [form, setForm] = useState(() => toForm(device));
  const [errors, setErrors] = useState<FormErrors>({ fields: {}, general: null });
  const [ports, setPorts] = useState(() => portsOf(device?.checks));
  const [portText, setPortText] = useState("");
  const [portError, setPortError] = useState<string | null>(null);
  const [tab, setTab] = useState("general");
  const [snmp, setSnmp] = useState(() => snmpFormOf(device));
  const [http, setHttpForms] = useState(() => httpFormsOf(device?.checks));
  const [httpError, setHttpError] = useState<HttpFormError | null>(null);
  const setHttp = (next: typeof http) => {
    setHttpError(null);
    setHttpForms(next);
  };
  const [baseline, setBaseline] = useState<CheckOut[]>(() => device?.checks ?? []);
  const [parts, setPartsChoice] = useState<PartsChoice>(() =>
    device?.status_parts?.length ? { mode: "parts", picked: device.status_parts } : { mode: "whole", picked: [] },
  );
  const [partsError, setPartsError] = useState<string | null>(null);
  const setParts = (next: PartsChoice) => {
    setPartsError(null);
    setPartsChoice(next);
  };
  const [saving, setSaving] = useState(false);
  const nameRef = useRef<HTMLInputElement>(null);
  const set = (key: TextKey) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const err = (key: FieldKey) => errors.fields[key];
  const web = form.kind === "web";
  const vendor = form.kind === "thirdparty";
  const kinds = device ? KINDS.filter((k) => (k === "thirdparty") === (device.kind === "thirdparty")) : KINDS;
  const partsCount = parts.mode === "parts" ? parts.picked.length : 0;

  // A different address means different parts: the ticks go, the choice of mode stays.
  const setAddress = (next: string) => {
    setForm((f) => ({ ...f, url: next }));
    if (!sameAddress(next, form.url)) setParts({ mode: parts.mode, picked: [] });
  };
  const chooseService = (name: string) => {
    const preset = PRESETS.find((p) => p.name === name);
    if (!preset) {
      // "Other status page" empties the address only when it held a preset's.
      if (presetFor(form.url)) setAddress("");
      return;
    }
    // A new service takes the vendor's name unless the user made it their own.
    const was = presetFor(form.url)?.name;
    if (!device && (form.name === "" || form.name === was)) setForm((f) => ({ ...f, name: preset.name }));
    setAddress(preset.url);
  };

  const saveVendor = async () => {
    if (parts.mode === "parts" && parts.picked.length === 0) {
      setPartsError(NO_PARTS_PICKED);
      setTab("parts");
      return;
    }
    setSaving(true);
    setErrors({ fields: {}, general: null });
    try {
      const body = toBody(form, parts, device !== undefined);
      await onSaved(device ? await updateDevice(device.id, body) : await createDevice(body));
    } catch (caught) {
      const parsed = parseError(caught);
      // Fields this kind does not show join the general message; the shown ones are on General.
      const hidden = HIDDEN_FOR_VENDOR.flatMap((key) => parsed.fields[key] ?? []);
      const fields = { ...parsed.fields };
      for (const key of HIDDEN_FOR_VENDOR) delete fields[key];
      setErrors({ fields, general: [parsed.general, ...hidden].filter(Boolean).join("; ") || null });
      if (Object.keys(fields).length > 0) setTab("general");
    } finally {
      setSaving(false);
    }
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    // Ports, HTTP and SNMP leftovers from another kind are not saved, so they never block.
    if (vendor) return saveVendor();
    // A port still in the "Add TCP port" box is saved too; an invalid one blocks saving.
    const pending = withPendingPort(ports, portText);
    setPortError(pending.error);
    if (pending.error) {
      setTab("ports");
      return;
    }
    const savePorts = pending.ports;
    if (portText !== "") {
      setPorts(savePorts);
      setPortText("");
    }
    let desiredHttp: ReturnType<typeof desiredHttpChecks>;
    try {
      desiredHttp = desiredHttpChecks(http);
    } catch (caught) {
      const general = caught instanceof HttpFormError ? caught.summary : caught instanceof Error ? caught.message : String(caught);
      setErrors({ fields: {}, general });
      setHttpError(caught instanceof HttpFormError ? caught : null);
      setTab("http");
      return;
    }
    setSaving(true);
    setErrors({ fields: {}, general: null });
    let working = baseline;
    try {
      const body = toBody(form, parts, device !== undefined);
      const desired = desiredSnmpChecks(snmp);
      const payload = buildSnmpPayload(snmp);
      let saved: DeviceOut;
      if (device) {
        const snmpApi = { addCheck, updateCheck, deleteCheck };
        if (payload === null && device.snmp) {
          // The backend refuses to drop SNMP while SNMP checks exist: delete them first.
          working = await applySnmpChanges(device.id, working, [], snmpApi);
          saved = await updateDevice(device.id, { ...body, snmp: null });
        } else {
          saved = await updateDevice(device.id, payload ? { ...body, snmp: payload } : body);
          working = await applySnmpChanges(
            device.id,
            await applyPortChanges(device.id, working, savePorts, { addCheck, deleteCheck }),
            desired,
            snmpApi,
          );
        }
        if (payload === null && device.snmp) {
          working = await applyPortChanges(device.id, working, savePorts, { addCheck, deleteCheck });
        }
        working = await applyHttpChanges(device.id, working, http, { addCheck, updateCheck, deleteCheck });
        setBaseline(working);
      } else {
        const checks = [
          ...savePorts.map((port) => ({ type: "tcp" as const, params: { port }, enabled: true })),
          ...desired.map((c) => ({ ...c, enabled: true })),
          ...desiredHttp.map((d) => d.check),
        ];
        saved = await createDevice({ ...body, ...(payload ? { snmp: payload } : {}), checks });
      }
      await onSaved(saved);
    } catch (caught) {
      setBaseline(caught instanceof Error ? ((caught as BaselineError).baseline ?? working) : working);
      if (caught instanceof Error && (caught as HttpSaveError).httpForms) setHttp((caught as HttpSaveError).httpForms ?? http);
      setErrors(parseError(caught));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        ref={attachScrollbars}
        className="max-h-[90vh] overflow-y-auto sm:max-w-lg"
        aria-describedby={undefined}
        // Static backdrop: a click outside must not throw away the typed values.
        onInteractOutside={(e) => e.preventDefault()}
        // App restores focus to whatever opened the first dialog of a chain.
        onCloseAutoFocus={(e) => e.preventDefault()}
        onOpenAutoFocus={(e) => {
          e.preventDefault();
          nameRef.current?.focus();
        }}
      >
        <form onSubmit={(e) => void submit(e)} noValidate className="grid gap-4">
          <DialogHeader>
            <DialogTitle className="text-lg">{device ? `Edit ${device.name}` : "Add device"}</DialogTitle>
          </DialogHeader>
          {errors.general && (
            <Alert variant="destructive">
              <AlertDescription>{errors.general}</AlertDescription>
            </Alert>
          )}
          <Tabs value={tab} onValueChange={setTab}>
            <TabsList className="w-full">
              <TabsTrigger value="general">General</TabsTrigger>
              {vendor && <TabsTrigger value="parts">{`Parts${partsCount ? ` (${partsCount})` : ""}`}</TabsTrigger>}
              {!vendor && <TabsTrigger value="ports">{`Ports${ports.length ? ` (${ports.length})` : ""}`}</TabsTrigger>}
              {!vendor && <TabsTrigger value="http">{`HTTP${http.length ? ` (${http.length})` : ""}`}</TabsTrigger>}
              {!vendor && <TabsTrigger value="snmp">{`SNMP${snmp.version === "off" ? "" : ` (${snmp.version})`}`}</TabsTrigger>}
            </TabsList>
            <TabsContent value="general" className="grid gap-3 pt-2">
              <TextField
                id="device-name"
                label="Name"
                ref={nameRef}
                required
                value={form.name}
                onChange={set("name")}
                error={err("name")}
              />
              {vendor && (
                <>
                  <SelectField
                    id="device-service"
                    label="Service"
                    value={presetFor(form.url)?.name ?? OTHER_SERVICE}
                    onChange={(e) => chooseService(e.target.value)}
                  >
                    {PRESETS.map((p) => (
                      <option key={p.name} value={p.name} className={OPTION}>
                        {p.name}
                      </option>
                    ))}
                    <option value={OTHER_SERVICE} className={OPTION}>
                      Other status page
                    </option>
                  </SelectField>
                  <TextField
                    id="device-url"
                    label="Status page address"
                    required
                    className="font-mono"
                    placeholder="https://www.githubstatus.com"
                    value={form.url}
                    onChange={(e) => setAddress(e.target.value)}
                    error={err("url")}
                  />
                </>
              )}
              {vendor ? null : web ? (
                <TextField
                  id="device-url"
                  label="URL"
                  required
                  className="font-mono"
                  placeholder="https://sts.example.org/adfs"
                  value={form.url}
                  onChange={set("url")}
                  error={err("url")}
                />
              ) : (
                <TextField
                  id="device-host"
                  label="Host or IP"
                  required
                  className="font-mono"
                  placeholder="dc01.corp.local or 10.0.0.5"
                  value={form.host}
                  onChange={set("host")}
                  error={err("host")}
                />
              )}
              <SelectField
                id="device-kind"
                label="Kind"
                value={form.kind}
                disabled={device?.kind === "thirdparty"}
                onChange={(e) => {
                  const next = pick(KINDS, e.target.value, "other");
                  setForm((f) => changeKind(f, next));
                  if (next !== form.kind && (next === "thirdparty" || vendor)) setParts({ mode: parts.mode, picked: [] });
                }}
                error={err("kind")}
              >
                {kinds.map((value) => (
                  <option key={value} value={value} className={OPTION}>
                    {KIND_LABELS[value]}
                  </option>
                ))}
              </SelectField>
              {!web && !vendor && (
              <div className="grid grid-cols-2 gap-3">
                <SelectField
                  id="device-liveness"
                  label="Liveness check"
                  value={form.liveness}
                  onChange={(e) => setForm((f) => ({ ...f, liveness: pick(LIVENESS, e.target.value, "ping") }))}
                  error={err("liveness")}
                >
                  <option value="ping" className={OPTION}>
                    Ping
                  </option>
                  <option value="tcp" className={OPTION}>
                    TCP port
                  </option>
                </SelectField>
                {form.liveness === "tcp" && (
                  <TextField
                    id="device-liveness_port"
                    label="Liveness port"
                    type="number"
                    min={1}
                    max={65535}
                    value={form.liveness_port}
                    onChange={set("liveness_port")}
                    error={err("liveness_port")}
                  />
                )}
              </div>
              )}
              <div className="grid grid-cols-3 gap-3">
                <TextField
                  id="device-interval_s"
                  label="Interval (s)"
                  type="number"
                  min={vendor ? 30 : 2}
                  max={3600}
                  placeholder={vendor ? "120" : web ? WEB_INTERVAL_HINT : undefined}
                  value={form.interval_s}
                  onChange={set("interval_s")}
                  error={err("interval_s")}
                />
                <TextField
                  id="device-fail_threshold"
                  label="Fail threshold"
                  type="number"
                  min={1}
                  max={10}
                  placeholder={vendor ? "1" : undefined}
                  value={form.fail_threshold}
                  onChange={set("fail_threshold")}
                  error={err("fail_threshold")}
                />
                <TextField
                  id="device-timeout_ms"
                  label="Timeout (ms)"
                  type="number"
                  min={200}
                  max={10000}
                  placeholder={web || vendor ? WEB_TIMEOUT_HINT : undefined}
                  value={form.timeout_ms}
                  onChange={set("timeout_ms")}
                  error={err("timeout_ms")}
                />
              </div>
              <TextAreaField id="device-notes" label="Notes" rows={2} value={form.notes} onChange={set("notes")} error={err("notes")} />
            </TabsContent>
            <TabsContent value="parts" className="pt-2">
              <StatusPartsTab url={form.url} value={parts} onChange={setParts} error={partsError} />
            </TabsContent>
            <TabsContent value="ports" className="pt-2">
              <PortsTab
                ports={ports}
                onChange={setPorts}
                text={portText}
                onTextChange={setPortText}
                error={portError}
                onErrorChange={setPortError}
              />
            </TabsContent>
            <TabsContent value="http" className="pt-2">
              <HttpTab value={http} onChange={setHttp} deviceId={device?.id} error={httpError} />
            </TabsContent>
            <TabsContent value="snmp" className="pt-2">
              <SnmpTab value={snmp} onChange={setSnmp} current={device?.snmp} />
            </TabsContent>
          </Tabs>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={saving}>
              Cancel
            </Button>
            <Button type="submit" disabled={saving}>
              {saving ? "Saving..." : "Save"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
