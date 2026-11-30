"use client";

import { formatDistanceToNow } from "date-fns";
import { fr } from "date-fns/locale";
import { ChevronRight, Vote } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { SectionCard } from "@/components/custom/section-card";
import { Skeleton } from "@/components/ui/skeleton";
import { mockListPolls } from "@/lib/mock/polls";
import type { PollOut } from "@/lib/types";

/** Home page card (#235): open polls the user hasn't voted in yet. */
export function PendingPollsCard({ className }: { className?: string }) {
  const me = useAuth();
  const [polls, setPolls] = useState<PollOut[] | null>(null);

  useEffect(() => {
    let live = true;
    mockListPolls("open", { id: me.id, privileged: false }).then((list) => {
      if (live) setPolls(list.filter((p) => !p.has_voted));
    });
    return () => {
      live = false;
    };
  }, [me.id]);

  return (
    <SectionCard
      className={className}
      title="Sondages en attente"
      icon={<Vote className="size-4 text-primary" />}
    >
      {polls === null ? (
        <Skeleton className="h-16 w-full" />
      ) : polls.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          Vous avez répondu à tous les sondages en cours.
        </p>
      ) : (
        polls.map((p) => (
          <Link
            key={p.id}
            href={`/poll?open=${p.id}`}
            className="flex items-center gap-2 rounded-md border px-3 py-2 transition-colors hover:bg-muted"
          >
            <span className="flex min-w-0 flex-1 flex-col">
              <span className="truncate text-sm font-medium">{p.question}</span>
              {p.closes_at && (
                <span className="text-xs text-muted-foreground">
                  clôture{" "}
                  {formatDistanceToNow(new Date(p.closes_at), {
                    addSuffix: true,
                    locale: fr,
                  })}
                </span>
              )}
            </span>
            <ChevronRight className="size-4 text-muted-foreground" />
          </Link>
        ))
      )}
    </SectionCard>
  );
}
