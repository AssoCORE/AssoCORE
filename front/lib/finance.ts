// Mirrors `core/finance.py` (#270): a fiscal year is named by the year it
// starts in. With a September start, 2026 runs from Sept 2026 to Aug 2027;
// with January, it is the calendar year.

export const DEFAULT_FISCAL_YEAR_START_MONTH = 9;

export function fiscalYearOf(date: Date, startMonth: number) {
  const month = date.getMonth() + 1;
  const year =
    month >= startMonth ? date.getFullYear() : date.getFullYear() - 1;
  const start = new Date(year, startMonth - 1, 1);
  const end = new Date(year + 1, startMonth - 1, 0); // last day of the month before
  return { year, start, end };
}

/** "2026-2027", or "2026" for a calendar year. */
export function fiscalYearLabel(year: number, startMonth: number) {
  return startMonth === 1 ? String(year) : `${year}-${year + 1}`;
}

/** Money is integer cents, always EUR (P4 constraint). */
export function formatCents(cents: number) {
  return new Intl.NumberFormat("fr-FR", {
    style: "currency",
    currency: "EUR",
  }).format(cents / 100);
}
