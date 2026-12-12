"""The program must offer exactly what contracts/ promises to the other areas."""
import json
import re

from AIEngine.contracts import FOLDER, documents
from AIEngine.service import create_app


def test_contracts_match_the_program():
    now = documents()
    assert {path.name for path in FOLDER.glob("*.json")} == set(now)
    for name, text in now.items():
        assert (FOLDER / name).read_text("utf-8") == text, (
            f"contracts/{name} is different. If this change is wanted, run: "
            "python -m AIEngine.contracts. Then ask the area that calls it to review it.")


def test_every_request_has_one_owner_and_a_described_answer(tmp_path):
    promised = []
    for name, text in documents().items():
        for path, methods in json.loads(text)["paths"].items():
            for method, details in methods.items():
                promised.append((method, path))
                content = details["responses"]["200"].get("content", {})
                if "application/json" in content:
                    assert content["application/json"]["schema"], (name, method, path)
    assert len(promised) == len(set(promised))
    app = create_app(tmp_path / "data", "k" * 32)
    everything = {(method.lower(), path) for path, methods in app.openapi()["paths"].items()
                  for method in methods}
    assert everything - set(promised) == {("get", "/health")}


def test_one_request_never_hides_another():
    """For example /voice/{user} must not catch a request that is meant for another area."""
    paths = [(method, path) for text in documents().values()
             for path, methods in json.loads(text)["paths"].items() for method in methods]
    for method, path in paths:
        example = re.sub(r"\{\w+\}", "1", path)
        for other_method, other in paths:
            if (method, path) == (other_method, other) or method != other_method:
                continue
            pattern = re.sub(r"\{\w+\}", "[^/]+", other)
            assert "{" not in other or not re.fullmatch(pattern, example) \
                or path.count("{") < other.count("{"), (method, path, other)
