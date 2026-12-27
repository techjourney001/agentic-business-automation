"""What a language model must return. Every answer is validated against these models."""
from __future__ import annotations

import unicodedata
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="before")
    @classmethod
    def no_invisible_characters(cls, value: Any) -> Any:
        """Models sometimes add zero-width characters, which nobody would see in an email or a number."""
        return "".join(c for c in value if unicodedata.category(c) != "Cf") if isinstance(value, str) else value


class Route(Strict):
    task_type: Literal["invoice", "support", "supplier", "other"] = Field(
        description="invoice: a supplier asks to be paid. support: a customer writes to the shop. "
                    "supplier: a company asks to be set up as a supplier. other: anything else")


class Invoice(Strict):
    invoice_number: str
    vendor_name: str = Field(description="The company that issued the invoice, not the company that must pay")
    invoice_date: str | None = Field(description="YYYY-MM-DD")
    po_number: str | None = Field(description="Purchase order number, or null if there is none")
    currency: str = Field(description="ISO code, such as GBP")
    net_amount: float | None = Field(description="Amount before VAT, or null")
    vat_amount: float | None = Field(description="VAT, or null")
    total_amount: float = Field(description="Amount to pay, including VAT")
    sort_code: str | None = Field(description="Sort code for the payment as written, or null")
    account_number: str | None = Field(description="Account number for the payment as written, or null")


class Triage(Strict):
    category: Literal["refund", "shipping", "account", "invoice_query", "complaint", "other"]
    refund_amount: float | None = Field(description="Refund that the customer asks for, in pounds, or null")
    legal_action: bool = Field(description="The customer mentions a solicitor, a court or legal action")


class Reply(Strict):
    reply: str = Field(description="The message to the customer")
    sources: list[str] = Field(description="References of the policy sections used, copied exactly")
    answered: bool = Field(description="False if the policy sections do not cover the question")


class Supplier(Strict):
    company_name: str
    company_number: str | None = Field(description="Registration number exactly as written, or null")
    country: str | None = Field(description="Country of registration as an ISO two-letter code, or null")
    bank_country: str | None = Field(description="Country of the bank account as an ISO two-letter code, or null")
    vat_number: str | None = Field(description="VAT number exactly as written, or null")


class Statement(Strict):
    text: str
    evidence: list[str] = Field(description="Ids of the facts that support the sentence, such as F1 or T2")


NextStep = Literal["ask_supplier", "ask_buyer", "call_known_number", "reject_invoice", "check_by_hand"]


class Investigation(Strict):
    cause: Statement = Field(description="The most likely cause, in one sentence")
    findings: list[Statement] = Field(description="One to four sentences that a payments clerk needs to know")
    next_step: NextStep
    email_subject: str | None = Field(description="Only with next step ask_supplier, otherwise null")
    email_body: str | None = Field(description="Only with next step ask_supplier, otherwise null")
