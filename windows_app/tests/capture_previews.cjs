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
  const page = await browser.newPage({
    viewport: { width: 1366, height: 768 },
    deviceScaleFactor: 1,
  });
  await page.goto(process.env.DESKTOP_TEST_URL || "http://127.0.0.1:4174", {
    waitUntil: "networkidle",
  });
  for (const [id, file] of [
    ["chat", "chat.png"],
    ["local", "models.png"],
    ["blender", "blender.png"],
    ["settings", "settings.png"],
  ]) {
    await page.locator(`.desktop-nav [data-page="${id}"]`).click();
    await page.screenshot({ path: `windows_app/previews/${file}` });
  }
  await page.locator('[data-action="wizard"]').click();
  await page.screenshot({ path: "windows_app/previews/wizard.png" });
  await browser.close();
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
