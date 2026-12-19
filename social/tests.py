import io
import json
import os
import tempfile
import time
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils.timezone import localdate, now
from PIL import Image

from .actions import act
from .core import Blocked, ai, generate, plan, sign, stats, validate, weekly
from .management.commands.worker import claim, execute
from .meta import publish, reconcile
from .models import Campaign, Control, Job, Media, Post, Record
from .render import analyse, ff, probe, render
from .views import pages


class Workflows(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        override = self.settings(MEDIA_ROOT=temp.name)
        override.enable()
        self.addCleanup(override.disable)
        self.owner = User.objects.create_superuser(
            "owner", password="not-a-real-password"
        )
        self.client.force_login(self.owner)
        self.c = Control.get()
        self.c.paused = False
        self.c.save()

    def photo(self, color="blue", **extra):
        data = io.BytesIO()
        Image.new("RGB", (800, 600), color).save(data, "JPEG")
        return self.client.post(
            "/upload",
            {
                "op": "upload",
                "file": SimpleUploadedFile("mat.jpg", data.getvalue()),
                "consent": "on",
                **extra,
            },
        )

    def post(self, fmt="Photo"):
        self.photo()
        p = Post.objects.create(
            format=fmt,
            at=now(),
            hook="Find your balance",
            caption="Work on your stance.",
        )
        p.media.set(Media.objects.all())
        return p

    def test_pages(self):
        for page in [*pages, "post", "campaign", "upload"]:
            self.assertEqual(self.client.get("/" + page).status_code, 200, page)

    def test_auth(self):
        self.client.logout()
        self.assertEqual(self.client.get("/").status_code, 302)
        self.assertEqual(
            self.client.post(
                "/login", dict(username="owner", password="not-a-real-password")
            ).status_code,
            302,
        )

    def test_coach(self):
        self.client.force_login(User.objects.create_user("coach"))
        self.assertRedirects(self.client.get("/settings"), "/upload")
        self.client.post("/upload", {"op": "pause"})
        self.assertFalse(Control.get().paused)
        self.assertEqual(self.photo().status_code, 200)
        self.assertEqual(self.client.get("/preview/media/1/0").status_code, 404)

    def test_duplicate(self):
        self.assertEqual(self.photo().status_code, 200)
        self.assertEqual(self.photo().json()["error"], "Duplicate upload")

    def test_junior(self):
        self.photo(junior="on")
        p = self.post()
        self.assertRaises(Blocked, render, p)
        m = Media.objects.get()
        m.evidence = "guardian-record"
        m.save()
        validate(p)
        act("media", {"id": m.id, "junior": "on"}, "owner")
        self.assertRaises(Blocked, validate, p)

    def test_images(self):
        p = self.post()
        analyse(p.media.first())
        render(p)
        p.refresh_from_db()
        self.assertEqual(
            Image.open(default_storage.path(p.files[0])).size, (1080, 1350)
        )
        self.photo("orange")
        p = self.post("Carousel")
        render(p)
        p.refresh_from_db()
        self.assertEqual(len(p.files), 2)

    def test_reel(self):
        f = self.root / "clip.mp4"
        ff("-f", "lavfi", "-i", "testsrc2=size=480x720:rate=30", "-t", 4, f)
        r = self.client.post(
            "/upload",
            dict(
                op="upload",
                file=SimpleUploadedFile("clip.mp4", f.read_bytes()),
                consent="on",
            ),
        )
        self.assertEqual(r.status_code, 200)
        m = Media.objects.get()
        analyse(m)
        p = Post.objects.create(
            at=now(), format="Reel", hook="On the mats", caption="Training"
        )
        p.media.add(m)
        render(p)
        p.refresh_from_db()
        self.assertEqual(probe(default_storage.path(p.files[0]))[0]["height"], 1920)
        self.assertTrue(default_storage.exists(p.files[1]))

    def test_pause(self):
        p = self.post()
        act("pause", {}, "owner")
        self.assertRaises(Blocked, render, p)
        self.assertRaises(Blocked, publish, p)

    def test_schedule(self):
        plan()
        n = Post.objects.count()
        plan()
        self.assertEqual(Post.objects.count(), n)
        self.assertTrue(n)
        p = Post.objects.first()
        p.manual = True
        p.save()
        act("frequency", {"field": "total", "value": 0}, "owner")
        self.assertEqual(Post.objects.filter(state="Planned").count(), 1)

    def test_expiry(self):
        p = self.post()
        p.campaign = Campaign.objects.create(
            start=localdate() - timedelta(days=3), end=localdate() - timedelta(days=1)
        )
        self.assertRaises(Blocked, validate, p)

    def test_jobs(self):
        Job.objects.create(
            key="analyse:999", state="working", due=now() - timedelta(minutes=1)
        )
        j = claim()
        self.assertIsNone(claim())
        execute(j)
        self.assertGreater(j.due, now())
        self.assertEqual(j.state, "pending")

    @patch("social.core.ai")
    def test_copy(self, call):
        call.side_effect = [
            dict(hook="Stance", caption="Keep moving", hashtags="#Sligo"),
            {"safe": True},
        ]
        p = self.post()
        generate(p)
        self.assertEqual(p.hook, "Stance")

    @patch.dict(os.environ, XAI_KEY="fake")
    def test_budget(self):
        self.c.reserve_cents = 101
        self.c.daily_usd = 1
        self.c.monthly_usd = 30
        self.c.save()
        self.assertRaises(Blocked, ai, "test")

    @patch.dict(os.environ, AGENT_READ="read", AGENT_WRITE="write")
    def test_api(self):
        def send(url, key, data):
            return self.client.post(
                url,
                data,
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer " + key,
            )

        self.assertEqual(send("/api/dashboard", "wrong", {}).status_code, 401)
        self.assertEqual(send("/api/pause", "read", {}).status_code, 400)
        self.assertIn(
            "tools",
            send("/mcp", "read", {"id": 1, "method": "tools/list"}).json()["result"],
        )
        self.assertEqual(send("/api/pause", "write", {}).status_code, 200)

    @patch.dict(os.environ, SITE_SECRET="test")
    def test_adapter(self):
        body = json.dumps({"id": "abc", "type": "facts", "available": [1]}).encode()
        stamp = str(int(time.time()))
        for j in range(2):
            self.assertEqual(
                self.client.post(
                    "/site/events",
                    body,
                    content_type="application/json",
                    HTTP_X_SIGNATURE=sign(body, stamp),
                    HTTP_X_TIME=stamp,
                ).json()["ack"],
                "abc",
            )
        self.assertEqual(Record.objects.filter(kind="Website").count(), 1)

    def test_metrics_and_reports(self):
        p = self.post()
        p.published = now()
        p.metrics = dict(reach=50, total_interactions=5)
        p.save()
        result = stats(localdate(), localdate())
        self.assertEqual(result["patterns"]["Photo"], [1, 10])
        self.assertIsNone(result["views"])
        weekly()
        weekly()
        self.assertEqual(Record.objects.filter(kind="Report").count(), 1)

    @patch("social.meta.api")
    def test_ambiguous(self, api):
        self.c.live = True
        self.c.token = "fake"
        self.c.save()
        p = self.post()
        p.state = "Ready"
        p.files = ["asset.jpg"]
        p.container = "abc"
        p.save()
        api.side_effect = [TimeoutError(), {"status_code": "PUBLISHED"}, {"data": []}]
        self.assertRaises(TimeoutError, publish, p)
        p.refresh_from_db()
        self.assertRaises(Blocked, publish, p)
        reconcile(p)
        p.refresh_from_db()
        self.assertEqual(p.state, "Published")
        self.assertEqual(api.call_count, 3)

    def test_editor_and_worker(self):
        self.photo()
        m = Media.objects.get()
        r = self.client.post(
            "/post",
            dict(
                op="post",
                format="Photo",
                at="2030-01-01T10:00",
                media=[m.id],
                style="Overlay",
                hook="Test",
                caption="On the mats",
            ),
        )
        self.assertRedirects(r, "/calendar")
        p = Post.objects.get()
        execute(Job.objects.get(key__startswith="render:"))
        p.refresh_from_db()
        self.assertEqual(p.state, "Ready")
        self.assertEqual(self.client.get(f"/preview/post/{p.id}/0").status_code, 200)
        self.client.post(f"/media/{m.id}", {"id": m.id, "op": "media"})
        p.refresh_from_db()
        self.assertEqual(p.state, "Restricted")

    def test_story_trigger(self):
        from .lifecycle import refresh

        Record.objects.create(
            kind="Website", key="site:e", data={"type": "facts", "story": "event"}
        )
        refresh()
        refresh()
        self.assertEqual(Post.objects.filter(format="Story").count(), 1)

    def test_educational(self):
        self.photo("orange")
        p = self.post("Carousel")
        p.slides = "Find your stance\nKeep your guard up"
        p.style = "Lesson"
        render(p)
        p.refresh_from_db()
        self.assertEqual(len(p.files), 2)

    def test_settings(self):
        r = self.client.post(
            "/settings",
            dict(
                op="settings",
                days=["0", "2"],
                hour="17:00",
                daily_usd=1,
                monthly_usd=10,
                reserve_cents=25,
                warning_percent=80,
                storage_mb=2000,
                research_days=7,
                retention_days=0,
                render_slots=1,
            ),
        )
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Control.get().days, "02")

    def test_manual_publish_success(self):
        self.c.token = "fake"
        self.c.live = True
        self.c.save()
        p = self.post()
        render(p)
        p.refresh_from_db()
        with (
            patch.dict(os.environ, PUBLIC_URL="https://example.org"),
            patch(
                "social.meta.api",
                side_effect=[{"id": "one"}, {"status_code": "FINISHED"}, {"id": "two"}],
            ) as call,
        ):
            publish(p)
            p.refresh_from_db()
            self.assertEqual(p.remote, "two")
            self.assertRaises(Blocked, publish, p)
            self.assertEqual(call.call_count, 3)

    @patch.dict(os.environ, XAI_KEY="example")
    @patch("social.core.requests.post")
    def test_usage_budget(self, request):
        from .core import current_job

        c = self.c
        c.daily_usd = c.monthly_usd = 1
        c.reserve_cents = 60
        c.save()
        p = self.post()
        p.published = now()
        p.save()
        request.return_value.json.return_value = {
            "output": [{"content": [{"type": "output_text", "text": '{"safe":true}'}]}],
            "usage": {"total_tokens": 40},
        }
        key = current_job.set(f"render:{p.id}:1")
        try:
            self.assertTrue(ai("Review")["safe"])
            self.assertRaises(Blocked, ai, "Review")
            self.assertEqual(
                stats(localdate(), localdate())["posts"][0]["estimate"], 60
            )
            self.assertEqual(request.call_count, 1)
        finally:
            current_job.reset(key)

    @patch.dict(os.environ, SITE_SECRET="test", SITE_URL="https://example.org/events")
    @patch("social.core.requests.post")
    def test_delivery_retry(self, request):
        i = act(
            "website",
            {"type": "facts_request", "text": "Public timetable only"},
            "owner",
        )
        j = Job.objects.get(key=f"send:{i}")
        request.return_value.status_code = 200
        request.return_value.json.return_value = {"ack": "bad"}
        execute(j)
        self.assertEqual(j.state, "pending")
        request.return_value.json.return_value = {"ack": Record.objects.get(pk=i).key}
        execute(j)
        self.assertEqual(Record.objects.get(pk=i).kind, "Acknowledged")

    def test_evidence_threshold(self):
        day = localdate() - timedelta(days=localdate().weekday() + 2)
        for fmt, interactions in [("Photo", 20), ("Story", 5)]:
            for i in range(5):
                Post.objects.create(
                    format=fmt,
                    at=now(),
                    published=now().replace(
                        year=day.year, month=day.month, day=day.day
                    ),
                    metrics={"reach": 100, "total_interactions": interactions},
                )
        weekly()
        self.assertEqual(Record.objects.get(kind="Strategy").data["preferred"], "Photo")

    def test_retention(self):
        from .lifecycle import maintenance

        self.photo()
        self.c.retention_days = 30
        self.c.save()
        Media.objects.update(created=now() - timedelta(days=31))
        maintenance()
        self.assertFalse(Media.objects.exists())

    @patch.dict(
        os.environ, IG_ID="id", IG_SECRET="secret", PUBLIC_URL="https://example.org"
    )
    @patch("social.meta.requests.get")
    @patch("social.meta.requests.post")
    def test_oauth(self, post, get):
        from cryptography.fernet import Fernet

        from .meta import token

        with patch.dict(os.environ, TOKEN_KEY=Fernet.generate_key().decode()):
            self.client.get("/connect")
            self.client.get("/callback?code=x&state=wrong")
            post.assert_not_called()
            self.client.get("/connect")
            post.return_value.json.return_value = dict(
                user_id=99, access_token="temporary"
            )
            get.return_value.json.return_value = dict(access_token="long-token")
            self.client.get(
                "/callback", {"state": self.client.session["oauth"], "code": "x"}
            )
            c = Control.get()
            self.assertEqual(token(c), "long-token")
            self.assertNotIn("long-token", c.token)
            self.assertFalse(c.live)

    def test_support(self):
        from social.lifecycle import support_reels

        p = self.post()
        render(p)
        p.refresh_from_db()
        p.format = "Reel"
        p.files *= 2
        p.state = "Published"
        p.published = now()
        p.save()
        self.c.cross_promote = True
        self.c.save()
        support_reels()
        support_reels()
        self.assertEqual(Post.objects.filter(format="Story").count(), 1)

    @patch.dict(os.environ, PUBLIC_DASHBOARD_ADMIN="1")
    def test_public_dashboard(self):
        self.client.logout()
        self.assertContains(self.client.get("/"), "PUBLIC ADMIN ACCESS")
        self.assertEqual(self.client.get("/settings").status_code, 200)
        self.client.post("/", {"op": "pause"})
        self.assertTrue(Control.get().paused)
        self.assertEqual(
            self.client.post(
                "/api/dashboard", {}, content_type="application/json"
            ).status_code,
            401,
        )
