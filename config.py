import os
from dotenv import load_dotenv

load_dotenv()

DB_URL = os.getenv(
    "DB_URL",
    "postgresql+psycopg2://securedocqa_admin:securedocqa_admin@localhost:5432/securedocqa",
)
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
if not ANTHROPIC_API_KEY:
    raise ValueError("ANTHROPIC_API_KEY environment variable is not set")

CHROMA_DIR = os.getenv("CHROMA_DIR", "./data/chroma")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL")
if not ANTHROPIC_MODEL:
    raise ValueError("ANTHROPIC_MODEL environment variable is not set")

# セキュリティ寄りの挙動
TOP_K = int(os.getenv("TOP_K", "4"))
MIN_SCORE = float(os.getenv("MIN_SCORE", "0.25"))  # 低いほど拾う（後で調整）
