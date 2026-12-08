"""Condition-aware comparison: sqrt(x*x) vs x under a single-variable sign condition.

These tests pin the policy from the classroom task:

* the caller supplies the single-variable condition for the current comparison;
* real square roots use the principal value (sqrt(x*x) = |x|);
* a verdict of "different" needs a number that satisfies the condition and at
  which both expressions are real-valued and unequal;
* otherwise the pair is returned as ``review`` (left for further review);
* classroom cards freeze their own condition snapshot; switching conditions on
  a later comparison only changes that new run.
"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer

from inkequate.classroom.packets import Lessons
from inkequate.classroom.variants import variants
from inkequate.expression.conditions import (
    ConditionError, evaluate, parse_condition, values_equal,
)
from inkequate.expression.expr import compare, node
from inkequate.review import Reviews
from inkequate.web import handler_for


def atom(value):
    return node("atom", value=value)


def binary(op, left, right):
    return node("binary", value=op, left=left, right=right)


def root(body):
    return node("root", body=body)


def sqrt_x_times_x():
    return root(binary("*", atom("x"), atom("x")))


def sqrt_x():
    return root(atom("x"))


def bare_x():
    return atom("x")


def assert_valid_witness(testcase, left_tree, right_tree, verdict):
    """The witness must satisfy the condition and both trees must evaluate there."""
    from fractions import Fraction
    witness = verdict["witness"]
    condition = parse_condition(verdict["condition"])
    value = Fraction(witness["value"])
    testcase.assertTrue(condition.holds(value),
                        f"witness {witness['value']} does not satisfy {condition.text}")
    environment = {condition.variable: value}
    left_value = evaluate(left_tree, environment)
    right_value = evaluate(right_tree, environment)
    testcase.assertFalse(values_equal(left_value, right_value),
                         "witness values must actually differ")


class ConditionParsingTest(TestCase):
    def test_forms_and_aliases(self):
        self.assertEqual(parse_condition("x>0").public()["text"], "x > 0")
        self.assertEqual(parse_condition("x ≥ 0").op, ">=")
        self.assertEqual(parse_condition("x＜0").op, "<")
        self.assertEqual(parse_condition("0<x").op, ">")  # reversed flips
        self.assertEqual(parse_condition("x 大于 0").op, ">")
        self.assertEqual(parse_condition("negative").text, "x < 0")
        self.assertEqual(parse_condition({"variable": "x", "op": "gte", "value": 0}).op, ">=")
        self.assertEqual(parse_condition({"text": "x <= -1/2"}).bound,
                         parse_condition("x<=-1/2").bound)
        self.assertIsNone(parse_condition(None))
        self.assertIsNone(parse_condition("  "))

    def test_bad_condition_rejected(self):
        with self.assertRaises(ConditionError):
            parse_condition("x ~ 0")
        with self.assertRaises(ConditionError):
            parse_condition({"variable": "x", "op": "??", "value": 0})
        with self.assertRaises(ConditionError):
            parse_condition({"variable": "x1", "op": ">", "value": 0})
        # A mapping without a variable defaults to the single scenario variable x.
        self.assertEqual(parse_condition({"op": ">", "value": 0}).variable, "x")

    def test_bad_condition_raises_through_compare_even_for_identical_trees(self):
        with self.assertRaises(ValueError):
            compare(bare_x(), bare_x(), condition="not-a-condition")


class RootSignVerdictTest(TestCase):
    def test_without_condition_keeps_conservative_unknown(self):
        self.assertEqual(compare(sqrt_x_times_x(), bare_x())["result"], "unknown")
        self.assertEqual(compare(sqrt_x_times_x(), sqrt_x_times_x())["result"], "same-structure")

    def test_nonnegative_condition_makes_rewrite_equivalent(self):
        for condition in ("x>0", "x>=0", {"variable": "x", "op": ">=", "value": 0}):
            verdict = compare(sqrt_x_times_x(), bare_x(), condition=condition)
            self.assertEqual(verdict["result"], "equivalent", condition)
            self.assertEqual(verdict["condition"]["variable"], "x")

    def test_negative_condition_finds_valid_inequality_witness(self):
        for condition in ("x<0", "x<=0"):
            verdict = compare(sqrt_x_times_x(), bare_x(), condition=condition)
            self.assertEqual(verdict["result"], "different", condition)
            witness = verdict["witness"]
            self.assertEqual(witness["value"], "-1")
            self.assertEqual(witness["left"], "1")   # sqrt((-1)(-1)) = +1 principal
            self.assertEqual(witness["right"], "-1")
            self.assertIn(verdict["condition"]["op"], ("<", "<="))
            assert_valid_witness(self, sqrt_x_times_x(), bare_x(), verdict)

    def test_nonzero_condition_still_distinguishes(self):
        verdict = compare(sqrt_x_times_x(), bare_x(), condition="x!=0")
        self.assertEqual(verdict["result"], "different")
        self.assertEqual(verdict["witness"]["value"], "-1")

    def test_point_condition_evaluates_at_bound(self):
        verdict = compare(sqrt_x_times_x(), bare_x(), condition="x=0")
        self.assertEqual(verdict["result"], "equivalent")
        self.assertEqual(verdict["witness"]["value"], "0")
        self.assertEqual(verdict["witness"]["left"], "0")

    def test_principal_root_is_absolute_value(self):
        from fractions import Fraction
        value = evaluate(sqrt_x_times_x(), {"x": Fraction(-2)})
        self.assertEqual(value.exact, Fraction(2))  # never -2

    def test_domain_gated_pair_is_left_for_review_not_judged_different(self):
        # Under x < 0 the bare sqrt(x) is not real, so no witness can make
        # both expressions evaluable; the policy says leave for review.
        for left, right in ((sqrt_x(), bare_x()), (sqrt_x_times_x(), sqrt_x())):
            verdict = compare(left, right, condition="x<0")
            self.assertEqual(verdict["result"], "review")
            self.assertTrue(verdict["review_required"])
            probe = verdict["witness_check"]
            self.assertEqual(probe["both_evaluable_points"], 0)
            self.assertTrue(probe["blocked_left"] or probe["blocked_right"])
            # And the tool must not fabricate a witness.
            self.assertNotIn("witness", verdict)

    def test_positive_domain_sqrt_x_vs_x_is_different_with_exact_witness(self):
        verdict = compare(sqrt_x(), bare_x(), condition="x>0")
        self.assertEqual(verdict["result"], "different")
        # The search prefers an exact rational witness: x = 4 -> 2 vs 4.
        self.assertEqual(verdict["witness"]["value"], "4")
        self.assertEqual(verdict["witness"]["left"], "2")
        self.assertEqual(verdict["witness"]["right"], "4")
        assert_valid_witness(self, sqrt_x(), bare_x(), verdict)

    def test_linear_square_factor_sign_resolution(self):
        x_minus_1 = binary("-", atom("x"), atom("1"))
        root_square = root(binary("*", x_minus_1, x_minus_1))
        self.assertEqual(compare(root_square, x_minus_1, condition="x>=1")["result"], "equivalent")
        self.assertEqual(compare(root_square, x_minus_1, condition="x>1")["result"], "equivalent")
        flipped = compare(root_square, x_minus_1, condition="x<=1")
        self.assertEqual(flipped["result"], "different")
        self.assertEqual(flipped["witness"]["value"], "0")
        self.assertEqual(flipped["witness"]["left"], "1")
        self.assertEqual(flipped["witness"]["right"], "-1")

    def test_unrelated_free_variable_forces_review(self):
        # A single-variable condition cannot assign y, so a root pair involving
        # y cannot be witnessed under this condition.
        verdict = compare(sqrt_x_times_x(), binary("+", atom("x"), atom("y")), condition="x<0")
        self.assertEqual(verdict["result"], "review")


class ClassroomVariantsConditionTest(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "work.sqlite"
        self.reviews = Reviews(self.db)
        self.lessons = Lessons(self.reviews)
        self.lesson = self.lessons.create({
            "title": "Root sign variants",
            "criteria": [{"label": "Sign handling", "weight": 2}],
        })

    def payload_with_cards(self, condition=None):
        cards = [
            {"id": "cA", "label": "Board A: sqrt(x*x)",
             "board_id": "bA", "board_revision": 1,
             "board": {"title": "Root of x times x", "tree": sqrt_x_times_x()},
             "marks": {}, "condition": condition},
            {"id": "cB", "label": "Board B: student rewrite x",
             "board_id": "bB", "board_revision": 1,
             "board": {"title": "Bare x", "tree": bare_x()},
             "marks": {}, "condition": None},
        ]
        return {"title": "Root sign variants", "revision": 1, "cards": cards}

    def test_variants_apply_run_condition_and_report_it(self):
        payload = self.payload_with_cards()
        positive = variants(payload, 1, condition="x>=0")
        self.assertEqual(positive["condition"]["text"], "x ≥ 0")
        self.assertEqual(positive["pairs"][0]["result"], "equivalent")
        self.assertEqual(positive["totals"]["equivalent"], 1)

        negative = variants(payload, 1, condition="x<0")
        self.assertEqual(negative["condition"]["text"], "x < 0")
        pair = negative["pairs"][0]
        self.assertEqual(pair["result"], "different")
        self.assertEqual(pair["witness"]["value"], "-1")
        self.assertEqual(negative["totals"]["different"], 1)
        self.assertEqual(negative["totals"]["review"], 0)

        gated_payload = self.payload_with_cards()
        gated_payload["cards"][1]["board"]["tree"] = sqrt_x()
        gated_report = variants(gated_payload, 1, condition="x<0")
        self.assertEqual(gated_report["pairs"][0]["result"], "review")
        self.assertEqual(gated_report["totals"]["review"], 1)

    def test_variant_runs_do_not_mutate_frozen_cards(self):
        payload = self.payload_with_cards(condition={"variable": "x", "op": ">=", "value": 0,
                                                    "text": "x ≥ 0"})
        before = json.dumps(payload, sort_keys=True)
        variants(payload, 1, condition="x<0")
        variants(payload, 1, condition="x>=0")
        variants(payload, 1)  # no run condition -> re-check under the frozen snapshot
        self.assertEqual(json.dumps(payload, sort_keys=True), before)
        # The card's own snapshot condition survives every later switch.
        self.assertEqual(payload["cards"][0]["condition"]["text"], "x ≥ 0")

    def test_variants_without_run_condition_use_frozen_card_condition(self):
        # The first card was attached under x >= 0; a later classroom re-check
        # with an empty run condition must honour that attach-time condition.
        payload = self.payload_with_cards(condition={"variable": "x", "op": ">=", "value": 0,
                                                    "text": "x ≥ 0"})
        report = variants(payload, 1)
        self.assertIsNone(report["condition"])
        self.assertEqual(report["condition_source"], "cards")
        self.assertEqual(report["card_conditions"], ["x ≥ 0"])
        pair = report["pairs"][0]
        self.assertEqual(pair["result"], "equivalent")
        self.assertEqual(pair["condition"]["text"], "x ≥ 0")

        # The same frozen example under a negative attach condition is different.
        negative_payload = self.payload_with_cards(
            condition={"variable": "x", "op": "<", "value": 0, "text": "x < 0"})
        negative_report = variants(negative_payload, 1)
        self.assertEqual(negative_report["pairs"][0]["result"], "different")
        self.assertEqual(negative_report["pairs"][0]["witness"]["value"], "-1")

    def test_conflicting_frozen_conditions_go_to_review(self):
        payload = self.payload_with_cards(condition={"variable": "x", "op": ">=", "value": 0,
                                                    "text": "x ≥ 0"})
        payload["cards"][1]["condition"] = {"variable": "x", "op": "<", "value": 0,
                                           "text": "x < 0"}
        report = variants(payload, 1)
        pair = report["pairs"][0]
        self.assertEqual(pair["result"], "review")
        self.assertTrue(pair["review_required"])
        self.assertIn("different conditions", pair["detail"])
        self.assertEqual(report["totals"]["review"], 1)

    def test_explicit_run_condition_overrides_snapshot_without_mutation(self):
        payload = self.payload_with_cards(condition={"variable": "x", "op": ">=", "value": 0,
                                                    "text": "x ≥ 0"})
        before = json.dumps(payload, sort_keys=True)
        report = variants(payload, 1, condition="x<0")
        self.assertEqual(report["condition"]["text"], "x < 0")
        self.assertEqual(report["condition_source"], "run")
        self.assertEqual(report["pairs"][0]["result"], "different")
        # The frozen card condition is untouched by the override run.
        self.assertEqual(json.dumps(payload, sort_keys=True), before)
        self.assertEqual(payload["cards"][0]["condition"]["text"], "x ≥ 0")

    def test_attach_stores_condition_snapshot_and_variants_use_run_condition(self):
        root_tree = sqrt_x_times_x()
        x_tree = bare_x()

        class ShapeAdapter:
            name = "condition test adapter"

            def suggest(self, strokes):
                tree = root_tree if len(strokes) == 1 else x_tree
                tree["ink"] = [stroke.id for stroke in strokes]
                return tree

        reviews = Reviews(self.db, adapter=ShapeAdapter())
        lessons = Lessons(reviews)
        root_board = reviews.create([[[10, 10], [20, 12]]], "Root x*x board")
        x_board = reviews.create([[[30, 30], [40, 32]], [[50, 50]]], "Bare x board")
        lesson = lessons.create({"title": "Snapshot packet",
                                "criteria": [{"label": "Root rule", "weight": 1}]})
        lesson = lessons.edit(lesson["id"], {
            "action": "attach", "revision": lesson["revision"],
            "board": root_board["id"], "board_revision": root_board["revision"],
            "label": "Classroom root example", "condition": "x>=0"})
        lesson = lessons.edit(lesson["id"], {
            "action": "attach", "revision": lesson["revision"],
            "board": x_board["id"], "board_revision": x_board["revision"],
            "label": "Student rewrite"})
        reopened = Lessons(Reviews(self.db, adapter=ShapeAdapter())).detail(lesson["id"])
        self.assertEqual(reopened["cards"][0]["condition"]["text"], "x ≥ 0")
        self.assertIsNone(reopened["cards"][1]["condition"])

        revision, bundle = lessons.bundle(lesson["id"])
        # No run condition: the pair is re-checked under the root card's
        # attach-time snapshot x >= 0, under which sqrt(x*x) = x.
        snapshot_run = variants(bundle, revision)
        self.assertEqual(snapshot_run["condition_source"], "cards")
        self.assertEqual(snapshot_run["pairs"][0]["result"], "equivalent")
        self.assertEqual(snapshot_run["pairs"][0]["condition"]["text"], "x ≥ 0")
        new_run = variants(bundle, revision, condition="x<0")
        self.assertEqual(new_run["pairs"][0]["result"], "different")
        self.assertEqual(new_run["pairs"][0]["witness"]["value"], "-1")
        # The stored packet revision is untouched by read-only variant runs.
        self.assertEqual(lessons.detail(lesson["id"])["revision"], lesson["revision"])


class HttpConditionCompareTest(TestCase):
    def test_compare_endpoint_passes_condition_and_rejects_bad(self):
        root_tree = sqrt_x_times_x()
        x_tree = bare_x()

        class ShapeAdapter:
            name = "http condition adapter"

            def suggest(self, strokes):
                tree = root_tree if strokes[0].points[0][0] < 100 else x_tree
                tree["ink"] = [stroke.id for stroke in strokes]
                return tree

        files = TemporaryDirectory()
        self.addCleanup(files.cleanup)
        reviews = Reviews(Path(files.name) / "http.sqlite", adapter=ShapeAdapter())
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(reviews))
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{server.server_port}"

        def request(path, payload=None):
            if payload is None:
                req = Request(base + path)
            else:
                req = Request(base + path, json.dumps(payload).encode(),
                              {"Content-Type": "application/json"})
            return urlopen(req, timeout=5)

        try:
            left = json.load(request("/api/boards", {
                "strokes": [[[10, 10], [20, 10]]], "title": "Root"}))
            right = json.load(request("/api/boards", {
                "strokes": [[[200, 10], [210, 10]]], "title": "X"}))
            negative = json.load(request("/api/compare", {
                "left": left["id"], "right": right["id"], "condition": "x<0"}))
            self.assertEqual(negative["result"], "different")
            self.assertEqual(negative["witness"]["value"], "-1")
            positive = json.load(request("/api/compare", {
                "left": left["id"], "right": right["id"], "condition": {"op": ">=", "value": 0}}))
            self.assertEqual(positive["result"], "equivalent")
            with self.assertRaises(HTTPError) as rejected:
                request("/api/compare", {"left": left["id"], "right": right["id"],
                                         "condition": "nonsense"})
            self.assertEqual(rejected.exception.code, 422)
            rejected.exception.close()

            # Lesson variants endpoint accepts the condition query parameter.
            lessons = Lessons(reviews)
            lesson = lessons.create({"title": "HTTP variants",
                                     "criteria": [{"label": "R", "weight": 1}]})
            lessons.edit(lesson["id"], {"action": "attach", "revision": lesson["revision"],
                                        "board": left["id"], "board_revision": left["revision"],
                                        "label": "Root"})
            lesson = lessons.detail(lesson["id"])
            lessons.edit(lesson["id"], {"action": "attach", "revision": lesson["revision"],
                                        "board": right["id"], "board_revision": right["revision"],
                                        "label": "X"})
            rev, _ = lessons.bundle(lesson["id"])
            report = json.load(request(
                f"/api/lessons/{lesson['id']}/variants?revision={rev}&condition=x%3C0"))
            self.assertEqual(report["condition"]["text"], "x < 0")
            self.assertEqual(report["pairs"][0]["result"], "different")
        finally:
            server.shutdown()
            worker.join()
            server.server_close()
