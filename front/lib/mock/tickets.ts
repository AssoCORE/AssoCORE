import { mockMember } from "@/lib/mock/directory";
import {
  mockCheckoutUrl,
  mockPaymentsWhere,
  mockRecordPayment,
} from "@/lib/mock/payments";
import type { MemberCard, PaymentOut } from "@/lib/types";

// Stand-in for #302: `event_prices` (no row = free), ticket payments, and the
// seat held for 30 minutes while Checkout is open. Tickets live in the payments
// mock, so refunds go through the same dialog as /payments. Wiring F11b means
// reading the price from EventOut, `POST /event/{id}/checkout`, and the event's
// ticket list route.

export const SEAT_HOLD_MINUTES = 30;

const prices = new Map<number, number>([[1, 1500]]);
/** payment id → event id, and the hold's end for pending tickets. */
const ticketEvent = new Map<number, number>();
const holds = new Map<number, string>();

export const mockPriceOf = (eventId: number) => prices.get(eventId) ?? null;

export function mockSetPrice(eventId: number, cents: number | null) {
  if (cents) prices.set(eventId, cents);
  else prices.delete(eventId);
}

const iso = (minutesAgo: number) =>
  new Date(Date.now() - minutesAgo * 60_000).toISOString();

function ticket(eventId: number, p: Omit<PaymentOut, "id" | "kind">) {
  const created = mockRecordPayment({ ...p, kind: "ticket" });
  ticketEvent.set(created.id, eventId);
  return created;
}

const base = {
  refunded_cents: 0,
  payer_name: null,
  description: "Billet — Assemblée générale",
  note: null,
};
ticket(1, {
  ...base,
  method: "stripe",
  status: "succeeded",
  amount_cents: 1500,
  user: mockMember(4),
  recorded_by: null,
  created_at: iso(3000),
  paid_at: iso(3000),
});
ticket(1, {
  ...base,
  method: "cash",
  status: "succeeded",
  amount_cents: 1500,
  user: mockMember(6),
  recorded_by: mockMember(1),
  created_at: iso(2000),
  paid_at: iso(2000),
});

export async function mockTickets(eventId: number) {
  await new Promise((r) => setTimeout(r, 250));
  return mockPaymentsWhere((p) => ticketEvent.get(p.id) === eventId);
}

/** The caller's seat still held by an open Checkout, if any. */
export function mockHeldSeat(eventId: number, userId: number) {
  const now = new Date().toISOString();
  return (
    mockPaymentsWhere(
      (p) =>
        ticketEvent.get(p.id) === eventId &&
        p.user?.id === userId &&
        p.status === "pending" &&
        (holds.get(p.id) ?? "") > now
    )[0] ?? null
  );
}

/**
 * `POST /event/{id}/checkout`: a pending ticket payment holding a seat, and the
 * Checkout URL. The server computes the amount from the event's price.
 */
export function mockBuyTicket(
  eventId: number,
  title: string,
  buyer: MemberCard
) {
  const description = `Billet — ${title}`;
  const p = ticket(eventId, {
    ...base,
    description,
    method: "stripe",
    status: "pending",
    amount_cents: mockPriceOf(eventId) ?? 0,
    user: buyer,
    recorded_by: null,
    created_at: new Date().toISOString(),
    paid_at: null,
  });
  holds.set(
    p.id,
    new Date(Date.now() + SEAT_HOLD_MINUTES * 60_000).toISOString()
  );
  return mockCheckoutUrl(description);
}
