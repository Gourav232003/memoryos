# Gradient Descent and Optimisers

Gradient descent minimises a function by repeatedly stepping in the direction opposite to its gradient. The size of each step is controlled by the learning rate. If the learning rate is too high, the loss oscillates or diverges; if it is too low, training takes far longer than it needs to.

## Variants

Batch gradient descent uses the whole training set for every update. Stochastic gradient descent uses one example at a time, which is noisy but cheap. Mini-batch gradient descent is the usual compromise, with batches of 32 to 512 examples.

Momentum accumulates a moving average of past gradients, which speeds up progress along consistent directions and dampens oscillation. Adam combines momentum with a separate adaptive learning rate for each parameter. Diederik Kingma and Jimmy Ba published Adam in 2014.

## Schedules

A warm-up schedule raises the learning rate gradually over the first steps, which stabilises the training of transformers. Cosine decay then lowers it smoothly towards zero.
