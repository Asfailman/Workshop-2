from AI.campus_nlp import CampusNLP


def test_repair_split_words_fixes_the_ai():
    assert CampusNLP.repair_split_words("th eai") == "the ai"
    assert CampusNLP.repair_split_words("where is th eai lab") == "where is the ai lab"


def test_repair_split_words_preserves_valid_pairs():
    assert CampusNLP.repair_split_words("in ai") == "in ai"
    assert CampusNLP.repair_split_words("to bk 2") == "to bk 2"
    assert CampusNLP.repair_split_words("di ke") == "di ke"


def test_preprocess_text_repairs_split_words():
    result = CampusNLP.preprocess_text("where is th eai")
    assert "the ai" in result
