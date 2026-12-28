"""The Claude API request, tested against a fake server."""
import json

import anthropic
import httpx2
import pytest

from ai import AIError, AISetupError, LiveAI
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


def test_missing_or_bad_key_says_so():
    with pytest.raises(AISetupError):
        live("", status=401)[0].extract_plan(SAMPLE)
