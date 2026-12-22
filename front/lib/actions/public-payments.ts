"use server";

import { type ActionResult, readDetail, toActionError } from "@/lib/api";
import { BackendError, backendFetch } from "@/lib/backend";

// Unauthenticated checkouts: the donation page and public payment links. The
// backend rate-limits them by the IP `backendFetch` forwards.

async function checkout(
  path: string,
  body: unknown
): Promise<ActionResult<{ url: string }>> {
  try {
    const res = await backendFetch(path, {
      method: "POST",
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new BackendError(res.status, await readDetail(res));
    return { ok: true, data: (await res.json()) as { url: string } };
  } catch (err) {
    return toActionError(err);
  }
}

export type DonationInput = {
  amount_cents: number;
  name: string;
  email: string;
  message: string | null;
  tax_receipt: boolean;
  address: string | null;
  is_company: boolean;
};

/** `POST /public/donation/checkout`: the Stripe Checkout URL. */
export async function donate(body: DonationInput) {
  return checkout("/public/donation/checkout", body);
}

/** `POST /public/pay/{token}/checkout`; `amount_cents` only when the payer chooses it. */
export async function payPublicRequest(
  token: string,
  body: { amount_cents: number | null; name: string; email: string }
) {
  return checkout(`/public/pay/${encodeURIComponent(token)}/checkout`, body);
}
