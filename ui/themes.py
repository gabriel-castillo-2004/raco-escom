from typing import Any, Dict

THEMES: Dict[str, Dict[str, Any]] = {
    "IPN Guinda Institucional": {
        "bg_main": "#F9F8FA",
        "bg_card": "#FFFFFF",
        "bg_sidebar": "#F3EFF2",
        "text_main": "#1E1B1E",
        "text_muted": "#5C545B",
        "border": "#E5DCE2",
        "primary": "#6C1D45",
        "accent": "#B38E5D",
        "is_dark": False,
        "chart_palette": ["#6C1D45", "#B38E5D", "#3F6289"],
        "badge_ok_bg": "#E7F5EC",
        "badge_ok_fg": "#14532D",
        "badge_pend_bg": "#F3F4F6",
        "badge_pend_fg": "#6B7280",
    },
    "ESCOM Tech Blue": {
        "bg_main": "#F3F6FA",
        "bg_card": "#FFFFFF",
        "bg_sidebar": "#EAF0F6",
        "text_main": "#0F172A",
        "text_muted": "#475569",
        "border": "#D8E2EE",
        "primary": "#0F4C81",
        "accent": "#0284C7",
        "is_dark": False,
        "chart_palette": ["#0F4C81", "#0284C7", "#0EA5E9"],
        "badge_ok_bg": "#E0F2FE",
        "badge_ok_fg": "#0C4A6E",
        "badge_pend_bg": "#F1F5F9",
        "badge_pend_fg": "#64748B",
    },
    "Ejecutivo Nocturno (Dark)": {
        "bg_main": "#0F172A",
        "bg_card": "#1E293B",
        "bg_sidebar": "#0B1120",
        "text_main": "#F8FAFC",
        "text_muted": "#94A3B8",
        "border": "#334155",
        "primary": "#38BDF8",
        "accent": "#10B981",
        "is_dark": True,
        "chart_palette": ["#38BDF8", "#10B981", "#A78BFA"],
        "badge_ok_bg": "#064E3B",
        "badge_ok_fg": "#A7F3D0",
        "badge_pend_bg": "#1E293B",
        "badge_pend_fg": "#94A3B8",
    },
    "Minimalista Editorial": {
        "bg_main": "#F6F5F2",
        "bg_card": "#FFFFFF",
        "bg_sidebar": "#ECEAE4",
        "text_main": "#1F2937",
        "text_muted": "#6B7280",
        "border": "#DFDDD6",
        "primary": "#1F2937",
        "accent": "#2A6F5B",
        "is_dark": False,
        "chart_palette": ["#1F2937", "#2A6F5B", "#8C6D46"],
        "badge_ok_bg": "#E6F4EF",
        "badge_ok_fg": "#1B4D3E",
        "badge_pend_bg": "#EFECE6",
        "badge_pend_fg": "#6B7280",
    },
}

DEFAULT_THEME_NAME = "IPN Guinda Institucional"


def generar_css_tema(theme_name: str) -> str:
    """Genera el bloque CSS minimalista sincronizado con la paleta seleccionada."""
    t = THEMES.get(theme_name, THEMES[DEFAULT_THEME_NAME])
    btn_primary_fg = "#0F172A" if t["is_dark"] else "#FFFFFF"
    shadow = "0 4px 14px rgba(0, 0, 0, 0.28)" if t["is_dark"] else "0 2px 10px rgba(15, 23, 42, 0.05)"
    input_bg = "#0B1120" if t["is_dark"] else "#FFFFFF"

    return f"""
    <style>
    :root {{
        --raco-bg: {t['bg_main']};
        --raco-card: {t['bg_card']};
        --raco-sidebar: {t['bg_sidebar']};
        --raco-text: {t['text_main']};
        --raco-muted: {t['text_muted']};
        --raco-border: {t['border']};
        --raco-primary: {t['primary']};
        --raco-accent: {t['accent']};
    }}

    /* Fondo principal y contenedor compacto */
    [data-testid="stAppViewContainer"], .stApp {{
        background-color: var(--raco-bg) !important;
        color: var(--raco-text) !important;
    }}
    [data-testid="stHeader"] {{
        background-color: transparent !important;
    }}
    .main .block-container {{
        padding-top: 1.35rem !important;
        padding-bottom: 2rem !important;
        max-width: 1280px;
    }}

    /* Sidebar minimalista */
    [data-testid="stSidebar"] {{
        background-color: var(--raco-sidebar) !important;
        border-right: 1px solid var(--raco-border) !important;
    }}
    [data-testid="stSidebar"] * {{
        color: var(--raco-text);
    }}

    /* Tipografía y etiquetas */
    h1, h2, h3, h4, h5, p, span, label, .stMarkdown, [data-testid="stCaptionContainer"] {{
        color: var(--raco-text) !important;
    }}
    [data-testid="stCaptionContainer"], .raco-muted {{
        color: var(--raco-muted) !important;
    }}

    /* Encabezado compacto */
    .raco-header-card {{
        background-color: var(--raco-card);
        border: 1px solid var(--raco-border);
        border-left: 4px solid var(--raco-primary);
        border-radius: 12px;
        padding: 0.9rem 1.25rem;
        margin-bottom: 0.85rem;
        box-shadow: {shadow};
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 1rem;
        flex-wrap: wrap;
    }}
    .raco-header-title {{
        font-size: 1.35rem;
        font-weight: 700;
        color: var(--raco-text);
        margin: 0;
        line-height: 1.2;
    }}
    .raco-header-sub {{
        font-size: 0.85rem;
        color: var(--raco-muted);
        margin: 0.2rem 0 0 0;
    }}
    .raco-status-pill {{
        background-color: var(--raco-sidebar);
        border: 1px solid var(--raco-border);
        color: var(--raco-primary);
        font-weight: 600;
        font-size: 0.82rem;
        padding: 0.35rem 0.75rem;
        border-radius: 999px;
        white-space: nowrap;
    }}

    /* Tarjetas KPI estilizadas */
    div[data-testid="stMetric"] {{
        background-color: var(--raco-card) !important;
        border: 1px solid var(--raco-border) !important;
        border-radius: 12px !important;
        padding: 0.85rem 1rem !important;
        box-shadow: {shadow} !important;
    }}
    [data-testid="stMetricLabel"] p {{
        color: var(--raco-muted) !important;
        font-size: 0.82rem !important;
        font-weight: 600 !important;
    }}
    [data-testid="stMetricValue"] {{
        color: var(--raco-text) !important;
        font-weight: 700 !important;
    }}

    /* Expanders y contenedores */
    div[data-testid="stExpander"] {{
        background-color: var(--raco-card) !important;
        border: 1px solid var(--raco-border) !important;
        border-radius: 12px !important;
    }}
    div[data-testid="stExpander"] summary,
    div[data-testid="stExpander"] summary p {{
        color: var(--raco-text) !important;
        font-weight: 600 !important;
    }}

    /* Inputs y selectores en modo oscuro/claro */
    div[data-baseweb="select"] > div,
    textarea,
    input[type="text"],
    input[type="number"] {{
        background-color: {input_bg} !important;
        color: var(--raco-text) !important;
        border-color: var(--raco-border) !important;
    }}

    /* Botones */
    button[kind="primary"] {{
        background-color: var(--raco-primary) !important;
        border-color: var(--raco-primary) !important;
        color: {btn_primary_fg} !important;
        border-radius: 8px !important;
        font-weight: 600 !important;
    }}
    button[kind="secondary"] {{
        background-color: var(--raco-card) !important;
        border: 1px solid var(--raco-border) !important;
        color: var(--raco-text) !important;
        border-radius: 8px !important;
    }}

    /* Tabs minimalistas */
    div[data-testid="stTabs"] button[role="tab"] {{
        color: var(--raco-muted) !important;
        font-weight: 600 !important;
        padding-bottom: 0.55rem !important;
    }}
    div[data-testid="stTabs"] button[role="tab"][aria-selected="true"] {{
        color: var(--raco-primary) !important;
        border-bottom-color: var(--raco-primary) !important;
    }}

    /* Tarjeta de estado SQLite en sidebar */
    .raco-db-card {{
        background-color: var(--raco-card);
        border: 1px solid var(--raco-border);
        border-radius: 10px;
        padding: 0.7rem 0.85rem;
        font-size: 0.8rem;
        line-height: 1.45;
    }}

    /* Responsividad móvil */
    @media (max-width: 768px) {{
        html, body, [data-testid="stAppViewContainer"], .main .block-container {{
            overflow-x: hidden !important;
        }}
        .main .block-container {{
            padding-left: 0.9rem !important;
            padding-right: 0.9rem !important;
            padding-top: 1rem !important;
        }}
        [data-testid="stMetricValue"] {{
            font-size: 1.35rem !important;
            line-height: 1.25 !important;
            white-space: normal !important;
            overflow-wrap: break-word !important;
        }}
        [data-testid="stMetricLabel"] {{
            font-size: 0.8rem !important;
            white-space: normal !important;
        }}
        div[data-testid="stDialog"] button,
        .stButton > button {{
            min-height: 2.6rem !important;
            padding: 0.35rem 0.75rem !important;
            font-size: 0.9rem !important;
        }}
    }}
    </style>
    """
