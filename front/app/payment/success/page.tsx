import { PaymentSuccess } from "@/components/custom/payment-success";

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
