import csv
import importlib.util
import io

from general_rollout.engine.files import encoded, sha

from ..material import checked


def score_answer_text(reward, truth, answer, length):
    if length or not answer.strip():
        return dict(score=0, exact=0)
    return {
        key: int(reward.score_answer(truth, answer, tolerance=t))
        for key, t in (("score", 0.01), ("exact", 0.0))
    }


metrics = {"score": (0, 1), "exact": (0, 1)}


def prepare(src, lock, wanted=None):
    table = checked(src / "table.csv", lock["files"]["officeqa_pro.csv"])
    checked(src / "reward.py", lock["grader_sha256"])
    for i, r in enumerate(
        csv.DictReader(io.StringIO(table.decode("utf-8-sig"), newline=None)), 1
    ):
        cid = f"office-{i}"
        if wanted is not None and cid not in wanted:
            continue
        prompt = lock["instruction"]["template"].format(question=r["question"])
        ref = encoded(dict(id=cid, uid=r["uid"], prompt=prompt, truth=r["answer"]))
        if sha(ref) != lock["tasks"][cid]:
            raise ValueError("officeqa_pro_v1 identity")
        check = """test "$(find /app/corpus -maxdepth 1 -type f -name '*.txt' | wc -l)" = 697"""
        yield (
            cid,
            (
                {"instruction.md": prompt.encode()},
                dict(
                    artifact_mode="final_message", timeout_sec=10800, precondition=check
                ),
                ref,
            ),
        )


def load(src, lock):
    path = src / "reward.py"
    checked(path, lock["grader_sha256"])
    spec = importlib.util.spec_from_file_location("reward", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def grade(ref, archive, files, *, src, lock):
    result = score_answer_text(load(src, lock), ref["truth"], archive["answer"], False)
    return dict(**result, label="correct" if result["score"] else "incorrect")


allow_internet = False
backend = "dind"
