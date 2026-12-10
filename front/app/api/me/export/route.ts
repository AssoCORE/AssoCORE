import { apiFetch, readDetail } from "@/lib/api";

// GET /user/me/export (art. 15 and 20) as a JSON download, through the BFF so
// the browser never holds the access token.
export async function GET() {
  const res = await apiFetch("/user/me/export");
  if (!res.ok || !res.body)
    return Response.json(
      { detail: await readDetail(res) },
      { status: res.status }
    );
  const day = new Date().toISOString().slice(0, 10);
  return new Response(res.body, {
    headers: {
      "Content-Type": "application/json",
      "Content-Disposition": `attachment; filename="assocore-mes-donnees-${day}.json"`,
      "Cache-Control": "private, no-store",
    },
  });
}
