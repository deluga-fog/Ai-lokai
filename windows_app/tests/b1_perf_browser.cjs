/* Synthetic browser benchmark. --baseline reads the reviewed pre-change controller. */
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const {chromium} = require('playwright-core');
const {waitForCspCompatibleFunction} = require('./browser_diagnostics.cjs');
const baseline = process.argv.includes('--baseline');
const bin = process.env.CHROMIUM_PATH ? null : require('@sparticuz/chromium');
(async () => {
  for (const count of [100, 500]) {
    const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH || await bin.executablePath(), args:bin ? bin.args : [], headless:true});
    const page = await browser.newPage({viewport:{width:1366,height:768}});
    let snapshots = 0, eventCalls = 0, scrollDeltasRemaining = 0;
    const messages = Array.from({length:300}, (_,i) => ({role:i%2?'assistant':'user', content:i===1?'# Synthetic heading\n\n```python\nprint(42)\n```':`synthetic message ${i}`}));
    const sessions = Array.from({length:count},(_,i)=>({id:`id${i}`,preview:`synthetic ${i}`}));
    await page.route('**/api/b1', async route => {
      const req = route.request().postDataJSON();
      let data;
      if (req.action === 'snapshot') {
        snapshots++;
        data={ok:true,cursor:0,state:{session_id:'id0',messages,sessions},
          active:{session_id:'id0',request_id:'request',answer:'stream start'+(baseline?' chunk'.repeat(snapshots):''),reasoning:'thought',reasoning_available:true},terminal:null};
      } else if (req.action === 'events') {
        eventCalls++;
        const events=eventCalls <= 8?[{type:'assistant_delta',text:' chunk',session_id:'id0',request_id:'request'}]:[];
        if (scrollDeltasRemaining > 0) {
          scrollDeltasRemaining--;
          events.push({type:'assistant_delta',text:'\n'+('scroll-follow expansion '.repeat(500)),session_id:'id0',request_id:'request'});
        }
        data={ok:true,cursor:eventCalls,events};
      } else if (req.action === 'watch') data={ok:true,session_id:'id0',cursor:eventCalls,active:{session_id:'id0',request_id:'request'}};
      else if (req.action === 'dictionary_status') data={ok:true,dictionary:{installed:false,enabled:false}};
      else if (req.action === 'blender_status') data={ok:true,blender:{busy:false,component_installed:true}};
      else throw new Error('Unexpected API '+req.action);
      await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(data)});
    });
    if (baseline) {
      const old=execFileSync('git',['show','342f4ad:windows_app/frontend/services/desktop-live.js'],{encoding:'utf8'});
      await page.route('**/desktop/services/desktop-live.js', route => route.fulfill({status:200,contentType:'application/javascript',body:old}));
    }
    await page.goto(process.env.B1_TEST_URL+'/desktop/',{waitUntil:'domcontentloaded'});
    await waitForCspCompatibleFunction(page, () => document.querySelectorAll('#b1-history > .message').length === 301, null,{timeout:10000});
    await page.evaluate(() => {
      const history=document.querySelector('#b1-history'); document.querySelector('#b1-conversation-scroll').scrollTop=0;
      window.beforeMessage=history.children[0]; window.beforeSession=document.querySelector('#b1-sessions').children[0];
      const text=document.createTreeWalker(window.beforeMessage.querySelector('.message-text'),NodeFilter.SHOW_TEXT).nextNode();
      const selection=window.getSelection(); const range=document.createRange();
      range.setStart(text,0); range.setEnd(text,Math.min(4,text.textContent.length)); selection.removeAllRanges(); selection.addRange(range);
      document.querySelector('#b1-thought').open=true;
      window.measure={historyAdds:0,historyRemoves:0,sessionAdds:0,sessionRemoves:0,start:performance.now()};
      window.hObserver=new MutationObserver(records=>{for(const r of records){window.measure.historyAdds+=r.addedNodes.length;window.measure.historyRemoves+=r.removedNodes.length;}});
      window.sObserver=new MutationObserver(records=>{for(const r of records){window.measure.sessionAdds+=r.addedNodes.length;window.measure.sessionRemoves+=r.removedNodes.length;}});
      window.hObserver.observe(history,{childList:true}); window.sObserver.observe(document.querySelector('#b1-sessions'),{childList:true});
    });
    await waitForCspCompatibleFunction(page, () => (document.querySelector('#b1-history').lastElementChild?.textContent.match(/chunk/g)||[]).length >= 5, null,{timeout:12000});
    const result=await page.evaluate(()=>({ ...window.measure, elapsedMs: Math.round(performance.now()-window.measure.start),
      sameMessage:window.beforeMessage===document.querySelector('#b1-history').children[0],
      sameSession:window.beforeSession===document.querySelector('#b1-sessions').children[0],
      selectionPreserved:window.beforeMessage.contains(window.getSelection().anchorNode),
      thoughtOpen:document.querySelector('#b1-thought').open,
      scrollTop:document.querySelector('#b1-conversation-scroll').scrollTop,
      heading:Boolean(document.querySelector('#b1-history h1')),
      code:Boolean(document.querySelector('#b1-history pre code')) }));
    delete result.start;
    result.mode=baseline?'before':'after'; result.chats=count; result.messages=300; result.snapshots=snapshots; result.eventCalls=eventCalls;
    console.log(JSON.stringify(result));
    if (!baseline) {
      assert(result.sameMessage && result.sameSession && result.selectionPreserved && result.thoughtOpen);
      assert.equal(result.historyAdds,0); assert.equal(result.historyRemoves,0);
      assert.equal(result.sessionAdds,0); assert.equal(result.sessionRemoves,0);
      assert.equal(result.snapshots,1); assert(result.eventCalls>=4);
      assert.equal(result.scrollTop,0); assert(result.heading && result.code);
      await page.evaluate(() => {
        const node=document.querySelector('#b1-history .message:last-child .message-text');
        const text=document.createTreeWalker(node,NodeFilter.SHOW_TEXT).nextNode();
        const range=document.createRange(); range.setStart(text,0); range.setEnd(text,4);
        const selection=window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
        window.liveBefore=node.textContent;
      });
      await page.waitForTimeout(750);
      const live=await page.evaluate(() => ({same:document.querySelector('#b1-history .message:last-child .message-text').textContent === window.liveBefore,
        selected:document.querySelector('#b1-history .message:last-child .message-text').contains(window.getSelection().anchorNode)}));
      assert(live.same && live.selected, 'active selection must survive streamed deltas');
      await page.evaluate(() => window.getSelection().removeAllRanges());
      await waitForCspCompatibleFunction(page, () => (document.querySelector('#b1-history').lastElementChild?.textContent.match(/chunk/g)||[]).length >= 8,null,{timeout:5000});
      await page.waitForTimeout(500);
      assert.equal(await page.locator('#b1-reasoning-text').textContent(), 'thought',
             'the active snapshot renders only its exact provider-returned reasoning text');

      // Follow the live response only when the reader is already at the end;
      // preserve the exact reading position when they have scrolled upward.
      const beforeFollow = await page.evaluate(() => {
        const history=document.querySelector('#b1-conversation-scroll'); history.scrollTop=history.scrollHeight;
        return {scrollHeight:history.scrollHeight,clientHeight:history.clientHeight,scrollTop:history.scrollTop,
          textLength:document.querySelector('#b1-history .b1-message-streaming .message-text').textContent.length};
      });
      assert(beforeFollow.scrollHeight > beforeFollow.clientHeight, 'synthetic history must overflow to test message scrolling');
      assert(beforeFollow.scrollHeight-beforeFollow.scrollTop-beforeFollow.clientHeight < 2, 'fixture must begin pinned to the end');
      scrollDeltasRemaining=1;
      await waitForCspCompatibleFunction(page, length =>
        document.querySelector('#b1-history .b1-message-streaming .message-text')?.textContent.length > length,
        beforeFollow.textLength, {timeout:8000});
      const followed = await page.evaluate(() => {
        const history=document.querySelector('#b1-conversation-scroll');
        return {scrollHeight:history.scrollHeight,clientHeight:history.clientHeight,scrollTop:history.scrollTop};
      });
      assert(followed.scrollHeight > beforeFollow.scrollHeight, 'live response should increase scrollable content');
      assert(followed.scrollHeight-followed.scrollTop-followed.clientHeight < 2, 'reader at the end must follow streamed growth');

      await page.evaluate(() => { document.querySelector('#b1-conversation-scroll').scrollTop=0; });
      const beforeReading = await page.evaluate(() => ({scrollTop:document.querySelector('#b1-conversation-scroll').scrollTop,
        textLength:document.querySelector('#b1-history .b1-message-streaming .message-text').textContent.length}));
      scrollDeltasRemaining=1;
      await waitForCspCompatibleFunction(page, length =>
        document.querySelector('#b1-history .b1-message-streaming .message-text')?.textContent.length > length,
        beforeReading.textLength, {timeout:8000});
      const stayed = await page.evaluate(() => ({scrollTop:document.querySelector('#b1-conversation-scroll').scrollTop,
        scrollHeight:document.querySelector('#b1-history').scrollHeight}));
      assert(stayed.scrollHeight > followed.scrollHeight, 'second live response should add more history');
      assert.equal(stayed.scrollTop, beforeReading.scrollTop, 'streaming must not pull a reader away from older messages');

      await page.setViewportSize({width:760,height:480});
      const beforeShortViewport = await page.evaluate(() => {
        const history=document.querySelector('#b1-conversation-scroll'); history.scrollTop=history.scrollHeight;
        return {scrollHeight:history.scrollHeight,clientHeight:history.clientHeight,scrollTop:history.scrollTop,
          textLength:document.querySelector('#b1-history .b1-message-streaming .message-text').textContent.length};
      });
      assert(beforeShortViewport.scrollHeight > beforeShortViewport.clientHeight, 'short viewport must retain a scrollable message history');
      scrollDeltasRemaining=1;
      await waitForCspCompatibleFunction(page, length =>
        document.querySelector('#b1-history .b1-message-streaming .message-text')?.textContent.length > length,
        beforeShortViewport.textLength, {timeout:8000});
      const shortViewport = await page.evaluate(() => {
        const history=document.querySelector('#b1-conversation-scroll');
        return {scrollHeight:history.scrollHeight,clientHeight:history.clientHeight,scrollTop:history.scrollTop};
      });
      assert(shortViewport.scrollHeight > beforeShortViewport.scrollHeight);
      assert(shortViewport.scrollHeight-shortViewport.scrollTop-shortViewport.clientHeight < 2,
             'end-follow must still work in a narrow, short viewport');
      const composerBefore=await page.evaluate(() => ({height:document.querySelector('.composer-wrap').getBoundingClientRect().height,
        inputHeight:document.querySelector('#b1-prompt').getBoundingClientRect().height}));
      await page.locator('#b1-prompt').fill('one\ntwo\nthree');
      await page.waitForTimeout(100);
      const composerAtBottom=await page.evaluate(() => {
        const scroll=document.querySelector('#b1-conversation-scroll');
        return {height:document.querySelector('.composer-wrap').getBoundingClientRect().height,
          inputHeight:document.querySelector('#b1-prompt').getBoundingClientRect().height,
          gap:scroll.scrollHeight-scroll.scrollTop-scroll.clientHeight,
          composerBottom:document.querySelector('.composer-wrap').getBoundingClientRect().bottom,
          viewportHeight:window.innerHeight};
      });
      assert(composerAtBottom.inputHeight>composerBefore.inputHeight, 'multiline input should grow the composer');
      assert(composerAtBottom.gap<2, 'a reader pinned to the end stays pinned when the composer grows');
      assert(composerAtBottom.composerBottom<=composerAtBottom.viewportHeight, `the composer remains visible in a short window: ${JSON.stringify({composerBefore,composerAtBottom})}`);
      await page.evaluate(() => { document.querySelector('#b1-conversation-scroll').scrollTop=0; });
      await waitForCspCompatibleFunction(page, () => !document.querySelector('#b1-return-bottom').hidden);
      const readingPosition=await page.evaluate(() => document.querySelector('#b1-conversation-scroll').scrollTop);
      await page.locator('#b1-prompt').fill('one\ntwo\nthree\nfour\nfive\nsix\nseven');
      await page.waitForTimeout(100);
      const composingWhileReading=await page.evaluate(() => ({
        top:document.querySelector('#b1-conversation-scroll').scrollTop,
        jumpHidden:document.querySelector('#b1-return-bottom').hidden,
        inputHeight:document.querySelector('#b1-prompt').getBoundingClientRect().height,
        composerBottom:document.querySelector('.composer-wrap').getBoundingClientRect().bottom,
        viewportHeight:window.innerHeight}));
      assert(composingWhileReading.inputHeight>composerAtBottom.inputHeight);
      assert.equal(composingWhileReading.top, readingPosition, 'composer growth must retain the reader position');
      assert.equal(composingWhileReading.jumpHidden, false, 'the return-to-bottom control remains available while reading');
      assert(composingWhileReading.composerBottom<=composingWhileReading.viewportHeight, `composer stays visible while attachments or input resize: ${JSON.stringify(composingWhileReading)}`);

      const measureEndGap = () => page.evaluate(() => {
        const scroll=document.querySelector('#b1-conversation-scroll');
        scroll.scrollTop=scroll.scrollHeight;
        const candidates=[...scroll.querySelectorAll('#b1-history > .message, #b1-active-details > *, #b1-thought, #b1-permission')]
          .filter(node=>!node.hidden&&!node.closest('[hidden]')&&getComputedStyle(node).display!=='none'
            &&node.getBoundingClientRect().height>0)
          .map(node=>({node,rect:node.getBoundingClientRect()}))
          .sort((left,right)=>left.rect.bottom-right.rect.bottom);
        const last=candidates.at(-1);
        const composer=document.querySelector('#b1-composer').getBoundingClientRect();
        const frame=document.querySelector('.b1-conversation-frame').getBoundingClientRect();
        const composerWrap=document.querySelector('.composer-wrap').getBoundingClientRect();
        const style=getComputedStyle(scroll);
        return {gap:last?composer.top-last.rect.bottom:null,
          last:last?.node.id||last?.node.className||'',composerTop:composer.top,composerBottom:composer.bottom,
          composerHeight:composerWrap.height,composerWrapBottom:composerWrap.bottom,viewportHeight:window.innerHeight,
          frameHeight:frame.height,scrollTop:scroll.scrollTop,scrollHeight:scroll.scrollHeight,
          clientHeight:scroll.clientHeight,paddingBottom:style.paddingBottom,bodyZoom:getComputedStyle(document.body).zoom};
      });
      const messageGap=await measureEndGap();
      assert(messageGap.gap>=32&&messageGap.gap<=48,
        `the last message must have a 32–48px end gap above the composer: ${JSON.stringify(messageGap)}`);

      const composerHeightBeforeAttachments=await page.locator('.composer-wrap').evaluate(node=>node.getBoundingClientRect().height);
      await page.evaluate(() => {
        const list=document.querySelector('#b1-files');
        for(let index=0;index<3;index++){
          const card=document.createElement('div'); card.className='b1-file-card';
          card.textContent=`Synthetic attachment ${index+1} · ${'long filename metadata '.repeat(3)}`; list.append(card);
        }
      });
      await page.waitForTimeout(100);
      const attachmentGap=await measureEndGap();
      assert(attachmentGap.composerHeight>composerHeightBeforeAttachments,
        `synthetic queued attachments must grow the composer: ${JSON.stringify({composerHeightBeforeAttachments,attachmentGap})}`);
      assert(attachmentGap.gap>=32&&attachmentGap.gap<=48,
        `attachment growth must retain a 32–48px end gap: ${JSON.stringify(attachmentGap)}`);
      assert(attachmentGap.composerWrapBottom<=attachmentGap.viewportHeight,
        `the composer must remain fully visible after attachment growth: ${JSON.stringify(attachmentGap)}`);

      const permissionGap=await page.evaluate(() => {
        const permission=document.querySelector('#b1-permission'); permission.hidden=false;
        permission.querySelector('#b1-why').textContent='Synthetic permission request: confirm this operation.';
        permission.querySelector('#b1-command').textContent=Array.from({length:18},(_,i)=>`synthetic command line ${i+1}`).join('\n');
        permission.querySelector('#b1-risk').textContent='Synthetic permission detail';
        const scroll=document.querySelector('#b1-conversation-scroll'); scroll.scrollTop=scroll.scrollHeight;
        const last=permission.getBoundingClientRect(),composer=document.querySelector('#b1-composer').getBoundingClientRect();
        return {gap:composer.top-last.bottom,permissionHeight:last.height};
      });
      assert(permissionGap.gap>=32&&permissionGap.gap<=48,
        `the permission card must end 32–48px above the composer: ${JSON.stringify(permissionGap)}`);
      for(const viewport of [{width:1366,height:768},{width:760,height:600},{width:760,height:480}]){
        await page.setViewportSize(viewport); await page.waitForTimeout(80);
        const resizedGap=await measureEndGap();
        assert(resizedGap.gap>=32&&resizedGap.gap<=48,
          `the 32–48px gap must survive viewport resize at ${viewport.width}x${viewport.height}: ${JSON.stringify(resizedGap)}`);
        assert(resizedGap.composerWrapBottom<=resizedGap.viewportHeight,
          `the composer must remain visible at ${viewport.width}x${viewport.height}: ${JSON.stringify(resizedGap)}`);
      }
    }
    await browser.close();
  }
  if (!baseline) {
    const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH || await bin.executablePath(), args:bin ? bin.args : [], headless:true});
    const page = await browser.newPage(); let snapshots=0, events=0, sends=0;
    await page.route('**/api/b1', async route => {
      const req = route.request().postDataJSON(); let data;
      if (req.action === 'snapshot') {
        snapshots++;
        data={ok:true,cursor:snapshots===1?0:1201,state:{session_id:'s',messages:[{role:'user',content:'synthetic request'}],sessions:[]},
          active:{session_id:'s',request_id:'r',answer:snapshots===1?'start':'recovered complete',reasoning:''},terminal:null};
      } else if (req.action === 'dictionary_status') data={ok:true,dictionary:{installed:false,enabled:false}};
      else if (req.action === 'blender_status') data={ok:true,blender:{busy:false,component_installed:true}};
      else if (req.action === 'events') {
        events++;
        if (events===1) data={ok:true,cursor:1,events:[{type:'assistant_delta',text:' before'}]};
        else if (events===2) data={ok:false,error:{code:'events_expired',message:'expired'}};
        else data={ok:true,cursor:1202,events:events===3?[{type:'assistant_delta',text:' after'}]:[]};
      } else if (req.action === 'send') { sends++; throw new Error('Unexpected send'); }
      else throw new Error('Unexpected request '+req.action);
      await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(data)});
    });
    await page.goto(process.env.B1_TEST_URL+'/desktop/',{waitUntil:'domcontentloaded'});
    await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-history')?.textContent.includes('recovered complete after'),null,{timeout:10000});
    const answer=await page.locator('#b1-history .assistant .message-text').innerText();
    assert.equal(answer.trim(),'recovered complete after'); assert.equal(snapshots,2); assert.equal(sends,0);
    console.log('events_expired recovery via one snapshot without resend: OK');
    await browser.close();
  }
  if (!baseline) {
    const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH || await bin.executablePath(), args:bin ? bin.args : [], headless:true});
    const page = await browser.newPage({viewport:{width:1280,height:720}});
    const sessions = [{id:'s1',preview:'synthetic session one'}, {id:'s2',preview:'synthetic session two'}];
    const messagesFor = id => Array.from({length:300}, (_,i) => ({
      role:i % 2 ? 'assistant' : 'user', content:`${id} message ${i} · ${'scroll fixture '.repeat(8)}`,
    }));
    let selected = 's1';
    await page.route('**/api/b1', async route => {
      const req = route.request().postDataJSON(); let data;
      if (req.action === 'snapshot') {
        data={ok:true,cursor:0,state:{session_id:selected,messages:messagesFor(selected),sessions},active:null,terminal:null};
      } else if (req.action === 'watch') {
        data={ok:true,session_id:selected,cursor:0,active:null};
      } else if (req.action === 'select') {
        selected=req.session_id;
        data={ok:true,state:{session_id:selected,messages:messagesFor(selected),sessions,interaction_mode:'Chat'}};
      } else if (req.action === 'dictionary_status') data={ok:true,dictionary:{installed:false,enabled:false}};
      else if (req.action === 'blender_status') data={ok:true,blender:{busy:false,component_installed:true}};
      else throw new Error('Unexpected session-scroll API '+req.action);
      await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(data)});
    });
    await page.goto(process.env.B1_TEST_URL+'/desktop/',{waitUntil:'domcontentloaded'});
    await waitForCspCompatibleFunction(page, () => document.querySelectorAll('#b1-history > .message').length === 300,null,{timeout:10000});
    await page.evaluate(() => { document.querySelector('#b1-conversation-scroll').scrollTop=0; });
    await waitForCspCompatibleFunction(page, () => JSON.parse(sessionStorage.getItem('b1-chat-scroll-v1') || '{}').s1?.top === 0);
    await page.locator('#b1-sessions [data-b1-session="s2"]').click();
    await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-history')?.dataset.session === 's2',null,{timeout:10000});
    await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-sessions [data-b1-session="s2"]')?.getAttribute('aria-current') === 'true',null,{timeout:10000});
    let position=await page.evaluate(() => {
      const scroll=document.querySelector('#b1-conversation-scroll');
      return {top:scroll.scrollTop,height:scroll.scrollHeight,client:scroll.clientHeight};
    });
    assert(position.height > position.client);
    assert(position.height-position.top-position.client < 2,
      'a chat without a saved position must open at the latest message');
    await page.evaluate(() => { document.querySelector('#b1-conversation-scroll').scrollTop=0; });
    await waitForCspCompatibleFunction(page, () => JSON.parse(sessionStorage.getItem('b1-chat-scroll-v1') || '{}').s2?.top === 0);
    await page.locator('#b1-sessions [data-b1-session="s1"]').click();
    await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-history')?.dataset.session === 's1',null,{timeout:10000});
    position=await page.evaluate(() => {
      const scroll=document.querySelector('#b1-conversation-scroll');
      return {top:scroll.scrollTop,height:scroll.scrollHeight,client:scroll.clientHeight};
    });
    assert.equal(position.top,0,'switching chats restores a saved reading position');
    await page.evaluate(() => { const scroll=document.querySelector('#b1-conversation-scroll'); scroll.scrollTop=scroll.scrollHeight; });
    await waitForCspCompatibleFunction(page, () => JSON.parse(sessionStorage.getItem('b1-chat-scroll-v1') || '{}').s1?.atBottom === true);
    await page.locator('#b1-sessions [data-b1-session="s2"]').click();
    await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-history')?.dataset.session === 's2',null,{timeout:10000});
    position=await page.evaluate(() => {
      const scroll=document.querySelector('#b1-conversation-scroll');
      return {top:scroll.scrollTop,height:scroll.scrollHeight,client:scroll.clientHeight};
    });
    assert.equal(position.top,0,'each chat keeps its own saved position');
    await page.evaluate(() => { const scroll=document.querySelector('#b1-conversation-scroll'); scroll.scrollTop=scroll.scrollHeight; });
    await waitForCspCompatibleFunction(page, () => JSON.parse(sessionStorage.getItem('b1-chat-scroll-v1') || '{}').s2?.atBottom === true);
    await page.locator('#b1-sessions [data-b1-session="s1"]').click();
    await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-history')?.dataset.session === 's1',null,{timeout:10000});
    position=await page.evaluate(() => {
      const scroll=document.querySelector('#b1-conversation-scroll');
      return {top:scroll.scrollTop,height:scroll.scrollHeight,client:scroll.clientHeight};
    });
    assert(position.height-position.top-position.client < 2,
      'a chat pinned at the end returns to its own end after switching');
    console.log('session switching preserves the reader’s top/end position: OK');
    await browser.close();
  }
})().catch(e=>{console.error(e);process.exit(1);});
