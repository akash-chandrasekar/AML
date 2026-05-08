# AML Investigator POC

Case review system with a browser-based workspace and a FastAPI backend.

## Quick Start

```bash
# 1. Create a Python 3.13 virtual environment
py -3.13 -m venv .venv
.venv\Scripts\activate

# 2. Install core dependencies
pip install -r requirements.txt

# Optional: install observability integrations
pip install -r requirements-optional.txt

# Optional: install guardrails integrations
pip install -r requirements-guardrails.txt

# 3. Configure
cp .env.example .env
# Fill in: GROQ_API_KEY, ALERT_EMAIL_TO, SMTP_* credentials

# 4. Generate mock data
python data/generate_mock_transactions.py

# 5. Start the web workspace
bash run_ui.sh
# Browser workspace: http://localhost:8000
# API docs: http://localhost:8000/docs

# 6. Optional CLI run
python main.py --cluster CLUSTER_A --threshold 70
```

You can also start the API directly with:

```bash
bash run_api.sh
```

## Browser Workspace

Open `http://localhost:8000` to access the review experience:
- plain-language case selection
- one-click investigation
- case dashboard with summary, movement map, review history, payment list, and prepared report
- reviewer notes saved locally in the browser

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/v1/health` | Health check |
| GET | `/api/v1/clusters` | List all case groups |
| GET | `/api/v1/clusters/{id}` | Get case payments |
| POST | `/api/v1/investigate` | Run a case review |
| POST | `/api/v1/investigate/batch` | Review multiple case groups |
| POST | `/api/v1/alert/test` | Send a test email |
| POST | `/api/v1/alert/config` | Update email settings |
| GET | `/api/v1/transactions/csv` | Download the source CSV |
| POST | `/api/v1/transactions/generate` | Regenerate mock data |

## Email Alerts

When a case is escalated, the API can automatically send an HTML email to `ALERT_EMAIL_TO` with:
- the case concern score
- a prepared summary
- review notes and movement indicators
- the draft report text

For Gmail, use an App Password in your Google account security settings.
