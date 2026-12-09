import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { SubscribersAdmin } from "@/components/custom/subscribers-admin";
import { apiJson } from "@/lib/api";
import { getCurrentUser } from "@/lib/auth/session";
import { hasRole, NEWSLETTER_SENDERS } from "@/lib/roles";
import type { NewsletterSubscriberOut, Page } from "@/lib/types";

export const metadata: Metadata = { title: "Abonnés newsletter" };

// Senders only: staff can write newsletters but not see who receives them.
export default async function SubscribersPage() {
  const user = await getCurrentUser();
  if (!user || !hasRole(user, ...NEWSLETTER_SENDERS)) redirect("/unauthorized");
  const [first, active, pending] = await Promise.all([
    apiJson<Page<NewsletterSubscriberOut>>("/newsletter/subscribers/?limit=50"),
    apiJson<Page<NewsletterSubscriberOut>>(
      "/newsletter/subscribers/?status=active&limit=1"
    ),
    apiJson<Page<NewsletterSubscriberOut>>(
      "/newsletter/subscribers/?status=pending&limit=1"
    ),
  ]);
  return (
    <SubscribersAdmin
      initial={first.items}
      counts={{ active: active.total, pending: pending.total }}
    />
  );
}
