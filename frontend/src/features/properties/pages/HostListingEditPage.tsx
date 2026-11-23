import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { ApiError } from "../../../shared/api";
import { AMENITIES, type PropertyType } from "../../../shared/types";
import { Button, Card, ErrorBanner, PageHeader } from "../../../shared/ui";
import { createProperty, getProperty, updateProperty, type PropertyInput } from "../api";

const TYPES: PropertyType[] = ["APARTMENT", "HOUSE", "CONDO", "CABIN", "VILLA", "PRIVATE_ROOM"];
const input = "mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm";

interface Form {
  title: string; description: string; property_type: PropertyType; address_line: string; neighborhood: string;
  city: string; state: string; capacity: string; bedrooms: string; bathrooms: string; nightly_price: string;
  cleaning_fee: string; latitude: string; longitude: string; status: "ACTIVE" | "INACTIVE"; amenities: string[];
}
const BLANK: Form = {
  title: "", description: "", property_type: "APARTMENT", address_line: "", neighborhood: "", city: "San Jose",
  state: "CA", capacity: "2", bedrooms: "1", bathrooms: "1", nightly_price: "100", cleaning_fee: "0", latitude: "",
  longitude: "", status: "ACTIVE", amenities: [],
};

const num = (s: string) => (s.trim() === "" ? undefined : Number(s));
function toInput(f: Form): PropertyInput {
  return {
    title: f.title, description: f.description || null, property_type: f.property_type,
    address_line: f.address_line || null, neighborhood: f.neighborhood || null, city: f.city, state: f.state || null,
    capacity: Number(f.capacity), bedrooms: Number(f.bedrooms), bathrooms: Number(f.bathrooms),
    nightly_price: Number(f.nightly_price), cleaning_fee: Number(f.cleaning_fee),
    latitude: num(f.latitude) ?? null, longitude: num(f.longitude) ?? null, amenities: f.amenities as never,
  };
}

export default function HostListingEditPage() {
  const { id } = useParams();
  const editing = Boolean(id);
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [form, setForm] = useState<Form>(BLANK);
  const [version, setVersion] = useState(1);
  const [saved, setSaved] = useState(false);

  const existing = useQuery({ queryKey: ["property-edit", id], queryFn: () => getProperty(id!), enabled: editing, gcTime: 0 });

  function load(p: NonNullable<typeof existing.data>["data"]) {
    setVersion(p.version);
    setForm({
      title: p.title, description: p.description ?? "", property_type: p.property_type,
      address_line: p.address_line ?? "", neighborhood: p.neighborhood ?? "", city: p.city, state: p.state ?? "",
      capacity: String(p.capacity), bedrooms: String(p.bedrooms), bathrooms: String(p.bathrooms),
      nightly_price: String(p.nightly_price), cleaning_fee: String(p.cleaning_fee),
      latitude: p.latitude == null ? "" : String(p.latitude), longitude: p.longitude == null ? "" : String(p.longitude),
      status: p.status === "INACTIVE" ? "INACTIVE" : "ACTIVE", amenities: p.amenities,
    });
  }
  useEffect(() => { if (existing.data) load(existing.data.data); }, [existing.data]);

  const save = useMutation({
    mutationFn: () => editing
      ? updateProperty(id!, version, { ...toInput(form), status: form.status })
      : createProperty(toInput(form)),
    onSuccess: (p) => {
      qc.invalidateQueries({ queryKey: ["my-listings"] });
      qc.invalidateQueries({ queryKey: ["property", p.property_id] });
      if (editing) { setVersion(p.version); setSaved(true); } else navigate(`/host/listings/${p.property_id}/availability`);
    },
  });

  // Someone (another tab, an admin) changed the listing since we loaded it: tell the host, offer to reload.
  const conflict = save.error instanceof ApiError && save.error.code === "VERSION_CONFLICT" ? save.error : null;
  async function reload() {
    const fresh = await existing.refetch();
    if (fresh.data) { load(fresh.data.data); save.reset(); }
  }

  const set = <K extends keyof Form>(k: K, v: Form[K]) => { setSaved(false); setForm((f) => ({ ...f, [k]: v })); };
  const submit = (e: FormEvent) => { e.preventDefault(); setSaved(false); save.mutate(); };
  const field = (label: string, k: keyof Form, type = "text", extra: object = {}) => (
    <label className="block text-sm">{label}
      <input className={input} type={type} value={form[k] as string} onChange={(e) => set(k, e.target.value as never)} {...extra} />
    </label>
  );

  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader title={editing ? "Edit listing" : "New listing"}
        subtitle={editing ? `Version ${version}: saving fails with a conflict if someone else changed it first` : undefined}
        actions={editing ? <Link to={`/host/listings/${id}/availability`}><Button variant="secondary">Availability</Button></Link> : undefined} />
      <ErrorBanner error={existing.error} />
      <form onSubmit={submit}>
        <Card className="space-y-4">
          {field("Title", "title", "text", { required: true, minLength: 3, maxLength: 200 })}
          <label className="block text-sm">Description
            <textarea className={input} rows={4} value={form.description} onChange={(e) => set("description", e.target.value)} />
          </label>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block text-sm">Type
              <select className={input} value={form.property_type} onChange={(e) => set("property_type", e.target.value as PropertyType)}>
                {TYPES.map((t) => <option key={t} value={t}>{t.replace("_", " ").toLowerCase()}</option>)}
              </select>
            </label>
            {editing && (
              <label className="block text-sm">Status
                <select className={input} value={form.status} onChange={(e) => set("status", e.target.value as Form["status"])}>
                  <option value="ACTIVE">Active (searchable)</option>
                  <option value="INACTIVE">Inactive (hidden from search)</option>
                </select>
              </label>
            )}
            {field("City", "city", "text", { required: true })}
            {field("State", "state")}
            {field("Neighborhood", "neighborhood")}
            {field("Address", "address_line")}
            {field("Capacity (guests)", "capacity", "number", { min: 1, max: 50, required: true })}
            {field("Bedrooms", "bedrooms", "number", { min: 0, max: 50 })}
            {field("Bathrooms", "bathrooms", "number", { min: 0, step: 0.5 })}
            {field("Nightly price (USD)", "nightly_price", "number", { min: 0.01, step: 0.01, required: true })}
            {field("Cleaning fee (USD)", "cleaning_fee", "number", { min: 0, step: 0.01 })}
            {field("Latitude", "latitude", "number", { step: "any" })}
            {field("Longitude", "longitude", "number", { step: "any" })}
          </div>
          <fieldset>
            <legend className="mb-1 text-sm">Amenities</legend>
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              {AMENITIES.map((a) => (
                <label key={a} className="flex items-center gap-1 text-sm">
                  <input type="checkbox" checked={form.amenities.includes(a)}
                    onChange={() => set("amenities", form.amenities.includes(a) ? form.amenities.filter((x) => x !== a) : [...form.amenities, a])} />
                  {a.replace("_", " ")}
                </label>
              ))}
            </div>
          </fieldset>

          {conflict ? (
            <div role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
              <p className="font-medium">This listing was changed by someone else (VERSION_CONFLICT)</p>
              <p className="mt-1">
                You were editing version {String(conflict.details.sent_version)}, the current version is {String(conflict.details.current_version)}.
                Your changes were NOT saved.
              </p>
              <div className="mt-2 flex gap-2">
                <Button type="button" variant="secondary" onClick={reload}>Reload latest version</Button>
              </div>
              {conflict.traceId && <p className="mt-1 font-mono text-xs">trace {conflict.traceId}</p>}
            </div>
          ) : <ErrorBanner error={save.error} />}
          {saved && <p role="status" className="text-sm text-emerald-700">Saved. Now at version {version}.</p>}
          <div className="flex gap-2">
            <Button type="submit" loading={save.isPending}>{editing ? "Save changes" : "Create listing"}</Button>
            <Link to="/host/listings"><Button type="button" variant="ghost">Back to listings</Button></Link>
          </div>
        </Card>
      </form>
    </div>
  );
}
