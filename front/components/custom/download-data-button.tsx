"use client";

import { Download } from "lucide-react";

import { useAuth } from "@/components/auth/AuthProvider";
import { NotWired } from "@/components/custom/not-wired";
import { Button } from "@/components/ui/button";
import { mockExport } from "@/lib/mock/export";

export function DownloadDataButton({ disabled }: { disabled?: boolean }) {
  const user = useAuth();

  function onDownload() {
    const blob = new Blob([JSON.stringify(mockExport(user), null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `assocore-mes-donnees-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Button
        variant="outline"
        size="sm"
        onClick={onDownload}
        disabled={disabled}
      >
        <Download />
        Télécharger mes données
      </Button>
      <NotWired issue={198} />
    </span>
  );
}
