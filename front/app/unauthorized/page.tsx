import { ShieldX } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { PublicCard } from "@/components/custom/public-card";

export const metadata: Metadata = { title: "Accès refusé" };

export default function UnauthorizedPage() {
  return (
    <PublicCard
      icon={<ShieldX className="mx-auto size-10 text-muted-foreground" />}
      title="Accès refusé"
      description="Votre compte n’a pas le rôle nécessaire pour ouvrir cette page."
    >
      <Link href="/" className="text-sm underline underline-offset-4">
        Retour à l’accueil
      </Link>
    </PublicCard>
  );
}
