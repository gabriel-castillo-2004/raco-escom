from datetime import datetime
import hashlib
import importlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import unicodedata
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
from pydantic import ValidationError
import streamlit as st

import core.database
import core.models
import core.parser
import core.rules
import ui.themes

if (
    not hasattr(core.parser, "generar_plantilla_excel")
    or not hasattr(core.rules, "evaluar_semaforo_tiras")
    or not hasattr(core.database, "obtener_datos_explorador_historico")
    or not hasattr(ui.themes, "generar_css_tema")
):
    importlib.reload(core.models)
    importlib.reload(core.parser)
    importlib.reload(core.rules)
    importlib.reload(core.database)
    importlib.reload(ui.themes)

import core.exporter

if not hasattr(core.exporter, "evaluar_semaforo_tiras"):
    importlib.reload(core.exporter)

from core.database import (
    cargar_grupos_corte,
    dataframe_saes_a_grupos_historicos,
    eliminar_corte_historico,
    exportar_respaldo_json,
    guardar_corte_historico,
    importar_lote_saes,
    importar_respaldo_json,
    init_db,
    listar_cortes_historicos,
    obtener_datos_explorador_historico,
    obtener_matriz_cobertura,
)
from core.exporter import generar_dictamen_excel
from core.models import (
    CARRERAS_HISTORICAS,
    SEMESTRES_HISTORICOS,
    AccionGrupo,
    GrupoInput,
    ResumenMateria,
    Turno,
)
from core.parser import (
    generar_plantilla_excel,
    parse_academic_data,
    parse_saes_clipboard_text,
)
from core.rules import (
    aplicar_techo_global,
    evaluar_semaforo_tiras,
    optimizar_materia_turno,
)
from ui.themes import DEFAULT_THEME_NAME, THEMES, generar_css_tema

# 1. Configuración Institucional
st.set_page_config(
    page_title="RACO | ESCOM-IPN",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded",
)

EJEMPLO_SAES_TEXT = (
    "1AM1\tA101\tFUNDAMENTOS DE PROGRAMACION\t1\t33\t33\t0\n"
    "2AM1\tA201\tALGEBRA LINEAL\t2\t36\t37\t-1\n"
    "2AV2\tA202\tCALCULO MULTIVARIABLE\t2\t36\t6\t30\n"
    "3AV2\tA301\tBASES DE DATOS\t3\t18\t8\t10\n"
    "7AV1\tA701\tADMINISTRACION DE PROYECTOS DE TI\t7\t35\t39\t-4\n"
    "7AX1\tA703\tTRABAJO TERMINAL I\t7\t250\t0\t250\n"
    "1LM1\tQ101\tLABORATORIO QUIMICA\t1\t18\t18\t0"
)

JS_EXTRACTOR_SAES = """(async () => {
  const form = document.querySelector('form#aspnetForm') || document.forms[0];
  if (!form) { console.error('No se encontró el formulario ASP.NET del SAES.'); return; }

  const clean = (s) => (s || '').replace(/\\s+/g, ' ').trim().toUpperCase();
  const esPlan20 = (o) => {
    const t = clean(o.text);
    return t === 'PLAN 20' || (t.includes('PLAN 20') && !t.includes('2009'));
  };

  const selects = Array.from(form.querySelectorAll('select'));
  const selCarrera = selects.find(s => Array.from(s.options).some(o => /SIS\\.?\\s*COMPUTACIONALES|SISTEMAS|CIENCIA DE DATOS|INTELIGENCIA ARTIFICIAL/i.test(o.text)));
  const selPeriodo = selects.find(s => Array.from(s.options).some(o => /^202[1-6][12]$/.test((o.value || o.text).trim())));

  if (!selCarrera || !selPeriodo) {
    console.error('Marca primero "Periodo Escolar Anterior" en la página del SAES.');
    return;
  }

  const carreras = [
    { codigo: 'ISC', regex: /SIS\\.\\s*COMPUTACIONALES|SISTEMAS COMPUTACIONALES/i },
    { codigo: 'IIA', regex: /INTELIGENCIA ARTIFICIAL/i },
    { codigo: 'LCD', regex: /CIENCIA DE DATOS/i },
  ];
  const periodos = [
    { saes: '20211', raco: '2021-1' }, { saes: '20212', raco: '2021-2' },
    { saes: '20221', raco: '2022-1' }, { saes: '20222', raco: '2022-2' },
    { saes: '20231', raco: '2023-1' }, { saes: '20232', raco: '2023-2' },
    { saes: '20241', raco: '2024-1' }, { saes: '20242', raco: '2024-2' },
    { saes: '20251', raco: '2025-1' }, { saes: '20252', raco: '2025-2' },
    { saes: '20261', raco: '2026-1' }, { saes: '20262', raco: '2026-2' },
  ];

  const decodificar = (buf, contentType) => {
    const m = (contentType || '').match(/charset=([^;\\s]+)/i);
    const enc = m ? m[1].toLowerCase() : 'windows-1252';
    let txt = new TextDecoder(enc === 'utf8' ? 'utf-8' : enc).decode(buf);
    if (/charset=utf-8/i.test(txt) && !enc.includes('utf')) {
      txt = new TextDecoder('utf-8').decode(buf);
    }
    return txt;
  };

  let docActual = document;
  const postback = async (targetName, overrides = {}) => {
    const fd = new FormData();
    docActual.querySelectorAll('input, select').forEach(el => {
      if (!el.name) return;
      if ((el.type === 'radio' || el.type === 'checkbox') && !el.checked) return;
      fd.set(el.name, overrides[el.name] !== undefined ? overrides[el.name] : (el.value || ''));
    });
    fd.set('__EVENTTARGET', targetName);
    fd.set('__EVENTARGUMENT', '');
    const res = await fetch(form.action || window.location.href, {
      method: 'POST',
      body: new URLSearchParams(fd),
      credentials: 'include',
    });
    const html = decodificar(await res.arrayBuffer(), res.headers.get('content-type'));
    docActual = new DOMParser().parseFromString(html, 'text/html');
    return docActual;
  };

  const salida = [];
  for (const car of carreras) {
    const optCar = Array.from(selCarrera.options).find(o => car.regex.test(o.text));
    if (!optCar) continue;
    await postback(selCarrera.name, { [selCarrera.name]: optCar.value });

    const curSelects = Array.from(docActual.querySelectorAll('select'));
    const curPlan = curSelects.find(s => Array.from(s.options).some(esPlan20));
    const optPlan20 = curPlan ? Array.from(curPlan.options).find(esPlan20) : null;

    for (const per of periodos) {
      const curPer = Array.from(docActual.querySelectorAll('select')).find(s => s.name === selPeriodo.name);
      const optPer = curPer ? Array.from(curPer.options).find(o => o.value.trim() === per.saes || o.text.trim() === per.saes) : null;
      if (!optPer) continue;

      const ov = { [selCarrera.name]: optCar.value, [selPeriodo.name]: optPer.value };
      if (curPlan && optPlan20) ov[curPlan.name] = optPlan20.value;
      await postback(selPeriodo.name, ov);

      const tabla = Array.from(docActual.querySelectorAll('table')).find(t => /Grupo/i.test(t.innerText) && /Inscritos/i.test(t.innerText));
      if (!tabla) continue;
      const filas = Array.from(tabla.querySelectorAll('tr')).slice(1).map(tr =>
        Array.from(tr.querySelectorAll('td')).map(td => td.innerText.trim()).join('\\t')
      ).filter(Boolean);

      if (filas.length > 0) {
        salida.push(`=== ${car.codigo} | ${per.raco} ===\\n` + filas.join('\\n'));
        console.log(`✔ ${car.codigo} ${per.raco}: ${filas.length} grupos`);
      }
    }
  }

  const blob = new Blob([salida.join('\\n\\n')], { type: 'text/plain;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'saes_historicos_raco.txt';
  a.click();
  console.log('Descarga completada: saes_historicos_raco.txt');
})();"""


def _normalizar_busqueda(texto: str) -> str:
    """Normaliza una cadena eliminando acentos y convirtiendo a minúsculas para búsquedas."""
    if not texto:
        return ""
    nfd = unicodedata.normalize("NFD", str(texto).lower())
    return "".join(c for c in nfd if unicodedata.category(c) != "Mn")


def _generar_justificacion_minuta(
    resumenes: List[ResumenMateria],
    kpi_grupos_act: int,
    kpi_grupos_prop: int,
    kpi_delta: int,
    kpi_demanda_total: int,
    kpi_alumnos_atendidos: int,
    kpi_horas_docentes: int,
    tolerancia_tau: int,
    override_cupo: Optional[int],
    horas_por_materia: int,
    filtro_turno: str,
    input_sha256: str,
) -> str:
    """Genera un texto institucional formal listo para copiar a correos o minutas de academia."""
    cobertura_pct = (kpi_alumnos_atendidos / kpi_demanda_total * 100.0) if kpi_demanda_total > 0 else 100.0
    regimen_cupo = f"cupo uniforme forzado ({override_cupo} plazas)" if override_cupo else "cupo modal por asignatura"

    aperturas_lineas: List[str] = []
    cierres_lineas: List[str] = []

    for r in resumenes:
        nuevos_ids = [g.grupo_id for g in r.grupos if g.accion == AccionGrupo.ABRIR]
        cerrados_ids = [g.grupo_id for g in r.grupos if g.accion == AccionGrupo.CERRAR]
        conservados = [g for g in r.grupos if g.accion == AccionGrupo.CONSERVAR]
        cap_actual_absorbible = sum(g.cupo_asignado + (0 if g.es_atipico else tolerancia_tau) for g in conservados)
        excedente = max(0, r.demanda_total - cap_actual_absorbible)

        if nuevos_ids:
            aperturas_lineas.append(
                f"  - {r.materia} (Turno {r.turno.value}): abrir {len(nuevos_ids)} grupo(s) "
                f"[{', '.join(nuevos_ids)}] para atender matrícula de {r.demanda_total} alumnos "
                f"(excedente de +{excedente} sobre capacidad absorbible actual)."
            )
        if cerrados_ids:
            cierres_lineas.append(
                f"  - {r.materia} (Turno {r.turno.value}): consolidar/cerrar {len(cerrados_ids)} grupo(s) "
                f"[{', '.join(cerrados_ids)}] por baja matrícula acumulada ({r.demanda_total} alumnos en el turno)."
            )

    bloque_aperturas = (
        "\n".join(aperturas_lineas)
        if aperturas_lineas
        else "  - Ninguna asignatura requiere apertura de nuevas secciones con los parámetros actuales."
    )
    bloque_cierres = (
        "\n".join(cierres_lineas)
        if cierres_lineas
        else "  - Ninguna asignatura presenta grupos excedentarios sujetos a cierre o fusión."
    )

    hash_corto = input_sha256 if input_sha256 else "N/D"

    return (
        f"MINUTA / DICTAMEN TÉCNICO DE APOYO — PLANEACIÓN DE CAPACIDAD DOCENTE (ESCOM - IPN)\n"
        f"Alcance del filtro: {filtro_turno} | Régimen: {regimen_cupo} | Tolerancia (τ): +{tolerancia_tau} alumnos/grupo\n"
        f"----------------------------------------------------------------------------------\n"
        f"1. RESUMEN DE COBERTURA:\n"
        f"   Se analizaron {kpi_grupos_act} grupos registrados en SAES con una matrícula total observada de "
        f"{kpi_demanda_total} alumnos. El modelo propone operar {kpi_grupos_prop} grupos, garantizando una "
        f"atención de {kpi_alumnos_atendidos}/{kpi_demanda_total} estudiantes ({cobertura_pct:.1f}% de cobertura "
        f"bajo política de cero rechazo).\n\n"
        f"2. GRUPOS RECOMENDADOS PARA APERTURA (ABRIR):\n"
        f"{bloque_aperturas}\n\n"
        f"3. GRUPOS RECOMENDADOS PARA CIERRE O CONSOLIDACIÓN (CERRAR):\n"
        f"{bloque_cierres}\n\n"
        f"4. IMPACTO PRESUPUESTAL Y CARGA DOCENTE:\n"
        f"   - Diferencial neto de secciones: {kpi_delta:+d} grupo(s).\n"
        f"   - Horas docentes requeridas: {kpi_horas_docentes} hrs/semana "
        f"(calculadas a razón de {horas_por_materia} hrs/semana frente a grupo).\n\n"
        f"5. TRAZABILIDAD Y RESPALDO DE INTEGRIDAD:\n"
        f"   El presente análisis fue procesado mediante el motor RACO v1.2 (ADR-0002) y cuenta con "
        f"respaldo de integridad criptográfica SHA-256 sobre el corte de entrada:\n"
        f"   [{hash_corto}]"
    )


def _aplicar_layout_plotly(fig: go.Figure, tema: Dict[str, Any], altura: int = 330) -> go.Figure:
    """Aplica estilo minimalista y colores del tema activo a cualquier gráfica Plotly."""
    grid_color = "rgba(148, 163, 184, 0.16)" if tema["is_dark"] else "rgba(15, 23, 42, 0.08)"
    fig.update_layout(
        height=altura,
        margin=dict(l=12, r=12, t=34, b=16),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=tema["text_main"], size=12),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1,
            font=dict(size=11, color=tema["text_muted"]),
        ),
        xaxis=dict(gridcolor=grid_color, zeroline=False),
        yaxis=dict(gridcolor=grid_color, zeroline=False),
    )
    return fig


@st.cache_data(show_spinner=False)
def obtener_plantilla_bytes() -> bytes:
    """Genera y cachea en memoria los bytes de la plantilla Excel descargable."""
    return generar_plantilla_excel().getvalue()


@st.cache_data(show_spinner=False)
def obtener_dictamen_excel_cacheado(
    input_sha256: str,
    optimizaciones_dump: Tuple[Dict[str, Any], ...],
    grupos_dump: Tuple[Dict[str, Any], ...],
    tolerancia_tau: int,
    override_cupo: Optional[int],
    horas_materia: int,
    git_commit_tag: str,
    alertas_dump: Tuple[Dict[str, Any], ...],
) -> bytes:
    """Genera y cachea el libro Excel (.xlsx) oficial a partir de estructuras inmutables/serializables."""
    optimizaciones_objs = [ResumenMateria.model_validate(d) for d in optimizaciones_dump]
    grupos_objs = [GrupoInput.model_validate(d) for d in grupos_dump]
    parametros = {
        "tolerancia_tau": tolerancia_tau,
        "override_cupo": override_cupo,
        "horas_materia": horas_materia,
        "git_commit_tag": git_commit_tag,
        "input_sha256": input_sha256,
    }
    stream = generar_dictamen_excel(
        raw_input_text="",
        optimizaciones=optimizaciones_objs,
        grupos_input=grupos_objs,
        parametros=parametros,
        alertas_saes=list(alertas_dump),
    )
    return stream.getvalue()


# Inicialización de Session State
if "tema_visual" not in st.session_state:
    st.session_state["tema_visual"] = DEFAULT_THEME_NAME
if "saes_raw_text" not in st.session_state:
    st.session_state["saes_raw_text"] = ""
if "saes_clipboard_input" not in st.session_state:
    st.session_state["saes_clipboard_input"] = st.session_state["saes_raw_text"]
if "modo_fuente" not in st.session_state:
    st.session_state["modo_fuente"] = "clipboard"
if "es_sintetico" not in st.session_state:
    st.session_state["es_sintetico"] = False
if "expander_ingesta_abierto" not in st.session_state:
    st.session_state["expander_ingesta_abierto"] = True
if "mostrar_aviso_vacio" not in st.session_state:
    st.session_state["mostrar_aviso_vacio"] = False
if "uploader_key" not in st.session_state:
    st.session_state["uploader_key"] = 0
if "mostrar_tutorial" not in st.session_state:
    st.session_state["mostrar_tutorial"] = False
if "tutorial_completado" not in st.session_state:
    st.session_state["tutorial_completado"] = False
if "tutorial_paso" not in st.session_state:
    st.session_state["tutorial_paso"] = 0


PASOS_TUTORIAL: List[Dict[str, str]] = [
    {
        "titulo": "🎓 Bienvenido a RACO (ESCOM - IPN)",
        "descripcion": (
            "**RACO (*Risk-Adjusted Capacity Optimizer*)** es el asistente técnico para Presidentes de Academia, "
            "Jefes de Departamento y Subdirección Académica de la **Escuela Superior de Cómputo (IPN)**.\n\n"
            "- **¿Qué resuelve?** Analiza en menos de un segundo los reportes de ocupabilidad del SAES para recomendar "
            "qué grupos **abrir, conservar o consolidar**.\n"
            "- **Política de Cero Rechazo:** Garantiza el **100% de cobertura** sobre la matrícula observada.\n"
            "- **Base Histórica SQLite:** Resguarda y explora visualmente los cortes `2021-1` a `2026-2` de ISC, IIA y LCD."
        ),
        "elemento_ui": "📍 **Dónde mirar:** Selector de tema y controles en la barra lateral izquierda.",
    },
    {
        "titulo": "📋 Paso 1: Ingresa la Tabla del SAES o Carga un Corte Histórico",
        "descripcion": (
            "Tienes tres formas rápidas para analizar la oferta:\n\n"
            "1. **Pegar desde SAES (Portapapeles):** Copia las filas desde *Académica » Ocupabilidad Horario* (`Ctrl+C`), "
            "pégalas (`Ctrl+V`) y presiona **`⚡ Analizar tabla pegada`** (o **`📋 Cargar Ejemplo SAES`**).\n"
            "2. **Subir archivo (`.csv` / `.xlsx`):** Sube una tabla exportada o descarga la plantilla oficial.\n"
            "3. **Cargar de Base Histórica (SQLite):** Selecciona cualquier corte guardado en `raco_historico.db`."
        ),
        "elemento_ui": "📍 **Dónde mirar:** Selector `Método de Entrada` en la barra lateral y pestaña `📊 Análisis de Oferta Actual`.",
    },
    {
        "titulo": "⚙️ Paso 2: Simula Escenarios con Cupo Blando (τ) y Horas Docentes",
        "descripcion": (
            "En la barra lateral izquierda puedes ajustar en vivo:\n\n"
            "- **Tolerancia de Sobrecupo ($\\tau = 2$):** Absorbe excedentes mínimos antes de abrir un nuevo grupo "
            "($\\text{Capacidad Efectiva} = \\text{Cupo} + \\tau$).\n"
            "- **Cupo Modal y Blindaje Automático (ADR-0002):** Protege **Laboratorios (18 plazas)** y **Trabajo Terminal (`Turno X`, 250 plazas)**.\n"
            "- **Horas Semanales, Filtro de Turno (`M`, `V`, `X`) y Techo Presupuestal Global.**"
        ),
        "elemento_ui": "📍 **Dónde mirar:** Controles de simulación en la barra lateral izquierda.",
    },
    {
        "titulo": "🗄️ Paso 3: Explora la Base Histórica y Carga Masiva Express",
        "descripcion": (
            "En la pestaña **`🗄️ Base Histórica`** dispones de:\n\n"
            "- **📈 Explorador Visual:** Gráficas interactivas de evolución semestral (`2021-1`–`2026-2`), ocupación por turno y semestre del plan, y Top 10 materias saturadas.\n"
            "- **📥 Carga y Respaldo:** Script extractor multi-semestre para SAES, captura manual y respaldo portable en `.json`."
        ),
        "elemento_ui": "📍 **Dónde mirar:** Pestaña `🗄️ Base Histórica`.",
    },
    {
        "titulo": "📥 Paso 4: Descarga el Dictamen Oficial en Excel (SHA-256)",
        "descripcion": (
            "Al finalizar tu simulación, haz clic en **`📥 Descargar Informe Técnico de Apoyo (.xlsx)`** en la barra lateral.\n\n"
            "- Genera un libro oficial de 4 pestañas (*Carátula y Supuestos*, *Resumen Directivo*, *Detalle por Grupo* y *Semáforo de Tiras*).\n"
            "- Incluye un **Sello Digital de Integridad SHA-256** para respaldar tus minutas de Academia."
        ),
        "elemento_ui": "📍 **Dónde mirar:** Sección `📄 Exportación Oficial` en la barra lateral izquierda.",
    },
]


def _on_abrir_tutorial_click() -> None:
    st.session_state["tutorial_paso"] = 0
    st.session_state["mostrar_tutorial"] = True


def _on_tutorial_prev() -> None:
    paso_actual = int(st.session_state.get("tutorial_paso", 0))
    st.session_state["tutorial_paso"] = max(0, paso_actual - 1)
    st.session_state["mostrar_tutorial"] = True


def _on_tutorial_next() -> None:
    total_pasos = len(PASOS_TUTORIAL)
    paso_actual = int(st.session_state.get("tutorial_paso", 0))
    st.session_state["tutorial_paso"] = min(total_pasos - 1, paso_actual + 1)
    st.session_state["mostrar_tutorial"] = True


def _on_tutorial_close() -> None:
    st.session_state["tutorial_completado"] = True
    st.session_state["mostrar_tutorial"] = False
    st.session_state["tutorial_paso"] = 0


def _on_tutorial_demo() -> None:
    st.session_state["modo_fuente"] = "clipboard"
    st.session_state["saes_clipboard_input"] = EJEMPLO_SAES_TEXT
    st.session_state["saes_raw_text"] = EJEMPLO_SAES_TEXT
    st.session_state["mostrar_aviso_vacio"] = False
    st.session_state["expander_ingesta_abierto"] = False
    st.session_state["tutorial_completado"] = True
    st.session_state["mostrar_tutorial"] = False
    st.session_state["tutorial_paso"] = 0


@st.dialog("🎓 Guía Interactiva de Uso — RACO (ESCOM - IPN)", width="large")
def mostrar_modal_tutorial() -> None:
    total_pasos = len(PASOS_TUTORIAL)
    paso_idx = max(0, min(int(st.session_state.get("tutorial_paso", 0)), total_pasos - 1))
    paso_actual = PASOS_TUTORIAL[paso_idx]

    st.progress((paso_idx + 1) / total_pasos, text=f"Paso {paso_idx + 1} de {total_pasos}")
    st.subheader(paso_actual["titulo"])
    st.markdown(paso_actual["descripcion"])
    st.info(paso_actual["elemento_ui"])
    st.divider()

    if paso_idx < total_pasos - 1:
        col_skip, col_prev, col_next = st.columns([1.2, 1, 1.2])
        with col_skip:
            if st.button("⏭️ Saltar tutorial", use_container_width=True, key="btn_tut_skip", on_click=_on_tutorial_close):
                st.rerun()
        with col_prev:
            st.button("⬅️ Anterior", use_container_width=True, disabled=(paso_idx == 0), key="btn_tut_prev", on_click=_on_tutorial_prev)
        with col_next:
            st.button("Siguiente ➡️", type="primary", use_container_width=True, key="btn_tut_next", on_click=_on_tutorial_next)
    else:
        col_prev, col_demo, col_finish = st.columns([1, 1.3, 1.3])
        with col_prev:
            st.button("⬅️ Anterior", use_container_width=True, key="btn_tut_prev_last", on_click=_on_tutorial_prev)
        with col_demo:
            if st.button("🚀 Probar con Ejemplo SAES", use_container_width=True, key="btn_tut_demo", on_click=_on_tutorial_demo):
                st.rerun()
        with col_finish:
            if st.button("✅ ¡Empezar a usar RACO!", type="primary", use_container_width=True, key="btn_tut_finish", on_click=_on_tutorial_close):
                st.rerun()


def _on_textarea_change() -> None:
    texto = st.session_state.get("saes_clipboard_input", "")
    st.session_state["saes_raw_text"] = texto
    if texto.strip():
        st.session_state["mostrar_aviso_vacio"] = False
        st.session_state["expander_ingesta_abierto"] = False


def _on_analizar_tabla_click() -> None:
    texto = st.session_state.get("saes_clipboard_input", "")
    st.session_state["saes_raw_text"] = texto
    if texto.strip():
        st.session_state["mostrar_aviso_vacio"] = False
        st.session_state["expander_ingesta_abierto"] = False
    else:
        st.session_state["mostrar_aviso_vacio"] = True
        st.session_state["expander_ingesta_abierto"] = True


def _on_cargar_ejemplo_click() -> None:
    st.session_state["saes_clipboard_input"] = EJEMPLO_SAES_TEXT
    st.session_state["saes_raw_text"] = EJEMPLO_SAES_TEXT
    st.session_state["mostrar_aviso_vacio"] = False
    st.session_state["expander_ingesta_abierto"] = False


def _on_limpiar_datos_click() -> None:
    st.session_state["saes_clipboard_input"] = ""
    st.session_state["saes_raw_text"] = ""
    st.session_state["es_sintetico"] = False
    st.session_state["mostrar_aviso_vacio"] = False
    st.session_state["expander_ingesta_abierto"] = True
    st.session_state["uploader_key"] += 1


# Inicializar base SQLite y consultar estado de cobertura
init_db()
cobertura_global = obtener_matriz_cobertura()
cortes_cargados = cobertura_global["cortes_cubiertos"]
cortes_esperados = cobertura_global["total_esperados"]

# --- BARRA LATERAL MINIMALISTA ---
tema_seleccionado = st.sidebar.selectbox(
    "🎨 Tema visual",
    options=list(THEMES.keys()),
    key="tema_visual",
)
tema_activo = THEMES.get(tema_seleccionado, THEMES[DEFAULT_THEME_NAME])
st.markdown(generar_css_tema(tema_seleccionado), unsafe_allow_html=True)

st.sidebar.divider()

# Disparo controlado del tutorial
if st.session_state.get("mostrar_tutorial", False):
    st.session_state["mostrar_tutorial"] = False
    st.session_state["tutorial_completado"] = True
    mostrar_modal_tutorial()

# --- ENCABEZADO COMPACTO ---
st.markdown(
    f"""
    <div class="raco-header-card">
        <div>
            <div class="raco-header-title">🎓 RACO · Planeación de Oferta Académica ESCOM</div>
            <div class="raco-header-sub">Risk-Adjusted Capacity Optimizer — Instituto Politécnico Nacional</div>
        </div>
        <div class="raco-status-pill">🗄️ {cortes_cargados} / {cortes_esperados} cortes cargados</div>
    </div>
    """,
    unsafe_allow_html=True,
)

# --- NAVEGACIÓN PRINCIPAL EN 3 PESTAÑAS ---
tab_analisis, tab_historico, tab_guia = st.tabs([
    "📊 Análisis de Oferta Actual",
    "🗄️ Base Histórica",
    "❓ Guía y Metodología",
])

with tab_analisis:
    # Controles de ingesta y simulación en la barra lateral
    st.sidebar.subheader("📥 Ingesta y Simulación")

    _modos_orden = ["clipboard", "file", "sqlite"]
    _modo_actual = st.session_state.get("modo_fuente", "clipboard")
    _idx_modo = _modos_orden.index(_modo_actual) if _modo_actual in _modos_orden else 0

    metodo_ingesta = st.sidebar.radio(
        "Método de Entrada:",
        options=[
            "Pegar desde SAES (Portapapeles)",
            "Subir archivo (.csv / .xlsx)",
            "Cargar de Base Histórica (SQLite)",
        ],
        index=_idx_modo,
    )

    grupos_input: List[GrupoInput] = []
    demanda_agregada: Dict[Tuple[str, Turno], int] = {}
    df_clipboard_raw: pd.DataFrame = pd.DataFrame()
    hubo_error_ingesta = False
    input_sha256 = ""
    lineas_omitidas = 0

    if metodo_ingesta == "Pegar desde SAES (Portapapeles)":
        st.session_state["modo_fuente"] = "clipboard"
        st.session_state["es_sintetico"] = False

        with st.expander(
            "📋 Ingesta de datos SAES (Copiar / Pegar)",
            expanded=st.session_state["expander_ingesta_abierto"],
        ):
            st.text_area(
                "Pega directamente la tabla copiada del SAES (Ctrl+V):",
                height=150,
                key="saes_clipboard_input",
                on_change=_on_textarea_change,
                placeholder=(
                    "1AM1\tA101\tFUNDAMENTOS DE PROGRAMACION\t1\t33\t33\t0\n"
                    "2AM1\tA201\tALGEBRA LINEAL\t2\t36\t37\t-1\n"
                    "7AX1\tA703\tTRABAJO TERMINAL I\t7\t250\t0\t250"
                ),
            )

            btn_col1, btn_col2 = st.columns(2)
            with btn_col1:
                st.button(
                    "⚡ Analizar tabla pegada",
                    type="primary",
                    use_container_width=True,
                    on_click=_on_analizar_tabla_click,
                )
            with btn_col2:
                st.button(
                    "📋 Cargar Ejemplo SAES",
                    use_container_width=True,
                    on_click=_on_cargar_ejemplo_click,
                )

            if st.session_state.get("mostrar_aviso_vacio", False):
                st.warning(
                    "📋 El cuadro está vacío. Entra al SAES (**Académica » Ocupabilidad Horario**), "
                    "copia las filas (`Ctrl+C`), pégalas arriba (`Ctrl+V`) y presiona **⚡ Analizar tabla pegada**."
                )

        raw_source_content = st.session_state["saes_raw_text"]

        if raw_source_content.strip():
            text_norm = raw_source_content.replace("\r\n", "\n").replace("\r", "\n").strip()
            input_sha256 = hashlib.sha256(text_norm.encode("utf-8")).hexdigest().upper()
            try:
                total_lineas_no_vacias = len([l for l in raw_source_content.splitlines() if l.strip()])
                df_clipboard_raw = parse_saes_clipboard_text(raw_source_content)
                lineas_omitidas = max(0, total_lineas_no_vacias - len(df_clipboard_raw))

                if not df_clipboard_raw.empty:
                    for _, row in df_clipboard_raw.iterrows():
                        demanda_calc = int(row["cupo"]) - int(row["disponibles"])
                        demanda_final = max(int(row["inscritos"]), demanda_calc)
                        g_obj = GrupoInput(
                            materia=str(row["nombre_materia"]).strip(),
                            grupo=str(row["grupo"]).strip(),
                            turno=row["turno"],
                            cupo_max=int(row["cupo"]),
                            inscritos_actuales=int(row["inscritos"]),
                            demanda_estimada=demanda_final,
                            materia_id=str(row["materia_id"]).strip(),
                            semestre=int(row["semestre"]) if pd.notna(row["semestre"]) else None,
                            carrera=str(row["carrera"]).strip(),
                        )
                        grupos_input.append(g_obj)
                        key = (g_obj.materia, g_obj.turno)
                        demanda_agregada[key] = demanda_agregada.get(key, 0) + g_obj.demanda_estimada

                    col_met1, col_met2, col_met3 = st.columns([2, 2, 1])
                    col_met1.success(f"✅ **{len(grupos_input)}** grupos procesados")
                    if lineas_omitidas > 0:
                        col_met2.warning(f"⚠️ **{lineas_omitidas}** líneas omitidas")
                    with col_met3:
                        st.button("🔄 Limpiar", use_container_width=True, on_click=_on_limpiar_datos_click)
                else:
                    st.warning("⚠️ No se detectaron filas válidas en el texto pegado.")
            except Exception as e:
                st.error(f"❌ Error al procesar portapapeles: {e}")
                hubo_error_ingesta = True

    elif metodo_ingesta == "Subir archivo (.csv / .xlsx)":
        st.session_state["modo_fuente"] = "file"
        uploaded_file = st.sidebar.file_uploader(
            "Cargar Oferta / Demanda (.csv, .xlsx)",
            type=["csv", "xlsx", "xls"],
            key=f"file_uploader_{st.session_state['uploader_key']}",
            help="Acepta tablas exportadas del SAES o el esquema estándar.",
        )
        st.sidebar.download_button(
            label="📄 Descargar plantilla (.xlsx)",
            data=obtener_plantilla_bytes(),
            file_name="Plantilla_SAES_RACO_ESCOM.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
        btn_sintetico = st.sidebar.button("Cargar sintéticos (Demo)", use_container_width=True)

        default_csv = Path("data/synthetic_escom.csv")
        file_to_parse = None

        if uploaded_file is not None:
            file_to_parse = uploaded_file
            file_bytes = uploaded_file.getvalue()
            input_sha256 = hashlib.sha256(file_bytes).hexdigest().upper()
            st.session_state["es_sintetico"] = False
        elif btn_sintetico or st.session_state["es_sintetico"]:
            st.session_state["es_sintetico"] = True
            file_to_parse = default_csv
            raw_text_syn = default_csv.read_text(encoding="utf-8") if default_csv.exists() else "synthetic"
            text_norm_syn = raw_text_syn.replace("\r\n", "\n").replace("\r", "\n").strip()
            input_sha256 = hashlib.sha256(text_norm_syn.encode("utf-8")).hexdigest().upper()

        if file_to_parse:
            try:
                grupos_input, demanda_agregada = parse_academic_data(file_to_parse)
                col_f1, col_f2 = st.columns([3, 1])
                col_f1.success(f"✅ **{len(grupos_input)}** grupos cargados desde archivo.")
                with col_f2:
                    st.button("🔄 Limpiar", use_container_width=True, on_click=_on_limpiar_datos_click)
            except Exception as e:
                st.sidebar.error(f"❌ Error al procesar archivo: {e}")
                hubo_error_ingesta = True
    else:
        st.session_state["modo_fuente"] = "sqlite"
        st.session_state["es_sintetico"] = False
        cortes_disponibles = cobertura_global["detalle_cortes"]
        if not cortes_disponibles:
            st.sidebar.info("Sin cortes en SQLite.")
            st.info(
                "🗄️ No hay cortes históricos guardados. Ve a **🗄️ Base Histórica → 📥 Carga y Respaldo** "
                "para registrar el primer corte de ISC, IIA o LCD."
            )
        else:
            opciones_cortes = {
                f"{c.semestre} | {c.carrera} ({c.total_grupos} grupos, {c.total_inscritos} inscritos)": c.id
                for c in cortes_disponibles
            }
            corte_label = st.sidebar.selectbox(
                "Corte guardado:",
                options=list(opciones_cortes.keys()),
                key="select_corte_sqlite",
            )
            corte_id_sel = opciones_cortes[corte_label]
            try:
                corte_info, grupos_input, demanda_agregada = cargar_grupos_corte(corte_id_sel)
                serial_sqlite = "|".join(
                    f"{g.grupo}:{g.materia_id}:{g.cupo_max}:{g.inscritos_actuales}:{g.demanda_estimada}"
                    for g in grupos_input
                )
                input_sha256 = hashlib.sha256(
                    f"{corte_info.carrera}|{corte_info.semestre}|{serial_sqlite}".encode("utf-8")
                ).hexdigest().upper()
                st.success(
                    f"🗄️ Corte cargado: **{corte_info.carrera} — {corte_info.semestre}** "
                    f"(**{len(grupos_input)}** grupos, **{corte_info.total_inscritos}** inscritos)."
                )
            except Exception as e:
                st.sidebar.error(f"❌ Error al cargar corte: {e}")
                hubo_error_ingesta = True

    if st.session_state.get("es_sintetico", False):
        st.warning("⚠️ **MODO DEMOSTRACIÓN:** Utilizando datos sintéticos de prueba.")

    # Parámetros de optimización en sidebar
    tolerancia_tau = st.sidebar.slider(
        "Tolerancia de Sobrecupo (τ)",
        min_value=0,
        max_value=5,
        value=2,
        step=1,
        help="Cupo blando (ADR-0002): alumnos absorbibles antes de abrir un nuevo grupo.",
    )
    forzar_cupo = st.sidebar.checkbox(
        "Forzar cupo uniforme global",
        value=False,
        help="Desactivado usa automáticamente el cupo modal de cada materia.",
    )
    override_cupo_val = None
    if forzar_cupo:
        override_cupo_val = st.sidebar.slider("Cupo Uniforme Objetivo", 20, 45, 35, 1)

    horas_por_materia = st.sidebar.number_input(
        "Horas semanales por grupo",
        min_value=1,
        max_value=10,
        value=4,
        step=1,
    )
    filtro_turno = st.sidebar.selectbox(
        "Filtro de Turno",
        options=["Todos", "Matutino (M)", "Vespertino (V)", "Mixto / Admin (X)"],
        index=0,
    )

    # Pipeline de procesamiento
    if grupos_input and not hubo_error_ingesta:
        claves_unicas = sorted(list(demanda_agregada.keys()), key=lambda x: (x[0], x[1].value))
        resumenes_iniciales: List[ResumenMateria] = []

        for materia, turno in claves_unicas:
            demanda = demanda_agregada[(materia, turno)]
            resumen = optimizar_materia_turno(
                materia=materia,
                turno=turno,
                demanda=demanda,
                grupos_existentes=grupos_input,
                override_cupo=override_cupo_val,
                tolerancia=tolerancia_tau,
            )
            resumenes_iniciales.append(resumen)

        total_grupos_actuales = sum(r.grupos_actuales for r in resumenes_iniciales)
        habilitar_techo = st.sidebar.checkbox("Techo Presupuestal Global", value=False)
        resumenes_finales = resumenes_iniciales
        if habilitar_techo:
            max_grupos_global = st.sidebar.slider(
                "Máximo de Grupos",
                min_value=1,
                max_value=max(1, total_grupos_actuales * 2),
                value=max(1, total_grupos_actuales),
                step=1,
            )
            resumenes_finales = aplicar_techo_global(resumenes_iniciales, max_grupos_global)

        if filtro_turno == "Matutino (M)":
            resumenes_mostrados = [r for r in resumenes_finales if r.turno == Turno.M]
        elif filtro_turno == "Vespertino (V)":
            resumenes_mostrados = [r for r in resumenes_finales if r.turno == Turno.V]
        elif filtro_turno == "Mixto / Admin (X)":
            resumenes_mostrados = [r for r in resumenes_finales if r.turno == Turno.X]
        else:
            resumenes_mostrados = resumenes_finales

        kpi_grupos_act = sum(r.grupos_actuales for r in resumenes_mostrados)
        kpi_grupos_prop = sum(r.grupos_propuestos for r in resumenes_mostrados)
        kpi_delta = kpi_grupos_prop - kpi_grupos_act
        kpi_demanda_total = sum(r.demanda_total for r in resumenes_mostrados)
        kpi_alumnos_atendidos = sum(
            sum(g.inscritos_estimados for g in r.grupos if g.accion != AccionGrupo.CERRAR)
            for r in resumenes_mostrados
        )
        kpi_horas_docentes = kpi_grupos_prop * int(horas_por_materia)

        col1, col2, col3, col4, col5 = st.columns(5, gap="small")
        col1.metric("Grupos Actuales", kpi_grupos_act)
        col2.metric("Grupos Propuestos", kpi_grupos_prop)
        col3.metric("Abrir (+) / Cerrar (−)", f"{kpi_delta:+d}", delta=kpi_delta, delta_color="inverse")
        col4.metric(
            "Alumnos Atendidos",
            f"{kpi_alumnos_atendidos} / {kpi_demanda_total}",
            f"{(kpi_alumnos_atendidos / kpi_demanda_total * 100):.1f}%" if kpi_demanda_total > 0 else "0%",
        )
        col5.metric("Horas Docentes", f"{kpi_horas_docentes} hrs/sem")

        alertas_saes_list = []
        if not df_clipboard_raw.empty and "discrepancia_saes" in df_clipboard_raw.columns:
            discrepancias = df_clipboard_raw[df_clipboard_raw["discrepancia_saes"] == True]
            if not discrepancias.empty:
                alertas_saes_list = discrepancias.to_dict(orient="records")
                with st.expander(f"⚠️ {len(discrepancias)} inconsistencias detectadas en datos SAES", expanded=False):
                    st.dataframe(
                        discrepancias[["grupo", "materia_id", "nombre_materia", "cupo", "inscritos", "disponibles"]],
                        use_container_width=True,
                        hide_index=True,
                    )

        tz_cdmx = ZoneInfo("America/Mexico_City")
        timestamp_str = datetime.now(tz_cdmx).strftime("%Y%m%d_%H%M%S")
        excel_bytes = obtener_dictamen_excel_cacheado(
            input_sha256=input_sha256,
            optimizaciones_dump=tuple(r.model_dump() for r in resumenes_finales),
            grupos_dump=tuple(g.model_dump() for g in grupos_input),
            tolerancia_tau=tolerancia_tau,
            override_cupo=override_cupo_val,
            horas_materia=int(horas_por_materia),
            git_commit_tag="v1.3.0",
            alertas_dump=tuple(alertas_saes_list),
        )

        st.sidebar.divider()
        st.sidebar.download_button(
            label="📥 Descargar Informe (.xlsx)",
            data=excel_bytes,
            file_name=f"Informe_Tecnico_RACO_ESCOM_{timestamp_str}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )

        st.write("")
        sub1, sub2, sub3, sub4 = st.tabs([
            "📊 Resumen Directivo",
            "📋 Detalle Operativo",
            "⚠️ Sobrecupo y Cierres",
            "🚦 Semáforo de Tiras",
        ])

        with sub1:
            filas_resumen = [
                {
                    "Materia": r.materia,
                    "Turno": r.turno.value,
                    "Matrícula Observada": r.demanda_total,
                    "Grupos Act.": r.grupos_actuales,
                    "Grupos Prop.": r.grupos_propuestos,
                    "Delta": r.delta_grupos,
                    "Cupo Promedio": f"{r.cupo_promedio:.1f}",
                }
                for r in resumenes_mostrados
            ]
            df_resumen = pd.DataFrame(filas_resumen)
            st.dataframe(df_resumen, use_container_width=True, hide_index=True)

            if not df_resumen.empty:
                fig_comp = go.Figure()
                etiquetas_m = df_resumen["Materia"] + " (" + df_resumen["Turno"] + ")"
                fig_comp.add_trace(
                    go.Bar(
                        name="Grupos Actuales",
                        x=etiquetas_m,
                        y=df_resumen["Grupos Act."],
                        marker_color=tema_activo["chart_palette"][1],
                    )
                )
                fig_comp.add_trace(
                    go.Bar(
                        name="Grupos Propuestos",
                        x=etiquetas_m,
                        y=df_resumen["Grupos Prop."],
                        marker_color=tema_activo["primary"],
                    )
                )
                fig_comp.update_layout(barmode="group", title="Comparativa: Grupos Actuales vs. Propuestos")
                st.plotly_chart(_aplicar_layout_plotly(fig_comp, tema_activo, altura=340), use_container_width=True)

            with st.expander("✉️ Justificación Lista para Correo / Minuta de Academia", expanded=False):
                texto_justificacion = _generar_justificacion_minuta(
                    resumenes=resumenes_mostrados,
                    kpi_grupos_act=kpi_grupos_act,
                    kpi_grupos_prop=kpi_grupos_prop,
                    kpi_delta=kpi_delta,
                    kpi_demanda_total=kpi_demanda_total,
                    kpi_alumnos_atendidos=kpi_alumnos_atendidos,
                    kpi_horas_docentes=kpi_horas_docentes,
                    tolerancia_tau=tolerancia_tau,
                    override_cupo=override_cupo_val,
                    horas_por_materia=int(horas_por_materia),
                    filtro_turno=filtro_turno,
                    input_sha256=input_sha256,
                )
                st.code(texto_justificacion, language=None)

        with sub2:
            clave_por_materia: Dict[str, str] = {}
            for g_in in grupos_input:
                if g_in.materia_id and g_in.materia not in clave_por_materia:
                    clave_por_materia[g_in.materia] = g_in.materia_id

            col_busq, col_acc = st.columns([2, 1])
            with col_busq:
                busqueda_detalle = st.text_input(
                    "Buscar por materia, clave o grupo",
                    placeholder="🔍 Buscar por materia, clave o grupo (ej. Cálculo, 1AM1)...",
                    label_visibility="collapsed",
                )
            with col_acc:
                filtro_accion = st.selectbox(
                    "Filtrar por acción",
                    options=["Todas las acciones", "ABRIR", "CERRAR", "CONSERVAR"],
                    index=0,
                    label_visibility="collapsed",
                )

            filas_detalle = []
            termino_norm = _normalizar_busqueda(busqueda_detalle.strip())

            for r in resumenes_mostrados:
                clave_mat = clave_por_materia.get(r.materia, "")
                for g in r.grupos:
                    if filtro_accion != "Todas las acciones" and g.accion.value != filtro_accion:
                        continue
                    if termino_norm and termino_norm not in _normalizar_busqueda(f"{g.materia} {clave_mat} {g.grupo_id}"):
                        continue
                    filas_detalle.append({
                        "Materia": g.materia,
                        "Turno": g.turno.value,
                        "Grupo ID": g.grupo_id,
                        "Acción": g.accion.value,
                        "Inscritos Estimados": g.inscritos_estimados,
                        "Cupo Asignado": g.cupo_asignado,
                        "Atípico / Protegido": "Sí" if g.es_atipico else "No",
                        "Justificación": g.justificacion,
                    })
            df_detalle = pd.DataFrame(filas_detalle)

            def highlight_accion(val):
                if val == "CONSERVAR":
                    return "background-color: #d1e7dd; color: #0f5132; font-weight: bold;"
                elif val == "ABRIR":
                    return "background-color: #cfe2ff; color: #084298; font-weight: bold;"
                elif val == "CERRAR":
                    return "background-color: #f8d7da; color: #842029; font-weight: bold;"
                return ""

            if not df_detalle.empty:
                st.dataframe(df_detalle.style.map(highlight_accion, subset=["Acción"]), use_container_width=True, hide_index=True)
            else:
                st.info("ℹ️ No hay grupos que coincidan con el criterio seleccionado.")

        with sub3:
            col_izq, col_der = st.columns(2)
            with col_izq:
                st.markdown("#### 🚨 Sobrecupo (Nuevos Grupos)")
                sobresaturadas = [r for r in resumenes_mostrados if r.delta_grupos > 0]
                if sobresaturadas:
                    for s in sobresaturadas:
                        st.warning(
                            f"**{s.materia} [{s.turno.value}]**: Matrícula **{s.demanda_total}** "
                            f"en {s.grupos_actuales} grupo(s). Abrir **{s.delta_grupos}**."
                        )
                else:
                    st.success("Sin materias con sobrecupo crítico.")
            with col_der:
                st.markdown("#### 📉 Subutilizadas (Consolidación)")
                subutilizadas = [r for r in resumenes_mostrados if r.delta_grupos < 0]
                if subutilizadas:
                    for u in subutilizadas:
                        st.info(
                            f"**{u.materia} [{u.turno.value}]**: Matrícula **{u.demanda_total}**. "
                            f"Consolidar **{abs(u.delta_grupos)}** grupo(s)."
                        )
                else:
                    st.success("Sin grupos excedentes para cierre.")

        with sub4:
            turno_filtro_enum: Optional[Turno] = None
            if filtro_turno == "Matutino (M)":
                turno_filtro_enum = Turno.M
            elif filtro_turno == "Vespertino (V)":
                turno_filtro_enum = Turno.V
            elif filtro_turno == "Mixto / Admin (X)":
                turno_filtro_enum = Turno.X

            nombres_turno = {Turno.M: "Matutino (M)", Turno.V: "Vespertino (V)", Turno.X: "Mixto / Admin (X)"}
            diagnosticos_tiras = evaluar_semaforo_tiras(grupos_input, filtro_turno=turno_filtro_enum)

            if diagnosticos_tiras:
                for tira in diagnosticos_tiras:
                    sem = tira["semestre"]
                    t_label = nombres_turno.get(tira["turno"], tira["turno"].value)
                    total_g = tira["total_grupos"]
                    sat_g = tira["grupos_saturados"]
                    mat_sat = ", ".join(tira["materias_saturadas"])

                    if tira["estado"] == "VERDE":
                        st.success(f"🟢 **Semestre {sem} — {t_label} [Tira Fluida]**: Cupo disponible ({total_g} grupo(s)).")
                    elif tira["estado"] == "AMARILLO":
                        st.warning(f"🟡 **Semestre {sem} — {t_label} [Tira Comprometida]**: {sat_g}/{total_g} saturados: {mat_sat}")
                    else:
                        st.error(f"🔴 **Semestre {sem} — {t_label} [Tira Bloqueada]**: {sat_g}/{total_g} sin cupo: {mat_sat}")
            else:
                st.info("No hay bloques de semestre y turno para mostrar.")
    else:
        st.info("Ingesta pendiente: pega una tabla del SAES, sube un archivo o carga un corte histórico desde la barra lateral.")

# --- PESTAÑA 2: BASE HISTÓRICA ---
with tab_historico:
    if st.session_state.get("hist_flash_msg"):
        st.success(st.session_state.pop("hist_flash_msg"))

    vista_hist = st.segmented_control(
        "Vista de Base Histórica:",
        options=["📈 Explorador Visual", "📥 Carga y Respaldo"],
        default="📈 Explorador Visual",
        key="hist_segmented_view",
        label_visibility="collapsed",
    )

    if vista_hist == "📈 Explorador Visual":
        col_f_car, col_f_sem = st.columns(2)
        with col_f_car:
            filtro_car_exp = st.selectbox(
                "Carrera",
                options=["Todas"] + CARRERAS_HISTORICAS,
                key="exp_filtro_carrera",
            )
        with col_f_sem:
            filtro_sem_exp = st.selectbox(
                "Semestre",
                options=["Todos"] + SEMESTRES_HISTORICOS,
                key="exp_filtro_semestre",
            )

        datos_exp = obtener_datos_explorador_historico(carrera=filtro_car_exp, semestre=filtro_sem_exp)

        ek1, ek2, ek3, ek4 = st.columns(4, gap="small")
        ek1.metric("Cortes Cubiertos", f"{cortes_cargados} / {cortes_esperados}")
        ek2.metric("Grupos Históricos", f"{datos_exp['total_grupos']:,}")
        ek3.metric("Matrícula Total", f"{datos_exp['total_inscritos']:,}")
        ek4.metric("Ocupación Promedio", f"{datos_exp['ocupacion_promedio_pct']:.1f}%")

        if datos_exp["total_grupos"] > 0:
            # Gráfica 1: Evolución Inscritos vs Cupo por semestre y carrera
            df_evo = datos_exp["evolucion_df"]
            if not df_evo.empty:
                fig_evo = go.Figure()
                for idx_c, car in enumerate(sorted(df_evo["carrera"].unique())):
                    sub_car = df_evo[df_evo["carrera"] == car]
                    color_c = tema_activo["chart_palette"][idx_c % len(tema_activo["chart_palette"])]
                    fig_evo.add_trace(
                        go.Scatter(
                            x=sub_car["semestre"],
                            y=sub_car["inscritos"],
                            name=f"{car} · Inscritos",
                            mode="lines+markers",
                            line=dict(color=color_c, width=3),
                            marker=dict(size=7),
                        )
                    )
                    fig_evo.add_trace(
                        go.Scatter(
                            x=sub_car["semestre"],
                            y=sub_car["cupo"],
                            name=f"{car} · Cupo",
                            mode="lines",
                            line=dict(color=color_c, width=1.8, dash="dot"),
                            opacity=0.65,
                        )
                    )
                fig_evo.update_layout(title="Evolución Histórica: Inscritos vs. Cupo Ofertado por Carrera")
                st.plotly_chart(_aplicar_layout_plotly(fig_evo, tema_activo, altura=350), use_container_width=True)

            # Gráfica 2: Ocupación por Turno y por Semestre del Plan
            col_g_izq, col_g_der = st.columns(2)
            with col_g_izq:
                df_turno = datos_exp["por_turno_df"]
                if not df_turno.empty:
                    fig_turno = go.Figure(
                        go.Bar(
                            x=df_turno["turno_label"],
                            y=df_turno["ocupacion_pct"],
                            text=df_turno["ocupacion_pct"].map(lambda v: f"{v:.1f}%"),
                            textposition="auto",
                            marker_color=tema_activo["primary"],
                        )
                    )
                    fig_turno.update_layout(title="Ocupación (%) por Turno", yaxis_title="% Ocupación")
                    st.plotly_chart(_aplicar_layout_plotly(fig_turno, tema_activo, altura=300), use_container_width=True)

            with col_g_der:
                df_plan = datos_exp["por_semestre_plan_df"]
                if not df_plan.empty:
                    fig_plan = go.Figure(
                        go.Bar(
                            x=df_plan["semestre_plan"],
                            y=df_plan["ocupacion_pct"],
                            text=df_plan["ocupacion_pct"].map(lambda v: f"{v:.1f}%"),
                            textposition="auto",
                            marker_color=tema_activo["accent"],
                        )
                    )
                    fig_plan.update_layout(title="Ocupación (%) por Semestre del Plan", yaxis_title="% Ocupación")
                    st.plotly_chart(_aplicar_layout_plotly(fig_plan, tema_activo, altura=300), use_container_width=True)

            # Gráfica 3: Top 10 Unidades de Aprendizaje con mayor saturación
            df_top = datos_exp["top_saturadas_df"]
            if not df_top.empty:
                df_top_plot = df_top.iloc[::-1].copy()
                etiquetas_ua = df_top_plot["clave_ua"] + " · " + df_top_plot["nombre_ua"].str.slice(0, 32)
                fig_top = go.Figure(
                    go.Bar(
                        x=df_top_plot["indice_saturacion_pct"],
                        y=etiquetas_ua,
                        orientation="h",
                        text=df_top_plot["indice_saturacion_pct"].map(lambda v: f"{v:.1f}%"),
                        textposition="auto",
                        marker_color=tema_activo["primary"],
                    )
                )
                fig_top.update_layout(title="Top 10 Unidades de Aprendizaje con Mayor Saturación (%)", xaxis_title="% Ocupación Histórica")
                st.plotly_chart(_aplicar_layout_plotly(fig_top, tema_activo, altura=370), use_container_width=True)
        else:
            st.info("📈 No hay registros históricos para los filtros seleccionados. Carga datos en **📥 Carga y Respaldo**.")

        # Matriz de Cobertura estilizada
        st.markdown("##### Matriz de Cobertura (`Semestre × Carrera`)")
        df_matriz = cobertura_global["matriz_df"]

        def _estilo_matriz_cobertura(val: str) -> str:
            if isinstance(val, str) and val.startswith("✅"):
                return f"background-color: {tema_activo['badge_ok_bg']}; color: {tema_activo['badge_ok_fg']}; font-weight: 600;"
            if isinstance(val, str) and val.startswith("⏳"):
                return f"background-color: {tema_activo['badge_pend_bg']}; color: {tema_activo['badge_pend_fg']};"
            return ""

        st.dataframe(
            df_matriz.style.map(_estilo_matriz_cobertura, subset=CARRERAS_HISTORICAS),
            use_container_width=True,
            hide_index=True,
        )

        # Tabla colapsable de cortes guardados + eliminación
        with st.expander("🗂️ Administrar cortes guardados (Ver / Eliminar)", expanded=False):
            detalle_cortes = cobertura_global["detalle_cortes"]
            if detalle_cortes:
                df_cortes = pd.DataFrame(
                    [
                        {
                            "ID": c.id,
                            "Carrera": c.carrera,
                            "Semestre": c.semestre,
                            "Grupos": c.total_grupos,
                            "Inscritos": c.total_inscritos,
                            "Fecha de Carga": c.fecha_carga,
                        }
                        for c in detalle_cortes
                    ]
                )
                st.dataframe(df_cortes, use_container_width=True, hide_index=True)

                col_del_sel, col_del_btn = st.columns([3, 1])
                opciones_del = {
                    f"ID #{c.id} — {c.carrera} {c.semestre} ({c.total_grupos} grupos)": c.id
                    for c in detalle_cortes
                }
                with col_del_sel:
                    corte_del_label = st.selectbox(
                        "Corte a eliminar:",
                        options=list(opciones_del.keys()),
                        key="select_eliminar_corte_hist",
                    )
                with col_del_btn:
                    st.write("")
                    if st.button("🗑️ Eliminar", use_container_width=True, key="btn_eliminar_corte_hist"):
                        if eliminar_corte_historico(opciones_del[corte_del_label]):
                            st.session_state["hist_flash_msg"] = f"🗑️ Corte eliminado ({corte_del_label})."
                            st.rerun()
            else:
                st.info("Aún no existen cortes registrados.")

    else:
        # Vista 2: Carga y Respaldo
        with st.expander("⚡ Carga Masiva Express desde SAES (Todos los semestres y carreras en 1 paso)", expanded=False):
            st.markdown(
                "1. Entra a `https://saes.escom.ipn.mx/Academica/Ocupabilidad_grupos.aspx` con tu sesión iniciada.\n"
                "2. Marca **Periodo Escolar Anterior** para habilitar los periodos históricos.\n"
                "3. Abre la Consola del navegador (`F12` → **Console**), pega el siguiente script y presiona `Enter`. "
                "Al finalizar se descargará `saes_historicos_raco.txt`."
            )
            st.code(JS_EXTRACTOR_SAES, language="javascript")

            bulk_file = st.file_uploader("Subir archivo saes_historicos_raco.txt", type=["txt"], key="bulk_saes_uploader")
            if st.button("🚀 Procesar e Importar Todo", type="primary", disabled=(bulk_file is None), key="btn_bulk_import"):
                raw_bytes = bulk_file.getvalue()
                try:
                    contenido_lote = raw_bytes.decode("utf-8")
                except UnicodeDecodeError:
                    contenido_lote = raw_bytes.decode("cp1252", errors="replace")

                resultados_lote = importar_lote_saes(contenido_lote)
                st.session_state["bulk_import_results"] = resultados_lote
                ok_count = sum(1 for r in resultados_lote if r["estatus"] == "ok")
                st.session_state["hist_flash_msg"] = (
                    f"⚡ Carga masiva finalizada: **{ok_count}** de **{len(resultados_lote)}** bloques importados."
                )
                st.rerun()

            if st.session_state.get("bulk_import_results"):
                st.dataframe(pd.DataFrame(st.session_state["bulk_import_results"]), use_container_width=True, hide_index=True)

        st.markdown("##### Captura Individual por Carrera y Semestre")
        col_hist_car, col_hist_sem = st.columns(2)
        with col_hist_car:
            carrera_hist = st.selectbox("Carrera:", options=CARRERAS_HISTORICAS, key="hist_select_carrera")
        with col_hist_sem:
            semestre_hist = st.selectbox("Semestre:", options=SEMESTRES_HISTORICOS, key="hist_select_semestre")

        raw_hist_text = st.text_area(
            "Pega la tabla de ocupabilidad copiada del SAES (Ctrl+V):",
            height=190,
            key="hist_clipboard_text",
            placeholder=(
                "1AM1\tA101\tFUNDAMENTOS DE PROGRAMACION\t1\t33\t33\t0\n"
                "2AM1\tA201\tALGEBRA LINEAL\t2\t36\t37\t-1\n"
                "7AX1\tA703\tTRABAJO TERMINAL I\t7\t250\t0\t250"
            ),
        )

        if raw_hist_text.strip():
            lineas_no_vacias_hist = len([l for l in raw_hist_text.splitlines() if l.strip()])
            df_hist_preview = parse_saes_clipboard_text(raw_hist_text)
            lineas_omitidas_hist = max(0, lineas_no_vacias_hist - len(df_hist_preview))

            if not df_hist_preview.empty:
                error_validacion_hist = None
                try:
                    grupos_hist_validos = dataframe_saes_a_grupos_historicos(df_hist_preview)
                except ValidationError as val_err:
                    error_validacion_hist = val_err
                    grupos_hist_validos = []

                if error_validacion_hist is not None:
                    st.error(f"❌ Registros inválidos en la tabla pegada:\n`{error_validacion_hist}`")
                    st.button("💾 Guardar en Base Histórica", disabled=True, key="btn_guardar_historico_disabled_valerr")
                else:
                    total_inscritos_hist = sum(g.inscritos for g in grupos_hist_validos)
                    discrepancias_hist = (
                        int(df_hist_preview["discrepancia_saes"].sum())
                        if "discrepancia_saes" in df_hist_preview.columns
                        else 0
                    )
                    pv_c1, pv_c2, pv_c3 = st.columns(3)
                    pv_c1.metric("Grupos Detectados", len(grupos_hist_validos))
                    pv_c2.metric("Inscritos Totales", total_inscritos_hist)
                    pv_c3.metric("Alertas SAES", discrepancias_hist)
                    if lineas_omitidas_hist > 0:
                        st.warning(f"⚠️ Se omitieron **{lineas_omitidas_hist}** línea(s) no conformes.")

                    if st.button("💾 Guardar en Base Histórica", type="primary", key="btn_guardar_historico"):
                        corte_id_guardado = guardar_corte_historico(
                            carrera=carrera_hist,
                            semestre=semestre_hist,
                            grupos=grupos_hist_validos,
                        )
                        st.session_state["hist_flash_msg"] = (
                            f"✅ Corte **{carrera_hist} — {semestre_hist}** guardado (ID #{corte_id_guardado}, "
                            f"{len(grupos_hist_validos)} grupos)."
                        )
                        st.rerun()
            else:
                st.warning("⚠️ No se detectaron filas válidas con formato SAES.")
                st.button("💾 Guardar en Base Histórica", disabled=True, key="btn_guardar_historico_disabled_invalid")
        else:
            st.button("💾 Guardar en Base Histórica", disabled=True, key="btn_guardar_historico_disabled_empty")

        st.divider()
        st.markdown("##### Respaldo y Restauración Portable (.json)")
        col_bk_down, col_bk_up, col_bk_btn = st.columns([1.2, 1.8, 1])
        with col_bk_down:
            st.write("")
            st.download_button(
                label="💾 Descargar respaldo (.json)",
                data=exportar_respaldo_json().encode("utf-8"),
                file_name="raco_historico_backup.json",
                mime="application/json",
                use_container_width=True,
                key="btn_descargar_respaldo_json",
            )
        with col_bk_up:
            backup_json_file = st.file_uploader(
                "Restaurar respaldo (.json)",
                type=["json"],
                key="backup_json_uploader",
                label_visibility="collapsed",
            )
        with col_bk_btn:
            st.write("")
            if st.button("♻️ Restaurar JSON", disabled=(backup_json_file is None), use_container_width=True, key="btn_restaurar_respaldo_json"):
                try:
                    num_restaurados = importar_respaldo_json(backup_json_file.getvalue().decode("utf-8"))
                    st.session_state["hist_flash_msg"] = f"♻️ Respaldo restaurado: **{num_restaurados}** corte(s) cargados."
                    st.rerun()
                except Exception as exc:
                    st.error(f"❌ Error al restaurar respaldo JSON: {exc}")

# --- PESTAÑA 3: GUÍA Y METODOLOGÍA ---
with tab_guia:
    col_g_hdr, col_g_btn = st.columns([3.5, 1.5])
    with col_g_hdr:
        st.subheader("❓ Guía Rápida, Metodología y Soporte Académico")
        st.caption("Documentación operativa para Academias y Jefaturas de Departamento — ESCOM IPN")
    with col_g_btn:
        st.write("")
        st.button(
            "🎓 Abrir Tour Guiado",
            type="primary",
            key="btn_footer_tour",
            on_click=_on_abrir_tutorial_click,
            use_container_width=True,
        )

    with st.expander("📖 ¿Cómo interpretar este informe?", expanded=True):
        st.markdown(
            "- **Matrícula Observada:** Alumnos registrados o con cupo agotado en SAES (no sustituye encuestas de demanda no atendida).\n"
            "- **Tolerancia tau (τ) / Cupo Blando:** Excedente de sobrecupo admisible por grupo antes de justificar la apertura de una nueva aula.\n"
            "- **Grupos Zombi:** Grupos con matrícula nula o mínima (≤ 0.6 del cupo modal) que ameritan consolidación.\n"
            "- **Macro-grupos Administrativos (Turno X):** Grupos de Trabajo Terminal (250+ cupos) protegidos de partición física en aulas.\n"
            "- **Acciones:** **CONSERVAR** (se mantiene), **ABRIR** (nueva sección por sobrecupo) y **CERRAR / CONSOLIDAR** (reubicación docente)."
        )

    st.markdown("##### Preguntas Frecuentes (FAQs)")
    with st.expander("1. ¿RACO se conecta, lee o modifica algo directamente en el SAES?", expanded=False):
        st.markdown(
            "**No.** RACO opera de forma **100% independiente y no invasiva** sobre la tabla que copias o subes en `.csv` / `.xlsx`. "
            "No solicita contraseñas ni realiza consultas automatizadas desde el servidor."
        )

    with st.expander("2. ¿Por qué un grupo con 37 alumnos y cupo de 36 no recomienda abrir otro grupo?", expanded=False):
        st.markdown(
            "Porque RACO aplica por defecto una **Tolerancia de Sobrecupo ($\\tau = 2$)** bajo el modelo de *Cupo Blando* (**ADR-0002**), "
            "absorbiendo excedentes de 1 o 2 alumnos ($\\text{Capacidad Efectiva} = \\text{Cupo} + \\tau$) para evitar grupos antieconómicos."
        )

    with st.expander("3. ¿Cómo protege RACO los Laboratorios y Trabajo Terminal (Turno X)?", expanded=False):
        st.markdown(
            "El motor identifica y aísla grupos atípicos (**`Atípico / Protegido = Sí`**): respeta **Laboratorios (18 plazas)** "
            "y protege **Trabajo Terminal (`Turno X`, 250+ plazas)** contra cierres automáticos."
        )

    with st.expander("4. ¿Qué significa cuando el SAES muestra disponibles negativos (-1, -2) o discrepancias?", expanded=False):
        st.markdown(
            "En inscripciones reales, altas manuales generan disponibilidad negativa ($\\text{Disponibles} = \\text{Cupo} - \\text{Inscritos}$). "
            "RACO calcula la demanda real como $\\max(\\text{inscritos}, \\text{cupo} - \\text{disponibles})$ y reporta cualquier inconsistencia."
        )

    with st.expander("5. ¿Para qué sirve el Sello Criptográfico SHA-256 en el Excel descargable?", expanded=False):
        st.markdown(
            "El `.xlsx` incluye en su carátula una firma **SHA-256** de 64 caracteres calculada sobre los datos de entrada, "
            "certificando ante Subdirección Académica y Academias que las cifras base no fueron alteradas manualmente."
        )

    st.divider()
    st.caption(
        "ESCOM — Instituto Politécnico Nacional · RACO (Recomendador de Apertura y Cierre de Oferta) · "
        "Herramienta de apoyo a la decisión académica (sin conexión directa al SAES)."
    )

# --- PIE COMPACTO DEL SIDEBAR: ESTADO DE BASE HISTÓRICA ---
total_inscritos_db = sum(c.total_inscritos for c in cobertura_global["detalle_cortes"])
total_grupos_db = sum(c.total_grupos for c in cobertura_global["detalle_cortes"])
st.sidebar.divider()
st.sidebar.markdown(
    f"""
    <div class="raco-db-card">
        <strong>🗄️ Estado de raco_historico.db</strong><br/>
        Cortes: <b>{cortes_cargados} / {cortes_esperados}</b> ({cobertura_global['porcentaje_cobertura']:.0f}%)<br/>
        Grupos: <b>{total_grupos_db:,}</b> · Matrícula: <b>{total_inscritos_db:,}</b>
    </div>
    """,
    unsafe_allow_html=True,
)
