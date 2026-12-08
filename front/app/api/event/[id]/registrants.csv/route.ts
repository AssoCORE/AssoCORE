import { apiFetch, readDetail } from "@/lib/api";

// Streams GET /event/{id}/registrants.csv (organisers only) through Next.js so the
// browser downloads the attendance sheet without holding the access token.
export async function GET(
  _request: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  if (!/^\d+$/.test(id))
    return Response.json({ detail: "Event not found" }, { status: 404 });

  const res = await apiFetch(`/event/${id}/registrants.csv`);
  if (!res.ok || !res.body) {
    return Response.json(
      { detail: await readDetail(res) },
      { status: res.status }
    );
  }

  return new Response(res.body, {
    headers: {
      "Content-Type": res.headers.get("Content-Type") ?? "text/csv",
      "Content-Disposition":
        res.headers.get("Content-Disposition") ??
        `attachment; filename="event-${id}-registrants.csv"`,
      // A list of names: never let a shared cache keep it.
      "Cache-Control": "private, no-store",
    },
  });
}
