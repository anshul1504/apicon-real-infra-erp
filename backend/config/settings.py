import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
env = os.environ.get

SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-only-change-me")
DEBUG = env("DJANGO_DEBUG", "0") == "1"
ALLOWED_HOSTS = env("ALLOWED_HOSTS", "*").split(",")

# NFR-02 production hardening: refuse insecure defaults outside DEBUG; TLS-only cookies, HSTS and safe headers behind the proxy.
if not DEBUG:
    from django.core.exceptions import ImproperlyConfigured
    if SECRET_KEY.startswith("dev-only") or len(SECRET_KEY) < 40:
        raise ImproperlyConfigured("Set DJANGO_SECRET_KEY from the secret manager (40+ chars) for non-debug runs.")
    if "*" in ALLOWED_HOSTS:
        raise ImproperlyConfigured("Set ALLOWED_HOSTS to the real host names for non-debug runs.")
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env("SECURE_SSL_REDIRECT", "1") == "1"
    SECURE_REDIRECT_EXEMPT = [r"^api/v1/health$"]  # container health checks call plain http on localhost
    SECURE_HSTS_SECONDS = int(env("SECURE_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = env("SECURE_HSTS_PRELOAD", "0") == "1"
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024  # JSON bodies; file uploads have their own per-type limits (files app)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "django_filters",
    "drf_spectacular",
    "corsheaders",
    "rest_framework_simplejwt.token_blacklist",
    "core",
    "iam",
    "workflow",
    "files",
    "qr",
    "masters",
    "projects",
    "procurement",
    "assistant",
    "vendors",
    "contracts",
    "quality.apps.QualityConfig",
    "snags.apps.SnagsConfig",
    "bridge_quality.apps.BridgeQualityConfig",
    "sales.apps.SalesConfig",
    "labour.apps.LabourConfig",
    "assets.apps.AssetsConfig",
    "plant.apps.PlantConfig",
    "hr.apps.HrConfig",
    "accounting.apps.AccountingConfig",
    "helpdesk.apps.HelpdeskConfig",
    "security.apps.SecurityConfig",
    "facility.apps.FacilityConfig",
    "autofill.apps.AutofillConfig",
    "notify.apps.NotifyConfig",
    "worktasks.apps.WorktasksConfig",
    "chat.apps.ChatConfig",
    "mail.apps.MailConfig",
    "meetings.apps.MeetingsConfig",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.TraceIdMiddleware",
    "helpdesk.middleware.HealthMiddleware",
    "core.audit_api.ExportAuditMiddleware",  # Reports → Exports: logs every API file download  # IT-04: inside the trace id, records abnormal API requests
]

ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]
WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "buildsmart"),
        "USER": env("POSTGRES_USER", "buildsmart"),
        "PASSWORD": env("POSTGRES_PASSWORD", "buildsmart"),
        "HOST": env("DATABASE_URL_HOST", "localhost"),
        "PORT": env("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": int(env("DB_CONN_MAX_AGE", "60")),
        "CONN_HEALTH_CHECKS": True,
        # AWS RDS: set DB_SSLMODE=require (or verify-full with the RDS CA bundle)
        "OPTIONS": {"sslmode": env("DB_SSLMODE")} if env("DB_SSLMODE") else {},
    }
}

AUTH_USER_MODEL = "iam.User"
LANGUAGE_CODE = "en"
TIME_ZONE = "UTC"  # stored UTC (WF-04); display tz is per project, default Asia/Kolkata
DISPLAY_TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"  # collectstatic target (Django admin / API docs assets), served by the web proxy
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "iam.authentication.ScopedJWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["core.api.permissions.SignedInInternalLists"],
    "DEFAULT_PAGINATION_CLASS": "core.api.pagination.StableCursorPagination",
    "PAGE_SIZE": 50,
    "EXCEPTION_HANDLER": "core.api.errors.exception_handler",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_FILTER_BACKENDS": ["django_filters.rest_framework.DjangoFilterBackend"],
    "DEFAULT_THROTTLE_RATES": {"qr": "30/min", "anon": "60/min", "careers": "120/min", "websearch": "60/min", "websuggest": "240/min", "mailsend": "30/hour"},
    "COERCE_DECIMAL_TO_STRING": True,
}
# Company website careers page (HR-02): the website server calls /public/careers/* with this shared key. Empty = switched off.
CAREERS_API_KEY = env("CAREERS_API_KEY", "")
CAREERS_ENTITY_CODE = env("CAREERS_ENTITY_CODE", "")  # company for applications without a vacancy; empty = first active company
# In-app assistant (SRS AI-01..03). Without a key the assistant answers offline from assistant/knowledge.md.
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
MAIL_SECRET_KEY = os.environ.get("MAIL_SECRET_KEY", "")  # encrypts saved mailbox passwords (mail.crypto); empty = derived from SECRET_KEY
MAIL_ALLOW_PRIVATE_HOSTS = os.environ.get("MAIL_ALLOW_PRIVATE_HOSTS", "0") == "1"  # local test mail servers only; never on live
JITSI_URL = os.environ.get("JITSI_URL", "https://meet.jit.si")  # online meeting rooms (meetings app); a self-hosted Jitsi can replace it
# 8x8 JaaS (hosted Jitsi, free tier): with these set, staff get a moderator token and meetings start without any sign-in.
JAAS_APP_ID = os.environ.get("JAAS_APP_ID", "")          # vpaas-magic-cookie-…
JAAS_KEY_ID = os.environ.get("JAAS_KEY_ID", "")          # vpaas-magic-cookie-…/abc123 (API key id)
JAAS_PRIVATE_KEY = os.environ.get("JAAS_PRIVATE_KEY", "")  # PEM; newlines may be written as \n
SEARXNG_URL = os.environ.get("SEARXNG_URL", "")  # self-hosted web search (core.websearch); empty = off
ASSISTANT_MODEL = os.environ.get("ASSISTANT_MODEL", "claude-opus-5-5")
ASSISTANT_EFFORT = os.environ.get("ASSISTANT_EFFORT", "low")  # chat: low effort keeps replies fast

# Sign-in session: one work shift by default; "Keep me signed in" extends it (iam/session.py)
SESSION_HOURS = int(os.environ.get("SESSION_HOURS", "9"))
REMEMBER_DAYS = int(os.environ.get("REMEMBER_DAYS", "7"))

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
}
# drf-spectacular schema-guess warnings are documentation-only noise in `check --deploy`
SILENCED_SYSTEM_CHECKS = ["drf_spectacular.W001", "drf_spectacular.W002"]
SPECTACULAR_SETTINGS = {
    "TITLE": "BridgeLink ERP API",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

CORS_ALLOWED_ORIGINS = [o for o in env("CORS_ORIGINS", "http://localhost:5173").split(",") if o]
CSRF_TRUSTED_ORIGINS = [o for o in env("CSRF_TRUSTED_ORIGINS", ",".join(CORS_ALLOWED_ORIGINS)).split(",") if o]

CELERY_BROKER_URL = env("REDIS_URL", "redis://localhost:6379/0")
CELERY_TASK_ALWAYS_EAGER = env("CELERY_EAGER", "0") == "1"

# Object storage. MinIO: set S3_ENDPOINT (+ keys). AWS S3: set S3_ENABLED=1, S3_BUCKET, AWS_S3_REGION_NAME and leave keys
# empty so the EC2 instance IAM role is used (no long-lived keys on the server). Falls back to local disk otherwise.
if env("S3_ENDPOINT") or env("S3_ENABLED") == "1":
    _s3 = {"bucket_name": env("S3_BUCKET", "bridgelink-files"), "default_acl": "private", "querystring_auth": True,
           "querystring_expire": 300, "file_overwrite": False, "signature_version": "s3v4"}
    if env("S3_ENDPOINT"):
        _s3.update(endpoint_url=env("S3_ENDPOINT"), access_key=env("S3_ACCESS_KEY"), secret_key=env("S3_SECRET_KEY"))
    if env("AWS_S3_REGION_NAME"):
        _s3["region_name"] = env("AWS_S3_REGION_NAME")
    STORAGES = {
        "default": {"BACKEND": "storages.backends.s3.S3Storage", "OPTIONS": _s3},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
MEDIA_ROOT = BASE_DIR / "media"
FILE_MAX_BYTES = 25 * 1024 * 1024
FILE_ALLOWED_TYPES = ["image/jpeg", "image/png", "image/webp", "application/pdf",
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "text/csv"]
QR_PUBLIC_BASE_URL = env("QR_PUBLIC_BASE_URL", "http://localhost:8000")
WEB_APP_URL = env("WEB_APP_URL", "http://localhost:5173")

# Email (OTP delivery). Dev: Mailpit at http://localhost:8025. Prod: real SMTP via env.
EMAIL_BACKEND = env("EMAIL_BACKEND", "core.mail_routing.RoutingBackend")  # plain SMTP unless SES_SMTP_* are set
EMAIL_HOST = env("EMAIL_HOST", "localhost")
EMAIL_PORT = int(env("EMAIL_PORT", "1025"))
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env("EMAIL_USE_TLS", "0") == "1"
EMAIL_USE_SSL = env("EMAIL_USE_SSL", "0") == "1"
EMAIL_TIMEOUT = 20
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "BridgeLink ERP <no-reply@apicon.local>")
# outside addresses via AWS SES when EMAIL_BACKEND=core.mail_routing.RoutingBackend (see that module)
SES_SMTP_HOST = env("SES_SMTP_HOST", "")
SES_SMTP_PORT = int(env("SES_SMTP_PORT", "465"))
SES_SMTP_USER = env("SES_SMTP_USER", "")
SES_SMTP_PASSWORD = env("SES_SMTP_PASSWORD", "")
MAIL_LOCAL_DOMAINS = env("MAIL_LOCAL_DOMAINS", "apicon.in").split(",")

CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": env("REDIS_URL", "redis://localhost:6379/1")}}
_XDIST = os.environ.get("PYTEST_XDIST_WORKER", "")  # parallel test workers: one Redis database each (cache.clear() flushes a whole db)
if _XDIST[2:].isdigit():
    CACHES["default"]["LOCATION"] = CACHES["default"]["LOCATION"].rsplit("/", 1)[0] + f"/{2 + int(_XDIST[2:])}"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
