"use client";

import { HeartHandshake } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import { z } from "zod";

import { eurosToCents } from "@/components/custom/expense-sheet";
import { NotWired } from "@/components/custom/not-wired";
import { PublicCard } from "@/components/custom/public-card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { formatCents } from "@/lib/finance";
import {
  mockCheckoutUrl,
  mockRecordPayment,
  PAYMENT_MAX_CENTS,
  PAYMENT_MIN_CENTS,
} from "@/lib/mock/payments";
import { cn } from "@/lib/utils";

const PRESETS = [1000, 2000, 5000, 10000];
const emailSchema = z.email();

/**
 * /don (#308): `POST /public/donation/checkout {amount_cents, name, email,
 * message?}`, unauthenticated and rate-limited. Donations are never linked to
 * an account by email.
 */
export function DonationForm() {
  const router = useRouter();
  const ids = { amount: useId(), name: useId(), email: useId(), msg: useId() };
  const [preset, setPreset] = useState<number | null>(2000);
  const [custom, setCustom] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const cents = preset ?? (custom ? eurosToCents(custom) : null);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (
      cents === null ||
      cents < PAYMENT_MIN_CENTS ||
      cents > PAYMENT_MAX_CENTS
    )
      return setError(
        `Montant entre ${formatCents(PAYMENT_MIN_CENTS)} et ${formatCents(PAYMENT_MAX_CENTS)}.`
      );
    if (!name.trim()) return setError("Indiquez votre nom.");
    if (!emailSchema.safeParse(email.trim()).success)
      return setError("Adresse email invalide (pour le reçu).");
    setError(null);
    setBusy(true);
    // Mock until #307: the server creates the pending donation and returns
    // the Stripe Checkout URL.
    mockRecordPayment({
      kind: "donation",
      method: "stripe",
      status: "pending",
      amount_cents: cents,
      refunded_cents: 0,
      user: null,
      payer_name: name.trim(),
      description: "Don",
      recorded_by: null,
      note: message.trim() || null,
      created_at: new Date().toISOString(),
      paid_at: null,
    });
    router.push(mockCheckoutUrl(`Votre don de ${formatCents(cents)}`));
  }

  return (
    <PublicCard
      icon={<HeartHandshake className="mx-auto size-10 text-primary" />}
      title={
        <>
          Soutenir l’association <NotWired issue={307} />
        </>
      }
      description="Votre don finance nos activités. Paiement sécurisé par carte."
    >
      <form onSubmit={submit} className="grid gap-4">
        <fieldset className="grid gap-2">
          <legend className="mb-1 text-sm font-medium">Montant</legend>
          <div className="grid grid-cols-4 gap-2">
            {PRESETS.map((p) => (
              <Button
                key={p}
                type="button"
                variant={preset === p ? "default" : "outline"}
                aria-pressed={preset === p}
                onClick={() => {
                  setPreset(p);
                  setCustom("");
                }}
              >
                {p / 100} €
              </Button>
            ))}
          </div>
          <Label htmlFor={ids.amount} className="sr-only">
            Autre montant en euros
          </Label>
          <Input
            id={ids.amount}
            inputMode="decimal"
            placeholder="Autre montant (€)"
            value={custom}
            onChange={(e) => {
              setCustom(e.target.value);
              setPreset(null);
            }}
            className={cn(preset === null && custom && "border-primary")}
          />
        </fieldset>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.name}>Nom</Label>
          <Input
            id={ids.name}
            autoComplete="name"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.email}>Email (pour le reçu)</Label>
          <Input
            id={ids.email}
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.msg}>
            Message{" "}
            <span className="font-normal text-muted-foreground">
              (facultatif)
            </span>
          </Label>
          <Textarea
            id={ids.msg}
            rows={2}
            maxLength={500}
            value={message}
            onChange={(e) => setMessage(e.target.value)}
          />
        </div>
        {error && <p className="text-sm text-destructive">{error}</p>}
        <Button type="submit" disabled={busy}>
          {busy
            ? "Redirection…"
            : `Donner ${cents ? formatCents(cents) : ""}`.trim()}
        </Button>
        <p className="text-xs text-muted-foreground">
          Votre nom et votre email servent au reçu et au remerciement, rien
          d’autre.{" "}
          <Link
            href="/confidentialite"
            className="underline underline-offset-2"
          >
            Confidentialité
          </Link>
        </p>
      </form>
    </PublicCard>
  );
}
