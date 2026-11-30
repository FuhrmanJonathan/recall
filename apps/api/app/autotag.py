"""Auto-tagging: cluster the cards, let the LLM name each cluster, then add a few overlaps.

Both modes put tags on CARDS (never one label on the whole deck):

  1. every card (question + answer) is embedded in ONE embeddings request,
  2. the cards are split into a number of groups that scales with deck size
     (agglomerative / Ward clustering). Groups that come out too small are dissolved
     into their nearest neighbours, so every tag covers at least ``min_cards`` cards,
  3. ONE chat request names every group and may list cards from OTHER groups that are
     also clearly about that group's topic (a card about insulin can be both
     "pancreatic hormones" and "glucose regulation"),
  4. same-named groups merge, overlaps are capped, and tags on too few cards are dropped.

"general" (basic)    -> about 1 tag per 10 cards, at most 2 tags per card.
"specific" (detailed) -> about 1 tag per 5 cards, at most 3 tags per card.
Every tag covers at least 2 cards in tiny decks, 3 in normal decks and 4 in big ones.
"""

import logging
import math
from dataclasses import dataclass

import numpy as np
from openai import OpenAIError
from pydantic import BaseModel

from app import config
from app.flashcards import CardDraft, GenerationError, get_client
from app.study import normalize_label

log = logging.getLogger(__name__)

NOISE = -1
TAG_MODES = ("general", "specific")
_QUESTION_CHARS = 220  # card text shown to the model when naming groups
_ANSWER_CHARS = 140
_OVERLAP_MARGIN = 0.1  # cosine slack when checking a suggested second/third tag


@dataclass(frozen=True)
class TagPlan:
    groups: int         # how many clusters to cut the deck into
    min_cards: int      # smallest number of cards a tag may cover
    max_per_card: int   # most tags a single card may get
    max_share: float    # overlap tags may not grow a tag past this share of the deck


def min_cards_per_tag(n_cards: int) -> int:
    """3-4 cards per tag once the deck is big enough; pairs only in tiny decks."""
    if n_cards < 12:
        return 2
    return 3 if n_cards < 40 else 4


def tag_plan(n_cards: int, mode: str) -> TagPlan:
    """How many tags a deck of ``n_cards`` should get. Proportional to deck size."""
    m = min_cards_per_tag(n_cards)
    if mode == "general":
        wanted, per_card, share = min(8, max(2, round(n_cards / 10))), 2, 0.5
    else:
        wanted, per_card, share = min(24, max(3, round(n_cards / 5))), 3, 0.34
    groups = min(wanted, n_cards // m)
    return TagPlan(groups=groups if groups >= 2 else 0, min_cards=m,
                   max_per_card=per_card, max_share=share)


# --- clustering (pure numpy / scikit-learn, no network) ---------------------------------


def _normalize(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)


def _unit(vector: np.ndarray) -> np.ndarray:
    norm = np.linalg.norm(vector)
    return vector / norm if norm else vector


def _centroids(unit: np.ndarray, labels: np.ndarray, ids: list[int]) -> np.ndarray:
    return _normalize(np.stack([unit[labels == i].mean(axis=0) for i in ids]))


def _absorb_small(unit: np.ndarray, labels: np.ndarray, min_cards: int) -> np.ndarray:
    """Dissolve groups smaller than ``min_cards``; each card moves to its nearest group."""
    labels = labels.copy()
    while True:
        ids, counts = np.unique(labels, return_counts=True)
        if len(ids) < 2 or counts.min() >= min_cards:
            return labels
        small = int(ids[np.argmin(counts)])
        rest = [int(i) for i in ids if i != small]
        centroids = _centroids(unit, labels, rest)
        for idx in np.flatnonzero(labels == small):
            labels[idx] = rest[int(np.argmax(centroids @ unit[idx]))]


def cluster_embeddings(embeddings: np.ndarray, mode: str) -> np.ndarray:
    """Return a group id (0..k-1) per card, or all ``NOISE`` when the deck is too small.

    Every card lands in exactly one group, and every group has >= ``min_cards`` cards.
    """
    from sklearn.cluster import AgglomerativeClustering

    n = len(embeddings)
    plan = tag_plan(n, mode)
    if plan.groups < 2:
        return np.full(n, NOISE)
    unit = _normalize(np.asarray(embeddings, dtype=np.float64))
    # Ward on unit vectors ~ cosine distance, and it gives an exact number of groups.
    labels = AgglomerativeClustering(n_clusters=plan.groups, linkage="ward").fit_predict(unit)
    labels = _absorb_small(unit, labels, plan.min_cards)
    if len(set(labels.tolist())) < 2:
        return np.full(n, NOISE)  # one tag on every card is not useful
    _, dense = np.unique(labels, return_inverse=True)
    return dense.astype(int)


# --- OpenAI calls ------------------------------------------------------------------------


NAMING_INSTRUCTIONS = """\
You label groups of flashcards from ONE student's deck. The cards were split into groups \
of similar content. For every group:

1. Give it ONE label naming what its cards have in common AND what separates it from the \
other groups. The whole deck shares one subject (for example "human physiology"); never \
use that overall subject, or anything nearly as broad, as a label, because it would fit \
every card and be useless for filtering.
2. In "also", list the numbers of cards from OTHER groups that are ALSO mainly about this \
group's label (for example a card on insulin release can belong to both "pancreatic \
hormones" and "blood glucose regulation"). Only add a card when the label clearly fits it; \
most cards need none. Leave "also" empty when unsure.

Rules:
- Labels are lowercase, 1-4 words, no commas, in the same language as the cards.
- Never use generic labels such as "general", "misc", "other", "basics", "notes", \
"review", "overview" or "key concepts".
- Give different groups different labels unless they are truly about the same thing.
- Return exactly one entry for every group id you are given.
"""

NAMING_STYLE = {
    "general": (
        "Use section-level topic names, the way a section heading inside a textbook chapter "
        'would read (for example "thyroid hormones", "action potentials", "renal '
        'filtration"). Not chapter or course titles like "endocrinology" or "physiology".'
    ),
    "specific": (
        "Use the specific concept, process, structure or molecule the group is about (for "
        'example "insulin receptor signaling", "sodium-potassium pump", "loop of henle"). '
        "It must fit EVERY card in the group, not just one of them."
    ),
}


class ClusterName(BaseModel):
    group: int
    label: str
    also: list[int]  # 1-based card numbers from other groups that also fit this label


class ClusterNames(BaseModel):
    groups: list[ClusterName]


def _short(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _card_text(card: CardDraft) -> str:
    return f"{card.question}\n{card.answer}"


async def embed_cards(cards: list[CardDraft]) -> np.ndarray:
    try:
        response = await get_client().embeddings.create(
            model=config.OPENAI_EMBEDDING_MODEL, input=[_card_text(c) for c in cards]
        )
    except OpenAIError as exc:
        raise GenerationError(f"OpenAI embeddings request failed: {exc}") from exc
    rows = sorted(response.data, key=lambda item: item.index)
    return np.array([row.embedding for row in rows], dtype=np.float64)


def naming_prompt(
    cards: list[CardDraft], labels: np.ndarray, mode: str, subject: str | None = None
) -> str:
    plan = tag_plan(len(cards), mode)
    lines = [NAMING_STYLE[mode]]
    if subject:
        lines.append(f'The deck is titled "{_short(subject, 120)}".')
    lines.append(
        f"A card may end up with at most {plan.max_per_card} labels in total "
        "(its own group's label plus any groups that list it in \"also\")."
    )
    lines.append("")
    for gid in sorted(set(int(l) for l in labels if l != NOISE)):
        members = np.flatnonzero(labels == gid)
        lines.append(f'<group id="{gid}" cards="{len(members)}">')
        for idx in members:
            card = cards[idx]
            lines.append(
                f"{idx + 1}. {_short(card.question, _QUESTION_CHARS)}"
                f" — {_short(card.answer, _ANSWER_CHARS)}"
            )
        lines.append("</group>")
    return "\n".join(lines)


async def name_clusters(
    cards: list[CardDraft], labels: np.ndarray, mode: str, subject: str | None = None
) -> tuple[dict[int, str], dict[int, list[int]]]:
    """One request -> ({group id: label}, {group id: [0-based card indexes also in it]})."""
    group_ids = {int(l) for l in labels if l != NOISE}
    options: dict = {}
    if config.OPENAI_REASONING_EFFORT:
        options["reasoning"] = {"effort": config.OPENAI_REASONING_EFFORT}
    prompt = naming_prompt(cards, labels, mode, subject)
    try:
        response = await get_client().responses.parse(
            model=config.OPENAI_MODEL,
            instructions=NAMING_INSTRUCTIONS,
            input=[{"role": "user", "content": [{"type": "input_text", "text": prompt}]}],
            text_format=ClusterNames,
            **options,
        )
    except OpenAIError as exc:
        raise GenerationError(f"OpenAI request failed: {exc}") from exc
    if response.output_parsed is None:
        return {}, {}

    names: dict[int, str] = {}
    extras: dict[int, list[int]] = {}
    for item in response.output_parsed.groups:
        if item.group not in group_ids or item.group in names:
            continue
        try:
            names[item.group] = normalize_label(item.label)
        except ValueError:
            continue
        extras[item.group] = [
            number - 1 for number in item.also
            if 1 <= number <= len(cards) and labels[number - 1] != item.group
        ]
    return names, extras


# --- turning groups + names into per-card tags (pure, no network) ------------------------


def assign_tags(
    labels: np.ndarray,
    names: dict[int, str],
    extras: dict[int, list[int]],
    embeddings: np.ndarray,
    mode: str,
) -> list[list[str]]:
    """Per-card tag lists: own group's tag first, then up to ``max_per_card - 1`` overlaps.

    Overlaps the model suggested are kept strongest-first (by similarity to the tag's
    cards), only while the card has room, the tag stays under its cap (see ``cap``), and
    the embeddings agree (the card is about as close to the new tag as to its own tag, or
    as close as the tag's loosest card).
    Tags on fewer than ``min_cards`` cards are removed at the end.
    """
    n = len(labels)
    plan = tag_plan(n, mode)
    unit = _normalize(np.asarray(embeddings, dtype=np.float64))
    per_card: list[list[str]] = [
        [names[int(l)]] if int(l) in names else [] for l in labels
    ]

    members: dict[str, set[int]] = {}
    for idx, tags in enumerate(per_card):
        for tag in tags:
            members.setdefault(tag, set()).add(idx)

    if members:
        tag_names = sorted(members)
        sums = {t: unit[sorted(members[t])].sum(axis=0) for t in tag_names}
        centroid = {t: _unit(sums[t]) for t in tag_names}

        def similarity(idx: int, tag: str) -> float:
            # Leave the card itself out of its own tag's centroid, or every card looks
            # much closer to its own tag than it really is.
            total = sums[tag] - unit[idx] if idx in members[tag] else sums[tag]
            return float(unit[idx] @ _unit(total))

        loosest = {t: min(similarity(i, t) for i in members[t]) for t in tag_names}
        # Overlaps may grow a tag by half, or up to max_share of the deck, but never so far
        # that it covers (nearly) every card.
        cap = {t: min(n - plan.min_cards, max(math.ceil(plan.max_share * n),
                                              math.ceil(1.5 * len(members[t]))))
               for t in tag_names}

        candidates: list[tuple[float, int, str]] = []
        for gid, cards in extras.items():
            tag = names.get(gid)
            if tag is None or tag not in centroid:
                continue
            for idx in set(cards):
                if tag in per_card[idx]:
                    continue
                score = similarity(idx, tag)
                # Embedding sanity check on the model's suggestion: the card must be about
                # as close to this tag as to its own tag, or as close as the tag's own cards.
                own = per_card[idx][0] if per_card[idx] else None
                own_score = similarity(idx, own) if own in centroid else 1.0
                if score >= own_score - _OVERLAP_MARGIN or score >= loosest[tag]:
                    candidates.append((score, idx, tag))
        for _, idx, tag in sorted(candidates, key=lambda c: (-c[0], c[1], c[2])):
            if len(per_card[idx]) >= plan.max_per_card or tag in per_card[idx]:
                continue
            if len(members[tag]) >= cap[tag]:
                continue
            per_card[idx].append(tag)
            members[tag].add(idx)

    keep = {t for t, cards in members.items() if len(cards) >= plan.min_cards}
    return [[t for t in tags if t in keep] for tags in per_card]


async def auto_tag(
    cards: list[CardDraft], mode: str | None, subject: str | None = None
) -> list[list[str]]:
    """Return a list of tag names for each card (same order). Never raises."""
    if mode not in NAMING_STYLE or tag_plan(len(cards), mode).groups < 2:
        return [[] for _ in cards]
    try:
        embeddings = await embed_cards(cards)
        labels = cluster_embeddings(embeddings, mode)
        if (labels == NOISE).all():
            return [[] for _ in cards]
        names, extras = await name_clusters(cards, labels, mode, subject)
        return assign_tags(labels, names, extras, embeddings, mode)
    except Exception:  # tagging is optional; never lose a generated deck over it
        log.exception("Auto-tagging failed; saving the deck without tags.")
        return [[] for _ in cards]
