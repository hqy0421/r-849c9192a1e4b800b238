import {evidenceOf, lessonPath, readJSON} from "./api.js";
import {action, element, id, metric, tabular} from "./dom.js";

const states = {
  "same-structure": "Same structure",
  equivalent: "Equivalent polynomial",
  different: "Different polynomial",
  review: "Needs review",
  unknown: "Outside comparison scope",
};

function title(record) {
  return `${record.label} · board r${record.board_revision}`;
}

function comparisonDetail(pair) {
  const parts = [];
  if (pair.condition?.text) parts.push("Condition " + pair.condition.text);
  if (pair.note) parts.push(pair.note);
  if (pair.witness) {
    const w = pair.witness;
    parts.push(`Witness ${w.variable}=${w.value}: ${w.left} vs ${w.right}`);
  }
  if (pair.review_required) parts.push("Left for review");
  return parts.join(" · ");
}

function makeFigure(heading, board, go) {
  const side = element("figure");
  side.append(element("figcaption", title(heading)));
  const math = element("div", undefined, "variant-math");
  math.innerHTML = board.svg;
  side.append(math);
  side.append(action("Open original strokes", () => go(heading.id)));
  return side;
}

export class VariantReview {
  constructor(go, notice) {
    this.go = go;
    this.notice = notice;
    this.output = id("variant-results");
    this.headline = id("variant-summary");
    this.preview = id("variant-pair");
    this.form = id("variant-filters");
    this.control = id("variant-run");
    this.query = null;
    this.current = null;
    this.control.addEventListener("click", () => this.measure());
    this.form.addEventListener("submit", e => e.preventDefault());
    this.form.addEventListener("input", () => this.drawPairs());
  }

  load(packet) {
    if (this.packet?.id === packet.id && this.packet?.revision === packet.revision) return;
    this.packet = packet;
    this.query?.abort();
    this.selection?.abort();
    this.current = null;
    this.preview.replaceChildren();
    this.headline.replaceChildren();
    id("structure-list").replaceChildren();
    this.output.replaceChildren(element("p", "Compare the attached board revisions to find teaching examples.", "quiet"));
    this.control.disabled = packet.cards.length < 2;
  }

  async measure() {
    if (this.packet.cards.length < 2) return;
    this.query?.abort();
    const packet = this.packet;
    const condition = (this.form.elements.condition?.value ?? "").trim();
    const task = new AbortController();
    this.query = task;
    this.control.disabled = true;
    try {
      let endpoint = lessonPath(packet.id, "/variants") + "?revision=" + packet.revision;
      if (condition) endpoint += "&condition=" + encodeURIComponent(condition);
      const result = await readJSON(endpoint, {signal: task.signal});
      if (this.packet === packet && this.query === task) {
        this.current = result;
        this.measurement(result);
        this.drawPairs();
      }
    } catch (error) {
      if (error.name !== "AbortError") this.notice(error.message, true);
    } finally {
      if (this.packet === packet && this.query === task) this.control.disabled = false;
    }
  }

  measurement(result) {
    const metrics = [
      metric("Distinct structures", result.distinct_structures),
      metric("Different forms with exact equivalence", result.different_structure_equivalences),
      metric("Unsupported comparisons", result.totals.unknown),
    ];
    if (result.totals.review) metrics.push(metric("Needs review", result.totals.review));
    const conditionLabel = result.condition?.text
      || (result.condition_source === "cards"
        ? "Frozen card conditions" + (result.card_conditions?.length ? " (" + result.card_conditions.join(", ") + ")" : "")
        : "None (polynomial only)");
    metrics.push(metric("Condition for this run", conditionLabel));
    this.headline.replaceChildren(...metrics);
    id("structure-list").replaceChildren(tabular(["Same-structure group", "Boards"], result.structures.map(group => [
      group.members.length + " board" + (group.members.length === 1 ? "" : "s"),
      group.members.map(title).join(", "),
    ]), "Shape groups", "There are no attached forms."));
  }

  drawPairs() {
    if (!this.current) return;
    const fields = this.form.elements;
    const filter = fields.result.value;
    const search = fields.query.value.trim().toLowerCase();
    const found = this.current.pairs.filter(pair => {
      if (filter && filter !== pair.result) return false;
      if (!search) return true;
      return [pair.left, pair.right].some(row => row.label.toLowerCase().includes(search));
    });
    const rows = found.map(pair => {
      const verdict = element("span", states[pair.result] ?? pair.result);
      verdict.className = "verdict verdict-" + pair.result;
      const detail = comparisonDetail(pair);
      const wrap = element("div", undefined, "verdict-cell");
      wrap.append(verdict);
      if (detail) wrap.append(element("small", detail, "verdict-detail"));
      return [
        title(pair.left), title(pair.right), wrap,
        action("Show expressions", () => this.inspect(pair)),
      ];
    });
    this.output.replaceChildren(tabular(
      ["First card", "Second card", "Comparison", "Evidence"], rows,
      "Expression pair comparisons", "No comparisons match the current selection.",
    ));
  }

  async inspect(pair) {
    this.selection?.abort();
    const task = new AbortController();
    this.selection = task;
    const packet = this.packet;
    try {
      const [left, right] = await Promise.all([
        evidenceOf(packet.id, pair.left.id, task.signal),
        evidenceOf(packet.id, pair.right.id, task.signal),
      ]);
      if (this.packet !== packet || this.selection !== task) return;
      const shelf = element("div", undefined, "two-column");
      shelf.append(makeFigure(pair.left, left, this.go), makeFigure(pair.right, right, this.go));
      const preview = [
        element("h3", states[pair.result] ?? pair.result),
        element("p", pair.detail),
      ];
      const detail = comparisonDetail(pair);
      if (detail) preview.push(element("p", detail, "quiet"));
      if (pair.review_required && pair.witness_check?.first_blocked) {
        const blocked = pair.witness_check.first_blocked;
        preview.push(element("p",
          `First blocked candidate: ${blocked.side} at ${blocked.value} — ${blocked.reason}`, "quiet"));
      }
      this.preview.replaceChildren(...preview, shelf);
      this.preview.scrollIntoView({block: "nearest"});
    } catch (error) {
      if (error.name !== "AbortError") this.notice(error.message, true);
    }
  }
}

