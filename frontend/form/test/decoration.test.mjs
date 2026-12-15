import test from 'node:test';
import assert from 'node:assert/strict';
import {mountForm} from '../src/app.mjs';
import {validateSnapshot} from '../src/client.mjs';
import {state, reply, response} from './fixtures.mjs';
import {all, environment} from './fake-dom.mjs';

test('unbound decorations show plain text, have no editor, and respect visibility', async () => {
  const note = {name: 'Note', kind: 'decoration', title: '<b>Choose a date</b>',
    visible: true, enabled: true, readOnly: true};
  const hidden = {...note, name: 'Hidden', title: '', visible: false};
  const snapshot = state(0, {items: [note, hidden]});
  assert.throws(() => validateSnapshot(state(0, {items: [{...note, readOnly: false}]})));
  assert.throws(() => validateSnapshot(state(0, {items: [{...note, value: null}]})));
  const env = environment(async (_, settings) => response(reply(JSON.parse(settings.body), snapshot)));
  const app = mountForm(env, env.document.root);
  await app.ready;
  const notes = all(env.document.root).filter(node => node.className === 'form-decoration');
  assert.deepEqual(notes.map(node => [node.textContent, node.hidden]),
    [['<b>Choose a date</b>', false], ['', true]]);
  assert.ok(notes.every(node => node.children.length === 0));
});
