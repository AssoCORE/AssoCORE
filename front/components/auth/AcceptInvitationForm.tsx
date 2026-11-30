"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { PartyPopper } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { NotWired } from "@/components/custom/not-wired";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import {
  type InvitationAcceptInput,
  invitationAcceptSchema,
} from "@/lib/auth/schemas";
import { mockAccept } from "@/lib/mock/invitations";
import {
  NEWSLETTER_CONSENT_VERSION,
  NEWSLETTER_CONSENT_WORDING,
} from "@/lib/newsletter";
import type { PublicInvitationOut } from "@/lib/types";

const textFields: {
  name: "username" | "firstname" | "name" | "phone" | "birth_date";
  label: string;
  type?: string;
  auto: string;
  optional?: boolean;
}[] = [
  { name: "firstname", label: "Prénom", auto: "given-name" },
  { name: "name", label: "Nom", auto: "family-name" },
  {
    name: "username",
    label: "Nom d’utilisateur (définitif)",
    auto: "username",
  },
  {
    name: "phone",
    label: "Téléphone",
    type: "tel",
    auto: "tel",
    optional: true,
  },
  {
    name: "birth_date",
    label: "Date de naissance",
    type: "date",
    auto: "bday",
    optional: true,
  },
];

export function AcceptInvitationForm({
  token,
  invitation,
}: {
  token: string;
  invitation: PublicInvitationOut;
}) {
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  const form = useForm<InvitationAcceptInput>({
    resolver: zodResolver(invitationAcceptSchema),
    defaultValues: {
      username: "",
      firstname: "",
      name: "",
      password: "",
      confirm: "",
      phone: "",
      birth_date: "",
      // Consent is opt-in: the box starts unticked (art. 7).
      newsletter_opt_in: false,
    },
  });

  async function onSubmit(values: InvitationAcceptInput) {
    setError(null);
    const res = await mockAccept(token, {
      username: values.username,
      firstname: values.firstname,
      name: values.name,
      password: values.password,
      // The backend logs the opt-in with the wording version it knows (#260).
      newsletter_opt_in: values.newsletter_opt_in,
      phone: values.phone || undefined,
      birth_date: values.birth_date
        ? `${values.birth_date}T00:00:00`
        : undefined,
    });
    if (res.ok) setDone(true);
    else setError(res.error);
  }

  if (done) {
    // The real accept returns a token pair and logs the user straight in.
    return (
      <Card className="w-full max-w-sm text-center">
        <CardHeader className="items-center">
          <PartyPopper className="mx-auto size-10 text-primary" />
          <CardTitle>Bienvenue !</CardTitle>
          <CardDescription>Votre compte est créé.</CardDescription>
        </CardHeader>
        <CardFooter>
          <Button asChild className="w-full">
            <Link href="/login">Se connecter</Link>
          </Button>
        </CardFooter>
      </Card>
    );
  }

  return (
    <Card className="w-full max-w-lg">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          Rejoindre l’association
          <NotWired issue={187} />
        </CardTitle>
        <CardDescription>
          {invitation.inviter_firstname
            ? `${invitation.inviter_firstname} vous invite à créer votre compte.`
            : "Vous êtes invité à créer votre compte."}
        </CardDescription>
      </CardHeader>
      <Form {...form}>
        <form onSubmit={form.handleSubmit(onSubmit)}>
          <CardContent className="grid gap-4 sm:grid-cols-2">
            <div className="grid gap-1.5 sm:col-span-2">
              <span className="text-sm font-medium">Email</span>
              <Input value={invitation.email} readOnly disabled />
            </div>
            {textFields.map((f) => (
              <FormField
                key={f.name}
                control={form.control}
                name={f.name}
                render={({ field }) => (
                  <FormItem
                    className={f.name === "username" ? "sm:col-span-2" : ""}
                  >
                    <FormLabel>
                      {f.label}
                      {f.optional && (
                        <span className="font-normal text-muted-foreground">
                          {" "}
                          (facultatif)
                        </span>
                      )}
                    </FormLabel>
                    <FormControl>
                      <Input type={f.type} autoComplete={f.auto} {...field} />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
            ))}
            <FormField
              control={form.control}
              name="password"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Mot de passe</FormLabel>
                  <FormControl>
                    <Input
                      type="password"
                      autoComplete="new-password"
                      {...field}
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={form.control}
              name="confirm"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Confirmation</FormLabel>
                  <FormControl>
                    <Input
                      type="password"
                      autoComplete="new-password"
                      {...field}
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={form.control}
              name="newsletter_opt_in"
              render={({ field }) => (
                <FormItem className="flex items-start gap-2 sm:col-span-2">
                  <FormControl>
                    <Checkbox
                      checked={field.value}
                      onCheckedChange={(v) => field.onChange(v === true)}
                    />
                  </FormControl>
                  <FormLabel className="font-normal leading-snug">
                    {NEWSLETTER_CONSENT_WORDING[NEWSLETTER_CONSENT_VERSION]}
                  </FormLabel>
                </FormItem>
              )}
            />

            {/* Art. 13 notice, moved here from /register. */}
            <p className="rounded-md bg-muted p-3 text-xs text-muted-foreground sm:col-span-2">
              L’association traite ces informations pour gérer votre adhésion
              (exécution du contrat). Seuls les membres du bureau y ont accès
              selon leur rôle ; les autres membres ne voient ni votre email ni
              votre téléphone. Vous pouvez consulter, corriger, exporter ou
              supprimer vos données depuis votre profil. Détails, durées de
              conservation et vos droits :{" "}
              <Link
                href="/confidentialite"
                target="_blank"
                className="underline underline-offset-2"
              >
                politique de confidentialité
              </Link>
              .
            </p>

            {error && (
              <p className="text-sm text-destructive sm:col-span-2">{error}</p>
            )}
          </CardContent>
          <CardFooter className="mt-4">
            <Button
              type="submit"
              className="w-full"
              disabled={form.formState.isSubmitting}
            >
              {form.formState.isSubmitting
                ? "Création du compte…"
                : "Créer mon compte"}
            </Button>
          </CardFooter>
        </form>
      </Form>
    </Card>
  );
}
