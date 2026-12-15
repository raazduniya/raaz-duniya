import os, json, asyncio, subprocess, textwrap, time, urllib.parse, sys
import requests, edge_tts
from PIL import Image, ImageDraw

W, H = 1080, 1920
VOICE = "hi-IN-MadhurNeural"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
WORK = "work"
os.makedirs(WORK, exist_ok=True)


def sh(cmd, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[-2000:])
        raise RuntimeError("command failed: " + " ".join(cmd[:3]))
    return r.stdout


def duration(path):
    out = sh(["ffprobe", "-v", "error", "-show_entries", "format=duration",
              "-of", "default=noprint_wrappers=1:nokey=1", path])
    return float(out.strip())


async def tts(text, path):
    await edge_tts.Communicate(text, VOICE, rate="-5%").save(path)


def fallback_image(path, seed):
    img = Image.new("RGB", (W, H), (15, 12, 20))
    d = ImageDraw.Draw(img)
    for y in range(H):
        c = int(15 + 35 * y / H)
        d.line([(0, y), (W, y)], fill=(c, c // 2, c + 10))
    img.save(path, quality=92)


def make_image(prompt, path, seed):
    full = prompt + ", dark cinematic, dramatic lighting, highly detailed, vertical composition"
    url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(full)
           + f"?width=720&height=1280&nologo=true&seed={seed}")
    for attempt in range(4):
        try:
            r = requests.get(url, timeout=120)
            if r.status_code == 200 and len(r.content) > 5000:
                tmp = path + ".raw"
                open(tmp, "wb").write(r.content)
                im = Image.open(tmp).convert("RGB")
                scale = max(W / im.width, H / im.height)
                im = im.resize((int(im.width * scale), int(im.height * scale)))
                l, t = (im.width - W) // 2, (im.height - H) // 2
                im.crop((l, t, l + W, t + H)).save(path, quality=92)
                return
        except Exception as e:
            print("image retry", attempt, e)
        time.sleep(8)
    print("using fallback image")
    fallback_image(path, seed)


def build_video(item):
    clips = []
    for i, sc in enumerate(item["scenes"]):
        mp3, jpg, txt, mp4 = f"a{i}.mp3", f"i{i}.jpg", f"t{i}.txt", f"s{i}.mp4"
        asyncio.run(tts(sc["hi"], os.path.join(WORK, mp3)))
        make_image(sc["img"], os.path.join(WORK, jpg), seed=100 + i)
        wrapped = "\n".join(textwrap.wrap(sc["en"], 24))
        open(os.path.join(WORK, txt), "w", encoding="utf-8").write(wrapped)
        dur = duration(os.path.join(WORK, mp3)) + 0.4
        frames = int(dur * 30) + 2
        vf = (f"scale=1620:2880,zoompan=z='min(zoom+0.0006,1.2)':"
              f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps=30,"
              f"drawtext=fontfile={FONT}:textfile={txt}:fontsize=58:fontcolor=white:"
              f"borderw=4:bordercolor=black:line_spacing=10:box=1:boxcolor=black@0.45:"
              f"boxborderw=24:x=(w-text_w)/2:y=h-h*0.22")
        sh(["ffmpeg", "-y", "-i", jpg, "-i", mp3, "-vf", vf, "-af", "apad=pad_dur=0.4",
            "-t", f"{dur:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-r", "30", "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "128k", mp4], cwd=WORK)
        clips.append(mp4)
        print("scene", i, "done")
    open(os.path.join(WORK, "list.txt"), "w").write("".join(f"file '{c}'\n" for c in clips))
    sh(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "list.txt", "-c", "copy", "final.mp4"], cwd=WORK)
    return os.path.join(WORK, "final.mp4")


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
        "snippet": {"title": item["title"][:100], "description": desc, "tags": tags, "categoryId": "27"},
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
