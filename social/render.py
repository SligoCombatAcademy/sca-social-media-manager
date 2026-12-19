import io
import json
import shutil
import subprocess
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path

from django.core.files import File
from django.core.files.storage import default_storage as store
from django.db.models import Max
from django.utils.timezone import now
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps, ImageStat

from .core import ai, check, eligible, env, generate, running, validate
from .models import Post

Image.MAX_IMAGE_PIXELS = 40000000


def run(*args):
    return subprocess.run(
        list(map(str, args)), capture_output=True, check=True, timeout=240
    ).stdout


def ff(*args):
    return run(
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-protocol_whitelist",
        "file,pipe",
        "-threads",
        2,
        *args,
    )


def probe(file):
    data = json.loads(
        run(
            "ffprobe",
            "-format_whitelist",
            "mov,matroska,mp3,wav,aac",
            "-protocol_whitelist",
            "file,pipe",
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            file,
        )
    )
    video = next((x for x in data["streams"] if x["codec_type"] == "video"), {})
    check(
        data["format"]["format_name"].split(",")[0]
        in ("mov", "mp3", "wav", "matroska", "aac"),
        "Unsupported file",
    )
    length = float(data["format"]["duration"])
    check(
        0 < length <= 1800
        and video.get("width", 0) * video.get("height", 0) <= 17000000,
        "Size or duration",
    )
    return video, length, any(x["codec_type"] == "audio" for x in data["streams"])


def local(m, d):
    path = d / str(m.id)
    with m.original.open("rb") as src, path.open("wb") as out:
        shutil.copyfileobj(src, out)
    return path


def analyse(m):
    running()
    with tempfile.TemporaryDirectory() as tmp:
        path = local(m, Path(tmp))
        frames = []
        if m.kind == "image":
            im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
            info = {
                "dimensions": im.size,
                "brightness": int(ImageStat.Stat(im.convert("L")).mean[0]),
            }
            im.thumbnail((512, 512))
            b = io.BytesIO()
            im.save(b, "JPEG")
            frames.append(b.getvalue())
        else:
            v, length, audio = probe(path)
            info = dict(seconds=length, audio=audio)
            if v:
                for i in range(5):
                    frames.append(
                        ff(
                            "-ss",
                            i * length / 5,
                            "-i",
                            path,
                            "-frames:v",
                            1,
                            "-vf",
                            "scale=400:-2",
                            "-f",
                            "mjpeg",
                            "pipe:1",
                        )
                    )
        c = running()
        if frames and m.safe and not m.junior and c.reserve_cents and env("XAI_KEY"):
            result = ai(
                "Analyse " + m.kind,
                "Classify MMA activity, technique, event, quality, suitable formats. No names. Return JSON activity, quality, formats and highlight (best frame index from zero).",
                frames,
            )
            info.update(
                {
                    k: result.get(k)
                    for k in ["activity", "quality", "formats", "highlight"]
                }
            )
        m.analysis = info
        m.save(update_fields=["analysis"])


def overlay(p, c, h):
    layer = Image.new("RGBA", (1080, h))
    draw = ImageDraw.Draw(layer)
    font = "/usr/share/fonts/truetype/dejavu/" + c.font + ".ttf"
    draw.rounded_rectangle((56, 155, 185, 215), 12, c.colour)
    draw.text((78, 160), "SCA", font=ImageFont.truetype(font, 39), fill="white")
    if c.logo:
        with c.logo.open() as src:
            logo = Image.open(src).convert("RGBA")
            logo.thumbnail((150, 150))
            layer.alpha_composite(logo, (860, 145))
    if p.style != "Clean" and p.hook:
        for size in range(76, 31, -2):
            face = ImageFont.truetype(font, size)
            lines = [""]
            for word in p.hook.split():
                if face.getlength(lines[-1] + word) > 890:
                    lines.append("")
                lines[-1] += word + " "
            if len(lines) <= 3 and all(face.getlength(x) <= 920 for x in lines):
                break
        check(all(face.getlength(x) <= 920 for x in lines), "Shorten hook")
        y = h - int(h * 0.22) - len(lines) * (size + 10)
        draw.rectangle(
            (50, y - 20, 1020, y + len(lines) * (size + 10) + 25), (12, 10, 19, 220)
        )
        draw.rectangle((50, y - 20, 62, y + len(lines) * (size + 10) + 25), c.colour)
        draw.multiline_text(
            (85, y), "\n".join(lines), font=face, fill="white", spacing=9
        )
    return layer


def save(path):
    with path.open("rb") as src:
        return store.save("renders/" + uuid.uuid4().hex + path.suffix, File(src))


def photo(p, c, paths, d, index=0):
    h = 1920 if p.format == "Story" else 1350
    out = Image.new("RGB", (1080, h))
    for i, path in enumerate(paths):
        im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        im = ImageOps.fit(im, (1080, h // len(paths)))
        im = ImageEnhance.Contrast(ImageOps.autocontrast(im, cutoff=0.3)).enhance(1.03)
        if ImageStat.Stat(im.convert("L")).mean[0] < 90:
            im = ImageEnhance.Brightness(im).enhance(1.1)
        if p.style == "Cutout":
            # Connected solid-colour backdrop only. Never synthesise subject pixels.
            rgba = im.convert("RGBA")
            for corner in [
                (0, 0),
                (1079, 0),
                (0, im.height - 1),
                (1079, im.height - 1),
            ]:
                ImageDraw.floodfill(rgba, corner, (0, 0, 0, 0), thresh=35)
            im = Image.new("RGB", rgba.size, c.colour)
            im.paste(rgba, mask=rgba)
        out.paste(im, (0, i * h // len(paths)))
    headings = p.slides.splitlines()
    if headings and p.format == "Carousel":
        from copy import copy

        p = copy(p)
        p.hook = headings[index]
    layer = overlay(p, c, h)
    if p.style == "Lesson":
        draw = ImageDraw.Draw(layer)
        draw.text(
            (64, 260),
            f"{index + 1:02}",
            font=ImageFont.truetype(
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 120
            ),
            fill=c.colour,
            stroke_width=3,
            stroke_fill="black",
        )
    out.paste(layer, mask=layer)
    f = d / "post.jpg"
    out.save(f, quality=91)
    Image.open(f).verify()
    check(f.stat().st_size < 8000000, "Photo too large")
    return save(f)


def reel(p, c, clips, d, music=None):
    overlay(p, c, 1920).save(d / "brand.png")
    parts = []
    for i, (m, path) in enumerate(clips[:4]):
        v, length, audio = probe(path)
        start = max(
            0, min(length - 6, length * int(m.analysis.get("highlight") or 0) / 5)
        )
        speed = 0.8 if i % 2 else 1
        duration = min(7, length - start) / speed
        segment = d / f"{i}.mp4"
        vf = f"setpts=PTS/{speed},scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,fade=in:d=0.18,fade=out:st={max(duration - 0.2, 0)}:d=0.2"
        ff(
            "-ss",
            start,
            "-i",
            path,
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=stereo",
            "-map",
            "0:v:0",
            "-map",
            "0:a:0" if audio else "1:a",
            "-vf",
            vf,
            "-af",
            f"atempo={speed},apad",
            "-ar",
            48000,
            "-ac",
            2,
            "-t",
            duration,
            "-c:a",
            "aac",
            "-c:v",
            "libx264",
            "-threads",
            3,
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            segment,
        )
        parts.append("file '" + str(segment) + "'")
    (d / "parts").write_text("\n".join(parts))
    joined = d / "joined.mp4"
    ff("-f", "concat", "-safe", 0, "-i", d / "parts", "-c", "copy", joined)
    filters = "[0:v][1:v]overlay=0:0"
    if (
        not music
        and env("XAI_KEY")
        and c.reserve_cents
        and not any(m.junior for m, _ in clips)
    ):
        words = ai(
            "Subtitles",
            audio=ff("-i", joined, "-ar", 16000, "-ac", 1, "-f", "wav", "pipe:1"),
        )

        def ts(t):
            return "00:00:%02d,%03d" % (int(t), int(t * 1000) % 1000)

        if words:
            subs = d / "speech.srt"
            subs.write_text(
                "\n\n".join(
                    f"{i + 1}\n{ts(w['start'])} --> {ts(w['end'])}\n"
                    + w["text"].replace("\n", " ")
                    for i, w in enumerate(words)
                )
            )
            filters += (
                f",subtitles={subs}:force_style='FontSize=12,MarginV=48,Outline=1'"
            )
    dest = d / "reel.mp4"
    ff(
        "-i",
        joined,
        "-i",
        d / "brand.png",
        *(["-stream_loop", -1, "-i", music] if music else []),
        "-filter_complex",
        filters + "[v]",
        "-map",
        "[v]",
        "-map",
        "2:a" if music else "0:a",
        "-shortest",
        "-c:v",
        "libx264",
        "-threads",
        3,
        "-preset",
        "veryfast",
        "-maxrate",
        "10M",
        "-bufsize",
        "12M",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        dest,
    )
    v, length, audio = probe(dest)
    check(
        3 <= length <= 60
        and audio
        and (v["width"], v["height"], v["codec_name"]) == (1080, 1920, "h264"),
        "Invalid Reel",
    )
    ff("-ss", 1, "-i", dest, "-frames:v", 1, d / "cover.jpg")
    p.duration = length
    return [save(dest), save(d / "cover.jpg")]


def render(p):
    c = running()
    if not p.media.exists() and not p.manual:
        kind = "video" if p.format == "Reel" else "image"
        pool = (
            eligible()
            .filter(kind=kind)
            .exclude(post__published__gt=now() - timedelta(days=6))
            .exclude(post__state__in=["Ready", "Sending", "Planned"])
            .annotate(last=Max("post__published"))
            .order_by("last", "id")
        )
        selection = list(pool[: {"Carousel": 4, "Reel": 2}.get(p.format, 1)])
        check(
            len(selection) >= (2 if p.format == "Carousel" else 1),
            "Insufficient unused media",
        )
        p.media.set(selection)
    items = list(p.media.all())
    check(items and all(m.safe for m in items), "Need cleared media")
    if not p.caption:
        generate(p)
    validate(p)
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        paths = [(m, local(m, d)) for m in items]
        if p.format == "Reel":
            videos = [x for x in paths if x[0].kind == "video"]
            check(
                1 <= len(videos) <= 4 and all(m.kind != "image" for m in items),
                "Select 1–4 videos",
            )
            files = reel(
                p,
                c,
                videos,
                d,
                next((path for m, path in paths if m.kind == "audio"), None),
            )
        else:
            check(
                all(m.kind == "image" for m in items)
                and (
                    2 <= len(items) <= 10
                    if p.format == "Carousel"
                    else len(items) <= (4 if p.style == "Collage" else 1)
                ),
                "Check photo count",
            )
            check(
                not p.slides or len(p.slides.splitlines()) == len(items),
                "Match headings to photos",
            )
            files = (
                [photo(p, c, [path], d, i) for i, (_, path) in enumerate(paths)]
                if p.format == "Carousel"
                else [photo(p, c, [path for _, path in paths], d)]
            )
        validate(p)
        if not Post.objects.filter(
            pk=p.id, revision=p.revision, state="Planned"
        ).update(
            files=files,
            state="Ready",
            caption=p.caption,
            hook=p.hook,
            hashtags=p.hashtags,
            style=p.style,
            slides=p.slides,
            duration=p.duration,
            facts=p.facts,
        ):
            for name in files:
                store.delete(name)
