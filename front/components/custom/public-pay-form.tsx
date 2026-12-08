"use client";

import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import { z } from "zod";

import { eurosToCents } from "@/components/custom/expense-sheet";
import { NotWired } from "@/components/custom/not-wired";
import { PublicCard } from "@/components/custom/public-card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatCents } from "@/lib/finance";
import { PAYMENT_MAX_CENTS, PAYMENT_MIN_CENTS } from "@/lib/mock/payments";
import { mockPayRequest } from "@/lib/mock/requests";
import type { PaymentRequestOut } from "@/lib/types";

const emailSchema = z.email();

/** `POST /public/pay/{token}/checkout {amount_cents?, name, email}`, rate-limited. */
export function PublicPayForm({ request: r }: { request: PaymentRequestOut }) {
  const router = useRouter();
  const ids = { amount: useId(), name: useId(), email: useId() };
  const [amount, setAmount] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);

  function submit(e: React.FormEvent) {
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
    router.push(mockPayRequest(r, cents, { name: name.trim() }));
  }

  return (
    <PublicCard
      title={
        <>
          {r.title} <NotWired issue={310} />
        </>
      }
      description={r.description ?? undefined}
    >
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
        <Button type="submit">Payer par carte</Button>
      </form>
    </PublicCard>
  );
}
