import type { MemberCard } from "@/lib/types";

// Names for the mock data of features not wired yet (messaging, finance…). The
// real directory is `searchDirectory()` in lib/actions (`GET /directory/`).
export const mockDirectory: MemberCard[] = [
  { id: 1, firstname: "Admin", name: "AssoCORE", username: "admin" },
  { id: 2, firstname: "Camille", name: "Martin", username: "cmartin" },
  { id: 3, firstname: "Léa", name: "Dupont", username: "ldupont" },
  { id: 4, firstname: "Hugo", name: "Bernard", username: "hbernard" },
  { id: 5, firstname: "Inès", name: "Moreau", username: "imoreau" },
  { id: 6, firstname: "Yanis", name: "Petit", username: "ypetit" },
  { id: 7, firstname: "Chloé", name: "Laurent", username: "claurent" },
  { id: 8, firstname: "Nathan", name: "Garcia", username: "ngarcia" },
];

export function mockMember(id: number): MemberCard {
  return (
    mockDirectory.find((m) => m.id === id) ?? {
      id,
      firstname: "Adhérent",
      name: `n°${id}`,
      username: `user${id}`,
    }
  );
}
