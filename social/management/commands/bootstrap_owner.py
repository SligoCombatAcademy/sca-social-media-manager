import os

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    def handle(self, **options):
        hashed = os.getenv("INITIAL_OWNER_HASH")
        if hashed and not User.objects.exists():
            User.objects.get_or_create(
                username="owner",
                defaults={"password": hashed, "is_superuser": True, "is_staff": True},
            )
