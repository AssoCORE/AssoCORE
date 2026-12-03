import { renderToStaticMarkup } from "react-dom/server";
import ReactMarkdown from "react-markdown";

import { mockImage } from "@/lib/mock/newsletter";
import { ASSET_PREFIX } from "@/lib/newsletter";

// Stand-in for `POST /newsletter/{id}/preview` (#261), where the backend renders
// with markdown-it (html=False), sanitises with nh3 and wraps the result in the
// branded template. Imported by the editor only: react-dom/server has no place
// in a Server Component bundle. Wiring F5 means deleting this file.

const escapeHtml = (s: string) =>
  s.replace(
    /[&<>"]/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c] ?? c
  );

/** Links: http(s) and mailto only. Images: uploaded `asset:` ones only, never remote. */
function urlTransform(url: string, key: string) {
  if (key === "src") {
    if (!url.startsWith(ASSET_PREFIX)) return "";
    return mockImage(Number(url.slice(ASSET_PREFIX.length)))?.url ?? "";
  }
  return /^(https?:|mailto:)/i.test(url.trim()) ? url : "";
}

export function mockRenderPreview(subject: string, bodyMd: string): string {
  const body = renderToStaticMarkup(
    <ReactMarkdown urlTransform={urlTransform}>{bodyMd}</ReactMarkdown>
  );
  return `<!doctype html><html lang="fr"><head><meta charset="utf-8"><style>
body{font-family:system-ui,sans-serif;margin:0;background:#f3f6f5;color:#1d2a33}
.wrap{max-width:600px;margin:0 auto;background:#fff;padding:32px}
.subject{color:#0f9d74;font-size:24px;margin-top:0}h1{font-size:20px}h2{font-size:18px;margin-top:28px}h3{font-size:16px}
a{color:#0f9d74}img{max-width:100%;height:auto}blockquote{border-left:3px solid #0f9d74;margin:0;padding-left:12px;color:#4b5b65}
.foot{font-size:12px;color:#6b7b85;margin-top:32px;border-top:1px solid #e3e8e6;padding-top:12px}
</style></head><body><div class="wrap">
<p class="subject">${escapeHtml(subject || "(sans objet)")}</p>
${body}
<p class="foot">Vous recevez cette lettre car vous y êtes abonné. <a href="#">Se désabonner</a></p>
</div></body></html>`;
}
