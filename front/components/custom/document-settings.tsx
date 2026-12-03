"use client";

import { Info } from "lucide-react";
import { useId, useState, useTransition } from "react";

import { NotWired } from "@/components/custom/not-wired";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import {
  ASSOCIATION_FIELD_LABELS,
  association,
  missingIdentity,
  mockSaveAssociation,
  mockSaveTaxReceipts,
  taxReceipts,
} from "@/lib/mock/documents";
import type { AssociationSettings, TaxReceiptSettings } from "@/lib/types";

type Message = { ok: boolean; text: string } | null;

const compact = (s: string) => s.replace(/\s/g, "").toUpperCase();

/** Returns the first format error, or null. Empty fields are left to the 409 on issue. */
function checkAssociation(s: AssociationSettings): string | null {
  if (s.association_siret && !/^\d{14}$/.test(compact(s.association_siret)))
    return "Un SIRET compte 14 chiffres.";
  if (s.association_rna && !/^W\d{9}$/.test(compact(s.association_rna)))
    return "Un n° RNA s’écrit W suivi de 9 chiffres.";
  if (
    s.bank_iban &&
    !/^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$/.test(compact(s.bank_iban))
  )
    return "L’IBAN n’a pas un format valide.";
  if (
    s.bank_bic &&
    !/^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$/.test(compact(s.bank_bic))
  )
    return "Un BIC compte 8 ou 11 caractères.";
  return null;
}

function SaveRow({
  onSave,
  pending,
  message,
}: {
  onSave: () => void;
  pending: boolean;
  message: Message;
}) {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button onClick={onSave} disabled={pending}>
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
  );
}

/** The association's legal identity, printed on every document (#321). */
export function AssociationIdentitySettings() {
  const id = useId();
  const [s, setS] = useState<AssociationSettings>(() => ({ ...association }));
  const [missing, setMissing] = useState(missingIdentity);
  const [message, setMessage] = useState<Message>(null);
  const [pending, startTransition] = useTransition();

  const field =
    (k: keyof AssociationSettings) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      setS({ ...s, [k]: e.target.value });

  function onSave() {
    const error = checkAssociation(s);
    if (error) return setMessage({ ok: false, text: error });
    setMessage(null);
    startTransition(async () => {
      await mockSaveAssociation({
        ...s,
        association_siret: compact(s.association_siret),
        association_rna: compact(s.association_rna),
        bank_iban: compact(s.bank_iban),
        bank_bic: compact(s.bank_bic),
      });
      setMissing(missingIdentity());
      setMessage({ ok: true, text: "Identité enregistrée." });
    });
  }

  const input = (
    k: Exclude<keyof AssociationSettings, "association_logo_url">,
    className?: string
  ) => (
    <div className={`grid gap-1.5 ${className ?? ""}`}>
      <Label htmlFor={`${id}-${k}`}>{ASSOCIATION_FIELD_LABELS[k]}</Label>
      <Input id={`${id}-${k}`} value={s[k]} onChange={field(k)} />
    </div>
  );

  return (
    <Card id="identity">
      <CardContent className="flex flex-col gap-4 p-6">
        <header className="flex flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg font-semibold">Identité de l’association</h2>
            <NotWired issue={316} />
          </div>
          <p className="text-sm text-muted-foreground">
            Mentions obligatoires recopiées sur chaque reçu et facture. Un
            document émis garde celles du jour de son émission.
          </p>
        </header>

        {missing.length > 0 && (
          <p className="rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            Aucune facture ne peut être émise tant que ces champs manquent :{" "}
            {missing.join(", ")}.
          </p>
        )}

        <div className="grid gap-3 sm:grid-cols-2">
          {input("association_name", "sm:col-span-2")}
          <div className="grid gap-1.5 sm:col-span-2">
            <Label htmlFor={`${id}-address`}>
              {ASSOCIATION_FIELD_LABELS.association_address}
            </Label>
            <Textarea
              id={`${id}-address`}
              rows={2}
              value={s.association_address}
              onChange={field("association_address")}
            />
          </div>
          {input("association_siret")}
          {input("association_rna")}
          {input("bank_iban")}
          {input("bank_bic")}
          {input("legal_vat_mention", "sm:col-span-2")}
          <div className="grid gap-1.5 sm:col-span-2">
            <Label htmlFor={`${id}-terms`}>
              {ASSOCIATION_FIELD_LABELS.invoice_payment_terms}
            </Label>
            <Textarea
              id={`${id}-terms`}
              rows={3}
              value={s.invoice_payment_terms}
              onChange={field("invoice_payment_terms")}
            />
          </div>
        </div>

        <SaveRow onSave={onSave} pending={pending} message={message} />
      </CardContent>
    </Card>
  );
}

/** Reçus fiscaux (#322): off by default, eligibility is the association's call. */
export function TaxReceiptSettingsCard() {
  const id = useId();
  const [s, setS] = useState<TaxReceiptSettings>(() => ({ ...taxReceipts }));
  const [message, setMessage] = useState<Message>(null);
  const [pending, startTransition] = useTransition();

  const field =
    (k: keyof TaxReceiptSettings) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      setS({ ...s, [k]: e.target.value });

  function onSave() {
    if (
      s.tax_receipts_enabled &&
      !(s.purpose.trim() && s.signatory_name.trim() && s.signatory_role.trim())
    )
      return setMessage({
        ok: false,
        text: "Objet, signataire et qualité sont obligatoires pour émettre des reçus fiscaux.",
      });
    setMessage(null);
    startTransition(async () => {
      await mockSaveTaxReceipts(s);
      setMessage({ ok: true, text: "Réglages enregistrés." });
    });
  }

  return (
    <Card id="tax-receipts">
      <CardContent className="flex flex-col gap-4 p-6">
        <header className="flex flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg font-semibold">Reçus fiscaux</h2>
            <NotWired issue={322} />
          </div>
          <p className="text-sm text-muted-foreground">
            Un reçu fiscal (Cerfa 11580) part avec chaque don une fois activé.
          </p>
        </header>

        <div className="flex items-center gap-3">
          <Switch
            id={`${id}-enabled`}
            checked={s.tax_receipts_enabled}
            onCheckedChange={(v) => setS({ ...s, tax_receipts_enabled: v })}
          />
          <Label htmlFor={`${id}-enabled`}>Émettre des reçus fiscaux</Label>
        </div>

        <p className="flex items-start gap-1.5 text-xs text-muted-foreground">
          <Info className="mt-0.5 size-3.5 shrink-0" />
          Seules les associations d’intérêt général peuvent en délivrer. Les
          vérifier est de la responsabilité de l’association : un reçu indu
          expose à une amende de 25 % des sommes mentionnées (art. 1740 A du
          CGI).
        </p>

        {s.tax_receipts_enabled && (
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="grid gap-1.5 sm:col-span-2">
              <Label htmlFor={`${id}-category`}>Catégorie d’organisme</Label>
              <Input
                id={`${id}-category`}
                value={s.organisation_category}
                onChange={field("organisation_category")}
              />
            </div>
            <div className="grid gap-1.5 sm:col-span-2">
              <Label htmlFor={`${id}-purpose`}>Objet de l’association</Label>
              <Textarea
                id={`${id}-purpose`}
                rows={2}
                value={s.purpose}
                onChange={field("purpose")}
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-signatory`}>Signataire</Label>
              <Input
                id={`${id}-signatory`}
                value={s.signatory_name}
                onChange={field("signatory_name")}
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-role`}>Qualité</Label>
              <Input
                id={`${id}-role`}
                value={s.signatory_role}
                onChange={field("signatory_role")}
              />
            </div>
          </div>
        )}

        <SaveRow onSave={onSave} pending={pending} message={message} />
      </CardContent>
    </Card>
  );
}
