"use server";

import { revalidatePath } from "next/cache";

import { type ActionResult, apiJson, query, toActionError } from "@/lib/api";
import type {
  EventOut,
  ManualPaymentIn,
  MemberStatusOut,
  MembershipPlanOut,
  MyMembershipOut,
  Page,
  PaymentKind,
  PaymentMethod,
  PaymentOut,
  PaymentRequestOut,
  PaymentStatus,
  TicketOut,
} from "@/lib/types";

// F11: payments, dues, payment requests and tickets. A checkout answers the
// Stripe Checkout URL; only the webhook marks a payment paid.

async function call<T>(fn: () => Promise<T>): Promise<ActionResult<T>> {
  try {
    const data = await fn();
    revalidatePath("/", "layout");
    return { ok: true, data } as ActionResult<T>;
  } catch (err) {
    return toActionError(err);
  }
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  body: body === undefined ? undefined : JSON.stringify(body),
});

type Url = { url: string };

// --- Payments ---

export async function listPayments(f: {
  kind?: PaymentKind;
  status?: PaymentStatus;
  method?: PaymentMethod;
  fiscal_year?: number;
  from?: string;
  to?: string;
  offset?: number;
  limit?: number;
}) {
  return call(() =>
    apiJson<Page<PaymentOut>>(`/payment/${query({ limit: 50, ...f })}`)
  );
}

export async function listMyPayments() {
  return call(() => apiJson<Page<PaymentOut>>("/payment/me?limit=20"));
}

export async function recordManualPayment(body: ManualPaymentIn) {
  return call(() => apiJson<PaymentOut>("/payment/manual", json("POST", body)));
}

/** Without an amount, refunds what is left. */
export async function refundPayment(id: number, amount_cents: number | null) {
  return call(() =>
    apiJson<PaymentOut>(`/payment/${id}/refund`, json("POST", { amount_cents }))
  );
}

// --- Dues ---

export async function listPlans(includeArchived = false) {
  return call(() =>
    apiJson<Page<MembershipPlanOut>>(
      `/membership/plan/${query({ include_archived: includeArchived, limit: 100 })}`
    )
  );
}

export async function savePlan(
  id: number | undefined,
  body: Partial<Omit<MembershipPlanOut, "id">>
) {
  return call(() =>
    apiJson<MembershipPlanOut>(
      id ? `/membership/plan/${id}` : "/membership/plan/",
      json(id ? "PUT" : "POST", body)
    )
  );
}

export async function deletePlan(id: number) {
  return call(() => apiJson(`/membership/plan/${id}`, { method: "DELETE" }));
}

export async function getMyMembership() {
  return call(() => apiJson<MyMembershipOut>("/membership/me"));
}

export async function listMemberStatuses(f: {
  status?: MemberStatusOut["status"];
  q?: string;
}) {
  return call(() =>
    apiJson<Page<MemberStatusOut>>(`/membership/${query({ ...f, limit: 200 })}`)
  );
}

export async function duesCheckout(
  planId: number,
  mode: "one_off" | "subscription"
) {
  return call(() =>
    apiJson<Url>(
      "/payment/dues/checkout",
      json("POST", { plan_id: planId, mode })
    )
  );
}

/** The Stripe customer portal, to change or cancel a subscription. */
export async function billingPortal() {
  return call(() => apiJson<Url>("/payment/portal", { method: "POST" }));
}

// --- Payment requests ---

export async function listMyRequests() {
  return call(() =>
    apiJson<Page<PaymentRequestOut>>("/payment/request/me?limit=50")
  );
}

export async function listRequests(active?: boolean) {
  return call(() =>
    apiJson<Page<PaymentRequestOut>>(
      `/payment/request/${query({ active, limit: 100 })}`
    )
  );
}

export async function getRequest(id: number) {
  return call(() => apiJson<PaymentRequestOut>(`/payment/request/${id}`));
}

export type RequestInput = {
  title: string;
  description: string | null;
  amount_cents: number | null;
  audience: "members" | "public";
  user_ids?: number[];
  expires_at: string | null;
  max_payments: number | null;
};

export async function createRequest(body: RequestInput) {
  return call(() =>
    apiJson<PaymentRequestOut>("/payment/request/", json("POST", body))
  );
}

export async function updateRequest(
  id: number,
  body: Partial<Omit<RequestInput, "audience" | "user_ids">> & {
    active?: boolean;
    add_user_ids?: number[];
  }
) {
  return call(() =>
    apiJson<PaymentRequestOut>(`/payment/request/${id}`, json("PUT", body))
  );
}

export async function deleteRequest(id: number) {
  return call(() => apiJson(`/payment/request/${id}`, { method: "DELETE" }));
}

export async function requestCheckout(id: number, amount_cents: number | null) {
  return call(() =>
    apiJson<Url>(
      `/payment/request/${id}/checkout`,
      json("POST", { amount_cents })
    )
  );
}

// --- Event tickets ---

export async function setEventPrice(eventId: number, cents: number | null) {
  return call(() =>
    cents === null
      ? apiJson(`/event/${eventId}/price`, { method: "DELETE" })
      : apiJson(`/event/${eventId}/price`, json("PUT", { amount_cents: cents }))
  );
}

export async function ticketCheckout(eventId: number) {
  return call(() =>
    apiJson<Url>(`/event/${eventId}/checkout`, { method: "POST" })
  );
}

export async function listTickets(eventId: number) {
  return call(() =>
    apiJson<Page<TicketOut>>(`/event/${eventId}/tickets?limit=200`)
  );
}

/** Events with a ticket price, for recording a ticket paid by hand. */
export async function listPaidEvents() {
  return call(async () => {
    const page = await apiJson<Page<EventOut>>("/event/?limit=200");
    return page.items.filter((e) => e.price_cents);
  });
}
