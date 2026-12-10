"use client";

import { format, isSameDay } from "date-fns";
import { fr } from "date-fns/locale";
import {
  Archive,
  ChevronLeft,
  Download,
  Eye,
  EyeOff,
  FileIcon,
  History,
  Megaphone,
  Paperclip,
  Pencil,
  SendHorizontal,
  Settings2,
  Trash2,
  X,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { conversationTitle } from "@/components/custom/conversation-list";
import { ChatMarkdown } from "@/components/custom/markdown";
import { UserImage } from "@/components/custom/user-image";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { useRealtime } from "@/hooks/use-realtime";
import {
  deleteAttachment,
  deleteMessage,
  editMessage,
  listMessages,
  markRead,
  messageRevisions,
  sendMessage,
  uploadAttachment,
} from "@/lib/actions/messages";
import { formatBytes, parseServerDate } from "@/lib/format";
import { fitImages } from "@/lib/images";
import {
  attachmentUrl,
  CHAT_ATTACHMENT_MAX_BYTES,
  CHAT_ATTACHMENTS_MAX,
  MESSAGE_MAX,
} from "@/lib/messages";
import { fullName, initialsOf, isAdmin } from "@/lib/roles";
import type {
  AttachmentOut,
  ConversationOut,
  MessageOut,
  RevisionOut,
} from "@/lib/types";
import { cn } from "@/lib/utils";

type Upload = {
  key: number;
  file: File;
  progress: number;
  done?: AttachmentOut;
};
type Pending = MessageOut & { sending: true };

export function ThreadView({
  conversation,
  onBack,
  onOpenSettings,
  onActivity,
}: {
  conversation: ConversationOut;
  onBack: () => void;
  onOpenSettings: () => void;
  /** Refresh the list (last message, unread counts). */
  onActivity: () => void;
}) {
  const me = useAuth();
  const viewer = { id: me.id, admin: isAdmin(me) };
  const card = {
    id: me.id,
    firstname: me.firstname,
    name: me.name,
    username: me.username,
  };
  const scroller = useRef<HTMLDivElement>(null);
  const keepOffset = useRef<number | null>(null);
  const stickBottom = useRef(true);
  const [messages, setMessages] = useState<(MessageOut | Pending)[] | null>(
    null
  );
  const [hasMore, setHasMore] = useState(false);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [showDeleted, setShowDeleted] = useState(false);
  const [draft, setDraft] = useState("");
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [dragging, setDragging] = useState(false);
  const [editing, setEditing] = useState<{ id: number; body: string } | null>(
    null
  );
  const [history, setHistory] = useState<RevisionOut[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const isDirect = conversation.kind === "direct";
  const canSeeDeleted = viewer.admin && !isDirect;

  // Latest page, then the read cursor moves to its last message.
  const fetchLatest = useCallback(
    async (isLive: () => boolean = () => true) => {
      const res = await listMessages(conversation.id, {
        includeDeleted: showDeleted,
      });
      if (!isLive()) return;
      if (!res.ok) {
        setMessages((cur) => cur ?? []);
        setError(res.error);
        return;
      }
      const page = res.data;
      stickBottom.current = true;
      setMessages(page.items);
      setHasMore(page.has_more);
      const last = page.items.at(-1);
      if (last) await markRead(conversation.id, last.id);
      onActivity();
    },
    [conversation.id, showDeleted, onActivity]
  );
  const loadLatest = () => void fetchLatest();

  useEffect(() => {
    let live = true;
    void Promise.resolve().then(() => fetchLatest(() => live));
    return () => {
      live = false;
    };
  }, [fetchLatest]);

  // Hints only: refetch the latest page (no replay after a reconnect either).
  useRealtime(
    ["message", "conversation"],
    (e) => {
      const data = e.data as { conversation_id?: number } | null;
      // Your own read receipts come back as `conversation.updated`: no refetch.
      if (e.name === "conversation.updated") return;
      if (data?.conversation_id === conversation.id) void loadLatest();
    },
    () => void loadLatest()
  );

  // Stay at the bottom for new messages; keep the reading position when older ones load.
  // biome-ignore lint/correctness/useExhaustiveDependencies: runs after each change of the rendered list
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) return;
    if (keepOffset.current !== null) {
      el.scrollTop = el.scrollHeight - keepOffset.current;
      keepOffset.current = null;
    } else if (stickBottom.current) {
      el.scrollTop = el.scrollHeight;
    }
  }, [messages]);

  async function loadOlder() {
    const first = messages?.[0];
    if (!first || loadingOlder) return;
    setLoadingOlder(true);
    const res = await listMessages(conversation.id, {
      beforeId: first.id,
      includeDeleted: showDeleted,
    });
    if (!res.ok) {
      setError(res.error);
      setLoadingOlder(false);
      return;
    }
    const page = res.data;
    keepOffset.current =
      (scroller.current?.scrollHeight ?? 0) -
      (scroller.current?.scrollTop ?? 0);
    setMessages((cur) => [...page.items, ...(cur ?? [])]);
    setHasMore(page.has_more);
    setLoadingOlder(false);
  }

  async function addFiles(files: File[]) {
    // Photos over the limit are compressed in the browser rather than refused.
    const { kept: list, notes } = await fitImages(
      files,
      CHAT_ATTACHMENT_MAX_BYTES
    );
    const room = CHAT_ATTACHMENTS_MAX - uploads.length;
    const tooBig = list.filter((f) => f.size > CHAT_ATTACHMENT_MAX_BYTES);
    const ok = list
      .filter((f) => f.size <= CHAT_ATTACHMENT_MAX_BYTES)
      .slice(0, Math.max(room, 0));
    setError(
      tooBig.length
        ? `Trop lourd (20 Mo max) : ${tooBig.map((f) => f.name).join(", ")}`
        : list.length > ok.length
          ? `${CHAT_ATTACHMENTS_MAX} pièces jointes maximum par message.`
          : notes.length
            ? notes.join(" · ")
            : null
    );
    for (const file of ok) {
      const key = Date.now() + Math.random();
      // A Server Action can't report progress: the bar shows a busy state.
      setUploads((u) => [...u, { key, file, progress: 50 }]);
      const form = new FormData();
      form.append("file", file);
      void uploadAttachment(conversation.id, form)
        .then((res) => {
          if (!res.ok) {
            setUploads((u) => u.filter((x) => x.key !== key));
            setError(`${file.name} : ${res.error}`);
            return;
          }
          setUploads((u) =>
            u.map((x) =>
              x.key === key ? { ...x, progress: 100, done: res.data } : x
            )
          );
        })
        // A Server Action that throws (a refused body, a lost connection)
        // rejects instead of returning an error: the bar must not stay at 50 %.
        .catch(() => {
          setUploads((u) => u.filter((x) => x.key !== key));
          setError(`${file.name} : l’envoi a échoué.`);
        });
    }
  }

  function dropUpload(u: Upload) {
    setUploads((cur) => cur.filter((x) => x.key !== u.key));
    // Unsent files would expire after a day; free the slot now.
    if (u.done) void deleteAttachment(u.done.id);
  }

  async function send() {
    const body = draft.trim();
    const attachments = uploads.flatMap((u) => (u.done ? [u.done] : []));
    if ((!body && attachments.length === 0) || uploads.some((u) => !u.done))
      return;
    if (body.length > MESSAGE_MAX)
      return setError(`${MESSAGE_MAX} caractères maximum.`);
    const temp: Pending = {
      id: -Date.now(),
      conversation_id: conversation.id,
      sender: card,
      body,
      created_at: new Date().toISOString(),
      edited_at: null,
      deleted: false,
      attachments,
      sending: true,
    };
    // Optimistic: show it at once, swap in the server's copy when it answers.
    stickBottom.current = true;
    setMessages((cur) => [...(cur ?? []), temp]);
    setDraft("");
    setUploads([]);
    setError(null);
    const res = await sendMessage(
      conversation.id,
      body || null,
      attachments.map((a) => a.id)
    );
    if (res.ok) {
      const saved = res.data;
      setMessages((cur) =>
        (cur ?? []).map((m) => (m.id === temp.id ? saved : m))
      );
      onActivity();
    } else {
      setMessages((cur) => (cur ?? []).filter((m) => m.id !== temp.id));
      setDraft(body);
      setUploads(
        attachments.map((a, i) => ({
          key: Date.now() + i,
          file: new File([], a.filename),
          progress: 100,
          done: a,
        }))
      );
      setError(res.error);
    }
  }

  async function saveEdit() {
    if (!editing?.body.trim()) return;
    const res = await editMessage(editing.id, editing.body.trim());
    if (!res.ok) return setError(res.error);
    setEditing(null);
    stickBottom.current = false;
    void loadLatest();
  }

  async function remove(m: MessageOut) {
    if (!window.confirm("Supprimer ce message ?")) return;
    const res = await deleteMessage(m.id);
    if (!res.ok) return setError(res.error);
    stickBottom.current = false;
    void loadLatest();
  }

  const title = conversationTitle(conversation);

  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: the whole thread is a file drop zone; the paperclip button is the accessible path
    <section
      className="relative flex h-full min-h-0 flex-col"
      onDragOver={(e) => {
        if (!conversation.can_post) return;
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setDragging(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        if (conversation.can_post)
          void addFiles(Array.from(e.dataTransfer.files));
      }}
    >
      <header className="flex items-center gap-2 border-b px-3 py-2">
        <Button
          variant="ghost"
          size="icon"
          className="md:hidden"
          onClick={onBack}
          aria-label="Retour aux conversations"
        >
          <ChevronLeft />
        </Button>
        <div className="flex min-w-0 flex-1 flex-col">
          <h2 className="truncate font-semibold">{title}</h2>
          <p className="truncate text-xs text-muted-foreground">
            {conversation.kind === "direct"
              ? "Message direct"
              : `${conversation.members_count} membres`}
            {conversation.archived && " · archivée"}
          </p>
        </div>
        {canSeeDeleted && (
          <Button
            variant={showDeleted ? "secondary" : "ghost"}
            size="sm"
            onClick={() => setShowDeleted((v) => !v)}
            title="Afficher le contenu des messages supprimés (admins, hors messages directs)"
          >
            {showDeleted ? <EyeOff /> : <Eye />}
            <span className="hidden sm:inline">Supprimés</span>
          </Button>
        )}
        {conversation.kind === "group" && (
          <Button
            variant="ghost"
            size="icon"
            onClick={onOpenSettings}
            aria-label="Réglages du groupe"
          >
            <Settings2 />
          </Button>
        )}
      </header>

      <div
        ref={scroller}
        className="flex min-h-0 flex-1 flex-col gap-1 overflow-y-auto px-3 py-3"
      >
        {messages === null ? (
          <div className="flex flex-col gap-3">
            <Skeleton className="h-10 w-2/3" />
            <Skeleton className="ml-auto h-10 w-1/2" />
            <Skeleton className="h-10 w-3/5" />
          </div>
        ) : (
          <>
            {hasMore && (
              <Button
                variant="ghost"
                size="sm"
                className="self-center"
                onClick={loadOlder}
                disabled={loadingOlder}
              >
                {loadingOlder ? "Chargement…" : "Messages précédents"}
              </Button>
            )}
            {messages.length === 0 && (
              <p className="m-auto text-sm text-muted-foreground">
                Aucun message pour l’instant.
              </p>
            )}
            {messages.map((m, i) => {
              const prev = messages[i - 1];
              const newDay =
                !prev ||
                !isSameDay(
                  parseServerDate(prev.created_at),
                  parseServerDate(m.created_at)
                );
              const grouped =
                !newDay &&
                prev?.sender?.id === m.sender?.id &&
                parseServerDate(m.created_at).getTime() -
                  parseServerDate(prev.created_at).getTime() <
                  5 * 60_000;
              return (
                <div key={m.id} className="flex flex-col">
                  {newDay && (
                    <p className="my-2 self-center rounded-full bg-muted px-3 py-0.5 text-xs text-muted-foreground first-letter:uppercase">
                      {format(parseServerDate(m.created_at), "EEEE d MMMM", {
                        locale: fr,
                      })}
                    </p>
                  )}
                  <MessageRow
                    message={m}
                    grouped={grouped}
                    mine={m.sender?.id === me.id}
                    canDelete={
                      m.sender?.id === me.id || (viewer.admin && !isDirect)
                    }
                    editing={editing?.id === m.id ? editing.body : null}
                    onEditChange={(body) => setEditing({ id: m.id, body })}
                    onEditStart={() =>
                      setEditing({ id: m.id, body: m.body ?? "" })
                    }
                    onEditCancel={() => setEditing(null)}
                    onEditSave={saveEdit}
                    onDelete={() => remove(m)}
                    onHistory={async () => {
                      const res = await messageRevisions(m.id);
                      if (res.ok) setHistory(res.data);
                      else setError(res.error);
                    }}
                  />
                </div>
              );
            })}
          </>
        )}
      </div>

      {conversation.can_post ? (
        <div className="flex flex-col gap-2 border-t p-3">
          {uploads.length > 0 && (
            <ul className="flex flex-wrap gap-2">
              {uploads.map((u) => (
                <li
                  key={u.key}
                  className="relative flex items-center gap-2 overflow-hidden rounded-md border bg-muted/40 py-1 pr-1 pl-2 text-xs"
                >
                  <FileIcon className="size-3.5" />
                  <span className="max-w-40 truncate">{u.file.name}</span>
                  <span className="text-muted-foreground">
                    {u.done
                      ? formatBytes(u.done.size)
                      : `${Math.round(u.progress)} %`}
                  </span>
                  <button
                    type="button"
                    aria-label={`Retirer ${u.file.name}`}
                    className="rounded p-0.5 hover:bg-muted"
                    onClick={() => dropUpload(u)}
                  >
                    <X className="size-3" />
                  </button>
                  {!u.done && (
                    <span
                      className="absolute bottom-0 left-0 h-0.5 bg-primary transition-all"
                      style={{ width: `${u.progress}%` }}
                    />
                  )}
                </li>
              ))}
            </ul>
          )}
          <div className="flex items-end gap-2">
            <Button
              variant="ghost"
              size="icon"
              aria-label="Joindre un fichier"
              onClick={() => fileInput.current?.click()}
              disabled={uploads.length >= CHAT_ATTACHMENTS_MAX}
            >
              <Paperclip />
            </Button>
            <input
              ref={fileInput}
              type="file"
              multiple
              hidden
              onChange={(e) => {
                // Copied first: clearing the input empties its FileList.
                void addFiles(Array.from(e.target.files ?? []));
                e.target.value = "";
              }}
            />
            <Textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (
                  e.key === "Enter" &&
                  !e.shiftKey &&
                  !e.nativeEvent.isComposing
                ) {
                  e.preventDefault();
                  void send();
                }
              }}
              rows={1}
              maxLength={MESSAGE_MAX}
              placeholder={`Écrire à ${title}…`}
              className="max-h-40 min-h-9 resize-none"
              aria-label="Message"
            />
            <Button
              size="icon"
              onClick={() => void send()}
              aria-label="Envoyer"
              disabled={
                (!draft.trim() && !uploads.some((u) => u.done)) ||
                uploads.some((u) => !u.done)
              }
            >
              <SendHorizontal />
            </Button>
          </div>
          <p className="text-[10px] text-muted-foreground">
            Entrée pour envoyer, Maj + Entrée pour aller à la ligne.
          </p>
          {error && (
            <p role="alert" className="text-xs text-destructive">
              {error}
            </p>
          )}
        </div>
      ) : (
        <p className="flex items-center gap-2 border-t p-3 text-sm text-muted-foreground">
          {conversation.archived ? (
            <>
              <Archive className="size-4" />
              {/* The only way a DM is archived: the other person left. */}
              {conversation.kind === "direct"
                ? "Cette personne a supprimé son compte : discussion en lecture seule."
                : "Discussion archivée : lecture seule."}
            </>
          ) : (
            <>
              <Megaphone className="size-4" /> Canal d’annonces : seuls{" "}
              {conversation.kind === "role"
                ? "les admins"
                : "l’équipe de l’évènement et les admins"}{" "}
              peuvent écrire.
            </>
          )}
        </p>
      )}

      {dragging && (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center rounded-md border-2 border-dashed border-primary bg-primary/10 text-sm font-medium text-primary">
          Déposez vos fichiers ici
        </div>
      )}

      <Dialog
        open={history !== null}
        onOpenChange={(v) => !v && setHistory(null)}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <History className="size-4" /> Versions précédentes
            </DialogTitle>
          </DialogHeader>
          <ol className="flex flex-col gap-3">
            {history?.map((r) => (
              <li key={r.created_at} className="rounded-md border p-2 text-sm">
                <p className="mb-1 text-xs text-muted-foreground">
                  {format(parseServerDate(r.created_at), "d MMM yyyy, HH:mm", {
                    locale: fr,
                  })}
                </p>
                <p className="whitespace-pre-line">{r.body}</p>
              </li>
            ))}
            {history?.length === 0 && (
              <p className="text-sm text-muted-foreground">Aucune version.</p>
            )}
          </ol>
        </DialogContent>
      </Dialog>
    </section>
  );
}

function MessageRow({
  message: m,
  grouped,
  mine,
  canDelete,
  editing,
  onEditChange,
  onEditStart,
  onEditCancel,
  onEditSave,
  onDelete,
  onHistory,
}: {
  message: MessageOut | Pending;
  grouped: boolean;
  mine: boolean;
  canDelete: boolean;
  editing: string | null;
  onEditChange: (body: string) => void;
  onEditStart: () => void;
  onEditCancel: () => void;
  onEditSave: () => void;
  onDelete: () => void;
  onHistory: () => void;
}) {
  const sending = "sending" in m;
  return (
    <div
      className={cn(
        "group -mx-2 flex gap-2 rounded-md px-2 py-0.5 hover:bg-muted/60",
        grouped ? "mt-0" : "mt-2"
      )}
    >
      <div className="w-8 shrink-0">
        {!grouped && (
          <Avatar className="size-8">
            <AvatarFallback className="text-[10px]">
              {m.sender ? initialsOf(m.sender.firstname, m.sender.name) : "?"}
            </AvatarFallback>
          </Avatar>
        )}
      </div>
      <div
        className={cn("flex min-w-0 flex-1 flex-col", sending && "opacity-60")}
      >
        {!grouped && (
          <p className="flex items-baseline gap-2 text-xs">
            <span className="font-medium">
              {m.sender ? fullName(m.sender) : "Utilisateur supprimé"}
            </span>
            <span className="text-muted-foreground">
              {sending
                ? "envoi…"
                : format(parseServerDate(m.created_at), "HH:mm")}
            </span>
          </p>
        )}
        {editing !== null ? (
          <div className="flex flex-col gap-1.5">
            <Textarea
              value={editing}
              aria-label="Modifier le message"
              maxLength={MESSAGE_MAX}
              onChange={(e) => onEditChange(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  onEditSave();
                }
                if (e.key === "Escape") onEditCancel();
              }}
              rows={2}
              autoFocus
            />
            <p className="text-[10px] text-muted-foreground">
              Entrée pour enregistrer, Échap pour annuler.
            </p>
          </div>
        ) : m.deleted && m.body === null ? (
          <p className="text-sm text-muted-foreground italic">
            Message supprimé
          </p>
        ) : (
          <>
            {m.deleted && (
              <p role="alert" className="text-xs font-medium text-destructive">
                Message supprimé, visible par les admins :
              </p>
            )}
            {m.body && (
              <div
                className={cn(
                  m.deleted && "rounded bg-destructive/5 px-2 py-1"
                )}
              >
                <ChatMarkdown text={m.body} />
                {m.edited_at && (
                  <button
                    type="button"
                    onClick={onHistory}
                    className="text-[10px] text-muted-foreground hover:underline"
                  >
                    (modifié)
                  </button>
                )}
              </div>
            )}
            {m.attachments.length > 0 && (
              <div className="mt-1 flex flex-wrap gap-2">
                {m.attachments.map((a) =>
                  a.inline ? (
                    <a
                      key={a.id}
                      href={attachmentUrl(a.id)}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      <UserImage
                        src={attachmentUrl(a.id)}
                        alt={a.filename}
                        className="max-h-48 max-w-64 rounded-md border object-cover"
                      />
                    </a>
                  ) : (
                    <a
                      key={a.id}
                      href={attachmentUrl(a.id)}
                      download={a.filename}
                      className="flex items-center gap-2 rounded-md border px-2 py-1.5 text-xs hover:bg-muted"
                    >
                      <Download className="size-3.5" />
                      <span className="max-w-48 truncate">{a.filename}</span>
                      <span className="text-muted-foreground">
                        {formatBytes(a.size)}
                      </span>
                    </a>
                  )
                )}
              </div>
            )}
          </>
        )}
      </div>
      {!m.deleted && !sending && editing === null && (mine || canDelete) && (
        <div className="flex shrink-0 items-start gap-0.5 opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100">
          {mine && (
            <Button
              variant="ghost"
              size="icon"
              className="size-7"
              aria-label="Modifier le message"
              onClick={onEditStart}
            >
              <Pencil className="size-3.5" />
            </Button>
          )}
          {canDelete && (
            <Button
              variant="ghost"
              size="icon"
              className="size-7 text-destructive hover:text-destructive"
              aria-label="Supprimer le message"
              onClick={onDelete}
            >
              <Trash2 className="size-3.5" />
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
