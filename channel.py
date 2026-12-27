"""How texts reach the patient. Both channels have the same two methods:
send(text, image) -> delivered?   and   start(on_text) to receive replies.

IMessageChannel uses the `imsg` command-line tool with the Messages app on a Mac.
It reads and writes one conversation only: the patient's.
"""
import json
import subprocess
import threading
import time

PREFIX = "Coach: "      # self-chat only, so we can tell our own texts from the patient's


def digits(phone: str | None) -> str:
    """The last 10 digits, so +1 (617) 555-0142 and 6175550142 match."""
    return "".join(c for c in phone or "" if c.isdigit())[-10:]


class SimulatedChannel:
    name = "simulated"
    status = "ready"
    allowed_phone = None        # any number works, because nothing is really sent

    def send(self, text: str, image: str | None = None) -> bool:
        return True

    def start(self, on_text) -> None:
        pass


class IMessageChannel:
    name = "imessage"

    def __init__(self, phone: str, self_chat: bool = False, db: str | None = None):
        self.allowed_phone = phone
        self.handle = "+1" + digits(phone) if not phone.startswith("+") else "+" + "".join(filter(str.isdigit, phone))
        self.self_chat = self_chat
        self.db = ["--db", db] if db else []
        self.status = "starting"
        self.last_id = 0
        self.recent: dict[str, float] = {}

    def send(self, text: str, image: str | None = None) -> bool:
        body = (PREFIX if self.self_chat else "") + text
        # --service imessage: never fall back to SMS, which is not encrypted.
        cmd = ["imsg", "send", "--to", self.handle, "--service", "imessage", "--text", body, "--json"]
        if image:
            cmd += ["--file", image]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as e:
            self.status = f"send failed: {type(e).__name__}"
            return False
        if result.returncode != 0:
            self.status = "send failed: " + (result.stderr.strip().splitlines() or ["unknown error"])[0]
            return False
        return True

    def accept(self, row: dict) -> str | None:
        """The patient's text, or None if this row is not a new text from the patient."""
        text = (row.get("text") or "").strip()
        if not text or row.get("type") or row.get("is_group"):
            return None                                     # empty, an edit, or a group chat
        if digits(row.get("chat_identifier")) != digits(self.handle):
            return None
        if not self.self_chat:
            return None if row.get("is_from_me") else text
        # Self-chat: one text can appear as two rows, and our own texts come back too.
        if text.startswith(PREFIX):
            return None
        now = time.time()
        seen, self.recent[text] = self.recent.get(text, 0), now
        return None if now - seen < 5 else text

    def start(self, on_text) -> None:
        threading.Thread(target=self._watch, args=(on_text,), daemon=True).start()

    def _watch(self, on_text) -> None:
        while True:
            cmd = ["imsg", "watch", "--json", "--participants", self.handle, *self.db]
            if self.last_id:
                cmd += ["--since-rowid", str(self.last_id)]     # pick up where we stopped
            error = ""
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                self.status = "listening"
                for line in proc.stdout:
                    if not line.startswith("{"):
                        error = error or line.strip()
                        continue
                    row = json.loads(line)
                    if not row.get("type"):
                        self.last_id = max(self.last_id, row["id"])
                    if text := self.accept(row):
                        try:
                            on_text(text)
                        except Exception as e:                  # one bad message must not stop the channel
                            print(f"Could not handle a text: {type(e).__name__}: {e}")
                proc.wait()
            except (OSError, ValueError) as e:
                error = str(e)
            self.status = f"not listening: {error or 'the watcher stopped'}"
            time.sleep(3)
