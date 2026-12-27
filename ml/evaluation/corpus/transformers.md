# The Transformer Architecture

The transformer was introduced in 2017 in the paper "Attention Is All You Need" by researchers at Google. It replaced recurrence with attention, so all positions in a sequence can be processed in parallel.

## Self-attention

Self-attention lets every token gather information from every other token. Each token is projected into a query, a key and a value. The attention weight between two tokens is the dot product of query and key, divided by the square root of the key dimension and passed through a softmax. The division keeps the softmax out of regions where its gradient is tiny.

Multi-head attention runs several attention operations side by side, so that different heads can specialise in different relationships.

## Position and cost

Attention alone ignores word order, so positional encodings are added to the token embeddings. The cost of self-attention grows with the square of the sequence length, which is the main obstacle to very long inputs.

## Families

BERT is an encoder-only model trained to predict masked words. GPT is a decoder-only model trained to predict the next token. T5 uses both an encoder and a decoder and treats every task as text-to-text.
