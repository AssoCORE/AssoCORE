import { NotFoundCard } from "@/components/custom/not-found-card";

// notFound() in a protected page (an event or member id that doesn't exist):
// inside the app shell, so the sidebar stays usable.
export default function ProtectedNotFound() {
  return <NotFoundCard fullScreen={false} />;
}
