from django import forms
from django.utils.timezone import localtime

from .core import eligible
from .models import Campaign, Control, Media, Post


class Settings(forms.ModelForm):
    class Meta:
        model = Control
        fields = [
            "live",
            "cross_promote",
            "days",
            "hour",
            "daily_usd",
            "monthly_usd",
            "reserve_cents",
            "warning_percent",
            "research_days",
            "storage_mb",
            "retention_days",
            "render_slots",
        ]
        labels = {
            "retention_days": "Delete originals and edits after days (0 disables automatic deletion)",
            "cross_promote": "Add a Story after each published Reel when the next hour is free",
            "live": "Authorise autonomous Instagram publishing",
            "reserve_cents": "Estimated upper cost per AI request in US cents (0 disables AI)",
            "hour": "Dublin time (blank for automatic)",
        }
        widgets = {"hour": forms.TimeInput(format="%H:%M", attrs={"type": "time"})}

    days = forms.MultipleChoiceField(
        choices=list(enumerate(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])),
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.initial["days"] = list(self.instance.days)

    def clean_days(self):
        return "".join(self.cleaned_data["days"])

    def clean(self):
        d = super().clean()
        if d.get("live") and not self.instance.token:
            raise forms.ValidationError("Connect Instagram first.")
        if (
            not 1 <= d.get("render_slots", 0) <= 4
            or not 1 <= d.get("warning_percent", 0) <= 100
        ):
            raise forms.ValidationError("Use 1–4 render slots and 1–100 percent.")
        return d


class Brand(forms.ModelForm):
    class Meta:
        model = Control
        fields = ["logo", "colour", "font", "tone", "website"] + Control.for_name
        widgets = {
            "colour": forms.TextInput(attrs={"type": "color"}),
            "logo": forms.FileInput(),
        }


class Promotion(forms.ModelForm):
    class Meta:
        model = Campaign
        fields = "__all__"
        widgets = {
            k: forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
            for k in ("start", "end")
        }

    def clean(self):
        d = super().clean()
        if (
            d.get("start")
            and d.get("end")
            and d["start"] > d["end"]
            or d.get("weekly", 0) > 21
        ):
            raise forms.ValidationError("Check dates and weekly target (0–21).")
        return d


class Upload(forms.ModelForm):
    class Meta:
        model = Media
        fields = ["category", "tags", "notes", "junior", "consent"]
        labels = {
            "junior": "Includes junior members or uncertain age",
            "consent": "I confirm permission for social use, processing and any audio rights",
        }


class Permissions(Upload):
    class Meta(Upload.Meta):
        fields = Upload.Meta.fields + ["evidence", "archived"]
        labels = {
            **Upload.Meta.labels,
            "evidence": "Guardian permission record reference",
        }


class Editor(forms.ModelForm):
    class Meta:
        model = Post
        fields = [
            "format",
            "at",
            "campaign",
            "media",
            "style",
            "slides",
            "hook",
            "caption",
            "hashtags",
        ]
        widgets = {
            "at": forms.DateTimeInput(
                format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}
            )
        }
        labels = {
            "slides": "Optional carousel slide headings, one per line (75 characters each)",
            "at": "Publish in Dublin",
            "caption": "Caption (leave empty for Grok)",
        }

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["media"].queryset = eligible()
        self.fields["media"].required = True

    def clean(self):
        d = super().clean()
        if (
            d.get("campaign")
            and d.get("at")
            and not d["campaign"].active(localtime(d["at"]).date())
        ):
            raise forms.ValidationError("Campaign unavailable on this day.")
        if any(len(x) > 75 for x in d.get("slides", "").splitlines()):
            raise forms.ValidationError("Shorten slide headings.")
        if (
            d.get("format") == "Story"
            and d.get("caption")
            and (not d.get("hook") or d.get("style") == "Clean")
        ):
            raise forms.ValidationError("Use a visible Story hook.")
        return d
