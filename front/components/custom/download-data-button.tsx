import { Download } from "lucide-react";

import { Button } from "@/components/ui/button";

/** Everything the association holds about the caller, as JSON (`GET /user/me/export`). */
export function DownloadDataButton({ disabled }: { disabled?: boolean }) {
  if (disabled)
    return (
      <Button variant="outline" size="sm" disabled>
        <Download />
        Télécharger mes données
      </Button>
    );
  return (
    <Button variant="outline" size="sm" asChild>
      <a href="/api/me/export" download>
        <Download />
        Télécharger mes données
      </a>
    </Button>
  );
}
