"use client";

import { Ticket } from "lucide-react";
import { useRouter } from "next/navigation";

import { useAuth } from "@/components/auth/AuthProvider";
import { Button } from "@/components/ui/button";
import { formatCents } from "@/lib/finance";
import {
  mockBuyTicket,
  mockHeldSeat,
  SEAT_HOLD_MINUTES,
} from "@/lib/mock/tickets";
import type { EventOut } from "@/lib/types";

/**
 * "Acheter un billet" for a paid event (#304): free registration answers 402
 * there. Checkout holds a seat for 30 minutes; the webhook registers the buyer.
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
  const me = useAuth();
  const router = useRouter();
  const held = mockHeldSeat(event.id, me.id);

  if (held)
    return (
      <Button
        size="sm"
        variant="outline"
        className={className}
        disabled
        title={`Place retenue ${SEAT_HOLD_MINUTES} minutes pendant le paiement`}
      >
        <Ticket /> Place retenue, paiement en cours
      </Button>
    );

  return (
    <Button
      size="sm"
      className={className}
      disabled={event.is_full}
      onClick={() =>
        router.push(
          mockBuyTicket(event.id, event.title, {
            id: me.id,
            firstname: me.firstname,
            name: me.name,
            username: me.username,
          })
        )
      }
    >
      <Ticket />
      {event.is_full
        ? "Complet"
        : `Acheter un billet · ${formatCents(priceCents)}`}
    </Button>
  );
}
