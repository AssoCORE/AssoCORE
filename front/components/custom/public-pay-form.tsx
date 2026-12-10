"use client";

import { useId, useState } from "react";
import { z } from "zod";

import { eurosToCents } from "@/components/custom/expense-sheet";
import { PublicCard } from "@/components/custom/public-card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { payPublicRequest } from "@/lib/actions/public-payments";
import { formatCents } from "@/lib/finance";
import {
  goToCheckout,
  PAYMENT_MAX_CENTS,
  PAYMENT_MIN_CENTS,
} from "@/lib/payments";
import type { PublicRequestOut } from "@/lib/types";

const emailSchema = z.email();

/** `POST /public/pay/{token}/checkout {amount_cents?, name, email}`, rate-limited. */
export function PublicPayForm({
  token,
  request: r,
}: {
  token: string;
  request: PublicRequestOut;
}) {
  const [busy, setBusy] = useState(false);
  const ids = { amount: useId(), name: useId(), email: useId() };
  const [amount, setAmount] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const cents = r.amount_cents ?? eurosToCents(amount);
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
      return setError("Adresse email invalide.");
    setError(null);
    setBusy(true);
    const res = await payPublicRequest(token, {
      amount_cents: r.amount_cents === null ? cents : null,
      name: name.trim(),
      email: email.trim(),
    });
    if (!res.ok) {
      setBusy(false);
      return setError(res.error);
    }
    goToCheckout(res.data.url);
  }

  return (
    <PublicCard title={r.title} description={r.description ?? undefined}>
      <form onSubmit={submit} className="grid gap-4">
        {r.amount_cents ? (
          <p className="text-center text-2xl font-bold tabular-nums">
            {formatCents(r.amount_cents)}
          </p>
        ) : (
          <div className="grid gap-1.5">
            <Label htmlFor={ids.amount}>Montant (€)</Label>
            <Input
              id={ids.amount}
              inputMode="decimal"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </div>
        )}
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
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <Button type="submit" disabled={busy}>
          {busy ? "Redirection…" : "Payer par carte"}
        </Button>
      </form>
    </PublicCard>
  );
}
