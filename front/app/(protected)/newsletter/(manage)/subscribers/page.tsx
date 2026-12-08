import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { SubscribersAdmin } from "@/components/custom/subscribers-admin";
import { getCurrentUser } from "@/lib/auth/session";
import { mockSubscribers } from "@/lib/mock/newsletter";
import { hasRole, NEWSLETTER_SENDERS } from "@/lib/roles";

export const metadata: Metadata = { title: "Abonnés newsletter" };

// Senders only: staff can write newsletters but not see who receives them.
export default async function SubscribersPage() {
  const user = await getCurrentUser();
  if (!user || !hasRole(user, ...NEWSLETTER_SENDERS)) redirect("/unauthorized");
  return <SubscribersAdmin initial={mockSubscribers} />;
}
