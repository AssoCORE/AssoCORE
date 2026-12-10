"use server";

import { revalidatePath } from "next/cache";

import {
  type ActionResult,
  apiJson,
  query,
  readDetail,
  toActionError,
} from "@/lib/api";
import { BackendError, backendFetch } from "@/lib/backend";
import type {
  NewsletterAudience,
  NewsletterImageOut,
  NewsletterOut,
  NewsletterSubscriberOut,
  NewsletterSubscription,
  NewsletterSummary,
  Page,
  RenderedNewsletter,
} from "@/lib/types";

// F5: /newsletter/ for communication and admin roles, /newsletter/subscription
// for each member, /public/newsletter/* without an account.

async function call<T>(fn: () => Promise<T>): Promise<ActionResult<T>> {
  try {
    const data = await fn();
    revalidatePath("/newsletter", "layout");
    return { ok: true, data } as ActionResult<T>;
  } catch (err) {
    return toActionError(err);
  }
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  body: body === undefined ? undefined : JSON.stringify(body),
});

export async function listNewsletters(offset = 0) {
  return call(() =>
    apiJson<Page<NewsletterSummary>>(
      `/newsletter/${query({ limit: 50, offset })}`
    )
  );
}

export async function createNewsletter() {
  return call(() =>
    apiJson<NewsletterOut>(
      "/newsletter/",
      json("POST", {
        subject: "",
        body_md: "",
        audience: { members: true, event_ids: [], external: false },
      })
    )
  );
}

export async function saveNewsletter(
  id: number,
  body: { subject: string; body_md: string; audience: NewsletterAudience }
) {
  return call(() =>
    apiJson<NewsletterOut>(`/newsletter/${id}`, json("PUT", body))
  );
}

export async function deleteNewsletter(id: number) {
  return call(() => apiJson(`/newsletter/${id}`, { method: "DELETE" }));
}

export async function previewNewsletter(id: number) {
  return call(() =>
    apiJson<RenderedNewsletter>(`/newsletter/${id}/preview`, { method: "POST" })
  );
}

/** Sends the draft to the caller's own address. */
export async function sendTestNewsletter(id: number) {
  return call(() =>
    apiJson<{ sent: boolean }>(`/newsletter/${id}/test`, { method: "POST" })
  );
}

export async function scheduleNewsletter(id: number, at: string) {
  return call(() =>
    apiJson<NewsletterOut>(`/newsletter/${id}/schedule`, json("POST", { at }))
  );
}

export async function sendNewsletterNow(id: number) {
  return call(() =>
    apiJson<NewsletterOut>(`/newsletter/${id}/send`, { method: "POST" })
  );
}

export async function cancelNewsletter(id: number) {
  return call(() =>
    apiJson<NewsletterOut>(`/newsletter/${id}/cancel`, { method: "POST" })
  );
}

export async function uploadNewsletterImage(id: number, form: FormData) {
  return call(() =>
    apiJson<NewsletterImageOut>(`/newsletter/${id}/images`, {
      method: "POST",
      body: form,
    })
  );
}

export async function deleteNewsletterImage(imageId: number) {
  return call(() =>
    apiJson(`/newsletter/image/${imageId}`, { method: "DELETE" })
  );
}

// --- Subscribers (external) ---

export async function listSubscribers(q?: string, offset = 0) {
  return call(() =>
    apiJson<Page<NewsletterSubscriberOut>>(
      `/newsletter/subscribers/${query({ q, limit: 50, offset })}`
    )
  );
}

export async function deleteSubscriber(id: number) {
  return call(() =>
    apiJson(`/newsletter/subscribers/${id}`, { method: "DELETE" })
  );
}

// --- The caller's own consent ---

export async function setNewsletterSubscription(subscribed: boolean) {
  return call(() =>
    apiJson<NewsletterSubscription>(
      "/newsletter/subscription",
      json("PUT", { subscribed })
    )
  );
}

// --- Without an account ---

async function publicCall<T>(
  path: string,
  init: RequestInit
): Promise<ActionResult<T>> {
  try {
    const res = await backendFetch(path, init);
    if (!res.ok) throw new BackendError(res.status, await readDetail(res));
    const text = await res.text();
    return {
      ok: true,
      data: (text ? JSON.parse(text) : undefined) as T,
    } as ActionResult<T>;
  } catch (err) {
    return toActionError(err);
  }
}

/** Always succeeds for a valid address: a confirmation email follows. */
export async function subscribeToNewsletter(
  email: string,
  name: string | null
) {
  return publicCall<unknown>(
    "/public/newsletter/subscribe",
    json("POST", { email, name })
  );
}

export async function unsubscribeWithToken(token: string) {
  return publicCall<{ unsubscribed?: boolean }>(
    `/public/newsletter/unsubscribe${query({ token })}`,
    { method: "POST" }
  );
}

export async function getNewsletter(id: number) {
  return call(() => apiJson<NewsletterOut>(`/newsletter/${id}`));
}
