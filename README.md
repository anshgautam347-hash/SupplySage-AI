# SupplySage AI

**Tagline:** Predict. Prevent. Optimize.

SupplySage AI is a modular Django-based supply chain intelligence and decision-support platform designed to help operations teams monitor inventory health, forecast short-term demand, detect stockout and supplier risks, and simulate disruption scenarios before making manual procurement decisions.

> **Decision-Support Scope:** SupplySage AI does **not** perform automatic procurement or place supplier orders. All forecasts, risk classifications, simulation outputs, and recommendations are advisory tools for human operators.

---

## Problem Statement

Growing businesses frequently rely on fragmented spreadsheets to track stock levels, vendor lead times, and demand shifts. Without unified visibility, teams react too late to supplier delays or demand spikes—leading to stockouts on critical SKUs or excess capital tied up in slow-moving inventory.

SupplySage AI provides a clean, database-backed analytical foundation combining inventory management, supplier tracking, demand forecasting, heuristic risk detection, and deterministic what-if simulation.

---

## Implemented Features

1. **Executive Dashboard (`/`)**
   - Live KPIs computed directly from SQLite/Django ORM records: Total Products, Total Inventory Units, Low-Stock Products, High-Risk Products, Total Suppliers, and Estimated Inventory Value.
   - Interactive Plotly visualizations: Inventory Distribution by Category, Aggregate Historical Demand Trend, and Stock Risk Overview.
   - Products Requiring Attention table, Explainable Recommendations panel, and Recent Inventory Activity audit log.
2. **Inventory Management (`/inventory/`)**
   - Full CRUD with form and database-level validation (prevents negative stock/price/demand and duplicate SKUs).
   - Search and filtering by category, stock status (`Healthy`, `Low Stock`, `Out of Stock`), and supplier.
   - Product detail view with live heuristic risk analysis and stock activity log.
3. **Supplier Management (`/suppliers/`)**
   - Full CRUD for vendor records (contact info, location, average delivery lead time, and reliability score).
   - Protects against deleting suppliers that still have active linked products.
4. **Demand Forecasting (`/forecasting/`)**
   - Stores historical daily demand (`DemandRecord`) and provides a button to load 30-day demonstration history.
   - Generates 7-day forecasts using **Scikit-learn Ridge Regression** (time trend + day-of-week cyclical features) when ≥14 daily records exist, with a **7-day Moving-Average baseline** fallback (3–13 records) and graceful handling for insufficient data (<3 records).
   - Interactive Plotly chart visually separating actual historical demand from estimated predictions.
5. **Inventory Risk Detection & Recommendations (`/risk/`)**
   - Transparent rule-based heuristic engine combining current stock, reorder level, supplier lead time, average daily demand, and 7-day forecasted demand.
   - Classifies products into **High Risk**, **Medium Risk**, and **Low Risk** with plain-English rationale, days-of-cover estimates, and non-autonomous recommendations.
6. **What-If Scenario Simulator (`/simulation/`)**
   - Interactive deterministic simulator allowing users to adjust demand change percentage, supplier delay (days), and simulation duration (days).
   - Compares **Baseline** vs **Disrupted Scenario** metrics (projected demand, ending stock, unmet demand, stockout day) alongside visible replenishment assumptions and a Plotly trajectory chart.
   - Structured with a pure daily trace function (`run_single_trace`) for future Monte Carlo simulation extensions.
7. **Authentication & REST API (`/accounts/`, `/api/v1/`)**
   - Django session authentication protecting management mutation endpoints (`add`, `edit`, `delete`, `load sample`, `add demand`).
   - Django REST Framework endpoints (`/api/v1/products/`, `/api/v1/suppliers/`, `/api/v1/forecasting/<id>/`, `/api/v1/risk/`, `/api/v1/simulation/run/`).

---

## Technology Stack

- **Backend:** Python 3.11+, Django, Django REST Framework
- **Frontend:** HTML5, CSS3, Bootstrap 5, Bootstrap Icons, JavaScript
- **Database:** SQLite (structured for future PostgreSQL migration)
- **Data Processing & Forecasting:** Pandas, NumPy, Scikit-learn, moving-average baseline
- **Visualization:** Plotly (bundled locally via `static/js/plotly.min.js`)

---

## Architecture Overview

Business logic is separated from Django views into dedicated service modules so calculations remain independently testable and extensible:

- `dashboard/` — Dashboard aggregation (`services.py`), executive views, user registration, and `seed_data` management command.
- `inventory/` — `Product` and `InventoryActivity` models, validation forms, CRUD views, and DRF ViewSet.
- `suppliers/` — `Supplier` model, validation forms, CRUD views, and DRF ViewSet.
- `forecasting/` — `DemandRecord` model, Pandas/NumPy/Scikit-learn forecasting service (`services.py`), Plotly chart builder, and views/API.
- `risk_management/` — Rule-based risk detection and explainable recommendation engine (`services.py`), views, and API.
- `simulation/` — Modular deterministic disruption simulator (`services.py`), views, and API.

---

## Project Structure

```text
SupplySage-AI/
├── manage.py
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
├── supplysage/
│   ├── __init__.py
│   ├── settings.py
│   ├── urls.py
│   ├── api_urls.py
│   ├── asgi.py
│   └── wsgi.py
├── dashboard/
│   ├── management/commands/seed_data.py
│   ├── services.py
│   ├── views.py
│   ├── urls.py
│   └── tests.py
├── inventory/
│   ├── models.py
│   ├── forms.py
│   ├── views.py
│   ├── urls.py
│   ├── api.py
│   ├── admin.py
│   └── tests.py
├── suppliers/
│   ├── models.py
│   ├── forms.py
│   ├── views.py
│   ├── urls.py
│   ├── api.py
│   ├── admin.py
│   └── tests.py
├── forecasting/
│   ├── models.py
│   ├── forms.py
│   ├── services.py
│   ├── views.py
│   ├── urls.py
│   ├── api.py
│   ├── admin.py
│   └── tests.py
├── risk_management/
│   ├── services.py
│   ├── views.py
│   ├── urls.py
│   ├── api.py
│   └── tests.py
├── simulation/
│   ├── forms.py
│   ├── services.py
│   ├── views.py
│   ├── urls.py
│   ├── api.py
│   └── tests.py
├── static/
│   ├── css/app.css
│   └── js/plotly.min.js
└── templates/
    ├── base.html
    ├── includes/sidebar_nav.html
    ├── registration/{login.html,register.html}
    ├── dashboard/index.html
    ├── inventory/{product_list.html,product_detail.html,product_form.html,product_confirm_delete.html}
    ├── suppliers/{supplier_list.html,supplier_detail.html,supplier_form.html,supplier_confirm_delete.html}
    ├── forecasting/forecast_overview.html
    ├── risk_management/risk_analysis.html
    └── simulation/simulator.html
```

---

## Installation & Setup

### Windows (PowerShell)

```powershell
cd SupplySage-AI
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

### Linux / macOS (Bash)

```bash
cd SupplySage-AI
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

---

## Database Migrations & Demonstration Data

```powershell
# Apply database migrations
python manage.py makemigrations
python manage.py migrate

# Load realistic demonstration data (6 suppliers, 18 products, historical demand)
python manage.py seed_data

# Optional: reset and re-seed demo records cleanly
python manage.py seed_data --reset

# Create an admin/operator user (or register via /accounts/register/ in the browser)
python manage.py createsuperuser
```

---

## Running the Application

```powershell
python manage.py runserver
```

Open `http://127.0.0.1:8000/` in your browser.

- To create, edit, or delete inventory/suppliers in the UI, click **Register** or **Sign In** in the top bar.

---

## Running Automated Tests

```powershell
python manage.py test
```

---

## Current Limitations

- **Deterministic Simulation Only:** The scenario simulator models constant daily demand and fixed delay shifts rather than probabilistic distributions (Monte Carlo is deferred to a future phase).
- **Heuristic Risk Thresholds:** Risk classifications use transparent rule-based heuristics (stock cover vs. lead time and reorder points) rather than statistically calibrated service-level optimization.
- **Simple Forecasting Baseline:** Uses a 7-day moving average and a linear Ridge regression with day-of-week features; does not yet include external macro signals, promotions, or hierarchical multi-SKU models.
- **Single-Warehouse Assumption:** Stock quantities represent aggregate inventory rather than multi-echelon/multi-warehouse locations.
- **SQLite Default:** Intended for local single-node development and prototype testing.

---

## Future Development Roadmap

- Monte Carlo disruption simulation across hundreds of sampled demand and lead-time iterations
- Advanced ML/time-series forecasting (e.g., gradient boosting, Prophet/SARIMAX, cross-validated backtesting)
- Gemini API-powered natural-language supply chain copilot and scenario parser
- Cost-aware procurement optimization and supplier reliability prediction
- Expanded DRF API endpoints with token/JWT auth and OpenAPI documentation
- PostgreSQL production database configuration
- Benchmarking against classical safety-stock and `(s, Q)` inventory policies
