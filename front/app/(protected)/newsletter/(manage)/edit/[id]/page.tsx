import type { Metadata } from "next";
import { notFound } from "next/navigation";

import {
  type AudienceEvent,
  NewsletterEditor,
} from "@/components/custom/newsletter-editor";
import { apiJson, query } from "@/lib/api";
import { BackendError } from "@/lib/backend";
import type { EventOut, NewsletterOut, Page } from "@/lib/types";

export const metadata: Metadata = { title: "Rédiger la newsletter" };

// Writers only, through the (manage) layout (#263, #264). The audience lists
// upcoming events.
export default async function NewsletterEditPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const newsletter = await apiJson<NewsletterOut>(`/newsletter/${id}`).catch(
    (err) => {
      if (err instanceof BackendError && err.status === 404) notFound();
      throw err;
    }
  );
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
  return <NewsletterEditor initial={newsletter} events={audienceEvents} />;
}
