import { mockMember } from "@/lib/mock/directory";
import { NEWSLETTER_IMAGE_MAX_BYTES } from "@/lib/newsletter";
import type {
  EventOut,
  MemberCard,
  NewsletterAudience,
  NewsletterImageOut,
  NewsletterOut,
  NewsletterSubscriberOut,
  NewsletterSubscription,
} from "@/lib/types";

// Stand-in for #260's consent and subscriber routes, and #261's newsletters. Wiring F5 means server
// actions for the signed-in side and BFF routes for the public pages.

const wait = (ms = 400) => new Promise((r) => setTimeout(r, ms));
const daysAgo = (n: number) =>
  new Date(Date.now() - n * 24 * 60 * 60 * 1000).toISOString();

export const mockSubscription: NewsletterSubscription = {
  subscribed: false,
  changed_at: null,
  wording_version: null,
};

/** `PUT /newsletter/subscription {subscribed, wording_version}`. */
export async function mockSetSubscription(
  subscribed: boolean,
  wordingVersion: number
): Promise<NewsletterSubscription> {
  await wait();
  return {
    subscribed,
    changed_at: new Date().toISOString(),
    wording_version: subscribed ? wordingVersion : null,
  };
}

/** `POST /public/newsletter/subscribe`: always 202, whatever the address. */
export async function mockPublicSubscribe(): Promise<number> {
  await wait(600);
  return 202;
}

/**
 * `GET /public/newsletter/confirm?token=` and `POST /public/newsletter/unsubscribe`.
 * The token `invalid` simulates a bad or expired one.
 */
export async function mockTokenAction(
  token: string
): Promise<"ok" | "invalid"> {
  await wait(500);
  return token === "invalid" ? "invalid" : "ok";
}

export const mockSubscribers: NewsletterSubscriberOut[] = [
  {
    id: 4,
    email: "parent.eleve@example.org",
    name: "Sophie R.",
    status: "active",
    created_at: daysAgo(40),
    confirmed_at: daysAgo(40),
  },
  {
    id: 3,
    email: "mairie-culture@example.org",
    name: "Service culture",
    status: "active",
    created_at: daysAgo(90),
    confirmed_at: daysAgo(89),
  },
  {
    id: 2,
    email: "curieux@example.org",
    name: null,
    status: "pending",
    created_at: daysAgo(2),
    confirmed_at: null,
  },
  {
    id: 1,
    email: "ancien.benevole@example.org",
    name: "Marc",
    status: "active",
    created_at: daysAgo(300),
    confirmed_at: daysAgo(299),
  },
];

export async function mockDeleteSubscriber(): Promise<void> {
  await wait();
}

/**
 * `GET /newsletter/{id}/web`: the sent newsletter as the backend rendered it
 * (markdown-it, nh3, the branded template). Logged-in members only; reading it
 * isn't receiving it, so no consent is needed.
 */
export async function mockNewsletterWeb(
  id: number
): Promise<{ subject: string; sent_at: string; html: string } | null> {
  await wait(0);
  if (id !== 1) return null;
  return {
    subject: "La lettre de novembre",
    sent_at: daysAgo(8),
    html: `<!doctype html><html lang="fr"><head><meta charset="utf-8"><style>
body{font-family:system-ui,sans-serif;margin:0;background:#f3f6f5;color:#1d2a33}
.wrap{max-width:600px;margin:0 auto;background:#fff;padding:32px}
h1{color:#0f9d74;font-size:24px}h2{font-size:18px;margin-top:28px}
a{color:#0f9d74}.foot{font-size:12px;color:#6b7b85;margin-top:32px;border-top:1px solid #e3e8e6;padding-top:12px}
</style></head><body><div class="wrap">
<h1>La lettre de novembre</h1>
<p>Bonjour à toutes et à tous,</p>
<p>Le mois a été riche : <strong>forum des associations</strong>, première soirée jeux et lancement des ateliers du jeudi.</p>
<h2>À venir</h2>
<ul><li>Assemblée générale le 12 décembre</li><li>Collecte solidaire du 15 au 20 décembre</li></ul>
<blockquote>Merci aux 24 bénévoles qui ont tenu le stand !</blockquote>
<p>À bientôt,<br>Le bureau</p>
<p class="foot">Vous recevez cette lettre car vous y êtes abonné. <a href="#">Se désabonner</a></p>
</div></body></html>`,
  };
}

// --- #261: newsletters, images, audience and sending ---
// The list, editor and sending (#262-#264) keep their state here, in the
// browser: wiring means server actions on the /newsletter/ routes.

const hoursFromNow = (n: number) =>
  new Date(Date.now() + n * 60 * 60 * 1000).toISOString();

const newsletters: NewsletterOut[] = [
  {
    id: 3,
    author: mockMember(2),
    subject: "Assemblée générale : ordre du jour",
    body_md:
      "# Assemblée générale\n\nRendez-vous le **12 décembre à 19 h** à la salle des fêtes.\n\n## Ordre du jour\n\n1. Rapport moral\n2. Rapport financier\n3. Élection du bureau\n",
    audience: { members: true, event_ids: [], external: false },
    status: "draft",
    scheduled_at: null,
    sent_by: null,
    started_at: null,
    finished_at: null,
    recipients_count: 0,
    sent_count: 0,
    failed_count: 0,
    created_at: daysAgo(1),
    updated_at: daysAgo(0),
  },
  {
    id: 2,
    author: mockMember(3),
    subject: "Collecte solidaire de décembre",
    body_md:
      "Du **15 au 20 décembre**, nous collectons jouets et vêtements chauds.\n\n> Déposez vos dons au local, du lundi au vendredi.\n",
    audience: { members: true, event_ids: [], external: true },
    status: "scheduled",
    scheduled_at: hoursFromNow(72),
    sent_by: null,
    started_at: null,
    finished_at: null,
    recipients_count: 0,
    sent_count: 0,
    failed_count: 0,
    created_at: daysAgo(4),
    updated_at: daysAgo(2),
  },
  {
    id: 1,
    author: mockMember(2),
    subject: "La lettre de novembre",
    body_md:
      "Bonjour à toutes et à tous,\n\nLe mois a été riche : **forum des associations**, première soirée jeux et lancement des ateliers du jeudi.\n",
    audience: { members: true, event_ids: [], external: true },
    status: "sent",
    scheduled_at: null,
    sent_by: mockMember(1),
    started_at: daysAgo(8),
    finished_at: daysAgo(8),
    recipients_count: 57,
    sent_count: 56,
    failed_count: 1,
    created_at: daysAgo(10),
    updated_at: daysAgo(8),
  },
];
let nextNewsletterId = 100;
const clone = (n: NewsletterOut): NewsletterOut => structuredClone(n);

/** `GET /newsletter/?status=`, newest first. */
export async function mockListNewsletters(): Promise<NewsletterOut[]> {
  await wait();
  return newsletters.map(clone);
}

export async function mockGetNewsletter(
  id: number
): Promise<NewsletterOut | null> {
  await wait(200);
  const n = newsletters.find((x) => x.id === id);
  return n ? clone(n) : null;
}

/** `POST /newsletter/`: an empty draft, audience members by default. */
export async function mockCreateNewsletter(
  author: MemberCard
): Promise<NewsletterOut> {
  await wait();
  const now = new Date().toISOString();
  const n: NewsletterOut = {
    id: nextNewsletterId++,
    author,
    subject: "",
    body_md: "",
    audience: { members: true, event_ids: [], external: false },
    status: "draft",
    scheduled_at: null,
    sent_by: null,
    started_at: null,
    finished_at: null,
    recipients_count: 0,
    sent_count: 0,
    failed_count: 0,
    created_at: now,
    updated_at: now,
  };
  newsletters.unshift(n);
  return clone(n);
}

type Result = { ok: true; data: NewsletterOut } | { ok: false; error: string };

function editable(id: number): NewsletterOut | string {
  const n = newsletters.find((x) => x.id === id);
  if (!n) return "Newsletter introuvable.";
  if (n.status !== "draft" && n.status !== "scheduled")
    return "Cette newsletter n’est plus modifiable.";
  return n;
}

/**
 * `PATCH /newsletter/{id}`. Editing a scheduled newsletter returns it to
 * draft, so nothing leaves with content nobody confirmed again.
 */
export async function mockSaveNewsletter(
  id: number,
  patch: Pick<NewsletterOut, "subject" | "body_md" | "audience">
): Promise<Result> {
  await wait();
  const n = editable(id);
  if (typeof n === "string") return { ok: false, error: n };
  Object.assign(n, structuredClone(patch), {
    status: "draft",
    scheduled_at: null,
    updated_at: new Date().toISOString(),
  });
  return { ok: true, data: clone(n) };
}

/** `DELETE /newsletter/{id}`: drafts only. */
export async function mockDeleteNewsletter(id: number): Promise<boolean> {
  await wait();
  const i = newsletters.findIndex((x) => x.id === id);
  if (i < 0 || newsletters[i].status !== "draft") return false;
  newsletters.splice(i, 1);
  return true;
}

/** `POST /newsletter/{id}/test`: to the caller's own address only. */
export async function mockSendTest(): Promise<void> {
  await wait(700);
}

/** `POST /newsletter/{id}/schedule {at}` (senders). */
export async function mockSchedule(id: number, at: Date): Promise<Result> {
  await wait();
  const n = editable(id);
  if (typeof n === "string") return { ok: false, error: n };
  if (at.getTime() <= Date.now())
    return { ok: false, error: "Choisissez une date à venir." };
  Object.assign(n, { status: "scheduled", scheduled_at: at.toISOString() });
  return { ok: true, data: clone(n) };
}

/**
 * `POST /newsletter/{id}/send` (senders). The P3 poller resolves recipients
 * when it starts, then works through them; here it simply finishes later.
 */
export async function mockSendNow(
  id: number,
  sender: MemberCard,
  recipients: number
): Promise<Result> {
  await wait();
  const n = editable(id);
  if (typeof n === "string") return { ok: false, error: n };
  Object.assign(n, {
    status: "sending",
    scheduled_at: null,
    sent_by: sender,
    started_at: new Date().toISOString(),
    recipients_count: recipients,
  });
  setTimeout(() => {
    Object.assign(n, {
      status: "sent",
      finished_at: new Date().toISOString(),
      sent_count: recipients,
    });
  }, 8000);
  return { ok: true, data: clone(n) };
}

/** `POST /newsletter/{id}/cancel`: only until sending starts. */
export async function mockCancelNewsletter(id: number): Promise<Result> {
  await wait();
  const n = newsletters.find((x) => x.id === id);
  if (!n || n.status !== "scheduled")
    return { ok: false, error: "Seul un envoi programmé peut être annulé." };
  Object.assign(n, { status: "canceled", scheduled_at: null });
  return { ok: true, data: clone(n) };
}

// Images: the server re-encodes them (Pillow, EXIF stripped) and the editor
// loads them through `GET /newsletter/image/{id}`. Here they stay data URLs,
// which the sandboxed preview iframe can display too.
const images = new Map<number, NewsletterImageOut & { url: string }>();
let nextImageId = 1;

export async function mockUploadImage(
  file: File
): Promise<NewsletterImageOut | string> {
  if (
    !["image/jpeg", "image/png", "image/gif", "image/webp"].includes(file.type)
  )
    return "Format non pris en charge : JPEG, PNG, GIF ou WebP.";
  if (file.size > NEWSLETTER_IMAGE_MAX_BYTES)
    return "Image trop lourde : 1 Mo au plus.";
  const url = await new Promise<string>((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });
  const img = {
    id: nextImageId++,
    filename: file.name,
    content_type: file.type === "image/webp" ? "image/jpeg" : file.type,
    size: file.size,
    url,
  };
  images.set(img.id, img);
  return img;
}

export function mockImage(id: number) {
  return images.get(id) ?? null;
}

// Audience estimate. Members count only if they opted in AND hold a current
// membership; registrants only if they opted in; externals only once active.
const optedIn = (id: number) => id % 3 !== 0;
const MEMBER_IDS = Array.from({ length: 48 }, (_, i) => i + 1).filter(optedIn);

export type AudienceEstimate = {
  members: number;
  events: number;
  external: number;
  total: number;
};

/** An estimate for the picker; recipients are resolved again when sending starts. */
export async function mockEstimateAudience(
  audience: NewsletterAudience,
  events: Pick<EventOut, "id" | "registered_count">[]
): Promise<AudienceEstimate> {
  await wait(150);
  // EventOut only carries counts, so registrants are estimated from them; when
  // members are picked too, every registrant (a member) is already in.
  const fromEvents = events
    .filter((e) => audience.event_ids.includes(e.id))
    .reduce((n, e) => n + Math.round((e.registered_count * 2) / 3), 0);
  const members = audience.members ? MEMBER_IDS.length : 0;
  const external = audience.external
    ? mockSubscribers.filter((s) => s.status === "active").length
    : 0;
  return {
    members,
    events: fromEvents,
    external,
    total: (audience.members ? members : fromEvents) + external,
  };
}
