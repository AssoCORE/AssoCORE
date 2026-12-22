// Plain text with http(s) URLs turned into links, for comments and messages
// (F9, F6): no Markdown, no HTML, just the auto-linking the spec asks for.
const URL_RE = /(https?:\/\/[^\s<]+[^\s<.,;:!?)\]'"])/g;

export function LinkifiedText({ text }: { text: string }) {
  const parts = text.split(URL_RE);
  return (
    <>
      {parts.map((part, i) =>
        i % 2 === 1 ? (
          <a
            // biome-ignore lint/suspicious/noArrayIndexKey: the split is stable for a given text
            key={i}
            href={part}
            target="_blank"
            rel="noopener noreferrer nofollow"
            className="text-primary underline underline-offset-2 break-all"
          >
            {part}
          </a>
        ) : (
          part
        )
      )}
    </>
  );
}
