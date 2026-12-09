"""
WSGI config for job_hunter_web project.

It exposes the WSGI callable as a module-level variable named ``application``.
"""

import os

from django.core.wsgi import get_wsgi_application

_ = os.environ.setdefault("DJANGO_SETTINGS_MODULE", "job_hunter_web.settings")

application = get_wsgi_application()
