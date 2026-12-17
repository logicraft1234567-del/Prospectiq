from django.db import connection
from django.http import JsonResponse
from django.shortcuts import render

CHAPTERS = [
    {"key": "icp", "n": "01", "label": "Describe", "title": "Tell it who you sell to.", "duration": 6,
     "copy": "Describe your ideal customer once. ProspectIQ uses it for every search, every score and every message.",
     "points": [("Pick the industries, places and problems that matter", 2.2), ("Skip the industries you don't want", 3.4), ("Choose what counts most toward the score", 4.0)]},
    {"key": "discover", "n": "02", "label": "Find", "title": "Find real companies. Never invented ones.", "duration": 6,
     "copy": "Every company comes from a real search, a file you upload, or something you type. If a contact can't be confirmed, it says “Not found”.",
     "points": [("Search the web with Tavily", 1.3), ("Upload a list. It's checked before anything is saved", 2.6), ("Or add one by hand. No key needed", 4.2)]},
    {"key": "agents", "n": "03", "label": "Research", "title": "A team of AI helpers does the research.", "duration": 7,
     "copy": "One helper finds companies, one reads their website, one spots buying signals, one fact-checks. A coordinator keeps them in order.",
     "points": [("Each helper does one job", 1.5), ("If a step fails it retries, and nothing is duplicated", 3.4), ("You can watch every step live", 5.0)]},
    {"key": "evidence", "n": "04", "label": "Check", "title": "Every claim shows its proof.", "duration": 6,
     "copy": "A fact-checker compares each finding with the page it came from. What it can't confirm is labelled a guess, and says so.",
     "points": [("A quote has to appear on the page, word for word", 1.6), ("Unconfirmed claims never pass as facts", 3.7), ("No date on the page? It says so", 2.3)]},
    {"key": "outreach", "n": "05", "label": "Reach out", "title": "You approve every word.", "duration": 6,
     "copy": "Drafts use only facts confirmed on their website, in the tone you choose. You edit, approve and send. ProspectIQ never sends anything.",
     "points": [("Four tones, fully editable", 2.0), ("Nothing goes out until you approve it", 4.4), ("Copy it and send it from your own inbox", 5.3)]},
]

AGENTS = [
    ("Finder", "search", "Turns your ideal customer into searches, finds real company websites and removes duplicates.", "Never invents a company, website or address."),
    ("Researcher", "book-open-check", "Reads each company's public pages (respecting robots.txt) and saves what it found with the page it came from.", "Never opens pages behind a login or paywall."),
    ("Scorer", "gauge", "Scores how well each company fits, from 0 to 100, and explains every point. What is unknown scores zero.", "Never gives points for missing information."),
    ("Signal spotter", "lightbulb", "Looks for hints that they might need you, such as hiring, expanding or launching something.", "Never claims a company has a problem it hasn't mentioned."),
    ("Contact finder", "contact-round", "Collects emails, phone numbers and professional links that are printed on their public pages.", "Never guesses an email address."),
    ("Writer", "pen-line", "Drafts emails, LinkedIn notes and follow-ups from confirmed facts, in four tones.", "Never sends anything. You approve and send."),
    ("Fact-checker", "shield-check", "Checks every quote against the saved page, flags contradictions and old information.", "Never lets an unchecked claim pass as a fact."),
    ("Coordinator", "workflow", "Runs the helpers in order, retries failures and builds the final report.", "Never hides a failure. Errors show in the timeline."),
]


STORY = [
    ("story-1", "Maya is great at what she does. Finding customers is the hard part."),
    ("story-2", "Hours go on searching, guessing and copying names into spreadsheets."),
    ("story-3", "A friend shows her a better way."),
    ("story-4", "She describes her ideal customer in a minute."),
    ("story-5", "It finds real companies, and shows the proof."),
    ("story-6", "She sends one message she's proud of."),
]


def _story_shots():
    """Only shots whose clip, still and poster files exist are shown; nothing is faked."""
    from django.contrib.staticfiles import finders
    out = []
    for key, caption in STORY:
        if all(finders.find(p) for p in (f"video/{key}.mp4", f"img/frames/first-{key}.jpg", f"img/frames/frame-{key}.jpg")):
            out.append({"key": key, "caption": caption})
    return out


def home(request):
    return render(request, "landing/home.html", {"chapters": CHAPTERS, "agents": AGENTS, "story": _story_shots()})


def healthz(request):
    try:
        with connection.cursor() as c:
            c.execute("SELECT 1")
        return JsonResponse({"status": "ok"})
    except Exception:  # noqa: BLE001
        return JsonResponse({"status": "database unavailable"}, status=503)
