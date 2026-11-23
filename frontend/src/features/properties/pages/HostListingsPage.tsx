import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { useAuth } from "../../../app/AuthContext";
import { LiveToast } from "../../realtime";
import { Badge, Button, ErrorBanner, PageHeader, Table, type Column } from "../../../shared/ui";
import { deleteProperty, money, searchProperties, type PropertySummary } from "../api";
import { CacheBadge, Stars } from "../components";

export default function HostListingsPage() {
  const { session } = useAuth();
  const qc = useQueryClient();
  // host_id = me: property-service also returns my INACTIVE listings for me (and only for me)
  const list = useQuery({
    queryKey: ["my-listings", session?.id],
    queryFn: () => searchProperties({ host_id: session!.id, sort: "price_asc", page_size: 50 }),
  });
  const remove = useMutation({
    mutationFn: deleteProperty,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["my-listings"] }),
  });

  const columns: Column<PropertySummary>[] = [
    { key: "title", header: "Listing", render: (p) => (
      <div><Link className="font-medium hover:text-brand-600" to={`/properties/${p.property_id}`}>{p.title}</Link>
        <p className="text-xs text-slate-500">{p.city} · {p.property_type.toLowerCase().replace("_", " ")}</p></div>) },
    { key: "price", header: "Price", render: (p) => money(p.nightly_price) },
    { key: "cap", header: "Sleeps", render: (p) => p.capacity },
    { key: "rating", header: "Rating", render: (p) => <Stars rating={p.rating} count={p.review_count} /> },
    { key: "status", header: "Status", render: (p) => <Badge tone={p.status === "ACTIVE" ? "green" : "yellow"}>{p.status}</Badge> },
    { key: "actions", header: "", className: "text-right", render: (p) => (
      <div className="flex justify-end gap-2">
        <Link to={`/host/listings/${p.property_id}`}><Button variant="secondary">Edit</Button></Link>
        <Link to={`/host/listings/${p.property_id}/availability`}><Button variant="secondary">Availability</Button></Link>
        <Button variant="danger" loading={remove.isPending && remove.variables === p.property_id}
          onClick={() => { if (window.confirm(`Delete "${p.title}"?`)) remove.mutate(p.property_id); }}>Delete</Button>
      </div>) },
  ];

  return (
    <div>
      <LiveToast />
      <PageHeader title="My listings" subtitle={list.data ? `${list.data.data.total} listing(s)` : undefined}
        actions={<div className="flex items-center gap-3">
          {list.data && <CacheBadge cache={list.data.cache} ms={list.data.ms} />}
          <Link to="/host/listings/new"><Button>New listing</Button></Link></div>} />
      <ErrorBanner error={list.error ?? remove.error} />
      {list.data && (
        <Table rows={list.data.data.items} columns={columns} rowKey={(p) => p.property_id}
          empty="You have no listings yet. Create your first one." />
      )}
    </div>
  );
}
