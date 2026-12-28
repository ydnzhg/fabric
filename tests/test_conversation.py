"""Ordinary conversation: greetings, small talk, and following on from earlier texts."""
import pytest
from conftest import FakeAI, SavedAI, new_coach, ready, said, sign_in

import rules


class Talker(FakeAI):
    """Keeps what it was shown."""
    def write_reply(self, message, facts, context):
        self.shown = context
        return super().write_reply(message, facts, context)


@pytest.mark.parametrize("ai", [SavedAI(), FakeAI(down=True), FakeAI(), FakeAI(unclear=True), FakeAI(asks_question=True)])
def test_hello_gets_a_hello_even_without_ai(tmp_path, ai):
    c = ready(ai, tmp_path)
    for text in ("Hey", "Hey!", "good morning", "How are you?"):
        c.handle(text)
        assert said(c).startswith("Hello! Your ") and "How are you feeling?" in said(c)
    assert c.day.questions == []                        # not something to ask the doctor


def test_only_a_plain_hello_counts():
    assert rules.is_greeting("Hi Sage") and rules.is_greeting("hello there!")
    assert not any(map(rules.is_greeting, ("hey I fell", "hi, I have chest pain", "hill", "history")))


def test_small_talk_is_answered_by_the_ai_with_the_conversation_in_view(tmp_path):
    ai = Talker(text="Your sister sounds fun. What did you two have?")
    c = ready(ai, tmp_path)
    c.handle("my sister is visiting")
    assert said(c) == ai.text
    c.handle("pancakes")
    recent = ai.shown.split("The conversation so far:")[1]
    assert "Patient: my sister is visiting" in recent and f"You: {ai.text}" in recent
    assert "pancakes" not in recent and "Sage code" not in ai.shown


def test_small_talk_from_the_ai_is_still_checked(tmp_path):
    c = ready(FakeAI(text="Skip your pill today and relax."), tmp_path)
    c.handle("nice weather")
    assert "Skip" not in said(c)


def test_hello_before_there_is_a_plan(tmp_path):
    c = sign_in(new_coach(SavedAI(), tmp_path))
    c.handle("hi")
    assert said(c).startswith("Hello! Please send me your doctor's instructions")
