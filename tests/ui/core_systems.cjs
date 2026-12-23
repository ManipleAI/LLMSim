// Core systems in the console, in a real browser: browse a system, make an account, see a refused call.
// Run by tests/test_core_systems_page.py with {base, shots}.
const { chromium } = require("playwright");
const path = require("path");
const cfg = JSON.parse(process.argv[2]);
let passed = 0, failed = 0;
async function step(name, fn) {
  try { await fn(); passed++; console.log("  ok    " + name); }
  catch (e) { failed++; console.log("  FAIL  " + name + "\n        " + String(e.message || e).split("\n")[0].slice(0, 500)); }
}
const check = (c, what) => { if (!c) throw new Error(what); };

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errors = [];
  page.on("pageerror", e => errors.push(String(e.message)));
  page.on("dialog", d => d.accept());
  const shot = n => page.screenshot({ path: path.join(cfg.shots, n + ".png"), fullPage: true });
  const api = (method, p, data, headers) => page.request.fetch(cfg.base + p, { method, data, headers });
  let secret = "";

  await step("the menu has Core systems, and Home leads there", async () => {
    await page.goto(cfg.base + "/ui#overview");
    await page.locator("#home-spaces .home-space").nth(3).waitFor();
    await shot("core-home");
    await page.locator("nav .spaces button", { hasText: "Core systems" }).click();
    await page.locator("#sys-list .item").nth(9).waitFor();
    check(await page.locator("nav .navspace[data-space=systems] button:visible").count() === 3, "the space does not show its three pages");
  });
  await step("a system shows its addresses and records", async () => {
    await page.locator("#sys-list .item", { hasText: "SAP S/4HANA" }).click();
    await page.locator("#sys-detail", { hasText: "/systems/sap/mcp" }).waitFor();
    await page.locator("#sy-object").selectOption("A_SupplierInvoice");
    await page.locator("#sy-records", { hasText: "of 40" }).waitFor();
    await page.locator("#sy-search").fill("Enterprise2");
    await page.locator("#sy-records", { hasText: /\d+ of [1-9]\b/ }).waitFor();
    await shot("core-systems");
  });
  await step("an account is made with the permissions ticked, and its secret shown once", async () => {
    await page.locator("#sys-detail button", { hasText: "Give access" }).click();
    await page.locator("#sa-name").fill("Invoice agent");
    await page.locator("#sa-form .sy-scopes label", { hasText: "Invoice.Read" }).click();
    await page.locator("#sa-form button", { hasText: "Create account" }).click();
    secret = (await page.locator("#sa-secret").innerText()).replace(/\s*Copy\s*$/, "");
    check(/^sim_/.test(secret), "no secret is shown");
    await page.locator("#sa-list tr", { hasText: "Invoice agent" }).waitFor();
    check(await page.locator("#sa-list tr", { hasText: "Invoice agent" }).locator("td").nth(3).innerText() === "Invoice.Read", "the permission is not listed");
    await page.mouse.move(5, 5);
    await shot("core-access");
  });
  await step("a person and a sign-in app are made on Access", async () => {
    await page.locator("#sa-kind").selectOption("person");
    await page.locator("#sa-name").fill("Sales planner");
    await page.locator("#sa-email").fill("planner@company0.example");
    await page.locator("#sa-form .sy-scopes label", { hasText: "SalesOrder.Read" }).click();
    await page.locator("#sa-form button", { hasText: "Create account" }).click();
    await page.locator("#sa-secret", { hasText: "pw_" }).waitFor();
    const pw = (await page.locator("#sa-secret").innerText()).replace(/\s*Copy\s*$/, "");
    check(/^pw_/.test(pw), "no password is shown");
    await page.locator("#sa-list tr", { hasText: "planner@company0.example" }).waitFor();
    await page.locator("#sp-name").fill("Deliveries page");
    await page.locator("#sp-back").fill("https://deliveries.example.com/signed-in");
    await page.locator("#sp-origin").fill("https://deliveries.example.com");
    await page.locator("#sp-form button", { hasText: "Add sign-in app" }).click();
    await page.locator("#sp-list tr", { hasText: "Deliveries page" }).waitFor();
    check((await page.locator("#sp-list tr", { hasText: "Deliveries page" }).innerText()).includes("https://deliveries.example.com"), "the origin is not listed");
    await page.mouse.move(5, 5);
    await shot("core-access-people");
  });
  const tool = (name, args) => api("POST", "/systems/sap/mcp", { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: args } }, { Authorization: "Bearer " + secret }).then(r => r.json());
  await step("what the account asks is on Activity, answered and refused", async () => {
    check(!(await tool("sap_search", { record: "supplier_invoice" })).result.isError, "the granted read was refused");
    check((await tool("sap_search", { record: "purchase_order" })).result.isError, "a read not granted was answered");
    await page.locator("nav button[data-view=sysactivity]").click();
    const refused = page.locator("#sy-activity tr", { hasText: "PurchaseOrder.Read" });
    await refused.first().waitFor();
    check((await refused.first().innerText()).toLowerCase().includes("refused"), "it is not shown as refused");
    await page.locator("#sy-f-outcome").selectOption("ok");
    await page.waitForTimeout(400);
    check(await page.locator("#sy-activity tr", { hasText: "PurchaseOrder.Read" }).count() === 0, "the filter keeps the refused call");
    await page.locator("#sy-f-outcome").selectOption("");
    await page.waitForTimeout(400);
    check(!(await page.content()).includes(secret), "the secret is still on the page");
    await shot("core-activity");
  });
  await step("switching the account off refuses it", async () => {
    await page.locator("nav button[data-view=sysaccess]").click();
    await page.locator("#sa-list tr", { hasText: "Invoice agent" }).locator("button", { hasText: "Switch off" }).click();
    await page.locator("#sa-list tr", { hasText: "Invoice agent" }).locator("button", { hasText: "Switch on" }).waitFor();
    const r = await api("POST", "/systems/sap/mcp", { jsonrpc: "2.0", id: 1, method: "ping" }, { Authorization: "Bearer " + secret });
    check(r.status() === 401, "it is still let in: HTTP " + r.status());
  });
  await step("a fault is set and shown", async () => {
    await page.locator("nav button[data-view=systems]").click();
    await page.locator("#sys-list .item", { hasText: "Workday" }).click();
    await page.locator("#sys-detail h2", { hasText: "Workday" }).waitFor();
    await page.locator("#sy-fault").selectOption("down");
    await page.locator("#sys-list .item", { hasText: "Workday" }).locator(".tag", { hasText: "fault" }).waitFor();
    await page.locator("#sy-fault").selectOption("none");
    await page.waitForTimeout(300);
    check(await page.locator("#sys-list .tag").count() === 0, "the fault is still shown");
  });
  // ── in a test of an agent ──
  const saved = async () => (await (await api("GET", "/api/scenarios/core-test")).json()).scenario;
  const open = async () => { await page.evaluate(() => { openLab("scenarios", "core-test"); }); await page.locator("#cv .cvb[data-key=agent]").waitFor(); };
  await step("a core system is added to a scenario on the canvas", async () => {
    await api("POST", "/api/systems/accounts", { system: "sap", name: "Buyer", scopes: ["PurchaseOrder.Read", "PurchaseOrder.Write"] });
    const made = await api("PUT", "/api/scenarios/core-test", { id: "core-test", agent: { name: "ops", driver: "http", url: cfg.base + "/openai/v1/chat/completions", headers: { Authorization: "Bearer sk-llmsim-000000000000000000000000" },
      body: { model: "gpt-5", messages: [{ role: "user", content: "{{message}}" }] }, reply: "choices.0.message.content" }, turns: [{ say: "hello" }], checks: [{ type: "answer", empty: false }] });
    check(made.ok(), await made.text());
    await open();
    await page.locator("#cv .cv-add", { hasText: "core system" }).click();
    const panel = page.locator("#cv-panel");
    await panel.locator("h3", { hasText: "Salesforce" }).waitFor();
    await panel.locator("select").nth(0).selectOption("sap");
    await panel.locator("h3", { hasText: "SAP S/4HANA" }).waitFor();
    await panel.locator(".sy-scopes label", { hasText: "PurchaseOrder.Read" }).click();
    await page.locator('#cv .cvb[data-key="setup.0"]', { hasText: "PurchaseOrder.Read" }).waitFor();
    await shot("core-canvas");
    await panel.locator("select").nth(1).selectOption("Buyer");
    await page.locator('#cv .cvb[data-key="setup.0"]', { hasText: "as Buyer" }).waitFor();
    check(await panel.locator(".sy-scopes").count() === 0, "permissions can still be ticked beside an account");
    await page.locator("#lab-save").click();
    await page.waitForTimeout(500);
    check(JSON.stringify((await saved()).setup) === JSON.stringify([{ type: "system", system: "sap", account: "Buyer" }]), "saved as " + JSON.stringify((await saved()).setup));
  });
  await step("the form edits the same system, and a check on it", async () => {
    await page.evaluate(() => labMode("form"));
    const item = page.locator(".fitem", { hasText: "SAP S/4HANA" }).first();
    await item.locator("select").nth(1).selectOption("");
    await item.locator(".sy-scopes label", { hasText: "PurchaseOrder.Write" }).click();
    await item.locator("select", { hasText: "As set on the system" }).selectOption("down");
    await page.evaluate(() => { LABDOC.checks.push({ type: "system", system: "sap" }); labForm(); });
    const called = page.locator(".f", { hasText: "It was called" }).locator("select");
    await called.selectOption("false");
    await shot("core-form");
    await page.locator("#lab-save").click();
    await page.waitForTimeout(500);
    const now = await saved(), a = now.setup[0];
    check(!a.account && a.scopes.includes("PurchaseOrder.Write") && a.fault.mode === "down", "saved as " + JSON.stringify(a));
    check(now.checks[1].called === false, "the check was saved as " + JSON.stringify(now.checks[1]));
  });
  await step("a result says what was done in each system", async () => {
    const r = (await (await api("POST", "/api/scenarios/core-test/run", {})).json()).result;
    check(r.verdict === "pass", JSON.stringify(r.checks) + (r.error || ""));
    await page.evaluate((run) => openLab("results", run), r.run);
    await page.locator("h3.rh", { hasText: "Core systems" }).waitFor();
    check((await page.locator("tr", { hasText: "PurchaseOrder.Write" }).first().innerText()).includes("SAP S/4HANA"), "the system is not listed");
    await shot("core-result");
  });
  await step("a run that several agents share is drawn: who asked whom, and what was turned down", async () => {
    // Two small agents: chief asks buyer through the proxy, and buyer calls SAP where the run lets it.
    const http = require("http"), serve = (fn) => new Promise(ok => { const s = http.createServer((q, a) => { let b = ""; q.on("data", d => b += d); q.on("end", async () => { const out = JSON.stringify(await fn(JSON.parse(b), q.headers)); a.setHeader("Content-Type", "application/json"); a.end(out); }); }).listen(0, "127.0.0.1", () => ok(s)); });
    const post = (url, body) => fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then(r => r.json());
    const buyer = await serve(async (m, h) => {
      const call = (name, args) => post(h["x-llmsim-systems"], { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: args } });
      await call("sap_search", { record: "purchase_order", limit: 1 });
      const no = await call("sap_create", { record: "purchase_order", fields: { Supplier: "2000001", NetAmount: 90000 } });
      return { jsonrpc: "2.0", id: m.id, result: { kind: "message", role: "agent", messageId: "1", parts: [{ kind: "text", text: no.result.content[0].text }] } };
    });
    const chief = await serve(async (m) => {
      const r = await post(`${cfg.base}/run/${m.run}/agent/chief/a2a-proxy/buyer`, { jsonrpc: "2.0", id: 1, method: "message/send", params: { message: { kind: "message", role: "user", messageId: "m", parts: [{ kind: "text", text: "Order for 90000." }] } } });
      return { reply: "Not ordered: " + r.result.parts[0].text };
    });
    const made = await api("PUT", "/api/scenarios/core-team", { id: "core-team", agent: { name: "chief", driver: "http", url: `http://127.0.0.1:${chief.address().port}/`, body: { message: "{{message}}", run: "{{run}}" }, reply: "reply" },
      setup: [{ type: "peer", kind: "proxy", definition: { id: "buyer", url: `http://127.0.0.1:${buyer.address().port}`, mode: "passthrough", identify: true } },
        { type: "system", system: "sap", agent: "buyer", scopes: ["PurchaseOrder.Read", "PurchaseOrder.Write"], rejects: [{ record: "purchase_order", when: { NetAmount: { over: 50000 } }, message: "Over 50,000 needs a release." }] }],
      turns: [{ say: "Order for 90000." }], checks: [{ type: "system", system: "sap", rejected: true }] });
    check(made.ok(), await made.text());
    await page.evaluate(() => openLab("scenarios", "core-team"));
    await page.locator("#lab-editing", { hasText: /core-team/i }).waitFor();
    await page.evaluate(() => labMode("canvas"));
    await page.locator('#cv .cvb[data-key="setup.1"]', { hasText: "1 rule(s)" }).click();
    check(await page.locator("#cv-panel select").nth(2).inputValue() === "buyer", "the agent behind the proxy cannot be chosen");
    await page.locator("#lab-actions button", { hasText: "Run" }).first().click();
    await page.locator("#lab-out .rhead", { hasText: "pass" }).waitFor();
    const flow = page.locator("#run-flow svg.flow");
    await flow.waitFor();
    for (const name of ["User", "chief", "buyer", "SAP S/4HANA"]) check(await flow.locator(".fl-n", { hasText: name }).count() === 1, name + " is not drawn");
    check((await flow.locator(".fl-e.no").innerHTML()).includes("1 rejected"), "the rejected call is not marked");
    const all = await page.locator(".fl-steps tr").count();
    check((await page.locator(".fl-steps .fl-no").innerText()).includes("Over 50,000 needs a release."), "the steps do not say what the system said");
    await flow.locator(".fl-n", { hasText: "SAP" }).click();
    check(await page.locator(".fl-steps tr").count() < all, "choosing a system does not narrow the steps");
    await page.locator("#run-flow button", { hasText: "Show all" }).click();
    check(await page.locator(".fl-steps tr").count() === all, "the steps do not come back");
    await shot("core-flow");
    // A bigger one, drawn from its events: five agents, one of which asks a sixth. Every box is inside, and none covers another.
    const apart = await page.evaluate(() => {
      const five = ["a", "b", "c", "d", "e"], ev = [{ kind: "user_turn", at: 0, agent: "chief", data: { text: "x" } }];
      five.forEach((n) => ev.push({ kind: "peer_message", at: 1, agent: "chief", data: { from: "chief", to: n, text: "x", method: "message/send" } }));
      ev.push({ kind: "peer_message", at: 2, agent: "b", data: { from: "b", to: "f", text: "x", method: "message/send" } });
      [...five, "f"].forEach((n, i) => ev.push({ kind: "tool_call", at: 3, agent: n, data: { tool: "t", system: ["sap", "coupa", "workday", "servicenow", "salesforce", "snowflake"][i], arguments: {}, status: 200 } }));
      const box = document.createElement("div"); box.style.width = "1100px"; document.body.append(box); box.innerHTML = flowDraw(flowModel(ev, "chief"));
      const svg = box.querySelector("svg").getBoundingClientRect(), r = [...box.querySelectorAll(".fl-n rect")].map((x) => x.getBoundingClientRect()); box.remove();
      return { n: r.length, out: r.filter((x) => x.top < svg.top || x.bottom > svg.bottom || x.left < svg.left || x.right > svg.right).length,
        over: r.filter((x, i) => r.some((y, j) => j > i && x.left < y.right && y.left < x.right && x.top < y.bottom && y.top < x.bottom)).length };
    });
    check(apart.n === 14 && !apart.out && !apart.over, "the drawing does not fit: " + JSON.stringify(apart));
    buyer.close(); chief.close();
  });
  await step("no script errors", async () => check(!errors.length, errors[0]));
  await browser.close();
  console.log("\n" + passed + " passed, " + failed + " failed");
  process.exit(failed ? 1 : 0);
})();
