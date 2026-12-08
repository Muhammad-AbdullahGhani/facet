# Facet

Private multimodal search and answers. Ask in words, show a photo, or say it out loud; Facet finds the photo, the
page, or the exact moment in a recording or video, across everything in your folders. It runs on an ordinary laptop
CPU: no GPU, no account, no key. Written answers by Claude are optional and off by default.

**Status:** working end to end on a demo library of 91 public-domain NASA files (December 2026): search, answers,
the web app, the evaluation, Docker. Claude answers are tested against a scripted stand-in only; no key was used.

## What it does

- **Any form in, any form out.** A typed sentence, a photo or a voice note can find photos, video frames, stretches of
  speech, PDF pages and text read off pictures. One query reaches every kind of file.
- **Lands on the right spot.** Recordings open at the half minute where it is said, videos at the frame, PDFs at the page.
- **Answers with sources.** By default Facet quotes the sentences that answer the question, each with its source, and
  invents nothing. With a key, a Claude agent searches the library itself, looks at matching pictures, and writes an
  answer that cites every claim.
- **Private by default.** Reading, indexing, search and quoted answers never leave the computer. When Claude is
  switched on it sees only what its own searches return; emails, phone and card numbers are masked first; every
  request is logged with what it carried; each answer stops at a spending cap.
- **Shows its work.** For every file, the app shows what Facet read from it: the transcript with times, the key
  frames, the text found in pictures, the passages of each page. A 3D map shows the shared space itself.

## Results

114 queries over the demo library (69 photos, 10 recordings, 4 videos, 8 PDFs on 15 subjects). Share of queries
where the **first result is right**:

| Method | Typed → any | Typed → one kind | Photo → any | Photo → words | Voice → any |
|---|---|---|---|---|---|
| File names only | 0.29 | 0.17 | 0.00 | 0.00 | 0.29 |
| Text-only RAG (PDF text, transcripts, OCR) | 0.50 | 0.61 | 0.04 | 0.00 | 0.54 |
| CLIP ViT-B/32, calibrated | 0.54 | 0.44 | **0.75** | 0.50 | 0.58 |
| Nomic, plain cosine | 0.54 | 0.61 | **0.75** | 0.20 | 0.46 |
| Nomic, calibrated | **0.62** | **0.78** | 0.71 | **0.55** | **0.62** |
| **Facet** (Nomic, calibrated + keywords) | 0.54 | **0.78** | 0.71 | **0.55** | **0.62** |

Share of the first five that are right (P@5), typed queries: plain cosine 0.17, calibrated 0.47 (CLIP: 0.23 to 0.54).
Whisper heard 98% of the content words in the spoken queries. `python -m facet eval` prints MRR and nDCG@10 too.

What the numbers say:

- **Calibration is the largest gain.** In a shared text-and-image space every sentence is closer to every other
  sentence than to any picture (the modality gap), so ranking by raw similarity buries the photos. Standardising
  picture scores and passage scores separately before mixing them nearly triples P@5 for typed queries.
- **Text-only RAG is blind to what has no words.** It does well on typed questions, because transcripts and PDFs
  carry most answers, and reaches almost nothing from a photo.
- **No model wins everywhere.** CLIP is better photo-to-photo; Nomic is better when a question has to cross into
  recordings and documents, because its text model reads whole passages where CLIP reads 77 tokens.
- **Keyword matching is a mixed result here.** It lifts spoken questions (MRR 0.74 to 0.78) and lowers right-first
  for typed ones (0.62 to 0.54). It stays on because it is what finds exact names, codes and numbers, which these
  queries hardly test. Its weight was not tuned on these queries.
- **Photo → words is the hardest direction** (right first 55%): a photo of a person in a spacesuit can match a habitat
  log as easily as the spacesuit interview.

Read before quoting: one small library and queries written by the person who built Facet. Relevance is by subject,
so any Mars rover photo counts as right for a Mars question. Labels were checked by eye once, on contact sheets,
before any search was scored (`eval/labels.json`). Query photos are other NASA photos of the same subjects, easier
than a phone photo of a real thing; voice queries were read by a speech synthesiser, easier than real speech. The
queries were written and frozen before the first search (`eval/queries.json`). Treat the numbers as a comparison of
methods on the same data, not a promise about your files.

## Run it with Docker

    git clone https://github.com/Muhammad-AbdullahGhani/facet.git
    cd facet
    docker compose up --build

Then open http://127.0.0.1:8097/app. The first start downloads the models (about 370 MB) into a Docker volume and
reads the demo library in the background (a few minutes on a laptop; the page works meanwhile and fills in). The
port is published to your own computer only, because the app has no sign-in.

To search your own files, mount a folder in `compose.yaml` and list it in `.env`:

    volumes:
      - ./my-files:/library/mine:ro
    # .env
    FACET_LIBRARY=/app/samples/library:/library/mine

## Run it with Python

Python 3.11 or newer.

    pip install -r requirements.txt
    python -m facet index            # reads the demo library (and anything in FACET_LIBRARY)
    python -m facet serve --open     # http://127.0.0.1:8097

From the terminal:

    python -m facet search "astronaut working outside the station"
    python -m facet search --image photo.jpg --kind doc --kind audio
    python -m facet search --voice question.m4a
    python -m facet ask "Why is getting to Mars so hard?"
    python -m facet status

Tests need no models, network or key: `python -m unittest discover -s tests -t .`

## Written answers with Claude (optional)

1. Copy `.env.example` to `.env`.
2. Set `ANTHROPIC_API_KEY` and `FACET_ANSWER=claude` (model: `FACET_CLAUDE_MODEL`, default `claude-opus-5-5`).
3. `python -m facet check` makes one tiny call to confirm the key.
4. `python -m facet ask "What did the crew say about their training?" --claude`, or the Ask switch in the app.

The agent has three tools over the library: `search_library` (any kind of file, optional kind filter), `look_at`
(shows Claude a matching photo, frame or page; `FACET_SEND_IMAGES=0` turns this off) and `read_around` (the passages
before and after a source). It must cite every factual sentence with source ids from its tools, and say when the files
do not hold the answer. Each answer stops at `FACET_MAX_USD` (0.20 by default); the Privacy page lists every request.

## How it works

**Read.** Photos are kept as pictures, and text in them is read with RapidOCR. Recordings are transcribed with
faster-whisper (`base.en`, 8-bit, CPU) with voice detection, so silence and music add nothing, and joined into
stretches of about 40 seconds that keep their times. Videos give a key frame whenever the picture changes (and at
least every 10 s), plus the transcript of their sound and any text on screen. PDFs give passages of about 110 words
per page; pages that are mostly pictures are also kept as pictures, and pages without a text layer are read by OCR.

**Embed.** Nomic Embed v1.5 has a text model and a vision model trained into one 768-dimension space; Facet uses
the 8-bit ONNX builds through fastembed (about 230 MB, no PyTorch). Every passage, stretch of speech, frame and
photo is one vector. CLIP ViT-B/32 can be added as a second space for comparison (`index --space clip`).

**Search.** A query becomes one or more vectors: the words, the photo, the transcript of a voice note, and any text
read off a query photo. For each, scores are standardised separately among picture pieces and among text pieces,
then each file keeps its best piece, corrected for how many pieces it has (a Šidák correction: a 60-passage PDF gets
60 chances to score high by luck, a photo gets one). Bounded BM25 keyword scores are added. Results come with the
piece that matched and where it is. Every piece is scored exactly (a matrix product: milliseconds for tens of thousands of pieces).

**Answer.** Local answers embed the sentences around the matching passages and quote the closest ones, with their
sources. Claude answers run the agent described above.

| Path | What is there |
|---|---|
| `facet/ingest.py` | reading files into pieces |
| `facet/models.py` | the local models |
| `facet/search.py` | probes, calibration, fusion, the space map |
| `facet/answer.py` | quoted answers and the Claude agent |
| `facet/evaluate.py` | the evaluation |
| `facet/server.py`, `facet/web/` | the web app (`/app`) and landing page (`/`) |
| `tools/` | sample download, contact sheets, browser checks, screenshots, the demo video |

The app: Search (with photo and voice), answers with clickable sources, Library (drop files to add them), Space map
(3D, with the gap shown and closed), Evaluation, Privacy (settings and the log of everything sent), Setup. Dark and
light, desktop and phone. `node tools/ui_check.mjs <dir>` walks through all of it in Chrome.

## Hosting the landing page

`python build_site.py` makes `site/`, the landing page on its own with the measured results and the demo video, for
static hosting; `vercel.json` points Vercel at it. The app itself needs the Python server and is not hosted.

## The demo library

Photos, podcast clips, short videos and report pages from NASA, which are public domain
(`python tools/fetch_samples.py` downloads them again). NASA does not endorse this project. Photos, recordings and
videos have neutral names (`IMG_4128.jpg`, `Recording 05.m4a`) as a phone would give them, so file names do not help
search; NASA's titles are kept in `samples/manifest.json` for credits and the evaluation and are never indexed.

Models: Nomic Embed v1.5 (Apache 2.0), Whisper via faster-whisper (MIT), RapidOCR (Apache 2.0), CLIP (MIT).
3D view: three.js (MIT), included in `facet/web/vendor`.
