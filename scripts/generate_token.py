"""Generate a JWT token for a test user.

Usage:
    venv\\Scripts\\python scripts\\generate_token.py                    # default test user (admin)
    venv\\Scripts\\python scripts\\generate_token.py --user user1       # one of the 10 seeded users
    venv\\Scripts\\python scripts\\generate_token.py --user user9       # user9/user10 are seeded as 'minister'
    venv\\Scripts\\python scripts\\generate_token.py --minister         # legacy: original test user with role=minister
    venv\\Scripts\\python scripts\\generate_token.py --role foo         # legacy: original test user with arbitrary role

The token's `sub` claim is the UUID stored in the users table for that account.
The `role` claim drives RBAC for RAG document access:
  - "user"     → sees rag/public/ + their own rag/personal/
  - "minister" → also sees rag/minister/

The 10 seeded users (user1..user10) are defined in:
  scripts/migrations/2026-04-22_seed_test_users.sql
  backend/auth/test_users.py

For interactive testing prefer POST /auth/login over this script — that flow
mirrors what the frontend does and exercises the real login path.
"""

import argparse
import sys

sys.path.insert(0, "backend")

from dotenv import load_dotenv
load_dotenv()

import os
from jose import jwt

# In-code map of test users (lives in backend/auth/test_users.py).
from auth.test_users import TEST_USERS

# Roles assigned to the 10 seeded users by the migration. Keep in sync with
# scripts/migrations/2026-04-22_seed_test_users.sql.
SEEDED_ROLES = {
    "user1":  "user",     "user2":  "user",     "user3":  "user",     "user4":  "user",
    "user5":  "user",     "user6":  "user",     "user7":  "user",     "user8":  "user",
    "user9":  "minister", "user10": "minister",
}

LEGACY_USER_ID = "a0000000-0000-0000-0000-000000000001"

parser = argparse.ArgumentParser()
parser.add_argument("--user", help="Test username (user1..user10). When set, --role/--minister are ignored.")
parser.add_argument("--role", default="user", help="Role to embed in the JWT for the legacy test user.")
parser.add_argument("--minister", action="store_true", help="Shortcut: --role minister for the legacy test user.")
args = parser.parse_args()

if args.user:
    record = TEST_USERS.get(args.user.strip().lower())
    if record is None:
        sys.exit(f"Unknown test user '{args.user}'. Valid: {', '.join(sorted(TEST_USERS))}.")
    sub  = record.user_id
    role = SEEDED_ROLES.get(args.user.strip().lower(), "user")
    label = f"{args.user} (seeded)"
else:
    sub  = LEGACY_USER_ID
    role = "minister" if args.minister else args.role
    label = "legacy test user"

secret    = os.environ.get("JWT_SECRET_KEY", "dev-secret-change-in-production")
algorithm = os.environ.get("JWT_ALGORITHM", "HS256")

token = jwt.encode({"sub": sub, "role": role}, secret, algorithm=algorithm)

print("\n--- TEST JWT TOKEN ---")
print(f"user: {label}")
print(f"sub:  {sub}")
print(f"role: {role}")
print(token)
print("---------------------")
print("Paste into Swagger: Authorize -> Bearer <token>\n")
