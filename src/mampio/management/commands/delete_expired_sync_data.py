"""Delete the app's expired sync data of all users: stored responses to writes, and tombstones."""

from typing import Any

from django.core.management.base import BaseCommand

from mampio.services import delete_expired_sync_data


class Command(BaseCommand):
    """Run every night by cron, so the retention also holds for users who no longer sync; prints only counts."""

    help = "Delete stored API responses and tombstones of all users that are past their retention (docs/sync.md)."

    def handle(self, *args: Any, **options: Any) -> None:
        """Delete them and print how many there were."""
        responses, tombstones = delete_expired_sync_data()
        self.stdout.write(f"Deleted {responses} stored response(s) and {tombstones} tombstone(s).")
