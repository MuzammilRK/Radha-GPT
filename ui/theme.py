"""The RADHA visual system: palette, injected CSS and small HTML components.

Streamlit ships a light, undifferentiated look; this module replaces it with a
deep-space console: aurora background, glass panels, gradient typography and
depth on hover. Everything is plain CSS injected once per rerun, so it costs
nothing at runtime and degrades cleanly when animations are switched off.

Accessibility is a first-class part of the theme, not an afterthought:
``inject()`` takes the user's preferences and emits higher contrast, larger
type, reduced motion, and visible focus rings.
"""

from __future__ import annotations

import streamlit as st

PALETTE = {
    "void": "#05060d",
    "surface": "#0b0e1b",
    "panel": "#111528",
    "line": "rgba(148,163,255,0.14)",
    "text": "#e8ebff",
    "muted": "#98a2c8",
    "violet": "#7c5cff",
    "cyan": "#22d3ee",
    "pink": "#ff5ca8",
    "green": "#34d399",
    "amber": "#fbbf24",
    "red": "#f87171",
}

TONE = {
    "ok": ("#34d399", "rgba(52,211,153,0.14)", "rgba(52,211,153,0.4)"),
    "warn": ("#fbbf24", "rgba(251,191,36,0.14)", "rgba(251,191,36,0.4)"),
    "bad": ("#f87171", "rgba(248,113,113,0.14)", "rgba(248,113,113,0.4)"),
    "info": ("#22d3ee", "rgba(34,211,238,0.14)", "rgba(34,211,238,0.4)"),
    "idle": ("#98a2c8", "rgba(148,163,255,0.10)", "rgba(148,163,255,0.28)"),
}

STATUS_TONE = {
    "completed": "ok",
    "passed": "ok",
    "running": "info",
    "verifying": "info",
    "recovering": "warn",
    "awaiting_approval": "warn",
    "awaiting_plan_approval": "warn",
    "blocked": "bad",
    "failed": "bad",
    "cancelled": "idle",
    "draft": "idle",
    "pending": "idle",
    "ready": "info",
    "needs_review": "warn",
    "skipped": "idle",
}

STATUS_DOT = {
    "ok": "●",
    "warn": "◆",
    "bad": "▲",
    "info": "◉",
    "idle": "○",
}


def inject(accessibility: dict[str, str] | None = None) -> None:
    flags = accessibility or {}
    high_contrast = str(flags.get("a11y_contrast", "false")).lower() == "true"
    large_text = str(flags.get("a11y_large_text", "false")).lower() == "true"
    reduce_motion = str(flags.get("a11y_reduce_motion", "false")).lower() == "true"
    screen_reader = str(flags.get("a11y_screen_reader", "false")).lower() == "true"

    text_color = "#ffffff" if high_contrast else PALETTE["text"]
    muted_color = "#c7cff0" if high_contrast else PALETTE["muted"]
    line_color = "rgba(190,205,255,0.42)" if high_contrast else PALETTE["line"]
    base_size = "17px" if large_text else "15px"
    heading_scale = "1.12" if large_text else "1"
    motion = "0s" if reduce_motion else ""

    st.markdown(
        f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;600&display=swap');

:root {{
  --void: {PALETTE["void"]};
  --surface: {PALETTE["surface"]};
  --panel: {PALETTE["panel"]};
  --line: {line_color};
  --text: {text_color};
  --muted: {muted_color};
  --violet: {PALETTE["violet"]};
  --cyan: {PALETTE["cyan"]};
  --pink: {PALETTE["pink"]};
  --green: {PALETTE["green"]};
  --amber: {PALETTE["amber"]};
  --red: {PALETTE["red"]};
  --radius: 18px;
  --font-display: 'Space Grotesk', 'Segoe UI', sans-serif;
  --font-body: 'Inter', 'Segoe UI', sans-serif;
  --font-mono: 'JetBrains Mono', ui-monospace, monospace;
}}

html, body, .stApp, [class*="css"] {{
  font-family: var(--font-body);
  color: var(--text);
  font-size: {base_size};
}}

.stApp {{
  background:
    radial-gradient(1200px 700px at 12% -10%, rgba(124,92,255,0.22), transparent 60%),
    radial-gradient(900px 600px at 92% 4%, rgba(34,211,238,0.14), transparent 60%),
    radial-gradient(800px 700px at 60% 110%, rgba(255,92,168,0.10), transparent 62%),
    linear-gradient(180deg, #05060d 0%, #070a14 48%, #05060d 100%);
  background-attachment: fixed;
}}

.stApp::before {{
  content: "";
  position: fixed;
  inset: -25%;
  pointer-events: none;
  background:
    radial-gradient(closest-side, rgba(124,92,255,0.20), transparent 70%) 30% 32% / 34% 34% no-repeat,
    radial-gradient(closest-side, rgba(34,211,238,0.16), transparent 70%) 70% 58% / 30% 30% no-repeat,
    radial-gradient(closest-side, rgba(255,92,168,0.12), transparent 70%) 46% 78% / 26% 26% no-repeat;
  filter: blur(20px);
  animation: radha-drift 28s ease-in-out infinite alternate {motion};
  opacity: .9;
  z-index: 0;
}}
@keyframes radha-drift {{
  0%   {{ transform: translate3d(-2%, -1%, 0) scale(1); }}
  50%  {{ transform: translate3d(2%, 2%, 0) scale(1.06); }}
  100% {{ transform: translate3d(-1%, 3%, 0) scale(1.02); }}
}}

.stApp::after {{
  content: "";
  position: fixed;
  inset: 0;
  pointer-events: none;
  background-image: radial-gradient(rgba(255,255,255,0.055) 1px, transparent 1px);
  background-size: 3px 3px;
  opacity: .22;
  z-index: 0;
}}

[data-testid="stAppViewContainer"] > .main,
[data-testid="stSidebar"] {{ position: relative; z-index: 1; }}
[data-testid="stHeader"] {{ background: transparent; }}
[data-testid="stToolbar"] {{ right: 1rem; }}
#MainMenu, footer {{ visibility: hidden; }}

.block-container {{ padding-top: 2.2rem; padding-bottom: 4rem; max-width: 1380px; }}

h1, h2, h3, h4, .radha-title {{
  font-family: var(--font-display) !important;
  letter-spacing: -0.02em;
  color: var(--text);
}}
h1 {{ font-size: calc(2rem * {heading_scale}); font-weight: 600; }}
h2 {{ font-size: calc(1.35rem * {heading_scale}); font-weight: 600; }}
h3 {{ font-size: calc(1.1rem * {heading_scale}); font-weight: 600; }}
p, li, label, .stMarkdown {{ color: var(--text); }}
[data-testid="stCaptionContainer"], .stCaption, small {{ color: var(--muted) !important; }}
code, pre, kbd {{ font-family: var(--font-mono) !important; }}

/* -------------------------------------------------------------- sidebar */
[data-testid="stSidebar"] {{
  background: linear-gradient(180deg, rgba(10,13,26,0.94), rgba(6,8,16,0.98));
  border-right: 1px solid var(--line);
  backdrop-filter: blur(18px);
}}
[data-testid="stSidebar"] .block-container {{ padding-top: 1.4rem; }}
[data-testid="stSidebar"] .stRadio > div {{ gap: 2px; }}
[data-testid="stSidebar"] .stRadio label {{
  border-radius: 12px;
  padding: 9px 12px;
  border: 1px solid transparent;
  transition: background .18s ease, border-color .18s ease, transform .18s ease;
  cursor: pointer;
}}
[data-testid="stSidebar"] .stRadio label:hover {{
  background: rgba(124,92,255,0.12);
  border-color: rgba(124,92,255,0.28);
  transform: translateX(2px);
}}
[data-testid="stSidebar"] [data-testid="stRadioOption"] > div:first-of-type > div:first-of-type {{
  width: 9px; height: 9px; flex: 0 0 9px; border-radius: 50%;
  border: 1px solid rgba(148,163,255,0.45); background: transparent;
  margin-right: 12px;
}}
[data-testid="stSidebar"] [data-testid="stRadioOption"] > div:first-of-type > div:first-of-type > div {{
  display: none;
}}
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked) {{
  background: linear-gradient(110deg, rgba(124,92,255,0.34), rgba(34,211,238,0.16));
  border-color: rgba(124,92,255,0.55);
  box-shadow: 0 8px 24px -18px rgba(124,92,255,0.9);
}}
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked) > div:first-of-type > div:first-of-type {{
  background: var(--cyan); border-color: var(--cyan);
  box-shadow: 0 0 10px rgba(34,211,238,0.85);
}}
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked) p {{
  color: #ffffff; font-weight: 600;
}}
[data-testid="stSidebar"] hr {{ border-color: var(--line); }}

/* -------------------------------------------------------------- buttons */
.stButton > button, .stDownloadButton > button, .stFormSubmitButton > button {{
  font-family: var(--font-display);
  font-weight: 600;
  border-radius: 12px;
  border: 1px solid rgba(148,163,255,0.28);
  background: linear-gradient(180deg, rgba(28,34,60,0.95), rgba(16,20,38,0.95));
  color: var(--text);
  padding: .5rem 1.05rem;
  transition: transform .16s ease, box-shadow .2s ease, border-color .2s ease {motion};
  box-shadow: 0 1px 0 rgba(255,255,255,0.05) inset;
}}
.stButton > button:hover, .stDownloadButton > button:hover {{
  transform: translateY(-2px);
  border-color: rgba(124,92,255,0.85);
  box-shadow: 0 0 22px rgba(124,92,255,0.75), 0 12px 34px -12px rgba(34,211,238,0.6);
}}
.stButton > button:active, .stDownloadButton > button:active, .stFormSubmitButton > button:active {{
  transform: translateY(1px) scale(0.98);
  box-shadow: 0 0 12px rgba(124,92,255,0.55) inset;
}}
.stButton > button:focus-visible, .stDownloadButton > button:focus-visible,
.stFormSubmitButton > button:focus-visible,
input:focus-visible, textarea:focus-visible, [tabindex]:focus-visible {{
  outline: 3px solid var(--cyan);
  outline-offset: 2px;
}}
[data-testid="stBaseButton-primary"],
[data-testid="stBaseButton-primaryFormSubmit"],
[data-testid="stBaseButton-primaryFormSubmit"] button,
.stButton > button[kind="primary"],
.stFormSubmitButton > button[kind="primary"],
button[kind="primaryFormSubmit"] {{
  background: linear-gradient(120deg, #7c5cff 0%, #a855f7 45%, #22d3ee 100%) !important;
  color: #06070f !important;
  border: none !important;
  box-shadow: 0 14px 40px -16px rgba(124,92,255,0.9);
}}
[data-testid="stBaseButton-primary"]:hover,
[data-testid="stBaseButton-primaryFormSubmit"]:hover,
button[kind="primaryFormSubmit"]:hover {{ filter: brightness(1.07); transform: translateY(-1px); }}

/* -------------------------------------------------------------- inputs */
.stTextInput input, .stTextArea textarea, .stNumberInput input, .stDateInput input {{
  background: rgba(9,12,24,0.9) !important;
  border: 1px solid var(--line) !important;
  border-radius: 12px !important;
  color: var(--text) !important;
  font-family: var(--font-body) !important;
}}
.stTextInput input:focus, .stTextArea textarea:focus {{
  border-color: rgba(124,92,255,0.75) !important;
  box-shadow: 0 0 0 3px rgba(124,92,255,0.18) !important;
}}
[data-baseweb="select"] > div, [data-baseweb="popover"], [data-baseweb="menu"] {{
  background: #0e1223 !important;
  border-color: var(--line) !important;
  border-radius: 12px !important;
  color: var(--text) !important;
}}
[data-testid="stFileUploaderDropzone"], [data-testid="stAudioInput"] {{
  background: linear-gradient(160deg, rgba(18,22,40,0.85), rgba(9,12,23,0.9));
  border: 1px dashed rgba(124,92,255,0.45);
  border-radius: 16px;
  transition: border-color .2s ease, box-shadow .2s ease;
}}
[data-testid="stFileUploaderDropzone"]:hover {{
  border-color: rgba(34,211,238,0.7);
  box-shadow: 0 0 0 3px rgba(124,92,255,0.12);
}}
[data-testid="stFileUploaderDropzone"] button {{
  background: linear-gradient(120deg, #7c5cff, #22d3ee) !important;
  color: #06070f !important;
  border: none !important;
  border-radius: 10px !important;
  font-weight: 600 !important;
}}
[data-testid="stDataFrame"] thead tr th {{
  background: linear-gradient(180deg, rgba(124,92,255,0.22), rgba(10,13,26,0.9)) !important;
  color: #e8ebff !important;
  font-family: var(--font-display) !important;
  font-size: .78rem !important;
  letter-spacing: .04em;
  text-transform: uppercase;
}}
[data-testid="stDataFrame"] tbody tr:hover td {{
  background: rgba(124,92,255,0.10) !important;
}}

/* -------------------------------------------------------------- metrics */
[data-testid="stMetric"] {{
  background: linear-gradient(160deg, rgba(22,27,48,0.92), rgba(10,13,26,0.92));
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 1rem 1.15rem;
  position: relative;
  overflow: hidden;
  box-shadow: 0 18px 40px -32px rgba(0,0,0,0.95);
  transition: transform .22s ease, border-color .22s ease {motion};
}}
[data-testid="stMetric"]::before {{
  content: "";
  position: absolute; inset: 0 0 auto 0; height: 2px;
  background: linear-gradient(90deg, var(--violet), var(--cyan), var(--pink));
  opacity: .85;
}}
[data-testid="stMetric"]:hover {{
  transform: translateY(-3px) perspective(900px) rotateX(2deg);
  border-color: rgba(124,92,255,0.45);
}}
[data-testid="stMetricValue"] {{
  font-family: var(--font-display);
  font-size: 1.7rem;
  color: #fff;
}}
[data-testid="stMetricLabel"] {{ color: var(--muted); text-transform: uppercase; letter-spacing: .08em; font-size: .72rem; }}

/* -------------------------------------------------------------- containers */
[data-testid="stVerticalBlockBorderWrapper"] > div > [data-testid="stVerticalBlock"] {{
  gap: .55rem;
}}
[data-testid="stVerticalBlockBorderWrapper"] {{
  border-radius: var(--radius) !important;
  border-color: var(--line) !important;
  background: linear-gradient(165deg, rgba(18,22,40,0.82), rgba(9,12,23,0.88));
  box-shadow: 0 22px 60px -46px rgba(0,0,0,1);
  transition: transform .24s ease, border-color .24s ease {motion};
}}
[data-testid="stVerticalBlockBorderWrapper"]:hover {{
  border-color: rgba(124,92,255,0.4) !important;
  transform: perspective(1400px) rotateX(0.6deg) translateY(-1px);
}}

/* -------------------------------------------------------------- tables & tabs */
[data-testid="stDataFrame"], [data-testid="stTable"] {{
  border-radius: 14px;
  overflow: hidden;
  border: 1px solid var(--line);
}}
[data-testid="stDataFrame"] * {{ font-family: var(--font-body); }}
.stTabs [data-baseweb="tab-list"] {{
  gap: 6px;
  background: rgba(10,13,26,0.7);
  padding: 6px;
  border-radius: 14px;
  border: 1px solid var(--line);
}}
.stTabs [data-baseweb="tab"] {{
  border-radius: 10px;
  padding: 6px 18px;
  min-width: 92px;
  justify-content: center;
  color: var(--muted);
  font-family: var(--font-display);
}}
.stTabs [aria-selected="true"] {{
  background: linear-gradient(120deg, rgba(124,92,255,0.85), rgba(34,211,238,0.8));
  color: #06070f !important;
}}
[data-testid="stExpander"] details {{
  border-radius: 14px;
  border: 1px solid var(--line);
  background: rgba(11,14,27,0.7);
}}
[data-testid="stExpander"] summary {{ font-family: var(--font-display); color: var(--text); }}

/* -------------------------------------------------------------- alerts */
.stAlert, [data-testid="stAlert"] {{
  border-radius: 14px;
  border: 1px solid var(--line);
  background: rgba(14,18,34,0.9);
}}
[data-testid="stNotification"] {{ border-radius: 14px; }}

/* -------------------------------------------------------------- custom bits */
.radha-hero {{
  position: relative;
  border-radius: 24px;
  padding: 1.5rem 1.7rem;
  border: 1px solid var(--line);
  background:
    radial-gradient(600px 220px at 8% 0%, rgba(124,92,255,0.26), transparent 65%),
    radial-gradient(500px 220px at 100% 20%, rgba(34,211,238,0.16), transparent 60%),
    linear-gradient(160deg, rgba(20,25,45,0.92), rgba(8,11,21,0.96));
  box-shadow: 0 40px 90px -70px rgba(124,92,255,0.9);
  overflow: hidden;
  margin-bottom: 1.1rem;
}}
.radha-hero::after {{
  content: "";
  position: absolute; inset: -40% -10% auto auto; width: 380px; height: 380px;
  background: conic-gradient(from 0deg, rgba(124,92,255,0.0), rgba(124,92,255,0.22), rgba(34,211,238,0.0));
  filter: blur(28px);
  animation: radha-spin 22s linear infinite {motion};
  pointer-events: none;
}}
@keyframes radha-spin {{ to {{ transform: rotate(360deg); }} }}
.radha-eyebrow {{
  font-family: var(--font-mono);
  font-size: .7rem;
  letter-spacing: .22em;
  text-transform: uppercase;
  color: var(--cyan);
  margin-bottom: .35rem;
  display: flex; align-items: center; gap: .5rem;
}}
.radha-eyebrow .pulse {{
  width: 7px; height: 7px; border-radius: 50%;
  background: var(--cyan); box-shadow: 0 0 0 0 rgba(34,211,238,0.6);
  animation: radha-pulse 2.4s ease-out infinite {motion};
}}
@keyframes radha-pulse {{
  0% {{ box-shadow: 0 0 0 0 rgba(34,211,238,0.55); }}
  70% {{ box-shadow: 0 0 0 10px rgba(34,211,238,0); }}
  100% {{ box-shadow: 0 0 0 0 rgba(34,211,238,0); }}
}}
.radha-title {{
  font-family: var(--font-display);
  font-weight: 600;
  font-size: calc(1.85rem * {heading_scale});
  line-height: 1.12;
  margin: 0;
  background: linear-gradient(100deg, #ffffff 10%, #c7b8ff 52%, #8ee8f7 96%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}}
.radha-sub {{ color: var(--muted); margin-top: .45rem; max-width: 78ch; line-height: 1.5; }}
.radha-chips {{ display: flex; flex-wrap: wrap; gap: .45rem; margin-top: .9rem; }}
.radha-badge {{
  display: inline-flex; align-items: center; gap: .4rem;
  font-family: var(--font-mono); font-size: .68rem; letter-spacing: .03em;
  padding: .28rem .6rem; border-radius: 999px;
  border: 1px solid; white-space: nowrap;
}}
.radha-badge .dot {{ font-size: .6rem; line-height: 1; }}
.radha-kpi {{
  border: 1px solid var(--line); border-radius: 16px; padding: .9rem 1rem;
  background: linear-gradient(160deg, rgba(22,27,48,0.9), rgba(9,12,23,0.92));
  position: relative; overflow: hidden;
}}
.radha-kpi::before {{
  content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 2px;
  background: linear-gradient(180deg, var(--violet), var(--cyan));
}}
.radha-kpi .k {{ font-size: .68rem; letter-spacing: .16em; text-transform: uppercase; color: var(--muted); }}
.radha-kpi .v {{ font-family: var(--font-display); font-size: 1.5rem; color: #fff; margin-top: .1rem; }}
.radha-kpi .n {{ font-size: .74rem; color: var(--muted); }}
.radha-section {{
  display: flex; align-items: baseline; gap: .7rem; margin: 1.4rem 0 .6rem;
}}
.radha-section .k {{ font-family: var(--font-display); font-size: 1.05rem; font-weight: 600; }}
.radha-section .line {{ flex: 1; height: 1px; background: linear-gradient(90deg, var(--line), transparent); }}
.radha-section .c {{ font-size: .72rem; color: var(--muted); }}

.radha-brand {{
  font-family: var(--font-display); font-size: 1.35rem; font-weight: 700; letter-spacing: -0.02em;
  background: linear-gradient(100deg, #fff, #b9a7ff 45%, #64e6f7);
  -webkit-background-clip: text; background-clip: text; color: transparent;
}}
.radha-brand-sub {{ font-family: var(--font-mono); font-size: .62rem; letter-spacing: .28em; color: var(--muted); text-transform: uppercase; }}

.radha-msg {{ display: flex; gap: .7rem; margin: .55rem 0; align-items: flex-start; }}
.radha-msg .who {{
  width: 28px; height: 28px; border-radius: 9px; flex: 0 0 28px;
  display: grid; place-items: center; font-size: .72rem; font-family: var(--font-mono);
  border: 1px solid var(--line);
}}
.radha-msg.user .who {{ background: rgba(34,211,238,0.14); color: var(--cyan); }}
.radha-msg.radha .who {{ background: rgba(124,92,255,0.18); color: #c7b8ff; }}
.radha-msg .bubble {{
  background: rgba(16,20,38,0.9); border: 1px solid var(--line);
  border-radius: 14px; padding: .6rem .85rem; line-height: 1.5; max-width: 80ch;
}}
.radha-msg.radha .bubble {{ background: linear-gradient(160deg, rgba(30,26,62,0.95), rgba(14,17,33,0.95)); }}
.radha-msg .meta {{ font-size: .66rem; color: var(--muted); margin-top: .25rem; font-family: var(--font-mono); }}

.radha-empty {{
  border: 1px dashed rgba(148,163,255,0.3); border-radius: 16px; padding: 1.2rem;
  color: var(--muted); text-align: center; font-size: .9rem;
}}
/* --- depth, glass and motion ------------------------------------------------ */
.stApp {{
  background:
    radial-gradient(1100px 620px at 12% -8%, rgba(124,92,255,0.20), transparent 62%),
    radial-gradient(900px 520px at 92% 4%, rgba(34,211,238,0.14), transparent 60%),
    radial-gradient(760px 520px at 60% 108%, rgba(255,92,168,0.10), transparent 62%),
    var(--bg, #070a14);
  background-attachment: fixed;
}}
section.main > div {{ animation: radha-rise .45s cubic-bezier(.2,.8,.2,1) both; }}
@keyframes radha-rise {{ from {{ opacity: 0; transform: translateY(10px) }} to {{ opacity: 1; transform: none }} }}

[data-testid="stVerticalBlockBorderWrapper"] {{
  transition: transform .28s cubic-bezier(.2,.8,.2,1), box-shadow .28s ease, border-color .28s ease;
  will-change: transform;
}}
[data-testid="stVerticalBlockBorderWrapper"]:hover {{
  transform: translateY(-3px);
  box-shadow: 0 30px 70px -42px rgba(124,92,255,.9), 0 8px 26px -18px rgba(34,211,238,.5);
  border-color: rgba(124,92,255,.42) !important;
}}

.stButton > button, [data-testid="stFormSubmitButton"] > button {{
  border-radius: 12px;
  transition: transform .16s cubic-bezier(.2,.8,.2,1), box-shadow .2s ease, filter .2s ease;
}}
.stButton > button:hover, [data-testid="stFormSubmitButton"] > button:hover {{
  transform: translateY(-1px) scale(1.012);
  box-shadow: 0 16px 34px -22px rgba(124,92,255,.95);
}}
.stButton > button:active {{ transform: translateY(1px) scale(.995); }}

[data-testid="stSidebar"] {{
  background: linear-gradient(180deg, rgba(11,14,28,.96), rgba(6,8,16,.98));
  border-right: 1px solid rgba(148,163,255,.12);
  backdrop-filter: blur(16px);
}}
[data-testid="stSidebar"] [role="radiogroup"] label {{
  transition: background .18s ease, transform .18s ease, border-color .18s ease;
}}
[data-testid="stSidebar"] [role="radiogroup"] label:hover {{ transform: translateX(2px); }}

[data-testid="stMetric"], .radha-kpi {{
  transition: transform .25s ease, box-shadow .25s ease;
}}
[data-testid="stMetric"]:hover {{
  transform: translateY(-2px);
  box-shadow: 0 22px 44px -34px rgba(34,211,238,.85);
}}
[data-testid="stDataFrame"] {{ border-radius: 14px; overflow: hidden; }}
[data-testid="stExpander"] {{
  border-radius: 14px;
  transition: border-color .2s ease, box-shadow .2s ease;
}}
[data-testid="stExpander"]:hover {{ border-color: rgba(124,92,255,.35); }}

::-webkit-scrollbar {{ width: 10px; height: 10px; }}
::-webkit-scrollbar-track {{ background: rgba(8,11,22,.6); }}
::-webkit-scrollbar-thumb {{
  background: linear-gradient(180deg, rgba(124,92,255,.55), rgba(34,211,238,.45));
  border-radius: 999px; border: 2px solid rgba(8,11,22,.9);
}}

@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{ animation-duration: .001ms !important; animation-iteration-count: 1 !important; transition-duration: .001ms !important; }}
}}
{"" if not screen_reader else '''
[data-testid="stSidebar"] { min-width: 260px; }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0,0,0,0); border: 0; }
'''}
</style>
""",
        unsafe_allow_html=True,
    )


# ------------------------------------------------------------------ components


def _badge(text: str, tone: str = "idle") -> str:
    color, background, border = TONE.get(tone, TONE["idle"])
    dot = STATUS_DOT.get(tone, "○")
    return (
        f'<span class="radha-badge" style="color:{color};background:{background};border-color:{border}">'
        f'<span class="dot" aria-hidden="true">{dot}</span>{text}</span>'
    )


def header(title: str, subtitle: str, *, eyebrow: str = "RADHA GPT", badges: list[tuple[str, str]] | None = None) -> None:
    chips = "".join(_badge(text, tone) for text, tone in (badges or []))
    st.markdown(
        f"""
<div class="radha-hero">
  <div class="radha-eyebrow"><span class="pulse"></span>{eyebrow}</div>
  <h1 class="radha-title">{title}</h1>
  <div class="radha-sub">{subtitle}</div>
  {f'<div class="radha-chips">{chips}</div>' if chips else ''}
</div>
""",
        unsafe_allow_html=True,
    )


def section(title: str, caption: str = "") -> None:
    st.markdown(
        f'<div class="radha-section"><span class="k">{title}</span>'
        f'<span class="line"></span><span class="c">{caption}</span></div>',
        unsafe_allow_html=True,
    )


def kpis(items: list[tuple[str, str, str]]) -> None:
    """items: (label, value, note) triples rendered as a responsive row."""
    cells = "".join(
        f'<div class="radha-kpi"><div class="k">{label}</div>'
        f'<div class="v">{value}</div><div class="n">{note}</div></div>'
        for label, value, note in items
    )
    st.markdown(
        f'<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:.7rem">{cells}</div>',
        unsafe_allow_html=True,
    )


def badge_row(pairs: list[tuple[str, str]]) -> None:
    chips = "".join(_badge(text, tone) for text, tone in pairs)
    st.markdown(f'<div class="radha-chips">{chips}</div>', unsafe_allow_html=True)


def tone_for(status: str) -> str:
    return STATUS_TONE.get((status or "").lower(), "idle")


def empty(message: str) -> None:
    st.markdown(f'<div class="radha-empty">{message}</div>', unsafe_allow_html=True)


def chat_message(role: str, text: str, meta: str = "") -> None:
    who = "you" if role == "user" else "radha"
    label = "YOU" if role == "user" else "RADHA"
    meta_html = f'<div class="meta">{meta}</div>' if meta else ""
    st.markdown(
        f'<div class="radha-msg {who}"><div class="who">{label[0]}</div>'
        f'<div><div class="bubble">{text}</div>{meta_html}</div></div>',
        unsafe_allow_html=True,
    )


def brand() -> None:
    st.markdown(
        """
<div style="display:flex;align-items:center;gap:.65rem;margin-bottom:.2rem">
  <div style="width:34px;height:34px;border-radius:11px;display:grid;place-items:center;
       background:conic-gradient(from 210deg,#7c5cff,#22d3ee,#ff5ca8,#7c5cff);
       box-shadow:0 0 24px -6px rgba(124,92,255,.9);font-family:'Space Grotesk';font-weight:700;color:#06070f">R</div>
  <div><div class="radha-brand">RADHA GPT</div>
  <div class="radha-brand-sub">agent operations</div></div>
</div>
""",
        unsafe_allow_html=True,
    )
