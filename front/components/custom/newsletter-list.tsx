"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import { MailOpen, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { NotWired } from "@/components/custom/not-wired";
import { PageHeader } from "@/components/custom/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  mockCreateNewsletter,
  mockListNewsletters,
} from "@/lib/mock/newsletter";
import { hasRole, NEWSLETTER_SENDERS } from "@/lib/roles";
import type { NewsletterOut, NewsletterStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

export const newsletterStatusLabel: Record<NewsletterStatus, string> = {
  draft: "Brouillon",
  scheduled: "Programmée",
  sending: "Envoi en cours",
  sent: "Envoyée",
  canceled: "Annulée",
  failed: "Échec",
};

export function NewsletterStatusBadge({
  status,
}: {
  status: NewsletterStatus;
}) {
  return (
    <Badge
      variant={
        status === "failed"
          ? "destructive"
          : status === "sent"
            ? "default"
            : "outline"
      }
      className={cn(
        status === "scheduled" && "border-primary text-primary",
        status === "sending" && "animate-pulse"
      )}
    >
      {newsletterStatusLabel[status]}
    </Badge>
  );
}

const FILTERS: { key: "all" | NewsletterStatus; label: string }[] = [
  { key: "all", label: "Toutes" },
  { key: "draft", label: "Brouillons" },
  { key: "scheduled", label: "Programmées" },
  { key: "sent", label: "Envoyées" },
];

const day = (iso: string) =>
  format(new Date(iso), "d MMM yyyy 'à' HH:mm", { locale: fr });

function when(n: NewsletterOut) {
  if (n.status === "scheduled" && n.scheduled_at)
    return `Envoi prévu le ${day(n.scheduled_at)}`;
  if (n.status === "sent" && n.finished_at)
    return `Envoyée le ${day(n.finished_at)}`;
  if (n.status === "sending" && n.started_at)
    return `Envoi lancé le ${day(n.started_at)}`;
  return `Modifiée le ${day(n.updated_at)}`;
}

/** `/newsletter` (#262): writers see every newsletter; senders also send. */
export function NewsletterList() {
  const user = useAuth();
  const router = useRouter();
  const [items, setItems] = useState<NewsletterOut[] | null>(null);
  const [filter, setFilter] = useState<(typeof FILTERS)[number]["key"]>("all");
  const [creating, setCreating] = useState(false);
  const canSend = hasRole(user, ...NEWSLETTER_SENDERS);

  useEffect(() => {
    mockListNewsletters().then(setItems);
  }, []);

  async function create() {
    setCreating(true);
    const n = await mockCreateNewsletter({
      id: user.id,
      firstname: user.firstname,
      name: user.name,
      username: user.username,
    });
    router.push(`/newsletter/edit/${n.id}`);
  }

  const shown =
    items?.filter((n) => filter === "all" || n.status === filter) ?? null;

  return (
    <div className="flex flex-1 flex-col gap-4">
      <PageHeader
        title={
          <span className="inline-flex flex-wrap items-center gap-2">
            Newsletter <NotWired issue={261} />
          </span>
        }
        actions={
          <>
            {canSend && (
              <Button asChild variant="outline">
                <Link href="/newsletter/subscribers">
                  <MailOpen />
                  Abonnés externes
                </Link>
              </Button>
            )}
            <Button onClick={create} disabled={creating}>
              <Plus />
              Nouvelle newsletter
            </Button>
          </>
        }
      />
      {!canSend && (
        <p className="text-sm text-muted-foreground">
          Vous rédigez et testez les newsletters. L’envoi est réservé à la
          communication et aux admins.
        </p>
      )}
      <div className="flex flex-wrap gap-2" role="tablist">
        {FILTERS.map((f) => (
          <Button
            key={f.key}
            role="tab"
            aria-selected={filter === f.key}
            size="sm"
            variant={filter === f.key ? "default" : "outline"}
            onClick={() => setFilter(f.key)}
          >
            {f.label}
          </Button>
        ))}
      </div>
      {shown === null ? (
        <div className="grid gap-2">
          <Skeleton className="h-20" />
          <Skeleton className="h-20" />
        </div>
      ) : shown.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">
          Aucune newsletter ici.
        </p>
      ) : (
        <ul className="grid gap-2">
          {shown.map((n) => (
            <li key={n.id}>
              <Card className="py-0 transition-colors hover:bg-muted/40">
                <CardContent className="p-0">
                  <Link
                    href={
                      n.status === "sent"
                        ? `/newsletter/${n.id}`
                        : `/newsletter/edit/${n.id}`
                    }
                    className="flex flex-col gap-1 p-4 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="grid gap-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium">
                          {n.subject || "(sans objet)"}
                        </span>
                        <NewsletterStatusBadge status={n.status} />
                      </div>
                      <p className="text-xs text-muted-foreground">
                        {when(n)}
                        {n.author &&
                          ` · par ${n.author.firstname} ${n.author.name}`}
                      </p>
                    </div>
                    {(n.status === "sent" || n.status === "sending") && (
                      <p className="text-sm text-muted-foreground tabular-nums">
                        {n.sent_count} / {n.recipients_count} envoyés
                        {n.failed_count > 0 && (
                          <span className="text-destructive">
                            {" "}
                            · {n.failed_count} échec
                            {n.failed_count > 1 ? "s" : ""}
                          </span>
                        )}
                      </p>
                    )}
                  </Link>
                </CardContent>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
