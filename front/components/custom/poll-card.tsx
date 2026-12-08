"use client";

import { format, formatDistanceToNow } from "date-fns";
import { fr } from "date-fns/locale";
import {
  EllipsisVertical,
  EyeOff,
  Lock,
  Pencil,
  Trash2,
  Users,
  UserX,
  Vote,
} from "lucide-react";
import { useState, useTransition } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { useRealtime } from "@/hooks/use-realtime";
import { mockGetPoll, mockVote } from "@/lib/mock/polls";
import { fullName, labelOf } from "@/lib/roles";
import type { PollMode, PollOut } from "@/lib/types";
import { cn } from "@/lib/utils";

// The UI never calls a `hidden` poll "anonyme": its choices are stored with
// the voter, only masked in the app. Keep the promise honest.
export const modeInfo: Record<
  PollMode,
  { label: string; icon: typeof Users; text: string }
> = {
  public: {
    label: "Public",
    icon: Users,
    text: "Les votes sont nominatifs : chacun peut voir qui a choisi quoi.",
  },
  hidden: {
    label: "Votes masqués",
    icon: EyeOff,
    text: "Seuls les totaux sont affichés dans l’application, même aux admins. Votre choix reste enregistré à votre nom pour que vous puissiez le modifier.",
  },
  anonymous: {
    label: "Anonyme",
    icon: UserX,
    text: "Votre participation et votre choix sont enregistrés séparément : personne ne peut savoir ce que vous avez voté. Le vote est définitif et les résultats sont publiés à la clôture.",
  },
};

export function PollCard({
  initial,
  highlighted,
  canManage,
  onEdit,
  onClose,
  onDelete,
}: {
  initial: PollOut;
  highlighted?: boolean;
  /** Creator, staff, communication, admin. */
  canManage: boolean;
  onEdit: (poll: PollOut) => void;
  onClose: (poll: PollOut) => void;
  onDelete: (poll: PollOut) => void;
}) {
  const me = useAuth();
  const viewer = { id: me.id, privileged: canManage };
  const [poll, setPoll] = useState(initial);
  const [choice, setChoice] = useState<number[]>(initial.my_votes ?? []);
  const [changing, setChanging] = useState(false);
  const [confirmFinal, setConfirmFinal] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  const closed = poll.closed_at !== null;
  const anonymous = poll.mode === "anonymous";
  const canVote = !closed && (!poll.has_voted || (changing && !anonymous));
  const single = poll.max_choices === 1;
  const total = poll.options.reduce((s, o) => s + (o.count ?? 0), 0);
  const Mode = modeInfo[poll.mode];

  // `poll.updated` is only an invalidation: refetch and let the rules apply.
  // Anonymous polls publish nothing per vote, only `poll.closed`.
  useRealtime(
    ["poll"],
    (e) => {
      if ((e.data as { id?: number })?.id !== poll.id) return;
      startTransition(async () => {
        const fresh = await mockGetPoll(poll.id, viewer);
        if (fresh) setPoll(fresh);
      });
    },
    () =>
      startTransition(async () => {
        const fresh = await mockGetPoll(poll.id, viewer);
        if (fresh) setPoll(fresh);
      })
  );

  function toggle(id: number, on: boolean) {
    setError(null);
    setChoice((cur) => {
      if (single) return on ? [id] : [];
      if (!on) return cur.filter((x) => x !== id);
      return cur.length >= poll.max_choices ? cur : [...cur, id];
    });
  }

  function submit() {
    setConfirmFinal(false);
    startTransition(async () => {
      const res = await mockVote(poll.id, choice, viewer);
      if (!res.ok) {
        setError(res.error);
        return;
      }
      setPoll(res.poll);
      setChanging(false);
    });
  }

  return (
    <article
      id={`poll-${poll.id}`}
      className={cn(
        "flex scroll-mt-24 flex-col gap-4 rounded-lg border bg-card p-4 md:p-5",
        highlighted && "ring-2 ring-primary"
      )}
    >
      <header className="flex items-start gap-3">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
          <Vote className="size-5" />
        </span>
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <h2 className="font-semibold">{poll.question}</h2>
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
            <Tooltip>
              <TooltipTrigger asChild>
                <span className="inline-flex cursor-help items-center gap-1 rounded-full border px-2 py-0.5 font-medium">
                  <Mode.icon className="size-3" />
                  {Mode.label}
                </span>
              </TooltipTrigger>
              <TooltipContent className="max-w-xs">{Mode.text}</TooltipContent>
            </Tooltip>
            <span>
              par{" "}
              {poll.creator ? fullName(poll.creator) : "Utilisateur supprimé"}
            </span>
            {poll.audience === "roles" && (
              <span>· {poll.audience_roles.map(labelOf).join(", ")}</span>
            )}
            <span>
              ·{" "}
              {closed
                ? `clos le ${format(new Date(poll.closed_at as string), "d MMM yyyy", { locale: fr })}`
                : poll.closes_at
                  ? `clôture ${formatDistanceToNow(new Date(poll.closes_at), { addSuffix: true, locale: fr })}`
                  : "sans date de clôture"}
            </span>
          </p>
        </div>
        {canManage && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                className="size-8"
                aria-label="Gérer le sondage"
              >
                <EllipsisVertical />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem
                disabled={poll.locked || closed}
                onSelect={() => onEdit(poll)}
              >
                <Pencil />
                {poll.locked
                  ? "Modification impossible (déjà des votes)"
                  : "Modifier"}
              </DropdownMenuItem>
              {!closed && (
                <DropdownMenuItem onSelect={() => onClose(poll)}>
                  <Lock />
                  Clore maintenant
                </DropdownMenuItem>
              )}
              <DropdownMenuSeparator />
              <DropdownMenuItem
                className="text-destructive focus:text-destructive"
                onSelect={() => onDelete(poll)}
              >
                <Trash2 />
                Supprimer
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </header>

      {poll.description && (
        <p className="text-sm text-muted-foreground">{poll.description}</p>
      )}

      {canVote ? (
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-xs text-muted-foreground">
            {single
              ? "Une seule réponse."
              : `Jusqu’à ${poll.max_choices} réponses (${choice.length}/${poll.max_choices}).`}
          </legend>
          {poll.options.map((o) => {
            const checked = choice.includes(o.id);
            const full =
              !single && !checked && choice.length >= poll.max_choices;
            return (
              <label
                key={o.id}
                htmlFor={`poll-${poll.id}-option-${o.id}`}
                className={cn(
                  "flex cursor-pointer items-center gap-3 rounded-md border px-3 py-2 text-sm transition-colors",
                  checked ? "border-primary bg-primary/5" : "hover:bg-muted",
                  full && "cursor-not-allowed opacity-50"
                )}
              >
                {single ? (
                  <input
                    id={`poll-${poll.id}-option-${o.id}`}
                    type="radio"
                    name={`poll-${poll.id}`}
                    checked={checked}
                    onChange={() => toggle(o.id, true)}
                    className="size-4 accent-[var(--primary)]"
                  />
                ) : (
                  <Checkbox
                    id={`poll-${poll.id}-option-${o.id}`}
                    checked={checked}
                    disabled={full}
                    onCheckedChange={(v) => toggle(o.id, v === true)}
                  />
                )}
                {o.label}
              </label>
            );
          })}
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <Button
              onClick={() => (anonymous ? setConfirmFinal(true) : submit())}
              disabled={choice.length === 0 || pending}
            >
              {pending ? "Envoi…" : changing ? "Modifier mon vote" : "Voter"}
            </Button>
            {changing && (
              <Button
                variant="ghost"
                onClick={() => {
                  setChanging(false);
                  setChoice(poll.my_votes ?? []);
                }}
              >
                Annuler
              </Button>
            )}
          </div>
        </fieldset>
      ) : (
        <Results poll={poll} total={total} />
      )}

      <footer className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
        <span>
          {poll.participation_count} participant
          {poll.participation_count > 1 ? "s" : ""}
        </span>
        {poll.has_voted && (
          <span className="font-medium text-primary">✓ Vous avez voté</span>
        )}
        {poll.has_voted && !closed && !anonymous && !changing && (
          <Button
            variant="link"
            size="sm"
            className="h-auto p-0 text-xs"
            onClick={() => setChanging(true)}
          >
            Changer mon vote
          </Button>
        )}
        {!poll.results_visible && !poll.too_few_voters && (
          <span>
            ·{" "}
            {anonymous || poll.results_visibility === "after_close"
              ? "Résultats publiés à la clôture"
              : "Résultats visibles après votre vote"}
          </span>
        )}
      </footer>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}

      <AlertDialog open={confirmFinal} onOpenChange={setConfirmFinal}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Confirmer votre vote ?</AlertDialogTitle>
            <AlertDialogDescription>
              Ce sondage est anonyme : votre choix n’est relié à votre compte
              nulle part, il ne pourra donc pas être modifié.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Revenir</AlertDialogCancel>
            <AlertDialogAction onClick={submit}>
              Voter définitivement
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </article>
  );
}

function Results({ poll, total }: { poll: PollOut; total: number }) {
  if (poll.too_few_voters) {
    return (
      <p className="rounded-md bg-muted px-3 py-2 text-sm text-muted-foreground">
        Trop peu de votants pour publier les résultats sans risquer de révéler
        un vote.
      </p>
    );
  }
  return (
    <ul className="flex flex-col gap-2">
      {poll.options.map((o) => {
        const mine = poll.my_votes?.includes(o.id);
        const pct =
          o.count !== null && total > 0
            ? Math.round((o.count / total) * 100)
            : 0;
        return (
          <li key={o.id} className="flex flex-col gap-1">
            <div className="flex items-center justify-between gap-2 text-sm">
              <span className={cn(mine && "font-medium")}>
                {o.label}
                {mine && (
                  <span className="ml-1 text-xs text-primary">
                    (votre choix)
                  </span>
                )}
              </span>
              {o.count !== null && (
                <span className="text-xs text-muted-foreground tabular-nums">
                  {o.count} · {pct} %
                </span>
              )}
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-muted">
              <div
                className={cn(
                  "h-full rounded-full transition-all",
                  mine ? "bg-primary" : "bg-primary/50",
                  o.count === null && "w-0"
                )}
                style={o.count !== null ? { width: `${pct}%` } : undefined}
              />
            </div>
            {o.voters && o.voters.length > 0 && (
              <p className="text-xs text-muted-foreground">
                {o.voters.map(fullName).join(", ")}
              </p>
            )}
          </li>
        );
      })}
    </ul>
  );
}
