import type { Metadata } from "next";
import { NewsletterList } from "@/components/custom/newsletter-list";

export const metadata: Metadata = { title: "Newsletter" };

// Writers only, through the (manage) layout (#262).
export default function NewsletterPage() {
  return <NewsletterList />;
}
