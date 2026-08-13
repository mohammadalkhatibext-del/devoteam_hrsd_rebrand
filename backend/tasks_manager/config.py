# config.py

import os
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

USER_TIMEZONE = os.getenv("USER_TIMEZONE", "Asia/Amman")
