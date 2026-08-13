# config.py

import os
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

CLIENT_ID = os.getenv("MS_CLIENT_ID", "")        # Azure app registration (native app)
TENANT_ID = os.getenv("MS_TENANT_ID", "common")  # "common" works for device flow with personal accounts
SCOPES = ["Calendars.ReadWrite"]                  # Needed permissions

USER_EMAIL    = os.getenv("USER_EMAIL", "")
USER_TIMEZONE = os.getenv("USER_TIMEZONE", "Asia/Amman")

# Known contacts — name → email mapping used for attendee resolution.
# Add entries here instead of editing contacts.json.
# arabic_aliases: list of Arabic spellings that map to this contact.
CONTACTS = [
    {"name": "Joud abdallah",  "email": "joud.personal1@gmail.com",  "arabic_aliases": ["جود", "جود عبدالله"]},
    {"name": "layan alhimsi",  "email": "layanhimsi@hotmail.com",    "arabic_aliases": ["ليان", "ليان الحمصي"]},
    #{‘name’: ‘mohammad’,  ‘email’: ‘mohammadjalkhatib@outlook.com’, ‘arabic_aliases’: [‘محمد’]}
]

