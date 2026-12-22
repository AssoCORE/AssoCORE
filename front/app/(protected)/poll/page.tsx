import type { Metadata } from "next";
import { PollsView } from "@/components/custom/polls-view";

export const metadata: Metadata = { title: "Sondages" };

// `?open=<id>` scrolls to and highlights one poll (links from the feed,
// notifications and the home page card).
export default async function PollsPage({
  searchParams,
}: {
  searchParams: Promise<{ open?: string }>;
}) {
  const { open } = await searchParams;
  return (
    <PollsView highlight={open && /^\d+$/.test(open) ? Number(open) : null} />
  );
}
