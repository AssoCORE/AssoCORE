"use client";

import "@mdxeditor/editor/style.css";

import dynamic from "next/dynamic";

import { Skeleton } from "@/components/ui/skeleton";

// MDXEditor touches `window` at import time, so it loads in the browser only.
const Editor = dynamic(
  () => import("./markdown-editor-impl").then((m) => m.MarkdownEditorImpl),
  { ssr: false, loading: () => <Skeleton className="h-40 w-full" /> }
);

/**
 * The shared CommonMark-only editor (F9 posts, F5 newsletters): headings, bold
 * and italic, lists, quotes, links, images and separators. No JSX, no raw HTML,
 * so the backend can render exactly what the editor shows.
 */
export function MarkdownEditor(props: {
  value: string;
  onChange: (markdown: string) => void;
  placeholder?: string;
  /** Shown in the image dialog; F5 returns an `asset:<id>` reference. */
  imageUploadHandler?: (file: File) => Promise<string>;
  /** Turns a stored src (F5: `asset:<id>`) into a URL the editor can display. */
  imagePreviewHandler?: (src: string) => Promise<string>;
}) {
  return <Editor {...props} />;
}
