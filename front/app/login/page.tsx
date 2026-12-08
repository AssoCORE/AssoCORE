import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { LoginForm } from "@/components/auth/LoginForm";
import { getCurrentUser } from "@/lib/auth/session";

export const metadata: Metadata = { title: "Connexion" };

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ reset?: string }>;
}) {
  const user = await getCurrentUser();
  if (user) redirect("/");
  const { reset } = await searchParams;

  return (
    <div className="flex min-h-screen items-center justify-center p-6">
      <div className="flex flex-col items-center gap-4">
        {reset === "1" && (
          <output className="w-full max-w-sm rounded-md border border-primary/40 bg-primary/10 px-3 py-2 text-sm">
            Mot de passe modifié : connectez-vous avec le nouveau.
          </output>
        )}
        <LoginForm />
        <Link
          href="/forgot-password"
          className="text-muted-foreground text-sm underline underline-offset-4"
        >
          Mot de passe oublié ?
        </Link>
        <Link
          href="/confidentialite"
          className="text-muted-foreground text-xs underline underline-offset-4"
        >
          Politique de confidentialité
        </Link>
        {/* Accounts only come from invitations (#189): there is no sign-up page. */}
        <p className="max-w-xs text-center text-muted-foreground text-sm">
          Pas encore de compte ? L’adhésion se fait sur invitation : demandez-la
          au bureau de l’association.
        </p>
      </div>
    </div>
  );
}
