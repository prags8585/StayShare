// App shell: top nav switches between guest and host links. PROTECTED: contract PR only.
import { NavLink, Outlet, useNavigate } from "react-router-dom";

import { useAuth } from "./AuthContext";

const GUEST_LINKS = [
  ["/search", "Search"], ["/assistant", "AI assistant"], ["/saved", "Saved"], ["/trips", "Trips"],
  ["/messages", "Messages"], ["/dashboard/guest", "Dashboard"],
] as const;
const HOST_LINKS = [
  ["/host/listings", "Listings"], ["/host/reservations", "Reservations"], ["/messages", "Messages"],
  ["/host/reviews", "Reviews"], ["/host/assistant", "AI assistant"], ["/dashboard/host", "Dashboard"],
] as const;
const OPS_LINKS = [["/dashboard/platform", "Platform"], ["/dashboard/ai", "AI metrics"], ["/traces", "Traces"]] as const;

export function Layout() {
  const { session, logout } = useAuth();
  const navigate = useNavigate();
  const links = session?.role === "host" ? HOST_LINKS : GUEST_LINKS;
  const link = ({ isActive }: { isActive: boolean }) =>
    `rounded-md px-3 py-1.5 text-sm ${isActive ? "bg-brand-50 font-medium text-brand-700" : "text-slate-600 hover:bg-slate-100"}`;

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-10 border-b border-slate-200 bg-white/90 backdrop-blur">
        <nav className="mx-auto flex max-w-6xl flex-wrap items-center gap-1 px-4 py-2">
          <NavLink to="/" className="mr-4 text-lg font-bold text-brand-600">StayShare</NavLink>
          {session && links.map(([to, label]) => <NavLink key={to} to={to} className={link}>{label}</NavLink>)}
          <span className="mx-2 h-5 w-px bg-slate-200" />
          {session && OPS_LINKS.map(([to, label]) => <NavLink key={to} to={to} className={link}>{label}</NavLink>)}
          <div className="ml-auto flex items-center gap-2 text-sm">
            {session ? (
              <>
                <NavLink to="/profile" className={link}>{session.role === "host" ? "Host" : "Guest"} profile</NavLink>
                <button className="rounded-md px-3 py-1.5 text-slate-600 hover:bg-slate-100"
                  onClick={() => { logout(); navigate("/login"); }}>Log out</button>
              </>
            ) : (
              <NavLink to="/login" className={link}>Log in</NavLink>
            )}
          </div>
        </nav>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-8">
        <Outlet />
      </main>
    </div>
  );
}
