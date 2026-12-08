"""Generate call-voice portraits with gpt-image-2.6 on Lynxce.

Usage:
    LYNXCE_API_KEY=... uv run python scripts/voice_call_avatars.py [voice_id ...] [--force]

One shared style for every voice: a soft illustrated head-and-shoulders portrait of an
original, fictional character whose look follows the voice (gender, age, mood). Saved as a
512px WebP in ``src/octop/infra/voice_call/avatars/<voice_id>.webp``; the server serves it and
the apps scale it down. Each job's response (minus the image bytes) is appended to
``scratch/voice_call_avatars.jsonl`` next to this script's working directory so the cost can
be read back. Existing files are skipped unless ``--force`` is given.
"""

from __future__ import annotations

import base64
import io
import json
import os
import socket
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from PIL import Image

from octop.infra.voice_call.voices import AVATAR_DIR, VOICES, Voice

API = "https://api.lynxce.cn/api/v1"
MODEL = "gpt-image-2.6-flare"
_getaddrinfo = socket.getaddrinfo


def _ipv4_only(*args, **kwargs):  # type: ignore[no-untyped-def]
    # Lynxce's CDN hangs over IPv6 from some networks; IPv4 always answers.
    return [a for a in _getaddrinfo(*args, **kwargs) if a[0] == socket.AF_INET]


socket.getaddrinfo = _ipv4_only

# Who each voice sounds like: good-looking, fashionable young people with an influencer look
# (the user asked for 网红帅哥美女). Original characters only: no real or historical likeness.
SUBJECT = {
    "longanqian_v3.1": (
        "a beautiful, warm young Chinese woman around 24, soft wavy chestnut hair past the "
        "shoulders, gentle sweet smile, delicate natural makeup, cream knit cardigan",
        "#F6E3D6",
    ),
    "longanhuan_v3.1": (
        "a gorgeous, bubbly young Chinese woman around 21, glossy high ponytail with a few loose "
        "strands, big bright laughing smile, dewy skin, trendy oversized lemon-yellow hoodie",
        "#FCEBB6",
    ),
    "longanlingxin_v3.1": (
        "a stunning, gentle young Chinese woman around 23, long sleek straight black hair, "
        "clear calm eyes, soft rosy lips, elegant lilac silk blouse",
        "#E9E1F7",
    ),
    "longanfengyue_v3.1": (
        "a graceful, serene Chinese woman around 27, low loose bun with soft face-framing "
        "strands, relaxed warm smile, refined minimal makeup, sage-green linen top",
        "#DCEEDB",
    ),
    "xiaxiaochen_v3.1": (
        "an adorable, sweet Chinese girl around 19, airy short bob with see-through bangs and a "
        "small pearl hair clip, sparkling eyes, light blush, pastel-pink sailor-collar top",
        "#FBDCE4",
    ),
    "longanyuanfei_v3.1": (
        "a glamorous, confident young Chinese woman around 25, elegant updo, playful slightly "
        "haughty smirk with one raised eyebrow, bold red lips, deep-red silk qipao-style collar",
        "#F6D0CC",
    ),
    "xunanchuan_v3.1": (
        "a strikingly handsome Chinese man around 27, sharp jawline, neat textured black hair, "
        "deep calm gaze, faint confident smile, charcoal turtleneck, model-like presence",
        "#D2DBE6",
    ),
    "longanlang_v3.1": (
        "a handsome, reliable Chinese man around 30, tidy side-parted hair, warm assuring smile, "
        "clean-shaven, crisp navy shirt with open collar",
        "#D0DEF0",
    ),
    "longanyang_v3.1": (
        "a handsome, sunny Chinese young man around 21, fluffy tousled hair, bright boyish grin, "
        "clear skin, light-wash denim jacket over a white tee",
        "#D6EDF7",
    ),
    "libai_v3.1": (
        "a breathtakingly handsome young man in flowing white-and-pale-blue ancient Chinese "
        "scholar robes (guofeng style), long black hair half tied up with a simple jade pin, "
        "free-spirited bold laugh, holding a small wine gourd; an original fictional character, "
        "not any historical person",
        "#EDE6D6",
    ),
    "Emily_v3.1": (
        "a beautiful British woman around 25, soft wavy auburn hair, light freckles, "
        "bright friendly smile, camel trench-coat collar",
        "#EFE2D2",
    ),
    "Andy_v3.1": (
        "a handsome American man around 26, short curly brown hair, easy charming grin, "
        "light stubble, olive bomber jacket",
        "#DAEBD7",
    ),
}


def prompt(voice: Voice) -> str:
    subject, background = SUBJECT[voice.id]
    return (
        f"Head-and-shoulders portrait of {subject}. "
        "Original fictional character, does not resemble any real person, celebrity or existing "
        "character. Style: polished semi-realistic digital portrait, the attractive look of a "
        "popular social-media influencer profile photo, flawless soft skin, luminous eyes, "
        "soft beauty lighting with a gentle glow, high detail, magazine-cover quality, "
        "friendly expression looking at the viewer, face centred with generous margin around the "
        f"head. Plain softly lit background in {background} filling the entire square edge to "
        "edge. No circle, no badge, no border, no vignette, no white corners. "
        "No text, no letters, no logos, no watermark, no frame, no hands near the face."
    )


def _request(method: str, path: str, key: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        API + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read())


def _log(voice_id: str, job: dict) -> None:
    meta = {k: v for k, v in job.items() if k != "data"}
    meta["voice"] = voice_id
    log = Path("scratch/voice_call_avatars.jsonl")
    log.parent.mkdir(exist_ok=True)
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(meta, ensure_ascii=False) + "\n")


def generate(voice: Voice, key: str) -> bytes:
    job = _request(
        "POST",
        "/images/generations",
        key,
        {
            "model": MODEL,
            "prompt": prompt(voice),
            "size": "1024x1024",
            "n": 1,
            "response_format": "b64_json",
        },
    )
    for _ in range(120):
        data = job.get("data") or []
        if data and (data[0].get("b64_json") or data[0].get("url")):
            _log(voice.id, job)
            item = data[0]
            if item.get("b64_json"):
                return base64.b64decode(item["b64_json"])
            with urllib.request.urlopen(item["url"], timeout=120) as resp:
                return resp.read()
        if job.get("status") in {"failed", "error"}:
            _log(voice.id, job)
            raise RuntimeError(f"{voice.id}: {job}")
        time.sleep(4)
        job = _request("GET", f"/generations/{job['id']}", key)
    raise TimeoutError(voice.id)


def save(voice_id: str, raw: bytes) -> None:
    image = Image.open(io.BytesIO(raw)).convert("RGB").resize((512, 512), Image.LANCZOS)
    AVATAR_DIR.mkdir(exist_ok=True)
    image.save(AVATAR_DIR / f"{voice_id}.webp", "WEBP", quality=84, method=6)


def main() -> None:
    key = os.environ["LYNXCE_API_KEY"]
    force = "--force" in sys.argv
    wanted = {a for a in sys.argv[1:] if not a.startswith("--")}
    todo = [
        v
        for v in VOICES
        if (not wanted or v.id in wanted)
        and (force or not (AVATAR_DIR / f"{v.id}.webp").exists())
    ]

    def run(voice: Voice) -> str:
        error: Exception | None = None
        for _ in range(2):  # one retry, then report and keep going
            try:
                save(voice.id, generate(voice, key))
                return f"ok   {voice.id}"
            except Exception as exc:  # noqa: BLE001
                error = exc
        return f"FAIL {voice.id}: {error}"

    # Two at a time: the image API is shared with production traffic.
    with ThreadPoolExecutor(max_workers=2) as pool:
        for future in as_completed([pool.submit(run, v) for v in todo]):
            print(future.result(), flush=True)


if __name__ == "__main__":
    main()
