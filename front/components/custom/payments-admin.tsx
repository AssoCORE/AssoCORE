"use client";

import { format } from "date-fns";
import { HandCoins, Pencil, Plus, Undo2 } from "lucide-react";
import { useEffect, useId, useState } from "react";
import {
  DataTable,
  type DataTableColumn,
} from "@/components/custom/data-table";
import { DateInput } from "@/components/custom/date-time-input";
import { planPeriodLabel } from "@/components/custom/dues-card";
import { eurosToCents } from "@/components/custom/expense-sheet";
import {
  ManualPaymentDialog,
  RefundDialog,
} from "@/components/custom/payment-dialogs";
import { PaymentRequestsAdmin } from "@/components/custom/payment-requests-admin";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { listPayments, listPlans, savePlan } from "@/lib/actions/payments";
import { formatCents } from "@/lib/finance";
import { kindLabel, methodLabel, statusLabel } from "@/lib/payments";
import { fullName } from "@/lib/roles";
import type {
  MembershipPlanOut,
  PaymentKind,
  PaymentMethod,
  PaymentOut,
  PaymentStatus,
} from "@/lib/types";
import { cn } from "@/lib/utils";

const PAGE = 10;

const statusClass: Record<PaymentStatus, string> = {
  pending: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  succeeded: "bg-primary/10 text-primary",
  failed: "bg-destructive/10 text-destructive",
  canceled: "bg-muted text-muted-foreground",
  refunded: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
  partially_refunded: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
};

/** /payments for finance roles: payments (#298, #299) and plans (#297). */
export function PaymentsAdmin() {
  const [tab, setTab] = useState<"payments" | "requests" | "plans">("payments");
  return (
    <div className="flex flex-1 flex-col gap-4 md:gap-6">
      <header className="flex flex-wrap items-center gap-2">
        <h1 className="text-xl font-semibold">Paiements</h1>
        <div className="ml-auto flex gap-1" role="tablist">
          {(
            [
              ["payments", "Paiements"],
              ["requests", "Demandes de paiement"],
              ["plans", "Formules de cotisation"],
            ] as const
          ).map(([id, label]) => (
            <Button
              key={id}
              role="tab"
              aria-selected={tab === id}
              size="sm"
              variant={tab === id ? "secondary" : "ghost"}
              onClick={() => setTab(id)}
            >
              {label}
            </Button>
          ))}
        </div>
      </header>
      {tab === "payments" ? (
        <PaymentsList />
      ) : tab === "requests" ? (
        <PaymentRequestsAdmin />
      ) : (
        <PlansAdmin />
      )}
    </div>
  );
}

function PaymentsList() {
  const ids = { from: useId(), to: useId() };
  const [filters, setFilters] = useState<{
    kind?: PaymentKind;
    status?: PaymentStatus;
    method?: PaymentMethod;
    from?: string;
    to?: string;
  }>({});
  const [offset, setOffset] = useState(0);
  const [rows, setRows] = useState<{
    items: PaymentOut[];
    total: number;
  } | null>(null);
  const [version, setVersion] = useState(0);
  const [manual, setManual] = useState(false);
  const [refunding, setRefunding] = useState<PaymentOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the refetch trigger
  useEffect(() => {
    let live = true;
    listPayments({ ...filters, offset, limit: PAGE }).then((r) => {
      if (!live) return;
      if (r.ok) setRows(r.data);
      else {
        setRows({ items: [], total: 0 });
        setError(r.error);
      }
    });
    return () => {
      live = false;
    };
  }, [filters, offset, version]);

  const refresh = () => setVersion((v) => v + 1);
  const set = (patch: typeof filters) => {
    setFilters((f) => ({ ...f, ...patch }));
    setOffset(0);
  };

  const columns: DataTableColumn<PaymentOut>[] = [
    {
      key: "date",
      header: "Date",
      render: (p) => (
        <span className="tabular-nums text-muted-foreground">
          {format(new Date(p.paid_at ?? p.created_at), "dd/MM/yyyy")}
        </span>
      ),
      className: "w-28",
    },
    {
      key: "what",
      header: "Paiement",
      render: (p) => (
        <span className="flex flex-col">
          <span className="font-medium">{p.description}</span>
          <span className="text-xs text-muted-foreground">
            {p.user ? fullName(p.user) : (p.payer_name ?? "Payeur public")} ·{" "}
            {methodLabel[p.method]}
            {p.recorded_by && ` · saisi par ${p.recorded_by.firstname}`}
            {p.note && ` · ${p.note}`}
          </span>
        </span>
      ),
    },
    {
      key: "status",
      header: "Statut",
      render: (p) => (
        <span
          className={cn(
            "rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap",
            statusClass[p.status]
          )}
        >
          {statusLabel[p.status]}
        </span>
      ),
      className: "w-36",
    },
    {
      key: "amount",
      header: "Montant",
      render: (p) => (
        <span className="flex flex-col items-end tabular-nums">
          <span className="font-semibold">{formatCents(p.amount_cents)}</span>
          {p.refunded_cents > 0 && (
            <span className="text-xs text-muted-foreground">
              −{formatCents(p.refunded_cents)}
            </span>
          )}
        </span>
      ),
      className: "w-28 text-right",
      headerClassName: "text-right",
    },
    {
      key: "actions",
      header: "",
      render: (p) =>
        p.status === "succeeded" || p.status === "partially_refunded" ? (
          <Button
            variant="ghost"
            size="icon"
            aria-label={`Rembourser ${p.description}`}
            title="Rembourser"
            onClick={() => setRefunding(p)}
          >
            <Undo2 />
          </Button>
        ) : null,
      className: "w-12",
    },
  ];

  return (
    <Card className="min-h-0 flex-1">
      <CardContent className="flex flex-col gap-0 p-0">
        <div className="flex flex-wrap items-end gap-2 border-b px-4 py-3">
          <Filter
            label="Objet"
            value={filters.kind}
            options={Object.entries(kindLabel)}
            onChange={(v) => set({ kind: v as PaymentKind | undefined })}
          />
          <Filter
            label="Statut"
            value={filters.status}
            options={Object.entries(statusLabel)}
            onChange={(v) => set({ status: v as PaymentStatus | undefined })}
          />
          <Filter
            label="Moyen"
            value={filters.method}
            options={Object.entries(methodLabel)}
            onChange={(v) => set({ method: v as PaymentMethod | undefined })}
          />
          <div className="grid gap-1">
            <Label htmlFor={ids.from} className="text-xs text-muted-foreground">
              Du
            </Label>
            <DateInput
              id={ids.from}
              size="sm"
              clearable
              value={filters.from ?? ""}
              onChange={(value) => set({ from: value || undefined })}
            />
          </div>
          <div className="grid gap-1">
            <Label htmlFor={ids.to} className="text-xs text-muted-foreground">
              Au
            </Label>
            <DateInput
              id={ids.to}
              size="sm"
              clearable
              value={filters.to ?? ""}
              onChange={(value) => set({ to: value || undefined })}
            />
          </div>
          <Button size="sm" className="ml-auto" onClick={() => setManual(true)}>
            <HandCoins /> Paiement manuel
          </Button>
        </div>
        {error && (
          <p role="alert" className="px-4 text-sm text-destructive">
            {error}
          </p>
        )}
        {!rows ? (
          <Skeleton className="m-4 h-40" />
        ) : (
          <>
            <DataTable
              columns={columns}
              data={rows.items}
              rowKey={(p) => String(p.id)}
              emptyMessage="Aucun paiement."
            />
            {rows.total > PAGE && (
              <div className="flex items-center justify-between border-t px-4 py-2 text-xs text-muted-foreground">
                <span>
                  {offset + 1}–{Math.min(offset + PAGE, rows.total)} sur{" "}
                  {rows.total}
                </span>
                <div className="flex gap-1">
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={offset === 0}
                    onClick={() => setOffset((o) => o - PAGE)}
                  >
                    Précédent
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={offset + PAGE >= rows.total}
                    onClick={() => setOffset((o) => o + PAGE)}
                  >
                    Suivant
                  </Button>
                </div>
              </div>
            )}
          </>
        )}
      </CardContent>
      <ManualPaymentDialog
        open={manual}
        onOpenChange={setManual}
        onSaved={() => {
          setManual(false);
          refresh();
        }}
      />
      <RefundDialog
        payment={refunding}
        onOpenChange={(v) => !v && setRefunding(null)}
        onRefunded={() => {
          setRefunding(null);
          refresh();
        }}
      />
    </Card>
  );
}

function Filter({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value?: string;
  options: [string, string][];
  onChange: (v?: string) => void;
}) {
  return (
    <div className="grid gap-1">
      <span className="text-xs text-muted-foreground">{label}</span>
      <Select
        value={value ?? "all"}
        onValueChange={(v) => onChange(v === "all" ? undefined : v)}
      >
        <SelectTrigger size="sm" className="w-40" aria-label={label}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="all">Tous</SelectItem>
          {options.map(([v, l]) => (
            <SelectItem key={v} value={v}>
              {l}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

const billingLabel: Record<MembershipPlanOut["billing"], string> = {
  one_off: "Paiement unique",
  subscription: "Abonnement",
  both: "Unique ou abonnement",
};

function PlansAdmin() {
  const [plans, setPlans] = useState<MembershipPlanOut[] | null>(null);
  const [editing, setEditing] = useState<MembershipPlanOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listPlans(true).then((r) => {
      if (r.ok) setPlans(r.data.items);
      else {
        setPlans([]);
        setError(r.error);
      }
    });
  }, []);

  return (
    <Card>
      <CardContent className="flex flex-col gap-3 p-4 md:p-6">
        <div className="flex flex-wrap items-center gap-2">
          <p className="flex-1 text-sm text-muted-foreground">
            Les membres choisissent une formule active depuis leur profil.
            Changer un montant crée un nouveau prix Stripe : les abonnements en
            cours gardent l’ancien.
          </p>
          <Button
            size="sm"
            onClick={() =>
              setEditing({
                id: 0,
                name: "",
                description: "",
                amount_cents: 0,
                billing: "one_off",
                period: "fiscal_year",
                rolling_interval: null,
                rolling_count: null,
                active: true,
              })
            }
          >
            <Plus /> Nouvelle formule
          </Button>
        </div>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        {plans === null ? (
          <Skeleton className="h-24" />
        ) : plans.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">
            Aucune formule : créez-en une pour que les membres puissent cotiser.
          </p>
        ) : null}
        <ul className="divide-y">
          {(plans ?? []).map((p) => (
            <li
              key={p.id}
              className={cn(
                "flex items-center gap-3 py-3",
                !p.active && "opacity-60"
              )}
            >
              <div className="flex min-w-0 flex-1 flex-col">
                <span className="font-medium">
                  {p.name}{" "}
                  {!p.active && (
                    <span className="text-xs font-normal text-muted-foreground">
                      (inactive)
                    </span>
                  )}
                </span>
                <span className="text-xs text-muted-foreground">
                  {billingLabel[p.billing]} · {planPeriodLabel(p)}
                </span>
              </div>
              <span className="font-semibold tabular-nums">
                {formatCents(p.amount_cents)}
              </span>
              <Button
                variant="ghost"
                size="icon"
                aria-label={`Modifier ${p.name}`}
                onClick={() => setEditing(p)}
              >
                <Pencil />
              </Button>
            </li>
          ))}
        </ul>
      </CardContent>
      <Dialog
        open={editing !== null}
        onOpenChange={(v) => !v && setEditing(null)}
      >
        <DialogContent>
          {editing && (
            <PlanForm
              key={editing.id}
              plan={editing}
              onSaved={(saved) => {
                setPlans((cur) =>
                  (cur ?? []).some((x) => x.id === saved.id)
                    ? (cur ?? []).map((x) => (x.id === saved.id ? saved : x))
                    : [...(cur ?? []), saved]
                );
                setEditing(null);
              }}
            />
          )}
        </DialogContent>
      </Dialog>
    </Card>
  );
}

function PlanForm({
  plan,
  onSaved,
}: {
  plan: MembershipPlanOut;
  onSaved: (p: MembershipPlanOut) => void;
}) {
  const ids = { name: useId(), desc: useId(), amount: useId(), count: useId() };
  const [p, setP] = useState(plan);
  const [amount, setAmount] = useState(
    plan.amount_cents
      ? (plan.amount_cents / 100).toFixed(2).replace(".", ",")
      : ""
  );
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save() {
    const cents = eurosToCents(amount);
    if (!p.name.trim()) return setError("Le nom est obligatoire.");
    if (cents === null || cents < 100)
      return setError("Montant invalide (1 € minimum).");
    if (p.period === "rolling" && !(p.rolling_count && p.rolling_count > 0))
      return setError("Durée invalide.");
    // A Stripe subscription renews on a fixed interval: rolling plans map onto it,
    // fiscal-year plans are anchored to the fiscal-year start.
    setBusy(true);
    const { id, ...body } = p;
    const res = await savePlan(id || undefined, {
      ...body,
      name: p.name.trim(),
      description: p.description?.trim() || null,
      amount_cents: cents,
      rolling_interval: p.period === "rolling" ? p.rolling_interval : null,
      rolling_count: p.period === "rolling" ? p.rolling_count : null,
    });
    setBusy(false);
    if (res.ok) onSaved(res.data);
    else setError(res.error);
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {plan.id ? "Modifier la formule" : "Nouvelle formule"}
        </DialogTitle>
        <DialogDescription>
          Montant, mode de paiement et durée de l’adhésion.
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-1.5 sm:col-span-2">
          <Label htmlFor={ids.name}>Nom</Label>
          <Input
            id={ids.name}
            value={p.name}
            onChange={(e) => setP({ ...p, name: e.target.value })}
          />
        </div>
        <div className="grid gap-1.5 sm:col-span-2">
          <Label htmlFor={ids.desc}>Description</Label>
          <Textarea
            id={ids.desc}
            rows={2}
            value={p.description ?? ""}
            onChange={(e) => setP({ ...p, description: e.target.value })}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.amount}>Montant (€)</Label>
          <Input
            id={ids.amount}
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            className="text-right tabular-nums"
          />
        </div>
        <div className="grid gap-1.5">
          <span className="text-sm font-medium">Paiement</span>
          <Select
            value={p.billing}
            onValueChange={(v) =>
              setP({ ...p, billing: v as MembershipPlanOut["billing"] })
            }
          >
            <SelectTrigger aria-label="Mode de paiement">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {Object.entries(billingLabel).map(([v, l]) => (
                <SelectItem key={v} value={v}>
                  {l}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="grid gap-1.5">
          <span className="text-sm font-medium">Durée</span>
          <Select
            value={p.period}
            onValueChange={(v) =>
              setP({
                ...p,
                period: v as MembershipPlanOut["period"],
                rolling_interval:
                  v === "rolling" ? (p.rolling_interval ?? "year") : null,
                rolling_count: v === "rolling" ? (p.rolling_count ?? 1) : null,
              })
            }
          >
            <SelectTrigger aria-label="Type de durée">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="fiscal_year">
                Jusqu’à la fin de l’exercice
              </SelectItem>
              <SelectItem value="rolling">
                Durée fixe depuis le paiement
              </SelectItem>
            </SelectContent>
          </Select>
        </div>
        {p.period === "rolling" && (
          <div className="flex items-end gap-2">
            <div className="grid gap-1.5">
              <Label htmlFor={ids.count}>Pendant</Label>
              <Input
                id={ids.count}
                type="number"
                min={1}
                value={p.rolling_count ?? 1}
                onChange={(e) =>
                  setP({ ...p, rolling_count: Number(e.target.value) || 1 })
                }
                className="w-20"
              />
            </div>
            <Select
              value={p.rolling_interval ?? "year"}
              onValueChange={(v) =>
                setP({ ...p, rolling_interval: v as "month" | "year" })
              }
            >
              <SelectTrigger className="w-28" aria-label="Unité de durée">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="month">mois</SelectItem>
                <SelectItem value="year">an(s)</SelectItem>
              </SelectContent>
            </Select>
          </div>
        )}
        <Label className="flex items-center gap-3 sm:col-span-2">
          <Switch
            checked={p.active}
            onCheckedChange={(v) => setP({ ...p, active: v })}
          />
          Proposée aux membres
        </Label>
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button onClick={save} disabled={busy}>
          {busy ? "Enregistrement…" : "Enregistrer"}
        </Button>
      </DialogFooter>
    </>
  );
}
