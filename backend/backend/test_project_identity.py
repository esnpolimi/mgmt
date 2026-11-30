# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2025-2026 Erasmus Student Network - Politecnico di Milano

from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase
from openpyxl import Workbook

from backend.middleware.project_identity import ProjectIdentityMiddleware
from backend.project_identity import (
    ORGANIZATION_NAME,
    PROJECT_FINGERPRINT_UUID,
    PROJECT_NAME,
    apply_workbook_identity,
    build_pdf_metadata,
)


class ProjectIdentityTests(SimpleTestCase):
    def test_deterministic_fingerprint_uuid(self):
        self.assertEqual(PROJECT_FINGERPRINT_UUID, "05ae73c8-a6be-51f0-95fe-3836a186e101")

    def test_apply_workbook_identity_sets_metadata(self):
        wb = Workbook()
        apply_workbook_identity(wb, title="Test Export")
        self.assertEqual(wb.properties.creator, ORGANIZATION_NAME)
        self.assertEqual(wb.properties.lastModifiedBy, PROJECT_NAME)
        self.assertEqual(wb.properties.company, ORGANIZATION_NAME)
        self.assertEqual(wb.properties.title, "Test Export")
        self.assertIn(PROJECT_FINGERPRINT_UUID, wb.properties.keywords)

    def test_build_pdf_metadata_includes_attribution(self):
        meta = build_pdf_metadata(title="Liberatorie")
        self.assertEqual(meta["author"], ORGANIZATION_NAME)
        self.assertEqual(meta["creator"], PROJECT_NAME)
        self.assertEqual(meta["title"], "Liberatorie")
        self.assertIn(PROJECT_FINGERPRINT_UUID, meta["subject"])

    def test_middleware_sets_attribution_headers(self):
        request = RequestFactory().get("/backend/events/")
        middleware = ProjectIdentityMiddleware(lambda req: HttpResponse("ok"))
        response = middleware(request)
        self.assertEqual(response["X-Application-Origin"], PROJECT_NAME)
        self.assertEqual(response["X-Project-Fingerprint"], PROJECT_FINGERPRINT_UUID)
