"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import { Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useState, useTransition } from "react";

import { StatCard } from "@/components/custom/stat-card";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { deleteSubscriber, listSubscribers } from "@/lib/actions/newsletter";
import type { NewsletterSubscriberOut } from "@/lib/types";

/**
 * External subscribers (no account). Their access and erasure requests arrive
 * by email and are answered from here (#268).
 */
export function SubscribersAdmin({
  initial,
  counts,
}: {
  /** The first page, newest first. */
  initial: NewsletterSubscriberOut[];
  counts: { active: number; pending: number };
}) {
  const [subscribers, setSubscribers] = useState(initial);
  const [q, setQ] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<NewsletterSubscriberOut | null>(
    null
  );
  const [pending, startTransition] = useTransition();

  // The list filters in SQL through `?q=`.
  useEffect(() => {
    let live = true;
    const t = setTimeout(async () => {
      const r = await listSubscribers(q.trim() || undefined);
      if (!live) return;
      if (r.ok) setSubscribers(r.data.items);
      else setError(r.error);
    }, 250);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [q]);
  const shown = subscribers;

  function onDelete() {
    const target = toDelete;
    if (!target) return;
    startTransition(async () => {
      const r = await deleteSubscriber(target.id);
      if (!r.ok) {
        setError(r.error);
        setToDelete(null);
        return;
      }
      setSubscribers((list) => list.filter((s) => s.id !== target.id));
      setToDelete(null);
    });
  }

  return (
    <div className="flex flex-1 flex-col gap-4 md:gap-6">
      <header className="flex flex-wrap items-center gap-2">
        <h1 className="text-xl font-semibold">Abonnés externes</h1>
      </header>

      <div className="grid gap-4 sm:grid-cols-2">
        <StatCard
          label="Abonnés confirmés"
          value={counts.active}
          accent="primary"
        />
        <StatCard label="En attente de confirmation" value={counts.pending} />
      </div>

      <Card className="min-h-0 flex-1">
        <CardContent className="flex flex-col gap-3 p-4 md:p-6">
          <p className="text-sm text-muted-foreground">
            Personnes inscrites sans compte via{" "}
            <Link
              href="/newsletter/subscribe"
              className="underline underline-offset-2"
            >
              le formulaire public
            </Link>
            . Les adresses non confirmées sont effacées après 7 jours.
          </p>
          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Rechercher une adresse ou un nom…"
              aria-label="Rechercher un abonné"
              className="pl-8"
            />
          </div>

          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          {shown.length === 0 ? (
            <p className="py-6 text-center text-sm text-muted-foreground">
              Aucun abonné.
            </p>
          ) : (
            <ul className="divide-y">
              {shown.map((s) => (
                <li
                  key={s.id}
                  className="flex flex-col gap-1 py-3 sm:flex-row sm:items-center sm:gap-4"
                >
                  <div className="flex min-w-0 flex-1 flex-col">
                    <span className="truncate text-sm font-medium">
                      {s.email}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {s.name ? `${s.name} · ` : ""}
                      {s.confirmed_at
                        ? `confirmé le ${format(new Date(s.confirmed_at), "d MMM yyyy", { locale: fr })}`
                        : "en attente de confirmation"}
                    </span>
                  </div>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="self-start text-destructive hover:text-destructive sm:self-auto"
                    onClick={() => setToDelete(s)}
                  >
                    <Trash2 />
                    Supprimer
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <AlertDialog
        open={toDelete !== null}
        onOpenChange={(v) => !v && setToDelete(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Supprimer {toDelete?.email} ?</AlertDialogTitle>
            <AlertDialogDescription>
              L’adresse et son historique de consentement sont effacés
              immédiatement. Pour revenir, la personne devra se réinscrire et
              confirmer à nouveau.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={pending}>Annuler</AlertDialogCancel>
            <AlertDialogAction
              onClick={(e) => {
                e.preventDefault();
                onDelete();
              }}
              disabled={pending}
              className="bg-destructive text-white hover:bg-destructive/90"
            >
              {pending ? "Suppression…" : "Supprimer"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
