"use client";

import { CircleCheck } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { NotWired } from "@/components/custom/not-wired";
import { PublicCard } from "@/components/custom/public-card";
import { Button } from "@/components/ui/button";
import { mockTokenAction } from "@/lib/mock/newsletter";

export function NewsletterUnsubscribe({ token }: { token: string | null }) {
  const [state, setState] = useState<"ask" | "busy" | "done" | "invalid">(
    token ? "ask" : "invalid"
  );

  async function onConfirm() {
    if (!token) return;
    setState("busy");
    setState((await mockTokenAction(token)) === "ok" ? "done" : "invalid");
  }

  if (state === "invalid") {
    return (
      <PublicCard
        title="Lien invalide"
        description="Ce lien de désabonnement est incomplet. Utilisez celui du dernier email reçu, ou désabonnez-vous depuis votre profil si vous êtes membre."
      />
    );
  }

  if (state === "done") {
    return (
      <PublicCard
        icon={<CircleCheck className="mx-auto size-10 text-primary" />}
        title="Vous êtes désabonné"
        description="Vous ne recevrez plus la newsletter. Si vous n’aviez pas de compte, votre adresse a été supprimée."
      >
        <Link
          href="/newsletter/subscribe"
          className="text-sm underline underline-offset-4"
        >
          Je me suis trompé : me réinscrire
        </Link>
      </PublicCard>
    );
  }

  return (
    <PublicCard
      title={
        <>
          Se désabonner <NotWired issue={260} />
        </>
      }
      description="Vous ne recevrez plus la newsletter de l’association."
    >
      <Button
        className="w-full"
        onClick={onConfirm}
        disabled={state === "busy"}
      >
        {state === "busy" ? "Désabonnement…" : "Me désabonner"}
      </Button>
    </PublicCard>
  );
}
