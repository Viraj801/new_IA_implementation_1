"""Keep the areas apart, so that each one can become its own service. See TEAM.md."""
import ast
from pathlib import Path

ENGINE = Path(__file__).parent.parent

# The longest matching name decides, so retrieval/words is shared while retrieval is not.
AREAS = {
    "bundles": "knowledge", "ledger": "knowledge", "ingestion": "knowledge",
    "retrieval": "knowledge", "api/knowledge": "knowledge",
    "inference": "answer", "conversations": "answer", "suggestions": "answer",
    "models": "answer", "api/answer": "answer",
    "voice": "voice", "api/voice": "voice",
    "backup": "backup", "api/backup": "backup",
    "network": "network", "api/network": "network",
    "training": "training", "evaluation": "training", "foundations": "training",
    "config": "shared", "errors": "shared", "windows": "shared", "old_names": "shared", "api": "shared",
    "retrieval/words": "shared", "ingestion/passages": "shared", "inference/prompt": "shared",
    "neural_network": "shared", "tokenizer": "shared",
    # These only join the areas together, so they may use all of them.
    "service": "joins", "contracts": "joins", "knowledge": "joins",
    "rename_data": "joins",
}

# Uses that exist today. Each becomes a request when the named service is taken out.
AGREED = {
    ("answer", "retrieval"),          # POST /v1/search
    ("answer", "retrieval/search"),
    ("backup", "bundles"),            # GET /v1/backup-copy
    ("backup", "ledger"),
    ("backup", "ledger/history"),
    ("network", "bundles"),           # sharing, part 9.3
    ("network", "ledger/history"),
    ("training", "inference/answer"), # the exam tests the real program
    ("training", "ingestion"),
    ("training", "bundles"),
    ("training", "retrieval"),
}


def area(module: str) -> str:
    parts = module.split("/")
    for length in range(len(parts), 0, -1):
        if found := AREAS.get("/".join(parts[:length])):
            return found
    raise AssertionError(f"AIEngine/{module} belongs to no area. Add it to AREAS.")


def uses():
    for path in sorted(ENGINE.rglob("*.py")):
        relative = path.relative_to(ENGINE)
        if relative.parts[0] == "tests" or len(relative.parts) == 1 and path.stem == "__init__":
            continue
        package = list(relative.parts[:-1])
        module = "/".join(package + ([] if path.stem == "__init__" else [path.stem]))
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.Import):
                assert not any(name.name.startswith("AIEngine") for name in node.names), module
            if not isinstance(node, ast.ImportFrom):
                continue
            assert not (node.module or "").startswith("AIEngine"), f"{module}: use a dot import"
            if not node.level:
                continue
            base = package[:len(package) - node.level + 1] + (node.module or "").split(".")
            base = [part for part in base if part]
            for name in node.names:
                full = "/".join(base + [name.name])
                is_module = (ENGINE / f"{full}.py").exists() or (ENGINE / full).is_dir()
                yield module, full if is_module else "/".join(base)


def test_areas_use_only_what_was_agreed():
    found = set()
    for module, used in uses():
        here, there = area(module), area(used)
        if here == "joins" or there in (here, "shared"):
            continue
        assert (here, used) in AGREED, (
            f"AIEngine/{module} ({here}) uses AIEngine/{used} ({there}). Ask the owner of {there} "
            "for a function or a request, and let service.py join them.")
        found.add((here, used))
    assert found == AGREED, f"No longer needed, remove from AGREED: {AGREED - found}"
