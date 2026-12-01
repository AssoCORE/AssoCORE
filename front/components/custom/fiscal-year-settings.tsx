"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import { Info } from "lucide-react";
import { useState, useTransition } from "react";

import { NotWired } from "@/components/custom/not-wired";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { fiscalYearLabel, fiscalYearOf } from "@/lib/finance";

const months = Array.from({ length: 12 }, (_, i) =>
  format(new Date(2026, i, 1), "MMMM", { locale: fr })
);

/**
 * Fiscal-year start month (#272). The backend refuses a change (409) once a
 * document was issued in the current fiscal year: French law requires gap-free
 * numbering, and a mid-year change would make two sequences overlap.
 */
export function FiscalYearSettings({
  initialMonth,
  documentsIssuedThisYear,
}: {
  initialMonth: number;
  documentsIssuedThisYear: boolean;
}) {
  const [saved, setSaved] = useState(initialMonth);
  const [month, setMonth] = useState(initialMonth);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(
    null
  );
  const [pending, startTransition] = useTransition();

  const preview = fiscalYearOf(new Date(), month);

  function onSave() {
    setMessage(null);
    startTransition(async () => {
      // Mock until #270's PUT /settings/.
      await new Promise((r) => setTimeout(r, 400));
      if (documentsIssuedThisYear) {
        setMessage({
          ok: false,
          text: "Refusé : un document a déjà été émis cet exercice. Changez le mois de début après la clôture.",
        });
        return;
      }
      setSaved(month);
      setMessage({ ok: true, text: "Début d’exercice enregistré." });
    });
  }

  return (
    <Card>
      <CardContent className="flex flex-col gap-4 p-6">
        <header className="flex flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg font-semibold">Exercice comptable</h2>
            <NotWired issue={270} />
          </div>
          <p className="text-sm text-muted-foreground">
            Mois où commence l’exercice. Les budgets et la numérotation des
            documents suivent l’exercice ; l’historique garde le sien même si ce
            réglage change.
          </p>
        </header>

        <div className="flex flex-wrap items-center gap-3">
          <span className="text-sm">L’exercice commence en</span>
          <Select
            value={String(month)}
            onValueChange={(v) => setMonth(Number(v))}
          >
            <SelectTrigger
              className="w-40"
              aria-label="Mois de début d’exercice"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {months.map((m, i) => (
                <SelectItem key={m} value={String(i + 1)}>
                  {m}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <p className="rounded-md bg-muted px-3 py-2 text-sm">
          Exercice en cours :{" "}
          <strong>{fiscalYearLabel(preview.year, month)}</strong>, du{" "}
          {format(preview.start, "d MMMM yyyy", { locale: fr })} au{" "}
          {format(preview.end, "d MMMM yyyy", { locale: fr })}.
        </p>

        <p className="flex items-start gap-1.5 text-xs text-muted-foreground">
          <Info className="mt-0.5 size-3.5 shrink-0" />
          Une fois un reçu ou une facture émis dans l’exercice en cours, ce mois
          ne peut plus changer avant la clôture : la loi impose une numérotation
          continue des documents.
        </p>

        <div className="flex flex-wrap items-center gap-3">
          <Button onClick={onSave} disabled={month === saved || pending}>
            {pending ? "Enregistrement…" : "Enregistrer"}
          </Button>
          {message && (
            <output
              className={
                message.ok ? "text-sm text-primary" : "text-sm text-destructive"
              }
            >
              {message.text}
            </output>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
