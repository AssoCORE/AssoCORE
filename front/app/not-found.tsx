import type { Metadata } from "next";

import { NotFoundCard } from "@/components/custom/not-found-card";

export const metadata: Metadata = { title: "Page introuvable" };

// Unknown URLs, and notFound() on the public pages.
export default function NotFound() {
  return <NotFoundCard />;
}
