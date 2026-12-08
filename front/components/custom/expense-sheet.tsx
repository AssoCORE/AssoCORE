"use client";

import { Paperclip, X } from "lucide-react";
import { useId, useRef, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import { formatBytes } from "@/lib/format";
import {
  mockCategories,
  mockSaveExpense,
  RECEIPT_MAX_BYTES,
  RECEIPTS_MAX,
} from "@/lib/mock/expenses";
import { FINANCE_ROLES, hasRole } from "@/lib/roles";
import type { ExpenseKind, ExpenseOut, ReceiptOut } from "@/lib/types";
import { cn } from "@/lib/utils";

const kindInfo: Record<ExpenseKind, { label: string; help: string }> = {
  purchase: {
    label: "Demande d’achat",
    help: "Accord avant de dépenser : l’association paie le fournisseur. La facture sera demandée avant le paiement.",
  },
  reimbursement: {
    label: "Note de frais",
    help: "Vous avez déjà payé et demandez un remboursement : joignez le justificatif. Vos coordonnées bancaires se donnent au trésorier hors de l’application.",
  },
};

/** "12,50" or "12.5" → 1250; null when it isn't an amount. */
export function eurosToCents(raw: string) {
  const s = raw.trim().replace(/\s/g, "").replace(",", ".");
  if (!/^\d+(\.\d{1,2})?$/.test(s)) return null;
  return Math.round(Number(s) * 100);
}

/** New request or edit of a pending one (#277). */
export function ExpenseSheet({
  open,
  onOpenChange,
  expense,
  onSaved,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  expense?: ExpenseOut;
  onSaved: (expense: ExpenseOut) => void;
}) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-full gap-0 overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>
            {expense ? "Modifier la demande" : "Nouvelle demande"}
          </SheetTitle>
          <SheetDescription>
            Les trésoriers sont prévenus. Vous pouvez la modifier tant qu’elle
            est en attente.
          </SheetDescription>
        </SheetHeader>
        {open && (
          <ExpenseForm
            expense={expense}
            onSaved={onSaved}
            onCancel={() => onOpenChange(false)}
          />
        )}
      </SheetContent>
    </Sheet>
  );
}

function ExpenseForm({
  expense,
  onSaved,
  onCancel,
}: {
  expense?: ExpenseOut;
  onSaved: (expense: ExpenseOut) => void;
  onCancel: () => void;
}) {
  const me = useAuth();
  const ids = {
    title: useId(),
    reason: useId(),
    amount: useId(),
    date: useId(),
    event: useId(),
  };
  const fileInput = useRef<HTMLInputElement>(null);
  const categories = mockCategories().filter(
    (c) => !c.archived || c.id === expense?.category_id
  );
  const [kind, setKind] = useState<ExpenseKind>(expense?.kind ?? "purchase");
  const [title, setTitle] = useState(expense?.title ?? "");
  const [reason, setReason] = useState(expense?.reason ?? "");
  const [categoryId, setCategoryId] = useState(
    String(expense?.category_id ?? categories[0]?.id ?? "")
  );
  const [amount, setAmount] = useState(
    expense ? (expense.amount_cents / 100).toFixed(2).replace(".", ",") : ""
  );
  const [spentOn, setSpentOn] = useState(expense?.spent_on ?? "");
  const [eventId, setEventId] = useState(
    expense?.event ? String(expense.event.id) : ""
  );
  const [receipts, setReceipts] = useState<ReceiptOut[]>(
    expense?.receipts ?? []
  );
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function addFiles(files: FileList | null) {
    if (!files) return;
    const rejected: string[] = [];
    const added: ReceiptOut[] = [];
    for (const file of Array.from(files)) {
      if (!/^(application\/pdf|image\/(png|jpeg|webp|heic))$/.test(file.type))
        rejected.push(`${file.name} (PDF ou photo uniquement)`);
      else if (file.size > RECEIPT_MAX_BYTES)
        rejected.push(`${file.name} (plus de 10 Mo)`);
      else
        added.push({
          id: -Date.now() - added.length,
          filename: file.name,
          content_type: file.type,
          size: file.size,
          url: URL.createObjectURL(file),
        });
    }
    const room = RECEIPTS_MAX - receipts.length;
    if (added.length > room)
      rejected.push(`${RECEIPTS_MAX} justificatifs maximum`);
    setReceipts((cur) => [...cur, ...added.slice(0, Math.max(room, 0))]);
    setError(rejected.length ? `Non ajoutés : ${rejected.join(", ")}` : null);
  }

  async function submit() {
    const cents = eurosToCents(amount);
    if (!title.trim()) return setError("Donnez un titre à la demande.");
    if (cents === null || cents <= 0)
      return setError("Montant invalide (ex. 12,50).");
    if (kind === "reimbursement" && !spentOn)
      return setError("Indiquez la date de l’achat.");
    if (kind === "reimbursement" && receipts.length === 0)
      return setError("Une note de frais doit avoir au moins un justificatif.");
    setError(null);
    setBusy(true);
    const res = await mockSaveExpense(
      {
        id: me.id,
        finance: hasRole(me, ...FINANCE_ROLES),
        card: {
          id: me.id,
          firstname: me.firstname,
          name: me.name,
          username: me.username,
        },
      },
      {
        kind,
        category_id: Number(categoryId),
        title: title.trim(),
        reason: reason.trim(),
        amount_cents: cents,
        spent_on: spentOn || null,
        event_id: eventId ? Number(eventId) : null,
      },
      receipts,
      expense?.id
    );
    setBusy(false);
    if (res.ok) onSaved(res.data);
    else setError(res.error);
  }

  return (
    <>
      <div className="flex flex-col gap-5 px-4 pb-4">
        <fieldset className="grid gap-2">
          <legend className="mb-1 text-sm font-medium">Type de demande</legend>
          <div className="grid grid-cols-2 gap-2">
            {(Object.keys(kindInfo) as ExpenseKind[]).map((k) => (
              <Button
                key={k}
                type="button"
                variant={kind === k ? "default" : "outline"}
                aria-pressed={kind === k}
                onClick={() => setKind(k)}
              >
                {kindInfo[k].label}
              </Button>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">{kindInfo[kind].help}</p>
        </fieldset>

        <div className="grid gap-1.5">
          <Label htmlFor={ids.title}>Objet</Label>
          <Input
            id={ids.title}
            value={title}
            maxLength={120}
            onChange={(e) => setTitle(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.reason}>Motif</Label>
          <Textarea
            id={ids.reason}
            rows={2}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="grid gap-1.5">
            <span className="text-sm font-medium">Catégorie</span>
            <Select value={categoryId} onValueChange={setCategoryId}>
              <SelectTrigger aria-label="Catégorie">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {categories.map((c) => (
                  <SelectItem key={c.id} value={String(c.id)}>
                    {c.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={ids.amount}>Montant (€)</Label>
            <Input
              id={ids.amount}
              inputMode="decimal"
              placeholder="0,00"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              className="text-right tabular-nums"
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={ids.date}>
              Date d’achat{" "}
              {kind === "purchase" && (
                <span className="font-normal text-muted-foreground">
                  (facultatif)
                </span>
              )}
            </Label>
            <Input
              id={ids.date}
              type="date"
              value={spentOn}
              onChange={(e) => setSpentOn(e.target.value)}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={ids.event}>
              Évènement lié{" "}
              <span className="font-normal text-muted-foreground">
                (n°, facultatif)
              </span>
            </Label>
            <Input
              id={ids.event}
              inputMode="numeric"
              value={eventId}
              onChange={(e) => setEventId(e.target.value.replace(/\D/g, ""))}
            />
          </div>
        </div>

        <div className="grid gap-2">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium">
              Justificatifs{" "}
              <span className="font-normal text-muted-foreground">
                (
                {kind === "reimbursement"
                  ? "obligatoire"
                  : "facture du fournisseur, avant paiement"}
                )
              </span>
            </span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => fileInput.current?.click()}
              disabled={receipts.length >= RECEIPTS_MAX}
            >
              <Paperclip />
              Ajouter
            </Button>
            <input
              ref={fileInput}
              type="file"
              accept="application/pdf,image/png,image/jpeg,image/webp,image/heic"
              multiple
              hidden
              onChange={(e) => {
                addFiles(e.target.files);
                e.target.value = "";
              }}
            />
          </div>
          {receipts.length > 0 && (
            <ul className="flex flex-col gap-1">
              {receipts.map((r) => (
                <li
                  key={r.id}
                  className="flex items-center gap-2 rounded-md border px-2 py-1 text-sm"
                >
                  <Paperclip className="size-3.5 text-muted-foreground" />
                  <span className="flex-1 truncate">{r.filename}</span>
                  <span className="text-xs text-muted-foreground">
                    {formatBytes(r.size)}
                  </span>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="size-6"
                    aria-label={`Retirer ${r.filename}`}
                    onClick={() =>
                      setReceipts((cur) => cur.filter((x) => x.id !== r.id))
                    }
                  >
                    <X className="size-3.5" />
                  </Button>
                </li>
              ))}
            </ul>
          )}
          <p className="text-xs text-muted-foreground">
            PDF ou photo, 10 Mo et 5 fichiers maximum. La localisation des
            photos est retirée.
          </p>
        </div>

        {error && (
          <p role="alert" className={cn("text-sm text-destructive")}>
            {error}
          </p>
        )}
      </div>

      <SheetFooter className="border-t sm:flex-row sm:justify-end">
        <Button variant="outline" onClick={onCancel} disabled={busy}>
          Annuler
        </Button>
        <Button onClick={submit} disabled={busy}>
          {busy ? "Envoi…" : expense ? "Enregistrer" : "Envoyer la demande"}
        </Button>
      </SheetFooter>
    </>
  );
}
