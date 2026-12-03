"use client";

import { CircleCheck, CircleX, LoaderCircle } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { NotWired } from "@/components/custom/not-wired";
import { PublicCard } from "@/components/custom/public-card";
import { mockSessionStatus } from "@/lib/mock/payments";

const MAX_POLLS = 15;

// Nothing from the URL is displayed except through the server's answer for
// that session id: a forged link can't print a fake confirmation.
export function PaymentSuccess({ session }: { session: string | null }) {
  const [description, setDescription] = useState<string | null>(null);
  const [state, setState] = useState<"waiting" | "done" | "slow" | "invalid">(
    session ? "waiting" : "invalid"
  );

  useEffect(() => {
    if (!session) return;
    let live = true;
    (async () => {
      for (let i = 0; i < MAX_POLLS && live; i++) {
        // Mock until #291: GET /payment/session/{id} through a BFF route.
        const res = await mockSessionStatus(session, i);
        if (res.status === "succeeded") {
          if (live) {
            setDescription(res.description);
            setState("done");
          }
          return;
        }
      }
      if (live) setState("slow");
    })();
    return () => {
      live = false;
    };
  }, [session]);

  if (state === "invalid")
    return (
      <PublicCard
        icon={<CircleX className="mx-auto size-10 text-destructive" />}
        title="Lien incomplet"
        description="Nous ne retrouvons pas ce paiement."
      />
    );

  if (state === "waiting")
    return (
      <PublicCard
        icon={
          <LoaderCircle className="mx-auto size-10 animate-spin text-primary" />
        }
        title={
          <>
            Confirmation en cours <NotWired issue={291} />
          </>
        }
        description="Nous attendons la confirmation de Stripe. Ne fermez pas cette page."
      />
    );

  return (
    <PublicCard
      icon={<CircleCheck className="mx-auto size-10 text-primary" />}
      title={
        state === "done" ? "Merci, c’est payé !" : "Confirmation en attente"
      }
      description={
        state === "done"
          ? `${description ?? "Votre paiement"} est confirmé. Un reçu vous sera envoyé par email.`
          : "Nous n’avons pas encore la confirmation de ce paiement. Si vous avez été débité, elle vous arrivera par email : ne payez pas une seconde fois."
      }
    >
      <Link href="/" className="text-sm underline underline-offset-4">
        Retour à l’accueil
      </Link>
    </PublicCard>
  );
}
