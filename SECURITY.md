# Security

Please report a vulnerability privately with **Report a vulnerability** on the
[Security tab](https://github.com/techjourney001/agentic-business-automation/security), not in a public issue.

- All companies, people, bank details and documents in this repository are invented. It must never contain real ones.
- Credentials are never committed. They come from environment variables.
- Documents are untrusted. Text in them cannot approve, pay or change a rule: the model has no tool that writes.
- Money goes only to the account in the records, and emails to suppliers only to the address in the records.
- Every request needs a key. The demo people work without one: Docker turns them on for this computer only. Set `DEMO_SIGN_IN=0` before
  sharing the application, and read [the handover guide](docs/handover.md).
- The database has no open port.
