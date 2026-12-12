"""Let the language version of the model continue a text, one token at a time.

This shows what the small model learned about language. It is never used for answers,
because freely written text can be wrong.
"""
import torch

from ..neural_network.checkpoint import Checkpoint


@torch.no_grad()
def continue_text(checkpoint: Checkpoint, text: str, count: int = 40,
                  temperature: float = 0.8, seed: int = 0) -> str:
    model, tokenizer = checkpoint.model, checkpoint.tokenizer
    end = tokenizer.special["<end>"]
    generator = torch.Generator().manual_seed(seed)
    tokens = [end, *tokenizer.encode(text)]
    for _ in range(count):
        visible = torch.tensor([tokens[-model.config.context:]])
        scores = model.next_word(model.hidden(visible, torch.zeros_like(visible))[:, -1])[0]
        scores[:len(tokenizer.special)] = -torch.inf
        chances = torch.softmax(scores / temperature, 0)
        tokens.append(int(torch.multinomial(chances, 1, generator=generator)))
    return tokenizer.decode(tokens[1:])
