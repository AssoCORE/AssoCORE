import type { Metadata } from "next";
import { notFound } from "next/navigation";

import {
  type AudienceEvent,
  NewsletterEditor,
} from "@/components/custom/newsletter-editor";
import { apiJson, query } from "@/lib/api";
import type { EventOut, Page } from "@/lib/types";

export const metadata: Metadata = { title: "Rédiger la newsletter" };

// Writers only, through the (manage) layout (#263, #264). The audience lists
// upcoming events from the real API; the newsletter itself is mock data.
export default async function NewsletterEditPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const events = await apiJson<Page<EventOut>>(
    `/event/${query({ upcoming: true, limit: 200 })}`
  ).catch(() => null);
  const audienceEvents: AudienceEvent[] | null =
    events?.items.map(({ id, title, start_date, registered_count }) => ({
      id,
      title,
      start_date,
      registered_count,
    })) ?? null;
  return <NewsletterEditor id={Number(id)} events={audienceEvents} />;
}
