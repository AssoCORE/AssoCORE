import type { Metadata } from "next";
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
import { readDetail } from "@/lib/api";
import { BackendError, backendFetch } from "@/lib/backend";
import type { ConsentWording, PublicInvitationOut } from "@/lib/types";

/** The newsletter consent text the backend records with an opt-in. */
async function consentWording(): Promise<string | null> {
  try {
    const res = await backendFetch("/public/newsletter/wording");
    return res.ok ? ((await res.json()) as ConsentWording).text : null;
  } catch {
    return null;
  }
}

export const metadata: Metadata = { title: "Invitation" };

// Public: proxy.ts lets /invitation through. The backend answers 404 alike for an
// unknown, expired, revoked or already used token, so the page can't tell them apart.
export default async function InvitationPage({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  const { token } = await params;
  const res = await backendFetch(
    `/public/invitation/${encodeURIComponent(token)}`
  );
  if (!res.ok && res.status !== 404)
    throw new BackendError(res.status, await readDetail(res));
  const invitation: PublicInvitationOut | null = res.ok
    ? await res.json()
    : null;

  return (
    <div className="flex min-h-screen items-center justify-center p-6">
      {invitation ? (
        <AcceptInvitationForm
          token={token}
          invitation={invitation}
          consentWording={await consentWording()}
        />
      ) : (
        <Card className="w-full max-w-sm">
          <CardHeader>
            <CardTitle>Invitation plus valable</CardTitle>
            <CardDescription>
              Ce lien a expiré, a été révoqué ou a déjà servi à créer un compte.
              Si c’est le vôtre, connectez-vous ; sinon, demandez à la personne
              qui vous a invité de vous renvoyer une invitation.
            </CardDescription>
          </CardHeader>
          <CardFooter>
            <Button asChild className="w-full">
              <Link href="/login">Se connecter</Link>
            </Button>
          </CardFooter>
        </Card>
      )}
    </div>
  );
}
