"use server";

import { revalidatePath } from "next/cache";

import { type ActionResult, apiJson, toActionError } from "@/lib/api";
import type { SettingsOut, SettingsUpdate } from "@/lib/types";

// `/settings/`, admin only. A key left out of the PUT is unchanged.

async function call(fn: () => Promise<SettingsOut>) {
  try {
    const data = await fn();
    revalidatePath("/settings");
    return { ok: true, data } as ActionResult<SettingsOut>;
  } catch (err) {
    return toActionError(err);
  }
}

export async function updateSettings(body: SettingsUpdate) {
  return call(() =>
    apiJson<SettingsOut>("/settings/", {
      method: "PUT",
      body: JSON.stringify(body),
    })
  );
}

/** The logo (any member reads it) or the signature (admins only). */
export async function uploadSettingsImage(
  kind: "logo" | "signature",
  form: FormData
) {
  return call(() =>
    apiJson<SettingsOut>(`/settings/${kind}`, { method: "POST", body: form })
  );
}

export async function deleteSettingsImage(kind: "logo" | "signature") {
  return call(() =>
    apiJson<SettingsOut>(`/settings/${kind}`, { method: "DELETE" })
  );
}
