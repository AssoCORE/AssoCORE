import type { NextRequest } from "next/server";

import { apiFetch, readDetail } from "@/lib/api";

// The accountant's CSV (finance roles): GET /expense/export.csv, streamed so
// the browser never holds the access token.
export async function GET(request: NextRequest) {
  const fy = request.nextUrl.searchParams.get("fiscal_year") ?? "";
  if (!/^\d{4}$/.test(fy))
    return Response.json(
      { detail: "fiscal_year is required" },
      { status: 400 }
    );
  const res = await apiFetch(`/expense/export.csv?fiscal_year=${fy}`);
  if (!res.ok || !res.body)
    return Response.json(
      { detail: await readDetail(res) },
      { status: res.status }
    );
  return new Response(res.body, {
    headers: {
      "Content-Type": res.headers.get("Content-Type") ?? "text/csv",
      "Content-Disposition":
        res.headers.get("Content-Disposition") ??
        `attachment; filename="depenses-${fy}.csv"`,
      "Cache-Control": "private, no-store",
    },
  });
}
