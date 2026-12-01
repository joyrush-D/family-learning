// Pure check of the --smoke-test-only native wait_surface probe (no App, window, browser, server or model): runs the
// task-dialog check from packaging/macos/Sources/main.swift verbatim against small fictional DOM states.
// revealTaskLink clears #task= right after it opens the task, so readiness is the open, visible #taskDialog whose #taskForm
// id field equals the declared task exactly; never the address hash alone, never a prefix. Run: node test_native_surface_ready.cjs
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');

const swift = fs.readFileSync(path.join(__dirname, 'packaging', 'macos', 'Sources', 'main.swift'), 'utf8');
const start = swift.indexOf('case "wait_surface":'), end = swift.indexOf('case "login_cookie_delay":', start);
assert.ok(start > 0 && end > start, 'wait_surface probe not found');
const probe = swift.slice(start, end);
const found = probe.match(/let taskDialogCheck = #"""\n([\s\S]*?)\n[ \t]*"""#/);
assert.ok(found, 'task-dialog check not found in wait_surface');
const body = found[1];

// Native side: same declared bound and 0.1 s yield; ready only on the exact 'ready' reply of the bounded page call; the
// address fragment is no longer read at all, and nothing matches by prefix or containment.
assert.match(probe, /let limit = step\["timeout"\] as\? Double \?\? 15/);
assert.match(probe, /while !ok, Date\(\)\.timeIntervalSince\(begin\) < limit \{ await sleep\(0\.1\); ok = await ready\(\) \}/);
assert.match(probe, /await page\(web, /);
assert.match(probe, /return dialog == "ready"/);
assert.doesNotMatch(probe, /[Ff]ragment|hasPrefix|hasSuffix|contains\(|removingPercentEncoding/);
// Read-only: no page functions, clicks, navigation, address or writes.
assert.doesNotMatch(body, /location|history|hash|openTask|click|showModal|fetch|\.value\s*=(?!=)|textContent\s*=(?!=)/);

function page({dialog = true, tag = 'DIALOG', open = true, display = 'block', visibility = 'visible', width = 720, height = 540,
               form = true, id = 'AGENT-12', error = '', hash = '', throws = false} = {}) {
  const field = {value: id}, errorLine = {textContent: error};
  const taskForm = form ? {elements: {namedItem: name => (name === 'id' ? field : null)}} : null;
  const taskDialog = dialog ? {tagName: tag, open, getBoundingClientRect: () => ({width, height}),
    querySelector: sel => (sel === 'form#taskForm' ? taskForm : sel === '#taskError' ? errorLine : null)} : null;
  return {
    location: {hash}, history: {},
    document: {getElementById(name) { if (throws) throw new Error('page gone'); return name === 'taskDialog' ? taskDialog : null; }},
    getComputedStyle: el => { assert.equal(el, taskDialog); return {display, visibility}; },
  };
}
const check = (task, state) => vm.runInNewContext('(function (task) {\n' + body + '\n})(' + JSON.stringify(task) + ')', page(state));

assert.equal(check('AGENT-12', {}), 'ready');
// Strict complete id: neither a prefix nor an extension of the declared task is the same task.
assert.equal(check('AGENT-1', {id: 'AGENT-12'}), 'other-task');
assert.equal(check('AGENT-12', {id: 'AGENT-1'}), 'other-task');
assert.equal(check('AGENT-12', {id: 'AGENT-12 '}), 'other-task');
assert.equal(check('AGENT-12', {id: 'agent-12'}), 'other-task');
assert.equal(check('AGENT-12', {id: ''}), 'other-task');
// Only the address still names the task: not ready.
assert.equal(check('AGENT-12', {dialog: false, hash: '#task=AGENT-12&do=check'}), 'no-dialog');
assert.equal(check('AGENT-12', {open: false, hash: '#task=AGENT-12&do=check'}), 'closed');
// Open but hidden, another element, no form field, the dialog's own error, a script error, or no declared task.
assert.equal(check('AGENT-12', {display: 'none'}), 'hidden');
assert.equal(check('AGENT-12', {visibility: 'hidden'}), 'hidden');
assert.equal(check('AGENT-12', {width: 0}), 'hidden');
assert.equal(check('AGENT-12', {tag: 'DIV'}), 'no-dialog');
assert.equal(check('AGENT-12', {form: false}), 'no-field');
assert.equal(check('AGENT-12', {error: '这次没有保存'}), 'error');
assert.match(check('AGENT-12', {throws: true}), /^error: /);
assert.equal(check('', {id: ''}), 'no-task');
console.log('native wait_surface task-dialog check: 16 cases ok');
