import { format } from "date-fns";
import { fr } from "date-fns/locale";
import { ChevronLeft } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { NotWired } from "@/components/custom/not-wired";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { mockNewsletterWeb } from "@/lib/mock/newsletter";

export const metadata: Metadata = { title: "Newsletter" };

// Read-only view of a sent newsletter, opened from its feed card (#229).
// Mock until #261 adds GET /newsletter/{id}/web (try /newsletter/1).
export default async function NewsletterReadPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const newsletter = await mockNewsletterWeb(Number(id));
  if (!newsletter) notFound();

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
        <NotWired issue={261} />
        <p className="w-full text-sm text-muted-foreground">
          Envoyée le{" "}
          {format(new Date(newsletter.sent_at), "d MMMM yyyy", { locale: fr })}
        </p>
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
