"use server";

import { backendFetch } from "@/lib/backend";

// Password reset (#173), without an account: the status alone matters. Forgot
// answers 202 for every address; reset answers 204, 400 for a bad or expired
// token, 429 when rate-limited.

async function status(path: string, body: unknown): Promise<number> {
  try {
    const res = await backendFetch(path, {
      method: "POST",
      body: JSON.stringify(body),
    });
    return res.status;
  } catch {
    return 503;
  }
}

export async function forgotPassword(mail: string) {
  return status("/user/password/forgot", { mail });
}

export async function resetPassword(token: string, password: string) {
  return status("/user/password/reset", { token, password });
}
