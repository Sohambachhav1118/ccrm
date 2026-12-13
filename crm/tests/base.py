from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.utils import timezone

from crm.models import College, Contact, Enquiry, Event, EventGuest, FollowUp, MoU, StudentEngagement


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
