from general_rollout.grading.matharena import check_runtime as check_runtime
from general_rollout.grading.matharena import score_answer as score_answer

from .._math import material


def case_id(stem, i):
    return stem.replace("_", "-") + f"-{i:04}"


def prepare(src, lock, wanted=None):
    return material(src, lock, wanted, case_id)
