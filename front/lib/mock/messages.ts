import { mockDirectory, mockMember } from "@/lib/mock/directory";
import { emitMock } from "@/lib/realtime";
import type {
  AttachmentOut,
  ConversationKind,
  ConversationOut,
  MemberCard,
  MessageOut,
  MessagesPage,
  RevisionOut,
} from "@/lib/types";

// Stand-in for #237 / #238. Like the polls mock it keeps raw rows and applies
// the story's rules (deleted content stripped, admins reading it outside DMs
// only, announcement channels), so wiring F6 means calling the routes and
// deleting this file.

export const CHAT_ATTACHMENT_MAX_BYTES = 20 * 1024 * 1024;
export const CHAT_ATTACHMENTS_MAX = 10;
export const MESSAGE_MAX = 4000;

type RawConversation = Omit<
  ConversationOut,
  "last_message" | "unread_count" | "can_post" | "my_role"
> & { owner_id: number | null; posters: "all" | "staff" | "admins" };

type RawMessage = Omit<MessageOut, "body" | "deleted" | "attachments"> & {
  body: string;
  deleted_at: string | null;
  attachments: AttachmentOut[];
};

type Viewer = { id: number; admin: boolean; staff: boolean };

const minutesAgo = (n: number) =>
  new Date(Date.now() - n * 60 * 1000).toISOString();
const wait = (ms = 200) => new Promise((r) => setTimeout(r, ms));

const conversations: RawConversation[] = [
  {
    id: 1,
    kind: "direct",
    title: null,
    event_id: null,
    role: null,
    members: [mockMember(1), mockMember(2)],
    owner_id: null,
    posters: "all",
    archived_at: null,
  },
  {
    id: 2,
    kind: "group",
    title: "Organisation du gala",
    event_id: null,
    role: null,
    members: [mockMember(1), mockMember(2), mockMember(3), mockMember(5)],
    owner_id: 2,
    posters: "all",
    archived_at: null,
  },
  {
    id: 3,
    kind: "event",
    title: "Assemblée générale",
    event_id: 1,
    role: null,
    members: mockDirectory.slice(0, 6),
    owner_id: null,
    posters: "staff",
    archived_at: null,
  },
  {
    id: 4,
    kind: "role",
    title: null,
    event_id: null,
    role: "staff",
    members: mockDirectory.slice(0, 5),
    owner_id: null,
    posters: "admins",
    archived_at: null,
  },
  {
    id: 5,
    kind: "event",
    title: "Soirée jeux de septembre",
    event_id: null,
    role: null,
    members: mockDirectory.slice(0, 4),
    owner_id: null,
    posters: "staff",
    archived_at: minutesAgo(60 * 24 * 10),
  },
];

let nextMessageId = 1000;
const messages: RawMessage[] = [];
const revisions = new Map<number, RevisionOut[]>();
const lastRead = new Map<string, number>();

function seed(
  conversation_id: number,
  sender: number,
  body: string,
  ago: number
) {
  messages.push({
    id: nextMessageId++,
    conversation_id,
    sender: mockMember(sender),
    body,
    created_at: minutesAgo(ago),
    edited_at: null,
    deleted_at: null,
    attachments: [],
  });
}

seed(1, 2, "Salut ! Tu peux relire le budget du gala ?", 300);
seed(1, 1, "Oui, je regarde ce soir.", 290);
seed(1, 2, "Merci 🙏", 280);
for (let i = 0; i < 40; i++)
  seed(
    2,
    [2, 3, 5, 1][i % 4],
    `Point n°${i + 1} sur la logistique du gala.`,
    2000 - i * 30
  );
seed(2, 3, "Le traiteur confirme pour 80 couverts.", 120);
seed(2, 5, "Parfait, je réserve la salle.", 60);
seed(
  3,
  2,
  "Rappel : l'AG commence à 19 h, salle B. Pensez à vos pouvoirs.",
  400
);
seed(4, 1, "Réunion staff jeudi à 18 h 30.", 900);
seed(5, 3, "Merci à tous pour cette soirée !", 60 * 24 * 12);

// One edited and one deleted message, to show both states.
const edited = messages.find(
  (m) => m.conversation_id === 2 && m.body.includes("traiteur")
);
if (edited) {
  revisions.set(edited.id, [
    {
      id: 1,
      body: "Le traiteur confirme pour 70 couverts.",
      created_at: minutesAgo(125),
    },
  ]);
  edited.edited_at = minutesAgo(118);
}
const removed = messages.find(
  (m) => m.conversation_id === 2 && m.body.includes("n°40")
);
if (removed) removed.deleted_at = minutesAgo(100);

function canPost(c: RawConversation, v: Viewer) {
  if (c.archived_at) return false;
  if (c.posters === "admins") return v.admin;
  if (c.posters === "staff") return v.admin || v.staff;
  return true;
}

function toMessage(
  m: RawMessage,
  c: RawConversation,
  v: Viewer,
  includeDeleted: boolean
): MessageOut {
  const deleted = m.deleted_at !== null;
  // Admins may read deleted content outside DMs only, and only when asking.
  const reveal = deleted && includeDeleted && v.admin && c.kind !== "direct";
  return {
    id: m.id,
    conversation_id: m.conversation_id,
    sender: m.sender,
    body: deleted && !reveal ? null : m.body,
    created_at: m.created_at,
    edited_at: deleted && !reveal ? null : m.edited_at,
    deleted,
    attachments: deleted && !reveal ? [] : m.attachments,
  };
}

function toConversation(c: RawConversation, v: Viewer): ConversationOut {
  const thread = messages.filter((m) => m.conversation_id === c.id);
  const last = thread.at(-1);
  const read = lastRead.get(`${c.id}:${v.id}`) ?? 0;
  return {
    ...c,
    my_role: c.owner_id === v.id ? "owner" : "member",
    can_post: canPost(c, v),
    last_message: last
      ? {
          sender: last.sender,
          preview: last.deleted_at
            ? "Message supprimé"
            : last.body || (last.attachments.length ? "📎 Pièce jointe" : ""),
          created_at: last.created_at,
          deleted: last.deleted_at !== null,
        }
      : null,
    unread_count: thread.filter((m) => m.id > read && m.sender?.id !== v.id)
      .length,
  };
}

const visible = (v: Viewer) =>
  conversations.filter(
    (c) =>
      c.members.some((m) => m.id === v.id) ||
      (v.admin && (c.kind === "event" || c.kind === "role"))
  );

export async function mockConversations(v: Viewer): Promise<ConversationOut[]> {
  await wait();
  return visible(v)
    .map((c) => toConversation(c, v))
    .sort((a, b) =>
      (b.last_message?.created_at ?? "").localeCompare(
        a.last_message?.created_at ?? ""
      )
    );
}

/** Unread total for the sidebar badge. */
export function mockUnreadTotal(v: Viewer) {
  return visible(v).reduce((n, c) => n + toConversation(c, v).unread_count, 0);
}

export async function mockMessages(
  conversationId: number,
  v: Viewer,
  {
    beforeId,
    limit = 20,
    includeDeleted = false,
  }: { beforeId?: number; limit?: number; includeDeleted?: boolean }
): Promise<MessagesPage> {
  await wait(250);
  const c = conversations.find((x) => x.id === conversationId);
  if (!c) return { items: [], has_more: false };
  const thread = messages.filter(
    (m) =>
      m.conversation_id === conversationId && (!beforeId || m.id < beforeId)
  );
  const page = thread.slice(-limit);
  return {
    items: page.map((m) => toMessage(m, c, v, includeDeleted)),
    has_more: thread.length > page.length,
  };
}

export async function mockMarkRead(
  conversationId: number,
  v: Viewer,
  messageId: number
) {
  const key = `${conversationId}:${v.id}`;
  lastRead.set(key, Math.max(lastRead.get(key) ?? 0, messageId)); // never back
}

export async function mockSend(
  conversationId: number,
  v: Viewer & { card: MemberCard },
  body: string,
  attachments: AttachmentOut[]
): Promise<MessageOut> {
  await wait(400);
  const c = conversations.find((x) => x.id === conversationId);
  if (!c || !canPost(c, v)) throw new Error("Vous ne pouvez pas écrire ici.");
  const m: RawMessage = {
    id: nextMessageId++,
    conversation_id: conversationId,
    sender: v.card,
    body,
    created_at: new Date().toISOString(),
    edited_at: null,
    deleted_at: null,
    attachments,
  };
  messages.push(m);
  emitMock("conversation", { id: conversationId });
  return toMessage(m, c, v, false);
}

export async function mockEdit(id: number, body: string): Promise<void> {
  await wait();
  const m = messages.find((x) => x.id === id);
  if (!m || m.deleted_at) return;
  revisions.set(id, [
    ...(revisions.get(id) ?? []),
    { id: Date.now(), body: m.body, created_at: m.edited_at ?? m.created_at },
  ]);
  m.body = body;
  m.edited_at = new Date().toISOString();
}

export async function mockDelete(id: number): Promise<void> {
  await wait();
  const m = messages.find((x) => x.id === id);
  if (m) m.deleted_at = new Date().toISOString();
}

export async function mockMessageRevisions(id: number): Promise<RevisionOut[]> {
  await wait(150);
  return [...(revisions.get(id) ?? [])].reverse();
}

/** `POST /conversation/direct {user_id}`: idempotent, one DM per pair. */
export async function mockOpenDirect(
  v: Viewer & { card: MemberCard },
  other: MemberCard
): Promise<number> {
  await wait();
  const existing = conversations.find(
    (c) =>
      c.kind === "direct" &&
      c.members.some((m) => m.id === v.id) &&
      c.members.some((m) => m.id === other.id)
  );
  if (existing) return existing.id;
  const id = Math.max(...conversations.map((c) => c.id)) + 1;
  conversations.push({
    id,
    kind: "direct",
    title: null,
    event_id: null,
    role: null,
    members: [v.card, other],
    owner_id: null,
    posters: "all",
    archived_at: null,
  });
  return id;
}

export async function mockCreateGroup(
  v: Viewer & { card: MemberCard },
  title: string,
  members: MemberCard[]
): Promise<number> {
  await wait();
  const id = Math.max(...conversations.map((c) => c.id)) + 1;
  conversations.push({
    id,
    kind: "group",
    title,
    event_id: null,
    role: null,
    members: [v.card, ...members],
    owner_id: v.id,
    posters: "all",
    archived_at: null,
  });
  return id;
}

export async function mockUpdateGroup(
  id: number,
  change: { title?: string; add?: MemberCard; remove?: number; leave?: number }
): Promise<"ok" | "deleted"> {
  await wait();
  const c = conversations.find((x) => x.id === id);
  if (!c) return "deleted";
  if (change.title) c.title = change.title;
  if (change.add) c.members.push(change.add);
  const out = change.remove ?? change.leave;
  if (out !== undefined) {
    c.members = c.members.filter((m) => m.id !== out);
    // The longest-standing member takes over from a leaving owner.
    if (c.owner_id === out) c.owner_id = c.members[0]?.id ?? null;
    if (c.members.length === 0) {
      conversations.splice(conversations.indexOf(c), 1);
      return "deleted";
    }
  }
  return "ok";
}

export function mockConversationOfEvent(eventId: number) {
  return (
    conversations.find((c) => c.kind === "event" && c.event_id === eventId)
      ?.id ?? null
  );
}

export const KIND_LABEL: Record<ConversationKind, string> = {
  direct: "Messages directs",
  group: "Groupes",
  event: "Évènements",
  role: "Canaux",
};
