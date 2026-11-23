import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useAuth } from "../../../app/AuthContext";
import { EmptyState, ErrorBanner, PageHeader } from "../../../shared/ui";
import { saveProperty, savedProperties } from "../api";
import { PropertyCard } from "../components";

export default function SavedPage() {
  const { session } = useAuth();
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["saved", session?.id], queryFn: () => savedProperties(session!.id) });
  const unsave = useMutation({
    mutationFn: (id: string) => saveProperty(id, false),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["saved"] });
      qc.invalidateQueries({ queryKey: ["saved-ids"] });
    },
  });

  return (
    <div>
      <PageHeader title="Saved stays" subtitle={list.data ? `${list.data.total} saved` : undefined} />
      <ErrorBanner error={list.error ?? unsave.error} />
      {list.data && list.data.items.length === 0 && (
        <EmptyState title="You have not saved any stays" hint="Use the ♡ Save button on the search page." />
      )}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {list.data?.items.map((p) => (
          <PropertyCard key={p.property_id} p={p} saved saving={unsave.isPending && unsave.variables === p.property_id}
            onToggleSave={() => unsave.mutate(p.property_id)} />
        ))}
      </div>
    </div>
  );
}
