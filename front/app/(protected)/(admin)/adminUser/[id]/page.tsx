import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { UserDetail } from "@/components/custom/user-detail";
import { apiJson } from "@/lib/api";
import { BackendError } from "@/lib/backend";
import { mockRoleHistory } from "@/lib/mock/roles";
import type { UserOut } from "@/lib/types";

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

  // Role history is mock data until #178 adds GET /user/{id}/role-history.
  return <UserDetail user={user} roleHistory={mockRoleHistory(user.id)} />;
}
