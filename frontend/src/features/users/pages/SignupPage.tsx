import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { useAuth } from "../../../app/AuthContext";
import { ApiError, apiPost } from "../../../shared/api";
import type { Role } from "../../../shared/types";
import { Button, Card, ErrorBanner } from "../../../shared/ui";

const input = "mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm";

export default function SignupPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [role, setRole] = useState<Role>("guest");
  const [f, setF] = useState({ first_name: "", last_name: "", name: "", email: "", password: "", phone: "", location: "" });
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f, v: string) => setF((s) => ({ ...s, [k]: v }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const phone = f.phone.trim() || undefined;
      if (role === "guest") {
        await apiPost("/guests/create", { first_name: f.first_name, last_name: f.last_name, email: f.email,
          password: f.password, phone, location: f.location.trim() || undefined });
      } else {
        await apiPost("/hosts/create", { name: f.name, email: f.email, password: f.password, phone });
      }
      await login(f.email, f.password, role); // then sign in automatically
      navigate(role === "host" ? "/host/listings" : "/search", { replace: true });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const fieldErrors = error instanceof ApiError && Array.isArray(error.details.fields)
    ? (error.details.fields as { field: string; message: string }[]) : [];

  return (
    <div className="mx-auto max-w-md">
      <Card title="Create your StayShare account">
        <form onSubmit={submit} className="space-y-4">
          <div className="grid grid-cols-2 gap-2 rounded-lg bg-slate-100 p-1 text-sm">
            {(["guest", "host"] as const).map((r) => (
              <button key={r} type="button" onClick={() => setRole(r)}
                className={`rounded-md py-1.5 ${role === r ? "bg-white font-medium shadow-sm" : "text-slate-600"}`}>
                {r === "guest" ? "I want to travel" : "I want to host"}
              </button>
            ))}
          </div>
          {role === "guest" ? (
            <div className="grid grid-cols-2 gap-3">
              <label className="block text-sm">First name
                <input className={input} required value={f.first_name} onChange={(e) => set("first_name", e.target.value)} />
              </label>
              <label className="block text-sm">Last name
                <input className={input} required value={f.last_name} onChange={(e) => set("last_name", e.target.value)} />
              </label>
            </div>
          ) : (
            <label className="block text-sm">Name
              <input className={input} required value={f.name} onChange={(e) => set("name", e.target.value)} />
            </label>
          )}
          <label className="block text-sm">Email
            <input className={input} type="email" required value={f.email} onChange={(e) => set("email", e.target.value)} />
          </label>
          <label className="block text-sm">Password <span className="text-xs text-slate-500">(8+ characters)</span>
            <input className={input} type="password" required minLength={8} value={f.password}
              onChange={(e) => set("password", e.target.value)} />
          </label>
          <label className="block text-sm">Phone <span className="text-xs text-slate-500">(optional)</span>
            <input className={input} value={f.phone} onChange={(e) => set("phone", e.target.value)} />
          </label>
          {role === "guest" && (
            <label className="block text-sm">Home city <span className="text-xs text-slate-500">(optional)</span>
              <input className={input} value={f.location} onChange={(e) => set("location", e.target.value)} />
            </label>
          )}
          <ErrorBanner error={error} />
          {fieldErrors.length > 0 && (
            <ul className="list-disc pl-5 text-xs text-red-700">
              {fieldErrors.map((x) => <li key={x.field}>{x.field}: {x.message}</li>)}
            </ul>
          )}
          <Button type="submit" loading={busy} className="w-full">Sign up</Button>
          <p className="text-center text-xs text-slate-500">
            Already have an account? <Link to="/login" className="text-brand-600 hover:underline">Log in</Link>
          </p>
        </form>
      </Card>
    </div>
  );
}
