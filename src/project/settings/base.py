"""Settings shared by every environment. Environment-specific modules import everything from here and
override.
"""

import os
import tempfile
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[2]
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "development-only-secret-key")
ALLOWED_HOSTS = []
CSRF_TRUSTED_ORIGINS = []

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    # Its table is empty: accounts.ApiToken replaced it. Installed only so that accounts.0007 can read old tokens.
    "rest_framework.authtoken",
    "drf_spectacular",
    "drf_spectacular_sidecar",
    "accounts",
    # Listed before allauth so its templates override allauth's.
    "mampio",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "allauth.socialaccount.providers.apple",
    "allauth.mfa",
    "allauth.headless",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]
ROOT_URLCONF = "project.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [SRC_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.template.context_processors.csrf",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "mampio.context_processors.legal_links",
        "mampio.context_processors.passkey_upgrade",
    ]},
}]
WSGI_APPLICATION = "project.wsgi.application"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "de"
LANGUAGES = [
    ("en", "English"),
    ("de", "German"),
]
LOCALE_PATHS = [SRC_DIR / "locale"]
FORMAT_MODULE_PATH = ["project.formats"]
TIME_ZONE = "Europe/Berlin"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
MEDIA_URL = "/media/"
MEDIA_ROOT = SRC_DIR / "media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "account_login"
LOGIN_REDIRECT_URL = "mampio:home"
LOGOUT_REDIRECT_URL = "account_login"
AUTH_USER_MODEL = "accounts.User"

AUTHENTICATION_BACKENDS = [
    # Django's own backend, for the sessions it started; every sign-in page, the admin's too, is allauth's.
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]
# nginx is the one proxy in front of the app and appends the address it saw to X-Forwarded-For; the client IP is
# that last entry, never what the client wrote itself. allauth's sign-in limits and the API's throttles key on it.
TRUSTED_PROXY_COUNT = 1
ALLAUTH_TRUSTED_PROXY_COUNT = TRUSTED_PROXY_COUNT
ACCOUNT_ADAPTER = "accounts.adapter.AccountAdapter"
SOCIALACCOUNT_ADAPTER = "accounts.adapter.SocialAccountAdapter"
ACCOUNT_FORMS = {"login": "accounts.forms.PasskeyAutofillLoginForm"}
ACCOUNT_SIGNUP_FORM_CLASS = "accounts.signup_form.AgeConfirmationForm"
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
ACCOUNT_UNIQUE_EMAIL = True
# An account has one email address; a new one replaces it once confirmed (docs/adr/0017-one-email-address-per-account.md).
ACCOUNT_CHANGE_EMAIL = True
# Mail the user when the password, email address, connected accounts or passkeys change; the old address hears of a new one.
ACCOUNT_EMAIL_NOTIFICATIONS = True
# "strict" lets the owner of an address sign up although another account holds it unconfirmed. Sign-up and password
# reset still never tell whether an address has an account.
ACCOUNT_PREVENT_ENUMERATION = "strict"
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_CONFIRM_EMAIL_ON_GET = False
ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION = True
ACCOUNT_LOGOUT_ON_PASSWORD_CHANGE = False
ACCOUNT_SESSION_REMEMBER = True
# Changing email addresses asks for the password (or a code by email) unless the sign-in is a few minutes old at
# most, so that a borrowed session cannot take over the account. The API token does the same (ApiTokenView).
ACCOUNT_REAUTHENTICATION_REQUIRED = True
ACCOUNT_EMAIL_SUBJECT_PREFIX = "[Mampio] "
# Google and Apple verify addresses, so their login may sign in to the account with the same email, if that account
# confirmed it (accounts.email_ownership). An Apple "Hide My Email" relay address matches no account and
# so creates a new one.
SOCIALACCOUNT_EMAIL_AUTHENTICATION = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = True
# A first Google or Apple sign-in stops at the sign-up form, which asks for the age, before it creates an account.
SOCIALACCOUNT_AUTO_SIGNUP = False
# Passkeys are one more way to sign in, not a second factor (docs/adr/0011-passkeys.md): no TOTP, no recovery codes,
# no passkey sign-up. Adding one asks for the password again, or for a code sent by email when there is none.
MFA_SUPPORTED_TYPES = ["webauthn"]
MFA_PASSKEY_LOGIN_ENABLED = True
# The native app signs in through allauth's headless API (/_allauth/app/v1/); the web keeps allauth's pages, so
# only the app client is served. Each sign-in gets a device access token for the REST API. Without
# HEADLESS_FRONTEND_URLS, the links in emails sent during an app sign-up or password reset open the web pages
# (docs/adr/0012-native-app-sync-and-device-tokens.md).
HEADLESS_CLIENTS = ("app",)
HEADLESS_TOKEN_STRATEGY = "accounts.tokens.DeviceTokenStrategy"
DEFAULT_FROM_EMAIL = os.environ.get("DJANGO_DEFAULT_FROM_EMAIL", "Mampio <noreply@localhost>")
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"


def native_app_from_environment(variable: str) -> list[dict[str, object]]:
    """Return the provider app of the native iPhone app when the environment variable names its client ID.

    The app hands the provider's ID token to allauth's headless API, which accepts only tokens issued for this
    client ID. The app is hidden, so the web sign-in keeps using the web app.
    """
    client_id = os.environ.get(variable, "").strip()
    if not client_id:
        return []
    return [{"client_id": client_id, "secret": "", "key": "", "settings": {"hidden": True}}]


def google_provider_from_environment():
    """Configure Google sign-in when GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are set.

    GOOGLE_APP_CLIENT_ID, the iOS OAuth client ID, adds native sign-in from the app.
    """
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    if not client_id or not secret:
        return {}
    return {
        "google": {
            "APPS": [
                {"client_id": client_id, "secret": secret, "key": ""},
                *native_app_from_environment("GOOGLE_APP_CLIENT_ID"),
            ],
            "SCOPE": ["profile", "email"],
            "AUTH_PARAMS": {"prompt": "select_account"},
        }
    }


def apple_provider_from_environment() -> dict[str, dict[str, object]]:
    """Configure Apple sign-in when APPLE_CLIENT_ID, APPLE_KEY_ID, APPLE_TEAM_ID and APPLE_PRIVATE_KEY are set.

    APPLE_CLIENT_ID is the Services ID. APPLE_PRIVATE_KEY is the .p8 key; an env file holds it on one line
    with literal `\\n`, which become real line breaks here. APPLE_APP_CLIENT_ID, the app's bundle ID, adds
    native sign-in from the app.
    """
    client_id = os.environ.get("APPLE_CLIENT_ID", "").strip()
    key_id = os.environ.get("APPLE_KEY_ID", "").strip()
    team_id = os.environ.get("APPLE_TEAM_ID", "").strip()
    private_key = os.environ.get("APPLE_PRIVATE_KEY", "").replace("\\n", "\n").strip()
    if not (client_id and key_id and team_id and private_key):
        return {}
    return {
        "apple": {
            # allauth's Apple app: `secret` is the Key ID, `key` the Team ID.
            "APPS": [
                {
                    "client_id": client_id,
                    "secret": key_id,
                    "key": team_id,
                    "settings": {"certificate_key": private_key},
                },
                *native_app_from_environment("APPLE_APP_CLIENT_ID"),
            ],
            "SCOPE": ["name", "email"],
        }
    }


SOCIALACCOUNT_PROVIDERS = google_provider_from_environment() | apple_provider_from_environment()


def apple_app_id_from_environment() -> str:
    """Return the iPhone app's App ID (`<APPLE_TEAM_ID>.<APPLE_APP_CLIENT_ID>`), or "" when either is missing."""
    team_id = os.environ.get("APPLE_TEAM_ID", "").strip()
    bundle_id = os.environ.get("APPLE_APP_CLIENT_ID", "").strip()
    return f"{team_id}.{bundle_id}" if team_id and bundle_id else ""


# Named in /.well-known/apple-app-site-association, so the app may use the site's passkeys.
APPLE_APP_ID = apple_app_id_from_environment()

# Google AI Studio key for generated recipe pictures; empty hides the feature and the command refuses to run.
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
# Lock files that bound how many pictures and large reads the workers of one container process at a time
# (mampio.workload).
PICTURE_SLOTS_DIR = tempfile.gettempdir()
REST_FRAMEWORK = {
    # The DRF token as the standard `Authorization: Bearer <token>`; DRF's own `Token <token>` is not accepted.
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "mampio.authentication.BearerTokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PARSER_CLASSES": [
        "mampio.api.parsers.SafeJSONParser",
        "rest_framework.parsers.FormParser",
        "rest_framework.parsers.MultiPartParser",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    # One budget per user, shared by the API and the MCP server (mampio.api.throttling); anonymous requests
    # are limited per client IP. Counts live in the default cache (LocMemCache): per process, reset on restart.
    "DEFAULT_THROTTLE_CLASSES": [
        "mampio.api.throttling.BurstRateThrottle",
        "mampio.api.throttling.SustainedRateThrottle",
        "rest_framework.throttling.AnonRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "burst": "120/min", "sustained": "5000/day", "anon": "30/min",
        # Expensive work, counted by mampio.workload for the web UI, the API and MCP alike.
        "import": "30/hour", "picture": "100/hour", "shared_recipe": "60/min",
    },
    "NUM_PROXIES": TRUSTED_PROXY_COUNT,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}
SPECTACULAR_SETTINGS = {
    "TITLE": "Mampio API",
    "DESCRIPTION": "Private shopping lists and recipes for the authenticated user.",
    "VERSION": "0.8.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAuthenticated"],
    "SERVE_AUTHENTICATION": [
        "mampio.authentication.BearerTokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "SWAGGER_UI_SETTINGS": {"deepLinking": True, "persistAuthorization": True},
}


def postgres_database_from_environment():
    """Build the PostgreSQL DATABASES entry from POSTGRES_* environment variables."""
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["POSTGRES_DB"],
        "USER": os.environ["POSTGRES_USER"],
        "PASSWORD": os.environ["POSTGRES_PASSWORD"],
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 600,
        "CONN_HEALTH_CHECKS": True,
    }
