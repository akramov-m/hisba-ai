"""Human-readable summary of an evaluation run."""

from hisba_ai.evaluation.runner import EvalReport


def _pct(value: float | None) -> str:
    return f"{value:.1%}" if value is not None else "n/a"


def format_report(report: EvalReport) -> str:
    s = report.summary
    lines = [
        f"cases: {s.cases}  passed: {s.passed}  accuracy: {_pct(s.case_accuracy)}",
        f"models: {', '.join(s.models) or 'n/a'}  prompts: {', '.join(s.prompt_versions) or 'n/a'}",
        f"extraction failures: {s.extraction_failures}  rejected images: {s.rejected_images}  "
        f"hallucinated values: {s.hallucinations}",
        f"avg confidence when right: {_pct(s.avg_confidence_when_right)}  "
        f"when wrong: {_pct(s.avg_confidence_when_wrong)}",
        "",
        "per field accuracy:",
        *(f"  {name:<22}{_pct(v)}" for name, v in s.field_accuracy.items()),
    ]
    failed = [c for c in report.cases if not c.passed]
    if failed:
        lines += ["", "failed cases:"]
        for c in failed:
            lines.append(f"  {c.name}: {c.outcome}" + (f" ({c.error})" if c.error else ""))
            lines += [
                f"      {f.field}: expected {f.expected!r}, got {f.actual!r}"
                for f in c.fields
                if not f.correct
            ]
    return "\n".join(lines)
