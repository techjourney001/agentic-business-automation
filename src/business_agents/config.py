"""Settings. Everything that differs between environments comes from environment variables (see .env.example)."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.getenv("DATA_DIR", str(ROOT / "data")))
WEB = Path(os.getenv("WEB_DIR", str(ROOT / "web" / "dist")))
DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{(ROOT / 'local' / 'agents.db').as_posix()}"

# openai, claude or offline. The default is OpenAI, or the free offline rules if there is no OpenAI key.
PROVIDER = os.getenv("LLM_PROVIDER") or ("openai" if os.getenv("OPENAI_API_KEY") else "offline")
MODELS = {"openai": os.getenv("OPENAI_MODEL", "gpt-6.1-terra"),
          "claude": os.getenv("CLAUDE_MODEL", "claude-opus-5-6"),
          "offline": "offline-rules"}
# US dollars per million tokens (input, output), from the providers' price lists on 27 December 2026
PRICES = {"gpt-6.1-terra": (1.00, 5.00), "gpt-6-luna": (0.10, 0.50), "gpt-6.2-sol": (2.00, 10.00),
          "claude-opus-5-6": (4.00, 20.00), "claude-sonnet-5-6": (2.00, 10.00), "claude-haiku-5-5": (0.10, 0.50),
          "offline-rules": (0.0, 0.0)}
DAILY_LIMIT_USD = float(os.getenv("DAILY_LIMIT_USD", "1.00"))
MAX_OUTPUT_TOKENS = 6000
MAX_AGENT_TURNS = 5              # how often the model may be called for one investigation; the last turn has no tools
MAX_DOCUMENT_CHARACTERS = 20_000

# name:role:key, separated by commas. Roles: preparer, approver. Without keys every request is refused,
# unless DEMO_SIGN_IN is on: then a visitor chooses one of the demo people. Never turn it on for a shared server.
API_KEYS = os.getenv("API_KEYS", "")
DEMO_SIGN_IN = os.getenv("DEMO_SIGN_IN", "").lower() in ("1", "true", "yes")
DEMO_PEOPLE = {"Ana": "preparer", "Ben": "approver", "Cara": "approver"}

# Business rules
REFUND_LIMIT_PENCE = 100_00      # a larger refund needs a manager
PO_TOLERANCE = 0.02              # invoices may take a purchase order up to 2% over its amount
MIN_POLICY_SCORE = 0.12          # below this, no policy section counts as relevant
