"""
Django settings for job_hunter_web project.

For more information on this file, see
https://docs.djangoproject.com/en/stable/topics/settings/
"""

import os
from pathlib import Path

import django_stubs_ext
from django.core.exceptions import ImproperlyConfigured

from job_hunter_web.database import database_settings
from job_hunter_web.storage import storage_settings

# Let Django classes such as ModelAdmin take type arguments at runtime
# (e.g. ModelAdmin[Company]), as the type stubs expect.
django_stubs_ext.monkeypatch()

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent


# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/stable/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.environ.get(
    "DJANGO_SECRET_KEY",
    "django-insecure-hc(o&m72ka32qxcd3)wu%xb1amgj1982gp=vfph2%ep8mlk3k%",
)

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"

ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",")
    if host.strip()
]


# What this process serves:
#   web  the site, with the JSON API at /api/v1/ too (the default)
#   api  only the JSON API (api/urls.py), e.g. in a container of its own; no
#        pages, admin, sessions or CSRF, since API requests use bearer tokens
#   mcp  the MCP server for AI agents (mcp_server/asgi.py, run with uvicorn);
#        like `api`, it needs only the models, not pages or sessions
ROLE = os.environ.get("DJANGO_ROLE", "web")
if ROLE not in {"web", "api", "mcp"}:
    raise ImproperlyConfigured(
        f'DJANGO_ROLE must be "web", "api" or "mcp", not "{ROLE}".'
    )


# Application definition

API_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    # Serves the API docs' own scripts and styles (no CDN).
    "django.contrib.staticfiles",
    "ninja",
    "accounts",
    "tracker",
    "api",
]
WEB_APPS = [
    "django.contrib.admin",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django_tailwind_cli",
    *API_APPS,
]
INSTALLED_APPS = WEB_APPS if ROLE == "web" else API_APPS

API_MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "api.cors.PublicCorsMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.common.CommonMiddleware",
]
WEB_MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "api.cors.PublicCorsMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
MIDDLEWARE = WEB_MIDDLEWARE if ROLE == "web" else API_MIDDLEWARE

ROOT_URLCONF = "job_hunter_web.urls" if ROLE == "web" else "api.urls"

TEMPLATES: list[dict[str, object]] = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "tracker.nav.side_panel",
            ],
        },
    },
]

WSGI_APPLICATION = "job_hunter_web.wsgi.application"


# Database
# https://docs.djangoproject.com/en/stable/ref/settings/#databases

# SQLite by default; PostgreSQL when DJANGO_DATABASE_URL is set. See
# job_hunter_web/database.py.
DATABASES = database_settings(os.environ, BASE_DIR)


# Password validation
# https://docs.djangoproject.com/en/stable/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
    },
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# Authentication
# https://docs.djangoproject.com/en/stable/topics/auth/default/

# Users log in with their email address (accounts.models.User).
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "tracker:login"
LOGIN_REDIRECT_URL = "tracker:dashboard"
LOGOUT_REDIRECT_URL = "tracker:login"


# OAuth 2.0 for the MCP server (accounts/oauth.py, mcp_server/)
#
# The web app is the authorization server: OAUTH_ISSUER is its public origin,
# as clients reach it (no trailing slash). MCP_RESOURCE_URL is the MCP
# server's public URL, ending in its path (/mcp); tokens are issued for it.
OAUTH_ISSUER = os.environ.get("DJANGO_OAUTH_ISSUER", "http://localhost:8000").rstrip(
    "/"
)
# The JSON API's identifier as an OAuth resource (RFC 8707), which a registered
# app sends when it asks for access to it. Every container needs the same one.
API_RESOURCE_URL = os.environ.get(
    "DJANGO_API_RESOURCE_URL", f"{OAUTH_ISSUER}/api/v1"
).rstrip("/")
MCP_RESOURCE_URL = os.environ.get(
    "DJANGO_MCP_RESOURCE_URL", "http://localhost:8002/mcp"
).rstrip("/")
# Browser origins allowed to call the MCP server (e.g. a web-based MCP
# client), comma-separated. Requests from other origins are refused, which
# also guards against DNS rebinding; apps that aren't browsers send none.
MCP_ALLOWED_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in os.environ.get("DJANGO_MCP_ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]

# Rate limits for the public OAuth endpoints (accounts/rate_limits.py), as
# (requests, window in seconds): per client IP address, and in total. Each
# client normally refreshes about every 15 minutes, and registers once.
OAUTH_RATE_LIMITS = {
    "token": {"per_client": (30, 60)},
    "register": {"per_client": (10, 3600), "total": (100, 3600)},
}
# How many reverse proxies are in front of the app, each adding the address
# it got the request from to X-Forwarded-For. 0 (the default) uses the
# connection's own address; with a proxy, every client would otherwise share
# the proxy's address, and so one rate limit.
TRUSTED_PROXY_COUNT = int(os.environ.get("DJANGO_TRUSTED_PROXY_COUNT", "0"))

# Behind a reverse proxy that terminates HTTPS (e.g. a Kubernetes ingress),
# the app gets plain HTTP: trust the proxy's X-Forwarded-Proto to tell it the
# request was secure (or CSRF checks refuse the https Origin of form posts),
# and send cookies over HTTPS only. Set it only when such a proxy sets (and
# overwrites) that header: clients could send it themselves otherwise.
if os.environ.get("DJANGO_BEHIND_HTTPS_PROXY", "0") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

# Which hosts the login cookie is sent to. Unset: only the one the site is served
# from. A parent domain (e.g. home.example.com) also sends it to every host under
# that domain, so that another app there can use this login. Each of those hosts
# can then read the cookie, so choose the narrowest domain that covers both.
if cookie_domain := os.environ.get("DJANGO_SESSION_COOKIE_DOMAIN", "").strip():
    SESSION_COOKIE_DOMAIN = cookie_domain
    # Not the host-only cookie's name: a browser still holding that one would send
    # both under the same name.
    SESSION_COOKIE_NAME = "job_hunter_sso"


# Error reports (emails to ADMINS, error trackers) leave out API tokens, as
# well as the passwords and keys Django already hides.
DEFAULT_EXCEPTION_REPORTER_FILTER = (
    "accounts.error_reports.TokenSafeExceptionReporterFilter"
)


# Internationalization
# https://docs.djangoproject.com/en/stable/topics/i18n/

LANGUAGE_CODE = "en-us"

TIME_ZONE = "UTC"

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/stable/howto/static-files/

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# The site's own assets; the API serves only the docs' files from apps.
STATICFILES_DIRS = [BASE_DIR / "assets"] if ROLE == "web" else []

# Tailwind CSS (django-tailwind-cli)
# https://django-tailwind-cli.rtfd.io/
# `manage.py tailwind build` compiles tailwind/app.css (the theme and source)
# into assets/css/tailwind.css, which is generated and not committed.
TAILWIND_CLI_SRC_CSS = "tailwind/app.css"
TAILWIND_CLI_DIST_CSS = "css/tailwind.css"
TAILWIND_CLI_VERSION = "4.3.5"

# User-uploaded files
# https://docs.djangoproject.com/en/stable/topics/files/

MEDIA_URL = "uploads/"
MEDIA_ROOT = Path(os.environ.get("DJANGO_MEDIA_ROOT", BASE_DIR / "uploads"))
# On disk under MEDIA_ROOT, or in S3-compatible storage when DJANGO_S3_BUCKET is
# set. See job_hunter_web/storage.py.
STORAGES = storage_settings(os.environ)

# The largest request body (other than uploaded files) Django reads: 16 MiB,
# not the default 2.5 MB, so an API request recording an application can carry
# its resume and cover letter (two PDFs of up to 5 MB, base64 encoded). Kept
# equal to tracker.application_documents.MAX_MCP_REQUEST_BYTES (a test checks).
DATA_UPLOAD_MAX_MEMORY_SIZE = 16 * 1024 * 1024

# Default primary key field type
# https://docs.djangoproject.com/en/stable/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
