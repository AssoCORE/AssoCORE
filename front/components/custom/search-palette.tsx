"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import { Calendar, FileText, Folder, User } from "lucide-react";
import { useRouter } from "next/navigation";
import { type ComponentType, useEffect, useRef, useState } from "react";

import type { SearchResults } from "@/app/api/search/route";
import { useAuth } from "@/components/auth/AuthProvider";
import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { isAdmin } from "@/lib/roles";

export type PaletteLink = {
  label: string;
  href: string;
  icon: ComponentType<{ className?: string }>;
};

const MIN_CHARS = 2;
const DEBOUNCE_MS = 250;

const fold = (s: string) =>
  s
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();

/**
 * Global search (#98), opened with Ctrl+/ or ⌘+/. Pages are filtered locally
 * from the sidebar's own (already role-filtered) items; events, files and
 * members (the directory) come from /api/search. Nothing is remembered: no recent
 * searches, not even in localStorage.
 */
export function SearchPalette({
  open,
  onOpenChange,
  pages,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  pages: PaletteLink[];
}) {
  const router = useRouter();
  // Only admins have a page per member; for everyone else a hit just says who is who.
  const admin = isAdmin(useAuth());
  const [q, setQ] = useState("");
  const [results, setResults] = useState<SearchResults | null>(null);
  const [loading, setLoading] = useState(false);
  const inflight = useRef<AbortController | null>(null);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "/" && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        onOpenChange(!open);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onOpenChange]);

  // Debounced fetch; a newer query aborts the one in flight.
  useEffect(() => {
    const term = q.trim();
    inflight.current?.abort();
    if (term.length < MIN_CHARS) return;
    const controller = new AbortController();
    inflight.current = controller;
    const timer = setTimeout(async () => {
      setLoading(true);
      try {
        const res = await fetch(
          `/api/search?${new URLSearchParams({ q: term })}`,
          {
            signal: controller.signal,
          }
        );
        if (res.ok) setResults(await res.json());
        else
          setResults({
            events: { ok: false },
            files: { ok: false },
            members: { ok: false },
          });
      } catch {
        // Aborted by a newer query: nothing to show.
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [q]);

  function go(href: string) {
    onOpenChange(false);
    setQ("");
    setResults(null);
    router.push(href);
  }

  const term = q.trim();
  const ready = term.length >= MIN_CHARS;
  const matchedPages = term
    ? pages.filter((p) => fold(p.label).includes(fold(term)))
    : pages;

  return (
    <CommandDialog
      open={open}
      onOpenChange={(v) => {
        onOpenChange(v);
        if (!v) {
          setQ("");
          setResults(null);
        }
      }}
      title="Recherche"
      description="Pages, évènements, fichiers et membres"
      commandProps={{ shouldFilter: false }}
    >
      <CommandInput
        value={q}
        onValueChange={setQ}
        placeholder="Rechercher une page, un évènement, un fichier…"
      />
      <CommandList>
        <CommandEmpty>
          {ready && loading
            ? "Recherche…"
            : ready
              ? "Aucun résultat."
              : "Tapez au moins 2 caractères."}
        </CommandEmpty>

        {matchedPages.length > 0 && (
          <CommandGroup heading="Pages">
            {matchedPages.map((p) => (
              <CommandItem
                key={p.href}
                value={`page:${p.href}`}
                onSelect={() => go(p.href)}
              >
                <p.icon />
                {p.label}
              </CommandItem>
            ))}
          </CommandGroup>
        )}

        {ready && results && (
          <>
            <ResultGroup heading="Évènements" section={results.events}>
              {(e) => (
                <CommandItem
                  key={e.id}
                  value={`event:${e.id}`}
                  onSelect={() => go(`/event/${e.id}`)}
                >
                  <Calendar />
                  <span className="flex-1 truncate">{e.title}</span>
                  <span className="text-xs text-muted-foreground">
                    {format(new Date(e.start_date), "d MMM yyyy", {
                      locale: fr,
                    })}
                  </span>
                </CommandItem>
              )}
            </ResultGroup>
            <ResultGroup heading="Mes fichiers" section={results.files}>
              {(f) => {
                const dir = f.is_dir
                  ? f.path
                  : f.path.split("/").slice(0, -1).join("/");
                return (
                  <CommandItem
                    key={f.path}
                    value={`file:${f.path}`}
                    onSelect={() =>
                      go(
                        `/file?${new URLSearchParams({ path: dir.replace(/^\/+|\/+$/g, "") })}`
                      )
                    }
                  >
                    {f.is_dir ? <Folder /> : <FileText />}
                    <span className="flex-1 truncate">{f.name}</span>
                  </CommandItem>
                );
              }}
            </ResultGroup>
            <ResultGroup heading="Membres" section={results.members}>
              {(m) => (
                <CommandItem
                  key={m.id}
                  value={`member:${m.id}`}
                  onSelect={admin ? () => go(`/adminUser/${m.id}`) : undefined}
                >
                  <User />
                  <span className="flex-1 truncate">
                    {m.firstname} {m.name}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    @{m.username}
                  </span>
                </CommandItem>
              )}
            </ResultGroup>
          </>
        )}
      </CommandList>
    </CommandDialog>
  );
}

function ResultGroup<T>({
  heading,
  section,
  children,
}: {
  heading: string;
  section: { ok: true; items: T[] } | { ok: false };
  children: (item: T) => React.ReactNode;
}) {
  if (section.ok && section.items.length === 0) return null;
  return (
    <CommandGroup heading={heading}>
      {section.ok ? (
        section.items.map(children)
      ) : (
        <p className="px-2 py-1.5 text-xs text-destructive">
          Recherche indisponible pour cette section.
        </p>
      )}
    </CommandGroup>
  );
}
