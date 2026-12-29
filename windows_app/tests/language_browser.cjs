/* Browser test for the persisted Russian/English interface setting. */
const assert = require('node:assert/strict');
const { chromium } = require('playwright-core');
const chromiumBinary = process.env.CHROMIUM_PATH ? null : require('@sparticuz/chromium');

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH || (await chromiumBinary.executablePath()),
    args: chromiumBinary ? chromiumBinary.args : [],
    headless: true,
  });
  const page = await browser.newPage({viewport:{width:1366,height:768}});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => {
    if (!['127.0.0.1', 'localhost'].includes(new URL(request.url()).hostname))
      errors.push(`external request: ${request.url()}`);
  });
  const base = process.env.DESKTOP_TEST_URL || 'http://127.0.0.1:4174';
  async function assertEnglishChrome(label) {
    const untranslated = await page.evaluate(() => {
      const cyrillic = /[\u0400-\u04FF]/;
      const excluded = 'script, style, noscript, textarea, code, pre, .message-text, .thinking p, .b1-message-content, [data-no-translate], [contenteditable="true"]';
      const output = [];
      const walker = document.createTreeWalker(document.querySelector('.desktop-shell'), NodeFilter.SHOW_TEXT);
      let node;
      while ((node = walker.nextNode())) {
        if (!node.data.trim() || node.parentElement?.closest(excluded)) continue;
        if (cyrillic.test(node.data)) output.push(node.data.trim());
      }
      if (cyrillic.test(document.title)) output.push(`title: ${document.title}`);
      for (const element of document.querySelectorAll('[aria-label], [title], [placeholder]')) {
        for (const attribute of ['aria-label', 'title', 'placeholder']) {
          const value = element.getAttribute(attribute);
          if (value && cyrillic.test(value)) output.push(`${attribute}: ${value}`);
        }
      }
      return [...new Set(output)];
    });
    assert.deepEqual(untranslated, [], `${label} contains untranslated UI text: ${untranslated.join(' | ')}`);
  }
  await page.goto(base, {waitUntil:'networkidle'});
  await page.locator('.desktop-shell').waitFor();
  assert.equal(await page.evaluate(() => document.documentElement.lang), 'ru');

  await page.locator('.desktop-nav [data-page="settings"]').click();
  const language = page.locator('[data-setting="language"]');
  await language.waitFor();
  assert.equal(await language.inputValue(), 'ru');
  await language.selectOption('en');
  await page.waitForFunction(() => document.documentElement.lang === 'en'
    && document.querySelector('.desktop-nav [data-page="chat"] span')?.textContent.trim() === 'Chat'
    && document.querySelector('.desktop-nav [data-page="settings"] span')?.textContent.trim() === 'Settings');
  assert.equal(await page.locator('[data-setting="language"]').inputValue(), 'en');
  assert((await page.locator('#content').innerText()).includes('Interface language'));
  await page.evaluate(() => {
    const shell = document.querySelector('.desktop-shell');
    const units = document.createElement('p');
    units.hidden = true;
    units.id = 'language-dynamic-units';
    units.textContent = '1112 / 8192 токенов · 5,2 ГиБ · 20 мс · 2 слоя · 3 блока · 9 ток/с · 2 из 5';
    const usage = document.createElement('p');
    usage.hidden = true;
    usage.id = 'language-dynamic-usage';
    usage.textContent = 'Ответов с данными usage: 2 из 3. Старые ходы без точных счётчиков и ответы без usage не оцениваются.';
    const cost = document.createElement('p');
    cost.hidden = true;
    cost.id = 'language-dynamic-cost';
    cost.textContent = 'Локальный KoboldCpp не сообщает тарифы или цену; стоимость не считается нулевой. Отдельный журнал Arena находится в настройках облачного провайдера и показывает только точную цену, сообщённую Arena; он не объединяется с этой сводкой.';
    shell.append(units, usage, cost);
  });
  await page.waitForFunction(() => document.querySelector('#language-dynamic-units')?.textContent
    === '1112 / 8192 tokens · 5.2 GiB · 20 ms · 2 layers · 3 blocks · 9 tokens/s · 2 of 5'
    && document.querySelector('#language-dynamic-usage')?.textContent
    === 'Responses with usage data: 2 of 3. Older turns without exact counters and responses without usage are not estimated.'
    && document.querySelector('#language-dynamic-cost')?.textContent.startsWith('Local KoboldCpp does not report rates or prices;'));
  await assertEnglishChrome('dynamic English content');
  await assertEnglishChrome('settings page');

  for (const section of ['chat', 'history', 'memory', 'projects', 'local', 'voice', 'cloud', 'blender', 'cost', 'diagnostics', 'modules', 'settings']) {
    await page.locator(`.desktop-nav [data-page="${section}"]`).click();
    await page.waitForTimeout(40);
    await assertEnglishChrome(`${section} page`);
  }
  await page.locator('.desktop-nav [data-page="chat"]').click();
  await page.locator('.topbar [data-action="toggle-right"]').click();
  for (const tab of ['context', 'files', 'changes', 'preview', 'resources', 'logs']) {
    await page.locator(`.work-panel [data-tab="${tab}"]`).click();
    await page.waitForTimeout(40);
    await assertEnglishChrome(`${tab} work-panel tab`);
  }

  await page.reload({waitUntil:'networkidle'});
  await page.waitForFunction(() => document.documentElement.lang === 'en'
    && document.querySelector('.desktop-nav [data-page="chat"] span')?.textContent.trim() === 'Chat');
  await page.locator('.panel-tabs [data-tab="logs"]').waitFor();
  assert.equal(await page.locator('.panel-tabs [data-tab="logs"]').getAttribute('aria-selected'), 'true',
    'the selected Logs tab survives a reload');
  await page.locator('.desktop-nav [data-page="settings"]').click();
  const languageAfterReload = page.locator('[data-setting="language"]');
  await languageAfterReload.waitFor();
  assert.equal(await languageAfterReload.inputValue(), 'en', 'the English preference survives reload');
  await languageAfterReload.selectOption('ru');
  await page.waitForFunction(() => document.documentElement.lang === 'ru'
    && document.querySelector('.desktop-nav [data-page="chat"] span')?.textContent.trim() === 'Чат'
    && document.querySelector('.desktop-nav [data-page="settings"] span')?.textContent.trim() === 'Настройки');
  assert.deepEqual(errors, []);
  await browser.close();
  console.log('Russian/English selector, UI translation, and persistence: OK');
})().catch(error => { console.error(error); process.exit(1); });
