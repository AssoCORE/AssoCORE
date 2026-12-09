import type { Metadata } from "next";
import { DonationForm } from "@/components/custom/donation-form";
import { backendFetch } from "@/lib/backend";

export const metadata: Metadata = { title: "Faire un don" };

/** Whether the form offers a tax receipt; off when the backend can't say. */
async function taxReceiptsOn(): Promise<boolean> {
  try {
    const res = await backendFetch("/public/donation/options");
    return res.ok && Boolean((await res.json()).tax_receipts);
  } catch {
    return false;
  }
}

// Public donation page (#308), reached without an account. Stripe Checkout
// sends the donor back to /don?merci=1. It fits F14 Site Vitrine later.
export default async function DonationPage({
  searchParams,
}: {
  searchParams: Promise<{ merci?: string }>;
}) {
  const { merci } = await searchParams;
  return (
    <DonationForm taxEnabled={await taxReceiptsOn()} thanked={merci === "1"} />
  );
}
