import hashlib
import uuid
from datetime import timedelta

from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Sum
from django.utils.timezone import now
from PIL import Image

from .core import check, facts, log, plan, queue
from .forms import Brand, Editor, Permissions, Promotion, Settings, Upload
from .models import FORMATS, Campaign, Control, Job, Media, Post, Record
from .render import probe


def form_save(form):
    check(form.is_valid(), str(form.errors.as_text())[:450])
    return form.save()


@transaction.atomic
def upload(r):
    f = r.FILES["file"]
    form = Upload(r.POST)
    check(form.is_valid(), "Check metadata")
    m = form.save(commit=False)
    m.size = f.size
    check(0 < m.size <= 1024**3, "Maximum 1 GB")
    m.owner = r.user.username or "public visitor"
    m.name = f.name[:180]
    hasher = hashlib.sha256()
    for chunk in f.chunks():
        hasher.update(chunk)
    m.digest = hasher.hexdigest()
    f.seek(0)
    try:
        im = Image.open(f, formats=["JPEG", "PNG", "WEBP"])
        im.verify()
        m.kind = "image"
        ext = im.format.lower()
    except Exception:
        check(hasattr(f, "temporary_file_path"), "Invalid file")
        v, _, a = probe(f.temporary_file_path())
        check(v or a, "Unsupported media")
        m.kind = "video" if v else "audio"
        ext = "mp4" if v else "m4a"
    c = Control.objects.select_for_update().get(pk=1)
    check(
        (Media.objects.aggregate(s=Sum("size"))["s"] or 0) + m.size
        <= c.storage_mb * 1000000,
        "Storage limit",
    )
    check(not Media.objects.filter(digest=m.digest).exists(), "Duplicate upload")
    f.seek(0)
    m.original.save("originals/" + uuid.uuid4().hex + "." + ext, f, save=False)
    m.save()
    queue(f"analyse:{m.pk}")
    log("Upload", actor=m.owner, media=m.pk, confirmed=m.consent, junior=m.junior)
    return m.pk


def purge(names):
    for name in names:
        transaction.on_commit(lambda n=name: default_storage.delete(n))


def reset(p):
    purge(p.files)
    p.files = []
    p.duration = None
    p.container = ""
    p.state = "Planned"
    p.revision += 1
    p.facts = facts().key if p.campaign and facts() else ""
    p.save()


def remove(m):
    for p in m.post_set.all():
        purge(p.files)
        p.files = []
        p.revision += 1
        if p.state not in ["Sending", "Published"]:
            p.state = "Cancelled"
        p.save()
    purge([m.original.name])
    m.delete()


@transaction.atomic
def act(op, d, actor, files=None):
    c = Control.objects.select_for_update().get(pk=1)
    i = d.get("id")
    log("Audit", actor=actor, action=op, target=i)
    if op in ["pause", "resume"]:
        c.paused = op == "pause"
        c.save(update_fields=["paused"])
    elif op == "frequency":
        field = d["field"]
        check(field in ["ai", "total"] + [x.lower() for x in FORMATS], "Unknown target")
        val = int(d["value"])
        check(0 <= val <= (1 if field == "ai" else 21), "Target out of range")
        setattr(c, field, val)
        c.save(update_fields=[field])
        plan(True)
    elif op in ["brand", "settings"]:
        form_save((Settings if op == "settings" else Brand)(d, files, instance=c))
        plan(True)
    elif op == "campaign":
        item = form_save(
            Promotion(d, instance=Campaign.objects.get(pk=i) if i else None)
        )
        plan(True)
        return item.pk
    elif op in ["media", "erase", "analyse"]:
        m = Media.objects.get(pk=i)
        if op == "erase":
            remove(m)
        elif op == "analyse":
            queue(f"analyse:{i}:{uuid.uuid4()}")
        else:
            form_save(Permissions(d, instance=m))
            log(
                "Permission",
                media=m.id,
                consent=m.consent,
                junior=m.junior,
                actor=actor,
            )
            if not m.safe:
                for p in m.post_set.exclude(state__in=["Published", "Sending"]):
                    reset(p)
                    p.state = "Restricted"
                    p.save()
    elif op in ["post", "cancel", "delete", "now", "regenerate"]:
        p = Post.objects.select_for_update().get(pk=i) if i else Post()
        check(p.state not in ["Published", "Sending", "Superseded"], "Locked post")
        p.manual = True
        if op == "delete":
            purge(p.files)
            p.delete()
        elif op == "cancel":
            p.state = "Cancelled"
            p.save()
        elif op == "now":
            check(
                c.live and not c.paused and p.state == "Ready",
                "Must be ready with publishing enabled",
            )
            p.at = now()
            p.revision += 1
            p.save()
            queue(f"publish:{p.id}:{p.revision}")
        else:
            if op == "post":
                p = form_save(Editor(d, instance=p))
            else:
                p.caption = p.hook = p.hashtags = p.slides = ""
            reset(p)
            queue(f"render:{p.id}:{p.revision}")
            return p.pk
    elif op == "retry":
        Job.objects.filter(pk=i, state="failed").update(
            state="pending", attempts=0, due=now()
        )
    elif op in ["instruction", "footage", "website"]:
        msg = d["text"].strip()
        check(0 < len(msg) <= 1500, "Invalid message")
        if op == "website":
            check(
                d["type"]
                in ["facts_request", "landing_request", "results", "completed"],
                "Invalid request",
            )
            rec = Record.objects.create(
                kind="Outgoing",
                key=str(uuid.uuid4()),
                data={"type": d["type"], "text": msg},
            )
            queue(f"send:{rec.id}")
        else:
            days = int(d.get("days") or 0)
            check(0 <= days <= 365, "Invalid expiry")
            rec = (
                Record.objects.get(pk=i, kind=op.title())
                if i
                else Record(kind=op.title())
            )
            rec.data = {"text": msg}
            rec.expires = now() + timedelta(days=days) if days else None
            rec.save()
        return rec.id
    else:
        raise ValueError()
