# MEMORY OS

A personal memory for everything you read, write and ask. Upload documents and MEMORY OS picks out
what is worth remembering, links it to what you already know, and answers questions with a citation
for every statement.

[![CI](https://github.com/Gourav232003/memoryos/actions/workflows/ci.yml/badge.svg)](https://github.com/Gourav232003/memoryos/actions/workflows/ci.yml)

![Dashboard](docs/images/dashboard.png)

It runs entirely on local, pretrained models. No API key is needed. You can connect an LLM to phrase
the answers, and every sentence it writes is still checked against your sources before you see it.

## What it does

| | |
|---|---|
| **Ask your past** | Ask about anything you have saved. Each sentence links to the passage behind it. If your sources do not hold an answer, it says so. |
| **AI memory** | Facts, definitions, events and preferences, each with a confidence score, an importance score and the excerpts that support it. Edit, retire or delete any of them. |
| **Knowledge graph** | Concepts, people, organisations and works, with typed relations and the sentence each one came from. Find the shortest route between two ideas. |
| **Contradiction radar** | Two sources that cannot both be right are set side by side for you to settle. |
| **Knowledge gaps** | Concepts you keep meeting but have little on, and questions your library could not answer. |
| **Connections** | Related documents, with the least expected first |
| **Learning path** | What to read before and after a concept, drawn from your own library |
| **Timeline** | What you added and learnt by day, week or month |
| **Hybrid search** | Search by meaning and exact words, with time expressions such as "last week" |

| Assistant | Knowledge graph |
|---|---|
| ![Assistant](docs/images/assistant.png) | ![Knowledge graph](docs/images/graph.png) |
| **Contradiction radar** | **AI memory** |
| ![Contradiction radar](docs/images/contradictions.png) | ![AI memory](docs/images/memory.png) |

## How it works

```mermaid
flowchart LR
  F[PDF · DOCX · TXT · MD · CSV] --> C[Chunk]
  C --> E[Embed]
  C --> N[Entities and relations]
  C --> M[Candidate memories]
  M --> K[NLI: merge or contradict]
  E --> P[(PostgreSQL<br/>pgvector)]
  N --> P
  K --> P
  Q[Question] --> H[BM25 + vector search] --> R[Cross-encoder rerank]
  P --> H
  R --> A[Write answer] --> V[NLI: check each sentence] --> O[Cited answer]
```

| Task | Component |
|---|---|
| Embeddings | Sentence Transformers, `all-MiniLM-L6-v2` |
| Keyword search | BM25, computed exactly in SQL |
| Reranking | Cross-encoder, `ms-marco-MiniLM-L6-v2` |
| Contradictions and answer checking | NLI cross-encoder, `nli-deberta-v3-xsmall`, with a check that both statements share a subject |
| Named entities and relations | spaCy, plus noun-phrase concept mining and dependency rules |
| Topics | Clustering of passage embeddings with scikit-learn |
| Importance, confidence, recommendations | Explicit formulas in `ml/memoryos_ml`, each covered by tests |

[Architecture](docs/ARCHITECTURE.md) has the data model, API, security model and design decisions.

## Results

Measured with the product's own code, on a four-core machine without a GPU:

| | Result |
|---|---|
| Retrieval, 50 questions on 12 documents | P@1 0.96, R@3 1.00, MRR 0.98 |
| Retrieval on the public SciFact benchmark (5,183 abstracts) | nDCG@10 0.709 hybrid, against 0.669 for BM25 and 0.648 for vectors alone |
| Answers with the default writer | 88% correct, every sentence faithful to its source, half ready within 0.3 s |
| Questions the library cannot answer, held out | 67% declined, 92% declined or given with a warning. The rest got a true but unhelpful quotation. |
| Finding every document on a topic, held out | Precision 0.82, recall 0.82 |
| Contradictions, held-out pairs | Precision 1.00, recall 0.75 |

The first corpus is small and was written for this project, so treat those figures as a check that the
pipeline works, not as a forecast for your library.

[Evaluation](docs/EVALUATION.md) has the method, every figure and the known weaknesses.

## Run it

### With Docker

```bash
git clone https://github.com/Gourav232003/memoryos.git
```

```bash
cd memoryos && cp .env.example .env
```

Set `JWT_SECRET` in `.env` to a long random value, then:

```bash
docker compose up --build --wait
```

Open http://localhost:8080. The API reference is at http://localhost:8080/api/docs.

### For development

You need Python 3.12, Node 22 and PostgreSQL with pgvector. This starts a suitable database:

```bash
docker run -d --name memoryos-db -p 5432:5432 -e POSTGRES_USER=memoryos -e POSTGRES_PASSWORD=memoryos -e POSTGRES_DB=memoryos pgvector/pgvector:pg16
```

Install the backend and the models' packages:

```bash
python3.12 -m venv .venv && source .venv/bin/activate
```

```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
```

```bash
pip install -e ml -e "backend[dev,llm]" https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl
```

Copy `.env.example` to `.env`, set `JWT_SECRET`, then start the API from `backend/`. The other models
download on first use.

```bash
cd backend && alembic upgrade head && uvicorn app.main:app --reload
```

In another terminal, start the frontend and open http://localhost:5173:

```bash
cd frontend && npm install && npm run dev
```

Every setting is described in [.env.example](.env.example).

## Test it

The API tests need a database of their own. By default that is `memoryos_test` on port 5432; set
`TEST_DATABASE_URL` to use another. **They delete everything in it.**

```bash
docker exec memoryos-db createdb -U memoryos memoryos_test
```

```bash
python -m pytest ml/tests && (cd backend && python -m pytest)
```

```bash
cd frontend && npm run lint && npm test && npm run build
```

With the API and frontend running, the browser tests go through the main journeys:

```bash
cd frontend && npx playwright install chromium && npm run e2e
```

## Deploy it

The API image, a Render blueprint and the Vercel configuration are included. See
[Deployment](docs/DEPLOYMENT.md). The API needs at least 2 GB of memory for its models.

## Layout

```
ml/          Machine learning components, and their evaluation in ml/evaluation
backend/     FastAPI application, worker and migrations
frontend/    React application
docs/        Architecture, evaluation and deployment
scripts/     End-to-end check for a running deployment
```

## Limits

* English only. The models, the concept rules and the keyword index all assume it.
* Scanned PDFs are rejected with an explanation, because there is no OCR.
* The default writer quotes your sources, so it can return a true but only loosely relevant sentence.
  It warns when a key word of your question is missing from the sources, or the match is weak. The
  evaluation reports how often this happens.
* Contradictions are found between statements on the same subject. A conflict spread over several
  sentences is missed.
