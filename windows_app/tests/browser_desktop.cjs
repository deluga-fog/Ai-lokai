/* Run after installing playwright-core and Chromium; see README. */
const assert = require("node:assert/strict");
const { chromium } = require("playwright-core");
const chromiumBinary = process.env.CHROMIUM_PATH
  ? null
  : require("@sparticuz/chromium");

(async () => {
  const browser = await chromium.launch({
    executablePath:
      process.env.CHROMIUM_PATH || (await chromiumBinary.executablePath()),
    args: chromiumBinary ? chromiumBinary.args : [],
    headless: true,
  });
  const base = process.env.DESKTOP_TEST_URL || "http://127.0.0.1:4174";
  const results = [];
  const sizes = [
    [1280, 720],
    [1366, 768],
    [1920, 1080],
    [2560, 1440],
    [3840, 2160],
  ];
  const context = await browser.newContext();
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (!["127.0.0.1", "localhost"].includes(url.hostname))
      errors.push(`external request: ${request.url()}`);
  });
  for (const [width, height] of sizes) {
    await page.setViewportSize({ width, height });
    await page.goto(base, { waitUntil: "networkidle" });
    assert(await page.getByText("Демонстрационный режим").isVisible());
    const overflow = await page.evaluate(() => ({
      body: document.body.scrollWidth,
      viewport: document.documentElement.clientWidth,
    }));
    assert(
      overflow.body <= overflow.viewport + 2,
      `outer horizontal overflow ${width}: ${JSON.stringify(overflow)}`,
    );
    results.push(`${width}x${height}: loaded, no outer overflow`);
  }
  await page.setViewportSize({ width: 1366, height: 768 });
  for (const section of [
    "history",
    "projects",
    "local",
    "cloud",
    "blender",
    "tools",
    "tasks",
    "cost",
    "diagnostics",
    "settings",
    "chat",
  ]) {
    await page.locator(`.desktop-nav [data-page="${section}"]`).click();
    assert(await page.locator("#content").isVisible());
  }
  await page.locator('.desktop-nav [data-page="modules"]').click();
  await page.locator("#module-profile").selectOption("ordinary");
  assert(await page.locator('[data-demo-module="cloud"]').isChecked());
  assert.equal(
    await page.locator('[data-demo-module="blender"]').isChecked(),
    false,
  );
  assert(
    await page
      .getByText("Размер загрузки: неизвестен", { exact: false })
      .isVisible(),
  );
  await page.locator('[data-action="preview-modules"]').click();
  assert.equal(
    await page.locator('.desktop-nav [data-page="blender"]').count(),
    0,
  );
  assert.equal(
    await page.locator('.desktop-nav [data-page="cloud"]').count(),
    1,
  );
  const cloudCard = page.locator('[data-module-card="cloud"]');
  await cloudCard
    .locator('[data-module-status="cloud"]')
    .selectOption("disabled");
  assert.equal(
    await page.locator('.desktop-nav [data-page="cloud"]').count(),
    0,
  );
  assert(await cloudCard.locator('[data-project-module="cloud"]').isDisabled());
  await cloudCard
    .locator('[data-module-permission="cloud"]')
    .selectOption("allow");
  assert.equal(
    await cloudCard.locator('[data-module-status="cloud"]').inputValue(),
    "disabled",
  );
  assert.equal(
    await page.locator('.desktop-nav [data-page="cloud"]').count(),
    0,
  );
  await cloudCard
    .locator('[data-module-status="cloud"]')
    .selectOption("active");
  assert.equal(
    await page.locator('.desktop-nav [data-page="cloud"]').count(),
    1,
  );
  await cloudCard.locator('[data-project-module="cloud"]').uncheck();
  assert.equal(
    await page.locator('.desktop-nav [data-page="cloud"]').count(),
    0,
  );
  await page.locator("#module-project").selectOption("project-b");
  assert.equal(
    await page.locator('.desktop-nav [data-page="cloud"]').count(),
    1,
  );
  assert.equal(
    await cloudCard.locator('[data-module-permission="cloud"]').inputValue(),
    "allow",
  );
  await cloudCard
    .locator('[data-module-status="cloud"]')
    .selectOption("absent");
  assert.equal(
    await page.locator('.desktop-nav [data-page="cloud"]').count(),
    0,
  );
  assert(await cloudCard.locator('[data-project-module="cloud"]').isDisabled());
  await page.locator('[data-action="reset-module-preview"]').click();
  assert.equal(
    await page.locator('.desktop-nav [data-page="blender"]').count(),
    1,
  );
  await page.locator('.desktop-nav [data-page="chat"]').click();
  await page.locator('[data-action="wizard"]').click();
  assert(await page.getByRole("dialog").isVisible());
  for (let i = 0; i < 8; i++)
    await page.locator('[data-action="wizard-next"]').click();
  assert(
    await page
      .getByRole("heading", { name: "Завершение настройки" })
      .isVisible(),
  );
  await page.locator('[data-action="wizard-next"]').click();
  assert.equal(await page.getByRole("dialog").count(), 0);
  const leftHandle = page.locator(".left-resize");
  const startWidth = await page
    .locator(".desktop-sidebar")
    .evaluate((el) => el.getBoundingClientRect().width);
  await leftHandle.focus();
  await page.keyboard.press("ArrowRight");
  const endWidth = await page
    .locator(".desktop-sidebar")
    .evaluate((el) => el.getBoundingClientRect().width);
  assert(endWidth > startWidth, "keyboard resize did not change panel width");
  await page.reload({ waitUntil: "networkidle" });
  const savedWidth = await page
    .locator(".desktop-sidebar")
    .evaluate((el) => el.getBoundingClientRect().width);
  assert(Math.abs(endWidth - savedWidth) < 1, "panel width not persisted");
  await page.locator('[data-action="toggle-left"]').click();
  assert.equal(await page.locator(".desktop-sidebar").isVisible(), false);
  await page.locator('[data-action="toggle-left"]').click();
  await page.getByRole("button", { name: "Переключить правую панель" }).click();
  assert.equal(await page.locator(".work-panel").isVisible(), false);
  await page.getByRole("button", { name: "Переключить правую панель" }).click();
  await page.locator('.desktop-nav [data-page="settings"]').click();
  await page.locator('[data-setting="scale"]').fill("150");
  await page.reload({ waitUntil: "networkidle" });
  await page.locator('.desktop-nav [data-page="settings"]').click();
  assert.equal(
    await page.locator('[data-setting="scale"]').inputValue(),
    "150",
  );
  const overflow150 = await page.evaluate(() => ({
    body: document.body.scrollWidth,
    viewport: document.documentElement.clientWidth,
  }));
  assert(
    overflow150.body <= overflow150.viewport + 2,
    `150% horizontal overflow ${JSON.stringify(overflow150)}`,
  );
  await page.locator('[data-setting="scale"]').fill("100");
  await page.locator('.desktop-nav [data-page="chat"]').click();
  await page.locator("#prompt").fill("Демонстрационный черновик");
  await page.locator('.desktop-nav [data-page="settings"]').click();
  await page.locator('.desktop-nav [data-page="chat"]').click();
  assert.equal(
    await page.locator("#prompt").inputValue(),
    "Демонстрационный черновик",
  );
  await page.locator("#file-input").setInputFiles({
    name: "example.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("not uploaded"),
  });
  assert(
    await page.locator("#attachments").getByText("example.txt").isVisible(),
  );
  await page.locator('[data-action="remove-attachment"]').click();
  assert.equal(await page.locator("#attachments span").count(), 0);
  await page.locator("#prompt").fill("<img src=x onerror=alert(1)>");
  await page.locator("#composer").evaluate((el) => el.requestSubmit());
  assert(await page.getByText("<img src=x onerror=alert(1)>").isVisible());
  assert.equal(await page.locator(".message-text img").count(), 0);
  const longCode = "a".repeat(10000);
  await page.locator("#prompt").fill("```text\n" + longCode + "\n```");
  await page.locator("#composer").evaluate((el) => el.requestSubmit());
  const outer = await page.evaluate(() => ({
    body: document.body.scrollWidth,
    viewport: document.documentElement.clientWidth,
  }));
  assert(
    outer.body <= outer.viewport + 2,
    `long code overflow ${JSON.stringify(outer)}`,
  );
  await page.locator('[data-tab="files"]').click();
  await page.locator('[data-action="preview-file"]').first().click();
  assert(
    await page.locator("#file-preview").getByText("demo/agent.py").isVisible(),
  );
  await page.locator('.desktop-nav [data-page="tools"]').click();
  await page.locator('[data-action="permission-demo"]').click();
  assert(await page.getByRole("dialog").isVisible());
  await page.locator('[data-action="close-modal"]').first().click();
  assert.deepEqual(errors, []);
  console.log(results.join("\n"));
  console.log(
    "navigation, wizard, resize/persistence, drafts, attachments, settings, XSS, long code, file preview, dialog: OK",
  );
  await browser.close();
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
