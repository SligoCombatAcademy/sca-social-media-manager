import os
import time
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests
from cryptography.fernet import Fernet
from django.core import signing
from django.db import transaction
from django.utils.timezone import now

from .core import check, env, log, running, validate
from .models import Control, Post, Record

graph = "https://graph.instagram.com/"


def cipher():
    return Fernet(os.environ["TOKEN_KEY"].encode())


def token(c):
    return cipher().decrypt(c.token.encode()).decode()


def connect(code):
    r = requests.post(
        "https://api.instagram.com/oauth/access_token",
        data=dict(
            client_id=os.environ["IG_ID"],
            client_secret=os.environ["IG_SECRET"],
            code=code,
            grant_type="authorization_code",
            redirect_uri=os.environ["PUBLIC_URL"] + "/callback",
        ),
        timeout=20,
    )
    r.raise_for_status()
    long = requests.get(
        graph + "access_token",
        params=dict(
            grant_type="ig_exchange_token",
            client_secret=os.environ["IG_SECRET"],
            access_token=r.json()["access_token"],
        ),
        timeout=20,
    )
    long.raise_for_status()
    c = Control.get()
    c.token = cipher().encrypt(long.json()["access_token"].encode()).decode()
    c.account = str(r.json()["user_id"])
    c.live = False
    c.connected = now()
    c.save(update_fields=["account", "token", "connected", "live"])


def api(c, path, post=False, **data):
    url = graph + env("IG_VERSION", "v27.0") + "/" + path
    r = requests.request(
        "POST" if post else "GET",
        url,
        headers={"Authorization": "Bearer " + token(c)},
        timeout=25,
        **({"data": data} if post else {"params": data}),
    )
    check(r.status_code != 429, "Instagram rate limit")
    r.raise_for_status()
    return r.json()


def asset(p, index):
    return (
        os.environ["PUBLIC_URL"]
        + "/asset/"
        + signing.dumps([p.id, p.revision, index], salt="ig")
    )


def container(c, **fields):
    key = api(c, c.account + "/media", True, **fields)["id"]
    for _ in range(24):
        state = api(c, key, fields="status_code")["status_code"]
        if state == "FINISHED":
            return key
        check(state not in ["ERROR", "EXPIRED"], "Meta rejected media")
        time.sleep(5)
    raise TimeoutError()


def publish(p):
    c = running()
    check(
        c.live and c.token and p.state == "Ready" and p.files, "Publishing unavailable"
    )
    validate(p)
    copy = "\n\n".join([p.hook, p.caption, p.hashtags]).strip()
    if p.campaign and p.campaign.landing:
        u = urlsplit(p.campaign.landing)
        query = dict(parse_qsl(u.query))
        query.update(
            utm_source="instagram",
            utm_medium="social",
            utm_campaign=str(p.campaign_id),
            utm_content=str(p.id),
        )
        copy += "\n" + urlunsplit(u._replace(query=urlencode(query)))
    check(len(copy) <= 2200, "Caption length")
    account = c.account
    if not p.container:
        fields = {"caption": copy}
        if p.format == "Carousel":
            children = [
                container(c, image_url=asset(p, i), is_carousel_item="true")
                for i in range(len(p.files))
            ]
            fields.update(media_type="CAROUSEL", children=",".join(children))
        elif p.format == "Reel":
            fields.update(
                media_type="REELS", video_url=asset(p, 0), cover_url=asset(p, 1)
            )
        elif p.format == "Story":
            fields = {"media_type": "STORIES", "image_url": asset(p, 0)}
        else:
            fields.update(image_url=asset(p, 0))
        key = container(c, **fields)
        if not Post.objects.filter(
            pk=p.id, state="Ready", revision=p.revision, container=""
        ).update(container=key):
            return
        p.container = key
    with transaction.atomic():
        c = Control.objects.select_for_update().get(pk=1)
        check(c.live and not c.paused and c.account == account, "Paused")
        locked = Post.objects.select_for_update().get(pk=p.id)
        if locked.state != "Ready" or locked.revision != p.revision:
            return
        check(now() - timedelta(minutes=15) <= locked.at <= now(), "Outside window")
        check(
            not Post.objects.filter(
                published__gt=now() - timedelta(minutes=30)
            ).exists()
            and not Post.objects.filter(state="Sending").exists(),
            "Publication hold",
        )
        validate(locked)
        locked.state = "Sending"
        locked.save(update_fields=["state"])
    try:
        result = api(c, c.account + "/media_publish", True, creation_id=p.container)
    except Exception:
        log(
            "Issue",
            post=p.id,
            message="Ambiguous publish response. Automatic resends held for reconciliation.",
        )
        raise
    Post.objects.filter(pk=p.id, state="Sending").update(
        state="Published", remote=result["id"], published=now()
    )


def reconcile(p):
    c = Control.get()
    status = api(c, p.container, fields="status_code")["status_code"]
    if status == "PUBLISHED":
        rows = api(c, c.account + "/media", fields="id,caption")["data"]
        matches = [
            r["id"]
            for r in rows
            if r.get("caption") == "\n\n".join([p.hook, p.caption, p.hashtags]).strip()
        ]
        Post.objects.filter(pk=p.id, state="Sending").update(
            state="Published",
            published=now(),
            remote=matches[0] if len(matches) == 1 else "",
        )
    elif status in ["ERROR", "EXPIRED"]:
        Post.objects.filter(pk=p.id, state="Sending").update(state="Review")


def collect():
    c = Control.get()
    if now() - c.connected > timedelta(days=40):
        r = requests.get(
            graph + "refresh_access_token",
            params={"grant_type": "ig_refresh_token", "access_token": token(c)},
            timeout=20,
        )
        r.raise_for_status()
        c.token = cipher().encrypt(r.json()["access_token"].encode()).decode()
        c.connected = now()
        c.save(update_fields=["token", "connected"])
    log("Account", **api(c, c.account, fields="followers_count,media_count,username"))
    from django.utils.timezone import localtime

    midnight = localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    if not Record.objects.filter(
        kind="Account insights", created=midnight - timedelta(days=1)
    ).exists():
        try:
            rows = api(
                c,
                c.account + "/insights",
                metric="profile_views,profile_links_taps",
                period="day",
                metric_type="total_value",
                since=int((midnight - timedelta(days=1)).timestamp()),
                until=int(midnight.timestamp()),
            )["data"]
            Record.objects.create(
                kind="Account insights",
                created=midnight - timedelta(days=1),
                data={
                    r["name"]: r["total_value"]["value"]
                    for r in rows
                    if "value" in r.get("total_value", {})
                },
            )
        except requests.HTTPError as error:
            if error.response.status_code != 400:
                raise
            log("Issue", message="Account insights unavailable")

    log(
        "Instagram",
        items=api(c, c.account + "/media", fields="id,media_type,timestamp,permalink")[
            "data"
        ],
    )
    for p in Post.objects.filter(published__gt=now() - timedelta(days=90)).exclude(
        remote=""
    ):
        metrics = "reach,views,total_interactions,shares"
        if p.format != "Story":
            metrics += ",saved,likes,comments"
        if p.format == "Reel":
            metrics += ",ig_reels_avg_watch_time,ig_reels_video_view_total_time"
        try:
            rows = api(c, p.remote + "/insights", metric=metrics)["data"]
            p.metrics = {
                r["name"]: r["values"][0]["value"] for r in rows if r.get("values")
            }
            p.save(update_fields=["metrics"])
            log("Snapshot", post=p.id, metrics=p.metrics)
        except requests.HTTPError as error:
            if error.response.status_code != 400:
                raise
            log("Issue", post=p.id, message="Insights unavailable")
