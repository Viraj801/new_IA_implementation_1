"""Lesson 1: one neuron learns AND.

Run: python -m AIEngine.foundations.neuron
"""
import numpy as np

INPUTS = np.array([[0, 0], [0, 1], [1, 0], [1, 1]], dtype=float)
AND_TARGETS = np.array([0, 0, 0, 1], dtype=float)


def sigmoid(z):
    """Squash any number into the range 0 to 1."""
    return 0.5 * (1 + np.tanh(z / 2))


class Neuron:
    def __init__(self, inputs: int, seed: int = 0):
        # Random starting weights: the neuron knows nothing yet.
        self.weights = np.random.default_rng(seed).normal(0, 0.1, inputs)
        self.bias = 0.0

    def forward(self, x):
        return sigmoid(x @ self.weights + self.bias)

    def loss(self, x, y):
        """Binary cross-entropy: large when the neuron is confidently wrong."""
        z = x @ self.weights + self.bias
        return float(np.mean(np.logaddexp(0, z) - y * z))

    def gradients(self, x, y):
        """How the loss changes when each weight changes."""
        error = self.forward(x) - y
        return x.T @ error / len(x), float(error.mean())

    def train(self, x, y, steps: int = 3000, learning_rate: float = 1.0):
        history = []
        for _ in range(steps):
            history.append(self.loss(x, y))
            weight_gradient, bias_gradient = self.gradients(x, y)
            # Gradient descent: step in the direction that lowers the loss.
            self.weights -= learning_rate * weight_gradient
            self.bias -= learning_rate * bias_gradient
        return history


if __name__ == "__main__":
    neuron = Neuron(2)
    before = neuron.forward(INPUTS)
    history = neuron.train(INPUTS, AND_TARGETS)
    print("input    wanted  before  after")
    for x, wanted, old, new in zip(INPUTS, AND_TARGETS, before, neuron.forward(INPUTS)):
        print(f"{int(x[0])} AND {int(x[1])}    {int(wanted)}     {old:.3f}   {new:.3f}")
    print(f"loss: {history[0]:.4f} -> {history[-1]:.4f}")
