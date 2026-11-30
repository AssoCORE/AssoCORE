"use client";

import { FolderDown } from "lucide-react";
import { useState } from "react";

import { NotWired } from "@/components/custom/not-wired";
import { Button } from "@/components/ui/button";

/**
 * "Télécharger mon espace" (#256): the personal Nextcloud space as a zip,
 * streamed through a BFF route once #249 adds it (portability, art. 20).
 */
export function DownloadSpaceButton({ disabled }: { disabled?: boolean }) {
  const [note, setNote] = useState(false);
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Button
        variant="outline"
        size="sm"
        disabled={disabled}
        onClick={() => setNote(true)}
      >
        <FolderDown />
        Télécharger mon espace
      </Button>
      <NotWired issue={249} />
      {note && (
        <span className="text-xs text-muted-foreground">
          L’archive zip de vos fichiers sera disponible ici.
        </span>
      )}
    </span>
  );
}
