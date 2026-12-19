// Use --check only with the same browser, fonts, OS and device scale as the references.
const fs = require("node:fs");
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
    reducedMotion: "reduce",
  });
  await page.goto(process.env.DESKTOP_TEST_URL || "http://127.0.0.1:4174", {
    waitUntil: "networkidle",
  });
  const check = process.argv.includes("--check");
  let failed = false;
  async function capture(file) {
    const path = `windows_app/previews/${file}`;
    const image = await page.screenshot({ animations: "disabled" });
    if (check) {
      if (!fs.existsSync(path) || !image.equals(fs.readFileSync(path))) {
        console.error(`DIFFERENT: ${path}`);
        failed = true;
      } else console.log(`MATCH: ${path}`);
    } else fs.writeFileSync(path, image);
  }
  for (const [id, file] of [
    ["chat", "chat.png"],
    ["local", "models.png"],
    ["blender", "blender.png"],
    ["modules", "modules.png"],
    ["tasks", "tasks.png"],
    ["settings", "settings.png"],
  ]) {
    await page.locator(`.desktop-nav [data-page="${id}"]`).click();
    await capture(file);
  }
  await page.locator('[data-action="wizard"]').click();
  await capture("wizard.png");
  await browser.close();
  if (failed) process.exitCode = 1;
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
