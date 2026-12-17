const assert = require('node:assert/strict');
const { chromium } = require('playwright-core');
const bin = process.env.CHROMIUM_PATH ? null : require('@sparticuz/chromium');
(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH || await bin.executablePath(), args:bin ? bin.args : [], headless:true});
  try {
    const page = await browser.newPage();
    await page.goto('http://127.0.0.1:18765/desktop/', {waitUntil:'domcontentloaded'});
    await page.locator('#b1-provider').getByText('synthetic-b2-model', {exact:false}).waitFor();
    await page.locator('#b1-prompt').fill('hello B2');
    await page.locator('#b1-composer').evaluate(form => form.requestSubmit());
    await page.locator('#b1-history .assistant .message-text').getByText('synthetic response', {exact:false}).waitFor();
    await page.getByText('Токены провайдера — промпт: 12 · ответ: 4 · всего: 16').waitFor();
    const assistant = page.locator('#b1-history .assistant').last();
    assert.equal(await assistant.locator('strong').getByText('synthetic response').count(), 1);
    await assistant.getByText('Размышление').click();
    assert.match(await assistant.innerText(), /synthetic thought/);
    await page.reload({waitUntil:'domcontentloaded'});
    await page.getByText('Токены провайдера — промпт: 12 · ответ: 4 · всего: 16').waitFor();
    await page.locator('#b2-limit-value').fill('96');
    await page.locator('#b2-limit').evaluate(form => form.requestSubmit());
    await page.getByText('Лимит сохранён для следующих запросов.').waitFor();
    await page.reload({waitUntil:'domcontentloaded'});
    await page.waitForFunction(() => document.querySelector('#b2-limit-value')?.value === '96');
    await page.locator('#b1-prompt').fill('test tool');
    await page.locator('#b1-composer').evaluate(form => form.requestSubmit());
    await page.getByText('Инструмент: run_command', {exact:false}).last().waitFor();
    await page.locator('#b1-history .assistant').last().getByText('Инструмент: run_command', {exact:false}).waitFor();
    await page.locator('#b1-history .assistant').last().getByText('Инструмент: run_command', {exact:false}).click();
    assert.match(await page.locator('#b1-history .assistant').last().innerText(), /b2synthetic/);
    await page.locator('#b1-send').waitFor({state:'visible'});
    await page.waitForFunction(() => !document.querySelector('#b1-send').disabled);
    await page.locator('#b1-prompt').fill('incremental');
    await page.locator('#b1-composer').evaluate(form => form.requestSubmit());
    await page.getByText(/ток\/с по usage/).waitFor({timeout:10000});
    console.log('B2 isolated launcher, model readiness, thinking, Markdown, tool, incremental usage and history: OK');
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
