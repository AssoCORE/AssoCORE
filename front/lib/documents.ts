import type { AppSettings, DocumentType } from "@/lib/types";

export const docTypeLabel: Record<DocumentType, string> = {
  receipt: "Reçu",
  invoice: "Facture",
  tax_receipt: "Reçu fiscal",
  credit_note: "Avoir",
};

/** The settings a document prints, by key, as the admin settings page names them. */
export const IDENTITY_LABELS: Partial<Record<keyof AppSettings, string>> = {
  association_name: "Nom",
  association_address: "Adresse",
  association_rna: "N° RNA",
  association_siret: "SIRET",
  legal_vat_mention: "Mention TVA",
  invoice_payment_terms: "Conditions de paiement",
  bank_iban: "IBAN",
  bank_bic: "BIC",
  tax_receipt_category: "Catégorie d’organisme",
  tax_receipt_purpose: "Objet de l’association",
  tax_receipt_signatory_name: "Signataire",
  tax_receipt_signatory_role: "Qualité du signataire",
};

/** What issuing each type needs: mirrors `REQUIRED_IDENTITY` in back/app/core/documents.py. */
const REQUIRED: Record<DocumentType, (keyof AppSettings)[]> = {
  receipt: ["association_name", "association_address"],
  credit_note: ["association_name", "association_address"],
  invoice: ["association_name", "association_address", "invoice_payment_terms"],
  tax_receipt: [
    "association_name",
    "association_address",
    "tax_receipt_category",
    "tax_receipt_purpose",
    "tax_receipt_signatory_name",
    "tax_receipt_signatory_role",
  ],
};

/** The labels of what `type` still lacks; the server answers 409 with the same keys. */
export function missingIdentity(
  values: AppSettings,
  type: DocumentType
): string[] {
  return REQUIRED[type]
    .filter((k) => !String(values[k] ?? "").trim())
    .map((k) => labelOfSetting(String(k)));
}

export const labelOfSetting = (key: string) =>
  IDENTITY_LABELS[key as keyof AppSettings] ?? key;
