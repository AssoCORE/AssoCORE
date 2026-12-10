import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { UserDetail } from "@/components/custom/user-detail";
import { apiJson } from "@/lib/api";
import { BackendError } from "@/lib/backend";
import type { Page, RoleChangeApi, RoleChangeOut, UserOut } from "@/lib/types";

export const metadata: Metadata = { title: "Adhérent" };

// Admin-only: the (admin) layout redirects others, and GET /user/{id} is
// require_admin on the backend regardless.
export default async function AdminUserDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();

  let user: UserOut;
  try {
    user = await apiJson<UserOut>(`/user/${id}`);
  } catch (err) {
    if (err instanceof BackendError && err.status === 404) notFound();
    throw err;
  }

  return <UserDetail user={user} roleHistory={await roleHistory(user.id)} />;
}

/** The history, each admin's ID resolved to a name (deleted accounts stay null). */
async function roleHistory(userId: number): Promise<RoleChangeOut[]> {
  const page = await apiJson<Page<RoleChangeApi>>(
    `/user/${userId}/role-history?limit=50`
  ).catch(() => null);
  if (!page) return [];
  const ids = [
    ...new Set(page.items.map((c) => c.changed_by).filter((x) => x !== null)),
  ];
  const admins = new Map(
    (
      await Promise.all(
        ids.map((id) => apiJson<UserOut>(`/user/${id}`).catch(() => null))
      )
    )
      .filter((u) => u !== null)
      .map((u) => [u.id, { id: u.id, firstname: u.firstname, name: u.name }])
  );
  return page.items.map((c) => ({
    id: c.id,
    role: c.role.name,
    action: c.action,
    changed_by:
      c.changed_by === null ? null : (admins.get(c.changed_by) ?? null),
    created_at: c.created_at,
  }));
}
