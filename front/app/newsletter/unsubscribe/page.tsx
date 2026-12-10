import type { Metadata } from "next";
import { NewsletterUnsubscribe } from "@/components/custom/newsletter-unsubscribe";

export const metadata: Metadata = { title: "Se désabonner de la newsletter" };

// The "Se désabonner" link of every newsletter. GET only shows the page: the
// opt-out is a POST, so mail scanners that follow links can't trigger it.
export default async function NewsletterUnsubscribePage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string }>;
}) {
  const { token } = await searchParams;
  return <NewsletterUnsubscribe token={token ?? null} />;
}
