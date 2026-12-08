"use client";

import { useId, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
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
import { formatCents } from "@/lib/finance";
import {
  kindLabel,
  methodLabel,
  mockManualPayment,
  mockRefund,
} from "@/lib/mock/payments";
import { fullName } from "@/lib/roles";
import type {
  MemberCard,
  PaymentKind,
  PaymentMethod,
  PaymentOut,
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

function ManualForm({ onSaved }: { onSaved: (p: PaymentOut) => void }) {
  const me = useAuth();
  const ids = {
    desc: useId(),
    amount: useId(),
    date: useId(),
    note: useId(),
    payer: useId(),
  };
  const [kind, setKind] = useState<PaymentKind>("dues");
  const [member, setMember] = useState<MemberCard | null>(null);
  const [payer, setPayer] = useState("");
  const [description, setDescription] = useState("");
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState<ManualMethod>("cash");
  const [paidAt, setPaidAt] = useState(new Date().toISOString().slice(0, 10));
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Donations may come from someone without an account.
  const needsMember = kind !== "donation";

  async function save() {
    const cents = eurosToCents(amount);
    if (cents === null || cents <= 0) return setError("Montant invalide.");
    if (needsMember && !member)
      return setError("Choisissez le membre qui a payé.");
    if (!needsMember && !member && !payer.trim())
      return setError("Indiquez qui a donné.");
    setBusy(true);
    const res = await mockManualPayment(
      {
        id: me.id,
        firstname: me.firstname,
        name: me.name,
        username: me.username,
      },
      {
        kind,
        user: member,
        payer_name: member ? null : payer.trim(),
        description: description.trim() || kindLabel[kind],
        amount_cents: cents,
        method,
        paid_at: paidAt,
        note: note.trim() || null,
      }
    );
    setBusy(false);
    if (res.ok) onSaved(res.data);
    else setError(res.error);
  }

  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-1.5">
          <span className="text-sm font-medium">Objet</span>
          <Select value={kind} onValueChange={(v) => setKind(v as PaymentKind)}>
            <SelectTrigger aria-label="Objet du paiement">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {(Object.keys(kindLabel) as PaymentKind[]).map((k) => (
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
              aria-label="Nom du donateur sans compte"
              placeholder="…ou nom du donateur sans compte"
              value={payer}
              onChange={(e) => setPayer(e.target.value)}
            />
          )}
        </div>
        <div className="grid gap-1.5 sm:col-span-2">
          <Label htmlFor={ids.desc}>Libellé</Label>
          <Input
            id={ids.desc}
            placeholder={kindLabel[kind]}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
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

/** Full or partial refund with confirmation (#299). */
export function RefundDialog({
  payment,
  onOpenChange,
  onRefunded,
}: {
  payment: PaymentOut | null;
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
  payment: PaymentOut;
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
    const res = await mockRefund(p.id, cents);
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
