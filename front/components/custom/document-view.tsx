"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import { Download, Mail } from "lucide-react";
import { useState, useTransition } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { resendDocument } from "@/lib/actions/documents";
import { docTypeLabel } from "@/lib/documents";
import { formatCents } from "@/lib/finance";
import type { DocumentLink, DocumentOut } from "@/lib/types";
import { cn } from "@/lib/utils";

const day = (iso: string) =>
  format(new Date(iso), "d MMMM yyyy", { locale: fr });

const linkLabel = (l: DocumentLink) =>
  `${docTypeLabel[l.type]} ${l.number ?? "(brouillon)"}`;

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
  if (d.credit_state)
    return {
      label:
        d.credit_state === "full" ? "Remboursé" : "Partiellement remboursé",
      className: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
    };
  if (d.overdue)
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

function Links({
  links,
  onOpen,
}: {
  links: DocumentLink[];
  onOpen?: (id: number) => void;
}) {
  return links.map((l, i) => (
    <span key={l.id}>
      {i > 0 && ", "}
      {onOpen ? (
        <button
          type="button"
          className="underline"
          onClick={() => onOpen(l.id)}
        >
          {linkLabel(l)}
        </button>
      ) : (
        linkLabel(l)
      )}{" "}
      ({formatCents(l.total_cents)})
    </span>
  ));
}

/**
 * What the document says. The PDF, rendered once by the backend when the
 * document is issued, is the legal copy: this is a reading view.
 */
export function DocumentPreview({
  doc,
  onOpen,
}: {
  doc: DocumentOut;
  onOpen?: (id: number) => void;
}) {
  return (
    <article className="flex flex-col gap-4 rounded-md border bg-card p-5 text-sm">
      <header className="flex flex-wrap justify-between gap-4 text-xs">
        <div>
          <span className="text-muted-foreground">Destinataire</span>
          <p className="font-medium">{doc.recipient_name}</p>
          {doc.recipient_address && (
            <p className="whitespace-pre-line">{doc.recipient_address}</p>
          )}
          {doc.recipient_siret && <p>SIRET {doc.recipient_siret}</p>}
        </div>
        <div className="flex flex-col items-end">
          {doc.issued_at && <span>Émis le {day(doc.issued_at)}</span>}
          {doc.due_at && doc.type === "invoice" && (
            <span>Échéance : {day(doc.due_at)}</span>
          )}
          {doc.paid_at && <span>Payé le {day(doc.paid_at)}</span>}
        </div>
      </header>
      {doc.corrects.length > 0 && (
        <p className="text-xs">
          Corrige : <Links links={doc.corrects} onOpen={onOpen} />.
        </p>
      )}
      <table className="w-full text-xs">
        <thead className="border-b text-muted-foreground">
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
            <tr key={i} className="border-b border-border/50">
              <td className="py-1">{l.label}</td>
              <td className="py-1 text-right tabular-nums">{l.quantity}</td>
              <td className="py-1 text-right tabular-nums">
                {formatCents(l.unit_cents)}
              </td>
              <td className="py-1 text-right tabular-nums">
                {formatCents(l.total_cents)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="self-end text-base font-bold tabular-nums">
        Total : {formatCents(doc.total_cents)}
      </p>
    </article>
  );
}

/** One document: details, credit notes, PDF and resend (#317, #318). */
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
  const [resend, setResend] = useState<{ ok: boolean; text: string } | null>(
    null
  );
  const [pending, startTransition] = useTransition();
  return (
    <Dialog
      open={doc !== null}
      onOpenChange={(v) => {
        onOpenChange(v);
        setResend(null);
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
              </DialogTitle>
              <DialogDescription>
                {doc.status === "draft"
                  ? "Brouillon : il reçoit son numéro à l’émission."
                  : doc.sent_at
                    ? `Envoyé par email le ${day(doc.sent_at)}.`
                    : "Pas encore envoyé par email."}
              </DialogDescription>
            </DialogHeader>
            <DocumentPreview doc={doc} onOpen={onOpen} />
            {doc.credit_notes.length > 0 && (
              <p className="text-sm">
                Avoirs : <Links links={doc.credit_notes} onOpen={onOpen} />
              </p>
            )}
            {resend && (
              <p
                role={resend.ok ? "status" : "alert"}
                className={cn(
                  "text-sm",
                  resend.ok ? "text-primary" : "text-destructive"
                )}
              >
                {resend.text}
              </p>
            )}
            <DialogFooter className="flex-wrap gap-2">
              {children}
              {doc.status !== "draft" && (
                <>
                  <Button
                    variant="outline"
                    disabled={pending || resend?.ok}
                    onClick={() =>
                      startTransition(async () => {
                        const res = await resendDocument(doc.id);
                        setResend(
                          res.ok
                            ? { ok: true, text: "Renvoi demandé." }
                            : { ok: false, text: res.error }
                        );
                      })
                    }
                  >
                    <Mail /> {resend?.ok ? "Renvoyé" : "Renvoyer par email"}
                  </Button>
                  {doc.has_pdf ? (
                    <Button variant="outline" asChild>
                      <a href={`/api/media/document/${doc.id}/pdf`} download>
                        <Download /> PDF
                      </a>
                    </Button>
                  ) : (
                    <Button
                      variant="outline"
                      disabled
                      title="Le PDF est en cours de génération."
                    >
                      <Download /> PDF
                    </Button>
                  )}
                </>
              )}
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
