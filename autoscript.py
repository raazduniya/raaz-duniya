"""Trending topics dhundta hai aur scripts.json mein naye scripts jodta hai.
Kuch bhi fail ho to chup-chaap nikal jata hai (video banana kabhi nahi rukta)."""
import os, json, re, datetime, requests

NICHE = "Hindi dark history, mysterious true stories and amazing facts (YouTube Shorts)"
MIN_QUEUE = int(os.environ.get("MIN_QUEUE", "3"))
HOW_MANY = int(os.environ.get("NEW_SCRIPTS", "3"))
MODELS = [m for m in [os.environ.get("GEMINI_MODEL"), "gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"] if m]


def trending():
    key = os.environ.get("YT_API_KEY", "").strip()
    out = {"popular": [], "niche": []}
    if not key:
        return out
    try:
        r = requests.get("https://www.googleapis.com/youtube/v3/videos",
                         params={"part": "snippet", "chart": "mostPopular", "regionCode": "IN",
                                 "maxResults": 25, "key": key}, timeout=30).json()
        out["popular"] = [i["snippet"]["title"] for i in r.get("items", [])]
    except Exception as e:
        print("trend popular error:", e)
    try:
        since = (datetime.datetime.utcnow() - datetime.timedelta(days=30)).strftime("%Y-%m-%dT00:00:00Z")
        r = requests.get("https://www.googleapis.com/youtube/v3/search",
                         params={"part": "snippet", "q": "dark history facts hindi shorts", "type": "video",
                                 "order": "viewCount", "publishedAfter": since, "videoDuration": "short",
                                 "regionCode": "IN", "relevanceLanguage": "hi", "maxResults": 15,
                                 "key": key}, timeout=30).json()
        out["niche"] = [i["snippet"]["title"] for i in r.get("items", [])]
    except Exception as e:
        print("trend niche error:", e)
    return out


def write_report(tr):
    lines = ["# Trending report", "", f"Date: {datetime.date.today()}", "", "## Trending in India (all)"]
    lines += [f"- {t}" for t in tr["popular"]] or ["- (YT_API_KEY nahi mili)"]
    lines += ["", "## Top recent videos in my niche"]
    lines += [f"- {t}" for t in tr["niche"]] or ["- (kuch nahi mila)"]
    open("trends.md", "w", encoding="utf-8").write("\n".join(lines) + "\n")


EXAMPLE = {
    "title": "Latin-script Hinglish viral title (max 90 chars)",
    "hook": "SHORT ENGLISH ON-SCREEN HOOK",
    "description": "2 lines Hinglish description",
    "tags": ["hindi facts", "dark history hindi", "unknown facts"],
    "scenes": [{"hi": "हिंदी narration, 1-2 chhote vaakya",
                "en": "Exact English translation of the same line",
                "img": "English image prompt, NO faces, atmosphere/silhouettes/objects/places",
                "kw": "2-4 word English stock-video search, e.g. old street night fog",
                "pop": "OPTIONAL big number or word, only on key scenes"}],
}


def build_prompt(tr, titles_existing):
    ideas = "\n".join("- " + t for t in (tr["niche"] + tr["popular"])[:30]) or "(no trend data)"
    return f"""You write scripts for a Hindi YouTube Shorts channel: {NICHE}.
Trending titles right now (use only as inspiration for topics/hooks; never copy):
{ideas}

Already made (do not repeat): {json.dumps(titles_existing, ensure_ascii=False)}

Write {HOW_MANY} NEW scripts. Rules:
- Only well-documented real events/facts. If something is legend or uncertain, say "कहा जाता है" / "it is said".
- No graphic gore, no hate, no real living people, no political or religious targeting.
- 7 scenes each, total narration about 45-55 seconds. Scene 1 = shocking hook with a year/place. Scene 6 = twist or mystery. Scene 7 = exactly this CTA:
  hi: "ऐसे और राज़ जानने के लिए चैनल सब्सक्राइब करो।"  en: "Subscribe to the channel for more secrets."  img: "mysterious dark library with glowing old book, smoky atmosphere"  kw: "dark old library books"
- 'hi' in Devanagari, 'en' an accurate translation. 'img' prompts must avoid faces.
- Output ONLY a JSON array of {HOW_MANY} objects shaped like this example:
{json.dumps(EXAMPLE, ensure_ascii=False)}"""


def valid(item):
    try:
        if not all(isinstance(item.get(k), str) and item[k].strip() for k in ("title", "hook", "description")):
            return False
        if not isinstance(item.get("tags"), list) or not item["tags"]:
            return False
        sc = item["scenes"]
        if not (6 <= len(sc) <= 9):
            return False
        for s in sc:
            for k in ("hi", "en", "img", "kw"):
                if not isinstance(s.get(k), str) or not s[k].strip():
                    return False
            if not re.search(r"[\u0900-\u097F]", s["hi"]) or len(s["hi"]) > 230:
                return False
            if s.get("pop") is not None and not isinstance(s["pop"], str):
                return False
        return True
    except Exception:
        return False


def ask_gemini(prompt):
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return None
    for m in MODELS:
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                params={"key": key},
                json={"contents": [{"parts": [{"text": prompt}]}],
                      "generationConfig": {"temperature": 0.8, "responseMimeType": "application/json"}},
                timeout=120)
            if r.status_code != 200:
                print("gemini", m, r.status_code, r.text[:150])
                continue
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
            data = json.loads(text)
            if isinstance(data, dict):
                data = [data]
            return data
        except Exception as e:
            print("gemini error", m, e)
    return None


def main():
    items = json.load(open("scripts.json", encoding="utf-8"))
    state = json.load(open("state.json"))
    tr = trending()
    write_report(tr)
    left = len(items) - state["next"]
    print("scripts left:", left)
    if left >= MIN_QUEUE:
        return
    data = ask_gemini(build_prompt(tr, [i["title"] for i in items]))
    if not data:
        print("auto-script skipped (no key or no response)")
        return
    have = {i["title"].lower() for i in items}
    added = 0
    for it in data:
        if valid(it) and it["title"].lower() not in have:
            items.append(it)
            have.add(it["title"].lower())
            added += 1
        else:
            print("rejected a script (invalid or duplicate)")
    if added:
        json.dump(items, open("scripts.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("new scripts added:", added)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("autoscript failed safely:", e)
