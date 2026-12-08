import type { Metadata } from "next";
import { NcAccountMenu } from "@/components/custom/nc-account-menu";
import { NotWired } from "@/components/custom/not-wired";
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
import { formatBytes } from "@/lib/format";
import { mockSharedFoldersAdmin, mockUsageOf } from "@/lib/mock/storage";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "Stockage" };

// Admins manage space and accounts, not members' files (least privilege,
// art. 32): aggregates only, no file names (#174). The account list and the
// enable/disable menu are live; usage figures are mock until #174's summary
// route, which reads the same quota numbers #250 applies.
export default async function AdminStoragePage({
  searchParams,
}: {
  searchParams: Promise<{ user?: string }>;
}) {
  const { user: highlighted } = await searchParams;
  const ncUsers = await apiJson<{ users: string[] }>("/nextcloud/users").catch(
    () => null
  );

  const rows = (ncUsers?.users ?? []).map((username) => {
    // Mock: assume the bootstrap admin and staff accounts hold a 2 GB space.
    const { used, quota } = mockUsageOf(username, username === "admin");
    return { username, used, quota };
  });
  const folders = mockSharedFoldersAdmin();
  const used =
    rows.reduce((s, r) => s + r.used, 0) +
    folders.reduce((s, f) => s + f.used_bytes, 0);
  const capacity = 100 * 1024 ** 3;

  return (
    <div className="flex flex-1 flex-col gap-4 md:gap-6">
      <div className="grid gap-4 sm:grid-cols-2 md:gap-6 lg:grid-cols-4">
        <StatCard
          label="Comptes Nextcloud"
          value={ncUsers?.users.length ?? "—"}
        />
        <StatCard
          label="Espace utilisé"
          value={formatBytes(used)}
          accent="primary"
        />
        <StatCard label="Espace libre" value={formatBytes(capacity - used)} />
        <StatCard label="Dossiers partagés" value={folders.length} />
      </div>

      <Card className="min-h-0">
        <CardContent className="flex flex-col gap-3 p-0">
          <header className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
            <h2 className="font-semibold">Espace par membre</h2>
            <NotWired issue={174} />
          </header>
          {!ncUsers ? (
            <p className="px-4 pb-4 text-sm text-destructive">
              Nextcloud est indisponible.
            </p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Compte</TableHead>
                  <TableHead className="w-1/2">Utilisation</TableHead>
                  <TableHead className="w-12" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((r) => (
                  <TableRow
                    key={r.username}
                    className={cn(r.username === highlighted && "bg-primary/5")}
                  >
                    <TableCell className="font-medium">{r.username}</TableCell>
                    <TableCell>
                      {r.quota === 0 ? (
                        <span className="text-xs text-muted-foreground">
                          Pas d’espace personnel
                        </span>
                      ) : (
                        <div className="flex items-center gap-3">
                          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
                            <div
                              className={cn(
                                "h-full rounded-full",
                                r.used / r.quota > 0.9
                                  ? "bg-destructive"
                                  : "bg-primary"
                              )}
                              style={{ width: `${(r.used / r.quota) * 100}%` }}
                            />
                          </div>
                          <span className="w-32 shrink-0 text-right text-xs tabular-nums text-muted-foreground">
                            {formatBytes(r.used)} / {formatBytes(r.quota)}
                          </span>
                        </div>
                      )}
                    </TableCell>
                    <TableCell className="text-right">
                      <NcAccountMenu username={r.username} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <SharedFoldersAdmin initial={folders} />
    </div>
  );
}
