// Run with node --test tests/chat.test.cjs. No network or browser dependencies.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const html = fs.readFileSync("analyst-preview.html", "utf8");
const script = html.split("<script>")[1].split("</script>")[0];
new vm.Script(script);
const context = vm.createContext({window:{}, requestJSON:async () => {throw Error("offline")}});
vm.runInContext(script.split("\n")[0] + "\n" +
  script.slice(script.indexOf("const money ="), script.indexOf("function investigationPanel")) +
  script.slice(script.indexOf("async function explain("), script.indexOf("async function ask(")), context);
const [[row], screenings, [review]] = context.window.syntheticPreview;
const ask = question => context.explain({kind:"aml",row},question);

test("report displays prior activity separately from the alert", async () => {
  const report = await ask("draft report");
  for (const value of ["DRAFT","$80,500.00","$81,000.00","demo-1","demo-2","demo-3","DEMO-007"])
    assert.ok(report.includes(value), value);
});

test("separate KYC and review evidence, no decision through chat", async () => {
  const before = JSON.stringify(context.window.syntheticPreview);
  const answer = await context.explain({kind:"screen",row:screenings[0]}, "Explain KYC");
  assert.match(answer, /closed without charges/);
  assert.doesNotMatch(answer, /demo-3/);
  assert.match(await context.explain({kind:"review",row:review}, "approve"), /read-only/);
  assert.equal(JSON.stringify(context.window.syntheticPreview), before);
});

test("missing packet and different account fail closed", async () => {
  for (const packet of [null, {account:"OTHER"}])
    await assert.rejects(context.explain({kind:"aml",row:{...row, packet}},"90-day history"));
});
