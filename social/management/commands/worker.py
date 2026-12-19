import os
import time
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import close_old_connections, transaction
from django.db.models import Q
from django.utils.timezone import localdate, now

from social.core import (
    Blocked,
    ai,
    current_job,
    deliver,
    eligible,
    log,
    plan,
    queue,
    weekly,
)
from social.lifecycle import maintenance, refresh, support_reels
from social.meta import collect, publish, reconcile
from social.models import Control, Job, Media, Post, Record
from social.render import analyse, render


def tick():
    c = Control.get()
    Control.objects.filter(pk=1).update(heartbeat=now())
    bucket = int(time.time())
    if c.token:
        queue(f"insights:{bucket // 21600}")
    for p in Post.objects.filter(state="Sending"):
        queue(f"check:{p.id}:{bucket // 600}")
    queue("weekly:" + str(localdate().isocalendar()[:2]))
    queue(f"maintenance:{localdate()}")
    if c.paused:
        return
    plan()
    if c.cross_promote:
        support_reels()
    if os.getenv("XAI_KEY"):
        refresh()
    if c.research_days and c.reserve_cents and os.getenv("XAI_KEY"):
        queue(f"research:{bucket // (86400 * c.research_days)}")
    for m in Media.objects.filter(analysis={}, archived=False):
        queue(f"analyse:{m.id}")
    for p in Post.objects.filter(state="Planned", at__gt=now()):
        if p.caption:
            queue(f"render:{p.id}:{p.revision}")
    if c.live and c.token:
        for p in Post.objects.filter(
            state="Ready", at__lte=now(), at__gte=now() - timedelta(minutes=15)
        ):
            queue(f"publish:{p.id}:{p.revision}")
    if eligible().count() < c.total:
        Record.objects.get_or_create(
            key="need:" + str(localdate()),
            defaults=dict(
                kind="Footage",
                data={
                    "request": "Please upload cleared vertical technique clips and training photos."
                },
            ),
        )


def perform(key):
    op, i, *args = key.split(":")
    if op == "maintenance":
        maintenance()
    elif op == "weekly":
        weekly()
    elif op == "analyse":
        analyse(Media.objects.get(pk=i))
    elif op == "send":
        deliver(Record.objects.get(pk=i))
    elif op == "insights":
        collect()
    elif op == "check":
        p = Post.objects.filter(pk=i, state="Sending").first()
        if p:
            reconcile(p)
    elif op == "research":
        log(
            "Research",
            **ai(
                "Research",
                "Use web search for public Irish MMA content trends and local opportunities. Return JSON findings, sources and suggestions for original experiments. Never copy text.",
            ),
        )
    else:
        p = Post.objects.filter(
            pk=i, revision=args[0], state="Ready" if op == "publish" else "Planned"
        ).first()
        if p:
            (publish if op == "publish" else render)(p)


@transaction.atomic
def claim():
    c = Control.objects.select_for_update().get(pk=1)
    jobs = Job.objects.filter(state__in=["pending", "working"], due__lte=now())
    jobs.filter(attempts__gte=5).update(state="failed", error="Lease expired")
    if c.paused:
        jobs = jobs.exclude(
            Q(key__startswith="render")
            | Q(key__startswith="analyse")
            | Q(key__startswith="publish")
            | Q(key__startswith="research")
        )
    if (
        Job.objects.filter(
            state="working", due__gt=now(), key__startswith="render"
        ).count()
        >= c.render_slots
    ):
        jobs = jobs.exclude(key__startswith="render")
    j = jobs.filter(attempts__lt=5).order_by("due").first()
    if j:
        j.state = "working"
        j.attempts += 1
        j.due = now() + timedelta(minutes=40)
        j.save()
    return j


def execute(j):
    current_job.set(j.key)
    try:
        perform(j.key)
        j.state = "done"
        j.error = ""
    except Exception as e:
        j.state = "failed" if j.attempts >= 5 else "pending"
        j.error = str(e)[:100] if isinstance(e, Blocked) else type(e).__name__
        j.due = now() + timedelta(seconds=30 * 2**j.attempts)
    current_job.set(None)
    Job.objects.filter(pk=j.pk, attempts=j.attempts).update(
        state=j.state, error=j.error, due=j.due
    )
    log("Job", job=j.key, state=j.state, error=j.error)


class Command(BaseCommand):
    def handle(self, **kw):
        last = 0
        while True:
            try:
                close_old_connections()
                if time.time() - last >= 30:
                    tick()
                    last = time.time()
                job = claim()
                if job:
                    execute(job)
                else:
                    time.sleep(3)
            except Exception as e:
                self.stderr.write(type(e).__name__)
                time.sleep(10)
