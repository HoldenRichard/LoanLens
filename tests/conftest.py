import base64
import hashlib
import json
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import dotenv
import jwt
import pytest
import requests
from fastapi.testclient import TestClient

HOST = "https://loanlens.invalid"
BASE_URL = "http://localhost:8000"


def _response(body, status=200):
    return SimpleNamespace(
        status_code=status, text=json.dumps(body), json=lambda: body, raise_for_status=lambda: None
    )


class FakeKinde:
    """Kinde's server, at the HTTP boundary. The real Kinde SDK talks to it.

    Like the real one, a code works once, only with the PKCE verifier of the
    login that asked for it, and the ID token carries that login's nonce.
    """

    def __init__(self):
        self.codes, self.users = {}, {}

    def sign_in(self, login_url, email, given_name="Test"):
        """What happens on Kinde's page. Returns the query Kinde sends back to /callback."""
        query = {k: v[0] for k, v in parse_qs(urlparse(login_url).query).items()}
        code = f"code-{len(self.codes)}-{email}"
        self.codes[code] = (query, {"sub": f"kp_{email}", "email": email, "given_name": given_name})
        return {"code": code, "state": query["state"]}

    def post(self, url, data=None, **kwargs):
        login, user = self.codes.pop(data["code"], (None, None))
        digest = hashlib.sha256(data.get("code_verifier", "").encode()).digest()
        challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        if login is None or challenge != login["code_challenge"]:
            return _response({"error": "invalid_grant"}, 400)
        token = jwt.encode({"iss": HOST, "sub": user["sub"]}, "k" * 32)
        self.users[token] = user
        claims = {
            "iss": HOST, "aud": [data["client_id"]], "exp": time.time() + 3600,
            "sub": user["sub"], "nonce": login["nonce"],
        }
        return _response({
            "access_token": token, "refresh_token": "refresh", "expires_in": 3600,
            "id_token": jwt.encode(claims, "k" * 32),
        })

    def get(self, url, headers=None, **kwargs):
        if "openid-configuration" in url:
            return _response({}, 404)
        return _response(self.users[headers["Authorization"].removeprefix("Bearer ")])


@pytest.fixture(scope="session")
def kinde():
    return FakeKinde()


@pytest.fixture(scope="session")
def backend(kinde, tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setattr(dotenv, "load_dotenv", lambda *a, **k: None)  # never read the real .env
    for name, value in {
        "KINDE_HOST": HOST, "KINDE_CLIENT_ID": "test-client", "KINDE_CLIENT_SECRET": "test-secret",
        "KINDE_REDIRECT_URI": f"{BASE_URL}/callback", "LOGOUT_REDIRECT_URL": f"{BASE_URL}/",
        "SESSION_SECRET": "test-session-secret",
    }.items():
        patch.setenv(name, value)
    patch.setattr(requests, "post", kinde.post)
    patch.setattr(requests, "get", kinde.get)
    patch.chdir(tmp_path_factory.mktemp("app"))  # the database path is relative

    import init_db
    init_db.init_db()
    import backend
    yield backend
    patch.undo()


@pytest.fixture
def browser(backend):
    """Each call is a separate visitor with their own cookies."""
    return lambda: TestClient(
        backend.app, base_url=BASE_URL, follow_redirects=False, raise_server_exceptions=False
    )


@pytest.fixture
def signed_in(browser, kinde):
    def sign_in(email):
        client = browser()
        back = kinde.sign_in(client.get("/login").headers["location"], email)
        assert client.get("/callback", params=back).headers.get("location") == "/"
        return client
    return sign_in
