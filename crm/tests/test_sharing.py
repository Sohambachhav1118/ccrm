from django.core.exceptions import ValidationError

from crm import planner
from crm.models import AuditLog, College, EventGuest

from .base import CrmTestCase


class SharedEventTests(CrmTestCase):
    def setUp(self):
        self.client.force_login(self.coordinator)
        self.shared = self.event(days=-5, status="completed", registered=100, attended=80)

    def test_add_edit_and_remove_a_college(self):
        add = f"/taking-part/{self.shared.pk}/new/"
        page = self.client.get(add)
        self.assertContains(page, f"?college={self.other.pk}")
        self.assertNotContains(page, f'?college={self.college.pk}"')
        self.client.post(f"{add}?college={self.other.pk}", {"registered": 30, "attended": 20})
        guest = EventGuest.objects.get()
        page = self.client.get(self.shared.get_absolute_url())
        self.assertEqual((page.context["all_registered"], page.context["all_attended"]), (130, 100))

        edit = f"/taking-part/{self.shared.pk}/{guest.pk}/"
        seen = self.client.get(edit).context["form"]["seen"].value()
        self.assertRedirects(
            self.client.post(edit, {"registered": 40, "attended": 25, "seen": seen}), self.shared.get_absolute_url())
        self.assertContains(
            self.client.post(edit, {"registered": 1, "attended": 1, "seen": seen}), "Someone else saved", status_code=422)
        self.client.post(f"{edit}remove/")
        self.assertFalse(EventGuest.objects.exists())
        self.assertEqual(
            list(AuditLog.objects.filter(model="eventguest").values_list("action", flat=True)),
            ["deleted", "changed", "created"])

    def test_nobody_joins_twice_or_joins_their_own_event(self):
        self.guest(self.shared)
        for college in (self.other, self.college):
            self.assertEqual(
                self.client.get(f"/taking-part/{self.shared.pk}/new/?college={college.pk}").status_code, 404)
        with self.assertRaises(ValidationError):
            EventGuest(event=self.shared, college=self.college).full_clean()

    def test_viewer_cannot_change_who_takes_part(self):
        guest = self.guest(self.shared)
        self.client.force_login(self.viewer)
        base = f"/taking-part/{self.shared.pk}"
        self.assertEqual(self.client.get(f"{base}/new/").status_code, 403)
        self.assertEqual(self.client.post(f"{base}/{guest.pk}/remove/").status_code, 403)

    def test_a_guest_sees_the_event_as_its_own_contact(self):
        College.objects.filter(pk=self.other.pk).update(stage="partner")
        guest = self.guest(self.shared)
        self.other.refresh_from_db()
        self.assertEqual(self.other.pulse_factors[0]["points"], 30)
        lanes = planner.overview(planner.Planner(self.today), [self.other])
        self.assertEqual([m["kind"] for m in lanes[self.other.pk]["marks"]], ["event"])
        self.assertContains(self.client.get(self.other.get_absolute_url()), self.shared.title)
        self.assertEqual(list(self.client.get(f"/events/?view=all&college={self.other.pk}").context["page"]), [self.shared])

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
        response = self.client.post(f"/taking-part/{self.shared.pk}/{guest.pk}/remove/", follow=True)
        self.assertContains(response, "cannot be removed")
        self.assertTrue(EventGuest.objects.exists())

    def test_a_guests_pages_name_the_host_and_show_its_own_numbers(self):
        self.guest(self.shared)
        page = self.client.get(self.other.get_absolute_url())
        self.assertContains(page, "Hosted by Kaveri Institute")
        self.assertContains(page, f"{self.shared.title}, {planner.day(self.ago(5))}, hosted by Kaveri Institute")
        self.assertContains(page, '<td class="num">30</td>', html=True)
        self.assertNotContains(page, '<td class="num">100</td>', html=True)
        page = self.client.get(f"/events/?view=all&college={self.other.pk}")
        self.assertContains(page, '<span class="none">Host</span>', html=True)
        self.assertContains(page, '<td class="num">30</td>', html=True)
        for url in (self.college.get_absolute_url(), f"/events/?view=all&college={self.college.pk}", "/events/?view=all"):
            page = self.client.get(url)
            self.assertContains(page, '<td class="num">100</td>', html=True)
            self.assertNotContains(page, "osted by")
            self.assertNotContains(page, ">Host<")

    def test_a_shared_event_shows_host_numbers_only_beside_the_total(self):
        names = lambda: [name for _, name in self.client.get(self.shared.get_absolute_url()).context["details"]]
        self.assertIn("registered", names())
        self.guest(self.shared)
        self.assertNotIn("registered", names())

    def test_removing_a_college_says_what_it_did_to_its_pulse(self):
        College.objects.filter(pk=self.other.pk).update(stage="partner")
        guest = self.guest(self.shared)
        response = self.client.post(f"/taking-part/{self.shared.pk}/{guest.pk}/remove/", follow=True)
        self.assertContains(response, "pulse fell from")

    def test_the_search_step_explains_a_college_that_already_takes_part(self):
        self.guest(self.shared)
        self.assertContains(self.client.get(f"/taking-part/{self.shared.pk}/new/?q=blue"), "already taking part")

    def test_today_counts_a_shared_event_once(self):
        coming = self.event(days=3)
        self.guest(coming)
        self.guest(coming, college=College.objects.create(name="Third", code="T1", kind="management", owner=self.manager))
        self.client.force_login(self.manager)
        for url in ("/", "/?who=me"):
            page = self.client.get(url)
            self.assertEqual((page.context["event_count"], list(page.context["events"])), (1, [coming]))
            self.assertEqual(page.context["student_total"], 0)

    def test_mine_includes_events_my_colleges_joined(self):
        coming = self.event(days=3, college=self.other)
        self.guest(coming, college=self.college)
        self.client.force_login(self.manager)
        self.assertEqual(list(self.client.get("/?who=me").context["events"]), [coming])

    def test_a_guests_download_shows_its_own_numbers(self):
        self.guest(self.shared)
        text = b"".join(self.client.get(f"/events/download/?view=all&college={self.other.pk}").streaming_content).decode()
        self.assertIn(",30,20,", text)
        self.assertNotIn(",100,80,", text)
