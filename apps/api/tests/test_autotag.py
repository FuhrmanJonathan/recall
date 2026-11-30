import asyncio
from collections import Counter
from types import SimpleNamespace

import numpy as np
import pytest

from app import autotag
from app.flashcards import CardDraft


def _deck(sizes, dims=1536, seed=1, spread=0.9):
    """Fake embeddings: one random direction per topic plus per-card noise.

    Every topic shares a common "deck subject" component, like real notes where every
    card is about, say, human physiology.
    """
    rng = np.random.default_rng(seed)
    base = rng.normal(size=dims)
    rows, truth = [], []
    for topic, n in enumerate(sizes):
        center = base * 0.6 + rng.normal(size=dims)
        for _ in range(n):
            rows.append(center + rng.normal(size=dims) * spread)
            truth.append(topic)
    return np.array(rows), truth


def _fake_client(embeddings, extras=None, calls=None, name=lambda g: f"topic {g}"):
    """OpenAI stand-in. ``extras`` maps group id -> 1-based card numbers for "also"."""
    calls = calls if calls is not None else {"embed": 0, "name": []}

    class FakeEmbeddings:
        async def create(self, **kwargs):
            calls["embed"] += 1
            return SimpleNamespace(
                data=[SimpleNamespace(index=i, embedding=e.tolist()) for i, e in enumerate(embeddings)]
            )

    class FakeResponses:
        async def parse(self, **kwargs):
            calls["name"].append(kwargs)
            text = kwargs["input"][0]["content"][0]["text"]
            groups = [autotag.ClusterName(group=g, label=name(g), also=(extras or {}).get(g, []))
                      for g in range(64) if f'id="{g}"' in text]
            return SimpleNamespace(output_parsed=autotag.ClusterNames(groups=groups))

    return SimpleNamespace(embeddings=FakeEmbeddings(), responses=FakeResponses()), calls


def _check_rules(tags, n, mode):
    plan = autotag.tag_plan(n, mode)
    counts = Counter(t for ts in tags for t in ts)
    assert all(len(ts) <= plan.max_per_card for ts in tags)
    assert all(len(ts) == len(set(ts)) for ts in tags)
    assert not counts or min(counts.values()) >= plan.min_cards
    return counts


# --- sizing ------------------------------------------------------------------------------


@pytest.mark.parametrize("n", range(1, 201))
@pytest.mark.parametrize("mode", ["general", "specific"])
def test_plan_is_proportional_and_never_allows_tiny_tags(n, mode):
    plan = autotag.tag_plan(n, mode)
    assert plan.min_cards >= 2
    assert plan.min_cards >= 3 if n >= 12 else True
    assert plan.min_cards == 4 if n >= 40 else True
    assert plan.max_per_card == (2 if mode == "general" else 3)
    if plan.groups:
        assert plan.groups >= 2
        assert plan.groups * plan.min_cards <= n


@pytest.mark.parametrize("n", [12, 20, 30, 40, 60, 100, 150])
def test_specific_mode_gets_more_tags_than_general(n):
    general, specific = autotag.tag_plan(n, "general"), autotag.tag_plan(n, "specific")
    assert specific.groups > general.groups
    assert autotag.tag_plan(n * 2, "specific").groups >= specific.groups  # grows with the deck


# --- clustering --------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["general", "specific"])
def test_every_card_gets_a_group_and_groups_are_big_enough(mode):
    embeddings, _ = _deck((9, 8, 8, 7, 6, 5, 4, 3))
    labels = autotag.cluster_embeddings(embeddings, mode)
    plan = autotag.tag_plan(len(labels), mode)
    assert autotag.NOISE not in labels
    sizes = Counter(labels.tolist())
    assert 2 <= len(sizes) <= plan.groups
    assert min(sizes.values()) >= plan.min_cards


def test_specific_groups_follow_the_real_topics():
    embeddings, truth = _deck((8, 8, 8, 8, 8))  # 40 cards -> specific wants 8 groups of 4+
    labels = autotag.cluster_embeddings(embeddings, "specific")
    for cluster in set(labels.tolist()):  # no group mixes two real topics
        assert len({truth[i] for i in np.flatnonzero(labels == cluster)}) == 1
    assert len({(truth[i], labels[i]) for i in range(len(truth))}) >= 5


def test_general_groups_are_fewer_and_bigger_than_specific():
    embeddings, _ = _deck((10,) * 6)
    general = autotag.cluster_embeddings(embeddings, "general")
    specific = autotag.cluster_embeddings(embeddings, "specific")
    assert len(set(general.tolist())) < len(set(specific.tolist()))


def test_tiny_decks_get_no_tags_instead_of_one_tag_on_everything():
    for n in (1, 2, 3):
        embeddings, _ = _deck((n,))
        for mode in autotag.TAG_MODES:
            assert list(autotag.cluster_embeddings(embeddings, mode)) == [autotag.NOISE] * n


# --- assignment ----------------------------------------------------------------------------


def test_overlaps_are_capped_per_card_and_by_deck_share():
    embeddings, truth = _deck((6, 6, 6, 6))
    labels = np.array(truth)
    names = {g: f"topic {g}" for g in range(4)}
    everyone = list(range(len(truth)))
    tags = autotag.assign_tags(labels, names, {g: everyone for g in range(4)}, embeddings, "general")
    counts = _check_rules(tags, len(truth), "general")
    assert all(tags[i][0] == f"topic {truth[i]}" for i in range(len(truth)))  # own group first
    assert max(counts.values()) <= 9  # 6 own cards + half again; never most of the deck


def test_overlap_must_actually_be_close_to_the_tag():
    embeddings, truth = _deck((6, 6), spread=0.3)
    labels = np.array(truth)
    names = {0: "a", 1: "b"}
    # The model claims card 1 (topic 0) also belongs to group 1: embeddings disagree.
    tags = autotag.assign_tags(labels, names, {1: [0]}, embeddings, "specific")
    assert tags[0] == ["a"]


def test_overlap_that_fits_is_kept():
    embeddings, truth = _deck((5, 5), spread=0.5)
    # Card 0 sits right between both topics.
    embeddings[0] = embeddings[1:5].mean(axis=0) + embeddings[5:10].mean(axis=0)
    tags = autotag.assign_tags(np.array(truth), {0: "a", 1: "b"}, {1: [0]}, embeddings, "specific")
    assert tags[0] == ["a", "b"]


def test_same_names_merge_and_small_tags_are_dropped():
    embeddings, _ = _deck((3, 3, 3, 3))
    labels = np.array([0, 0, 0, 1, 1, 1, 2, 2, 2, 3, 3, 3])
    names = {0: "krebs cycle", 1: "glycolysis", 2: "krebs cycle"}  # group 3 got no name
    tags = autotag.assign_tags(labels, names, {}, embeddings, "specific")
    assert tags == [["krebs cycle"]] * 3 + [["glycolysis"]] * 3 + [["krebs cycle"]] * 3 + [[]] * 3


# --- end to end with a fake OpenAI -----------------------------------------------------------


@pytest.mark.parametrize("sizes", [(12, 10, 8, 6, 4), (5, 5, 5, 5, 5, 5, 5, 5, 5, 5), (30, 20, 10)])
@pytest.mark.parametrize("mode", ["general", "specific"])
def test_auto_tag_follows_every_rule(monkeypatch, sizes, mode):
    embeddings, _ = _deck(sizes)
    n = len(embeddings)
    cards = [CardDraft(question=f"Q{i}?", answer="A") for i in range(n)]
    # A model that over-eagerly says every card belongs to every group.
    fake, calls = _fake_client(embeddings, extras={g: list(range(1, n + 1)) for g in range(64)})
    monkeypatch.setattr(autotag, "get_client", lambda: fake)

    tags = asyncio.run(autotag.auto_tag(cards, mode, subject="Physiology midterm"))
    assert calls["embed"] == 1 and len(calls["name"]) == 1
    counts = _check_rules(tags, n, mode)
    plan = autotag.tag_plan(n, mode)
    assert 2 <= len(counts) <= plan.groups
    assert all(tags)  # every card got at least one tag
    assert max(counts.values()) < n  # no tag on every card
    prompt = calls["name"][0]["input"][0]["content"][0]["text"]
    assert "Physiology midterm" in prompt


def test_auto_tag_without_overlaps_gives_one_tag_per_card(monkeypatch):
    embeddings, _ = _deck((8, 8, 8))
    cards = [CardDraft(question=f"Q{i}?", answer="A") for i in range(24)]
    fake, _ = _fake_client(embeddings)
    monkeypatch.setattr(autotag, "get_client", lambda: fake)
    tags = asyncio.run(autotag.auto_tag(cards, "specific"))
    assert all(len(t) == 1 for t in tags)
    _check_rules(tags, 24, "specific")


def test_specific_gives_more_distinct_tags_than_general(monkeypatch):
    embeddings, _ = _deck((6,) * 8)
    cards = [CardDraft(question=f"Q{i}?", answer="A") for i in range(48)]
    fake, _ = _fake_client(embeddings)
    monkeypatch.setattr(autotag, "get_client", lambda: fake)
    general = {t for ts in asyncio.run(autotag.auto_tag(cards, "general")) for t in ts}
    specific = {t for ts in asyncio.run(autotag.auto_tag(cards, "specific")) for t in ts}
    assert len(specific) > len(general) >= 2


def test_bad_names_and_bad_card_numbers_are_ignored(monkeypatch):
    embeddings, _ = _deck((6, 6))
    cards = [CardDraft(question=f"Q{i}?", answer="A") for i in range(12)]
    fake, _ = _fake_client(embeddings, extras={0: [0, -3, 99, 1]}, name=lambda g: "a,b" if g == 0 else f"fine {g}")
    monkeypatch.setattr(autotag, "get_client", lambda: fake)
    tags = asyncio.run(autotag.auto_tag(cards, "specific"))
    assert all(t.startswith("fine") for ts in tags for t in ts)
    assert [] in tags  # the unnamed group's cards stay untagged rather than mislabeled
    _check_rules(tags, 12, "specific")


def test_auto_tag_failure_saves_deck_without_tags(monkeypatch):
    def broken():
        raise RuntimeError("no network")

    monkeypatch.setattr(autotag, "get_client", broken)
    cards = [CardDraft(question="Q?", answer="A")] * 12
    assert asyncio.run(autotag.auto_tag(cards, "general")) == [[]] * 12
    assert asyncio.run(autotag.auto_tag(cards, None)) == [[]] * 12
    assert asyncio.run(autotag.auto_tag(cards[:3], "specific")) == [[]] * 3
