# SupplySage AI

**Tagline:** Predict. Stress-Test. Optimize.

SupplySage AI is an enterprise-style Django supply chain intelligence and decision-support platform designed to help operations teams predict demand, detect inventory and supplier risks, run Monte Carlo disruption simulations, benchmark Traditional vs. SupplySage inventory strategies using common random numbers, quantify financial exposure, and explore insights with a Gemini-powered AI Copilot.

> **Decision-Support Scope:** SupplySage AI does **not** perform automatic procurement or place supplier orders. All forecasts, heuristic risk classifications, simulation outputs, and recommendations are advisory tools for human operators.

---

## Core Architecture Flow

```mermaid
flowchart LR
    DB["SQLite / PostgreSQL (Django ORM)"] --> F["Forecasting (MA + Ridge + Backtest)"]
    DB --> R["Risk & Financial Analytics"]
    DB --> S["Monte Carlo & Strategy Benchmark"]
    F --> R
    F --> S
    R --> UI["Enterprise SaaS UI (Bootstrap 5 + Plotly)"]
    S --> UI
    R --> AI["Gemini AI Copilot (Structured Intents)"]
    S --> AI
```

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
- `forecasting/` — `DemandRecord` model, Pandas/NumPy/Scikit-learn forecasting service (`services.py`), chronological backtesting (`evaluation.py`), Plotly chart builder, and views/API.
- `risk_management/` — Rule-based risk detection and simulation-aware recommendation engine (`services.py`), financial impact analytics (`financial.py`), views, and API.
- `simulation/` — Deterministic disruption simulator (`services.py`), stochastic Monte Carlo engine (`monte_carlo.py`), fair Traditional vs. SupplySage strategy comparator (`strategy.py`), views, and API.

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
│   ├── evaluation.py
│   ├── views.py
│   ├── urls.py
│   ├── api.py
│   ├── admin.py
│   └── tests.py
├── risk_management/
│   ├── services.py
│   ├── financial.py
│   ├── views.py
│   ├── urls.py
│   ├── api.py
│   └── tests.py
├── simulation/
│   ├── forms.py
│   ├── services.py
│   ├── monte_carlo.py
│   ├── strategy.py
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

- **Heuristic Risk Thresholds:** Risk classifications use transparent rule-based heuristics (stock cover vs. lead time and reorder points) rather than statistically calibrated service-level optimization.
- **Simple Forecasting Baseline:** Uses a 7-day moving average and a linear Ridge regression with day-of-week features; does not yet include external macro signals, promotions, or hierarchical multi-SKU models.
- **Single-Warehouse Assumption:** Stock quantities represent aggregate inventory rather than multi-echelon/multi-warehouse locations.
- **Acquisition Cost Valuation:** Financial impact metrics use `Product.unit_price` as acquisition cost (no selling-price or margin fields are assumed).
- **SQLite Default:** Intended for local single-node development and prototype testing.

---

## Advanced Backend Analytics & REST API Reference (`/api/v1/`)

All `POST` simulation endpoints require an authenticated Django session (consistent with `IsAuthenticatedOrReadOnly`), while `GET` analytical endpoints are readable without mutation permissions.

### 1. Monte Carlo Simulation (`POST /api/v1/simulation/monte-carlo/`)

Runs a vectorized NumPy stochastic simulation modeling daily demand variability (sample std from `DemandRecord` when ≥3 observations exist; documented 15% CV fallback when sparse) and supplier late-delivery uncertainty derived from `Supplier.reliability_score`.

**Request Body:**
```json
{
  "product_id": 1,
  "demand_increase_pct": 25.0,
  "supplier_delay_days": 5,
  "duration_days": 30,
  "iterations": 500,
  "random_seed": 42
}
```
- Bounds: `demand_increase_pct` (`-80..500`), `supplier_delay_days` (`0..180`), `duration_days` (`1..180`), `iterations` (`10..5000`, default `500`), `random_seed` (`>=0` or `null`).

**Example Response (abbreviated):**
```json
{
  "product_id": 1,
  "sku": "ELEC-101",
  "seed_used": 42,
  "stockout_probability": 0.94,
  "stockout_frequency_count": 470,
  "stockout_frequency_rate": 94.0,
  "average_unmet_demand": 142.35,
  "average_remaining_inventory": 18.2,
  "expected_inventory_consumption": 214.1,
  "best_case_outcome": {"remaining_inventory": 92.4, "unmet_demand": 0.0},
  "worst_case_outcome": {"remaining_inventory": 0.0, "unmet_demand": 235.8},
  "median_outcome": {"remaining_inventory": 0.0, "unmet_demand": 140.5},
  "percentiles": {"p5": {}, "p10": {}, "p25": {}, "p50": {}, "p75": {}, "p90": {}, "p95": {}},
  "estimated_financial_exposure": {
    "unit_acquisition_cost": 84.5,
    "average_unmet_demand_cost": 12028.58,
    "p95_unmet_demand_cost": 17500.0
  }
}
```

### 2. Forecast Evaluation & Backtesting (`GET /api/v1/forecasting/<product_id>/evaluate/`)

Evaluates Moving Average vs. Scikit-learn Ridge Regression using a strict chronological train/test split (no shuffling, zero test leakage) and ranks them by holdout **RMSE** (with **MAE** tie-breaker).

- Optional query params: `test_days` (`3..90`), `window_days` (`1..60`, default `7`).

**Example Response (abbreviated):**
```json
{
  "product_id": 1,
  "has_sufficient_data": true,
  "train_size": 23,
  "test_size": 7,
  "test_dates": ["2026-12-09", "2026-12-10"],
  "actual_values": [10, 12],
  "moving_average": {"mae": 1.85, "rmse": 2.11, "predictions": [9.5, 9.5]},
  "ridge_regression": {"mae": 1.12, "rmse": 1.44, "predictions": [10.4, 11.1]},
  "better_model": "linear_regression_ml"
}
```

### 3. Inventory Strategy Comparison (`POST /api/v1/simulation/strategy-comparison/`)

Compares **Traditional** (moving-average demand + static `reorder_level`) vs. **SupplySage** (forecast-informed demand + demand-variance safety stock + supplier-reliability lead-time buffer) over identical sampled demand and delay matrices.

- Request body: same schema as `/api/v1/simulation/monte-carlo/`.
- Returns `traditional`, `supplysage` (each with `stockout_probability`, `average_unmet_demand`, `remaining_inventory`, `replenishment_requirements`, `inventory_utilization`, `excess_inventory`, `financial_exposure`), and `comparison_deltas`.

### 4. Financial Impact Analysis (`GET /api/v1/financial-impact/` or `/api/v1/financial-impact/<product_id>/`)

Evaluates inventory acquisition valuation and disruption exposure using `Product.unit_price` as acquisition cost.

- Formulas:
  - `total_inventory_value = sum(current_stock * unit_price)`
  - `inventory_value_at_risk = sum(current_stock * unit_price)` for High/Medium risk SKUs
  - `excess_inventory_value = sum(max(0, current_stock - 90 * effective_daily_demand) * unit_price)`
  - `unmet_demand_acquisition_cost = simulated_unmet_demand * unit_price`
- Optional query params: `product_id`, `demand_increase_pct`, `supplier_delay_days`, `duration_days`, `iterations`, `random_seed`.

### 5. Enhanced Replenishment Recommendations (`GET /api/v1/risk/recommendations/`)

Combines stock levels, forecasted demand, reorder thresholds, supplier lead time/reliability, risk classification, and Monte Carlo stockout probabilities to produce categorized recommendations (`Reorder Now`, `Increase Safety Stock`, `Investigate Demand Fluctuations`, `Review Supplier Reliability`, `Reduce Excess Inventory`, `Monitor Stock`) with `supporting_metrics`.

---

## Future Development Roadmap

- Gemini API-powered natural-language supply chain copilot and scenario parser
- Advanced time-series models (e.g., gradient boosting, SARIMAX)
- Cost-aware multi-echelon procurement optimization
- PostgreSQL production database configuration and JWT API auth
