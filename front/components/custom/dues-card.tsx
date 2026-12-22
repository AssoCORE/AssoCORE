"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import {
  BadgeCheck,
  CircleAlert,
  CreditCard,
  ExternalLink,
  Repeat,
} from "lucide-react";
import { useEffect, useState, useTransition } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  billingPortal,
  duesCheckout,
  getMyMembership,
  listMyPayments,
  listPlans,
} from "@/lib/actions/payments";
import { formatCents } from "@/lib/finance";
import { goToCheckout, kindLabel, statusLabel } from "@/lib/payments";
import type {
  MembershipPlanOut,
  MyMembershipOut,
  PaymentOut,
} from "@/lib/types";
import { cn } from "@/lib/utils";

const fmt = (iso: string) =>
  format(new Date(iso), "d MMMM yyyy", { locale: fr });

export function planPeriodLabel(p: MembershipPlanOut) {
  if (p.period === "fiscal_year") return "jusqu’à la fin de l’exercice";
  const n = p.rolling_count ?? 1;
  return p.rolling_interval === "month"
    ? `${n} mois`
    : `${n} an${n > 1 ? "s" : ""}`;
}

/**
 * Dues on the profile (#294) and the member's own payments (#296). Paying
 * opens Stripe Checkout; Stripe sends the member back to /membership, and only
 * the webhook marks the dues paid.
 */
export function DuesCard() {
  const [membership, setMembership] = useState<MyMembershipOut | null>(null);
  const [payments, setPayments] = useState<PaymentOut[] | null>(null);
  const [plans, setPlans] = useState<MembershipPlanOut[]>([]);
  const [planId, setPlanId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  useEffect(() => {
    let live = true;
    Promise.all([getMyMembership(), listMyPayments(), listPlans()]).then(
      ([m, p, pl]) => {
        if (!live) return;
        if (m.ok) setMembership(m.data);
        else setError(m.error);
        setPayments(p.ok ? p.data.items : []);
        if (pl.ok) setPlans(pl.data.items.filter((x) => x.active));
      }
    );
    return () => {
      live = false;
    };
  }, []);

  function go(fn: () => ReturnType<typeof billingPortal>) {
    setError(null);
    startTransition(async () => {
      const res = await fn();
      if (!res.ok) return setError(res.error);
      goToCheckout(res.data.url);
    });
  }

  const plan = plans.find((p) => p.id === planId);

  return (
    <Card>
      <CardContent className="flex flex-col gap-4 p-6">
        <header className="flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-semibold">Cotisation</h2>
        </header>

        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        {!membership ? (
          !error && <Skeleton className="h-16" />
        ) : membership.up_to_date && membership.current ? (
          <p className="flex items-start gap-2 rounded-md bg-primary/10 px-3 py-2 text-sm">
            <BadgeCheck className="mt-0.5 size-4 shrink-0 text-primary" />
            <span>
              À jour
              {membership.current.plan && (
                <>
                  {" "}
                  : <strong>{membership.current.plan}</strong>
                </>
              )}
              , valable jusqu’au {fmt(membership.current.valid_until)}.
            </span>
          </p>
        ) : (
          <p className="flex items-start gap-2 rounded-md bg-amber-500/10 px-3 py-2 text-sm">
            <CircleAlert className="mt-0.5 size-4 shrink-0 text-amber-600" />
            <span>
              {membership.periods[0]
                ? `Votre cotisation a expiré le ${fmt(membership.periods[0].valid_until)}.`
                : "Vous n’avez pas encore cotisé."}{" "}
              Elle donne accès à la newsletter et aux tarifs membres.
            </span>
          </p>
        )}

        {membership?.subscription ? (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <Repeat className="size-4 text-muted-foreground" />
            Abonnement {membership.subscription.plan ?? ""}
            {membership.subscription.cancel_at_period_end ? ", résilié" : ""}
            {membership.subscription.current_period_end &&
              `, échéance le ${fmt(membership.subscription.current_period_end)}`}
            {membership.can_manage_billing && (
              <Button
                variant="outline"
                size="sm"
                className="ml-auto"
                disabled={pending}
                onClick={() => go(billingPortal)}
              >
                <ExternalLink /> Gérer mon abonnement
              </Button>
            )}
          </div>
        ) : (
          membership &&
          !membership.up_to_date && (
            <div className="flex flex-col gap-2">
              <span className="text-sm font-medium">Choisir une formule</span>
              {plans.length === 0 && (
                <p className="text-sm text-muted-foreground">
                  Aucune formule n’est proposée pour l’instant.
                </p>
              )}
              <ul className="grid gap-2">
                {plans.map((p) => (
                  <li key={p.id}>
                    <label
                      className={cn(
                        "flex cursor-pointer items-start gap-3 rounded-md border p-3 text-sm",
                        planId === p.id
                          ? "border-primary bg-primary/5"
                          : "hover:bg-muted"
                      )}
                    >
                      <input
                        type="radio"
                        name="plan"
                        checked={planId === p.id}
                        onChange={() => setPlanId(p.id)}
                        className="mt-1 size-4 accent-[var(--primary)]"
                      />
                      <span className="flex flex-1 flex-col">
                        <span className="flex justify-between gap-2 font-medium">
                          {p.name}
                          <span className="tabular-nums">
                            {formatCents(p.amount_cents)}
                            {p.billing === "subscription" &&
                              (p.rolling_interval === "month"
                                ? " / mois"
                                : " / an")}
                          </span>
                        </span>
                        <span className="text-xs text-muted-foreground">
                          {p.description} · {planPeriodLabel(p)}
                        </span>
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
              {plan && (
                <div className="flex flex-wrap gap-2">
                  {plan.billing !== "subscription" && (
                    <Button
                      disabled={pending}
                      onClick={() => go(() => duesCheckout(plan.id, "one_off"))}
                    >
                      <CreditCard /> Payer {formatCents(plan.amount_cents)}
                    </Button>
                  )}
                  {plan.billing !== "one_off" && (
                    <Button
                      variant={plan.billing === "both" ? "outline" : "default"}
                      disabled={pending}
                      onClick={() =>
                        go(() => duesCheckout(plan.id, "subscription"))
                      }
                    >
                      <Repeat /> S’abonner (renouvellement automatique)
                    </Button>
                  )}
                </div>
              )}
              <p className="text-xs text-muted-foreground">
                Paiement par carte sur Stripe. Espèces ou chèque : voyez un
                trésorier.
              </p>
            </div>
          )
        )}

        <section className="flex flex-col gap-2 border-t pt-3">
          <h3 className="text-sm font-medium">Mes paiements</h3>
          {payments === null ? (
            <Skeleton className="h-10" />
          ) : payments.length === 0 ? (
            <p className="text-xs text-muted-foreground">Aucun paiement.</p>
          ) : (
            <ul className="flex flex-col gap-1.5 text-sm">
              {payments.map((p) => (
                <li key={p.id} className="flex items-center gap-2">
                  <span className="w-20 shrink-0 text-xs text-muted-foreground tabular-nums">
                    {format(new Date(p.paid_at ?? p.created_at), "dd/MM/yyyy")}
                  </span>
                  <span className="flex-1 truncate" title={kindLabel[p.kind]}>
                    {p.description}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {statusLabel[p.status]}
                  </span>
                  <span className="w-20 text-right font-medium tabular-nums">
                    {formatCents(p.amount_cents)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </CardContent>
    </Card>
  );
}
