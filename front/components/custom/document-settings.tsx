"use client";

import { ImageUp, Info, Trash2 } from "lucide-react";
import { useId, useRef, useState, useTransition } from "react";
import { UserImage } from "@/components/custom/user-image";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import {
  deleteSettingsImage,
  updateSettings,
  uploadSettingsImage,
} from "@/lib/actions/settings";
import { IDENTITY_LABELS, missingIdentity } from "@/lib/documents";
import { fitImage } from "@/lib/images";
import type { AppSettings } from "@/lib/types";

type Message = { ok: boolean; text: string } | null;

const IDENTITY_KEYS = [
  "association_name",
  "association_address",
  "association_rna",
  "association_siret",
  "legal_vat_mention",
  "invoice_payment_terms",
  "bank_iban",
  "bank_bic",
] as const;
type IdentityKey = (typeof IDENTITY_KEYS)[number];

const TAX_KEYS = [
  "tax_receipt_category",
  "tax_receipt_purpose",
  "tax_receipt_signatory_name",
  "tax_receipt_signatory_role",
] as const;
type TaxKey = (typeof TAX_KEYS)[number];

const compact = (s: string) => s.replace(/\s/g, "").toUpperCase();
const text = (v: unknown) => (typeof v === "string" ? v : "");
/** An emptied field is sent as null: the backend then holds no value. */
const orNull = (s: string) => s.trim() || null;

/** Returns the first format error, or null. Empty fields are left to the 409 on issue. */
function checkAssociation(s: Record<IdentityKey, string>): string | null {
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

const SETTINGS_IMAGE_MAX_BYTES = 1024 * 1024;

/** An image of the settings, uploaded on its own route: the logo or the signature. */
function SettingsImage({
  kind,
  label,
  present,
  onChange,
}: {
  kind: "logo" | "signature";
  label: string;
  present: boolean;
  onChange: (values: AppSettings) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [version, setVersion] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  function upload(original: File) {
    startTransition(async () => {
      // The backend takes 1 MB: a larger image is compressed here.
      const fitted = await fitImage(original, SETTINGS_IMAGE_MAX_BYTES);
      if (!fitted)
        return setError("Image de plus de 1 Mo impossible à réduire.");
      const form = new FormData();
      form.set("file", fitted.file);
      const res = await uploadSettingsImage(kind, form);
      if (!res.ok) return setError(res.error);
      setError(null);
      setVersion((v) => v + 1);
      onChange(res.data.values);
    });
  }

  return (
    <div className="flex flex-col gap-2 sm:col-span-2">
      <span className="text-sm font-medium">{label}</span>
      <div className="flex flex-wrap items-center gap-3">
        {present ? (
          <UserImage
            src={`/api/media/settings/${kind}?v=${version}`}
            alt={label}
            className="h-16 max-w-48 rounded border bg-white object-contain p-1"
          />
        ) : (
          <span className="text-sm text-muted-foreground">Aucun.</span>
        )}
        <input
          ref={input}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) upload(file);
            e.target.value = "";
          }}
        />
        <Button
          variant="outline"
          size="sm"
          disabled={pending}
          onClick={() => input.current?.click()}
        >
          <ImageUp /> {present ? "Remplacer" : "Ajouter"}
        </Button>
        {present && (
          <Button
            variant="ghost"
            size="sm"
            disabled={pending}
            onClick={() =>
              startTransition(async () => {
                const res = await deleteSettingsImage(kind);
                if (!res.ok) return setError(res.error);
                setError(null);
                onChange(res.data.values);
              })
            }
          >
            <Trash2 /> Retirer
          </Button>
        )}
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}

/** The association's legal identity, printed on every document (#321). */
export function AssociationIdentitySettings({
  initial,
}: {
  initial: AppSettings;
}) {
  const id = useId();
  const [values, setValues] = useState(initial);
  const [s, setS] = useState<Record<IdentityKey, string>>(
    () =>
      Object.fromEntries(
        IDENTITY_KEYS.map((k) => [k, text(initial[k])])
      ) as Record<IdentityKey, string>
  );
  const [message, setMessage] = useState<Message>(null);
  const [pending, startTransition] = useTransition();
  const missing = missingIdentity(values, "invoice");

  const field =
    (k: IdentityKey) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      setS({ ...s, [k]: e.target.value });

  function onSave() {
    const error = checkAssociation(s);
    if (error) return setMessage({ ok: false, text: error });
    setMessage(null);
    startTransition(async () => {
      const res = await updateSettings({
        association_name: orNull(s.association_name),
        association_address: orNull(s.association_address),
        association_rna: orNull(compact(s.association_rna)),
        association_siret: orNull(compact(s.association_siret)),
        legal_vat_mention: orNull(s.legal_vat_mention),
        invoice_payment_terms: orNull(s.invoice_payment_terms),
        bank_iban: orNull(compact(s.bank_iban)),
        bank_bic: orNull(compact(s.bank_bic)),
      });
      if (!res.ok) return setMessage({ ok: false, text: res.error });
      setValues(res.data.values);
      setMessage({ ok: true, text: "Identité enregistrée." });
    });
  }

  const input = (k: IdentityKey, className?: string) => (
    <div className={`grid gap-1.5 ${className ?? ""}`}>
      <Label htmlFor={`${id}-${k}`}>{IDENTITY_LABELS[k]}</Label>
      <Input id={`${id}-${k}`} value={s[k]} onChange={field(k)} />
    </div>
  );

  return (
    <Card id="identity">
      <CardContent className="flex flex-col gap-4 p-6">
        <header className="flex flex-col gap-1">
          <h2 className="text-lg font-semibold">Identité de l’association</h2>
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
              {IDENTITY_LABELS.association_address}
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
              {IDENTITY_LABELS.invoice_payment_terms}
            </Label>
            <Textarea
              id={`${id}-terms`}
              rows={3}
              value={s.invoice_payment_terms}
              onChange={field("invoice_payment_terms")}
            />
          </div>
          <SettingsImage
            kind="logo"
            label="Logo"
            present={Boolean(values.association_logo_path)}
            onChange={setValues}
          />
        </div>

        <SaveRow onSave={onSave} pending={pending} message={message} />
      </CardContent>
    </Card>
  );
}

/** Reçus fiscaux (#322): off by default, eligibility is the association's call. */
export function TaxReceiptSettingsCard({ initial }: { initial: AppSettings }) {
  const id = useId();
  const [values, setValues] = useState(initial);
  const [enabled, setEnabled] = useState(initial.tax_receipts_enabled);
  const [s, setS] = useState<Record<TaxKey, string>>(
    () =>
      Object.fromEntries(TAX_KEYS.map((k) => [k, text(initial[k])])) as Record<
        TaxKey,
        string
      >
  );
  const [message, setMessage] = useState<Message>(null);
  const [pending, startTransition] = useTransition();

  const field =
    (k: TaxKey) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      setS({ ...s, [k]: e.target.value });

  function onSave() {
    if (enabled && TAX_KEYS.some((k) => !s[k].trim()))
      return setMessage({
        ok: false,
        text: "Catégorie, objet, signataire et qualité sont obligatoires pour émettre des reçus fiscaux.",
      });
    setMessage(null);
    startTransition(async () => {
      const res = await updateSettings({
        tax_receipts_enabled: enabled,
        ...Object.fromEntries(TAX_KEYS.map((k) => [k, orNull(s[k])])),
      });
      if (!res.ok) return setMessage({ ok: false, text: res.error });
      setValues(res.data.values);
      setMessage({ ok: true, text: "Réglages enregistrés." });
    });
  }

  const input = (k: TaxKey, label: string, className?: string) => (
    <div className={`grid gap-1.5 ${className ?? ""}`}>
      <Label htmlFor={`${id}-${k}`}>{label}</Label>
      <Input id={`${id}-${k}`} value={s[k]} onChange={field(k)} />
    </div>
  );

  return (
    <Card id="tax-receipts">
      <CardContent className="flex flex-col gap-4 p-6">
        <header className="flex flex-col gap-1">
          <h2 className="text-lg font-semibold">Reçus fiscaux</h2>
          <p className="text-sm text-muted-foreground">
            Un reçu fiscal (Cerfa 11580) peut être émis pour chaque don une fois
            activé.
          </p>
        </header>

        <div className="flex items-center gap-3">
          <Switch
            id={`${id}-enabled`}
            checked={enabled}
            onCheckedChange={setEnabled}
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

        {enabled && (
          <div className="grid gap-3 sm:grid-cols-2">
            {input(
              "tax_receipt_category",
              "Catégorie d’organisme",
              "sm:col-span-2"
            )}
            <div className="grid gap-1.5 sm:col-span-2">
              <Label htmlFor={`${id}-purpose`}>Objet de l’association</Label>
              <Textarea
                id={`${id}-purpose`}
                rows={2}
                value={s.tax_receipt_purpose}
                onChange={field("tax_receipt_purpose")}
              />
            </div>
            {input("tax_receipt_signatory_name", "Signataire")}
            {input("tax_receipt_signatory_role", "Qualité")}
            <SettingsImage
              kind="signature"
              label="Signature"
              present={Boolean(values.tax_receipt_signature_path)}
              onChange={setValues}
            />
          </div>
        )}

        <SaveRow onSave={onSave} pending={pending} message={message} />
      </CardContent>
    </Card>
  );
}
