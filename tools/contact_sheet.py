"""Contact sheets of the sample photos with their topic and NASA title, for checking labels by eye.
    python tools/contact_sheet.py OUT_DIR"""
import json, sys
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
man = json.loads((ROOT / 'samples' / 'manifest.json').read_text(encoding='utf-8'))
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
keys = [k for k, v in sorted(man.items(), key=lambda kv: (kv[1]['topic'], kv[0])) if v['kind'] in ('image', 'query-image')]
W, H, cols = 300, 250, 5
for s in range(0, len(keys), 20):
    batch = keys[s:s + 20]
    sheet = Image.new('RGB', (cols * W, ((len(batch) + cols - 1) // cols) * H), 'white')
    d = ImageDraw.Draw(sheet)
    for i, k in enumerate(batch):
        im = Image.open(ROOT / k); im.thumbnail((W - 10, H - 60))
        x, y = (i % cols) * W, (i // cols) * H
        sheet.paste(im, (x + 5, y + 5))
        m = man[k]
        d.text((x + 5, y + H - 52), f"{s + i}. {m['topic']} {'[Q]' if m['kind'] == 'query-image' else ''}", fill='red')
        d.text((x + 5, y + H - 38), m['title'][:46], fill='black')
        d.text((x + 5, y + H - 24), m['title'][46:92], fill='black')
    sheet.save(out / f'sheet{s // 20}.jpg', quality=80)
print(len(keys), 'photos')
