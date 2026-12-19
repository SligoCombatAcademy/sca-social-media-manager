import os
import secrets
import urllib.parse
from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.views import LoginView, redirect_to_login
from django.core import signing
from django.core.files.storage import default_storage
from django.db import connection
from django.db.models import Q, Sum
from django.db.models.functions import TruncMonth
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.timezone import localdate, now

from .actions import act, upload
from .api import limited, summary
from .core import Blocked, check, log, plan, recent, spend, stats, validate
from .forms import Brand, Editor, Permissions, Promotion, Settings, Upload
from .meta import connect
from .models import Campaign, Control, Job, Media, Post, Record


class Login(LoginView):
    template_name = "login.html"

    def post(self, r, *a, **kw):
        if limited(r, "login", 12):
            return HttpResponse("Please wait a minute", status=429)
        return super().post(r, *a, **kw)


def health(r):
    with connection.cursor() as cur:
        cur.execute("SELECT 1")
    return JsonResponse({"ok": True})


def asset(r, key):
    try:
        pk, rev, index = signing.loads(key, salt="ig", max_age=7200)
        p = Post.objects.get(
            pk=pk, revision=rev, state__in=["Ready", "Sending", "Published"]
        )
        check(Control.get().live, "Disabled")
        validate(p)
        return FileResponse(default_storage.open(p.files[index]))
    except Exception:
        raise Http404()


def public_admin():
    return os.getenv("PUBLIC_DASHBOARD_ADMIN") == "1"


def preview(r, kind, i, index):
    if not public_admin() and not r.user.is_superuser:
        raise Http404()
    if kind == "media":
        name = get_object_or_404(Media, pk=i).original.name
    elif kind == "logo":
        name = Control.get().logo.name
    else:
        files = get_object_or_404(Post, pk=i).files
        if index >= len(files):
            raise Http404()
        name = files[index]
    if os.getenv("AWS_STORAGE_BUCKET_NAME"):
        return redirect(default_storage.url(name, expire=300))
    return FileResponse(default_storage.open(name))


pages = {
    "home": "Overview",
    "library": "Media library",
    "calendar": "Content calendar",
    "campaigns": "Campaigns",
    "analytics": "Analytics",
    "reports": "Weekly reports",
    "activity": "Agent activity",
    "brand": "Brand profile",
    "coaches": "Coaches",
    "connections": "Integrations",
    "settings": "Settings",
}


def screen(r, page="home", i=None):
    if not public_admin() and not r.user.is_authenticated:
        return redirect_to_login(r.get_full_path())
    owner = public_admin() or r.user.is_superuser
    if not owner and page != "upload":
        return redirect("/upload")
    if page not in [
        *pages,
        "upload",
        "callback",
        "connect",
        "post",
        "media",
        "campaign",
    ]:
        raise Http404()
    c = Control.get()
    if r.method == "POST":
        op = r.POST.get("op")
        try:
            check(not limited(r, "edit", 100), "Rate limit")
            if op == "upload":
                return JsonResponse({"id": upload(r)})
            check(owner, "Owner only")
            if op == "coach":
                password = r.POST["password"]
                validate_password(password)
                User.objects.create_user(r.POST["username"], password=password)
                log("Coach created", actor=r.user.username or "public visitor")
            elif op == "toggle":
                User.objects.filter(pk=r.POST["id"], is_superuser=False).update(
                    is_active=r.POST["active"] == "1"
                )
            else:
                act(op, r.POST, r.user.username or "public visitor", r.FILES)
            if op in ["pause", "resume"]:
                return redirect("/")
            if op == "frequency":
                return JsonResponse(summary())
            messages.success(r, "Changes saved")
            return redirect(
                {
                    "post": "/calendar",
                    "media": "/library",
                    "campaign": "/campaigns",
                }.get(page, r.path)
            )
        except Exception as e:
            reason = (
                str(e)
                if isinstance(e, Blocked)
                else "Unable to save. Check the fields, file type or account name."
            )
            if op in ["frequency", "upload"]:
                return JsonResponse({"error": reason}, status=400)
            messages.error(r, reason)
            return redirect(r.path)
    if page == "connect":
        r.session["oauth"] = secrets.token_urlsafe(32)
        return redirect(
            "https://www.instagram.com/oauth/authorize?"
            + urllib.parse.urlencode(
                dict(
                    client_id=os.environ["IG_ID"],
                    redirect_uri=os.environ["PUBLIC_URL"] + "/callback",
                    scope="instagram_business_basic,instagram_business_content_publish,instagram_business_manage_insights",
                    response_type="code",
                    state=r.session["oauth"],
                )
            )
        )
    if page == "callback":
        try:
            check(r.GET["state"] == r.session.pop("oauth"), "State")
            connect(r.GET["code"])
        except Exception:
            messages.error(r, "Connection failed. Check Meta configuration.")
        return redirect("/connections")
    data = dict(
        page=page,
        public_admin=public_admin(),
        pages=pages if owner else {},
        title=pages.get(page, page.title()),
        requests=recent("Footage")[:4],
        upload=Upload(),
    )
    if not owner:
        return render(r, "app.html", data)
    today = localdate()
    q = r.GET.get("q", "")
    if page == "home" and not Record.objects.filter(kind="Slot").exists():
        plan()
    posts = (
        Post.objects.exclude(state="Superseded")
        .filter(Q(hook__icontains=q) | Q(caption__icontains=q))
        .order_by("at")
    )
    upcoming = posts.filter(at__gte=now()).exclude(state="Cancelled")
    data.update(
        c=c,
        s=summary(),
        alerts=recent("Issue").filter(created__gte=now() - timedelta(days=7))[:5],
        pending=Post.objects.filter(state="Sending").count(),
        count=upcoming.count(),
        dollars=f"{spend(today.replace(day=1)) / 100:.2f}",
        upcoming=upcoming[:5],
        campaigns=Campaign.objects.order_by("-start"),
        active=Campaign.objects.filter(
            status="Active", start__lte=today, end__gte=today
        ),
        online=c.heartbeat and c.heartbeat > now() - timedelta(minutes=5),
        q=q,
        targets=[
            (k, getattr(c, k))
            for k in (["total"] if c.ai else ["photo", "carousel", "reel", "story"])
        ],
        configured={
            k: bool(os.getenv(k))
            for k in [
                "IG_ID",
                "IG_SECRET",
                "TOKEN_KEY",
                "XAI_KEY",
                "AGENT_READ",
                "AGENT_WRITE",
                "SITE_SECRET",
                "SITE_URL",
                "AWS_STORAGE_BUCKET_NAME",
            ]
        },
        ready=all(
            os.getenv(k) for k in ["IG_ID", "IG_SECRET", "TOKEN_KEY", "PUBLIC_URL"]
        ),
    )
    if page in ["analytics", "home"]:
        try:
            end = date.fromisoformat(r.GET["end"]) if r.GET.get("end") else today
            start = (
                date.fromisoformat(r.GET["start"])
                if r.GET.get("start")
                else end - timedelta(days=int(r.GET.get("days", 7)) - 1)
            )
            check(0 <= (end - start).days <= 730, "Range")
        except Exception:
            return HttpResponse("Invalid range", status=400)
        delta = end - start + timedelta(days=1)
        data.update(
            start=start,
            end=end,
            performance=stats(start, end),
            previous=stats(start - delta, end - delta),
            history=Record.objects.filter(kind="Estimate")
            .annotate(month=TruncMonth("created"))
            .values("month")
            .annotate(cents=Sum("cents"))
            .order_by("-month")[:24],
            used=Media.objects.aggregate(size=Sum("size"))["size"] or 0,
            expenses=recent("Estimate")[:100],
            totals=recent("Website").filter(data__type="totals")[:20],
        )
    if page == "calendar":
        data.update(
            posts=posts.order_by("-at")[:150],
            week=[
                (
                    today + timedelta(days=j),
                    upcoming.filter(at__date=today + timedelta(days=j)),
                )
                for j in range(7)
            ],
        )
    if page == "library":
        media = Media.objects.filter(
            Q(tags__icontains=q)
            | Q(category__icontains=q)
            | Q(name__icontains=q)
            | Q(notes__icontains=q)
        ).order_by("-id")
        if r.GET.get("kind"):
            media = media.filter(kind=r.GET["kind"])
        data.update(media=media[:150])
    if page == "activity":
        data.update(
            records=Record.objects.exclude(kind="Slot").order_by("-id")[:120],
            jobs=Job.objects.exclude(state="done").order_by("due")[:80],
        )
    if page == "reports":
        data.update(records=recent("Report")[:52])
    if page == "coaches":
        data.update(coaches=User.objects.filter(is_superuser=False))
    if page == "brand":
        data.update(instructions=recent("Instruction"), form=Brand(instance=c))
    if page == "settings":
        data.update(form=Settings(instance=c))
    if page in ["media", "post", "campaign"]:
        model, form = {
            "media": (Media, Permissions),
            "post": (Post, Editor),
            "campaign": (Campaign, Promotion),
        }[page]
        item = get_object_or_404(model, pk=i) if i else None
        data.update(item=item, form=form(instance=item))
    return render(r, "app.html", data)
