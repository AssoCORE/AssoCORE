import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { EventDetail } from "@/components/custom/event-detail";
import { apiJson } from "@/lib/api";
import { BackendError } from "@/lib/backend";
import type { EventOut } from "@/lib/types";

export const metadata: Metadata = { title: "Évènement" };

export default async function EventDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();

  let event: EventOut;
  try {
    event = await apiJson<EventOut>(`/event/${id}`);
  } catch (err) {
    if (err instanceof BackendError && err.status === 404) notFound();
    throw err;
  }

  return <EventDetail event={event} />;
}
