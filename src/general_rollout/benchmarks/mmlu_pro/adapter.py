"""Run the publisher's five-shot prompt and parser without model imports."""

import ast
import io
import re
from types import SimpleNamespace

from ..material import checked, local


def protocol(src, lock):
    script = "evaluate_from_local.py"
    data = checked(src / script, lock["assets"][script]["sha256"])
    template = "cot_prompt_lib/initial_prompt.txt"
    text = checked(src / template, lock["assets"][template]["sha256"]).decode()

    def prompt(file, mode):
        if file != template or mode != "r":
            raise ValueError("unexpected template")
        return io.StringIO(text)

    names = {
        "choices",
        "preprocess",
        "select_by_category",
        "format_cot_example",
        "generate_cot_prompt",
        "extract_answer",
        "extract_again",
        "extract_final",
    }
    selected = []
    for node in ast.parse(data).body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            selected.append(node)
        elif (
            isinstance(node, ast.Assign)
            and getattr(node.targets[0], "id", None) == "choices"
        ):
            selected.append(node)
    api = SimpleNamespace(re=re, open=prompt, print=lambda *args: None)
    exec(compile(ast.Module(selected, type_ignores=[]), script, "exec"), vars(api))
    if not names <= vars(api).keys():
        raise ValueError("missing publisher definitions")
    return api


def prepare(src, lock, wanted=None):
    import pyarrow.parquet as pq

    api = protocol(src, lock)

    def rows(name):
        return api.preprocess(pq.read_table(src / name, use_threads=False).to_pylist())

    validation = rows("validation.parquet")
    for row in rows("test.parquet"):
        cid = str(row["question_id"])
        if wanted is not None and cid not in wanted:
            continue
        if (
            len(api.select_by_category(validation, row["category"])) < 5
            or chr(65 + row["answer_index"]) != row["answer"]
        ):
            raise ValueError("invalid MMLU-Pro record")
        query = api.generate_cot_prompt(validation, row, 5)
        yield (
            cid,
            local(
                cid, query.encode(), dict(gold=row["answer"], subject=row["category"])
            ),
        )


def score_answer(src, lock, ref, answer):
    pred = protocol(src, lock).extract_answer(answer.partition("Question:")[0])
    point = int(pred == ref["gold"])
    return dict(
        score=point,
        label="correct" if point else "incorrect" if pred else "no_extraction",
    )
