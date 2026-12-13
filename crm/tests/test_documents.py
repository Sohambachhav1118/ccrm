import tempfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from crm.models import AuditLog, MoU

from .base import CrmTestCase

PDF = b"%PDF-1.7 signed"


class DocumentTests(CrmTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        settings = override_settings(MEDIA_ROOT=folder.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.client.force_login(self.manager)

    def add(self, name="signed mou.pdf", content=PDF, **extra):
        return self.client.post(f"/mous/new/?college={self.college.pk}", {
            "reference": "MOU-9", "title": "Labs", "status": "draft", "starts_on": self.today,
            "expires_on": self.ahead(365), "document": SimpleUploadedFile(name, content), **extra})

    def test_upload_then_download(self):
        self.assertEqual(self.add().status_code, 302)
        mou = MoU.objects.get()
        self.assertContains(self.client.get(mou.get_absolute_url()), "signed mou.pdf")
        self.assertNotIn("signed", mou.document.name)
        response = self.client.get(reverse("document", args=[mou.pk]))
        self.assertEqual(b"".join(response.streaming_content), PDF)
        self.assertIn('attachment; filename="signed mou.pdf"', response["Content-Disposition"])

    def test_what_is_refused(self):
        for name, content, message in (
            ("virus.exe", b"MZ", "Choose a PDF"),
            ("page.html", b"<script>", "Choose a PDF"),
            ("virus.pdf", b"MZ not a pdf", "do not match its name"),
            ("big.pdf", PDF + b"0" * (10 * 1024 * 1024), "larger than 10 MB"),
        ):
            with self.subTest(name):
                self.assertContains(self.add(name, content), message, status_code=422)
        self.assertFalse(MoU.objects.exists())
        self.assertEqual([p for p in self.folder.rglob("*") if p.is_file()], [])

    def test_a_link_cannot_attach_a_file(self):
        (self.folder / "other.html").write_text("x")
        self.client.post(f"/mous/new/?college={self.college.pk}&document=other.html", {
            "reference": "MOU-9", "title": "Labs", "status": "draft", "starts_on": self.today,
            "expires_on": self.ahead(365)})
        self.assertEqual(MoU.objects.get().document.name, "")

    def test_only_those_who_may_see_the_mou_get_the_file(self):
        self.add()
        url = reverse("document", args=[MoU.objects.get().pk])
        for user, status in ((self.viewer, 200), (self.roleless, 403)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, status)
        self.client.logout()
        self.assertRedirects(self.client.get(url), f"/sign-in/?next={url}")

    def test_missing_files_are_not_found(self):
        self.add()
        mou = MoU.objects.get()
        Path(mou.document.path).unlink()
        self.assertEqual(self.client.get(reverse("document", args=[mou.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("document", args=[self.mou().pk])).status_code, 404)

    def test_editing_keeps_replaces_or_removes_the_file(self):
        self.add()
        mou = MoU.objects.get()
        url = reverse("edit", args=["mous", mou.pk])

        def save(**extra):
            form = self.client.get(url).context["form"]
            data = {n: form[n].value() or "" for n in form.fields if n != "document"}
            self.assertEqual(self.client.post(url, {**data, **extra}).status_code, 302)
            mou.refresh_from_db()

        save(title="Labs and library")
        self.assertEqual(mou.document_name, "signed mou.pdf")
        save(document=SimpleUploadedFile("second.pdf", PDF))
        self.assertEqual(mou.document_name, "second.pdf")
        self.assertEqual(AuditLog.objects.first().changes, [["signed copy", "signed mou.pdf", "second.pdf"]])
        save(**{"document-clear": "on"})
        self.assertEqual((mou.document.name, mou.document_name), ("", ""))
