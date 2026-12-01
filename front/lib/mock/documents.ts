import { fiscalYearOf } from "@/lib/finance";
import { mockSaveRequest } from "@/lib/mock/requests";
import type {
  AssociationSettings,
  BillingContactOut,
  DocumentLine,
  DocumentOut,
  DocumentStatus,
  DocumentType,
  TaxReceiptSettings,
} from "@/lib/types";

// Stand-in for #315 / #316. It applies the story's rules itself: gap-free
// numbers per type and fiscal year, assigned only when issuing; issued
// documents are never edited; cancelling an issued invoice issues a credit
// note; issuing refuses (409) while the association identity is incomplete.
// Wiring F10 means the /document/ routes, a BFF route streaming the PDF, and
// deleting this file.

const wait = (ms = 300) => new Promise((r) => setTimeout(r, ms));
const daysAgo = (n: number) => new Date(Date.now() - n * 864e5).toISOString();
type Result<T> =
  | { ok: true; data: T }
  | { ok: false; error: string; missing?: string[] };

export const docTypeLabel: Record<DocumentType, string> = {
  receipt: "Reçu",
  invoice: "Facture",
  tax_receipt: "Reçu fiscal",
  credit_note: "Avoir",
};
const prefix: Record<DocumentType, string> = {
  receipt: "R",
  invoice: "F",
  tax_receipt: "D",
  credit_note: "A",
};

export const association: AssociationSettings = {
  association_name: "AssoName",
  association_address: "12 rue des Lilas, 75011 Paris",
  association_rna: "W751234567",
  association_siret: "",
  association_logo_url: null,
  legal_vat_mention: "TVA non applicable, art. 293 B du CGI",
  invoice_payment_terms:
    "Paiement à 30 jours. Pénalités de retard : 3 fois le taux d’intérêt légal. Indemnité forfaitaire pour frais de recouvrement : 40 €.",
  bank_iban: "",
  bank_bic: "",
};

export const taxReceipts: TaxReceiptSettings = {
  tax_receipts_enabled: false,
  organisation_category: "Association ou fondation reconnue d’utilité publique",
  purpose: "",
  signatory_name: "",
  signatory_role: "Trésorier",
  signature_url: null,
};

export const ASSOCIATION_FIELD_LABELS: Record<
  keyof AssociationSettings,
  string
> = {
  association_name: "Nom",
  association_address: "Adresse",
  association_rna: "N° RNA",
  association_siret: "SIRET",
  association_logo_url: "Logo",
  legal_vat_mention: "Mention TVA",
  invoice_payment_terms: "Conditions de paiement",
  bank_iban: "IBAN",
  bank_bic: "BIC",
};

/** What issuing needs; the server answers 409 with this list. */
export function missingIdentity(): string[] {
  const required: (keyof AssociationSettings)[] = [
    "association_name",
    "association_address",
    "association_siret",
    "legal_vat_mention",
    "invoice_payment_terms",
    "bank_iban",
    "bank_bic",
  ];
  return required
    .filter((k) => !String(association[k] ?? "").trim())
    .map((k) => ASSOCIATION_FIELD_LABELS[k]);
}

export async function mockSaveAssociation(s: AssociationSettings) {
  await wait();
  Object.assign(association, s);
}
export async function mockSaveTaxReceipts(s: TaxReceiptSettings) {
  await wait();
  Object.assign(taxReceipts, s);
}

const counters = new Map<string, number>();
const fy = () => fiscalYearOf(new Date(), 9).year;
function nextNumber(type: DocumentType, year: number) {
  const key = `${type}:${year}`;
  const n = (counters.get(key) ?? 0) + 1;
  counters.set(key, n);
  return `${prefix[type]}${year}-${String(n).padStart(4, "0")}`;
}

const total = (lines: DocumentLine[]) =>
  lines.reduce((s, l) => s + l.quantity * l.unit_cents, 0);

const contacts: BillingContactOut[] = [
  {
    id: 1,
    name: "Mairie du 11e — Service culture",
    address: "12 place Léon Blum, 75011 Paris",
    email: "culture@example.org",
    siret: "21750001600019",
    vat_number: null,
    notes: null,
  },
  {
    id: 2,
    name: "Boulangerie Martin",
    address: "4 rue Oberkampf, 75011 Paris",
    email: null,
    siret: "81234567800012",
    vat_number: "FR12812345678",
    notes: "Sponsor du gala",
  },
];

let nextId = 1;
const docs: DocumentOut[] = [];
function add(
  d: Partial<DocumentOut> &
    Pick<DocumentOut, "type" | "recipient_name" | "lines">
) {
  const year = fy();
  const issued = d.status !== "draft";
  const doc: DocumentOut = {
    id: nextId++,
    number: issued ? nextNumber(d.type, year) : null,
    status: "issued",
    fiscal_year: issued ? year : null,
    recipient_email: null,
    recipient_address: null,
    contact_id: null,
    total_cents: total(d.lines),
    issued_at: issued ? daysAgo(10) : null,
    due_at: null,
    paid_at: null,
    references: null,
    credit_notes: [],
    credited_cents: 0,
    sent_at: issued ? daysAgo(10) : null,
    ...d,
  };
  docs.push(doc);
  return doc;
}

// Seed: receipts for the mock users, a refunded ticket with its credit note, invoices.
add({
  type: "receipt",
  recipient_name: "Admin AssoCORE",
  lines: [
    { label: "Cotisation — Adhésion annuelle", quantity: 1, unit_cents: 2500 },
  ],
  status: "paid",
  issued_at: daysAgo(40),
});
const ticketReceipt = add({
  type: "receipt",
  recipient_name: "Yanis Petit",
  lines: [{ label: "Billet — Gala 2026", quantity: 1, unit_cents: 1500 }],
  status: "paid",
});
const credit = add({
  type: "credit_note",
  recipient_name: "Yanis Petit",
  lines: [
    {
      label: "Remboursement — Billet — Gala 2026",
      quantity: 1,
      unit_cents: -1500,
    },
  ],
  references: { id: ticketReceipt.id, number: ticketReceipt.number as string },
});
ticketReceipt.credit_notes.push({
  id: credit.id,
  number: credit.number as string,
  total_cents: credit.total_cents,
});
ticketReceipt.credited_cents = 1500;
add({
  type: "receipt",
  recipient_name: "Admin AssoCORE",
  lines: [{ label: "Sortie au musée", quantity: 1, unit_cents: 1200 }],
  status: "paid",
  issued_at: daysAgo(12),
});
add({
  type: "invoice",
  recipient_name: contacts[0].name,
  recipient_address: contacts[0].address,
  recipient_email: contacts[0].email,
  contact_id: 1,
  lines: [
    { label: "Animation atelier lecture", quantity: 3, unit_cents: 15000 },
  ],
  status: "issued",
  due_at: daysAgo(5),
  issued_at: daysAgo(35),
});
add({
  type: "invoice",
  recipient_name: contacts[1].name,
  recipient_address: contacts[1].address,
  contact_id: 2,
  lines: [
    {
      label: "Encart publicitaire programme du gala",
      quantity: 1,
      unit_cents: 60000,
    },
  ],
  status: "paid",
  paid_at: daysAgo(3),
  due_at: daysAgo(-20),
});
add({
  type: "invoice",
  recipient_name: contacts[1].name,
  recipient_address: contacts[1].address,
  contact_id: 2,
  lines: [{ label: "Stand au marché de Noël", quantity: 1, unit_cents: 25000 }],
  status: "draft",
});

export const isOverdue = (d: DocumentOut) =>
  d.type === "invoice" &&
  d.status === "issued" &&
  !!d.due_at &&
  d.due_at < new Date().toISOString();

export async function mockDocuments(f: {
  mineName?: string;
  type?: DocumentType;
  status?: DocumentStatus;
  q?: string;
}): Promise<DocumentOut[]> {
  await wait();
  const q = f.q?.trim().toLowerCase();
  return docs
    .filter(
      (d) =>
        !f.mineName || (d.recipient_name === f.mineName && d.status !== "draft")
    )
    .filter((d) => !f.type || d.type === f.type)
    .filter((d) => !f.status || d.status === f.status)
    .filter(
      (d) =>
        !q || `${d.number ?? ""} ${d.recipient_name}`.toLowerCase().includes(q)
    )
    .sort((a, b) => (b.issued_at ?? "9").localeCompare(a.issued_at ?? "9"))
    .map((d) => ({ ...d, credit_notes: [...d.credit_notes] }));
}

export const mockDocument = (id: number) =>
  docs.find((d) => d.id === id) ?? null;

export async function mockSaveDraft(d: {
  id?: number;
  contact: BillingContactOut;
  lines: DocumentLine[];
  due_at: string | null;
}): Promise<Result<DocumentOut>> {
  await wait();
  const existing = d.id ? docs.find((x) => x.id === d.id) : undefined;
  if (existing && existing.status !== "draft")
    return { ok: false, error: "Un document émis ne se modifie plus." };
  const fields = {
    recipient_name: d.contact.name,
    recipient_address: d.contact.address,
    recipient_email: d.contact.email,
    contact_id: d.contact.id,
    lines: d.lines,
    total_cents: total(d.lines),
    due_at: d.due_at,
  };
  if (existing) {
    Object.assign(existing, fields);
    return { ok: true, data: { ...existing } };
  }
  return {
    ok: true,
    data: { ...add({ type: "invoice", status: "draft", ...fields }) },
  };
}

export async function mockDeleteDraft(id: number) {
  await wait();
  const i = docs.findIndex((d) => d.id === id && d.status === "draft");
  if (i >= 0) docs.splice(i, 1);
}

/** `POST /document/{id}/issue`: number assigned in the same transaction. */
export async function mockIssue(id: number): Promise<Result<DocumentOut>> {
  await wait(400);
  const d = docs.find((x) => x.id === id);
  if (!d || d.status !== "draft")
    return { ok: false, error: "Seul un brouillon peut être émis." };
  const missing = missingIdentity();
  if (missing.length)
    return {
      ok: false,
      error: "Identité de l’association incomplète.",
      missing,
    };
  if (d.lines.length === 0 || d.total_cents <= 0)
    return { ok: false, error: "La facture est vide." };
  const year = fy();
  Object.assign(d, {
    status: "issued",
    number: nextNumber("invoice", year),
    fiscal_year: year,
    issued_at: new Date().toISOString(),
    sent_at: new Date().toISOString(),
  });
  return { ok: true, data: { ...d } };
}

export async function mockMarkPaid(id: number): Promise<Result<DocumentOut>> {
  await wait();
  const d = docs.find((x) => x.id === id);
  if (!d || d.status !== "issued")
    return { ok: false, error: "Seule une facture émise peut être payée." };
  Object.assign(d, { status: "paid", paid_at: new Date().toISOString() });
  return { ok: true, data: { ...d } };
}

/** Cancelling an issued invoice issues a credit note for the uncredited amount. */
export async function mockCancel(id: number): Promise<Result<DocumentOut>> {
  await wait(400);
  const d = docs.find((x) => x.id === id);
  if (!d || d.status !== "issued")
    return {
      ok: false,
      error: "Seule une facture émise et impayée peut être annulée.",
    };
  const left = d.total_cents - d.credited_cents;
  const cn = add({
    type: "credit_note",
    recipient_name: d.recipient_name,
    recipient_address: d.recipient_address,
    lines: [
      {
        label: `Annulation de la facture ${d.number}`,
        quantity: 1,
        unit_cents: -left,
      },
    ],
    references: { id: d.id, number: d.number as string },
    issued_at: new Date().toISOString(),
  });
  d.credit_notes.push({
    id: cn.id,
    number: cn.number as string,
    total_cents: cn.total_cents,
  });
  d.credited_cents += left;
  d.status = "canceled";
  return { ok: true, data: { ...d } };
}

/** `POST /document/{id}/payment-link`: a public F11d request for the invoice amount. */
export async function mockInvoicePaymentLink(id: number) {
  const d = docs.find((x) => x.id === id);
  if (!d) return null;
  const r = await mockSaveRequest({
    title: `Facture ${d.number}`,
    description: d.recipient_name,
    amount_cents: d.total_cents - d.credited_cents,
    audience: "public",
    expires_at: d.due_at,
    max_payments: 1,
    targets: [],
  });
  return `/pay/${r.public_token}`;
}

export async function mockResend() {
  await wait(400);
}

export const mockContacts = () => contacts.map((c) => ({ ...c }));
export async function mockSaveContact(
  c: BillingContactOut
): Promise<BillingContactOut> {
  await wait();
  const i = contacts.findIndex((x) => x.id === c.id);
  if (i >= 0) {
    contacts[i] = c;
    return c;
  }
  const created = { ...c, id: Date.now() };
  contacts.push(created);
  return created;
}
export async function mockDeleteContact(id: number): Promise<Result<null>> {
  await wait();
  if (docs.some((d) => d.contact_id === id && d.status !== "draft"))
    return {
      ok: false,
      error: "Ce contact a des factures émises : il reste pour l’historique.",
    };
  contacts.splice(
    contacts.findIndex((c) => c.id === id),
    1
  );
  return { ok: true, data: null };
}
