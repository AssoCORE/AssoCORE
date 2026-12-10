"use client";

import { formatDistanceToNowStrict } from "date-fns";
import { fr } from "date-fns/locale";
import { Archive, Calendar, Hash, Megaphone, Users } from "lucide-react";

import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { parseServerDate } from "@/lib/format";
import { KIND_LABEL } from "@/lib/messages";
import { fullName, initialsOf, labelOf } from "@/lib/roles";
import type {
  ConversationKind,
  ConversationOut,
  MessageOut,
} from "@/lib/types";
import { cn } from "@/lib/utils";

/** A message's Markdown as one line of text: links keep their label, marks go. */
function plainText(markdown: string) {
  return (
    markdown
      .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/^\s{0,3}(#{1,6}|>|[-*+]|\d+[.)])\s+/gm, "")
      .replace(/(\*\*|\*|~~|`)(\S(?:.*?\S)?)\1/g, "$2")
      // Underscores emphasise only at word edges: snake_case stays as it is.
      .replace(/(^|\W)(__?)(\S(?:.*?\S)?)\2(?=\W|$)/g, "$1$3")
      .replace(/\s+/g, " ")
      .trim()
  );
}

/** One line of the last message: its text, or what stands in for it. */
function preview(m: MessageOut) {
  if (m.deleted) return "Message supprimé";
  if (m.body) return plainText(m.body);
  const n = m.attachments?.length ?? 0;
  return n > 1 ? `${n} pièces jointes` : "Pièce jointe";
}

const ORDER: ConversationKind[] = ["direct", "group", "event", "role"];

/** A DM is named after the other person; role channels after the role. */
export function conversationTitle(c: ConversationOut) {
  if (c.kind === "direct")
    return c.other_member ? fullName(c.other_member) : "Utilisateur supprimé";
  if (c.kind === "role" && c.role) return `Canal ${labelOf(c.role)}`;
  return c.title ?? "Conversation";
}

function ConversationIcon({ c }: { c: ConversationOut }) {
  if (c.kind === "direct") {
    const other = c.other_member;
    return (
      <Avatar className="size-9">
        <AvatarFallback className="text-xs">
          {other ? initialsOf(other.firstname, other.name) : "?"}
        </AvatarFallback>
      </Avatar>
    );
  }
  const Icon = c.archived
    ? Archive
    : c.kind === "group"
      ? Users
      : c.kind === "event"
        ? Calendar
        : Hash;
  return (
    <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-muted text-muted-foreground">
      <Icon className="size-4" />
    </span>
  );
}

export function ConversationList({
  conversations,
  selected,
  onSelect,
}: {
  conversations: ConversationOut[];
  selected: number | null;
  onSelect: (id: number) => void;
}) {
  if (conversations.length === 0)
    return (
      <p className="p-4 text-sm text-muted-foreground">
        Aucune conversation. Écrivez à un membre pour commencer.
      </p>
    );

  return (
    <nav aria-label="Conversations" className="flex flex-col gap-4 p-2">
      {ORDER.map((kind) => {
        const group = conversations.filter((c) => c.kind === kind);
        if (group.length === 0) return null;
        return (
          <section key={kind} className="flex flex-col gap-0.5">
            <h3 className="px-2 pb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
              {KIND_LABEL[kind]}
            </h3>
            {group.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => onSelect(c.id)}
                aria-current={c.id === selected ? "true" : undefined}
                className={cn(
                  "flex items-center gap-3 rounded-md px-2 py-2 text-left transition-colors",
                  c.id === selected ? "bg-primary/10" : "hover:bg-muted"
                )}
              >
                <ConversationIcon c={c} />
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="flex items-center gap-1.5">
                    <span
                      className={cn(
                        "truncate text-sm",
                        c.unread_count > 0 ? "font-semibold" : "font-medium"
                      )}
                    >
                      {conversationTitle(c)}
                    </span>
                    {!c.can_post && !c.archived && (
                      <Megaphone
                        className="size-3 shrink-0 text-muted-foreground"
                        aria-label="Canal d’annonces"
                      />
                    )}
                  </span>
                  <span className="truncate text-xs text-muted-foreground">
                    {c.last_message
                      ? `${c.last_message.sender && c.kind !== "direct" ? `${c.last_message.sender.firstname} : ` : ""}${preview(c.last_message)}`
                      : "Aucun message"}
                  </span>
                </span>
                <span className="flex shrink-0 flex-col items-end gap-1">
                  <span className="text-[10px] text-muted-foreground">
                    {formatDistanceToNowStrict(
                      parseServerDate(c.last_activity),
                      { locale: fr }
                    )}
                  </span>
                  {c.unread_count > 0 && (
                    <span className="min-w-5 rounded-full bg-primary px-1.5 text-center text-[10px] font-semibold text-primary-foreground">
                      {c.unread_count}
                    </span>
                  )}
                </span>
              </button>
            ))}
          </section>
        );
      })}
    </nav>
  );
}
