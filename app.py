"""The web server. Run it with:  python app.py   (add --phone to open the app on your iPhone)

The patient's app needs a sign-in. The /demo pages control the clock and the
simulated phone, and only answer requests from this computer.
"""
import argparse
import hashlib
import hmac
import io
import os
import secrets
import socket
import subprocess
import time
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Cookie, Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel
from pypdf import PdfReader
from pypdf.errors import PyPdfError

import daylog
from ai import AIError, make_ai
from calendar_file import to_ics
from channel import IMessageChannel, SimulatedChannel, digits
from coach import Coach, SignupError
from models import Task

HERE = Path(__file__).parent
MAX_UPLOAD = 10 * 1024 * 1024
FILE_SECRET = secrets.token_bytes(32)


class SignupIn(BaseModel):
    phone: str
    consent: bool


class CodeIn(BaseModel):
    code: str


class ConfirmIn(BaseModel):
    tasks: list[Task]
    new: bool                       # a new draft, or an edit to the current plan


class MessageIn(BaseModel):
    text: str


class AdvanceIn(BaseModel):
    minutes: int


def file_key(hours_ago: int = 0) -> str:
    """A download key that works for an hour or two. A Home Screen app on an iPhone
    opens files in Safari, which does not share the app's sign-in cookie."""
    hour = int(time.time() // 3600) - hours_ago
    return hmac.new(FILE_SECRET, str(hour).encode(), hashlib.sha256).hexdigest()


def create_app(coach: Coach, app_url: str = "http://localhost:8000") -> FastAPI:
    app = FastAPI(title="Daily Health Coach", docs_url=None, redoc_url=None, openapi_url=None)

    def signed_in(session: str | None = Cookie(default=None)) -> None:
        if not session or session not in coach.s.sessions:
            raise HTTPException(401, "Please sign in.")

    def can_download(key: str = "", session: str | None = Cookie(default=None)) -> None:
        if not any(hmac.compare_digest(key.encode(), file_key(i).encode()) for i in (0, 1)):
            signed_in(session)

    def this_computer(request: Request) -> None:
        if request.client.host not in ("127.0.0.1", "::1"):
            raise HTTPException(403, "The demo controls only work on the computer that runs the app.")

    # ---------- the patient's app ----------

    @app.get("/")
    def index():
        return FileResponse(HERE / "static" / "index.html")

    @app.get("/icon.png")
    def icon():
        return FileResponse(HERE / "static" / "icon.png")

    @app.post("/signup")
    def signup(body: SignupIn):
        try:
            coach.signup(body.phone, body.consent)
        except SignupError as e:
            raise HTTPException(400, str(e))
        return {"ok": True, "simulated": coach.channel.name == "simulated"}

    @app.post("/verify")
    def verify(body: CodeIn, response: Response):
        try:
            token = coach.verify(body.code)
        except SignupError as e:
            raise HTTPException(400, str(e))
        response.set_cookie("session", token, httponly=True, samesite="lax", max_age=30 * 86400)
        return {"ok": True}

    @app.get("/state", dependencies=[Depends(signed_in)])
    def state():
        s, day = coach.s, coach.day
        return {
            "phone": f"(\u2022\u2022\u2022) \u2022\u2022\u2022-{digits(s.phone)[-4:]}",
            "today": daylog.long_date(day.date),
            "time": daylog.clock(coach.hhmm),
            "paused": s.paused,
            "plan": s.plan.model_dump(),
            "draft": s.draft.model_dump() if s.draft else None,
            "tasks": [{**t.model_dump(), "outcome": daylog.outcome(t)} for t in day.tasks],
            "sleep_hours": day.sleep_hours,
            "for_doctor": [f"{x.name}: \"{x.quote}\"" for x in day.symptoms] + day.questions,
            "log": daylog.render_log(s.days, s.plan),
            "file_key": file_key(),
        }

    @app.post("/plan", dependencies=[Depends(signed_in)])
    def plan(text: str = Form(""), file: UploadFile | None = File(None)):
        pdf = None
        if file and file.filename:
            data = file.file.read(MAX_UPLOAD + 1)
            if len(data) > MAX_UPLOAD:
                raise HTTPException(400, "That file is larger than 10 MB.")
            if data.startswith(b"%PDF"):
                pdf = data
                try:
                    text = "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)
                except (PyPdfError, ValueError, KeyError):
                    raise HTTPException(400, "I could not open that PDF. Try typing the instructions instead.")
            else:
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    raise HTTPException(400, "Please use a PDF or a text file.")
        if not text.strip() and not pdf:
            raise HTTPException(400, "Add a file or type the instructions first.")
        try:
            return coach.add_plan(text, pdf).model_dump()
        except AIError as e:
            extra = " Without an API key, only the sample instructions work." if coach.ai.label == "saved" else ""
            print(f"Plan extraction failed: {e}")
            raise HTTPException(502, "I could not read those instructions. Please try again." + extra)

    @app.post("/plan/confirm", dependencies=[Depends(signed_in)])
    def confirm(body: ConfirmIn):
        try:
            coach.confirm_plan(body.tasks, body.new)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"ok": True}

    @app.get("/log.txt", dependencies=[Depends(can_download)])
    def log_file():
        return PlainTextResponse(daylog.render_log(coach.s.days, coach.s.plan) + "\n",
                                 headers={"Content-Disposition": 'attachment; filename="health-log.txt"'})

    @app.get("/calendar.ics", dependencies=[Depends(can_download)])
    def calendar():
        if not coach.s.plan.confirmed:
            raise HTTPException(400, "Confirm the plan first.")
        return Response(to_ics(coach.s.plan, coach.now.date() + timedelta(days=0 if coach.day.tasks else 1)),
                        media_type="text/calendar",
                        headers={"Content-Disposition": 'attachment; filename="health-plan.ics"'})

    # ---------- demo controls, this computer only ----------

    local = [Depends(this_computer)]

    @app.get("/demo", dependencies=local)
    def demo():
        return FileResponse(HERE / "static" / "demo.html")

    @app.get("/demo/state", dependencies=local)
    def demo_state():
        return {"messages": [m.model_dump() for m in coach.s.messages], "date": daylog.long_date(coach.now.date().isoformat()),
                "time": daylog.clock(coach.hhmm), "ai": coach.ai.label, "channel": coach.channel.name,
                "channel_status": coach.channel.status, "app_url": app_url, "confirmed": coach.s.plan.confirmed}

    @app.post("/demo/message", dependencies=local)
    def message(body: MessageIn):
        if coach.channel.name != "simulated":
            raise HTTPException(400, "Real texts are on. Reply from the iPhone.")
        if body.text.strip():
            coach.handle(body.text)
        return {"ok": True}

    @app.post("/demo/next", dependencies=local)
    def next_event():
        coach.next_event()
        return {"ok": True}

    @app.post("/demo/advance", dependencies=local)
    def advance(body: AdvanceIn):
        coach.advance(max(1, min(body.minutes, 240)))
        return {"ok": True}

    @app.post("/demo/reset", dependencies=local)
    def reset():
        coach.reset()
        return {"ok": True}

    @app.get("/demo/cards/{name}", dependencies=local)
    def card_image(name: str):
        if name not in [m.image for m in coach.s.messages if m.image]:
            raise HTTPException(404)
        return FileResponse(coach.path.parent / "cards" / name)

    return app


def phone_url(port: int) -> str:
    """The address to open on the iPhone, using this Mac's name on the local network."""
    try:
        name = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True).stdout.strip()
    except OSError:
        name = ""
    return f"http://{name + '.local' if name else socket.gethostname()}:{port}"


def main() -> None:
    import uvicorn
    load_dotenv(HERE / ".env")
    args = argparse.ArgumentParser(description="Daily Health Coach")
    args.add_argument("--phone", action="store_true", help="let an iPhone on the same Wi-Fi open the app")
    args.add_argument("--imessage", action="store_true", help="send real iMessages to PATIENT_PHONE (Mac only)")
    args.add_argument("--port", type=int, default=8000)
    opts = args.parse_args()

    channel = SimulatedChannel()
    if opts.imessage:
        phone = os.environ.get("PATIENT_PHONE", "")
        if len(digits(phone)) != 10:
            raise SystemExit("Set PATIENT_PHONE in .env to the iPhone's number first. See .env.example.")
        channel = IMessageChannel(phone, self_chat=os.environ.get("SELF_CHAT", "").lower() in ("1", "true", "yes"))
    coach = Coach(make_ai(), channel, HERE / "data" / "state.json")
    channel.start(coach.handle)

    url = phone_url(opts.port) if opts.phone else f"http://localhost:{opts.port}"
    print(f"\n  Website with texts beside it:  http://localhost:{opts.port}/demo")
    print(f"  Website on its own:            {url}")
    print(f"  Texts: {channel.name}    AI: {coach.ai.label}\n")
    uvicorn.run(create_app(coach, url), host="0.0.0.0" if opts.phone else "127.0.0.1", port=opts.port, log_level="warning")


if __name__ == "__main__":
    main()
