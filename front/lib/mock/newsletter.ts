import type {
  NewsletterSubscriberOut,
  NewsletterSubscription,
} from "@/lib/types";

// Stand-in for #260's consent and subscriber routes. Wiring F5 means server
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
