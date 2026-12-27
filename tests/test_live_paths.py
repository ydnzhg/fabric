"""The two parts that need outside services, tested without using them:
the Claude API request (fake server) and the iMessage channel (fake rows)."""
import json

import anthropic
import httpx2
import pytest

import channel
from ai import AIError, LiveAI
from channel import IMessageChannel
from coach import Coach, SignupError
from conftest import EMPTY, SAMPLE


def live(reply, stop="end_turn", status=200):
    seen = []

    def server(request):
        seen.append(json.loads(request.content))
        if status != 200:
            return httpx2.Response(status, json={"type": "error", "error": {"type": "api_error", "message": "no"}})
        return httpx2.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "stop_reason": stop,
            "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
            "content": [{"type": "text", "text": reply}]})
    client = anthropic.Anthropic(api_key="test", max_retries=0, http_client=httpx2.Client(transport=httpx2.MockTransport(server)))
    return LiveAI(client), seen


def test_live_reading_request_and_answer():
    ai, seen = live(json.dumps({**EMPTY, "sleep_hours": 5}))
    assert ai.read_reply("maybe 5 hours", "context", None).sleep_hours == 5
    assert seen[0]["model"] == "claude-opus-5-6"
    assert seen[0]["output_config"]["format"]["type"] == "json_schema"
    assert seen[0]["output_config"]["effort"] == "low"


@pytest.mark.parametrize("reply,stop,status", [
    ("not json", "end_turn", 200), ("{}", "end_turn", 200), ("", "refusal", 200),
    (json.dumps(EMPTY), "schema_enforcement_failed", 200), ("", "end_turn", 500), ("", "end_turn", 401)])
def test_every_live_failure_becomes_an_ai_error(reply, stop, status):
    ai, _ = live(reply, stop, status)
    with pytest.raises(AIError):
        ai.read_reply("hello", "context", None)


def test_pdf_goes_to_the_model_as_a_document():
    ai, seen = live("{}")
    with pytest.raises(AIError):
        ai.extract_plan(SAMPLE, b"%PDF-1.4")
    assert seen[0]["messages"][0]["content"][0]["source"]["media_type"] == "application/pdf"


ROW = dict(id=1, text="took it", chat_identifier="+16175550142", is_from_me=False, is_group=False)


def test_only_the_patient_is_read():
    c = IMessageChannel("(617) 555-0142")
    assert c.accept(ROW) == "took it"
    for change in (dict(chat_identifier="+16175550199"), dict(is_from_me=True), dict(is_group=True),
                   dict(type="edited"), dict(text="")):
        assert c.accept({**ROW, **change}) is None


def test_self_chat_ignores_our_own_texts_and_copies():
    c = IMessageChannel("6175550142", self_chat=True)
    assert c.accept({**ROW, "text": "Coach: It's time for your walk."}) is None
    assert c.accept({**ROW, "is_from_me": True}) == "took it"
    assert c.accept(ROW) is None                        # the second copy of the same text


def test_send_command_and_failure(monkeypatch, tmp_path):
    sent = []

    class Result:
        returncode, stderr = 0, ""
    monkeypatch.setattr(channel.subprocess, "run", lambda cmd, **k: (sent.append(cmd), Result)[1])
    c = IMessageChannel("(617) 555-0142")
    assert c.send("Hello", "/tmp/card.png")
    assert sent[0][:6] == ["imsg", "send", "--to", "+16175550142", "--service", "imessage"]
    assert sent[0][-2:] == ["--file", "/tmp/card.png"]
    Result.returncode, Result.stderr = 1, "not allowed"
    coach = Coach(None, c, tmp_path / "state.json")
    with pytest.raises(SignupError):
        coach.signup("6175550142", True)                # the code was not delivered, so say so
    with pytest.raises(SignupError):
        coach.signup("6175550199", True)                # never text a number we were not set up for
    assert all("+16175550142" in cmd for cmd in sent)
