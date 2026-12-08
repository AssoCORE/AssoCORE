"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import {
  CalendarClock,
  ChevronLeft,
  Eye,
  ImageIcon,
  Save,
  Send,
  TestTube,
  Trash2,
  X,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useId, useMemo, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { MarkdownEditor } from "@/components/custom/markdown-editor";
import { NewsletterStatusBadge } from "@/components/custom/newsletter-list";
import { NotWired } from "@/components/custom/not-wired";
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
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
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
import {
  type AudienceEstimate,
  mockCancelNewsletter,
  mockDeleteNewsletter,
  mockEstimateAudience,
  mockGetNewsletter,
  mockImage,
  mockSaveNewsletter,
  mockSchedule,
  mockSendNow,
  mockSendTest,
  mockUploadImage,
} from "@/lib/mock/newsletter";
import { mockRenderPreview } from "@/lib/mock/newsletter-render";
import { ASSET_PREFIX, NEWSLETTER_MAX_EMAIL_BYTES } from "@/lib/newsletter";
import { hasRole, NEWSLETTER_SENDERS } from "@/lib/roles";
import type { EventOut, NewsletterAudience, NewsletterOut } from "@/lib/types";
import { cn } from "@/lib/utils";

export type AudienceEvent = Pick<
  EventOut,
  "id" | "title" | "start_date" | "registered_count"
>;

const ASSET_REF = /\]\(asset:(\d+)/g;
const sizeLabel = (b: number) =>
  b < 1024 * 1024
    ? `${Math.max(1, Math.round(b / 1024))} Ko`
    : `${(b / 1024 / 1024).toFixed(1).replace(".", ",")} Mo`;

/**
 * What the mail weighs: the rendered HTML, a plain-text part about the size of
 * the Markdown, and each cited image inlined in base64 (4/3 of its size).
 */
function emailBytes(html: string, md: string) {
  const ids = new Set([...md.matchAll(ASSET_REF)].map((m) => Number(m[1])));
  let images = 0;
  for (const id of ids) images += mockImage(id)?.size ?? 0;
  // The preview inlines images as data: URLs; the mail cites them as cid: parts.
  const markup = html.replace(/src="data:[^"]*"/g, 'src="cid:x"');
  return new Blob([markup]).size + new Blob([md]).size + (images * 4) / 3;
}

/**
 * `/newsletter/edit/[id]` (#263 editor, #264 audience and sending). Writers
 * edit, preview and test; senders also schedule, send and cancel.
 */
export function NewsletterEditor({
  id,
  events,
}: {
  id: number;
  /** Upcoming events for the audience; null when the API didn't answer. */
  events: AudienceEvent[] | null;
}) {
  const user = useAuth();
  const router = useRouter();
  const canSend = hasRole(user, ...NEWSLETTER_SENDERS);
  const ids = { subject: useId(), when: useId() };

  const [saved, setSaved] = useState<NewsletterOut | null | undefined>();
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [audience, setAudience] = useState<NewsletterAudience>({
    members: true,
    event_ids: [],
    external: false,
  });
  const [estimate, setEstimate] = useState<AudienceEstimate | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [preview, setPreview] = useState(false);
  const [confirmSend, setConfirmSend] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [scheduling, setScheduling] = useState(false);
  const [when, setWhen] = useState("");

  // Only state setters inside, so it never changes between renders.
  const load = useCallback((n: NewsletterOut | null) => {
    setSaved(n);
    if (!n) return;
    setSubject(n.subject);
    setBody(n.body_md);
    setAudience(n.audience);
  }, []);

  useEffect(() => {
    mockGetNewsletter(id).then(load);
  }, [id, load]);

  // While the worker sends, follow its progress.
  useEffect(() => {
    if (saved?.status !== "sending") return;
    const t = setInterval(() => mockGetNewsletter(id).then(setSaved), 3000);
    return () => clearInterval(t);
  }, [id, saved?.status]);

  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      mockEstimateAudience(audience, events ?? []).then(
        (e) => live && setEstimate(e)
      );
    }, 250);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [audience, events]);

  const html = useMemo(() => mockRenderPreview(subject, body), [subject, body]);
  const bytes = useMemo(() => emailBytes(html, body), [html, body]);
  const tooBig = bytes > NEWSLETTER_MAX_EMAIL_BYTES;

  if (saved === undefined)
    return (
      <div className="grid gap-4">
        <Skeleton className="h-12" />
        <Skeleton className="h-64" />
      </div>
    );
  if (saved === null)
    return (
      <p className="py-8 text-center text-sm text-muted-foreground">
        Newsletter introuvable.{" "}
        <Link href="/newsletter" className="underline underline-offset-2">
          Retour à la liste
        </Link>
      </p>
    );

  const editable = saved.status === "draft" || saved.status === "scheduled";
  const dirty =
    subject !== saved.subject ||
    body !== saved.body_md ||
    JSON.stringify(audience) !== JSON.stringify(saved.audience);
  const audienceEmpty =
    !audience.members && !audience.external && audience.event_ids.length === 0;
  // What stops sending, in the order the writer should fix it.
  const blocker = !subject.trim()
    ? "Ajoutez un objet."
    : !body.trim()
      ? "Écrivez le contenu."
      : audienceEmpty
        ? "Choisissez au moins une audience."
        : tooBig
          ? "La newsletter dépasse 5 Mo : retirez ou allégez des images."
          : dirty
            ? "Enregistrez vos modifications avant d’envoyer."
            : null;

  async function run(fn: () => Promise<string | null>) {
    setBusy(true);
    setError(null);
    setNotice(null);
    const err = await fn();
    setBusy(false);
    if (err) setError(err);
  }

  const save = () =>
    run(async () => {
      const r = await mockSaveNewsletter(id, {
        subject: subject.trim(),
        body_md: body,
        audience,
      });
      if (!r.ok) return r.error;
      load(r.data);
      setNotice(
        saved.status === "scheduled"
          ? "Enregistrée. Elle repasse en brouillon : programmez-la à nouveau."
          : "Enregistrée."
      );
      return null;
    });

  const test = () =>
    run(async () => {
      await mockSendTest();
      setNotice(`Test envoyé à ${user.mail}.`);
      return null;
    });

  const sendNow = () =>
    run(async () => {
      const r = await mockSendNow(
        id,
        {
          id: user.id,
          firstname: user.firstname,
          name: user.name,
          username: user.username,
        },
        estimate?.total ?? 0
      );
      setConfirmSend(false);
      if (!r.ok) return r.error;
      load(r.data);
      return null;
    });

  const schedule = () =>
    run(async () => {
      if (!when) return "Choisissez une date et une heure.";
      const r = await mockSchedule(id, new Date(when));
      if (!r.ok) return r.error;
      setScheduling(false);
      load(r.data);
      return null;
    });

  const cancel = () =>
    run(async () => {
      const r = await mockCancelNewsletter(id);
      if (!r.ok) return r.error;
      load(r.data);
      return null;
    });

  const remove = () =>
    run(async () => {
      if (!(await mockDeleteNewsletter(id)))
        return "Seul un brouillon peut être supprimé.";
      router.push("/newsletter");
      return null;
    });

  async function upload(file: File) {
    const r = await mockUploadImage(file);
    if (typeof r === "string") {
      setError(r);
      throw new Error(r);
    }
    return `${ASSET_PREFIX}${r.id}`;
  }

  async function previewImage(src: string) {
    if (!src.startsWith(ASSET_PREFIX)) return "";
    return mockImage(Number(src.slice(ASSET_PREFIX.length)))?.url ?? "";
  }

  function toggleEvent(eventId: number, on: boolean) {
    setAudience((a) => ({
      ...a,
      event_ids: on
        ? [...a.event_ids, eventId]
        : a.event_ids.filter((x) => x !== eventId),
    }));
  }

  return (
    <div className="flex flex-1 flex-col gap-4">
      <Button asChild variant="ghost" size="sm" className="self-start">
        <Link href="/newsletter">
          <ChevronLeft />
          Toutes les newsletters
        </Link>
      </Button>

      <header className="flex flex-wrap items-center gap-2">
        <h1 className="text-xl font-semibold">
          {saved.subject || "Nouvelle newsletter"}
        </h1>
        <NewsletterStatusBadge status={saved.status} />
        <NotWired issue={261} />
      </header>

      {saved.status === "scheduled" && saved.scheduled_at && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-primary/40 bg-primary/5 p-3 text-sm">
          <span>
            Envoi prévu le{" "}
            {format(new Date(saved.scheduled_at), "EEEE d MMMM 'à' HH:mm", {
              locale: fr,
            })}
            . Toute modification enregistrée la repasse en brouillon.
          </span>
          {canSend && (
            <Button
              size="sm"
              variant="outline"
              onClick={cancel}
              disabled={busy}
            >
              <X />
              Annuler l’envoi
            </Button>
          )}
        </div>
      )}

      {!editable && (
        <Card>
          <CardContent className="grid gap-1 text-sm">
            {saved.status === "sending" && (
              <p>
                Envoi en cours : {saved.sent_count} / {saved.recipients_count}.
                Vous pouvez quitter cette page.
              </p>
            )}
            {saved.status === "sent" && (
              <p>
                Envoyée à {saved.sent_count} destinataire
                {saved.sent_count > 1 ? "s" : ""} sur {saved.recipients_count}
                {saved.failed_count > 0 && `, ${saved.failed_count} en échec`}.{" "}
                <Link
                  href={`/newsletter/${saved.id}`}
                  className="underline underline-offset-2"
                >
                  Voir la version en ligne
                </Link>
              </p>
            )}
            {saved.status === "canceled" && (
              <p>
                Cet envoi a été annulé. La newsletter n’est plus modifiable.
              </p>
            )}
            {saved.status === "failed" && (
              <p className="text-destructive">
                L’envoi a échoué. La newsletter n’est plus modifiable.
              </p>
            )}
          </CardContent>
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <Card>
          <CardContent className="grid gap-4">
            <div className="grid gap-1.5">
              <Label htmlFor={ids.subject}>Objet</Label>
              <Input
                id={ids.subject}
                value={subject}
                maxLength={200}
                disabled={!editable}
                onChange={(e) => setSubject(e.target.value)}
                placeholder="La lettre de décembre"
              />
            </div>
            <div className="grid gap-1.5">
              <span className="text-sm font-medium">Contenu</span>
              {editable ? (
                <MarkdownEditor
                  value={body}
                  onChange={setBody}
                  placeholder="Bonjour à toutes et à tous…"
                  imageUploadHandler={upload}
                  imagePreviewHandler={previewImage}
                />
              ) : (
                <iframe
                  title="Contenu envoyé"
                  srcDoc={html}
                  sandbox=""
                  referrerPolicy="no-referrer"
                  className="h-96 w-full rounded-md border bg-white"
                />
              )}
              {editable && (
                <p className="flex items-start gap-1.5 text-xs text-muted-foreground">
                  <ImageIcon className="mt-0.5 size-3.5 shrink-0" />
                  Une photo où l’on reconnaît quelqu’un demande son accord
                  (droit à l’image). Les images sont réduites et leurs
                  métadonnées (lieu, appareil) retirées à l’envoi.
                </p>
              )}
            </div>
            <div className="grid gap-1">
              <div className="flex justify-between text-xs text-muted-foreground">
                <span>Poids de l’email</span>
                <span
                  className={cn("tabular-nums", tooBig && "text-destructive")}
                >
                  {sizeLabel(bytes)} / {sizeLabel(NEWSLETTER_MAX_EMAIL_BYTES)}
                </span>
              </div>
              <div className="h-1.5 overflow-hidden rounded-full bg-muted">
                <div
                  className={cn(
                    "h-full rounded-full bg-primary",
                    tooBig && "bg-destructive"
                  )}
                  style={{
                    width: `${Math.min(100, (bytes / NEWSLETTER_MAX_EMAIL_BYTES) * 100)}%`,
                  }}
                />
              </div>
            </div>
          </CardContent>
        </Card>

        <div className="grid content-start gap-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Audience</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-3 text-sm">
              <AudienceOption
                checked={audience.members}
                disabled={!editable}
                onChange={(v) => setAudience((a) => ({ ...a, members: v }))}
                label="Adhérents"
                hint="Abonnés à jour de cotisation"
                count={estimate?.members}
              />
              <AudienceOption
                checked={audience.external}
                disabled={!editable}
                onChange={(v) => setAudience((a) => ({ ...a, external: v }))}
                label="Abonnés externes"
                hint="Adresse confirmée"
                count={estimate?.external}
              />
              <div className="grid gap-2">
                <span className="font-medium">Inscrits à un évènement</span>
                {events === null ? (
                  <p className="text-xs text-muted-foreground">
                    Les évènements n’ont pas pu être chargés.
                  </p>
                ) : events.length === 0 ? (
                  <p className="text-xs text-muted-foreground">
                    Aucun évènement à venir.
                  </p>
                ) : (
                  <ul className="grid max-h-48 gap-1.5 overflow-y-auto pr-1">
                    {events.map((e) => (
                      <li key={e.id}>
                        <AudienceOption
                          checked={audience.event_ids.includes(e.id)}
                          disabled={!editable}
                          onChange={(v) => toggleEvent(e.id, v)}
                          label={e.title}
                          hint={format(new Date(e.start_date), "d MMM yyyy", {
                            locale: fr,
                          })}
                        />
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <p className="border-t pt-3 text-sm">
                <span className="font-semibold tabular-nums">
                  ≈ {estimate?.total ?? "…"}
                </span>{" "}
                destinataire{(estimate?.total ?? 0) > 1 ? "s" : ""}
                <span className="block text-xs text-muted-foreground">
                  Seules les personnes abonnées reçoivent la newsletter, sans
                  doublon. La liste est arrêtée au début de l’envoi.
                </span>
              </p>
            </CardContent>
          </Card>

          {editable && (
            <Card>
              <CardContent className="grid gap-2">
                <Button onClick={save} disabled={busy || !dirty}>
                  <Save />
                  Enregistrer
                </Button>
                <Button variant="outline" onClick={() => setPreview(true)}>
                  <Eye />
                  Aperçu
                </Button>
                <Button
                  variant="outline"
                  onClick={test}
                  disabled={busy || dirty || !subject.trim() || !body.trim()}
                >
                  <TestTube />
                  M’envoyer un test
                </Button>
                {canSend && (
                  <>
                    <Button
                      variant="outline"
                      onClick={() => setScheduling(true)}
                      disabled={busy || !!blocker}
                    >
                      <CalendarClock />
                      Programmer
                    </Button>
                    <Button
                      onClick={() => setConfirmSend(true)}
                      disabled={busy || !!blocker || !estimate?.total}
                    >
                      <Send />
                      Envoyer maintenant
                    </Button>
                  </>
                )}
                {saved.status === "draft" && (
                  <Button
                    variant="ghost"
                    className="text-destructive"
                    onClick={() => setConfirmDelete(true)}
                    disabled={busy}
                  >
                    <Trash2 />
                    Supprimer le brouillon
                  </Button>
                )}
                {canSend && blocker && (
                  <p className="text-xs text-muted-foreground">{blocker}</p>
                )}
                {notice && <p className="text-sm text-primary">{notice}</p>}
                {error && (
                  <p role="alert" className="text-sm text-destructive">
                    {error}
                  </p>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      </div>

      <Dialog open={preview} onOpenChange={setPreview}>
        <DialogContent className="sm:max-w-3xl">
          <DialogHeader>
            <DialogTitle>Aperçu</DialogTitle>
            <DialogDescription>
              Tel que l’email sera reçu, lien de désabonnement compris.
            </DialogDescription>
          </DialogHeader>
          {/* Empty sandbox: no scripts, no same-origin access, whatever the
              HTML holds. */}
          <iframe
            title="Aperçu de la newsletter"
            srcDoc={html}
            sandbox=""
            referrerPolicy="no-referrer"
            className="h-[65vh] w-full rounded-md border bg-white"
          />
        </DialogContent>
      </Dialog>

      <Dialog open={scheduling} onOpenChange={setScheduling}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Programmer l’envoi</DialogTitle>
            <DialogDescription>
              Les destinataires seront arrêtés au moment de l’envoi. Vous
              pourrez annuler jusque-là.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-1.5">
            <Label htmlFor={ids.when}>Date et heure</Label>
            <Input
              id={ids.when}
              type="datetime-local"
              value={when}
              onChange={(e) => setWhen(e.target.value)}
            />
          </div>
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => setScheduling(false)}>
              Annuler
            </Button>
            <Button onClick={schedule} disabled={busy}>
              Programmer
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <AlertDialog open={confirmSend} onOpenChange={setConfirmSend}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Envoyer maintenant ?</AlertDialogTitle>
            <AlertDialogDescription>
              « {subject} » part vers environ {estimate?.total ?? 0}{" "}
              destinataire{(estimate?.total ?? 0) > 1 ? "s" : ""}. Un envoi
              lancé ne peut pas être rappelé.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Annuler</AlertDialogCancel>
            <AlertDialogAction onClick={sendNow} disabled={busy}>
              Envoyer
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={confirmDelete} onOpenChange={setConfirmDelete}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Supprimer ce brouillon ?</AlertDialogTitle>
            <AlertDialogDescription>
              Le brouillon et ses images sont supprimés définitivement.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Annuler</AlertDialogCancel>
            <AlertDialogAction onClick={remove} disabled={busy}>
              Supprimer
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

function AudienceOption({
  checked,
  disabled,
  onChange,
  label,
  hint,
  count,
}: {
  checked: boolean;
  disabled: boolean;
  onChange: (v: boolean) => void;
  label: string;
  hint: string;
  count?: number;
}) {
  const id = useId();
  return (
    <div className="flex items-start gap-2">
      <Checkbox
        id={id}
        checked={checked}
        disabled={disabled}
        onCheckedChange={(v) => onChange(v === true)}
        className="mt-0.5"
      />
      <Label htmlFor={id} className="grid flex-1 gap-0.5 font-normal">
        <span className="font-medium">{label}</span>
        <span className="text-xs text-muted-foreground">{hint}</span>
      </Label>
      {checked && count !== undefined && (
        <span className="text-xs text-muted-foreground tabular-nums">
          {count}
        </span>
      )}
    </div>
  );
}
