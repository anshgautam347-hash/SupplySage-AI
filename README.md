# SupplySage AI

**Tagline:** Predict. Stress-Test. Optimize.

SupplySage AI is an enterprise-style Django supply chain intelligence and decision-support platform designed to help operations teams forecast demand, detect inventory and supplier risks, run Monte Carlo disruption simulations, compare inventory strategies, quantify financial exposure, and explore insights using a Gemini-powered AI Copilot.

> **Decision-Support Scope:** SupplySage AI does not perform automatic procurement or place supplier orders. Forecasts, risk classifications, simulation outputs, and recommendations are advisory tools for human operators.

## Core Features

1. **Executive Dashboard (`/`)**
   - Live KPIs calculated from database records.
   - Inventory distribution, historical demand, and stock risk visualizations.
   - Products requiring attention and explainable recommendations.
   - Recent inventory activity.

2. **Inventory Management (`/inventory/`)**
   - Create, view, update, and delete products.
   - Search and filter by category, stock status, and supplier.
   - Product details with inventory activity and risk analysis.
   - Validation for stock, price, demand, and duplicate SKUs.

3. **Supplier Management (`/suppliers/`)**
   - Full supplier CRUD functionality.
   - Track contact information, lead times, and reliability scores.
   - Protect supplier records linked to active products.

4. **Demand Forecasting (`/forecasting/`)**
   - Historical daily demand tracking.
   - Seven-day demand forecasts.
   - Moving Average baseline and Scikit-learn Ridge Regression.
   - Chronological model evaluation and backtesting.

5. **Inventory Risk Detection (`/risk/`)**
   - Rule-based High, Medium, and Low Risk classification.
   - Days-of-cover estimates.
   - Supplier lead-time and forecast-informed recommendations.
   - Explainable risk assessments.

6. **Disruption Simulator (`/simulation/`)**
   - Model demand increases and supplier delays.
   - Deterministic baseline and disrupted scenario comparison.
   - Monte Carlo simulation for demand and delivery uncertainty.
   - Traditional vs. SupplySage inventory strategy benchmarking.
   - Stockout probability, unmet demand, inventory exposure, and outcome percentiles.

7. **AI Copilot (`/ai-copilot/`)**
   - Gemini-powered natural-language supply chain assistant.
   - Answers questions using actual inventory and supplier data.
   - Identifies shortages and explains procurement recommendations.
   - Supports inventory status, forecasting, risk, and simulation-related queries.
   - Uses structured intents with backend calculations rather than relying on AI-generated numerical results.

8. **Supplier Message (`/ai-copilot/supplier-message/`)**
   - Paste a supplier's message in any language, or add a photo of it. Gemini reads who sent it and what changed: a delay, no supply, or a new price.
   - Python works out which products run short, compares waiting with a backup plan, and prepares draft purchase orders for a manager to approve.
   - Gemini writes the reply in English, Marathi or Hindi. Python fills in every number, so the AI never invents a quantity or date.

9. **Authentication and Multi-User Access (`/accounts/`)**
   - User registration and login.
   - Authenticated access to business features.
   - User-specific inventory and supplier management.

10. **REST API (`/api/v1/`)**
   - Django REST Framework endpoints for products, suppliers, forecasting, risk, and simulation.
   - Session-based authentication for protected operations.

## Technology Stack

| Category | Technologies |
|---|---|
| Backend | Python, Django, Django REST Framework |
| Frontend | HTML5, CSS3, Bootstrap 5, JavaScript |
| Database | SQLite (local development), PostgreSQL-ready |
| Data Processing | Pandas, NumPy |
| Machine Learning | Scikit-learn |
| Simulation | NumPy, Monte Carlo methods |
| AI | Google Gemini API |
| Visualization | Plotly |
| Deployment | Render |

## Architecture Overview

Business logic is separated into dedicated Django applications and service modules.

- `dashboard/` — Dashboard aggregation, registration, and seed data.
- `inventory/` — Product models, validation, CRUD, and API.
- `suppliers/` — Supplier models, validation, CRUD, and API.
- `forecasting/` — Demand records, forecasting, and backtesting.
- `risk_management/` — Risk detection, financial analytics, and recommendations.
- `simulation/` — Deterministic simulation, Monte Carlo engine, and strategy comparison.
- `supply sage/` — Main Django project configuration.
- `templates/` — Application templates.
- `static/` — CSS, JavaScript, and frontend assets.

## Installation and Local Setup

### Windows (PowerShell)

```powershell
git clone https://github.com/anshgautam347-hash/SupplySage-AI.git
cd SupplySage-AI

python -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirements.txt

Copy-Item .env.example .env
```

Configure your environment variables in `.env`, including your Gemini API key if you want to use the AI Copilot.

### Database Setup

```bash
python manage.py migrate
python manage.py createsuperuser
```

Optional: Load demonstration data if the seed command is available.

```bash
python manage.py seed_data
```

### Run the Application

```bash
python manage.py runserver
```

Open:

`http://127.0.0.1:8000/`

Register or sign in to access the application's business features.

## Deployment

SupplySage AI is deployed on Render.

**Live application:** https://supplysage-ai-ex01.onrender.com/

Typical Render configuration:

**Build Command**

```bash
pip install -r requirements.txt && python manage.py collectstatic --noinput && python manage.py migrate --noinput
```

**Start Command**

```bash
gunicorn supplysage.wsgi:application --bind 0.0.0.0:$PORT --workers 1 --threads 2 --timeout 120
```

Configure the required environment variables in Render's Environment settings. Do not commit `.env` or expose API keys in the repository.

## REST API Reference

The API is available under `/api/v1/`.

| Endpoint | Purpose |
|---|---|
| `/api/v1/products/` | Product management |
| `/api/v1/suppliers/` | Supplier management |
| `/api/v1/forecasting/<id>/` | Demand forecasting |
| `/api/v1/risk/` | Inventory risk analysis |
| `/api/v1/simulation/run/` | Scenario simulation |
| `/api/v1/simulation/monte-carlo/` | Monte Carlo simulation |
| `/api/v1/simulation/strategy-comparison/` | Inventory strategy comparison |
| `/api/v1/financial-impact/` | Financial exposure analysis |

Check the corresponding Django views and API modules for the exact request and response schemas.

## Current Limitations

- Risk classifications use transparent heuristic thresholds rather than statistically calibrated service-level optimization.
- Forecasting uses Moving Average and Ridge Regression rather than advanced deep-learning models.
- The platform currently assumes aggregate inventory rather than multiple warehouses.
- Financial valuation uses acquisition cost rather than selling price or profit margin.
- Production deployment requires appropriate database persistence, backups, and environment configuration.

## Future Development Roadmap

- Advanced demand forecasting models.
- Multi-warehouse inventory management.
- Cost-aware procurement optimization.
- Improved supplier performance analytics.
- Expanded AI Copilot capabilities.
- Production-grade PostgreSQL configuration and API authentication.

## Project Goal

SupplySage AI aims to make supply chain decisions more proactive, explainable, and data-driven by bringing inventory visibility, demand forecasting, supplier risk analysis, disruption simulation, and AI-assisted decision support into one platform.
