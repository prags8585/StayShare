import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import { useAuth } from "../../../app/AuthContext";
import { apiPost } from "../../../shared/api";
import type { Guest, Host } from "../../../shared/types";
import { Badge, Button, Card, ErrorBanner, PageHeader } from "../../../shared/ui";

const input = "mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm";

export default function ProfilePage() {
  const { session, logout } = useAuth();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const isHost = session?.role === "host";
  const base = isHost ? "/hosts" : "/guests";
  const idKey = isHost ? "host_id" : "guest_id";

  const me = useQuery({
    queryKey: ["me", session?.actorId],
    queryFn: () => apiPost<Guest & Host>(`${base}/get`, { [idKey]: session!.id }),
  });
  const [f, setF] = useState({ first_name: "", last_name: "", name: "", phone: "", location: "", profile_photo_url: "" });
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    if (me.data) setF({
      first_name: me.data.first_name ?? "", last_name: me.data.last_name ?? "", name: me.data.name ?? "",
      phone: me.data.phone ?? "", location: me.data.location ?? "", profile_photo_url: me.data.profile_photo_url ?? "",
    });
  }, [me.data]);

  const save = useMutation({
    mutationFn: () => apiPost<Guest & Host>(`${base}/update`, isHost
      ? { host_id: session!.id, name: f.name, phone: f.phone || undefined, profile_photo_url: f.profile_photo_url || undefined }
      : { guest_id: session!.id, first_name: f.first_name, last_name: f.last_name, phone: f.phone || undefined,
          location: f.location || undefined, profile_photo_url: f.profile_photo_url || undefined }),
    onSuccess: (d) => { qc.setQueryData(["me", session?.actorId], d); setSaved(true); },
  });
  const remove = useMutation({
    mutationFn: () => apiPost(`/guests/delete`, { guest_id: session!.id }),
    onSuccess: () => { logout(); navigate("/login"); },
  });

  const set = (k: keyof typeof f, v: string) => { setSaved(false); setF((s) => ({ ...s, [k]: v })); };
  const submit = (e: FormEvent) => { e.preventDefault(); save.mutate(); };
  const d = me.data;

  return (
    <div className="mx-auto max-w-2xl">
      <PageHeader title={isHost ? "Host profile" : "My profile"} subtitle={d?.email} />
      <ErrorBanner error={me.error} />
      {d && (
        <div className="space-y-6">
          <Card title="Account">
            <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
              {isHost ? (
                <>
                  <div><dt className="text-slate-500">Verification</dt><dd><Badge tone={d.verification_status === "VERIFIED" ? "green" : "gray"}>{d.verification_status}</Badge></dd></div>
                  <div><dt className="text-slate-500">Response rate</dt><dd>{d.response_rate}%</dd></div>
                  <div><dt className="text-slate-500">Typical response</dt><dd>{d.response_time_minutes} min</dd></div>
                  <div><dt className="text-slate-500">Host since</dt><dd>{d.host_since}</dd></div>
                  <div><dt className="text-slate-500">Level</dt><dd>{d.access_level.toLowerCase()}</dd></div>
                </>
              ) : (
                <>
                  <div><dt className="text-slate-500">Bookings</dt><dd>{d.booking_count}</dd></div>
                  <div><dt className="text-slate-500">Saved stays</dt><dd>{d.saved_properties_count}</dd></div>
                  <div><dt className="text-slate-500">Member since</dt><dd>{String(d.profile_created_datetime).slice(0, 10)}</dd></div>
                </>
              )}
            </dl>
          </Card>
          <form onSubmit={submit}>
            <Card title="Edit profile" className="space-y-4">
              {isHost ? (
                <label className="block text-sm">Name
                  <input className={input} required value={f.name} onChange={(e) => set("name", e.target.value)} />
                </label>
              ) : (
                <div className="grid grid-cols-2 gap-3">
                  <label className="block text-sm">First name
                    <input className={input} required value={f.first_name} onChange={(e) => set("first_name", e.target.value)} />
                  </label>
                  <label className="block text-sm">Last name
                    <input className={input} required value={f.last_name} onChange={(e) => set("last_name", e.target.value)} />
                  </label>
                </div>
              )}
              <label className="block text-sm">Phone
                <input className={input} value={f.phone} onChange={(e) => set("phone", e.target.value)} />
              </label>
              {!isHost && (
                <label className="block text-sm">Home city
                  <input className={input} value={f.location} onChange={(e) => set("location", e.target.value)} />
                </label>
              )}
              <label className="block text-sm">Photo URL
                <input className={input} value={f.profile_photo_url} onChange={(e) => set("profile_photo_url", e.target.value)} />
              </label>
              <ErrorBanner error={save.error} />
              {saved && <p role="status" className="text-sm text-emerald-700">Profile saved.</p>}
              <Button type="submit" loading={save.isPending}>Save changes</Button>
            </Card>
          </form>
          {!isHost && (
            <Card title="Delete account">
              <p className="text-sm text-slate-600">Your account is deactivated and you are logged out. Booking history is kept.</p>
              <ErrorBanner error={remove.error} />
              <Button className="mt-3" variant="danger" loading={remove.isPending}
                onClick={() => { if (window.confirm("Delete your account?")) remove.mutate(); }}>
                Delete my account
              </Button>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
