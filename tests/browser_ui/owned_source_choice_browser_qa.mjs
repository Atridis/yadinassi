// Opt-in: npm ci --prefix tests/browser_ui; npx --prefix tests/browser_ui playwright install chromium
// Run from the repository root: node tests/browser_ui/owned_source_choice_browser_qa.mjs
import assert from 'node:assert/strict';
import {spawn, execFileSync} from 'node:child_process';
import {mkdtemp, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {once} from 'node:events';
import {chromium} from 'playwright';
import {allowedRequest, launchOutputReader, redact} from './support.mjs';

const repo = fileURLToPath(new URL('../../', import.meta.url));
const fixture = await mkdtemp(path.join(tmpdir(), 'yad-owned-choice-'));
const env = {...process.env, PYTHONPATH: [repo, path.join(repo, 'tests')].join(path.delimiter)};
let host, browser, url;
try {
  execFileSync('python', ['-c', `
from pathlib import Path
import sys
from test_source_workspace import owned_choice_files

mapping = owned_choice_files(
    'If Parameters.CancelOnClose Then NotifyChoice(Undefined); EndIf;')
module = 'CommonForms/Main/Ext/Form/Module.bsl'
mapping[module] = mapping[module].replace(
    b'"Picked", Date(2026,12,13)',
    b'"Picked,CancelOnClose", Date(2026,12,13), Greeting <> "original choice cancel"')
for name, data in mapping.items():
    file = Path(sys.argv[1]) / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(data)
`, fixture], {cwd: repo, env, timeout: 15000});

  host = spawn('python', ['-u', '-m', 'yadinassi', '--ui', '--configuration-source',
    fixture, '--run-startup', '--source-workspace'], {cwd: repo, env, stdio: ['ignore', 'pipe', 'ignore']});
  url = await new Promise((resolve, reject) => {
    const parse = launchOutputReader();
    const timer = setTimeout(() => reject(Error('Workspace did not start')), 15000);
    host.once('error', reject);
    host.once('exit', () => reject(Error('Workspace exited before launch')));
    host.stdout.on('data', chunk => {
      try {
        const result = parse(chunk);
        if (result) { clearTimeout(timer); resolve(result); }
      } catch (error) { reject(error); }
    });
    host.stdout.once('close', () => clearTimeout(timer));
  });
  browser = await chromium.launch({
    headless: true, chromiumSandbox: true, executablePath: process.env.CHROMIUM_EXECUTABLE,
  });
  const context = await browser.newContext({acceptDownloads: false, serviceWorkers: 'block'});
  await context.route('**/*', route => allowedRequest(route.request().url(), url.origin)
    ? route.continue() : route.abort());
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const errors = [], requests = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => {
    if (new URL(request.url()).pathname !== '/rpc' || !request.postData()) return;
    const call = request.postDataJSON();
    if (call.method !== 'workspace.form') return;
    const {generation, request: form} = call.params;
    requests.push({generation, method: form.method, event: form.params?.event});
  });
  await page.goto(url.href);
  const tabs = page.getByRole('navigation', {name: 'Открытые формы'});
  const owners = tabs.getByRole('button', {name: 'CommonForm.Main', exact: true});
  const child = tabs.getByRole('button', {name: 'CommonForm.Details', exact: true});
  const greeting = page.getByRole('textbox', {name: 'GreetingLabel', exact: true});
  const run = page.getByRole('button', {name: 'Run', exact: true});
  const close = page.getByRole('button', {name: 'Close form', exact: true});

  async function waitGreeting(value) {
    await page.waitForFunction(value => [...document.querySelectorAll('input[aria-label=GreetingLabel]')]
      .some(input => input.getClientRects().length && input.value === value), value);
    assert.equal(await greeting.inputValue(), value);
  }
  async function switchOwner(index, value) {
    await owners.nth(index).click();
    await owners.nth(index).and(page.locator('[aria-current="page"]')).waitFor();
    await waitGreeting(value);
    assert.equal(await owners.nth(index).getAttribute('aria-current'), 'page');
  }

  await waitGreeting('original'); // mount owner #2 before choosing from owner #1
  assert.equal(await owners.count(), 2);
  assert.equal(await owners.nth(1).getAttribute('aria-current'), 'page');
  await switchOwner(0, 'original');

  for (const [button, event, value] of [
    [run, 'command', 'original choice'],
    [close, 'close', 'original choice cancel'],
    [close, 'close', 'original choice cancel'], // plain close sends no choice
  ]) {
    await run.click();
    await child.waitFor();
    const start = requests.length;
    await button.click();
    await child.waitFor({state: 'detached'});
    await waitGreeting(value);
    assert.equal(await owners.nth(0).getAttribute('aria-current'), 'page');
    const emitted = requests.slice(start);
    assert.equal(emitted.filter(r => r.method === 'form.event' && r.event === event).length, 1);
    assert.deepEqual(emitted.filter(r => r.method === 'form.snapshot').map(r => r.generation), [1]);
    await switchOwner(1, 'original');
    await switchOwner(0, value); // no choice replay after remount/reselect
  }
  assert.deepEqual(errors, []);
  console.log('PASS: owned Date, explicit cancellation and plain close in Chromium ' + browser.version());
} catch (error) {
  console.error(redact(error.stack, [url?.hash.slice('#session='.length)]));
  process.exitCode = 1;
} finally {
  try {
    await browser?.close();
    if (host?.pid && host.exitCode === null && host.signalCode === null) {
      const exited = once(host, 'exit');
      host.kill('SIGKILL');
      await exited;
    }
  } finally {
    await rm(fixture, {recursive: true, force: true});
  }
}
