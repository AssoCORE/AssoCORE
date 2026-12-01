import { mockMember } from "@/lib/mock/directory";
import { mockCheckoutUrl, mockRecordPayment } from "@/lib/mock/payments";
import type { MemberCard, PaymentRequestOut } from "@/lib/types";

// Stand-in for #310. Wiring F11d means the request routes for finance roles,
// `GET /payment/request/me` and its checkout for members, and the public
// `GET /public/pay/{token}` and `POST /public/pay/{token}/checkout`.

const daysFromNow = (n: number) =>
  new Date(Date.now() + n * 24 * 60 * 60 * 1000).toISOString();
const wait = (ms = 250) => new Promise((r) => setTimeout(r, ms));

const requests: PaymentRequestOut[] = [
  {
    id: 1,
    title: "Sortie au musée",
    description: "Entrée et transport en car.",
    amount_cents: 1200,
    audience: "members",
    public_token: null,
    active: true,
    expires_at: daysFromNow(10),
    max_payments: null,
    created_at: daysFromNow(-4),
    targets: [
      { member: mockMember(1), paid: false },
      { member: mockMember(2), paid: true },
      { member: mockMember(3), paid: false },
      { member: mockMember(5), paid: true },
    ],
    paid_count: 2,
    collected_cents: 2400,
  },
  {
    id: 2,
    title: "Participation au repas de fin d’année",
    description: "Montant libre, à partir de 5 €.",
    amount_cents: null,
    audience: "public",
    public_token: "repas-2026",
    active: true,
    expires_at: daysFromNow(20),
    max_payments: 80,
    created_at: daysFromNow(-2),
    targets: [],
    paid_count: 14,
    collected_cents: 21000,
  },
  {
    id: 3,
    title: "Tombola de printemps",
    description: null,
    amount_cents: 300,
    audience: "public",
    public_token: "tombola",
    active: false,
    expires_at: daysFromNow(-30),
    max_payments: null,
    created_at: daysFromNow(-60),
    targets: [],
    paid_count: 42,
    collected_cents: 12600,
  },
];

export const mockRequests = async () => {
  await wait();
  return requests.map((r) => ({ ...r, targets: [...r.targets] }));
};

export async function mockSaveRequest(
  body: Omit<
    PaymentRequestOut,
    | "id"
    | "public_token"
    | "created_at"
    | "paid_count"
    | "collected_cents"
    | "active"
  >
): Promise<PaymentRequestOut> {
  await wait(400);
  const created: PaymentRequestOut = {
    ...body,
    id: Date.now(),
    public_token:
      body.audience === "public"
        ? Math.random().toString(36).slice(2, 12)
        : null,
    active: true,
    created_at: new Date().toISOString(),
    paid_count: 0,
    collected_cents: 0,
  };
  requests.unshift(created);
  return created;
}

export async function mockSetActive(id: number, active: boolean) {
  await wait();
  const r = requests.find((x) => x.id === id);
  if (r) r.active = active;
}

/** `GET /payment/request/me`: what a member still has to pay. */
export async function mockMyRequests(userId: number) {
  await wait();
  return requests.filter(
    (r) =>
      r.active &&
      r.audience === "members" &&
      r.targets.some((t) => t.member.id === userId && !t.paid)
  );
}

/** `GET /public/pay/{token}`. */
export async function mockPublicRequest(
  token: string
): Promise<PaymentRequestOut | "inactive" | "expired" | null> {
  await wait(0);
  const r = requests.find((x) => x.public_token === token);
  if (!r) return null;
  if (!r.active) return "inactive";
  if (r.expires_at && r.expires_at < new Date().toISOString()) return "expired";
  if (r.max_payments !== null && r.paid_count >= r.max_payments)
    return "inactive";
  return r;
}

/** Checkout for a request (member or public): a pending payment, then Stripe. */
export function mockPayRequest(
  r: PaymentRequestOut,
  amountCents: number,
  payer: MemberCard | { name: string }
) {
  const member = "id" in payer ? payer : null;
  mockRecordPayment({
    kind: "request",
    method: "stripe",
    status: "pending",
    amount_cents: amountCents,
    refunded_cents: 0,
    user: member,
    payer_name: member ? null : (payer as { name: string }).name,
    description: r.title,
    recorded_by: null,
    note: null,
    created_at: new Date().toISOString(),
    paid_at: null,
  });
  return mockCheckoutUrl(r.title);
}
