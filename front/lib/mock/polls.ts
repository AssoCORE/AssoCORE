import { mockDirectory } from "@/lib/mock/directory";
import type { MemberCard, PollCreate, PollOut } from "@/lib/types";

// Stand-in for #231. Unlike most mocks this one keeps the raw votes and applies
// the story's visibility rules itself, so the preview behaves like the server
// will: wiring F8 means calling the routes and deleting this whole file.

export const POLL_ANONYMOUS_MIN_VOTERS = 3;

type Viewer = { id: number; privileged: boolean };

type RawPoll = Omit<
  PollOut,
  | "options"
  | "my_votes"
  | "has_voted"
  | "participation_count"
  | "results_visible"
  | "too_few_voters"
  | "locked"
> & {
  options: { id: number; label: string }[];
  /** public / hidden: who chose what. */
  votes: Map<number, number[]>;
  /** anonymous: who took part, and unlinked per-option counts. */
  participants: Set<number>;
  counts: Map<number, number>;
};

const hoursFromNow = (n: number) =>
  new Date(Date.now() + n * 60 * 60 * 1000).toISOString();
const member = (id: number): MemberCard =>
  mockDirectory.find((m) => m.id === id) ?? mockDirectory[0];

let nextId = 100;

const polls: RawPoll[] = [
  {
    id: 1,
    creator: member(2),
    question: "Quelle date pour la sortie d’été ?",
    description:
      "Plusieurs réponses possibles : cochez toutes vos disponibilités.",
    mode: "public",
    max_choices: 3,
    results_visibility: "always",
    audience: "all",
    audience_roles: [],
    announce_in_feed: true,
    closes_at: hoursFromNow(48),
    closed_at: null,
    created_at: hoursFromNow(-50),
    options: [
      { id: 11, label: "Samedi 21 juin" },
      { id: 12, label: "Dimanche 22 juin" },
      { id: 13, label: "Samedi 28 juin" },
    ],
    votes: new Map([
      [3, [11, 13]],
      [4, [11]],
      [5, [12, 13]],
    ]),
    participants: new Set(),
    counts: new Map(),
  },
  {
    id: 2,
    creator: member(3),
    question: "Le local doit-il ouvrir le dimanche ?",
    description: null,
    mode: "hidden",
    max_choices: 1,
    results_visibility: "after_vote",
    audience: "all",
    audience_roles: [],
    announce_in_feed: false,
    closes_at: hoursFromNow(120),
    closed_at: null,
    created_at: hoursFromNow(-10),
    options: [
      { id: 21, label: "Oui" },
      { id: 22, label: "Non" },
      { id: 23, label: "Sans avis" },
    ],
    votes: new Map([
      [2, [21]],
      [6, [22]],
    ]),
    participants: new Set(),
    counts: new Map(),
  },
  {
    id: 3,
    creator: member(2),
    question: "Élection du représentant des bénévoles",
    description: "Vote anonyme et définitif.",
    mode: "anonymous",
    max_choices: 1,
    results_visibility: "after_close",
    audience: "all",
    audience_roles: [],
    announce_in_feed: true,
    closes_at: hoursFromNow(24),
    closed_at: null,
    created_at: hoursFromNow(-30),
    options: [
      { id: 31, label: "Inès Moreau" },
      { id: 32, label: "Yanis Petit" },
    ],
    votes: new Map(),
    participants: new Set([3, 4, 7]),
    counts: new Map([
      [31, 2],
      [32, 1],
    ]),
  },
  {
    id: 4,
    creator: member(3),
    question: "Thème de la soirée de rentrée",
    description: null,
    mode: "public",
    max_choices: 1,
    results_visibility: "after_close",
    audience: "all",
    audience_roles: [],
    announce_in_feed: false,
    closes_at: hoursFromNow(-72),
    closed_at: hoursFromNow(-72),
    created_at: hoursFromNow(-300),
    options: [
      { id: 41, label: "Années 80" },
      { id: 42, label: "Casino" },
      { id: 43, label: "Pyjama" },
    ],
    votes: new Map([
      [2, [41]],
      [3, [41]],
      [4, [42]],
      [5, [41]],
      [6, [43]],
    ]),
    participants: new Set(),
    counts: new Map(),
  },
  {
    id: 5,
    creator: member(2),
    question: "Faut-il changer de logo ?",
    description: null,
    mode: "anonymous",
    max_choices: 1,
    results_visibility: "after_close",
    audience: "roles",
    audience_roles: ["staff"],
    announce_in_feed: false,
    closes_at: hoursFromNow(-24),
    closed_at: hoursFromNow(-24),
    created_at: hoursFromNow(-200),
    options: [
      { id: 51, label: "Oui" },
      { id: 52, label: "Non" },
    ],
    votes: new Map(),
    participants: new Set([2, 5]),
    counts: new Map([
      [51, 1],
      [52, 1],
    ]),
  },
];

const isClosed = (p: RawPoll) =>
  p.closed_at !== null ||
  (p.closes_at !== null && new Date(p.closes_at) < new Date());

/** What `GET /poll/{id}` returns to this viewer. */
function view(p: RawPoll, viewer: Viewer): PollOut {
  const closed = isClosed(p);
  const anonymous = p.mode === "anonymous";
  const myVotes = anonymous ? null : (p.votes.get(viewer.id) ?? []);
  const hasVoted = anonymous
    ? p.participants.has(viewer.id)
    : (myVotes?.length ?? 0) > 0;
  const participation = anonymous ? p.participants.size : p.votes.size;

  let resultsVisible: boolean;
  if (anonymous) resultsVisible = closed;
  else if (viewer.privileged) resultsVisible = true;
  else
    resultsVisible =
      p.results_visibility === "always" ||
      (p.results_visibility === "after_vote" && hasVoted) ||
      closed;

  const tooFew =
    anonymous && closed && p.participants.size < POLL_ANONYMOUS_MIN_VOTERS;

  return {
    ...p,
    closed_at: closed ? (p.closed_at ?? p.closes_at) : null,
    options: p.options.map((o) => {
      const voterIds = [...p.votes.entries()]
        .filter(([, opts]) => opts.includes(o.id))
        .map(([uid]) => uid);
      const count = anonymous ? (p.counts.get(o.id) ?? 0) : voterIds.length;
      return {
        ...o,
        count: resultsVisible && !tooFew ? count : null,
        voters:
          p.mode === "public" && resultsVisible ? voterIds.map(member) : null,
      };
    }),
    my_votes: myVotes,
    has_voted: hasVoted,
    participation_count: participation,
    results_visible: resultsVisible && !tooFew,
    too_few_voters: tooFew,
    locked: participation > 0,
  };
}

const wait = (ms = 300) => new Promise((r) => setTimeout(r, ms));

export async function mockListPolls(
  status: "open" | "closed",
  viewer: Viewer
): Promise<PollOut[]> {
  await wait();
  return polls
    .filter((p) => (status === "closed" ? isClosed(p) : !isClosed(p)))
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
    .map((p) => view(p, viewer));
}

export async function mockGetPoll(id: number, viewer: Viewer) {
  await wait(150);
  const p = polls.find((x) => x.id === id);
  return p ? view(p, viewer) : null;
}

/** `POST /poll/{id}/vote`; a second anonymous vote is the server's 409. */
export async function mockVote(
  id: number,
  optionIds: number[],
  viewer: Viewer
): Promise<{ ok: true; poll: PollOut } | { ok: false; error: string }> {
  await wait();
  const p = polls.find((x) => x.id === id);
  if (!p || isClosed(p)) return { ok: false, error: "Ce sondage est clos." };
  if (optionIds.length === 0 || optionIds.length > p.max_choices)
    return {
      ok: false,
      error: `Choisissez entre 1 et ${p.max_choices} réponse(s).`,
    };
  if (p.mode === "anonymous") {
    if (p.participants.has(viewer.id))
      return {
        ok: false,
        error: "Vous avez déjà voté : un vote anonyme est définitif.",
      };
    p.participants.add(viewer.id);
    for (const o of optionIds) p.counts.set(o, (p.counts.get(o) ?? 0) + 1);
  } else {
    p.votes.set(viewer.id, optionIds);
  }
  return { ok: true, poll: view(p, viewer) };
}

export async function mockClosePoll(id: number, viewer: Viewer) {
  await wait();
  const p = polls.find((x) => x.id === id);
  if (p) p.closed_at = new Date().toISOString();
  return p ? view(p, viewer) : null;
}

export async function mockDeletePoll(id: number) {
  await wait();
  const i = polls.findIndex((x) => x.id === id);
  if (i >= 0) polls.splice(i, 1);
}

export async function mockSavePoll(
  body: PollCreate,
  viewer: Viewer & { card: MemberCard },
  id?: number
): Promise<PollOut> {
  await wait(400);
  const existing = id ? polls.find((x) => x.id === id) : undefined;
  const { options: labels, ...fields } = body;
  const options = labels.map((label, i) => ({
    id: existing?.options[i]?.id ?? nextId++ * 10,
    label,
  }));
  if (existing) {
    Object.assign(existing, fields, { options });
    return view(existing, viewer);
  }
  const created: RawPoll = {
    ...fields,
    id: nextId++,
    creator: viewer.card,
    closed_at: null,
    created_at: new Date().toISOString(),
    options,
    votes: new Map(),
    participants: new Set(),
    counts: new Map(),
  };
  polls.unshift(created);
  return view(created, viewer);
}
