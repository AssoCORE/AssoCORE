"use client";

import { format, formatDistanceToNow } from "date-fns";
import { fr } from "date-fns/locale";
import {
  Calendar,
  ChevronRight,
  Mail,
  MessageCircle,
  Pin,
  Users,
  Vote,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { CommentsPanel } from "@/components/custom/comments-panel";
import { Markdown } from "@/components/custom/markdown";
import { PostMenu } from "@/components/custom/post-menu";
import { ReactionBar } from "@/components/custom/reaction-bar";
import { UserImage } from "@/components/custom/user-image";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { fullName, initialsOf, labelOf } from "@/lib/roles";
import type { FeedPost, PostOut, ReactionEmoji } from "@/lib/types";

const imageUrl = (id: number) => `/api/media/feed/image/${id}`;

import { cn } from "@/lib/utils";

const kindVerb: Record<PostOut["kind"], string> = {
  post: "",
  event: "a créé un évènement",
  poll: "a ouvert un sondage",
  newsletter: "a envoyé la newsletter",
};

export function PostCard({
  post,
  canEdit,
  canModerate,
  onReact,
  onEdit,
  onTogglePin,
  onDelete,
}: {
  post: FeedPost;
  canEdit: boolean;
  canModerate: boolean;
  onReact: (emoji: ReactionEmoji) => void;
  onEdit: () => void;
  onTogglePin: () => void;
  onDelete: () => void;
}) {
  const [showComments, setShowComments] = useState(false);
  const [commentCount, setCommentCount] = useState(post.comment_count);
  const [zoomed, setZoomed] = useState<number | null>(null);
  const author = post.author ? fullName(post.author) : "Utilisateur supprimé";

  return (
    <article
      className={cn(
        "flex flex-col gap-3 rounded-lg border p-4",
        post.pinned && "border-primary/40 bg-primary/5"
      )}
    >
      <header className="flex items-start gap-3">
        <Avatar className="size-9">
          <AvatarFallback className="bg-primary text-xs font-semibold text-primary-foreground">
            {post.author
              ? initialsOf(post.author.firstname, post.author.name)
              : "?"}
          </AvatarFallback>
        </Avatar>
        <div className="flex min-w-0 flex-1 flex-col">
          <p className="text-sm">
            <span className="font-medium">{author}</span>{" "}
            <span className="text-muted-foreground">{kindVerb[post.kind]}</span>
          </p>
          <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
            <time dateTime={post.created_at}>
              {formatDistanceToNow(new Date(post.created_at), {
                addSuffix: true,
                locale: fr,
              })}
            </time>
            {post.edited_at && <span>· modifié</span>}
            {post.audience === "roles" && (
              <span className="inline-flex items-center gap-1">
                · <Users className="size-3" />
                {post.audience_roles.map(labelOf).join(", ")}
              </span>
            )}
          </p>
        </div>
        {post.pinned && (
          <span className="flex items-center gap-1 text-xs font-medium text-primary">
            <Pin className="size-3.5" />
            Épinglé
          </span>
        )}
        <PostMenu
          canEdit={canEdit && post.kind === "post"}
          canModerate={canModerate}
          pinned={post.pinned}
          onEdit={onEdit}
          onTogglePin={onTogglePin}
          onDelete={onDelete}
        />
      </header>

      {post.title && <h3 className="font-semibold">{post.title}</h3>}
      {post.body_md && <Markdown>{post.body_md}</Markdown>}

      {post.event && (
        <AutoCard
          href={`/event/${post.event.id}`}
          icon={<Calendar className="size-5" />}
          title={post.event.title}
          subtitle={format(
            new Date(post.event.start_date),
            "EEEE d MMMM, HH:mm",
            {
              locale: fr,
            }
          )}
        />
      )}
      {post.poll && (
        <AutoCard
          href={`/poll?open=${post.poll.id}`}
          icon={<Vote className="size-5" />}
          title={post.poll.question}
          subtitle={
            post.poll.closes_at
              ? `Clôture ${formatDistanceToNow(new Date(post.poll.closes_at), { addSuffix: true, locale: fr })}`
              : "Sans date de clôture"
          }
        />
      )}
      {post.newsletter_id && (
        <AutoCard
          href={`/newsletter/${post.newsletter_id}`}
          icon={<Mail className="size-5" />}
          title="Newsletter"
          subtitle="Lire la newsletter"
        />
      )}

      {post.images.length > 0 && (
        <div
          className={cn(
            "grid gap-1.5 overflow-hidden rounded-md",
            post.images.length === 1
              ? "grid-cols-1"
              : "grid-cols-2 sm:grid-cols-3"
          )}
        >
          {post.images.map((img, i) => (
            <button
              key={img.id}
              type="button"
              onClick={() => setZoomed(i)}
              className="overflow-hidden rounded-md focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            >
              <UserImage
                src={imageUrl(img.id)}
                alt={img.filename}
                className="aspect-video w-full object-cover transition-transform hover:scale-105"
              />
            </button>
          ))}
        </div>
      )}

      <footer className="flex flex-wrap items-center justify-between gap-2">
        <ReactionBar post={post} onToggle={onReact} />
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setShowComments((v) => !v)}
          aria-expanded={showComments}
        >
          <MessageCircle />
          {commentCount > 0
            ? `${commentCount} commentaire${commentCount > 1 ? "s" : ""}`
            : "Commenter"}
        </Button>
      </footer>

      {showComments && (
        <CommentsPanel
          postId={post.id}
          enabled={post.comments_enabled}
          canModerate={canModerate}
          onCountChange={(d) => setCommentCount((c) => c + d)}
        />
      )}

      <Dialog
        open={zoomed !== null}
        onOpenChange={(v) => !v && setZoomed(null)}
      >
        <DialogContent className="max-w-3xl p-2 sm:max-w-3xl">
          <DialogTitle className="sr-only">
            {zoomed !== null ? post.images[zoomed]?.filename : "Image"}
          </DialogTitle>
          {zoomed !== null && (
            <UserImage
              src={post.images[zoomed] ? imageUrl(post.images[zoomed].id) : ""}
              alt={post.images[zoomed]?.filename ?? ""}
              className="max-h-[80vh] w-full rounded object-contain"
            />
          )}
        </DialogContent>
      </Dialog>
    </article>
  );
}

function AutoCard({
  href,
  icon,
  title,
  subtitle,
}: {
  href: string;
  icon: React.ReactNode;
  title: string;
  subtitle: string;
}) {
  return (
    <Link
      href={href}
      className="flex items-center gap-3 rounded-md border bg-muted/40 p-3 transition-colors hover:bg-muted"
    >
      <span className="flex size-10 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
        {icon}
      </span>
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="truncate text-sm font-medium">{title}</span>
        <span className="truncate text-xs text-muted-foreground first-letter:uppercase">
          {subtitle}
        </span>
      </span>
      <ChevronRight className="size-4 text-muted-foreground" />
    </Link>
  );
}
