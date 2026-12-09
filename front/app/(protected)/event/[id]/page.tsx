import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { EventDetail } from "@/components/custom/event-detail";
import { PaidNotice } from "@/components/custom/paid-notice";
import { apiJson } from "@/lib/api";
import { BackendError } from "@/lib/backend";
import type { EventOut } from "@/lib/types";

export const metadata: Metadata = { title: "Évènement" };

export default async function EventDetailPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ paid?: string }>;
}) {
  const { id } = await params;
  const { paid } = await searchParams;
  if (!/^\d+$/.test(id)) notFound();

  let event: EventOut;
  try {
    event = await apiJson<EventOut>(`/event/${id}`);
  } catch (err) {
    if (err instanceof BackendError && err.status === 404) notFound();
    throw err;
  }

  return (
    <>
      {paid === "1" && (
        <PaidNotice>
          Merci ! Votre inscription est confirmée dès que le paiement l’est, en
          général dans la minute.
        </PaidNotice>
      )}
      <EventDetail event={event} />
    </>
  );
}
