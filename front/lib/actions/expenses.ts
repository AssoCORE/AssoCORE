"use server";

import { revalidatePath } from "next/cache";

import { type ActionResult, apiJson, toActionError } from "@/lib/api";
import { kindLabel } from "@/lib/payments";
import type {
  BudgetLine,
  BudgetSummaryOut,
  ExpenseCategoryOut,
  ExpenseCreate,
  ExpenseKind,
  ExpenseOut,
  ExpenseStatus,
  Page,
  PaymentKind,
  ReceiptOut,
} from "@/lib/types";

// Expenses and budget (#274 / #275). The backend applies separation of duties
// and the budget rules; the page only shows its answers.

async function run<T>(call: () => Promise<T>): Promise<ActionResult<T>> {
  try {
    return { ok: true, data: await call() } as ActionResult<T>;
  } catch (err) {
    return toActionError(err);
  }
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  body: body === undefined ? undefined : JSON.stringify(body),
});

type ApiLine = {
  allocated: number;
  committed: number;
  spent: number;
  remaining: number;
};
type ApiSummary = {
  fiscal_year: number;
  categories: (ApiLine & {
    category_id: number;
    category_name: string;
    archived: boolean;
  })[];
  total: ApiLine;
  income?: Record<string, number> | null;
  income_total?: number | null;
  balance?: number | null;
};

const line = (l: ApiLine): BudgetLine => ({
  allocated_cents: l.allocated,
  committed_cents: l.committed,
  spent_cents: l.spent,
  remaining_cents: l.remaining,
});

export async function budgetSummary(fiscalYear: number) {
  return run(async (): Promise<BudgetSummaryOut> => {
    const s = await apiJson<ApiSummary>(
      `/budget/summary?fiscal_year=${fiscalYear}`
    );
    return {
      fiscal_year: s.fiscal_year,
      categories: s.categories.map((c) => ({
        category_id: c.category_id,
        name: c.category_name,
        ...line(c),
      })),
      total: line(s.total),
      ...(s.income
        ? {
            income: Object.entries(s.income).map(([kind, cents]) => ({
              kind: kindLabel[kind as PaymentKind] ?? kind,
              amount_cents: cents,
            })),
            income_total_cents: s.income_total ?? 0,
            balance_cents: s.balance ?? 0,
          }
        : {}),
    };
  });
}

export async function listExpenses(f: {
  fiscalYear: number;
  status?: ExpenseStatus;
  kind?: ExpenseKind;
  categoryId?: number;
  mine?: boolean;
  offset: number;
  limit: number;
}) {
  const q = new URLSearchParams({
    fiscal_year: String(f.fiscalYear),
    offset: String(f.offset),
    limit: String(f.limit),
  });
  if (f.status) q.set("status", f.status);
  if (f.kind) q.set("kind", f.kind);
  if (f.categoryId) q.set("category_id", String(f.categoryId));
  if (f.mine) q.set("mine", "true");
  return run(() => apiJson<Page<ExpenseOut>>(`/expense/?${q}`));
}

export async function saveExpense(body: ExpenseCreate, id?: number) {
  return run(() =>
    id
      ? apiJson<ExpenseOut>(`/expense/${id}`, json("PUT", body))
      : apiJson<ExpenseOut>("/expense/", json("POST", body))
  );
}

export async function uploadReceipt(expenseId: number, form: FormData) {
  return run(() =>
    apiJson<ReceiptOut>(`/expense/${expenseId}/receipts`, {
      method: "POST",
      body: form,
    })
  );
}

export async function deleteReceipt(id: number) {
  return run(() =>
    apiJson<void>(`/expense/receipt/${id}`, { method: "DELETE" })
  );
}

export async function getExpense(id: number) {
  return run(() => apiJson<ExpenseOut>(`/expense/${id}`));
}

export type Decision =
  | { action: "approve"; note: string | null }
  | { action: "reject"; note: string }
  | { action: "mark-paid"; reference: string; paidAt: string }
  | { action: "cancel" };

export async function decideExpense(id: number, d: Decision) {
  const path = `/expense/${id}/${d.action}`;
  return run(() => {
    switch (d.action) {
      case "approve":
        return apiJson<ExpenseOut>(
          path,
          json("POST", { decision_note: d.note })
        );
      case "reject":
        return apiJson<ExpenseOut>(
          path,
          json("POST", { decision_note: d.note })
        );
      case "mark-paid":
        return apiJson<ExpenseOut>(
          path,
          json("POST", { payment_reference: d.reference, paid_at: d.paidAt })
        );
      default:
        return apiJson<ExpenseOut>(path, { method: "POST" });
    }
  });
}

export async function listCategories(archived = false) {
  return run(
    async () =>
      (
        await apiJson<Page<ExpenseCategoryOut>>(
          `/budget/category/?limit=200${archived ? "" : "&archived=false"}`
        )
      ).items
  );
}

export async function saveCategory(c: {
  id?: number;
  name?: string;
  archived?: boolean;
}) {
  return run(async () => {
    const res = c.id
      ? await apiJson<ExpenseCategoryOut>(
          `/budget/category/${c.id}`,
          json("PUT", { name: c.name, archived: c.archived })
        )
      : await apiJson<ExpenseCategoryOut>(
          "/budget/category/",
          json("POST", { name: c.name })
        );
    revalidatePath("/budget");
    return res;
  });
}

/** A category with expenses can only be archived (the backend answers 409). */
export async function deleteCategory(id: number) {
  return run(() =>
    apiJson<void>(`/budget/category/${id}`, { method: "DELETE" })
  );
}

export async function setAllocation(
  categoryId: number,
  fiscalYear: number,
  cents: number
) {
  return run(() =>
    apiJson(
      `/budget/${fiscalYear}/${categoryId}`,
      json("PUT", { allocated_cents: cents })
    )
  );
}
