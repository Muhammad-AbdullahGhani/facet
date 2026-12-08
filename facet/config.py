"""Settings. Everything has a default, so Facet runs with no setup. Values come from the environment or from a
.env file next to the project (KEY=value lines). .env is ignored by git."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv():
    path = ROOT / '.env'
    if not path.exists():
        return
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if value and key not in os.environ:
            os.environ[key] = value


_load_dotenv()


def env(name, default=''):
    return os.environ.get(name, default)


def home():
    """Where the index, models and uploads live."""
    path = Path(env('FACET_HOME', str(ROOT / 'data')))
    path.mkdir(parents=True, exist_ok=True)
    return path


def models_dir():
    path = home() / 'models'
    path.mkdir(parents=True, exist_ok=True)
    return path


def library_dirs():
    """Folders that are indexed. FACET_LIBRARY may list several, separated by ';' (or ':' on Linux)."""
    raw = env('FACET_LIBRARY', '')
    if raw:
        parts = [p for p in raw.replace(';', os.pathsep).split(os.pathsep) if p.strip()]
        return [Path(p).expanduser().resolve() for p in parts]
    return [ROOT / 'samples' / 'library', uploads_dir()]


def uploads_dir():
    path = home() / 'uploads'
    path.mkdir(parents=True, exist_ok=True)
    return path


# models. The default space is Nomic v1.5: a text model and an image model trained to share one space.
SPACE = env('FACET_SPACE', 'nomic')
WHISPER = env('FACET_WHISPER', 'base.en')          # transcribes audio and video when indexing
WHISPER_QUERY = env('FACET_WHISPER_QUERY', 'base.en')  # transcribes spoken questions

# answers: 'local' (default, free, nothing leaves the computer) or 'claude'
ANSWER = env('FACET_ANSWER', 'local')
CLAUDE_KEY = env('ANTHROPIC_API_KEY', '')
CLAUDE_MODEL = env('FACET_CLAUDE_MODEL', 'claude-opus-5-5')
SEND_IMAGES = env('FACET_SEND_IMAGES', '1') == '1'      # may Claude look at matching pictures?
REDACT = env('FACET_REDACT', '1') == '1'                # mask emails, phone numbers and card numbers before sending
MAX_USD = float(env('FACET_MAX_USD', '0.20') or 0.20)   # the most one answer may cost
