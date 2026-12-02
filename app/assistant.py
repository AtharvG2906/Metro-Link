"""Understands trip requests in English, Hindi and Marathi.

With GEMINI_API_KEY set, Gemini parses the request and writes the reply.
Without it, a small rule-based parser and reply templates keep the demo working.
"""

import json
import os
import re
import urllib.parse
import urllib.request

from pydantic import BaseModel

from .planner import PLACES, STATIONS

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip()
MAPS_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()

_client = None
if GEMINI_KEY:
    try:
        from google import genai
        from google.genai import types

        _client = genai.Client(api_key=GEMINI_KEY)
    except Exception as e:  # keep the app alive if the SDK is missing
        print("[metrolink] Gemini disabled:", e)


def gemini_enabled():
    return _client is not None


class TripRequest(BaseModel):
    origin: str
    destination: str
    arrive_by: str  # "HH:MM" 24h, or "" if not given
    language: str   # "en", "hi" or "mr"


KNOWN = ", ".join(sorted({p["name"] for p in PLACES} | {s["name"] for s in STATIONS}))

PARSE_PROMPT = f"""You read trip requests from commuters in Pune, India. They may write in English,
Hindi, Marathi or a mix (Hinglish, Devanagari, Roman script, local slang).
Extract:
- origin: where they start. If they don't say, use "".
- destination: where they want to go.
- arrive_by: the time they must arrive, as 24h "HH:MM". Office times like "9:30" mean morning
  unless they say evening/pm/sandhyakali/shaam. Use "" if no time is given.
- language: the language they wrote in: "mr" for Marathi, "hi" for Hindi, "en" otherwise.
Prefer these known place names when the user means one of them: {KNOWN}.
Otherwise return the place as they said it, in English, adding ", Pune"."""

REPLY_PROMPT = """You are MetroLink, a friendly Pune Metro trip assistant.
Write a short reply (max 5 short lines) in the language code given (en = English, hi = Hindi in
Devanagari, mr = Marathi in Devanagari). Use only the facts in the plan JSON. Say: when to leave,
how to reach the boarding station, which Pink Line station to board and get off at, which exit,
the last stretch, and how much money is saved versus a cab. If metro_useful is false, say the trip
is short and suggest the direct option. Plain text, no markdown, no emoji. Mention fares are estimates."""

VISION_PROMPT = """You help commuters on the Pune Metro. Look at this photo (a station sign, map,
ticket or platform board). In {lang}, explain in at most 4 short lines what it says and what the
person should do next. If it is not metro related, say so briefly."""

LANG_NAMES = {"en": "English", "hi": "Hindi", "mr": "Marathi"}


# ---------- place resolution ----------

def _alias_index():
    out = []
    for p in PLACES:
        for a in [p["name"], *p["aliases"]]:
            out.append((a.lower(), p))
    for s in STATIONS:
        for key in ("name", "name_mr", "name_hi"):
            out.append((s[key].lower(), {"id": s["id"], "name": s["name"], "lat": s["lat"], "lng": s["lng"]}))
    out.sort(key=lambda t: -len(t[0]))  # longest first
    return out


ALIASES = _alias_index()


def find_place(name):
    """Best known place for a free-text name, or None."""
    n = (name or "").lower().replace(", pune", "").strip()
    if not n:
        return None
    for alias, p in ALIASES:
        if alias == n:
            return p
    for alias, p in ALIASES:
        if alias in n or (len(n) > 3 and n in alias):
            return p
    return None


def geocode(name):
    if not MAPS_KEY:
        return None
    q = urllib.parse.urlencode({"address": name if "pune" in name.lower() else f"{name}, Pune",
                                "bounds": "18.45,73.65|18.65,73.95", "region": "in", "key": MAPS_KEY})
    try:
        with urllib.request.urlopen(f"https://maps.googleapis.com/maps/api/geocode/json?{q}", timeout=8) as r:
            data = json.load(r)
        res = data["results"][0]
        loc = res["geometry"]["location"]
        return {"id": "geo", "name": name.replace(", Pune", ""), "lat": loc["lat"], "lng": loc["lng"]}
    except Exception:
        return None


def resolve(name):
    p = find_place(name) or geocode(name)
    return {"name": p["name"], "lat": p["lat"], "lng": p["lng"]} if p else None


# ---------- offline parser ----------

DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
MARATHI_HINTS = ["आहे", "मला", "मी ", "पर्यंत", "जायचं", "जायचे", "पोहोचायचं", "पोहोचायचे", "वाजता", "पासून", "कसं", "कसे"]
ORIGIN_AFTER = ["आहे", "हूँ", "हूं", "से ", "से,", "पासून", "मधून", "वरून"]
ORIGIN_BEFORE = ["from ", "i'm in ", "im in ", "i am in ", "i am at ", "i'm at ", "मी ", "मैं "]
DEST_AFTER = ["ला जा", "ला पोहोच", "पोहोच", "को ", "तक", "जाना", "जायच", "पर्यंत"]
DEST_BEFORE = ["to ", "reach ", "for ", "towards "]


def detect_language(text):
    if not re.search(r"[ऀ-ॿ]", text):
        return "en"
    return "mr" if any(h in text for h in MARATHI_HINTS) else "hi"


def find_mentions(text):
    low = text.lower()
    taken, found = [False] * len(low), []
    for alias, p in ALIASES:
        for m in re.finditer(re.escape(alias), low):
            a, b = m.start(), m.end()
            if any(taken[a:b]):
                continue
            # whole-word check for Latin aliases
            if alias.isascii() and ((a > 0 and low[a - 1].isalnum()) or (b < len(low) and low[b].isalnum())):
                continue
            for k in range(a, b):
                taken[k] = True
            found.append((a, b, p))
    found.sort(key=lambda t: t[0])
    merged = []
    for a, b, p in found:  # "हिंजवडी Phase 3" -> keep the more specific Phase 3
        if merged and a - merged[-1][1] <= 2 and merged[-1][2]["id"].startswith("hinjewadi") and p["id"].startswith("hinjewadi"):
            merged[-1] = (merged[-1][0], b, p)
        elif not merged or merged[-1][2]["id"] != p["id"]:
            merged.append((a, b, p))
    return merged


def parse_time(text):
    t = text.translate(DEV_DIGITS).lower()
    m = re.search(r"(\d{1,2})[:.](\d{2})\s*(am|pm)?", t) or re.search(r"(\d{1,2})()\s*(am|pm|baje|वाजता|बजे)", t)
    if not m:
        return ""
    h, mins, mer = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if mer == "pm" and h < 12:
        h += 12
    elif mer == "am" and h == 12:
        h = 0
    elif not mer or mer in ("baje", "वाजता", "बजे"):
        if any(w in t for w in ("evening", "shaam", "शाम", "संध्याकाळ", "pm", "night", "रात्री")) and h < 12:
            h += 12
        elif h <= 6:
            h += 12
    return f"{h:02d}:{mins:02d}" if 0 <= h < 24 and 0 <= mins < 60 else ""


def offline_parse(text):
    low = text.lower()
    mentions = find_mentions(text)
    origin = dest = None
    for a, b, p in mentions:
        before, after = low[max(0, a - 12):a], low[b:b + 14]
        if any(c in after for c in ORIGIN_AFTER) or any(before.endswith(c) or c in before[-9:] for c in ORIGIN_BEFORE):
            origin = origin or p
        elif any(c in after for c in DEST_AFTER) or any(c in before[-8:] for c in DEST_BEFORE):
            dest = dest or p
    rest = [p for _, _, p in mentions if p is not origin and p is not dest]
    if origin is None and rest:
        origin = rest.pop(0) if dest is not None or len(rest) > 1 else None
    if dest is None and rest:
        dest = rest.pop(0)
    return {
        "origin": origin["name"] if origin else "",
        "destination": dest["name"] if dest else "",
        "arrive_by": parse_time(text),
        "language": detect_language(text),
    }


# ---------- Gemini ----------

def gemini_parse(text):
    resp = _client.models.generate_content(
        model=GEMINI_MODEL,
        contents=text,
        config=types.GenerateContentConfig(
            system_instruction=PARSE_PROMPT,
            response_mime_type="application/json",
            response_schema=TripRequest,
            temperature=0,
        ),
    )
    return json.loads(resp.text)


def gemini_reply(plan, lang):
    slim = {k: plan[k] for k in ("metro_useful", "leave_by", "arrive_at", "totals", "savings", "points")}
    slim["legs"] = [{k: v for k, v in l.items() if k not in ("path", "station_ids")} for l in plan["legs"]]
    resp = _client.models.generate_content(
        model=GEMINI_MODEL,
        contents=f"Language: {lang}\nPlan JSON:\n{json.dumps(slim, ensure_ascii=False)}",
        config=types.GenerateContentConfig(system_instruction=REPLY_PROMPT, temperature=0.4),
    )
    return resp.text.strip()


def gemini_vision(image_bytes, mime, lang):
    resp = _client.models.generate_content(
        model=GEMINI_MODEL,
        contents=[types.Part.from_bytes(data=image_bytes, mime_type=mime),
                  VISION_PROMPT.format(lang=LANG_NAMES.get(lang, "English"))],
    )
    return resp.text.strip()


# ---------- offline replies ----------

MODE_WORD = {
    "en": {"walk": "Walk", "auto": "Take an auto"},
    "hi": {"walk": "पैदल जाएँ", "auto": "ऑटो लें"},
    "mr": {"walk": "चालत जा", "auto": "रिक्षा घ्या"},
}


STATION_NAMES = {s["name"]: s for s in STATIONS}


def template_reply(plan, lang):
    lang = lang if lang in MODE_WORD else "en"
    mw = MODE_WORD[lang]
    if lang != "en":  # localise station names in a copy of the plan
        loc = lambda n: STATION_NAMES[n][f"name_{lang}"] if n in STATION_NAMES else n  # noqa: E731
        plan = {**plan, "legs": [{**l, "from": loc(l["from"]), "to": loc(l["to"]),
                                  **({"towards": loc(l["towards"])} if "towards" in l else {})} for l in plan["legs"]]}
    if not plan["metro_useful"]:
        leg = plan["legs"][0]
        return {
            "en": f"This trip is short ({plan['totals']['km']} km). {mw[leg['type']]}: about {leg['min']} min, ₹{leg['cost']}.",
            "hi": f"यह सफ़र छोटा है ({plan['totals']['km']} किमी)। {mw[leg['type']]}: लगभग {leg['min']} मिनट, ₹{leg['cost']}।",
            "mr": f"हा प्रवास जवळचा आहे ({plan['totals']['km']} किमी). {mw[leg['type']]}: सुमारे {leg['min']} मिनिटे, ₹{leg['cost']}.",
        }[lang]
    a, m, e = plan["legs"]
    ex, save = plan["exit"], plan["savings"]["money_vs_cab"]
    return {
        "en": (f"Leave by {plan['leave_by']}. {mw[a['type']]} to {m['from']} station ({a['min']} min).\n"
               f"Pink Line towards {m['towards']}: {m['stops']} stops to {m['to']} ({m['min']} min, ₹{m['cost']}).\n"
               f"Use Exit {ex['id']} ({ex['to']}), then {mw[e['type']].lower()} to {e['to']} ({e['min']} min).\n"
               f"You reach around {plan['arrive_at']} and save about ₹{save} vs a cab. Fares are estimates."),
        "hi": (f"{plan['leave_by']} तक निकलें। {m['from']} स्टेशन तक {mw[a['type']]} ({a['min']} मिनट)।\n"
               f"पिंक लाइन ({m['towards']} की ओर): {m['stops']} स्टेशन बाद {m['to']} पर उतरें ({m['min']} मिनट, ₹{m['cost']})।\n"
               f"गेट {ex['id']} से बाहर निकलें, फिर {e['to']} तक {mw[e['type']]} ({e['min']} मिनट)।\n"
               f"आप लगभग {plan['arrive_at']} पहुँचेंगे और कैब से ₹{save} बचाएँगे। किराया अनुमानित है।"),
        "mr": (f"{plan['leave_by']} पर्यंत निघा. {m['from']} स्टेशनपर्यंत {mw[a['type']]} ({a['min']} मिनिटे).\n"
               f"पिंक लाईन ({m['towards']} दिशेने): {m['stops']} स्टेशननंतर {m['to']} ला उतरा ({m['min']} मिनिटे, ₹{m['cost']}).\n"
               f"गेट {ex['id']} मधून बाहेर पडा, मग {e['to']} पर्यंत {mw[e['type']]} ({e['min']} मिनिटे).\n"
               f"तुम्ही साधारण {plan['arrive_at']} ला पोहोचाल आणि कॅबपेक्षा ₹{save} वाचवाल. भाडे अंदाजे आहे."),
    }[lang]


# ---------- public ----------

def understand(text):
    if _client:
        try:
            return gemini_parse(text), "gemini"
        except Exception as e:
            print("[metrolink] Gemini parse failed, using offline parser:", e)
    return offline_parse(text), "offline"


def reply(plan, lang, source):
    if source == "gemini" and _client:
        try:
            return gemini_reply(plan, lang)
        except Exception as e:
            print("[metrolink] Gemini reply failed, using template:", e)
    return template_reply(plan, lang)
