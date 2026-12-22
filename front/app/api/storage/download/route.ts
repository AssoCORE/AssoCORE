import { apiFetch, query, readDetail } from "@/lib/api";

// Streams GET /storage/download through Next.js so the browser gets the file
// without ever holding the access token. A byte range passes both ways, so a
// video plays and seeks without being downloaded first.
const PASSED = ["Content-Length", "Content-Range", "Accept-Ranges"];

export async function GET(request: Request) {
  const path = new URL(request.url).searchParams.get("path");
  if (!path)
    return Response.json({ detail: "path is required" }, { status: 400 });

  const range = request.headers.get("Range");
  const res = await apiFetch(
    `/storage/download${query({ path })}`,
    range ? { headers: { Range: range } } : undefined
  );
  if (!res.ok || !res.body) {
    return Response.json(
      { detail: await readDetail(res) },
      { status: res.status }
    );
  }

  const headers = new Headers({
    "Content-Type":
      res.headers.get("Content-Type") ?? "application/octet-stream",
    "Content-Disposition":
      res.headers.get("Content-Disposition") ??
      `attachment; filename="${path.split("/").pop()}"`,
    "X-Content-Type-Options": "nosniff",
  });
  for (const name of PASSED) {
    const value = res.headers.get(name);
    if (value) headers.set(name, value);
  }
  return new Response(res.body, { status: res.status, headers });
}
