// Optional offline browser check. Build a fresh index from synthetic headers only.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {mkdir, mkdtemp, rm, writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const {chromium} = createRequire(import.meta.url)('playwright');
const script = fileURLToPath(new URL('./catalog.py', import.meta.url));
const root = await mkdtemp(join(tmpdir(), 'catalog-test-'));
let browser;
try {
  const names = ['Blue Sky', 'Blue  Sky', 'Straße', 'STRASSE', '花园'];
  for (const [i, name] of names.entries()) {
    const folder = join(root, 'demo-' + i);
    await mkdir(folder);
    await writeFile(join(folder, 'SKILL.md'), '---\nname: ' + name + '\n---\n');
  }
  const output = join(root, 'demo.html');
  execFileSync(process.env.PYTHON || 'python3', [script, root, '--within-roots', '-o', output]);
  browser = await chromium.launch({executablePath:process.env.TEST_CHROMIUM || undefined});
  const page = await browser.newPage({offline:true, viewport:{width:320, height:690}});
  page.setDefaultTimeout(4000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(pathToFileURL(output).href);
  const query = page.locator('#q');
  const repeat = page.locator('#repeat');
  const rows = page.locator('li:visible > span');

  await query.fill('ＳＫＹ   blue');
  await repeat.check();
  assert.deepEqual((await rows.allInnerTexts()).sort(), names.slice(0, 2).sort());
  await query.fill('strasse');
  assert.equal(await rows.count(), 2);
  await query.fill('花园');
  assert.equal(await rows.count(), 0);
  assert.match(await page.locator('#total').textContent(), /有 1 项符合关键词/);
  for (const ime of [{isComposing:true}, {keyCode:229}]) {
    await query.evaluate((input, options) => {
      input.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true, ...options}));
    }, ime);
    assert.equal(await query.inputValue(), '花园');
    assert.ok(await repeat.isChecked());
  }
  await repeat.press('Escape');
  assert.equal(await query.inputValue(), '');
  assert.equal(await repeat.isChecked(), false);
  assert.equal(await rows.count(), names.length);

  const erase = async () => {
    await query.evaluate(input => input.select());
    await query.press('Backspace');
    assert.equal(await query.inputValue(), '');
  };
  await query.pressSequentially('draft');
  await erase();
  await query.press('ControlOrMeta+z');
  assert.equal(await query.inputValue(), 'draft');
  await erase();
  await page.locator('#reset').click();
  await page.keyboard.press('ControlOrMeta+z');
  assert.equal(await query.inputValue(), '');
  assert.ok(await query.evaluate(input => document.activeElement === input));
  await query.fill('花园');
  assert.deepEqual(await rows.allTextContents(), ['花园']);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  assert.deepEqual(errors, []);
  console.log('Offline search, spacing, input method and reset passed');
} finally {
  try { await browser?.close(); }
  finally { await rm(root, {recursive:true, force:true}); }
}
