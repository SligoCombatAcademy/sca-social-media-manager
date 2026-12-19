"""Limit raw media retention, prioritise time-sensitive Stories and refresh stale copy."""

from datetime import timedelta

from django.db import transaction
from django.utils.timezone import localdate, now

from .actions import purge, remove, reset
from .core import eligible, facts, log, queue
from .models import Control, Job, Media, Post, Record


@transaction.atomic
def maintenance():
    c = Control.objects.select_for_update().get(pk=1)
    cutoff = now() - timedelta(days=c.retention_days)
    if c.retention_days:
        for m in Media.objects.filter(created__lt=cutoff)[:25]:
            remove(m)
            log("Retention", message="Expired original and derivatives removed")
    for p in Post.objects.filter(state__in=["Superseded", "Cancelled"]).exclude(
        files=[]
    )[:40]:
        purge(p.files)
        p.files = []
        p.save(update_fields=["files"])
    Record.objects.filter(kind="Job", created__lt=now() - timedelta(days=90)).delete()
    Job.objects.filter(state="done", due__lt=now() - timedelta(days=90)).delete()


@transaction.atomic
def refresh():
    c = Control.objects.select_for_update().get(pk=1)
    if c.paused:
        return
    f = facts()
    for p in (
        Post.objects.filter(state="Ready", manual=False, at__gt=now())
        .exclude(facts="")
        .exclude(facts=f.key if f else "")
    ):
        p.caption = p.hook = p.hashtags = p.slides = ""
        reset(p)
    if (
        f
        and f.data.get("story")
        and not Record.objects.filter(key="trigger:" + f.key).exists()
    ):
        at = now() + timedelta(minutes=35)
        if (
            not Post.objects.filter(
                at__range=(at - timedelta(minutes=40), at + timedelta(minutes=40))
            )
            .exclude(state__in=["Superseded", "Cancelled"])
            .exists()
            and Post.objects.filter(format="Story", at__date=localdate())
            .exclude(state__in=["Superseded", "Cancelled"])
            .count()
            < 3
        ):
            p = Post.objects.create(format="Story", at=at, facts=f.key)
            Record.objects.create(
                key="trigger:" + f.key, kind="Story request", data={"post": p.id}
            )
    for p in Post.objects.filter(state="Planned", manual=False, campaign__isnull=False):
        if not f or p.campaign_id not in f.data.get("available", []):
            continue
        if p.facts != f.key:
            p.facts = f.key
            p.revision += 1
            p.save()
    for p in Post.objects.filter(state="Planned", manual=False, at__gt=now()).order_by(
        "at"
    ):
        if p.campaign and (not f or p.campaign_id not in f.data.get("available", [])):
            continue
        if not c.reserve_cents or not c.monthly_usd or not c.daily_usd:
            continue
        kind = "video" if p.format == "Reel" else "image"
        need = 2 if p.format == "Carousel" else 1
        if (
            not p.media.exists()
            and eligible()
            .filter(kind=kind)
            .exclude(post__state__in=["Ready", "Sending", "Planned"])
            .count()
            < need
        ):
            Record.objects.get_or_create(
                key=f"need:{kind}:{localdate()}",
                defaults={
                    "kind": "Footage",
                    "data": {
                        "request": "Please upload "
                        + (
                            "vertical 6–12 second training clips with clear audio."
                            if kind == "video"
                            else "a series of cleared photos showing one technique step by step."
                        )
                    },
                },
            )
            continue
        queue(f"render:{p.id}:{p.revision}")


@transaction.atomic
def support_reels():
    c = Control.objects.select_for_update().get(pk=1)
    if not c.cross_promote or c.paused:
        return
    for reel in Post.objects.filter(
        format="Reel", state="Published", published__gt=now() - timedelta(minutes=20)
    ):
        key = f"support:{reel.id}"
        if len(reel.files) < 2 or Record.objects.filter(key=key).exists():
            continue
        at = reel.published + timedelta(minutes=50)
        if (
            Post.objects.filter(
                at__range=(at - timedelta(minutes=40), at + timedelta(minutes=40))
            )
            .exclude(state__in=["Superseded", "Cancelled"])
            .exists()
        ):
            continue
        if not reel.media.exists() or not all(m.safe for m in reel.media.all()):
            continue
        import uuid

        from django.core.files.storage import default_storage

        with default_storage.open(reel.files[1]) as cover:
            name = default_storage.save(f"renders/{uuid.uuid4().hex}.jpg", cover)
        story = Post.objects.create(
            format="Story",
            state="Ready",
            at=at,
            hook=reel.hook or "New Reel",
            caption=reel.caption,
            files=[name],
            campaign=reel.campaign,
            facts=reel.facts,
        )
        story.media.set(reel.media.all())
        Record.objects.create(key=key, kind="Reel Story", data={"post": story.pk})
