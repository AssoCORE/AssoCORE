"use server";

import { revalidatePath } from "next/cache";
import { cookies } from "next/headers";

import { type ActionResult, apiJson, query, toActionError } from "@/lib/api";
import { ACCESS_COOKIE, REFRESH_COOKIE } from "@/lib/auth/cookies";
import type {
  BulkInviteResult,
  EventOut,
  InvitationOut,
  MemberCard,
  NcLinkInit,
  NcLinkPoll,
  NotificationOut,
  Page,
  RegistrantOut,
  SharedFolderAdminOut,
  SharedFolderIn,
  StorageNode,
} from "@/lib/types";

// Server Actions: they run on the Next.js server, so they read the httpOnly
// access token from cookies and call FastAPI server-to-server — the browser
// never sees a JWT. Every permission check is the backend's; nothing here
// assumes the caller is allowed.

async function run(
  fn: () => Promise<unknown>,
  ...paths: string[]
): Promise<ActionResult> {
  try {
    await fn();
  } catch (err) {
    return toActionError(err);
  }
  for (const p of paths) revalidatePath(p, "layout");
  return { ok: true };
}

/** Like `run`, but hands the backend's response back to the caller. */
async function runWith<T>(
  fn: () => Promise<T>,
  ...paths: string[]
): Promise<ActionResult<T>> {
  let data: T;
  try {
    data = await fn();
  } catch (err) {
    return toActionError(err);
  }
  for (const p of paths) revalidatePath(p, "layout");
  return { ok: true, data } as ActionResult<T>;
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  body: body === undefined ? undefined : JSON.stringify(body),
});

// --- Events ---

/** Mirrors `EventCreate` / `EventUpdate`; datetimes are naive ISO strings. */
export type EventInput = {
  title: string;
  description: string | null;
  start_date: string;
  end_date: string;
  /** null: no limit. */
  registrations_limits: number | null;
};

export async function registerForEvent(eventId: number) {
  return run(
    () => apiJson(`/event/${eventId}/register`, { method: "POST" }),
    "/"
  );
}

export async function unregisterFromEvent(eventId: number) {
  return run(
    () => apiJson(`/event/${eventId}/register`, { method: "DELETE" }),
    "/"
  );
}

export async function createEvent(body: EventInput) {
  return runWith(() => apiJson<EventOut>("/event/", json("POST", body)), "/");
}

export async function updateEvent(eventId: number, body: Partial<EventInput>) {
  return runWith(
    () => apiJson<EventOut>(`/event/${eventId}`, json("PUT", body)),
    "/"
  );
}

/** JPEG or PNG; the backend re-encodes it, which drops the location data. */
export async function setEventPhoto(eventId: number, form: FormData) {
  return runWith(
    () =>
      apiJson<EventOut>(`/event/${eventId}/photo`, {
        method: "POST",
        body: form,
      }),
    "/"
  );
}

export async function removeEventPhoto(eventId: number) {
  return runWith(
    () => apiJson<EventOut>(`/event/${eventId}/photo`, { method: "DELETE" }),
    "/"
  );
}

export async function deleteEvent(eventId: number) {
  return run(() => apiJson(`/event/${eventId}`, { method: "DELETE" }), "/");
}

export async function checkInUser(eventId: number, userId: number) {
  return run(
    () => apiJson(`/event/${eventId}/checkin/${userId}`, { method: "POST" }),
    "/"
  );
}

export async function undoCheckIn(eventId: number, userId: number) {
  return run(
    () => apiJson(`/event/${eventId}/checkin/${userId}`, { method: "DELETE" }),
    "/"
  );
}

/** Who registered, with their check-in: the event's organisers only (403 otherwise). */
export async function listRegistrants(eventId: number, q?: string) {
  return runWith(() =>
    apiJson<Page<RegistrantOut>>(
      `/event/${eventId}/registrants${query({ q, limit: 200 })}`
    )
  );
}

/** Event staff: the creator, the `staff` role and admins. Returns the updated event. */
export async function addEventStaff(eventId: number, userId: number) {
  return runWith(
    () =>
      apiJson<EventOut>(`/event/${eventId}/staff/${userId}`, {
        method: "POST",
      }),
    "/"
  );
}

export async function removeEventStaff(eventId: number, userId: number) {
  return runWith(
    () =>
      apiJson<EventOut>(`/event/${eventId}/staff/${userId}`, {
        method: "DELETE",
      }),
    "/"
  );
}

// --- Invitations (staff and admins) ---

/**
 * One address goes through `POST /invitation/` (which takes roles, admins only);
 * a list through `/bulk` (members only, skipping who can't be invited).
 */
export async function inviteMembers(
  emails: string[],
  roles: string[]
): Promise<ActionResult<BulkInviteResult>> {
  if (emails.length === 1) {
    const res = await runWith(() =>
      apiJson<InvitationOut>(
        "/invitation/",
        json("POST", { email: emails[0], roles })
      )
    );
    return res.ok
      ? { ok: true, data: { invited: [res.data], skipped: [] } }
      : res;
  }
  return runWith(() =>
    apiJson<BulkInviteResult>("/invitation/bulk", json("POST", { emails }))
  );
}

export async function resendInvitation(id: number) {
  return runWith(() =>
    apiJson<InvitationOut>(`/invitation/${id}/resend`, { method: "POST" })
  );
}

export async function revokeInvitation(id: number) {
  return runWith(() =>
    apiJson<InvitationOut>(`/invitation/${id}/revoke`, { method: "POST" })
  );
}

// --- Member directory ---

/** `GET /directory/`: names and usernames only, open to every member. */
export async function searchDirectory(q: string) {
  return runWith(() =>
    apiJson<Page<MemberCard>>(`/directory/${query({ q, limit: 8 })}`)
  );
}

// --- Profile / account ---

// Mirrors UserUpdate. No username: it can't change once the account exists (#198).
export type ProfileUpdate = {
  firstname?: string;
  name?: string;
  mail?: string;
  phone?: string;
  birth_date?: string;
  password?: string;
};

export async function updateMe(body: ProfileUpdate) {
  return run(() => apiJson("/user/me", json("PUT", body)), "/");
}

/** Deletes the account (and its Nextcloud one), then drops the now-useless session cookies. */
export async function deleteMe(): Promise<ActionResult> {
  const res = await run(() => apiJson("/user/me", { method: "DELETE" }));
  if (res.ok) {
    const store = await cookies();
    store.delete(ACCESS_COOKIE);
    store.delete(REFRESH_COOKIE);
  }
  return res;
}

// --- Notifications ---

export async function markNotificationRead(id: number) {
  return run(
    () => apiJson(`/user/notification/read/${id}`, { method: "PUT" }),
    "/"
  );
}

export async function markNotificationUnread(id: number) {
  return run(
    () => apiJson(`/user/notification/unread/${id}`, { method: "PUT" }),
    "/"
  );
}

export async function markAllNotificationsRead() {
  return run(
    () => apiJson("/user/notification/read-all", { method: "PUT" }),
    "/"
  );
}

export async function deleteNotification(id: number) {
  return run(
    () => apiJson(`/user/notification/${id}`, { method: "DELETE" }),
    "/"
  );
}

/** Staff/admin: notify one user. */
export async function sendNotification(userId: number, message: string) {
  return run(() =>
    apiJson("/user/notification/", json("POST", { user_id: userId, message }))
  );
}

/** Admin: notify everyone, or only the holders of `role`. Returns how many were sent. */
export async function broadcastNotification(
  message: string,
  role: string | null = null
) {
  return runWith(
    async () =>
      (
        await apiJson<{ sent: number }>(
          "/user/notification/broadcast",
          json("POST", { message, role })
        )
      ).sent,
    "/"
  );
}

// --- Reminders ---

export async function createReminder(body: {
  date: string;
  title: string;
  description: string | null;
}) {
  return run(() => apiJson("/user/reminder/", json("POST", body)), "/");
}

export async function deleteReminder(id: number) {
  return run(() => apiJson(`/user/reminder/${id}`, { method: "DELETE" }), "/");
}

export async function deleteAllReminders() {
  return run(() => apiJson("/user/reminder/", { method: "DELETE" }), "/");
}

// --- Storage (Nextcloud, as the current user) ---

export async function deleteStorageNode(path: string) {
  return run(
    () => apiJson(`/storage/${query({ path })}`, { method: "DELETE" }),
    "/file"
  );
}

export async function setFavourite(path: string, value: boolean) {
  return run(
    () =>
      apiJson(`/storage/favourite${query({ path, value: String(value) })}`, {
        method: "POST",
      }),
    "/file"
  );
}

export async function createFolder(path: string) {
  return run(() => apiJson("/storage/folder", json("POST", { path })), "/file");
}

/** Also used to rename: same folder, new name. Never overwrites. */
export async function moveStorageNode(src: string, dst: string) {
  return run(
    () =>
      apiJson<StorageNode>(
        "/storage/move",
        json("POST", { src, dst, overwrite: false })
      ),
    "/file"
  );
}

export async function copyStorageNode(src: string, dst: string) {
  return run(
    () =>
      apiJson<StorageNode>(
        "/storage/copy",
        json("POST", { src, dst, overwrite: false })
      ),
    "/file"
  );
}

// --- Nextcloud account link (Login Flow v2) ---

export async function startNextcloudLink() {
  return runWith(() =>
    apiJson<NcLinkInit>("/nextcloud/link/init", { method: "POST" })
  );
}

// No revalidation here: it would re-render the page on every poll. The caller
// refreshes once the link is done.
export async function pollNextcloudLink(handle: string) {
  return runWith(() =>
    apiJson<NcLinkPoll>(`/nextcloud/link/poll/${encodeURIComponent(handle)}`)
  );
}

export async function unlinkNextcloud() {
  return run(
    () => apiJson("/nextcloud/link", { method: "DELETE" }),
    "/profile"
  );
}

// --- Admin ---

export async function deleteUser(userId: number) {
  return run(
    () => apiJson(`/user/${userId}`, { method: "DELETE" }),
    "/adminUser"
  );
}

export async function setNextcloudUserEnabled(
  username: string,
  enabled: boolean
) {
  return run(
    () =>
      apiJson(
        `/nextcloud/users/${encodeURIComponent(username)}/${enabled ? "enable" : "disable"}`,
        {
          method: "PUT",
        }
      ),
    "/adminStorage"
  );
}

// --- Roles (#178) ---

/** The full desired set; the backend keeps `member` and refuses removing the last admin. */
export async function setUserRoles(userId: number, roles: string[]) {
  return run(
    () =>
      apiJson(`/user/${userId}/roles`, {
        method: "PUT",
        body: JSON.stringify({ roles }),
      }),
    `/adminUser/${userId}`
  );
}

/** A notification just announced by the real-time stream, which carries only its ID. */
export async function findNotification(
  id: number
): Promise<NotificationOut | null> {
  const page = await apiJson<Page<NotificationOut>>(
    "/user/notification/?limit=8"
  ).catch(() => null);
  return page?.items.find((n) => n.id === id) ?? null;
}

/** Nextcloud Office: an editor to embed (`embed`) or a link for a new tab (`tab`). */
export type OfficeKind = "document" | "spreadsheet" | "presentation";

/** An empty file from Nextcloud's template, in Office's format (.docx…). */
export async function createOfficeFile(
  dir: string,
  name: string,
  kind: OfficeKind
) {
  return runWith(
    () =>
      apiJson<StorageNode>(
        "/storage/office/new",
        json("POST", { dir, name, kind })
      ),
    "/file"
  );
}

export type OfficeOpen =
  | {
      mode: "embed";
      url_src: string;
      wopi_src: string;
      access_token: string;
      access_token_ttl: number;
    }
  | { mode: "tab"; url: string; expires_at: string };

export async function openInOffice(
  path: string
): Promise<ActionResult<OfficeOpen>> {
  try {
    const data = await apiJson<OfficeOpen>(
      "/storage/office/open",
      json("POST", { path })
    );
    return { ok: true, data } as ActionResult<OfficeOpen>;
  } catch (err) {
    return toActionError(err);
  }
}

// --- Shared folders (#250) ---

export async function saveSharedFolder(
  body: SharedFolderIn,
  id?: number
): Promise<ActionResult<SharedFolderAdminOut>> {
  try {
    const data = await apiJson<SharedFolderAdminOut>(
      id ? `/storage/shared-folders/${id}` : "/storage/shared-folders/",
      json(id ? "PUT" : "POST", body)
    );
    revalidatePath("/adminStorage");
    return { ok: true, data };
  } catch (err) {
    return toActionError(err);
  }
}

export async function deleteSharedFolder(id: number) {
  return run(
    () => apiJson(`/storage/shared-folders/${id}`, { method: "DELETE" }),
    "/adminStorage"
  );
}
