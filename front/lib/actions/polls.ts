"use server";

import { type ActionResult, apiJson, toActionError } from "@/lib/api";
import type { Page, PollCreate, PollOut } from "@/lib/types";

// Polls (#231). The server applies the visibility rules to every answer.

async function run<T>(call: () => Promise<T>): Promise<ActionResult<T>> {
  try {
    return { ok: true, data: await call() } as ActionResult<T>;
  } catch (err) {
    return toActionError(err);
  }
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  body: JSON.stringify(body),
});

export async function listPolls(status: "open" | "closed") {
  return run(
    async () =>
      (await apiJson<Page<PollOut>>(`/poll/?status=${status}&limit=100`)).items
  );
}

export async function getPoll(id: number) {
  return run(() => apiJson<PollOut>(`/poll/${id}`));
}

export async function savePoll(body: PollCreate, id?: number) {
  return run(() =>
    id
      ? apiJson<PollOut>(`/poll/${id}`, json("PUT", body))
      : apiJson<PollOut>("/poll/", json("POST", body))
  );
}

export async function vote(id: number, optionIds: number[]) {
  return run(() =>
    apiJson<PollOut>(
      `/poll/${id}/vote`,
      json("POST", { option_ids: optionIds })
    )
  );
}

export async function closePoll(id: number) {
  return run(() => apiJson<PollOut>(`/poll/${id}/close`, { method: "POST" }));
}

export async function deletePoll(id: number) {
  return run(() => apiJson<void>(`/poll/${id}`, { method: "DELETE" }));
}
