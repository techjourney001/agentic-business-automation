# Handover guide

For the team that will run and own the application.

## Daily use

| Task | How |
|---|---|
| Start | `docker compose up --build --detach`, then open http://localhost:8000 |
| Stop | `docker compose down`. The data stays in the `database` volume |
| Back up | `docker compose exec -T database pg_dump -U agents agents > backup.sql` |
| Restore into an empty database | `docker compose stop app`, then `docker compose exec -T database psql -U agents agents < backup.sql` |
| Give a person access | Add `name:role:key` to `API_KEYS` in `.env` and start again. Remove it to withdraw access |
| Turn off the demo people | `DEMO_SIGN_IN=0` in `.env`. Do this before anyone else can reach the server |
| Change the model | Set `LLM_PROVIDER` and the model in `.env`. Add its price to `PRICES` in `config.py`, then run the evaluation |
| Collect approved actions | `GET /api/actions`. Use `approval_id` as the key, so that a repeated delivery does nothing |

## Where each decision lives

| Decision | File | Owner |
|---|---|---|
| When an invoice or a supplier is stopped, when a message goes to a person | `src/business_agents/rules.py` | Finance and customer service |
| Refund limit and tolerance for purchase orders | `src/business_agents/config.py` | Finance |
| What a customer is told | `data/knowledge_base/*.md` | Customer service |
| Which searches the agent has, and which next steps it may suggest | `src/business_agents/investigation.py` | Finance and engineering |
| Instructions for the model | `src/business_agents/prompts.py` | Engineering |
| Who may approve | `API_KEYS` | Finance |

## If something goes wrong

| Message | Meaning | What to do |
|---|---|---|
| "The daily limit … would be exceeded" | The next call could pass `DAILY_LIMIT_USD` | Wait until the next day (UTC), or raise the limit. Then send the document in again |
| "OpenAI: AuthenticationError", or the same for Claude | The key is missing, wrong or withdrawn | Replace it in `.env` and start again |
| "so a template was used" | The agent's answer failed the checks, or it gave none | The explanation can be used. If this is frequent, run the evaluation |
| "Our records changed after this was proposed" | The supplier, the order or the bank account changed since the check | Reject the proposal and send the document in again |
| "The chain is broken" | A line of the audit log was edited or removed | Keep the database, stop the application and tell the security team |
| "A valid key is needed" | The key is not in `API_KEYS`, or the demo people are off | Check `.env` and start again |

## Before real invoices

This version works on simulated data. A real deployment also needs:

1. **Single sign-on** instead of keys, and an amount limit for each approver.
2. **Connectors** to the purchasing, payment, mail and supplier systems. The records are simulated in the same database, and nothing collects the
   outbox yet.
3. **PDF files and scans.** Only text can be sent in.
4. **A real sanctions service.** The list here is invented, and similar names are found with a simple comparison.
5. **Approval for the model provider:** region, retention and contract. The whole text of a document is sent to it, including names and
   bank details.
6. **Audit storage that administrators cannot rewrite.** The hash chain shows an edited line. It cannot show that the newest lines were
   removed by someone with full access to the database.
7. **A pilot** with real documents. The sample documents are short, invented and cleaner than real ones.
