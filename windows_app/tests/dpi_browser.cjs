/* Synthetic Chromium DPI/zoom matrix for the live Desktop shell; not a Windows/WebView2 substitute. */
const assert = require('node:assert/strict');
const {chromium} = require('playwright-core');
const {attachBrowserDiagnostics, waitForCspCompatibleFunction} = require('./browser_diagnostics.cjs');

function contrastRatio(foreground, background) {
  const luminance = color => {
    assert.match(color, /^#[0-9a-f]{6}$/i, `expected a six-digit theme token, received ${color}`);
    const channels = [1, 3, 5].map(index => parseInt(color.slice(index, index + 2), 16) / 255)
      .map(value => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4);
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
  };
  const values = [luminance(foreground), luminance(background)].sort((a, b) => b - a);
  return (values[0] + 0.05) / (values[1] + 0.05);
}

(async () => {
  const chromiumBinary = process.env.CHROMIUM_PATH ? null : require('@sparticuz/chromium');
  const browser = await chromium.launch({
    executablePath:process.env.CHROMIUM_PATH || await chromiumBinary.executablePath(),
    args:chromiumBinary ? chromiumBinary.args : [],
    headless:true,
  });
  const results = [];
  try {
    for (const deviceScaleFactor of [1, 1.25, 1.5]) {
      for (const uiScale of [100, 125, 150]) {
        const context = await browser.newContext({
          viewport:{width:1366,height:768},
          deviceScaleFactor,
        });
        const page = await context.newPage();
        const diagnostics = attachBrowserDiagnostics(page, `DPI ${deviceScaleFactor} / zoom ${uiScale}`);
        const externalRequests = [];
        page.on('request', request => {
          const host = new URL(request.url()).hostname;
          if (!['127.0.0.1', 'localhost'].includes(host)) externalRequests.push(request.url());
        });
        try {
          await page.addInitScript(() => {
            const nativeWindow = window.__nativeWindowMock = {maximized:false, calls:[]};
            window.pywebview = {api:{
              minimize_window:async() => { nativeWindow.calls.push('minimize'); return true; },
              toggle_maximize_window:async() => {
                nativeWindow.maximized = !nativeWindow.maximized;
                nativeWindow.calls.push(nativeWindow.maximized ? 'maximize' : 'restore');
                return nativeWindow.maximized;
              },
              is_window_maximized:async() => nativeWindow.maximized,
              close_window:async() => { nativeWindow.calls.push('close'); return true; },
            }};
          });
          await page.addInitScript(scale => {
            const key = 'ai-lokai-desktop-live-v1';
            const saved = JSON.parse(localStorage.getItem(key) || '{}');
            localStorage.setItem(key, JSON.stringify({...saved, scale, textSize:16, sidebarOpen:true, rightOpen:false}));
          }, uiScale);
          await page.goto(`${process.env.B1_TEST_URL}/desktop/`, {waitUntil:'load'});
          await page.locator('.desktop-shell.is-live').waitFor();
          await page.locator('#b1-prompt').waitFor();
          await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-new')?.disabled === false, null, {timeout:10000});
          await page.locator('.window-controls:not([hidden])').waitFor();
          await page.waitForFunction(() => document.querySelector('[data-action="window-toggle-maximize"]')
            ?.getAttribute('aria-label') === 'Развернуть окно');
          assert.equal(await page.locator('[data-action="fullscreen"]').count(), 0,
            'the removed fullscreen control must not return');
          assert(await page.locator('.window-drag-region').isVisible(),
            'the frameless native window keeps a dedicated draggable area');
          await page.locator('[data-action="window-minimize"]').click();
          await page.locator('[data-action="window-toggle-maximize"]').click();
          await page.waitForFunction(() => document.querySelector('[data-action="window-toggle-maximize"]')
            ?.getAttribute('aria-label') === 'Восстановить окно');
          await page.locator('[data-action="window-toggle-maximize"]').click();
          await page.waitForFunction(() => document.querySelector('[data-action="window-toggle-maximize"]')
            ?.getAttribute('aria-label') === 'Развернуть окно');
          await page.locator('[data-action="window-close"]').click();
          assert.deepEqual(await page.evaluate(() => window.__nativeWindowMock.calls),
            ['minimize', 'maximize', 'restore', 'close'], 'custom window controls call the native bridge');
          await page.evaluate(() => {
            const message = document.createElement('article');
            message.className = 'message user';
            message.dataset.role = 'user';
            const body = document.createElement('div');
            body.className = 'message-body';
            const text = document.createElement('div');
            text.className = 'message-text';
            for (let i = 0; i < 80; i++) {
              const line = document.createElement('p');
              line.textContent = `Synthetic long-message line ${i + 1}: readable text remains inside the scrollable conversation.`;
              line.dataset.scrollLine = String(i + 1);
              if (i === 39) line.dataset.scrollAnchor = 'true';
              text.append(line);
            }
            body.append(text);
            message.append(body);
            document.querySelector('#b1-history').append(message);
          });
          await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
          const readerStart = await page.evaluate(() => {
            const conversation = document.querySelector('#b1-conversation-scroll');
            const anchor = document.querySelector('[data-scroll-anchor="true"]');
            const maximum = conversation.scrollHeight - conversation.clientHeight;
            anchor.scrollIntoView({block:'center'});
            return {top:conversation.scrollTop, maximum,
              anchorOffset:anchor.getBoundingClientRect().top - conversation.getBoundingClientRect().top};
          });
          assert(readerStart.maximum > 100 && readerStart.top > 0, 'long chat fixture must create an internal scroll range');
          await waitForCspCompatibleFunction(page, expected => {
            const conversation = document.querySelector('#b1-conversation-scroll');
            return Math.abs(conversation.scrollTop - expected) <= 1
              && Math.abs(conversation._b1LastScrollTop - expected) <= 1;
          }, readerStart.top, {timeout:5000});

          for (const viewport of [
            {width:1366,height:768},{width:1024,height:700},{width:800,height:600},{width:760,height:600},
          ]) {
            const anchorBeforeResize = viewport.width === 760
              ? await page.evaluate(() => {
                  const conversation = document.querySelector('#b1-conversation-scroll');
                  const anchor = conversation._b1ViewAnchor?.node;
                  return anchor ? {offset:anchor.getBoundingClientRect().top - conversation.getBoundingClientRect().top,
                    top:conversation.scrollTop,scrollHeight:conversation.scrollHeight,clientHeight:conversation.clientHeight,
                    line:anchor.dataset.scrollLine || '',savedOffset:conversation._b1ViewAnchor.offset} : null;
                })
              : null;
            await page.setViewportSize(viewport);
            await waitForCspCompatibleFunction(page, ({compact,veryCompact,effectiveHeight}) => {
              const root = document.documentElement;
              const actualHeight = parseFloat(getComputedStyle(root).getPropertyValue('--ui-effective-height'));
              return root.classList.contains('ui-compact-height') === compact
                && root.classList.contains('ui-very-compact-height') === veryCompact
                && Math.abs(actualHeight - effectiveHeight) < 1
                && document.querySelector('#b1-prompt')?.isConnected;
            }, {compact:viewport.height / (uiScale / 100) <= 620,
                veryCompact:viewport.height / (uiScale / 100) <= 520,
                effectiveHeight:viewport.height / (uiScale / 100)}, {timeout:5000});
            if (anchorBeforeResize) {
              const anchorAfterResize = await page.evaluate(() => {
                const conversation = document.querySelector('#b1-conversation-scroll');
                const anchor = conversation._b1ViewAnchor?.node;
                return anchor ? {offset:anchor.getBoundingClientRect().top - conversation.getBoundingClientRect().top,
                  top:conversation.scrollTop,scrollHeight:conversation.scrollHeight,clientHeight:conversation.clientHeight,
                  line:anchor.dataset.scrollLine || '',savedOffset:conversation._b1ViewAnchor.offset} : null;
              });
              assert(anchorAfterResize, 'the active reading landmark must survive viewport reflow');
              assert.equal(anchorAfterResize.line, anchorBeforeResize.line,
                `reading should remain on the same paragraph at ${deviceScaleFactor} DPR / ${uiScale}%`);
              assert(Math.abs(anchorAfterResize.offset - anchorBeforeResize.offset) <= 12,
                `visible reading landmark must stay stable through reflow at ${deviceScaleFactor} DPR / ${uiScale}%: ${JSON.stringify({before:anchorBeforeResize,after:anchorAfterResize})}`);
            }
            const endGap = await page.evaluate(() => {
              const conversation = document.querySelector('#b1-conversation-scroll');
              const previousTop = conversation.scrollTop;
              conversation.scrollTop = conversation.scrollHeight;
              const candidates = [...conversation.querySelectorAll('#b1-history > .message, #b1-active-details > *, #b1-thought, #b1-permission')]
                .filter(node => !node.hidden && !node.closest('[hidden]') && getComputedStyle(node).display !== 'none'
                  && node.getBoundingClientRect().height > 0)
                .sort((left, right) => left.getBoundingClientRect().bottom - right.getBoundingClientRect().bottom);
              const last = candidates.at(-1);
              const composer = document.querySelector('#b1-composer').getBoundingClientRect();
              const gap = last ? composer.top - last.getBoundingClientRect().bottom : null;
              conversation.scrollTop = previousTop;
              return {gap, last:last?.id || last?.className || '', zoom:getComputedStyle(document.body).zoom,
                paddingBottom:getComputedStyle(conversation).paddingBottom};
            });
            assert(endGap.gap >= 32 && endGap.gap <= 48,
              `the final chat content must retain a 32–48px gap at ${viewport.width}x${viewport.height} / ${deviceScaleFactor} DPR / ${uiScale}%: ${JSON.stringify(endGap)}`);
            const metrics = await page.evaluate(() => {
              const rect = selector => {
                const node = document.querySelector(selector);
                if (!node) return null;
                const {left,top,right,bottom,width,height} = node.getBoundingClientRect();
                return {left,top,right,bottom,width,height};
              };
              const shell = document.querySelector('.desktop-shell');
              const nav = document.querySelector('.desktop-nav .nav-item');
              const message = document.createElement('div');
              message.className = 'message-text';
              message.textContent = 'Synthetic readability probe';
              document.querySelector('#b1-history').append(message);
              const messageFontSize = getComputedStyle(message).fontSize;
              message.remove();
              const codeProbe = document.createElement('div');
              codeProbe.className = 'message-text';
              const longCode = document.createElement('pre');
              longCode.textContent = '0123456789abcdef'.repeat(80);
              codeProbe.append(longCode);
              codeProbe.style.cssText = 'position:fixed;left:-10000px;top:-10000px;width:220px;';
              document.body.append(codeProbe);
              const scrollbars = Object.fromEntries([
                ['conversation','#b1-conversation-scroll'],['editor','#b1-prompt'],
                ['files','.b1-file-controls'],['recent','.sidebar-recent .b1-live-history'],['code','.message-text pre'],
              ].map(([name,selector]) => {
                const node = document.querySelector(selector);
                const computed = getComputedStyle(node);
                return [name,{width:computed.scrollbarWidth,color:computed.scrollbarColor,
                  overflowX:computed.overflowX,scrollWidth:node.scrollWidth,clientWidth:node.clientWidth}];
              }));
              const style = getComputedStyle(shell);
              const result = {
                dpr:window.devicePixelRatio,
                zoom:getComputedStyle(document.body).zoom,
                innerWidth:window.innerWidth,
                innerHeight:window.innerHeight,
                documentWidth:document.documentElement.scrollWidth,
                bodyWidth:document.body.scrollWidth,
                rootClasses:document.documentElement.className,
                effectiveHeight:getComputedStyle(document.documentElement).getPropertyValue('--ui-effective-height').trim(),
                shellClasses:shell.className,
                shell:rect('.desktop-shell'),
                topbar:rect('.desktop-main .topbar'),
                windowControls:rect('.window-controls'),
                windowDragRegion:rect('.window-drag-region'),
                hasFullscreenButton:Boolean(document.querySelector('[data-action="fullscreen"]')),
                content:rect('.desktop-main #content'),
                footer:rect('.desktop-main .footer'),
                chat:rect('#b1-chat'),
                header:rect('#b1-chat > .chat-header'),
                banner:rect('#b1-chat > .demo-banner'),
                providerStatus:rect('#b1-chat > #b1-provider'),
                chatStatus:rect('#b1-chat > #b1-status'),
                migrationNote:rect('#b1-chat > #b1-migration-note'),
                frame:rect('#b1-chat .b1-conversation-frame'),
                composerWrap:rect('#b1-chat .composer-wrap'),
                composer:rect('#b1-composer'),
                editorRow:rect('#b1-composer .b1-editor-row'),
                editorTools:rect('#b1-composer .b1-editor-tools'),
                fileControls:rect('#b1-composer .b1-file-controls'),
                composerFooter:rect('#b1-composer .b1-composer-footer'),
                composerNote:rect('#b1-chat .composer-note'),
                prompt:rect('#b1-prompt'),
                bodyFont:getComputedStyle(document.body).fontSize,
                navFont:nav ? getComputedStyle(nav).fontSize : null,
                messageFontSize,
                messageSizeToken:getComputedStyle(document.documentElement).getPropertyValue('--message-size').trim(),
                svgRendering:nav?.querySelector('svg') ? getComputedStyle(nav.querySelector('svg')).shapeRendering : null,
                colors:Object.fromEntries(['--bg','--text','--accent','--panel','--border','--line']
                  .map(token => [token,style.getPropertyValue(token).trim().toLowerCase()])),
                scrollbars,
              };
              codeProbe.remove();
              return result;
            });
            const expectedZoom = uiScale / 100;
            assert.equal(metrics.dpr, deviceScaleFactor, 'Chromium must apply the requested device-pixel ratio');
            assert.ok(Math.abs(Number(metrics.zoom) - expectedZoom) < 0.01,
              `single CSS zoom should be ${expectedZoom}, got ${metrics.zoom}`);
            assert.equal(metrics.bodyFont, '14px', 'base live Desktop text stays 14 CSS px at every scale');
            assert.equal(metrics.navFont, '14px', 'primary navigation stays 14 CSS px at every scale');
            assert.equal(metrics.messageFontSize, '16px', 'chat text defaults to 16 CSS px');
            assert.equal(metrics.messageSizeToken, '16px');
            assert.equal(metrics.svgRendering, 'geometricprecision', 'SVG icons use crisp geometric rendering');
            for (const [surface,scrollbar] of Object.entries(metrics.scrollbars)) {
              assert.equal(scrollbar.width, 'thin', `${surface} scrollbar stays thin`);
              const thumb = scrollbar.color.match(/rgb\(\s*(\d+),\s*(\d+),\s*(\d+)\s*\)/);
              assert(thumb && Math.max(...thumb.slice(1).map(Number)) < 150,
                `${surface} scrollbar thumb uses the dark theme: ${scrollbar.color}`);
            }
            assert(metrics.scrollbars.code.scrollWidth > metrics.scrollbars.code.clientWidth,
              'long code remains horizontally scrollable inside the chat');
            assert.equal(metrics.scrollbars.code.overflowX, 'auto');
            for (const [token,value] of Object.entries({
              '--bg':'#252523','--text':'#f4f0eb','--accent':'#91d9bd',
              '--panel':'#2c2b28','--border':'#524c47','--line':'#413d39',
            })) assert.equal(metrics.colors[token], value, `approved warm/mint theme token ${token}`);
            assert(contrastRatio(metrics.colors['--text'],metrics.colors['--bg']) >= 4.5,
              'primary text must retain WCAG AA contrast over the main surface');
            assert(contrastRatio(metrics.colors['--accent'],metrics.colors['--bg']) >= 4.5,
              'mint accent must retain readable contrast over the main surface');
            assert(metrics.documentWidth <= metrics.innerWidth + 1,
              `document must not gain horizontal overflow at ${viewport.width}px / ${deviceScaleFactor} DPR / ${uiScale}%`);
            assert(metrics.bodyWidth <= metrics.innerWidth + 1,
              `body must not gain horizontal overflow at ${viewport.width}px / ${deviceScaleFactor} DPR / ${uiScale}%`);
            assert.equal(metrics.hasFullscreenButton, false, 'no fullscreen button remains in the shell');
            assert(metrics.windowControls && metrics.windowControls.width > 0,
              `native window controls must fit at ${viewport.width}px / ${deviceScaleFactor} DPR / ${uiScale}%`);
            assert(metrics.windowDragRegion && metrics.windowDragRegion.width > 0,
              `the draggable window area must remain usable at ${viewport.width}px / ${deviceScaleFactor} DPR / ${uiScale}%`);
            assert(metrics.composerWrap.bottom <= metrics.content.bottom + 1,
              `composer must not overlap the footer at ${viewport.width}px / ${deviceScaleFactor} DPR / ${uiScale}%: ${JSON.stringify({content:metrics.content,footer:metrics.footer,chat:metrics.chat,header:metrics.header,banner:metrics.banner,providerStatus:metrics.providerStatus,chatStatus:metrics.chatStatus,frame:metrics.frame,composerWrap:metrics.composerWrap,composer:metrics.composer,editorRow:metrics.editorRow,editorTools:metrics.editorTools,fileControls:metrics.fileControls,composerFooter:metrics.composerFooter,composerNote:metrics.composerNote})}`);
            for (const [name,box] of Object.entries({
              shell:metrics.shell,topbar:metrics.topbar,windowControls:metrics.windowControls,
              windowDragRegion:metrics.windowDragRegion,composer:metrics.composer,prompt:metrics.prompt,
            })) {
              assert(box, `${name} must remain rendered`);
              assert(box.left >= -1 && box.right <= metrics.innerWidth + 1,
                `${name} is horizontally clipped at ${viewport.width}px / ${deviceScaleFactor} DPR / ${uiScale}%: ${JSON.stringify(box)}`);
              assert(box.top >= -1 && box.bottom <= metrics.innerHeight + 1,
                `${name} is vertically clipped at ${viewport.height}px / ${deviceScaleFactor} DPR / ${uiScale}%: ${JSON.stringify(box)}`);
            }
            results.push(`${viewport.width}x${viewport.height}@${deviceScaleFactor}dpr/${uiScale}%`);
          }
          assert.deepEqual(externalRequests, [], 'DPI/zoom acceptance must remain on local APIs');
          diagnostics.assertClean('DPI/zoom matrix');
        } finally {
          // Keep the BrowserContext alive: the bundled single-process Chromium exits when one closes.
          await page.close();
        }
      }
    }
  } finally {
    await browser.close();
  }
  console.log(`Synthetic DPI/zoom readability matrix: ${results.length} layouts passed (${results.join(', ')})`);
})().catch(error => { console.error(error); process.exit(1); });
