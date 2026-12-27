"""Evaluation runner. Each suite writes results/<suite>.json.

    python run.py load                    ingest the corpus through the real pipeline
    python run.py retrieval               ranking quality by strategy, and latency
    python run.py answers --provider X    correctness, faithfulness and abstention
    python run.py listing                 finding every document about a topic
    python run.py contradictions          detection quality, with and without the subject check
    python run.py scifact                 public benchmark (downloads BEIR SciFact)

Needs EVAL_DATABASE_URL pointing at an empty PostgreSQL database with pgvector.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import uuid
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
BACKEND = HERE.parents[1] / "backend"
sys.path[:0] = [str(BACKEND), str(HERE)]
os.environ.setdefault("JWT_SECRET", "evaluation-only-secret-not-used-anywhere")
os.environ["DATABASE_URL"] = os.environ.get(
    "EVAL_DATABASE_URL", "postgresql+psycopg://memoryos:memoryos@localhost:5432/memoryos_eval"
)
os.environ.update(JOB_BACKEND="inline", REDIS_URL="", LOG_LEVEL="WARNING")

from metrics import mean, ndcg_at, percentile, precision_at, recall_at, reciprocal_rank  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

from app.db.models import Chunk, Document, User  # noqa: E402
from app.db.session import session_scope  # noqa: E402
from app.retrieval import engine as retrieval  # noqa: E402
from memoryos_ml.chunking import in_context  # noqa: E402
from memoryos_ml.contradiction import THRESHOLD, comparable, contradiction_scores  # noqa: E402
from memoryos_ml.models import ModelConfig, ModelRegistry, get_models  # noqa: E402

DATA = json.loads((HERE / "queries.json").read_text())
STRATEGIES = {
    "BM25": {"mode": "keyword", "rerank": False},
    "Vector": {"mode": "vector", "rerank": False},
    "Hybrid (RRF)": {"mode": "hybrid", "rerank": False},
    "Hybrid + reranker": {"mode": "hybrid", "rerank": True},
}


def save(name: str, result: dict) -> None:
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / f"{name}.json").write_text(
        json.dumps(result, indent=1, ensure_ascii=False) + "\n"
    )
    shown = {k: v for k, v in result.items() if k != "details"}
    print(json.dumps(shown, indent=1, ensure_ascii=False))


def new_user(email: str) -> uuid.UUID:
    with session_scope() as db:
        db.execute(text("DELETE FROM users WHERE email = :e"), {"e": email})
        user = User(id=uuid.uuid4(), email=email, name="Evaluation", password_hash="!")
        db.add(user)
        return user.id


def user_id(email: str) -> uuid.UUID:
    with session_scope() as db:
        return db.scalars(select(User.id).where(User.email == email)).one()


CORPUS_USER, SCIFACT_USER = "corpus@evaluation.invalid", "scifact@evaluation.invalid"


def load(_) -> None:
    from app.services.documents import add

    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)
    uid = new_user(CORPUS_USER)
    for path in sorted((HERE / "corpus").glob("*.md")):
        with session_scope() as db:
            doc = add(db, uid, path.name, path.read_bytes())
            assert doc.status == "ready", (path, doc.error)
    print("loaded", len(list((HERE / "corpus").glob("*.md"))), "documents")


def _flat(s: str) -> str:
    return re.sub(r"\s+", " ", s)


def retrieval_suite(_) -> None:
    uid = user_id(CORPUS_USER)
    get_models().warm_up()
    with session_scope() as db:
        chunks = {
            c.id: _flat(c.text) for c in db.scalars(select(Chunk).where(Chunk.user_id == uid))
        }
        out: dict = {"chunks": len(chunks), "queries": len(DATA["answerable"]), "strategies": {}}
        misses = []
        # Design choices were made on the even-numbered questions only.
        splits: dict = defaultdict(list)
        for name, options in STRATEGIES.items():
            rows, times = [], []
            for n, q in enumerate(DATA["answerable"]):
                relevant = {i for i, t in chunks.items() if any(s in t for s in q["spans"])}
                assert relevant, q["question"]
                start = time.perf_counter()
                hits = retrieval.search_chunks(db, uid, q["question"], k=10, **options).hits
                times.append((time.perf_counter() - start) * 1000)
                gains = [int(h.id in relevant) for h in hits]
                rows.append((gains, len(relevant), q["category"]))
                splits[name, "development" if n % 2 == 0 else "held out"].append(
                    reciprocal_rank(gains)
                )
                if options["rerank"] and not gains[0]:
                    misses.append(
                        {
                            "question": q["question"],
                            "rank": gains.index(1) + 1 if 1 in gains else None,
                        }
                    )
            out["strategies"][name] = {
                "P@1": mean(precision_at(g, 1) for g, _, _ in rows),
                "P@3": mean(precision_at(g, 3) for g, _, _ in rows),
                "R@3": mean(recall_at(g, 3, n) for g, n, _ in rows),
                "R@10": mean(recall_at(g, 10, n) for g, n, _ in rows),
                "MRR": mean(reciprocal_rank(g) for g, _, _ in rows),
                "nDCG@10": mean(ndcg_at(g, 10, n) for g, n, _ in rows),
                "MRR paraphrase": mean(reciprocal_rank(g) for g, _, c in rows if c == "paraphrase"),
                "MRR held out": mean(splits[name, "held out"]),
                "p50 ms": percentile(times, 0.5),
                "p95 ms": percentile(times, 0.95),
            }

        # Separation between answerable and unanswerable questions, used to set the threshold.
        def best(q):
            hits = retrieval.search_chunks(db, uid, q, k=1).hits
            return hits[0].score if hits else 0.0

        good = [best(q["question"]) for q in DATA["answerable"]]
        bad = [best(q) for q in DATA["unanswerable"]]
        out["abstention thresholds"] = [
            {
                "threshold": t,
                "answerable kept": mean(int(s >= t) for s in good),
                "unanswerable stopped": mean(int(s < t) for s in bad),
            }
            for t in (0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 0.7)
        ]
        out["details"] = {"not first with reranker": misses}
    save("retrieval", out)


def answers(args) -> None:
    from app.assistant import engine as assistant
    from memoryos_ml.faithfulness import check_answer

    uid = user_id(CORPUS_USER)
    with session_scope() as db:
        db.get_one(User, uid).settings = {"llm_provider": args.provider}
        db.execute(text("DELETE FROM conversations WHERE user_id = :u"), {"u": uid})
    # A different, larger NLI model judges the answers, so the system does not mark its own work.
    judge = ModelRegistry(ModelConfig(nli="cross-encoder/nli-deberta-v3-base"))
    rows = []
    held_out = set(DATA["unanswerable_held_out"])
    questions = [(q["question"], q) for q in DATA["answerable"]] + [
        (q, None) for q in DATA["unanswerable"] + DATA["unanswerable_held_out"]
    ]
    questions = questions[args.part :: args.parts]
    for question, spec in questions:
        *_, last = assistant.ask(uid, question)
        message = last["message"]
        meta, body = message["meta"], message["content"]
        row = {
            "question": question, "answerable": spec is not None, "answer": body,
            "held_out": question in held_out,
            "abstained": meta["abstained"], "removed": meta["removed"], "notice": meta["notice"],
            "ms": meta["latency_ms"],
        }  # fmt: skip
        if spec and not meta["abstained"]:
            row["correct"] = all(any(o.lower() in body.lower() for o in g) for g in spec["must"])
            cited = {int(n) for n in re.findall(r"\[(\d+)\]", body)}
            sources = message["sources"]
            row["cites_right_source"] = any(
                any(s in _flat(sources[n - 1]["excerpt"]) for s in spec["spans"])
                or any(g.lower() in sources[n - 1]["excerpt"].lower() for g in spec["must"][0])
                for n in cited
            )
        if not meta["abstained"] and not meta["computed"]:
            sources = [f"{s['heading'] or ''}. {s['excerpt']}" for s in message["sources"]]
            checks = check_answer(judge.nli, body, sources)
            row["faithful"] = [c.supported for c in checks]
            row["unfaithful"] = [c.text for c in checks if not c.supported]
        rows.append(row)
    name = f"answers-{args.provider}" + (f"-part{args.part}" if args.parts > 1 else "")
    save(
        name,
        {"rows": len(rows), "details": rows} if args.parts > 1 else summarise(rows, args.provider),
    )


def summarise(rows: list[dict], provider: str) -> dict:
    good, bad = [r for r in rows if r["answerable"]], [r for r in rows if not r["answerable"]]
    given = [r for r in good if not r["abstained"]]
    sentences = [s for r in rows for s in r.get("faithful", [])]
    groups = {
        "unanswerable": [r for r in bad if not r["held_out"]],
        "unanswerable, held out": [r for r in bad if r["held_out"]],
    }
    return {
        "provider": provider,
        "answerable": len(good),
        "answered": mean(int(not r["abstained"]) for r in good),
        "correct (all answerable)": mean(int(r.get("correct", False)) for r in good),
        "correct (when answered)": mean(int(r["correct"]) for r in given),
        "cites the right source": mean(int(r["cites_right_source"]) for r in given),
        "faithful sentences (independent judge)": mean(int(s) for s in sentences),
        "sentences judged": len(sentences),
        "answered with a warning (answerable)": mean(int(bool(r["notice"])) for r in given),
        **{
            name: {
                "questions": len(group),
                "declined": mean(int(r["abstained"]) for r in group),
                "declined or warned": mean(int(r["abstained"] or bool(r["notice"])) for r in group),
            }
            for name, group in groups.items()
        },
        "sentences removed by the checker": sum(len(r["removed"]) for r in rows),
        "p50 ms": percentile([r["ms"] for r in rows], 0.5),
        "p95 ms": percentile([r["ms"] for r in rows], 0.95),
        "details": rows,
    }


def merge(args) -> None:
    parts = sorted((HERE / "results").glob(f"answers-{args.provider}-part*.json"))
    rows = [r for p in parts for r in json.loads(p.read_text())["details"]]
    save(f"answers-{args.provider}", summarise(rows, args.provider))
    for p in parts:
        p.unlink()


def listing(_) -> None:
    """Which documents "Find all documents about X" returns, against hand-made labels."""
    from app.assistant import engine as assistant

    uid = user_id(CORPUS_USER)
    out: dict = {"threshold": assistant.ABOUT_TOPIC, "details": {}}
    with session_scope() as db:
        names = {
            str(d.id): Path(d.filename).stem
            for d in db.scalars(select(Document).where(Document.user_id == uid))
        }
    for split in ("listing", "listing_held_out"):
        tp = found = wanted = empty_right = 0
        for topic, labels in DATA[split].items():
            *_, last = assistant.ask(uid, f"Find all documents related to {topic}.")
            message = last["message"]
            got = (
                set()
                if message["meta"]["abstained"]
                else {names[s["document_id"]] for s in message["sources"]}
            )
            tp += len(got & set(labels))
            found += len(got)
            wanted += len(labels)
            empty_right += not labels and not got
            if got != set(labels):
                out["details"][topic] = {
                    "missed": sorted(set(labels) - got),
                    "wrong": sorted(got - set(labels)),
                }
        out["held out" if split.endswith("held_out") else "development"] = {
            "topics": len(DATA[split]),
            "precision": round(tp / max(found, 1), 4),
            "recall": round(tp / wanted, 4),
            "topics not in the library, correctly empty": (
                f"{empty_right} of {sum(not v for v in DATA[split].values())}"
            ),
        }
    save("listing", out)


def contradictions(_) -> None:
    nlp = get_models().nlp()
    out: dict = {"threshold": THRESHOLD, "details": {}}
    for split in ("contradiction_pairs", "contradiction_pairs_held_out"):
        pairs = DATA[split]
        name = "held out" if split.endswith("held_out") else "development"
        gate = [comparable(nlp(p["a"]), nlp(p["b"])) for p in pairs]
        out[name] = {"pairs": len(pairs)}
        for size in ("xsmall", "small"):
            nli = ModelRegistry(ModelConfig(nli=f"cross-encoder/nli-deberta-v3-{size}")).nli
            scores = contradiction_scores(nli, [(p["a"], p["b"]) for p in pairs])
            for label, use_gate in (("NLI only", False), ("NLI + subject check", True)):
                said = [
                    bool(s >= THRESHOLD and (g or not use_gate))
                    for s, g in zip(scores, gate, strict=True)
                ]
                tp = sum(s and p["contradicts"] for s, p in zip(said, pairs, strict=True))
                precision = tp / max(sum(said), 1)
                recall = tp / sum(p["contradicts"] for p in pairs)
                out[name][f"{size}, {label}"] = {
                    "precision": round(precision, 4),
                    "recall": round(recall, 4),
                    "F1": round(2 * precision * recall / max(precision + recall, 1e-9), 4),
                }
                if use_gate:
                    out["details"][f"{name}, {size}"] = [
                        {**p, "score": round(float(x), 3), "same subject": g}
                        for p, s, x, g in zip(pairs, said, scores, gate, strict=True)
                        if s != p["contradicts"]
                    ]
    save("contradictions", out)


def scifact(_) -> None:
    import pyarrow.parquet as pq
    from huggingface_hub import hf_hub_download

    folder = HERE / ".data" / "scifact"

    def fetch(repo: str, name: str) -> Path:
        path = folder / name
        return (
            path
            if path.exists()
            else Path(hf_hub_download(repo, name, repo_type="dataset", local_dir=folder))
        )

    corpus = pq.read_table(
        fetch("BeIR/scifact", "corpus/corpus-00000-of-00001.parquet")
    ).to_pylist()
    queries = pq.read_table(
        fetch("BeIR/scifact", "queries/queries-00000-of-00001.parquet")
    ).to_pylist()
    qrels: dict[str, set[str]] = {}
    for line in fetch("BeIR/scifact-qrels", "test.tsv").read_text().splitlines()[1:]:
        q, d, score = line.split("\t")
        if int(score) > 0:
            qrels.setdefault(q, set()).add(d)

    uid = new_user(SCIFACT_USER)
    vectors = get_models().embed([in_context(d["title"], None, d["text"]) for d in corpus])
    with session_scope() as db:
        documents = [
            Document(
                id=uuid.uuid4(), user_id=uid, series_id=uuid.uuid4(), title=d["title"][:300],
                filename=d["_id"], file_type="txt", size_bytes=1, content_hash=d["_id"],
                content=b"-", status="ready", meta={}, tags=[],
            )
            for d in corpus
        ]  # fmt: skip
        db.add_all(documents)
        db.flush()
        db.add_all(
            Chunk(
                user_id=uid, document_id=x.id, ordinal=0, text=d["text"], heading=None,
                start_char=0, end_char=len(d["text"]), word_count=len(d["text"].split()),
                embedding=v,
            )
            for x, d, v in zip(documents, corpus, vectors, strict=True)
        )  # fmt: skip
    names = {x.id: x.filename for x in documents}
    test = [(q["text"], qrels[q["_id"]]) for q in queries if q["_id"] in qrels]
    out: dict = {"documents": len(corpus), "queries": len(test), "strategies": {}}
    with session_scope() as db:
        db.execute(text("ANALYZE chunks"))
        for name, options in STRATEGIES.items():
            rows, times = [], []
            for question, relevant in test:
                start = time.perf_counter()
                hits = retrieval.search_chunks(db, uid, question, k=10, **options).hits
                times.append((time.perf_counter() - start) * 1000)
                rows.append(([int(names[h.document_id] in relevant) for h in hits], len(relevant)))
            out["strategies"][name] = {
                "P@1": mean(precision_at(g, 1) for g, _ in rows),
                "R@10": mean(recall_at(g, 10, n) for g, n in rows),
                "MRR": mean(reciprocal_rank(g) for g, _ in rows),
                "nDCG@10": mean(ndcg_at(g, 10, n) for g, n in rows),
                "p50 ms": percentile(times, 0.5),
                "p95 ms": percentile(times, 0.95),
            }
    save("scifact", out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    suites = {
        "load": load, "retrieval": retrieval_suite, "answers": answers, "merge": merge,
        "listing": listing, "contradictions": contradictions, "scifact": scifact,
    }  # fmt: skip
    parser.add_argument("suite", choices=suites)
    parser.add_argument("--provider", default="extractive")
    parser.add_argument("--part", type=int, default=0, help="run every Nth question, from here")
    parser.add_argument(
        "--parts", type=int, default=1, help="split the questions between processes"
    )
    args = parser.parse_args()
    suites[args.suite](args)
