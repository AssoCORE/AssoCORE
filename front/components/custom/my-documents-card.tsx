"use client";

import { format } from "date-fns";
import { FileText } from "lucide-react";
import { useEffect, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import {
  DocumentDialog,
  documentState,
} from "@/components/custom/document-view";
import { NotWired } from "@/components/custom/not-wired";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { formatCents } from "@/lib/finance";
import {
  docTypeLabel,
  mockDocument,
  mockDocuments,
} from "@/lib/mock/documents";
import { fullName } from "@/lib/roles";
import type { DocumentOut } from "@/lib/types";
import { cn } from "@/lib/utils";

/** "Mes documents" (#317): receipts, tax receipts and credit notes. */
export function MyDocumentsCard() {
  const me = useAuth();
  const [docs, setDocs] = useState<DocumentOut[] | null>(null);
  const [open, setOpen] = useState<DocumentOut | null>(null);

  useEffect(() => {
    let live = true;
    // Mock: matched by name; the real `GET /document/me` matches the account.
    mockDocuments({ mineName: fullName(me) }).then((d) => live && setDocs(d));
    return () => {
      live = false;
    };
  }, [me]);

  return (
    <Card>
      <CardContent className="flex flex-col gap-3 p-6">
        <header className="flex flex-wrap items-center gap-2">
          <FileText className="size-4 text-primary" />
          <h2 className="font-semibold">Mes documents</h2>
          <NotWired issue={315} />
        </header>
        {docs === null ? (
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
                  {d.credited_cents > 0 && (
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
        onOpen={(id) => setOpen(mockDocument(id))}
      />
    </Card>
  );
}
