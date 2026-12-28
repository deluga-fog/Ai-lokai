/* Browser acceptance for the separate offline Multi-Agent Workspace mock. */
const assert = require('node:assert/strict');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright-core');
const {waitForCspCompatibleFunction} = require('./browser_diagnostics.cjs');

(async () => {
  const bin = process.env.CHROMIUM_PATH ? null : require('@sparticuz/chromium');
  const browser = await chromium.launch({
    executablePath:process.env.CHROMIUM_PATH || await bin.executablePath(),
    args:bin ? bin.args : [], headless:true,
  });
  const page = await browser.newPage({viewport:{width:1440,height:900}});
  const errors=[], requests=[];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => requests.push(request.url()));
  try {
    const html = path.resolve(__dirname, '../../prototypes/multi_agent_workspace.html');
    await page.goto(pathToFileURL(html).href, {waitUntil:'load'});
    assert.equal(await page.locator('.workspace-pane').count(), 1, 'one chat area is the initial layout');
    assert.equal(await page.locator('.workspace-pane').first().locator('.pane-controls select').first().inputValue(), '',
      'a chat is not opened automatically');

    for (const count of [2,4,8,1]) {
      await page.locator(`[data-count="${count}"]`).click();
      assert.equal(await page.locator('.workspace-pane').count(), count, `${count} manually controlled areas are shown`);
    }
    await page.locator('[data-count="4"]').click();
    const first=page.locator('.workspace-pane').nth(0);
    const second=page.locator('.workspace-pane').nth(1);
    const firstChat=first.locator('.pane-controls select').nth(0);
    const secondChat=second.locator('.pane-controls select').nth(0);
    const firstMode=first.locator('.pane-controls select').nth(1);
    const secondMode=second.locator('.pane-controls select').nth(1);
    const firstDraft=first.locator('textarea');
    const secondDraft=second.locator('textarea');
    const firstThread=first.locator('.thread');

    await firstChat.selectOption('chat-c');
    await firstDraft.fill('Черновик области один');
    await firstMode.selectOption('Agent');
    await firstThread.evaluate(node => { node.scrollTop=140; });
    await waitForCspCompatibleFunction(page, () => document.querySelectorAll('.workspace-pane')[0].querySelector('.thread').scrollTop > 0);
    const originalScroll=await firstThread.evaluate(node => node.scrollTop);

    await secondChat.selectOption('chat-b');
    await secondDraft.fill('Отдельный черновик области два');
    await secondMode.selectOption('Chat');
    assert.equal(await firstDraft.inputValue(),'Черновик области один');
    assert.equal(await secondDraft.inputValue(),'Отдельный черновик области два');
    assert.equal(await firstMode.inputValue(),'Agent');
    assert.equal(await secondMode.inputValue(),'Chat');

    // Per-chat draft, mode and scroll state restore inside the same pane.
    await firstChat.selectOption('chat-a');
    await firstDraft.fill('Черновик для другого чата');
    await firstMode.selectOption('Chat');
    await firstChat.selectOption('chat-c');
    assert.equal(await firstDraft.inputValue(),'Черновик области один');
    assert.equal(await firstMode.inputValue(),'Agent');
    assert.equal(await firstThread.evaluate(node => node.scrollTop),originalScroll);

    await page.locator('[data-count="8"]').click();
    assert.equal(await page.locator('.workspace-pane').count(),8);
    const eighth=page.locator('.workspace-pane').nth(7);
    await eighth.locator('.pane-controls select').nth(0).selectOption('chat-h');
    await eighth.locator('.pane-controls select').nth(1).selectOption('Agent');
    assert.equal(await eighth.locator('h2').textContent(),'Чат · новый');
    assert.ok((await page.locator('#workspace-status').textContent()).includes('открыт вручную'));
    assert.equal(await firstDraft.inputValue(),'Черновик области один');
    assert.equal(await firstMode.inputValue(),'Agent');

    await page.locator('[data-count="2"]').click();
    const splitter=page.locator('.splitter[data-orientation="vertical"]');
    assert.equal(await splitter.count(),1,'two areas expose an adjustable divider');
    const before=await page.locator('#workspace').evaluate(node => getComputedStyle(node).gridTemplateColumns);
    await splitter.focus();
    await page.keyboard.press('ArrowRight');
    const after=await page.locator('#workspace').evaluate(node => getComputedStyle(node).gridTemplateColumns);
    assert.notEqual(after,before,'the divider is keyboard adjustable');
    assert.equal(await splitter.getAttribute('role'),'separator');
    assert.equal(await splitter.getAttribute('aria-orientation'),'vertical');
    const dividerBox=await splitter.boundingBox();
    assert.ok(dividerBox && dividerBox.width>0 && dividerBox.height>0);
    const beforeDrag=after;
    await page.mouse.move(dividerBox.x+dividerBox.width/2,dividerBox.y+dividerBox.height/2);
    await page.mouse.down();
    await page.mouse.move(dividerBox.x+dividerBox.width/2+90,dividerBox.y+dividerBox.height/2,{steps:4});
    await page.mouse.up();
    const afterDrag=await page.locator('#workspace').evaluate(node => getComputedStyle(node).gridTemplateColumns);
    assert.notEqual(afterDrag,beforeDrag,'the divider is pointer-drag adjustable');

    await page.locator('.workspace-pane').nth(0).getByRole('button',{name:'На весь экран'}).click();
    assert.equal(await page.locator('.workspace-pane').count(),1,'focus expands a chosen area');
    await page.getByRole('button',{name:'Вернуть сетку'}).click();
    assert.equal(await page.locator('.workspace-pane').count(),2,'restore returns to the previous grid');
    assert.equal(await page.locator('.workspace-pane').first().locator('textarea').inputValue(),'Черновик области один');
    assert.equal(await page.locator('.workspace-pane').first().locator('.pane-controls select').nth(1).inputValue(),'Agent');

    assert.deepEqual(errors,[],'prototype page must have no runtime errors');
    assert.deepEqual(requests.filter(url => /^https?:/i.test(url)),[],'the prototype must issue no network requests');
    const finalStatus=await page.locator('#workspace-status').textContent();
    assert.equal(finalStatus,'Сетка областей восстановлена.');
    console.log('Multi-Agent Workspace prototype: 1/2/4/8 layout, user-opened chats, keyboard split, focus/restore and independent draft/mode/scroll state; offline: OK');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode=1; });
