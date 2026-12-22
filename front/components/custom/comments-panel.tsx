"use client";

import { formatDistanceToNow } from "date-fns";
import { fr } from "date-fns/locale";
import { History, MessageSquareOff, Pencil, Trash2 } from "lucide-react";
import { useEffect, useState, useTransition } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { LinkifiedText } from "@/components/custom/linkified-text";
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
import {
  addComment,
  commentRevisions,
  deleteComment,
  editComment,
  listComments,
} from "@/lib/actions/feed";
import { fullName, initialsOf } from "@/lib/roles";
import type { CommentOut, RevisionOut } from "@/lib/types";

export const COMMENT_MAX = 2000;

const ago = (iso: string) =>
  formatDistanceToNow(new Date(iso), { addSuffix: true, locale: fr });

/**
 * Flat comments under a post (#228). Same rules as F6 messages: edits keep
 * revisions anyone can open, deletion leaves "commentaire supprimé" whose text
 * only moderators (admin, communication) still see until the purge.
 */
export function CommentsPanel({
  postId,
  enabled,
  canModerate,
  onCountChange,
}: {
  postId: number;
  enabled: boolean;
  canModerate: boolean;
  onCountChange: (delta: number) => void;
}) {
  const me = useAuth();
  const [comments, setComments] = useState<CommentOut[] | null>(null);
  const [draft, setDraft] = useState("");
  const [editing, setEditing] = useState<{ id: number; body: string } | null>(
    null
  );
  const [history, setHistory] = useState<RevisionOut[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  useEffect(() => {
    let live = true;
    listComments(postId).then((res) => {
      if (!live) return;
      if (res.ok) setComments(res.data);
      else {
        setComments([]);
        setError(res.error);
      }
    });
    return () => {
      live = false;
    };
  }, [postId]);

  function post() {
    const body = draft.trim();
    if (!body) return;
    startTransition(async () => {
      const res = await addComment(postId, body);
      if (!res.ok) return setError(res.error);
      setError(null);
      const created = res.data;
      setComments((c) => [...(c ?? []), created]);
      setDraft("");
      onCountChange(1);
    });
  }

  function saveEdit() {
    if (!editing) return;
    const { id, body } = editing;
    startTransition(async () => {
      const res = await editComment(id, body.trim());
      if (!res.ok) return setError(res.error);
      setError(null);
      const saved = res.data;
      setComments((c) => (c ?? []).map((x) => (x.id === id ? saved : x)));
      setEditing(null);
    });
  }

  function remove(comment: CommentOut) {
    if (!window.confirm("Supprimer ce commentaire ?")) return;
    startTransition(async () => {
      const res = await deleteComment(comment.id);
      if (!res.ok) return setError(res.error);
      setError(null);
      setComments((c) =>
        (c ?? []).map((x) =>
          x.id === comment.id
            ? { ...x, deleted: true, body: canModerate ? x.body : null }
            : x
        )
      );
      onCountChange(-1);
    });
  }

  async function openHistory(id: number) {
    const res = await commentRevisions(id);
    if (res.ok) setHistory(res.data);
    else setError(res.error);
  }

  return (
    <div className="flex flex-col gap-3 border-t border-border pt-3">
      {comments === null ? (
        <Skeleton className="h-12 w-full" />
      ) : comments.length === 0 ? (
        <p className="text-xs text-muted-foreground">Aucun commentaire.</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {comments.map((c) => {
            const mine = c.author?.id === me.id;
            const deleted = c.deleted;
            return (
              <li key={c.id} className="group flex gap-2">
                <Avatar className="size-7">
                  <AvatarFallback className="text-[10px]">
                    {c.author
                      ? initialsOf(c.author.firstname, c.author.name)
                      : "?"}
                  </AvatarFallback>
                </Avatar>
                <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <div className="flex flex-wrap items-baseline gap-x-2 text-xs">
                    <span className="font-medium">
                      {c.author ? fullName(c.author) : "Utilisateur supprimé"}
                    </span>
                    <span className="text-muted-foreground">
                      {ago(c.created_at)}
                    </span>
                    {c.edited_at && !deleted && (
                      <button
                        type="button"
                        className="text-muted-foreground underline-offset-2 hover:underline"
                        onClick={() => openHistory(c.id)}
                      >
                        modifié
                      </button>
                    )}
                  </div>

                  {editing?.id === c.id ? (
                    <div className="flex flex-col gap-1.5">
                      <Textarea
                        value={editing.body}
                        aria-label="Modifier le commentaire"
                        maxLength={COMMENT_MAX}
                        onChange={(e) =>
                          setEditing({ id: c.id, body: e.target.value })
                        }
                        rows={2}
                      />
                      <div className="flex gap-1">
                        <Button
                          size="sm"
                          onClick={saveEdit}
                          disabled={!editing.body.trim() || pending}
                        >
                          Enregistrer
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => setEditing(null)}
                        >
                          Annuler
                        </Button>
                      </div>
                    </div>
                  ) : deleted ? (
                    <p className="text-sm text-muted-foreground italic">
                      Commentaire supprimé
                      {canModerate && c.body && (
                        <span className="mt-0.5 block rounded bg-muted px-2 py-1 not-italic">
                          <span className="text-xs font-medium">
                            Visible par la modération :{" "}
                          </span>
                          {c.body}
                        </span>
                      )}
                    </p>
                  ) : (
                    <p className="text-sm whitespace-pre-line break-words">
                      <LinkifiedText text={c.body ?? ""} />
                    </p>
                  )}
                </div>

                {!deleted && editing?.id !== c.id && (mine || canModerate) && (
                  <div className="flex shrink-0 gap-0.5 opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100">
                    {mine && (
                      <Button
                        variant="ghost"
                        size="icon"
                        className="size-7"
                        aria-label="Modifier le commentaire"
                        onClick={() =>
                          setEditing({ id: c.id, body: c.body ?? "" })
                        }
                      >
                        <Pencil className="size-3.5" />
                      </Button>
                    )}
                    <Button
                      variant="ghost"
                      size="icon"
                      className="size-7 text-destructive hover:text-destructive"
                      aria-label="Supprimer le commentaire"
                      onClick={() => remove(c)}
                    >
                      <Trash2 className="size-3.5" />
                    </Button>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {error && (
        <p role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
      {enabled ? (
        <div className="flex flex-col gap-1.5">
          <Textarea
            value={draft}
            maxLength={COMMENT_MAX}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Écrire un commentaire…"
            aria-label="Commentaire"
            rows={2}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) post();
            }}
          />
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs text-muted-foreground tabular-nums">
              {draft.length}/{COMMENT_MAX}
            </span>
            <Button
              size="sm"
              onClick={post}
              disabled={!draft.trim() || pending}
            >
              Commenter
            </Button>
          </div>
        </div>
      ) : (
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <MessageSquareOff className="size-3.5" />
          Les commentaires sont fermés sur cette publication.
        </p>
      )}

      <Dialog
        open={history !== null}
        onOpenChange={(v) => !v && setHistory(null)}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <History className="size-4" />
              Versions précédentes
            </DialogTitle>
          </DialogHeader>
          {history?.length === 0 ? (
            <p className="text-sm text-muted-foreground">Aucune version.</p>
          ) : (
            <ol className="flex flex-col gap-3">
              {history?.map((r) => (
                <li
                  key={r.created_at}
                  className="rounded-md border p-2 text-sm"
                >
                  <p className="mb-1 text-xs text-muted-foreground">
                    {ago(r.created_at)}
                  </p>
                  <p className="whitespace-pre-line">{r.body}</p>
                </li>
              ))}
            </ol>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
