import type { Metadata } from "next";
import { ApiDocsView } from "@/components/custom/api-docs-view";
import { apiJson } from "@/lib/api";

export const metadata: Metadata = { title: "Documentation API" };

// Admin-only through the (admin) layout, and GET /admin/openapi.json is
// require_admin on the backend: the live schema of the running API (#213).
export default async function ApiDocsPage() {
  const spec = await apiJson<object>("/admin/openapi.json").catch(() => null);
  return (
    <div className="flex flex-1 flex-col gap-4">
      <h1 className="text-xl font-semibold">Documentation de l’API</h1>
      <p className="text-sm text-muted-foreground">
        Lecture seule : les appels ne peuvent pas être testés d’ici, faute de
        jeton côté navigateur.
      </p>
      {spec ? (
        <ApiDocsView spec={spec} />
      ) : (
        <p className="text-sm text-destructive">
          Le schéma de l’API n’a pas pu être chargé.
        </p>
      )}
    </div>
  );
}
