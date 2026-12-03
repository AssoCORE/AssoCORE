import {
  hasRole,
  ROLE_ADMIN,
  ROLE_COMMUNICATION,
  ROLE_STAFF,
  ROLE_TREASURER,
} from "@/lib/roles";
import type {
  QuotaOut,
  Role,
  SharedFolderAdminOut,
  SharedFolderOut,
  SharedFolderPermission,
} from "@/lib/types";

// Stand-in for #249 / #250. Wiring F7 means: quotas and shared folders from
// `/storage/`, Office through `POST /storage/office/open`, and the admin
// pages through `/storage/shared-folders` and #174's summary routes.

const GB = 1024 ** 3;
const wait = (ms = 300) => new Promise((r) => setTimeout(r, ms));

/**
 * #250 enforces personal quotas; until then members still have a Nextcloud
 * space, so the "no personal space at quota 0" view stays off. Flip it when
 * wiring F7.
 */
export const QUOTAS_ENFORCED = false;

/** The P4 settings keys `nc_quota_<role>`: members get no personal space by default. */
export const mockRoleQuotas: Record<string, number> = {
  member: 0,
  staff: 2 * GB,
  communication: 2 * GB,
  treasurer: 2 * GB,
  admin: 2 * GB,
};

/** A user gets the largest quota among their roles. */
export function mockQuotaFor(user: { roles: Role[] }): QuotaOut {
  const total = Math.max(
    ...user.roles.map((r) => mockRoleQuotas[r.name] ?? 0),
    0
  );
  return { used_bytes: Math.round(total * 0.37), total_bytes: total };
}

const folders: SharedFolderAdminOut[] = [
  {
    id: 1,
    name: "Tous",
    quota_bytes: 10 * GB,
    used_bytes: 3.2 * GB,
    roles: [
      { role: "member", permission: "read" },
      { role: "staff", permission: "write" },
    ],
  },
  {
    id: 2,
    name: "Staff",
    quota_bytes: 5 * GB,
    used_bytes: 1.1 * GB,
    roles: [{ role: "staff", permission: "write" }],
  },
  {
    id: 3,
    name: "Bureau",
    quota_bytes: null,
    used_bytes: 0.4 * GB,
    roles: [
      { role: "admin", permission: "write" },
      { role: "treasurer", permission: "write" },
    ],
  },
];

const rank: Record<SharedFolderPermission, number> = {
  read: 1,
  write: 2,
  manage: 3,
};

/** Folders the user reaches through their roles, with their best permission. */
export function mockSharedFoldersFor(user: {
  roles: Role[];
}): SharedFolderOut[] {
  const mine = new Set(user.roles.map((r) => r.name));
  return folders.flatMap((f) => {
    const perms = f.roles
      .filter((r) => mine.has(r.role))
      .map((r) => r.permission);
    if (perms.length === 0) return [];
    const best = perms.sort((a, b) => rank[b] - rank[a])[0];
    return [
      {
        id: f.id,
        name: f.name,
        permission: best,
        quota_bytes: f.quota_bytes,
        used_bytes: f.used_bytes,
      },
    ];
  });
}

export const mockSharedFoldersAdmin = () =>
  folders.map((f) => ({ ...f, roles: [...f.roles] }));

export async function mockSaveSharedFolder(
  folder: SharedFolderAdminOut
): Promise<SharedFolderAdminOut> {
  await wait();
  return folder.id > 0 ? folder : { ...folder, id: Date.now() };
}

export async function mockDeleteSharedFolder(): Promise<void> {
  await wait();
}

/** `POST /storage/office/open {path}` → `{url, expires_at}`; the spike (#248) decides iframe or new tab. */
export async function mockOfficeOpen(): Promise<{
  url: string;
  expires_at: string;
} | null> {
  await wait(500);
  return null;
}

export const OFFICE_EXTENSIONS = /\.(docx?|odt|xlsx?|ods|csv|pptx|odp)$/i;

/** Per-member usage for #174, until its summary route exists. */
export function mockUsageOf(username: string, isPrivileged: boolean) {
  const seed = [...username].reduce((n, c) => n + c.charCodeAt(0), 0);
  const quota = isPrivileged ? 2 * GB : 0;
  return { used: quota ? Math.round(((seed % 90) / 100) * quota) : 0, quota };
}

export function privilegedRoles(user: { roles: Role[] }) {
  return hasRole(
    user,
    ROLE_ADMIN,
    ROLE_STAFF,
    ROLE_TREASURER,
    ROLE_COMMUNICATION
  );
}
