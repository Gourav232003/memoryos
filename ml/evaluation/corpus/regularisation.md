# Overfitting and Regularisation

Overfitting happens when a model memorises noise in its training data and then performs poorly on new examples. The usual sign is a training loss that keeps falling while the validation loss starts to rise.

## Penalties on weights

L2 regularisation adds the sum of squared weights to the loss and pushes weights towards small values. L1 regularisation adds the sum of absolute weights and drives many of them to exactly zero, which makes it useful for feature selection. The strength of either penalty is a hyperparameter chosen on validation data.

## Other techniques

Dropout switches off a random fraction of neurons at each training step, so the network cannot rely on any single unit. Dropout is disabled at prediction time. Early stopping ends training once the validation loss has not improved for a set number of epochs. Data augmentation creates extra training examples by applying harmless changes such as flipping or cropping images.

Underfitting is the opposite problem: the model is too simple to capture the pattern, and both training and validation errors stay high.
