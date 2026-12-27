# Neural Networks

An artificial neural network is a model made of layers of simple units called neurons. Each neuron computes a weighted sum of its inputs, adds a bias and passes the result through an activation function. Without a non-linear activation function, a stack of layers collapses into a single linear transformation.

## Training

Networks are trained by minimising a loss function. Backpropagation applies the chain rule from the output layer back to the input layer to compute the gradient of the loss for every weight. An optimiser then uses those gradients to update the weights. One full pass over the training set is called an epoch.

## Common difficulties

In deep networks that use the sigmoid function, gradients shrink as they travel backwards, so the early layers barely learn. This is the vanishing gradient problem. The rectified linear unit (ReLU) eases it because its derivative is one for every positive input. Residual connections help further by giving gradients a direct path around each block.

Weight initialisation also matters. He initialisation scales the random starting weights by the number of incoming connections and was designed for ReLU layers.
