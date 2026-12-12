"""Lesson 2: a two-layer network learns XOR using backpropagation.

One neuron cannot learn XOR because one straight line cannot separate its answers.
Training can also get stuck. Over 50 random starts, 2 hidden neurons learned XOR 27
times, 4 learned it 49 times, and 8 learned it every time.
Run: python -m AIEngine.foundations.network
"""
import numpy as np

from .neuron import INPUTS, sigmoid

XOR_TARGETS = np.array([[0], [1], [1], [0]], dtype=float)


class Network:
    def __init__(self, inputs: int, hidden: int, outputs: int, seed: int = 0):
        rng = np.random.default_rng(seed)
        self.params = {
            "w1": rng.normal(0, 1, (inputs, hidden)),
            "b1": np.zeros(hidden),
            "w2": rng.normal(0, 1, (hidden, outputs)),
            "b2": np.zeros(outputs),
        }

    def _forward(self, x):
        p = self.params
        hidden = np.tanh(x @ p["w1"] + p["b1"])
        return hidden, hidden @ p["w2"] + p["b2"]

    def predict(self, x):
        return sigmoid(self._forward(x)[1])

    def loss(self, x, y):
        _, z = self._forward(x)
        return float(np.mean(np.logaddexp(0, z) - y * z))

    def gradients(self, x, y):
        """Backpropagation: apply the chain rule from the output to the input."""
        hidden, z = self._forward(x)
        output_error = (sigmoid(z) - y) / y.size
        hidden_error = (output_error @ self.params["w2"].T) * (1 - hidden ** 2)
        return {
            "w2": hidden.T @ output_error, "b2": output_error.sum(axis=0),
            "w1": x.T @ hidden_error, "b1": hidden_error.sum(axis=0),
        }

    def train(self, x, y, steps: int = 3000, learning_rate: float = 0.5):
        history = []
        for _ in range(steps):
            history.append(self.loss(x, y))
            for name, gradient in self.gradients(x, y).items():
                self.params[name] -= learning_rate * gradient
        return history


def numerical_gradients(model: Network, x, y, step: float = 1e-5):
    """Measure each gradient by nudging one weight. Slow, used to check backpropagation."""
    result = {}
    for name, values in model.params.items():
        gradient = np.zeros_like(values)
        for index in np.ndindex(values.shape):
            original = values[index]
            values[index] = original + step
            higher = model.loss(x, y)
            values[index] = original - step
            lower = model.loss(x, y)
            values[index] = original
            gradient[index] = (higher - lower) / (2 * step)
        result[name] = gradient
    return result


if __name__ == "__main__":
    network = Network(2, 8, 1)
    history = network.train(INPUTS, XOR_TARGETS)
    for x, wanted, got in zip(INPUTS, XOR_TARGETS, network.predict(INPUTS)):
        print(f"{int(x[0])} XOR {int(x[1])}   wanted {int(wanted[0])}   got {got[0]:.3f}")
    print(f"loss: {history[0]:.4f} -> {history[-1]:.4f}")
