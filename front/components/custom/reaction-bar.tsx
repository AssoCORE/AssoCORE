"use client";

import { SmilePlus } from "lucide-react";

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
import { type PostOut, REACTION_EMOJIS, type ReactionEmoji } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Fixed emoji set (#227): counts, my own highlighted, names on hover. */
export function ReactionBar({
  reactions,
  onToggle,
  disabled,
}: {
  reactions: PostOut["reactions"];
  onToggle: (emoji: ReactionEmoji) => void;
  disabled?: boolean;
}) {
  const unused = REACTION_EMOJIS.filter(
    (e) => !reactions.some((r) => r.emoji === e)
  );

  return (
    <div className="flex flex-wrap items-center gap-1">
      {reactions.map((r) => (
        <Tooltip key={r.emoji}>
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
          <TooltipContent>{r.names.join(", ")}</TooltipContent>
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
