// Records a short walk through the real app for the landing page: Chrome's screencast frames go to
// facet/web/shots/rec/, then tools/to_mp4.py turns them into demo.mp4. Needs the server running.
// Usage: node tools/demo_video.mjs
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(path.resolve(root, '../poster-app/web/package.json'));
const { chromium } = require('playwright-core');
const U = process.env.FACET_URL || 'http://127.0.0.1:8097';
const OUT = path.join(root, 'facet', 'web', 'shots');
const TMP = path.join(OUT, 'rec');
rmSync(TMP, { recursive: true, force: true });
mkdirSync(TMP, { recursive: true });

const size = { width: 1280, height: 800 };
const b = await chromium.launch({ channel: 'chrome', args: ['--use-angle=d3d11', '--enable-gpu', '--ignore-gpu-blocklist'] });
// warm up first so the recording does not show the models loading
const warm = await (await b.newContext({ viewport: size })).newPage();
await warm.goto(`${U}/app?q=warm+up`);
await warm.waitForSelector('#results .res[data-id]', { timeout: 120000 });
await warm.context().close();

const c = await b.newContext({ viewport: size, colorScheme: 'dark' });
const p = await c.newPage();
p.setDefaultTimeout(90000);
const cdp = await c.newCDPSession(p);
const frames = [];
cdp.on('Page.screencastFrame', async ({ data, metadata, sessionId }) => {
  const name = `f${String(frames.length).padStart(5, '0')}.jpg`;
  writeFileSync(path.join(TMP, name), Buffer.from(data, 'base64'));
  frames.push({ name, t: metadata.timestamp });
  await cdp.send('Page.screencastFrameAck', { sessionId }).catch(() => {});
});
await cdp.send('Page.startScreencast', { format: 'jpeg', quality: 88, maxWidth: size.width, maxHeight: size.height });
await p.goto(`${U}/app`);
await p.evaluate(() => localStorage.setItem('facet-theme', 'dark'));
await p.waitForSelector('#examples .ex');
await p.waitForTimeout(1200);
const settle = async (ms = 2200) => { await p.waitForSelector('#results .res[data-id]'); await p.waitForTimeout(ms); };

// 1. words find pictures
await p.click('#q');
await p.keyboard.type('a storm with a clear eye, seen from orbit', { delay: 45 });
await p.waitForTimeout(300);
await p.click('#go');
await settle(2600);
await p.mouse.wheel(0, 380); await p.waitForTimeout(1400); await p.mouse.wheel(0, -380); await p.waitForTimeout(600);

// 2. a photo finds the report
await p.fill('#q', '');
await p.setInputFiles('#img-in', path.join(root, 'eval/query-images/most-detailed-image-of-the-crab-nebula-pia03606.jpg'));
await settle(3000);
await p.click('#results .across .res[data-id] >> nth=-1');
await p.waitForSelector('#drawer.open .dr-body');
await p.waitForTimeout(2600);
await p.keyboard.press('Escape');
await p.click('#attach [data-x=image]');
await p.waitForTimeout(500);

// 3. a spoken question, answered with quotes
await p.click('.mode [data-mode=ask]');
await p.setInputFiles('#voice-in', path.join(root, 'tools/demo-question.wav'));
await p.waitForSelector('#answer .ans-body');
await p.waitForTimeout(3800);
await p.click('#answer .cite');
await p.waitForSelector('#drawer.open .piece.hit');
await p.waitForTimeout(3000);
await p.keyboard.press('Escape');
await p.click('#attach [data-x=voice]');

// 4. the shared space
await p.click('.nav [data-view=map]');
await p.waitForFunction(() => window.__map?.pts?.length > 0);
await p.waitForTimeout(2200);
await p.click('[data-gap=joined]');
await p.waitForTimeout(1800);
await p.click('#map-input');
await p.keyboard.type('spacesuit', { delay: 60 });
await p.press('#map-input', 'Enter');
await p.waitForTimeout(3400);
await cdp.send('Page.stopScreencast');
await c.close();
await b.close();
writeFileSync(path.join(TMP, 'frames.json'), JSON.stringify(frames));
console.log(`${frames.length} frames over ${(frames.at(-1).t - frames[0].t).toFixed(1)} s in ${TMP}`);
