import { fiscalYearOf } from "@/lib/finance";
import { mockMember } from "@/lib/mock/directory";
import type {
  BudgetLine,
  BudgetSummaryOut,
  ExpenseCategoryOut,
  ExpenseCreate,
  ExpenseOut,
  ExpenseStatus,
  MemberCard,
  ReceiptOut,
} from "@/lib/types";

// Stand-in for #274 / #275 (replaces the old lib/mock/budget.ts). It keeps the
// rows in the API's shape and applies the story's rules (separation of duties,
// a note for over-budget approvals, receipts required for notes de frais), so
// wiring F12 means server actions against /expense/ and /budget/ and deleting
// this file.

export const RECEIPT_MAX_BYTES = 10 * 1024 * 1024;
export const RECEIPTS_MAX = 5;

const START_MONTH = 9;
export const currentFiscalYear = () =>
  fiscalYearOf(new Date(), START_MONTH).year;

const daysAgo = (n: number) =>
  new Date(Date.now() - n * 24 * 60 * 60 * 1000).toISOString();
const wait = (ms = 300) => new Promise((r) => setTimeout(r, ms));

type Viewer = { id: number; finance: boolean; card: MemberCard };
type Result<T> = { ok: true; data: T } | { ok: false; error: string };

const categories: ExpenseCategoryOut[] = [
  { id: 1, name: "Événements", archived: false },
  { id: 2, name: "Matériel", archived: false },
  { id: 3, name: "Autres", archived: false },
];

/** `budgets(category_id, fiscal_year, allocated_cents)`. */
const allocations = new Map<string, number>([
  [`1:${currentFiscalYear()}`, 420000],
  [`2:${currentFiscalYear()}`, 310000],
  [`3:${currentFiscalYear()}`, 150000],
  [`1:${currentFiscalYear() - 1}`, 380000],
]);

const placeholderReceipt = (id: number, name: string): ReceiptOut => ({
  id,
  filename: name,
  // Real photo receipts come back re-encoded as JPEG/PNG (#274); this one is a
  // local drawing shown through <img>, which never runs SVG scripts.
  content_type: "image/png",
  size: 48_000,
  url: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="300" height="400"><rect width="300" height="400" fill="#fff" stroke="#ccc"/><text x="20" y="40" font-family="monospace" font-size="16">REÇU</text><text x="20" y="80" font-family="monospace" font-size="12">${name}</text><line x1="20" y1="100" x2="280" y2="100" stroke="#999"/><text x="20" y="340" font-family="monospace" font-size="14">TOTAL TTC</text></svg>`
  )}`,
});

let nextId = 20;
const expenses: ExpenseOut[] = [];

function seed(
  p: Partial<ExpenseOut> &
    Pick<ExpenseOut, "title" | "amount_cents" | "category_id">
) {
  const category =
    categories.find((c) => c.id === p.category_id) ?? categories[0];
  expenses.push({
    id: nextId++,
    kind: "purchase",
    requester: mockMember(2),
    beneficiary_name: null,
    category_name: category.name,
    reason: "",
    spent_on: null,
    event: null,
    fiscal_year: currentFiscalYear(),
    status: "pending",
    decided_by: null,
    decided_at: null,
    decision_note: null,
    paid_at: null,
    payment_reference: null,
    receipts: [],
    created_at: daysAgo(1),
    ...p,
  });
}

seed({
  title: "Achat de tissu",
  reason: "Atelier couture",
  amount_cents: 12000,
  category_id: 2,
  created_at: daysAgo(1),
});
seed({
  kind: "reimbursement",
  title: "Courses du goûter",
  reason: "Avance pour la soirée jeux",
  amount_cents: 4560,
  category_id: 1,
  requester: mockMember(3),
  spent_on: daysAgo(3).slice(0, 10),
  event: { id: 1, title: "Assemblée générale" },
  receipts: [placeholderReceipt(1, "ticket-supermarche.jpg")],
  created_at: daysAgo(2),
});
seed({
  title: "Location salle",
  reason: "AG annuelle",
  amount_cents: 45000,
  category_id: 1,
  requester: mockMember(1),
  created_at: daysAgo(4),
});
seed({
  title: "Sono pour le gala",
  reason: "Location week-end",
  amount_cents: 82000,
  category_id: 1,
  status: "approved",
  decided_by: mockMember(1),
  decided_at: daysAgo(6),
  created_at: daysAgo(8),
});
seed({
  kind: "reimbursement",
  title: "Impressions affiches",
  reason: "Forum des associations",
  amount_cents: 6800,
  category_id: 3,
  requester: mockMember(5),
  beneficiary_name: "Inès Moreau",
  status: "paid",
  decided_by: mockMember(1),
  decided_at: daysAgo(15),
  paid_at: daysAgo(12).slice(0, 10),
  payment_reference: "VIR-2026-0042",
  receipts: [placeholderReceipt(2, "facture-imprimerie.pdf")],
  created_at: daysAgo(18),
});
seed({
  title: "Enceinte portable",
  reason: "Doublon avec le matériel existant",
  amount_cents: 15000,
  category_id: 2,
  status: "rejected",
  decided_by: mockMember(1),
  decided_at: daysAgo(20),
  decision_note: "Nous en avons déjà une au local.",
  created_at: daysAgo(22),
});
for (let i = 0; i < 12; i++)
  seed({
    title: `Fournitures n°${i + 1}`,
    reason: "Petit matériel",
    amount_cents: 1500 + i * 250,
    category_id: 2 + (i % 2),
    status: "paid",
    decided_by: mockMember(1),
    decided_at: daysAgo(30 + i * 5),
    paid_at: daysAgo(28 + i * 5).slice(0, 10),
    payment_reference: `VIR-${100 + i}`,
    created_at: daysAgo(32 + i * 5),
  });

const line = (allocated: number, rows: ExpenseOut[]): BudgetLine => {
  const committed = rows
    .filter((e) => e.status === "approved")
    .reduce((s, e) => s + e.amount_cents, 0);
  const spent = rows
    .filter((e) => e.status === "paid")
    .reduce((s, e) => s + e.amount_cents, 0);
  return {
    allocated_cents: allocated,
    committed_cents: committed,
    spent_cents: spent,
    remaining_cents: allocated - committed - spent,
  };
};

export async function mockSummary(
  fiscalYear: number,
  finance: boolean
): Promise<BudgetSummaryOut> {
  await wait();
  const inYear = expenses.filter((e) => e.fiscal_year === fiscalYear);
  const cats = categories
    .filter((c) => !c.archived || inYear.some((e) => e.category_id === c.id))
    .map((c) => ({
      category_id: c.id,
      name: c.name,
      ...line(
        allocations.get(`${c.id}:${fiscalYear}`) ?? 0,
        inYear.filter((e) => e.category_id === c.id)
      ),
    }));
  const total = line(
    cats.reduce((s, c) => s + c.allocated_cents, 0),
    inYear
  );
  if (!finance) return { fiscal_year: fiscalYear, categories: cats, total };
  // Income comes from F11 payments, net of refunds (#275).
  const income = [
    { kind: "Cotisations", amount_cents: 384000 },
    { kind: "Billetterie", amount_cents: 126500 },
    { kind: "Dons", amount_cents: 45000 },
    { kind: "Demandes de paiement", amount_cents: 18000 },
    { kind: "Factures", amount_cents: 60000 },
  ];
  const incomeTotal = income.reduce((s, i) => s + i.amount_cents, 0);
  return {
    fiscal_year: fiscalYear,
    categories: cats,
    total,
    income,
    income_total_cents: incomeTotal,
    balance_cents: incomeTotal - total.spent_cents,
  };
}

export async function mockExpenses(
  v: Viewer,
  f: {
    fiscalYear: number;
    status?: ExpenseStatus | "open";
    kind?: ExpenseOut["kind"];
    categoryId?: number;
    mine?: boolean;
    offset: number;
    limit: number;
  }
): Promise<{ items: ExpenseOut[]; total: number }> {
  await wait();
  // Submitters see their own requests; finance roles see all of them.
  const rows = expenses
    .filter((e) => e.fiscal_year === f.fiscalYear)
    .filter((e) => (v.finance && !f.mine ? true : e.requester?.id === v.id))
    .filter((e) =>
      !f.status
        ? true
        : f.status === "open"
          ? e.status === "pending"
          : e.status === f.status
    )
    .filter((e) => !f.kind || e.kind === f.kind)
    .filter((e) => !f.categoryId || e.category_id === f.categoryId)
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
  return {
    items: rows.slice(f.offset, f.offset + f.limit),
    total: rows.length,
  };
}

export const mockCategories = () => categories.map((c) => ({ ...c }));
export const mockAllocation = (categoryId: number, fy: number) =>
  allocations.get(`${categoryId}:${fy}`) ?? 0;

export async function mockSaveExpense(
  v: Viewer,
  body: ExpenseCreate,
  receipts: ReceiptOut[],
  id?: number
): Promise<Result<ExpenseOut>> {
  await wait(500);
  if (body.kind === "reimbursement" && receipts.length === 0)
    return {
      ok: false,
      error: "Une note de frais doit avoir au moins un justificatif.",
    };
  const category = categories.find((c) => c.id === body.category_id);
  if (!category || category.archived)
    return { ok: false, error: "Catégorie invalide." };
  const existing = id ? expenses.find((e) => e.id === id) : undefined;
  if (existing && existing.status !== "pending")
    return {
      ok: false,
      error: "Seule une demande en attente peut être modifiée.",
    };
  const fields = {
    kind: body.kind,
    category_id: category.id,
    category_name: category.name,
    title: body.title,
    reason: body.reason,
    amount_cents: body.amount_cents,
    spent_on: body.spent_on,
    event: body.event_id
      ? { id: body.event_id, title: `Évènement n°${body.event_id}` }
      : null,
    receipts,
  };
  if (existing) {
    Object.assign(existing, fields);
    return { ok: true, data: { ...existing } };
  }
  const created: ExpenseOut = {
    ...fields,
    id: nextId++,
    requester: v.card,
    beneficiary_name: null,
    fiscal_year: currentFiscalYear(),
    status: "pending",
    decided_by: null,
    decided_at: null,
    decision_note: null,
    paid_at: null,
    payment_reference: null,
    created_at: new Date().toISOString(),
  };
  expenses.push(created);
  return { ok: true, data: { ...created } };
}

type Decision =
  | { action: "approve"; note: string | null }
  | { action: "reject"; note: string }
  | { action: "mark-paid"; reference: string; paidAt: string }
  | { action: "cancel" };

/** Remaining budget of the expense's category if it were approved. */
export function mockOverrun(e: ExpenseOut) {
  const rows = expenses.filter(
    (x) => x.fiscal_year === e.fiscal_year && x.category_id === e.category_id
  );
  const { remaining_cents } = line(
    mockAllocation(e.category_id, e.fiscal_year),
    rows
  );
  return Math.max(0, e.amount_cents - remaining_cents);
}

export async function mockDecide(
  v: Viewer,
  id: number,
  d: Decision
): Promise<Result<ExpenseOut>> {
  await wait(400);
  const e = expenses.find((x) => x.id === id);
  if (!e) return { ok: false, error: "Demande introuvable." };
  const own = e.requester?.id === v.id;
  if (d.action === "cancel") {
    if (!own || e.status !== "pending")
      return { ok: false, error: "Action impossible." };
    e.status = "canceled";
    return { ok: true, data: { ...e } };
  }
  // Separation of duties: never decide one's own request (the API answers 403).
  if (!v.finance || own)
    return {
      ok: false,
      error: "Vous ne pouvez pas décider de votre propre demande.",
    };
  const now = new Date().toISOString();
  if (d.action === "approve") {
    if (e.status !== "pending")
      return { ok: false, error: "Demande déjà traitée." };
    if (mockOverrun(e) > 0 && !d.note?.trim())
      return {
        ok: false,
        error:
          "Ce montant dépasse le budget restant : justifiez l’approbation.",
      };
    Object.assign(e, {
      status: "approved",
      decided_by: v.card,
      decided_at: now,
      decision_note: d.note,
    });
  } else if (d.action === "reject") {
    if (e.status !== "pending")
      return { ok: false, error: "Demande déjà traitée." };
    Object.assign(e, {
      status: "rejected",
      decided_by: v.card,
      decided_at: now,
      decision_note: d.note,
    });
  } else {
    if (e.status !== "approved")
      return {
        ok: false,
        error: "Seule une demande approuvée peut être payée.",
      };
    if (e.kind === "purchase" && e.receipts.length === 0)
      return {
        ok: false,
        error: "Ajoutez la facture du fournisseur avant de marquer comme payé.",
      };
    Object.assign(e, {
      status: "paid",
      paid_at: d.paidAt,
      payment_reference: d.reference,
      beneficiary_name:
        e.kind === "reimbursement" && e.requester
          ? `${e.requester.firstname} ${e.requester.name}`
          : null,
    });
  }
  return { ok: true, data: { ...e } };
}

export async function mockSaveCategory(c: {
  id?: number;
  name: string;
  archived?: boolean;
}): Promise<Result<ExpenseCategoryOut>> {
  await wait();
  if (
    categories.some(
      (x) => x.name.toLowerCase() === c.name.toLowerCase() && x.id !== c.id
    )
  )
    return { ok: false, error: "Une catégorie porte déjà ce nom." };
  const existing = c.id ? categories.find((x) => x.id === c.id) : undefined;
  if (existing) {
    existing.name = c.name;
    if (c.archived !== undefined) existing.archived = c.archived;
    return { ok: true, data: { ...existing } };
  }
  const created = { id: Date.now(), name: c.name, archived: false };
  categories.push(created);
  return { ok: true, data: created };
}

/** A category with expenses can only be archived, never deleted. */
export async function mockDeleteCategory(id: number): Promise<Result<null>> {
  await wait();
  if (expenses.some((e) => e.category_id === id))
    return {
      ok: false,
      error: "Cette catégorie a des dépenses : archivez-la plutôt.",
    };
  categories.splice(
    categories.findIndex((c) => c.id === id),
    1
  );
  return { ok: true, data: null };
}

export async function mockSetAllocation(
  categoryId: number,
  fy: number,
  cents: number
) {
  await wait(200);
  allocations.set(`${categoryId}:${fy}`, cents);
}

/** Stand-in for `GET /expense/export.csv?fiscal_year=` (finance roles). */
export function mockExportCsv(fiscalYear: number) {
  const rows = expenses.filter(
    (e) => e.fiscal_year === fiscalYear && e.status === "paid"
  );
  const esc = (s: string) => `"${s.replace(/"/g, '""')}"`;
  return [
    [
      "type",
      "date",
      "categorie",
      "libelle",
      "beneficiaire",
      "montant_eur",
      "reference",
    ].join(";"),
    ...rows.map((e) =>
      [
        e.kind === "purchase" ? "achat" : "note_de_frais",
        e.paid_at ?? "",
        esc(e.category_name),
        esc(e.title),
        esc(e.beneficiary_name ?? ""),
        (e.amount_cents / 100).toFixed(2).replace(".", ","),
        esc(e.payment_reference ?? ""),
      ].join(";")
    ),
  ].join("\n");
}
