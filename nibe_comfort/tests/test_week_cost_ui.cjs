const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync("nibe_comfort/static/app.js", "utf8").replace("void init();", "");
const nodes = new Map();
function element(tagName = "div") {
  return {
    tagName, textContent: "", children: [], hidden: true,
    classList: { toggle() {}, add() {} },
    setAttribute() {}, addEventListener() {},
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this.children = children; },
  };
}
const context = vm.createContext({
  document: { createElement: element, getElementById(id) { if (!nodes.has(id)) nodes.set(id, element()); return nodes.get(id); } },
});
vm.runInContext(source, context);

function day(n, cost, kwh, extra = {}) {
  const period = `2026-12-${String(n).padStart(2, "0")}`;
  return { period, cost, kwh, complete_hours: 24, total_hours: 24, price_shift: { difference: 1 }, ...extra };
}
function report(days, heater = [], method = "estimate") {
  return { energy: { method, currency: "SEK", daily: days }, heater: { daily: heater } };
}
const summary = (data) => { context.testData = data; return JSON.parse(vm.runInContext("JSON.stringify(weekCostSummary(testData))", context)); };

// 14 days, unsorted: last 7 = days 8..14 (10 kr each), previous 7 = days 1..7 (5 kr each).
const days = [];
for (let n = 14; n >= 1; n--) days.push(day(n, n > 7 ? 10 : 5, n > 7 ? 4 : 2));
const heater = days.filter((d) => d.period >= "2026-12-08").map((d) => ({ period: d.period, cost: 2.5 }));
let w = summary(report(days, heater));
assert.equal(w.days, 7);
assert.equal(w.from, "2026-12-08");
assert.equal(w.to, "2026-12-14");
assert.equal(w.cost, 70);
assert.equal(w.prevCost, 35);
assert.equal(w.change, 100);
assert.equal(w.heater, 17.5);
assert.equal(w.heaterShare, 25);
assert.equal(w.shift, 7);
assert.equal(w.kwh, 28);
assert.equal(w.prevKwh, 14);
assert.equal(w.coverage, 1);
assert.equal(w.estimate, true);

// A missing price in the previous week means no comparison instead of a misleading one.
const gap = days.map((d) => d.period === "2026-12-03" ? { ...d, cost: null } : d);
w = summary(report(gap, heater));
assert.equal(w.prevCost, null);
assert.equal(w.change, null);
assert.equal(w.cost, 70);

// Fewer than 14 days: no previous week; fewer than 7: shows what exists.
w = summary(report(days.filter((d) => d.period >= "2026-12-10")));
assert.equal(w.days, 5);
assert.equal(w.prevCost, null);
assert.equal(w.heater, null);

// Missing coverage is reported.
w = summary(report([day(1, 3, 1, { complete_hours: 12 })]));
assert.equal(w.coverage, 0.5);

// Rendering: four metrics, whole kronor, comparison text; hidden without data.
context.testData = report(days, heater);
vm.runInContext("renderWeekCost(testData)", context);
const card = nodes.get("week-cost-card");
assert.equal(card.hidden, false);
const metrics = nodes.get("week-cost-metrics").children;
assert.equal(metrics.length, 4);
const text = (m) => m.children.map((c) => c.textContent);
assert.deepEqual(text(metrics[0]), ["Kostnad för värme och varmvatten", "70 kr", "Veckan före: 35 kr (+100 %)"]);
assert.deepEqual(text(metrics[1]), ["Varav elpatronen", "18 kr", "25 % av kostnaden"]);
assert.equal(text(metrics[2])[0], "Billigare tack vare tidpunkten");
assert.match(nodes.get("week-cost-note").textContent, /uppskattad/);

context.testData = report([]);
vm.runInContext("renderWeekCost(testData)", context);
assert.equal(card.hidden, true);
console.log("week cost ui ok");
