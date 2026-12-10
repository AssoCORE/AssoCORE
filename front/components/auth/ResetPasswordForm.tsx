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
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { resetPassword } from "@/lib/actions/password";
import {
  type ResetPasswordInput,
  resetPasswordSchema,
} from "@/lib/auth/schemas";

export function ResetPasswordForm({ token }: { token: string | null }) {
  const router = useRouter();
  const [error, setError] = useState<"invalid" | "rate" | "down" | null>(null);

  const form = useForm<ResetPasswordInput>({
    resolver: zodResolver(resetPasswordSchema),
    defaultValues: { password: "", confirm: "" },
  });

  async function onSubmit(values: ResetPasswordInput) {
    if (!token) return;
    setError(null);
    const status = await resetPassword(token, values.password);
    if (status === 204) {
      router.push("/login?reset=1");
      return;
    }
    setError(
      status === 400 || status === 422
        ? "invalid"
        : status === 429
          ? "rate"
          : "down"
    );
  }

  if (!token || error === "invalid") {
    return (
      <Card className="w-full max-w-sm">
        <CardHeader>
          <CardTitle>Lien invalide ou expiré</CardTitle>
          <CardDescription>
            Ce lien de réinitialisation ne fonctionne plus : il a déjà servi ou
            date de plus d’une heure.
          </CardDescription>
        </CardHeader>
        <CardFooter>
          <Button asChild className="w-full">
            <Link href="/forgot-password">Demander un nouveau lien</Link>
          </Button>
        </CardFooter>
      </Card>
    );
  }

  return (
    <Card className="w-full max-w-sm">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          Nouveau mot de passe
        </CardTitle>
        <CardDescription>
          8 à 50 caractères, avec une majuscule, une minuscule, un chiffre et un
          symbole parmi #?!@$%^&*-.
        </CardDescription>
      </CardHeader>
      <Form {...form}>
        <form
          className="flex flex-col gap-6"
          onSubmit={form.handleSubmit(onSubmit)}
        >
          <CardContent className="space-y-4">
            <FormField
              control={form.control}
              name="password"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Nouveau mot de passe</FormLabel>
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
            {error === "rate" && (
              <p className="text-destructive text-sm">
                Trop de tentatives, réessayez dans une minute.
              </p>
            )}
            {error === "down" && (
              <p className="text-destructive text-sm">
                Service indisponible, réessayez plus tard.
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
                ? "Enregistrement…"
                : "Changer le mot de passe"}
            </Button>
          </CardFooter>
        </form>
      </Form>
    </Card>
  );
}
