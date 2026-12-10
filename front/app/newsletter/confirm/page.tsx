import { CircleCheck, CircleX } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { PublicCard } from "@/components/custom/public-card";
import { query } from "@/lib/api";
import { backendFetch } from "@/lib/backend";

export const metadata: Metadata = { title: "Inscription à la newsletter" };

// Double opt-in, step 2: the link from the confirmation email lands here.
// GET /public/newsletter/confirm?token= answers 200 or 4xx for an unknown or
// expired token.
async function confirm(token: string): Promise<boolean> {
  try {
    return (await backendFetch(`/public/newsletter/confirm${query({ token })}`))
      .ok;
  } catch {
    return false;
  }
}

export default async function NewsletterConfirmPage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string }>;
}) {
  const { token } = await searchParams;
  const ok = token ? await confirm(token) : false;

  return ok ? (
    <PublicCard
      icon={<CircleCheck className="mx-auto size-10 text-primary" />}
      title="Inscription confirmée"
      description="Vous recevrez la prochaine newsletter de l’association. Chaque envoi contient un lien pour vous désabonner."
    />
  ) : (
    <PublicCard
      icon={<CircleX className="mx-auto size-10 text-destructive" />}
      title="Lien invalide ou expiré"
      description="Ce lien de confirmation n’est plus valable (il expire après 48 heures)."
    >
      <Link
        href="/newsletter/subscribe"
        className="text-sm underline underline-offset-4"
      >
        Recommencer l’inscription
      </Link>
    </PublicCard>
  );
}
