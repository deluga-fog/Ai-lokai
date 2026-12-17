/* Synthetic browser benchmark. --baseline reads the reviewed pre-change controller. */
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const {chromium} = require('playwright-core');
const baseline = process.argv.includes('--baseline');
const bin = process.env.CHROMIUM_PATH ? null : require('@sparticuz/chromium');
(async () => {
  for (const count of [100, 500]) {
    const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH || await bin.executablePath(), args:bin ? bin.args : [], headless:true});
    const page = await browser.newPage({viewport:{width:1366,height:768}});
    let snapshots = 0, eventCalls = 0;
    const messages = Array.from({length:300}, (_,i) => ({role:i%2?'assistant':'user', content:i===1?'# Synthetic heading\n\n```python\nprint(42)\n```':`synthetic message ${i}`}));
    const sessions = Array.from({length:count},(_,i)=>({id:`id${i}`,preview:`synthetic ${i}`}));
    await page.route('**/api/b1', async route => {
      const req = route.request().postDataJSON();
      let data;
      if (req.action === 'snapshot') {
        snapshots++;
        data={ok:true,cursor:0,state:{session_id:'id0',messages,sessions},
          active:{session_id:'id0',request_id:'request',answer:'stream start'+(baseline?' chunk'.repeat(snapshots):''),reasoning:'thought'},terminal:null};
      } else if (req.action === 'events') {
        eventCalls++;
        data={ok:true,cursor:eventCalls,events:eventCalls <= 8?[{type:'assistant_delta',text:' chunk',session_id:'id0',request_id:'request'}]:[]};
      } else if (req.action === 'watch') data={ok:true,session_id:'id0',cursor:eventCalls,active:{session_id:'id0',request_id:'request'}};
      else throw new Error('Unexpected API '+req.action);
      await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(data)});
    });
    if (baseline) {
      const old=execFileSync('git',['show','342f4ad:windows_app/frontend/services/desktop-live.js'],{encoding:'utf8'});
      await page.route('**/desktop/services/desktop-live.js', route => route.fulfill({status:200,contentType:'application/javascript',body:old}));
    }
    await page.goto(process.env.B1_TEST_URL+'/desktop/',{waitUntil:'domcontentloaded'});
    await page.waitForFunction(() => document.querySelectorAll('#b1-history > .message').length === 301, null,{timeout:10000});
    await page.evaluate(() => {
      const history=document.querySelector('#b1-history'); history.scrollTop=0;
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
    await page.waitForFunction(() => (document.querySelector('#b1-history').lastElementChild?.textContent.match(/chunk/g)||[]).length >= 5, null,{timeout:12000});
    const result=await page.evaluate(()=>({ ...window.measure, elapsedMs: Math.round(performance.now()-window.measure.start),
      sameMessage:window.beforeMessage===document.querySelector('#b1-history').children[0],
      sameSession:window.beforeSession===document.querySelector('#b1-sessions').children[0],
      selectionPreserved:window.beforeMessage.contains(window.getSelection().anchorNode),
      thoughtOpen:document.querySelector('#b1-thought').open,
      scrollTop:document.querySelector('#b1-history').scrollTop,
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
      await page.waitForFunction(() => (document.querySelector('#b1-history').lastElementChild?.textContent.match(/chunk/g)||[]).length >= 8,null,{timeout:5000});
      await page.evaluate(() => {
        const text=document.querySelector('#b1-thought pre').firstChild;
        const range=document.createRange(); range.setStart(text,0); range.setEnd(text,3);
        const selection=window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
      });
      await page.waitForTimeout(500);
      assert(await page.evaluate(() => document.querySelector('#b1-thought pre').contains(window.getSelection().anchorNode)), 'reasoning selection must survive polling');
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
      } else if (req.action === 'events') {
        events++;
        if (events===1) data={ok:true,cursor:1,events:[{type:'assistant_delta',text:' before'}]};
        else if (events===2) data={ok:false,error:{code:'events_expired',message:'expired'}};
        else data={ok:true,cursor:1202,events:events===3?[{type:'assistant_delta',text:' after'}]:[]};
      } else if (req.action === 'send') { sends++; throw new Error('Unexpected send'); }
      else throw new Error('Unexpected request '+req.action);
      await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(data)});
    });
    await page.goto(process.env.B1_TEST_URL+'/desktop/',{waitUntil:'domcontentloaded'});
    await page.waitForFunction(() => document.querySelector('#b1-history')?.textContent.includes('recovered complete after'),null,{timeout:10000});
    const answer=await page.locator('#b1-history .assistant .message-text').innerText();
    assert.equal(answer.trim(),'recovered complete after'); assert.equal(snapshots,2); assert.equal(sends,0);
    console.log('events_expired recovery via one snapshot without resend: OK');
    await browser.close();
  }
})().catch(e=>{console.error(e);process.exit(1);});
