"""The web server.

    python app.py          real date and time, everything on the website, nothing to set up
    add --keep             remember everything between runs, for using Sage day to day
    add --phone            also open the site from a phone on the same Wi-Fi

To text a real phone as well, put the Sendblue keys in .env (see .env.example).
"""
import argparse
import hashlib
import hmac
import io
import os
import secrets
import socket
import tempfile
import time
from datetime import timedelta
from pathlib import Path

if __name__ == "__main__":
    import first_run
    first_run.ensure_packages()

from dotenv import load_dotenv
from fastapi import Cookie, Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pypdf import PdfReader
from pypdf.errors import PyPdfError

import channel as texting
import daylog
import mock
from ai import AIError, AISetupError, LiveAI
from calendar_file import to_ics
from channel import digits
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


class TextIn(BaseModel):
    text: str


class ConfirmIn(BaseModel):
    tasks: list[Task]
    new: bool                       # a new draft, or an edit to the current plan


def file_key(hours_ago: int = 0) -> str:
    """A download key that works for an hour or two. A Home Screen app on an iPhone
    opens files in Safari, which does not share the app's sign-in cookie."""
    hour = int(time.time() // 3600) - hours_ago
    return hmac.new(FILE_SECRET, str(hour).encode(), hashlib.sha256).hexdigest()


def create_app(coach: Coach, can_skip: bool = False) -> FastAPI:
    app = FastAPI(title="Sage", docs_url=None, redoc_url=None, openapi_url=None)

    def this_computer(request: Request) -> bool:
        return request.client.host in ("127.0.0.1", "::1")

    def signed_in(session: str | None = Cookie(default=None)) -> None:
        if not session or session not in coach.s.sessions:
            raise HTTPException(401, "Please sign in.")

    def can_download(key: str = "", session: str | None = Cookie(default=None)) -> None:
        if not any(hmac.compare_digest(key.encode(), file_key(i).encode()) for i in (0, 1)):
            signed_in(session)

    @app.get("/")
    def index():
        return FileResponse(HERE / "static" / "index.html")

    @app.get("/icon.png")
    def icon():
        return FileResponse(HERE / "static" / "icon.png")

    app.mount("/static", StaticFiles(directory=HERE / "static"))

    @app.post("/signup")
    def signup(body: SignupIn, request: Request):
        # When texts go to a real phone, only this computer or the number in .env can start a new sign-up.
        to_phone, here = coach.channel.to_phone, this_computer(request)
        may_register = (here or can_skip and not to_phone
                        or len(digits(body.phone)) == 10 and digits(body.phone) == digits(os.environ.get("PATIENT_PHONE")))
        try:
            coach.signup(body.phone, body.consent, may_register)
        except SignupError as e:
            raise HTTPException(400, str(e))
        # With no phone to receive the code, the page shows it. Saved data only opens this way on this computer.
        return {"ok": True, "code": coach.s.code.value if not to_phone and (here or can_skip) else None}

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
            "now": coach.now.isoformat(timespec="minutes"),
            "paused": s.paused,
            "texts_problem": coach.channel.status,
            "plan": s.plan.model_dump(),
            "draft": s.draft.model_dump() if s.draft else None,
            "tasks": [{**t.model_dump(), "outcome": daylog.outcome(t)} for t in day.tasks],
            "sleep_hours": day.sleep_hours,
            "call_clinic": coach.told_to_call,
            "week": daylog.week(s.days, s.plan, coach.now.date()),
            "for_doctor": [f"{x.name.capitalize()}: \"{x.quote}\"" for x in day.symptoms] + [f"Question: \"{q}\"" for q in day.questions],
            "log": daylog.render_log(s.days, s.plan),
            "file_key": file_key(),
            "messages": [m.model_dump() for m in coach.s.messages],
            "to_phone": coach.channel.to_phone,
            "live_ai": isinstance(coach.ai, LiveAI),
            "replies": mock.suggested_replies(coach) if can_skip else [],
            "sample": {"skipped": bool(coach.clock.ahead), "walk_day": mock.next_walk_day(coach)} if can_skip else None,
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
        except AISetupError:
            raise HTTPException(503, "The AI is not connected yet. Put a working ANTHROPIC_API_KEY in the .env file, then restart the app.")
        except AIError as e:
            print(f"Plan extraction failed: {e}")
            raise HTTPException(502, "I could not read those instructions. Please try again." if isinstance(coach.ai, LiveAI) else
                                "Without an API key, Sage can only read the sample note. Choose \"Use the sample note\".")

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
                                 headers={"Content-Disposition": 'attachment; filename="sage-log.txt"'})

    @app.get("/calendar.ics", dependencies=[Depends(can_download)])
    def calendar():
        if not coach.s.plan.confirmed:
            raise HTTPException(400, "Confirm the plan first.")
        return Response(to_ics(coach.s.plan, coach.now.date() + timedelta(days=0 if coach.day.tasks else 1)),
                        media_type="text/calendar",
                        headers={"Content-Disposition": 'attachment; filename="sage-plan.ics"'})

    # ---------- the Messages page ----------

    @app.post("/text", dependencies=[Depends(signed_in)])
    def text(body: TextIn):
        if body.text.strip():
            coach.handle(body.text)
        return {"ok": True}

    @app.get("/cards/{name}", dependencies=[Depends(signed_in)])
    def card(name: str):
        if name not in [m.image for m in coach.s.messages if m.image]:
            raise HTTPException(404)
        return FileResponse(coach.path.parent / "cards" / name)

    if can_skip:
        @app.get("/sample/note")
        def sample_note():
            return FileResponse(HERE / "samples" / "maya_instructions.pdf", media_type="application/pdf")

        @app.post("/sample/skip", dependencies=[Depends(signed_in)])
        def skip():
            if not coach.s.plan.confirmed:
                raise HTTPException(400, "Add and confirm your plan first.")
            if coach.s.paused:
                raise HTTPException(400, "Texts are paused. Reply START to turn them back on.")
            mock.skip_to_next_text(coach)
            return {"ok": True}

    return app


def phone_url(port: int) -> str:
    """The address to open on a phone on the same Wi-Fi. Choosing a route like this sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            return f"http://{probe.getsockname()[0]}:{port}"
        except OSError:
            return "not found. Is this computer on Wi-Fi?"


def main() -> None:
    import uvicorn
    load_dotenv(HERE / ".env")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        os.environ.pop("ANTHROPIC_API_KEY", None)       # an empty line in .env must not hide another sign-in
    args = argparse.ArgumentParser(description="Sage, a daily health coach")
    args.add_argument("--keep", action="store_true", help="remember everything between runs, with no made-up days and no skipping")
    args.add_argument("--phone", action="store_true", help="let a phone on the same Wi-Fi open the site")
    args.add_argument("--port", type=int, default=8000)
    opts = args.parse_args()

    has_key = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
    ai = LiveAI() if has_key else mock.SavedAI()
    channel, where = texting.choose()
    if opts.keep:
        coach = Coach(ai, channel, HERE / "data" / "state.json")
    else:       # a fresh start every time, kept away from real data
        coach = Coach(ai, channel, Path(tempfile.mkdtemp(prefix="sage-")) / "state.json", mock.SkipClock())
        coach.s.days = mock.earlier_days(coach.now.date())
    coach.start()
    print(f"\n  Open on this computer:  http://localhost:{opts.port}")
    if opts.phone:
        print(f"  Open on your phone:     {phone_url(opts.port)}")
    print(f"\n  Texts:  {where}")
    print(f"  AI:     {'live' if has_key else 'prepared answers for the sample note and suggested replies (no API key found)'}")
    print("  Data:   " + ("saved in data/state.json" if opts.keep else "starts fresh each time"))
    print("  Keep this running: texts go out at their real times. Press Ctrl + C to stop.\n", flush=True)
    uvicorn.run(create_app(coach, can_skip=not opts.keep), host="0.0.0.0" if opts.phone else "127.0.0.1", port=opts.port, log_level="warning")


if __name__ == "__main__":
    main()
