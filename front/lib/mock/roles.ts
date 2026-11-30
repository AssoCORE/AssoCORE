import type { RoleChangeOut } from "@/lib/types";

// Stand-in for #178's role routes. Wiring R1 means replacing these two exports
// with `apiJson` calls in `lib/actions.ts` and the page.

const hoursAgo = (n: number) =>
  new Date(Date.now() - n * 60 * 60 * 1000).toISOString();

export function mockRoleHistory(userId: number): RoleChangeOut[] {
  return [
    {
      id: userId * 10 + 2,
      role: "staff",
      action: "grant",
      changed_by: { id: 1, firstname: "Admin", name: "AssoCORE" },
      created_at: hoursAgo(26),
    },
    {
      id: userId * 10 + 1,
      role: "member",
      action: "grant",
      changed_by: null,
      created_at: hoursAgo(24 * 40),
    },
  ];
}

/**
 * Mirrors the server's rules so the preview behaves like the real thing:
 * `member` can't be removed, and an admin can't drop their own admin role here
 * since the preview can't know whether another admin exists (the server answers 409).
 */
export async function mockSetRoles(
  roles: string[],
  { removesOwnAdmin }: { removesOwnAdmin: boolean }
): Promise<{ ok: true } | { ok: false; error: string }> {
  await new Promise((r) => setTimeout(r, 400));
  if (!roles.includes("member"))
    return { ok: false, error: "Le rôle Membre ne peut pas être retiré." };
  if (removesOwnAdmin)
    return {
      ok: false,
      error:
        "Impossible de retirer le dernier admin : nommez d'abord un autre admin.",
    };
  return { ok: true };
}
