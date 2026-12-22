import { apiFetch, readDetail } from "@/lib/api";

// "Télécharger mon espace" (#256, art. 20): GET /storage/archive streamed as a
// zip, so the browser never holds the access token. Shared folders are left
// out by the backend: they belong to the association.
export async function GET() {
  const res = await apiFetch("/storage/archive");
  if (!res.ok || !res.body)
    return Response.json(
      { detail: await readDetail(res) },
      { status: res.status }
    );
  return new Response(res.body, {
    headers: {
      "Content-Type": res.headers.get("Content-Type") ?? "application/zip",
      "Content-Disposition":
        res.headers.get("Content-Disposition") ??
        'attachment; filename="mon-espace.zip"',
      "Cache-Control": "private, no-store",
    },
  });
}
