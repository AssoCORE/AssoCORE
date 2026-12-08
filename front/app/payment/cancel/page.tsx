import { CircleX } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { PublicCard } from "@/components/custom/public-card";

export const metadata: Metadata = { title: "Paiement annulé" };

// Where Stripe Checkout sends the payer back after "Retour". Public, so the
// same page serves members and public payers (donations, payment links).
export default function PaymentCancelPage() {
  return (
    <PublicCard
      icon={<CircleX className="mx-auto size-10 text-muted-foreground" />}
      title="Paiement annulé"
      description="Aucun montant n’a été débité. Vous pouvez recommencer quand vous voulez."
    >
      <Link href="/" className="text-sm underline underline-offset-4">
        Retour à l’accueil
      </Link>
    </PublicCard>
  );
}
