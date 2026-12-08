import type { Metadata } from "next";
import { MessagesView } from "@/components/custom/messages-view";
import { mockConversationOfEvent } from "@/lib/mock/messages";

export const metadata: Metadata = { title: "Messages" };

// `?c=<id>` opens a conversation; `?event=<id>` opens that event's chat (the
// "Discussion" button on event pages). Mock until #237 merges.
export default async function MessagesPage({
  searchParams,
}: {
  searchParams: Promise<{ c?: string; event?: string }>;
}) {
  const { c, event } = await searchParams;
  const id =
    c && /^\d+$/.test(c)
      ? Number(c)
      : event && /^\d+$/.test(event)
        ? mockConversationOfEvent(Number(event))
        : null;
  return <MessagesView initialId={id} />;
}
