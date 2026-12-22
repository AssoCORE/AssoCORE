"use client";

import { zodResolver } from "@hookform/resolvers/zod";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";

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
import type { InvitationAccept, PublicInvitationOut } from "@/lib/types";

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

/** The backend's errors on accept, in French (lib/api's table is server-only). */
function acceptError(status: number, body: { detail?: unknown } | null) {
  if (status === 404) return "Cette invitation n’est plus valable.";
  if (status === 429) return "Trop de tentatives, réessayez dans une minute.";
  if (status === 409)
    return body?.detail === "Username already taken"
      ? "Ce nom d’utilisateur est déjà pris."
      : "Un compte existe déjà avec cette adresse : connectez-vous.";
  if (status === 422) return "Certaines informations sont invalides.";
  return "Service indisponible, réessayez plus tard.";
}

export function AcceptInvitationForm({
  token,
  invitation,
  consentWording,
}: {
  token: string;
  invitation: PublicInvitationOut;
  /** The backend's current wording, the one it logs with the opt-in; null hides the box. */
  consentWording: string | null;
}) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);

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
    const body: InvitationAccept = {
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
    };
    try {
      const res = await fetch(
        `/api/auth/invitation/${encodeURIComponent(token)}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      );
      if (res.ok) {
        // The accept returned a token pair: the new member is logged in.
        router.push("/");
        router.refresh();
        return;
      }
      setError(acceptError(res.status, await res.json().catch(() => null)));
    } catch {
      setError(acceptError(503, null));
    }
  }

  return (
    <Card className="w-full max-w-lg">
      <CardHeader>
        <CardTitle>Rejoindre l’association</CardTitle>
        <CardDescription>
          {invitation.inviter_firstname
            ? `${invitation.inviter_firstname} vous invite à créer votre compte.`
            : "Vous êtes invité à créer votre compte."}
        </CardDescription>
      </CardHeader>
      <Form {...form}>
        <form
          className="flex flex-col gap-6"
          onSubmit={form.handleSubmit(onSubmit)}
        >
          <CardContent className="grid gap-4 sm:grid-cols-2">
            <div className="grid gap-1.5 sm:col-span-2">
              <span id="invitation-email" className="text-sm font-medium">
                Email
              </span>
              <Input
                value={invitation.email}
                readOnly
                disabled
                aria-labelledby="invitation-email"
              />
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
            {consentWording && (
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
                      {consentWording}
                    </FormLabel>
                  </FormItem>
                )}
              />
            )}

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
              <p
                role="alert"
                className="text-sm text-destructive sm:col-span-2"
              >
                {error}
              </p>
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
