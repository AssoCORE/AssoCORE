import { CircleCheck, CircleX } from "lucide-react";
import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { PublicCard } from "@/components/custom/public-card";
import { PublicPayForm } from "@/components/custom/public-pay-form";
import { readDetail } from "@/lib/api";
import { BackendError, backendFetch } from "@/lib/backend";
import type { PublicRequestOut } from "@/lib/types";

export const metadata: Metadata = { title: "Paiement" };

// Public payment link (#313): GET /public/pay/{token}, 404 for an unknown token.
// Stripe Checkout sends the payer back here with ?paid=1.
export default async function PublicPayPage({
  params,
  searchParams,
}: {
  params: Promise<{ token: string }>;
  searchParams: Promise<{ paid?: string }>;
}) {
  const { token } = await params;
  const { paid } = await searchParams;
  const res = await backendFetch(`/public/pay/${encodeURIComponent(token)}`);
  if (res.status === 404) notFound();
  if (!res.ok) throw new BackendError(res.status, await readDetail(res));
  const request: PublicRequestOut = await res.json();

  if (paid === "1")
    return (
      <PublicCard
        icon={<CircleCheck className="mx-auto size-10 text-primary" />}
        title="Merci !"
        description="Votre paiement est enregistré dès que la banque le confirme. Un reçu part par email."
      />
    );
  if (!request.open)
    return (
      <PublicCard
        icon={<CircleX className="mx-auto size-10 text-muted-foreground" />}
        title="Paiement fermé"
        description="Cette collecte est terminée, complète ou expirée. Merci !"
      />
    );
  return <PublicPayForm token={token} request={request} />;
}
