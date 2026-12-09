"""Deterministic capability scores and financial estimates."""

from decimal import Decimal, ROUND_HALF_UP, localcontext
from fractions import Fraction

from graphmind.graph.queries import Assignment
from graphmind.models.analysis import Evidence
from graphmind.models.decisions import CapabilityComparison, FinancialEstimate


def decimal_ratio(ratio: Fraction) -> Decimal:
    with localcontext() as context:
        context.prec = 50
        return Decimal(ratio.numerator) / Decimal(ratio.denominator)


def compare_capabilities(
    source: dict[str, Assignment], target: dict[str, Assignment]
) -> CapabilityComparison:
    shared = source.keys() & target.keys()
    union = source | target
    shared_weight = sum(union[key].record.source_record["weight"] for key in shared)
    union_weight = sum(item.record.source_record["weight"] for item in union.values())
    source_weight = sum(item.record.source_record["weight"] for item in source.values())
    overlap = coverage = overlap_percent = coverage_percent = None
    if source_weight and union_weight:
        overlap = decimal_ratio(Fraction(shared_weight, union_weight))
        coverage = decimal_ratio(Fraction(shared_weight, source_weight))
        with localcontext() as context:
            context.prec = 50
            overlap_percent = (overlap * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            coverage_percent = (coverage * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)

    references = {
        reference for assignment in (*source.values(), *target.values())
        for reference in (assignment.record.evidence_id, assignment.link.evidence_id)
    }
    return CapabilityComparison(
        tuple(sorted(source)), tuple(sorted(target)), tuple(sorted(shared)), overlap, coverage,
        overlap_percent, coverage_percent, shared_weight, union_weight, source_weight,
        tuple(sorted(source.keys() - target.keys())), tuple(sorted(references)),
    )


def financial_estimate(source: Evidence, option: Evidence | None) -> FinancialEstimate:
    option_data = option.source_record if option else {}
    gross = source.source_record["annual_run_cost_usd"]
    incremental = option_data.get("target_incremental_annual_cost_usd")
    migration = option_data.get("one_time_migration_cost_usd")
    reasons = {}
    if gross is None:
        reasons["gross_avoided_annual_cost_usd"] = "UNKNOWN_SOURCE_COST"
    if incremental is None:
        reasons["target_incremental_annual_cost_usd"] = "UNKNOWN_INCREMENTAL_COST" if option else "MISSING_MIGRATION_OPTION"
    if migration is None:
        reasons["one_time_migration_cost_usd"] = "UNKNOWN_MIGRATION_COST" if option else "MISSING_MIGRATION_OPTION"

    net = benefit = None
    payback = None
    with localcontext() as context:
        context.prec = 50
        if gross is not None and incremental is not None:
            net = Decimal(gross) - Decimal(incremental)
        else:
            reasons["net_annual_savings_usd"] = "UNKNOWN_ANNUAL_COST_INPUTS"

        if net is not None and migration is not None:
            benefit = 3 * net - Decimal(migration)
        else:
            reasons["three_year_net_benefit_usd"] = "UNKNOWN_FINANCIAL_INPUTS"

        if net is not None and net <= 0:
            reasons["payback_months_display"] = "NO_POSITIVE_SAVINGS"
        elif net is None or migration is None:
            reasons["payback_months_display"] = "UNKNOWN_FINANCIAL_INPUTS"
        else:
            payback = (12 * Decimal(migration) / net).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)

    return FinancialEstimate(
        "USD", gross, incremental, int(net) if net is not None else None, migration, payback,
        int(benefit) if benefit is not None else None, reasons,
        (
            "Estimated savings assume full retirement of the source application.",
            "Recurring costs include the incremental cost of the target.",
            "The three-year estimate is undiscounted and excludes tax and contractual penalties.",
        ),
        (source.evidence_id, option.evidence_id) if option else (source.evidence_id,),
    )
