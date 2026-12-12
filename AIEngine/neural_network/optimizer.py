"""The Adam optimizer with weight decay, written from scratch."""
import math

import torch


class Adam:
    def __init__(self, params: dict[str, torch.Tensor], weight_decay: float = 0.01):
        self.params, self.weight_decay = params, weight_decay
        self.steps = 0
        self.average = {name: torch.zeros_like(value) for name, value in params.items()}
        self.square = {name: torch.zeros_like(value) for name, value in params.items()}

    @torch.no_grad()
    def step(self, learning_rate: float, max_norm: float = 1.0) -> float:
        """Change every weight a little, then clear the gradients."""
        self.steps += 1
        gradients = {n: v.grad for n, v in self.params.items() if v.grad is not None}
        norm = math.sqrt(sum(float((g * g).sum()) for g in gradients.values()))
        if not math.isfinite(norm):
            raise FloatingPointError("Training became unstable.")
        shrink = min(1.0, max_norm / (norm + 1e-6))
        for name, gradient in gradients.items():
            gradient = gradient * shrink
            average, square, value = self.average[name], self.square[name], self.params[name]
            average.mul_(0.9).add_(gradient, alpha=0.1)
            square.mul_(0.99).addcmul_(gradient, gradient, value=0.01)
            corrected = average / (1 - 0.9 ** self.steps)
            spread = (square / (1 - 0.99 ** self.steps)).sqrt_().add_(1e-8)
            if value.ndim > 1:
                value.mul_(1 - learning_rate * self.weight_decay)
            value.sub_(learning_rate * corrected / spread)
            self.params[name].grad = None
        return norm


def learning_rate(step: int, total: int, highest: float, warmup: int) -> float:
    """Rise at the start, then fall smoothly to a tenth."""
    if step < warmup:
        return highest * (step + 1) / warmup
    progress = min(1.0, (step - warmup) / max(1, total - warmup))
    return highest * (0.1 + 0.45 * (1 + math.cos(math.pi * progress)))
