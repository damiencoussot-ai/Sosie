"""Habillage de Sosie, dans l'esprit de Velox : sombre, futuriste, néon cyan,
panneaux en verre, animations douces. Toujours en thème sombre."""
import inspect

import gradio as gr

NUIT = "#060a13"
PANNEAU = "rgba(16, 24, 40, 0.72)"
PANNEAU_PLEIN = "#0e1626"
TRAIT = "rgba(56, 189, 248, 0.16)"
CYAN = "#22d3ee"
VIOLET = "#8b5cf6"
TEXTE = "#e6f1ff"
DOUX = "#8da2bf"
ROUGE = "#f43f5e"


def _theme():
    base = gr.themes.Base(
        primary_hue=gr.themes.colors.cyan,
        secondary_hue=gr.themes.colors.violet,
        neutral_hue=gr.themes.colors.slate,
        font=[gr.themes.GoogleFont("Exo 2"), "Segoe UI", "system-ui", "sans-serif"],
        font_mono=[gr.themes.GoogleFont("JetBrains Mono"), "Consolas", "monospace"],
        radius_size=gr.themes.sizes.radius_lg,
    )
    valeurs = {
        "body_background_fill": NUIT,
        "body_text_color": TEXTE,
        "body_text_color_subdued": DOUX,
        "background_fill_primary": PANNEAU_PLEIN,
        "background_fill_secondary": "#0b1220",
        "block_background_fill": PANNEAU,
        "block_border_color": TRAIT,
        "block_border_width": "1px",
        "block_label_text_color": DOUX,
        "block_label_background_fill": "transparent",
        "block_title_text_color": TEXTE,
        "block_info_text_color": DOUX,
        "block_shadow": "0 8px 30px rgba(0, 0, 0, 0.35)",
        "border_color_primary": TRAIT,
        "border_color_accent": CYAN,
        "color_accent": CYAN,
        "color_accent_soft": "rgba(34, 211, 238, 0.14)",
        "input_background_fill": "#0a1120",
        "input_background_fill_focus": "#0c1628",
        "input_border_color": "rgba(148, 163, 184, 0.22)",
        "input_border_color_focus": CYAN,
        "input_placeholder_color": "#5b6b84",
        "button_primary_background_fill": f"linear-gradient(90deg, {CYAN}, {VIOLET})",
        "button_primary_background_fill_hover": "linear-gradient(90deg, #67e8f9, #a78bfa)",
        "button_primary_text_color": "#04111d",
        "button_primary_border_color": "transparent",
        "button_secondary_background_fill": "rgba(30, 41, 59, 0.8)",
        "button_secondary_background_fill_hover": "rgba(34, 211, 238, 0.14)",
        "button_secondary_text_color": TEXTE,
        "button_secondary_border_color": "rgba(148, 163, 184, 0.22)",
        "button_cancel_background_fill": ROUGE,
        "button_cancel_background_fill_hover": "#fb7185",
        "button_cancel_text_color": "#ffffff",
        "slider_color": CYAN,
        "checkbox_background_color": "#0a1120",
        "checkbox_background_color_selected": CYAN,
        "checkbox_border_color": "rgba(148, 163, 184, 0.35)",
        "checkbox_border_color_selected": CYAN,
        "checkbox_label_background_fill": "rgba(30, 41, 59, 0.6)",
        "checkbox_label_background_fill_selected": "rgba(34, 211, 238, 0.14)",
        "checkbox_label_text_color": TEXTE,
        "link_text_color": CYAN,
        "link_text_color_hover": "#67e8f9",
        "table_even_background_fill": "#0b1220",
        "table_odd_background_fill": "#0e1626",
        "table_border_color": TRAIT,
        "code_background_fill": "#0a1120",
        "panel_background_fill": PANNEAU,
        "panel_border_color": TRAIT,
        "error_background_fill": "rgba(244, 63, 94, 0.12)",
        "error_border_color": ROUGE,
        "error_text_color": "#fecdd3",
    }
    # Même rendu en clair et en sombre : Sosie est toujours sombre
    permis = set(inspect.signature(base.set).parameters)
    reglages = {}
    for cle, val in valeurs.items():
        for nom in (cle, cle + "_dark"):
            if nom in permis:
                reglages[nom] = val
    return base.set(**reglages)


THEME = _theme()

CSS = f"""
/* Fond : halos lumineux, FIXES. (Avant : animés en continu, avec un flou derrière chaque panneau :
   la carte graphique redessinait toute la page en permanence, ce qui ralentissait l'interface et le jeu.) */
body, .gradio-container {{ background: {NUIT} !important; }}
body::before {{
  content: ""; position: fixed; inset: -20%; z-index: 0; pointer-events: none;
  background:
    radial-gradient(40% 35% at 15% 10%, rgba(34,211,238,.16), transparent 70%),
    radial-gradient(35% 30% at 90% 20%, rgba(139,92,246,.16), transparent 70%),
    radial-gradient(45% 40% at 50% 110%, rgba(34,211,238,.10), transparent 70%);
}}
.gradio-container {{ position: relative; z-index: 1; max-width: 1180px !important; margin: 0 auto !important; }}
footer {{ display: none !important; }}

/* Panneaux : effet verre obtenu par une teinte (aucun flou en temps réel, beaucoup plus léger) */
.block, .form, .panel {{ backdrop-filter: none !important; }}

/* Onglets façon barre de navigation */
.tab-wrapper, [role="tablist"] {{ border: 0 !important; gap: 6px; }}
button[role="tab"] {{
  font-weight: 600 !important; letter-spacing: .01em; color: {DOUX} !important;
  border: 1px solid transparent !important; border-radius: 999px !important;
  padding: 10px 18px !important; transition: all .2s ease;
}}
button[role="tab"]:hover {{ color: {TEXTE} !important; background: rgba(34,211,238,.08) !important; }}
button[role="tab"][aria-selected="true"] {{
  color: #04111d !important; background: linear-gradient(90deg, {CYAN}, {VIOLET}) !important;
  box-shadow: 0 0 22px rgba(34,211,238,.35);
}}
button[role="tab"][aria-selected="true"]::after {{ display: none !important; }}

/* Boutons */
button.primary, .primary {{ font-weight: 700 !important; letter-spacing: .02em;
  box-shadow: 0 0 0 1px rgba(34,211,238,.35), 0 8px 26px rgba(34,211,238,.25); transition: transform .15s, box-shadow .2s; }}
button.primary:hover {{ transform: translateY(-1px); box-shadow: 0 0 0 1px rgba(103,232,249,.6), 0 10px 34px rgba(139,92,246,.35); }}
button.secondary {{ transition: border-color .2s, background .2s; }}
button.secondary:hover {{ border-color: {CYAN} !important; }}
button.stop {{ box-shadow: 0 8px 26px rgba(244,63,94,.25); }}

/* Grille de sons : de gros boutons, comme un vrai pad */
button.pad {{
  min-height: 74px !important; font-size: 15px !important; font-weight: 700 !important; white-space: normal !important;
  background: linear-gradient(160deg, rgba(34,211,238,.16), rgba(139,92,246,.16)) !important;
  border: 1px solid rgba(34,211,238,.35) !important; color: {TEXTE} !important; border-radius: 16px !important;
  transition: transform .12s, box-shadow .2s, border-color .2s;
}}
button.pad:hover {{ transform: translateY(-2px); border-color: {CYAN} !important; box-shadow: 0 0 24px rgba(34,211,238,.35); }}
button.pad:active {{ transform: scale(.97); background: linear-gradient(90deg, {CYAN}, {VIOLET}) !important; color: #04111d !important; }}

/* Titres de section */
.prose h3, h3 {{ font-weight: 700 !important; letter-spacing: .01em; color: {TEXTE} !important;
  border-left: 3px solid {CYAN}; padding-left: 10px !important; }}
.prose strong {{ color: {TEXTE}; }}

/* Accordéons */
.label-wrap {{ font-weight: 600 !important; }}

/* Barre de défilement */
::-webkit-scrollbar {{ width: 10px; height: 10px; }}
::-webkit-scrollbar-thumb {{ background: rgba(34,211,238,.25); border-radius: 10px; }}
::-webkit-scrollbar-track {{ background: transparent; }}

@media (prefers-reduced-motion: reduce) {{ *, *::before, *::after {{ animation: none !important; transition: none !important; }} }}

/* Assistant du premier lancement */
.sosie-assistant {{ border: 1px solid rgba(34,211,238,.45) !important; border-radius: 16px !important;
  background: linear-gradient(135deg, rgba(34,211,238,.08), rgba(168,85,247,.06)) !important; padding: 16px !important; }}
.sosie-ok, .sosie-attention {{ padding: 12px 16px; border-radius: 12px; line-height: 1.6; }}
.sosie-ok {{ background: rgba(34,197,94,.10); border: 1px solid rgba(34,197,94,.4); }}
.sosie-attention {{ background: rgba(251,191,36,.08); border: 1px solid rgba(251,191,36,.4); }}
.sosie-attention ol {{ margin: 8px 0 8px 20px; }}

/* Barre d'avancement des longues opérations : grande, lisible, aux couleurs de Sosie */
.progress-text, .progress-text *, .progress-level-inner, .meta-text-center {{ font-family: inherit !important; }}
.progress-text {{ font-size: 15px !important; font-weight: 600 !important; color: var(--body-text-color) !important;
  font-family: inherit !important; white-space: normal !important; text-align: center !important; }}
.progress-level-inner {{ font-size: 14px !important; font-weight: 600 !important; margin-bottom: 6px !important; }}
.progress-bar-wrap {{ height: 16px !important; border-radius: 99px !important; overflow: hidden !important;
  background: rgba(148,163,184,.18) !important; border: none !important; width: min(560px, 90%) !important; }}
.progress-bar {{ height: 100% !important; border-radius: 99px !important;
  background: linear-gradient(90deg, #22d3ee, #a855f7) !important; transition: width .6s ease !important; }}
"""

# En-tête : logo onde sonore + nom + état de la machine
ENTETE = """
<div style="display:flex;align-items:center;gap:18px;flex-wrap:wrap;padding:18px 4px 6px">
  <svg width="58" height="58" viewBox="0 0 58 58" aria-hidden="true">
    <defs><linearGradient id="sg" x1="0" x2="1"><stop offset="0" stop-color="#22d3ee"/><stop offset="1" stop-color="#8b5cf6"/></linearGradient></defs>
    <rect x="1" y="1" width="56" height="56" rx="16" fill="#0b1324" stroke="url(#sg)" stroke-width="1.5"/>
    <g fill="url(#sg)">
      <rect x="12" y="24" width="4" height="10" rx="2"><animate attributeName="height" values="10;20;10" dur="1.4s" repeatCount="indefinite"/><animate attributeName="y" values="24;19;24" dur="1.4s" repeatCount="indefinite"/></rect>
      <rect x="20" y="17" width="4" height="24" rx="2"><animate attributeName="height" values="24;12;24" dur="1.1s" repeatCount="indefinite"/><animate attributeName="y" values="17;23;17" dur="1.1s" repeatCount="indefinite"/></rect>
      <rect x="28" y="12" width="4" height="34" rx="2"><animate attributeName="height" values="34;18;34" dur="1.6s" repeatCount="indefinite"/><animate attributeName="y" values="12;20;12" dur="1.6s" repeatCount="indefinite"/></rect>
      <rect x="36" y="19" width="4" height="20" rx="2"><animate attributeName="height" values="20;30;20" dur="1.2s" repeatCount="indefinite"/><animate attributeName="y" values="19;14;19" dur="1.2s" repeatCount="indefinite"/></rect>
      <rect x="44" y="25" width="4" height="8" rx="2"><animate attributeName="height" values="8;16;8" dur="1.3s" repeatCount="indefinite"/><animate attributeName="y" values="25;21;25" dur="1.3s" repeatCount="indefinite"/></rect>
    </g>
  </svg>
  <div style="flex:1;min-width:220px">
    <div style="font-size:34px;font-weight:800;letter-spacing:.06em;line-height:1;
                background:linear-gradient(90deg,#e6f1ff,#22d3ee 55%,#8b5cf6);-webkit-background-clip:text;background-clip:text;color:transparent">SOSIE</div>
    <div style="color:#8da2bf;font-size:15px;margin-top:6px">Donne-lui une voix une fois. Ensuite, elle dit tout ce que tu écris.</div>
  </div>
  <div style="display:flex;gap:8px;flex-wrap:wrap">__PASTILLES__</div>
</div>
"""


def pastille(texte: str, ok: bool = True) -> str:
    couleur = "#22d3ee" if ok else "#f59e0b"
    return (f'<span style="display:inline-flex;align-items:center;gap:8px;padding:7px 14px;border-radius:999px;'
            f'border:1px solid {couleur}55;background:{couleur}14;color:#e6f1ff;font-size:13px;font-weight:600">'
            f'<span style="width:8px;height:8px;border-radius:50%;background:{couleur};box-shadow:0 0 10px {couleur}"></span>'
            f'{texte}</span>')


def entete(info: dict) -> str:
    if info.get("gpu_disponible"):
        carte = pastille(f"{'AMD' if info.get('rocm') else 'NVIDIA'} · {info.get('gpu', 'carte graphique')}")
    else:
        carte = pastille("Mode processeur", ok=False)
    isolation = pastille("Isolation prête") if info.get("isolation_installee") else pastille("Isolation absente", ok=False)
    return ENTETE.replace("__PASTILLES__", carte + isolation)
