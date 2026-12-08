import type { Metadata } from "next";
import { ResetPasswordForm } from "@/components/auth/ResetPasswordForm";

export const metadata: Metadata = { title: "Nouveau mot de passe" };

// Reachable signed in too: someone may open the emailed link in a browser that
// still holds another session.
export default async function ResetPasswordPage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string | string[] }>;
}) {
  const { token } = await searchParams;

  return (
    <div className="flex min-h-screen items-center justify-center p-6">
      <ResetPasswordForm token={typeof token === "string" ? token : null} />
    </div>
  );
}
