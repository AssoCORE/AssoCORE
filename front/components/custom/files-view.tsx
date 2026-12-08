"use client";

import {
  ChevronLeft,
  Copy,
  Download,
  Eye,
  FilePen,
  FolderInput,
  FolderPlus,
  Lock,
  MoreHorizontal,
  Pencil,
  Star,
  StarOff,
  Trash2,
  Upload,
  Users,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState, useTransition } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import {
  DataTable,
  type DataTableColumn,
} from "@/components/custom/data-table";
import {
  FileCategoryList,
  type FileView,
} from "@/components/custom/file-category-list";
import {
  FilePreviewDialog,
  FileThumbnail,
  OfficeOpenDialog,
  previewKind,
} from "@/components/custom/file-preview";
import { NotWired } from "@/components/custom/not-wired";
import { SearchBar } from "@/components/custom/search-bar";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useUrlSearch } from "@/hooks/use-url-search";
import {
  copyStorageNode,
  createFolder,
  deleteStorageNode,
  moveStorageNode,
  setFavourite,
} from "@/lib/actions";
import type { ActionResult } from "@/lib/api";
import { formatBytes, formatRelativeFromNow } from "@/lib/format";
import {
  mockQuotaFor,
  mockSharedFoldersFor,
  OFFICE_EXTENSIONS,
  QUOTAS_ENFORCED,
} from "@/lib/mock/storage";
import type { SharedFolderPermission, StorageNode } from "@/lib/types";
import { cn } from "@/lib/utils";

const trim = (p: string) => p.replace(/^\/+|\/+$/g, "");

function parentOf(path: string) {
  const parts = trim(path).split("/");
  parts.pop();
  return parts.join("/");
}

const join = (...parts: string[]) => parts.map(trim).filter(Boolean).join("/");

const permissionLabel: Record<SharedFolderPermission, string> = {
  read: "Lecture seule",
  write: "Écriture",
  manage: "Gestion",
};

export function FilesView({
  view,
  path,
  searching,
  nodes,
  error,
}: {
  view: FileView;
  path: string;
  searching: boolean;
  nodes: StorageNode[] | null;
  error: string | null;
}) {
  const search = useUrlSearch();
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [actionError, setActionError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const me = useAuth();
  const [previewing, setPreviewing] = useState<StorageNode | null>(null);
  const [officeNode, setOfficeNode] = useState<StorageNode | null>(null);
  // Mock until #250: Team folders and the personal quota come from /storage/.
  const shared = mockSharedFoldersFor(me);
  const quota = mockQuotaFor(me);
  const noPersonalSpace = QUOTAS_ENFORCED && quota.total_bytes === 0;
  const sharedHere = shared.find((s) => trim(path).split("/")[0] === s.name);
  const readOnly = sharedHere?.permission === "read";

  function run(action: () => Promise<ActionResult>) {
    setActionError(null);
    startTransition(async () => {
      const res = await action();
      if (!res.ok) setActionError(res.error);
    });
  }

  function onNewFolder() {
    const name = window.prompt("Nom du nouveau dossier")?.trim();
    if (!name) return;
    run(() => createFolder(join(path, name)));
  }

  function onRename(row: StorageNode) {
    const name = window.prompt("Nouveau nom", row.name)?.trim();
    if (!name || name === row.name) return;
    run(() => moveStorageNode(row.path, join(parentOf(row.path), name)));
  }

  function onMove(row: StorageNode) {
    const dir = window.prompt(
      "Déplacer vers le dossier (vide = racine)",
      parentOf(row.path)
    );
    if (dir === null || trim(dir) === parentOf(row.path)) return;
    run(() => moveStorageNode(row.path, join(dir, row.name)));
  }

  function onCopy(row: StorageNode) {
    const dst = window.prompt(
      "Chemin de la copie",
      join(parentOf(row.path), `Copie de ${row.name}`)
    );
    if (!dst?.trim()) return;
    run(() => copyStorageNode(row.path, join(dst)));
  }

  // Uploads go through /api/storage/upload (multipart), one request per file.
  function onUpload(files: FileList | null) {
    if (!files?.length) return;
    const selected = Array.from(files);
    if (fileInput.current) fileInput.current.value = "";
    setActionError(null);
    startTransition(async () => {
      const errors: string[] = [];
      for (const file of selected) {
        const body = new FormData();
        body.set("file", file);
        const res = await fetch(
          `/api/storage/upload?${new URLSearchParams({ dir: trim(path) })}`,
          {
            method: "POST",
            body,
          }
        ).catch(() => null);
        if (res?.status === 507 || res?.status === 413) {
          errors.push(
            `« ${file.name} » dépasse l’espace disponible : libérez de la place ou demandez plus d’espace à un admin.`
          );
        } else if (!res?.ok) {
          const detail = await res?.json().then(
            (b) => b?.detail,
            () => null
          );
          errors.push(
            typeof detail === "string"
              ? detail
              : `Échec de l'envoi de « ${file.name} ».`
          );
        }
      }
      if (errors.length) setActionError(errors.join(" "));
      router.refresh();
    });
  }

  const columns: DataTableColumn<StorageNode>[] = [
    {
      key: "name",
      header: "Nom",
      render: (row) => (
        <div className="flex items-center gap-2">
          <FileThumbnail node={row} />
          {row.is_dir ? (
            <Link
              href={`/file?${new URLSearchParams({ path: trim(row.path) })}`}
              className="truncate hover:underline"
            >
              {row.name}
            </Link>
          ) : previewKind(row) ? (
            <button
              type="button"
              className="truncate text-left hover:underline"
              onClick={() => setPreviewing(row)}
            >
              {row.name}
            </button>
          ) : (
            <span className="truncate">{row.name}</span>
          )}
        </div>
      ),
    },
    {
      key: "actions",
      header: "",
      render: (row) => (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Options"
              disabled={pending}
            >
              <MoreHorizontal className="size-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            {previewKind(row) && (
              <DropdownMenuItem onSelect={() => setPreviewing(row)}>
                <Eye className="mr-2 size-4" />
                Aperçu
              </DropdownMenuItem>
            )}
            {!row.is_dir && OFFICE_EXTENSIONS.test(row.name) && (
              <DropdownMenuItem onSelect={() => setOfficeNode(row)}>
                <FilePen className="mr-2 size-4" />
                Ouvrir dans Nextcloud Office
              </DropdownMenuItem>
            )}
            {!row.is_dir && (
              <DropdownMenuItem asChild>
                <a
                  href={`/api/storage/download?${new URLSearchParams({ path: row.path })}`}
                >
                  <Download className="mr-2 size-4" />
                  Télécharger
                </a>
              </DropdownMenuItem>
            )}
            {!readOnly && (
              <>
                <DropdownMenuItem onSelect={() => onRename(row)}>
                  <Pencil className="mr-2 size-4" />
                  Renommer
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => onMove(row)}>
                  <FolderInput className="mr-2 size-4" />
                  Déplacer
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => onCopy(row)}>
                  <Copy className="mr-2 size-4" />
                  Copier
                </DropdownMenuItem>
              </>
            )}
            {view === "favourites" ? (
              <DropdownMenuItem
                onSelect={() => run(() => setFavourite(row.path, false))}
              >
                <StarOff className="mr-2 size-4" />
                Retirer des favoris
              </DropdownMenuItem>
            ) : (
              <DropdownMenuItem
                onSelect={() => run(() => setFavourite(row.path, true))}
              >
                <Star className="mr-2 size-4" />
                Ajouter aux favoris
              </DropdownMenuItem>
            )}
            {!readOnly && <DropdownMenuSeparator />}
            {!readOnly && (
              <DropdownMenuItem
                className="text-brand-red focus:text-brand-red"
                onSelect={() => {
                  if (window.confirm(`Supprimer « ${row.name} » ?`)) {
                    run(() => deleteStorageNode(row.path));
                  }
                }}
              >
                <Trash2 className="mr-2 size-4" />
                Supprimer
              </DropdownMenuItem>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      ),
      className: "w-16 text-right",
      headerClassName: "w-16",
    },
    {
      key: "size",
      header: "Taille",
      render: (row) => (
        <span className="tabular-nums">{formatBytes(row.size)}</span>
      ),
      className: "w-24 text-right tabular-nums",
      headerClassName: "w-24 text-right",
    },
    {
      key: "modified",
      header: "Modifié",
      render: (row) => (
        <span className="text-muted-foreground">
          {formatRelativeFromNow(new Date(row.last_modified))}
        </span>
      ),
      className: "w-40",
      headerClassName: "w-40",
    },
  ];

  const list = nodes ?? [];
  const totalBytes = list.reduce((s, f) => s + f.size, 0);
  const foldersCount = list.filter((f) => f.is_dir).length;
  const current = trim(path);

  return (
    <div className="flex flex-1 flex-col gap-4 md:gap-6">
      <SearchBar
        value={search.value}
        onChange={search.setValue}
        placeholder="Rechercher un fichier (* pour joker)"
      />

      <div className="grid flex-1 min-h-0 grid-cols-[minmax(0,1fr)] gap-4 md:gap-6 lg:auto-rows-fr lg:grid-cols-[minmax(0,240px)_minmax(0,1fr)]">
        <Card className="h-full">
          <CardContent className="p-3">
            <FileCategoryList active={view} />
          </CardContent>
        </Card>

        <Card className="h-full min-h-0">
          <CardContent className="flex h-full flex-col p-0">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2 text-sm">
              <div className="flex min-w-0 items-center gap-2">
                {view === "all" && !searching && current && (
                  <Button
                    asChild
                    variant="ghost"
                    size="icon-sm"
                    aria-label="Dossier parent"
                  >
                    <Link
                      href={
                        parentOf(current)
                          ? `/file?${new URLSearchParams({ path: parentOf(current) })}`
                          : "/file"
                      }
                    >
                      <ChevronLeft />
                    </Link>
                  </Button>
                )}
                <span className="truncate font-medium">
                  {searching
                    ? "Résultats de recherche"
                    : view === "favourites"
                      ? "Favoris"
                      : `/${current}`}
                </span>
              </div>
              {view === "all" && !searching && (
                <div className="flex shrink-0 gap-2">
                  <input
                    ref={fileInput}
                    type="file"
                    multiple
                    hidden
                    onChange={(e) => onUpload(e.target.files)}
                  />
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => fileInput.current?.click()}
                    disabled={pending || readOnly}
                  >
                    <Upload />
                    Importer
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={onNewFolder}
                    disabled={pending || readOnly}
                  >
                    <FolderPlus />
                    Nouveau dossier
                  </Button>
                </div>
              )}
            </div>
            {readOnly && (
              <p className="flex items-center gap-2 border-b border-border bg-muted/40 px-4 py-2 text-xs text-muted-foreground">
                <Lock className="size-3.5" />
                Dossier partagé en lecture seule : vous pouvez consulter et
                télécharger, pas modifier.
              </p>
            )}
            {view === "all" && !searching && !current && shared.length > 0 && (
              <section className="flex flex-col gap-2 border-b border-border px-4 py-3">
                <h2 className="flex flex-wrap items-center gap-2 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                  Dossiers partagés <NotWired issue={250} />
                </h2>
                <ul className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                  {shared.map((folder) => (
                    <li key={folder.id}>
                      <Link
                        href={`/file?${new URLSearchParams({ path: folder.name })}`}
                        className="flex items-center gap-3 rounded-md border px-3 py-2 transition-colors hover:bg-muted"
                      >
                        <Users className="size-4 text-primary" />
                        <span className="flex min-w-0 flex-1 flex-col">
                          <span className="truncate text-sm font-medium">
                            {folder.name}
                          </span>
                          <span className="text-xs text-muted-foreground">
                            {formatBytes(folder.used_bytes)}
                            {folder.quota_bytes
                              ? ` / ${formatBytes(folder.quota_bytes)}`
                              : ""}
                          </span>
                        </span>
                        <span
                          className={cn(
                            "shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium",
                            folder.permission === "read"
                              ? "bg-muted text-muted-foreground"
                              : "bg-primary/10 text-primary"
                          )}
                        >
                          {permissionLabel[folder.permission]}
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {actionError && (
              <p
                role="alert"
                className="border-b border-border px-4 py-2 text-sm text-destructive"
              >
                {actionError}
              </p>
            )}
            <div className="flex-1 overflow-y-auto">
              {error ? (
                <p className="p-4 text-sm text-destructive">{error}</p>
              ) : noPersonalSpace && !sharedHere ? (
                <p className="p-6 text-sm text-muted-foreground">
                  Votre rôle ne comprend pas d’espace personnel : vos fichiers
                  sont dans les dossiers partagés ci-dessus.
                </p>
              ) : (
                <DataTable
                  columns={columns}
                  data={list}
                  rowKey={(r) => r.file_id || r.path}
                  emptyMessage="Aucun fichier."
                />
              )}
            </div>
            <div className="flex items-center justify-between border-t border-border px-4 py-3 text-xs text-muted-foreground">
              <span>
                {list.length - foldersCount} fichiers – {foldersCount} dossiers
              </span>
              <span>{formatBytes(totalBytes)}</span>
            </div>
            {quota.total_bytes > 0 && (
              <div className="flex items-center gap-3 border-t border-border px-4 py-2 text-xs text-muted-foreground">
                <span className="shrink-0">Mon espace</span>
                <div
                  className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted"
                  role="progressbar"
                  aria-label="Espace personnel utilisé"
                  aria-valuemin={0}
                  aria-valuemax={quota.total_bytes}
                  aria-valuenow={quota.used_bytes}
                >
                  <div
                    className={cn(
                      "h-full rounded-full",
                      quota.used_bytes / quota.total_bytes > 0.9
                        ? "bg-destructive"
                        : "bg-primary"
                    )}
                    style={{
                      width: `${Math.min(100, (quota.used_bytes / quota.total_bytes) * 100)}%`,
                    }}
                  />
                </div>
                <span className="shrink-0 tabular-nums">
                  {formatBytes(quota.used_bytes)} /{" "}
                  {formatBytes(quota.total_bytes)}
                </span>
                <NotWired issue={250} />
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      <FilePreviewDialog
        node={previewing}
        onOpenChange={(v) => !v && setPreviewing(null)}
      />
      <OfficeOpenDialog
        node={officeNode}
        onOpenChange={(v) => !v && setOfficeNode(null)}
      />
    </div>
  );
}
