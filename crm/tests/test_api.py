import json
import tempfile

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from crm.areas import AREAS
from crm.models import AuditLog, College, Contact, MoU

from .base import CrmTestCase


class ApiTests(CrmTestCase):
    def setUp(self):
        cache.clear()  # the token throttle counts across tests
        self.api = self.signed_in(self.manager)

    def signed_in(self, user):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=user)[0].key}")
        return client

    def test_token_for_password(self):
        good = APIClient().post("/api/token/", {"username": "viewer", "password": "test-only"})
        self.assertEqual(good.status_code, 200)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {good.data['token']}")
        self.assertEqual(client.get("/api/colleges/").data["count"], 2)

    def test_password_guessing_is_slowed(self):
        statuses = [APIClient().post("/api/token/", {"username": "viewer", "password": "no"}).status_code
                    for _ in range(11)]
        self.assertEqual((set(statuses[:10]), statuses[10]), ({400}, 429))

    def test_who_may_do_what(self):
        self.assertEqual(APIClient().get("/api/colleges/").status_code, 401)
        self.assertEqual(APIClient().get("/api/").status_code, 401)
        everything = set(AREAS)
        for user, reads, writes in (
            (self.roleless, set(), set()),
            (self.viewer, everything, set()),
            (self.coordinator, everything, everything - {"colleges", "mous"}),
            (self.manager, everything, everything),
        ):
            client = self.signed_in(user)
            self.assertEqual(set(client.get("/api/").data), reads)
            for slug in AREAS:
                with self.subTest(f"{user} {slug}"):
                    self.assertEqual(client.get(f"/api/{slug}/").status_code, 200 if slug in reads else 403)
                    # An allowed but empty record is a 400, which shows the request got past the role.
                    self.assertEqual(client.post(f"/api/{slug}/", {}, format="json").status_code,
                                     400 if slug in writes else 403)

    def test_create_follows_the_screens_rules_and_is_logged(self):
        data = {"college": self.college.pk, "title": "Chip design", "starts_at": "2027-01-12T10:00:00+05:30",
                "ends_at": "2027-01-12T09:00:00+05:30"}
        bad = self.api.post("/api/workshops/", data, format="json")
        self.assertEqual((bad.status_code, str(bad.data["detail"][0])), (400, "The end must be after the start."))
        good = self.api.post("/api/workshops/", {**data, "ends_at": "2027-01-12T13:00:00+05:30"}, format="json")
        self.assertEqual(good.status_code, 201, good.data)
        self.assertEqual(good.data["college"]["code"], "KI01")
        self.assertEqual(self.api.get("/api/workshops/").data["count"], 1)
        self.assertEqual(self.api.get("/api/events/").data["count"], 0)
        entry = AuditLog.objects.first()
        self.assertEqual((entry.actor, entry.action, entry.model), (self.manager, "created", "event"))

    def test_partial_change_keeps_the_rest_and_refuses_stale_copies(self):
        contact = self.contact(notes="Prefers email", is_primary=True)
        url = f"/api/contacts/{contact.pk}/"
        read = self.api.get(url).data
        self.assertEqual(self.api.patch(url, {"name": "X"}, format="json").status_code, 400)
        changed = self.api.patch(url, {"designation": "Dean", "updated_at": read["updated_at"]}, format="json")
        self.assertEqual(changed.status_code, 200, changed.data)
        contact.refresh_from_db()
        self.assertEqual((contact.designation, contact.notes, contact.is_primary), ("Dean", "Prefers email", True))
        stale = self.api.patch(url, {"designation": "Y", "updated_at": read["updated_at"]}, format="json")
        self.assertEqual(stale.status_code, 409)

    def test_odd_requests_are_explained(self):
        contact = self.contact()
        for method, url, data, status in (
            ("post", "/api/contacts/", [1], 400),
            ("post", "/api/contacts/", {"college": 999999, "name": "X"}, 400),
            ("post", "/api/contacts/", {"college": self.college.pk, "pulse": 100}, 400),
            ("patch", f"/api/contacts/{contact.pk}/", {"college": self.other.pk, "updated_at": "x"}, 400),
            ("patch", "/api/contacts/999999/", {}, 404),
            ("get", "/api/nothing/", None, 404),
            ("delete", f"/api/contacts/{contact.pk}/", None, 405),
        ):
            with self.subTest(f"{method} {url} {data}"):
                response = getattr(self.api, method)(url, data, format="json")
                self.assertIn(response.status_code, {status, 403} if method == "delete" else {status}, response.data)
        self.assertTrue(Contact.objects.filter(pk=contact.pk, college=self.college).exists())

    def test_search_filters_and_pages(self):
        College.objects.bulk_create(
            College(name=f"C{n}", code=f"C{n}", kind="management", city="Pune", state="MH") for n in range(30))
        data = self.api.get("/api/colleges/?kind=management").data
        self.assertEqual((data["count"], len(data["results"])), (30, 25))
        self.assertEqual(self.api.get("/api/colleges/?q=kaveri").data["results"][0]["name"], "Kaveri Institute")

    def test_upload_through_the_api(self):
        with tempfile.TemporaryDirectory() as folder, override_settings(MEDIA_ROOT=folder):
            data = {"college": self.college.pk, "reference": "MOU-7", "title": "Labs", "starts_on": self.today,
                    "expires_on": self.ahead(9)}
            bad = self.api.post("/api/mous/", {**data, "document": SimpleUploadedFile("a.pdf", b"MZ")})
            self.assertEqual(bad.status_code, 400)
            good = self.api.post("/api/mous/", {**data, "document": SimpleUploadedFile("a.pdf", b"%PDF-1")})
            self.assertEqual(good.data["document"]["name"], "a.pdf")
            self.assertEqual(MoU.objects.get().status, "draft")
            file = self.signed_in(self.viewer).get(good.data["document"]["url"])
            self.assertEqual(b"".join(file.streaming_content), b"%PDF-1")
            self.assertEqual(self.signed_in(self.roleless).get(good.data["document"]["url"]).status_code, 403)

    def test_wrong_kinds_of_value_are_refused_not_bent_to_fit(self):
        contact = self.contact()
        for area, record, data in (
            ("contacts", contact, {"name": {"a": 1}}), ("contacts", contact, {"name": "\ud800"}),
            ("contacts", contact, {"is_active": "no"}), ("contacts", contact, {"is_active": None}),
            ("colleges", self.college, {"owner": True}), ("colleges", self.college, {"owner": 1.5}),
            ("followups", self.followup(), {"due_on": 5}),
            ("events", self.event(), {"starts_at": "0001-01-01T00:00"}),
        ):
            with self.subTest(str(data)):
                record.refresh_from_db()
                sent = {**data, "updated_at": record.updated_at.isoformat()}
                response = self.api.patch(
                    f"/api/{area}/{record.pk}/", json.dumps(sent), content_type="application/json")
                self.assertEqual((response.status_code, list(response.data)), (400, list(data)))

    def test_hostile_sizes_are_refused(self):
        self.assertEqual(
            self.api.post("/api/contacts/", "[" * 100_000, content_type="application/json").status_code, 400)
        huge = "9" * 5000
        self.assertEqual(self.api.get(f"/api/contacts/?college={huge}").data["count"], 0)
        self.assertEqual(self.api.post("/api/contacts/", {"college": huge}).status_code, 400)

    def test_a_write_answers_with_the_new_score(self):
        data = {"name": "New", "code": "N1", "kind": "university", "city": "Pune", "state": "MH", "stage": "partner"}
        made = self.api.post("/api/colleges/", data, format="json").data
        self.assertEqual(made["pulse"], 25)
        paused = self.api.patch(
            f"/api/colleges/{made['id']}/", {"stage": "paused", "updated_at": made["updated_at"]}, format="json")
        self.assertIsNone(paused.data["pulse"])

    def test_made_up_addresses_do_not_reset_the_limit(self):
        statuses = [APIClient().post("/api/token/", {"username": "viewer", "password": "no"},
                                     HTTP_X_FORWARDED_FOR=f"10.0.0.{n}").status_code for n in range(11)]
        self.assertEqual(statuses[-1], 429)

    def test_a_new_password_ends_the_old_token(self):
        self.manager.first_name = "Same password"
        self.manager.save()
        self.assertEqual(self.api.get("/api/").status_code, 200)
        self.manager.set_password("another-test-only")
        self.manager.save()
        self.assertEqual(self.api.get("/api/").status_code, 401)
