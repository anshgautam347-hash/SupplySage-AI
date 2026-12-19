"""
Chronological forecast evaluation and backtesting service.

Performs strict time-ordered train/test splitting (no shuffling, no future data
leakage) to evaluate Moving Average vs Scikit-learn Ridge Regression using MAE
and RMSE metrics.
"""
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional

import numpy as np
from sklearn.linear_model import Ridge

from inventory.models import Product

from .models import DemandRecord
from .services import (
    MIN_RECORDS_FOR_BASELINE,
    MIN_RECORDS_FOR_ML,
    _build_regression_features,
)

MIN_TEST_DAYS = 3
MIN_TOTAL_FOR_EVALUATION = MIN_RECORDS_FOR_BASELINE + MIN_TEST_DAYS


@dataclass
class ModelEvaluationMetrics:
    """Error metrics and test predictions for a single evaluated model."""

    model_key: str
    model_label: str
    evaluated: bool
    mae: Optional[float] = None
    rmse: Optional[float] = None
    predictions: List[float] = field(default_factory=list)
    skip_reason: str = ""


@dataclass
class ForecastEvaluationResult:
    """Complete chronological backtest comparison for a product."""

    product_id: int
    sku: str
    product_name: str
    has_sufficient_data: bool
    insufficient_reason: str = ""
    total_records: int = 0
    train_size: int = 0
    test_size: int = 0
    train_date_range: Optional[Dict[str, str]] = None
    test_date_range: Optional[Dict[str, str]] = None
    test_dates: List[date] = field(default_factory=list)
    actual_values: List[int] = field(default_factory=list)
    moving_average: Optional[ModelEvaluationMetrics] = None
    ridge_regression: Optional[ModelEvaluationMetrics] = None
    better_model: Optional[str] = None
    better_model_label: str = ""
    selection_reason: str = ""
    methodology_notes: List[str] = field(default_factory=list)


def _compute_mae_rmse(actual: np.ndarray, predicted: np.ndarray) -> tuple[float, float]:
    errors = actual - predicted
    mae = round(float(np.mean(np.abs(errors))), 4)
    rmse = round(float(np.sqrt(np.mean(errors ** 2))), 4)
    return mae, rmse


def evaluate_product_forecasts(
    product: Product,
    *,
    test_days: Optional[int] = None,
    window_days: int = 7,
) -> ForecastEvaluationResult:
    """
    Evaluate Moving Average and Ridge Regression using a strict chronological split.

    - Never shuffles observations.
    - Never exposes test observations to training or moving-average window calculation.
    """
    records = list(
        DemandRecord.objects.filter(product=product)
        .order_by("date")
        .values_list("date", "units_demanded")
    )
    n_total = len(records)

    if n_total < MIN_TOTAL_FOR_EVALUATION:
        return ForecastEvaluationResult(
            product_id=product.id,
            sku=product.sku,
            product_name=product.name,
            has_sufficient_data=False,
            total_records=n_total,
            insufficient_reason=(
                f"Only {n_total} historical demand record(s) found. At least "
                f"{MIN_TOTAL_FOR_EVALUATION} chronological records are required "
                f"(minimum {MIN_RECORDS_FOR_BASELINE} train + {MIN_TEST_DAYS} test; "
                f"{MIN_RECORDS_FOR_ML + MIN_TEST_DAYS}+ recommended to benchmark Ridge Regression)."
            ),
            methodology_notes=[
                "Chronological split requires enough observations to form separate train and test windows without data leakage."
            ],
        )

    if test_days is not None:
        if test_days < MIN_TEST_DAYS:
            raise ValueError(f"test_days must be at least {MIN_TEST_DAYS}.")
        if n_total - test_days < MIN_RECORDS_FOR_BASELINE:
            return ForecastEvaluationResult(
                product_id=product.id,
                sku=product.sku,
                product_name=product.name,
                has_sufficient_data=False,
                total_records=n_total,
                insufficient_reason=(
                    f"Requested test_days={test_days} leaves fewer than "
                    f"{MIN_RECORDS_FOR_BASELINE} training observations out of {n_total} total records."
                ),
            )
        effective_test_size = test_days
    else:
        # Use up to 7 days (~25% holdout), keeping >= 3 train and >= 3 test observations
        effective_test_size = min(7, max(MIN_TEST_DAYS, int(round(n_total * 0.25))))
        if n_total - effective_test_size < MIN_RECORDS_FOR_BASELINE:
            effective_test_size = n_total - MIN_RECORDS_FOR_BASELINE

    split_idx = n_total - effective_test_size
    dates = [r[0] for r in records]
    values = [int(r[1]) for r in records]

    train_dates = dates[:split_idx]
    train_values = values[:split_idx]
    test_dates = dates[split_idx:]
    test_values = values[split_idx:]

    actual_arr = np.array(test_values, dtype=float)

    # 1. Moving Average Baseline (strictly from tail of train_values)
    effective_window = min(window_days, len(train_values))
    ma_value = round(float(np.mean(train_values[-effective_window:])), 2)
    ma_preds = [ma_value for _ in test_dates]
    ma_mae, ma_rmse = _compute_mae_rmse(actual_arr, np.array(ma_preds, dtype=float))
    ma_metrics = ModelEvaluationMetrics(
        model_key="moving_average",
        model_label=f"{effective_window}-Day Moving Average Baseline",
        evaluated=True,
        mae=ma_mae,
        rmse=ma_rmse,
        predictions=ma_preds,
    )

    # 2. Scikit-learn Ridge Regression (strictly trained on train_dates/train_values)
    if len(train_dates) >= MIN_RECORDS_FOR_ML:
        start_date = train_dates[0]
        x_train = _build_regression_features(train_dates, start_date)
        y_train = np.array(train_values, dtype=float)

        model = Ridge(alpha=1.0)
        model.fit(x_train, y_train)

        x_test = _build_regression_features(test_dates, start_date)
        raw_preds = model.predict(x_test)
        ridge_preds = [round(max(0.0, float(p)), 2) for p in raw_preds]
        ridge_mae, ridge_rmse = _compute_mae_rmse(
            actual_arr, np.array(ridge_preds, dtype=float)
        )
        ridge_metrics = ModelEvaluationMetrics(
            model_key="linear_regression_ml",
            model_label="Scikit-learn Ridge Regression",
            evaluated=True,
            mae=ridge_mae,
            rmse=ridge_rmse,
            predictions=ridge_preds,
        )

        # Select better model based strictly on test RMSE (MAE tie-breaker)
        if ridge_rmse < ma_rmse or (ridge_rmse == ma_rmse and ridge_mae < ma_mae):
            better_key = "linear_regression_ml"
            better_label = ridge_metrics.model_label
            reason = (
                f"Ridge Regression achieved lower holdout error "
                f"(RMSE {ridge_rmse:.4f}, MAE {ridge_mae:.4f}) than Moving Average "
                f"(RMSE {ma_rmse:.4f}, MAE {ma_mae:.4f}) across {len(test_dates)} test days."
            )
        elif ma_rmse < ridge_rmse or (ma_rmse == ridge_rmse and ma_mae < ridge_mae):
            better_key = "moving_average"
            better_label = ma_metrics.model_label
            reason = (
                f"Moving Average Baseline achieved lower holdout error "
                f"(RMSE {ma_rmse:.4f}, MAE {ma_mae:.4f}) than Ridge Regression "
                f"(RMSE {ridge_rmse:.4f}, MAE {ridge_mae:.4f}) across {len(test_dates)} test days."
            )
        else:
            better_key = "moving_average"
            better_label = f"Tie ({ma_metrics.model_label} / {ridge_metrics.model_label})"
            reason = (
                f"Both models produced identical test RMSE ({ma_rmse:.4f}) and MAE ({ma_mae:.4f})."
            )
    else:
        ridge_metrics = ModelEvaluationMetrics(
            model_key="linear_regression_ml",
            model_label="Scikit-learn Ridge Regression",
            evaluated=False,
            skip_reason=(
                f"Training split has {len(train_dates)} record(s); minimum {MIN_RECORDS_FOR_ML} "
                "training observations required for Ridge Regression evaluation."
            ),
        )
        better_key = "moving_average"
        better_label = ma_metrics.model_label
        reason = (
            f"Only Moving Average Baseline could be evaluated (RMSE {ma_rmse:.4f}, MAE {ma_mae:.4f}) "
            f"because training split had {len(train_dates)} < {MIN_RECORDS_FOR_ML} observations."
        )

    notes = [
        f"Chronological split: first {len(train_dates)} observation(s) used strictly for training; final {len(test_dates)} observation(s) reserved for testing.",
        "No random shuffling was performed and no test observations leaked into training or moving-average windows.",
        "Model comparison is ranked by holdout RMSE with MAE as tie-breaker.",
    ]

    return ForecastEvaluationResult(
        product_id=product.id,
        sku=product.sku,
        product_name=product.name,
        has_sufficient_data=True,
        total_records=n_total,
        train_size=len(train_dates),
        test_size=len(test_dates),
        train_date_range={
            "start": train_dates[0].isoformat(),
            "end": train_dates[-1].isoformat(),
        },
        test_date_range={
            "start": test_dates[0].isoformat(),
            "end": test_dates[-1].isoformat(),
        },
        test_dates=test_dates,
        actual_values=test_values,
        moving_average=ma_metrics,
        ridge_regression=ridge_metrics,
        better_model=better_key,
        better_model_label=better_label,
        selection_reason=reason,
        methodology_notes=notes,
    )
