import numpy as np

from AIEngine.foundations.network import XOR_TARGETS, Network, numerical_gradients
from AIEngine.foundations.neuron import AND_TARGETS, INPUTS, Neuron


def test_neuron_learns_and():
    neuron = Neuron(2)
    assert not np.array_equal(neuron.forward(INPUTS) > 0.5, AND_TARGETS == 1)
    history = neuron.train(INPUTS, AND_TARGETS)
    assert history[-1] < 0.05
    assert np.array_equal(neuron.forward(INPUTS) > 0.5, AND_TARGETS == 1)


def test_one_neuron_cannot_learn_xor():
    neuron = Neuron(2)
    neuron.train(INPUTS, XOR_TARGETS[:, 0])
    assert not np.array_equal(neuron.forward(INPUTS) > 0.5, XOR_TARGETS[:, 0] == 1)


def test_network_learns_xor():
    for seed in range(5):
        network = Network(2, 8, 1, seed)
        network.train(INPUTS, XOR_TARGETS)
        assert np.array_equal(network.predict(INPUTS) > 0.5, XOR_TARGETS == 1)


def test_backpropagation_matches_measured_gradients():
    rng = np.random.default_rng(1)
    network = Network(3, 5, 2, seed=2)
    x, y = rng.normal(size=(7, 3)), rng.integers(0, 2, (7, 2)).astype(float)
    measured = numerical_gradients(network, x, y)
    for name, gradient in network.gradients(x, y).items():
        np.testing.assert_allclose(gradient, measured[name], rtol=1e-5, atol=1e-8)
