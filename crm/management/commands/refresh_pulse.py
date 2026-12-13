from django.core.management.base import BaseCommand

from crm import pulse
from crm.models import College


class Command(BaseCommand):
    help = "Recalculate every college's Relationship Pulse. Run once a day, just after midnight."

    def handle(self, *args, **options):
        count = 0
        for college in College.objects.order_by("pk").iterator(chunk_size=500):
            pulse.refresh(college)
            count += 1
        self.stdout.write(self.style.SUCCESS(f"Refreshed {count} colleges."))
