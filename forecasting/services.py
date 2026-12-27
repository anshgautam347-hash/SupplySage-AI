"""Demand forecasting services using Pandas, NumPy, and Scikit-learn."""
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import List, Optional

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from django.utils import timezone
from plotly.offline import plot as plotly_plot
from sklearn.linear_model import Ridge

from inventory.models import Product

from .models import DemandRecord

MIN_RECORDS_FOR_BASELINE = 3
MIN_RECORDS_FOR_ML = 14


@dataclass
class ForecastResult:
    """Structured output for a product's 7-day demand forecast."""

    product_id: int
    product_name: str
    sku: str
    model_used: str
    model_label: str
    has_sufficient_data: bool
    insufficient_reason: str = ""
    historical_dates: List[date] = field(default_factory=list)
    historical_values: List[int] = field(default_factory=list)
    forecast_dates: List[date] = field(default_factory=list)
    forecast_values: List[float] = field(default_factory=list)
    baseline_forecast_values: List[float] = field(default_factory=list)
    moving_average_7d: float = 0.0
    forecast_7d_total: float = 0.0
    forecast_daily_avg: float = 0.0
    notes: str = ""


def _build_regression_features(dates: List[date], start_date: date) -> np.ndarray:
    """Build deterministic time-index and weekly seasonality features."""
    day_offsets = np.array([(d - start_date).days for d in dates], dtype=float)
    weekdays = np.array([d.weekday() for d in dates], dtype=float)
    sin_dow = np.sin(2.0 * np.pi * weekdays / 7.0)
    cos_dow = np.cos(2.0 * np.pi * weekdays / 7.0)
    return np.column_stack([day_offsets, sin_dow, cos_dow])


def generate_demand_forecast(
    product: Product,
    horizon_days: int = 7,
    window_days: int = 7,
    prefer_ml: bool = True,
    preloaded_records: Optional[List[tuple]] = None,
) -> ForecastResult:
    """
    Generate a demand forecast for a product from stored DemandRecord history.

    - < 3 records: returns insufficient_data status without fabricating predictions.
    - 3..13 records (or prefer_ml=False): uses a moving-average baseline.
    - >= 14 records and prefer_ml=True: uses Scikit-learn Ridge regression on
      time trend + day-of-week cyclical features, alongside moving-average baseline.
    """
    if preloaded_records is not None:
        records = preloaded_records
    else:
        records = list(
            DemandRecord.objects.filter(product=product)
            .order_by("date")
            .values_list("date", "units_demanded")
        )

    if not records:
        return ForecastResult(
            product_id=product.id,
            product_name=product.name,
            sku=product.sku,
            model_used="insufficient_data",
            model_label="Insufficient Historical Data",
            has_sufficient_data=False,
            insufficient_reason=(
                "No historical daily demand records exist for this product. "
                "Add daily demand observations or load sample history to compute a forecast."
            ),
            notes="No forecast generated due to missing historical demand data.",
        )

    df = pd.DataFrame(records, columns=["date", "units_demanded"])
    df["units_demanded"] = df["units_demanded"].astype(float)

    hist_dates: List[date] = df["date"].tolist()
    hist_values: List[int] = [int(v) for v in df["units_demanded"].tolist()]

    if len(hist_dates) < MIN_RECORDS_FOR_BASELINE:
        return ForecastResult(
            product_id=product.id,
            product_name=product.name,
            sku=product.sku,
            model_used="insufficient_data",
            model_label="Insufficient Historical Data",
            has_sufficient_data=False,
            insufficient_reason=(
                f"Only {len(hist_dates)} historical record(s) found. At least "
                f"{MIN_RECORDS_FOR_BASELINE} daily records are required for a moving-average "
                f"baseline ({MIN_RECORDS_FOR_ML}+ recommended for regression)."
            ),
            historical_dates=hist_dates,
            historical_values=hist_values,
            notes="Log additional historical demand days to enable forecasting.",
        )

    effective_window = min(window_days, len(hist_values))
    ma_value = round(float(np.mean(hist_values[-effective_window:])), 2)
    last_date = hist_dates[-1]
    forecast_dates = [last_date + timedelta(days=i) for i in range(1, horizon_days + 1)]
    baseline_values = [ma_value for _ in range(horizon_days)]

    if prefer_ml and len(hist_dates) >= MIN_RECORDS_FOR_ML:
        start_date = hist_dates[0]
        x_train = _build_regression_features(hist_dates, start_date)
        y_train = np.array(hist_values, dtype=float)

        model = Ridge(alpha=1.0)
        model.fit(x_train, y_train)

        x_future = _build_regression_features(forecast_dates, start_date)
        raw_preds = model.predict(x_future)
        forecast_values = [round(max(0.0, float(p)), 2) for p in raw_preds]
        model_used = "linear_regression_ml"
        model_label = "Scikit-learn Ridge Regression (Trend + Day-of-Week)"
        notes = (
            f"Trained on {len(hist_dates)} historical daily observations. "
            "Forecast values are heuristic model estimates, not guaranteed outcomes."
        )
    else:
        forecast_values = baseline_values
        model_used = "moving_average"
        model_label = f"{effective_window}-Day Moving Average Baseline"
        if prefer_ml and len(hist_dates) < MIN_RECORDS_FOR_ML:
            notes = (
                f"Using {effective_window}-day moving-average baseline because "
                f"{len(hist_dates)} observations are available (minimum {MIN_RECORDS_FOR_ML} "
                "required for regression). Outputs are estimates."
            )
        else:
            notes = (
                f"Using {effective_window}-day moving-average baseline across recent "
                "observations. Outputs are estimates."
            )

    total_7d = round(float(sum(forecast_values)), 2)
    daily_avg = round(total_7d / horizon_days, 2) if horizon_days > 0 else 0.0

    span_days = (hist_dates[-1] - hist_dates[0]).days + 1
    missing_days = max(0, span_days - len(hist_dates))
    if missing_days > 0:
        notes += f" Note: {missing_days} missing calendar date(s) detected in historical span."

    return ForecastResult(
        product_id=product.id,
        product_name=product.name,
        sku=product.sku,
        model_used=model_used,
        model_label=model_label,
        has_sufficient_data=True,
        historical_dates=hist_dates,
        historical_values=hist_values,
        forecast_dates=forecast_dates,
        forecast_values=forecast_values,
        baseline_forecast_values=baseline_values,
        moving_average_7d=ma_value,
        forecast_7d_total=total_7d,
        forecast_daily_avg=daily_avg,
        notes=notes,
    )


def build_forecast_plotly_chart(result: ForecastResult) -> Optional[str]:
    """Render an interactive Plotly chart distinguishing historical vs predicted demand."""
    if not result.historical_dates:
        return None

    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=[d.isoformat() for d in result.historical_dates],
            y=result.historical_values,
            mode="lines+markers",
            name="Historical (Actual)",
            line={"color": "#0f172a", "width": 2},
            marker={"size": 4, "color": "#0f172a"},
        )
    )

    if result.has_sufficient_data and result.forecast_dates:
        # Connect last historical point to forecast line visually while keeping series distinct
        bridge_x = [result.historical_dates[-1].isoformat()] + [
            d.isoformat() for d in result.forecast_dates
        ]
        bridge_y = [float(result.historical_values[-1])] + result.forecast_values

        fig.add_trace(
            go.Scatter(
                x=bridge_x,
                y=bridge_y,
                mode="lines+markers",
                name="Predicted (Estimated)",
                line={"color": "#1d4ed8", "width": 2.2, "dash": "dash"},
                marker={"size": 6, "symbol": "diamond", "color": "#1d4ed8"},
            )
        )

        if result.model_used == "linear_regression_ml" and result.baseline_forecast_values:
            fig.add_trace(
                go.Scatter(
                    x=[d.isoformat() for d in result.forecast_dates],
                    y=result.baseline_forecast_values,
                    mode="lines",
                    name="7d Moving Avg Baseline",
                    line={"color": "#94a3b8", "width": 1.8, "dash": "dot"},
                )
            )

        split_date = result.historical_dates[-1].isoformat()
        fig.add_vline(
            x=split_date,
            line_width=1.2,
            line_dash="dot",
            line_color="#64748b",
        )

    fig.update_layout(
        xaxis_title=None,
        yaxis_title="Units Demanded",
        template="plotly_white",
        font={"family": "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif", "size": 11, "color": "#475569"},
        hovermode="x unified",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0},
        margin={"l": 44, "r": 16, "t": 36, "b": 38},
        height=315,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )
    fig.update_yaxes(rangemode="tozero", gridcolor="#f1f5f9")
    fig.update_xaxes(gridcolor="#f8fafc")

    return plotly_plot(
        fig,
        output_type="div",
        include_plotlyjs=False,
        config={"displayModeBar": False, "responsive": True},
    )


def load_sample_demand_for_product(product: Product, days: int = 30, seed: Optional[int] = None) -> int:
    """
    Populate deterministic sample historical demand records for a product if missing.
    Returns the number of newly created DemandRecord rows.
    """
    rng = np.random.default_rng(seed if seed is not None else product.id * 101)
    base = max(float(product.average_daily_demand), 4.0)
    today = timezone.localdate()

    created_count = 0
    for offset in range(days, 0, -1):
        record_date = today - timedelta(days=offset)
        trend_factor = 1.0 + 0.004 * (days - offset)
        weekday_factor = 1.15 if record_date.weekday() in (1, 2, 3) else 0.9
        noise = float(rng.normal(0.0, max(1.0, base * 0.15)))
        units = max(0, int(round(base * trend_factor * weekday_factor + noise)))
        _, created = DemandRecord.objects.get_or_create(
            product=product,
            date=record_date,
            defaults={"units_demanded": units, "is_demo": True},
        )
        if created:
            created_count += 1
    return created_count
