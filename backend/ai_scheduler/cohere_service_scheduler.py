"""cohere_service_scheduler.py
─────────────────────────────
External service adapters:
  • CohereLLM              — wraps the Cohere SDK chat API
  • GraphCalendarClient    — thin wrapper around Microsoft Graph Calendar API
  • _MockGraphClient       — fallback mock when msal is not installed
  • calendar_service, llm  — singleton instances imported by router.py
"""

import os
import datetime
import threading
import requests
from types import SimpleNamespace
from typing import Optional

import cohere

from ai_scheduler.config import CLIENT_ID, TENANT_ID

try:
    import msal
    _msal_available = True
except Exception:
    _msal_available = False

# ─── Calendar Auth Error ──────────────────────────────────────────────────────
class CalendarAuthRequiredError(Exception):
    """Raised when Microsoft Graph sign-in is needed but has not been completed yet.
    Carrying device-code details so callers can relay them to the user."""
    def __init__(self, user_code: str, verification_uri: str, message: str):
        self.user_code = user_code
        self.verification_uri = verification_uri
        self.message = message
        super().__init__(message)


# ─── Module-level auth state (written by background thread, read by tools/API) ─
_auth_state: dict = {
    "pending": False,       # True while device-flow thread is waiting for sign-in
    "user_code": None,
    "verification_uri": None,
    "message": None,
    "authenticated": False, # True once a token has been successfully cached
    "error": None,
}
_auth_state_lock = threading.Lock()


# ─── Timezone ────────────────────────────────────────────────────────────────
RIYADH_TZ = "Asia/Riyadh"
RIYADH_TZINFO = datetime.timezone(datetime.timedelta(hours=3))

# ─── Microsoft Graph ─────────────────────────────────────────────────────────
GRAPH_SCOPES = [
    "https://graph.microsoft.com/Calendars.ReadWrite",
    "https://graph.microsoft.com/User.Read",
]
GRAPH_BASE_URL = "https://graph.microsoft.com/v1.0"
MS_CLIENT_ID = os.getenv("MS_CLIENT_ID", CLIENT_ID)
MS_TENANT_ID = os.getenv("MS_TENANT_ID", TENANT_ID)

_AGENT_DIR = os.path.dirname(os.path.abspath(__file__))
MS_TOKEN_CACHE_FILE = os.path.join(
    os.environ.get("MS_TOKEN_CACHE_DIR", _AGENT_DIR),
    "ms_token_cache.json",
)


# ─── CohereLLM ───────────────────────────────────────────────────────────────
class CohereLLM:
    """Adapter wrapping Cohere's chat API to match the invoke(messages) interface."""

    def __init__(self, model: str = "command-a-03-2025", api_key: Optional[str] = None):
        self.model = model
        self.api_key = api_key or os.getenv("COHERE_API_KEY", "")
        if not self.api_key:
            raise RuntimeError("COHERE_API_KEY not set.")
        self._client = cohere.ClientV2(api_key=self.api_key, timeout=120)

    def invoke(self, messages: list):
        """Send messages (OpenAI-style role/content dicts) to Cohere and return object with .content."""
        response = self._client.chat(
            model=self.model,
            messages=messages,
        )
        text = response.message.content[0].text
        return SimpleNamespace(content=str(text))


# ─── Graph Auth ──────────────────────────────────────────────────────────────
def _format_graph_auth_error(result_or_text) -> str:
    """Return a user-actionable auth error for common Microsoft Graph/MSAL failures."""
    if isinstance(result_or_text, dict):
        msg = str(result_or_text.get("error_description") or result_or_text)
    else:
        msg = str(result_or_text)

    lower = msg.lower()
    if "aadsts70002" in lower and "marked as 'mobile'" in lower:
        return (
            "Microsoft Graph sign-in failed: your Azure app registration is not configured as a "
            "public/mobile client for device code flow (AADSTS70002). "
            "In Azure Portal, open App registrations -> your app -> Authentication, then enable "
            "\"Allow public client flows\" (or add a Mobile and desktop platform), save, and retry. "
            f"Original error: {msg}"
        )
    return msg


def _get_graph_token() -> str:
    """Acquire a Microsoft Graph access token.

    Silent refresh is attempted first (no blocking).
    If no cached token exists, a device-code flow is initiated and the flow
    URL/code are printed to the console — but the function immediately raises
    CalendarAuthRequiredError so the current request thread is freed and all
    other services remain unaffected.  A daemon thread waits for the user to
    complete sign-in in the background and writes the resulting token to the
    cache file.  Subsequent calls will find the token via silent refresh.
    """
    if not _msal_available:
        raise RuntimeError("msal package not installed. Run: pip install msal")

    # If a device-flow is already in progress, re-raise immediately with the
    # same code (user hasn't signed in yet).
    with _auth_state_lock:
        if _auth_state["pending"]:
            raise CalendarAuthRequiredError(
                _auth_state["user_code"],
                _auth_state["verification_uri"],
                _auth_state["message"],
            )

    cache = msal.SerializableTokenCache()
    if os.path.exists(MS_TOKEN_CACHE_FILE):
        try:
            with open(MS_TOKEN_CACHE_FILE, "r") as f:
                cache.deserialize(f.read())
        except Exception:
            pass

    app = msal.PublicClientApplication(
        MS_CLIENT_ID,
        authority=f"https://login.microsoftonline.com/{MS_TENANT_ID}",
        token_cache=cache,
    )

    # ── Try silent refresh first ─────────────────────────────────────────────
    accounts = app.get_accounts()
    if accounts:
        result = app.acquire_token_silent(GRAPH_SCOPES, account=accounts[0])
        if result and "access_token" in result:
            if cache.has_state_changed:
                try:
                    with open(MS_TOKEN_CACHE_FILE, "w") as f:
                        f.write(cache.serialize())
                except Exception:
                    pass
            with _auth_state_lock:
                _auth_state["authenticated"] = True
                _auth_state["pending"] = False
            return result["access_token"]

    # ── No cached token — start device-code flow ─────────────────────────────
    flow = app.initiate_device_flow(scopes=GRAPH_SCOPES)
    if "user_code" not in flow:
        details = _format_graph_auth_error(flow)
        raise RuntimeError(f"MSAL device flow error: {details}")

    user_code = flow["user_code"]
    verification_uri = flow.get("verification_uri", "https://login.microsoft.com/device")
    msg = flow["message"]

    print(f"\n{'=' * 60}")
    print("ACTION REQUIRED — Sign in to Microsoft:")
    print(msg)
    print(f"{'=' * 60}\n")

    with _auth_state_lock:
        _auth_state["pending"] = True
        _auth_state["user_code"] = user_code
        _auth_state["verification_uri"] = verification_uri
        _auth_state["message"] = msg
        _auth_state["authenticated"] = False
        _auth_state["error"] = None

    def _background_auth(_app, _flow, _cache):
        """Daemon thread: waits for device-code sign-in then caches the token."""
        result = _app.acquire_token_by_device_flow(_flow)
        if _cache.has_state_changed:
            try:
                with open(MS_TOKEN_CACHE_FILE, "w") as f:
                    f.write(_cache.serialize())
            except Exception:
                pass
        with _auth_state_lock:
            if "access_token" in result:
                _auth_state["authenticated"] = True
                _auth_state["error"] = None
            else:
                _auth_state["error"] = _format_graph_auth_error(result)
            _auth_state["pending"] = False

    t = threading.Thread(target=_background_auth, args=(app, flow, cache), daemon=True)
    t.start()

    # Raise immediately — does NOT block the request thread.
    raise CalendarAuthRequiredError(user_code, verification_uri, msg)


# ─── Calendar Clients ────────────────────────────────────────────────────────
class GraphCalendarClient:
    """Thin wrapper around Microsoft Graph Calendar API."""

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {_get_graph_token()}",
            "Content-Type": "application/json",
        }

    @staticmethod
    def _to_utc_z(s: str) -> str:
        """Normalize any ISO-8601 datetime string to a UTC Z string for the Graph API."""
        try:
            s2 = s.replace('Z', '+00:00')
            dt = datetime.datetime.fromisoformat(s2)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            return s

    def list_events(self, timeMin: str, timeMax: str, maxResults: int = 100, q: str = None) -> list:
        headers = self._headers()

        utc_min = self._to_utc_z(timeMin)
        utc_max = self._to_utc_z(timeMax)
        print(f"  [Graph] Querying events from {utc_min} to {utc_max}")

        params = {
            "$top": min(maxResults, 999),
            "$select": "id,subject,body,start,end,attendees,isAllDay,onlineMeeting,webLink,location",
            "startDateTime": utc_min,
            "endDateTime": utc_max,
        }
        resp = requests.get(
            f"{GRAPH_BASE_URL}/me/calendarView",
            headers=headers,
            params=params,
            timeout=20,
        )
        if not resp.ok:
            print(f"  [Graph] calendarView error {resp.status_code}: {resp.text[:200]}")
            resp.raise_for_status()

        events = resp.json().get("value", [])
        print(f"  [Graph] Default calendar: {len(events)} event(s)")

        if q:
            q_lower = q.lower()
            events = [
                e for e in events
                if q_lower in e.get("subject", "").lower()
                or q_lower in (e.get("body", {}).get("content", "") if isinstance(e.get("body"), dict) else "").lower()
                or any(
                    q_lower in att.get("emailAddress", {}).get("name", "").lower()
                    or q_lower in att.get("emailAddress", {}).get("address", "").lower()
                    for att in e.get("attendees", [])
                )
            ]
        return events[:maxResults]

    def get_event(self, event_id: str) -> dict:
        resp = requests.get(
            f"{GRAPH_BASE_URL}/me/events/{event_id}",
            headers=self._headers(),
            timeout=20,
        )
        resp.raise_for_status()
        return resp.json()

    def create_event(self, body: dict) -> dict:
        resp = requests.post(
            f"{GRAPH_BASE_URL}/me/events",
            headers=self._headers(),
            json=body,
            timeout=20,
        )
        if not resp.ok:
            print(f"  [Graph] create_event error {resp.status_code}: {resp.text[:300]}")
        resp.raise_for_status()
        return resp.json()

    def update_event(self, event_id: str, patch_body: dict) -> dict:
        resp = requests.patch(
            f"{GRAPH_BASE_URL}/me/events/{event_id}",
            headers=self._headers(),
            json=patch_body,
            timeout=20,
        )
        resp.raise_for_status()
        return resp.json()

    def delete_event(self, event_id: str) -> None:
        resp = requests.delete(
            f"{GRAPH_BASE_URL}/me/events/{event_id}",
            headers=self._headers(),
            timeout=20,
        )
        resp.raise_for_status()


class _MockGraphClient:
    """Fallback mock when msal is not installed — mimics Graph API response shapes."""

    def list_events(self, timeMin=None, timeMax=None, maxResults=100, q=None):
        today = datetime.datetime.now(RIYADH_TZINFO).date()
        items = [
            {
                "id": "mock-evt-standup",
                "subject": "Team Standup",
                "isAllDay": False,
                "body": {"contentType": "Text", "content": ""},
                "start": {"dateTime": datetime.datetime.combine(today, datetime.time(9, 0), tzinfo=RIYADH_TZINFO).isoformat(), "timeZone": RIYADH_TZ},
                "end":   {"dateTime": datetime.datetime.combine(today, datetime.time(9, 30), tzinfo=RIYADH_TZINFO).isoformat(), "timeZone": RIYADH_TZ},
                "attendees": [],
                "webLink": "https://outlook.mock/event/standup",
            },
            {
                "id": "mock-evt-1on1",
                "subject": "1-on-1 with Manager",
                "isAllDay": False,
                "body": {"contentType": "Text", "content": ""},
                "start": {"dateTime": datetime.datetime.combine(today, datetime.time(10, 0), tzinfo=RIYADH_TZINFO).isoformat(), "timeZone": RIYADH_TZ},
                "end":   {"dateTime": datetime.datetime.combine(today, datetime.time(11, 0), tzinfo=RIYADH_TZINFO).isoformat(), "timeZone": RIYADH_TZ},
                "attendees": [],
                "webLink": "https://outlook.mock/event/1on1",
            },
            {
                "id": "mock-evt-review",
                "subject": "Project Review",
                "isAllDay": False,
                "body": {"contentType": "Text", "content": ""},
                "start": {"dateTime": datetime.datetime.combine(today, datetime.time(12, 0), tzinfo=RIYADH_TZINFO).isoformat(), "timeZone": RIYADH_TZ},
                "end":   {"dateTime": datetime.datetime.combine(today, datetime.time(13, 0), tzinfo=RIYADH_TZINFO).isoformat(), "timeZone": RIYADH_TZ},
                "attendees": [],
                "webLink": "https://outlook.mock/event/review",
            },
            {
                "id": "mock-evt-lunch",
                "subject": "Lunch Break",
                "isAllDay": False,
                "body": {"contentType": "Text", "content": ""},
                "start": {"dateTime": datetime.datetime.combine(today, datetime.time(13, 0), tzinfo=RIYADH_TZINFO).isoformat(), "timeZone": RIYADH_TZ},
                "end":   {"dateTime": datetime.datetime.combine(today, datetime.time(14, 0), tzinfo=RIYADH_TZINFO).isoformat(), "timeZone": RIYADH_TZ},
                "attendees": [],
                "webLink": "https://outlook.mock/event/lunch",
            },
        ]
        if q:
            items = [e for e in items if q.lower() in e.get("subject", "").lower()]
        return items[:maxResults]

    def get_event(self, event_id):
        return {
            "id": event_id,
            "subject": "mock event",
            "body": {"contentType": "Text", "content": ""},
            "isAllDay": False,
            "start": {"dateTime": datetime.datetime.now(RIYADH_TZINFO).replace(hour=10, minute=0).isoformat(), "timeZone": RIYADH_TZ},
            "end": {"dateTime": datetime.datetime.now(RIYADH_TZINFO).replace(hour=11, minute=0).isoformat(), "timeZone": RIYADH_TZ},
            "attendees": [],
        }

    def create_event(self, body):
        import uuid
        return {
            "id": f"local-{uuid.uuid4()}",
            "subject": body.get("subject", ""),
            "webLink": "https://outlook.mock/event/123",
            "start": body.get("start", {}),
            "end": body.get("end", {}),
        }

    def update_event(self, event_id, patch_body):
        return {
            "id": event_id,
            "subject": patch_body.get("subject", "updated"),
            "webLink": "https://outlook.mock/event/updated",
            "start": patch_body.get("start", {}),
            "end": patch_body.get("end", {}),
        }

    def delete_event(self, event_id):
        pass


# ─── Singleton instances (imported by router.py) ─────────────────────────────
if _msal_available and MS_CLIENT_ID and MS_CLIENT_ID != "YOUR_AZURE_APP_CLIENT_ID":
    calendar_service = GraphCalendarClient()
    print("[ai_scheduler] Outlook Calendar (Microsoft Graph) client ready — sign-in will be prompted on first API call.")
else:
    calendar_service = _MockGraphClient()
    print("[ai_scheduler] Running with mock calendar service (msal not installed or MS_CLIENT_ID not set).")

# True when no real Microsoft Graph credentials are available.
# All calendar tools check this flag and return a clear error message
# instead of silently operating on fake data.
IS_MOCK_CALENDAR: bool = isinstance(calendar_service, _MockGraphClient)

class _LazyCohereLLM:
    """Defers CohereLLM construction (and its COHERE_API_KEY check) until the
    first attribute access. Importing this module no longer raises when the key
    is missing, so a missing/invalid key degrades only the scheduler's AI
    features instead of crashing the entire FastAPI app at startup. The error
    then surfaces per-request, where the API layer turns it into a clean
    'service unavailable' message."""

    def __init__(self, **kwargs):
        self._kwargs = kwargs
        self._impl: Optional[CohereLLM] = None

    def _get(self) -> CohereLLM:
        if self._impl is None:
            self._impl = CohereLLM(**self._kwargs)
        return self._impl

    def __getattr__(self, name):
        # Only reached for attrs not set in __init__ (e.g. .invoke), so the
        # real client is built lazily on first use without recursion.
        return getattr(self._get(), name)


llm = _LazyCohereLLM(
    model=os.getenv("COHERE_SCHEDULER_MODEL", "command-a-03-2025"),
    api_key=os.getenv("COHERE_API_KEY", ""),
)
