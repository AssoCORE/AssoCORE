"use client";

import { ArrowDown, ArrowUp, ImagePlus, TriangleAlert, X } from "lucide-react";
import { useId, useRef, useState } from "react";

import { MarkdownEditor } from "@/components/custom/markdown-editor";
import { UserImage } from "@/components/custom/user-image";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Switch } from "@/components/ui/switch";
import { fitImage } from "@/lib/images";
import {
  labelOf,
  ROLE_ADMIN,
  ROLE_COMMUNICATION,
  ROLE_MEMBER,
  ROLE_STAFF,
  ROLE_TREASURER,
  roleToneClass,
} from "@/lib/roles";
import type { PostCreate, PostOut } from "@/lib/types";
import { cn } from "@/lib/utils";

// #222's limits; the backend re-encodes (stripping EXIF/GPS) and enforces them.
export const POST_IMAGE_MAX_BYTES = 2 * 1024 * 1024;
export const POST_IMAGES_MAX = 10;

const audienceRoles = [
  ROLE_MEMBER,
  ROLE_STAFF,
  ROLE_TREASURER,
  ROLE_COMMUNICATION,
  ROLE_ADMIN,
];

/**
 * Images as the composer holds them: already on the post (positive `id`), or
 * picked locally (`file`, uploaded by the parent on submit).
 */
export type DraftImage = { id: number; url: string; alt: string; file?: File };

/**
 * New post or edit (#224, #225). Stays open on submit until `onSubmit` resolves;
 * the parent owns the API call.
 */
export function PostComposer({
  open,
  onOpenChange,
  post,
  onSubmit,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Set to edit an existing post. */
  post?: PostOut;
  /** Resolves to an error to show, or null once saved. */
  onSubmit: (body: PostCreate, images: DraftImage[]) => Promise<string | null>;
}) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-full gap-0 overflow-y-auto sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>
            {post ? "Modifier la publication" : "Nouvelle publication"}
          </SheetTitle>
          <SheetDescription>
            Visible dans le fil de l’accueil, selon l’audience choisie.
          </SheetDescription>
        </SheetHeader>
        {/* Remounted on each open so the form starts from `post`. */}
        {open && (
          <ComposerForm
            post={post}
            onSubmit={onSubmit}
            onCancel={() => onOpenChange(false)}
          />
        )}
      </SheetContent>
    </Sheet>
  );
}

function ComposerForm({
  post,
  onSubmit,
  onCancel,
}: {
  post?: PostOut;
  onSubmit: (body: PostCreate, images: DraftImage[]) => Promise<string | null>;
  onCancel: () => void;
}) {
  const fileInput = useRef<HTMLInputElement>(null);
  const titleId = useId();
  const [title, setTitle] = useState(post?.title ?? "");
  const [body, setBody] = useState(post?.body_md ?? "");
  const [audience, setAudience] = useState<PostCreate["audience"]>(
    post?.audience ?? "all"
  );
  const [roles, setRoles] = useState<string[]>(post?.audience_roles ?? []);
  const [commentsOn, setCommentsOn] = useState(post?.comments_enabled ?? true);
  const [images, setImages] = useState<DraftImage[]>(
    (post?.images ?? []).map((i) => ({
      id: i.id,
      url: `/api/media/feed/image/${i.id}`,
      alt: i.filename,
    }))
  );
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function addFiles(files: File[]) {
    const rejected: string[] = [];
    const added: DraftImage[] = [];
    const notes: string[] = [];
    for (const original of files) {
      if (!original.type.startsWith("image/")) {
        rejected.push(`${original.name} (pas une image)`);
        continue;
      }
      // A larger photo is compressed in the browser rather than refused.
      const fitted = await fitImage(original, POST_IMAGE_MAX_BYTES);
      if (!fitted) rejected.push(`${original.name} (plus de 2 Mo)`);
      else {
        const file = fitted.file;
        if (fitted.note) notes.push(fitted.note);
        added.push({
          id: -Date.now() - added.length,
          url: URL.createObjectURL(file),
          alt: original.name,
          file,
        });
      }
    }
    setNotice(notes.length ? notes.join(" · ") : null);
    const room = POST_IMAGES_MAX - images.length;
    if (added.length > room)
      rejected.push(
        `${added.length - room} image(s) au-delà de ${POST_IMAGES_MAX}`
      );
    setImages((cur) => [...cur, ...added.slice(0, Math.max(room, 0))]);
    setError(rejected.length ? `Non ajoutées : ${rejected.join(", ")}` : null);
  }

  function move(index: number, by: -1 | 1) {
    setImages((cur) => {
      const next = [...cur];
      const [item] = next.splice(index, 1);
      next.splice(index + by, 0, item);
      return next;
    });
  }

  async function submit() {
    if (!body.trim() && images.length === 0) {
      setError("Écrivez un message ou ajoutez une image.");
      return;
    }
    if (audience === "roles" && roles.length === 0) {
      setError("Choisissez au moins un rôle, ou publiez pour tout le monde.");
      return;
    }
    setBusy(true);
    const failed = await onSubmit(
      {
        title: title.trim() || null,
        body_md: body,
        audience,
        audience_roles: audience === "roles" ? roles : [],
        comments_enabled: commentsOn,
      },
      images
    );
    setBusy(false);
    setError(failed);
  }

  return (
    <>
      <div className="flex flex-col gap-5 px-4 pb-4">
        <div className="grid gap-1.5">
          <Label htmlFor={titleId}>
            Titre{" "}
            <span className="font-normal text-muted-foreground">
              (facultatif)
            </span>
          </Label>
          <Input
            id={titleId}
            value={title}
            maxLength={200}
            onChange={(e) => setTitle(e.target.value)}
          />
        </div>

        <div className="grid gap-1.5">
          <span className="text-sm font-medium">Message</span>
          <MarkdownEditor
            value={body}
            onChange={setBody}
            placeholder="Quoi de neuf dans l’association ?"
          />
        </div>

        <div className="grid gap-2">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium">
              Images{" "}
              <span className="font-normal text-muted-foreground">
                ({images.length}/{POST_IMAGES_MAX})
              </span>
            </span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => fileInput.current?.click()}
              disabled={images.length >= POST_IMAGES_MAX}
            >
              <ImagePlus />
              Ajouter
            </Button>
            <input
              ref={fileInput}
              type="file"
              accept="image/*"
              multiple
              hidden
              onChange={(e) => {
                // Copied first: clearing the input empties its FileList.
                void addFiles(Array.from(e.target.files ?? []));
                e.target.value = "";
              }}
            />
          </div>
          <p className="flex items-start gap-1.5 rounded-md bg-amber-500/10 px-2 py-1.5 text-xs text-amber-800 dark:text-amber-200">
            <TriangleAlert className="mt-0.5 size-3.5 shrink-0" />
            Droit à l’image : ne publiez une photo où l’on reconnaît quelqu’un
            qu’avec son accord. Les données de localisation des photos sont
            supprimées à l’envoi.
          </p>
          {images.length > 0 && (
            <ol className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              {images.map((img, i) => (
                <li
                  key={img.id}
                  className="relative overflow-hidden rounded-md border"
                >
                  <UserImage
                    src={img.url}
                    alt={img.alt}
                    className="aspect-video w-full object-cover"
                  />
                  <span className="absolute top-1 left-1 rounded bg-black/60 px-1.5 text-xs text-white">
                    {i + 1}
                  </span>
                  <div className="absolute top-1 right-1 flex gap-0.5">
                    <IconBtn
                      label="Avancer"
                      disabled={i === 0}
                      onClick={() => move(i, -1)}
                    >
                      <ArrowUp />
                    </IconBtn>
                    <IconBtn
                      label="Reculer"
                      disabled={i === images.length - 1}
                      onClick={() => move(i, 1)}
                    >
                      <ArrowDown />
                    </IconBtn>
                    <IconBtn
                      label="Retirer"
                      onClick={() =>
                        setImages((cur) => cur.filter((x) => x.id !== img.id))
                      }
                    >
                      <X />
                    </IconBtn>
                  </div>
                </li>
              ))}
            </ol>
          )}
        </div>

        <fieldset className="grid gap-2">
          <legend className="mb-1 text-sm font-medium">Audience</legend>
          <div className="flex gap-2">
            {(["all", "roles"] as const).map((a) => (
              <Button
                key={a}
                type="button"
                size="sm"
                variant={audience === a ? "default" : "outline"}
                aria-pressed={audience === a}
                onClick={() => setAudience(a)}
              >
                {a === "all" ? "Tout le monde" : "Certains rôles"}
              </Button>
            ))}
          </div>
          {audience === "roles" && (
            <div className="flex flex-wrap gap-4 pt-1">
              {audienceRoles.map((r) => (
                <Label key={r} className="flex items-center gap-2">
                  <Checkbox
                    checked={roles.includes(r)}
                    onCheckedChange={(v) =>
                      setRoles((cur) =>
                        v === true ? [...cur, r] : cur.filter((x) => x !== r)
                      )
                    }
                  />
                  <span className={roleToneClass[r]}>{labelOf(r)}</span>
                </Label>
              ))}
            </div>
          )}
        </fieldset>

        <Label className="flex items-center gap-3">
          <Switch checked={commentsOn} onCheckedChange={setCommentsOn} />
          Autoriser les commentaires
        </Label>

        {notice && <p className="text-sm text-muted-foreground">{notice}</p>}
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
      </div>

      <SheetFooter className="border-t sm:flex-row sm:justify-end">
        <Button variant="outline" onClick={onCancel} disabled={busy}>
          Annuler
        </Button>
        <Button onClick={submit} disabled={busy}>
          {busy ? "Publication…" : post ? "Enregistrer" : "Publier"}
        </Button>
      </SheetFooter>
    </>
  );
}

function IconBtn({
  label,
  onClick,
  disabled,
  children,
}: {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        "flex size-6 items-center justify-center rounded bg-black/60 text-white disabled:opacity-40 [&_svg]:size-3.5"
      )}
    >
      {children}
    </button>
  );
}
