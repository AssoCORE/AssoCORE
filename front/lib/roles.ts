import type { Role } from "@/lib/auth/types";

// The one place role names live on the frontend. Mirrors back/app/core/roles.py.
//
// Once `GET /role/` lands (#178), the labels can come from it; until then a role
// the backend adds shows under its raw name, via `labelOf()`'s fallback, rather
// than breaking anything.
export const ROLE_ADMIN = "admin";
export const ROLE_STAFF = "staff";
export const ROLE_TREASURER = "treasurer";
export const ROLE_COMMUNICATION = "communication";
export const ROLE_MEMBER = "member";

/** Display order: most powerful first, `member` last since everyone has it. */
export const ROLE_NAMES = [
  ROLE_ADMIN,
  ROLE_STAFF,
  ROLE_TREASURER,
  ROLE_COMMUNICATION,
  ROLE_MEMBER,
] as const;

export const roleLabel: Record<string, string> = {
  [ROLE_ADMIN]: "Admin",
  [ROLE_STAFF]: "Staff",
  [ROLE_TREASURER]: "Trésorier",
  [ROLE_COMMUNICATION]: "Communication",
  [ROLE_MEMBER]: "Membre",
};

/** Plural, lower-case — for sentences like "Notifier les membres". */
export const roleLabelPlural: Record<string, string> = {
  [ROLE_ADMIN]: "admins",
  [ROLE_STAFF]: "membres du staff",
  [ROLE_TREASURER]: "trésoriers",
  [ROLE_COMMUNICATION]: "membres de la communication",
  [ROLE_MEMBER]: "membres",
};

/** What each role unlocks, shown next to the checkbox in the role editor. */
export const roleDescription: Record<string, string> = {
  [ROLE_ADMIN]: "Gère les comptes, les rôles et toute la plateforme.",
  [ROLE_STAFF]: "Organise les évènements et fait l'appel.",
  [ROLE_TREASURER]: "Gère le budget, les paiements et les cotisations.",
  [ROLE_COMMUNICATION]: "Publie dans le fil, les sondages et la newsletter.",
  [ROLE_MEMBER]: "Tout compte est membre : ce rôle ne se retire pas.",
};

export const roleToneClass: Record<string, string> = {
  [ROLE_ADMIN]: "text-role-admin decoration-role-admin",
  [ROLE_STAFF]: "text-role-president decoration-role-president",
  [ROLE_TREASURER]: "text-role-tresorier decoration-role-tresorier",
  [ROLE_COMMUNICATION]: "text-role-communication decoration-role-communication",
  [ROLE_MEMBER]: "text-role-user decoration-role-user",
};

export function hasRole(user: { roles: Role[] }, ...names: string[]): boolean {
  return user.roles.some((r) => names.includes(r.name));
}

export function isAdmin(user: { roles: Role[] }): boolean {
  return hasRole(user, ROLE_ADMIN);
}

export function labelOf(role: Role | string) {
  const name = typeof role === "string" ? role : role.name;
  return roleLabel[name] ?? name;
}

export function initialsOf(...parts: (string | null | undefined)[]) {
  return parts
    .filter((p): p is string => Boolean(p))
    .map((p) => p[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
}

export function fullName(user: { firstname: string; name: string }) {
  return `${user.firstname} ${user.name}`;
}

// F5 newsletter (#259): writers draft, senders also send and manage subscribers.
export const NEWSLETTER_WRITERS = [
  ROLE_STAFF,
  ROLE_COMMUNICATION,
  ROLE_ADMIN,
] as const;
export const NEWSLETTER_SENDERS = [ROLE_COMMUNICATION, ROLE_ADMIN] as const;

// B0 (#269): finance needs treasurer or admin, never admin alone. Inventory
// isn't finance: staff and above manage it (F13).
export const FINANCE_ROLES = [ROLE_TREASURER, ROLE_ADMIN] as const;
export const INVENTORY_MANAGERS = [
  ROLE_STAFF,
  ROLE_COMMUNICATION,
  ROLE_TREASURER,
  ROLE_ADMIN,
] as const;

// F12 (#273): who may ask for a purchase or a reimbursement.
export const EXPENSE_SUBMITTERS = [
  ROLE_STAFF,
  ROLE_COMMUNICATION,
  ROLE_TREASURER,
  ROLE_ADMIN,
] as const;
