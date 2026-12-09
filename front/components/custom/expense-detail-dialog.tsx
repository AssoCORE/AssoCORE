"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import {
  Ban,
  Check,
  Download,
  Pencil,
  TriangleAlert,
  Wallet,
  X,
} from "lucide-react";
import { useId, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { StockArrival } from "@/components/custom/stock-arrival";
import { UserImage } from "@/components/custom/user-image";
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
import { Textarea } from "@/components/ui/textarea";
import { type Decision, decideExpense } from "@/lib/actions/expenses";
import { receiptUrl } from "@/lib/expenses";
import { formatCents } from "@/lib/finance";
import { formatBytes } from "@/lib/format";
import { FINANCE_ROLES, fullName, hasRole } from "@/lib/roles";
import type { BudgetSummaryOut, ExpenseOut, ExpenseStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

export const statusInfo: Record<
  ExpenseStatus,
  { label: string; className: string }
> = {
  pending: {
    label: "En attente",
    className: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  },
  approved: {
    label: "Approuvée",
    className: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
  },
  rejected: {
    label: "Refusée",
    className: "bg-destructive/10 text-destructive",
  },
  paid: { label: "Payée", className: "bg-primary/10 text-primary" },
  canceled: { label: "Annulée", className: "bg-muted text-muted-foreground" },
};

export function statusLabel(e: ExpenseOut) {
  // A paid note de frais reads "remboursée".
  return e.status === "paid" && e.kind === "reimbursement"
    ? "Remboursée"
    : statusInfo[e.status].label;
}

const INLINE = /^(application\/pdf|image\/(png|jpeg|gif|webp))$/;

type Mode = "view" | "approve" | "reject" | "pay";

/** Receipts, then approve / reject / mark paid for finance roles (#278). */
export function ExpenseDetailDialog({
  expense,
  summary,
  onOpenChange,
  onChanged,
  onEdit,
}: {
  expense: ExpenseOut | null;
  /** The budget shown on the page, to warn before an over-budget approval. */
  summary: BudgetSummaryOut | null;
  onOpenChange: (open: boolean) => void;
  onChanged: (expense: ExpenseOut) => void;
  onEdit: (expense: ExpenseOut) => void;
}) {
  return (
    <Dialog open={expense !== null} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        {expense && (
          <Detail
            key={`${expense.id}-${expense.status}`}
            expense={expense}
            summary={summary}
            onChanged={onChanged}
            onEdit={onEdit}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function Detail({
  expense: e,
  summary,
  onChanged,
  onEdit,
}: {
  expense: ExpenseOut;
  summary: BudgetSummaryOut | null;
  onChanged: (expense: ExpenseOut) => void;
  onEdit: (expense: ExpenseOut) => void;
}) {
  const me = useAuth();
  const finance = hasRole(me, ...FINANCE_ROLES);
  const own = e.requester?.id === me.id;
  const ids = { note: useId(), ref: useId(), date: useId() };
  const [mode, setMode] = useState<Mode>("view");
  const [note, setNote] = useState("");
  const [reference, setReference] = useState("");
  const [paidAt, setPaidAt] = useState(new Date().toISOString().slice(0, 10));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // What approving would take past the category's remaining budget; the
  // backend asks for a note then, this only warns ahead.
  const remaining =
    summary?.fiscal_year === e.fiscal_year
      ? summary.categories.find((c) => c.category_id === e.category_id)
          ?.remaining_cents
      : undefined;
  const overrun =
    e.status === "pending" && remaining !== undefined
      ? Math.max(0, e.amount_cents - remaining)
      : 0;

  async function run(d: Decision) {
    setBusy(true);
    setError(null);
    const res = await decideExpense(e.id, d);
    setBusy(false);
    if (res.ok) onChanged(res.data);
    else setError(res.error);
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle className="flex flex-wrap items-center gap-2 pr-6">
          {e.title}
          <span
            className={cn(
              "rounded-full px-2 py-0.5 text-xs font-medium",
              statusInfo[e.status].className
            )}
          >
            {statusLabel(e)}
          </span>
        </DialogTitle>
        <DialogDescription>
          {e.kind === "purchase" ? "Demande d’achat" : "Note de frais"} ·{" "}
          {e.category_name} · exercice {e.fiscal_year}
        </DialogDescription>
      </DialogHeader>

      <dl className="grid gap-3 text-sm sm:grid-cols-3">
        <Field label="Montant">
          <span className="text-lg font-bold tabular-nums">
            {formatCents(e.amount_cents)}
          </span>
        </Field>
        <Field label="Demandeur">
          {e.requester
            ? fullName(e.requester)
            : (e.beneficiary_name ?? "Compte supprimé")}
        </Field>
        <Field label="Envoyée le">
          {format(new Date(e.created_at), "d MMM yyyy", { locale: fr })}
        </Field>
        {e.spent_on && (
          <Field label="Date d’achat">
            {format(new Date(e.spent_on), "d MMM yyyy", { locale: fr })}
          </Field>
        )}
        {e.event_id && (
          <Field label="Évènement">
            <a className="underline" href={`/event/${e.event_id}`}>
              Voir l’évènement
            </a>
          </Field>
        )}
        {e.reason && (
          <div className="sm:col-span-3">
            <Field label="Motif">{e.reason}</Field>
          </div>
        )}
        {e.decided_by && (
          <Field label="Décidée par">
            {fullName(e.decided_by)}
            {e.decided_at &&
              `, le ${format(new Date(e.decided_at), "d MMM", { locale: fr })}`}
          </Field>
        )}
        {e.decision_note && (
          <div className="sm:col-span-2">
            <Field label="Note de décision">{e.decision_note}</Field>
          </div>
        )}
        {e.paid_at && (
          <Field
            label={e.kind === "reimbursement" ? "Remboursée le" : "Payée le"}
          >
            {format(new Date(e.paid_at), "d MMM yyyy", { locale: fr })} ·{" "}
            {e.payment_reference}
          </Field>
        )}
      </dl>

      <section className="flex flex-col gap-2">
        <h3 className="text-sm font-medium">
          Justificatifs ({e.receipts.length})
        </h3>
        {e.receipts.length === 0 ? (
          <p className="text-xs text-muted-foreground">
            Aucun.
            {e.kind === "purchase" &&
              " La facture du fournisseur sera nécessaire pour payer."}
          </p>
        ) : (
          <ul className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {e.receipts.map((r) => (
              <li key={r.id} className="overflow-hidden rounded-md border">
                {INLINE.test(r.content_type) &&
                r.content_type !== "application/pdf" ? (
                  <a
                    href={receiptUrl(r.id)}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    <UserImage
                      src={receiptUrl(r.id)}
                      alt={r.filename}
                      className="aspect-[3/4] w-full bg-white object-contain"
                    />
                  </a>
                ) : (
                  <a
                    href={receiptUrl(r.id)}
                    download={r.filename}
                    className="flex aspect-[3/4] flex-col items-center justify-center gap-1 bg-muted/40 p-2 text-center text-xs hover:bg-muted"
                  >
                    <Download className="size-5" />
                    <span className="line-clamp-2 break-all">{r.filename}</span>
                    <span className="text-muted-foreground">
                      {formatBytes(r.size)}
                    </span>
                  </a>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      {finance && e.kind === "purchase" && e.status === "paid" && (
        <StockArrival expenseId={e.id} />
      )}

      {mode === "approve" && (
        <div className="grid gap-2 rounded-md border p-3">
          {overrun > 0 && (
            <p className="flex items-start gap-1.5 text-sm text-amber-700 dark:text-amber-300">
              <TriangleAlert className="mt-0.5 size-4 shrink-0" />
              Dépassement de {formatCents(overrun)} sur le budget restant de «{" "}
              {e.category_name} » : justifiez l’approbation.
            </p>
          )}
          <Label htmlFor={ids.note}>
            Note {overrun > 0 ? "(obligatoire)" : "(facultatif)"}
          </Label>
          <Textarea
            id={ids.note}
            rows={2}
            value={note}
            onChange={(x) => setNote(x.target.value)}
          />
        </div>
      )}
      {mode === "reject" && (
        <div className="grid gap-2 rounded-md border p-3">
          <Label htmlFor={ids.note}>Motif du refus (envoyé au demandeur)</Label>
          <Textarea
            id={ids.note}
            rows={2}
            value={note}
            onChange={(x) => setNote(x.target.value)}
          />
        </div>
      )}
      {mode === "pay" && (
        <div className="grid gap-3 rounded-md border p-3 sm:grid-cols-2">
          <p className="text-xs text-muted-foreground sm:col-span-2">
            Faites le virement depuis l’interface de la banque, puis notez-le
            ici. AssoCORE ne conserve aucun RIB.
          </p>
          <div className="grid gap-1.5">
            <Label htmlFor={ids.ref}>Référence du virement</Label>
            <Input
              id={ids.ref}
              value={reference}
              onChange={(x) => setReference(x.target.value)}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={ids.date}>Date</Label>
            <Input
              id={ids.date}
              type="date"
              value={paidAt}
              onChange={(x) => setPaidAt(x.target.value)}
            />
          </div>
        </div>
      )}

      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      {finance &&
        own &&
        (e.status === "pending" || e.status === "approved") && (
          <p className="text-xs text-muted-foreground">
            C’est votre demande : un autre trésorier ou un admin doit la
            traiter.
          </p>
        )}

      <DialogFooter className="flex-wrap gap-2">
        {mode !== "view" ? (
          <>
            <Button
              variant="outline"
              onClick={() => setMode("view")}
              disabled={busy}
            >
              Retour
            </Button>
            {mode === "approve" && (
              <Button
                onClick={() =>
                  run({ action: "approve", note: note.trim() || null })
                }
                disabled={busy || (overrun > 0 && !note.trim())}
              >
                <Check /> Approuver
              </Button>
            )}
            {mode === "reject" && (
              <Button
                variant="destructive"
                onClick={() => run({ action: "reject", note: note.trim() })}
                disabled={busy || !note.trim()}
              >
                <X /> Refuser
              </Button>
            )}
            {mode === "pay" && (
              <Button
                onClick={() =>
                  run({
                    action: "mark-paid",
                    reference: reference.trim(),
                    paidAt,
                  })
                }
                disabled={busy || !reference.trim() || !paidAt}
              >
                <Wallet />{" "}
                {e.kind === "reimbursement"
                  ? "Marquer remboursée"
                  : "Marquer payée"}
              </Button>
            )}
          </>
        ) : (
          <>
            {e.can_edit && (
              <>
                <Button
                  variant="ghost"
                  onClick={() => run({ action: "cancel" })}
                  disabled={busy}
                >
                  <Ban /> Annuler la demande
                </Button>
                <Button variant="outline" onClick={() => onEdit(e)}>
                  <Pencil /> Modifier
                </Button>
              </>
            )}
            {e.can_decide && e.status === "pending" && (
              <>
                <Button variant="outline" onClick={() => setMode("reject")}>
                  <X /> Refuser
                </Button>
                <Button onClick={() => setMode("approve")}>
                  <Check /> Approuver
                </Button>
              </>
            )}
            {e.can_decide && e.status === "approved" && (
              <Button onClick={() => setMode("pay")}>
                <Wallet /> {e.kind === "reimbursement" ? "Rembourser" : "Payer"}
              </Button>
            )}
          </>
        )}
      </DialogFooter>
    </>
  );
}

function Field({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}
