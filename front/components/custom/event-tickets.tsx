"use client";

import { format } from "date-fns";
import { Undo2 } from "lucide-react";
import { useEffect, useState } from "react";

import { NotWired } from "@/components/custom/not-wired";
import { RefundDialog } from "@/components/custom/payment-dialogs";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { formatCents } from "@/lib/finance";
import { methodLabel, statusLabel } from "@/lib/mock/payments";
import { mockTickets } from "@/lib/mock/tickets";
import { fullName } from "@/lib/roles";
import type { PaymentOut } from "@/lib/types";

/**
 * The event's ticket list (#305), for finance roles and the event's staff:
 * who paid, how, and refunds. Unregistering refunds nothing by itself.
 */
export function EventTickets({ eventId }: { eventId: number }) {
  const [tickets, setTickets] = useState<PaymentOut[] | null>(null);
  const [refunding, setRefunding] = useState<PaymentOut | null>(null);
  const [version, setVersion] = useState(0);

  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the refetch trigger
  useEffect(() => {
    let live = true;
    mockTickets(eventId).then((t) => live && setTickets(t));
    return () => {
      live = false;
    };
  }, [eventId, version]);

  const paid = (tickets ?? []).filter(
    (t) => t.status === "succeeded" || t.status === "partially_refunded"
  );
  const collected = paid.reduce(
    (s, t) => s + t.amount_cents - t.refunded_cents,
    0
  );

  return (
    <section className="flex flex-col gap-2 border-t border-border pt-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-semibold">Billets</h2>
        <NotWired issue={302} />
        {tickets && (
          <span className="ml-auto text-xs text-muted-foreground">
            {paid.length} vendu(s) · {formatCents(collected)}
          </span>
        )}
      </div>
      {tickets === null ? (
        <Skeleton className="h-12" />
      ) : tickets.length === 0 ? (
        <p className="text-xs text-muted-foreground">Aucun billet.</p>
      ) : (
        <ul className="flex flex-col gap-1 text-sm">
          {tickets.map((t) => (
            <li key={t.id} className="flex items-center gap-2">
              <span className="flex-1 truncate">
                {t.user ? fullName(t.user) : (t.payer_name ?? "—")}
              </span>
              <span className="text-xs text-muted-foreground">
                {methodLabel[t.method]} ·{" "}
                {format(new Date(t.paid_at ?? t.created_at), "dd/MM")} ·{" "}
                {statusLabel[t.status]}
              </span>
              <span className="w-16 text-right tabular-nums">
                {formatCents(t.amount_cents - t.refunded_cents)}
              </span>
              {(t.status === "succeeded" ||
                t.status === "partially_refunded") && (
                <Button
                  variant="ghost"
                  size="icon"
                  className="size-7"
                  aria-label="Rembourser ce billet"
                  onClick={() => setRefunding(t)}
                >
                  <Undo2 className="size-3.5" />
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      <RefundDialog
        payment={refunding}
        onOpenChange={(v) => !v && setRefunding(null)}
        onRefunded={() => {
          setRefunding(null);
          setVersion((v) => v + 1);
        }}
      />
    </section>
  );
}
