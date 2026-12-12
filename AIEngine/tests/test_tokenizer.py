import pytest

from AIEngine.tokenizer import Tokenizer
from AIEngine.tokenizer.bpe import FIRST_MERGE, SPECIAL

CORPUS = ["Employees get leave. The employees get paid leave every year."] * 5 \
    + ["कर्मचारियों को छुट्टी मिलती है। छुट्टी के नियम पढ़ें।"] * 5


@pytest.fixture(scope="module")
def tokenizer():
    return Tokenizer.train(CORPUS, 400)


@pytest.mark.parametrize("text", [
    "Employees get leave.", "छुट्टी के नियम", "chutti kab hai?", "", "  two  spaces\n\tlines\r\n",
    "₹12,000.50 😀 café 中文", "<no_answer>", "a_b‍\x00"])
def test_any_text_is_kept_exactly(tokenizer, text):
    tokens = tokenizer.encode(text)
    assert tokenizer.decode(tokens) == text
    assert all(token >= len(SPECIAL) for token in tokens)  # text cannot fake special tokens


def test_training_makes_text_shorter(tokenizer):
    for text in CORPUS[0], CORPUS[-1]:
        assert len(tokenizer.encode(text)) < len(text.encode()) / 3
    assert FIRST_MERGE < tokenizer.size <= 400


def test_first_merge_is_the_most_common_pair():
    first = Tokenizer.train(["abab abab xy"], FIRST_MERGE + 1)
    assert first.bytes[-1] == b"ab"


def test_training_matches_a_simple_slow_version():
    from collections import Counter

    from AIEngine.tokenizer.bpe import FIRST_BYTE, PIECE, _merge
    pieces = [[b + FIRST_BYTE for b in piece.encode()] for text in CORPUS
              for piece in PIECE.findall(text)]
    expected = []
    for new in range(FIRST_MERGE, FIRST_MERGE + 60):
        pairs = Counter(pair for tokens in pieces for pair in zip(tokens, tokens[1:]))
        # Same tie rule: highest count, then the smallest pair.
        best = min(pairs, key=lambda pair: (-pairs[pair], pair))
        expected.append(best)
        pieces = [_merge(tokens, best, new) for tokens in pieces]
    assert Tokenizer.train(CORPUS, FIRST_MERGE + 60).merges == expected


def test_save_and_load(tokenizer, tmp_path):
    tokenizer.save(tmp_path / "t.json")
    loaded = Tokenizer.load(tmp_path / "t.json")
    assert loaded.encode(CORPUS[0]) == tokenizer.encode(CORPUS[0])
    (tmp_path / "t.json").write_text("{}")
    with pytest.raises(ValueError):
        Tokenizer.load(tmp_path / "t.json")
