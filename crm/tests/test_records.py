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
from crm.show import day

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

    def add(self, slug, status=200, changes=None):
        college = "" if slug == "colleges" else f"?college={self.college.pk}"
        return self.send(reverse("create", args=[slug]) + college, {**self.payloads()[slug], **(changes or {})}, status)

    def test_every_area_can_be_added_viewed_edited_and_found(self):
        self.assertEqual(set(self.payloads()), set(AREAS))
        for slug, payload in self.payloads().items():
            with self.subTest(slug):
                answer = self.add(slug)
                record = AREAS[slug].model.objects.latest("pk")
                self.assertEqual(answer["go"], record.get_absolute_url())
                self.assertNoted(answer, f"{AREAS[slug].one} added")
                title_field = AREAS[slug].fields[0]
                page = self.screen(record.get_absolute_url())
                self.assertIn(payload[title_field], page["title"])
                self.assertEqual(page["details"][0]["value"]["text"], payload[title_field])

                url = reverse("edit", args=[slug, record.pk])
                answer = self.send(url, {
                    **payload, title_field: payload[title_field] + "0", "seen": self.screen(url)["seen"]
                })
                self.assertEqual(answer["go"], record.get_absolute_url())
                self.assertNoted(answer, f"{AREAS[slug].one} saved")
                listing = self.screen(reverse("list", args=[slug]), {"q": payload[title_field] + "0", "view": "all"})
                self.assertShows(listing["table"]["rows"], record)
                missing = self.screen(reverse("list", args=[slug]), {"q": "zzzz", "view": "all"})
                self.assertEqual((missing["table"]["rows"], missing["filtering"]), ([], True))
        self.assertWritten("Nothing matches this search")

    def test_every_filter_and_view_works(self):
        for slug, area in AREAS.items():
            address = reverse("list", args=[slug])
            page = self.screen(address)
            self.assertEqual([view["key"] for view in page["views"]], ["all", *area.views])
            for view in area.views:
                self.assertEqual(self.screen(address, {"view": view})["view"], view)
            for f in page["filters"]:
                self.assertTrue(f["choices"], f["name"])
                for value, _ in f["choices"]:
                    with self.subTest(f"{slug} {f['name']}={value}"):
                        chosen = {g["name"]: g["chosen"] for g in self.screen(address, {f["name"]: value})["filters"]}
                        self.assertEqual(chosen[f["name"]], value)

    def test_filters_narrow_the_list(self):
        found = self.screen(reverse("list", args=["colleges"]), {"stage": "partner"})
        self.assertShows(found["table"]["rows"], self.college)

    def test_search_matches_every_word_across_the_college_and_record(self):
        mine = self.contact()
        self.contact(college=self.other, name="Dr Suresh Das")
        found = self.screen(reverse("list", args=["contacts"]), {"q": "kaveri principal"})
        self.assertShows(found["table"]["rows"], mine)

    def test_junk_parameters_do_not_break_lists(self):
        for query in ("page=abc", "page=9999", "view=nope", "owner=abc", "stage=%27--", "q=%00x"):
            with self.subTest(query):
                self.screen(f"/colleges/?{query}")
        for college in ("99999999", "9" * 30, "%C2%B2", "-1"):
            with self.subTest(college):
                self.screen(f"/contacts/?college={college}")
                self.assertIn(self.client.get(f"/api/screens/contacts/new/?college={college}").status_code, (200, 404))
        self.screen(f"/contacts/{'9' * 30}/", status=404)

    def test_events_and_workshops_stay_apart(self):
        workshop = self.event(kind="workshop", title="Python")
        drive = self.event(kind="campus_drive", title="Drive")
        events = self.screen("/events/")
        self.assertShows(events["table"]["rows"], drive)
        self.assertShows(self.screen("/workshops/")["table"]["rows"], workshop)
        self.screen(f"/events/{workshop.pk}/", status=404)
        (kinds,) = (dict(f["choices"]) for f in events["filters"] if f["name"] == "kind")
        self.assertIn("hackathon", kinds)
        self.assertNotIn("workshop", kinds)
        self.assertSentBack(self.add("events", 422, {"kind": "workshop"}), "Select a valid choice", "kind")

    def test_adding_starts_by_choosing_a_college(self):
        page = self.screen("/mous/new/", {"q": "blue"})
        self.assertEqual((page["screen"], page["question"]), ("pick", "Which college is this MoU for?"))
        self.assertEqual([c["id"] for c in page["colleges"]], [self.other.pk])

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
                form = self.add(slug, 422, change)
                self.assertSentBack(form, message)
                self.assertTrue(form["sent_back"])
                self.assertEqual(AREAS[slug].model.objects.count(), before)

    def test_the_database_itself_refuses_impossible_dates(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            MoU.objects.bulk_create([MoU(college=self.college, reference="X", title="X", starts_on=self.today,
                                         expires_on=self.ago(1))])

    def test_links_must_stay_within_one_college(self):
        stranger = self.contact(college=self.other)
        self.assertSentBack(self.add("followups", 422, {"contact": stranger.pk}), "Select a valid choice", "contact")
        with self.assertRaises(ValidationError):
            FollowUp(college=self.college, subject="x", due_on=self.today, assigned_to=self.manager,
                     contact=stranger).full_clean()

    def test_new_primary_contact_replaces_the_old_one(self):
        old = self.contact(is_primary=True)
        self.add("contacts", changes={"is_primary": "on"})
        old.refresh_from_db()
        self.assertFalse(old.is_primary)
        self.assertEqual(Contact.objects.get(is_primary=True).name, "Joseph Das")

    def test_second_editor_cannot_overwrite_the_first(self):
        url = reverse("edit", args=["colleges", self.other.pk])
        seen = self.screen(url)["seen"]
        data = {**self.payloads()["colleges"], "code": "BH01", "seen": seen}
        self.send(url, {**data, "name": "First"})
        again = self.send(url, {**data, "name": "Second"}, 422)
        self.assertSentBack(again, "Someone else saved")
        # Sending the returned form once more must not get past the check either.
        self.assertSentBack(self.send(url, self.filled(again), 422), "Someone else saved")
        self.assertEqual(College.objects.get(pk=self.other.pk).name, "First")

    def test_a_college_with_records_cannot_be_deleted(self):
        self.contact()
        with self.assertRaises(ProtectedError):
            self.college.delete()

    def test_suggestion_prefills_a_followup(self):
        mou = self.mou(expires_on=self.ahead(20))
        form = self.screen("/followups/new/", {
            "college": self.college.pk, "subject": "Renew MOU-1", "mou": mou.pk, "kind": "meeting"})
        fields = {f["name"]: f for f in form["fields"]}
        self.assertEqual(fields["subject"]["value"], "Renew MOU-1")
        self.assertEqual((fields["mou"]["value"], fields["kind"]["value"]), (str(mou.pk), "meeting"))
        self.assertIn([str(mou.pk), str(mou)], fields["mou"]["choices"])

    def test_completing_a_followup(self):
        followup = self.followup(due_on=self.ago(1))
        url = f"/followups/{followup.pk}/complete/"
        refused = self.send(url, {"outcome": " "}, 409)
        self.assertNoted(refused, "Say what came of it")
        self.assertEqual((refused["go"], refused["notes"][0]["tone"]), (followup.get_absolute_url(), "error"))
        followup.refresh_from_db()
        self.assertEqual(followup.status, "open")
        answer = self.send(url, {"outcome": "Agreed dates"})
        self.assertNoted(answer, "Kaveri Institute's pulse rose from 17 to 55")
        self.assertEqual(answer["go"], followup.get_absolute_url())
        followup.refresh_from_db()
        self.assertEqual((followup.status, followup.completed_on), ("done", self.today))
        details = {d["label"]: d["value"]["text"] for d in self.screen(followup.get_absolute_url())["details"]}
        self.assertEqual((details["Completed on"], details["Outcome"]), (day(self.today), "Agreed dates"))
        self.assertNoted(self.send(url, {"outcome": "Again"}, 409), "already finished")

    def test_reopening_an_enquiry_clears_its_closing_date(self):
        enquiry = self.enquiry(status="closed", resolution="Done")
        self.assertEqual(enquiry.closed_on, self.today)
        enquiry.status = "in_progress"
        enquiry.save()
        self.assertIsNone(Enquiry.objects.get(pk=enquiry.pk).closed_on)

    def test_text_from_users_is_escaped(self):
        contact = self.contact(name="<script>alert(1)</script>", notes="<b>x</b>\nsecond")
        page = self.screen(contact.get_absolute_url())  # which also checks that it is served as JSON
        self.assertEqual(page["title"], "<script>alert(1)</script>")
        self.assertIn({"text": "<b>x</b>\nsecond"}, [detail["value"] for detail in page["details"]])
        shell = self.client.get(contact.get_absolute_url())
        for text in ("alert(1)", "<b>x</b>", "anitha@example.com", "Kaveri"):
            self.assertNotContains(shell, text)


class AuditTests(CrmTestCase):
    def test_edit_records_who_what_and_both_values(self):
        self.client.force_login(self.manager)
        url = reverse("edit", args=["colleges", self.college.pk])
        self.send(url, {**self.filled(self.screen(url)), "stage": "paused"})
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
        entries = AuditLog.objects.count()
        saved_by_then = []

        def fail(college):
            saved_by_then.append((Contact.objects.filter(name="Half saved").exists(), AuditLog.objects.count() - entries))
            raise RuntimeError

        with mock.patch("crm.pulse.refresh", side_effect=fail), self.assertLogs("django.request", "ERROR"):
            response = self.client.post(f"/api/screens/contacts/new/?college={self.college.pk}", {
                "name": "Half saved", "designation": "Dean", "email": "h@example.com", "is_active": "on"})
        self.assertContains(response, "Nothing from your last action was saved", status_code=500)
        self.assertWritten("Nothing from your last action was saved")
        self.assertEqual(saved_by_then, [(True, 1)])  # so there was something to undo
        self.assertFalse(Contact.objects.filter(name="Half saved").exists())
        self.assertEqual(AuditLog.objects.count(), entries)


class ScaleTests(CrmTestCase):
    def test_list_queries_do_not_grow_with_rows(self):
        self.client.force_login(self.manager)
        counts = []
        for size in (2, 20):
            for n in range(size):
                self.followup(subject=f"{size}-{n}")
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.screen("/followups/")["page"]["count"], self.college.followups.count())
            counts.append(len(queries))
        self.assertEqual(counts[0], counts[1])

    def test_lists_are_paged(self):
        self.client.force_login(self.manager)
        Event.objects.bulk_create(
            Event(college=self.college, title=f"E{n}", kind="seminar", starts_at=timezone.now(),
                  ends_at=timezone.now() + timedelta(hours=1)) for n in range(30))
        first = self.screen("/events/")
        self.assertEqual(len(first["table"]["rows"]), 25)
        self.assertEqual("{from} to {to} of {count}".format(**first["page"]), "1 to 25 of 30")
        self.assertWritten("{page.count > 0 && `${page.from} to ${page.to} of ${page.count}`}")
        self.assertEqual(len(self.screen("/events/?page=2")["table"]["rows"]), 5)
