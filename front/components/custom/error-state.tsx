"use client";

import { TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTransition } from "react";

import { Button } from "@/components/ui/button";

/**
 * What an error boundary shows. `digest` is the id Next.js logs the server
 * error under, so a member can quote it without seeing the error itself.
 * Retrying refreshes the server components first: reset() alone only
 * re-renders the boundary and replays the same failed server payload.
 */
export function ErrorState({
  digest,
  reset,
}: {
  digest?: string;
  reset: () => void;
}) {
  const router = useRouter();
  const [retrying, startTransition] = useTransition();
  const retry = () =>
    startTransition(() => {
      router.refresh();
      reset();
    });
  return (
    <div className="flex flex-col items-center gap-3 text-center">
      <TriangleAlert className="size-10 text-destructive" />
      <h1 className="text-xl font-semibold">Une erreur est survenue</h1>
      <p className="max-w-sm text-sm text-muted-foreground">
        La page n’a pas pu s’afficher. Réessayez dans un instant ; si le
        problème persiste, prévenez un administrateur.
      </p>
      {digest && (
        <p className="font-mono text-xs text-muted-foreground">
          Référence : {digest}
        </p>
      )}
      <div className="flex gap-2">
        <Button onClick={retry} disabled={retrying}>
          {retrying ? "Nouvel essai…" : "Réessayer"}
        </Button>
        <Button variant="outline" asChild>
          <Link href="/">Retour à l’accueil</Link>
        </Button>
      </div>
    </div>
  );
}
