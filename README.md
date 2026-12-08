# InkEquate

InkEquate reviews handwritten mathematics against its original pen strokes. Its offline geometry adapter classifies small pen shapes and uses two-dimensional position to infer fractions, square roots, and superscripts and subscripts. Open any rendered part or source stroke to see the connection. Teacher corrections and partial confirmations are saved with the board.

## Start

Use Python 3.11 or later. Run from the repository root:

```bash
python3 -m inkequate.web --port 8765
```

Open http://127.0.0.1:8765 in a browser. No package installation, external fonts, model downloads, or remote services are needed. By default SQLite uses `var/boards.sqlite3`. Use `--db` to choose another database. The HTTP service is intended for local use.

## Review

1. Load **Nested board** and select **Suggest structure**. You should see a fraction with a superscript above the bar and a subscript inside the square root below the bar.
2. Select a stroke, a part of the typeset expression, or a role from **Expression part**. Change an atom or operator, swap a fraction's operands, or move a single script between roles. Use **Confirm part** to protect a selected subtree. Release the confirmation on a subtree before changing its contents.
3. Reopen the board from **Saved boards**. The visible revision, teacher edits, original strokes, and confirmation markers survive the reopen.
4. Save both **x + y** and **y + x**. Compare them using **Compare saved expressions**. Their trees differ and their exact polynomial coefficients agree.

You can also start a blank board and draw directly. Keep each digit in one stroke except that `1` may be a vertical line. Draw `x` and `+` with two crossing strokes and `y` in one stroke. Use a short tap or dot for multiplication. For fractions, keep operands within the horizontal span of the bar. Draw the square-root hook and roof as one stroke. Keep script glyphs smaller than their base and place them diagonally above or below the right edge. Recognition is intentionally limited to clear, separated glyphs in this vocabulary. An unsupported arrangement returns an explanation and leaves the drawing in the editor.

A saved node owns a unique set of raw stroke IDs. Structural groups aggregate descendant evidence. Comparison ignores IDs and checks structural equality first. For differing structures it supports exact rational coefficients, addition, subtraction, multiplication, division by a nonzero constant, and bounded positive integral powers, within a bounded polynomial size. Roots, general rational functions, and indexed symbols may return unknown. The synthetic samples contain only pen coordinates and display titles.

### Single-variable conditions and principal roots

Both comparison surfaces accept the single-variable condition supplied for the current run: the **Condition** field next to **Compare saved expressions** (`POST /api/compare` JSON `condition`) and the **Condition** field in **Teaching examples** (`GET /api/lessons/<id>/variants?revision=…&condition=…`). Conditions parse compact text (`x>0`, `x≥0`, `x<0`, `x<=0`, `x=0`, `x!=0`), full-width and Chinese forms (`x小于0`, `x大于等于0`), reversed bounds (`0<x`), keywords (`negative`, `nonnegative`, …), or an object such as `{"variable":"x","op":">=","value":0}`. A missing or blank condition keeps the conservative polynomial comparison.

Real square roots always use the principal (non-negative) value, so `√(x·x) = |x|`: under `x≥0`/`x>0` it compares `equivalent` with `x`; under `x<0`/`x≤0` it returns `different` with the admissible witness `x=-1` (`1` versus `-1`); at `x=0` both are `0`. A `different` verdict is only emitted when the cited number satisfies the condition **and** both expressions evaluate as real numbers there; the verdict carries `witness` (`variable`, `value`, `left`, `right`) and the check is re-evaluable. If no such admissible number exists (for example `√x` under `x<0`, or a condition on a variable the expressions do not contain), the pair is returned as `result:"review"` with `review_required:true` and a `witness_check` probe instead of a fabricated inequality.

A condition is scoped to one comparison run and never changes stored boards. When a board is attached to a packet with a condition (`action:"attach"` edit field `condition`, or the optional **Condition at attachment** field), that condition is frozen on the card. A later Teaching-examples run without its own condition re-checks each pair under the conditions frozen on its two cards; an explicit run condition overrides them for that run only. Variant runs are read-only and leave packet revisions and card payloads untouched; cards carrying conflicting frozen conditions are left for review.

## Public tests

```bash
python3 -B -m unittest discover -s tests -v
```

The adapter boundary is `Reviews(database, adapter=...)`. An adapter exposes `name` and `suggest(strokes)` and returns a tree that satisfies the same ownership and role rules.

## Classroom lesson review

From the main board editor, open **Lesson review**. Create a marking packet with a brief and one or more criteria. Save boards through the usual suggestion tool, then attach the selected revision to a packet. The original pen strokes and reviewed expression still correspond after the saved board is edited elsewhere.

Open a card to mark each criterion and optionally link evidence to a part of the expression. **Marking overview** compares results across cards. **Review queue** lists unfinished and follow-up items and opens the correct evidence and criterion. **Teaching examples** compares complete frozen expressions using the standard conservative polynomial comparison, plus the per-run single-variable condition and principal-root rules described above; pairs that cannot be witnessed under the policy are listed as **Needs review**.

Download the criterion totals or individual marks as CSV, or download the self-contained printable lesson with the original pen strokes and typeset expressions. Close the packet after every criterion has a result. Open the same packet again to resume or reopen it for marking.

Run `node checks/browser.mjs` on a machine with Node.js 22 or newer and Chromium. Set `CHROMIUM_BIN` to the path to Edge or Chromium if appropriate.
