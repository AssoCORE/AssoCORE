import { FileQuestion } from "lucide-react";
import Link from "next/link";

import { PublicCard } from "@/components/custom/public-card";

/** The 404, full screen on its own or inside the app shell. */
export function NotFoundCard({ fullScreen = true }: { fullScreen?: boolean }) {
  return (
    <PublicCard
      fullScreen={fullScreen}
      icon={<FileQuestion className="mx-auto size-10 text-muted-foreground" />}
      title="Page introuvable"
      description="Cette page n’existe pas ou a été supprimée."
    >
      <Link href="/" className="text-sm underline underline-offset-4">
        Retour à l’accueil
      </Link>
    </PublicCard>
  );
}
