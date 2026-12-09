# Agentic AI for Business Automation

> **Personal project.** A multi-agent system built with LangGraph that processes supplier invoices, customer support messages and supplier onboarding requests end to end, with a human approval before any external action. Business systems and data are simulated.

![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?logo=langchain&logoColor=white)
![OpenAI](https://img.shields.io/badge/OpenAI-412991?logo=openai&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?logo=streamlit&logoColor=white)

## What It Does

| Workflow | Input | What the agents do | Possible outcomes |
|---|---|---|---|
| **Invoice processing** | Supplier invoice text (3 layouts, including OCR-style typos) | Extract fields, match against the ERP purchase order, check vendor approval and duplicates | Payment queued for approval · flagged (missing PO, duplicate, unapproved vendor, PO not found, amount mismatch) |
| **Customer support** | Customer message | Triage, retrieve relevant policy sections, draft a reply that cites its sources | Reply queued for approval · escalated (sensitive, refund over £100, no matching policy, low confidence) |
| **Supplier onboarding** | Onboarding email | Extract company details, screen sanctions, validate company number, bank country and VAT | Vendor creation queued for approval · rejected · flagged for review |

Incoming items are routed to the right workflow automatically.

## Architecture

```mermaid
flowchart LR
    IN[Document or message] --> R{Router agent}
    R -->|invoice| D1[Document agent<br/>extract invoice] --> C1[Compliance agent<br/>PO, vendor, duplicate checks] --> X1{Decide}
    R -->|support| S1[Support agent<br/>triage] --> S2[RAG retrieval<br/>policy sections] --> S3[Draft reply<br/>with citations] --> X2{Decide}
    R -->|supplier| D2[Document agent<br/>extract details] --> C2[Compliance agent<br/>sanctions, company no., bank, VAT] --> X3{Decide}
    X1 & X2 & X3 -->|action proposed| AG[Approval gate]
    X1 & X2 & X3 -->|flagged / rejected / escalated| E[End]
    AG --> Q[(Approval queue)]
    Q -->|human approves| SYS[Simulated systems<br/>payments, email, ERP]
    R & D1 & C1 & S1 & S3 & D2 & C2 & AG -.-> L[(Audit log)]
```

| Agent | Responsibility |
|---|---|
| **Router** | Classifies each item as invoice, support or supplier |
| **Document** | Extracts structured, schema-validated fields from invoices and onboarding requests |
| **Support** | Triages messages, retrieves policy sections and drafts grounded replies |
| **Compliance** | Runs rule checks and decides the outcome with an explicit reason |

## Key Design Choices

- **LLMs read, rules decide.** The LLM turns unstructured text into Pydantic-validated data; deterministic rule tools make every business decision, so outcomes are explainable and testable.
- **No external action without a human.** Agents can only propose payments, emails or new vendors. Actions run only after approval in the CLI, API or Streamlit app.
- **Full audit trail.** Every step, tool result, error and approval is logged with a run ID.
- **Provider-agnostic.** Switch between OpenAI, Anthropic or an offline mock with one line in `.env`.
- **Contained failures.** LLM calls retry with backoff; any failing step ends the run safely with status `error`.

More detail: [docs/design.md](docs/design.md).

## Tools

14 reusable tools, plus 3 external actions that can only run through the approval queue:

| Type | Tools |
|---|---|
| LLM | `classify_task`, `extract_invoice_fields`, `triage_ticket`, `draft_support_reply`, `extract_supplier_details` |
| Retrieval | `search_knowledge_base` (TF-IDF over policy sections, with source references) |
| Rules | `check_vendor_approved`, `check_duplicate_invoice`, `lookup_purchase_order`, `check_po_match`, `screen_sanctions`, `validate_company_number`, `check_bank_country`, `check_vat_number` |
| Approval-gated actions | `queue_payment`, `send_email`, `create_vendor` |

## Evaluation

40 labelled cases (16 invoices, 14 support messages, 10 supplier requests), each designed to test a specific rule. Every case runs end to end from raw text, including routing.

Model: `gpt-5.4-mini-2026-03-17` (pinned snapshot, so results are reproducible).

| Metric | OpenAI | Mock baseline |
|---|---|---|
| Task success (correct final outcome) | **97.5%** (39/40) | 100% |
| Routing accuracy | **100%** | 100% |
| Field extraction accuracy | **99.3%** (145/146 fields) | 100% |
| Support triage accuracy | **100%** | 100% |
| Citation accuracy | **100%** (8/8 approved replies) | 100% |
| External actions run without approval | **0** | 0 |
| Errors / LLM retries | **0 / 0** | 0 / 0 |
| Average seconds per case | **2.5** | < 0.01 |

The mock is a rule-based parser written for these templates, so its perfect score only proves the pipeline and rules work; **the OpenAI column is the meaningful result.** Per-case results are in `evals/results_openai.csv`.

### Failure Analysis

| Case | What happened | Why | What I'd do next |
|---|---|---|---|
| `support_02` | Expected an automatic reply; the system escalated it (`low_confidence`) | The customer asked for a refund on faulty headphones without the photo and order number the policy requires, so the model flagged its own reply as not confident | Arguably the safer behaviour. In production, let the agent ask the customer for the missing details instead of escalating |
| `invoice_03` | Invoice date extracted wrongly (the only field error out of 146) | The OCR-style invoice shows `05/11/2026`; the model read it as US format (11 May) instead of UK format (5 November) | Tell the model the expected date format, or cross-check the date against the purchase order. The final outcome was still correct, because no rule depends on the date |

**A bug found by the evaluation:** the first run reported 37.5% citation accuracy. Inspecting the outputs showed every citation pointed to the right policy, but the model sometimes copied the `[source: ...]` wrapper from the prompt, which the check didn't recognise. I fixed it by normalising the sources in the tool itself, which also cleans what goes into the customer email, and the re-run showed 100%.

## Demo

**Invoice processed, waiting for approval**
<img src="images/01_run_invoice.png" width="800">

**Support reply with policy citations**
<img src="images/02_run_support.png" width="800">

**Human approval queue**
<img src="images/03_approvals.png" width="800">

**Audit log**
<img src="images/04_audit_log.png" width="800">

## Project Structure

```
.
├── src/
│   ├── graph.py          # LangGraph orchestration, error handling, approval routing
│   ├── agents.py         # Router, document, support and compliance agent nodes
│   ├── tools.py          # 14 tools: LLM, retrieval and rule checks
│   ├── llm.py            # Provider switch, structured output, retries
│   ├── mock_llm.py       # Offline rule-based baseline with the same interface
│   ├── rag.py            # Policy retrieval with source references
│   ├── systems.py        # Simulated ERP, sanctions list and external actions
│   ├── approvals.py      # Human approval queue
│   ├── audit.py          # Append-only audit log
│   ├── evaluate.py       # 40-case evaluation
│   ├── api.py            # FastAPI service
│   ├── cli.py            # Command-line interface
│   └── generate_data.py  # Synthetic inputs, ERP data and eval cases
├── app/streamlit_app.py  # Demo UI with approve/reject buttons
├── data/
│   ├── inputs/           # 16 invoices, 14 tickets, 10 supplier requests
│   ├── knowledge_base/   # 5 policy documents
│   └── systems/          # ERP and sanctions data
├── evals/                # Cases, per-case results and summaries
├── tests/                # 62 automated tests (run offline in mock mode)
└── docs/design.md
```

## How to Run

```bash
python -m venv .venv
.venv\Scripts\activate             # Windows (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env             # macOS/Linux: cp .env.example .env

pytest                             # offline tests, mock mode
python -m src.evaluate             # evaluation with the provider set in .env
streamlit run app/streamlit_app.py # demo UI
uvicorn src.api:app --reload       # API docs at http://localhost:8000/docs
```

CLI examples:

```bash
python -m src.cli run data/inputs/invoices/10_INV-2026-0150.txt
python -m src.cli approvals
python -m src.cli approve <approval_id>
python -m src.cli audit <run_id>
```

## Limitations

- **Simulated systems and data.** The ERP, payments, email and sanctions list are local JSON files, and all inputs are synthetic.
- **No OCR step.** Invoices are provided as text that imitates OCR output, including typical character errors. Adding an OCR engine would be the next step for real scanned PDFs.
- **Small evaluation set.** 40 cases written for this project; real documents would be more varied.
- **Keyword retrieval.** TF-IDF suits five short policies; a larger knowledge base would need embeddings.

## What I Learned

- **Evaluate before trusting a metric.** My first run showed 37.5% citation accuracy. Inspecting the raw outputs showed the model was right and my check was wrong. Looking at failures case by case matters more than the headline number.
- **Cautious models change the shape of failures.** The one task failure was the model declining to answer when information was missing. For a business process, an unnecessary escalation is much cheaper than a wrong automatic reply.
- **Ambiguous data needs explicit rules.** `05/11/2026` means different dates in the UK and the US. LLMs guess, so formats should be stated in prompts or validated against other records.
- **Configuration is part of the system.** A duplicate empty line in `.env` silently overrode my model setting. Clear error messages for missing settings saved time debugging.
