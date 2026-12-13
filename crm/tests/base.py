from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.utils import timezone

from crm.models import College, Contact, Enquiry, Event, EventGuest, FollowUp, MoU, StudentEngagement


def written_in_react():
    """Every fixed sentence React adds around the data, with line breaks evened out."""
    files = (Path(settings.BASE_DIR) / "frontend" / "src").rglob("*.js*")
    return " ".join(" ".join(f.read_text() for f in files).split())


class CrmTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        users = get_user_model().objects
        for role in ("Manager", "Coordinator", "Viewer"):
            user = users.create_user(role.lower(), password="test-only", first_name=role)
            user.groups.add(Group.objects.get(name=role))
            setattr(cls, role.lower(), user)
        cls.roleless = users.create_user("roleless", password="test-only")
        cls.college = College.objects.create(
            name="Kaveri Institute", code="KI01", kind="engineering", city="Tiruchirappalli", state="Tamil Nadu",
            stage="partner", owner=cls.manager,
        )
        cls.other = College.objects.create(
            name="Blue Hills College", code="BH01", kind="arts_science", city="Coimbatore", state="Tamil Nadu",
        )

    def screen(self, address, params=None, status=200):
        """What React is given for the page at this address."""
        return self.answer(self.client.get(f"/api/screens{address}", params), status)

    def send(self, address, data=None, status=200):
        """What React is told after posting a form from the page at this address."""
        return self.answer(self.client.post(f"/api/screens{address}", data), status)

    def answer(self, response, status):
        self.assertEqual(response.status_code, status, response.content[:500])
        self.assertEqual(response["Content-Type"], "application/json")
        return response.json()

    def assertWritten(self, text):
        self.assertTrue(text in written_in_react(), f"No screen in frontend/src says: {text}")

    def assertNoted(self, answer, text):
        self.assertIn(text, " ".join(note["text"] for note in answer["notes"]))

    def assertSentBack(self, form, text, field=None):
        """The form came back with this mistake: beside the field when one is named, else anywhere."""
        beside = {f["name"]: " ".join(f["errors"]) for f in form["fields"]}
        self.assertIn(text, beside[field] if field else " ".join([*form["errors"], *beside.values()]))

    def assertShows(self, rows, *records):
        self.assertEqual([(row["id"], row["to"]) for row in rows], [(r.pk, r.get_absolute_url()) for r in records])

    def filled(self, form):
        """What a browser would send if the person changed nothing."""
        kept = {f["name"]: "on" if f["type"] == "checkbox" else f["value"] for f in form["fields"]
                if f["type"] != "file" and f["value"] is not False}
        return {**kept, "seen": form["seen"]}

    def column(self, table, heading):
        """One column of a table, as its cells."""
        n = [c["text"] for c in table["columns"]].index(heading)
        return [row["cells"][n] for row in table["rows"]]

    def ago(self, days):
        return self.today - timedelta(days=days)

    def ahead(self, days):
        return self.today + timedelta(days=days)

    def contact(self, **kw):
        return Contact.objects.create(**{"college": self.college, "name": "Dr Anitha Rao", "designation": "Principal",
                                         "email": "anitha@example.com", **kw})

    def mou(self, **kw):
        return MoU.objects.create(**{"college": self.college, "reference": "MOU-1", "title": "Skills", "status": "signed",
                                     "signed_on": self.ago(400), "starts_on": self.ago(400),
                                     "expires_on": self.ahead(400), **kw})

    def event(self, days=5, **kw):
        starts = timezone.now() + timedelta(days=days)
        return Event.objects.create(**{"college": self.college, "title": "AI hackathon", "kind": "hackathon",
                                       "starts_at": starts, "ends_at": starts + timedelta(hours=3), **kw})

    def guest(self, event, **kw):
        return EventGuest.objects.create(**{"event": event, "college": self.other, "registered": 30, "attended": 20, **kw})

    def engagement(self, **kw):
        return StudentEngagement.objects.create(**{"college": self.college, "title": "Internship", "kind": "internship",
                                                   "starts_on": self.ago(40), "participated": 20, "selected": 5, **kw})

    def enquiry(self, **kw):
        return Enquiry.objects.create(**{"college": self.college, "subject": "Workshop dates", **kw})

    def followup(self, **kw):
        return FollowUp.objects.create(**{"college": self.college, "subject": "Call the dean", "due_on": self.ahead(2),
                                          "assigned_to": self.coordinator, **kw})
