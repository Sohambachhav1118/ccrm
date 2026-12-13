from io import StringIO

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from crm.areas import AREAS
from crm.models import TRACKED, AuditLog, College

from .base import CrmTestCase


class AccessTests(CrmTestCase):
    def setUp(self):
        cache.clear()  # tries at signing in are counted across tests

    def test_everything_needs_sign_in_except_the_health_check(self):
        for url in ("/", "/colleges/", f"/colleges/{self.college.pk}/", "/activity/", "/followups/new/"):
            with self.subTest(url):
                self.assertEqual(self.screen(url, status=401), {"detail": "Sign in first."})
        for url in ("/colleges/download/", "/reports/download/", "/mous/1/signed-copy/"):
            self.assertRedirects(self.client.get(url), f"/sign-in/?next={url}")
        self.assertEqual(self.client.get("/healthz").content, b"ok")

    def test_sign_in_and_out(self):
        bad = self.client.post("/api/session/", {"username": "viewer", "password": "wrong"})
        self.assertEqual(self.answer(bad, 400), {
            "detail": "That username and password do not match an active account."})
        self.screen("/", status=401)
        good = self.client.post("/api/session/", {"username": "viewer", "password": "test-only"})
        self.assertEqual(self.answer(good, 200)["user"]["name"], "Viewer")
        self.screen("/")
        self.assertIsNone(self.answer(self.client.delete("/api/session/"), 200)["user"])
        self.screen("/", status=401)

    def test_sign_in_page_reads_nothing_from_the_database(self):
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.client.get("/sign-in/").status_code, 200)
            session = self.answer(self.client.get("/api/session/"), 200)
        self.assertWritten("have gone quiet")
        self.assertEqual([c["name"] for c in session["sample"]["colleges"]],
                         ["Kaveri Valley", "Blue Hills", "Deccan Lakeside"])
        self.assertEqual([q["sql"] for q in queries if "SELECT" in q["sql"]], [])

    def test_demo_shortcuts_exist_only_in_debug_mode(self):
        self.assertNotContains(self.client.get("/sign-in/?as=manager"), "manager")
        self.assertNotContains(self.client.get("/api/session/"), "manager")
        with override_settings(DEBUG=True):
            session = self.answer(self.client.get("/api/session/"), 200)
            self.assertEqual(session["demo_accounts"], ["manager", "coordinator", "viewer"])

    def test_what_each_role_may_add(self):
        everything = set(AREAS)
        expected = {
            self.manager: everything,
            self.coordinator: everything - {"colleges", "mous"},
            self.viewer: set(),
        }
        for user, allowed in expected.items():
            self.client.force_login(user)
            for slug in AREAS:
                with self.subTest(f"{user} {slug}"):
                    self.assertEqual(self.screen(f"/{slug}/")["can_add"], slug in allowed)
                    self.screen(f"/{slug}/new/", {"college": self.college.pk}, 200 if slug in allowed else 403)

    def test_viewer_cannot_change_anything_by_posting(self):
        followup = self.followup()
        self.client.force_login(self.viewer)
        self.send(f"/followups/{followup.pk}/complete/", {"outcome": "x"}, 403)
        self.send(f"/followups/{followup.pk}/edit/", {}, 403)
        followup.refresh_from_db()
        self.assertEqual(followup.status, "open")
        page = self.screen(followup.get_absolute_url())
        self.assertEqual((page["can_finish"], page["can_change"]), (False, False))
        self.client.force_login(self.manager)
        self.assertTrue(self.screen(followup.get_absolute_url())["can_finish"])
        self.assertWritten("Mark done")

    def test_only_managers_read_the_activity_log(self):
        for user, status in ((self.manager, 200), (self.coordinator, 403), (self.viewer, 403)):
            self.client.force_login(user)
            self.screen("/activity/", status=status)
            # The same entries are shown under each record, to the same people.
            self.assertEqual(self.screen(self.college.get_absolute_url())["history"] is not None, status == 200)

    def test_someone_without_a_role_sees_nothing(self):
        self.client.force_login(self.roleless)
        for url in ("/", "/colleges/", self.college.get_absolute_url()):
            self.assertEqual(self.screen(url, status=403), {"detail": "Your role does not allow this"})


class DashboardTests(CrmTestCase):
    def setUp(self):
        self.client.force_login(self.manager)

    def test_shows_what_needs_attention_and_nothing_else(self):
        late, soon = self.followup(due_on=self.ago(2)), self.followup(due_on=self.ahead(7))
        self.followup(due_on=self.ahead(8))
        self.followup(due_on=self.ago(2), status="done", outcome="x")
        expiring = self.mou(expires_on=self.ahead(90))
        self.mou(reference="MOU-2", expires_on=self.ahead(91))
        self.mou(reference="MOU-3", expires_on=self.ago(1))
        upcoming = self.event(days=5)
        self.event(days=31)
        self.event(days=5, status="cancelled")
        waiting = self.enquiry()
        self.enquiry(status="closed", resolution="x")
        page = self.screen("/")
        self.assertShows(page["followups"], late, soon)
        self.assertEqual([(f["when"], f["late"]) for f in page["followups"]], [("2 days late", True), ("In 7 days", False)])
        self.assertEqual((page["followup_count"], page["overdue_count"]), (2, 1))
        self.assertShows(page["mous"], expiring)
        self.assertShows(page["events"], upcoming)
        self.assertShows(page["enquiries"], waiting)

    def test_weakest_partners_come_with_a_next_step(self):
        (item,) = care = self.screen("/")["care"]
        self.assertShows(care, self.college)
        self.assertEqual((item["reason"], item["step"]["text"]),
                         ("No completed follow-up or event yet", "Check in with the college"))
        form = self.screen(item["step"]["to"])
        self.assertEqual((form["title"], self.filled(form)["subject"]), ("Add follow-up", "Check in with the college"))

    def test_each_role_sees_only_the_actions_it_has(self):
        for user, may_plan in ((self.manager, True), (self.coordinator, True), (self.viewer, False)):
            with self.subTest(user.username):
                self.client.force_login(user)
                page = self.screen("/")
                self.assertEqual([c["name"] for c in page["care"]], ["Kaveri Institute"])
                self.assertEqual(page["can_plan"], may_plan)
                self.assertEqual("Check in with the college" in str(page), may_plan)
        self.assertWritten("Add follow-up")

    def test_mine_hides_other_peoples_work(self):
        self.followup()
        own = self.followup(assigned_to=self.manager)
        self.assertShows(self.screen("/?who=me")["followups"], own)

    def test_monthly_chart_counts_students(self):
        self.engagement(starts_on=self.today, participated=20)
        self.engagement(starts_on=self.today, participated=5, selected=0)
        self.engagement(starts_on=self.today, status="cancelled")
        page = self.screen("/")
        self.assertEqual((len(page["months"]), page["months"][-1]["total"], page["student_total"]), (12, 25, 25))

    def test_works_with_no_data(self):
        College.objects.all().delete()
        page = self.screen("/")
        self.assertEqual((page["care"], page["partner_count"]), ([], 0))
        self.assertWritten("No partner colleges to score yet")


class DemoDataTests(CrmTestCase):
    def seed(self, **options):
        call_command("seed_demo", stdout=StringIO(), **options)

    def test_refuses_outside_debug_mode(self):
        with self.assertRaisesMessage(CommandError, "outside debug mode"):
            self.seed(reset=True)

    @override_settings(DEBUG=True)
    def test_refuses_to_mix_with_existing_records(self):
        with self.assertRaisesMessage(CommandError, "already colleges"):
            self.seed()

    @override_settings(DEBUG=True)
    def test_loads_valid_linked_records_for_every_area(self):
        self.seed(reset=True)
        self.seed(reset=True)
        self.assertEqual(AuditLog.objects.count(), 0)
        for model in TRACKED:
            self.assertTrue(model.objects.exists(), model)
            for record in model.objects.all():
                record.full_clean()
        self.client.force_login(self.manager)
        for college in College.objects.all():
            self.screen(college.get_absolute_url())
        page = self.screen(reverse("dashboard"))
        for name in ("care", "followups", "mous", "events", "enquiries"):
            self.assertTrue(page[name], name)


class AdministrationTests(CrmTestCase):
    def setUp(self):
        boss = get_user_model().objects.create_superuser("boss", password="test-only")
        self.client.force_login(boss)

    def test_every_record_type_opens_for_an_administrator(self):
        self.contact(), self.mou(), self.guest(self.event()), self.engagement(), self.enquiry(), self.followup()
        for model in TRACKED:
            base = f"/admin/crm/{model._meta.model_name}/"
            with self.subTest(base):
                self.assertEqual(self.client.get(base, {"q": "kaveri"}).status_code, 200)
                self.assertEqual(self.client.get(f"{base}{model.objects.first().pk}/change/").status_code, 200)

    def test_signed_copies_cannot_skip_the_checks_here(self):
        mou = self.mou()
        self.assertNotContains(self.client.get(f"/admin/crm/mou/{mou.pk}/change/"), 'name="document"')

    def test_bulk_delete_is_audited(self):
        contact = self.contact()
        self.client.post("/admin/crm/contact/", {
            "action": "delete_selected", "_selected_action": contact.pk, "post": "yes"})
        entry = AuditLog.objects.get(action="deleted")
        self.assertEqual((entry.object_id, entry.actor.username), (contact.pk, "boss"))

    def test_audit_entries_are_read_only(self):
        pk = AuditLog.objects.first().pk
        self.assertEqual(self.client.get("/admin/crm/auditlog/").status_code, 200)
        self.assertEqual(self.client.post(f"/admin/crm/auditlog/{pk}/delete/", {"post": "yes"}).status_code, 403)

    def test_ordinary_staff_cannot_open_administration(self):
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get("/admin/").status_code, 302)
