'use strict';

// Optional offline smoke test. Requires playwright-core on NODE_PATH and
// CHROME pointing at a locally installed Chromium executable. Pass an optional
// path to the built index.html to test the self-contained CSP bundle.
const assert = require('node:assert/strict');
const {readFile} = require('node:fs/promises');
const {resolve} = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright-core');

async function run() {
  const browser = await chromium.launch({executablePath:process.env.CHROME});
  try {
    const page = await browser.newPage({offline:true, timezoneId:'America/New_York'});
    const issues = [];
    page.on('request', r => { if (/^https?:/.test(r.url())) issues.push(r.url()); });
    page.on('pageerror', e => issues.push(e.message));
    page.on('console', m => { if (m.type() === 'error') issues.push(m.text()); });
    page.setDefaultTimeout(4500);
    const file = pathToFileURL(process.argv[2] ? resolve(process.argv[2]) : resolve(__dirname, '../index.html')).href;
    await page.goto(file);
    await page.waitForSelector('.item');
    const text = selector => page.locator(selector).innerText();
    const click = selector => page.locator(selector).click();
    const upload = (name, data, target = '#upload-data') => page.setInputFiles(target, {
      name, mimeType:'text/plain', buffer:Buffer.from(data)
    });
    const fit = async width => assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
    for (const width of [1440, 1024, 816, 680, 390, 320]) {
      await page.setViewportSize({width, height:860});
      await fit(width);
      assert.equal(await text('#before'), '15 / 20');
      assert.equal(await text('#after'), '9 / 20');
      assert.match(await text('#pair-note'), /#11 and #12/);
      await click('#compare-pair');
      assert.deepEqual(await page.locator('#pair-counts b').allTextContents(), ['15','15','15','12']);
      assert.equal(await page.locator('#pair-rows button').count(), 3);
      assert(await page.evaluate(() => {
        const d = document.getElementById('pair-panel');
        return d.clientWidth >= d.scrollWidth;
      }));
      await page.keyboard.press('Escape');
      await click('#matches');
      assert.equal(await page.locator('#records .record').count(), 4);
      await page.keyboard.press('Escape');
      await click('#open');
      assert(await page.evaluate(() => {
        const d = document.getElementById('settings');
        return d.clientWidth >= d.scrollWidth;
      }));
      await page.keyboard.press('Escape');
    }
    await click('#compare-pair');
    assert.equal(await page.inputValue('#pair-a'), '11');
    assert.equal(await page.inputValue('#pair-b'), '12');
    assert.match(await text('#pair-eval'), /6 → 4/);
    await click('#route-a');
    assert.deepEqual(await page.locator('#records strong').evaluateAll(items => items.map(item => item.textContent.split(' ')[0])), ['#11','#12','#26']);
    await page.keyboard.press('Escape');
    await click('#route-b');
    assert.match(await text('#records'), /#25/);
    await page.keyboard.press('Escape');
    await click('#pair-rows [data-row="13"]');
    assert.equal(await text('#routes-title'), 'Paths from row #13');
    await click('#all-affected');
    assert.equal(await page.locator('#records .record').count(), 3);
    assert.match(await text('#records'), /The driver left before we could sign/);
    await page.keyboard.press('Escape');
    await page.selectOption('#pair-a','1');
    await page.selectOption('#pair-b','7');
    assert.deepEqual(await page.locator('#pair-counts b').allTextContents(), ['15','9','11','5']);
    await page.selectOption('#suggested-pairs','0');
    await page.fill('#reason-a','Common instruction');
    await click('#apply-pair');
    assert.match(await text('#pair-error'), /#12/);
    assert.equal(await text('#done'), '0 of 6 reviewed');
    await page.fill('#reason-b','Standard form');
    await click('#apply-pair');
    assert.equal(await text('#done'), '2 of 6 reviewed');
    const pairDownload = page.waitForEvent('download');
    await click('#export');
    const pairLog = JSON.parse(await readFile(await (await pairDownload).path(), 'utf8'));
    assert.deepEqual(pairLog.choices, [
      {id:11, action:'ignore', reason:'Common instruction'},
      {id:12, action:'ignore', reason:'Standard form'}
    ]);
    await click('#pair-current');
    assert.equal(await page.inputValue('#reason-b'), 'Standard form');
    await page.keyboard.press('Escape');
    await page.reload();
    await page.waitForSelector('.item');
    const decide = async (choice, reason) => {
      await page.locator('.radios label').filter({hasText:choice}).click();
      await page.fill('#reason',reason);
      await click('#decision button');
    };
    await decide('Ignore', '');
    assert(await page.isVisible('#decision-error'));
    await decide('Ignore', 'Status template');
    assert.equal(await text('#state'), 'Ignored');
    await click('#compare-pair');
    assert.deepEqual(await page.locator('#pair-counts b').allTextContents(), ['9','9','9','6']);
    assert.match(await text('#other-ignores'), /1 other text/);
    await page.keyboard.press('Escape');
    await click('.item:nth-child(5)');
    assert.equal(await text('#reduction'), 'No change');
    await click('#paths');
    assert.match(await text('#records'), /#12/);
    await page.keyboard.press('Escape');
    await decide('Ignore', 'Auto response');
    await click('#next');
    assert.equal(await text('#after'), '6 / 20');
    await decide('Ignore', 'Generic instruction');
    assert.equal(await text('#done'), '3 of 6 reviewed');
    const download = page.waitForEvent('download');
    await click('#export');
    const log = await readFile(await (await download).path(), 'utf8');
    const parsed = JSON.parse(log);
    assert.deepEqual(parsed.choices.map(c => c.id), [1, 11, 12]);
    assert(!log.includes('Delivery status'));
    await page.reload();
    await page.waitForSelector('.item');
    await upload('review.json',log,'#review-file');
    await page.waitForFunction(() => document.getElementById('done').textContent === '3 of 6 reviewed');
    await upload('stale.json',log.replace(parsed.input_id, 'different'),'#review-file');
    await page.waitForFunction(() => document.getElementById('notice').textContent.includes('different data'));
    assert.equal(await text('#done'), '3 of 6 reviewed');
    await page.selectOption('#filter','ignore');
    assert.equal(await page.locator('.item').count(),3);
    await decide('Keep', 'Meaningful message');
    assert.equal(await page.locator('.item').count(),2);
    await page.reload();
    await page.waitForSelector('.item');
    await click('#open');
    await upload('bad.csv','x,x\n1,1\n');
    await page.waitForSelector('#setup-error');
    assert(await page.isDisabled('#run'));
    await upload('good.csv','when,team,utterance,tag\n2025-01-01,aa,"test, with comma",x\n2025-01-03,bb,"Test, with comma",y\n');
    await page.waitForSelector('#run:enabled');
    for (const [id,value] of [['time','when'],['text','utterance'],['group','team'],['label','tag']])
      await page.selectOption('#map-' + id,value);
    await page.fill('#cutoff', '2025-01-02');
    await click('#run');
    await page.waitForSelector('#settings',{state:'hidden'});
    assert.equal(await text('#after'),'0 / 1');
    assert.equal(await text('#excerpt'),'test, with comma');
    await click('#split');
    const hostile = '<img src=x onerror=alert(1)>';
    const rows = [
      {date:'2025-01-03', account:'A', text:hostile},
      {date:'2025-01-08', account:'B', text:hostile}
    ];
    await upload('different.jsonl',rows.map(r => JSON.stringify(r)).join('\n'));
    await page.waitForFunction(() => document.getElementById('pending').textContent.includes('different.jsonl'));
    await click('#run');
    await page.waitForSelector('#settings',{state:'hidden'});
    assert.equal(await text('#excerpt'),hostile);
    assert.equal(await page.locator('img').count(),0);
    await fit(320);
    await click('#open');
    await upload('empty.csv','date,account,text\n2025-05-01,A,first\n2025-05-05,A,last');
    await page.waitForFunction(() => document.getElementById('pending').textContent.includes('empty.csv'));
    await click('#run');
    await page.waitForSelector('#empty');
    assert.equal(await page.locator('.item').count(),0);
    assert.match(await text('#base-info'), /1 of 1 training/);
    assert(await page.isHidden('#compare-pair'));
    await click('#open');
    await upload('three.csv', 'date,account,text\n' + ['x', 'y', hostile].map(t => '2025-01-01,Pine,' + t + '\n2025-01-20,Fern,' + t).join('\n'));
    await page.waitForFunction(() => document.getElementById('pending').textContent.includes('three.csv'));
    await click('#run');
    await page.waitForSelector('#settings',{state:'hidden'});
    await click('#compare-pair');
    assert.equal(await text('#pair-gain'), 'No change');
    await click('#route-both');
    assert.equal(await page.locator('img').count(), 0);
    assert((await text('#records')).includes(hostile));
    await page.keyboard.press('Escape');
    await page.keyboard.press('Escape');
    await page.goto(file + '#pair');
    await page.reload();
    await page.waitForSelector('#pair-panel');
    assert.equal(await page.inputValue('#pair-a'), '11');
    assert.deepEqual(issues, []);
    console.log('Offline smoke test passed at six widths. No remote requests or browser errors.');
  } finally {
    await browser.close();
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
