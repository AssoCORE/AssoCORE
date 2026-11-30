import type { MemberCard } from "@/lib/types";

// Stand-in for #208's `GET /directory/?q=` (a `Page[MemberCard]`), which F6's
// new-conversation picker and the event staff picker both search.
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

const fold = (s: string) =>
  s
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();

export async function mockSearchDirectory(q: string): Promise<MemberCard[]> {
  await new Promise((r) => setTimeout(r, 150));
  const needle = fold(q.trim());
  if (!needle) return [];
  return mockDirectory
    .filter((m) =>
      fold(`${m.firstname} ${m.name} ${m.username}`).includes(needle)
    )
    .slice(0, 8);
}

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
