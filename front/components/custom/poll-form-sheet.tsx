"use client";

import { Plus, TriangleAlert, X } from "lucide-react";
import { useId, useState } from "react";

import { DateTimeInput } from "@/components/custom/date-time-input";
import { modeInfo } from "@/components/custom/poll-card";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import {
  labelOf,
  ROLE_ADMIN,
  ROLE_COMMUNICATION,
  ROLE_MEMBER,
  ROLE_STAFF,
  ROLE_TREASURER,
  roleToneClass,
} from "@/lib/roles";
import type {
  PollCreate,
  PollMode,
  PollOut,
  PollResultsVisibility,
} from "@/lib/types";
import { cn } from "@/lib/utils";

const OPTIONS_MIN = 2;
const OPTIONS_MAX = 20;
const audienceRoles = [
  ROLE_MEMBER,
  ROLE_STAFF,
  ROLE_TREASURER,
  ROLE_COMMUNICATION,
  ROLE_ADMIN,
];

const visibilityLabel: Record<PollResultsVisibility, string> = {
  always: "Toujours",
  after_vote: "Après avoir voté",
  after_close: "À la clôture",
};

/** The date picker wants "YYYY-MM-DDTHH:mm" in local time. */
function toLocalInput(iso: string | null) {
  if (!iso) return "";
  const d = new Date(iso);
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 16);
}

export function PollFormSheet({
  open,
  onOpenChange,
  poll,
  onSubmit,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  poll?: PollOut;
  /** Resolves to an error to show, or null once saved. */
  onSubmit: (body: PollCreate) => Promise<string | null>;
}) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-full gap-0 overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>
            {poll ? "Modifier le sondage" : "Nouveau sondage"}
          </SheetTitle>
          <SheetDescription>
            Modifiable jusqu’au premier vote. L’audience reçoit une
            notification.
          </SheetDescription>
        </SheetHeader>
        {open && (
          <PollForm
            poll={poll}
            onSubmit={onSubmit}
            onCancel={() => onOpenChange(false)}
          />
        )}
      </SheetContent>
    </Sheet>
  );
}

function PollForm({
  poll,
  onSubmit,
  onCancel,
}: {
  poll?: PollOut;
  /** Resolves to an error to show, or null once saved. */
  onSubmit: (body: PollCreate) => Promise<string | null>;
  onCancel: () => void;
}) {
  const ids = { q: useId(), d: useId(), max: useId(), close: useId() };
  const [question, setQuestion] = useState(poll?.question ?? "");
  const [description, setDescription] = useState(poll?.description ?? "");
  const [options, setOptions] = useState<string[]>(
    poll?.options.map((o) => o.label) ?? ["", ""]
  );
  const [mode, setMode] = useState<PollMode>(poll?.mode ?? "public");
  const [visibility, setVisibility] = useState<PollResultsVisibility>(
    poll?.results_visibility ?? "always"
  );
  const [maxChoices, setMaxChoices] = useState(poll?.max_choices ?? 1);
  const [voteChange, setVoteChange] = useState(poll?.allow_vote_change ?? true);
  const [audience, setAudience] = useState(poll?.audience ?? "all");
  const [roles, setRoles] = useState<string[]>(poll?.audience_roles ?? []);
  const [closesAt, setClosesAt] = useState(
    toLocalInput(poll?.closes_at ?? null)
  );
  const [announce, setAnnounce] = useState(poll?.announce_in_feed ?? false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const filled = options.map((o) => o.trim()).filter(Boolean);
  // Anonymous polls force results to "after closing" (no inference from live counts).
  const effectiveVisibility = mode === "anonymous" ? "after_close" : visibility;

  async function submit() {
    if (!question.trim()) return setError("La question est obligatoire.");
    if (filled.length < OPTIONS_MIN)
      return setError(`Il faut au moins ${OPTIONS_MIN} réponses.`);
    if (new Set(filled.map((o) => o.toLowerCase())).size !== filled.length)
      return setError("Deux réponses sont identiques.");
    if (audience === "roles" && roles.length === 0)
      return setError("Choisissez au moins un rôle.");
    if (closesAt && new Date(closesAt) <= new Date())
      return setError("La date de clôture doit être dans le futur.");
    setError(null);
    setBusy(true);
    const failed = await onSubmit({
      question: question.trim(),
      description: description.trim() || null,
      mode,
      max_choices: Math.min(maxChoices, filled.length),
      // An anonymous vote can't be undone: the backend forces it to false.
      allow_vote_change: mode !== "anonymous" && voteChange,
      results_visibility: effectiveVisibility,
      audience,
      audience_roles: audience === "roles" ? roles : [],
      announce_in_feed: announce,
      closes_at: closesAt ? new Date(closesAt).toISOString() : null,
      options: filled,
    });
    setBusy(false);
    setError(failed);
  }

  return (
    <>
      <div className="flex flex-col gap-5 px-4 pb-4">
        <p className="flex items-start gap-1.5 rounded-md bg-amber-500/10 px-2 py-1.5 text-xs text-amber-800 dark:text-amber-200">
          <TriangleAlert className="mt-0.5 size-3.5 shrink-0" />
          Ne posez pas de question sur les opinions politiques, religieuses ou
          syndicales, la santé ou la vie privée : ce sont des données sensibles
          (RGPD, art. 9).
        </p>

        <div className="grid gap-1.5">
          <Label htmlFor={ids.q}>Question</Label>
          <Input
            id={ids.q}
            value={question}
            maxLength={300}
            onChange={(e) => setQuestion(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.d}>
            Précisions{" "}
            <span className="font-normal text-muted-foreground">
              (facultatif)
            </span>
          </Label>
          <Textarea
            id={ids.d}
            rows={2}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>

        <fieldset className="grid gap-2">
          <legend className="mb-1 text-sm font-medium">
            Réponses ({filled.length}/{OPTIONS_MAX})
          </legend>
          {options.map((o, i) => (
            <div
              // biome-ignore lint/suspicious/noArrayIndexKey: options are edited in place by position
              key={i}
              className="flex gap-2"
            >
              <Input
                value={o}
                maxLength={200}
                placeholder={`Réponse ${i + 1}`}
                aria-label={`Réponse ${i + 1}`}
                onChange={(e) =>
                  setOptions((cur) =>
                    cur.map((x, j) => (j === i ? e.target.value : x))
                  )
                }
              />
              <Button
                variant="ghost"
                size="icon"
                aria-label={`Retirer la réponse ${i + 1}`}
                disabled={options.length <= OPTIONS_MIN}
                onClick={() =>
                  setOptions((cur) => cur.filter((_, j) => j !== i))
                }
              >
                <X />
              </Button>
            </div>
          ))}
          <Button
            variant="outline"
            size="sm"
            className="self-start"
            disabled={options.length >= OPTIONS_MAX}
            onClick={() => setOptions((cur) => [...cur, ""])}
          >
            <Plus />
            Ajouter une réponse
          </Button>
        </fieldset>

        <div className="grid gap-1.5">
          <Label htmlFor={ids.max}>Nombre de réponses par votant</Label>
          <Input
            id={ids.max}
            type="number"
            min={1}
            max={Math.max(filled.length, 1)}
            value={maxChoices}
            onChange={(e) =>
              setMaxChoices(Math.max(1, Number(e.target.value) || 1))
            }
            className="w-24"
          />
        </div>

        <fieldset className="grid gap-2">
          <legend className="mb-1 text-sm font-medium">Confidentialité</legend>
          {(Object.keys(modeInfo) as PollMode[]).map((m) => {
            const Info = modeInfo[m];
            return (
              <label
                key={m}
                className={cn(
                  "flex cursor-pointer gap-3 rounded-md border p-3 text-sm",
                  mode === m ? "border-primary bg-primary/5" : "hover:bg-muted"
                )}
              >
                <input
                  type="radio"
                  name="poll-mode"
                  checked={mode === m}
                  onChange={() => setMode(m)}
                  className="mt-1 size-4 accent-[var(--primary)]"
                />
                <span className="flex flex-col gap-0.5">
                  <span className="flex items-center gap-1.5 font-medium">
                    <Info.icon className="size-3.5" />
                    {Info.label}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {Info.text}
                  </span>
                </span>
              </label>
            );
          })}
        </fieldset>

        <div className="grid gap-1.5">
          <span className="text-sm font-medium">
            Résultats visibles par les votants
          </span>
          <Select
            value={effectiveVisibility}
            onValueChange={(v) => setVisibility(v as PollResultsVisibility)}
            disabled={mode === "anonymous"}
          >
            <SelectTrigger
              className="w-56"
              aria-label="Visibilité des résultats"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {(Object.keys(visibilityLabel) as PollResultsVisibility[]).map(
                (v) => (
                  <SelectItem key={v} value={v}>
                    {visibilityLabel[v]}
                  </SelectItem>
                )
              )}
            </SelectContent>
          </Select>
          {mode === "anonymous" && (
            <p className="text-xs text-muted-foreground">
              Imposé pour un sondage anonyme : suivre les totaux en direct
              permettrait de deviner un vote.
            </p>
          )}
        </div>

        <fieldset className="grid gap-2">
          <legend className="mb-1 text-sm font-medium">Audience</legend>
          <div className="flex gap-2">
            {(["all", "roles"] as const).map((a) => (
              <Button
                key={a}
                type="button"
                size="sm"
                variant={audience === a ? "default" : "outline"}
                aria-pressed={audience === a}
                onClick={() => setAudience(a)}
              >
                {a === "all" ? "Tous les comptes" : "Certains rôles"}
              </Button>
            ))}
          </div>
          {audience === "roles" && (
            <div className="flex flex-wrap gap-4 pt-1">
              {audienceRoles.map((r) => (
                <Label key={r} className="flex items-center gap-2">
                  <Checkbox
                    checked={roles.includes(r)}
                    onCheckedChange={(v) =>
                      setRoles((cur) =>
                        v === true ? [...cur, r] : cur.filter((x) => x !== r)
                      )
                    }
                  />
                  <span className={roleToneClass[r]}>{labelOf(r)}</span>
                </Label>
              ))}
            </div>
          )}
        </fieldset>

        <div className="grid gap-1.5">
          <Label htmlFor={ids.close}>
            Clôture{" "}
            <span className="font-normal text-muted-foreground">
              (facultatif)
            </span>
          </Label>
          <DateTimeInput
            id={ids.close}
            value={closesAt}
            onChange={setClosesAt}
            defaultTime="23:59"
            clearable
          />
        </div>

        <div className="grid gap-1">
          <Label className="flex items-center gap-3">
            <Switch
              checked={mode !== "anonymous" && voteChange}
              onCheckedChange={setVoteChange}
              disabled={mode === "anonymous"}
            />
            Les votants peuvent changer leur réponse
          </Label>
          {mode === "anonymous" && (
            <p className="text-xs text-muted-foreground">
              Un vote anonyme est définitif : rien ne relie un votant à ses
              réponses, il ne peut donc pas être modifié.
            </p>
          )}
        </div>

        <Label className="flex items-center gap-3">
          <Switch checked={announce} onCheckedChange={setAnnounce} />
          Annoncer dans le fil de l’association
        </Label>

        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
      </div>

      <SheetFooter className="border-t sm:flex-row sm:justify-end">
        <Button variant="outline" onClick={onCancel} disabled={busy}>
          Annuler
        </Button>
        <Button onClick={submit} disabled={busy}>
          {busy ? "Enregistrement…" : poll ? "Enregistrer" : "Créer le sondage"}
        </Button>
      </SheetFooter>
    </>
  );
}
