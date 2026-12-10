import type { Metadata } from "next";
import { NewsletterSubscribeForm } from "@/components/custom/newsletter-subscribe-form";

export const metadata: Metadata = { title: "S’abonner à la newsletter" };

// Public sign-up for people without an account (double opt-in, #260).
export default function NewsletterSubscribePage() {
  return <NewsletterSubscribeForm />;
}
