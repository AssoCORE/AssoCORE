import type { Metadata } from "next";
import { DocumentsAdmin } from "@/components/custom/documents-admin";

export const metadata: Metadata = { title: "Documents" };

// Finance roles only, through the (finance) layout.
export default function DocumentsPage() {
  return <DocumentsAdmin />;
}
