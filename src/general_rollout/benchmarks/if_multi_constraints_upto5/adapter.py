from .._collection import clean_answer, score_answer
from .._pool import prepare_pool as prepare

metrics = {"score": None}


def valid_metric(key, result):
    value = result[key]
    return key == "score" and type(value) in (int, float) and 0 <= value <= 1
