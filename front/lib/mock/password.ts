// Stand-in for PR #173's `POST /user/password/forgot` (202, same answer for every
// address) and `POST /user/password/reset` (204, or 400 for a bad token, 429 when
// rate-limited). Wiring A1 means adding `app/api/auth/password/{forgot,reset}`
// BFF routes and calling them from the forms instead.

const wait = () => new Promise((r) => setTimeout(r, 500));

export async function mockForgotPassword(): Promise<number> {
  await wait();
  return 202;
}

/** The token `expired` simulates the backend's 400, `slow-down` its 429. */
export async function mockResetPassword(token: string): Promise<number> {
  await wait();
  if (token === "expired") return 400;
  if (token === "slow-down") return 429;
  return 204;
}
