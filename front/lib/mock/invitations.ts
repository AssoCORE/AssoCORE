import type {
  InvitationAccept,
  InvitationOut,
  PublicInvitationOut,
} from "@/lib/types";

// Stand-in for #187's invitation routes. Wiring A2 means server actions in
// lib/actions.ts for the admin side, and a BFF route for the public accept
// (it sets the auth cookies from the returned token pair, like /api/auth/login).

const wait = (ms = 400) => new Promise((r) => setTimeout(r, ms));
const daysFromNow = (n: number) =>
  new Date(Date.now() + n * 24 * 60 * 60 * 1000).toISOString();

export const INVITE_EXPIRE_DAYS = 7;
export const BULK_INVITE_MAX = 200;

const admin = { id: 1, firstname: "Admin", name: "AssoCORE" };

export const mockInvitations: InvitationOut[] = [
  {
    id: 3,
    email: "camille.martin@example.org",
    roles: ["staff"],
    invited_by: admin,
    status: "pending",
    expires_at: daysFromNow(5),
    created_at: daysFromNow(-2),
  },
  {
    id: 2,
    email: "lea.dupont@example.org",
    roles: [],
    invited_by: admin,
    status: "pending",
    expires_at: daysFromNow(1),
    created_at: daysFromNow(-6),
  },
  {
    id: 1,
    email: "hugo.bernard@example.org",
    roles: [],
    invited_by: null,
    status: "expired",
    expires_at: daysFromNow(-3),
    created_at: daysFromNow(-10),
  },
];

let nextId = 100;

/** `POST /invitation/` or `/bulk`; an address that already has an account is a 409. */
export async function mockInvite(
  emails: string[],
  roles: string[]
): Promise<{ created: InvitationOut[]; conflicts: string[] }> {
  await wait();
  const conflicts = emails.filter((e) => e.endsWith("@assocore.fr"));
  const created = emails
    .filter((e) => !conflicts.includes(e))
    .map((email) => ({
      id: nextId++,
      email,
      roles,
      invited_by: admin,
      status: "pending" as const,
      expires_at: daysFromNow(INVITE_EXPIRE_DAYS),
      created_at: new Date().toISOString(),
    }));
  return { created, conflicts };
}

/** `POST /invitation/{id}/resend`: a new token, so a fresh expiry. */
export async function mockResend(inv: InvitationOut): Promise<InvitationOut> {
  await wait();
  return {
    ...inv,
    status: "pending",
    expires_at: daysFromNow(INVITE_EXPIRE_DAYS),
  };
}

export async function mockRevoke(inv: InvitationOut): Promise<InvitationOut> {
  await wait();
  return { ...inv, status: "revoked" };
}

/**
 * `GET /public/invitation/{token}`. The tokens `expired` and `used` simulate
 * the two dead states; any other token is a valid invitation.
 */
export async function mockPublicInvitation(
  token: string
): Promise<PublicInvitationOut | "expired" | "used"> {
  await wait(0);
  if (token === "expired") return "expired";
  if (token === "used") return "used";
  return { email: "nouveau.membre@example.org", inviter_firstname: "Camille" };
}

/** `POST /public/invitation/{token}/accept`; `taken` as username simulates the 409. */
export async function mockAccept(
  token: string,
  body: InvitationAccept
): Promise<{ ok: true } | { ok: false; error: string }> {
  await wait(600);
  if (token === "used")
    return { ok: false, error: "Cette invitation a déjà été utilisée." };
  if (body.username === "taken")
    return { ok: false, error: "Ce nom d’utilisateur est déjà pris." };
  return { ok: true };
}
