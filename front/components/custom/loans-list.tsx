"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import { Check, CornerDownLeft, PackageOpen, X } from "lucide-react";
import { useEffect, useId, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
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
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { mockLoanAction, mockLoans } from "@/lib/mock/inventory";
import { fullName } from "@/lib/roles";
import type { LoanOut, LoanStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

export const loanStatusInfo: Record<
  LoanStatus,
  { label: string; className: string }
> = {
  requested: {
    label: "Demandé",
    className: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  },
  approved: {
    label: "Validé",
    className: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
  },
  rejected: {
    label: "Refusé",
    className: "bg-destructive/10 text-destructive",
  },
  canceled: { label: "Annulé", className: "bg-muted text-muted-foreground" },
  out: { label: "En prêt", className: "bg-primary/10 text-primary" },
  returned: { label: "Rendu", className: "bg-muted text-muted-foreground" },
  lost: { label: "Perte", className: "bg-destructive/10 text-destructive" },
};

const day = (iso: string) => format(new Date(iso), "d MMM", { locale: fr });

/**
 * Loans: the borrower's own ("Mes emprunts", #287) or every loan for managers
 * (#288), with borrower names for managers only.
 */
export function LoansList({
  mode,
  version,
  onChanged,
}: {
  mode: "mine" | "manage";
  version: number;
  onChanged: () => void;
}) {
  const me = useAuth();
  const [filter, setFilter] = useState<"open" | "all">("open");
  const [overdue, setOverdue] = useState(false);
  const [loans, setLoans] = useState<LoanOut[] | null>(null);
  const [rejecting, setRejecting] = useState<LoanOut | null>(null);
  const [returning, setReturning] = useState<LoanOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the refetch trigger
  useEffect(() => {
    let live = true;
    mockLoans({
      mine: mode === "mine" ? me.id : undefined,
      status: filter === "open" ? "open" : undefined,
      overdue: mode === "manage" && overdue,
    }).then((l) => live && setLoans(l));
    return () => {
      live = false;
    };
  }, [mode, filter, overdue, me.id, version]);

  async function act(loan: LoanOut, a: Parameters<typeof mockLoanAction>[2]) {
    setError(null);
    const res = await mockLoanAction(loan.id, me, a);
    if (!res.ok) setError(res.error);
    onChanged();
  }

  const now = new Date().toISOString();

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        {(["open", "all"] as const).map((f) => (
          <Button
            key={f}
            size="sm"
            variant={filter === f ? "secondary" : "ghost"}
            aria-pressed={filter === f}
            onClick={() => setFilter(f)}
          >
            {f === "open" ? "En cours" : "Tous"}
          </Button>
        ))}
        {mode === "manage" && (
          <Label className="ml-auto flex items-center gap-2 text-sm">
            <Switch checked={overdue} onCheckedChange={setOverdue} />
            En retard seulement
          </Label>
        )}
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      {loans === null ? (
        <Skeleton className="h-24" />
      ) : loans.length === 0 ? (
        <p className="py-6 text-center text-sm text-muted-foreground">
          {mode === "mine" ? "Aucun emprunt." : "Aucun prêt."}
        </p>
      ) : (
        <ul className="divide-y">
          {loans.map((l) => {
            const late = l.status === "out" && l.due_at < now;
            const mine = l.borrower?.id === me.id;
            return (
              <li
                key={l.id}
                className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center"
              >
                <div className="flex min-w-0 flex-1 flex-col">
                  <span className="font-medium">
                    {l.quantity} × {l.item.name}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {mode === "manage" &&
                      `${l.borrower ? fullName(l.borrower) : "Emprunteur supprimé"} · `}
                    du {day(l.from_date)} au {day(l.due_at)}
                    {l.event && ` · ${l.event.title}`}
                    {l.decision_note && ` · ${l.decision_note}`}
                    {l.status === "lost" &&
                      ` · ${l.quantity - (l.returned_quantity ?? 0)} perdu(s)`}
                  </span>
                </div>
                <span
                  className={cn(
                    "w-fit rounded-full px-2 py-0.5 text-xs font-medium",
                    late
                      ? "bg-destructive/10 text-destructive"
                      : loanStatusInfo[l.status].className
                  )}
                >
                  {late ? "En retard" : loanStatusInfo[l.status].label}
                </span>
                <div className="flex flex-wrap gap-1">
                  {mode === "manage" && l.status === "requested" && (
                    <>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => setRejecting(l)}
                      >
                        <X /> Refuser
                      </Button>
                      <Button
                        size="sm"
                        onClick={() => act(l, { action: "approve" })}
                      >
                        <Check /> Valider
                      </Button>
                    </>
                  )}
                  {mode === "manage" && l.status === "approved" && (
                    <Button
                      size="sm"
                      onClick={() => act(l, { action: "handout" })}
                    >
                      <PackageOpen /> Remettre
                    </Button>
                  )}
                  {mode === "manage" && l.status === "out" && (
                    <Button size="sm" onClick={() => setReturning(l)}>
                      <CornerDownLeft /> Enregistrer le retour
                    </Button>
                  )}
                  {mine &&
                    (l.status === "requested" || l.status === "approved") && (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => act(l, { action: "cancel" })}
                      >
                        Annuler
                      </Button>
                    )}
                </div>
              </li>
            );
          })}
        </ul>
      )}

      <Dialog
        open={rejecting !== null}
        onOpenChange={(v) => !v && setRejecting(null)}
      >
        <DialogContent>
          {rejecting && (
            <RejectForm
              loan={rejecting}
              onDone={async (note) => {
                await act(rejecting, { action: "reject", note });
                setRejecting(null);
              }}
            />
          )}
        </DialogContent>
      </Dialog>
      <Dialog
        open={returning !== null}
        onOpenChange={(v) => !v && setReturning(null)}
      >
        <DialogContent>
          {returning && (
            <ReturnForm
              loan={returning}
              onDone={async (returned, condition) => {
                await act(returning, {
                  action: "return",
                  returned,
                  condition,
                });
                setReturning(null);
              }}
            />
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}

function RejectForm({
  loan,
  onDone,
}: {
  loan: LoanOut;
  onDone: (note: string) => void;
}) {
  const id = useId();
  const [note, setNote] = useState("");
  return (
    <>
      <DialogHeader>
        <DialogTitle>Refuser le prêt</DialogTitle>
        <DialogDescription>
          {loan.quantity} × {loan.item.name}. Le motif est envoyé à
          l’emprunteur.
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-1.5">
        <Label htmlFor={id}>Motif</Label>
        <Textarea
          id={id}
          rows={2}
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
      </div>
      <DialogFooter>
        <Button
          variant="destructive"
          disabled={!note.trim()}
          onClick={() => onDone(note.trim())}
        >
          Refuser
        </Button>
      </DialogFooter>
    </>
  );
}

/** A partial return records the missing quantity as lost (and a loss movement). */
function ReturnForm({
  loan,
  onDone,
}: {
  loan: LoanOut;
  onDone: (returned: number, condition: string | null) => void;
}) {
  const ids = { qty: useId(), cond: useId() };
  const [qty, setQty] = useState(String(loan.quantity));
  const [condition, setCondition] = useState("");
  const n = Number(qty);
  const valid = /^\d+$/.test(qty) && n <= loan.quantity;
  return (
    <>
      <DialogHeader>
        <DialogTitle>Retour : {loan.item.name}</DialogTitle>
        <DialogDescription>
          {loan.quantity} {loan.item.unit}(s) prêté(s)
          {loan.borrower && ` à ${fullName(loan.borrower)}`}.
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-4">
        <div className="grid gap-1.5">
          <Label htmlFor={ids.qty}>Quantité rendue</Label>
          <Input
            id={ids.qty}
            inputMode="numeric"
            value={qty}
            onChange={(e) => setQty(e.target.value)}
            className="w-24"
          />
          {valid && n < loan.quantity && (
            <p className="text-xs text-destructive">
              {loan.quantity - n} manquant(s) : enregistré(s) comme perte et
              retiré(s) du stock.
            </p>
          )}
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.cond}>État au retour</Label>
          <Textarea
            id={ids.cond}
            rows={2}
            value={condition}
            onChange={(e) => setCondition(e.target.value)}
          />
        </div>
      </div>
      <DialogFooter>
        <Button
          disabled={!valid}
          onClick={() => onDone(n, condition.trim() || null)}
        >
          Enregistrer le retour
        </Button>
      </DialogFooter>
    </>
  );
}
