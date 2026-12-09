"use client";

import { useEffect, useId, useState } from "react";

import { eurosToCents } from "@/components/custom/expense-sheet";
import { MemberSearch } from "@/components/custom/member-search";
import { Button } from "@/components/ui/button";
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
import { Textarea } from "@/components/ui/textarea";
import {
  listPaidEvents,
  listPlans,
  listRequests,
  recordManualPayment,
  refundPayment,
} from "@/lib/actions/payments";
import { formatCents } from "@/lib/finance";
import { kindLabel, methodLabel } from "@/lib/payments";
import { fullName } from "@/lib/roles";
import type {
  EventOut,
  MemberCard,
  MembershipPlanOut,
  PaymentKind,
  PaymentMethod,
  PaymentOut,
  PaymentRequestOut,
} from "@/lib/types";

type ManualMethod = Exclude<PaymentMethod, "stripe">;

/**
 * Cash, cheque or transfer received by the treasurer (#299). The server then
 * runs the same `fulfil()` as a card payment: a membership period, a
 * registration, a request marked paid.
 */
export function ManualPaymentDialog({
  open,
  onOpenChange,
  onSaved,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSaved: (p: PaymentOut) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Enregistrer un paiement</DialogTitle>
          <DialogDescription>
            Espèces, chèque ou virement reçu hors de l’application. Il a le même
            effet qu’un paiement par carte.
          </DialogDescription>
        </DialogHeader>
        {open && <ManualForm onSaved={onSaved} />}
      </DialogContent>
    </Dialog>
  );
}

/** What a manual payment pays for; invoices are marked paid from /documents. */
type ManualKind = Exclude<PaymentKind, "invoice">;
const MANUAL_KINDS: ManualKind[] = ["dues", "ticket", "donation", "request"];

function ManualForm({ onSaved }: { onSaved: (p: PaymentOut) => void }) {
  const ids = {
    amount: useId(),
    date: useId(),
    note: useId(),
    payer: useId(),
  };
  const [kind, setKind] = useState<ManualKind>("dues");
  const [member, setMember] = useState<MemberCard | null>(null);
  const [payer, setPayer] = useState("");
  const [amount, setAmount] = useState("");
  const [targetId, setTargetId] = useState("");
  const [plans, setPlans] = useState<MembershipPlanOut[]>([]);
  const [events, setEvents] = useState<EventOut[]>([]);
  const [requests, setRequests] = useState<PaymentRequestOut[]>([]);
  const [method, setMethod] = useState<ManualMethod>("cash");
  const [paidAt, setPaidAt] = useState(new Date().toISOString().slice(0, 10));
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Donations and public requests may come from someone without an account.
  const needsMember = kind === "dues" || kind === "ticket";

  useEffect(() => {
    listPlans().then((r) => r.ok && setPlans(r.data.items));
    listPaidEvents().then((r) => r.ok && setEvents(r.data));
    listRequests(true).then((r) => r.ok && setRequests(r.data.items));
  }, []);

  const targets: { id: number; label: string }[] =
    kind === "dues"
      ? plans.map((p) => ({
          id: p.id,
          label: `${p.name} · ${formatCents(p.amount_cents)}`,
        }))
      : kind === "ticket"
        ? events.map((e) => ({
            id: e.id,
            label: `${e.title} · ${formatCents(e.price_cents ?? 0)}`,
          }))
        : kind === "request"
          ? requests.map((r) => ({ id: r.id, label: r.title }))
          : [];

  async function save() {
    const cents = amount.trim() ? eurosToCents(amount) : null;
    if (amount.trim() && (cents === null || cents <= 0))
      return setError("Montant invalide.");
    if (kind === "donation" && cents === null)
      return setError("Indiquez le montant du don.");
    if (kind !== "donation" && !targetId)
      return setError("Choisissez ce que ce paiement règle.");
    if (needsMember && !member)
      return setError("Choisissez le membre qui a payé.");
    if (!needsMember && !member && !payer.trim())
      return setError("Indiquez qui a payé.");
    setBusy(true);
    const target = Number(targetId);
    const res = await recordManualPayment({
      kind,
      method,
      amount_cents: cents,
      paid_at: paidAt,
      note: note.trim() || null,
      user_id: member?.id ?? null,
      payer_name: member ? null : payer.trim() || null,
      plan_id: kind === "dues" ? target : null,
      event_id: kind === "ticket" ? target : null,
      request_id: kind === "request" ? target : null,
    });
    setBusy(false);
    if (res.ok) onSaved(res.data);
    else setError(res.error);
  }

  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-1.5">
          <span className="text-sm font-medium">Objet</span>
          <Select
            value={kind}
            onValueChange={(v) => {
              setKind(v as ManualKind);
              setTargetId("");
            }}
          >
            <SelectTrigger aria-label="Objet du paiement">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {MANUAL_KINDS.map((k) => (
                <SelectItem key={k} value={k}>
                  {kindLabel[k]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="grid gap-1.5">
          <span className="text-sm font-medium">Moyen</span>
          <Select
            value={method}
            onValueChange={(v) => setMethod(v as ManualMethod)}
          >
            <SelectTrigger aria-label="Moyen de paiement">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {(["cash", "cheque", "transfer"] as const).map((m) => (
                <SelectItem key={m} value={m}>
                  {methodLabel[m]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        {kind !== "donation" && (
          <div className="grid gap-1.5 sm:col-span-2">
            <span className="text-sm font-medium">
              {kind === "dues"
                ? "Formule"
                : kind === "ticket"
                  ? "Évènement"
                  : "Demande de paiement"}
            </span>
            {targets.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                {kind === "dues"
                  ? "Aucune formule de cotisation."
                  : kind === "ticket"
                    ? "Aucun évènement payant."
                    : "Aucune demande de paiement ouverte."}
              </p>
            ) : (
              <Select value={targetId} onValueChange={setTargetId}>
                <SelectTrigger aria-label="Ce que le paiement règle">
                  <SelectValue placeholder="Choisir" />
                </SelectTrigger>
                <SelectContent>
                  {targets.map((t) => (
                    <SelectItem key={t.id} value={String(t.id)}>
                      {t.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          </div>
        )}
        <div className="grid gap-1.5 sm:col-span-2">
          <span className="text-sm font-medium">Membre</span>
          {member ? (
            <div className="flex items-center justify-between rounded-md border px-3 py-1.5 text-sm">
              {fullName(member)}
              <Button variant="ghost" size="sm" onClick={() => setMember(null)}>
                Changer
              </Button>
            </div>
          ) : (
            <MemberSearch onPick={setMember} />
          )}
          {!needsMember && !member && (
            <Input
              id={ids.payer}
              aria-label="Nom du payeur sans compte"
              placeholder="…ou nom du payeur sans compte"
              value={payer}
              onChange={(e) => setPayer(e.target.value)}
            />
          )}
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.amount}>
            Montant (€)
            {kind !== "donation" && (
              <span className="font-normal text-muted-foreground">
                {" "}
                (vide : le prix prévu)
              </span>
            )}
          </Label>
          <Input
            id={ids.amount}
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            className="text-right tabular-nums"
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.date}>Reçu le</Label>
          <Input
            id={ids.date}
            type="date"
            value={paidAt}
            onChange={(e) => setPaidAt(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5 sm:col-span-2">
          <Label htmlFor={ids.note}>
            Note{" "}
            <span className="font-normal text-muted-foreground">
              (n° de chèque, facultatif)
            </span>
          </Label>
          <Textarea
            id={ids.note}
            rows={2}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button onClick={save} disabled={busy}>
          {busy ? "Enregistrement…" : "Enregistrer le paiement"}
        </Button>
      </DialogFooter>
    </>
  );
}

/** What a refund needs to know about the payment. */
type Refundable = Pick<
  PaymentOut,
  "id" | "amount_cents" | "refunded_cents" | "description"
> &
  Partial<Pick<PaymentOut, "method" | "kind">>;

/** Full or partial refund with confirmation (#299). */
export function RefundDialog({
  payment,
  onOpenChange,
  onRefunded,
}: {
  payment: Refundable | null;
  onOpenChange: (open: boolean) => void;
  onRefunded: (p: PaymentOut) => void;
}) {
  return (
    <Dialog open={payment !== null} onOpenChange={onOpenChange}>
      <DialogContent>
        {payment && (
          <RefundForm
            key={payment.id}
            payment={payment}
            onRefunded={onRefunded}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function RefundForm({
  payment: p,
  onRefunded,
}: {
  payment: Refundable;
  onRefunded: (p: PaymentOut) => void;
}) {
  const id = useId();
  const left = p.amount_cents - p.refunded_cents;
  const [amount, setAmount] = useState(
    (left / 100).toFixed(2).replace(".", ",")
  );
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const cents = eurosToCents(amount);
  const full = cents === left;

  async function refund() {
    if (cents === null) return;
    setBusy(true);
    const res = await refundPayment(p.id, cents === left ? null : cents);
    setBusy(false);
    if (res.ok) onRefunded(res.data);
    else setError(res.error);
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>Rembourser</DialogTitle>
        <DialogDescription>
          {p.description} · {formatCents(p.amount_cents)}
          {p.refunded_cents > 0 &&
            `, dont ${formatCents(p.refunded_cents)} déjà remboursés`}
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-1.5">
        <Label htmlFor={id}>
          Montant à rembourser (€, {formatCents(left)} maximum)
        </Label>
        <Input
          id={id}
          inputMode="decimal"
          value={amount}
          onChange={(e) => {
            setAmount(e.target.value);
            setConfirming(false);
          }}
          className="w-40 text-right tabular-nums"
        />
      </div>
      <p className="text-sm text-muted-foreground">
        {p.method === "stripe"
          ? "Stripe recrédite la carte du payeur sous quelques jours."
          : "Rendez l’argent hors de l’application : ceci l’enregistre seulement."}{" "}
        Un avoir est émis.{" "}
        {full
          ? p.kind === "dues"
            ? "Le remboursement total met fin à cette période de cotisation."
            : p.kind === "ticket"
              ? "Le remboursement total retire l’inscription à l’évènement."
              : p.kind === "request"
                ? "Le remboursement total rouvre la demande de paiement."
                : ""
          : "Un remboursement partiel ne change rien d’autre."}
      </p>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        {confirming ? (
          <Button variant="destructive" onClick={refund} disabled={busy}>
            {busy
              ? "Remboursement…"
              : `Confirmer le remboursement de ${cents !== null ? formatCents(cents) : "?"}`}
          </Button>
        ) : (
          <Button
            variant="outline"
            onClick={() => setConfirming(true)}
            disabled={cents === null || cents <= 0 || cents > left}
          >
            Rembourser {full ? "intégralement" : "en partie"}
          </Button>
        )}
      </DialogFooter>
    </>
  );
}
