from .._gym import score_answer
from .._pool import prepare_pool as prepare


def replay_score(src, lock, ref, answer, first):
    from .._gym import match_original, paragraph_domain

    if paragraph_domain(ref):
        return match_original(
            score_answer(src, lock, ref, answer, enumerate_paragraphs=True), first
        )
    return score_answer(src, lock, ref, answer)


__all__ = ["prepare", "replay_score", "score_answer"]
