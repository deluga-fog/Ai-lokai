const assert = require("node:assert/strict");
const { chromium } = require("playwright-core");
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
  page.on("request", (request) => {
    if (!["127.0.0.1", "localhost"].includes(new URL(request.url()).hostname))
      errors.push("external request: " + request.url());
  });
  await page.goto(process.env.DESKTOP_TEST_URL || "http://127.0.0.1:4174", {
    waitUntil: "networkidle",
  });
  const submit = async (text) => {
    await page.locator("#prompt").fill(text);
    await page.locator("#composer").evaluate((el) => el.requestSubmit());
  };
  await submit(
    "# Заголовок\n\n**жирный** и ~~зачёркнутый~~\n\n- пункт 1\n- пункт 2\n\n| a | b |\n|---|---|\n| x | y |\n\n```python\ndef hello():\n    return 42\n```\n\n<script>window.hacked=1</script>\n![unsafe](https://example.com/pixel.png)\n[ссылка](javascript:alert(1))",
  );
  const message = page.locator(".message.user").last();
  assert(
    (await message.locator("h1").count()) === 1 &&
      (await message.locator("table").count()) === 1 &&
      (await message.locator("li").count()) === 2,
  );
  assert((await message.locator("code .hljs-keyword").count()) > 0);
  assert.equal(await message.locator("img, script, a").count(), 0);
  assert.equal(await page.evaluate(() => window.hacked), undefined);
  assert.equal(await message.locator('[data-action="copy-code"]').count(), 1);
  await page.locator('[data-action="start-demo-stream"]').click();
  await page.waitForTimeout(400);
  const streamed = page.locator(".message.assistant").last();
  assert((await streamed.locator(".message-text").innerText()).length > 0);
  assert(
    (await streamed.locator(".thinking").count()) === 1 &&
      (await streamed.locator(".activity-list").count()) === 1,
  );
  await page.locator('[data-action="stop-demo-stream"]').click();
  assert((await streamed.innerText()).includes("Остановлено пользователем"));
  await streamed.locator('[data-action="retry-demo"]').click();
  await page.waitForTimeout(200);
  await page.locator('[data-action="break-demo-stream"]').click();
  assert(
    (await page.locator(".message.assistant").last().innerText()).includes(
      "Соединение оборвано",
    ),
  );
  await page
    .locator(".message.assistant")
    .last()
    .locator('[data-action="retry-demo"]')
    .click();
  await page.waitForSelector("text=Завершено · демо", { timeout: 10000 });
  assert(
    (await page.locator(".message.assistant").last().innerText()).includes(
      "попытка 3",
    ),
  );
  await page.locator('.desktop-nav [data-page="tasks"]').click();
  await page.locator('[data-action="start-demo-task"]').click();
  await page.locator('.desktop-nav [data-page="chat"]').click();
  await page.waitForTimeout(1200);
  await page.locator('.desktop-nav [data-page="tasks"]').click();
  assert(Number(await page.locator("progress").getAttribute("value")) > 0);
  await page.locator('[data-action="stop-demo-task"]').click();
  assert(
    await page.getByText("Остановлена · демо", { exact: false }).isVisible(),
  );
  await page.locator('.desktop-nav [data-page="modules"]').click();
  await page.locator('[data-module-status="cloud"]').selectOption("disabled");
  await page.locator('[data-module-permission="cloud"]').selectOption("deny");
  await page.locator("#module-project").selectOption("project-b");
  await page.reload({ waitUntil: "networkidle" });
  await page.locator('.desktop-nav [data-page="modules"]').click();
  assert.equal(
    await page.locator('[data-module-status="cloud"]').inputValue(),
    "disabled",
  );
  assert.equal(
    await page.locator('[data-module-permission="cloud"]').inputValue(),
    "deny",
  );
  assert.equal(await page.locator("#module-project").inputValue(), "project-b");
  await page.locator('.desktop-nav [data-page="settings"]').click();
  for (const [width, height] of [
    [1280, 720],
    [1366, 768],
    [1920, 1080],
    [2560, 1440],
    [3840, 2160],
  ]) {
    await page.setViewportSize({ width, height });
    for (const scale of [80, 100, 150]) {
      await page.locator('[data-setting="scale"]').fill(String(scale));
      const dimensions = await page.evaluate(() => {
        const rect = document
          .querySelector(".desktop-shell")
          .getBoundingClientRect();
        return {
          w: innerWidth,
          h: innerHeight,
          right: rect.right,
          bottom: rect.bottom,
        };
      });
      assert(
        Math.abs(dimensions.right - dimensions.w) < 2 &&
          Math.abs(dimensions.bottom - dimensions.h) < 2,
        `${width}x${height} scale ${scale}: ${JSON.stringify(dimensions)}`,
      );
    }
  }
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.locator('[data-action="reset-settings"]').click();
  await page.locator('.desktop-nav [data-page="modules"]').click();
  assert.equal(
    await page.locator('[data-module-status="cloud"]').inputValue(),
    "active",
  );
  assert.equal(
    await page.locator('[data-module-permission="cloud"]').inputValue(),
    "ask",
  );
  await page.locator('.desktop-nav [data-page="chat"]').click();
  await page.locator('[data-action="new-chat"]').click();
  for (let i = 0; i < 60; i++)
    await submit(`Сообщение ${i}: ` + "длинный текст ".repeat(30));
  await page.locator("#prompt").evaluate(
    (el, text) => {
      el.value = text;
      el.dispatchEvent(new Event("input", { bubbles: true }));
    },
    "```python\n" + 'print("тест")\n'.repeat(5000) + "```",
  );
  await page.locator("#composer").evaluate((el) => el.requestSubmit());
  assert.equal(await page.locator(".message.user").count(), 61);
  assert(
    (await page.locator(".message.user").last().locator("code").count()) === 1,
  );
  const size = await page.evaluate(() => ({
    sw: document.body.scrollWidth,
    w: document.documentElement.clientWidth,
  }));
  assert(size.sw <= size.w + 2);
  assert.deepEqual(errors, []);
  console.log(
    "Markdown/GFM, sanitization, highlighting, streaming/stop/disconnect/retry, background timer, persistence/reset, zoom, 61 messages and 5000 code lines: OK",
  );
  await browser.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
