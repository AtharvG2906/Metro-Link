# MetroLink: door-to-door trips on the Puneri Metro Pink Line

Built for the GDG Pune "Build with Gemini" Puneri Metro Hackathon (Urban mobility track).

Ask in English, Hindi or Marathi, by typing or speaking ("I'm in Baner, need to reach Hinjewadi Phase 3 by 9:30"). MetroLink plans the whole trip:

- **Gemini** understands the request in local languages and writes the answer back in the same language
- **Door-to-door plan:** when to leave, walk or auto to the station, the Pink Line leg, which exit, and the last mile
- **Map** of the full trip (Google Maps, or OpenStreetMap when there is no key)
- **Metro vs cab vs bike** comparison: time, ₹ and CO₂
- **Metro Points:** earn points per ride and redeem them at shops inside stations
- **Station help:** exits, lifts, escalators, parking, auto stands, feeders and shops
- **Share my trip:** send your ETA to family (WhatsApp or the phone's share sheet)
- **Scan sign:** photograph a sign or map and Gemini explains it (needs a Gemini key)

Without keys, the app runs in **offline mode**: a built-in parser handles the three languages and the map uses OpenStreetMap. That way the demo never breaks.

## Run locally

```bash
cd metrolink
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # then add your keys
.venv/bin/uvicorn app.main:app --reload --port 8080
```

Then open http://localhost:8080

## Keys

| Variable | Where to get it | Used for |
| --- | --- | --- |
| `GEMINI_API_KEY` | Google AI Studio → Get API key | Understanding requests, replies, sign scanning |
| `GEMINI_MODEL` | Optional, default `gemini-2.5-flash` | Pick any current Gemini model |
| `GOOGLE_MAPS_API_KEY` | Google Cloud console → enable *Maps JavaScript API* (and *Geocoding API*) | Map, and finding places that aren't in our list |

The Maps key is sent to the browser (that's how Maps works), so restrict it to your domain under HTTP referrers.

## Deploy to Cloud Run

```bash
gcloud run deploy metrolink --source . --region asia-south1 --allow-unauthenticated \
  --set-env-vars GEMINI_API_KEY=...,GOOGLE_MAPS_API_KEY=...
```

## How it works

```
phone browser ──► FastAPI on Cloud Run ──► Gemini (parse request, write reply, read signs)
                         │
                         └─► planner.py ──► data/pink_line.json (stations, exits, fares, shops)
```

| File | What it does |
| --- | --- |
| `app/main.py` | API routes: `/api/ask`, `/api/plan`, `/api/stations/{id}`, `/api/scan`, `/api/config` |
| `app/assistant.py` | Gemini calls + offline parser and reply templates (en/hi/mr) |
| `app/planner.py` | Nearest station, metro leg, exit choice, last mile, cab/bike comparison, points |
| `app/data/pink_line.json` | Stations, exits, facilities, places, fare slabs, partner shops |
| `app/static/` | The web app (HTML/CSS/JS, no build step) |

## Data is sample data

Station positions are approximate. Exits, facilities, feeders, fares and shops are **made up for the demo**. Before presenting numbers as real, check them against official Puneri Metro information and update `app/data/pink_line.json`. Times and costs come from simple estimate rules in `planner.py`.
