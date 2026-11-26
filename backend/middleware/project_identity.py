# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2025-2026 Erasmus Student Network - Politecnico di Milano
"""Middleware attaching non-intrusive project attribution headers to HTTP responses."""

from backend.project_identity import PROJECT_FINGERPRINT_UUID, PROJECT_NAME


class ProjectIdentityMiddleware:
    """Attach canonical project attribution headers without overwriting existing ones."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("X-Application-Origin", PROJECT_NAME)
        response.setdefault("X-Project-Fingerprint", PROJECT_FINGERPRINT_UUID)
        return response
