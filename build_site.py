"""Makes site/: the landing page on its own, for static hosting (Vercel). Run: python build_site.py

The app needs the local Python server, so links to it point to "Get started" instead, and the results chart
reads a saved copy of the evaluation totals. Nothing from data/ or .env is published, and no per-query details.
"""
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB, SITE = ROOT / 'facet' / 'web', ROOT / 'site'
FILES = ['base.css', 'landing.css', 'icons.js', 'landing.js']


def swap(text, old, new, count=None):
    n = text.count(old)
    if not n or (count is not None and n != count):
        raise SystemExit(f'the landing page changed; update build_site.py near: {old[:60]}')
    return text.replace(old, new)


def build():
    if SITE.exists():
        shutil.rmtree(SITE)
    (SITE / 'shots').mkdir(parents=True)
    page = (WEB / 'index.html').read_text(encoding='utf-8')
    page = swap(page, '/static/shots/', 'shots/')
    page = swap(page, '/static/examples/', 'examples/')
    page = swap(page, '/static/', '')
    # the app is not hosted: its links lead to the instructions for running it
    page = re.sub(r'href="/app" data-app>Open the app', 'href="#start" data-app>Run it yourself', page)
    page = swap(page, '<a href="/app" data-app>The app</a>', '<a href="#start">Run the app</a>', 1)
    if 'href="/app"' in page:
        raise SystemExit('a link to /app is left in the static page')
    page = swap(page, '<script src="icons.js"></script>', '<script>window.FACET_STATIC = true;</script>\n<script src="icons.js"></script>', 1)
    (SITE / 'index.html').write_text(page, encoding='utf-8')
    for name in FILES:
        shutil.copyfile(WEB / name, SITE / name)
    for shot in (WEB / 'shots').iterdir():  # screenshots and the demo video
        shutil.copyfile(shot, SITE / 'shots' / shot.name)
    shutil.copytree(WEB / 'examples', SITE / 'examples')  # the saved searches behind "Try it"

    res = json.loads((ROOT / 'eval' / 'results.json').read_text(encoding='utf-8'))
    keep = {k: res[k] for k in ('when', 'library', 'methods', 'groups', 'table', 'n_queries', 'voice_word_accuracy', 'caveat')}
    try:
        from facet.store import Store
        keep['pieces'] = Store().counts()['pieces']
    except Exception:
        pass
    (SITE / 'eval.json').write_text(json.dumps(keep), encoding='utf-8')
    size = sum(p.stat().st_size for p in SITE.rglob('*') if p.is_file())
    print(f'site/ built: {len(list(SITE.rglob("*.*")))} files, {size / 1e6:.1f} MB')


if __name__ == '__main__':
    build()
