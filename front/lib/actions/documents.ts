"use server";

import { revalidatePath } from "next/cache";

import { type ActionResult, apiJson, query, toActionError } from "@/lib/api";
import type {
  BillingContactIn,
  BillingContactOut,
  DocumentOut,
  DocumentStatus,
  DocumentType,
  InvoiceInput,
  Page,
} from "@/lib/types";

// F10: /document/ and /billing-contact/. Finance roles for everything but
// `listMyDocuments`, `getDocument` and `resendDocument` on one's own documents;
// the backend checks it on each call.

async function call<T>(fn: () => Promise<T>): Promise<ActionResult<T>> {
  try {
    const data = await fn();
    revalidatePath("/documents");
    return { ok: true, data } as ActionResult<T>;
  } catch (err) {
    return toActionError(err);
  }
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  body: body === undefined ? undefined : JSON.stringify(body),
});

export async function listDocuments(f: {
  q?: string;
  type?: DocumentType;
  status?: DocumentStatus;
  fiscal_year?: number;
  offset?: number;
}) {
  return call(() =>
    apiJson<Page<DocumentOut>>(`/document/${query({ ...f, limit: 50 })}`)
  );
}

export async function listMyDocuments(offset = 0) {
  return call(() =>
    apiJson<Page<DocumentOut>>(`/document/me${query({ limit: 50, offset })}`)
  );
}

export async function getDocument(id: number) {
  return call(() => apiJson<DocumentOut>(`/document/${id}`));
}

export async function resendDocument(id: number) {
  return call(() => apiJson(`/document/${id}/resend`, { method: "POST" }));
}

export async function saveInvoice(id: number | undefined, body: InvoiceInput) {
  return call(() =>
    apiJson<DocumentOut>(
      id ? `/document/${id}` : "/document/invoice",
      json(id ? "PUT" : "POST", body)
    )
  );
}

export async function deleteInvoice(id: number) {
  return call(() => apiJson(`/document/${id}`, { method: "DELETE" }));
}

export async function issueInvoice(id: number) {
  return call(() =>
    apiJson<DocumentOut>(`/document/${id}/issue`, { method: "POST" })
  );
}

export async function markInvoicePaid(
  id: number,
  body: { method: "cash" | "cheque" | "transfer"; paid_at: string }
) {
  return call(() =>
    apiJson<DocumentOut>(`/document/${id}/mark-paid`, json("POST", body))
  );
}

export async function cancelInvoice(id: number) {
  return call(() =>
    apiJson<DocumentOut>(`/document/${id}/cancel`, { method: "POST" })
  );
}

export async function invoicePaymentLink(id: number) {
  return call(() =>
    apiJson<{ request_id: number; url: string }>(
      `/document/${id}/payment-link`,
      { method: "POST" }
    )
  );
}

export async function issueTaxReceipt(
  paymentId: number,
  body: { address: string; is_company: boolean }
) {
  return call(() =>
    apiJson<DocumentOut>(
      `/document/payment/${paymentId}/tax-receipt`,
      json("POST", body)
    )
  );
}

// --- Billing contacts (#319) ---

export async function listContacts(q?: string) {
  return call(() =>
    apiJson<Page<BillingContactOut>>(
      `/billing-contact/${query({ q, limit: 100 })}`
    )
  );
}

export async function saveContact(
  id: number | undefined,
  body: BillingContactIn
) {
  return call(() =>
    apiJson<BillingContactOut>(
      id ? `/billing-contact/${id}` : "/billing-contact/",
      json(id ? "PUT" : "POST", body)
    )
  );
}

export async function deleteContact(id: number) {
  return call(() => apiJson(`/billing-contact/${id}`, { method: "DELETE" }));
}
