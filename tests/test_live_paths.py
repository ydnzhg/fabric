"""The two parts that need outside services, tested without using them:
the Claude API request and the texting service, both with fake servers."""
import json

import anthropic
import httpx
import httpx2
import pytest

import channel
from ai import AIError, AISetupError, LiveAI
from channel import SendblueChannel
from coach import Coach, SignupError
from conftest import EMPTY, ROOT, SAMPLE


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


# ---------- texting through Sendblue ----------

LINE, PATIENT = "+15125550100", "+16175550142"
ROW = dict(message_handle="m1", content="took it", from_number=PATIENT, is_outbound=False, group_id="")


class FakeSendblue:
    """Answers like the documented API and keeps every request. No network."""
    def __init__(self):
        self.requests, self.rows, self.send_status, self.send_body = [], [], 200, {"status": "QUEUED"}

    def __call__(self, request):
        self.requests.append(request)
        if request.url.path == "/api/send-message":
            return httpx.Response(self.send_status, json=self.send_body)
        if request.url.path == "/api/upload-file":
            return httpx.Response(201, json={"status": "OK", "media_url": "https://files.example/card.png"})
        return httpx.Response(200, json={"status": "OK", "data": list(reversed(self.rows))})      # newest first


@pytest.fixture
def service():
    fake = FakeSendblue()
    fake.channel = SendblueChannel("id", "secret", LINE, transport=httpx.MockTransport(fake))
    fake.channel.connect("(617) 555-0142")
    return fake


def test_send_request(service, tmp_path):
    (tmp_path / "card.png").write_bytes(b"picture")
    assert service.channel.send("Hello", str(tmp_path / "card.png"))
    upload, send = service.requests
    assert b"picture" in upload.content and send.headers["sb-api-key-id"] == "id" and send.headers["sb-api-secret-key"] == "secret"
    assert str(send.url) == "https://api.sendblue.com/api/send-message"
    assert json.loads(send.content) == {"number": PATIENT, "from_number": LINE, "content": "Hello",
                                        "media_url": "https://files.example/card.png"}


@pytest.mark.parametrize("status,body,hint", [
    (401, {"message": "Unauthorized"}, "did not accept the keys"),
    (400, {"status": "ERROR", "error_message": "Contact is not verified"}, "Contact is not verified.*text \"hi\" to"),
    (200, {"status": "DECLINED", "error_key": "OPTED_OUT"}, "Text START"),
    (500, ["odd"], "error 500")])
def test_a_code_that_was_not_sent_says_what_to_fix(service, tmp_path, status, body, hint):
    service.send_status, service.send_body = status, body
    with pytest.raises(SignupError, match=hint):
        Coach(None, service.channel, tmp_path / "state.json").signup("6175550142", True)


def test_no_internet_says_so():
    def down(request):
        raise httpx.ConnectError("down")
    c = SendblueChannel("id", "secret", LINE, transport=httpx.MockTransport(down))
    c.connect(PATIENT)
    assert not c.send("Hello") and "did not answer" in c.status
    assert c.new_texts() == [] and c.cannot_read


def test_each_new_text_is_read_once_and_old_ones_are_ignored(service):
    c = service.channel
    service.rows = [{**ROW, "message_handle": "old", "content": "hi"}]
    assert c.new_texts() == []                          # sent before Sage was listening
    service.rows += [ROW, {**ROW, "message_handle": "m2", "content": "maybe 5 hours"}]
    assert c.new_texts() == ["took it", "maybe 5 hours"]
    assert c.new_texts() == []
    asked = service.requests[-1].url.params
    assert asked["from_number"] == PATIENT and asked["sendblue_number"] == LINE and asked["is_outbound"] == "false"


def test_only_the_patient_is_read(service):
    service.channel.new_texts()
    changes = (dict(from_number="+16175550199"), dict(is_outbound=True), dict(group_id="g"), dict(content=""), dict(is_reaction=True))
    service.rows = [{**ROW, "message_handle": str(i), **change} for i, change in enumerate(changes)]
    assert service.channel.new_texts() == []


def test_nothing_is_texted_without_all_three_settings(monkeypatch):
    for name in channel.SETTINGS:
        monkeypatch.delenv(name, raising=False)
    assert not channel.choose()[0].to_phone
    monkeypatch.setenv("SENDBLUE_API_KEY_ID", "id")
    found, note = channel.choose()
    assert not found.to_phone and "SENDBLUE_NUMBER" in note
    monkeypatch.setenv("SENDBLUE_API_KEY_SECRET", "secret")
    monkeypatch.setenv("SENDBLUE_NUMBER", LINE)
    assert channel.choose()[0].to_phone


def test_the_app_never_runs_other_programs():
    """Sage must not touch Messages or any other app. Only first_run.py starts a program, to install packages."""
    for file in ROOT.glob("*.py"):
        if file.name != "first_run.py":
            assert not any(word in file.read_text() for word in ("subprocess", "osascript", "os.system")), file.name
