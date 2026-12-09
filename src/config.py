"""Paths, business rules and LLM settings."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"
INPUTS_DIR = DATA_DIR / "inputs"
KB_DIR = DATA_DIR / "knowledge_base"
SYSTEMS_DIR = DATA_DIR / "systems"
RUNTIME_DIR = DATA_DIR / "runtime"
EVALS_DIR = ROOT / "evals"

# Business rules
REFUND_LIMIT_GBP = 100.0          # refunds above this need a manager
PO_AMOUNT_TOLERANCE = 0.02        # invoice may differ from its PO by up to 2%
RETRIEVAL_MIN_SCORE = 0.12        # below this, no policy is considered relevant
LLM_RETRIES = 2                   # extra attempts after a failed LLM call


def provider() -> str:
    """Which LLM to use: mock (offline, rule-based), openai or anthropic."""
    return os.getenv("LLM_PROVIDER", "mock").strip().lower()


def model_name() -> str:
    p = provider()
    if p == "openai":
        return os.getenv("OPENAI_MODEL", "").strip()
    if p == "anthropic":
        return os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5").strip()
    return "rule-based-mock"
