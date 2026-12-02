"""Static charts for the warning PDF (matplotlib, object API: no pyplot global state).

Colours follow one fixed role each, and every coloured mark is also named by a text label, so
the charts read in black-and-white print too:
the site's price is blue, the shown "before" price is the critical red, the lowest price of the
30 days before (the legal "before" price) is green. Amounts are converted to float only to be
drawn; every number printed on a chart is formatted from the original ``Decimal``.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, tzinfo
from decimal import Decimal
from io import BytesIO

from matplotlib.dates import AutoDateLocator, DateFormatter, date2num
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MaxNLocator

from hisba_ai.application.warning_dossier import WarningDossier

TEXT = "#191919"
TEXT_2 = "#666666"
GRID = "#e6e6e6"
SURFACE = "#ffffff"
WINDOW = "#efefef"
PRICE = "#257de0"
CRITICAL = "#dc3c3d"
GOOD = "#008a17"
CONTEXT = "#9c9c9c"

type Money = Callable[[Decimal], str]


@dataclass(frozen=True, slots=True)
class ChartStyle:
    width_in: float = 7.0
    dpi: int = 200


def _grouped(value: float) -> str:
    return f"{value:,.0f}".replace(",", " ")


def _axes_style(fig: Figure) -> None:
    for ax in fig.axes:
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(CONTEXT)
        ax.tick_params(colors=TEXT_2, labelsize=7.5, length=0, pad=4)


def _png(fig: Figure) -> bytes:
    out = BytesIO()
    fig.savefig(out, format="png", facecolor=SURFACE, bbox_inches="tight", pad_inches=0.08)
    return out.getvalue()


def price_history_chart(
    dossier: WarningDossier, tz: tzinfo, money: Money, style: ChartStyle = ChartStyle()
) -> bytes:
    """Price on the site over time, the 30-day window, the promotion period, and the two
    reference levels (shown "before" price vs the lowest price of the 30 days before)."""
    p = dossier.warning.promotion
    e = dossier.warning.fake_discount.evidence
    a = dossier.report.analysis
    points = sorted(p.history, key=lambda pt: pt.at)
    fig = Figure(figsize=(style.width_in, 3.3), dpi=style.dpi)
    ax = fig.add_subplot()
    if not points:
        ax.text(0.5, 0.5, "Narx tarixi yo'q", ha="center", va="center", color=TEXT_2)
        ax.set_axis_off()
        return _png(fig)

    def local(at: datetime) -> float:
        # Matplotlib's date axis unit; the tick formatter shows it in the display timezone.
        return float(date2num(at))  # type: ignore[no-untyped-call]

    xs = [local(pt.at) for pt in points]
    ys = [float(pt.amount) for pt in points]
    end = local(p.ended_at or p.last_price.at)

    win = p.before_30_days
    ax.axvspan(local(win.start), local(win.end), color=WINDOW, zorder=0, lw=0)
    ax.axvspan(local(p.started_at), end, color=CRITICAL, alpha=0.10, zorder=0, lw=0)

    ax.step(xs, ys, where="post", color=PRICE, lw=2, zorder=3, solid_joinstyle="round")
    missing = [(x, y) for x, y, pt in zip(xs, ys, points, strict=True) if not pt.offered]
    if missing:
        ax.scatter(
            [x for x, _ in missing],
            [y for _, y in missing],
            s=22,
            facecolor=SURFACE,
            edgecolor=CONTEXT,
            lw=1.2,
            zorder=4,
            label="Sotuvda yo'q (hisobga olinmaydi)",
        )

    shown_old = p.first_price.old_amount or e.claimed_old_amount
    lowest = a.reference_price if a and a.reference_price is not None else e.lowest_price_before
    levels: list[float] = []
    if shown_old is not None:
        levels.append(float(shown_old))
        ax.axhline(float(shown_old), color=CRITICAL, lw=1.4, ls=(0, (5, 3)), zorder=2)
        ax.annotate(
            f"Ko'rsatilgan eski narx: {money(shown_old)}",
            (0.005, float(shown_old)),
            xycoords=("axes fraction", "data"),
            xytext=(0, 4),
            textcoords="offset points",
            fontsize=7.5,
            color=TEXT,
            va="bottom",
        )
    if lowest is not None:
        levels.append(float(lowest))
        ax.axhline(float(lowest), color=GOOD, lw=1.4, ls=(0, (5, 3)), zorder=2)
        ax.annotate(
            f"30 kundagi eng past narx: {money(lowest)}",
            (0.995, float(lowest)),
            xycoords=("axes fraction", "data"),
            xytext=(0, -4),
            textcoords="offset points",
            fontsize=7.5,
            color=TEXT,
            va="top",
            ha="right",
        )

    if e.raised_at is not None and e.raised_price is not None and e.raise_percent is not None:
        ax.annotate(
            f"Narx ko'tarildi: +{e.raise_percent.normalize():f}%",
            (local(e.raised_at), float(e.raised_price)),
            xytext=(-12, 16),
            textcoords="offset points",
            ha="right",
            fontsize=7.5,
            color=TEXT,
            arrowprops={"arrowstyle": "-|>", "color": TEXT_2, "lw": 0.9, "shrinkB": 3},
        )

    lo, hi = min([*ys, *levels]), max([*ys, *levels])
    pad = (hi - lo) * 0.18 or hi * 0.05
    ax.set_ylim(lo - pad, hi + pad)
    top = hi + pad
    ax.text(local(win.start), top, " 30 kunlik oyna", fontsize=7, color=TEXT_2, va="top")
    ax.text(local(p.started_at), top, " Aksiya", fontsize=7, color=CRITICAL, va="top")

    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: _grouped(v)))
    ax.yaxis.set_major_locator(MaxNLocator(5))
    ax.xaxis.set_major_locator(AutoDateLocator(minticks=5, maxticks=10))  # type: ignore[no-untyped-call]
    ax.xaxis.set_major_formatter(DateFormatter("%d.%m", tz=tz))  # type: ignore[no-untyped-call]
    ax.grid(axis="y", color=GRID, lw=0.8, zorder=1)
    ax.set_axisbelow(True)
    _axes_style(fig)
    if missing:
        ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), frameon=False, fontsize=7.5)
    return _png(fig)


def comparison_chart(
    dossier: WarningDossier, money: Money, style: ChartStyle = ChartStyle()
) -> bytes:
    """The four prices that decide the case, as bars starting at zero."""
    p = dossier.warning.promotion
    e = dossier.warning.fake_discount.evidence
    a = dossier.report.analysis
    lowest = a.reference_price if a and a.reference_price is not None else e.lowest_price_before
    rows: list[tuple[str, Decimal | None, str]] = [
        ("Ko'rsatilgan eski narx", p.first_price.old_amount or e.claimed_old_amount, CRITICAL),
        (
            "30 kundagi eng yuqori narx",
            p.before_30_days.max_amount or e.highest_price_before,
            CONTEXT,
        ),
        ("Aksiya narxi", p.first_price.amount, PRICE),
        ("30 kundagi eng past narx", lowest, GOOD),
    ]
    bars = [(label, value, color) for label, value, color in rows if value is not None]
    fig = Figure(figsize=(style.width_in, 0.55 * len(bars) + 0.5), dpi=style.dpi)
    ax = fig.add_subplot()
    positions = list(range(len(bars)))[::-1]
    values = [float(v) for _, v, _ in bars if v is not None]
    ax.barh(positions, values, height=0.58, color=[c for _, _, c in bars], zorder=2)
    top = max(values) if values else 1.0
    for y, (_, value, _) in zip(positions, bars, strict=True):
        if value is not None:
            ax.text(float(value) + top * 0.01, y, money(value), va="center", fontsize=8, color=TEXT)
    ax.set_yticks(positions, [label for label, _, _ in bars], fontsize=8, color=TEXT)
    ax.set_xlim(0, top * 1.22)
    ax.xaxis.set_visible(False)
    _axes_style(fig)
    ax.spines["bottom"].set_visible(False)
    ax.tick_params(axis="y", labelsize=8, colors=TEXT)
    return _png(fig)
