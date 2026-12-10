import { apiFetch, readDetail } from "@/lib/api";

// Streams a backend file (a document's PDF, the logo, an uploaded image) to the
// browser, which never holds the access token. Only these GET routes pass:
// this is not a general proxy. The backend still checks who may read each one.
const ALLOWED = [
  /^document\/\d+\/pdf$/,
  /^settings\/(logo|signature)$/,
  /^newsletter\/image\/\d+$/,
  /^feed\/image\/\d+$/,
  /^inventory\/\d+\/photo$/,
  /^event\/\d+\/photo$/,
  /^expense\/receipt\/\d+$/,
  /^attachment\/\d+$/,
];

export async function GET(
  _request: Request,
  { params }: { params: Promise<{ path: string[] }> }
) {
  const path = (await params).path.join("/");
  if (!ALLOWED.some((re) => re.test(path)))
    return Response.json({ detail: "Not found" }, { status: 404 });

  const res = await apiFetch(`/${path}`);
  if (!res.ok || !res.body)
    return Response.json(
      { detail: await readDetail(res) },
      { status: res.status }
    );

  const headers = new Headers({
    "Content-Type":
      res.headers.get("Content-Type") ?? "application/octet-stream",
    "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
  });
  const disposition = res.headers.get("Content-Disposition");
  if (disposition) headers.set("Content-Disposition", disposition);
  return new Response(res.body, { headers });
}
