"""Structured outputs the LLM must return. Pydantic validates every response."""
from typing import Literal, Optional

from pydantic import BaseModel, Field

TaskType = Literal["invoice", "support", "supplier"]


class TaskRoute(BaseModel):
    task_type: TaskType = Field(description="invoice = a supplier invoice to pay; "
                                            "support = a customer message; "
                                            "supplier = a request to be set up as a new supplier")


class InvoiceFields(BaseModel):
    invoice_number: str = Field(description="Invoice number, e.g. INV-2026-0141")
    vendor_name: str = Field(description="Name of the company that issued the invoice")
    invoice_date: str = Field(description="Invoice date in YYYY-MM-DD format")
    po_number: Optional[str] = Field(None, description="Purchase order number, e.g. PO-1001; null if absent")
    currency: str = Field(description="ISO currency code, e.g. GBP or EUR")
    total_amount: float = Field(description="Total amount due including VAT, as a number")


class TicketTriage(BaseModel):
    category: Literal["refund", "shipping", "account", "invoice_query", "complaint", "other"]
    refund_amount: Optional[float] = Field(None, description="Refund amount requested in GBP; null if none")
    mentions_legal_action: bool = Field(description="True if the customer mentions solicitors, lawyers, court or legal action")


class SupportReply(BaseModel):
    reply: str = Field(description="Reply to the customer, based only on the provided policy context")
    sources: list[str] = Field(description="Source references used, copied exactly from the context, e.g. refund_policy.md#Refund timescales")
    confident: bool = Field(description="False if the context does not fully answer the question")


class SupplierDetails(BaseModel):
    company_name: str
    company_number: Optional[str] = Field(None, description="Company registration number exactly as written; null if absent")
    registered_country: str = Field(description="ISO 3166 two-letter code of the country of registration, e.g. GB")
    bank_country: Optional[str] = Field(None, description="ISO two-letter code of the country where the bank account is held")
    vat_number: Optional[str] = Field(None, description="VAT number exactly as written; null if absent")
