FONT = "MartianMono NFP Cond"
RADIUS = "6px"

COLORS = {
    "bg": "#303536",
    "border": "#7c7064",
    "fg": "#d4be98",
    "yellow": "#fabd2f",
    "red": "#c14a4a",
    "green": "#8ec07c",
    "purple": "#d3869b",
    "orange": "#fe8019",
}


def rgba(hex_color, alpha):
    h = hex_color.lstrip("#")
    return f"rgba({int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)}, {alpha})"


def build_css():
    c = COLORS
    fg, bg, border = c["fg"], c["bg"], c["border"]
    return f"""
window.ycal-shield, window.ycal-popup {{
    background: none;
    box-shadow: none;
    border: none;
}}
/* fully transparent surfaces may not receive input */
window.ycal-shield {{ background-color: rgba(0, 0, 0, 0.01); }}

.ycal-card, .ycal-card * {{
    font-family: "{FONT}";
    font-size: 12px;
    font-weight: 500;
    color: {fg};
    text-shadow: none;
}}
.ycal-card {{
    background-color: {bg};
    border: 2px solid {border};
    border-radius: {RADIUS};
    padding: 8px;
}}
.ycal-card button {{
    background: none;
    border: 1px solid transparent;
    border-radius: {RADIUS};
    box-shadow: none;
    outline: none;
    min-height: 0;
    min-width: 0;
    padding: 1px 6px;
}}
.ycal-card button:hover {{ background-color: {rgba(fg, 0.08)}; }}
.ycal-card button:active {{ background-color: {rgba(fg, 0.16)}; }}
.ycal-card button:disabled {{ opacity: 0.5; }}

.ycal-card .ycal-btn {{ border-color: {border}; padding: 2px 8px; }}
.ycal-card .ycal-btn:hover {{ border-color: {c["yellow"]}; }}
.ycal-card .ycal-btn.ycal-warn {{ border-color: {c["red"]}; }}
.ycal-card .ycal-btn.ycal-warn label {{ color: {c["red"]}; }}
.ycal-card .ycal-icon {{ padding: 0 6px; }}

.ycal-card .ycal-month {{ font-weight: 800; color: {c["yellow"]}; }}
.ycal-card .ycal-weekday {{ font-size: 11px; color: {rgba(fg, 0.5)}; }}
.ycal-card .ycal-weekday.ycal-weekend {{ color: {rgba(c["orange"], 0.8)}; }}

.ycal-card .ycal-day {{ padding: 0; min-width: 30px; min-height: 26px; }}
.ycal-card .ycal-day.ycal-weekend label {{ color: {c["orange"]}; }}
.ycal-card .ycal-day.ycal-other {{ opacity: 0.3; }}
.ycal-card .ycal-day.ycal-today {{ background-color: {rgba(c["yellow"], 0.18)}; }}
.ycal-card .ycal-day.ycal-today label {{ color: {c["yellow"]}; font-weight: 800; }}
.ycal-card .ycal-day.ycal-selected {{ border-color: {c["yellow"]}; }}

.ycal-card .ycal-mark {{ min-height: 2px; border-radius: 1px; }}
.ycal-card .ycal-dot {{ min-width: 6px; min-height: 6px; border-radius: 3px; }}
.ycal-card .ycal-event {{ background-color: {c["purple"]}; }}
.ycal-card .ycal-task {{ background-color: {c["red"]}; }}
.ycal-card .ycal-done {{ background-color: {c["green"]}; }}

.ycal-card .ycal-sep {{ background-color: {rgba(border, 0.6)}; min-width: 1px; margin: 0 8px; }}
.ycal-card .ycal-heading {{ font-weight: 800; color: {c["yellow"]}; }}
.ycal-card .ycal-dim {{ color: {rgba(fg, 0.55)}; }}
.ycal-card .ycal-small {{ font-size: 11px; }}

.ycal-card .ycal-row {{ padding: 2px 4px; }}
.ycal-card .ycal-time {{ font-size: 11px; color: {rgba(fg, 0.6)}; }}
.ycal-card .ycal-done-title {{ color: {rgba(fg, 0.45)}; }}

.ycal-card .ycal-check {{ min-width: 18px; min-height: 18px; padding: 0; border-color: {rgba(fg, 0.3)}; }}
.ycal-card .ycal-check label {{ color: transparent; font-size: 10px; }}
.ycal-card .ycal-check:hover {{ border-color: {c["green"]}; }}
.ycal-card .ycal-check:hover label {{ color: {rgba(c["green"], 0.6)}; }}
.ycal-card .ycal-check.ycal-checked {{ border-color: {c["green"]}; background-color: {rgba(c["green"], 0.15)}; }}
.ycal-card .ycal-check.ycal-checked label {{ color: {c["green"]}; }}

.ycal-card .ycal-title {{ font-size: 13px; font-weight: 800; color: {c["yellow"]}; }}
.ycal-card .ycal-key {{ font-size: 11px; color: {rgba(fg, 0.55)}; margin-top: 6px; }}
.ycal-card .ycal-link {{ padding: 1px 4px; }}
.ycal-card .ycal-link label {{ color: {c["orange"]}; }}

.ycal-card .ycal-status {{ font-size: 11px; color: {rgba(fg, 0.55)}; }}
.ycal-card .ycal-status.ycal-error {{ color: {c["red"]}; }}

.ycal-card scrollbar {{ background: none; border: none; }}
.ycal-card scrollbar slider {{ background-color: {rgba(border, 0.8)}; min-width: 4px; border-radius: 2px; }}

@keyframes ycal-pulse {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.3; }} }}
.ycal-card .ycal-busy {{ animation: ycal-pulse 0.7s ease-in-out infinite; }}
"""
