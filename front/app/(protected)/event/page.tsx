import type { Metadata } from "next";
import {
  EVENT_FILTERS,
  type EventFilter,
  EventsView,
} from "@/components/custom/events-view";
import { apiJson, query } from "@/lib/api";
import type { EventOut, Page, ReminderOut } from "@/lib/types";

export const metadata: Metadata = { title: "Évènements" };

export default async function EventPage({
  searchParams,
}: {
  searchParams: Promise<{ q?: string; filter?: string }>;
}) {
  const { q, filter: raw } = await searchParams;
  const filter: EventFilter =
    raw && raw in EVENT_FILTERS ? (raw as EventFilter) : "upcoming";

  // Every event the search matches, past ones included: the calendar shows
  // them all and the filter only narrows the list. 200 is the backend's
  // MAX_PAGE_SIZE.
  const [events, reminders] = await Promise.all([
    apiJson<Page<EventOut>>(`/event/${query({ q, limit: 200 })}`).catch(
      () => null
    ),
    apiJson<Page<ReminderOut>>("/user/reminder/?limit=200").catch(() => null),
  ]);

  return (
    <EventsView
      events={events?.items ?? null}
      total={events?.total ?? 0}
      reminders={reminders?.items ?? null}
      filter={filter}
    />
  );
}
