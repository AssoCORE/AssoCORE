import { NewsletterSubscribeForm } from "@/components/custom/newsletter-subscribe-form";

// Public sign-up for people without an account (double opt-in, #260).
export default function NewsletterSubscribePage() {
  return <NewsletterSubscribeForm />;
}
