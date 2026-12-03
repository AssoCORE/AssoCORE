import type { UserOut } from "@/lib/types";

// Stand-in for #198's `GET /user/me/export` (JSON, art. 15 and 20). The real one
// also covers notifications, reminders, registrations, staff duties, attendance
// and Nextcloud link metadata, then every later feature's data. Wiring means a
// BFF route that streams the backend's response as a download.
export function mockExport(user: UserOut) {
  return {
    _apercu:
      "Export fictif : seules les données de profil sont réelles, le reste arrive avec #198.",
    exported_at: new Date().toISOString(),
    user: {
      id: user.id,
      username: user.username,
      firstname: user.firstname,
      name: user.name,
      mail: user.mail,
      phone: user.phone,
      birth_date: user.birth_date,
    },
    roles: user.roles.map((r) => r.name),
    notifications: [],
    reminders: [],
    event_registrations: [],
    staff_duties: [],
    attendance: [],
    nextcloud_link: null,
  };
}
