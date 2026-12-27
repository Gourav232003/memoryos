# Architecture

MEMORY OS turns uploaded documents and conversations into a persistent, queryable
knowledge base. All understanding (embedding, entity extraction, relation extraction,
contradiction detection, ranking) runs on local pretrained models. An LLM is optional
and only ever phrases an answer from evidence the pipeline has already selected.

## System overview

```mermaid
flowchart LR
  subgraph Client
    UI[React SPA]
  end
  subgraph API["FastAPI process"]
    R[API routers] --> S[Services]
    S --> RE[Retrieval engine]
    S --> ME[Memory engine]
    S --> GE[Graph engine]
    S --> DE[Discovery engine]
    S --> AS[Assistant]
    AS --> RE
    AS --> LLM[LLM provider adapter]
  end
  subgraph Worker["Background worker"]
    P[Ingestion pipeline]
  end
  subgraph ML["memoryos_ml package"]
    M1[Chunking · embeddings · NER · relations<br/>NLI · reranking · clustering · scoring]
  end
  UI -->|REST and SSE| R
  S -->|enqueue| Q[(Redis)]
  Q --> P
  P --> M1
  RE --> M1
  P --> DB[(PostgreSQL + pgvector)]
  RE --> DB
  ME --> DB
  GE --> DB
  DE --> DB
```

## Repository modules

| Path | Responsibility | May depend on |
|---|---|---|
| `ml/memoryos_ml` | Pure ML components. No database, no HTTP. | pretrained models only |
| `ml/evaluation` | Datasets, metrics, benchmark runners | `memoryos_ml`, backend engines |
| `backend/app/api` | HTTP contracts, validation, status codes | services |
| `backend/app/services` | Business logic and transactions | engines, database |
| `backend/app/ingestion` | File validation, text extraction, pipeline | `memoryos_ml`, engines |
| `backend/app/memory` | Consolidation, confidence, contradictions, lifecycle | `memoryos_ml`, database |
| `backend/app/retrieval` | Query understanding, hybrid search, reranking | `memoryos_ml`, database |
| `backend/app/graph` | Entity and relation upserts, traversal | database |
| `backend/app/discovery` | Topics, connections, gaps, paths, recommendations | `memoryos_ml`, database |
| `backend/app/assistant` | Grounded answering and citation checks | retrieval, `llm` |
| `backend/app/llm` | Provider adapters behind one interface | provider SDKs |
| `backend/app/auth` | Password hashing, JWTs, refresh rotation | database |
| `backend/app/db` | Models and sessions | none |
| `frontend` | Web application | HTTP API only |
| `backend/Dockerfile`, `frontend/Dockerfile`, `docker-compose.yml`, `render.yaml` | Containers, proxy, deployment manifests | none |

## Ingestion pipeline

```mermaid
sequenceDiagram
  participant U as User
  participant A as API
  participant Q as Queue
  participant W as Worker
  participant D as PostgreSQL
  U->>A: POST /documents (file)
  A->>A: validate type, magic bytes, size
  A->>D: SHA-256 lookup (duplicate → 409)
  A->>D: store bytes, status=queued, version
  A->>Q: enqueue
  A-->>U: 202 document
  Q->>W: process
  W->>W: extract text, chunk, screen for prompt injection
  W->>W: embed chunks (Sentence Transformers)
  W->>D: chunks, vectors, tsvector
  W->>W: entities, relations, candidate memories
  W->>D: merge into graph and memory store
  W->>W: NLI against similar memories
  W->>D: contradictions, confidence, status=ready
  W->>D: refresh topics and document links
```

* **Duplicates** are matched on content hash per user. Near duplicates are matched on
  document-embedding similarity and reported, never silently dropped.
* **Versions**: uploading changed content under an existing file name creates a new version
  in the same series. Only the current version is searchable. Memories that were supported
  solely by the old version are marked `outdated`.

## Retrieval

```mermaid
flowchart LR
  Q[Question] --> U[Query understanding<br/>intent · time range · follow-up resolution]
  U --> V[pgvector cosine top 40]
  U --> B[BM25 in SQL top 40]
  V --> F[Reciprocal rank fusion]
  B --> F
  F --> C[Cross-encoder rerank]
  C --> O[Ranked evidence]
```

BM25 is computed exactly, in SQL, from the lexeme positions in a generated `tsvector`
column. There is no separate search index to keep in step, so results are transactional and
identical for every worker.

Vector search scans a user's passages exactly while there are 20,000 or fewer: that takes a few
milliseconds and cannot miss anything. Larger libraries use an HNSW index, with iterative scans
where pgvector supports them (0.8 and later), so that filtering by user does not starve the
result set.

Passages are embedded and reranked together with their document title and heading. A paragraph
rarely repeats what its document is about, and adding this context raised the reranker's MRR on
the evaluation corpus from 0.945 to 0.980.

## Memory model

A memory is one self-contained statement with a kind (`fact`, `definition`, `event`,
`preference`, `note`), evidence rows pointing at exact excerpts, and two scores.

**Importance** (how much it matters) is a weighted sum of salience at extraction, breadth of
supporting documents, graph centrality of its entities and use in answers, with
exponential decay on the time since it was last used.

**Confidence** (how well it is supported) combines evidence by noisy-OR so that independent
documents count and repeats within one document count less, then discounts for open
contradictions. See `ml/memoryos_ml/scoring.py` for the formulas.

**Contradictions** are proposed only between memories that are semantically close and have the same
grammatical subject, then confirmed by an NLI cross-encoder run in both directions. The subject
check matters: without it, NLI flags pairs such as "light roasts ..." and "dark roasts ...". The user resolves them
by keeping one side, keeping both, or dismissing.

## Concepts and relations

spaCy supplies people, organisations, places and works. Domain concepts, which general NER does
not know, are mined from noun phrases and ranked by frequency, length and use in headings.
Relations come from dependency parses ("X requires Y", "X is a type of Y"). Two concepts that share
a sentence are also linked, as `related_to`, when they do so repeatedly or are close in meaning.
Every relation keeps the sentence it came from.

## Grounded answers

Questions about the library itself ("What topics have I discussed most?", "What did I add last
week?", "What do I struggle with?") are computed from the database. All others follow these steps.


1. Retrieve chunks, memories and past conversation turns.
2. If the best reranker score is under the abstention threshold, say that nothing stored
   supports an answer. The LLM is not called.
3. Generate with the configured provider. The `extractive` provider needs no LLM: it selects
   source sentences directly.
4. Split the answer into sentences and check each one against the sources with NLI.
   Unsupported sentences are removed; the check results are returned to the client.

A supported sentence is not necessarily a relevant one. When the best source is only loosely
related, or a key word of the question appears in none of them, the answer says so. [EVALUATION.md](EVALUATION.md) reports how often this goes wrong.

Answers appear only after step 4. The stream carries progress events, not unverified tokens.

## Database schema

```mermaid
erDiagram
  users ||--o{ documents : owns
  users ||--o{ refresh_tokens : has
  documents ||--o{ chunks : contains
  users ||--o{ memories : owns
  memories ||--o{ memory_evidence : "supported by"
  chunks ||--o{ memory_evidence : cites
  memories }o--o{ entities : mentions
  entities ||--o{ entity_mentions : appears
  chunks ||--o{ entity_mentions : in
  entities ||--o{ relations : source
  relations ||--o{ relation_evidence : "supported by"
  memories ||--o{ contradictions : conflicts
  users ||--o{ topics : has
  topics ||--o{ chunks : groups
  users ||--o{ conversations : has
  conversations ||--o{ messages : contains
  users ||--o{ retrieval_events : logs
  users ||--o{ activity : logs
  documents ||--o{ document_links : connects
```

Every table holding user data carries `user_id`, and every query filters on it. Migrations live
in `backend/alembic/versions`; models in `backend/app/db/models.py`.

## API contract

All routes are under `/api/v1`. The OpenAPI document is at `/api/openapi.json`, with an
interactive view at `/api/docs`. Errors use `{"detail": "..."}`.

| Area | Routes |
|---|---|
| Auth | `POST /auth/register` `/auth/login` `/auth/refresh` `/auth/logout`, `GET/PATCH/DELETE /auth/me`, `POST /auth/password` |
| Documents | `POST/GET /documents`, `POST /documents/note`, `GET/PATCH/DELETE /documents/{id}`, `/{id}/chunks`, `/{id}/versions`, `/{id}/related`, `/{id}/file`, `POST /{id}/reprocess` |
| Memories | `GET/POST /memories`, `GET /memories/timeline`, `GET/PATCH/DELETE /memories/{id}`, `POST /memories/bulk-delete` |
| Search | `POST /search` |
| Graph | `GET /graph`, `/graph/entities`, `/graph/entities/{id}`, `/graph/path`, `DELETE /graph/entities/{id}` |
| Assistant | `POST /assistant/ask` (SSE), `GET /conversations`, `GET/PATCH/DELETE /conversations/{id}` |
| Discoveries | `GET /discoveries/connections` `/topics` `/gaps` `/contradictions` `/recommendations` `/learning-path`, `POST /discoveries/refresh`, `POST /discoveries/contradictions/{id}/resolve` |
| Dashboard | `GET /dashboard` |
| Settings | `GET/PATCH /settings`, `GET /settings/export` |
| Health | `GET /health`, `GET /health/ready` |

## Security model

| Threat | Control |
|---|---|
| Cross-user access | `user_id` predicate in every query; foreign IDs return 404; covered by isolation tests |
| Credential theft | Argon2id hashes; 15-minute access tokens held in memory only |
| Refresh token theft | httpOnly, SameSite=Strict cookie; stored hashed; rotated on use; reuse revokes the family |
| Brute force | Rate limits on authentication, by address and account |
| Malicious uploads | Extension allow-list, magic-byte checks, size, page and decompression limits |
| Prompt injection in documents | Passages are screened at ingestion; flagged ones are withheld from memory extraction and the LLM; document titles are screened before they reach a prompt; sources are fenced as data; output is checked against sources and rendered without raw HTML or remote images |
| Data retention | Deleting a document, memory or account cascades to all derived data |

## Key decisions

| Decision | Reason | Trade-off |
|---|---|---|
| PostgreSQL for vectors, keywords and graph | One transactional store; isolation enforced in one place | A dedicated vector store would scale further |
| Extractive provider by default | Works without a key, cannot invent facts | Less fluent than an LLM |
| Local 384-dimension embeddings | Fast on CPU, private | Changing the model's dimension requires a migration and re-embedding |
| Pluggable job backend (`rq`, `thread`, `inline`) | Same code on a worker cluster or one small instance | `thread` shares CPU with requests |
| Refresh cookie needs a same-origin API | Avoids storing long-lived tokens in JavaScript | The host must proxy `/api` |
