import type { Approval, Run, RunLine, Status } from "./api";

const REASONS: Record<string, string> = {
  not_in_document: "A value that the AI returned is not in the document",
  not_payable: "The amount or the currency cannot be paid",
  totals_do_not_add_up: "Net amount and VAT do not give the total",
  bank_details_changed: "The document has other bank details than our records",
  duplicate_invoice: "This invoice was already paid or is waiting",
  vendor_not_approved: "The supplier is not approved",
  missing_po: "There is no purchase order on the invoice",
  po_not_found: "The purchase order does not exist for this supplier",
  po_already_used: "The purchase order is already used up",
  amount_mismatch: "The amount does not fit the purchase order",
  sanctions_match: "The company is on the sanctions list",
  possible_sanctions_match: "The name is close to a name on the sanctions list",
  invalid_company_number: "The company number is not valid",
  already_a_supplier: "The company is already a supplier",
  already_waiting: "The company is already waiting for a decision, or approved",
  bank_country_mismatch: "The bank is in another country than the company",
  missing_vat_number: "The VAT number is missing",
  not_recognised: "This is not an invoice, a customer message or a supplier request",
  refund_over_limit: "The refund is above the limit",
  sensitive: "A complaint or legal matter needs a person",
  no_policy_match: "Our policies do not answer this message",
  no_sender: "The address of the sender is missing",
  reply_failed_checks: "The drafted reply failed the checks twice",
};

export const words = (text: string) => {
  const plain = text.replaceAll("_", " ");
  return plain.charAt(0).toUpperCase() + plain.slice(1);
};

export const reasonText = (reason: string | null) => (reason ? (REASONS[reason] ?? words(reason)) : "");

export const FIELD_NAMES: Record<string, string> = {
  po_number: "Purchase order",
  vat_amount: "VAT",
  vat_number: "VAT number",
  invoice_date: "Date",
  vendor_name: "Supplier",
  other_bank_details: "Not the account in our records",
  sort_code: "Sort code on the document",
  account_number: "Account on the document",
};

export const NEXT_STEPS: Record<string, string> = {
  ask_supplier: "Ask the supplier",
  ask_buyer: "Ask the colleague who placed the order",
  call_known_number: "Call the supplier on the number in our records, not one from the document",
  reject_invoice: "Reject the invoice",
  check_by_hand: "Check it by hand",
};

export const pounds = (pence: number) =>
  new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP" }).format(pence / 100);

export const time = (iso: string) =>
  new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

export type Tone = "wait" | "stop" | "done" | "quiet";

/** One label for the state of a run and its approval. */
export function state(run: Pick<Run, "status" | "closed_at">, approval: Approval["status"] | null | undefined): [string, Tone] {
  if (run.closed_at) return ["Closed", "quiet"];
  if (approval === "waiting") return ["Waiting for approval", "wait"];
  if (run.status === "proposed") return approval === "approved" ? ["Approved", "done"] : ["Not approved", "quiet"];
  const labels: Partial<Record<Status, [string, Tone]>> = {
    rejected: ["Refused by the rules", "stop"],
    error: ["Not finished", "stop"],
  };
  return labels[run.status] ?? ["Needs a person", "stop"];
}

export const needsPerson = (run: RunLine) => run.status !== "proposed" && run.status !== "rejected" && !run.closed_at;
