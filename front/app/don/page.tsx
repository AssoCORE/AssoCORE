import type { Metadata } from "next";
import { DonationForm } from "@/components/custom/donation-form";

export const metadata: Metadata = { title: "Faire un don" };

// Public donation page (#308), reached without an account. It fits F14 Site
// Vitrine later.
export default function DonationPage() {
  return <DonationForm />;
}
