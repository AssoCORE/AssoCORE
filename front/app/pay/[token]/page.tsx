import { CircleX } from "lucide-react";
import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { PublicCard } from "@/components/custom/public-card";
import { PublicPayForm } from "@/components/custom/public-pay-form";
import { mockPublicRequest } from "@/lib/mock/requests";

export const metadata: Metadata = { title: "Paiement" };

// Public payment link (#313). Mock until #310 adds GET /public/pay/{token};
// try /pay/repas-2026 (open) and /pay/tombola (inactive).
export default async function PublicPayPage({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  const { token } = await params;
  const request = await mockPublicRequest(token);
  if (request === null) notFound();
  if (request === "inactive" || request === "expired")
    return (
      <PublicCard
        icon={<CircleX className="mx-auto size-10 text-muted-foreground" />}
        title={request === "expired" ? "Lien expiré" : "Paiement fermé"}
        description={
          request === "expired"
            ? "Ce lien de paiement n’est plus valable."
            : "Cette collecte est terminée ou complète. Merci !"
        }
      />
    );
  return <PublicPayForm request={request} />;
}
