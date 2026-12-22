"use client";

import { SmilePlus } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { reactionNames } from "@/lib/actions/feed";
import {
  type PostOut,
  REACTION_EMOJIS,
  REACTIONS,
  type ReactionEmoji,
} from "@/lib/types";
import { cn } from "@/lib/utils";

/**
 * Fixed emoji set (#227), as Discord shows them: a chip per emoji used, with
 * its count, mine highlighted, names on hover; a click on a chip adds or
 * removes mine, and the picker offers every emoji.
 */
export function ReactionBar({
  post,
  onToggle,
  disabled,
}: {
  post: PostOut;
  onToggle: (emoji: ReactionEmoji) => void;
  disabled?: boolean;
}) {
  // The API counts by glyph (👍), the URLs take the key (thumbs_up).
  const reactions = REACTION_EMOJIS.flatMap((emoji) => {
    const count = post.reactions[emoji] ?? 0;
    return count > 0
      ? [
          {
            emoji,
            key: REACTIONS[emoji],
            count,
            mine: post.my_reactions.includes(emoji),
          },
        ]
      : [];
  });
  // Names load when a tooltip opens, and again once the count changed.
  const [names, setNames] = useState<Record<string, string>>({});
  async function loadNames(key: string, count: number) {
    const tag = `${key}:${count}`;
    if (names[tag]) return;
    const res = await reactionNames(post.id, key);
    if (!res.ok) return;
    const more = res.data.total - res.data.names.length;
    setNames((cur) => ({
      ...cur,
      [tag]: res.data.names.join(", ") + (more > 0 ? ` et ${more} autres` : ""),
    }));
  }

  return (
    <div className="flex flex-wrap items-center gap-1">
      {reactions.map((r) => (
        <Tooltip
          key={r.emoji}
          onOpenChange={(open) => open && void loadNames(r.key, r.count)}
        >
          <TooltipTrigger asChild>
            <button
              type="button"
              disabled={disabled}
              onClick={() => onToggle(r.emoji)}
              aria-pressed={r.mine}
              className={cn(
                "inline-flex h-7 items-center gap-1 rounded-full border px-2 text-sm transition-colors",
                r.mine
                  ? "border-primary/60 bg-primary/10"
                  : "border-border hover:bg-muted"
              )}
            >
              <span>{r.emoji}</span>
              <span className="text-xs tabular-nums">{r.count}</span>
            </button>
          </TooltipTrigger>
          <TooltipContent>
            {names[`${r.key}:${r.count}`] ?? "Chargement…"}
          </TooltipContent>
        </Tooltip>
      ))}
      {
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="icon"
              className="size-7 rounded-full"
              aria-label="Ajouter une réaction"
              disabled={disabled}
            >
              <SmilePlus className="size-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="flex min-w-0 gap-1 p-1">
            {REACTION_EMOJIS.map((e) => (
              <DropdownMenuItem
                key={e}
                aria-checked={post.my_reactions.includes(e)}
                className={cn(
                  "justify-center px-2 text-lg",
                  post.my_reactions.includes(e) && "bg-primary/10"
                )}
                onSelect={() => onToggle(e)}
              >
                {e}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      }
    </div>
  );
}
