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
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { formatCents } from "@/lib/finance";
import { taxReceipts } from "@/lib/mock/documents";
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
 *
 * When tax receipts are on (#322), #323 adds `tax_receipt: true` and the
 * donor's postal address, which the CERFA 11580 needs. The address is only
 * asked for, and only sent, when the donor ticks the box.
 */
export function DonationForm() {
  const router = useRouter();
  const ids = {
    amount: useId(),
    name: useId(),
    email: useId(),
    msg: useId(),
    tax: useId(),
    street: useId(),
    zip: useId(),
    city: useId(),
  };
  // Mock until #316: the public page reads whether tax receipts are on.
  const taxEnabled = taxReceipts.tax_receipts_enabled;
  const [wantsTax, setWantsTax] = useState(false);
  const [street, setStreet] = useState("");
  const [zip, setZip] = useState("");
  const [city, setCity] = useState("");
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
    const taxReceipt = taxEnabled && wantsTax;
    if (taxReceipt && (!street.trim() || !zip.trim() || !city.trim()))
      return setError("Le reçu fiscal demande votre adresse postale complète.");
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
        {taxEnabled && (
          <fieldset className="grid gap-3 rounded-md border p-3">
            <legend className="sr-only">Reçu fiscal</legend>
            <div className="flex items-start gap-2">
              <Checkbox
                id={ids.tax}
                checked={wantsTax}
                onCheckedChange={(v) => setWantsTax(v === true)}
                className="mt-0.5"
              />
              <div className="grid gap-0.5">
                <Label htmlFor={ids.tax}>Je souhaite un reçu fiscal</Label>
                <p className="text-xs text-muted-foreground">
                  Pour un particulier imposable, 66 % du don est déductible de
                  l’impôt sur le revenu
                  {cents
                    ? ` : ce don vous revient à ${formatCents(Math.round(cents * 0.34))}`
                    : ""}
                  .
                </p>
              </div>
            </div>
            {wantsTax && (
              <div className="grid gap-3">
                <div className="grid gap-1.5">
                  <Label htmlFor={ids.street}>Adresse</Label>
                  <Input
                    id={ids.street}
                    autoComplete="street-address"
                    value={street}
                    onChange={(e) => setStreet(e.target.value)}
                  />
                </div>
                <div className="grid grid-cols-[8rem_1fr] gap-2">
                  <div className="grid gap-1.5">
                    <Label htmlFor={ids.zip}>Code postal</Label>
                    <Input
                      id={ids.zip}
                      autoComplete="postal-code"
                      value={zip}
                      onChange={(e) => setZip(e.target.value)}
                    />
                  </div>
                  <div className="grid gap-1.5">
                    <Label htmlFor={ids.city}>Ville</Label>
                    <Input
                      id={ids.city}
                      autoComplete="address-level2"
                      value={city}
                      onChange={(e) => setCity(e.target.value)}
                    />
                  </div>
                </div>
              </div>
            )}
          </fieldset>
        )}
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <Button type="submit" disabled={busy}>
          {busy
            ? "Redirection…"
            : `Donner ${cents ? formatCents(cents) : ""}`.trim()}
        </Button>
        <p className="text-xs text-muted-foreground">
          {taxEnabled && wantsTax
            ? "Votre nom, votre email et votre adresse servent au reçu, au reçu fiscal et au remerciement, rien d’autre. Le reçu fiscal est conservé avec la comptabilité."
            : "Votre nom et votre email servent au reçu et au remerciement, rien d’autre."}{" "}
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
