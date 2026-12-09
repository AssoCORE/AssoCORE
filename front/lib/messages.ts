import type { ConversationKind } from "@/lib/types";

// Messaging limits, as back/app/core/messaging.py sets them.
export const CHAT_ATTACHMENT_MAX_BYTES = 20 * 1024 * 1024;
export const CHAT_ATTACHMENTS_MAX = 10;
export const MESSAGE_MAX = 4000;

export const KIND_LABEL: Record<ConversationKind, string> = {
  direct: "Messages directs",
  group: "Groupes",
  event: "Évènements",
  role: "Canaux",
};

/** An attachment through the BFF; the backend checks membership. */
export const attachmentUrl = (id: number) => `/api/media/attachment/${id}`;
