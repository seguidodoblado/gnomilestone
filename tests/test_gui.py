"""Pruebas de la interfaz (tests/gui/): se lanzan en otro proceso, aislado de la sesión del usuario.

Va aparte porque las rutas de datos (~/.config, ~/.local/share y ~/.cache) se resuelven al importar los módulos:
HOME y XDG tienen que ser ya los temporales cuando arranca el intérprete. Además, el proceso y sus hijos tienen:

- un espacio de nombres de red propio, sin salida (cubre bibliotecas en C y subprocesos, no solo los sockets
  de Python);
- servidor X y bus D-Bus propios, este sin activación de servicios (ni llavero ni portales);
- un entorno construido desde cero, sin las variables de la sesión real.

Se omite si falta algo; con GNOMILESTONE_REQUIRE_GUI=1 (la CI) esa falta es un fallo.
"""
import os
import shutil
import site
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

NO_NETWORK = ["unshare", "--user", "--map-current-user", "--net", "--"]

# Bus de sesión sin <servicedir>: nada puede arrancar servicios (llavero, portales…) a través de él
BUS_CONFIG = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>unix:tmpdir=/tmp</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
"""


def _unavailable(reason: str):
    (pytest.fail if os.environ.get("GNOMILESTONE_REQUIRE_GUI") else pytest.skip)(reason)


def _succeeds(command: list[str]) -> bool:
    return subprocess.run(command, capture_output=True, check=False).returncode == 0


def test_gui_flows(tmp_path):
    tools = ("xvfb-run", "Xvfb", "xauth", "dbus-run-session", "unshare")
    if missing := [tool for tool in tools if shutil.which(tool) is None]:
        _unavailable(f"faltan: {', '.join(missing)}")
    if not _succeeds([*NO_NETWORK, "true"]):
        _unavailable("no se puede crear un espacio de nombres de red sin privilegios")
    probe = "import gi; gi.require_version('Gtk', '4.0'); from gi.repository import Gtk"
    if not _succeeds([sys.executable, "-c", probe]):
        _unavailable("este Python no tiene PyGObject con GTK 4")

    env = {"PATH": os.environ.get("PATH", os.defpath)}
    for variable, folder in (("HOME", "home"), ("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data"),
                             ("XDG_CACHE_HOME", "cache"), ("XDG_RUNTIME_DIR", "runtime"),
                             ("TMPDIR", "tmp")):
        path = tmp_path / folder
        path.mkdir(mode=0o700)
        env[variable] = str(path)
    env.update(GNOMILESTONE_GUI="1", LANG="C.UTF-8", LANGUAGE="es", GDK_BACKEND="x11", GSK_RENDERER="cairo",
               GSETTINGS_BACKEND="memory", GTK_A11Y="none", NO_AT_BRIDGE="1", GDK_DEBUG="no-portals",
               GTK_USE_PORTAL="0", GIO_USE_VFS="local",
               PYTHONUSERBASE=site.getuserbase())   # al cambiar HOME no se pierde lo instalado con pip --user

    bus_config = tmp_path / "bus.conf"
    bus_config.write_text(BUS_CONFIG, encoding="utf-8")
    command = [*NO_NETWORK, "xvfb-run", "-a", "dbus-run-session", f"--config-file={bus_config}", "--",
               sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", "tests/gui"]
    result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=300,
                            check=False)
    assert result.returncode == 0, result.stdout + result.stderr
