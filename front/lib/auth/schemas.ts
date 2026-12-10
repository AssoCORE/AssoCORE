import { z } from "zod";

// Mirrors back/app/schemas/classes.py exactly, so client-side errors match
// the backend's 422s instead of contradicting them.
export const passwordSchema = z
  .string()
  .min(8, "8 caractères minimum")
  .max(50, "50 caractères maximum")
  .regex(
    /^(?=.*?[A-Z])(?=.*?[a-z])(?=.*?[0-9])(?=.*?[#?!@$%^&*-]).{8,}$/,
    "Doit contenir une majuscule, une minuscule, un chiffre et un de ces caractères : #?!@$%^&*-"
  );

export const phoneSchema = z
  .string()
  .regex(/^\+?[1-9]\d{1,14}$/, "Numéro de téléphone invalide")
  .optional()
  .or(z.literal(""));

export const loginSchema = z.object({
  username: z.string().min(1, "Champ obligatoire"),
  password: z.string().min(1, "Champ obligatoire"),
});
export type LoginInput = z.infer<typeof loginSchema>;

// Password reset (PR #173): `ForgotPasswordRequest {mail}`, `ResetPasswordRequest {token, password}`.
export const forgotPasswordSchema = z.object({
  mail: z.email("Adresse email invalide"),
});
export type ForgotPasswordInput = z.infer<typeof forgotPasswordSchema>;

export const resetPasswordSchema = z
  .object({
    password: passwordSchema,
    confirm: z.string().min(1, "Champ obligatoire"),
  })
  .refine((v) => v.password === v.confirm, {
    path: ["confirm"],
    message: "Les deux mots de passe ne correspondent pas",
  });
export type ResetPasswordInput = z.infer<typeof resetPasswordSchema>;

// Invitation acceptance (#187): the profile fields `/register` used to take,
// minus the email (it comes from the invitation), plus the newsletter consent.
export const invitationAcceptSchema = z
  .object({
    username: z.string().min(1, "Champ obligatoire"),
    firstname: z.string().min(1, "Champ obligatoire"),
    name: z.string().min(1, "Champ obligatoire"),
    password: passwordSchema,
    confirm: z.string().min(1, "Champ obligatoire"),
    phone: phoneSchema,
    birth_date: z.string().optional().or(z.literal("")),
    newsletter_opt_in: z.boolean(),
  })
  .refine((v) => v.password === v.confirm, {
    path: ["confirm"],
    message: "Les deux mots de passe ne correspondent pas",
  });
export type InvitationAcceptInput = z.infer<typeof invitationAcceptSchema>;
