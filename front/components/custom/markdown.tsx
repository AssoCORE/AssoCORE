import Link from "next/link";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { UserImage } from "@/components/custom/user-image";

import { cn } from "@/lib/utils";

// Posts and newsletters are CommonMark written in MDXEditor. react-markdown never
// renders raw HTML (no rehype-raw), and this allow-list drops any link or
// image that isn't http(s), mailto or an in-app path.
const SAFE_URL = /^(https?:|mailto:|\/(?!\/))/i;

export function safeUrl(url: string) {
  return SAFE_URL.test(url.trim()) ? url : "";
}

const components: Components = {
  h1: (p) => <h3 className="mt-3 text-base font-semibold" {...p} />,
  h2: (p) => <h4 className="mt-3 text-sm font-semibold" {...p} />,
  h3: (p) => <h5 className="mt-2 text-sm font-semibold" {...p} />,
  p: (p) => <p className="my-2" {...p} />,
  ul: (p) => <ul className="my-2 list-disc pl-5" {...p} />,
  ol: (p) => <ol className="my-2 list-decimal pl-5" {...p} />,
  blockquote: (p) => (
    <blockquote
      className="my-2 border-l-2 border-primary/50 pl-3 text-muted-foreground"
      {...p}
    />
  ),
  hr: () => <hr className="my-3 border-border" />,
  code: (p) => (
    <code className="rounded bg-muted px-1 py-0.5 font-mono text-xs" {...p} />
  ),
  a: ({ href = "", children }) =>
    href.startsWith("/") ? (
      <Link href={href} className="text-primary underline underline-offset-2">
        {children}
      </Link>
    ) : (
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer nofollow"
        className="text-primary underline underline-offset-2"
      >
        {children}
      </a>
    ),
  // Remote images would leak readers' IPs: only in-app ones are shown.
  img: ({ src, alt }) => {
    if (typeof src !== "string" || !src.startsWith("/")) return null;
    return (
      <UserImage
        src={src}
        alt={alt ?? ""}
        className="my-2 max-h-96 rounded-md"
      />
    );
  },
};

export function Markdown({
  children,
  className,
}: {
  children: string;
  className?: string;
}) {
  return (
    <div className={cn("text-sm leading-relaxed break-words", className)}>
      <ReactMarkdown components={components} urlTransform={safeUrl}>
        {children}
      </ReactMarkdown>
    </div>
  );
}

// Messages (F6) are short: headings read as bold lines, and paragraphs sit tight.
const chatComponents: Components = {
  ...components,
  h1: (p) => <p className="font-semibold" {...p} />,
  h2: (p) => <p className="font-semibold" {...p} />,
  h3: (p) => <p className="font-semibold" {...p} />,
  p: (p) => <p className="my-1 first:mt-0 last:mb-0" {...p} />,
  pre: (p) => (
    <pre
      className="my-1 overflow-x-auto rounded-md bg-muted p-2 font-mono text-xs [&_code]:bg-transparent [&_code]:p-0"
      {...p}
    />
  ),
};

/**
 * A message as Markdown, the way chat apps read it: bare URLs become links
 * (GFM), and every line break counts, where CommonMark would join the lines.
 */
export function ChatMarkdown({ text }: { text: string }) {
  return (
    <div className="text-sm break-words">
      <ReactMarkdown
        components={chatComponents}
        remarkPlugins={[remarkGfm]}
        urlTransform={safeUrl}
      >
        {text.replace(/\n/g, "  \n")}
      </ReactMarkdown>
    </div>
  );
}
