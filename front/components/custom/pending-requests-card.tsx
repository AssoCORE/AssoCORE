"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import { CreditCard, Receipt } from "lucide-react";
import { useEffect, useState, useTransition } from "react";

import { eurosToCents } from "@/components/custom/expense-sheet";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { listMyRequests, requestCheckout } from "@/lib/actions/payments";
import { formatCents } from "@/lib/finance";
import { goToCheckout, PAYMENT_MIN_CENTS } from "@/lib/payments";
import type { PaymentRequestOut } from "@/lib/types";

/**
 * "À payer" (#312): payment requests aimed at the member that are still
 * unpaid. Renders nothing when there are none, so the home page only shows it
 * when something is pending.
 */
export function PendingRequestsCard({ className }: { className?: string }) {
  const [pending, startTransition] = useTransition();
  const [requests, setRequests] = useState<PaymentRequestOut[]>([]);
  const [amounts, setAmounts] = useState<Record<number, string>>({});
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    listMyRequests().then(
      (r) => live && r.ok && setRequests(r.data.items.filter((x) => x.open))
    );
    return () => {
      live = false;
    };
  }, []);

  if (requests.length === 0) return null;

  function pay(r: PaymentRequestOut) {
    const cents = r.amount_cents ?? eurosToCents(amounts[r.id] ?? "");
    if (cents === null || cents < PAYMENT_MIN_CENTS)
      return setError(`Montant minimum : ${formatCents(PAYMENT_MIN_CENTS)}.`);
    setError(null);
    startTransition(async () => {
      const res = await requestCheckout(
        r.id,
        r.amount_cents === null ? cents : null
      );
      if (!res.ok) return setError(res.error);
      goToCheckout(res.data.url);
    });
  }

  return (
    <Card className={className}>
      <CardContent className="flex flex-col gap-3 p-6">
        <header className="flex flex-wrap items-center gap-2">
          <Receipt className="size-4 text-primary" />
          <h2 className="font-semibold">À payer</h2>
        </header>
        <ul className="flex flex-col gap-3">
          {requests.map((r) => (
            <li
              key={r.id}
              className="flex flex-col gap-2 rounded-md border p-3"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="flex flex-col">
                  <span className="text-sm font-medium">{r.title}</span>
                  {r.description && (
                    <span className="text-xs text-muted-foreground">
                      {r.description}
                    </span>
                  )}
                  {r.expires_at && (
                    <span className="text-xs text-muted-foreground">
                      avant le{" "}
                      {format(new Date(r.expires_at), "d MMMM", { locale: fr })}
                    </span>
                  )}
                </div>
                {r.amount_cents && (
                  <span className="font-semibold tabular-nums">
                    {formatCents(r.amount_cents)}
                  </span>
                )}
              </div>
              <div className="flex gap-2">
                {r.amount_cents === null && (
                  <Input
                    aria-label={`Montant pour ${r.title}`}
                    inputMode="decimal"
                    placeholder="Montant (€)"
                    className="h-8 w-32"
                    value={amounts[r.id] ?? ""}
                    onChange={(e) =>
                      setAmounts((a) => ({ ...a, [r.id]: e.target.value }))
                    }
                  />
                )}
                <Button size="sm" disabled={pending} onClick={() => pay(r)}>
                  <CreditCard /> Payer
                </Button>
              </div>
            </li>
          ))}
        </ul>
        {error && (
          <p role="alert" className="text-xs text-destructive">
            {error}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
