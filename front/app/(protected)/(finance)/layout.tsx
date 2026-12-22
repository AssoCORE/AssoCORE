import { redirect } from "next/navigation";

import { getCurrentUser } from "@/lib/auth/session";
import { FINANCE_ROLES, hasRole } from "@/lib/roles";

// Finance pages: treasurer or admin (#271). UX only: the backend gates every
// finance route with require_roles(*FINANCE_ROLES).
export default async function FinanceLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const user = await getCurrentUser();
  if (!user || !hasRole(user, ...FINANCE_ROLES)) redirect("/unauthorized");
  return <>{children}</>;
}
