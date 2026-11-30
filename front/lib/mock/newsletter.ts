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
