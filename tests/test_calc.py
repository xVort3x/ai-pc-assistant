"""Sums written in words, and the calculator window that shows them."""
from __future__ import annotations

import pytest

from pcassistant.core.calcwords import to_expression
from pcassistant.plugins.calculator import evaluate, format_number


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.mark.parametrize("said, expected", [
    ("five times three", "5*3"),
    ("what is twenty percent of 250", "(20/100)*250"),
    ("half of 80", "0.5*80"),
    ("a quarter of 200", "0.25*200"),
    ("one thousand five hundred plus 250", "1500+250"),
    ("twelve divided by four", "12/4"),
    ("two squared", "2**2"),
    ("seven minus nine", "7-9"),
    ("twenty five multiplied by four", "25*4"),
])
def test_the_sum_behind_a_sentence(said, expected):
    assert to_expression(said) == expected


@pytest.mark.parametrize("said", ["hello world", "what time is it", "100 usd to kes",
                                  "3 cups of coffee", "and", "", "open chrome"])
def test_sentences_that_are_not_sums(said):
    assert to_expression(said) == ""


def test_word_sums_evaluate_to_the_right_number():
    assert format_number(evaluate(to_expression("five times three"))) == "15"
    assert format_number(evaluate(to_expression("twenty percent of 250"))) == "50"
    assert format_number(evaluate(to_expression("half of 80"))) == "40"
    assert format_number(evaluate(to_expression("one thousand five hundred plus 250"))) == "1750"


def test_the_panel_previews_while_typing_and_commits_on_enter(qapp):
    from pcassistant.ui.calculator_panel import CalculatorPanel
    p = CalculatorPanel()
    p.animate = False
    p.field.setText("5 * 3")
    assert p.result.text() == "15"
    p.field.setText("five times three")
    assert p.result.text() == "15"          # words are read, not rejected
    p._commit()
    assert p.history.text() == "five times three = 15"
    assert p.field.text() == "15"           # the answer is ready to build on
    p.field.setText("2 +")
    assert p.result.text() == "·"           # an unfinished sum shows a dot, never a traceback
