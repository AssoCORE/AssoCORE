"use client";

import {
  ChevronDown,
  ChevronLeft,
  Copy,
  Download,
  Eye,
  FilePen,
  FilePlus,
  FileSpreadsheet,
  FileText,
  FolderInput,
  FolderPlus,
  Lock,
  MoreHorizontal,
  Pencil,
  Presentation,
  Star,
  StarOff,
  Trash2,
  Upload,
  Users,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState, useTransition } from "react";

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
import { NameDialog, type NamePrompt } from "@/components/custom/name-dialog";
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
  createOfficeFile,
  deleteStorageNode,
  moveStorageNode,
  type OfficeKind,
  setFavourite,
} from "@/lib/actions";
import type { ActionResult } from "@/lib/api";
import { formatBytes, formatRelativeFromNow } from "@/lib/format";
import { OFFICE_EXTENSIONS } from "@/lib/storage";
import type { StorageNode } from "@/lib/types";

const trim = (p: string) => p.replace(/^\/+|\/+$/g, "");

function parentOf(path: string) {
  const parts = trim(path).split("/");
  parts.pop();
  return parts.join("/");
}

const join = (...parts: string[]) => parts.map(trim).filter(Boolean).join("/");

const downloadUrl = (path: string) =>
  `/api/storage/download?${new URLSearchParams({ path })}`;

// What "Nouveau" creates, opened in Nextcloud Office right away.
const OFFICE_KINDS: Record<
  OfficeKind,
  { label: string; noun: string; Icon: typeof FileText }
> = {
  document: { label: "Document texte", noun: "document", Icon: FileText },
  spreadsheet: { label: "Classeur", noun: "classeur", Icon: FileSpreadsheet },
  presentation: {
    label: "Présentation",
    noun: "fichier de présentation",
    Icon: Presentation,
  },
};

export function FilesView({
  view,
  path,
  searching,
  nodes,
  error,
  canWrite,
}: {
  /** The open folder's write right; undefined at the root. */
  canWrite?: boolean;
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
  const [previewing, setPreviewing] = useState<StorageNode | null>(null);
  const [officeNode, setOfficeNode] = useState<StorageNode | null>(null);
  const [asking, setAsking] = useState<NamePrompt | null>(null);
  // A shared folder reached with "read" only: Nextcloud refuses every write.
  const readOnly = canWrite === false;

  function run(action: () => Promise<ActionResult>) {
    setActionError(null);
    startTransition(async () => {
      const res = await action();
      if (!res.ok) setActionError(res.error);
    });
  }

  /** A folder opens, a document goes to Office, a picture or a PDF to the
   * preview; anything else downloads. */
  function open(row: StorageNode) {
    if (row.is_dir)
      router.push(`/file?${new URLSearchParams({ path: trim(row.path) })}`);
    else if (OFFICE_EXTENSIONS.test(row.name)) setOfficeNode(row);
    else if (previewKind(row)) setPreviewing(row);
    else window.location.assign(downloadUrl(row.path));
  }

  function onNewOffice(kind: OfficeKind) {
    setAsking({
      title: `Nouveau ${OFFICE_KINDS[kind].noun}`,
      label: "Nom",
      description: "L’extension est ajoutée d’elle-même.",
      confirm: "Créer et ouvrir",
      onSubmit: (name) => {
        setActionError(null);
        startTransition(async () => {
          const res = await createOfficeFile(trim(path), name, kind);
          if (!res.ok) return setActionError(res.error);
          setOfficeNode(res.data);
        });
      },
    });
  }

  function onNewFolder() {
    setAsking({
      title: "Nouveau dossier",
      label: "Nom",
      confirm: "Créer",
      onSubmit: (name) => run(() => createFolder(join(path, name))),
    });
  }

  function onRename(row: StorageNode) {
    setAsking({
      title: `Renommer « ${row.name} »`,
      label: "Nouveau nom",
      value: row.name,
      confirm: "Renommer",
      onSubmit: (name) =>
        name !== row.name &&
        run(() => moveStorageNode(row.path, join(parentOf(row.path), name))),
    });
  }

  function onMove(row: StorageNode) {
    setAsking({
      title: `Déplacer « ${row.name} »`,
      label: "Vers le dossier",
      description: "Un chemin comme Bureau/2026 ; vide pour la racine.",
      value: parentOf(row.path),
      allowEmpty: true,
      confirm: "Déplacer",
      onSubmit: (dir) =>
        trim(dir) !== parentOf(row.path) &&
        run(() => moveStorageNode(row.path, join(dir, row.name))),
    });
  }

  function onCopy(row: StorageNode) {
    setAsking({
      title: `Copier « ${row.name} »`,
      label: "Chemin de la copie",
      value: join(parentOf(row.path), `Copie de ${row.name}`),
      confirm: "Copier",
      onSubmit: (dst) => run(() => copyStorageNode(row.path, join(dst))),
    });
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
          {row.shared && (
            <Users
              className="size-3.5 shrink-0 text-primary"
              aria-label="Dossier partagé"
            />
          )}
          {row.is_dir ? (
            <Link
              href={`/file?${new URLSearchParams({ path: trim(row.path) })}`}
              className="truncate hover:underline"
            >
              {row.name}
            </Link>
          ) : OFFICE_EXTENSIONS.test(row.name) || previewKind(row) ? (
            <button
              type="button"
              className="truncate text-left hover:underline"
              onClick={() => open(row)}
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
                <a href={downloadUrl(row.path)}>
                  <Download className="mr-2 size-4" />
                  Télécharger
                </a>
              </DropdownMenuItem>
            )}
            {!readOnly && row.can_write !== false && (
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
            {!readOnly && row.can_write !== false && <DropdownMenuSeparator />}
            {!readOnly && row.can_write !== false && (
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
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={pending || readOnly}
                      >
                        <FilePlus />
                        Nouveau
                        <ChevronDown />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuItem onSelect={onNewFolder}>
                        <FolderPlus className="mr-2 size-4" />
                        Dossier
                      </DropdownMenuItem>
                      <DropdownMenuSeparator />
                      {(Object.keys(OFFICE_KINDS) as OfficeKind[]).map(
                        (kind) => {
                          const { label, Icon } = OFFICE_KINDS[kind];
                          return (
                            <DropdownMenuItem
                              key={kind}
                              onSelect={() => onNewOffice(kind)}
                            >
                              <Icon className="mr-2 size-4" />
                              {label}
                            </DropdownMenuItem>
                          );
                        }
                      )}
                    </DropdownMenuContent>
                  </DropdownMenu>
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
              ) : (
                <DataTable
                  columns={columns}
                  data={list}
                  rowKey={(r) => r.file_id || r.path}
                  emptyMessage="Aucun fichier."
                  onRowOpen={open}
                />
              )}
            </div>
            <div className="flex items-center justify-between border-t border-border px-4 py-3 text-xs text-muted-foreground">
              <span>
                {list.length - foldersCount} fichiers – {foldersCount} dossiers
              </span>
              <span>{formatBytes(totalBytes)}</span>
            </div>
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
      <NameDialog prompt={asking} onClose={() => setAsking(null)} />
    </div>
  );
}
