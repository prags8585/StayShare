// Every route is registered here in Phase 1 (main.md Phase 1 route table). PROTECTED: contract PR only.
// Owners edit only the page files inside their own features/<area>/pages folder.
import { createBrowserRouter, Navigate } from "react-router-dom";

import AiAssistantPage from "../features/ai/pages/AssistantPage";
import AiAssistantTaskPage from "../features/ai/pages/AssistantTaskPage";
import AiReviewPage from "../features/ai/pages/ReviewPage";
import HostAssistantPage from "../features/ai/pages/HostAssistantPage";
import HostReservationsPage from "../features/bookings/pages/HostReservationsPage";
import TripDetailPage from "../features/bookings/pages/TripDetailPage";
import TripsPage from "../features/bookings/pages/TripsPage";
import DestinationsPage from "../features/properties/pages/DestinationsPage";
import AiDashboardPage from "../features/dashboards/pages/AiDashboardPage";
import GuestDashboardPage from "../features/dashboards/pages/GuestDashboardPage";
import HostDashboardPage from "../features/dashboards/pages/HostDashboardPage";
import PlatformDashboardPage from "../features/dashboards/pages/PlatformDashboardPage";
import TraceDetailPage from "../features/dashboards/pages/TraceDetailPage";
import TraceSearchPage from "../features/dashboards/pages/TraceSearchPage";
import InboxPage from "../features/messaging/pages/InboxPage";
import ThreadPage from "../features/messaging/pages/ThreadPage";
import HostAvailabilityPage from "../features/properties/pages/HostAvailabilityPage";
import HostListingEditPage from "../features/properties/pages/HostListingEditPage";
import HostListingsPage from "../features/properties/pages/HostListingsPage";
import PropertyDetailPage from "../features/properties/pages/PropertyDetailPage";
import SavedPage from "../features/properties/pages/SavedPage";
import SearchPage from "../features/properties/pages/SearchPage";
import HostReviewsPage from "../features/reviews/pages/HostReviewsPage";
import NewReviewPage from "../features/reviews/pages/NewReviewPage";
import LoginPage from "../features/users/pages/LoginPage";
import ProfilePage from "../features/users/pages/ProfilePage";
import SignupPage from "../features/users/pages/SignupPage";
import { useAuth } from "./AuthContext";
import { Layout } from "./Layout";
import { RequireAuth } from "./RequireAuth";

function Home() {
  const { session } = useAuth();
  if (!session) return <Navigate to="/login" replace />;
  return (
  <Navigate
    to={session.role === "host" ? "/host/listings" : "/destinations"}
    replace
  />
);
}

const guest = (el: JSX.Element) => <RequireAuth role="guest">{el}</RequireAuth>;
const host = (el: JSX.Element) => <RequireAuth role="host">{el}</RequireAuth>;
const any = (el: JSX.Element) => <RequireAuth>{el}</RequireAuth>;

export const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: "/", element: <Home /> },
      // users (B)
      { path: "/login", element: <LoginPage /> },
      { path: "/signup", element: <SignupPage /> },
      { path: "/profile", element: any(<ProfilePage />) },
      // properties (B)
      { path: "/search", element: any(<SearchPage />) },
      { path: "/destinations", element: guest(<DestinationsPage />) },
      { path: "/properties/:id", element: any(<PropertyDetailPage />) },
      { path: "/saved", element: guest(<SavedPage />) },
      { path: "/host/listings", element: host(<HostListingsPage />) },
      { path: "/host/listings/new", element: host(<HostListingEditPage />) },
      { path: "/host/listings/:id", element: host(<HostListingEditPage />) },
      { path: "/host/listings/:id/availability", element: host(<HostAvailabilityPage />) },
      // bookings (C)
      { path: "/trips", element: guest(<TripsPage />) },
      { path: "/trips/:reservationId", element: guest(<TripDetailPage />) },
      { path: "/host/reservations", element: host(<HostReservationsPage />) },
      // messaging + reviews (D)
      { path: "/messages", element: any(<InboxPage />) },
      { path: "/messages/:threadId", element: any(<ThreadPage />) },
      { path: "/reviews/new/:reservationId", element: guest(<NewReviewPage />) },
      { path: "/host/reviews", element: host(<HostReviewsPage />) },
      // dashboards (A)
      { path: "/dashboard/guest", element: guest(<GuestDashboardPage />) },
      { path: "/dashboard/host", element: host(<HostDashboardPage />) },
      { path: "/dashboard/platform", element: any(<PlatformDashboardPage />) },
      { path: "/dashboard/ai", element: any(<AiDashboardPage />) },
      { path: "/traces", element: any(<TraceSearchPage />) },
      { path: "/traces/:traceId", element: any(<TraceDetailPage />) },
      // ai (E)
      { path: "/assistant", element: guest(<AiAssistantPage />) },
      { path: "/assistant/review", element: guest(<AiReviewPage />) },
      { path: "/assistant/:taskId", element: guest(<AiAssistantTaskPage />) },
      { path: "/host/assistant", element: host(<HostAssistantPage />) },
      { path: "*", element: <Navigate to="/" replace /> },
    ],
  },
]);
