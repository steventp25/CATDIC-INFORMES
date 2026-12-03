# Fundación F2: configuración común de las pruebas.
#
# La API exige sesión y permiso por obra en toda ruta (identidad/guardia.py). Las pruebas ANTERIORES a F2 prueban
# la lógica de cada módulo, no la identidad: para ellas, y solo aquí, la guardia se sustituye por un usuario de
# pruebas ('steven', sin id) que ve todas las obras. El código de producción no tiene ningún atajo.
#
# Las pruebas de F2 llevan la marca `seguridad_real` y usan la guardia verdadera, con usuarios, sesiones,
# membresías y encabezados reales (tests/f2_ayudas.py). Ahí se prueba que TODA ruta pasa por el permiso.
import os

import pytest

MARCA = "seguridad_real"
MARCA_SOLO_SQLITE = "solo_sqlite"

# Suite S1: con CATDIC_PRUEBAS_PG=postgresql://... toda la suite corre contra PostgreSQL. Cada prueba empieza con
# el esquema vacío (se borra y se vuelve a crear `public`), igual que cada prueba de SQLite empieza con su archivo
# nuevo en tmp_path. Nunca se apunta a una base real: la URL es solo de la base de pruebas.
PG_PRUEBAS = os.environ.get("CATDIC_PRUEBAS_PG", "").strip()


def pytest_configure(config):
    config.addinivalue_line("markers", f"{MARCA}: usa la guardia real de la API (sesión y permisos de F2)")
    config.addinivalue_line("markers", f"{MARCA_SOLO_SQLITE}: prueba propia de SQLite (archivo .db, migraciones "
                                       "de bases viejas); no se corre con PostgreSQL")


def pytest_collection_modifyitems(config, items):
    if not PG_PRUEBAS:
        return
    saltar = pytest.mark.skip(reason="prueba propia de SQLite")
    for item in items:
        if item.get_closest_marker(MARCA_SOLO_SQLITE):
            item.add_marker(saltar)


@pytest.fixture(autouse=True)
def _motor_de_pruebas(monkeypatch):
    if not PG_PRUEBAS:
        yield
        return
    import psycopg
    with psycopg.connect(PG_PRUEBAS, autocommit=True) as pg:
        pg.execute("DROP SCHEMA IF EXISTS public CASCADE")
        pg.execute("CREATE SCHEMA public")
    monkeypatch.setenv("CATDIC_DB_URL", PG_PRUEBAS)
    yield


@pytest.fixture(autouse=True)
def _guardia_de_pruebas(request, monkeypatch):
    monkeypatch.setenv("CATDIC_HOSTS_PERMITIDOS", "testserver")   # el nombre de servidor de TestClient
    if request.node.get_closest_marker(MARCA):
        yield
        return
    import main
    from identidad import contexto, guardia, permisos

    usuario = contexto.Usuario(None, "steven", "Pruebas anteriores a F2", True)

    async def guardia_pruebas():
        contexto.fijar(usuario)

    def todas_las_obras(conn, _usuario, _funcion="consultar"):
        return {f[0] for f in conn.execute("SELECT id FROM proyectos")}

    main.app.dependency_overrides[guardia.guardia] = guardia_pruebas
    monkeypatch.setattr(permisos, "obras_con", todas_las_obras)
    try:
        yield
    finally:
        main.app.dependency_overrides.pop(guardia.guardia, None)
