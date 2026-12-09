import { FolderDown } from "lucide-react";

import { Button } from "@/components/ui/button";

/**
 * "Télécharger mon espace" (#256): the personal Nextcloud space as a zip
 * (portability, art. 20), streamed by `/api/storage/archive`.
 */
export function DownloadSpaceButton({ disabled }: { disabled?: boolean }) {
  if (disabled)
    return (
      <Button variant="outline" size="sm" disabled>
        <FolderDown />
        Télécharger mon espace
      </Button>
    );
  return (
    <Button variant="outline" size="sm" asChild>
      <a href="/api/storage/archive" download>
        <FolderDown />
        Télécharger mon espace
      </a>
    </Button>
  );
}
