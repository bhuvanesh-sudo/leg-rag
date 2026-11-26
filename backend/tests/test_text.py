from legalrag.text import split_sentences


def test_split_respects_abbreviations_and_section_numbers():
    s = "See Sec. 11.2 of the Agreement. Fees are due in 30 days; late fees apply. Acme Inc. agrees."
    assert split_sentences(s) == [
        "See Sec. 11.2 of the Agreement.",
        "Fees are due in 30 days; late fees apply.",
        "Acme Inc. agrees.",
    ]


def test_split_single_sentence_and_empty():
    assert split_sentences("No terminal punctuation") == ["No terminal punctuation"]
    assert split_sentences("   ") == []
