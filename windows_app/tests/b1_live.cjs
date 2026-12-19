/* Run through run_live_e2e.py; all data and provider responses are synthetic. */
const assert = require("node:assert/strict");
const { chromium } = require("playwright-core");
const http = require("node:http");
function releaseCancelledProvider() {
  return new Promise((resolve, reject) => {
    const req = http.request(process.env.B1_FAKE_CANCEL_URL, {method:"POST", headers:{"X-Test-Control":process.env.B1_FAKE_CONTROL_TOKEN}}, res => {
      res.resume(); res.on("end", () => res.statusCode === 200 ? resolve() : reject(new Error(`cancel release failed: ${res.statusCode}`)));
    });
    req.on("error", reject); req.setTimeout(5000, () => req.destroy(new Error("cancel release timeout"))); req.end();
  });
}
const bin = process.env.CHROMIUM_PATH ? null : require("@sparticuz/chromium");
(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH || (await bin.executablePath()),
    args: bin ? bin.args : [],
    headless: true,
  });
  const page = await browser.newPage({
    viewport: { width: 1366, height: 768 },
  });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (r) => {
    if (new URL(r.url()).hostname !== "127.0.0.1")
      errors.push("external request");
  });
  await page.goto(process.env.B1_TEST_URL + "/desktop-b1/", {
    waitUntil: "networkidle",
  });
  await page.getByText("Локальный режим", { exact: false }).waitFor();
  await page.locator("#prompt").fill("simple");
  await page.locator("#send").click();
  await page
    .getByText("synthetic streamed answer", { exact: false })
    .waitFor({ timeout: 10000 });
  await page
    .getByText("Завершение: completed", { exact: false })
    .waitFor({ timeout: 10000 });
  assert((await page.locator("#history").innerText()).includes("simple"));
  assert.equal(await page.locator("#thought").isVisible(), false,
               "provider-private reasoning must never be shown in the legacy B1 view");
  assert(!(await page.locator("#thought").innerText()).includes("synthetic thinking"));
  await page.locator("#new").click();
  await page.getByText("Локальный режим", { exact: false }).waitFor({ timeout: 10000 });
  assert(!(await page.locator("#history").innerText()).includes("simple"));
  let expiredInjected = false;
  await page.route("**/api/b1", async route => {
    if (route.request().postDataJSON().action === "events" && !expiredInjected) {
      expiredInjected = true;
      await route.fulfill({status:200, contentType:"application/json", body:JSON.stringify({ok:false,error:{code:"events_expired",message:"events expired"}})});
    } else await route.continue();
  });
  const agentMode = await page.evaluate(async () => {
    const csrf=document.querySelector('meta[name="b1-csrf"]').content;
    const headers={'Content-Type':'application/json','X-CSRF-Token':csrf};
    const snapshot=await (await fetch('/api/b1',{method:'POST',headers,body:JSON.stringify({action:'snapshot'})})).json();
    const response=await fetch('/api/b1',{method:'POST',headers,body:JSON.stringify({action:'set_interaction_mode',session_id:snapshot.state.session_id,mode:'Agent'})});
    return {ok:response.ok,data:await response.json()};
  });
  assert(agentMode.ok && agentMode.data.ok, JSON.stringify(agentMode));
  await page.locator("#prompt").fill("permission");
  await page.locator("#send").click();
  await page.locator("#permission[open]").waitFor({ timeout: 10000 });
  await page.reload({waitUntil: "domcontentloaded"});
  await page.locator("#permission[open]").waitFor({ timeout: 10000 });
  assert(expiredInjected);
  await page.unroute("**/api/b1");
  assert((await page.locator("#command").textContent()).includes("print(17)"));
  await page.locator("#deny").click();
  await page
    .locator("#permission")
    .waitFor({ state: "hidden", timeout: 10000 });
  await page
    .getByText("Завершение: completed", { exact: false })
    .waitFor({ timeout: 10000 });
  await page.locator("#new").click();
  await page.getByText("Локальный режим", { exact: false }).waitFor({ timeout: 10000 });
  await page.locator("#prompt").fill("cancel");
  await page.locator("#send").click();
  await page
    .getByText("waiting for stop", { exact: false })
    .waitFor({ timeout: 10000 });
  await page.reload({waitUntil: "domcontentloaded"});
  await page.getByText("waiting for stop", { exact: false }).waitFor({ timeout: 10000 });
  await page.locator("#stop").click();
  await page
    .getByText("Завершение: cancelled", { exact: false })
    .waitFor({ timeout: 10000 });
  await releaseCancelledProvider();
  await page.locator("#new").click();
  await page.getByText("Локальный режим", { exact: false }).waitFor({ timeout: 10000 });
  await page.locator("#prompt").fill("provider_error");
  await page.locator("#send").click();
  await page
    .getByText("Завершение: failed", { exact: false })
    .waitFor({ timeout: 10000 });
  await page.locator("#new").click();
  await page.getByText("Локальный режим", { exact: false }).waitFor({ timeout: 10000 });
  let dropped = false;
  await page.route("**/api/b1", async route => {
    const data = route.request().postDataJSON();
    if (data.action === "send" && !dropped) {
      dropped = true;
      await route.fetch();
      await route.abort("failed");
    } else await route.continue();
  });
  await page.locator("#prompt").fill("lost_response");
  await page.locator("#send").click();
  await page.getByText("Неизвестно, была ли принята", { exact: false }).waitFor({timeout:10000});
  await page.waitForFunction(() => document.querySelector('#history').textContent.includes('lost_response'), null, {timeout:10000});
  await page.reload({waitUntil: "domcontentloaded"});
  await page.getByText("Неизвестно, была ли принята", { exact: false }).waitFor({timeout:10000});
  assert.equal((await page.locator('#history').innerText()).split('lost_response').length - 1, 1);
  await page.locator('#ack').click();
  assert.deepEqual(errors, []);
  await browser.close();
  console.log(
    "B1 live: sessions, local SSE, permission denial, cancel, provider error, no external browser requests: OK",
  );
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
