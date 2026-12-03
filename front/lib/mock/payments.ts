import { fiscalYearOf } from "@/lib/finance";
import { mockMember } from "@/lib/mock/directory";
import type {
  DuesStatus,
  MemberCard,
  MembershipPlanOut,
  MyMembershipOut,
  PaymentKind,
  PaymentMethod,
  PaymentOut,
  PaymentStatus,
} from "@/lib/types";

// Stand-in for #291 / #292 (and the F11b/c/d checkouts). There is no Stripe
// here: "checkout" sends the browser straight to /payment/success, where the
// mock "webhook" lands after a few polls. Wiring F11 means server actions that
// return the Checkout URL, and the success page polling the payment's status.

export const PAYMENT_MIN_CENTS = 100;
export const PAYMENT_MAX_CENTS = 1_000_000;

const daysAgo = (n: number) =>
  new Date(Date.now() - n * 24 * 60 * 60 * 1000).toISOString();
const wait = (ms = 300) => new Promise((r) => setTimeout(r, ms));
type Result<T> = { ok: true; data: T } | { ok: false; error: string };

export const kindLabel: Record<PaymentKind, string> = {
  dues: "Cotisation",
  ticket: "Billet",
  donation: "Don",
  request: "Demande de paiement",
  invoice: "Facture",
};

export const methodLabel: Record<PaymentMethod, string> = {
  stripe: "Carte (Stripe)",
  cash: "Espèces",
  cheque: "Chèque",
  transfer: "Virement",
};

export const statusLabel: Record<PaymentStatus, string> = {
  pending: "En attente",
  succeeded: "Payé",
  failed: "Échoué",
  canceled: "Annulé",
  refunded: "Remboursé",
  partially_refunded: "Remboursé en partie",
};

const plans: MembershipPlanOut[] = [
  {
    id: 1,
    name: "Adhésion annuelle",
    description:
      "Jusqu’à la fin de l’exercice, quel que soit le mois d’adhésion.",
    amount_cents: 2500,
    billing: "both",
    period: "fiscal_year",
    rolling_interval: null,
    rolling_count: null,
    active: true,
  },
  {
    id: 2,
    name: "Tarif réduit",
    description: "Étudiants et demandeurs d’emploi.",
    amount_cents: 1000,
    billing: "one_off",
    period: "fiscal_year",
    rolling_interval: null,
    rolling_count: null,
    active: true,
  },
  {
    id: 3,
    name: "Mensuelle",
    description: "Prélevée chaque mois, résiliable à tout moment.",
    amount_cents: 300,
    billing: "subscription",
    period: "rolling",
    rolling_interval: "month",
    rolling_count: 1,
    active: true,
  },
];

let nextId = 500;
const payments: PaymentOut[] = [];
function seed(
  p: Partial<PaymentOut> &
    Pick<PaymentOut, "kind" | "amount_cents" | "description">
) {
  payments.push({
    id: nextId++,
    method: "stripe",
    status: "succeeded",
    refunded_cents: 0,
    user: mockMember(3),
    payer_name: null,
    recorded_by: null,
    note: null,
    created_at: daysAgo(2),
    paid_at: daysAgo(2),
    ...p,
  });
}
seed({
  kind: "dues",
  amount_cents: 2500,
  description: "Cotisation — Adhésion annuelle",
  user: mockMember(1),
  created_at: daysAgo(40),
  paid_at: daysAgo(40),
});
seed({
  kind: "dues",
  amount_cents: 2500,
  description: "Cotisation — Adhésion annuelle",
  method: "cash",
  recorded_by: mockMember(1),
  user: mockMember(4),
  created_at: daysAgo(30),
  paid_at: daysAgo(30),
  note: "Payé au forum",
});
seed({
  kind: "ticket",
  amount_cents: 1500,
  description: "Billet — Gala 2026",
  user: mockMember(5),
  created_at: daysAgo(5),
  paid_at: daysAgo(5),
});
seed({
  kind: "ticket",
  amount_cents: 1500,
  description: "Billet — Gala 2026",
  user: mockMember(6),
  status: "refunded",
  refunded_cents: 1500,
  created_at: daysAgo(6),
  paid_at: daysAgo(6),
});
seed({
  kind: "donation",
  amount_cents: 5000,
  description: "Don",
  user: null,
  payer_name: "Sophie R.",
  created_at: daysAgo(9),
  paid_at: daysAgo(9),
});
seed({
  kind: "request",
  amount_cents: 1200,
  description: "Sortie au musée",
  user: mockMember(2),
  method: "cheque",
  recorded_by: mockMember(1),
  created_at: daysAgo(12),
  paid_at: daysAgo(12),
});
seed({
  kind: "dues",
  amount_cents: 300,
  description: "Cotisation — Mensuelle",
  user: mockMember(7),
  status: "failed",
  paid_at: null,
  created_at: daysAgo(1),
});
seed({
  kind: "ticket",
  amount_cents: 1500,
  description: "Billet — Gala 2026",
  user: mockMember(8),
  status: "pending",
  paid_at: null,
  created_at: new Date().toISOString(),
});

export const mockPlans = () => plans.map((p) => ({ ...p }));

export async function mockSavePlan(
  plan: MembershipPlanOut
): Promise<MembershipPlanOut> {
  await wait();
  const i = plans.findIndex((p) => p.id === plan.id);
  if (i >= 0) {
    plans[i] = plan;
    return plan;
  }
  const created = { ...plan, id: Date.now() };
  plans.push(created);
  return created;
}

export async function mockMyMembership(
  userId: number
): Promise<MyMembershipOut> {
  await wait();
  const fy = fiscalYearOf(new Date(), 9);
  // The bootstrap admin is up to date in the mock; everyone else has lapsed.
  if (userId === 1)
    return {
      up_to_date: true,
      current: {
        plan_name: "Adhésion annuelle",
        valid_from: daysAgo(40),
        valid_until: fy.end.toISOString(),
      },
      history: [
        {
          plan_name: "Adhésion annuelle",
          valid_from: daysAgo(400),
          valid_until: daysAgo(90),
        },
      ],
      subscription: null,
    };
  return {
    up_to_date: false,
    current: null,
    history: [
      {
        plan_name: "Tarif réduit",
        valid_from: daysAgo(450),
        valid_until: daysAgo(90),
      },
    ],
    subscription: null,
  };
}

export async function mockMyPayments(userId: number): Promise<PaymentOut[]> {
  await wait();
  return payments
    .filter((p) => p.user?.id === userId)
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
}

export async function mockListPayments(f: {
  kind?: PaymentKind;
  status?: PaymentStatus;
  method?: PaymentMethod;
  from?: string;
  to?: string;
  offset: number;
  limit: number;
}): Promise<{ items: PaymentOut[]; total: number }> {
  await wait();
  const rows = payments
    .filter((p) => !f.kind || p.kind === f.kind)
    .filter((p) => !f.status || p.status === f.status)
    .filter((p) => !f.method || p.method === f.method)
    .filter((p) => !f.from || p.created_at.slice(0, 10) >= f.from)
    .filter((p) => !f.to || p.created_at.slice(0, 10) <= f.to)
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
  return {
    items: rows.slice(f.offset, f.offset + f.limit),
    total: rows.length,
  };
}

/** `POST /payment/manual`: a succeeded payment recorded by the treasurer, then `fulfil()`. */
export async function mockManualPayment(
  by: MemberCard,
  body: {
    kind: PaymentKind;
    user: MemberCard | null;
    payer_name: string | null;
    description: string;
    amount_cents: number;
    method: Exclude<PaymentMethod, "stripe">;
    paid_at: string;
    note: string | null;
  }
): Promise<Result<PaymentOut>> {
  await wait(400);
  if (body.amount_cents < PAYMENT_MIN_CENTS)
    return { ok: false, error: "Montant trop faible." };
  const p: PaymentOut = {
    id: nextId++,
    kind: body.kind,
    method: body.method,
    status: "succeeded",
    amount_cents: body.amount_cents,
    refunded_cents: 0,
    user: body.user,
    payer_name: body.payer_name,
    description: body.description,
    recorded_by: by,
    note: body.note,
    created_at: new Date().toISOString(),
    paid_at: new Date(body.paid_at).toISOString(),
  };
  payments.push(p);
  return { ok: true, data: p };
}

/** `POST /payment/{id}/refund {amount_cents?}`: a full refund also undoes the effect. */
export async function mockRefund(
  id: number,
  amountCents: number
): Promise<Result<PaymentOut>> {
  await wait(400);
  const p = payments.find((x) => x.id === id);
  if (!p || (p.status !== "succeeded" && p.status !== "partially_refunded"))
    return { ok: false, error: "Ce paiement ne peut pas être remboursé." };
  const left = p.amount_cents - p.refunded_cents;
  if (amountCents <= 0 || amountCents > left)
    return { ok: false, error: "Montant de remboursement invalide." };
  p.refunded_cents += amountCents;
  p.status =
    p.refunded_cents === p.amount_cents ? "refunded" : "partially_refunded";
  return { ok: true, data: { ...p } };
}

/** Checkout stand-in: where Stripe would send the browser back. */
/** What each mock Checkout session pays for, as the server would know it. */
const sessions = new Map<string, string>();

/**
 * Checkout stand-in: where Stripe would send the browser back. Only the
 * session id travels in the URL; the description stays server-side.
 */
export function mockCheckoutUrl(description: string) {
  const session = `mock_${Date.now()}`;
  sessions.set(session, description);
  return `/payment/success?${new URLSearchParams({ session })}`;
}

/**
 * The success page polls this until the "webhook" has landed. An unknown
 * session (e.g. a forged link) never succeeds and has no description.
 */
export async function mockSessionStatus(
  session: string,
  polls: number
): Promise<{ status: PaymentStatus; description: string | null }> {
  await wait(800);
  const description = sessions.get(session) ?? null;
  if (!description) return { status: "pending", description: null };
  return { status: polls >= 2 ? "succeeded" : "pending", description };
}

/** Dues status per username, for the members list (#300). */
export function mockDuesOf(username: string): DuesStatus {
  if (username === "admin") return "up_to_date";
  const n = [...username].reduce((s, c) => s + c.charCodeAt(0), 0);
  return (["up_to_date", "expired", "never"] as const)[n % 3];
}

/** For the F11b/c/d mocks: ticket, donation and request payments share this list. */
export function mockRecordPayment(p: Omit<PaymentOut, "id">): PaymentOut {
  const created = { ...p, id: nextId++ };
  payments.push(created);
  return created;
}

export const mockPaymentsWhere = (pred: (p: PaymentOut) => boolean) =>
  payments.filter(pred).map((p) => ({ ...p }));
