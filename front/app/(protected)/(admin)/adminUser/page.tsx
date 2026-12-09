import type { Metadata } from "next";
import { InvitationsPanel } from "@/components/custom/invitations-panel";
import { StatCard } from "@/components/custom/stat-card";
import { UsersSearch } from "@/components/custom/users-search";
import { UsersTable } from "@/components/custom/users-table";
import { Card, CardContent } from "@/components/ui/card";
import { apiJson } from "@/lib/api";
import { listUsers } from "@/lib/auth/admin";
import { ROLE_ADMIN, ROLE_STAFF } from "@/lib/roles";
import type {
  DuesStatus,
  InvitationOut,
  MemberStatusOut,
  Page,
} from "@/lib/types";

export const metadata: Metadata = { title: "Gestion des adhérents" };

export default async function AdminUserPage({
  searchParams,
}: {
  searchParams: Promise<{ q?: string; role?: string; dues?: string }>;
}) {
  const { q, role, dues } = await searchParams;

  // Counts read `total` with limit=1; the backend filters by role in SQL.
  const [page, all, staff, admins, invitations, statuses] = await Promise.all([
    listUsers({ q, role, limit: 200 }),
    listUsers({ limit: 1 }),
    listUsers({ role: ROLE_STAFF, limit: 1 }),
    listUsers({ role: ROLE_ADMIN, limit: 1 }),
    apiJson<Page<InvitationOut>>("/invitation/?limit=200").catch(() => null),
    apiJson<Page<MemberStatusOut>>("/membership/?limit=200").catch(() => null),
  ]);
  const duesOf: Record<number, DuesStatus> | null = statuses
    ? Object.fromEntries(statuses.items.map((m) => [m.member.id, m.status]))
    : null;

  return (
    <div className="flex flex-1 flex-col gap-4 md:gap-6">
      <div className="grid gap-4 md:gap-6 sm:grid-cols-3">
        <StatCard label="Adhérents" value={all?.total ?? "—"} />
        <StatCard label="Staff" value={staff?.total ?? "—"} accent="primary" />
        <StatCard label="Admins" value={admins?.total ?? "—"} />
      </div>

      <UsersSearch />

      <Card className="min-h-0 flex-1">
        <CardContent className="h-full overflow-y-auto p-0">
          {!page ? (
            <p className="p-4 text-sm text-destructive">
              Impossible de charger les adhérents.
            </p>
          ) : (
            <>
              <UsersTable
                duesOf={duesOf}
                users={
                  dues && duesOf
                    ? page.items.filter((u) => duesOf[u.id] === dues)
                    : page.items
                }
              />
              {page.total > page.items.length && (
                <p className="px-4 py-2 text-xs text-muted-foreground">
                  {page.items.length} affichés sur {page.total} — affinez la
                  recherche.
                </p>
              )}
            </>
          )}
        </CardContent>
      </Card>

      {/* The (admin) layout means the viewer is an admin, who may grant roles. */}
      {invitations ? (
        <InvitationsPanel initial={invitations.items} canGrantRoles />
      ) : (
        <p className="text-sm text-destructive">
          Impossible de charger les invitations.
        </p>
      )}
    </div>
  );
}
