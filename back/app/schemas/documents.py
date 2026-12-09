"""Schemas for documents (F10). The rules are in `core/documents.py`."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

DocumentType = Literal["receipt", "invoice", "tax_receipt", "credit_note"]
DocumentStatus = Literal["draft", "issued", "paid", "canceled"]


class DocumentLineOut(BaseModel):
    label: str
    quantity: int
    unit_cents: int
    total_cents: int


class DocumentLinkOut(BaseModel):
    id: int
    type: DocumentType
    number: str | None
    total_cents: int


class DocumentOut(BaseModel):
    id: int
    type: DocumentType
    number: str | None
    fiscal_year: int | None
    status: DocumentStatus
    recipient_user_id: int | None
    recipient_name: str
    recipient_address: str | None
    recipient_email: str | None
    recipient_siret: str | None
    total_cents: int
    payment_id: int | None
    # Invoices: the billing contact it was drafted for, and its payment link.
    contact_id: int | None
    request_id: int | None
    issued_at: datetime | None
    due_at: date | None
    paid_at: datetime | None
    sent_at: datetime | None
    # An issued invoice past its due date, unpaid.
    overdue: bool
    # False until the worker has stored the PDF.
    has_pdf: bool
    lines: list[DocumentLineOut]
    # What its credit notes have corrected so far, and the resulting state:
    # None, "partial" ("Partiellement remboursé") or "full" ("Remboursé / annulé").
    credited_cents: int
    credit_state: Literal["partial", "full"] | None
    credit_notes: list[DocumentLinkOut]
    # For a credit note: the documents it corrects.
    corrects: list[DocumentLinkOut]
