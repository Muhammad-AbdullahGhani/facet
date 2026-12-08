// Walks through every view of the app and the landing page in real Chrome, on a desktop and a phone, and saves
// screenshots. The pictures for the landing page come from tools/shots.mjs.
// Needs the server: python -m facet serve. Usage: node tools/ui_check.mjs <outDir>
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '..');
const require = createRequire(path.resolve(root, '../poster-app/web/package.json'));
const { chromium, devices } = require('playwright-core');
const out = process.argv[2] || 'shots';
const U = process.env.FACET_URL || 'http://127.0.0.1:8097';
mkdirSync(out, { recursive: true });

const b = await chromium.launch({ channel: 'chrome', args: ['--use-angle=d3d11', '--enable-gpu', '--ignore-gpu-blocklist'] });
let bad = 0;
const ok = (n, v, i = '') => { if (!v) bad++; console.log(v ? 'ok  ' : 'FAIL', n, i); };

for (const [name, o] of [['d', { viewport: { width: 1440, height: 900 } }], ['p', (({ defaultBrowserType, ...d }) => d)(devices['Pixel 7'])]]) {
  const c = await b.newContext({ ...o, colorScheme: 'dark' });
  const p = await c.newPage();
  const errs = [];
  p.on('pageerror', (e) => errs.push(e.message));
  p.on('console', (m) => m.type() === 'error' && !/favicon|404/.test(m.text()) && errs.push(m.text()));
  p.setDefaultTimeout(90000);
  const shot = (n, opt = {}) => p.screenshot({ path: `${out}/${name}-${n}.png`, ...opt });
  const results = async () => { await p.waitForSelector('#results .res[data-id]'); await p.waitForTimeout(900); };
  const search = async (q, mode = 'search') => {
    await p.click(`.mode [data-mode=${mode}]`);
    await p.fill('#q', q);
    await p.click('#go');
    await results();
  };

  // search
  await p.goto(`${U}/app`);
  await p.waitForFunction(() => window.__facet?.status?.counts?.pieces > 0);
  await p.waitForSelector('#examples .ex');
  await p.waitForTimeout(800);
  await shot('1start');
  await search('astronaut working outside the station');
  const first = await p.$$eval('#results > .res', (els) => els.slice(0, 6).map((e) => e.querySelector('.tag')?.textContent));
  console.log('   top kinds:', first.join(', '));
  ok(`${name} words find photos`, first.slice(0, 3).some((k) => /Photo|Video/.test(k)));
  await shot('2results');

  await search('a storm with a clear eye, seen from orbit');

  // a photo as the query
  await p.fill('#q', '');
  await p.setInputFiles('#img-in', path.join(root, 'eval/query-images/most-detailed-image-of-the-crab-nebula-pia03606.jpg'));
  await results();
  ok(`${name} photo query shows the photo`, await p.isVisible('.att img'));
  const photoKinds = await p.$$eval('#results .across .res', (els) => els.map((e) => `${e.querySelector('.tag')?.textContent} ${e.querySelector('.res-name')?.textContent}`));
  console.log('   photo query, best of each kind:', photoKinds.join(', '));
  ok(`${name} photo finds words too`, photoKinds.some((k) => /Document|Recording/.test(k)));
  await shot('3photo');
  await p.click('#attach [data-x=image]');

  // a spoken question
  await p.setInputFiles('#voice-in', path.join(root, 'tools/demo-question.wav'));
  await results();
  const heard = await p.textContent('#understood');
  console.log('   heard:', heard.slice(0, 90));
  ok(`${name} voice is transcribed`, /mars/i.test(heard));
  const firstVoice = await p.evaluate(() => [...document.querySelectorAll('#results .res')].find((e) => e.querySelector('.res-rank')?.textContent === '#1')?.querySelector('.tag')?.textContent);
  ok(`${name} voice finds a recording first`, /Recording/.test(firstVoice), firstVoice);
  // the play button starts the recording at the moment that matched
  const at = Number(await p.getAttribute('#results [data-play]', 'data-at'));
  await p.click('#results [data-play]');
  await p.waitForFunction(() => !document.getElementById('player').paused, null, { timeout: 15000 }).catch(() => {});
  const played = await p.evaluate(() => ({ paused: document.getElementById('player').paused, t: document.getElementById('player').currentTime }));
  ok(`${name} play starts at the matched moment`, !played.paused && Math.abs(played.t - at) < 3, `at ${at}s, playing at ${played.t.toFixed(1)}s`);
  await p.evaluate(() => document.getElementById('player').pause());
  await shot('4voice');
  await p.click('#attach [data-x=voice]');

  // ask
  await search('Why is getting to Mars so hard?', 'ask');
  await p.waitForSelector('#answer .ans-body');
  const ans = await p.textContent('#answer');
  ok(`${name} local answer quotes with sources`, /\[|“/.test(ans) && (await p.$$('#answer .cite')).length > 0, ans.slice(0, 120));
  await shot('5ask');

  // details drawer
  await p.click('#answer .cite');
  await p.waitForSelector('#drawer.open .dr-body');
  await p.waitForTimeout(700);
  ok(`${name} drawer shows what Facet read`, (await p.$$('#drawer .piece')).length > 0);
  await shot('6drawer');
  await p.keyboard.press('Escape');

  // library
  await p.click(name === 'd' ? '.nav [data-view=library]' : '.tabbar [data-view=library]');
  await p.waitForSelector('#lib-grid .lib');
  await p.waitForTimeout(800);
  ok(`${name} library lists every file`, (await p.$$('#lib-grid .lib')).length >= 90);
  await shot('7library');
  await p.click('#lib-grid .lib:has(.lib-media.video)');
  await p.waitForSelector('#drawer .frames button');
  await p.waitForTimeout(600);
  const playerHeight = await p.evaluate(() => document.querySelector('#drawer video')?.getBoundingClientRect().height || 0);
  ok(`${name} video player is visible in the drawer`, playerHeight > 100, `${Math.round(playerHeight)}px`);
  await shot('8video');
  await p.keyboard.press('Escape');

  // map
  await p.click(name === 'd' ? '.nav [data-view=map]' : '.tabbar [data-view=map]');
  await p.waitForFunction(() => window.__map?.pts?.length > 0);
  await p.waitForTimeout(1500);
  await shot('9map');
  await p.click('[data-gap=joined]');
  await p.waitForTimeout(1600);
  await p.fill('#map-input', 'spacesuit');
  await p.press('#map-input', 'Enter');
  await p.waitForTimeout(1500);
  await shot('10map-query');

  // evaluation, privacy, setup
  await p.click(name === 'd' ? '.nav [data-view=eval]' : '.tabbar [data-view=eval]');
  await p.waitForSelector('table.ev');
  ok(`${name} evaluation table`, /Facet/.test(await p.textContent('table.ev')));
  await shot('11eval', { fullPage: name === 'd' });
  await p.click(name === 'd' ? '.nav [data-view=privacy]' : '.tabbar [data-view=privacy]');
  await p.waitForSelector('.pcard');
  await shot('12privacy');
  if (name === 'd') { await p.click('.nav [data-view=setup]'); await p.waitForSelector('.stp'); await shot('13setup'); }

  // light theme
  if (name === 'd') {
    await p.click('.nav [data-view=search]');
    await p.click('#theme');
    await search('wheels of a vehicle for the Moon');
    await shot('14light');
    await p.click('#theme');
  }
  ok(`${name} no sideways scroll in the app`, await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1 && innerWidth <= (visualViewport?.width || innerWidth) + 1));

  // landing page
  await p.goto(`${U}/`);
  await p.waitForTimeout(800);
  await p.evaluate(async () => { for (let y = 0; y < document.body.scrollHeight; y += 500) { scrollTo(0, y); await new Promise((r) => setTimeout(r, 120)); } scrollTo(0, 0); });
  await p.waitForTimeout(4000);
  ok(`${name} landing shows results`, /Facet/.test(await p.textContent('#res-chart')));
  // "Try it": every example shows its question and four results, and a recording clip plays
  const tabs = await p.$$('.try-tab');
  let shown = 0;
  for (const t of tabs) { await t.click(); await p.waitForTimeout(250); shown += (await p.$$('#try-stage .fc')).length === 4 ? 1 : 0; }
  ok(`${name} try-it shows every example`, tabs.length === 4 && shown === 4, `${shown}/${tabs.length}`);
  await tabs[1].click();
  await p.click('#try-stage .clip');
  await p.waitForTimeout(1200);
  ok(`${name} try-it plays the recording clip`, (await p.innerHTML('#try-stage .clip')).includes('pause'));
  await p.click('#try-stage .clip');
  await tabs[0].click();
  await shot('16try');
  await shot('15landing', { fullPage: true });
  ok(`${name} no sideways scroll on the landing page`, await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1 && innerWidth <= (visualViewport?.width || innerWidth) + 1));
  ok(`${name} no page errors`, !errs.length, errs.slice(0, 3).join(' | '));
  await c.close();
}
await b.close();
console.log(bad ? `${bad} checks failed` : 'all checks passed');
process.exit(bad ? 1 : 0);
