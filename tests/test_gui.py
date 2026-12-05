"""Pruebas de la interfaz (tests/gui/): se lanzan en otro proceso, con servidor X y bus D-Bus
propios, y HOME/XDG temporales, así que nunca tocan el escritorio ni los datos del usuario.

Se omiten si faltan las herramientas; con GNOMILESTONE_REQUIRE_GUI=1 (la CI) esa falta es un
fallo."""

import os
import shutil
import site
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent


def _no_disponible(motivo: str):
    (pytest.fail if os.environ.get("GNOMILESTONE_REQUIRE_GUI") else pytest.skip)(motivo)


def test_flujos_de_la_interfaz(tmp_path):
    herramientas = ("xvfb-run", "Xvfb", "xauth", "dbus-run-session")
    if faltan := [h for h in herramientas if shutil.which(h) is None]:
        _no_disponible(f"faltan: {', '.join(faltan)}")
    sonda = "import gi; gi.require_version('Gtk', '4.0'); from gi.repository import Gtk"
    if subprocess.run([sys.executable, "-c", sonda], capture_output=True, check=False).returncode:
        _no_disponible("este Python no tiene PyGObject con GTK 4")

    env = dict(os.environ)
    for variable, carpeta in (("HOME", "home"), ("XDG_RUNTIME_DIR", "runtime")):
        ruta = tmp_path / carpeta
        ruta.mkdir(mode=0o700)
        env[variable] = str(ruta)
    for variable in (
        "WAYLAND_DISPLAY", "DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "GTK_IM_MODULE", "GTK_THEME",
    ):
        env.pop(variable, None)
    env.update(
        GNOMILESTONE_GUI="1", LANGUAGE="es", GDK_BACKEND="x11", GSK_RENDERER="cairo",
        GSETTINGS_BACKEND="memory", GTK_A11Y="none", NO_AT_BRIDGE="1", GTK_USE_PORTAL="0",
        GIO_USE_VFS="local",
        PYTHONUSERBASE=site.getuserbase(),  # al cambiar HOME no se pierde lo de pip --user
    )

    orden = [
        "xvfb-run", "-a", "dbus-run-session", "--",
        sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", "tests/gui",
    ]
    resultado = subprocess.run(
        orden, cwd=RAIZ, env=env, capture_output=True, text=True, timeout=300, check=False
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
