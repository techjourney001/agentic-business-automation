# Design Decisions

## 1. LLMs read, rules decide

The LLM does what it's good at: turning messy text (OCR-style invoices, customer emails, onboarding requests) into structured data validated by Pydantic. Every business decision (pay, flag, reject, escalate) is made by deterministic rule tools.

**Why:** decisions are explainable ("flagged because the invoice is 12% above PO-1010"), testable with ordinary unit tests, and can't be talked round by unusual input text.

## 2. Human approval lives outside the graph

Agents can only *propose* an external action. The approval gate writes a pending approval and the run ends with status `awaiting_approval`. The action runs only when a person approves it, through the CLI, API or Streamlit app.

**Why:** an approval might come minutes or days later. Keeping the queue outside the graph means no long-running process or checkpointer is needed, and it is impossible for a node to call an external action directly: the action functions are only reachable from `ApprovalStore.decide`.

## 3. Everything is audited

Every run, step, tool result, error and approval decision is appended to a JSON-lines audit log with a run ID and timestamp.

## 4. Provider-agnostic, with a mock baseline

The LLM is chosen in `.env` (`mock`, `openai` or `anthropic`). The mock is a rule-based parser with the same interface as a LangChain chat model, so:
- tests and CI run offline, for free and deterministically
- anyone who clones the repo can try it without an API key
- the real LLM can be compared with a simple baseline

The mock was written for these document templates, so its 100% score is not a meaningful result. The LLM results are the meaningful ones.

## 5. Retrieval with source references

Policy documents are split into sections and ranked with TF-IDF. Every chunk carries a reference such as `refund_policy.md#Refund timescales`, which the reply must cite. Sections scoring below a threshold are treated as "no relevant policy", and the ticket is escalated rather than answered.

**Why TF-IDF instead of embeddings:** with five short policy documents, keyword retrieval is accurate, fast, free and fully explainable. Embeddings would be the next step for a larger knowledge base.

## 6. Failures are contained

Each node is wrapped: an exception sets the status to `error`, is written to the audit log, and ends the run safely. LLM calls are retried with exponential backoff, and responses that don't match the schema count as failures.
