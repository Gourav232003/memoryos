# Evaluation

Every figure here comes from `ml/evaluation/run.py`, which runs the same code as the product. The raw
output, including each mistake, is in [`ml/evaluation/results`](../ml/evaluation/results).

## Reproduce it

You need the development set-up from the [README](../README.md) and an empty database for the
evaluation to use:

```bash
docker exec memoryos-db createdb -U memoryos memoryos_eval
```

```bash
export EVAL_DATABASE_URL=postgresql+psycopg://memoryos:memoryos@localhost:5432/memoryos_eval
```

From `ml/evaluation`, ingest the corpus first:

```bash
python run.py load
```

Then run any of these:

```bash
python run.py retrieval
```

```bash
python run.py answers --provider extractive
```

```bash
python run.py listing
```

```bash
python run.py contradictions
```

```bash
python run.py scifact
```

To test an LLM, configure it as described in [Deployment](DEPLOYMENT.md#answer-writers) and pass its
name to `--provider`. `scifact` downloads the public dataset on its first run.

Latencies were measured on a four-core cloud machine without a GPU.

## Datasets

| Dataset | Contents | Used for |
|---|---|---|
| Own corpus | 12 short documents (40 passages) on study topics, a project and general knowledge, written for this repository | Retrieval, answers |
| Own questions | 50 answerable questions, each marked with the passage that answers it and words a correct answer must contain; 28 questions the corpus cannot answer, most of them on topics it does cover, 12 of them held out | Retrieval, answers |
| Topics | 21 topics, each with the documents a reader would file under it, 12 of them held out. Six have none | Document listing |
| Contradiction pairs | 32 development and 24 held-out pairs of statements. Half contradict; the rest are near misses such as "light roasts" and "dark roasts" | Contradictions |
| [SciFact](https://huggingface.co/datasets/BeIR/scifact) | 5,183 scientific abstracts and 300 claims, from the BEIR benchmark | Retrieval on data we did not write |

## Retrieval

Own corpus, 50 questions:

| Strategy | P@1 | P@3 | R@3 | MRR | nDCG@10 | MRR, held-out half | p50 |
|---|---|---|---|---|---|---|---|
| BM25 | 0.86 | 0.33 | 0.98 | 0.917 | 0.938 | 0.887 | 7 ms |
| Vector | 0.88 | 0.33 | 1.00 | 0.937 | 0.953 | 0.893 | 5 ms |
| Hybrid | 0.90 | 0.33 | 1.00 | 0.950 | 0.963 | 0.920 | 6 ms |
| **Hybrid and reranker** | **0.96** | 0.33 | 1.00 | **0.980** | **0.985** | **0.960** | 211 ms |

Almost every question has one relevant passage, so P@3 cannot rise much above 0.33.

SciFact, 300 claims:

| Strategy | P@1 | R@10 | MRR | nDCG@10 | p50 |
|---|---|---|---|---|---|
| BM25 | 0.530 | 0.805 | 0.632 | 0.669 | 91 ms |
| Vector | 0.503 | 0.788 | 0.607 | 0.648 | 16 ms |
| **Hybrid** | 0.570 | **0.852** | **0.669** | **0.709** | 94 ms |
| Hybrid and reranker | **0.573** | 0.822 | 0.659 | 0.692 | 840 ms |

Combining the two searches helps on both datasets. **The reranker does not help on SciFact.** It was
trained on web search questions, and SciFact's queries are scientific claims. It stays on because the
product answers questions, and because its score decides when to decline. A library of
research papers would be better served by a reranker trained on that kind of text.

## Answers

Own corpus. "Faithful" is judged sentence by sentence by a larger NLI model than the one the product
uses to check itself.

| | Direct quotes (default) | Local LLM, Qwen2.5-1.5B-Instruct |
|---|---|---|
| Answerable questions answered | 92% | 92% |
| Correct, of all answerable | 88% | 82% |
| Correct, of those answered | 96% | 89% |
| Cites the right source | 100% | 100% |
| Sentences faithful to the source | 100% (90 judged) | 97% (75 judged) |
| Unanswerable questions declined, first 16 | 62.5% | 62.5% |
| Unanswerable questions declined, held-out 12 | 67% | not run |
| Held-out 12, declined or given with a warning | 92% | not run |
| p50 latency | 0.29 s | 2.9 s |
| p95 latency | 0.50 s | 8.8 s |

The local model's column predates the warning about missing words and the held-out questions.

The checker removed 64 sentences that the local model wrote and the sources did not support.

### Known weakness: questions the library cannot answer

Six of the first 16 unanswerable questions got an answer, and four of the 12 held-out ones. Each answer is
a true sentence from the library, but it does not answer the question. Asked for the budget of a project,
for example, the assistant quotes the project's aim.

The assistant therefore says when an answer looks doubtful. It names any key word of the question that no
source contains ("Your sources do not mention “budget”"), or says that the match is loose. Nine of
those ten answers carried a warning. The rule was written after seeing the first 16 questions, so the
held-out figure is the one to trust. The cost is that 17% of the good answers carry a warning too, usually
because the source uses another word.

Four pretrained models that judge whether a passage answers a question were also tried on the first 66
questions: two trained on SQuAD 2 and two on QNLI. The best separated answerable from unanswerable
questions with an AUC of 0.92, against 0.91 for the reranker already in use, for at least 300 MB more
memory. They were not adopted.

The declining threshold is a trade-off:

| Threshold | Answerable questions kept | Unanswerable questions declined |
|---|---|---|
| 0.02 | 92% | 44% |
| **0.10 (used)** | 92% | 62.5% |
| 0.30 | 86% | 75% |
| 0.70 | 82% | 94% |

The lower setting suits a personal library, where a near answer with its source is often useful. Raise
`ABSTAIN_BELOW` in `backend/app/assistant/engine.py` where a wrong answer costs more than none.

## Finding documents on a topic

"Find all documents related to deep learning" should find notes on neural networks that never use those
words. Figures are over all documents returned for all topics:

| | Precision | Recall |
|---|---|---|
| Development, reranker alone | 1.00 | 0.06 |
| Development, reranker or similarity | 1.00 | 0.69 |
| Held out, reranker alone | 1.00 | 0.27 |
| **Held out, reranker or similarity** | **0.82** | **0.82** |

The reranker scores whether a passage answers a question, and hardly any passage "answers" a bare topic. A
document now also counts when one of its passages has a cosine similarity of 0.28 or more to the topic, a
threshold chosen on the development topics. All six topics with no documents correctly returned nothing.

## Contradictions

| | Precision | Recall | F1 |
|---|---|---|---|
| Development, NLI only | 0.71 | 0.94 | 0.81 |
| Development, NLI and subject check | 1.00 | 0.88 | 0.93 |
| Held out, NLI only | 0.63 | 0.83 | 0.71 |
| **Held out, NLI and subject check** | **1.00** | **0.75** | **0.86** |

The subject check trades some recall for far fewer false alarms. Of the 12 held-out contradictions it
misses 3: two people both called "the last person on the Moon", "reflects green light" against
"absorbs green light", and two durations of a meeting. Setting `NLI_MODEL` to the larger
`cross-encoder/nli-deberta-v3-small` raises held-out recall to 0.83, at the cost of slower ingestion.

## How far to trust this

* The own corpus is small, clean and written by the project. Real libraries are larger and messier, and
  scores there will be lower. SciFact is the better guide to retrieval at scale.
* Thresholds and the use of titles in embeddings were chosen while looking at this corpus. The
  held-out columns show the half of the questions, and the pairs, that were kept apart.
* "Correct" means that required words are present. It does not judge style or completeness.
* With 50 questions, one question moves a figure by two points. Small differences mean little.
* The faithfulness judge is another NLI model, not a person. It shares an architecture with the checker.
* Extraction of concepts and relations was reviewed by reading its output, not scored.
