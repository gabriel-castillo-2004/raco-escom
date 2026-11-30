import sqlite3

import pytest

from core.database import (
    cargar_grupos_corte,
    dataframe_saes_a_grupos_historicos,
    eliminar_corte_historico,
    exportar_respaldo_json,
    guardar_corte_historico,
    importar_lote_saes,
    importar_respaldo_json,
    listar_cortes_historicos,
    obtener_datos_explorador_historico,
    obtener_matriz_cobertura,
)
from core.models import AccionGrupo, GrupoHistoricoInput, Turno
from core.parser import parse_saes_clipboard_text
from core.rules import optimizar_materia_turno


def _sample_grupos_historicos() -> list[GrupoHistoricoInput]:
    return [
        GrupoHistoricoInput(
            clave_ua="A101",
            nombre_ua="FUNDAMENTOS DE PROGRAMACION",
            grupo="1AM1",
            turno=Turno.M,
            semestre_plan=1,
            cupo=33,
            inscritos=33,
            disponibles=0,
        ),
        GrupoHistoricoInput(
            clave_ua="A201",
            nombre_ua="ALGEBRA LINEAL",
            grupo="2AM1",
            turno=Turno.M,
            semestre_plan=2,
            cupo=36,
            inscritos=37,
            disponibles=-1,
        ),
    ]


def test_guardar_corte_historico_es_idempotente(tmp_path):
    db_file = tmp_path / "raco_test.db"

    grupos_v1 = _sample_grupos_historicos()
    corte_id_1 = guardar_corte_historico("ISC", "2025-1", grupos_v1, db_path=db_file)
    assert corte_id_1 > 0

    # Segundo guardado para el mismo par (ISC, 2025-1) con un solo grupo
    grupos_v2 = [grupos_v1[0]]
    corte_id_2 = guardar_corte_historico("isc", "2025-1", grupos_v2, db_path=db_file)
    assert corte_id_2 != corte_id_1

    cortes = listar_cortes_historicos(db_path=db_file)
    assert len(cortes) == 1
    assert cortes[0].carrera == "ISC"
    assert cortes[0].semestre == "2025-1"
    assert cortes[0].total_grupos == 1
    assert cortes[0].total_inscritos == 33

    # Verificar que no quedaron grupos huérfanos de la primera carga en SQLite
    with sqlite3.connect(str(db_file)) as conn:
        total_filas_grupos = conn.execute("SELECT COUNT(*) FROM grupos_historicos").fetchone()[0]
    assert total_filas_grupos == 1


def test_obtener_matriz_cobertura_y_cargar_grupos_corte(tmp_path):
    db_file = tmp_path / "raco_test.db"

    raw_saes = (
        "1AM1\tA101\tFUNDAMENTOS DE PROGRAMACION\t1\t33\t33\t0\n"
        "2AM1\tA201\tALGEBRA LINEAL\t2\t36\t37\t-1\n"
        "7AX1\tA703\tTRABAJO TERMINAL I\t7\t250\t0\t250\n"
    )
    df = parse_saes_clipboard_text(raw_saes)
    grupos_hist = dataframe_saes_a_grupos_historicos(df)

    corte_id = guardar_corte_historico("LCD", "2026-1", grupos_hist, db_path=db_file)

    cobertura = obtener_matriz_cobertura(db_path=db_file)
    assert cobertura["cortes_cubiertos"] == 1
    assert cobertura["total_esperados"] == 36  # 12 semestres x 3 carreras
    assert cobertura["cortes_pendientes"] == 35

    matriz = cobertura["matriz_df"]
    fila_2026_1 = matriz[matriz["Semestre"] == "2026-1"].iloc[0]
    assert fila_2026_1["LCD"] == "✅ Cubierto (3 grupos)"
    assert fila_2026_1["ISC"] == "⏳ Pendiente"
    assert fila_2026_1["IIA"] == "⏳ Pendiente"

    # Cargar grupos de regreso para alimentar rules.py
    corte_info, grupos_input, demanda = cargar_grupos_corte(corte_id, db_path=db_file)
    assert corte_info.carrera == "LCD"
    assert corte_info.semestre == "2026-1"
    assert len(grupos_input) == 3
    assert demanda[("ALGEBRA LINEAL", Turno.M)] == 37


def test_eliminar_corte_historico_limpia_grupos_y_cobertura(tmp_path):
    db_file = tmp_path / "raco_test.db"
    corte_id = guardar_corte_historico("IIA", "2024-2", _sample_grupos_historicos(), db_path=db_file)

    assert len(listar_cortes_historicos(db_path=db_file)) == 1

    eliminado = eliminar_corte_historico(corte_id, db_path=db_file)
    assert eliminado is True
    assert eliminar_corte_historico(corte_id, db_path=db_file) is False

    assert listar_cortes_historicos(db_path=db_file) == []
    with sqlite3.connect(str(db_file)) as conn:
        total_grupos = conn.execute("SELECT COUNT(*) FROM grupos_historicos").fetchone()[0]
    assert total_grupos == 0

    cobertura = obtener_matriz_cobertura(db_path=db_file)
    assert cobertura["cortes_cubiertos"] == 0
    assert cobertura["cortes_pendientes"] == 36


def test_entradas_invalidas_y_corte_inexistente_lanzan_value_error(tmp_path):
    db_file = tmp_path / "raco_test.db"
    grupos = _sample_grupos_historicos()

    with pytest.raises(ValueError, match="al menos un grupo"):
        guardar_corte_historico("ISC", "2025-1", [], db_path=db_file)

    with pytest.raises(ValueError, match="carrera"):
        guardar_corte_historico("   ", "2025-1", grupos, db_path=db_file)

    with pytest.raises(ValueError, match="semestre"):
        guardar_corte_historico("ISC", "   ", grupos, db_path=db_file)

    with pytest.raises(ValueError, match="No se encontró el corte histórico"):
        cargar_grupos_corte(99999, db_path=db_file)


def test_flujo_e2e_caracteres_especiales_saes_a_optimizacion(tmp_path):
    db_file = tmp_path / "raco_test.db"

    raw_saes = (
        "Grupo\tMateria\tNombre de la Materia\tSemestre\tCupo\tInscritos\tDisponibles\n"
        "1CM1\tC101\tÁLGEBRA LINEAL (TRONCO COMÚN)\t1\t35\t39\t-4\n"
        "1LM1\tQ101\tQUÍMICA BÁSICA — LABORATORIO I\t1\t18\t18\t0\n"
    )
    df = parse_saes_clipboard_text(raw_saes)
    grupos_hist = dataframe_saes_a_grupos_historicos(df)

    corte_id = guardar_corte_historico("ISC", "2025-2", grupos_hist, db_path=db_file)
    corte_info, grupos_input, demanda = cargar_grupos_corte(corte_id, db_path=db_file)

    assert corte_info.total_grupos == 2
    assert demanda[("ÁLGEBRA LINEAL (TRONCO COMÚN)", Turno.M)] == 39

    res = optimizar_materia_turno(
        materia="ÁLGEBRA LINEAL (TRONCO COMÚN)",
        turno=Turno.M,
        demanda=demanda[("ÁLGEBRA LINEAL (TRONCO COMÚN)", Turno.M)],
        grupos_existentes=grupos_input,
        tolerancia=2,
    )
    assert res.grupos_propuestos == 2
    assert any(g.accion == AccionGrupo.ABRIR for g in res.grupos)


def test_aislamiento_estricto_entre_carreras_mismo_semestre(tmp_path):
    db_file = tmp_path / "raco_test.db"

    g_isc = [GrupoHistoricoInput(clave_ua="C101", nombre_ua="CALCULO", grupo="1CM1", turno=Turno.M, semestre_plan=1, cupo=35, inscritos=35, disponibles=0)]
    g_iia_v1 = [
        GrupoHistoricoInput(clave_ua="I101", nombre_ua="IA I", grupo="1BM1", turno=Turno.M, semestre_plan=1, cupo=30, inscritos=28, disponibles=2),
        GrupoHistoricoInput(clave_ua="I102", nombre_ua="PYTHON", grupo="1BM2", turno=Turno.M, semestre_plan=1, cupo=30, inscritos=30, disponibles=0),
    ]
    g_lcd = [GrupoHistoricoInput(clave_ua="A101", nombre_ua="DATOS", grupo="1AM1", turno=Turno.M, semestre_plan=1, cupo=33, inscritos=33, disponibles=0)]

    id_isc = guardar_corte_historico("ISC", "2025-1", g_isc, db_path=db_file)
    guardar_corte_historico("IIA", "2025-1", g_iia_v1, db_path=db_file)
    id_lcd = guardar_corte_historico("LCD", "2025-1", g_lcd, db_path=db_file)

    # Actualizar únicamente IIA en 2025-1 con 1 grupo distinto
    g_iia_v2 = [GrupoHistoricoInput(clave_ua="I103", nombre_ua="ESTADISTICA", grupo="1BV1", turno=Turno.V, semestre_plan=1, cupo=30, inscritos=25, disponibles=5)]
    id_iia_nuevo = guardar_corte_historico("IIA", "2025-1", g_iia_v2, db_path=db_file)

    cobertura = obtener_matriz_cobertura(db_path=db_file)
    fila = cobertura["matriz_df"][cobertura["matriz_df"]["Semestre"] == "2025-1"].iloc[0]
    assert fila["ISC"] == "✅ Cubierto (1 grupos)"
    assert fila["IIA"] == "✅ Cubierto (1 grupos)"
    assert fila["LCD"] == "✅ Cubierto (1 grupos)"

    # Confirmar que ISC y LCD conservan intactos sus datos originales
    _, grupos_isc, _ = cargar_grupos_corte(id_isc, db_path=db_file)
    _, grupos_iia, _ = cargar_grupos_corte(id_iia_nuevo, db_path=db_file)
    _, grupos_lcd, _ = cargar_grupos_corte(id_lcd, db_path=db_file)

    assert grupos_isc[0].materia == "CALCULO"
    assert grupos_iia[0].materia == "ESTADISTICA"
    assert grupos_lcd[0].materia == "DATOS"


def test_importar_lote_saes_multicarrera_y_aislamiento_errores(tmp_path):
    db_file = tmp_path / "raco_lote.db"

    lote = (
        "=== ISC | 2025-1 ===\n"
        "1CM1\tC101\tFUNDAMENTOS DE PROGRAMACION\t1\t35\t35\t0\n"
        "2CM1\tC201\tESTRUCTURAS DE DATOS\t2\t35\t38\t-3\n\n"
        "=== IIA | 2025-2 ===\n"
        "ESTE BLOQUE NO TIENE FILAS VALIDAS\n\n"
        "=== CARRERA_INVALIDA | 2025-2 ===\n"
        "1XM1\tX101\tMATERIA X\t1\t30\t20\t10\n\n"
        "=== LCD | 2026-1 ===\n"
        "1AM1\tA101\tINTRODUCCION A LA CIENCIA DE DATOS\t1\t33\t30\t3\n"
    )

    resultados = importar_lote_saes(lote, db_path=db_file)
    assert len(resultados) == 4

    ok_bloques = [r for r in resultados if r["estatus"] == "ok"]
    err_bloques = [r for r in resultados if r["estatus"] == "error"]
    assert len(ok_bloques) == 2
    assert len(err_bloques) == 2

    assert ok_bloques[0]["carrera"] == "ISC"
    assert ok_bloques[0]["semestre"] == "2025-1"
    assert ok_bloques[0]["grupos"] == 2
    assert ok_bloques[0]["inscritos"] == 73

    assert ok_bloques[1]["carrera"] == "LCD"
    assert ok_bloques[1]["semestre"] == "2026-1"
    assert ok_bloques[1]["grupos"] == 1
    assert ok_bloques[1]["inscritos"] == 30

    # Validar soporte de ventana ampliada desde 2021-1
    res_2021 = importar_lote_saes(
        "=== ISC | 2021-1 ===\n1CM1\tC101\tCALCULO\t1\t35\t32\t3\n",
        db_path=db_file,
    )
    assert len(res_2021) == 1
    assert res_2021[0]["estatus"] == "ok"

    cobertura = obtener_matriz_cobertura(db_path=db_file)
    assert cobertura["cortes_cubiertos"] == 3
    assert cobertura["total_esperados"] == 36


def test_exportar_e_importar_respaldo_json_idempotente(tmp_path):
    db_origen = tmp_path / "raco_origen.db"
    db_destino = tmp_path / "raco_destino.db"

    guardar_corte_historico("ISC", "2024-1", _sample_grupos_historicos(), db_path=db_origen)
    guardar_corte_historico("LCD", "2026-2", [_sample_grupos_historicos()[0]], db_path=db_origen)

    json_backup = exportar_respaldo_json(db_path=db_origen)
    assert '"ISC"' in json_backup
    assert '"2026-2"' in json_backup

    # Restaurar en base nueva
    restaurados_1 = importar_respaldo_json(json_backup, db_path=db_destino)
    assert restaurados_1 == 2

    # Re-importar debe ser idempotente (sin duplicar cortes ni grupos)
    restaurados_2 = importar_respaldo_json(json_backup, db_path=db_destino)
    assert restaurados_2 == 2

    cortes_dest = listar_cortes_historicos(db_path=db_destino)
    assert len(cortes_dest) == 2
    cobertura_dest = obtener_matriz_cobertura(db_path=db_destino)
    assert cobertura_dest["cortes_cubiertos"] == 2


def test_obtener_datos_explorador_historico_agregaciones_y_filtros(tmp_path):
    db_file = tmp_path / "raco_exp.db"

    grupos_isc = [
        GrupoHistoricoInput(clave_ua="C101", nombre_ua="CALCULO", grupo="1CM1", turno=Turno.M, semestre_plan=1, cupo=35, inscritos=38, disponibles=-3),
        GrupoHistoricoInput(clave_ua="C201", nombre_ua="ESTRUCTURAS", grupo="2CV1", turno=Turno.V, semestre_plan=2, cupo=35, inscritos=20, disponibles=15),
    ]
    grupos_lcd = [
        GrupoHistoricoInput(clave_ua="A101", nombre_ua="CIENCIA DATOS", grupo="1AM1", turno=Turno.M, semestre_plan=1, cupo=30, inscritos=30, disponibles=0),
    ]
    guardar_corte_historico("ISC", "2025-1", grupos_isc, db_path=db_file)
    guardar_corte_historico("LCD", "2026-1", grupos_lcd, db_path=db_file)

    # Sin filtros: 2 cortes, 3 grupos, 88 inscritos, 100 cupo -> 88.0%
    global_exp = obtener_datos_explorador_historico(db_path=db_file)
    assert global_exp["total_cortes"] == 2
    assert global_exp["total_grupos"] == 3
    assert global_exp["total_inscritos"] == 88
    assert global_exp["ocupacion_promedio_pct"] == 88.0
    assert len(global_exp["evolucion_df"]) == 2
    assert len(global_exp["por_turno_df"]) == 2
    assert len(global_exp["por_semestre_plan_df"]) == 2
    assert global_exp["top_saturadas_df"].iloc[0]["clave_ua"] == "C101"
    assert global_exp["top_saturadas_df"].iloc[0]["indice_saturacion_pct"] == 108.6

    # Filtro por carrera ISC
    isc_exp = obtener_datos_explorador_historico(carrera="ISC", semestre="Todos", db_path=db_file)
    assert isc_exp["total_cortes"] == 1
    assert isc_exp["total_grupos"] == 2
    assert isc_exp["total_inscritos"] == 58
