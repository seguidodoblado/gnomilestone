"""Aislamiento común a todas las pruebas: ninguna lee ni modifica datos o credenciales reales,
ni habla con la red.

Las rutas de `settings`, `store` e `imagenes_remotas` salen de XDG (las dos primeras al importar),
así que se redirigen aquí, antes de que se importe nada del paquete."""

import atexit
import os
import shutil
import socket
import tempfile

import pytest

# Las pruebas comprueban los textos en español, el idioma fuente
os.environ["LANGUAGE"] = "es"

# En las de interfaz, las carpetas temporales ya las prepara test_gui.py
if not os.environ.get("GNOMILESTONE_GUI"):
    _TEMPORAL = tempfile.mkdtemp(prefix="gnomilestone-pruebas-")
    atexit.register(shutil.rmtree, _TEMPORAL, ignore_errors=True)
    for _variable in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "GH_CONFIG_DIR"):
        os.environ[_variable] = os.path.join(_TEMPORAL, _variable.lower())
    for _variable in ("GH_TOKEN", "GITHUB_TOKEN"):
        os.environ.pop(_variable, None)

# tests/gui solo se recoge dentro del entorno aislado que prepara test_gui.py
collect_ignore = [] if os.environ.get("GNOMILESTONE_GUI") else ["gui"]


@pytest.fixture(autouse=True)
def sin_red(monkeypatch):
    """Todo el acceso a la red de la aplicación es `urllib`: basta con cortar los sockets de
    Python. Además se esconde `gh`, que daría el token real guardado en el llavero."""
    from gnomilestone import github

    originales = {n: getattr(socket.socket, n) for n in ("connect", "connect_ex")}

    def cortar(original):
        def conectar(sock, direccion):
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                raise OSError(f"las pruebas no usan la red: {direccion}")
            return original(sock, direccion)

        return conectar

    for nombre, original in originales.items():
        monkeypatch.setattr(socket.socket, nombre, cortar(original))
    which = shutil.which
    monkeypatch.setattr(
        github.shutil, "which", lambda cmd, *a, **k: None if cmd == "gh" else which(cmd, *a, **k)
    )
