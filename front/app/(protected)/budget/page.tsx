import type { Metadata } from "next";
import { BudgetView } from "@/components/custom/budget-view";
import { apiJson } from "@/lib/api";
import { fiscalYearOf } from "@/lib/finance";
import type { SettingsOut } from "@/lib/types";

export const metadata: Metadata = { title: "Budget" };

export default async function BudgetPage() {
  const [current, settings] = await Promise.all([
    apiJson<{ year: number }>("/finance/fiscal-year").catch(() => null),
    apiJson<SettingsOut>("/settings/").catch(() => null),
  ]);
  const month = settings?.values.fiscal_year_start_month;
  const startMonth = typeof month === "number" ? month : 1;
  return (
    <BudgetView
      currentYear={current?.year ?? fiscalYearOf(new Date(), startMonth).year}
      startMonth={startMonth}
    />
  );
}
