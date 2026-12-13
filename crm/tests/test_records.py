from datetime import timedelta
from unittest import mock

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from crm.areas import AREAS
from crm.models import AuditLog, College, Contact, Enquiry, Event, FollowUp, MoU

from .base import CrmTestCase


class RecordTests(CrmTestCase):
    def setUp(self):
        self.client.force_login(self.manager)

    def payloads(self):
        start = timezone.localtime() + timedelta(days=3)
        when = {"starts_at": f"{start:%Y-%m-%dT%H:%M}", "ends_at": f"{start + timedelta(hours=2):%Y-%m-%dT%H:%M}"}
        visit = {**when, "status": "planned", "mode": "campus", "registered": 0, "attended": 0}
        return {
            "colleges": {"name": "Palar School", "code": "PS01", "kind": "management", "stage": "prospect",
                         "city": "Vellore", "state": "Tamil Nadu"},
            "contacts": {"name": "Joseph Das", "designation": "Dean", "email": "j@example.com", "is_active": "on"},
            "mous": {"reference": "MOU-9", "title": "Labs", "status": "draft", "starts_on": self.today,
                     "expires_on": self.ahead(365)},
            "engagements": {"title": "Projects", "kind": "project", "status": "planned", "starts_on": self.today,
                            "applied": 9, "participated": 5, "selected": 0},
            "events": {"title": "Seminar day", "kind": "seminar", **visit},
            "workshops": {"title": "Chip design", "skills": "Verilog", **visit},
            "enquiries": {"subject": "Lab visit", "channel": "email", "priority": "normal", "status": "new",
                          "received_on": self.today},
            "followups": {"subject": "Send dates", "kind": "email", "due_on": self.ahead(1), "status": "open",
                          "assigned_to": self.coordinator.pk},
        }

    def add(self, slug, **changes):
        college = "" if slug == "colleges" else f"?college={self.college.pk}"
        return self.client.post(reverse("create", args=[slug]) + college, {**self.payloads()[slug], **changes})

    def test_every_area_can_be_added_viewed_edited_and_found(self):
        self.assertEqual(set(self.payloads()), set(AREAS))
        for slug, payload in self.payloads().items():
            with self.subTest(slug):
                response = self.add(slug)
                self.assertEqual(response.status_code, 302, getattr(response.context, "get", lambda _: "")("form"))
                record = AREAS[slug].model.objects.latest("pk")
                title_field = AREAS[slug].fields[0]
                self.assertContains(self.client.get(record.get_absolute_url()), payload[title_field])

                url = reverse("edit", args=[slug, record.pk])
                form = self.client.get(url).context["form"]
                response = self.client.post(url, {
                    **payload, title_field: payload[title_field] + "0", "seen": form["seen"].value()
                })
                self.assertRedirects(response, record.get_absolute_url())
                listing = self.client.get(reverse("list", args=[slug]), {"q": payload[title_field] + "0", "view": "all"})
                self.assertEqual([r.pk for r in listing.context["page"]], [record.pk])
                missing = self.client.get(reverse("list", args=[slug]), {"q": "zzzz", "view": "all"})
                self.assertContains(missing, "Nothing matches this search")

    def test_every_filter_and_view_works(self):
        for slug, area in AREAS.items():
            page = self.client.get(reverse("list", args=[slug]))
            for view in area.views:
                self.assertEqual(self.client.get(page.request["PATH_INFO"], {"view": view}).status_code, 200)
            for f in page.context["filters"]:
                self.assertTrue(f["choices"], f["name"])
                for value, _ in f["choices"]:
                    with self.subTest(f"{slug} {f['name']}={value}"):
                        self.assertEqual(
                            self.client.get(page.request["PATH_INFO"], {f["name"]: value}).status_code, 200)

    def test_filters_narrow_the_list(self):
        found = self.client.get(reverse("list", args=["colleges"]), {"stage": "partner"}).context["page"]
        self.assertEqual(list(found), [self.college])

    def test_search_matches_every_word_across_the_college_and_record(self):
        mine = self.contact()
        self.contact(college=self.other, name="Dr Suresh Das")
        found = self.client.get(reverse("list", args=["contacts"]), {"q": "kaveri principal"}).context["page"]
        self.assertEqual(list(found), [mine])

    def test_junk_parameters_do_not_break_lists(self):
        for query in ("page=abc", "page=9999", "view=nope", "owner=abc", "stage=%27--", "q=%00x"):
            with self.subTest(query):
                self.assertEqual(self.client.get(f"/colleges/?{query}").status_code, 200)
        for college in ("99999999", "9" * 30, "%C2%B2", "-1"):
            with self.subTest(college):
                self.assertEqual(self.client.get(f"/contacts/?college={college}").status_code, 200)
                self.assertIn(self.client.get(f"/contacts/new/?college={college}").status_code, (200, 404))
        self.assertEqual(self.client.get(f"/contacts/{'9' * 30}/").status_code, 404)

    def test_events_and_workshops_stay_apart(self):
        workshop = self.event(kind="workshop", title="Python")
        drive = self.event(kind="campus_drive", title="Drive")
        self.assertEqual(list(self.client.get("/events/").context["page"]), [drive])
        self.assertEqual(list(self.client.get("/workshops/").context["page"]), [workshop])
        self.assertEqual(self.client.get(f"/events/{workshop.pk}/").status_code, 404)
        self.assertNotContains(self.client.get("/events/"), 'value="workshop"')
        self.assertContains(self.add("events", kind="workshop"), "Select a valid choice", status_code=422)

    def test_adding_starts_by_choosing_a_college(self):
        response = self.client.get("/mous/new/", {"q": "blue"})
        self.assertContains(response, "Which college is this MoU for?")
        self.assertContains(response, f"?college={self.other.pk}")
        self.assertNotContains(response, f"?college={self.college.pk}\"")

    def test_bad_values_are_explained_and_not_saved(self):
        cases = (
            ("mous", {"expires_on": self.ago(1)}, "expiry date must be after"),
            ("mous", {"status": "signed"}, "Add the date it was signed"),
            ("contacts", {"email": ""}, "email address or a phone number"),
            ("contacts", {"phone": "call me"}, "Enter a phone number"),
            ("engagements", {"selected": 6}, "More students are hired"),
            ("events", {"status": "completed"}, "has not started yet"),
            ("enquiries", {"status": "closed"}, "Say how it was resolved"),
            ("enquiries", {"received_on": self.ahead(1)}, "in the future"),
            ("followups", {"due_on": self.ago(1)}, "today or a later date"),
            ("followups", {"status": "done"}, "Say what came of it"),
            ("colleges", {"code": "KI01"}, "already exists"),
        )
        for slug, change, message in cases:
            with self.subTest(f"{slug} {change}"):
                before = AREAS[slug].model.objects.count()
                self.assertContains(self.add(slug, **change), message, status_code=422)
                self.assertEqual(AREAS[slug].model.objects.count(), before)

    def test_the_database_itself_refuses_impossible_dates(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            MoU.objects.bulk_create([MoU(college=self.college, reference="X", title="X", starts_on=self.today,
                                         expires_on=self.ago(1))])

    def test_links_must_stay_within_one_college(self):
        stranger = self.contact(college=self.other)
        response = self.add("followups", contact=stranger.pk)
        self.assertContains(response, "Select a valid choice", status_code=422)
        with self.assertRaises(ValidationError):
            FollowUp(college=self.college, subject="x", due_on=self.today, assigned_to=self.manager,
                     contact=stranger).full_clean()

    def test_new_primary_contact_replaces_the_old_one(self):
        old = self.contact(is_primary=True)
        self.add("contacts", is_primary="on")
        old.refresh_from_db()
        self.assertFalse(old.is_primary)
        self.assertEqual(Contact.objects.get(is_primary=True).name, "Joseph Das")

    def test_second_editor_cannot_overwrite_the_first(self):
        url = reverse("edit", args=["colleges", self.other.pk])
        seen = self.client.get(url).context["form"]["seen"].value()
        data = {**self.payloads()["colleges"], "code": "BH01", "seen": seen}
        self.assertEqual(self.client.post(url, {**data, "name": "First"}).status_code, 302)
        self.assertContains(self.client.post(url, {**data, "name": "Second"}), "Someone else saved", status_code=422)
        self.assertEqual(College.objects.get(pk=self.other.pk).name, "First")

    def test_a_college_with_records_cannot_be_deleted(self):
        self.contact()
        with self.assertRaises(ProtectedError):
            self.college.delete()

    def test_suggestion_prefills_a_followup(self):
        mou = self.mou(expires_on=self.ahead(20))
        form = self.client.get("/followups/new/", {
            "college": self.college.pk, "subject": "Renew MOU-1", "mou": mou.pk, "kind": "meeting"}).context["form"]
        self.assertEqual(form["subject"].value(), "Renew MOU-1")
        self.assertContains(self.client.get("/followups/new/", {"college": self.college.pk, "mou": mou.pk}),
                            f'<option value="{mou.pk}" selected>')

    def test_completing_a_followup(self):
        followup = self.followup(due_on=self.ago(1))
        url = reverse("complete_followup", args=[followup.pk])
        self.assertContains(self.client.post(url, {"outcome": " "}, follow=True), "Say what came of it")
        followup.refresh_from_db()
        self.assertEqual(followup.status, "open")
        response = self.client.post(url, {"outcome": "Agreed dates"}, follow=True)
        self.assertContains(response, "pulse rose from 17 to 55")
        followup.refresh_from_db()
        self.assertEqual((followup.status, followup.completed_on), ("done", self.today))
        self.assertContains(self.client.post(url, {"outcome": "Again"}, follow=True), "already finished")

    def test_reopening_an_enquiry_clears_its_closing_date(self):
        enquiry = self.enquiry(status="closed", resolution="Done")
        self.assertEqual(enquiry.closed_on, self.today)
        enquiry.status = "in_progress"
        enquiry.save()
        self.assertIsNone(Enquiry.objects.get(pk=enquiry.pk).closed_on)

    def test_text_from_users_is_escaped(self):
        contact = self.contact(name="<script>alert(1)</script>", notes="<b>x</b>\nsecond")
        page = self.client.get(contact.get_absolute_url())
        self.assertNotContains(page, "<script>alert")
        self.assertNotContains(page, "<b>x</b>")


class AuditTests(CrmTestCase):
    def test_edit_records_who_what_and_both_values(self):
        self.client.force_login(self.manager)
        url = reverse("edit", args=["colleges", self.college.pk])
        form = self.client.get(url).context["form"]
        data = {name: form[name].value() or "" for name in form.fields}
        self.client.post(url, {**data, "stage": "paused"})
        entry = AuditLog.objects.first()
        self.assertEqual((entry.actor, entry.action), (self.manager, "changed"))
        self.assertEqual(entry.changes, [["partnership stage", "Partner", "Paused"]])

    def test_saving_without_changes_adds_nothing(self):
        before = AuditLog.objects.count()
        self.college.save()
        self.assertEqual(AuditLog.objects.count(), before)

    def test_deletes_are_recorded(self):
        contact = self.contact()
        pk = contact.pk
        contact.delete()
        self.assertTrue(AuditLog.objects.filter(action="deleted", model="contact", object_id=pk).exists())

    def test_entries_cannot_be_changed_or_deleted(self):
        entry = AuditLog.objects.first()
        with self.assertRaises(TypeError):
            entry.save()
        with self.assertRaises(TypeError):
            entry.delete()

    def test_a_failure_part_way_saves_nothing(self):
        self.client.force_login(self.manager)
        self.client.raise_request_exception = False
        with mock.patch("crm.pulse.refresh", side_effect=RuntimeError), self.assertLogs("django.request", "ERROR"):
            response = self.client.post(f"/contacts/new/?college={self.college.pk}", {
                "name": "Half saved", "designation": "Dean", "email": "h@example.com", "is_active": "on"})
        self.assertContains(response, "Nothing from your last action was saved", status_code=500)
        self.assertFalse(Contact.objects.filter(name="Half saved").exists())


class ScaleTests(CrmTestCase):
    def test_list_queries_do_not_grow_with_rows(self):
        self.client.force_login(self.manager)
        counts = []
        for size in (2, 20):
            for n in range(size):
                self.followup(subject=f"{size}-{n}")
            with CaptureQueriesContext(connection) as queries:
                self.client.get("/followups/")
            counts.append(len(queries))
        self.assertEqual(counts[0], counts[1])

    def test_lists_are_paged(self):
        self.client.force_login(self.manager)
        Event.objects.bulk_create(
            Event(college=self.college, title=f"E{n}", kind="seminar", starts_at=timezone.now(),
                  ends_at=timezone.now() + timedelta(hours=1)) for n in range(30))
        first = self.client.get("/events/")
        self.assertEqual(len(first.context["page"]), 25)
        self.assertContains(first, "1 to 25 of 30")
        self.assertEqual(len(self.client.get("/events/?page=2").context["page"]), 5)
