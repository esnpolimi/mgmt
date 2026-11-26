# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2025-2026 Erasmus Student Network - Politecnico di Milano
"""Canonical project identity and attribution helpers."""

import uuid

ORGANIZATION_NAME = "Erasmus Student Network - Politecnico di Milano"
ORGANIZATION_SHORT_NAME = "ESN Polimi"
PROJECT_NAME = "ESN Polimi Management System"
PROJECT_LICENSE = "AGPL-3.0-or-later"
PROJECT_REPOSITORY = "https://github.com/esnpolimi/mgmt"
PROJECT_DOMAIN = "mgmt.esnpolimi.it"
PROJECT_FINGERPRINT_UUID = str(uuid.uuid5(uuid.NAMESPACE_DNS, PROJECT_DOMAIN))


def apply_workbook_identity(workbook, title=None):
    """Attach association attribution metadata to an openpyxl Workbook."""
    props = getattr(workbook, "properties", None)
    if props is None:
        return workbook
    props.creator = ORGANIZATION_NAME
    props.lastModifiedBy = PROJECT_NAME
    props.company = ORGANIZATION_NAME
    props.keywords = f"{ORGANIZATION_SHORT_NAME}, {PROJECT_FINGERPRINT_UUID}"
    if title:
        props.title = title
    return workbook


def build_pdf_metadata(title=None):
    """Return ReportLab document metadata kwargs attributing the PDF to ESN Polimi."""
    metadata = {
        "author": ORGANIZATION_NAME,
        "creator": PROJECT_NAME,
        "subject": f"{PROJECT_NAME} ({PROJECT_FINGERPRINT_UUID})",
    }
    if title:
        metadata["title"] = title
    return metadata
