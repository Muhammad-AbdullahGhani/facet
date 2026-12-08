"""Facet from the terminal.

    python -m facet index [--force] [--space nomic|clip]   index the library folders
    python -m facet search "astronauts outside the station" [--image photo.jpg] [--voice note.m4a] [--kind image]
    python -m facet ask "What did the crew say about the heat shield?" [--claude]
    python -m facet eval [--write]                           measure search quality on the evaluation set
    python -m facet serve [--port 8097] [--open]             the web app
    python -m facet status
    python -m facet check                                    one tiny Claude call to test the key
"""
import argparse
import json
import sys

from . import config


def _store():
    from .store import Store
    return Store()


def cmd_index(a):
    from .ingest import Indexer
    store = _store()
    spaces = a.space or [config.SPACE]
    ix = Indexer(store, spaces)
    need = ix.todo(a.force)
    if a.kind:  # only files of these kinds, e.g. to read the PDFs again after a change to text cleaning
        from .ingest import kind_of
        need = [p for p in need if kind_of(p) in a.kind]
    print(f'Indexing {len(need)} files into {", ".join(spaces)} ({config.home()})')
    ix.run(files=need)
    for name in spaces:  # files indexed earlier in another space
        ix.fill_space(name)
    print(json.dumps(store.counts()))


def cmd_search(a):
    from PIL import Image
    from .search import Index
    index = Index(_store(), a.space)
    image = Image.open(a.image) if a.image else None
    out = index.search(text=a.query, image=image, audio=a.voice, kinds=a.kind, limit=a.limit, method=a.method)
    if out['notes']:
        print('  ', out['notes'])
    for i, r in enumerate(out['results'], 1):
        m = r['matches'][0] if r['matches'] else {}
        print(f"{i:2}. {r['score']:6.2f} {r['kind']:5} {r['name'][:44]:44} {m.get('label', '')}: {m.get('where', '')} {m.get('text', '')[:90]}")
    print(f"{out['ms']} ms")


def cmd_ask(a):
    from .answer import answer
    from .search import Index
    index = Index(_store(), a.space)
    out = answer(index, a.question, kinds=a.kind, mode='claude' if a.claude else 'local')
    print(out['answer'])
    print()
    for s in out['sources']:
        print(f"[{s['id']}] {s['name']} {s['where']}")
    if out.get('sent'):
        print(f"\nSent to Claude: {sum(x['chars'] for x in out['sent'])} characters, {sum(x['images'] for x in out['sent'])} pictures, ${out['cost_usd']:.4f}")


def cmd_eval(a):
    from .evaluate import main
    main(a)


def cmd_serve(a):
    from .server import serve
    serve(a.host, a.port, a.open)


def cmd_status(a):
    store = _store()
    print(json.dumps({'home': str(config.home()), 'library': [str(p) for p in config.library_dirs()], 'space': config.SPACE,
                      'spaces_indexed': store.spaces(), 'counts': store.counts(), 'answers': config.ANSWER,
                      'claude_key': bool(config.CLAUDE_KEY)}, indent=1))


def cmd_check(a):
    import anthropic
    if not config.CLAUDE_KEY:
        sys.exit('No ANTHROPIC_API_KEY. Copy .env.example to .env and add it.')
    r = anthropic.Anthropic(api_key=config.CLAUDE_KEY).messages.create(
        model=config.CLAUDE_MODEL, max_tokens=200, output_config={'effort': 'low'}, messages=[{'role': 'user', 'content': 'Reply with: ok'}])
    print(config.CLAUDE_MODEL, '->', ''.join(b.text for b in r.content if b.type == 'text'), r.usage)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to a code page without arrows and quotes
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog='facet')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('index')
    p.add_argument('--force', action='store_true')
    p.add_argument('--space', action='append', choices=['nomic', 'clip'])
    p.add_argument('--kind', action='append', choices=['image', 'audio', 'video', 'doc', 'note'], help='only files of this kind')
    p.set_defaults(fn=cmd_index)
    p = sub.add_parser('search')
    p.add_argument('query', nargs='?')
    p.add_argument('--image')
    p.add_argument('--voice')
    p.add_argument('--kind', action='append', choices=['image', 'audio', 'video', 'doc', 'note'])
    p.add_argument('--method', default='facet', choices=['facet', 'dense', 'raw', 'rrf', 'text-only', 'filename'])
    p.add_argument('--space')
    p.add_argument('--limit', type=int, default=10)
    p.set_defaults(fn=cmd_search)
    p = sub.add_parser('ask')
    p.add_argument('question')
    p.add_argument('--claude', action='store_true')
    p.add_argument('--kind', action='append')
    p.add_argument('--space')
    p.set_defaults(fn=cmd_ask)
    p = sub.add_parser('eval')
    p.add_argument('--write', action='store_true', help='save the results for the web page')
    p.add_argument('--spaces', default='nomic,clip')
    p.set_defaults(fn=cmd_eval)
    p = sub.add_parser('serve')
    p.add_argument('--host', default='127.0.0.1')
    p.add_argument('--port', type=int, default=8097)
    p.add_argument('--open', action='store_true')
    p.set_defaults(fn=cmd_serve)
    sub.add_parser('status').set_defaults(fn=cmd_status)
    sub.add_parser('check').set_defaults(fn=cmd_check)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == '__main__':
    main()
