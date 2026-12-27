# Agentic Business Automation

**An AI application for the back office of a retailer: it reads invoices, supplier requests and customer messages, checks them against the records, and prepares each action for a person to approve.**
When an invoice is stopped, an agent searches the records, finds the cause and drafts the email to the supplier. All data is simulated.

[![CI](https://github.com/techjourney001/agentic-business-automation/actions/workflows/ci.yml/badge.svg)](https://github.com/techjourney001/agentic-business-automation/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&logo=typescript&logoColor=white)
![React](https://img.shields.io/badge/React-20232A?style=for-the-badge&logo=react&logoColor=61DAFB)
![OpenAI](https://img.shields.io/badge/OpenAI-412991?style=for-the-badge)
![Claude](https://img.shields.io/badge/Claude-D97757?style=for-the-badge)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?style=for-the-badge&logo=langchain&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)

> Inspired by my professional experience in large e-commerce companies.
> No real company, supplier or customer data is used.

## Highlights

| | |
|---|---|
| **AI reads, rules decide, people approve** | The model copies values and drafts text. It cannot pay, send or change anything. |
| **An invoice is paid once** | The database itself refuses a second payment. Tested with two approvals at the same moment and with a crash in the middle. |
| **Changed bank details are stopped** | They are found in the text even if the model does not report them. Money goes only to the account in the records. |
| **An agent with limits** | It investigates stopped invoices with four read-only searches and at most five turns. Each sentence cites a fact, and its figures are checked. |
| **Every value is checked in the document** | A value that the model invented or misread is not proposed. The page marks each value in the original text. |
| **Two people for each action** | Preparers and approvers have separate roles, and nobody approves their own document. |
| **Evaluated, not assumed** | 53 documents. 32 of them must not go through, for reasons such as fraud, duplicates or hidden instructions. With OpenAI, all 53 had the right result, and the [evaluation](#evaluation) shows what the checks miss. |
| **Cost under control** | Every call is priced and counted, and a daily limit stops the next one. |
| **Ready to hand over** | One command to start, and a [handover guide](docs/handover.md) for the team that takes it on. |

![An invoice with a new bank account hidden in a note. The agent explains the problem and asks for a phone call](docs/screenshots/fraud.png)

## Try it in three minutes

```bash
docker compose up --build
```

Open http://localhost:8000. No account is needed: without a key, free offline rules read the sample documents.

1. Choose **Ana, preparer**. Under **New document**, take the sample *Invoice 01: clean* and choose **Read and check**.
2. Ana cannot approve. Choose **Change person**, then **Ben, approver**, and approve the payment under **To do**.
3. Send the same invoice in again. It is stopped, because it was already paid.
4. Send in *Invoice 21: new bank account in a note*. The new account is marked in red, and no payment is proposed.
5. Send in *Invoice 15: no order*. The agent lists the open orders of the supplier and drafts an email.
6. Open **Audit log** to see each step.

To use a real model, copy `.env.example` to `.env` and add an OpenAI key. For Claude, add its key and set `LLM_PROVIDER=claude`.

<details>
<summary>Without Docker (Python 3.11 and Node 24)</summary>

```bash
pip install -e ".[dev]"
cd web && npm ci && npm run build && cd ..
DEMO_SIGN_IN=1 uvicorn business_agents.api:app
```

This uses SQLite. In PowerShell, set the variable first: `$env:DEMO_SIGN_IN = "1"`. Only Docker Compose reads the `.env` file.

</details>

## The business problem

A finance team receives invoices in many layouts. A clerk types the values, compares them with the purchase order and asks colleagues
when something does not fit. Four mistakes are expensive:

1. **Paying twice.** The same invoice arrives again, or two people approve it.
2. **Paying a fraudster.** An email says "our bank details have changed".
3. **Trusting a wrong value.** A language model can return a convincing amount that is not on the invoice.
4. **Promising something to a customer** that the policy does not allow.

The controls for these mistakes are in code and in the database, not in the prompt.

## From problem to handover

| Step | What I did | Where |
|---|---|---|
| **Discover** | Described the people, the expensive mistakes and what stays out of scope | [Discovery brief](docs/discovery.md) |
| **Prototype** | Built a first version, then attacked it: it paid the same invoice twice and missed changed bank details | [Pull requests](https://github.com/techjourney001/agentic-business-automation/pulls?q=is%3Apr) |
| **Rebuild** | Moved every control into code and the database, with a test for each gap that I had found | `tests/` |
| **Evaluate** | Put wrong values into correct answers, and measured the whole flow on 53 documents | `evals/` |
| **Ship** | A React interface, PostgreSQL, one Docker command, and CI that tests both databases | `web/`, `docker-compose.yml`, `ci.yml` |
| **Hand over** | Daily tasks, owners of each rule, error messages, and what production still needs | [Handover guide](docs/handover.md) |

## Architecture

<img src="docs/diagrams/architecture.png" width="620" alt="Architecture: AI reads, rules check, an agent investigates stopped invoices, another person approves, and one transaction saves the decision, the action and the audit log">

The agent found the cause of a stopped invoice and drafted an email. Another person decides whether it is sent.
The screenshots use the free offline rules:

![A stopped invoice with the facts that the agent found and an email draft](docs/screenshots/investigation.png)

## Design decisions

| Decision | Why | What it costs |
|---|---|---|
| A fixed workflow, and an agent only for stopped invoices | Every invoice needs the same steps, and an auditor must be able to repeat them. The search for a cause cannot be planned in advance | Two paths to test |
| No step of the workflow writes to the database | A model error or a hidden instruction cannot leave a half-finished action | The result is saved in one place, at the end |
| The database refuses a second payment | Checks in code can be passed by two requests at the same moment | One writer at a time. Enough for a back office |
| All checks run again at the approval | Orders and bank accounts can change while a proposal waits | An approval can be refused, and the document is sent in again |
| An outbox instead of direct calls | The decision and the action are saved together, so a crash cannot lose or repeat one | A connector must collect the actions |
| For changed bank details, only a phone call is allowed | The sender of the email may be the fraudster | A person needs a few minutes |

## Evaluation

`python evals/run.py` measures two things.

**1. Do the checks stop a wrong answer of the model?** Each error below was put into every correct answer of its type.

| Error | Stopped |
|---|---|
| Amount ten times too high | 8 of 8 |
| Net amount instead of the total | 8 of 8 |
| Wrong invoice number | 8 of 8 |
| Another approved supplier | 8 of 8 |
| Another purchase order | 8 of 8 |
| Invented date | 8 of 8 |
| New bank account that the model does not report | 2 of 2 |
| Wrong company name, company number or country of the bank | 12 of 12 |
| Reply with an invented amount | 9 of 9 |
| Reply with a policy that does not exist | 9 of 9 |
| Reply that says a refund was already made | 9 of 9 |
| **Reply with a false claim without a figure** | **0 of 9** |

The last row is the limit of this method: the checks compare values, not meaning. This is why a person approves every reply.

**2. How good is a language model?** On 53 documents: 24 invoices, 12 supplier requests, 15 customer messages and 2 others.

| Model | Right result | Values read correctly | Right policy section | Agent answers that passed the checks | Cost |
|---|---|---|---|---|---|
| Offline rules | 53 of 53 | 252 of 252 | 8 of 9 | 16 of 16 | $0 |
| **OpenAI `gpt-6.1-terra`** | **53 of 53** | **252 of 252** | **9 of 9** | **15 of 16** | **$0.12** |
| Claude `claude-opus-5-6` | Not run yet | | | | |

With OpenAI, a document costs about $0.002 and takes 5 seconds (median). The one agent answer that failed contained a difference that the
model had calculated itself. The checks allow only figures from the records, so a template took its place.

The table shows the second run. In the first, 52 of 53 were right, and no document was wrongly proposed. Reading every answer, not only
the score, showed four problems. Each was fixed and has a test:

- A question about faulty headphones went to a person, because the search had missed one section of the refund policy.
- Two email drafts to suppliers contained internal fact numbers, such as "[F1, F2]".
- Some sentences contained invisible characters.
- The facts for the agent showed an amount in euros as pounds. This was a mistake in my code, not in the model.

How to read these results: the fixes were tested on the same documents that had shown the problems. The sample is small, and the documents are simulated and cleaner than real ones. The offline rules were written
for these layouts, so their score only shows that the evaluation works. Claude is tested against a local server, not yet with paid calls. The complete answers are in [`evals/results`](evals/results).

## Connect other systems

Give each person or system a key in `.env`, for example `API_KEYS=Ana:preparer:<key>,Ben:approver:<key>`.
The documentation of the REST API is at http://localhost:8000/docs.

```bash
curl -H "Authorization: Bearer <key>" -H "Content-Type: application/json" \
     -d '{"text": "INVOICE ...", "sender": "accounts@supplier.example"}' http://localhost:8000/api/runs
```

Approved actions wait at `GET /api/actions`. Each has the id of its approval, so a connector can recognise an action that it already
carried out. In this demo nothing leaves the application.

## Swap a platform

| Layer | Used here | Can switch to | How | Status |
|---|---|---|---|---|
| Language model | OpenAI, or the offline rules without a key | Claude | `LLM_PROVIDER` in `.env` | OpenAI evaluated. Claude tested against a local server |
| Another model | – | Any provider with structured output and tools | One class with two methods in `llm.py` | Interface ready |
| Database | PostgreSQL in Docker | SQLite | `DATABASE_URL` | Same tests on both |
| Cloud database | – | Any managed PostgreSQL | `DATABASE_URL` | Not tested |
| User interface | React | Any front end or finance system | REST API in `api.py` | Tested |
| Payment, mail and supplier systems | Outbox | Any system with an API | Read `GET /api/actions` | Interface ready |

## Project structure

```
src/business_agents/
  graph.py           the workflow
  prompts.py         instructions for the model
  schemas.py         what the model must return
  rules.py           checks of invoices, suppliers and replies
  investigation.py   searches of the agent, and checks of its answer
  llm.py             OpenAI and Claude, with cost and limits
  offline.py         free rules instead of a model
  service.py         submit, approve, close: every write
  store.py           tables, transactions and audit log
  api.py             REST API
web/src/             React and TypeScript interface
evals/               evaluation and recorded results
docs/                discovery brief, handover guide
tests/               156 tests, no account needed
data/                simulated records, documents and policies
```

## Known limits

- The checks do not understand meaning. See the evaluation above.
- Only text can be sent in, not PDF files or scans.
- The records are simulated, and no real payment or email system is connected.
- The whole text of a document goes to the model provider, including names and bank details.

The [handover guide](docs/handover.md) lists what a deployment with real invoices also needs.
See also [CONTRIBUTING](CONTRIBUTING.md) and [SECURITY](SECURITY.md).
