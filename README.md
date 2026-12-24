# Rightshelf

A file library for media, advertising and production agencies that knows what may be used where. It reads the contracts, links them to the images they cover, and answers questions like "Can we use the bay photo in a TV ad in the UK in March?" with the clause that decides it.

![An answer that says no, with the clauses behind it](docs/answer.png)

## The problem

An agency's files live in folders named `final_v3`. The photo is in one place, the contract that says where it may be used is in another, and the person who knew has left. Search by file name finds neither.

## What it does

**Usage rights**

- **Reads licences and releases.** Who granted what, for which uses, where and until when, each with the sentence that says so.
- **A person confirms every reading**, and which images it is about. Until then, nothing shows as licensed.
- **Marks every image** as licensed, ending soon, ended or without a licence.
- **Checks a planned use** by channel, country and dates, and quotes the clauses for and against.

![Every image by its rights](docs/rights.png)

**The library**

- **Finds images by what they show.** Search for "teapot" and the photo named `DSC_0042.jpg` comes up, without anyone tagging it.
- **Reads documents, including scans.** PDF, Word, Markdown and text. Pages without a text layer go through OCR.
- **Finds the moment in a recording.** Speech in video and audio becomes a transcript with times, on your own computer. Search and answers open the recording at the passage where it is said.
- **Writes a Markdown card for each file**, with a title, tags and a description. People can edit it, and the search follows the edit at once.
- **Answers questions with sources.** Contracts are split by clause, so an answer can point to "2. Permitted Media" on page 1.
- **Says when it doesn't know.** If no passage is relevant enough, it says so. The language model isn't even called.
- **Asks where the files are.** The chat sits beside the files. It answers from the file you opened, the files you chose, a client or everything, and each conversation is kept with its files.
- **Keeps clients apart.** Each person can view or edit a whole client or a single project. The rule is part of every database query, so a hidden file can't leak through search, chat, previews or old conversations.
- **Keeps every version.** A new version replaces the file and the old one can be restored. A contract that changed has to be confirmed again, and links keep showing the version that was shared.
- **Points out copies.** Adding a file that is already there says so, and each picture shows the ones that look like it.
- **Shares a selection with a client.** A link shows chosen files to someone without an account. It ends by itself after 1 to 90 days, can be ended earlier, and stops working when its maker loses access. Before you make it, the app names the files that aren't licensed.
- **Shows its work.** "How this was found" lists the passages it considered and the score of each one.

![Search results for "teapot"](docs/search.png)

![A video with its transcript](docs/recording.png)

## How well it finds things

Measured on 38 questions about the demo files that one passage answers:

| Search | Right passage first | In the first 3 |
|---|---|---|
| Keywords only | 45% | 71% |
| Meaning only | 68% | 82% |
| Both, merged and re-ranked | 87% | 95% |

Of 10 questions that the files can't answer, 7 were stopped before any language model was asked. The [full report](docs/accuracy.md) also lists what still fails. It is a small library, so use the numbers to compare methods. The questions are in [`demo/questions.yaml`](demo/questions.yaml), and `python -m app.cli evaluate` runs them again.

## How it works

```mermaid
flowchart LR
  subgraph Upload
    F[File] --> X[Read text<br/>OCR for scans<br/>speech to text] --> P[Split by clause<br/>and heading] --> V[(PostgreSQL<br/>text, vectors)]
    F --> I[Image vector] --> V
    X --> C[Markdown card] --> V
  end
  subgraph Question
    Q[Question] --> A{Files this<br/>person may see} --> S[Search by meaning<br/>+ by keyword] --> R[Merge and<br/>re-rank] --> G{Relevant<br/>enough?}
    G -- yes --> L[Answer with<br/>checked citations]
    G -- no --> N[Not found]
  end
  V --> S
```

| Part | Built with |
|---|---|
| Web app | Next.js, React, TypeScript, plain CSS |
| API and file processing | Python, FastAPI, Tesseract, PDFium, FFmpeg, Whisper |
| Database, search and job queue | PostgreSQL with pgvector |
| Search models, on the CPU | BGE small (text), CLIP (images), MiniLM (re-ranking), through ONNX |
| Answers | Claude, OpenAI, any OpenAI-compatible server such as Ollama, or offline quotes |

Some decisions worth explaining:

- **A language model never decides whether an image may be used.** It can help to read a contract, but only values it can back with the contract's own words are kept, and a person confirms them. From there, plain rules give the same answer every time.
- **What a contract doesn't grant counts as a no**, and what it leaves unclear as "check first". The same goes for the question: "on T-shirts" or "until next summer" can't be checked, so the answer can't be yes. A photographer's licence is needed for a yes, and a release from an owner can still block it.
- **A contract you can't open is mentioned, not quoted.** Otherwise the app would either leak its terms or wrongly say that there is no licence.
- **Access is checked inside the search query, not after it.** Filtering the results afterwards would return too few of them and could reveal that a hidden file exists.
- **Exact vector search instead of an approximate index.** An approximate index picks its candidates before the access rule applies, so someone who sees few files can get nothing back. Exact search is always right, and quick enough for a library of this size.
- **Two searches, then a re-ranker.** Meaning finds "can we show it on TV" in a clause about broadcasting. Keywords find the product code LT-207. The re-ranker reads both lists against the question.
- **PostgreSQL is also the job queue.** One less service to run, and an upload survives a restart.
- **Citations are checked.** A number that doesn't match a source is removed, and an answer without any source is flagged.

## Run it

You need [Docker](https://docs.docker.com/get-docker/).

```sh
docker compose up --build -d
docker compose exec api python -m app.cli demo
```

The second command loads the demo agency and prints four sign-ins with different access. Then open http://localhost:3000. The first start downloads the search models (about 0.9 GB).

It works without any key: answers are then quotes from the files. For written answers, [add your own key](#use-your-own-api-key).

To start with an empty library instead, set `ADMIN_EMAIL` and `ADMIN_PASSWORD` in `.env` before the first start.

<details>
<summary>Without Docker</summary>

You need Python 3.12 or newer, Node 22, [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html), [FFmpeg](https://ffmpeg.org/download.html), and PostgreSQL 15 or newer with [pgvector](https://github.com/pgvector/pgvector#installation).

As a PostgreSQL superuser, make the database and turn on pgvector:

```sql
CREATE ROLE rightshelf LOGIN PASSWORD 'rightshelf';
CREATE DATABASE rightshelf OWNER rightshelf;
\c rightshelf
CREATE EXTENSION vector;
```

Then start the API:

```sh
cd backend
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip
pip install -e . --group dev
python -m app.cli demo
uvicorn app.main:app --port 8000
```

And in a second terminal, the web app:

```sh
cd web
npm install
npm run dev
```
</details>

## Use your own API key

No key comes with this project, and you don't need one for search, the rights checks, sharing or access. A language model adds answers in full sentences, better descriptions of new files, and help with reading unusual contracts.

1. Create a key. For Claude, that is in the [Claude Console](https://platform.claude.com). API use is paid separately from a Claude Pro subscription.
2. If the project folder has no `.env` file yet, copy `.env.example` to `.env`.
3. Set these lines in `.env`:

   | For | Lines in `.env` |
   |---|---|
   | Claude | `ANSWER_ENGINE=anthropic` and `ANTHROPIC_API_KEY=` your key |
   | OpenAI | `ANSWER_ENGINE=openai`, `OPENAI_API_KEY=` your key and `OPENAI_MODEL=` the model's name |
   | Ollama, on your own computer | `ANSWER_ENGINE=openai`, `OPENAI_BASE_URL=http://localhost:11434/v1` and `OPENAI_MODEL=` the model's name. No key. With the app in Docker, use `host.docker.internal` in place of `localhost`. |

4. Restart the API: `docker compose up -d`, or stop and start `uvicorn`.

The chat no longer says "No language model is connected" when it worked. Files that are already in the library keep their descriptions until you choose "Read the file again" on their page.

**Keep the key in `.env` only.** Git ignores that file. Never put a key in the code, in `.env.example` or in an issue. If one gets out, delete it where you made it and create a new one.

When an engine is set, the passages that match a question, the text of new documents, the transcripts of new recordings and small copies of new images are sent to it.

## Tests

```sh
cd backend
TEST_DATABASE_URL=postgresql://user:password@localhost/rightshelf_test python -m pytest
```

They use a real database and the real search models. They cover the rights decisions and contract reading, who can open, change and find each file, admin routes, OCR, speech to text, image search, card edits, versions, shared links, sign-in limits, stopped and failed answers, and both language model APIs against a pretend server. The test database is wiped on each run and needs the `vector` extension.

## Limits

- Ten wrong passwords in 15 minutes block an account on browsers that haven't signed in to it before. Browsers that have are not affected.
- Text search works best in English.
- The rights check compares a plan with the recorded contracts. It isn't legal advice, and the automatic reading works on contracts in English.
- Not every browser plays every video format. MP4 (H.264) and WebM play everywhere. Others are read and searched, and can be downloaded.
- With downloads off, a shared recording can still be saved by a skilled person, because playing it sends the file. Images and PDFs are shown as previews only.
- Transcripts of speech often get names wrong. The model is small so that it runs on an ordinary computer. `WHISPER_MODEL` sets a larger one.
- The built-in image recognition uses a fixed list of about 100 subjects. With a language model connected, cards get a proper description.
