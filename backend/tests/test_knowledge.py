"""Memory, retrieval, graph and discovery, end to end through the API."""

from datetime import UTC, datetime, timedelta

import pytest
from samples import ML_BASICS, NEURAL_NETS, SOURDOUGH
from sqlalchemy import text

from app.db.session import get_engine
from app.retrieval.engine import fuse
from app.retrieval.understanding import parse, resolve_follow_up


@pytest.fixture
def library(account):
    for name, body in (("ml.md", ML_BASICS), ("nn.md", NEURAL_NETS), ("bread.md", SOURDOUGH)):
        assert account.upload(name, body).status_code == 202
    return account


def entity(account, name):
    found = account.get("/graph/entities", params={"q": name}).json()
    return next(e for e in found if e["name"].lower() == name.lower())


# -- query understanding -----------------------------------------------------------------
NOW = datetime(2025, 3, 12, 15, tzinfo=UTC)  # a Wednesday


@pytest.mark.parametrize(
    ("q", "since", "until"),
    [
        ("What did I learn last month?", datetime(2025, 2, 1), datetime(2025, 3, 1)),
        ("notes from last week", datetime(2025, 3, 3), datetime(2025, 3, 10)),
        ("What did I upload in January?", datetime(2025, 1, 1), datetime(2025, 2, 1)),
        ("What did I read in December?", datetime(2024, 12, 1), datetime(2025, 1, 1)),
        ("anything from the past 3 days", datetime(2025, 3, 9), None),
        ("What happened in March 1969?", None, None),
        ("What may happen to overfitted models?", None, None),
    ],
)
def test_time_ranges(q, since, until):
    p = parse(q, NOW)
    assert p.since == (since and since.replace(tzinfo=UTC))
    assert p.until == (until and until.replace(tzinfo=UTC))


@pytest.mark.parametrize(
    ("q", "intent", "search"),
    [
        ("What did I learn about neural networks?", "answer", "neural networks"),
        ("Find all documents related to deep learning.", "list_documents", "deep learning"),
        ("What topics do I repeatedly struggle with?", "struggles", None),
        ("What topics have I discussed most frequently?", "topics", None),
        ("What did I learn last week?", "activity", None),
        ("What did I learn about sleep last week?", "answer", "sleep"),
        ("What is the difference between bagging and boosting?", "compare", None),
        ("Explain the difference between the two concepts I studied last month.", "compare", None),
    ],
)
def test_intents(q, intent, search):
    p = parse(q, NOW)
    assert p.intent == intent
    if search:
        assert p.search_text == search


def test_compare_terms():
    assert parse("What is the difference between bagging and the boosting?").compare == [
        "bagging", "boosting"]  # fmt: skip


def test_follow_ups():
    assert resolve_follow_up("Why does it matter?", ["What is dropout?"]).startswith(
        "What is dropout"
    )
    q = "How is sourdough bread leavened?"
    assert resolve_follow_up(q, ["What is dropout?"]) == q


def test_rank_fusion_prefers_agreement():
    scores = fuse(["a", "b", "c"], ["b", "d"])
    assert max(scores, key=scores.get) == "b"


# -- search ------------------------------------------------------------------------------
@pytest.mark.parametrize("mode", ["hybrid", "vector", "keyword"])
def test_search_modes(library, mode):
    r = library.post("/search", json={"query": "What does backpropagation compute?", "mode": mode})
    top = r.json()["hits"][0]
    assert "Backpropagation" in top["text"] and top["title"] == "Neural Networks"
    assert top["score"] > 0.5


def test_search_matches_meaning_without_shared_words(library):
    hits = library.post("/search", json={"query": "baking loaves with natural microbes"}).json()[
        "hits"
    ]
    assert hits[0]["title"] == "Sourdough"


def test_search_filters(library):
    docs = {d["title"]: d["id"] for d in library.get("/documents").json()["items"]}
    body = {"query": "overfitting", "document_ids": [docs["Sourdough"]]}
    assert {h["title"] for h in library.post("/search", json=body).json()["hits"]} == {"Sourdough"}
    body = {"query": "overfitting", "until": (datetime.now(UTC) - timedelta(days=1)).isoformat()}
    assert library.post("/search", json=body).json()["hits"] == []


def test_keyword_search_survives_punctuation(library):
    for q in ("' OR 1=1 --", "a & b | !c", ":::", "50% \\"):
        assert library.post("/search", json={"query": q, "mode": "keyword"}).status_code == 200


def test_bm25_matches_reference(library):
    """The SQL ranking agrees with a direct implementation of the formula."""
    import math

    from app.db.session import session_scope
    from app.retrieval.engine import _BM25

    with session_scope() as db:
        rows = db.execute(
            text("SELECT id, word_count, tsvector_to_array(tsv) FROM chunks WHERE user_id = :u"),
            {"u": library.id},
        ).all()
        tf = {
            (i, lex): n
            for i, lex, n in db.execute(
                text(
                    "SELECT c.id, t.lexeme, cardinality(t.positions) FROM chunks c, unnest(c.tsv) t WHERE user_id = :u"
                ),
                {"u": library.id},
            )
        }
        terms = ["overfit", "network"]
        n, avg = len(rows), sum(r[1] for r in rows) / len(rows)
        expected = {}
        for i, dl, _ in rows:
            s = 0.0
            for t in terms:
                f, df = tf.get((i, t), 0), sum((r[0], t) in tf for r in rows)
                s += (
                    math.log(1 + (n - df + 0.5) / (df + 0.5))
                    * f
                    * 2.2
                    / (f + 1.2 * (0.25 + 0.75 * dl / avg))
                )
            if s:
                expected[i] = s
        sql = _BM25.format(table="chunks", length="t.word_count", active="t.active", restrict="")
        got = {
            r.id: r.score
            for r in db.execute(
                text(sql),
                {
                    "query": "overfitting networks",
                    "user_id": library.id,
                    "k1": 1.2,
                    "b": 0.75,
                    "limit": 99,
                },
            )
        }
    assert got == pytest.approx(expected)


# -- memory --------------------------------------------------------------------------------
def test_memories_have_evidence_and_scores(library):
    items = library.get("/memories", params={"limit": 100}).json()["items"]
    event = next(m for m in items if "Rosenblatt" in m["content"])
    assert event["kind"] == "event" and event["event_date"] == "1958"
    assert event["evidence"][0]["document_title"] == "Machine Learning Basics"
    assert all(0 < m["confidence"] < 1 and 0 < m["importance"] <= 1 for m in items)


def test_independent_sources_raise_confidence(account):
    account.upload("a.md", "# Tea\n\nGreen tea contains caffeine and antioxidants.\n")
    before = account.get("/memories").json()["items"][0]
    account.upload(
        "b.md",
        "# Drinks\n\nGreen tea contains caffeine and antioxidants. Water is a clear drink that contains no caffeine.\n",
    )
    after = account.get(f"/memories/{before['id']}").json()
    assert len(after["evidence"]) == 2
    assert after["confidence"] > before["confidence"]


def contradicting(account):
    account.upload(
        "a.md", "# Perceptron\n\nThe perceptron was introduced by Frank Rosenblatt in 1958.\n"
    )
    account.upload(
        "b.md", "# History\n\nThe perceptron was introduced by Frank Rosenblatt in 1962.\n"
    )
    found = account.get("/discoveries/contradictions").json()
    assert len(found) == 1
    return found[0]


def test_contradiction_is_found_and_resolved(account):
    c = contradicting(account)
    assert {"1958", "1962"} == {
        w for m in (c["memory_a"], c["memory_b"]) for w in ("1958", "1962") if w in m["content"]
    }
    assert "1958" in c["explanation"] and c["memory_a"]["contradicted"]
    low = c["memory_a"]["confidence"]
    path = f"/discoveries/contradictions/{c['id']}/resolve"
    assert account.post(path, json={"action": "keep_a"}).status_code == 204
    assert account.get(f"/memories/{c['memory_a']['id']}").json()["confidence"] > low
    assert account.get(f"/memories/{c['memory_b']['id']}").json()["status"] == "outdated"
    assert account.get("/discoveries/contradictions").json() == []
    assert account.post(path, json={"action": "keep_a"}).status_code == 409


def test_unrelated_statements_do_not_contradict(library):
    assert library.get("/discoveries/contradictions").json() == []


def test_memory_crud(library):
    r = library.post(
        "/memories", json={"content": "Overfitting is my weakest topic.", "kind": "note"}
    )
    assert r.status_code == 201
    m = r.json()
    assert m["origin"] == "manual" and m["confidence"] >= 0.8
    assert "Overfitting" in {e["name"] for e in m["entities"]}
    assert (
        library.post("/memories", json={"content": "overfitting is my weakest topic."}).status_code
        == 409
    )
    r = library.patch(
        f"/memories/{m['id']}", json={"pinned": True, "content": "Overfitting is now clear to me."}
    )
    assert r.json()["pinned"] and r.json()["importance"] >= 0.9
    r = library.patch(f"/memories/{m['id']}", json={"status": "outdated"})
    assert r.json()["status"] == "outdated"
    found = library.post("/search", json={"query": "overfitting is now clear"}).json()["memories"]
    assert m["id"] not in {h["id"] for h in found}
    assert library.delete(f"/memories/{m['id']}").status_code == 204
    assert library.get(f"/memories/{m['id']}").status_code == 404


def test_editing_a_memory_can_reveal_a_contradiction(account):
    account.upload(
        "a.md", "# Perceptron\n\nThe perceptron was introduced by Frank Rosenblatt in 1958.\n"
    )
    account.post("/memories", json={"content": "The perceptron was introduced in 1971."})
    assert len(account.get("/discoveries/contradictions").json()) == 1


def test_timeline(library):
    periods = library.get("/memories/timeline", params={"bucket": "day"}).json()
    assert len(periods) == 1
    assert len(periods[0]["documents"]) == 3 and periods[0]["memories"] > 5
    assert periods[0]["concepts"] and periods[0]["highlights"]


# -- graph ----------------------------------------------------------------------------------
def test_graph_matches_the_text(library):
    g = library.get("/graph", params={"limit": 200}).json()
    names = {n["id"]: n["name"].lower() for n in g["nodes"]}
    triples = {(names[e["source"]], e["type"], names[e["target"]]) for e in g["edges"]}
    assert ("machine learning", "includes", "supervised learning") in triples
    assert ("supervised learning", "includes", "classification") in triples


def test_graph_neighbourhood_detail_and_path(library):
    ml = entity(library, "Machine Learning")
    around = library.get("/graph", params={"centre": ml["id"], "include_documents": True}).json()
    assert "document" in {n["type"] for n in around["nodes"]}
    detail = library.get(f"/graph/entities/{ml['id']}").json()
    assert detail["relations"][0]["evidence"][0]["excerpt"]
    assert detail["documents"] and detail["memories"]
    end = entity(library, "Classification")
    path = library.get("/graph/path", params={"start": ml["id"], "end": end["id"]}).json()
    assert [n["name"].lower() for n in path["nodes"]] == [
        "machine learning", "supervised learning", "classification"]  # fmt: skip


# -- discovery -------------------------------------------------------------------------------
def test_connections_link_related_documents(library):
    links = library.get("/discoveries/connections").json()
    pairs = {frozenset((x["a"]["title"], x["b"]["title"])) for x in links}
    assert frozenset(("Machine Learning Basics", "Neural Networks")) in pairs
    assert not any("Sourdough" in p for p in pairs)
    link = next(x for x in links if "Overfitting" in x["shared"])
    assert link["a"]["excerpt"] and link["b"]["excerpt"]


def test_topics_cover_documents(library):
    topics = library.get("/discoveries/topics").json()
    assert topics and all(t["label"] and t["passages"] >= 2 for t in topics)


def test_gaps_report_thin_concepts_and_unanswered_questions(library):
    for _ in range(2):
        library.post("/search", json={"query": "What is quantum chromodynamics?"})
    gaps = library.get("/discoveries/gaps").json()
    assert gaps["questions"][0]["question"] == "What is quantum chromodynamics?"
    assert gaps["questions"][0]["times"] == 2
    assert all(g["depth"] <= 0.6 and g["reasons"] for g in gaps["concepts"])


def test_recommendations_and_learning_path(library):
    recs = library.get("/discoveries/recommendations").json()
    assert recs and all(r["related_to"] for r in recs)
    target = entity(library, "Classification")
    steps = library.get("/discoveries/learning-path", params={"target": target["id"]}).json()
    names = [s["name"].lower() for s in steps]
    assert (
        names.index("machine learning")
        < names.index("supervised learning")
        < names.index("classification")
    )
    assert next(s for s in steps if s["role"] == "target")["documents"]


# -- dashboard -------------------------------------------------------------------------------
def test_dashboard_counts_are_real(library):
    library.post("/search", json={"query": "What does backpropagation compute?"})
    d = library.get("/dashboard").json()
    assert d["totals"]["documents"] == 3
    assert d["totals"]["memories"] == library.get("/memories").json()["total"]
    assert (
        d["growth"][-1]["memories"] == d["totals"]["memories"] and d["growth"][0]["memories"] == 0
    )
    assert d["retrieval"]["questions"] == 1 and d["retrieval"]["answered"] == 1
    assert len(d["activity"]) == 3


def test_empty_account(account):
    assert account.get("/dashboard").json()["totals"]["documents"] == 0
    assert account.get("/graph").json()["nodes"] == []
    for path in ("connections", "topics", "recommendations", "contradictions"):
        assert account.get(f"/discoveries/{path}").json() == []
    assert account.post("/search", json={"query": "anything at all"}).json()["hits"] == []


# -- isolation -------------------------------------------------------------------------------
def test_no_cross_user_access(library, other_account):
    doc = library.get("/documents").json()["items"][0]["id"]
    mem = library.get("/memories").json()["items"][0]["id"]
    ent = library.get("/graph").json()["nodes"][0]["id"]
    o = other_account
    for path in (
        f"/documents/{doc}", f"/documents/{doc}/chunks", f"/documents/{doc}/file",
        f"/documents/{doc}/versions", f"/documents/{doc}/related", f"/memories/{mem}",
        f"/graph/entities/{ent}", f"/graph?centre={ent}", f"/graph/path?start={ent}&end={ent}",
        f"/discoveries/learning-path?target={ent}",
    ):  # fmt: skip
        assert o.get(path).status_code == 404, path
    assert o.delete(f"/documents/{doc}").status_code == 404
    assert o.delete(f"/memories/{mem}").status_code == 404
    assert o.delete(f"/graph/entities/{ent}").status_code == 404
    assert o.patch(f"/documents/{doc}", json={"title": "x"}).status_code == 404
    assert o.patch(f"/memories/{mem}", json={"pinned": True}).status_code == 404
    assert o.post(f"/documents/{doc}/reprocess").status_code == 404
    assert o.post("/memories/bulk-delete", json={"ids": [mem]}).json() == {"deleted": 0}
    body = {"query": "machine learning", "document_ids": [doc]}
    r = o.post("/search", json=body).json()
    assert r["hits"] == [] and r["memories"] == []
    assert o.get("/memories", params={"document_id": doc}).json()["total"] == 0
    assert library.get(f"/memories/{mem}").status_code == 200


def test_same_file_for_two_users_is_not_a_duplicate(library, other_account):
    assert other_account.upload("ml.md", ML_BASICS).status_code == 202


def test_every_user_table_is_emptied_on_account_deletion(library):
    r = library.http.request("DELETE", "/api/v1/auth/me", json={"password": library.password})
    assert r.status_code == 204
    with get_engine().connect() as conn:
        tables = conn.scalars(
            text(
                "SELECT table_name FROM information_schema.columns WHERE column_name = 'user_id' AND table_schema = 'public'"
            )
        ).all()
        assert len(tables) >= 14
        for t in tables:
            n = conn.scalar(text(f"SELECT count(*) FROM {t} WHERE user_id = :u"), {"u": library.id})
            assert n == 0, t
