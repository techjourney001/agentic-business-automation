# Contributing

1. Create a branch: `feature/…`, `fix/…`, `docs/…` or `chore/…`.
2. Run the checks. They need Python 3.11 and Node 24, and no account:
   ```bash
   pip install -e ".[dev]"
   ruff check .
   pytest
   python evals/run.py
   cd web && npm ci && npm run lint && npm test && npm run build
   ```
3. Open a pull request and merge when CI is green.

`pytest` uses SQLite. To run it on PostgreSQL, as CI also does, set `TEST_DATABASE_URL` to an **empty test database**: the tests delete
everything in it.

After a change to `prompts.py`, `rules.py`, `investigation.py` or the model, run the evaluation with that model too. It shows the
estimated cost first and makes paid calls only with `--yes`.

## Work on the interface

Start the API with `DEMO_SIGN_IN=1 uvicorn business_agents.api:app --reload`, then run `npm run dev` in `web`.

## Diagram

The diagram in the README is a PNG file. To change it, edit its `.mmd` source and export it again:

```bash
npx -p @mermaid-js/mermaid-cli mmdc -i docs/diagrams/architecture.mmd -o docs/diagrams/architecture.png -s 2
```
