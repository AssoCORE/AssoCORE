import type { Metadata } from "next";
import { PaymentSuccess } from "@/components/custom/payment-success";

export const metadata: Metadata = { title: "Paiement" };

// Stripe's success URL. It decides nothing: the page waits until the webhook
// has marked the payment succeeded (#291). Public, for public payers too.
export default async function PaymentSuccessPage({
  searchParams,
}: {
  searchParams: Promise<{ session?: string }>;
}) {
  const { session } = await searchParams;
  return <PaymentSuccess session={session ?? null} />;
}
