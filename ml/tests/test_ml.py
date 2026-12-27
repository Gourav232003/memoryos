"""Tests for the ML components, run against the real pretrained models."""

import numpy as np
import pytest

from memoryos_ml.chunking import PageSpan, chunk_text, split_sentences
from memoryos_ml.clustering import cluster_topics
from memoryos_ml.contradiction import comparable, contradiction_scores, explain
from memoryos_ml.entities import extract_entities, normalise
from memoryos_ml.faithfulness import check_answer
from memoryos_ml.memories import conversational_memories, extract_memories
from memoryos_ml.models import get_models
from memoryos_ml.recommend import ConceptFeatures, interest_profile, recommend
from memoryos_ml.relations import extract_relations
from memoryos_ml.scoring import confidence, importance

TEXT = """# Learning
Machine learning is a branch of artificial intelligence. Machine learning includes supervised
learning, unsupervised learning and reinforcement learning. Supervised learning includes
classification and regression. Regularization reduces overfitting.

## History
Frank Rosenblatt introduced the perceptron in 1958. Neural networks require training data.
"""


@pytest.fixture(scope="module")
def models():
    return get_models()


@pytest.fixture(scope="module")
def parsed(models):
    chunks = chunk_text(TEXT)
    return [models.nlp()(c.text) for c in chunks], [c.heading for c in chunks]


# -- chunking ---------------------------------------------------------------------------
def test_chunks_are_exact_slices_and_respect_budget():
    text = "# A\n" + " ".join(f"Sentence number {i} has a few words." for i in range(120))
    chunks = chunk_text(text, max_words=60)
    assert len(chunks) > 5
    for c in chunks:
        assert text[c.start : c.end] == c.text
        assert c.words <= 60
        assert c.heading == "A"


def test_chunking_loses_no_text():
    words = [f"w{i}." for i in range(500)]
    text = " ".join(words)
    joined = " ".join(c.text for c in chunk_text(text, max_words=40))
    assert set(words) <= set(joined.split())


def test_long_unpunctuated_text_is_split():
    chunks = chunk_text("word " * 1000, max_words=100)
    assert max(c.words for c in chunks) <= 100


def test_chunks_carry_page_numbers():
    text = "First page text here. " + "Second page text here."
    chunks = chunk_text(text, [PageSpan(1, 0, 22), PageSpan(2, 22, 99)])
    assert [c.page for c in chunks] == [1, 2]


def test_abbreviations_do_not_end_sentences():
    text = "Use a metric, e.g. Recall at ten. Dr. Smith agrees."
    assert len(split_sentences(text)) == 2


# -- entities and relations -------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "norm"),
    [
        ("Neural Networks", "neural network"),
        ("The user's studies", "the user study"),
        ("k-means", "k mean"),
        ("Statistics", "statistics"),
        ("bias", "bias"),
    ],
)
def test_normalise(raw, norm):
    assert normalise(raw) == norm


def test_entities(parsed):
    found = {e.norm: e for e in extract_entities(*parsed)}
    assert found["frank rosenblatt"].type == "person"
    assert found["machine learning"].type == "concept"
    assert {"supervised learning", "neural network", "overfitting"} <= set(found)


def test_relations(parsed):
    docs, _ = parsed
    known = {e.norm for e in extract_entities(*parsed)}
    triples = {(r.source, r.type, r.target) for r in extract_relations(docs, known)}
    assert ("artificial intelligence", "includes", "machine learning") in triples
    assert ("machine learning", "includes", "supervised learning") in triples
    assert ("supervised learning", "includes", "classification") in triples
    assert ("neural network", "requires", "training data") in triples


def test_vague_phrases_are_not_concepts(models):
    docs = [
        models.nlp()(
            "The usual sign is a training loss that keeps falling. Dropout switches off a random "
            "fraction of neurons. Arabica is grown at high altitude. Neil Armstrong walked on the "
            "Moon. If the learning rate is too high, training and validation errors grow."
        )
    ]
    found = {e.norm: e.type for e in extract_entities(docs)}
    assert {"training loss", "learning rate"} <= set(found)
    assert not {"usual sign", "sign", "training and validation error"} & set(found)
    assert found["neil armstrong"] == "person"
    assert found.get("arabica") in {None, "concept"} and found.get("moon") in {None, "concept"}


def test_one_shared_sentence_relates_only_close_concepts(models):
    docs = [models.nlp()("Light roasts and dark roasts both keep well next to a bicycle pump.")]
    known = {"light roast", "dark roast", "bicycle pump"}
    vectors = dict(zip(known, models.embed(list(known)), strict=True))
    pairs = {frozenset((r.source, r.target)) for r in extract_relations(docs, known, vectors)}
    assert pairs == {frozenset(("light roast", "dark roast"))}
    assert not extract_relations(docs, known)


def test_negated_relations_are_not_extracted(models):
    docs = [models.nlp()("Naive Bayes does not require gradient descent.")]
    known = {"naive bayes", "gradient descent"}
    assert not [r for r in extract_relations(docs, known) if r.type == "requires"]


# -- memories ---------------------------------------------------------------------------
def test_memory_extraction(parsed, models):
    docs, _ = parsed
    known = {e.norm: e.score for e in extract_entities(*parsed)}
    mems = extract_memories(docs, known, models.embed)
    by_text = {m.text: m for m in mems}
    event = by_text["Frank Rosenblatt introduced the perceptron in 1958."]
    assert event.kind == "event" and event.event_date == "1958"
    assert all(0 <= m.salience <= 1 for m in mems)


def test_dangling_sentences_are_not_memories(models):
    docs = [models.nlp()("It reduces overfitting in many neural networks today.")]
    assert extract_memories(docs, {"overfitting": 1.0}, models.embed) == []


def test_conversational_memories(models):
    nlp = models.nlp()
    got = conversational_memories(
        nlp(
            "I am preparing for a statistics exam. What is variance? Remember that my tutor is Ada."
        )
    )
    assert ("I am preparing for a statistics exam.", "preference") in got
    assert ("My tutor is Ada.", "note") in got
    assert len(got) == 2


# -- scoring ----------------------------------------------------------------------------
def test_confidence_rewards_independent_sources():
    one = confidence([[0.6]])
    repeated = confidence([[0.6, 0.6, 0.6]])
    independent = confidence([[0.6], [0.6], [0.6]])
    assert one < repeated < independent <= 0.99


def test_contradiction_lowers_confidence():
    assert confidence([[0.8]], [0.9]) < confidence([[0.8]])


def test_importance_decays_and_respects_pin():
    fresh = importance(0.5, 1, 0.2, 5, 0)
    stale = importance(0.5, 1, 0.2, 5, 400)
    assert stale < fresh
    assert importance(0.0, 1, 0.0, 0, 999, pinned=True) >= 0.9


# -- contradiction ----------------------------------------------------------------------
def test_contradiction_scoring(models):
    pairs = [
        ("The perceptron was introduced in 1958.", "The perceptron was introduced in 1962."),
        ("Caffeine improves alertness.", "Caffeine improves alertness in adults."),
    ]
    scores = contradiction_scores(models.nli, pairs)
    assert scores[0] > 0.8 > 0.3 > scores[1]


def test_comparable_requires_shared_subject(models):
    nlp = models.nlp()
    a = nlp("The perceptron was introduced in 1958.")
    b = nlp("The perceptron was introduced in 1962.")
    c = nlp("The transformer was introduced in 2017.")
    assert comparable(a, b)
    assert not comparable(a, c)
    batch = nlp("Batch gradient descent uses the whole training set for every update.")
    mini = nlp("Mini-batch gradient descent is the usual compromise, with batches of 32 examples.")
    assert not comparable(batch, mini)


def test_explanation_names_only_the_figures_that_differ():
    text = explain("Apollo 11 landed on 20 July 1969.", "Apollo 11 landed in July 1970.")
    assert text == "Different figures: 1969, 20 against 1970"


# -- clustering and recommendation --------------------------------------------------------
def test_topics_separate_subjects(models):
    texts = [
        "Neural networks learn by gradient descent.",
        "Backpropagation trains neural networks.",
        "Deep neural networks have many layers.",
        "Sourdough bread needs a long fermentation.",
        "Bread dough rises as yeast ferments.",
        "Bake bread in a very hot oven.",
    ]
    concepts = [["Neural Networks"]] * 3 + [["Bread"]] * 3
    topics = cluster_topics(models.embed(texts), concepts)
    assert sorted(sorted(t.members) for t in topics) == [[0, 1, 2], [3, 4, 5]]
    assert {t.label for t in topics} == {"Neural Networks", "Bread"}


def test_too_few_chunks_give_no_topics():
    assert cluster_topics(np.eye(2), [["a"], ["b"]]) == []


def test_recommendations_follow_interest_and_novelty():
    profile = interest_profile(np.array([[1.0, 0.0]]), np.array([0.0]), np.array([1.0]))
    near, far = np.array([1.0, 0.0]), np.array([0.0, 1.0])
    recs = recommend(
        profile,
        [
            ConceptFeatures("known", near, 1.0, 0.5),
            ConceptFeatures("new", near, 0.1, 0.5),
            ConceptFeatures("off", far, 0.1, 0.5),
        ],
        k=1,
    )
    assert recs[0].id == "new"


# -- faithfulness -----------------------------------------------------------------------
def test_faithfulness(models):
    source = ["The perceptron was introduced by Frank Rosenblatt in 1958 at Cornell."]
    good, paraphrase, wrong_number, invented = check_answer(
        models.nli,
        "The perceptron was introduced by Frank Rosenblatt in 1958 [1].\n"
        "Frank Rosenblatt introduced the perceptron.\n"
        "The perceptron was introduced in 1975.\n"
        "Perceptrons are widely used to bake bread.",
        source,
    )
    assert good.supported and good.source == 0
    assert paraphrase.supported
    assert not wrong_number.supported
    assert not invented.supported
