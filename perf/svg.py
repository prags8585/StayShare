"""Tiny dependency-free SVG charts for the performance report (same palette as the dashboards).

Grouped bars and lines on ONE y-axis, light grid, thin marks, legend when there are two or more series, value labels
only on bars (selective), a title and axis label. Good enough for a report; not a plotting library.
"""

from __future__ import annotations

from html import escape

SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e7e6e1"


def _nice(v: float) -> float:
    if v <= 0:
        return 1.0
    import math

    e = 10 ** math.floor(math.log10(v))
    for m in (1, 1.2, 1.6, 2, 2.5, 4, 5, 8, 10):  # each divides into 4 readable ticks
        if v <= m * e:
            return m * e
    return 10 * e


def _frame(title: str, ylabel: str, w: int, h: int, ymax: float, legend: list[str]) -> list[str]:
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
           f'font-family="Helvetica, Arial, sans-serif">', f'<rect width="{w}" height="{h}" fill="#fcfcfb"/>',
           f'<text x="16" y="24" font-size="15" font-weight="600" fill="{INK}">{escape(title)}</text>',
           f'<text x="16" y="42" font-size="11" fill="{MUTED}">{escape(ylabel)}</text>']
    x0, y0, y1 = 64, h - 48, 60
    for i in range(5):
        v = ymax * i / 4
        y = y0 - (y0 - y1) * i / 4
        out.append(f'<line x1="{x0}" x2="{w - 16}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}"/>')
        out.append(f'<text x="{x0 - 6}" y="{y + 4:.1f}" font-size="10" text-anchor="end" fill="{MUTED}">'
                   f'{v:,.0f}</text>' if ymax >= 20 else
                   f'<text x="{x0 - 6}" y="{y + 4:.1f}" font-size="10" text-anchor="end" fill="{MUTED}">{v:.2g}</text>')
    if len(legend) > 1:
        lx = x0
        for i, name in enumerate(legend):
            out.append(f'<rect x="{lx}" y="{h - 18}" width="10" height="10" rx="2" fill="{SERIES[i]}"/>')
            out.append(f'<text x="{lx + 14}" y="{h - 9}" font-size="11" fill="{INK}">{escape(name)}</text>')
            lx += 24 + 7 * len(name)
    return out


def bars(path: str, title: str, ylabel: str, categories: list[str], series: dict[str, list[float | None]],
         w: int = 720, h: int = 340, fmt: str = "{:,.0f}") -> None:
    vals = [v for s in series.values() for v in s if v is not None]
    ymax = _nice(max(vals) * 1.12 if vals else 1)
    out = _frame(title, ylabel, w, h, ymax, list(series))
    x0, y0, y1 = 64, h - 48, 60
    group = (w - 16 - x0) / max(1, len(categories))
    bw = min(42, group * 0.7 / max(1, len(series)))
    for ci, cat in enumerate(categories):
        gx = x0 + ci * group + (group - bw * len(series) - 2 * (len(series) - 1)) / 2
        for si, (_name, values) in enumerate(series.items()):
            v = values[ci]
            if v is None:
                continue
            bh = (y0 - y1) * v / ymax
            x = gx + si * (bw + 2)
            out.append(f'<path d="M{x:.1f},{y0} v{-max(bh - 4, 0):.1f} q0,-4 4,-4 h{bw - 8:.1f} q4,0 4,4 '
                       f'v{max(bh - 4, 0):.1f} z" fill="{SERIES[si]}"><title>{escape(cat)}: {v}</title></path>')
            out.append(f'<text x="{x + bw / 2:.1f}" y="{y0 - bh - 5:.1f}" font-size="10" text-anchor="middle" '
                       f'fill="{INK}">{fmt.format(v)}</text>')
        out.append(f'<text x="{x0 + ci * group + group / 2:.1f}" y="{y0 + 16}" font-size="11" text-anchor="middle" '
                   f'fill="{MUTED}">{escape(cat)}</text>')
    out.append(f'<line x1="{x0}" x2="{w - 16}" y1="{y0}" y2="{y0}" stroke="{MUTED}"/></svg>')
    open(path, "w").write("\n".join(out))


def lines(path: str, title: str, ylabel: str, xs: list[str], series: dict[str, list[float | None]],
          w: int = 720, h: int = 340) -> None:
    vals = [v for s in series.values() for v in s if v is not None]
    ymax = _nice(max(vals) * 1.12 if vals else 1)
    out = _frame(title, ylabel, w, h, ymax, list(series))
    x0, y0, y1 = 64, h - 48, 60
    step = (w - 40 - x0) / max(1, len(xs) - 1)
    for i, x in enumerate(xs):
        out.append(f'<text x="{x0 + 12 + i * step:.1f}" y="{y0 + 16}" font-size="11" text-anchor="middle" '
                   f'fill="{MUTED}">{escape(x)}</text>')
    for si, (name, values) in enumerate(series.items()):
        pts = [(x0 + 12 + i * step, y0 - (y0 - y1) * v / ymax) for i, v in enumerate(values) if v is not None]
        out.append(f'<polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in pts)}" fill="none" '
                   f'stroke="{SERIES[si]}" stroke-width="2"/>')
        for (a, b), v in zip(pts, [v for v in values if v is not None], strict=True):
            out.append(f'<circle cx="{a:.1f}" cy="{b:.1f}" r="4" fill="{SERIES[si]}" stroke="#fcfcfb" '
                       f'stroke-width="2"><title>{escape(name)}: {v}</title></circle>')
    out.append(f'<line x1="{x0}" x2="{w - 16}" y1="{y0}" y2="{y0}" stroke="{MUTED}"/></svg>')
    open(path, "w").write("\n".join(out))
