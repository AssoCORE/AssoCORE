import { redirect } from "next/navigation";

import { getCurrentUser } from "@/lib/auth/session";
import { EXPENSE_SUBMITTERS, hasRole } from "@/lib/roles";

// Anyone who may submit a request (#279); deciding, income and the export are
// finance-only inside the page. UX only: the backend checks every route.
export default async function BudgetLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const user = await getCurrentUser();
  if (!user || !hasRole(user, ...EXPENSE_SUBMITTERS)) redirect("/unauthorized");
  return <>{children}</>;
}
