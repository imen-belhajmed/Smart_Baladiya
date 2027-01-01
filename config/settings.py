import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.getenv('SECRET_KEY', 'cle-de-dev-non-secrete')
DEBUG = os.getenv('DEBUG', 'True') == 'True'
ALLOWED_HOSTS = ['localhost', '127.0.0.1']

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # ===== Socle commun =====
    'accounts',
    # ===== Modules (chaque membre décommente SA ligne) =====
    'demandes', # Module 1
    'marches',   # Module 2 - Molka
    'incidents', # Module 3 - Zaineb
    'Forum_Events', # Module 4 - Nour
    'actualites',# Module 5 - Ribel
    'agent_collect', # Module 6 - Mahmoud (Ressources & Collecte des Déchets)
    'pilotage',  # Partie commune du groupe (carte, tableau de bord, priorités, prévisions)
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'actualites.context_processors.alerte_urgente_contexte',
                'marches.context_processors.notifications_admin',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'fr'
TIME_ZONE = 'Africa/Tunis'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
STATICFILES_DIRS = [BASE_DIR / 'static']

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ===== Authentification =====
AUTH_USER_MODEL = 'accounts.User'
AUTHENTICATION_BACKENDS = ['accounts.backends.ForumAccountLockBackend']
LOGIN_URL = 'accounts:login'
LOGIN_REDIRECT_URL = 'accounts:dashboard'
LOGOUT_REDIRECT_URL = 'home'

# ===== Fichiers médias (uploads) =====
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'


GROQ_API_KEY = os.getenv('GROQ_API_KEY', '')
GROQ_MODERATION_MODEL = os.getenv(
    'GROQ_MODERATION_MODEL',
    'qwen/qwen3.8-27b',
)
GROQ_VISION_MODEL = os.getenv(
    'GROQ_VISION_MODEL',
    'qwen/qwen3.8-27b',
)
FORUM_AI_MODERATION_ENABLED = os.getenv(
    'FORUM_AI_MODERATION_ENABLED',
    'False',
).lower() in {'1', 'true', 'yes'}
FORUM_AI_MODERATION_MIN_CONFIDENCE = int(
    os.getenv('FORUM_AI_MODERATION_MIN_CONFIDENCE', '70')
)
