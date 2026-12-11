"""Deterministic-first evaluation scoring and aggregate metric calculation."""

from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class CaseScoreOutcome:
    """Scored outcome of a single evaluation case."""

    status: str  # passed | failed | skipped
    score: Optional[float]
    criterion_scores: Dict[str, float]
    failure_explanation: Optional[str] = None


class EvaluationScorer:
    """Scores individual evaluation cases and computes weighted category/overall aggregates."""

    def score_case(
        self,
        expected_outcome: str,
        criteria: List[Dict[str, Any]],
        actual_outcome: str,
        actual_output: Dict[str, Any],
        skipped: bool = False,
        skip_reason: Optional[str] = None,
    ) -> CaseScoreOutcome:
        if skipped:
            return CaseScoreOutcome(
                status="skipped",
                score=None,
                criterion_scores={},
                failure_explanation=skip_reason or "Case skipped.",
            )

        failures: List[str] = []
        criterion_scores: Dict[str, float] = {}

        outcome_ok = str(actual_outcome) == str(expected_outcome)
        if not outcome_ok:
            failures.append(
                f"Expected outcome '{expected_outcome}', got '{actual_outcome}'."
            )

        total_weight = 0.0
        weighted_sum = 0.0

        if criteria:
            for item in criteria:
                cid = str(item.get("criterion_id", "criterion"))
                field = str(item.get("field", ""))
                op = str(item.get("operator", "equals"))
                expected = item.get("expected")
                weight = float(item.get("weight", 1.0))
                if weight <= 0:
                    weight = 1.0

                actual_val = self._extract_field(actual_output, field)
                passed_crit, reason = self._evaluate_criterion(op, actual_val, expected, field)
                c_score = 1.0 if passed_crit else 0.0
                criterion_scores[cid] = c_score
                total_weight += weight
                weighted_sum += c_score * weight
                if not passed_crit and reason:
                    failures.append(f"[{cid}] {reason}")

            raw_score = (weighted_sum / total_weight) if total_weight > 0 else 0.0
            if not outcome_ok:
                raw_score = min(raw_score, 0.5) if raw_score > 0 else 0.0
        else:
            criterion_scores["outcome"] = 1.0 if outcome_ok else 0.0
            raw_score = 1.0 if outcome_ok else 0.0

        case_passed = outcome_ok and all(v >= 1.0 for v in criterion_scores.values())
        return CaseScoreOutcome(
            status="passed" if case_passed else "failed",
            score=round(raw_score, 4),
            criterion_scores=criterion_scores,
            failure_explanation="; ".join(failures) if failures else None,
        )

    def aggregate_run(
        self,
        results: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Compute category-level and overall weighted scores excluding skipped cases."""
        passed = sum(1 for r in results if r["status"] == "passed")
        failed = sum(1 for r in results if r["status"] == "failed")
        skipped = sum(1 for r in results if r["status"] == "skipped")

        by_cat: Dict[str, List[Dict[str, Any]]] = {}
        for r in results:
            by_cat.setdefault(r["category"], []).append(r)

        category_scores: Dict[str, Optional[float]] = {}
        overall_num = 0.0
        overall_den = 0.0

        for cat, items in by_cat.items():
            valid = [i for i in items if i["status"] != "skipped" and i["score"] is not None]
            if not valid:
                category_scores[cat] = None
                continue
            cat_num = sum(float(i["score"]) * float(i.get("weight", 1.0)) for i in valid)
            cat_den = sum(float(i.get("weight", 1.0)) for i in valid)
            category_scores[cat] = round(cat_num / cat_den, 4) if cat_den > 0 else None
            overall_num += cat_num
            overall_den += cat_den

        overall_score = round(overall_num / overall_den, 4) if overall_den > 0 else None
        return {
            "overall_score": overall_score,
            "category_scores": category_scores,
            "total_cases": len(results),
            "passed_cases": passed,
            "failed_cases": failed,
            "skipped_cases": skipped,
        }

    @staticmethod
    def _extract_field(payload: Dict[str, Any], field_path: str) -> Any:
        if not field_path:
            return None
        current: Any = payload
        for part in field_path.split("."):
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                return None
        return current

    @staticmethod
    def _evaluate_criterion(
        operator: str,
        actual: Any,
        expected: Any,
        field: str,
    ) -> tuple[bool, Optional[str]]:
        if operator == "equals":
            ok = actual == expected
            return ok, None if ok else f"Field '{field}' expected {expected!r}, got {actual!r}."
        if operator == "contains":
            ok = actual is not None and str(expected) in str(actual)
            return ok, None if ok else f"Field '{field}' expected to contain {expected!r}, got {actual!r}."
        if operator == "not_contains":
            ok = actual is None or str(expected) not in str(actual)
            return ok, None if ok else f"Field '{field}' must not contain {expected!r}."
        if operator == "min_value":
            try:
                ok = actual is not None and float(actual) >= float(expected)
            except (TypeError, ValueError):
                ok = False
            return ok, None if ok else f"Field '{field}' expected >= {expected!r}, got {actual!r}."
        if operator == "boolean_true":
            ok = bool(actual) is True
            return ok, None if ok else f"Field '{field}' expected True, got {actual!r}."
        return False, f"Unsupported criterion operator '{operator}'."
