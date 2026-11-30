import { NavLink, Outlet, useNavigate } from "react-router-dom";

import { useAuth } from "./AuthContext";

const GUEST_LINKS = [
  ["/search", "Explore"],
  ["/assistant", "AI assistant"],
  ["/saved", "Saved"],
  ["/trips", "Trips"],
  ["/messages", "Messages"],
  ["/dashboard/guest", "Dashboard"],
] as const;

const HOST_LINKS = [
  ["/host/listings", "Listings"],
  ["/host/reservations", "Reservations"],
  ["/messages", "Messages"],
  ["/host/reviews", "Reviews"],
  ["/host/assistant", "AI assistant"],
  ["/dashboard/host", "Dashboard"],
] as const;

const OPS_LINKS = [
  ["/dashboard/platform", "Platform"],
  ["/dashboard/ai", "AI metrics"],
  ["/traces", "Traces"],
] as const;

export function Layout() {
  const { session, logout } = useAuth();
  const navigate = useNavigate();

  const links = session?.role === "host" ? HOST_LINKS : GUEST_LINKS;

  const link = ({ isActive }: { isActive: boolean }) =>
    `nav-link ${isActive ? "nav-link-active" : ""}`;

  return (
    <div className="app-shell">
      <header className="app-nav">
        <nav className="nav-inner">
          <NavLink to="/" className="brand">
            <span className="brand-mark">✦</span>
            StayShare
          </NavLink>

          {session && (
            <div className="nav-links">
              {links.map(([to, label]) => (
                <NavLink key={to} to={to} className={link}>
                  {label}
                </NavLink>
              ))}

              <span className="nav-divider" />

              {OPS_LINKS.map(([to, label]) => (
                <NavLink key={to} to={to} className={link}>
                  {label}
                </NavLink>
              ))}
            </div>
          )}

          <div className="nav-actions">
            {session ? (
              <>
                <NavLink to="/profile" className={link}>
                  {session.role === "host" ? "Host profile" : "Guest profile"}
                </NavLink>

                <button
                  className="nav-link"
                  onClick={() => {
                    logout();
                    navigate("/login");
                  }}
                >
                  Log out
                </button>
              </>
            ) : (
              <NavLink to="/login" className="nav-link nav-link-active">
                Log in
              </NavLink>
            )}
          </div>
        </nav>
      </header>

      <main className="page-shell">
        <Outlet />
      </main>
    </div>
  );
}