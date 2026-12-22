# LoanLens

LoanLens is a fintech dashboard designed to help **college students and recent graduates track, manage, and understand their student loans**.

Built during the [2026 UVM Hackathon](https://www.uvm.edu/cems/cs/news/hack-future).

**1st in Fintech and 2nd overall**

LoanLens gives users a simple dashboard to visualize loan balances, track repayment progress, and set financial goals.

---

## Demo

![Dashboard with sample loans](./docs/dashboard_screenshot.png)

![Login Screenshot](./docs/login_screenshot.png)

Secure authentication powered by **Kinde OAuth**.

---

## Features

**Secure Authentication**
- OAuth login using Kinde
- Session-based authentication
- Secure login/logout flow

**Loan Dashboard**
- Track multiple loans
- View principal balances and minimum payments
- Visualize loan payoff progress

**Goal Tracking**
- Create financial goals
- Toggle completion status
- Track repayment progress

**Data Visualization**
- Loan payoff comparison charts
- Built with Matplotlib

---

## My role (Holden Richard)

Four of us built this. I led authentication:

- Kinde OAuth sign-in, with the `/login`, `/register`, `/callback` and `/logout` routes
- Google and GitHub sign-in through Kinde
- Session handling with FastAPI's session middleware
- Connecting sign-in to the app's user table, with Tyler Sheehan

I also wrote the first version of the loan payoff chart and led the pitch.

---

## Changes since the hackathon

- Each login is tied to the browser that started it, so someone else's login link can't sign you in.
- Payments and goal deletions check that the loan or goal is yours.
- What people type is shown as plain text, so it can't run as code on the page.
- The app won't start without its own session secret.
- `tests/` covers all four, and the main packages have fixed versions.

---

## Tech Stack

**Backend**
- FastAPI
- Python

**Authentication**
- Kinde OAuth

**Database**
- SQLite

**Frontend**
- Jinja2 templates
- HTML / CSS

**Visualization**
- Matplotlib

---

## Running the Project

### 1. Install dependencies

Needs Python 3.11 or newer.

```
pip install -r requirements.txt
```

### 2. Configure environment variables

Copy the template:

```
cp .env.example .env
```

Required variables:

```
KINDE_HOST=
KINDE_CLIENT_ID=
KINDE_CLIENT_SECRET=
KINDE_REDIRECT_URI=http://localhost:8000/callback
LOGOUT_REDIRECT_URL=http://localhost:8000/
SESSION_SECRET=
```

The app won't start without a `SESSION_SECRET`. `.env.example` has a command that makes one. In Kinde, add the two URLs above as allowed callback and logout URLs.

### 3. Create the database

```
python init_db.py
```

### 4. Run the server

```
python backend.py
```

Open:

```
http://localhost:8000
```

### Run the tests

They don't need a Kinde account.

```
pip install pytest
python -m pytest
```

---

## Team

- Holden Richard
- Mason Ritchie
- Tyler Sheehan
- Nicolas Fay

---

## Hackathon Context

LoanLens was built for the **fintech challenge prompt** at the 2026 UVM Hackathon, focused on helping students improve financial literacy and make smarter financial decisions.

---

## Future Improvements

- Automatic loan imports from financial providers
- Repayment strategy simulations
- AI-driven repayment recommendations
- Credit score impact visualization
- Mobile-friendly UI

---

## License

MIT License