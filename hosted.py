"""Sage on a public web server (`python app.py --hosted`), so anyone with the link can try it.

- Every visitor gets a separate copy: their own phone number, plan, texts, and clock.
- The API key stays on the server. Limits on AI calls protect the credit behind it.
- A visitor's data is deleted a day after their last visit.
"""
import os
import secrets
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from starlette.requests import Request
from starlette.responses import JSONResponse

import mock
from ai import AIError
from coach import Coach

MAX_VISITORS = 100
KEEP_SECONDS = 24 * 3600
MAX_BODY = 11 * 1024 * 1024
MAX_MESSAGES = 400                                                  # per visitor
CALLS_PER_VISITOR = int(os.environ.get("AI_CALLS_PER_VISITOR") or 60)     # a full day uses about 10 to 20
CALLS_PER_DAY = int(os.environ.get("AI_CALLS_PER_DAY") or 300)            # all visitors together
PLAN_COST, PHOTO_COST = 5, 2                                        # reading a document counts as 5 calls, copying a photo as 2


class Budget:
    """Counts AI calls for all visitors. A restart resets it, so also set a spending limit in the Claude Console."""
    def __init__(self, per_day: int = CALLS_PER_DAY):
        self.per_day, self.day, self.used, self.lock = per_day, "", 0, threading.Lock()

    def left(self) -> int:
        today = time.strftime("%Y-%m-%d", time.gmtime())
        if today != self.day:
            self.day, self.used = today, 0
        return self.per_day - self.used

    def take(self, calls: int) -> bool:
        with self.lock:
            if self.left() < calls:
                return False
            self.used += calls
            return True


class LimitedAI:
    """Live AI until a limit is reached or a call fails, then the prepared answers."""
    def __init__(self, live_ai, budget: Budget, per_visitor: int = CALLS_PER_VISITOR):
        self.live_ai, self.budget, self.left, self.prepared = live_ai, budget, per_visitor, mock.SavedAI()

    @property
    def live(self) -> bool:
        return bool(self.live_ai) and self.left > 0 and self.budget.left() > 0

    def _call(self, name: str, calls: int, *args):
        problem = None
        if self.live_ai and self.left >= calls and self.budget.take(calls):
            self.left -= calls
            try:
                return getattr(self.live_ai, name)(*args)
            except AIError as e:
                print(f"AI call failed: {e}")
                problem = e
        try:
            return getattr(self.prepared, name)(*args)
        except AIError as e:
            raise AIError(str(problem or e)) from e         # visitors do not need to hear about our key

    def extract_plan(self, *args):
        return self._call("extract_plan", PLAN_COST, *args)

    def read_photo(self, *args):
        return self._call("read_photo", PHOTO_COST, *args)

    def read_reply(self, *args):
        return self._call("read_reply", 1, *args)

    def write_reply(self, *args):
        return self._call("write_reply", 1, *args)


@dataclass
class Visitor:
    coach: Coach
    app: object                     # the same website as always, for this visitor's coach only
    last_seen: float = field(default_factory=time.time)


def time_zone(name: str | None) -> ZoneInfo:
    """The visitor's own time zone, sent by their browser. The server's clock is often set to another one."""
    try:
        return ZoneInfo((name or "UTC")[:64])
    except (KeyError, ValueError, OSError):         # not a real time zone
        return ZoneInfo("UTC")


class HostedSite:
    """Sends each request to the right visitor's copy, found by a private cookie."""
    def __init__(self, create_app, live_ai=None, budget: Budget | None = None):
        self.create_app, self.live_ai, self.budget = create_app, live_ai, budget or Budget()
        self.visitors: dict[str, Visitor] = {}
        self.lock = threading.Lock()
        self.lobby = self._new_visitor(None).app    # for people who have not signed up: the front page and nothing else

    def _new_visitor(self, zone: str | None) -> Visitor:
        folder = Path(tempfile.mkdtemp(prefix="sage-"))
        ai = LimitedAI(self.live_ai, self.budget)
        coach = Coach(ai, folder / "state.json", mock.SkipClock(time_zone(zone)))
        coach.s.days = mock.earlier_days(coach.now.date())
        return Visitor(coach, self.create_app(coach, can_skip=True, is_public=True))

    def _add(self, zone: str | None) -> str:
        token = secrets.token_urlsafe(32)
        with self.lock:
            if len(self.visitors) >= MAX_VISITORS:      # make room: whoever has been away the longest goes first
                self._remove(min(self.visitors, key=lambda t: self.visitors[t].last_seen))
            self.visitors[token] = self._new_visitor(zone)
        return token

    def _remove(self, token: str) -> None:
        if visitor := self.visitors.pop(token, None):
            shutil.rmtree(visitor.coach.path.parent, ignore_errors=True)

    def tick(self) -> None:
        """Send what is due for every visitor, and forget the ones who left."""
        for token, visitor in list(self.visitors.items()):
            if time.time() - visitor.last_seen > KEEP_SECONDS:
                with self.lock:
                    self._remove(token)
            elif visitor.coach.lock.acquire(blocking=False):    # busy with an AI call: try again next time
                try:
                    visitor.coach.run_due()
                except Exception as e:                          # one visitor's problem must not stop the others
                    print(f"Schedule error: {type(e).__name__}: {e}")
                finally:
                    visitor.coach.lock.release()

    def start(self) -> None:
        def run():
            while True:
                self.tick()
                time.sleep(5)
        threading.Thread(target=run, daemon=True).start()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.lobby(scope, receive, send)
        request = Request(scope)
        path, post = request.url.path, request.method == "POST"
        token = request.cookies.get("visitor", "")
        visitor, new = self.visitors.get(token), False
        if post:
            size = request.headers.get("content-length", "")
            if not size.isdigit() or int(size) > MAX_BODY:
                return await JSONResponse({"detail": "That is too large. Please use a file under 10 MB."}, 413)(scope, receive, send)
            if path == "/start-over":
                with self.lock:
                    self._remove(token)
                done = JSONResponse({"ok": True})
                done.delete_cookie("visitor")
                done.delete_cookie("session")
                return await done(scope, receive, send)
            if path.startswith("/text") and visitor and len(visitor.coach.s.messages) >= MAX_MESSAGES:
                return await JSONResponse({"detail": "This conversation is full. Choose Start over to begin again."}, 429)(scope, receive, send)
            if path == "/signup" and not visitor:
                token, new = self._add(request.headers.get("x-time-zone")), True
                visitor = self.visitors[token]
        if visitor:
            visitor.last_seen = time.time()

        async def send_with_cookie(message):
            if new and message["type"] == "http.response.start":
                secure = "; Secure" if scope["scheme"] == "https" else ""
                cookie = f"visitor={token}; Path=/; Max-Age={KEEP_SECONDS}; HttpOnly; SameSite=Lax{secure}"
                message["headers"] = [*message["headers"], (b"set-cookie", cookie.encode())]
            await send(message)
        await (visitor.app if visitor else self.lobby)(scope, receive, send_with_cookie)
