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
import { useCallback, useEffect, useId, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { MarkdownEditor } from "@/components/custom/markdown-editor";
import { NewsletterStatusBadge } from "@/components/custom/newsletter-list";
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
import {
  cancelNewsletter,
  deleteNewsletter,
  getNewsletter,
  previewNewsletter,
  saveNewsletter,
  scheduleNewsletter,
  sendNewsletterNow,
  sendTestNewsletter,
  uploadNewsletterImage,
} from "@/lib/actions/newsletter";
import { fitImage } from "@/lib/images";
import {
  ASSET_PREFIX,
  NEWSLETTER_IMAGE_MAX_BYTES,
  NEWSLETTER_MAX_EMAIL_BYTES,
} from "@/lib/newsletter";
import { hasRole, NEWSLETTER_SENDERS } from "@/lib/roles";
import type {
  EventOut,
  NewsletterAudience,
  NewsletterImageOut,
  NewsletterOut,
} from "@/lib/types";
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
 * About what the mail weighs: an HTML part and a plain-text part, each about
 * the size of the Markdown, plus each cited image in base64 (4/3 of its size).
 * The server measures the real mail and refuses (422) one over the limit.
 */
function emailBytes(md: string, images: NewsletterImageOut[]) {
  const ids = new Set([...md.matchAll(ASSET_REF)].map((m) => Number(m[1])));
  const cited = images
    .filter((i) => ids.has(i.id))
    .reduce((n, i) => n + i.size, 0);
  return 2 * new Blob([md]).size + 4096 + (cited * 4) / 3;
}

/** A subject is one line: the backend refuses (422) a line break. */
const oneLine = (s: string) => s.replace(/[\r\n]+/g, " ");

/**
 * `/newsletter/edit/[id]` (#263 editor, #264 audience and sending). Writers
 * edit, preview and test; senders also schedule, send and cancel.
 */
export function NewsletterEditor({
  initial,
  events,
}: {
  initial: NewsletterOut;
  /** Upcoming events for the audience; null when the API didn't answer. */
  events: AudienceEvent[] | null;
}) {
  const user = useAuth();
  const router = useRouter();
  const canSend = hasRole(user, ...NEWSLETTER_SENDERS);
  const ids = { subject: useId(), when: useId() };

  const id = initial.id;
  const [saved, setSaved] = useState<NewsletterOut>(initial);
  const [subject, setSubject] = useState(initial.subject);
  const [body, setBody] = useState(initial.body_md);
  const [audience, setAudience] = useState<NewsletterAudience>(
    initial.audience
  );
  const [images, setImages] = useState(initial.images);
  const [html, setHtml] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [preview, setPreview] = useState(false);
  const [confirmSend, setConfirmSend] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [scheduling, setScheduling] = useState(false);
  const [when, setWhen] = useState("");

  // Only state setters inside, so it never changes between renders.
  const load = useCallback((n: NewsletterOut) => {
    setSaved(n);
    setSubject(n.subject);
    setBody(n.body_md);
    setAudience(n.audience);
    setImages(n.images);
  }, []);

  const editable = saved.status === "draft" || saved.status === "scheduled";

  // While the worker sends, follow its progress.
  useEffect(() => {
    if (saved.status !== "sending") return;
    const t = setInterval(async () => {
      const r = await getNewsletter(id);
      if (r.ok) setSaved(r.data);
    }, 3000);
    return () => clearInterval(t);
  }, [id, saved.status]);

  // Once it can't change, show what was sent, rendered by the server.
  useEffect(() => {
    if (editable) return;
    previewNewsletter(id).then((r) => r.ok && setHtml(r.data.html));
  }, [id, editable]);

  const bytes = emailBytes(body, images);
  const tooBig = bytes > NEWSLETTER_MAX_EMAIL_BYTES;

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
      const r = await saveNewsletter(id, {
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
      const r = await sendTestNewsletter(id);
      if (!r.ok) return r.error;
      if (!r.data.sent)
        return "Le test n’a pas pu partir, réessayez plus tard.";
      setNotice(`Test envoyé à ${user.mail}.`);
      return null;
    });

  const openPreview = () =>
    run(async () => {
      const r = await previewNewsletter(id);
      if (!r.ok) return r.error;
      setHtml(r.data.html);
      setPreview(true);
      return null;
    });

  const sendNow = () =>
    run(async () => {
      const r = await sendNewsletterNow(id);
      setConfirmSend(false);
      if (!r.ok) return r.error;
      load(r.data);
      return null;
    });

  const schedule = () =>
    run(async () => {
      if (!when) return "Choisissez une date et une heure.";
      const r = await scheduleNewsletter(id, new Date(when).toISOString());
      if (!r.ok) return r.error;
      setScheduling(false);
      load(r.data);
      return null;
    });

  const cancel = () =>
    run(async () => {
      const r = await cancelNewsletter(id);
      if (!r.ok) return r.error;
      load(r.data);
      return null;
    });

  const remove = () =>
    run(async () => {
      const r = await deleteNewsletter(id);
      if (!r.ok) return r.error;
      router.push("/newsletter");
      return null;
    });

  async function upload(original: File) {
    // A larger photo is compressed in the browser rather than refused.
    const fitted = await fitImage(original, NEWSLETTER_IMAGE_MAX_BYTES);
    if (!fitted) {
      const message = `${original.name} : image de plus de 1 Mo impossible à réduire.`;
      setError(message);
      throw new Error(message);
    }
    const form = new FormData();
    form.set("file", fitted.file);
    const r = await uploadNewsletterImage(id, form);
    if (!r.ok) {
      setError(r.error);
      throw new Error(r.error);
    }
    setImages((cur) => [...cur, r.data]);
    return `${ASSET_PREFIX}${r.data.id}`;
  }

  async function previewImage(src: string) {
    if (!src.startsWith(ASSET_PREFIX)) return "";
    return `/api/media/newsletter/image/${Number(src.slice(ASSET_PREFIX.length))}`;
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
                Envoyée à {saved.sent_count ?? 0} destinataire
                {(saved.sent_count ?? 0) > 1 ? "s" : ""} sur{" "}
                {saved.recipients_count ?? 0}
                {(saved.failed_count ?? 0) > 0 &&
                  `, ${saved.failed_count} en échec`}
                .{" "}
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
                onChange={(e) => setSubject(oneLine(e.target.value))}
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
                  srcDoc={html ?? ""}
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
              />
              <AudienceOption
                checked={audience.external}
                disabled={!editable}
                onChange={(v) => setAudience((a) => ({ ...a, external: v }))}
                label="Abonnés externes"
                hint="Adresse confirmée"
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
              <p className="border-t pt-3 text-xs text-muted-foreground">
                Seules les personnes abonnées reçoivent la newsletter, sans
                doublon. La liste est arrêtée au début de l’envoi.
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
                <Button
                  variant="outline"
                  onClick={openPreview}
                  disabled={busy || dirty}
                  title={dirty ? "Enregistrez d’abord" : undefined}
                >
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
                      disabled={busy || !!blocker}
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
            srcDoc={html ?? ""}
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
              « {subject} » part vers toutes les personnes abonnées de
              l’audience choisie. Un envoi lancé ne peut pas être rappelé.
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
}: {
  checked: boolean;
  disabled: boolean;
  onChange: (v: boolean) => void;
  label: string;
  hint: string;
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
    </div>
  );
}
