"""Settings for CI/CD test environment - Standalone configuration"""
import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent

SECRET_KEY = 'django-insecure-test-key-for-ci-only'
AUTH_THROTTLE_RATE = '100000/min'  # effectively off, tests share one cache and one IP
DEBUG = True
ALLOWED_HOSTS = ['*']

# Database - SQLite in memory per test veloci
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': ':memory:',
    }
}

# Installed apps
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    'rest_framework_simplejwt',
    "users",
    "profiles",
    "treasury",
    "events",
    "content",
    'rest_framework_simplejwt.token_blacklist',
    'csp',
    'oidc_provider',
]

# Middleware
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "backend.middleware.project_identity.ProjectIdentityMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    'corsheaders.middleware.CorsMiddleware',
    'csp.middleware.CSPMiddleware'
]

AUTHENTICATION_BACKENDS = [
    'django.contrib.auth.backends.ModelBackend',
]

ROOT_URLCONF = "backend.urls"

# Templates
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "backend.wsgi.application"

# Disable password validation for faster test execution
AUTH_PASSWORD_VALIDATORS = []

# Internationalization
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = "/static/"
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "users.User"

# REST Framework
REST_FRAMEWORK = {
    'NUM_PROXIES': 1,
    'EXCEPTION_HANDLER': 'utils.exceptions.api_exception_handler',
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    'DEFAULT_PARSER_CLASSES': (
        'rest_framework.parsers.JSONParser',
        'rest_framework.parsers.FormParser',
        'rest_framework.parsers.MultiPartParser',
    ),
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 10,
}

# JWT settings - dummy values for tests
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=30),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=1),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'CHECK_REVOKE_TOKEN': True,
    'ALGORITHM': 'HS256',
    'SIGNING_KEY': 'test-jwt-signing-key',
    'USER_ID_FIELD': 'profile',
    'USER_ID_CLAIM': 'user_id',
}

# CORS - permissive for tests
CORS_ALLOWED_ORIGINS = ['http://localhost:3000']
CORS_ALLOW_CREDENTIALS = True

# Email - console backend for tests
EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'

# Dummy values for external services
GOOGLE_DRIVE_FOLDER_ID = 'dummy'
GOOGLE_SERVICE_ACCOUNT_FILE = BASE_DIR / 'dummy.json'
SUMUP_CLIENT_ID = 'dummy'
SUMUP_CLIENT_SECRET = 'dummy'
SUMUP_API_KEY = 'dummy'
SUMUP_WEBHOOK_SECRET = 'dummy'
SUMUP_PAY_TO_EMAIL = 'dummy@test.com'
SUMUP_MERCHANT_CODE = 'dummy'
SUMUP_ENVIRONMENT = 'sandbox'
SUMUP_API_BASE_URL = 'https://api.sumup.com'

SCHEME_HOST = 'http://localhost:3000'
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False

# Speed up password hashing in tests
PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.MD5PasswordHasher',
]

# Disable migrations - create tables directly from models
class DisableMigrations:
    def __contains__(self, item):
        return True
    def __getitem__(self, item):
        return None

MIGRATION_MODULES = DisableMigrations()
