import os, json, asyncio, subprocess, time, urllib.parse, re, random
import requests
from PIL import Image, ImageDraw, ImageOps

W, H, FPS = 1080, 1920, 30
EDGE_VOICE = os.environ.get("EDGE_VOICE", "hi-IN-MadhurNeural")
FONTS = "/usr/share/fonts/truetype/dejavu"
WORK = "work"
OFFLINE = os.environ.get("OFFLINE_TEST") == "1"
STYLE = ("cinematic dark historical illustration, painterly, dramatic chiaroscuro lighting, "
         "muted desaturated colors, highly detailed, no text, no watermark")
os.makedirs(WORK, exist_ok=True)


def sh(cmd, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[-3000:])
        raise RuntimeError("command failed: " + " ".join(cmd[:4]))
    return r.stdout


def duration(path):
    out = sh(["ffprobe", "-v", "error", "-show_entries", "format=duration",
              "-of", "default=noprint_wrappers=1:nokey=1", path])
    return float(out.strip())


# ---------------- VOICE ----------------
def tts_eleven(text, path):
    key = os.environ.get("ELEVEN_API_KEY", "").strip()
    if not key:
        return False
    voice = os.environ.get("ELEVEN_VOICE_ID", "pNInz6obpgDQGcFmaJgB")
    try:
        r = requests.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
            params={"output_format": "mp3_44100_128"},
            headers={"xi-api-key": key},
            json={"text": text, "model_id": "eleven_multilingual_v2",
                  "voice_settings": {"stability": 0.45, "similarity_boost": 0.75, "style": 0.3}},
            timeout=120)
        if r.status_code == 200 and len(r.content) > 2000:
            open(path, "wb").write(r.content)
            return True
        print("ElevenLabs failed:", r.status_code, r.text[:200])
    except Exception as e:
        print("ElevenLabs error:", e)
    return False


def tts(text, path):
    if OFFLINE:
        sh(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=f=180:d={max(2.0, len(text) * 0.07):.2f}", path])
        return
    if tts_eleven(text, path):
        return
    import edge_tts
    asyncio.run(edge_tts.Communicate(text, EDGE_VOICE, rate="-8%", pitch="-3Hz").save(path))


# ---------------- IMAGES ----------------
_last_good = None


def gradient_image(path, seed):
    random.seed(seed)
    base = random.choice([(40, 15, 25), (15, 25, 45), (30, 30, 15), (35, 15, 45)])
    img = Image.new("RGB", (W, H), base)
    d = ImageDraw.Draw(img)
    for y in range(H):
        f = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(c * (1.4 - f)) for c in base))
    img.save(path, quality=92)


def save_cover(im, path):
    im = im.convert("RGB")
    im = im.crop((0, 0, im.width, int(im.height * 0.93)))  # watermark crop
    s = max(W / im.width, H / im.height)
    im = im.resize((int(im.width * s) + 1, int(im.height * s) + 1), Image.LANCZOS)
    l, t = (im.width - W) // 2, (im.height - H) // 2
    im.crop((l, t, l + W, t + H)).save(path, quality=93)


def make_image(prompt, path, seed):
    global _last_good
    if OFFLINE:
        gradient_image(path, seed)
        _last_good = path
        return
    q = urllib.parse.quote(f"{prompt}, {STYLE}")
    variants = ["&model=flux", "", "&model=turbo"]
    for attempt in range(6):
        url = (f"https://image.pollinations.ai/prompt/{q}?width=720&height=1280"
               f"&nologo=true&seed={seed + attempt}{variants[attempt % 3]}")
        try:
            r = requests.get(url, timeout=150)
            if r.status_code == 200 and len(r.content) > 8000:
                raw = path + ".raw"
                open(raw, "wb").write(r.content)
                save_cover(Image.open(raw), path)
                _last_good = path
                time.sleep(5)
                return
            print("image http", r.status_code)
        except Exception as e:
            print("image retry", attempt, e)
        time.sleep(10 + attempt * 5)
    print("image fallback")
    if _last_good:
        ImageOps.mirror(Image.open(_last_good)).save(path, quality=92)
    else:
        gradient_image(path, seed)


# ---------------- SUBTITLES (ASS) ----------------
def ts_ass(t):
    t = max(t, 0)
    h, m, s = int(t // 3600), int(t % 3600 // 60), t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def chunks(text, maxw=3):
    words, out, cur = text.split(), [], []
    for w in words:
        cur.append(w)
        if len(cur) >= maxw or re.search(r"[.,?!…]$", w):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def build_ass(scenes, starts, durs, hook, path):
    ev = []
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,DejaVu Sans,84,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,7,2,2,60,60,520,1
Style: Hook,DejaVu Sans,90,&H0000E5FF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,8,3,8,60,60,300,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    if hook:
        ev.append(f"Dialogue: 1,{ts_ass(0.1)},{ts_ass(3.2)},Hook,,0,0,0,,{{\\fad(150,300)}}{hook.upper()}")
    for sc, t0, d in zip(scenes, starts, durs):
        cs = chunks(sc["en"])
        total = sum(sum(len(w) for w in c) + 2 for c in cs)
        a, b = t0 + 0.05, t0 + d - 0.30
        span = b - a
        cur = a
        for c in cs:
            share = (sum(len(w) for w in c) + 2) / total * span
            words = [w.upper() for w in c]
            txt = " ".join(words[:-1] + ["{\\c&H00FFFF&}" + words[-1] + "{\\c&HFFFFFF&}"]) if len(words) > 1 \
                else "{\\c&H00FFFF&}" + words[0]
            ev.append(f"Dialogue: 0,{ts_ass(cur)},{ts_ass(cur + share)},Cap,,0,0,0,,"
                      f"{{\\fad(40,40)\\fscx88\\fscy88\\t(0,140,\\fscx100\\fscy100)}}{txt}")
            cur += share
    open(path, "w", encoding="utf-8").write(head + "\n".join(ev) + "\n")


# ---------------- AUDIO BED ----------------
def make_music(total, path):
    T = f"{total:.2f}"
    fc = (f"[0]volume=0.5[a];[1]volume=0.3,tremolo=f=0.2:d=0.7[b];[2]volume=0.08,tremolo=f=0.13:d=0.9[c];"
          f"[3]lowpass=f=300[n];[4]afade=t=out:d=1.6,apad[boom];"
          f"[a][b][c][n][boom]amix=inputs=5:duration=first:dropout_transition=0,volume=5,"
          f"lowpass=f=900,aecho=0.8:0.7:500|900:0.3|0.2,afade=t=in:d=2,afade=t=out:st={max(total - 2, 1):.2f}:d=2[m]")
    sh(["ffmpeg", "-y",
        "-f", "lavfi", "-i", f"sine=f=55:d={T}", "-f", "lavfi", "-i", f"sine=f=82.41:d={T}",
        "-f", "lavfi", "-i", f"sine=f=164.81:d={T}", "-f", "lavfi", "-i", f"anoisesrc=d={T}:c=brown:a=0.08",
        "-f", "lavfi", "-i", "sine=f=40:d=1.6",
        "-filter_complex", fc, "-map", "[m]", "-ar", "48000", "-ac", "2", path])


def make_whoosh(path):
    sh(["ffmpeg", "-y", "-f", "lavfi", "-i", "anoisesrc=d=0.7:c=white:a=0.5",
        "-af", "highpass=f=800,lowpass=f=6000,afade=t=in:d=0.35,afade=t=out:st=0.35:d=0.35",
        "-ar", "48000", "-ac", "2", path])


# ---------------- VIDEO ----------------
def zoom_expr(kind, n):
    ctr_x, ctr_y = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if kind == 0:
        return f"z='min(zoom+0.0007,1.25)':x='{ctr_x}':y='{ctr_y}'"
    if kind == 1:
        return f"z='if(eq(on,0),1.25,max(zoom-0.0007,1.0))':x='{ctr_x}':y='{ctr_y}'"
    if kind == 2:
        return f"z='1.18':x='(iw-iw/zoom)*on/{n}':y='{ctr_y}'"
    return f"z='1.18':x='(iw-iw/zoom)*(1-on/{n})':y='{ctr_y}'"


def build_video(item):
    sc = item["scenes"]
    durs, starts, t = [], [], 0.0
    for i, s in enumerate(sc):
        mp3, wav = f"a{i}.mp3", f"p{i}.wav"
        tts(s["hi"], os.path.join(WORK, mp3))
        d = duration(os.path.join(WORK, mp3)) + 0.35
        sh(["ffmpeg", "-y", "-i", mp3, "-af", "apad=pad_dur=0.35", "-t", f"{d:.3f}",
            "-ar", "48000", "-ac", "2", wav], cwd=WORK)
        durs.append(d)
        starts.append(t)
        t += d
        print("voice", i, f"{d:.1f}s")
    total = t
    open(os.path.join(WORK, "alist.txt"), "w").write("".join(f"file 'p{i}.wav'\n" for i in range(len(sc))))
    sh(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "alist.txt", "-c", "copy", "voice.wav"], cwd=WORK)

    segs = []
    for i, s in enumerate(sc):
        prompts = [s["img"], s.get("img2") or (s["img"] + ", extreme close-up detail shot, different angle")]
        for j in range(2):
            jpg = f"i{i}{j}.jpg"
            make_image(prompts[j], os.path.join(WORK, jpg), seed=1000 + i * 10 + j)
            dj = durs[i] / 2
            n = int(round(dj * FPS))
            vf = (f"scale=1620:2880,zoompan={zoom_expr((i * 2 + j) % 4, n)}:d={n}:s={W}x{H}:fps={FPS},"
                  f"eq=contrast=1.07:saturation=0.9,vignette=PI/4.5,noise=alls=6:allf=t")
            if i == 0 and j == 0:
                vf += ",fade=t=in:st=0:d=0.25"
            out = f"v{i}{j}.mp4"
            sh(["ffmpeg", "-y", "-i", jpg, "-vf", vf, "-frames:v", str(n), "-r", str(FPS),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", out], cwd=WORK)
            segs.append(out)
        print("scene", i, "video done")
    open(os.path.join(WORK, "vlist.txt"), "w").write("".join(f"file '{x}'\n" for x in segs))
    sh(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "vlist.txt", "-c", "copy", "silent.mp4"], cwd=WORK)

    build_ass(sc, starts, durs, item.get("hook", ""), os.path.join(WORK, "subs.ass"))
    make_music(total + 1, os.path.join(WORK, "music.wav"))
    make_whoosh(os.path.join(WORK, "whoosh.wav"))

    inputs = ["-i", "voice.wav", "-i", "music.wav"]
    fc = ("[0:a]highpass=f=70,acompressor=threshold=-18dB:ratio=3:attack=5:release=80,"
          "equalizer=f=110:t=q:w=1:g=2.5,equalizer=f=3500:t=q:w=1:g=2,aecho=0.85:0.2:45:0.12,"
          "loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000,asplit=2[v1][v2];"
          "[1:a]volume=0.55,aresample=48000[m];"
          "[m][v2]sidechaincompress=threshold=0.04:ratio=10:attack=15:release=500[md]")
    labels = ["[v1]", "[md]"]
    for k in range(1, len(sc)):
        inputs += ["-i", "whoosh.wav"]
        ms = int((starts[k] - 0.15) * 1000)
        fc += f";[{k + 1}:a]adelay={ms}|{ms},volume=0.3,apad=whole_dur={total + 1:.2f}[w{k}]"
        labels.append(f"[w{k}]")
    nin = len(labels)
    fc += f";{''.join(labels)}amix=inputs={nin}:duration=first:dropout_transition=0,volume={nin},alimiter=limit=0.95[out]"
    sh(["ffmpeg", "-y", *inputs, "-i", "silent.mp4",
        "-filter_complex", fc + f";[{nin}:v]subtitles=subs.ass:fontsdir={FONTS}[vid]",
        "-map", "[vid]", "-map", "[out]", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
        "final.mp4"], cwd=WORK)
    return os.path.join(WORK, "final.mp4")


# ---------------- UPLOAD ----------------
def upload(path, item):
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    creds = Credentials(
        None,
        refresh_token=os.environ["YT_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YT_CLIENT_ID"],
        client_secret=os.environ["YT_CLIENT_SECRET"],
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
    )
    yt = build("youtube", "v3", credentials=creds)
    tags = item.get("tags", [])
    desc = item["description"] + "\n\n" + " ".join("#" + t.replace(" ", "") for t in tags[:5]) + " #shorts"
    body = {
        "snippet": {"title": item["title"][:100], "description": desc, "tags": tags, "categoryId": "27",
                    "defaultLanguage": "hi", "defaultAudioLanguage": "hi"},
        "status": {"privacyStatus": os.environ.get("PRIVACY", "public"), "selfDeclaredMadeForKids": False},
    }
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(path, chunksize=-1, resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    print("UPLOADED video id:", resp["id"])


def main():
    items = json.load(open("scripts.json", encoding="utf-8"))
    state = json.load(open("state.json"))
    n = state["next"]
    if n >= len(items):
        print("Saare scripts khatam. scripts.json mein naye scripts jodo.")
        return
    item = items[n]
    print("Video", n, ":", item["title"])
    path = build_video(item)
    if os.environ.get("DRY_RUN", "").lower() == "true":
        print("DRY RUN: upload skip. Video artifact se download karo.")
        return
    upload(path, item)
    state["next"] = n + 1
    json.dump(state, open("state.json", "w"))


if __name__ == "__main__":
    main()
