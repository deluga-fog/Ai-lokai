const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../web/static/app.js'), 'utf8');
const wanted = [
  'function validSeconds(', 'function toolDuration(', 'function activityCategory(',
  'function activityGroupTitle(', 'function activityToolTitle(', 'function activityToolInput(',
  'function activityToolOutput(', 'function activityToolFailed(', 'function activitySummary(',
  'function makeActivityPanel(', 'function makeActivityTool(',
];
const definitions = source.split('\n').filter(line => wanted.some(prefix => line.startsWith(prefix)));
assert.equal(definitions.length, wanted.length, 'expected every relevant single-line activity helper');

class FakeClassList {
  constructor(owner) { this.owner=owner; }
  add(name) {
    const classes=new Set(String(this.owner.className||'').split(/\s+/).filter(Boolean));
    classes.add(name); this.owner.className=[...classes].join(' ');
  }
}
class FakeElement {
  constructor(tag) {
    this.tagName=tag; this.children=[]; this.dataset={}; this.attributes={};
    this.className=''; this.classList=new FakeClassList(this); this.textContent=''; this.open=false;
  }
  append(...nodes) { this.children.push(...nodes); }
  setAttribute(name,value) { this.attributes[name]=String(value); }
  querySelector(selector) {
    const wantedClass=selector.startsWith('.')?selector.slice(1):'';
    const visit=node => {
      if (String(node.className||'').split(/\s+/).includes(wantedClass)) return node;
      for (const child of node.children||[]) { const found=visit(child); if (found) return found; }
      return null;
    };
    return visit(this);
  }
}
const context={document:{createElement:tag=>new FakeElement(tag)},Object,Math,String,Number,Set};
vm.runInNewContext(definitions.join('\n'),context);

const item={id:'legacy-call',name:'run_agent',args:{task:'old task'},status:'owner-cancelled',
  archived:true,result:'ИСТОРИЧЕСКИЙ РЕЗУЛЬТАТ (не возобновляется) · делегирование отменено владельцем. old output'};
const rendered=context.makeActivityTool(item,{},true);
const summary=rendered.children[0];
assert.equal(context.activityCategory(item),'archive');
assert.equal(context.activityGroupTitle('archive',1),'Архивные вызовы · отменено: 1');
assert.equal(context.activityToolTitle(item),'Архивный вызов субагента · не возобновляется');
assert.ok(summary.className.includes('activity-summary'));
assert.equal(summary.querySelector('.activity-title').textContent,'Архивный вызов субагента · не возобновляется');
assert.equal(summary.querySelector('.activity-icon').textContent,'↳');
assert.equal(summary.querySelector('.activity-meta').textContent.startsWith('⏹'),true);
assert.ok(summary.querySelector('.activity-meta').className.includes('cancelled'));
const panels=rendered.children[1].children;
assert.equal(panels[0].children[0].children[0].textContent,'АРХИВНАЯ ЗАДАЧА');
assert.equal(panels[0].children[1].textContent,'old task');
assert.equal(panels[1].children[0].children[0].textContent,'АРХИВНЫЙ РЕЗУЛЬТАТ');
assert.match(panels[1].children[1].textContent,/ИСТОРИЧЕСКИЙ РЕЗУЛЬТАТ \(не возобновляется\)/);
console.log('Legacy Web archive activity rendering: cancelled status, archived labels and read-only result OK');
