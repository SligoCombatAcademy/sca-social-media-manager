from django.db import models as m
from django.utils.timezone import now

FORMATS = ["Photo", "Carousel", "Reel", "Story"]


class Control(m.Model):
    paused = m.BooleanField(default=True)
    live = m.BooleanField(default=False)
    cross_promote = m.BooleanField(default=False)
    ai = m.BooleanField(default=True)
    total = m.PositiveSmallIntegerField(default=4)
    photo = m.PositiveSmallIntegerField(default=2)
    carousel = m.PositiveSmallIntegerField(default=1)
    reel = m.PositiveSmallIntegerField(default=1)
    story = m.PositiveSmallIntegerField(default=1)
    days = m.CharField(default="0123456", max_length=7)
    hour = m.TimeField(null=True, blank=True)
    monthly_usd = m.PositiveIntegerField(default=0)
    daily_usd = m.PositiveIntegerField(default=0)
    reserve_cents = m.PositiveIntegerField(default=0)
    warning_percent = m.PositiveSmallIntegerField(default=80)
    storage_mb = m.PositiveIntegerField(default=2000)
    research_days = m.PositiveIntegerField(default=14)
    retention_days = m.PositiveIntegerField(default=0)
    render_slots = m.PositiveSmallIntegerField(default=1)
    token = m.TextField(blank=True)
    account = m.CharField(max_length=100, blank=True)
    connected = m.DateTimeField(null=True)
    heartbeat = m.DateTimeField(null=True)
    logo = m.ImageField(blank=True)
    colour = m.CharField(default="#9866ff", max_length=7)
    font = m.CharField(
        default="DejaVuSans-Bold",
        choices=[(x, x) for x in ["DejaVuSans-Bold", "DejaVuSerif-Bold"]],
        max_length=40,
    )
    tone = m.TextField(default="Plain-spoken, warm, local Irish MMA club. No hype.")
    website = m.URLField(default="https://sligocombatacademy.com")
    for_name = [
        "style",
        "business",
        "audiences",
        "contact",
        "calls_to_action",
        "hashtags",
        "references",
        "examples",
        "objectives",
        "restrictions",
        "blocked_words",
        "instructions",
    ]
    for field in for_name:
        locals()[field] = m.TextField(blank=True, max_length=2000)

    @classmethod
    def get(cls):
        return cls.objects.get_or_create(pk=1)[0]


class Media(m.Model):
    original = m.FileField()
    digest = m.CharField(unique=True, max_length=64)
    kind = m.CharField(max_length=10)
    size = m.BigIntegerField()
    name = m.CharField(max_length=180)
    owner = m.CharField(max_length=150)
    category = m.CharField(max_length=100, blank=True)
    tags = m.CharField(max_length=300, blank=True)
    notes = m.TextField(blank=True, max_length=1500)
    consent = m.BooleanField(default=False)
    junior = m.BooleanField(default=False)
    evidence = m.CharField(blank=True, max_length=200)
    archived = m.BooleanField(default=False)
    analysis = m.JSONField(default=dict)
    created = m.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.id} · {self.name}"

    @property
    def safe(self):
        return (
            self.consent
            and not self.archived
            and (not self.junior or bool(self.evidence.strip()))
        )


class Campaign(m.Model):
    name = m.CharField(max_length=100)
    objective = m.CharField(max_length=300)
    start = m.DateField()
    end = m.DateField()
    audience = m.CharField(max_length=200, blank=True)
    offer = m.TextField(blank=True, max_length=500)
    landing = m.URLField(blank=True)
    cta = m.CharField(max_length=200, blank=True)
    weekly = m.PositiveSmallIntegerField(default=1)
    preferred = m.CharField(
        max_length=20, blank=True, choices=[(f, f) for f in FORMATS]
    )
    target = m.CharField(max_length=150, blank=True)
    status = m.CharField(
        max_length=20,
        default="Active",
        choices=[(x, x) for x in ["Active", "Paused", "Full", "Cancelled"]],
    )

    def __str__(self):
        return self.name

    def active(self, d):
        return self.status == "Active" and self.start <= d <= self.end


class Post(m.Model):
    at = m.DateTimeField(db_index=True)
    format = m.CharField(max_length=20, choices=[(f, f) for f in FORMATS])
    media = m.ManyToManyField(Media, blank=True)
    campaign = m.ForeignKey(Campaign, null=True, blank=True, on_delete=m.PROTECT)
    hook = m.CharField(max_length=75, blank=True)
    caption = m.TextField(max_length=1800, blank=True)
    hashtags = m.CharField(max_length=250, blank=True)
    style = m.CharField(
        max_length=20,
        default="Overlay",
        choices=[(x, x) for x in ["Clean", "Overlay", "Collage", "Cutout", "Lesson"]],
    )
    manual = m.BooleanField(default=False)
    state = m.CharField(default="Planned", max_length=25)
    files = m.JSONField(default=list)
    revision = m.PositiveIntegerField(default=0)
    container = m.CharField(max_length=120, blank=True)
    remote = m.CharField(max_length=120, blank=True)
    published = m.DateTimeField(null=True)
    metrics = m.JSONField(default=dict)
    slides = m.TextField(blank=True, max_length=900)
    duration = m.FloatField(null=True)
    facts = m.CharField(max_length=100, blank=True)


class Record(m.Model):
    kind = m.CharField(max_length=60, db_index=True)
    key = m.CharField(max_length=200, null=True, unique=True)
    created = m.DateTimeField(default=now)
    expires = m.DateTimeField(null=True)
    data = m.JSONField(default=dict)
    cents = m.PositiveIntegerField(default=0)


class Job(m.Model):
    key = m.CharField(max_length=200, unique=True)
    due = m.DateTimeField(default=now, db_index=True)
    state = m.CharField(default="pending", max_length=20)
    attempts = m.PositiveSmallIntegerField(default=0)
    error = m.CharField(max_length=100, blank=True)
