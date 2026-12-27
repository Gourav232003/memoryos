"""Small documents used across the tests."""

import io

ML_BASICS = """# Machine Learning Basics

Machine learning is a branch of artificial intelligence. Machine learning includes supervised
learning, unsupervised learning and reinforcement learning.

## Supervised learning

Supervised learning includes classification and regression. Logistic regression is a type of
linear model used for classification. Overfitting happens when a model memorises its training
data instead of learning a general pattern. Regularization reduces overfitting.

## History

The perceptron was introduced by Frank Rosenblatt in 1958. Neural networks require training data.
"""

NEURAL_NETS = """# Neural Networks

Neural networks are models built from layers of connected units. Backpropagation computes the
gradient of the loss for every weight. Gradient descent uses the gradient to update the weights.
Overfitting is a common failure of neural networks. Machine learning engineers use validation
data to detect overfitting. Vanishing gradients slow the training of deep neural networks.
"""

SOURDOUGH = """# Sourdough

Sourdough bread is leavened by wild yeast and lactic acid bacteria. A sourdough starter needs
regular feeding with flour and water. Bulk fermentation takes about five hours at room
temperature. The dough is baked at 250 degrees in a covered pot.
"""


def pdf(pages: list[str], title: str | None = None) -> bytes:
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate

    out = io.BytesIO()
    style = getSampleStyleSheet()["BodyText"]
    flow = []
    for i, page in enumerate(pages):
        flow += [PageBreak()] if i else []
        flow.append(Paragraph(page, style))
    SimpleDocTemplate(out, title=title).build(flow)
    return out.getvalue()


def docx() -> bytes:
    from docx import Document

    d = Document()
    d.add_heading("Memory Research", 0)
    d.add_heading("Spacing", 1)
    d.add_paragraph("Spaced repetition improves long-term retention of vocabulary.")
    table = d.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Interval"
    table.rows[0].cells[1].text = "Three days"
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()
