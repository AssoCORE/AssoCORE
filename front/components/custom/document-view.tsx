"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import { Download, Mail } from "lucide-react";
import { useState } from "react";

import { NotWired } from "@/components/custom/not-wired";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { formatCents } from "@/lib/finance";
import {
  association,
  docTypeLabel,
  isOverdue,
  mockResend,
} from "@/lib/mock/documents";
import type { DocumentOut } from "@/lib/types";
import { cn } from "@/lib/utils";

const day = (iso: string) =>
  format(new Date(iso), "d MMMM yyyy", { locale: fr });

/** Status as the app shows it, including refunds through credit notes. */
export function documentState(d: DocumentOut): {
  label: string;
  className: string;
} {
  if (d.status === "draft")
    return { label: "Brouillon", className: "bg-muted text-muted-foreground" };
  if (d.status === "canceled")
    return {
      label: "Annulée",
      className: "bg-destructive/10 text-destructive",
    };
  if (d.credited_cents > 0)
    return d.credited_cents >= d.total_cents
      ? {
          label: "Remboursé",
          className: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
        }
      : {
          label: "Partiellement remboursé",
          className: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
        };
  if (isOverdue(d))
    return {
      label: "En retard",
      className: "bg-destructive/10 text-destructive",
    };
  if (d.type === "invoice")
    return d.status === "paid"
      ? { label: "Payée", className: "bg-primary/10 text-primary" }
      : {
          label: "À payer",
          className: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
        };
  return { label: "Émis", className: "bg-primary/10 text-primary" };
}

/**
 * What the PDF will hold (#315). The stored PDF is the legal copy and is
 * rendered once by the backend; this is a reading view.
 */
export function DocumentPreview({
  doc,
  onOpen,
}: {
  doc: DocumentOut;
  onOpen?: (id: number) => void;
}) {
  return (
    <article className="flex flex-col gap-4 rounded-md border bg-white p-5 text-sm text-black">
      <header className="flex flex-wrap justify-between gap-4">
        <div className="flex flex-col text-xs">
          <span className="text-base font-bold">
            {association.association_name}
          </span>
          <span>{association.association_address}</span>
          {association.association_rna && (
            <span>RNA {association.association_rna}</span>
          )}
          {association.association_siret && (
            <span>SIRET {association.association_siret}</span>
          )}
        </div>
        <div className="flex flex-col items-end text-xs">
          <span className="text-base font-bold">
            {docTypeLabel[doc.type]} {doc.number ?? "(brouillon)"}
          </span>
          {doc.issued_at && <span>Émis le {day(doc.issued_at)}</span>}
          {doc.due_at && doc.type === "invoice" && (
            <span>Échéance : {day(doc.due_at)}</span>
          )}
        </div>
      </header>
      <div className="text-xs">
        <span className="text-neutral-500">Destinataire</span>
        <p className="font-medium">{doc.recipient_name}</p>
        {doc.recipient_address && <p>{doc.recipient_address}</p>}
      </div>
      {doc.references && (
        <p className="text-xs">
          Corrige le document{" "}
          {onOpen ? (
            <button
              type="button"
              className="underline"
              onClick={() => onOpen(doc.references?.id ?? 0)}
            >
              {doc.references.number}
            </button>
          ) : (
            doc.references.number
          )}
          .
        </p>
      )}
      <table className="w-full text-xs">
        <thead className="border-b text-neutral-500">
          <tr>
            <th className="py-1 text-left font-medium">Désignation</th>
            <th className="py-1 text-right font-medium">Qté</th>
            <th className="py-1 text-right font-medium">Prix unitaire</th>
            <th className="py-1 text-right font-medium">Total</th>
          </tr>
        </thead>
        <tbody>
          {doc.lines.map((l, i) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: lines are positional
            <tr key={i} className="border-b border-neutral-100">
              <td className="py-1">{l.label}</td>
              <td className="py-1 text-right tabular-nums">{l.quantity}</td>
              <td className="py-1 text-right tabular-nums">
                {formatCents(l.unit_cents)}
              </td>
              <td className="py-1 text-right tabular-nums">
                {formatCents(l.quantity * l.unit_cents)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="self-end text-base font-bold tabular-nums">
        Total : {formatCents(doc.total_cents)}
      </p>
      <footer className="flex flex-col gap-1 border-t pt-2 text-[11px] text-neutral-600">
        <span>{association.legal_vat_mention}</span>
        {doc.type === "invoice" && (
          <span>{association.invoice_payment_terms}</span>
        )}
        {doc.type === "invoice" && association.bank_iban && (
          <span>
            IBAN {association.bank_iban} · BIC {association.bank_bic}
          </span>
        )}
      </footer>
    </article>
  );
}

/** One document: preview, credit notes, download and resend (#317, #318). */
export function DocumentDialog({
  doc,
  onOpenChange,
  onOpen,
  children,
}: {
  doc: DocumentOut | null;
  onOpenChange: (open: boolean) => void;
  onOpen?: (id: number) => void;
  /** Extra actions (invoice issuing, cancelling…). */
  children?: React.ReactNode;
}) {
  const [sent, setSent] = useState(false);
  return (
    <Dialog
      open={doc !== null}
      onOpenChange={(v) => {
        onOpenChange(v);
        setSent(false);
      }}
    >
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        {doc && (
          <>
            <DialogHeader>
              <DialogTitle className="flex flex-wrap items-center gap-2 pr-6">
                {docTypeLabel[doc.type]} {doc.number ?? "brouillon"}
                <span
                  className={cn(
                    "rounded-full px-2 py-0.5 text-xs font-medium",
                    documentState(doc).className
                  )}
                >
                  {documentState(doc).label}
                </span>
                <NotWired issue={315} />
              </DialogTitle>
              <DialogDescription>
                {doc.sent_at
                  ? `Envoyé par email le ${day(doc.sent_at)}.`
                  : "Pas encore envoyé."}
              </DialogDescription>
            </DialogHeader>
            <DocumentPreview doc={doc} onOpen={onOpen} />
            {doc.credit_notes.length > 0 && (
              <p className="text-sm">
                Avoirs :{" "}
                {doc.credit_notes.map((c, i) => (
                  <span key={c.id}>
                    {i > 0 && ", "}
                    {onOpen ? (
                      <button
                        type="button"
                        className="underline"
                        onClick={() => onOpen(c.id)}
                      >
                        {c.number}
                      </button>
                    ) : (
                      c.number
                    )}{" "}
                    ({formatCents(c.total_cents)})
                  </span>
                ))}
              </p>
            )}
            <DialogFooter className="flex-wrap gap-2">
              {children}
              {doc.status !== "draft" && (
                <>
                  <Button
                    variant="outline"
                    onClick={async () => {
                      await mockResend();
                      setSent(true);
                    }}
                    disabled={sent}
                  >
                    <Mail /> {sent ? "Renvoyé" : "Renvoyer par email"}
                  </Button>
                  <Button
                    variant="outline"
                    disabled
                    title="Le PDF arrive avec #315"
                  >
                    <Download /> PDF
                  </Button>
                </>
              )}
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
