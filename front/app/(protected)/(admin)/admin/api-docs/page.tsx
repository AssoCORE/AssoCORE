import type { Metadata } from "next";
import { ApiDocsView } from "@/components/custom/api-docs-view";
import { NotWired } from "@/components/custom/not-wired";
import { mockOpenApi } from "@/lib/mock/openapi";

export const metadata: Metadata = { title: "Documentation API" };

// Admin-only through the (admin) layout. The schema is a mock until #213.
export default function ApiDocsPage() {
  return (
    <div className="flex flex-1 flex-col gap-4">
      <header className="flex flex-wrap items-center gap-2">
        <h1 className="text-xl font-semibold">Documentation de l’API</h1>
        <NotWired issue={213} />
      </header>
      <p className="text-sm text-muted-foreground">
        Lecture seule : les appels ne peuvent pas être testés d’ici, faute de
        jeton côté navigateur.
      </p>
      <ApiDocsView spec={mockOpenApi} />
    </div>
  );
}
