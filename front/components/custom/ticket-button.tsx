"use client";

import { Ticket } from "lucide-react";
import { useState, useTransition } from "react";

import { Button } from "@/components/ui/button";
import { ticketCheckout } from "@/lib/actions/payments";
import { formatCents } from "@/lib/finance";
import { goToCheckout } from "@/lib/payments";
import type { EventOut } from "@/lib/types";

/**
 * "Acheter un billet" for a paid event (#304): free registration answers 402
 * there. Checkout holds a seat for 30 minutes; the webhook registers the buyer,
 * and Stripe sends them back to /event/{id}?paid=1.
 */
export function TicketButton({
  event,
  priceCents,
  className,
}: {
  event: EventOut;
  priceCents: number;
  className?: string;
}) {
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);

  return (
    <>
      <Button
        size="sm"
        className={className}
        disabled={event.is_full || pending}
        onClick={() =>
          startTransition(async () => {
            const res = await ticketCheckout(event.id);
            if (!res.ok) return setError(res.error);
            goToCheckout(res.data.url);
          })
        }
      >
        <Ticket />
        {event.is_full
          ? "Complet"
          : pending
            ? "Redirection…"
            : `Acheter un billet · ${formatCents(priceCents)}`}
      </Button>
      {error && (
        <p role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
    </>
  );
}
