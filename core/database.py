from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, Iterator, List, Optional, Tuple, Union
from zoneinfo import ZoneInfo

import pandas as pd
from pydantic import ValidationError

from core.models import (
    CARRERAS_HISTORICAS,
    SEMESTRES_HISTORICOS,
    CorteHistoricoInfo,
    GrupoHistoricoInput,
    GrupoInput,
    Turno,
)
from core.parser import parse_saes_clipboard_text

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "raco_historico.db"


@contextmanager
def get_connection(db_path: Union[str, Path] = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    """
    Context manager que abre una conexión SQLite con llaves foráneas habilitadas,
    gestiona commit/rollback transaccional y garantiza el cierre explícito del descriptor en Windows.
    """
    path_obj = Path(db_path)
    path_obj.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path_obj))
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        with conn:
            yield conn
    finally:
        conn.close()


def init_db(db_path: Union[str, Path] = DEFAULT_DB_PATH) -> None:
    """Inicializa el esquema de persistencia histórica en SQLite si no existe."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cortes_historicos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                carrera TEXT NOT NULL,
                semestre TEXT NOT NULL,
                total_grupos INTEGER NOT NULL,
                total_inscritos INTEGER NOT NULL,
                fecha_carga TEXT NOT NULL,
                UNIQUE(carrera, semestre)
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS grupos_historicos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                corte_id INTEGER NOT NULL,
                clave_ua TEXT NOT NULL,
                nombre_ua TEXT NOT NULL,
                grupo TEXT NOT NULL,
                turno TEXT NOT NULL,
                semestre_plan INTEGER NOT NULL,
                cupo INTEGER NOT NULL,
                inscritos INTEGER NOT NULL,
                disponibles INTEGER NOT NULL,
                FOREIGN KEY (corte_id) REFERENCES cortes_historicos(id) ON DELETE CASCADE
            );
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_grupos_historicos_corte_id
            ON grupos_historicos(corte_id);
            """
        )


def dataframe_saes_a_grupos_historicos(df: pd.DataFrame) -> List[GrupoHistoricoInput]:
    """Convierte el DataFrame producido por `parse_saes_clipboard_text` en modelos `GrupoHistoricoInput`."""
    if df.empty:
        return []

    grupos: List[GrupoHistoricoInput] = []
    for _, row in df.iterrows():
        turno_val = row["turno"]
        turno_enum = turno_val if isinstance(turno_val, Turno) else Turno(str(turno_val).strip().upper())
        grupos.append(
            GrupoHistoricoInput(
                clave_ua=str(row["materia_id"]).strip() or "N/D",
                nombre_ua=str(row["nombre_materia"]).strip(),
                grupo=str(row["grupo"]).strip(),
                turno=turno_enum,
                semestre_plan=int(row["semestre"]),
                cupo=int(row["cupo"]),
                inscritos=int(row["inscritos"]),
                disponibles=int(row["disponibles"]),
            )
        )
    return grupos


def guardar_corte_historico(
    carrera: str,
    semestre: str,
    grupos: List[GrupoHistoricoInput],
    db_path: Union[str, Path] = DEFAULT_DB_PATH,
) -> int:
    """
    Guarda de forma idempotente y transaccional un corte histórico (carrera + semestre).
    Si ya existe el par (carrera, semestre), reemplaza sus registros anteriores dentro de la misma transacción.
    """
    carrera_norm = carrera.strip().upper()
    semestre_norm = semestre.strip()
    if not carrera_norm:
        raise ValueError("La carrera no puede estar vacía.")
    if not semestre_norm:
        raise ValueError("El semestre no puede estar vacío.")
    if not grupos:
        raise ValueError("Debe proporcionar al menos un grupo para guardar el corte histórico.")

    init_db(db_path)

    total_grupos = len(grupos)
    total_inscritos = sum(g.inscritos for g in grupos)
    fecha_carga = datetime.now(ZoneInfo("America/Mexico_City")).isoformat(timespec="seconds")

    with get_connection(db_path) as conn:
        prev = conn.execute(
            "SELECT id FROM cortes_historicos WHERE carrera = ? AND semestre = ?",
            (carrera_norm, semestre_norm),
        ).fetchone()
        if prev is not None:
            conn.execute("DELETE FROM grupos_historicos WHERE corte_id = ?", (prev["id"],))
            conn.execute("DELETE FROM cortes_historicos WHERE id = ?", (prev["id"],))

        cursor = conn.execute(
            """
            INSERT INTO cortes_historicos (carrera, semestre, total_grupos, total_inscritos, fecha_carga)
            VALUES (?, ?, ?, ?, ?)
            """,
            (carrera_norm, semestre_norm, total_grupos, total_inscritos, fecha_carga),
        )
        corte_id = int(cursor.lastrowid)

        filas_grupos = [
            (
                corte_id,
                g.clave_ua,
                g.nombre_ua,
                g.grupo,
                g.turno.value,
                g.semestre_plan,
                g.cupo,
                g.inscritos,
                g.disponibles,
            )
            for g in grupos
        ]
        conn.executemany(
            """
            INSERT INTO grupos_historicos (
                corte_id, clave_ua, nombre_ua, grupo, turno,
                semestre_plan, cupo, inscritos, disponibles
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            filas_grupos,
        )

    return corte_id


def listar_cortes_historicos(db_path: Union[str, Path] = DEFAULT_DB_PATH) -> List[CorteHistoricoInfo]:
    """Lista todos los cortes históricos guardados ordenados del semestre más reciente al más antiguo."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, carrera, semestre, total_grupos, total_inscritos, fecha_carga
            FROM cortes_historicos
            ORDER BY semestre DESC, carrera ASC
            """
        ).fetchall()

    return [
        CorteHistoricoInfo(
            id=int(row["id"]),
            carrera=str(row["carrera"]),
            semestre=str(row["semestre"]),
            total_grupos=int(row["total_grupos"]),
            total_inscritos=int(row["total_inscritos"]),
            fecha_carga=str(row["fecha_carga"]),
        )
        for row in rows
    ]


def cargar_grupos_corte(
    corte_id: int,
    db_path: Union[str, Path] = DEFAULT_DB_PATH,
) -> Tuple[CorteHistoricoInfo, List[GrupoInput], Dict[Tuple[str, Turno], int]]:
    """
    Recupera un corte guardado y transforma sus grupos en `GrupoInput` + `demanda_agregada`
    listos para alimentar el motor `rules.py`.
    """
    init_db(db_path)
    with get_connection(db_path) as conn:
        corte_row = conn.execute(
            """
            SELECT id, carrera, semestre, total_grupos, total_inscritos, fecha_carga
            FROM cortes_historicos
            WHERE id = ?
            """,
            (corte_id,),
        ).fetchone()

        if corte_row is None:
            raise ValueError(f"No se encontró el corte histórico con id={corte_id}.")

        grupos_rows = conn.execute(
            """
            SELECT clave_ua, nombre_ua, grupo, turno, semestre_plan, cupo, inscritos, disponibles
            FROM grupos_historicos
            WHERE corte_id = ?
            ORDER BY semestre_plan ASC, grupo ASC
            """,
            (corte_id,),
        ).fetchall()

    corte_info = CorteHistoricoInfo(
        id=int(corte_row["id"]),
        carrera=str(corte_row["carrera"]),
        semestre=str(corte_row["semestre"]),
        total_grupos=int(corte_row["total_grupos"]),
        total_inscritos=int(corte_row["total_inscritos"]),
        fecha_carga=str(corte_row["fecha_carga"]),
    )

    grupos_input: List[GrupoInput] = []
    demanda_agregada: Dict[Tuple[str, Turno], int] = {}

    for row in grupos_rows:
        cupo = int(row["cupo"])
        inscritos = int(row["inscritos"])
        disponibles = int(row["disponibles"])
        demanda_final = max(inscritos, cupo - disponibles)
        turno_enum = Turno(str(row["turno"]).upper())

        g_obj = GrupoInput(
            materia=str(row["nombre_ua"]).strip(),
            grupo=str(row["grupo"]).strip(),
            turno=turno_enum,
            cupo_max=cupo,
            inscritos_actuales=inscritos,
            demanda_estimada=demanda_final,
            materia_id=str(row["clave_ua"]).strip(),
            semestre=int(row["semestre_plan"]),
            carrera=corte_info.carrera,
        )
        grupos_input.append(g_obj)
        key = (g_obj.materia, g_obj.turno)
        demanda_agregada[key] = demanda_agregada.get(key, 0) + g_obj.demanda_estimada

    return corte_info, grupos_input, demanda_agregada


def eliminar_corte_historico(corte_id: int, db_path: Union[str, Path] = DEFAULT_DB_PATH) -> bool:
    """Elimina un corte histórico y sus grupos asociados por ID. Retorna True si existía."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM grupos_historicos WHERE corte_id = ?", (corte_id,))
        cursor = conn.execute("DELETE FROM cortes_historicos WHERE id = ?", (corte_id,))
        return cursor.rowcount > 0


def obtener_matriz_cobertura(
    carreras: Optional[List[str]] = None,
    semestres: Optional[List[str]] = None,
    db_path: Union[str, Path] = DEFAULT_DB_PATH,
) -> Dict[str, Any]:
    """
    Calcula el reporte de cobertura de semestres por carrera (Semestre × Carrera).
    Retorna métricas resumen, la matriz visual en DataFrame y el listado detallado de cortes.
    """
    carreras_objetivo = carreras or CARRERAS_HISTORICAS
    semestres_objetivo = semestres or SEMESTRES_HISTORICOS
    cortes = listar_cortes_historicos(db_path)

    mapa_cortes: Dict[Tuple[str, str], CorteHistoricoInfo] = {
        (c.semestre, c.carrera): c for c in cortes
    }

    filas_matriz: List[Dict[str, str]] = []
    cubiertos_en_matriz = 0

    for sem in semestres_objetivo:
        fila: Dict[str, str] = {"Semestre": sem}
        for car in carreras_objetivo:
            corte = mapa_cortes.get((sem, car))
            if corte is not None:
                fila[car] = f"✅ Cubierto ({corte.total_grupos} grupos)"
                cubiertos_en_matriz += 1
            else:
                fila[car] = "⏳ Pendiente"
        filas_matriz.append(fila)

    total_esperados = len(semestres_objetivo) * len(carreras_objetivo)
    pendientes = max(0, total_esperados - cubiertos_en_matriz)
    porcentaje = (cubiertos_en_matriz / total_esperados * 100.0) if total_esperados > 0 else 0.0

    return {
        "cortes_cubiertos": cubiertos_en_matriz,
        "total_esperados": total_esperados,
        "cortes_pendientes": pendientes,
        "porcentaje_cobertura": round(porcentaje, 1),
        "matriz_df": pd.DataFrame(filas_matriz),
        "detalle_cortes": cortes,
    }


_BLOQUE_HEADER_REGEX = re.compile(r"^===\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*===\s*$")


def importar_lote_saes(
    contenido_texto: str,
    db_path: Union[str, Path] = DEFAULT_DB_PATH,
) -> List[Dict[str, Any]]:
    """
    Importa un archivo o lote de texto multi-semestre/multi-carrera delimitado por encabezados:
        === CARRERA | SEMESTRE ===   (ej. === IIA | 2025-2 ===)

    Procesa cada bloque de forma aislada: si un bloque está vacío o falla su validación,
    registra estatus='error' sin abortar los demás bloques.
    """
    if not contenido_texto or not contenido_texto.strip():
        return []

    bloques: List[Tuple[str, str, str]] = []
    carrera_actual: Optional[str] = None
    semestre_actual: Optional[str] = None
    lineas_actuales: List[str] = []

    for linea in contenido_texto.splitlines():
        match = _BLOQUE_HEADER_REGEX.match(linea.strip())
        if match:
            if carrera_actual is not None and semestre_actual is not None:
                bloques.append((carrera_actual, semestre_actual, "\n".join(lineas_actuales)))
            carrera_actual = match.group(1).strip().upper()
            semestre_actual = match.group(2).strip()
            lineas_actuales = []
        elif carrera_actual is not None:
            lineas_actuales.append(linea)

    if carrera_actual is not None and semestre_actual is not None:
        bloques.append((carrera_actual, semestre_actual, "\n".join(lineas_actuales)))

    resultados: List[Dict[str, Any]] = []

    for carrera, semestre, texto_bloque in bloques:
        if carrera not in CARRERAS_HISTORICAS:
            resultados.append(
                {
                    "carrera": carrera,
                    "semestre": semestre,
                    "estatus": "error",
                    "grupos": 0,
                    "inscritos": 0,
                    "detalle": f"Carrera '{carrera}' no permitida (esperadas: {CARRERAS_HISTORICAS}).",
                }
            )
            continue

        if semestre not in SEMESTRES_HISTORICOS:
            resultados.append(
                {
                    "carrera": carrera,
                    "semestre": semestre,
                    "estatus": "error",
                    "grupos": 0,
                    "inscritos": 0,
                    "detalle": f"Semestre '{semestre}' fuera de rango (esperados: {SEMESTRES_HISTORICOS}).",
                }
            )
            continue

        try:
            df_bloque = parse_saes_clipboard_text(texto_bloque)
            if df_bloque.empty:
                resultados.append(
                    {
                        "carrera": carrera,
                        "semestre": semestre,
                        "estatus": "error",
                        "grupos": 0,
                        "inscritos": 0,
                        "detalle": "Bloque vacío o sin filas válidas con formato SAES.",
                    }
                )
                continue

            grupos_hist = dataframe_saes_a_grupos_historicos(df_bloque)
            corte_id = guardar_corte_historico(
                carrera=carrera,
                semestre=semestre,
                grupos=grupos_hist,
                db_path=db_path,
            )
            total_inscritos = sum(g.inscritos for g in grupos_hist)
            resultados.append(
                {
                    "carrera": carrera,
                    "semestre": semestre,
                    "estatus": "ok",
                    "grupos": len(grupos_hist),
                    "inscritos": total_inscritos,
                    "detalle": f"Guardado correctamente (ID #{corte_id}).",
                }
            )
        except (ValidationError, ValueError, Exception) as exc:
            resultados.append(
                {
                    "carrera": carrera,
                    "semestre": semestre,
                    "estatus": "error",
                    "grupos": 0,
                    "inscritos": 0,
                    "detalle": str(exc),
                }
            )

    return resultados


def exportar_respaldo_json(db_path: Union[str, Path] = DEFAULT_DB_PATH) -> str:
    """Exporta todos los cortes históricos y sus grupos a una cadena JSON UTF-8 portable."""
    init_db(db_path)
    cortes = listar_cortes_historicos(db_path)
    cortes_payload: List[Dict[str, Any]] = []

    with get_connection(db_path) as conn:
        for corte in cortes:
            rows = conn.execute(
                """
                SELECT clave_ua, nombre_ua, grupo, turno, semestre_plan, cupo, inscritos, disponibles
                FROM grupos_historicos
                WHERE corte_id = ?
                ORDER BY semestre_plan ASC, grupo ASC
                """,
                (corte.id,),
            ).fetchall()

            cortes_payload.append(
                {
                    "carrera": corte.carrera,
                    "semestre": corte.semestre,
                    "fecha_carga": corte.fecha_carga,
                    "grupos": [
                        {
                            "clave_ua": str(r["clave_ua"]),
                            "nombre_ua": str(r["nombre_ua"]),
                            "grupo": str(r["grupo"]),
                            "turno": str(r["turno"]),
                            "semestre_plan": int(r["semestre_plan"]),
                            "cupo": int(r["cupo"]),
                            "inscritos": int(r["inscritos"]),
                            "disponibles": int(r["disponibles"]),
                        }
                        for r in rows
                    ],
                }
            )

    respaldo = {
        "version": 1,
        "exported_at": datetime.now(ZoneInfo("America/Mexico_City")).isoformat(timespec="seconds"),
        "cortes": cortes_payload,
    }
    return json.dumps(respaldo, ensure_ascii=False, indent=2)


def importar_respaldo_json(
    contenido_json: str,
    db_path: Union[str, Path] = DEFAULT_DB_PATH,
) -> int:
    """
    Restaura de forma idempotente un respaldo JSON generado por `exportar_respaldo_json`.
    Retorna el número de cortes restaurados.
    """
    if not contenido_json or not contenido_json.strip():
        raise ValueError("El archivo de respaldo JSON está vacío.")

    try:
        data = json.loads(contenido_json)
    except json.JSONDecodeError as exc:
        raise ValueError(f"El archivo no contiene JSON válido: {exc}") from exc

    if not isinstance(data, dict) or not isinstance(data.get("cortes"), list):
        raise ValueError("Estructura de respaldo inválida: se esperaba la clave 'cortes' como lista.")

    restaurados = 0
    for item in data["cortes"]:
        carrera = str(item.get("carrera", "")).strip().upper()
        semestre = str(item.get("semestre", "")).strip()
        grupos_raw = item.get("grupos", [])
        if not carrera or not semestre or not grupos_raw:
            continue

        grupos_objs = [
            GrupoHistoricoInput(
                clave_ua=str(g["clave_ua"]),
                nombre_ua=str(g["nombre_ua"]),
                grupo=str(g["grupo"]),
                turno=Turno(str(g["turno"]).upper()),
                semestre_plan=int(g["semestre_plan"]),
                cupo=int(g["cupo"]),
                inscritos=int(g["inscritos"]),
                disponibles=int(g["disponibles"]),
            )
            for g in grupos_raw
        ]
        guardar_corte_historico(carrera=carrera, semestre=semestre, grupos=grupos_objs, db_path=db_path)
        restaurados += 1

    return restaurados


def obtener_datos_explorador_historico(
    carrera: Optional[str] = None,
    semestre: Optional[str] = None,
    db_path: Union[str, Path] = DEFAULT_DB_PATH,
) -> Dict[str, Any]:
    """
    Calcula agregaciones históricas para el Explorador Visual filtradas por carrera y/o semestre:
      - KPIs globales (cortes, grupos, matrícula, ocupación promedio %)
      - Evolución semestral de Inscritos vs Cupo por carrera
      - Distribución de ocupación por Turno (M, V, X)
      - Distribución de ocupación por Semestre del Plan (1° a 8°+)
      - Top 10 Unidades de Aprendizaje con mayor índice de saturación histórica
    """
    init_db(db_path)

    condiciones: List[str] = []
    params: List[Any] = []

    if carrera and carrera != "Todas":
        condiciones.append("c.carrera = ?")
        params.append(carrera.strip().upper())
    if semestre and semestre != "Todos":
        condiciones.append("c.semestre = ?")
        params.append(semestre.strip())

    where_sql = f"WHERE {' AND '.join(condiciones)}" if condiciones else ""

    with get_connection(db_path) as conn:
        cortes_rows = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM cortes_historicos c {where_sql}",
            params,
        ).fetchone()
        total_cortes = int(cortes_rows["cnt"]) if cortes_rows else 0

        resumen_row = conn.execute(
            f"""
            SELECT
                COUNT(g.id) AS total_grupos,
                COALESCE(SUM(g.inscritos), 0) AS total_inscritos,
                COALESCE(SUM(g.cupo), 0) AS total_cupo
            FROM grupos_historicos g
            INNER JOIN cortes_historicos c ON c.id = g.corte_id
            {where_sql}
            """,
            params,
        ).fetchone()

        total_grupos = int(resumen_row["total_grupos"]) if resumen_row else 0
        total_inscritos = int(resumen_row["total_inscritos"]) if resumen_row else 0
        total_cupo = int(resumen_row["total_cupo"]) if resumen_row else 0
        ocupacion_pct = round((total_inscritos / total_cupo) * 100.0, 1) if total_cupo > 0 else 0.0

        evo_rows = conn.execute(
            f"""
            SELECT
                c.semestre AS semestre,
                c.carrera AS carrera,
                SUM(g.inscritos) AS inscritos,
                SUM(g.cupo) AS cupo
            FROM grupos_historicos g
            INNER JOIN cortes_historicos c ON c.id = g.corte_id
            {where_sql}
            GROUP BY c.semestre, c.carrera
            ORDER BY c.semestre ASC, c.carrera ASC
            """,
            params,
        ).fetchall()

        turno_rows = conn.execute(
            f"""
            SELECT
                g.turno AS turno,
                COUNT(g.id) AS grupos,
                SUM(g.inscritos) AS inscritos,
                SUM(g.cupo) AS cupo
            FROM grupos_historicos g
            INNER JOIN cortes_historicos c ON c.id = g.corte_id
            {where_sql}
            GROUP BY g.turno
            ORDER BY g.turno ASC
            """,
            params,
        ).fetchall()

        sem_plan_rows = conn.execute(
            f"""
            SELECT
                g.semestre_plan AS semestre_plan,
                COUNT(g.id) AS grupos,
                SUM(g.inscritos) AS inscritos,
                SUM(g.cupo) AS cupo
            FROM grupos_historicos g
            INNER JOIN cortes_historicos c ON c.id = g.corte_id
            {where_sql}
            GROUP BY g.semestre_plan
            ORDER BY g.semestre_plan ASC
            """,
            params,
        ).fetchall()

        top_ua_rows = conn.execute(
            f"""
            SELECT
                g.clave_ua AS clave_ua,
                g.nombre_ua AS nombre_ua,
                COUNT(g.id) AS grupos,
                SUM(g.inscritos) AS inscritos,
                SUM(g.cupo) AS cupo
            FROM grupos_historicos g
            INNER JOIN cortes_historicos c ON c.id = g.corte_id
            {where_sql}
            GROUP BY g.clave_ua, g.nombre_ua
            HAVING SUM(g.cupo) > 0
            ORDER BY (CAST(SUM(g.inscritos) AS REAL) / SUM(g.cupo)) DESC, SUM(g.inscritos) DESC
            LIMIT 10
            """,
            params,
        ).fetchall()

    evolucion_df = pd.DataFrame(
        [
            {
                "semestre": str(r["semestre"]),
                "carrera": str(r["carrera"]),
                "inscritos": int(r["inscritos"]),
                "cupo": int(r["cupo"]),
                "ocupacion_pct": round((int(r["inscritos"]) / int(r["cupo"])) * 100.0, 1)
                if int(r["cupo"]) > 0
                else 0.0,
            }
            for r in evo_rows
        ]
    )

    nombres_turno = {"M": "Matutino (M)", "V": "Vespertino (V)", "X": "Mixto / TT (X)"}
    por_turno_df = pd.DataFrame(
        [
            {
                "turno": str(r["turno"]),
                "turno_label": nombres_turno.get(str(r["turno"]), str(r["turno"])),
                "grupos": int(r["grupos"]),
                "inscritos": int(r["inscritos"]),
                "cupo": int(r["cupo"]),
                "ocupacion_pct": round((int(r["inscritos"]) / int(r["cupo"])) * 100.0, 1)
                if int(r["cupo"]) > 0
                else 0.0,
            }
            for r in turno_rows
        ]
    )

    por_semestre_plan_df = pd.DataFrame(
        [
            {
                "semestre_plan": f"{int(r['semestre_plan'])}°",
                "semestre_num": int(r["semestre_plan"]),
                "grupos": int(r["grupos"]),
                "inscritos": int(r["inscritos"]),
                "cupo": int(r["cupo"]),
                "ocupacion_pct": round((int(r["inscritos"]) / int(r["cupo"])) * 100.0, 1)
                if int(r["cupo"]) > 0
                else 0.0,
            }
            for r in sem_plan_rows
        ]
    )

    top_saturadas_df = pd.DataFrame(
        [
            {
                "clave_ua": str(r["clave_ua"]),
                "nombre_ua": str(r["nombre_ua"]),
                "grupos": int(r["grupos"]),
                "inscritos": int(r["inscritos"]),
                "cupo": int(r["cupo"]),
                "indice_saturacion_pct": round((int(r["inscritos"]) / int(r["cupo"])) * 100.0, 1),
                "sobrecupo_neto": int(r["inscritos"]) - int(r["cupo"]),
            }
            for r in top_ua_rows
        ]
    )

    return {
        "total_cortes": total_cortes,
        "total_grupos": total_grupos,
        "total_inscritos": total_inscritos,
        "total_cupo": total_cupo,
        "ocupacion_promedio_pct": ocupacion_pct,
        "evolucion_df": evolucion_df,
        "por_turno_df": por_turno_df,
        "por_semestre_plan_df": por_semestre_plan_df,
        "top_saturadas_df": top_saturadas_df,
    }
