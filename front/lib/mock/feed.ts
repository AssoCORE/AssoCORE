import type {
  CommentOut,
  MemberCard,
  PostOut,
  ReactionEmoji,
  RevisionOut,
} from "@/lib/types";

// Stand-in for #222's feed routes. Wiring F9 means server actions in
// lib/actions.ts, image URLs through a BFF route (`GET /feed/image/{id}` checks
// the audience), and `useRealtime(["feed"])` hints from #216.

const hoursAgo = (n: number) =>
  new Date(Date.now() - n * 60 * 60 * 1000).toISOString();
const wait = (ms = 300) => new Promise((r) => setTimeout(r, ms));

const camille: MemberCard = {
  id: 2,
  firstname: "Camille",
  name: "Martin",
  username: "cmartin",
};
const lea: MemberCard = {
  id: 3,
  firstname: "Léa",
  name: "Dupont",
  username: "ldupont",
};

/** A local placeholder picture: nothing is fetched from outside. */
function placeholder(label: string, hue: number) {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="400"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="hsl(${hue},70%,75%)"/><stop offset="1" stop-color="hsl(${hue + 40},70%,55%)"/></linearGradient></defs><rect width="640" height="400" fill="url(#g)"/><text x="320" y="210" font-family="sans-serif" font-size="32" fill="white" text-anchor="middle">${label}</text></svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

const noReactions = (): PostOut["reactions"] => [];

export const mockPosts: PostOut[] = [
  {
    id: 12,
    kind: "post",
    author: camille,
    title: "Bienvenue sur le fil de l’association",
    body_md:
      "Retrouvez ici **toutes les annonces** du bureau.\n\n- Les nouveaux évènements apparaissent automatiquement\n- Réagissez et commentez\n\nUne question ? Écrivez-nous sur [la messagerie](/messages).",
    audience: "all",
    audience_roles: [],
    pinned: true,
    comments_enabled: true,
    event: null,
    poll: null,
    newsletter: null,
    images: [],
    reactions: [
      {
        emoji: "👍",
        count: 4,
        mine: false,
        names: ["Léa", "Hugo", "Inès", "Yanis"],
      },
      { emoji: "🎉", count: 2, mine: true, names: ["Vous", "Chloé"] },
    ],
    comment_count: 2,
    created_at: hoursAgo(72),
    edited_at: hoursAgo(70),
  },
  {
    id: 11,
    kind: "event",
    author: lea,
    title: null,
    body_md: null,
    audience: "all",
    audience_roles: [],
    pinned: false,
    comments_enabled: true,
    event: { id: 1, title: "Assemblée générale", start_date: hoursAgo(-120) },
    poll: null,
    newsletter: null,
    images: [],
    reactions: [
      {
        emoji: "👍",
        count: 3,
        mine: false,
        names: ["Camille", "Hugo", "Nathan"],
      },
    ],
    comment_count: 0,
    created_at: hoursAgo(20),
    edited_at: null,
  },
  {
    id: 10,
    kind: "post",
    author: lea,
    title: "Retour en images sur le forum des assos",
    body_md: "Merci à toutes celles et ceux qui sont venus tenir le stand !",
    audience: "all",
    audience_roles: [],
    pinned: false,
    comments_enabled: true,
    event: null,
    poll: null,
    newsletter: null,
    images: [
      { id: 1, url: placeholder("Le stand", 160), alt: "Le stand" },
      { id: 2, url: placeholder("L’équipe", 200), alt: "L’équipe" },
      { id: 3, url: placeholder("Le public", 30), alt: "Le public" },
    ],
    reactions: [
      {
        emoji: "❤️",
        count: 6,
        mine: false,
        names: ["Camille", "Hugo", "Inès", "Yanis", "Chloé", "Nathan"],
      },
    ],
    comment_count: 1,
    created_at: hoursAgo(30),
    edited_at: null,
  },
  {
    id: 9,
    kind: "poll",
    author: camille,
    title: null,
    body_md: null,
    audience: "roles",
    audience_roles: ["staff"],
    pinned: false,
    comments_enabled: false,
    event: null,
    poll: {
      id: 1,
      question: "Quelle date pour la sortie d’été ?",
      closes_at: hoursAgo(-48),
    },
    newsletter: null,
    images: [],
    reactions: noReactions(),
    comment_count: 0,
    created_at: hoursAgo(50),
    edited_at: null,
  },
  {
    id: 8,
    kind: "newsletter",
    author: camille,
    title: null,
    body_md: null,
    audience: "all",
    audience_roles: [],
    pinned: false,
    comments_enabled: true,
    event: null,
    poll: null,
    newsletter: { id: 1, subject: "La lettre de novembre" },
    images: [],
    reactions: noReactions(),
    comment_count: 0,
    created_at: hoursAgo(200),
    edited_at: null,
  },
];

// Older posts, for "Voir plus".
for (let i = 7; i >= 1; i--) {
  mockPosts.push({
    ...mockPosts[2],
    id: i,
    title: `Annonce n°${i}`,
    body_md: "Une annonce plus ancienne du bureau.",
    images: [],
    reactions: noReactions(),
    comment_count: 0,
    created_at: hoursAgo(220 + (7 - i) * 24),
  });
}

export async function mockFeedPage(offset: number, limit: number) {
  await wait();
  return {
    items: mockPosts.slice(offset, offset + limit),
    total: mockPosts.length,
  };
}

/** `PUT|DELETE /feed/{id}/reactions/{emoji}`. */
export async function mockToggleReaction(
  post: PostOut,
  emoji: ReactionEmoji
): Promise<PostOut> {
  await wait(150);
  const existing = post.reactions.find((r) => r.emoji === emoji);
  let reactions = post.reactions;
  if (!existing) {
    reactions = [
      ...reactions,
      { emoji, count: 1, mine: true, names: ["Vous"] },
    ];
  } else if (existing.mine) {
    reactions = reactions
      .map((r) =>
        r.emoji === emoji
          ? {
              ...r,
              count: r.count - 1,
              mine: false,
              names: r.names.filter((n) => n !== "Vous"),
            }
          : r
      )
      .filter((r) => r.count > 0);
  } else {
    reactions = reactions.map((r) =>
      r.emoji === emoji
        ? { ...r, count: r.count + 1, mine: true, names: ["Vous", ...r.names] }
        : r
    );
  }
  return { ...post, reactions };
}

export const mockComments: Record<number, CommentOut[]> = {
  12: [
    {
      id: 2,
      author: lea,
      body: "Super initiative !",
      created_at: hoursAgo(60),
      edited_at: hoursAgo(59),
      deleted_at: null,
    },
    {
      id: 1,
      author: null,
      // Deleted: members get null; moderators still get the text until the purge.
      body: "Message hors sujet",
      created_at: hoursAgo(65),
      edited_at: null,
      deleted_at: hoursAgo(64),
    },
  ],
  10: [
    {
      id: 3,
      author: camille,
      body: "Les photos sont aussi dans le dossier partagé.",
      created_at: hoursAgo(28),
      edited_at: null,
      deleted_at: null,
    },
  ],
};

export const mockRevisions: Record<number, RevisionOut[]> = {
  2: [{ id: 1, body: "Super initiative", created_at: hoursAgo(60) }],
};

export async function mockCommentsPage(postId: number) {
  await wait();
  return [...(mockComments[postId] ?? [])].reverse();
}

export async function mockRevisionsOf(commentId: number) {
  await wait(150);
  return mockRevisions[commentId] ?? [];
}

export async function mockSave<T>(value: T): Promise<T> {
  await wait(350);
  return value;
}
