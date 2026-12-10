"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { MailCheck } from "lucide-react";
import Link from "next/link";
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
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { forgotPassword } from "@/lib/actions/password";
import {
  type ForgotPasswordInput,
  forgotPasswordSchema,
} from "@/lib/auth/schemas";

export function ForgotPasswordForm() {
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const form = useForm<ForgotPasswordInput>({
    resolver: zodResolver(forgotPasswordSchema),
    defaultValues: { mail: "" },
  });

  async function onSubmit(values: ForgotPasswordInput) {
    setError(null);
    const status = await forgotPassword(values.mail);
    if (status === 429) {
      setError("Trop de demandes, réessayez dans une minute.");
      return;
    }
    if (status >= 500) {
      setError("Service indisponible, réessayez plus tard.");
      return;
    }
    // The backend answers 202 whether or not the address exists, so the page
    // says the same thing for every address.
    setSentTo(values.mail);
  }

  return (
    <Card className="w-full max-w-sm">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          Mot de passe oublié
        </CardTitle>
        <CardDescription>
          Entrez l’adresse email de votre compte : nous vous enverrons un lien
          pour choisir un nouveau mot de passe.
        </CardDescription>
      </CardHeader>
      {sentTo ? (
        <CardContent className="flex flex-col items-center gap-3 text-center">
          <MailCheck className="size-10 text-primary" />
          <p className="text-sm">
            Si un compte correspond à <strong>{sentTo}</strong>, un email vient
            de lui être envoyé. Le lien est valable une heure.
          </p>
          <p className="text-muted-foreground text-xs">
            Rien reçu ? Vérifiez vos spams, ou recommencez dans quelques
            minutes.
          </p>
        </CardContent>
      ) : (
        <Form {...form}>
          <form
            className="flex flex-col gap-6"
            onSubmit={form.handleSubmit(onSubmit)}
          >
            <CardContent className="space-y-4">
              <FormField
                control={form.control}
                name="mail"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Email</FormLabel>
                    <FormControl>
                      <Input type="email" autoComplete="email" {...field} />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
              {error && (
                <p role="alert" className="text-destructive text-sm">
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
                  ? "Envoi…"
                  : "Envoyer le lien de réinitialisation"}
              </Button>
            </CardFooter>
          </form>
        </Form>
      )}
      <CardFooter className="justify-center">
        <Link
          href="/login"
          className="text-muted-foreground text-sm underline underline-offset-4"
        >
          Retour à la connexion
        </Link>
      </CardFooter>
    </Card>
  );
}
