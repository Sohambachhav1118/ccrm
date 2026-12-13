from django.core.exceptions import ValidationError

from crm import planner
from crm.models import AuditLog, College, EventGuest

from .base import CrmTestCase


class SharedEventTests(CrmTestCase):
    def setUp(self):
        self.client.force_login(self.coordinator)
        self.shared = self.event(days=-5, status="completed", registered=100, attended=80)

    def events_of(self, college):
        (section,) = (s for s in self.screen(college.get_absolute_url())["sections"] if s["area"]["slug"] == "events")
        return section["table"]

    def test_add_edit_and_remove_a_college(self):
        add = f"/taking-part/{self.shared.pk}/new/"
        self.assertEqual([c["id"] for c in self.screen(add)["colleges"]], [self.other.pk])
        self.send(f"{add}?college={self.other.pk}", {"registered": 30, "attended": 20})
        guest = EventGuest.objects.get()
        guests = self.screen(self.shared.get_absolute_url())["guests"]
        self.assertEqual((guests["registered"], guests["attended"]), (130, 100))

        edit = f"/taking-part/{self.shared.pk}/{guest.pk}/"
        self.assertEqual(guests["rows"][0]["edit"], edit)
        seen = self.screen(edit)["seen"]
        answer = self.send(edit, {"registered": 40, "attended": 25, "seen": seen})
        self.assertEqual(answer["go"], self.shared.get_absolute_url())
        self.assertSentBack(self.send(edit, {"registered": 1, "attended": 1, "seen": seen}, 422), "Someone else saved")
        self.send(f"{edit}remove/")
        self.assertFalse(EventGuest.objects.exists())
        self.assertEqual(
            list(AuditLog.objects.filter(model="eventguest").values_list("action", flat=True)),
            ["deleted", "changed", "created"])

    def test_nobody_joins_twice_or_joins_their_own_event(self):
        self.guest(self.shared)
        for college in (self.other, self.college):
            self.screen(f"/taking-part/{self.shared.pk}/new/?college={college.pk}", status=404)
        with self.assertRaises(ValidationError):
            EventGuest(event=self.shared, college=self.college).full_clean()

    def test_viewer_cannot_change_who_takes_part(self):
        guest = self.guest(self.shared)
        self.client.force_login(self.viewer)
        base = f"/taking-part/{self.shared.pk}"
        self.screen(f"{base}/new/", status=403)
        self.send(f"{base}/{guest.pk}/remove/", status=403)
        self.assertTrue(EventGuest.objects.exists())

    def test_a_guest_sees_the_event_as_its_own_contact(self):
        College.objects.filter(pk=self.other.pk).update(stage="partner")
        guest = self.guest(self.shared)
        self.other.refresh_from_db()
        self.assertEqual(self.other.pulse_factors[0]["points"], 30)
        lanes = planner.overview(planner.Planner(self.today), [self.other])
        self.assertEqual([m["kind"] for m in lanes[self.other.pk]["marks"]], ["event"])
        self.assertShows(self.events_of(self.other)["rows"], self.shared)
        self.assertShows(self.screen(f"/events/?view=all&college={self.other.pk}")["table"]["rows"], self.shared)

        self.shared.status = "cancelled"
        self.shared.save()
        self.other.refresh_from_db()
        self.assertEqual(self.other.pulse_factors[0]["points"], 0)
        guest.delete()

    def test_a_programme_may_come_from_a_shared_event(self):
        with self.assertRaises(ValidationError):
            self.engagement(college=self.other, event=self.shared).full_clean()
        guest = self.guest(self.shared)
        self.engagement(college=self.other, event=self.shared).full_clean()
        answer = self.send(f"/taking-part/{self.shared.pk}/{guest.pk}/remove/", status=409)
        self.assertNoted(answer, "cannot be removed")
        self.assertEqual(answer["go"], self.shared.get_absolute_url())
        self.assertTrue(EventGuest.objects.exists())

    def test_a_guests_pages_name_the_host_and_show_its_own_numbers(self):
        self.guest(self.shared)
        own, hosts = [{"text": "30"}], [{"text": "100"}]
        table = self.events_of(self.other)
        self.assertEqual(table["rows"][0]["cells"][0]["under"], "Hosted by Kaveri Institute")
        self.assertIn(f"{self.shared.title}, {planner.day(self.ago(5))}, hosted by Kaveri Institute",
                      str(self.screen(self.other.get_absolute_url())["tracks"]))
        self.assertEqual(self.column(table, "Registered"), own)
        self.assertEqual([c["text"] for c in table["columns"] if c["figure"]], ["Registered"])
        table = self.screen(f"/events/?view=all&college={self.other.pk}")["table"]
        self.assertEqual(self.column(table, "College")[0]["note"], "Host")
        self.assertEqual(self.column(table, "Registered"), own)
        for table in (self.events_of(self.college), self.screen(f"/events/?view=all&college={self.college.pk}")["table"],
                      self.screen("/events/?view=all")["table"]):
            self.assertEqual(self.column(table, "Registered"), hosts)
            for cell in table["rows"][0]["cells"]:
                self.assertFalse({"note", "under"} & set(cell))
        self.assertNotIn("osted by", str(self.screen(self.college.get_absolute_url())))

    def test_a_shared_event_shows_host_numbers_only_beside_the_total(self):
        names = lambda: [d["label"] for d in self.screen(self.shared.get_absolute_url())["details"]]
        self.assertIn("Students registered", names())
        self.guest(self.shared)
        self.assertNotIn("Students registered", names())
        host = self.screen(self.shared.get_absolute_url())["guests"]["host"]
        self.assertEqual((host["text"], host["registered"], host["attended"]), ("Kaveri Institute", 100, 80))

    def test_removing_a_college_says_what_it_did_to_its_pulse(self):
        College.objects.filter(pk=self.other.pk).update(stage="partner")
        guest = self.guest(self.shared)
        answer = self.send(f"/taking-part/{self.shared.pk}/{guest.pk}/remove/")
        self.assertNoted(answer, "Blue Hills College's pulse fell from")

    def test_the_search_step_explains_a_college_that_already_takes_part(self):
        self.guest(self.shared)
        page = self.screen(f"/taking-part/{self.shared.pk}/new/?q=blue")
        self.assertEqual((page["colleges"], page["joining"]), ([], True))
        self.assertWritten("already taking part")

    def test_today_counts_a_shared_event_once(self):
        coming = self.event(days=3)
        self.guest(coming)
        self.guest(coming, college=College.objects.create(name="Third", code="T1", kind="management", owner=self.manager))
        self.client.force_login(self.manager)
        for url in ("/", "/?who=me"):
            page = self.screen(url)
            self.assertShows(page["events"], coming)
            self.assertEqual((page["event_count"], page["student_total"]), (1, 0))

    def test_mine_includes_events_my_colleges_joined(self):
        coming = self.event(days=3, college=self.other)
        self.guest(coming, college=self.college)
        self.client.force_login(self.manager)
        self.assertShows(self.screen("/?who=me")["events"], coming)

    def test_a_guests_download_shows_its_own_numbers(self):
        self.guest(self.shared)
        text = b"".join(self.client.get(f"/events/download/?view=all&college={self.other.pk}").streaming_content).decode()
        self.assertIn(",30,20,", text)
        self.assertNotIn(",100,80,", text)
