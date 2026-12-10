import type { Metadata } from "next";
import { PaymentsAdmin } from "@/components/custom/payments-admin";

export const metadata: Metadata = { title: "Paiements" };

// Finance roles only, through the (finance) layout.
export default function PaymentsPage() {
  return <PaymentsAdmin />;
}
