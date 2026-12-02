"""MetroLink API + web app.

Run locally:  uvicorn app.main:app --reload --port 8080
"""

from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from fastapi import FastAPI, File, Form, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from . import assistant  # noqa: E402
from .planner import LINE, SHOPS, STATION_BY_ID, STATIONS, plan_trip  # noqa: E402

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="MetroLink")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class Ask(BaseModel):
    text: str


class Point(BaseModel):
    name: str
    lat: float | None = None
    lng: float | None = None


class PlanReq(BaseModel):
    origin: Point
    destination: Point
    arrive_by: str | None = None
    language: str = "en"


def to_point(p: Point):
    if p.lat is not None and p.lng is not None:
        return {"name": p.name, "lat": p.lat, "lng": p.lng}
    found = assistant.resolve(p.name)
    if not found:
        raise HTTPException(422, f"Couldn't find \"{p.name}\". Try a nearby landmark or area name.")
    return found


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/config")
def config():
    return {
        "gemini": assistant.gemini_enabled(),
        "model": assistant.GEMINI_MODEL if assistant.gemini_enabled() else None,
        "maps_key": assistant.MAPS_KEY or None,
        "line": LINE,
        "stations": STATIONS,
        "shops": SHOPS,
        "places": sorted({p["name"] for p in assistant.PLACES}),
    }


@app.post("/api/ask")
def ask(req: Ask):
    text = req.text.strip()
    if not text:
        raise HTTPException(400, "Type or say where you want to go.")
    parsed, source = assistant.understand(text)
    lang = parsed.get("language") or "en"
    if not parsed.get("destination"):
        raise HTTPException(422, {"en": "Where do you want to go? Try: 'Baner to Hinjewadi Phase 3 by 9:30'.",
                                  "hi": "आपको कहाँ जाना है? जैसे: 'बानेर से हिंजवडी फेज 3, 9:30 तक'।",
                                  "mr": "तुम्हाला कुठे जायचं आहे? उदा: 'बाणेरहून हिंजवडी फेज 3, 9:30 पर्यंत'."}.get(lang))
    if not parsed.get("origin"):
        raise HTTPException(422, {"en": "Where are you starting from?",
                                  "hi": "आप कहाँ से निकल रहे हैं?",
                                  "mr": "तुम्ही कुठून निघणार आहात?"}.get(lang))
    origin, dest = assistant.resolve(parsed["origin"]), assistant.resolve(parsed["destination"])
    missing = parsed["origin"] if not origin else parsed["destination"] if not dest else None
    if missing:
        raise HTTPException(422, f"Couldn't find \"{missing}\" on the map yet. Try a nearby area or landmark.")
    plan = plan_trip(origin, dest, parsed.get("arrive_by") or None)
    return {"parsed": parsed, "source": source, "plan": plan, "reply": assistant.reply(plan, lang, source)}


@app.post("/api/plan")
def plan(req: PlanReq):
    p = plan_trip(to_point(req.origin), to_point(req.destination), req.arrive_by or None)
    return {"plan": p, "reply": assistant.template_reply(p, req.language), "source": "form"}


@app.get("/api/stations/{station_id}")
def station(station_id: str):
    s = STATION_BY_ID.get(station_id)
    if not s:
        raise HTTPException(404, "Unknown station")
    return {**s, "shops": [sh for sh in SHOPS if sh["station"] == station_id]}


@app.post("/api/scan")
async def scan(image: UploadFile = File(...), lang: str = Form("en")):
    if not assistant.gemini_enabled():
        raise HTTPException(503, "Sign scanning needs a Gemini API key (set GEMINI_API_KEY in .env).")
    data = await image.read()
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(413, "Image too large (max 8 MB).")
    try:
        return {"reply": assistant.gemini_vision(data, image.content_type or "image/jpeg", lang)}
    except Exception as e:
        raise HTTPException(502, f"Gemini couldn't read the image: {e}")


@app.get("/healthz")
def health():
    return {"ok": True}
