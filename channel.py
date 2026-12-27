"""How texts travel. Nothing here touches the Messages app, or anything else on this computer.

WebChannel        texts stay on the Messages page of the website. Needs no setup.
SendblueChannel   texts also go to the patient's phone through Sendblue, a messaging service on the
                  internet, and replies come back the same way. Used when its keys are in .env.
"""
import os
import threading
import time
from pathlib import Path

import httpx

API = "https://api.sendblue.com"
SETTINGS = ("SENDBLUE_API_KEY_ID", "SENDBLUE_API_KEY_SECRET", "SENDBLUE_NUMBER")
POLL_SECONDS = 3


def digits(phone: str | None) -> str:
    """The last 10 digits, so +1 (617) 555-0142 and 6175550142 match."""
    return "".join(c for c in phone or "" if c.isdigit())[-10:]


def full_number(phone: str) -> str:
    return "+" + "".join(filter(str.isdigit, phone)) if phone.startswith("+") else "+1" + digits(phone)


class WebChannel:
    """The website shows every message already, so there is nothing to send."""
    to_phone, status = False, ""

    def connect(self, phone: str) -> None:
        pass

    def start(self, on_text) -> None:
        pass

    def send(self, text: str, image: str | None = None) -> bool:
        return True


class SendblueChannel:
    to_phone = True

    def __init__(self, key_id: str, secret: str, line: str, transport=None):
        self.line = full_number(line)       # the number Sage texts from
        self.phone = ""                     # the patient's number, set by connect()
        self.seen: set[str] | None = None   # texts already handled. None: not looked yet
        self.cannot_send = self.cannot_read = ""    # empty when all is well, else what to fix
        self.web = httpx.Client(base_url=API, timeout=20, transport=transport,      # tests pass a fake transport
                                headers={"sb-api-key-id": key_id, "sb-api-secret-key": secret})

    @property
    def status(self) -> str:
        return self.cannot_send or self.cannot_read

    def connect(self, phone: str) -> None:
        """Choose whose texts to send and read."""
        if full_number(phone) != self.phone:
            self.phone, self.seen = full_number(phone), None

    # ---------- sending ----------

    def send(self, text: str, image: str | None = None) -> bool:
        body = {"number": self.phone, "from_number": self.line, "content": text}
        if image and (url := self._upload(image)):
            body["media_url"] = url
        try:
            self.cannot_send = self._problem(self.web.post("/api/send-message", json=body))
        except httpx.HTTPError:
            self.cannot_send = "The texting service did not answer. Check the internet connection."
        if self.cannot_send:
            print(f"Text not sent. {self.cannot_send}")
        return not self.cannot_send

    def _upload(self, image: str) -> str | None:
        """A picture needs a web address first. If this fails, the text still goes out without it."""
        try:
            r = self.web.post("/api/upload-file", files={"file": (Path(image).name, Path(image).read_bytes(), "image/png")})
            return r.json().get("media_url") if r.is_success else None
        except (httpx.HTTPError, OSError, ValueError):
            return None

    def _problem(self, r: httpx.Response) -> str:
        """What went wrong, in words the person at the website can act on. Empty if it was sent."""
        try:
            data = r.json()
        except ValueError:
            data = {}
        data = data if isinstance(data, dict) else {}
        if r.is_success and data.get("status") not in ("ERROR", "DECLINED"):
            return ""
        if r.status_code == 401:
            return "The texting service did not accept the keys. Check the SENDBLUE lines in .env, then restart."
        if data.get("error_key") == "OPTED_OUT" or data.get("opted_out"):
            return f"This phone has stopped texts. Text START to {self.line} to turn them back on."
        why = data.get("error_reason") or data.get("error_message") or data.get("message") or f"error {r.status_code}"
        return (f"The texting service did not send it: {str(why).rstrip('.')}. If this phone is new to Sage, "
                f"add it in Sendblue and text \"hi\" to {self.line} from it once.")

    # ---------- reading replies ----------

    def start(self, on_text) -> None:
        threading.Thread(target=self._watch, args=(on_text,), daemon=True).start()

    def _watch(self, on_text) -> None:
        while True:
            if self.phone:
                for text in self.new_texts():
                    try:
                        on_text(text)
                    except Exception as e:      # one bad message must not stop the channel
                        print(f"Could not handle a text: {type(e).__name__}: {e}")
            time.sleep(POLL_SECONDS)

    def new_texts(self) -> list[str]:
        """Ask the service for this patient's latest texts, and return the ones not seen before, oldest first."""
        phone = self.phone
        try:
            r = self.web.get("/api/v2/messages", params={
                "is_outbound": "false", "from_number": phone, "sendblue_number": self.line,
                "order_by": "createdAt", "order_direction": "desc", "limit": 50})
            r.raise_for_status()
            rows = r.json()["data"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            self.cannot_read = "Sage cannot get replies from the texting service right now. You can reply on the website."
            return []
        self.cannot_read = ""
        first_look, seen = self.seen is None, self.seen or set()
        fresh = [m for m in reversed(rows) if m.get("message_handle") not in seen]
        if phone != self.phone:                 # the number changed while we were asking
            return []
        self.seen = seen | {m.get("message_handle") for m in fresh}
        return [] if first_look else [m["content"].strip() for m in fresh if self._from_patient(m)]

    def _from_patient(self, m: dict) -> bool:
        """Checked here too, in case the service returns more than we asked for."""
        return bool((m.get("content") or "").strip() and m.get("is_outbound") is False and not m.get("group_id")
                    and not m.get("is_reaction") and digits(m.get("from_number")) == digits(self.phone))


def choose() -> tuple[WebChannel | SendblueChannel, str]:
    """The channel to use, and a line that says so when Sage starts."""
    values = [os.environ.get(name, "").strip() for name in SETTINGS]
    if all(values):
        return SendblueChannel(*values), f"on this website and on the patient's phone, from {full_number(values[2])}"
    missing = [name for name, value in zip(SETTINGS, values) if not value]
    note = f" (to text a phone, .env still needs {', '.join(missing)})" if any(values) else ""
    return WebChannel(), "on this website" + note
