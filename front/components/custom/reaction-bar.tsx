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

/** Fixed emoji set (#227): counts, my own highlighted, names on hover. */
export function ReactionBar({
  post,
  onToggle,
  disabled,
}: {
  post: PostOut;
  onToggle: (emoji: ReactionEmoji) => void;
  disabled?: boolean;
}) {
  const reactions = REACTION_EMOJIS.flatMap((emoji) => {
    const key = REACTIONS[emoji];
    const count = post.reactions[key] ?? 0;
    return count > 0
      ? [{ emoji, key, count, mine: post.my_reactions.includes(key) }]
      : [];
  });
  const unused = REACTION_EMOJIS.filter(
    (e) => !reactions.some((r) => r.emoji === e)
  );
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
      {unused.length > 0 && (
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
            {unused.map((e) => (
              <DropdownMenuItem
                key={e}
                className="justify-center px-2 text-lg"
                onSelect={() => onToggle(e)}
              >
                {e}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  );
}
