"use client";

import {
  Download,
  ExternalLink,
  File,
  FileArchive,
  FileAudio,
  FileImage,
  FileSpreadsheet,
  FileText,
  FileType,
  FileVideo,
  Folder,
  Presentation,
} from "lucide-react";
import { useTheme } from "next-themes";
import { useEffect, useRef, useState } from "react";

import { Markdown } from "@/components/custom/markdown";
import { UserImage } from "@/components/custom/user-image";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { type OfficeOpen, openInOffice } from "@/lib/actions";
import { formatBytes } from "@/lib/format";
import type { StorageNode } from "@/lib/types";
import { cn } from "@/lib/utils";

// The backend's inline allow-list (#249). Anything else, SVG and HTML
// included, is never rendered: only downloaded.
const IMAGE = /^image\/(png|jpeg|gif|webp)$/;
const isMarkdown = (n: StorageNode) =>
  n.mime_type === "text/markdown" || /\.md$/i.test(n.name);

export const VIEWER_MAX_BYTES = 20 * 1024 * 1024;
// Played as they stream, whatever their size: the download route takes ranges.
const VIDEO = /^video\/(mp4|webm|ogg)$/;
const AUDIO = /^audio\/(mpeg|ogg|wav|webm|mp4|x-m4a|flac)$/;

export function previewKind(n: StorageNode) {
  if (n.is_dir) return null;
  if (VIDEO.test(n.mime_type)) return "video" as const;
  if (AUDIO.test(n.mime_type)) return "audio" as const;
  if (n.size > VIEWER_MAX_BYTES) return null;
  if (n.mime_type === "application/pdf") return "pdf" as const;
  if (IMAGE.test(n.mime_type)) return "image" as const;
  if (isMarkdown(n)) return "markdown" as const;
  if (n.mime_type === "text/plain") return "text" as const;
  return null;
}

const downloadUrl = (path: string) =>
  `/api/storage/download?${new URLSearchParams({ path })}`;

export function FileKindIcon({
  node,
  className = "size-4 text-muted-foreground",
}: {
  node: StorageNode;
  className?: string;
}) {
  const name = node.name.toLowerCase();
  const Icon = node.is_dir
    ? Folder
    : IMAGE.test(node.mime_type) || node.mime_type.startsWith("image/")
      ? FileImage
      : node.mime_type.startsWith("video/")
        ? FileVideo
        : node.mime_type.startsWith("audio/")
          ? FileAudio
          : node.mime_type === "application/pdf"
            ? FileType
            : /\.(xlsx?|ods|csv)$/.test(name)
              ? FileSpreadsheet
              : /\.(pptx?|odp)$/.test(name)
                ? Presentation
                : /\.(zip|tar|gz|7z|rar)$/.test(name)
                  ? FileArchive
                  : /\.(docx?|odt|txt|md)$/.test(name)
                    ? FileText
                    : File;
  return <Icon className={className} />;
}

/**
 * Lazy thumbnail for the file list (#253): images load only once scrolled into
 * view; everything else shows its type icon. Until #249's cached
 * `/storage/thumbnail` route exists, small images use the download route.
 */
export function FileThumbnail({ node }: { node: StorageNode }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [visible, setVisible] = useState(false);
  const [failed, setFailed] = useState(false);
  const thumbable = IMAGE.test(node.mime_type) && node.size <= 2 * 1024 * 1024;

  useEffect(() => {
    if (!thumbable || !ref.current) return;
    const io = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setVisible(true);
        io.disconnect();
      }
    });
    io.observe(ref.current);
    return () => io.disconnect();
  }, [thumbable]);

  return (
    <span
      ref={ref}
      className="flex size-8 shrink-0 items-center justify-center overflow-hidden rounded bg-muted"
    >
      {thumbable && visible && !failed ? (
        <UserImage
          src={downloadUrl(node.path)}
          alt=""
          loading="lazy"
          onError={() => setFailed(true)}
          className="size-full object-cover"
        />
      ) : (
        <FileKindIcon node={node} />
      )}
    </span>
  );
}

/**
 * Native preview (#251): PDF, images, text and Markdown. The bytes are re-typed
 * client-side to the allow-listed MIME type, so the browser never sniffs them
 * as HTML. Until #249's `/storage/preview` (nosniff, CSP sandbox, 413 above the
 * limit) exists, it reads the download route.
 */
export function FilePreviewDialog({
  node,
  onOpenChange,
}: {
  node: StorageNode | null;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Dialog open={node !== null} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[90dvh] flex-col sm:max-w-4xl">
        {node && <PreviewBody key={node.path} node={node} />}
      </DialogContent>
    </Dialog>
  );
}

function PreviewBody({ node }: { node: StorageNode }) {
  const kind = previewKind(node);
  if (kind === "video" || kind === "audio")
    return <MediaBody node={node} kind={kind} />;
  return <DocumentBody node={node} />;
}

/** Streamed from the download route, which the media element seeks in. */
function MediaBody({
  node,
  kind,
}: {
  node: StorageNode;
  kind: "video" | "audio";
}) {
  return (
    <>
      <DialogHeader>
        <DialogTitle className="truncate pr-6">{node.name}</DialogTitle>
        <DialogDescription>{formatBytes(node.size)}</DialogDescription>
      </DialogHeader>
      {kind === "video" ? (
        // biome-ignore lint/a11y/useMediaCaption: members' own videos have no captions file
        <video
          src={downloadUrl(node.path)}
          controls
          autoPlay
          className="max-h-[70vh] w-full rounded-md bg-black"
        />
      ) : (
        // biome-ignore lint/a11y/useMediaCaption: members' own recordings have no captions file
        <audio src={downloadUrl(node.path)} controls className="w-full" />
      )}
      <Button asChild variant="outline" className="self-end">
        <a href={downloadUrl(node.path)}>
          <Download />
          Télécharger
        </a>
      </Button>
    </>
  );
}

function DocumentBody({ node }: { node: StorageNode }) {
  const kind = previewKind(node);
  const [state, setState] = useState<
    | { status: "loading" }
    | { status: "error" }
    | { status: "blob"; url: string }
    | { status: "text"; text: string }
  >({ status: "loading" });

  useEffect(() => {
    let live = true;
    let objectUrl: string | null = null;
    fetch(downloadUrl(node.path))
      .then(async (res) => {
        if (!res.ok) throw new Error(String(res.status));
        if (kind === "text" || kind === "markdown") {
          const text = await res.text();
          if (live) setState({ status: "text", text });
          return;
        }
        const bytes = await res.arrayBuffer();
        objectUrl = URL.createObjectURL(
          new Blob([bytes], {
            type: kind === "pdf" ? "application/pdf" : node.mime_type,
          })
        );
        if (live) setState({ status: "blob", url: objectUrl });
      })
      .catch(() => live && setState({ status: "error" }));
    return () => {
      live = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [node.path, node.mime_type, kind]);

  return (
    <>
      <DialogHeader>
        <DialogTitle className="truncate pr-6">{node.name}</DialogTitle>
        <DialogDescription>{formatBytes(node.size)}</DialogDescription>
      </DialogHeader>
      <div className="min-h-0 flex-1 overflow-auto rounded-md border bg-muted/30">
        {state.status === "loading" ? (
          <Skeleton className="h-[60vh] w-full" />
        ) : state.status === "error" ? (
          <p className="p-6 text-sm text-destructive">
            Aperçu indisponible. Vous pouvez télécharger le fichier.
          </p>
        ) : state.status === "text" ? (
          kind === "markdown" ? (
            <Markdown className="p-4">{state.text}</Markdown>
          ) : (
            <pre className="p-4 text-xs whitespace-pre-wrap break-words">
              {state.text}
            </pre>
          )
        ) : kind === "pdf" ? (
          <iframe
            src={state.url}
            title={node.name}
            className="h-[70vh] w-full border-0"
          />
        ) : (
          <UserImage
            src={state.url}
            alt={node.name}
            className="mx-auto max-h-[70vh] object-contain"
          />
        )}
      </div>
      <Button asChild variant="outline" className="self-end">
        <a href={downloadUrl(node.path)}>
          <Download />
          Télécharger
        </a>
      </Button>
    </>
  );
}

/**
 * "Ouvrir dans Nextcloud Office" (#252). With a token, Collabora is embedded:
 * its page is loaded by POSTing the token into the iframe, as the WOPI host
 * protocol asks, so it never shows in a URL. Otherwise the backend gives a
 * short-lived link, opened in a new tab.
 */
export function OfficeOpenDialog({
  node,
  onOpenChange,
}: {
  node: StorageNode | null;
  onOpenChange: (open: boolean) => void;
}) {
  const [office, setOffice] = useState<OfficeOpen | null>(null);
  const [error, setError] = useState<string | null>(null);
  const form = useRef<HTMLFormElement>(null);
  const { resolvedTheme } = useTheme();

  useEffect(() => {
    if (!node) return;
    let live = true;
    openInOffice(node.path).then((res) => {
      if (!live) return;
      if (!res.ok) return setError(res.error);
      if (res.data.mode === "tab") {
        window.open(res.data.url, "_blank", "noopener,noreferrer");
        onOpenChange(false);
        return;
      }
      setOffice(res.data);
    });
    return () => {
      live = false;
      setOffice(null);
      setError(null);
    };
  }, [node, onOpenChange]);

  useEffect(() => {
    if (office?.mode === "embed") form.current?.submit();
  }, [office]);

  const embed = office?.mode === "embed" ? office : null;
  const action = embed
    ? `${embed.url_src}${embed.url_src.includes("?") ? "&" : "?"}WOPISrc=${encodeURIComponent(embed.wopi_src)}`
    : "";

  return (
    <Dialog open={node !== null} onOpenChange={onOpenChange}>
      <DialogContent
        className={cn(
          embed &&
            "h-[90dvh] max-w-[95vw] grid-rows-[auto_minmax(0,1fr)] sm:max-w-[95vw]"
        )}
      >
        <DialogHeader>
          <DialogTitle>Nextcloud Office</DialogTitle>
          <DialogDescription>
            {error
              ? error
              : embed
                ? `« ${node?.name} », modifiable selon vos droits sur le dossier.`
                : `Ouverture de « ${node?.name} »…`}
          </DialogDescription>
        </DialogHeader>
        {embed && (
          <>
            <form
              ref={form}
              action={action}
              method="post"
              target="office-frame"
              className="hidden"
            >
              <input
                type="hidden"
                name="access_token"
                value={embed.access_token}
              />
              <input
                type="hidden"
                name="access_token_ttl"
                value={embed.access_token_ttl}
              />
              {/* Collabora otherwise follows its own last choice or the
                  system's, not AssoCORE's theme. */}
              <input
                type="hidden"
                name="ui_defaults"
                value={`UITheme=${resolvedTheme === "dark" ? "dark" : "light"}`}
              />
            </form>
            <iframe
              name="office-frame"
              title={`Nextcloud Office : ${node?.name ?? ""}`}
              className="size-full rounded-md border"
              allow="clipboard-read; clipboard-write; fullscreen"
            />
          </>
        )}
        {error && node && (
          <Button asChild variant="outline" className="self-end">
            <a href={downloadUrl(node.path)}>
              <ExternalLink />
              Télécharger à la place
            </a>
          </Button>
        )}
      </DialogContent>
    </Dialog>
  );
}
