"use server";

import { type ActionResult, apiJson, toActionError } from "@/lib/api";
import type {
  AttachmentOut,
  ConversationKind,
  ConversationMemberOut,
  ConversationOut,
  MessageOut,
  MessagesPage,
  Page,
  RevisionOut,
} from "@/lib/types";

// Messaging (#237 / #238). Client components call these and refresh their own
// state, so nothing here revalidates a path.

async function run<T>(call: () => Promise<T>): Promise<ActionResult<T>> {
  try {
    return { ok: true, data: await call() } as ActionResult<T>;
  } catch (err) {
    return toActionError(err);
  }
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  body: JSON.stringify(body),
});

/** Every conversation of the caller, latest activity first. */
export async function listConversations(kind?: ConversationKind) {
  return run(async () => {
    const q = kind ? `&kind=${kind}` : "";
    return (
      await apiJson<Page<ConversationOut>>(`/conversation/?limit=200${q}`)
    ).items;
  });
}

export async function getConversation(id: number) {
  return run(() => apiJson<ConversationOut>(`/conversation/${id}`));
}

/** Unread messages across conversations, for the sidebar badge. */
export async function unreadMessagesTotal(): Promise<number> {
  const page = await apiJson<Page<ConversationOut>>(
    "/conversation/?limit=200"
  ).catch(() => null);
  return page?.items.reduce((n, c) => n + c.unread_count, 0) ?? 0;
}

/** Idempotent: one DM per pair. */
export async function openDirect(userId: number) {
  return run(() =>
    apiJson<ConversationOut>(
      "/conversation/direct",
      json("POST", { user_id: userId })
    )
  );
}

export async function createGroup(title: string, memberIds: number[]) {
  return run(() =>
    apiJson<ConversationOut>(
      "/conversation/group",
      json("POST", { title, member_ids: memberIds })
    )
  );
}

export async function renameGroup(id: number, title: string) {
  return run(() =>
    apiJson<ConversationOut>(`/conversation/${id}`, json("PUT", { title }))
  );
}

export async function listMembers(id: number) {
  return run(
    async () =>
      (
        await apiJson<Page<ConversationMemberOut>>(
          `/conversation/${id}/members?limit=200`
        )
      ).items
  );
}

export async function addMember(id: number, userId: number) {
  return run(() =>
    apiJson<ConversationOut>(`/conversation/${id}/members/${userId}`, {
      method: "POST",
    })
  );
}

export async function removeMember(id: number, userId: number) {
  return run(() =>
    apiJson<ConversationOut>(`/conversation/${id}/members/${userId}`, {
      method: "DELETE",
    })
  );
}

export async function leaveConversation(id: number) {
  return run(() =>
    apiJson<void>(`/conversation/${id}/leave`, { method: "POST" })
  );
}

export async function listMessages(
  id: number,
  {
    beforeId,
    limit = 30,
    includeDeleted = false,
  }: { beforeId?: number; limit?: number; includeDeleted?: boolean } = {}
) {
  const q = new URLSearchParams({ limit: String(limit) });
  if (beforeId) q.set("before_id", String(beforeId));
  if (includeDeleted) q.set("include_deleted", "true");
  return run(() => apiJson<MessagesPage>(`/conversation/${id}/messages?${q}`));
}

export async function sendMessage(
  id: number,
  body: string | null,
  attachmentIds: number[]
) {
  return run(() =>
    apiJson<MessageOut>(
      `/conversation/${id}/messages`,
      json("POST", { body, attachment_ids: attachmentIds })
    )
  );
}

/** Uploaded before sending; unsent files expire after a day. */
export async function uploadAttachment(id: number, form: FormData) {
  return run(() =>
    apiJson<AttachmentOut>(`/conversation/${id}/attachments`, {
      method: "POST",
      body: form,
    })
  );
}

export async function deleteAttachment(id: number) {
  return run(() => apiJson<void>(`/attachment/${id}`, { method: "DELETE" }));
}

/** Never moves back: the server keeps the highest. */
export async function markRead(id: number, messageId: number) {
  return run(() =>
    apiJson<void>(
      `/conversation/${id}/read`,
      json("POST", { message_id: messageId })
    )
  );
}

export async function editMessage(id: number, body: string) {
  return run(() =>
    apiJson<MessageOut>(`/message/${id}`, json("PUT", { body }))
  );
}

export async function deleteMessage(id: number) {
  return run(() => apiJson<void>(`/message/${id}`, { method: "DELETE" }));
}

export async function messageRevisions(id: number) {
  return run(
    async () =>
      (await apiJson<Page<RevisionOut>>(`/message/${id}/revisions?limit=50`))
        .items
  );
}
