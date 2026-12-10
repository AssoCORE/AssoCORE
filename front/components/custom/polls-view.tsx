"use client";

import { Plus } from "lucide-react";
import { useEffect, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { PageHeader } from "@/components/custom/page-header";
import { PollCard } from "@/components/custom/poll-card";
import { PollFormSheet } from "@/components/custom/poll-form-sheet";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  closePoll,
  deletePoll,
  listPolls,
  savePoll,
} from "@/lib/actions/polls";
import { setRealtimeTopics } from "@/lib/realtime";
import {
  hasRole,
  ROLE_ADMIN,
  ROLE_COMMUNICATION,
  ROLE_STAFF,
} from "@/lib/roles";
import type { PollOut } from "@/lib/types";

type Tab = "open" | "closed";

export function PollsView({ highlight }: { highlight: number | null }) {
  const me = useAuth();
  // Creators: staff, communication, admin. They also see live counts.
  const canCreate = hasRole(me, ROLE_STAFF, ROLE_COMMUNICATION, ROLE_ADMIN);
  const [tab, setTab] = useState<Tab>("open");
  const [polls, setPolls] = useState<PollOut[] | null>(null);
  const [version, setVersion] = useState(0);
  const [form, setForm] = useState<{ poll?: PollOut } | null>(null);
  const [error, setError] = useState<string | null>(null);

  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the refetch trigger
  useEffect(() => {
    let live = true;
    listPolls(tab).then((res) => {
      if (!live) return;
      setPolls(res.ok ? res.data : []);
      setError(res.ok ? null : res.error);
      if (highlight)
        requestAnimationFrame(() =>
          document
            .getElementById(`poll-${highlight}`)
            ?.scrollIntoView({ behavior: "smooth", block: "start" })
        );
    });
    return () => {
      live = false;
    };
  }, [tab, version, highlight]);

  // Live results: each open poll shown is a topic of the stream.
  const openIds = (polls ?? [])
    .filter((p) => p.is_open)
    .map((p) => `poll:${p.id}`)
    .join(",");
  useEffect(() => {
    setRealtimeTopics("polls", openIds ? openIds.split(",") : []);
    return () => setRealtimeTopics("polls", []);
  }, [openIds]);

  const refresh = () => setVersion((v) => v + 1);

  return (
    <div className="flex flex-1 flex-col gap-4 md:gap-6">
      <PageHeader
        title={
          <span className="inline-flex flex-wrap items-center gap-2">
            Sondages
          </span>
        }
        actions={
          canCreate && (
            <Button onClick={() => setForm({})}>
              <Plus />
              Nouveau sondage
            </Button>
          )
        }
      />

      <div className="flex gap-1" role="tablist">
        {(["open", "closed"] as const).map((t) => (
          <Button
            key={t}
            role="tab"
            aria-selected={tab === t}
            variant={tab === t ? "secondary" : "ghost"}
            size="sm"
            onClick={() => {
              setPolls(null);
              setTab(t);
            }}
          >
            {t === "open" ? "En cours" : "Clos"}
          </Button>
        ))}
      </div>

      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      {polls === null ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Skeleton className="h-56" />
          <Skeleton className="h-56" />
        </div>
      ) : polls.length === 0 ? (
        <p className="py-10 text-center text-sm text-muted-foreground">
          {tab === "open" ? "Aucun sondage en cours." : "Aucun sondage clos."}
        </p>
      ) : (
        <div className="grid items-start gap-4 lg:grid-cols-2">
          {polls.map((p) => (
            <PollCard
              key={`${p.id}-${version}`}
              initial={p}
              highlighted={p.id === highlight}
              onEdit={(poll) => setForm({ poll })}
              onClose={async (poll) => {
                if (
                  !window.confirm(
                    "Clore ce sondage maintenant ? Les résultats seront figés."
                  )
                )
                  return;
                const res = await closePoll(poll.id);
                if (!res.ok) setError(res.error);
                refresh();
              }}
              onDelete={async (poll) => {
                if (!window.confirm("Supprimer ce sondage et tous ses votes ?"))
                  return;
                const res = await deletePoll(poll.id);
                if (!res.ok) setError(res.error);
                refresh();
              }}
            />
          ))}
        </div>
      )}

      <PollFormSheet
        open={form !== null}
        onOpenChange={(v) => !v && setForm(null)}
        poll={form?.poll}
        onSubmit={async (body) => {
          const res = await savePoll(body, form?.poll?.id);
          if (!res.ok) return res.error;
          setForm(null);
          setTab("open");
          refresh();
          return null;
        }}
      />
    </div>
  );
}
