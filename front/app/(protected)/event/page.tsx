import type { Metadata } from "next";
import { type EventFilter, EventsView } from "@/components/custom/events-view";
import { apiJson, query } from "@/lib/api";
import type { EventOut, Page } from "@/lib/types";

export const metadata: Metadata = { title: "Évènements" };

const filters: Record<EventFilter, Record<string, boolean>> = {
  all: {},
  upcoming: { upcoming: true },
  past: { past: true },
  mine: { my_events: true },
};

export default async function EventPage({
  searchParams,
}: {
  searchParams: Promise<{ q?: string; filter?: string }>;
}) {
  const { q, filter: raw } = await searchParams;
  const filter: EventFilter =
    raw && raw in filters ? (raw as EventFilter) : "all";

  // 200 is the backend's MAX_PAGE_SIZE; the calendar needs every event, not a page.
  const events = await apiJson<Page<EventOut>>(
    `/event/${query({ q, ...filters[filter], limit: 200 })}`
  ).catch(() => null);

  return (
    <EventsView
      events={events?.items ?? null}
      total={events?.total ?? 0}
      filter={filter}
    />
  );
}
