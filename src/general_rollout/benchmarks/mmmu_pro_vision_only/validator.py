import ast
from types import SimpleNamespace

from general_rollout.grading.validators import OFFICIAL


def definitions(path, names, scope):
    """Load only named definitions from the checked upstream file, without server startup."""
    tree = ast.parse((OFFICIAL / __package__.split(".")[-1] / path).read_text())
    tree.body = [n for n in tree.body if getattr(n, "name", None) in names]
    if {n.name for n in tree.body} != set(names):
        raise ValueError("missing official definitions")
    exec(compile(tree, path, "exec"), scope)
    return scope


def validate(ref, answer):
    import numpy as np

    # A failed extraction scores zero. Suppress only the publisher's random guess.
    api = definitions(
        "mmmu-pro/evaluate.py",
        {"parse_multi_choice_response", "get_multi_choice_info"},
        dict(np=np, random=SimpleNamespace(choice=lambda _: None)),
    )
    options, letters = api["get_multi_choice_info"](ref["options"])
    if not 2 <= len(letters) <= 12 or ref["answer"] not in letters:
        raise ValueError("invalid options")
    pred = api["parse_multi_choice_response"](answer, letters, options)
    return dict(score=int(pred == ref["answer"]), label=pred or "extraction_failed")
