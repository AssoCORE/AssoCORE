"use client";

import { MailCheck } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { z } from "zod";

import { NotWired } from "@/components/custom/not-wired";
import { PublicCard } from "@/components/custom/public-card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { mockPublicSubscribe } from "@/lib/mock/newsletter";

const emailSchema = z.email();

export function NewsletterSubscribeForm() {
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!emailSchema.safeParse(email.trim()).success) {
      setError("Adresse email invalide.");
      return;
    }
    setError(null);
    setBusy(true);
    const status = await mockPublicSubscribe();
    setBusy(false);
    if (status === 429) setError("Trop de demandes, réessayez plus tard.");
    else setSent(true);
  }

  if (sent) {
    // Always the same answer: whether the address was already subscribed
    // stays private (no enumeration).
    return (
      <PublicCard
        icon={<MailCheck className="mx-auto size-10 text-primary" />}
        title="Vérifiez votre boîte mail"
        description="Si cette adresse n’est pas encore inscrite, un email de confirmation vient de lui être envoyé. Cliquez sur son lien sous 48 heures pour terminer."
      />
    );
  }

  return (
    <PublicCard
      title={
        <>
          Recevoir la newsletter <NotWired issue={260} />
        </>
      }
      description="Les nouvelles de l’association, sans compte. Nous vous enverrons un email pour confirmer votre adresse."
    >
      <form onSubmit={onSubmit} className="grid gap-4">
        <div className="grid gap-1.5">
          <Label htmlFor="nl-email">Email</Label>
          <Input
            id="nl-email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="nl-name">
            Nom{" "}
            <span className="font-normal text-muted-foreground">
              (facultatif)
            </span>
          </Label>
          <Input
            id="nl-name"
            autoComplete="name"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <Button type="submit" disabled={busy}>
          {busy ? "Envoi…" : "M’inscrire"}
        </Button>
        <p className="text-xs text-muted-foreground">
          Votre adresse sert uniquement à l’envoi de la newsletter, sans aucun
          suivi d’ouverture. Désinscription en un clic dans chaque envoi.{" "}
          <Link
            href="/confidentialite"
            className="underline underline-offset-2"
          >
            En savoir plus
          </Link>
        </p>
      </form>
    </PublicCard>
  );
}
