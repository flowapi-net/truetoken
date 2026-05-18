import os
from pathlib import Path

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Settings:
    def __init__(self):
        self.BASE_DIR = BASE_DIR
        self.SECRET_KEY = os.getenv("TRUETOKEN_SECRET_KEY", "dev-only-truetoken-secret-key")
        self.DEBUG = os.getenv("TRUETOKEN_DEBUG", "1") == "1"
        allowed_hosts = os.getenv("TRUETOKEN_ALLOWED_HOSTS", "localhost,127.0.0.1")
        self.ALLOWED_HOSTS = allowed_hosts.split(",")
        self.DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'db.sqlite3'}")
        self.BASELINE_DIR = BASE_DIR / "baselines"
        self.TRUETOKEN_FERNET_KEY = os.getenv("TRUETOKEN_FERNET_KEY", "")
        self.OFFICIAL_BASELINE_API_KEY = os.getenv("OFFICIAL_BASELINE_API_KEY", "")
        self.OFFICIAL_BASELINE_BASE_URL = os.getenv("OFFICIAL_BASELINE_BASE_URL", "https://api.openai.com/v1")
        self.OFFICIAL_BASELINE_MODEL = os.getenv("OFFICIAL_BASELINE_MODEL", "gpt-4o-mini")
        self.JUDGE_BASE_URL = os.getenv("JUDGE_BASE_URL", "https://api.openai.com/v1")
        self.JUDGE_API_KEY = os.getenv("JUDGE_API_KEY", "")
        self.JUDGE_MODEL = os.getenv("JUDGE_MODEL", "gpt-4o-mini")


settings = Settings()

local_settings_path = BASE_DIR / "truetoken" / "local_settings.py"
if local_settings_path.exists():
    namespace = {}
    exec(local_settings_path.read_text(), namespace, namespace)
    for key, value in namespace.items():
        if key.isupper():
            setattr(settings, key, value)
