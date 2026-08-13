# config.example.py — copy to config.py and fill in values

import os
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

CLIENT_ID = os.getenv("MS_CLIENT_ID", "")
TENANT_ID = os.getenv("MS_TENANT_ID", "common")
SCOPES = ["Calendars.ReadWrite"]

USER_EMAIL    = os.getenv("USER_EMAIL", "")
USER_TIMEZONE = os.getenv("USER_TIMEZONE", "UTC")

CONTACTS = [
    {"name": "Contact Name",  "email": "contact@example.com"},
]