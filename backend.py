from fastapi import FastAPI, Request, Depends, HTTPException, status, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from database import db
import uvicorn
import os
import secrets
from pathlib import Path
from dotenv import load_dotenv
from kinde_sdk.auth.enums import IssuerRouteTypes
from kinde_sdk.auth.oauth import OAuth
from kinde_sdk.core.helpers import generate_random_string
from kinde_sdk.core.storage.storage_manager import StorageManager
import checklist as checklist_module
#matplotlib for graph
import matplotlib
matplotlib.use('Agg') # must be non interactive backend 
matplotlib.rcParams['text.parse_math'] = False  # a $ in a loan name is just a $
import matplotlib.pyplot as plt
import io, base64
import loan_list as loan_list_module
from typing import Optional

BASE_DIR = Path(__file__).parent
ENV_PATH = BASE_DIR / ".env"
load_dotenv(dotenv_path=ENV_PATH, override=True)

# Signs the login cookie. A public value, like the old defaults, would let anyone forge one.
SESSION_SECRET = os.getenv("SESSION_SECRET")
if not SESSION_SECRET or SESSION_SECRET.endswith("change-me"):
    raise RuntimeError("SESSION_SECRET is not set to a value of your own. See .env.example.")

app = FastAPI()

app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    same_site="lax",
    https_only=os.getenv("KINDE_REDIRECT_URI", "").startswith("https://"),
)

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")
templates.env.autoescape = True  # the default only covers .html files, not .jinja

oauth = OAuth(
    client_id=os.getenv("KINDE_CLIENT_ID"),
    client_secret=os.getenv("KINDE_CLIENT_SECRET"),
    host=os.getenv("KINDE_HOST"),
    redirect_uri=os.getenv("KINDE_REDIRECT_URI"),
)

def get_current_user(request: Request):
    user = request.session.get("kinde_user")
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user

# Holden's function for creating matplotlib bar graph
# used https://matplotlib.org as a resource
def generate_loan_chart(loans):
    if not loans:
        return None

    names = [loan[2] for loan in loans]          # loan_name
    principals = [loan[6] for loan in loans]     # p_amount
    amount_payed = [loan[10] for loan in loans]  # amount_payed

    fig, ax = plt.subplots(figsize=(8, max(3.5, len(names) * 0.5)))
    fig.patch.set_facecolor('none')
    ax.set_facecolor('none')

    x = range(len(names))
    bar_height = 0.35
    bars1 = ax.barh([i - bar_height/2 for i in x], principals, bar_height, label='Principal', color='#667eea', edgecolor=(1,1,1,0.3), linewidth=0.8)
    bars2 = ax.barh([i + bar_height/2 for i in x], amount_payed, bar_height, label='Amount Payed', color='#27ae60', edgecolor=(1,1,1,0.3), linewidth=0.8)

    ax.set_yticks(x)
    ax.set_yticklabels(names, fontsize=10)
    ax.set_xlabel('Amount ($)', fontsize=11, color='#333')
    ax.set_title('Loan Payoff Progress', fontsize=14, fontweight=600, color='#333', pad=12)
    ax.legend(loc='lower right', framealpha=0.95, fontsize=9)
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.grid(axis='x', alpha=0.3, linestyle='--')
    plt.tight_layout()

    buf = io.BytesIO()
    plt.savefig(buf, format='png', transparent=True, dpi=120, bbox_inches='tight')
    plt.close(fig)
    buf.seek(0)
    return base64.b64encode(buf.read()).decode('utf-8')

async def start_login(request: Request, route_type: IssuerRouteTypes):
    # The Kinde SDK remembers one pending login for the whole server, so keep
    # this browser's state, nonce and PKCE verifier in its own session.
    auth = await oauth.generate_auth_url(route_type=route_type)
    request.session["pending_login"] = {key: auth[key] for key in ("state", "nonce", "code_verifier")}
    return RedirectResponse(url=auth["url"], status_code=302)

@app.get("/login")
async def login(request: Request):
    return await start_login(request, IssuerRouteTypes.LOGIN)

@app.get("/register")
async def register(request: Request):
    return await start_login(request, IssuerRouteTypes.REGISTER)

@app.get("/callback")
async def callback(request: Request, code: str, state: str = ""):
    # Only finish a login that this browser started, and only once.
    pending = request.session.get("pending_login")
    if not pending or not secrets.compare_digest(state.encode(), pending["state"].encode()):
        raise HTTPException(status_code=400, detail="This login link is invalid or expired. Go to /login to try again.")
    del request.session["pending_login"]

    # Give them back to the SDK, which reads all three before it first awaits,
    # so another visitor's login can't slip in between.
    for key, value in pending.items():
        StorageManager().setItems(f"user:{key}", {"value": value})

    user_id = generate_random_string(16)
    result = await oauth.handle_redirect(code=code, user_id=user_id, state=state)

    user = result.get("user", {})
    email = user.get("email")
    if not email:
        # Users are matched by email, so blank ones would all share one account.
        raise HTTPException(status_code=400, detail="LoanLens needs an email address on your account.")
    user["_kinde_user_id"] = user_id

    # Sync Kinde user into your DB
    name = f"{user.get('given_name', '')} {user.get('family_name', '')}".strip()
    db_user_id = db.insert_user(name, email, None)
    if db_user_id is None:
        # Returning user: get their existing db user_id by email
        db_user_id = db.get_user_id_by_email(email)
    user["db_user_id"] = db_user_id

    request.session["kinde_user"] = user
    return RedirectResponse(url="/", status_code=302)

@app.get("/logout")
async def logout(request: Request):
    user = request.session.get("kinde_user")
    user_id = user.get("_kinde_user_id") if user else None
    request.session.clear()
    logout_url = await oauth.logout(
        user_id=user_id,
        logout_options={"post_logout_redirect_uri": os.getenv("LOGOUT_REDIRECT_URL")}
    )
    # Override the SDK-generated URL and force the correct param name
    from urllib.parse import urlencode
    params = {
        "client_id": os.getenv("KINDE_CLIENT_ID"),
        "post_logout_redirect_uri": os.getenv("LOGOUT_REDIRECT_URL")
    }
    logout_url = f"{os.getenv('KINDE_HOST')}/logout?{urlencode(params)}"
    return RedirectResponse(url=logout_url, status_code=302)
# ----- goal modifications -----
@app.post("/goal_create")
async def goal_create(
    request: Request, 
    goal: str = Form(...),
    duration: int = Form(...),
    status: Optional[str] = Form(None)
    ): 
    current_user = request.session.get("kinde_user")
    if not current_user:
        return RedirectResponse(url="/login", status_code=302)
    db_user_id = current_user.get("db_user_id")
    if db_user_id is None and current_user.get("email"):
        db_user_id = db.get_user_id_by_email(current_user["email"])
        current_user["db_user_id"] = db_user_id
        request.session["kinde_user"] = current_user
    status_flag = 1 if status == 'yes' else 0
    db.add_goal(db_user_id, status_flag, goal, duration)
    return RedirectResponse(url="/", status_code=302)

@app.post("/goal_status")
async def toggle_goal_status(
    request: Request, 
    goal_id: int = Form(...),
    current_status: int = Form(...)
):
    current_user = request.session.get("kinde_user")
    if not current_user:
        return RedirectResponse(url="/login", status_code=302)

    db_user_id = current_user.get("db_user_id")
    if db_user_id is None and current_user.get("email"):
        db_user_id = db.get_user_id_by_email(current_user["email"])
        current_user["db_user_id"] = db_user_id
        request.session["kinde_user"] = current_user

    # Flip the status: 0 becomes 1, anything else (like 1) becomes 0
    new_status = 1 if current_status == 0 else 0
    db.update_goal_status(goal_id, new_status, db_user_id)
    return RedirectResponse(url="/", status_code=302)

@app.post("/goal_delete")
async def goal_delete(
    request: Request,
    goal_id: str = Form(...)
):
    current_user = request.session.get("kinde_user")
    if not current_user:
        return RedirectResponse(url="/login", status_code=302)

    db.goal_delete(goal_id, current_user.get("db_user_id"))
    return RedirectResponse(url="/", status_code=302)

# ------ loan modifications ------
@app.post("/loan_create")
async def loan_create(
    request: Request,
    loan_name: str = Form(...),
    min_payment: float = Form(...),
    loan_type: str = Form(...),
    late_fee: float = Form(...),
    p_amount: float = Form(...),
    ir: float = Form(...),
    it: str = Form(...),
    term_length: int = Form(...),
    amount_payed: float = Form(0.0)
):
    current_user = request.session.get("kinde_user")
    if not current_user:
        return RedirectResponse(url="/login", status_code=302)
    
    db_user_id = current_user.get("db_user_id")
    db.create_loan(db_user_id, loan_name, min_payment, loan_type, late_fee, p_amount, ir, it, term_length, amount_payed)
    return RedirectResponse(url="/", status_code=302)

@app.post("/loan_contribute")
async def loan_contribute(
    request: Request,
    loan_id: int = Form(...),
    payment_amount: float = Form(...)
):
    current_user = request.session.get("kinde_user")
    if not current_user:
        return RedirectResponse(url="/login", status_code=302)

    db.contribute_to_loan(loan_id, payment_amount, current_user.get("db_user_id"))
    return RedirectResponse(url="/", status_code=302)

# ------ home page ------
@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    current_user = request.session.get("kinde_user")

    if "state" in request.query_params:
        return RedirectResponse(url="/", status_code=302)

    # Secure Gatekeeper
    if not current_user:
        return RedirectResponse(url="/login", status_code=302)

    # Ensure db_user_id is set (fixes returning users whose session had None)
    if current_user.get("db_user_id") is None and current_user.get("email"):
        current_user["db_user_id"] = db.get_user_id_by_email(current_user["email"])
        request.session["kinde_user"] = current_user

    # Access the user's unique ID from the Kinde session
    kinde_id = current_user.get("sub") or current_user.get("id")
    if not kinde_id:
        # If Kinde didn't return an ID, the session might be corrupted
        request.session.clear()
        return RedirectResponse(url="/login")

    # Get loans and generate chart
    db_user_id = current_user.get("db_user_id")
    loans = db.get_loans(db_user_id)
    chart = generate_loan_chart(loans)

    # Initialize your checklist with the authenticated user
    checklist = checklist_module.Checklist(current_user)
    goals = checklist.Create_Post()
    goal_completed = sum(1 for g in goals if g.get("status") == 1)
    goal_total = len(goals)

    # get loans and loan summary data
    loan_listing = loan_list_module.LoanList(current_user.get("db_user_id"))
    loan_summary = loan_listing.Create_Summary_Post()
    loans = loan_listing.Create_Loan_Post()
    loan_completion = loan_listing.Create_LoanCompletion_Post()

    return templates.TemplateResponse(
        request,
        "dashboard.jinja",
        {
            "user": current_user, 
            "goals": goals,
            "goal_completed": goal_completed,
            "goal_total": goal_total,
            "chart": chart,
            "loan_summary": loan_summary,
            "loans": loans,
            "chart": chart,
            "completion": loan_completion,
        }

    )

if __name__ == '__main__':
    uvicorn.run(app, host="localhost", port=8000)