// Takes the pictures the landing page uses, from the real app with the demo library. Needs the server running.
// Usage: node tools/shots.mjs
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(path.resolve(root, '../poster-app/web/package.json'));
const { chromium } = require('playwright-core');
const U = process.env.FACET_URL || 'http://127.0.0.1:8097';
const OUT = path.join(root, 'facet', 'web', 'shots');
mkdirSync(OUT, { recursive: true });
const b = await chromium.launch({ channel: 'chrome', args: ['--use-angle=d3d11', '--enable-gpu', '--ignore-gpu-blocklist'] });

async function page(width, height, scale) {
  const c = await b.newContext({ viewport: { width, height }, deviceScaleFactor: scale, colorScheme: 'dark' });
  const p = await c.newPage();
  p.setDefaultTimeout(90000);
  await p.goto(`${U}/app`);
  await p.evaluate(() => localStorage.setItem('facet-theme', 'dark'));
  await p.waitForFunction(() => window.__facet?.status?.counts?.pieces > 0);
  return p;
}
const settle = async (p) => { await p.waitForSelector('#results .res[data-id]'); await p.waitForTimeout(1400); };
const ask = async (p, q, mode = 'search') => { await p.click(`.mode [data-mode=${mode}]`); await p.fill('#q', q); await p.click('#go'); await settle(p); };

// the hero: the whole app
let p = await page(1440, 900, 1.25);
await ask(p, 'astronaut working outside the station');
await p.screenshot({ path: `${OUT}/hero.png` });
await p.context().close();

// three small pictures, one per way of asking: the main area of a narrower window, at double density
p = await page(1040, 720, 2);
const clip = { x: 236, y: 0, width: 804, height: 553 };
await ask(p, 'a storm with a clear eye, seen from orbit');
await p.screenshot({ path: `${OUT}/way-words.png`, clip });
await p.fill('#q', '');
await p.setInputFiles('#img-in', path.join(root, 'eval/query-images/most-detailed-image-of-the-crab-nebula-pia03606.jpg'));
await settle(p);
await p.screenshot({ path: `${OUT}/way-photo.png`, clip });
await p.click('#attach [data-x=image]');
await p.setInputFiles('#voice-in', path.join(root, 'tools/demo-question.wav'));
await settle(p);
await p.screenshot({ path: `${OUT}/way-voice.png`, clip });
await p.context().close();

// an answer, and the map
p = await page(1440, 900, 1);
await ask(p, 'Why is getting to Mars so hard?', 'ask');
await p.waitForSelector('#answer .ans-body');
await p.waitForTimeout(800);
await p.screenshot({ path: `${OUT}/ask.png` });
await p.click('.nav [data-view=map]');
await p.waitForFunction(() => window.__map?.pts?.length > 0);
await p.click('[data-gap=joined]');
await p.fill('#map-input', 'spacesuit');
await p.press('#map-input', 'Enter');
await p.waitForTimeout(2200);
await p.screenshot({ path: `${OUT}/map.png` });
await b.close();
console.log('saved to', OUT);
