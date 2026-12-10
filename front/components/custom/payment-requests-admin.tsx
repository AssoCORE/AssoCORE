"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import { Check, Copy, Link2, Plus, Users, X } from "lucide-react";
import { useEffect, useId, useState } from "react";

import { DateInput } from "@/components/custom/date-time-input";
import { eurosToCents } from "@/components/custom/expense-sheet";
import { MemberSearch } from "@/components/custom/member-search";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import {
  createRequest,
  getRequest,
  listRequests,
  updateRequest,
} from "@/lib/actions/payments";
import { formatCents } from "@/lib/finance";
import { fullName } from "@/lib/roles";
import type { MemberCard, PaymentRequestOut } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Payment requests for finance roles (#311): create, share, follow. */
export function PaymentRequestsAdmin() {
  const [requests, setRequests] = useState<PaymentRequestOut[] | null>(null);
  const [version, setVersion] = useState(0);
  const [creating, setCreating] = useState(false);
  const [detail, setDetail] = useState<PaymentRequestOut | null>(null);
  const [copied, setCopied] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the refetch trigger
  useEffect(() => {
    let live = true;
    listRequests().then((r) => {
      if (!live) return;
      if (r.ok) setRequests(r.data.items);
      else {
        setRequests([]);
        setError(r.error);
      }
    });
    return () => {
      live = false;
    };
  }, [version]);

  async function copyLink(r: PaymentRequestOut) {
    if (!r.public_url) return;
    await navigator.clipboard.writeText(r.public_url);
    setCopied(r.id);
    setTimeout(() => setCopied(null), 2000);
  }

  return (
    <Card>
      <CardContent className="flex flex-col gap-3 p-4 md:p-6">
        <div className="flex flex-wrap items-center gap-2">
          <p className="flex-1 text-sm text-muted-foreground">
            Demandez un montant à des membres choisis, ou partagez un lien
            public.
          </p>
          <Button size="sm" onClick={() => setCreating(true)}>
            <Plus /> Nouvelle demande
          </Button>
        </div>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        {requests === null ? (
          <Skeleton className="h-32" />
        ) : requests.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">
            Aucune demande de paiement.
          </p>
        ) : (
          <ul className="divide-y">
            {requests.map((r) => (
              <li
                key={r.id}
                className={cn(
                  "flex flex-col gap-2 py-3 sm:flex-row sm:items-center",
                  !r.active && "opacity-60"
                )}
              >
                <button
                  type="button"
                  className="flex min-w-0 flex-1 flex-col text-left"
                  onClick={async () => {
                    const res = await getRequest(r.id);
                    if (res.ok) setDetail(res.data);
                    else setError(res.error);
                  }}
                >
                  <span className="font-medium hover:underline">
                    {r.title}{" "}
                    {!r.active && (
                      <span className="text-xs font-normal">(désactivée)</span>
                    )}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {r.amount_cents
                      ? formatCents(r.amount_cents)
                      : "Montant libre"}{" "}
                    ·{" "}
                    {r.audience === "members"
                      ? `${r.targets?.length ?? 0} membre(s)`
                      : "lien public"}
                    {r.expires_at &&
                      ` · jusqu’au ${format(new Date(r.expires_at), "d MMM", { locale: fr })}`}
                    {r.max_payments && ` · ${r.max_payments} paiements max`}
                  </span>
                </button>
                <span className="text-sm tabular-nums">
                  {r.payments_count ?? 0} payé(s) ·{" "}
                  <strong>{formatCents(r.collected_cents ?? 0)}</strong>
                </span>
                <div className="flex gap-1">
                  {r.public_url && r.active && (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => copyLink(r)}
                    >
                      {copied === r.id ? <Check /> : <Copy />}
                      {copied === r.id ? "Copié" : "Lien"}
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={async () => {
                      const res = await updateRequest(r.id, {
                        active: !r.active,
                      });
                      if (!res.ok) setError(res.error);
                      setVersion((v) => v + 1);
                    }}
                  >
                    {r.active ? "Désactiver" : "Réactiver"}
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>

      <Dialog open={creating} onOpenChange={setCreating}>
        <DialogContent>
          {creating && (
            <RequestForm
              onSaved={() => {
                setCreating(false);
                setVersion((v) => v + 1);
              }}
            />
          )}
        </DialogContent>
      </Dialog>
      <Dialog
        open={detail !== null}
        onOpenChange={(v) => !v && setDetail(null)}
      >
        <DialogContent>
          {detail && (
            <>
              <DialogHeader>
                <DialogTitle>{detail.title}</DialogTitle>
                <DialogDescription>
                  {detail.payments_count ?? 0} paiement(s),{" "}
                  {formatCents(detail.collected_cents ?? 0)} encaissés.
                </DialogDescription>
              </DialogHeader>
              {detail.audience === "members" ? (
                <ul className="flex flex-col gap-1 text-sm">
                  {(detail.targets ?? []).map((t) => (
                    <li
                      key={t.member.id}
                      className="flex items-center justify-between"
                    >
                      {fullName(t.member)}
                      <span
                        className={
                          t.paid ? "text-primary" : "text-muted-foreground"
                        }
                      >
                        {t.paid ? "Payé" : "En attente"}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="flex items-center gap-2 text-sm text-muted-foreground">
                  <Link2 className="size-4" /> Lien public : les payeurs
                  laissent leur nom et leur email, visibles dans /payments.
                </p>
              )}
            </>
          )}
        </DialogContent>
      </Dialog>
    </Card>
  );
}

function RequestForm({ onSaved }: { onSaved: () => void }) {
  const ids = {
    title: useId(),
    desc: useId(),
    amount: useId(),
    exp: useId(),
    max: useId(),
  };
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [free, setFree] = useState(false);
  const [amount, setAmount] = useState("");
  const [audience, setAudience] = useState<"members" | "public">("members");
  const [targets, setTargets] = useState<MemberCard[]>([]);
  const [expires, setExpires] = useState("");
  const [max, setMax] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save() {
    const cents = free ? null : eurosToCents(amount);
    if (!title.trim()) return setError("Le titre est obligatoire.");
    if (!free && (cents === null || cents < 100))
      return setError("Montant invalide (1 € minimum).");
    if (audience === "members" && targets.length === 0)
      return setError("Choisissez au moins un membre.");
    if (max && !/^\d+$/.test(max)) return setError("Plafond invalide.");
    setBusy(true);
    const res = await createRequest({
      title: title.trim(),
      description: description.trim() || null,
      amount_cents: cents,
      audience,
      user_ids:
        audience === "members" ? targets.map((member) => member.id) : [],
      expires_at: expires ? new Date(expires).toISOString() : null,
      max_payments: max ? Number(max) : null,
    });
    setBusy(false);
    if (res.ok) onSaved();
    else setError(res.error);
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>Nouvelle demande de paiement</DialogTitle>
        <DialogDescription>
          Les membres visés sont prévenus par une notification.
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-1.5 sm:col-span-2">
          <Label htmlFor={ids.title}>Titre</Label>
          <Input
            id={ids.title}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5 sm:col-span-2">
          <Label htmlFor={ids.desc}>Description</Label>
          <Textarea
            id={ids.desc}
            rows={2}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.amount}>Montant (€)</Label>
          <Input
            id={ids.amount}
            inputMode="decimal"
            disabled={free}
            placeholder={free ? "Libre" : "0,00"}
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
          />
          <Label className="flex items-center gap-2 text-xs font-normal">
            <input
              type="checkbox"
              checked={free}
              onChange={(e) => setFree(e.target.checked)}
            />
            Montant libre
          </Label>
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.exp}>
            Jusqu’au{" "}
            <span className="font-normal text-muted-foreground">
              (facultatif)
            </span>
          </Label>
          <DateInput
            id={ids.exp}
            value={expires}
            onChange={setExpires}
            clearable
          />
        </div>
        <fieldset className="grid gap-2 sm:col-span-2">
          <legend className="mb-1 text-sm font-medium">Pour qui</legend>
          <div className="flex gap-2">
            <Button
              type="button"
              size="sm"
              variant={audience === "members" ? "default" : "outline"}
              onClick={() => setAudience("members")}
            >
              <Users /> Des membres
            </Button>
            <Button
              type="button"
              size="sm"
              variant={audience === "public" ? "default" : "outline"}
              onClick={() => setAudience("public")}
            >
              <Link2 /> Lien public
            </Button>
          </div>
          {audience === "members" ? (
            <>
              <MemberSearch
                exclude={targets.map((t) => t.id)}
                onPick={(m) => setTargets((cur) => [...cur, m])}
              />
              <ul className="flex flex-wrap gap-1.5">
                {targets.map((m) => (
                  <li
                    key={m.id}
                    className="flex items-center gap-1 rounded-full border bg-muted/40 py-0.5 pr-1 pl-2 text-sm"
                  >
                    {fullName(m)}
                    <button
                      type="button"
                      aria-label={`Retirer ${fullName(m)}`}
                      className="rounded-full p-0.5 hover:bg-muted"
                      onClick={() =>
                        setTargets((cur) => cur.filter((x) => x.id !== m.id))
                      }
                    >
                      <X className="size-3" />
                    </button>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <div className="grid gap-1.5">
              <Label htmlFor={ids.max}>
                Nombre de paiements maximum{" "}
                <span className="font-normal text-muted-foreground">
                  (facultatif)
                </span>
              </Label>
              <Input
                id={ids.max}
                inputMode="numeric"
                value={max}
                onChange={(e) => setMax(e.target.value)}
                className="w-32"
              />
            </div>
          )}
        </fieldset>
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button onClick={save} disabled={busy}>
          {busy ? "Création…" : "Créer la demande"}
        </Button>
      </DialogFooter>
    </>
  );
}
