import { ChevronLeft } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiJson } from "@/lib/api";
import { BackendError } from "@/lib/backend";
import type { RenderedNewsletter } from "@/lib/types";

export const metadata: Metadata = { title: "Newsletter" };

// Read-only view of a sent newsletter, opened from its feed card (#229).
// GET /newsletter/{id}/web answers 404 for one not sent yet.
export default async function NewsletterReadPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const newsletter = await apiJson<RenderedNewsletter>(
    `/newsletter/${id}/web`
  ).catch((err) => {
    if (err instanceof BackendError && err.status === 404) notFound();
    throw err;
  });

  return (
    <div className="flex flex-1 flex-col gap-4">
      <Button asChild variant="ghost" size="sm" className="self-start">
        <Link href="/">
          <ChevronLeft />
          Retour au fil
        </Link>
      </Button>
      <header className="flex flex-wrap items-center gap-2">
        <h1 className="text-xl font-semibold">{newsletter.subject}</h1>
      </header>
      <Card className="flex-1 overflow-hidden p-0">
        {/* Empty sandbox: no scripts, no same-origin access, no navigation of
            the app, whatever the HTML holds. */}
        <iframe
          title={newsletter.subject}
          srcDoc={newsletter.html}
          sandbox=""
          referrerPolicy="no-referrer"
          className="h-[70vh] w-full border-0 bg-white"
        />
      </Card>
    </div>
  );
}
