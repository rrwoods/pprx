from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from scorebrowser.models import Chart, Difficulty, Song, UnlockEvent, User


class Command(BaseCommand):
    help = "Migrate an empty development database and load Base Data + Catalog fixtures."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("bootstrap_dev can only run when DEBUG is True.")

        call_command("migrate", interactive=False, stdout=self.stdout, stderr=self.stderr)

        if Difficulty.objects.exists() or Song.objects.exists() or User.objects.exists():
            raise CommandError(
                "Database is not empty (existing Base Data, Songs, or Users found). "
                "Start from an empty database before running bootstrap_dev."
            )

        call_command("loaddata", "basedata", "catalog", stdout=self.stdout, stderr=self.stderr)

        self.stdout.write(
            self.style.SUCCESS(
                f"Bootstrapped development database: "
                f"{Song.objects.count()} songs, {Chart.objects.count()} charts, "
                f"{UnlockEvent.objects.count()} unlock events."
            )
        )
