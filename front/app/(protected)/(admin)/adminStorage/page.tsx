import type { Metadata } from "next";
import { NcAccountMenu } from "@/components/custom/nc-account-menu";
import { SharedFoldersAdmin } from "@/components/custom/shared-folders-admin";
import { StatCard } from "@/components/custom/stat-card";
import { Card, CardContent } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { apiJson } from "@/lib/api";
import type { Page, SharedFolderAdminOut } from "@/lib/types";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "Stockage" };

// Admins manage space and accounts, not members' files (least privilege,
// art. 32). Per-member usage needs the summary route of #174, which the
// backend doesn't have yet: the page lists accounts and shared folders only.
export default async function AdminStoragePage({
  searchParams,
}: {
  searchParams: Promise<{ user?: string }>;
}) {
  const { user: highlighted } = await searchParams;
  const [ncUsers, folders] = await Promise.all([
    apiJson<{ users: string[] }>("/nextcloud/users").catch(() => null),
    apiJson<Page<SharedFolderAdminOut>>(
      "/storage/shared-folders/?limit=200"
    ).catch(() => null),
  ]);

  return (
    <div className="flex flex-1 flex-col gap-4 md:gap-6">
      <div className="grid gap-4 sm:grid-cols-2 md:gap-6">
        <StatCard
          label="Comptes Nextcloud"
          value={ncUsers?.users.length ?? "—"}
        />
        <StatCard label="Dossiers partagés" value={folders?.total ?? "—"} />
      </div>

      <Card className="min-h-0">
        <CardContent className="flex flex-col gap-3 p-0">
          <header className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
            <h2 className="font-semibold">Comptes Nextcloud</h2>
          </header>
          {!ncUsers ? (
            <p className="px-4 pb-4 text-sm text-destructive">
              Nextcloud est indisponible.
            </p>
          ) : ncUsers.users.length === 0 ? (
            <p className="px-4 pb-4 text-sm text-muted-foreground">
              Aucun compte Nextcloud.
            </p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Compte</TableHead>
                  <TableHead className="w-12" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {ncUsers.users.map((username) => (
                  <TableRow
                    key={username}
                    className={cn(username === highlighted && "bg-primary/5")}
                  >
                    <TableCell className="font-medium">{username}</TableCell>
                    <TableCell className="text-right">
                      <NcAccountMenu username={username} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      {folders ? (
        <SharedFoldersAdmin initial={folders.items} />
      ) : (
        <p className="text-sm text-destructive">
          Les dossiers partagés n’ont pas pu être chargés.
        </p>
      )}
    </div>
  );
}
