import "server-only";
import { cookies } from "next/headers";

import { ACCESS_COOKIE } from "@/lib/auth/cookies";
import { BackendError, backendFetch } from "@/lib/backend";

/**
 * Authenticated server-to-server call to FastAPI with the caller's access token.
 *
 * Usable from Server Components, Route Handlers and Server Actions. Token refresh
 * is not handled here: `proxy.ts` already refreshed it before this request reached us.
 */
export async function apiFetch(
  path: string,
  init?: RequestInit
): Promise<Response> {
  const store = await cookies();
  const token = store.get(ACCESS_COOKIE)?.value;
  return backendFetch(path, {
    ...init,
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers ?? {}),
    },
  });
}

/** Like `apiFetch`, but parses JSON and throws `BackendError` on any non-2xx. */
export async function apiJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await apiFetch(path, init);
  if (!res.ok) {
    const { detail, missing } = await readError(res);
    throw new BackendError(res.status, detail, missing);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/** FastAPI's `detail` is a string, or a list of validation errors on a 422. */
export async function readDetail(res: Response): Promise<string> {
  return (await readError(res)).detail;
}

/** The detail, plus the `missing` keys of a structured 409 (`{message, missing}`). */
async function readError(
  res: Response
): Promise<{ detail: string; missing?: string[] }> {
  try {
    const body = await res.json();
    const detail = body?.detail;
    if (typeof detail === "string") return { detail };
    if (typeof detail?.message === "string")
      return {
        detail: detail.message,
        missing: Array.isArray(detail.missing) ? detail.missing : undefined,
      };
    if (Array.isArray(detail)) {
      return {
        detail: detail
          .map((d: { loc?: unknown[]; msg?: string }) =>
            [d.loc?.slice(1).join("."), d.msg].filter(Boolean).join(" : ")
          )
          .join(" ; "),
      };
    }
  } catch {
    // not JSON
  }
  return { detail: res.statusText || `Erreur ${res.status}` };
}

export function query(
  params: Record<string, string | number | boolean | undefined | null>
) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (
      value === undefined ||
      value === null ||
      value === "" ||
      value === false
    )
      continue;
    search.set(key, String(value));
  }
  const s = search.toString();
  return s ? `?${s}` : "";
}

export type ActionResult<T = undefined> =
  | (T extends undefined
      ? { ok: true; data?: undefined }
      : { ok: true; data: T })
  | { ok: false; error: string; missing?: string[] };

// The backend's `detail` strings are English; translate the ones a user can hit.
const knownDetails: Record<string, string> = {
  "Event not found": "Évènement introuvable.",
  "Already registered": "Vous êtes déjà inscrit à cet évènement.",
  "Event is full": "Cet évènement est complet.",
  "User not found": "Utilisateur introuvable.",
  "User already checked in": "Présence déjà enregistrée.",
  "File already exists": "Un fichier porte déjà ce nom.",
  "end_date must be after start_date": "La fin doit être après le début.",
  "Unknown or expired handle": "La demande de liaison a expiré, recommencez.",
  "Could not start the Nextcloud login flow":
    "Impossible de joindre Nextcloud.",
  "An account already exists for this email":
    "Un compte existe déjà avec cette adresse.",
  "This email already has a pending invitation: resend it instead":
    "Cette adresse a déjà une invitation en attente : renvoyez-la plutôt.",
  "The invitation was revoked: invite again":
    "Cette invitation a été révoquée : invitez à nouveau.",
  "Already revoked": "Invitation déjà révoquée.",
  "Invitation not found": "Invitation introuvable.",
  "This invitation is invalid or has expired":
    "Cette invitation n’est plus valable.",
  "Username already taken": "Ce nom d’utilisateur est déjà pris.",
  "Document not found": "Document introuvable.",
  "Invoice not found": "Facture introuvable.",
  "Contact not found": "Contact introuvable.",
  "The PDF isn't ready yet, try again shortly":
    "Le PDF est en cours de génération, réessayez dans un instant.",
  "A draft isn't sent": "Un brouillon ne s’envoie pas.",
  "This recipient has no email address":
    "Ce destinataire n’a pas d’adresse email.",
  "This document is being sent right now, try again in a minute":
    "Ce document est en cours d’envoi, réessayez dans une minute.",
  "An invoice needs lines and a positive total":
    "Une facture a besoin de lignes et d’un total positif.",
  "An invoice needs the recipient's address":
    "Une facture a besoin de l’adresse du destinataire.",
  "An invoice needs its due date (due_at)":
    "Une facture a besoin d’une date d’échéance.",
  "Only a draft can be changed": "Seul un brouillon se modifie.",
  "Only an invoice draft can be changed": "Seul un brouillon se modifie.",
  "File storage unavailable": "Stockage indisponible, réessayez plus tard.",
  "The last admin cannot lose the admin role":
    "Impossible de retirer le dernier admin : nommez d’abord un autre admin.",
};

/** Turns a thrown error into a result a Client Component can display. */
export function toActionError(err: unknown): {
  ok: false;
  error: string;
  missing?: string[];
} {
  if (err instanceof BackendError) {
    if (err.missing)
      return {
        ok: false,
        error: "L’identité de l’association est incomplète.",
        missing: err.missing,
      };
    if (err.status === 429)
      return { ok: false, error: "Trop de tentatives, réessayez plus tard." };
    if (err.status === 401)
      return { ok: false, error: "Session expirée, reconnectez-vous." };
    if (err.status === 403)
      return { ok: false, error: "Action non autorisée." };
    if (err.status === 503)
      return { ok: false, error: "Service indisponible, réessayez plus tard." };
    return { ok: false, error: knownDetails[err.detail] ?? err.detail };
  }
  return { ok: false, error: "Service indisponible, réessayez plus tard." };
}
