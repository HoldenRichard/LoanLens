import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

LOAN = {
    "loan_name": "Stafford", "min_payment": 50, "loan_type": "student", "late_fee": 0,
    "p_amount": 1000, "ir": 5, "it": "fixed", "term_length": 120, "amount_payed": 100,
}


def dashboard(client):
    response = client.get("/")
    assert response.status_code == 200
    return response.text


def form_id(page, field):
    return re.search(rf'name="{field}" value="(\d+)"', page).group(1)


# ----- signing in -----

def test_login_reaches_your_own_dashboard(signed_in):
    assert "Logged in as ann@example.com" in dashboard(signed_in("ann@example.com"))


def test_signing_up_works_like_logging_in(browser, kinde):
    client = browser()
    back = kinde.sign_in(client.get("/register").headers["location"], "new@example.com")
    client.get("/callback", params=back)
    assert "Logged in as new@example.com" in dashboard(client)


def test_two_people_can_log_in_at_the_same_time(browser, kinde):
    ann, bob = browser(), browser()
    ann_back = kinde.sign_in(ann.get("/login").headers["location"], "ann@example.com")
    bob_back = kinde.sign_in(bob.get("/login").headers["location"], "bob@example.com")
    ann.get("/callback", params=ann_back)
    bob.get("/callback", params=bob_back)
    assert "Logged in as ann@example.com" in dashboard(ann)
    assert "Logged in as bob@example.com" in dashboard(bob)


def test_someone_elses_login_link_does_not_sign_you_in(browser, kinde):
    attacker, victim = browser(), browser()
    victim.get("/login")
    back = kinde.sign_in(attacker.get("/login").headers["location"], "attacker@example.com")
    assert victim.get("/callback", params=back).status_code == 400
    assert victim.get("/").headers["location"] == "/login"


def test_callback_needs_the_state_from_this_login(browser, kinde):
    client = browser()
    back = kinde.sign_in(client.get("/login").headers["location"], "ann@example.com")
    assert client.get("/callback", params={"code": back["code"]}).status_code == 400

    client.get("/login")
    for state in ("wrong", "é"):
        assert client.get("/callback", params={"code": back["code"], "state": state}).status_code == 400
    assert client.get("/").headers["location"] == "/login"


def test_a_bad_callback_does_not_cancel_your_login(browser, kinde):
    # For example a second login tab, or a link someone else sent.
    client = browser()
    back = kinde.sign_in(client.get("/login").headers["location"], "ann@example.com")
    client.get("/callback", params={"code": "x", "state": "wrong"})
    client.get("/callback", params=back)
    assert "Logged in as ann@example.com" in dashboard(client)


def test_callback_link_works_only_once(browser, kinde):
    client = browser()
    back = kinde.sign_in(client.get("/login").headers["location"], "ann@example.com")
    assert client.get("/callback", params=back).status_code == 302
    assert client.get("/callback", params=back).status_code == 400


def test_accounts_without_an_email_are_refused(browser, kinde):
    # Users are matched by email, so two blank ones would share one account.
    client = browser()
    back = kinde.sign_in(client.get("/login").headers["location"], "")
    assert client.get("/callback", params=back).status_code == 400
    assert client.get("/").headers["location"] == "/login"


def test_logout_signs_you_out(signed_in):
    client = signed_in("ann@example.com")
    assert client.get("/logout").headers["location"].startswith("https://loanlens.invalid/logout?")
    assert client.get("/").headers["location"] == "/login"


def start_app(tmp_path, then="", **settings):
    """Import the app in a new process, because it reads its settings on import."""
    env = {
        **os.environ, "PYTHONPATH": str(Path(__file__).parent.parent), "SESSION_SECRET": "test-session-secret",
        "KINDE_HOST": "https://loanlens.invalid", "KINDE_CLIENT_ID": "x", "KINDE_CLIENT_SECRET": "x", **settings,
    }
    code = f"import dotenv; dotenv.load_dotenv = lambda *a, **k: None; import backend; {then}"
    return subprocess.run([sys.executable, "-c", code], env=env, cwd=tmp_path, capture_output=True, text=True)


# The last two were published in earlier versions of this repo.
@pytest.mark.parametrize("secret", ["", "change-me", "dev-secret-change-me"])
def test_app_will_not_start_without_its_own_session_secret(tmp_path, secret):
    result = start_app(tmp_path, SESSION_SECRET=secret)
    assert result.returncode != 0
    assert "SESSION_SECRET" in result.stderr


@pytest.mark.parametrize("site, secure", [("https://loans.example.com", True), ("http://localhost:8000", False)])
def test_login_cookie_is_https_only_on_a_real_site(tmp_path, site, secure):
    show_cookie = (
        "from fastapi.testclient import TestClient; "
        "print(TestClient(backend.app).get('/login', follow_redirects=False).headers['set-cookie'])"
    )
    result = start_app(tmp_path, then=show_cookie, KINDE_REDIRECT_URI=f"{site}/callback")
    assert "session=" in result.stdout
    assert ("secure" in result.stdout.lower()) == secure


# ----- each user's data -----

def test_you_can_pay_your_own_loan_but_not_someone_elses(signed_in):
    owner, other = signed_in("owner@example.com"), signed_in("other@example.com")
    owner.post("/loan_create", data=LOAN)
    loan_id = form_id(dashboard(owner), "loan_id")

    other.post("/loan_contribute", data={"loan_id": loan_id, "payment_amount": 500})
    assert "Paid: $100 " in dashboard(owner)

    owner.post("/loan_contribute", data={"loan_id": loan_id, "payment_amount": 25})
    assert "Paid: $125 " in dashboard(owner)


def test_you_can_delete_your_own_goal_but_not_someone_elses(signed_in, browser):
    owner, other = signed_in("goals@example.com"), signed_in("other@example.com")
    owner.post("/goal_create", data={"goal": "Pay off Stafford", "duration": 30})
    goal = {"goal_id": form_id(dashboard(owner), "goal_id")}

    assert browser().post("/goal_delete", data=goal).headers["location"] == "/login"
    other.post("/goal_delete", data=goal)
    assert "Pay off Stafford" in dashboard(owner)

    owner.post("/goal_delete", data=goal)
    assert "Pay off Stafford" not in dashboard(owner)


def test_what_people_type_is_shown_as_text(signed_in):
    client = signed_in("text@example.com")
    client.post("/goal_create", data={"goal": "<script>alert(1)</script>", "duration": 30})
    client.post("/loan_create", data={**LOAN, "loan_name": r"$\x$ <b>bold</b>"})
    page = dashboard(client)
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page and "<script>" not in page
    assert "&lt;b&gt;bold&lt;/b&gt;" in page
