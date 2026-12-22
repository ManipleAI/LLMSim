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
  await step("no script errors", async () => check(!errors.length, errors[0]));
  await browser.close();
  console.log("\n" + passed + " passed, " + failed + " failed");
  process.exit(failed ? 1 : 0);
})();
