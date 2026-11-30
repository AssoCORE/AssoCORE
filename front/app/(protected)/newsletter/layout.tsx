import { redirect } from "next/navigation";

import { getCurrentUser } from "@/lib/auth/session";
import { hasRole, NEWSLETTER_WRITERS } from "@/lib/roles";

// UX gate for the newsletter back office; the backend checks every route.
// The public /newsletter/{subscribe,confirm,unsubscribe} pages live outside
// (protected) and never go through this layout.
export default async function NewsletterLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const user = await getCurrentUser();
  if (!user || !hasRole(user, ...NEWSLETTER_WRITERS)) redirect("/unauthorized");
  return <>{children}</>;
}
