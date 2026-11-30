import Link from "next/link";

import { AcceptInvitationForm } from "@/components/auth/AcceptInvitationForm";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { mockPublicInvitation } from "@/lib/mock/invitations";

// Public: proxy.ts lets /invitation through. Mock until #187 adds
// GET /public/invitation/{token}; try the tokens "expired" and "used".
export default async function InvitationPage({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  const { token } = await params;
  const invitation = await mockPublicInvitation(token);

  return (
    <div className="flex min-h-screen items-center justify-center p-6">
      {invitation === "expired" || invitation === "used" ? (
        <Card className="w-full max-w-sm">
          <CardHeader>
            <CardTitle>
              {invitation === "used"
                ? "Invitation déjà utilisée"
                : "Invitation expirée"}
            </CardTitle>
            <CardDescription>
              {invitation === "used"
                ? "Le compte a déjà été créé avec ce lien : connectez-vous."
                : "Ce lien n’est plus valable. Demandez à la personne qui vous a invité de vous renvoyer une invitation."}
            </CardDescription>
          </CardHeader>
          {invitation === "used" && (
            <CardFooter>
              <Button asChild className="w-full">
                <Link href="/login">Se connecter</Link>
              </Button>
            </CardFooter>
          )}
        </Card>
      ) : (
        <AcceptInvitationForm token={token} invitation={invitation} />
      )}
    </div>
  );
}
