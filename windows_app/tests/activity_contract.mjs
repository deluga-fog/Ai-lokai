import assert from 'node:assert/strict';
import {
  activityElapsed, activityGroups, activityIconId, activityStatus,
  activityStatusLabel, redactActivityText,
} from '../frontend/services/activity.mjs';

assert.equal(activityIconId('run_command'), '#i-terminal');
assert.equal(activityIconId('read_file'), '#i-file-view');
assert.equal(activityIconId('write_file'), '#i-spark');
assert.equal(activityStatus(undefined), 'unknown', 'missing status is never a success marker');
assert.equal(activityStatus('done'), 'done');
assert.equal(activityStatus('blocked'), 'blocked');
assert.equal(activityStatus('stopped'), 'stopped');
assert.equal(activityStatus('error'), 'error');
assert.equal(activityStatusLabel('error'), 'Ошибка');
assert.equal(activityElapsed({elapsed:0.015}), '15 мс');
assert.equal(activityElapsed({elapsed:1.25}), '1.25 с');
assert.equal(activityElapsed({elapsed:-1}), '');

const groups = activityGroups([
  {id:'a',name:'write_file',status:'done',activity_segment:0},
  {id:'b',name:'write_file',status:'done',activity_segment:0},
  {id:'approval',name:'write_file',status:'running',approval_required:true,activity_segment:0},
  {id:'c',name:'write_file',status:'done',activity_segment:0},
  {id:'failed',name:'run_command',status:'error',activity_segment:0},
  {id:'stopped',name:'run_command',status:'stopped',activity_segment:0},
  {id:'d',name:'run_command',status:'done',activity_segment:0},
  {id:'confirmed',name:'run_command',status:'done',confirmed:true,activity_segment:0},
  {id:'e',name:'run_command',status:'done',activity_segment:1},
  {id:'running',name:'run_command',status:'running',activity_segment:1},
]);
assert.deepEqual(groups.map(group => [group.name, group.segment, group.groupable, group.items.length]), [
  ['write_file',0,true,2],
  ['write_file',0,false,1],
  ['write_file',0,true,1],
  ['run_command',0,false,1],
  ['run_command',0,false,1],
  ['run_command',0,true,1],
  ['run_command',0,false,1],
  ['run_command',1,true,1],
  ['run_command',1,false,1],
], 'grouping must break at approvals, errors, stopped work, and activity-segment boundaries');
assert.equal(activityGroups([{name:'read_file',result:'success'}])[0].items[0].status, undefined);

const raw = [
  '"api_key":"SYNTHETIC-ARG-SECRET"',
  JSON.stringify({content:'"api_key":"SYNTHETIC-ESCAPED-SECRET"'}),
  'password=SYNTHETIC-PASSWORD-SECRET',
  'Authorization: Bearer SYNTHETIC-BEARER-SECRET',
  '--api-key SYNTHETIC-CLI-SECRET',
  'sk-SYNTHETIC-KEY-SECRET-123456',
  'PRIVATE-KEY-SENTINEL',
].join('\n');
const safe = redactActivityText(raw);
for (const secret of [
  'SYNTHETIC-ARG-SECRET', 'SYNTHETIC-ESCAPED-SECRET', 'SYNTHETIC-PASSWORD-SECRET', 'SYNTHETIC-BEARER-SECRET',
  'SYNTHETIC-CLI-SECRET', 'SYNTHETIC-KEY-SECRET-123456',
]) assert.ok(!safe.includes(secret), `credential leaked from activity: ${secret}`);
assert.ok(safe.includes('[СКРЫТО]') || safe.includes('[СКРЫТЫЙ КЛЮЧ]'));
assert.ok(safe.includes('PRIVATE-KEY-SENTINEL'), 'ordinary non-secret context remains readable');
console.log('Desktop activity contract: statuses, safe grouping, SVG mapping and credential redaction OK');
