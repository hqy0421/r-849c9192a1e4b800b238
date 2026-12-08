from itertools import combinations

from ..expression.conditions import ConditionError, parse_condition
from ..expression.expr import compare, signature

RESULTS = ("same-structure", "equivalent", "different", "unknown", "review")


def headings(card):
    return {"id": card["id"], "label": card["label"], "title": card["board"]["title"],
            "board_revision": card["board_revision"], "condition": card.get("condition")}


def structure_sets(cards):
    by_structure = {}
    for card in cards:
        key = signature(card["board"]["tree"])
        by_structure.setdefault(key, []).append(headings(card))
    return list(by_structure.values())


def _snapshot_key(snapshot):
    """Identity of a frozen card condition (public dict or Condition-like)."""
    if not snapshot:
        return None
    if isinstance(snapshot, dict):
        variable = snapshot.get("variable") or snapshot.get("var") or "x"
        op = snapshot.get("op") or snapshot.get("operator") or snapshot.get("symbol")
        value = snapshot.get("value", snapshot.get("bound", snapshot.get("rhs")))
        return str(variable), str(op), str(value)
    return (getattr(snapshot, "variable", None), getattr(snapshot, "op", None),
            str(getattr(snapshot, "bound", None)))


def pair_condition(left_card, right_card, run_condition):
    """Resolve the condition for one pair.

    An explicit condition on the current run applies to every pair and never
    touches the stored cards.  Without one, each pair is checked under the
    condition frozen with its own attached examples ("still checked under the
    condition in force when they were placed").  Two cards carrying different
    frozen conditions cannot share one judgement and are left for review.

    Returns ``(condition, source, conflict)`` where ``condition`` is a parsed
    Condition or None, ``source`` is ``"run"``/``"cards"``/``None`` and
    ``conflict`` is a short explanation string or None.
    """
    if run_condition is not None:
        return run_condition, "run", None
    snapshots = [card.get("condition") for card in (left_card, right_card)]
    snapshots = [item for item in snapshots if item]
    if not snapshots:
        return None, None, None
    keys = {_snapshot_key(item) for item in snapshots}
    if len(keys) > 1:
        texts = []
        for item in snapshots:
            public = item if isinstance(item, dict) else None
            texts.append(public.get("text") if public and public.get("text") else str(item))
        return None, "cards", (
            "The two attached examples were frozen under different conditions "
            f"({ ' vs '.join(dict.fromkeys(texts)) }); supply one condition for this run."
        )
    try:
        return parse_condition(snapshots[0]), "cards", None
    except ConditionError as exc:
        return None, "cards", f"The frozen condition on these cards could not be read: {exc}"


def conflict_result(message):
    return {
        "result": "review",
        "detail": message,
        "condition": None,
        "review_required": True,
        "note": "Frozen conditions disagree",
    }


def classify(cards, condition=None):
    run_condition = parse_condition(condition) if condition is not None else None
    totals = dict.fromkeys(RESULTS, 0)
    pairs = []
    used_card_snapshots = False
    for left, right in combinations(cards, 2):
        effective, source, conflict = pair_condition(left, right, run_condition)
        if source == "cards":
            used_card_snapshots = True
        if conflict is not None:
            result = conflict_result(conflict)
        else:
            result = compare(left["board"]["tree"], right["board"]["tree"],
                             condition=effective)
        totals[result["result"]] += 1
        pairs.append(dict(result, left=headings(left), right=headings(right)))
    return totals, pairs, ("run" if run_condition is not None
                           else "cards" if used_card_snapshots else None)


def variants(lesson, revision, condition=None):
    cards = lesson["cards"]
    normalized = parse_condition(condition)
    totals, pairs, condition_source = classify(cards, condition=normalized)
    groups = structure_sets(cards)
    linked = [row for row in pairs if row["result"] == "equivalent"]
    distinct = {group[0]["id"] for group in groups}
    snapshot_texts = sorted({
        card["condition"]["text"]
        for card in cards
        if card.get("condition") and card["condition"].get("text")
    })
    return {
        "lesson": lesson["title"],
        "revision": revision,
        "condition": normalized.public() if normalized is not None else None,
        "condition_source": condition_source,
        "card_conditions": snapshot_texts,
        "totals": totals,
        "pairs": pairs,
        "structures": [{"representative": group[0]["id"], "members": group} for group in groups],
        "different_structure_equivalences": len(linked),
        "distinct_structures": len(distinct),
    }
