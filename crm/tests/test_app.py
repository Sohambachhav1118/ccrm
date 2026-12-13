from io import StringIO

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, override_settings
from django.urls import reverse

from crm.areas import AREAS
from crm.models import TRACKED, AuditLog, EventGuest
from crm.urls import PAGES

from .base import CrmTestCase

SESSION = "/api/session/"


class SessionTests(CrmTestCase):
    def setUp(self):
        cache.clear()  # tries at signing in are counted across tests

    def sign_in(self, username="viewer", password="test-only", client=None, **headers):
        return (client or self.client).post(SESSION, {"username": username, "password": password}, **headers)

    def test_each_role_gets_its_own_name_and_menu(self):
        boss = get_user_model().objects.create_superuser("boss", password="test-only")
        areas = [(area.many, reverse("list", args=[area.slug])) for area in AREAS.values()]
        reports, log = ("Reports", "/reports/"), ("Activity log", "/activity/")
        for user, name, role, menu in (
            (self.manager, "Manager", "Manager", [*areas, reports, log]),
            (self.coordinator, "Coordinator", "Coordinator", [*areas, reports]),
            (self.viewer, "Viewer", "Viewer", [*areas, reports]),
            (self.roleless, "roleless", "No role yet", []),
            (boss, "boss", "Administrator", [*areas, reports, log, ("Administration", "/admin/")]),
        ):
            with self.subTest(role):
                signed_in = self.answer(self.sign_in(user.username), 200)
                self.assertEqual(signed_in, self.answer(self.client.get(SESSION), 200))
                found = signed_in["user"]
                self.assertEqual((found["name"], found["role"]), (name, role))
                items = [item for group in found["menu"] for item in group["items"]]
                self.assertEqual([(item["text"], item.get("to") or item["href"]) for item in items], menu)

    def test_a_closed_account_cannot_sign_in(self):
        get_user_model().objects.filter(pk=self.viewer.pk).update(is_active=False)
        self.assertIn("do not match an active account", self.answer(self.sign_in(), 400)["detail"])

    def test_password_guessing_is_slowed_even_from_made_up_addresses(self):
        statuses = [self.sign_in(password="no", client=Client(), HTTP_X_FORWARDED_FOR=f"10.0.0.{n}").status_code
                    for n in range(11)]
        self.assertEqual((set(statuses[:10]), statuses[10]), ({400}, 429))
        # The right password has to wait as well, or the answer would give it away.
        refused = self.sign_in(client=Client(), HTTP_X_FORWARDED_FOR="10.0.0.99")
        self.assertEqual(self.answer(refused, 429), {"detail": "Too many tries. Wait a minute, then try again."})

    def test_nothing_is_accepted_without_a_csrf_token(self):
        browser = Client(enforce_csrf_checks=True)
        self.assertEqual(self.sign_in(client=browser).status_code, 403)
        self.assertIsNone(browser.get(SESSION).json()["user"])  # which also hands out the cookie
        good = self.sign_in(client=browser, HTTP_X_CSRFTOKEN=browser.cookies["csrftoken"].value)
        self.assertEqual(self.answer(good, 200)["user"]["name"], "Viewer")

        browser.force_login(self.manager)
        followup = self.followup()
        address = f"/api/screens/followups/{followup.pk}/complete/"
        self.assertEqual(browser.post(address, {"outcome": "x"}).status_code, 403)
        self.assertEqual(browser.delete(SESSION).status_code, 403)
        followup.refresh_from_db()
        self.assertEqual(followup.status, "open")
        token = browser.cookies["csrftoken"].value
        self.assertEqual(browser.post(address, {"outcome": "x"}, HTTP_X_CSRFTOKEN=token).status_code, 200)


def address_of(route, name, **numbers):
    return reverse(name, kwargs={key: value for key, value in numbers.items() if f":{key}>" in route})


class AddressTests(CrmTestCase):
    def test_every_page_is_the_same_document_for_everyone(self):
        numbers = {"slug": "events", "event_pk": self.event().pk, "pk": self.college.pk}
        shell = self.client.get("/sign-in/")
        self.assertContains(shell, '<div id="root"')
        for user in (None, self.manager):
            if user:
                self.client.force_login(user)
            for route, name, _ in PAGES:
                with self.subTest(f"{user} {name}"):
                    address = address_of(route, name, **numbers)
                    page = self.client.get(address)
                    self.assertEqual((page.status_code, page.content), (200, shell.content))
                    self.assertEqual(self.client.post(address).status_code, 405)

    def test_every_page_has_its_data_behind_sign_in(self):
        for route, name, _ in PAGES:
            with self.subTest(name):
                address = address_of(route, name, slug="events", event_pk=1, pk=1)
                data = address_of(route, f"screen-{name}", slug="events", event_pk=1, pk=1)
                self.assertEqual(data, f"/api/screens{address}")
                self.screen(address, status=401)

    def test_only_our_own_scripts_run_and_data_is_never_stored(self):
        for address in ("/", "/api/session/", "/admin/login/"):
            self.assertIn("default-src 'self'", self.client.get(address)["Content-Security-Policy"])
        self.assertIn("no-store", self.client.get("/api/session/")["Cache-Control"])
        self.assertIn("no-cache", self.client.get("/")["Cache-Control"])

    def test_unknown_addresses_are_not_found(self):
        self.assertContains(self.client.get("/nope/x/y/"), "There is nothing at this address", status_code=404)
        nothing = {"detail": "There is nothing at this address"}
        for address in ("/api/nope/x/y/", "/api/screens/nope/x/y/"):
            self.assertEqual(self.answer(self.client.get(address), 404), nothing)
        self.assertEqual(self.client.get("/nope/").status_code, 404)
        self.client.force_login(self.manager)
        for address in ("/nope/", "/nope/new/", "/nope/1/", "/colleges/999999/", "/taking-part/999999/new/"):
            with self.subTest(address):
                self.assertEqual(self.screen(address, status=404), nothing)


class FormTests(CrmTestCase):
    @override_settings(DEBUG=True)
    def test_sending_a_form_back_untouched_changes_nothing(self):
        call_command("seed_demo", reset=True, stdout=StringIO())
        self.client.force_login(self.manager)
        for model in TRACKED:
            for record in model.objects.all()[:5]:
                with self.subTest(repr(record)):
                    edit = (reverse("guest-edit", args=[record.event_id, record.pk]) if model is EventGuest
                            else reverse("edit", args=[record.area, record.pk]))
                    self.assertEqual(self.send(edit, self.filled(self.screen(edit)))["go"], record.get_absolute_url())
        self.assertEqual(AuditLog.objects.count(), 0)
