"use client";

import { format } from "date-fns";
import { FileText } from "lucide-react";
import { useEffect, useState } from "react";

import {
  DocumentDialog,
  documentState,
} from "@/components/custom/document-view";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { getDocument, listMyDocuments } from "@/lib/actions/documents";
import { docTypeLabel } from "@/lib/documents";
import { formatCents } from "@/lib/finance";
import type { DocumentOut } from "@/lib/types";
import { cn } from "@/lib/utils";

/** "Mes documents" (#317): receipts, tax receipts and credit notes. */
export function MyDocumentsCard() {
  const [docs, setDocs] = useState<DocumentOut[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<DocumentOut | null>(null);

  useEffect(() => {
    let live = true;
    listMyDocuments().then((res) => {
      if (!live) return;
      if (res.ok) setDocs(res.data.items);
      else setError(res.error);
    });
    return () => {
      live = false;
    };
  }, []);

  async function openById(id: number) {
    const res = await getDocument(id);
    if (res.ok) setOpen(res.data);
  }

  return (
    <Card>
      <CardContent className="flex flex-col gap-3 p-6">
        <header className="flex flex-wrap items-center gap-2">
          <FileText className="size-4 text-primary" />
          <h2 className="font-semibold">Mes documents</h2>
        </header>
        {error ? (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        ) : docs === null ? (
          <Skeleton className="h-12" />
        ) : docs.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Vos reçus apparaîtront ici après chaque paiement.
          </p>
        ) : (
          <ul className="flex flex-col gap-1 text-sm">
            {docs.map((d) => (
              <li key={d.id}>
                <button
                  type="button"
                  onClick={() => setOpen(d)}
                  className="flex w-full items-center gap-2 rounded px-1 py-1 text-left hover:bg-muted"
                >
                  <span className="w-20 shrink-0 text-xs text-muted-foreground tabular-nums">
                    {d.issued_at
                      ? format(new Date(d.issued_at), "dd/MM/yyyy")
                      : ""}
                  </span>
                  <span className="flex-1 truncate">
                    {docTypeLabel[d.type]} {d.number}
                  </span>
                  {d.credit_state && (
                    <span
                      className={cn(
                        "rounded-full px-1.5 text-[10px]",
                        documentState(d).className
                      )}
                    >
                      {documentState(d).label}
                    </span>
                  )}
                  <span className="w-20 text-right tabular-nums">
                    {formatCents(d.total_cents)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
      <DocumentDialog
        doc={open}
        onOpenChange={(v) => !v && setOpen(null)}
        onOpen={openById}
      />
    </Card>
  );
}
