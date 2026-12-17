import json
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./data/schulpilot.sqlite")
    data_dir: Path = Path(os.getenv("DATA_DIR", "./data"))
    public_url: str = os.getenv("PUBLIC_URL", "http://localhost:8080").rstrip("/")
    public_url_aliases: str = os.getenv("PUBLIC_URL_ALIASES", "")
    android_download_filename: str = os.getenv("ANDROID_DOWNLOAD_FILENAME", "schulpilot-android.apk")
    environment: str = os.getenv("ENVIRONMENT", "development")
    web_dir: str = os.getenv("WEB_DIR", "")
    smtp_host: str = os.getenv("SMTP_HOST", "")
    smtp_port: int = int(os.getenv("SMTP_PORT", "587"))
    smtp_user: str = os.getenv("SMTP_USER", "")
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")
    smtp_from: str = os.getenv("SMTP_FROM", "")
    smtp_mode: str = os.getenv("SMTP_MODE", "starttls")
    master_key: str = os.getenv("MASTER_KEY", "")
    openrouter_api_key: str = os.getenv("OPENROUTER_API_KEY", "")
    real_data_approved: bool = os.getenv("REAL_DATA_APPROVED", "false") == "true"
    privacy_evidence: str = os.getenv("PRIVACY_EVIDENCE", "")
    synthetic_demo: bool = os.getenv("SYNTHETIC_DEMO", "true") == "true"
    synthetic_ai_enabled: bool = os.getenv("SYNTHETIC_AI_ENABLED", "false") == "true"
    synthetic_ai_daily_limit: int = int(os.getenv("SYNTHETIC_AI_DAILY_LIMIT", "40"))
    synthetic_paid_probe: bool = os.getenv("SYNTHETIC_PAID_PROBE", "false") == "true"
    # Isolated test databases only; production synthetic budget remains fixed.
    synthetic_test_budget_micros: int = int(os.getenv("SYNTHETIC_TEST_BUDGET_MICROS", "250000"))
    fcm_service_account_file: str = os.getenv("FCM_SERVICE_ACCOUNT_FILE", "")
    fcm_service_account_json: str = ""
    fcm_public_config: str = os.getenv("FCM_PUBLIC_CONFIG", "")
    push_approved: bool = os.getenv("PUSH_APPROVED", "false") == "true"
    push_privacy_evidence: str = os.getenv("PUSH_PRIVACY_EVIDENCE", "")
    fcm_config_verification: str = os.getenv("FCM_CONFIG_VERIFICATION", "")
    google_oauth_client_file: str = os.getenv("GOOGLE_OAUTH_CLIENT_FILE", "")
    google_oauth_client_json: str = ""
    google_login_enabled: bool = os.getenv("GOOGLE_LOGIN_ENABLED", "false") == "true"
    turn_urls: str = os.getenv("SCHULPILOT_TURN_URLS", "")
    turn_secret: str = os.getenv("SCHULPILOT_TURN_SECRET", "")
    family_calls_enabled: bool = os.getenv("SCHULPILOT_CALLS_ENABLED", "false") == "true"
    extended_biology_study_enabled: bool = os.getenv("EXTENDED_BIOLOGY_STUDY_ENABLED", "false") == "true"
    extended_biology_auto_study_enabled: bool = os.getenv("EXTENDED_BIOLOGY_AUTO_STUDY_ENABLED", "false") == "true"
    biology_transfer_preview_enabled: bool = os.getenv("BIOLOGY_TRANSFER_PREVIEW_ENABLED", "false") == "true"
    extended_physics_study_enabled: bool = os.getenv("EXTENDED_PHYSICS_STUDY_ENABLED", "false") == "true"
    extended_physics_auto_study_enabled: bool = os.getenv("EXTENDED_PHYSICS_AUTO_STUDY_ENABLED", "false") == "true"
    physics_circuit_entry_enabled: bool = os.getenv("PHYSICS_CIRCUIT_ENTRY_ENABLED", "false") == "true"
    mixed_fraction_entry_enabled: bool = os.getenv("MIXED_FRACTION_ENTRY_ENABLED", "false") == "true"
    mixed_fraction_entry_qa_child_id: str = os.getenv("MIXED_FRACTION_ENTRY_QA_CHILD_ID", "")
    notebook_photo_pair_budget_enabled: bool = os.getenv("NOTEBOOK_PHOTO_PAIR_BUDGET_ENABLED", "false") == "true"
    notebook_photo_tariff_path: str = os.getenv("NOTEBOOK_PHOTO_TARIFF_PATH", "")
    extended_fraction_practice_enabled: bool = os.getenv("EXTENDED_FRACTION_PRACTICE_ENABLED", "false") == "true"
    operator_name: str = os.getenv("OPERATOR_NAME", "")
    operator_address: str = os.getenv("OPERATOR_ADDRESS", "")
    operator_support_email: str = os.getenv("OPERATOR_SUPPORT_EMAIL", "")
    operator_phone: str = os.getenv("OPERATOR_PHONE", "")
    operator_complaints_address: str = os.getenv("OPERATOR_COMPLAINTS_ADDRESS", "")
    operator_legal_info: str = os.getenv("OPERATOR_LEGAL_INFO", "")
    codex_socket: str = os.getenv("CODEX_SOCKET", "")
    codex_approved: bool = os.getenv("CODEX_APPROVED", "false") == "true"
    codex_auth_mode: str = os.getenv("CODEX_AUTH_MODE", "api_key")
    codex_web_search: bool = os.getenv(
        "CODEX_WEB_SEARCH", "false" if os.getenv("CODEX_AUTH_MODE", "api_key") == "account" else "true"
    ) == "true"
    material_review_mode: str = "manual"
    default_plan: str = "Pilot"
    default_child_limit: int = 4
    default_call_limit: int = 100
    default_budget_micros: int = 2_000_000

    def accepts_web_origin(self, origin: str) -> bool:
        # Exact, operator-configured origins only; never infer trust from Host.
        aliases = {value.strip().rstrip("/") for value in self.public_url_aliases.split(",") if value.strip()}
        return origin == self.public_url or origin in aliases

    @property
    def mail_ready(self):
        return bool(self.smtp_host and self.smtp_from)


settings = Settings()

# Paths, database credentials, encryption key and worker privileges stay local.
RUNTIME_FIELDS = frozenset(
    {
        "material_review_mode",
        "smtp_host",
        "smtp_port",
        "smtp_user",
        "smtp_password",
        "smtp_from",
        "smtp_mode",
        "real_data_approved",
        "privacy_evidence",
        "synthetic_demo",
        "synthetic_ai_enabled",
        "synthetic_ai_daily_limit",
        "operator_name",
        "operator_address",
        "operator_support_email",
        "operator_phone",
        "operator_complaints_address",
        "operator_legal_info",
        "fcm_public_config",
        "fcm_service_account_json",
        "push_approved",
        "push_privacy_evidence",
        "fcm_config_verification",
        "google_oauth_client_json",
        "google_login_enabled",
        "default_plan",
        "default_child_limit",
        "default_call_limit",
        "default_budget_micros",
    }
)


def runtime_settings(db=None, *, fresh=False):
    """Read persisted operator settings in every process; no restart or secret echo."""
    from .db import DB, Installation
    from .security import decrypt

    if db is None:
        with DB() as session:
            return runtime_settings(session, fresh=fresh)
    if fresh:
        # Query the value, not the ORM identity map, so an operator's later
        # revocation is visible under the database's normal isolation level.
        # Do not flush or overwrite unrelated uncommitted ORM changes.
        from sqlalchemy import select

        with db.no_autoflush:
            encrypted = db.scalar(select(Installation.encrypted_settings).where(Installation.id == 1))
    else:
        row = db.get(Installation, 1)
        encrypted = row.encrypted_settings if row else None
    if not encrypted:
        return settings
    values = json.loads(decrypt(encrypted))
    return replace(settings, **{k: v for k, v in values.items() if k in RUNTIME_FIELDS})


def local_mixed_fraction_qa_scoped(settings: Settings, child_id: str) -> bool:
    """Return whether this exact test account requires the local QA route."""
    scope = settings.mixed_fraction_entry_qa_child_id
    return isinstance(scope, str) and re.fullmatch(r"[a-f0-9]{32}", scope) is not None and child_id == scope


def local_mixed_fraction_enabled(settings: Settings, child_id: str) -> bool:
    """Optional exact-child opt-in; all source authority checks remain mandatory."""
    return settings.mixed_fraction_entry_enabled or local_mixed_fraction_qa_scoped(settings, child_id)
