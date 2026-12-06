// Working login from Phase 1 so everyone can sign in with seed accounts. Owner B may restyle/extend.
import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { useAuth } from "../../../app/AuthContext";
import type { Role } from "../../../shared/types";
import { Button, Card, ErrorBanner } from "../../../shared/ui";

export default function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from;
  const [role, setRole] = useState<Role>("guest");
  const [email, setEmail] = useState("guest1@stayshare.dev");
  const [password, setPassword] = useState(import.meta.env.DEV ? "password123" : "");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password, role);
      navigate(from ?? (role === "host" ? "/host/listings" : "/destinations"), { replace: true });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  function pickRole(r: Role) {
    setRole(r);
    setEmail(`${r}1@stayshare.dev`);
  }

  return (
    <div className="login-page">
      <Card title="Log in to StayShare" className="login-card">
        <form onSubmit={submit} className="space-y-4">
          <div className="grid grid-cols-2 gap-2 rounded-lg bg-slate-100 p-1 text-sm">
            {(["guest", "host"] as const).map((r) => (
              <button key={r} type="button" onClick={() => pickRole(r)}
                className={`rounded-md py-1.5 capitalize ${role === r ? "bg-white font-medium shadow-sm" : "text-slate-600"}`}>
                {r}
              </button>
            ))}
          </div>
          <label className="block text-sm">Email
            <input value={email} onChange={(e) => setEmail(e.target.value)} type="email" required
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2" />
          </label>
          <label className="block text-sm">Password
            <input value={password} onChange={(e) => setPassword(e.target.value)} type="password" required
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2" />
          </label>
          <ErrorBanner error={error} />
          <Button type="submit" loading={busy} className="w-full">Log in</Button>
          <p className="text-center text-xs text-slate-500">
            {import.meta.env.DEV && <>Seed accounts: guest1..guest150 / host1..host60 @stayshare.dev, password <code>password123</code>. </>}
            <Link to="/signup" className="text-brand-600 hover:underline">Sign up</Link>
          </p>
        </form>
      </Card>
    </div>
  );
}
