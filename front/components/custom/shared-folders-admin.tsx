"use client";

import { FolderPlus, Pencil, Plus, Trash2, X } from "lucide-react";
import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { deleteSharedFolder, saveSharedFolder } from "@/lib/actions";
import { formatBytes } from "@/lib/format";
import { labelOf, ROLE_NAMES, roleToneClass } from "@/lib/roles";
import type { SharedFolderAdminOut, SharedFolderPermission } from "@/lib/types";

const GB = 1024 ** 3;

const permissionLabel: Record<SharedFolderPermission, string> = {
  read: "Lecture",
  write: "Écriture",
  manage: "Gestion",
};

/** Team folders: name, quota, role → permission (#257). */
export function SharedFoldersAdmin({
  initial,
}: {
  initial: SharedFolderAdminOut[];
}) {
  const [folders, setFolders] = useState(initial);
  const [editing, setEditing] = useState<SharedFolderAdminOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  return (
    <Card>
      <CardContent className="flex flex-col gap-3 p-4 md:p-6">
        <header className="flex flex-wrap items-center gap-2">
          <h2 className="font-semibold">Dossiers partagés</h2>
          <Button
            size="sm"
            className="ml-auto"
            onClick={() =>
              setEditing({
                id: 0,
                name: "",
                quota_bytes: null,
                roles: [{ role: "member", permission: "read" }],
                in_nextcloud: false,
                created_at: "",
              })
            }
          >
            <FolderPlus />
            Nouveau dossier
          </Button>
        </header>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <p className="text-sm text-muted-foreground">
          Chaque dossier apparaît à la racine des fichiers des membres qui ont
          l’un de ses rôles. Les fichiers déposés appartiennent à l’association
          et restent si leur auteur supprime son compte.
        </p>
        <ul className="divide-y">
          {folders.map((f) => (
            <li
              key={f.id}
              className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center"
            >
              <div className="flex min-w-0 flex-1 flex-col gap-1">
                <span className="font-medium">{f.name}</span>
                <span className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
                  {f.roles.map((r) => (
                    <span key={r.role}>
                      <span className={roleToneClass[r.role]}>
                        {labelOf(r.role)}
                      </span>
                      <span className="text-muted-foreground">
                        {" "}
                        : {permissionLabel[r.permission].toLowerCase()}
                      </span>
                    </span>
                  ))}
                </span>
              </div>
              <span className="text-xs tabular-nums text-muted-foreground">
                {f.quota_bytes
                  ? `Quota ${formatBytes(f.quota_bytes)}`
                  : "Sans quota"}
                {!f.in_nextcloud && " · en attente de Nextcloud"}
              </span>
              <div className="flex gap-1">
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={`Modifier ${f.name}`}
                  onClick={() => setEditing(f)}
                >
                  <Pencil />
                </Button>
                <Button
                  variant="ghost"
                  size="icon"
                  className="text-destructive hover:text-destructive"
                  aria-label={`Supprimer ${f.name}`}
                  onClick={async () => {
                    if (
                      !window.confirm(
                        `Supprimer le dossier « ${f.name} » et tout son contenu ?`
                      )
                    )
                      return;
                    const res = await deleteSharedFolder(f.id);
                    if (!res.ok) return setError(res.error);
                    setError(null);
                    setFolders((cur) => cur.filter((x) => x.id !== f.id));
                  }}
                >
                  <Trash2 />
                </Button>
              </div>
            </li>
          ))}
        </ul>
      </CardContent>

      <Dialog
        open={editing !== null}
        onOpenChange={(v) => !v && setEditing(null)}
      >
        <DialogContent>
          {editing && (
            <FolderForm
              key={editing.id}
              folder={editing}
              onSaved={(saved) => {
                setFolders((cur) =>
                  cur.some((x) => x.id === saved.id)
                    ? cur.map((x) => (x.id === saved.id ? saved : x))
                    : [...cur, saved]
                );
                setEditing(null);
              }}
            />
          )}
        </DialogContent>
      </Dialog>
    </Card>
  );
}

function FolderForm({
  folder,
  onSaved,
}: {
  folder: SharedFolderAdminOut;
  onSaved: (folder: SharedFolderAdminOut) => void;
}) {
  const ids = { name: useId(), quota: useId() };
  const [name, setName] = useState(folder.name);
  const [quotaGb, setQuotaGb] = useState(
    folder.quota_bytes ? String(folder.quota_bytes / GB) : ""
  );
  const [roles, setRoles] = useState(folder.roles);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const unused = ROLE_NAMES.filter((r) => !roles.some((x) => x.role === r));

  async function save() {
    if (!name.trim()) return setError("Le nom est obligatoire.");
    if (/[\\/]/.test(name))
      return setError("Le nom ne peut pas contenir de « / ».");
    if (quotaGb && !(Number(quotaGb) > 0)) return setError("Quota invalide.");
    if (roles.length === 0) return setError("Ajoutez au moins un rôle.");
    setBusy(true);
    const res = await saveSharedFolder(
      {
        name: name.trim(),
        quota_bytes: quotaGb ? Math.round(Number(quotaGb) * GB) : null,
        roles,
      },
      folder.id || undefined
    );
    setBusy(false);
    if (!res.ok) return setError(res.error);
    onSaved(res.data);
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {folder.id ? "Modifier le dossier" : "Nouveau dossier partagé"}
        </DialogTitle>
        <DialogDescription>
          La permission la plus haute parmi les rôles d’un membre s’applique.
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-4">
        <div className="grid gap-1.5">
          <Label htmlFor={ids.name}>Nom</Label>
          <Input
            id={ids.name}
            value={name}
            maxLength={80}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.quota}>
            Quota en Go{" "}
            <span className="font-normal text-muted-foreground">
              (vide = sans limite)
            </span>
          </Label>
          <Input
            id={ids.quota}
            inputMode="decimal"
            value={quotaGb}
            onChange={(e) => setQuotaGb(e.target.value)}
            className="w-32"
          />
        </div>
        <fieldset className="grid gap-2">
          <legend className="mb-1 text-sm font-medium">Accès par rôle</legend>
          {roles.map((r) => (
            <div key={r.role} className="flex items-center gap-2">
              <span className={`flex-1 text-sm ${roleToneClass[r.role] ?? ""}`}>
                {labelOf(r.role)}
              </span>
              <Select
                value={r.permission}
                onValueChange={(v) =>
                  setRoles((cur) =>
                    cur.map((x) =>
                      x.role === r.role
                        ? { ...x, permission: v as SharedFolderPermission }
                        : x
                    )
                  )
                }
              >
                <SelectTrigger
                  className="w-36"
                  aria-label={`Permission de ${labelOf(r.role)}`}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {(
                    Object.keys(permissionLabel) as SharedFolderPermission[]
                  ).map((p) => (
                    <SelectItem key={p} value={p}>
                      {permissionLabel[p]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Button
                variant="ghost"
                size="icon"
                aria-label={`Retirer ${labelOf(r.role)}`}
                onClick={() =>
                  setRoles((cur) => cur.filter((x) => x.role !== r.role))
                }
              >
                <X />
              </Button>
            </div>
          ))}
          {unused.length > 0 && (
            <Select
              value=""
              onValueChange={(role) =>
                setRoles((cur) => [...cur, { role, permission: "read" }])
              }
            >
              <SelectTrigger className="w-48" aria-label="Ajouter un rôle">
                <Plus className="size-4" />
                <SelectValue placeholder="Ajouter un rôle" />
              </SelectTrigger>
              <SelectContent>
                {unused.map((r) => (
                  <SelectItem key={r} value={r}>
                    {labelOf(r)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
        </fieldset>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
      </div>
      <DialogFooter>
        <Button onClick={save} disabled={busy}>
          {busy ? "Enregistrement…" : "Enregistrer"}
        </Button>
      </DialogFooter>
    </>
  );
}
