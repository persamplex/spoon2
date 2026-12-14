"""Short-lived admin sessions. The panel password stays on the server."""

from http.cookies import CookieError, SimpleCookie
from secrets import token_urlsafe
from time import monotonic

COOKIE = "spoon2_panel_session"
SESSION_SECONDS = 8 * 60 * 60
MAX_SESSIONS = 128
COOKIE_FLAGS = "Path=/spoon2/; HttpOnly; Secure; SameSite=Strict"


class PanelSessions:
    def __init__(self):
        self.tokens = {}

    def start(self):
        now = monotonic()
        self.tokens = {token: expiry for token, expiry in self.tokens.items() if expiry > now}
        if len(self.tokens) >= MAX_SESSIONS:
            self.tokens.pop(next(iter(self.tokens)))
        token = token_urlsafe(32)
        self.tokens[token] = now + SESSION_SECONDS
        return f"{COOKIE}={token}; Max-Age={SESSION_SECONDS}; {COOKIE_FLAGS}"

    @staticmethod
    def read(headers):
        cookie = SimpleCookie()
        try:
            for header in headers.get_all("Cookie"):
                cookie.load(header)
        except CookieError:
            return ""
        return cookie[COOKIE].value if COOKIE in cookie else ""

    def active(self, headers):
        return self.tokens.get(self.read(headers), 0) > monotonic()

    def end(self, headers):
        self.tokens.pop(self.read(headers), None)
        return f"{COOKIE}=; Max-Age=0; {COOKIE_FLAGS}"
