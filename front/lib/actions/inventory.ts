"use server";

import { type ActionResult, apiJson, toActionError } from "@/lib/api";
import type {
  ItemCreate,
  ItemKind,
  ItemOut,
  LoanOut,
  LoanStatus,
  MovementOut,
  MovementReason,
  Page,
} from "@/lib/types";

// Inventory and loans (#283). Client components refresh their own state.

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

export async function listItems(f: {
  q?: string;
  kind?: ItemKind;
  loanable?: boolean;
  lowStock?: boolean;
  archived?: boolean;
}) {
  const q = new URLSearchParams({ limit: "200" });
  if (f.q?.trim()) q.set("q", f.q.trim());
  if (f.kind) q.set("kind", f.kind);
  if (f.loanable) q.set("loanable", "true");
  if (f.lowStock) q.set("low_stock", "true");
  q.set("archived", f.archived ? "true" : "false");
  return run(
    async () => (await apiJson<Page<ItemOut>>(`/inventory/?${q}`)).items
  );
}

/** Managers get the movements with the item. */
export async function itemMovements(id: number) {
  return run(
    async () => (await apiJson<ItemOut>(`/inventory/${id}`)).movements ?? []
  ) as Promise<ActionResult<MovementOut[]>>;
}

/** Owned quantity is set at creation only; afterwards movements change it. */
export async function saveItem(body: ItemCreate, id?: number) {
  return run(() => {
    if (!id) return apiJson<ItemOut>("/inventory/", json("POST", body));
    const { quantity: _q, ...update } = body;
    void _q;
    return apiJson<ItemOut>(`/inventory/${id}`, json("PUT", update));
  });
}

/** JPEG or PNG; the backend re-encodes it, which drops the location data. */
export async function setItemPhoto(id: number, form: FormData) {
  return run(() =>
    apiJson<ItemOut>(`/inventory/${id}/photo`, { method: "POST", body: form })
  );
}

export async function setItemArchived(id: number, archived: boolean) {
  return run(() =>
    archived
      ? apiJson<ItemOut>(`/inventory/${id}/archive`, { method: "POST" })
      : apiJson<ItemOut>(`/inventory/${id}`, json("PUT", { archived: false }))
  );
}

export async function recordMovement(
  itemId: number,
  m: {
    delta: number;
    reason: MovementReason;
    note: string | null;
    expense_id?: number | null;
  }
) {
  return run(() =>
    apiJson<ItemOut>(`/inventory/${itemId}/movement`, json("POST", m))
  );
}

/**
 * Units not reserved or out go to `location`: all of them move the item, part
 * of them the item of the same name there (or a new copy), which is returned.
 */
export async function moveItem(
  id: number,
  body: { quantity: number; location: string }
) {
  return run(() =>
    apiJson<ItemOut>(`/inventory/${id}/move`, json("POST", body))
  );
}

/** Refused while a loan of it is open. Its history goes with it. */
export async function deleteItem(id: number) {
  return run(async () => {
    await apiJson<null>(`/inventory/${id}`, { method: "DELETE" });
    return null;
  });
}

export async function listLoans(f: {
  mine?: boolean;
  status?: LoanStatus;
  overdue?: boolean;
  itemId?: number;
}) {
  const q = new URLSearchParams({ limit: "200" });
  if (f.mine) q.set("mine", "true");
  if (f.itemId) q.set("item_id", String(f.itemId));
  if (f.status) q.set("status", f.status);
  if (f.overdue) q.set("overdue", "true");
  return run(
    async () => (await apiJson<Page<LoanOut>>(`/inventory/loan/?${q}`)).items
  );
}

/** A request, or with `hand_out_now` a manager's direct loan straight to `out`. */
export async function requestLoan(
  itemId: number,
  body: {
    quantity: number;
    from_date: string;
    due_at: string;
    hand_out_now?: boolean;
    borrower_id?: number | null;
  }
) {
  return run(() =>
    apiJson<LoanOut>(`/inventory/${itemId}/loan`, json("POST", body))
  );
}

export type LoanAction =
  | { action: "approve" }
  | { action: "reject"; note: string }
  | { action: "handout" }
  | { action: "return"; returned: number; condition: string | null }
  | { action: "cancel" };

export async function loanAction(id: number, a: LoanAction) {
  const path = `/inventory/loan/${id}/${a.action}`;
  return run(() => {
    switch (a.action) {
      case "approve":
        return apiJson<LoanOut>(path, json("POST", {}));
      case "reject":
        return apiJson<LoanOut>(path, json("POST", { decision_note: a.note }));
      case "return":
        return apiJson<LoanOut>(
          path,
          json("POST", {
            returned_quantity: a.returned,
            condition_note: a.condition,
          })
        );
      default:
        return apiJson<LoanOut>(path, { method: "POST" });
    }
  });
}
