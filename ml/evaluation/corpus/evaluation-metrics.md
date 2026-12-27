# Evaluating Classifiers and Search

## Classification

Accuracy is the share of predictions that are correct. It misleads when classes are imbalanced: a model that never predicts fraud is 99.9 percent accurate if one transaction in a thousand is fraudulent.

Precision is the share of positive predictions that are truly positive. Recall is the share of actual positives that the model finds. Raising the decision threshold usually increases precision and lowers recall. The F1 score is the harmonic mean of precision and recall.

The ROC curve plots the true positive rate against the false positive rate at every threshold, and the area under it equals the probability that a random positive is ranked above a random negative.

## Ranking

Mean reciprocal rank averages one divided by the position of the first relevant result. Normalised discounted cumulative gain rewards placing the most relevant results near the top and allows graded relevance.

## Validation

In k-fold cross-validation the data is split into k parts, and each part serves once as the validation set. Data leakage occurs when information from the test set influences training, for example when a scaler is fitted on the full dataset before splitting.
