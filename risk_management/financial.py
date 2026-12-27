"""
Financial impact analytics service.

All monetary metrics strictly treat `Product.unit_price` as acquisition cost.
No selling prices or lost revenue figures are fabricated.
"""
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from inventory.models import Product
from risk_management.services import RiskAssessment, assess_all_products, assess_product_risk
from simulation.monte_carlo import MonteCarloInput, run_monte_carlo_simulation

EXCESS_STOCK_DAYS_THRESHOLD = 90
ANNUAL_HOLDING_COST_RATE = 0.20

FINANCIAL_FORMULAS = {
    "total_inventory_value": "sum(product.current_stock * product.unit_price) [actual recorded acquisition valuation]",
    "inventory_value_at_risk": "sum(product.current_stock * product.unit_price) for products classified High or Medium Risk [estimated]",
    "excess_inventory_value": (
        f"sum(max(0, product.current_stock - ({EXCESS_STOCK_DAYS_THRESHOLD} * effective_daily_demand)) "
        "* product.unit_price) [estimated]"
    ),
    "estimated_holding_cost_per_30d": (
        f"total_inventory_value * {ANNUAL_HOLDING_COST_RATE:.0%} * (30 / 365) [estimated carrying cost assumption]"
    ),
    "unmet_demand_acquisition_cost": "simulated_unmet_demand_units * product.unit_price [simulated exposure]",
    "total_scenario_financial_exposure": "unmet_demand_acquisition_cost + excess_inventory_value [simulated exposure]",
}


@dataclass
class ProductFinancialImpact:
    """Financial valuation and scenario exposure for a single product."""

    product_id: int
    sku: str
    product_name: str
    unit_acquisition_cost: float
    current_stock: int
    risk_level: str
    total_inventory_value: float
    inventory_value_at_risk: float
    excess_units: float
    excess_inventory_value: float
    scenario_exposures: List[Dict[str, Any]] = field(default_factory=list)
    data_notes: List[str] = field(default_factory=list)
    estimated_holding_cost_per_30d: float = 0.0


@dataclass
class PortfolioFinancialImpact:
    """Portfolio-wide financial impact summary with documented formulas."""

    product_count: int
    total_inventory_value: float
    high_risk_inventory_value: float
    medium_risk_inventory_value: float
    inventory_value_at_risk: float
    excess_inventory_value: float
    scenario_summaries: List[Dict[str, Any]]
    products: List[ProductFinancialImpact]
    formulas: Dict[str, str] = field(default_factory=lambda: dict(FINANCIAL_FORMULAS))
    data_quality_notes: List[str] = field(default_factory=list)
    estimated_holding_cost_per_30d: float = 0.0
    cost_classification: Dict[str, str] = field(
        default_factory=lambda: {
            "total_inventory_value": "actual_recorded_acquisition_cost",
            "inventory_value_at_risk": "estimated_exposure",
            "excess_inventory_value": "estimated_excess_capital",
            "estimated_holding_cost_per_30d": "estimated_assumption_20pct_annual",
            "scenario_exposures": "simulated_financial_exposure",
        }
    )


def _evaluate_product_financials(
    assessment: RiskAssessment,
    scenarios: List[Dict[str, Any]],
    iterations: int,
    duration_days: int,
    random_seed: int,
) -> ProductFinancialImpact:
    product = assessment.product
    unit_cost = float(product.unit_price)
    stock_val = round(product.current_stock * unit_cost, 2)
    value_at_risk = stock_val if assessment.risk_level in ("High", "Medium") else 0.0

    if assessment.effective_daily_demand > 0:
        threshold_units = EXCESS_STOCK_DAYS_THRESHOLD * assessment.effective_daily_demand
        excess_units = round(max(0.0, product.current_stock - threshold_units), 2)
    else:
        excess_units = 0.0

    excess_val = round(excess_units * unit_cost, 2)
    holding_30d = round(stock_val * ANNUAL_HOLDING_COST_RATE * (30.0 / 365.0), 2)

    data_notes: List[str] = []
    if unit_cost <= 0.0:
        data_notes.append("Unit acquisition cost (unit_price) is 0.00; monetary exposure evaluates to 0.00.")
    if assessment.effective_daily_demand <= 0.0 and product.current_stock > 0:
        data_notes.append(
            "Effective daily demand is 0.00; excess-stock threshold cannot be computed from consumption rate."
        )

    scenario_exposures: List[Dict[str, Any]] = []
    for sc in scenarios:
        mc_res = run_monte_carlo_simulation(
            product,
            MonteCarloInput(
                demand_increase_pct=sc["demand_increase_pct"],
                supplier_delay_days=sc["supplier_delay_days"],
                duration_days=duration_days,
                iterations=iterations,
                random_seed=random_seed,
            ),
        )
        unmet_acq_cost = mc_res.estimated_financial_exposure["average_unmet_demand_cost"]
        p95_unmet_cost = mc_res.estimated_financial_exposure["p95_unmet_demand_cost"]
        scenario_exposures.append(
            {
                "scenario_name": sc["name"],
                "demand_increase_pct": sc["demand_increase_pct"],
                "supplier_delay_days": sc["supplier_delay_days"],
                "stockout_probability": mc_res.stockout_probability,
                "average_unmet_demand": mc_res.average_unmet_demand,
                "unmet_demand_acquisition_cost": unmet_acq_cost,
                "p95_unmet_demand_acquisition_cost": p95_unmet_cost,
                "total_financial_exposure": round(unmet_acq_cost + excess_val, 2),
            }
        )

    return ProductFinancialImpact(
        product_id=product.id,
        sku=product.sku,
        product_name=product.name,
        unit_acquisition_cost=round(unit_cost, 2),
        current_stock=product.current_stock,
        risk_level=assessment.risk_level,
        total_inventory_value=stock_val,
        inventory_value_at_risk=value_at_risk,
        excess_units=excess_units,
        excess_inventory_value=excess_val,
        scenario_exposures=scenario_exposures,
        data_notes=data_notes,
        estimated_holding_cost_per_30d=holding_30d,
    )


def analyze_financial_impact(
    *,
    product: Optional[Product] = None,
    workspace=None,
    demand_increase_pct: float = 25.0,
    supplier_delay_days: int = 5,
    duration_days: int = 30,
    iterations: int = 250,
    random_seed: int = 42,
) -> PortfolioFinancialImpact:
    """
    Compute valuation, value at risk, excess inventory value, and unmet-demand
    acquisition cost across baseline and disruption scenarios.
    """
    scenarios = [
        {"name": "Baseline (No Shock)", "demand_increase_pct": 0.0, "supplier_delay_days": 0},
        {
            "name": "Configured Scenario",
            "demand_increase_pct": float(demand_increase_pct),
            "supplier_delay_days": int(supplier_delay_days),
        },
        {"name": "Severe Disruption (+50% Demand, +14d Delay)", "demand_increase_pct": 50.0, "supplier_delay_days": 14},
    ]

    if product is not None:
        assessments = [assess_product_risk(product)]
    else:
        assessments = assess_all_products(workspace=workspace)

    product_impacts: List[ProductFinancialImpact] = []
    data_quality_notes: List[str] = []

    total_val = 0.0
    high_risk_val = 0.0
    med_risk_val = 0.0
    excess_val = 0.0
    holding_val_30d = 0.0

    scenario_totals: Dict[str, Dict[str, float]] = {
        sc["name"]: {
            "unmet_demand_acquisition_cost": 0.0,
            "p95_unmet_demand_acquisition_cost": 0.0,
            "total_financial_exposure": 0.0,
            "products_with_stockout_risk": 0,
        }
        for sc in scenarios
    }

    for assessment in assessments:
        imp = _evaluate_product_financials(
            assessment=assessment,
            scenarios=scenarios,
            iterations=iterations,
            duration_days=duration_days,
            random_seed=random_seed,
        )
        product_impacts.append(imp)
        total_val += imp.total_inventory_value
        if imp.risk_level == "High":
            high_risk_val += imp.total_inventory_value
        elif imp.risk_level == "Medium":
            med_risk_val += imp.total_inventory_value
        excess_val += imp.excess_inventory_value
        holding_val_30d += imp.estimated_holding_cost_per_30d

        if imp.unit_acquisition_cost <= 0.0:
            data_quality_notes.append(f"{imp.sku}: unit_price is 0.00.")

        for sc_exp in imp.scenario_exposures:
            bucket = scenario_totals[sc_exp["scenario_name"]]
            bucket["unmet_demand_acquisition_cost"] += sc_exp["unmet_demand_acquisition_cost"]
            bucket["p95_unmet_demand_acquisition_cost"] += sc_exp["p95_unmet_demand_acquisition_cost"]
            bucket["total_financial_exposure"] += sc_exp["total_financial_exposure"]
            if sc_exp["stockout_probability"] > 0:
                bucket["products_with_stockout_risk"] += 1

    if not assessments:
        data_quality_notes.append("No products found in database; financial totals are 0.00.")

    scenario_summaries = [
        {
            "scenario_name": sc["name"],
            "demand_increase_pct": sc["demand_increase_pct"],
            "supplier_delay_days": sc["supplier_delay_days"],
            "duration_days": duration_days,
            "iterations": iterations,
            "unmet_demand_acquisition_cost": round(
                scenario_totals[sc["name"]]["unmet_demand_acquisition_cost"], 2
            ),
            "p95_unmet_demand_acquisition_cost": round(
                scenario_totals[sc["name"]]["p95_unmet_demand_acquisition_cost"], 2
            ),
            "total_financial_exposure": round(
                scenario_totals[sc["name"]]["total_financial_exposure"], 2
            ),
            "products_with_stockout_risk": scenario_totals[sc["name"]][
                "products_with_stockout_risk"
            ],
        }
        for sc in scenarios
    ]

    return PortfolioFinancialImpact(
        product_count=len(product_impacts),
        total_inventory_value=round(total_val, 2),
        high_risk_inventory_value=round(high_risk_val, 2),
        medium_risk_inventory_value=round(med_risk_val, 2),
        inventory_value_at_risk=round(high_risk_val + med_risk_val, 2),
        excess_inventory_value=round(excess_val, 2),
        scenario_summaries=scenario_summaries,
        products=product_impacts,
        data_quality_notes=data_quality_notes,
        estimated_holding_cost_per_30d=round(holding_val_30d, 2),
    )
