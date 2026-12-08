import { CircleCheck, CircleX } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { NotWired } from "@/components/custom/not-wired";
import { PublicCard } from "@/components/custom/public-card";
import { mockTokenAction } from "@/lib/mock/newsletter";

export const metadata: Metadata = { title: "Inscription à la newsletter" };

// Double opt-in, step 2: the link from the confirmation email lands here.
// Mock until #260 adds GET /public/newsletter/confirm?token= (try "invalid").
export default async function NewsletterConfirmPage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string }>;
}) {
  const { token } = await searchParams;
  const result = token ? await mockTokenAction(token) : "invalid";

  return result === "ok" ? (
    <PublicCard
      icon={<CircleCheck className="mx-auto size-10 text-primary" />}
      title={
        <>
          Inscription confirmée <NotWired issue={260} />
        </>
      }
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
