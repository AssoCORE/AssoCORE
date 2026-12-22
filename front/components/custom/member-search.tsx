"use client";

import { Search } from "lucide-react";
import { useEffect, useId, useState } from "react";

import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Input } from "@/components/ui/input";
import { searchDirectory } from "@/lib/actions";
import { fullName, initialsOf } from "@/lib/roles";
import type { MemberCard } from "@/lib/types";

/**
 * Search-as-you-type over the member directory, for pickers (event staff,
 * conversation members). Members listed in `exclude` aren't offered.
 */
export function MemberSearch({
  onPick,
  exclude = [],
  placeholder = "Rechercher un membre…",
  disabled,
}: {
  onPick: (member: MemberCard) => void;
  exclude?: number[];
  placeholder?: string;
  disabled?: boolean;
}) {
  const listId = useId();
  const [q, setQ] = useState("");
  const [results, setResults] = useState<MemberCard[]>([]);

  useEffect(() => {
    let live = true;
    const term = q.trim();
    const t = setTimeout(async () => {
      // An empty query would list the whole directory: offer nothing instead.
      const res = term ? await searchDirectory(term) : null;
      if (live) setResults(res?.ok ? res.data.items : []);
    }, 200);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [q]);

  const offered = results.filter((m) => !exclude.includes(m.id));

  return (
    <div className="relative">
      <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
      <Input
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder={placeholder}
        aria-label={placeholder}
        className="pl-8"
        disabled={disabled}
        aria-controls={listId}
        aria-expanded={offered.length > 0}
        role="combobox"
      />
      {q.trim() && (
        <ul
          id={listId}
          className="absolute z-20 mt-1 max-h-60 w-full overflow-y-auto rounded-md border bg-popover p-1 shadow-md"
        >
          {offered.length === 0 ? (
            <li className="px-2 py-1.5 text-sm text-muted-foreground">
              Aucun membre trouvé.
            </li>
          ) : (
            offered.map((m) => (
              <li key={m.id}>
                <button
                  type="button"
                  className="flex w-full items-center gap-2 rounded-sm px-2 py-1.5 text-left text-sm hover:bg-accent focus:bg-accent focus:outline-none"
                  onClick={() => {
                    onPick(m);
                    setQ("");
                  }}
                >
                  <Avatar className="size-6">
                    <AvatarFallback className="text-[10px]">
                      {initialsOf(m.firstname, m.name)}
                    </AvatarFallback>
                  </Avatar>
                  <span className="flex-1 truncate">{fullName(m)}</span>
                  <span className="text-xs text-muted-foreground">
                    @{m.username}
                  </span>
                </button>
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}
