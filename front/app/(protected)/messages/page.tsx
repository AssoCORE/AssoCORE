import type { Metadata } from "next";
import { MessagesView } from "@/components/custom/messages-view";
import { apiJson } from "@/lib/api";
import type { ConversationOut, Page } from "@/lib/types";

export const metadata: Metadata = { title: "Messages" };

// `?c=<id>` opens a conversation; `?event=<id>` opens that event's chat (the
// "Discussion" button on event pages), when the caller is in it.
export default async function MessagesPage({
  searchParams,
}: {
  searchParams: Promise<{ c?: string; event?: string }>;
}) {
  const { c, event } = await searchParams;
  let id: number | null = c && /^\d+$/.test(c) ? Number(c) : null;
  if (id === null && event && /^\d+$/.test(event)) {
    const chats = await apiJson<Page<ConversationOut>>(
      "/conversation/?kind=event&limit=200"
    ).catch(() => null);
    id = chats?.items.find((x) => x.event_id === Number(event))?.id ?? null;
  }
  return <MessagesView initialId={id} />;
}
