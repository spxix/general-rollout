def validate(ref, answer):
    from langdetect import DetectorFactory

    DetectorFactory.seed = 0
    ids = ref["instruction_id_list"]
    if not ids or len(ids) != len(ref["kwargs"]):
        raise ValueError("invalid constraints")
    import evaluation_lib as official

    row = official.InputExample(**ref)
    responses = {row.prompt: answer}
    strict = official.test_instruction_following_strict(row, responses)
    loose = official.test_instruction_following_loose(row, responses)
    return dict(
        score=int(loose.follow_all_instructions),
        strict=int(strict.follow_all_instructions),
    )
