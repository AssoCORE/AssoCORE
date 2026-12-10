// Receipt limits, as back/app/core/expenses.py sets them.
export const RECEIPT_MAX_BYTES = 10 * 1024 * 1024;
export const RECEIPTS_MAX = 5;

/** Through the BFF; the backend checks who may read it. */
export const receiptUrl = (id: number) => `/api/media/expense/receipt/${id}`;
