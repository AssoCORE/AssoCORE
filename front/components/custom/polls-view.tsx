"use client";

import { Plus } from "lucide-react";
import { useEffect, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { NotWired } from "@/components/custom/not-wired";
import { PageHeader } from "@/components/custom/page-header";
import { PollCard } from "@/components/custom/poll-card";
import { PollFormSheet } from "@/components/custom/poll-form-sheet";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  mockClosePoll,
  mockDeletePoll,
  mockListPolls,
  mockSavePoll,
} from "@/lib/mock/polls";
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
  const viewer = { id: me.id, privileged: canCreate };

  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the refetch trigger
  useEffect(() => {
    let live = true;
    mockListPolls(tab, { id: me.id, privileged: canCreate }).then((list) => {
      if (!live) return;
      setPolls(list);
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
  }, [tab, version, highlight, me.id, canCreate]);

  const refresh = () => setVersion((v) => v + 1);

  return (
    <div className="flex flex-1 flex-col gap-4 md:gap-6">
      <PageHeader
        title={
          <span className="inline-flex flex-wrap items-center gap-2">
            Sondages <NotWired issue={231} />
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
              canManage={canCreate}
              onEdit={(poll) => setForm({ poll })}
              onClose={async (poll) => {
                if (
                  !window.confirm(
                    "Clore ce sondage maintenant ? Les résultats seront figés."
                  )
                )
                  return;
                await mockClosePoll(poll.id, viewer);
                refresh();
              }}
              onDelete={async (poll) => {
                if (!window.confirm("Supprimer ce sondage et tous ses votes ?"))
                  return;
                await mockDeletePoll(poll.id);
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
          await mockSavePoll(
            body,
            {
              ...viewer,
              card: {
                id: me.id,
                firstname: me.firstname,
                name: me.name,
                username: me.username,
              },
            },
            form?.poll?.id
          );
          setForm(null);
          setTab("open");
          refresh();
        }}
      />
    </div>
  );
}
