"""Query set for the MEMORY OS corpus. Run to regenerate queries.json.

Each answerable query lists the exact source spans that answer it. A retrieved chunk counts as
relevant when it contains one of them, so labels survive any change to chunking.
`must` holds strings that a correct answer has to contain (any one of a group).
"""

import json
from pathlib import Path

HERE = Path(__file__).parent
A = [  # (question, category, [spans], [[acceptable strings], ...])
    ("What does backpropagation compute?", "direct", ["Backpropagation applies the chain rule"], [["gradient"]]),
    ("Why do the first layers of a deep sigmoid network learn so slowly?", "paraphrase", ["gradients shrink as they travel backwards"], [["shrink", "vanishing"]]),
    ("Which activation function helps with vanishing gradients?", "direct", ["The rectified linear unit (ReLU) eases it"], [["ReLU", "rectified"]]),
    ("What happens if a network has no non-linearity?", "paraphrase", ["collapses into a single linear transformation"], [["linear"]]),
    ("How should weights be initialised for ReLU?", "direct", ["He initialisation scales"], [["He initialisation"]]),
    ("How can I tell that a model is overfitting?", "paraphrase", ["training loss that keeps falling while the validation loss starts to rise"], [["validation loss"]]),
    ("Which penalty is useful for choosing features?", "paraphrase", ["L1 regularisation adds the sum of absolute weights"], [["L1"]]),
    ("Is dropout used when making predictions?", "direct", ["Dropout is disabled at prediction time"], [["disabled"]]),
    ("When does early stopping end training?", "direct", ["Early stopping ends training once"], [["not improved"]]),
    ("What is the difference between L1 and L2 regularisation?", "comparison", ["L2 regularisation adds the sum of squared weights", "L1 regularisation adds the sum of absolute weights"], [["squared"], ["absolute"]]),
    ("What goes wrong when the step size is too large in gradient descent?", "paraphrase", ["If the learning rate is too high"], [["oscillates", "diverges"]]),
    ("Who published the Adam optimiser and when?", "entity", ["Diederik Kingma and Jimmy Ba published Adam in 2014"], [["Kingma"], ["2014"]]),
    ("What does momentum do?", "direct", ["Momentum accumulates a moving average of past gradients"], [["moving average"]]),
    ("Why use a warm-up schedule?", "direct", ["A warm-up schedule raises the learning rate gradually"], [["stabilises"]]),
    ("When was the transformer introduced?", "entity", ["The transformer was introduced in 2017"], [["2017"]]),
    ("Why is the attention score divided by the square root of the key dimension?", "direct", ["The division keeps the softmax out of regions"], [["gradient is tiny"]]),
    ("Why are long documents expensive for transformers?", "paraphrase", ["The cost of self-attention grows with the square"], [["square"]]),
    ("What is the difference between BERT and GPT?", "comparison", ["BERT is an encoder-only model"], [["encoder-only"], ["decoder-only"]]),
    ("How do transformers know the order of words?", "paraphrase", ["positional encodings are added"], [["positional encodings"]]),
    ("Why is accuracy misleading for fraud detection?", "paraphrase", ["It misleads when classes are imbalanced"], [["imbalanced"]]),
    ("What is the difference between precision and recall?", "comparison", ["Precision is the share of positive predictions"], [["positive predictions"], ["actual positives"]]),
    ("What does the area under the ROC curve mean?", "direct", ["the area under it equals the probability"], [["probability"]]),
    ("What is an example of data leakage?", "direct", ["Data leakage occurs when"], [["scaler", "test set"]]),
    ("How is mean reciprocal rank calculated?", "direct", ["Mean reciprocal rank averages one divided by"], [["first relevant"]]),
    ("Which index should I use for full-text search in Postgres?", "paraphrase", ["A GIN index maps each element"], [["GIN"]]),
    ("What is the default PostgreSQL index?", "direct", ["The B-tree is the default index type"], [["B-tree"]]),
    ("Why do indexes make inserts slower?", "direct", ["slows down writes, because it must be updated"], [["updated"]]),
    ("When is reading the entire table the right plan?", "paraphrase", ["A sequential scan is not always a mistake"], [["small tables"]]),
    ("How many items fit in working memory?", "direct", ["its capacity is about seven items"], [["seven", "four"]]),
    ("Who discovered the forgetting curve?", "entity", ["Hermann Ebbinghaus tested himself"], [["Ebbinghaus"]]),
    ("Is highlighting a good way to study?", "paraphrase", ["Re-reading and highlighting feel productive"], [["familiar"]]),
    ("What study method beats cramming?", "paraphrase", ["Spaced repetition spreads review sessions"], [["Spaced repetition"]]),
    ("How long is one sleep cycle?", "direct", ["cycles of roughly ninety minutes"], [["ninety minutes"]]),
    ("Which stage of sleep helps store facts?", "paraphrase", ["Deep sleep supports the consolidation"], [["Deep sleep"]]),
    ("What builds up in the brain and makes us sleepy?", "paraphrase", ["Adenosine builds up in the brain"], [["Adenosine"]]),
    ("Why should I avoid screens before bed?", "paraphrase", ["Bright screens in the late evening delay melatonin"], [["melatonin"]]),
    ("Why does coffee make me feel awake?", "paraphrase", ["Caffeine blocks adenosine receptors"], [["adenosine"]]),
    ("How long does caffeine stay in the body?", "direct", ["Its half-life in healthy adults is about five hours"], [["five hours"]]),
    ("Why does my coffee taste sour?", "paraphrase", ["Under-extracted coffee tastes sour"], [["Under-extracted"]]),
    ("Which has more caffeine, arabica or robusta?", "comparison", ["Robusta contains nearly twice as much caffeine"], [["Robusta"]]),
    ("Who died in the Apollo launch pad fire?", "entity", ["killed Gus Grissom, Ed White and Roger Chaffee"], [["Grissom"]]),
    ("How did the Apollo 13 crew survive?", "paraphrase", ["used the lunar module Aquarius as a lifeboat"], [["Aquarius"]]),
    ("Who wrote the flight software for Apollo?", "entity", ["Margaret Hamilton led the team at MIT"], [["Hamilton"]]),
    ("Who was the last person on the Moon?", "entity", ["Eugene Cernan was the last to leave"], [["Cernan"]]),
    ("Why are leaves green?", "direct", ["Chlorophyll absorbs mostly red and blue light"], [["green"]]),
    ("Where does the oxygen we breathe come from in photosynthesis?", "paraphrase", ["The absorbed energy splits water molecules"], [["water"]]),
    ("How do cacti save water?", "paraphrase", ["CAM plants such as cacti open their stomata at night"], [["night"]]),
    ("Who is in charge of Project Lighthouse?", "paraphrase", ["Priya Raman leads the project"], [["Priya Raman"]]),
    ("Why did we choose pgvector over a dedicated vector store?", "paraphrase", ["We will use PostgreSQL with the pgvector extension"], [["operations team"]]),
    ("What is blocking single sign-on?", "paraphrase", ["The single sign-on integration depends on the security team"], [["security team"]]),
]  # fmt: skip
# Plausible questions the corpus cannot answer. Most share vocabulary with it on purpose.
U = [
    "What is the batch size used to train GPT-4?", "Who invented the B-tree?",
    "How much did the Apollo programme cost?", "What is the budget of Project Lighthouse?",
    "Which country drinks the most coffee?", "How many hours do newborn babies sleep?",
    "What is the boiling point of ethanol?", "Who won the 1998 World Cup?",
    "How does batch normalisation work?", "What is the phone number of Priya Raman?",
    "How do I create a hash index in MySQL?", "What was the name of the Apollo 12 commander?",
    "What is the chemical formula of chlorophyll?", "How do I cook risotto?",
    "What causes sleep apnoea?", "What is the capital of Mongolia?",
]  # fmt: skip
C = [  # (statement, statement, contradictory?)
    ("The perceptron was introduced in 1958.", "The perceptron was introduced in 1962.", True),
    ("Caffeine has a half-life of about five hours.", "The half-life of caffeine is about nine hours.", True),
    ("Dropout is disabled at prediction time.", "Dropout stays active at prediction time.", True),
    ("Robusta contains more caffeine than arabica.", "Arabica contains more caffeine than robusta.", True),
    ("Adults need between seven and nine hours of sleep.", "Adults need only five hours of sleep.", True),
    ("The transformer was introduced in 2017.", "The transformer was first published in 2015.", True),
    ("The Saturn V rocket stood 111 metres tall.", "The Saturn V rocket stood 98 metres tall.", True),
    ("Margaret Hamilton led the software team.", "Margaret Hamilton never led the software team.", True),
    ("Working memory holds about seven items.", "Working memory holds only about four items.", True),
    ("The B-tree index supports range queries.", "The B-tree index does not support range queries.", True),
    ("Priya Raman leads the project.", "The project is led by Tomas Berg.", True),
    ("The first release covers English articles only.", "The first release covers English and German articles.", True),
    ("Re-reading is an effective way to learn.", "Re-reading is an ineffective way to learn.", True),
    ("Deep sleep dominates the first half of the night.", "Deep sleep occurs mainly in the second half of the night.", True),
    ("Accuracy is reliable for imbalanced classes.", "Accuracy is misleading for imbalanced classes.", True),
    ("Rubisco is the most abundant protein on Earth.", "Rubisco is a rare protein.", True),
    ("The perceptron was introduced in 1958.", "Frank Rosenblatt introduced the perceptron.", False),
    ("Dropout reduces overfitting.", "Early stopping reduces overfitting.", False),
    ("Precision is the share of positive predictions that are correct.", "Recall is the share of actual positives that are found.", False),
    ("BERT is an encoder-only model.", "GPT is a decoder-only model.", False),
    ("L1 regularisation adds absolute weights to the loss.", "L2 regularisation adds squared weights to the loss.", False),
    ("Apollo 11 landed in July 1969.", "Apollo 17 landed in December 1972.", False),
    ("Caffeine blocks adenosine receptors.", "Adenosine builds up during waking hours.", False),
    ("Deep sleep supports the consolidation of facts.", "REM sleep is linked to emotional processing.", False),
    ("Light roasts keep more of the bean's flavour.", "Dark roasts taste mainly of the roasting.", False),
    ("The hippocampus forms new memories.", "The hippocampus replays recent experience during sleep.", False),
    ("Adam combines momentum with adaptive learning rates.", "Adam was published in 2014.", False),
    ("A hash index supports only equality comparisons.", "A B-tree index supports range queries.", False),
    ("Priya Raman leads the project.", "Tomas Berg owns the data pipeline.", False),
    ("Neil Armstrong walked on the Moon.", "Michael Collins stayed in orbit.", False),
    ("Overfitting shows as a rising validation loss.", "Underfitting shows as high training and validation errors.", False),
    ("Arabica is prized for its aroma.", "Arabica accounts for most of the world's coffee.", False),
]  # fmt: skip


# Written after the rules in memoryos_ml/contradiction.py were fixed, and never used to change them.
HELD_OUT = [
    ("Photosynthesis releases oxygen.", "Photosynthesis does not release oxygen.", True),
    ("Espresso is brewed at about nine bars of pressure.", "Espresso is brewed at about four bars of pressure.", True),
    ("The first Lighthouse release launches in March.", "The first Lighthouse release launches in September.", True),
    ("Spaced repetition improves retention.", "Spaced repetition harms retention.", True),
    ("Melatonin is released in the evening.", "Melatonin is released in the morning.", True),
    ("Eugene Cernan was the last person on the Moon.", "Harrison Schmitt was the last person on the Moon.", True),
    ("The GIN index is suited to full-text search.", "The GIN index is unsuitable for full-text search.", True),
    ("Batch gradient descent uses the whole training set.", "Batch gradient descent uses a single example.", True),
    ("The project will use PostgreSQL.", "The project will use MongoDB instead of PostgreSQL.", True),
    ("Chlorophyll reflects green light.", "Chlorophyll absorbs green light most strongly.", True),
    ("The meeting lasted two hours.", "The meeting lasted forty minutes.", True),
    ("The Calvin cycle needs light directly.", "The Calvin cycle does not need light directly.", True),
    ("C4 plants suit hot climates.", "CAM plants open their stomata at night.", False),
    ("Working memory holds information for seconds.", "Long-term memory holds information for years.", False),
    ("Apollo 13 returned safely.", "Apollo 11 landed on the Moon.", False),
    ("Precision rises with the threshold.", "Recall falls with the threshold.", False),
    ("Espresso is brewed under pressure.", "Filter coffee is brewed without pressure.", False),
    ("The transformer replaced recurrence with attention.", "The transformer adds positional encodings.", False),
    ("Batch gradient descent uses all examples.", "Stochastic gradient descent uses one example.", False),
    ("English articles come first.", "German articles come later.", False),
    ("Melatonin is released in the evening.", "Adenosine builds up during the day.", False),
    ("The Saturn V launched every crewed lunar mission.", "The Saturn V stood 111 metres tall.", False),
    ("Momentum speeds up training.", "A low learning rate slows down training.", False),
    ("Rubisco catalyses the first step.", "Rubisco is an abundant protein.", False),
]  # fmt: skip

# Written after the rule that warns about unmentioned words was fixed, and only scored.
U_HELD_OUT = [
    "How long did it take to write the Adam paper?",
    "What salary does Tomas Berg earn?",
    "Which vitamin improves deep sleep?",
    "How many parameters does BERT have?",
    "What colour is a coffee flower?",
    "Which astronaut was born in Ohio?",
    "What is the licence of pgvector?",
    "How do cacti store carbon dioxide at night?",
    "Which university first taught gradient descent?",
    "What temperature should milk be for a cappuccino?",
    "Who was the first patient studied for memory loss?",
    "What hardware is needed to train a transformer?",
]

# "Find all documents about X": every document a reader would file under the topic, by file name.
# The thresholds were set on LISTING; LISTING_HELD_OUT was only scored.
LISTING = {
    "deep learning": ["neural-networks", "gradient-descent", "regularisation", "transformers"],
    "machine learning": ["neural-networks", "gradient-descent", "regularisation", "transformers", "evaluation-metrics"],
    "neuroscience": ["human-memory", "sleep"],
    "biology": ["photosynthesis", "human-memory", "sleep"],
    "space exploration": ["apollo"],
    "overfitting": ["regularisation"],
    "cooking": [],
    "finance": [],
    "music": [],
}  # fmt: skip
LISTING_HELD_OUT = {
    "optimisation algorithms": ["gradient-descent"],
    "natural language processing": ["transformers"],
    "plants": ["photosynthesis"],
    "the brain": ["human-memory", "sleep"],
    "SQL performance": ["database-indexes"],
    "drinks": ["coffee"],
    "NASA": ["apollo"],
    "search engines": ["evaluation-metrics", "project-lighthouse"],
    "studying effectively": ["human-memory"],
    "football": [],
    "tax law": [],
    "painting": [],
}


def main() -> None:
    corpus = {p.stem: p.read_text() for p in sorted((HERE / "corpus").glob("*.md"))}
    for question, _, spans, _ in A:
        for span in spans:
            assert sum(span in t for t in corpus.values()) == 1, (question, span)
    for topics in (LISTING, LISTING_HELD_OUT):
        assert all(d in corpus for documents in topics.values() for d in documents)
    data = {
        "answerable": [{"question": q, "category": c, "spans": s, "must": m} for q, c, s, m in A],
        "unanswerable": U,
        "unanswerable_held_out": U_HELD_OUT,
        "listing": LISTING,
        "listing_held_out": LISTING_HELD_OUT,
        "contradiction_pairs": [{"a": a, "b": b, "contradicts": y} for a, b, y in C],
        "contradiction_pairs_held_out": [
            {"a": a, "b": b, "contradicts": y} for a, b, y in HELD_OUT
        ],
    }
    (HERE / "queries.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    print({k: len(v) for k, v in data.items()})


if __name__ == "__main__":
    main()
