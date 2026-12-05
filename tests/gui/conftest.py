"""Andamiaje de las pruebas de interfaz. La primera parte vale para cualquier proyecto GTK 4; la
segunda es la propia de GnoMilestone (datos y accesos a GitHub)."""
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser

import gi

gi.require_version("Gtk", "4.0")
import pytest
from fakes import Answers, FakeGitHub
from gi.repository import GLib, Gtk

from gnomilestone import imagenes_remotas, settings, store, sync
from gnomilestone.app import GnoMilestoneApplication
from gnomilestone.github import GitHubClient

# Hilos que no terminan nunca (el pool que descarga imágenes)
PERSISTENT_THREADS = ("gnomilestone-img",)

# --- Genérico ----------------------------------------------------------------


def pump(condition=lambda: False, timeout: float = 15, what: str = ""):
    """Hace girar el bucle de GTK hasta que se cumpla `condition`."""
    context = GLib.MainContext.default()
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail(f"Se agotó el tiempo esperando: {what}")
        if not context.iteration(False):
            time.sleep(0.01)


def settle():
    """Espera a los hilos de trabajo y despacha lo que hayan dejado para la interfaz."""
    pump(
        lambda: all(
            t is threading.current_thread() or t.name.startswith(PERSISTENT_THREADS)
            for t in threading.enumerate()
        ),
        what="que terminen los hilos",
    )
    context = GLib.MainContext.default()
    for _ in range(200):
        if not context.iteration(False):
            break


def descendants(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        yield from descendants(child)
        child = child.get_next_sibling()


def texts(widget) -> list[str]:
    return [w.get_text() for w in descendants(widget) if isinstance(w, Gtk.Label)]


def button(widget, label: str):
    """El botón visible con ese texto (propio o de una etiqueta interior) o, si es de solo
    icono, con esa ayuda emergente."""
    found = [
        w for w in descendants(widget)
        if isinstance(w, Gtk.Button) and w.get_visible()
        and (label in (w.get_label(), w.get_tooltip_text()) or label in texts(w))
    ]
    assert len(found) == 1, f"botón «{label}»: {len(found)} coincidencias"
    return found[0]


def click(widget, label: str):
    target = button(widget, label)
    assert target.get_sensitive(), f"el botón «{label}» está desactivado"
    target.emit("clicked")


def visible_windows(excluding=()):
    return [w for w in Gtk.Window.list_toplevels() if w.get_visible() and w not in excluding]


def new_window(excluding):
    """Espera a la ventana (diálogo) que aparezca además de las de `excluding`."""
    pump(lambda: visible_windows(excluding), what="que aparezca un diálogo")
    found = visible_windows(excluding)
    assert len(found) == 1
    return found[0]


@pytest.fixture(autouse=True)
def no_silent_errors(monkeypatch, caplog):
    """Una excepción en un callback o un hilo hace fallar la prueba (GTK solo la imprime). También lo que la
    aplicación atrapa y registra: la prueba que provoque un error a propósito debe vaciarlo con `expected_log`."""
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda _type, error, _trace: errors.append(repr(error)))
    monkeypatch.setattr(threading, "excepthook", lambda args: errors.append(repr(args.exc_value)))
    monkeypatch.setattr(sys, "unraisablehook", lambda args: errors.append(repr(args.exc_value)))
    yield
    assert not errors
    logged = [r.getMessage() for r in caplog.get_records("call") if r.levelno >= logging.ERROR]
    assert not logged


@pytest.fixture
def expected_log(caplog):
    def check(*messages: str):
        assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == list(messages)
        caplog.get_records("call").clear()

    return check


@pytest.fixture(autouse=True)
def isolation(monkeypatch):
    """Comprueba el aislamiento que prepara test_gui.py y corta también los accesos desde Python."""
    assert os.environ.get("GNOMILESTONE_GUI") == "1"
    for path, variable in (
        (settings.SETTINGS_PATH, "XDG_CONFIG_HOME"),
        (store.DB_PATH, "XDG_DATA_HOME"),
        (imagenes_remotas.carpeta_cache(), "XDG_CACHE_HOME"),
    ):
        assert path.is_relative_to(os.environ[variable]), path
    assert [name for _, name in socket.if_nameindex()] == ["lo"], "el proceso tiene red"

    def refuse(*args, **_kwargs):
        raise AssertionError(f"las pruebas de interfaz no salen al exterior: {args}")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)
    monkeypatch.setattr(webbrowser, "open", refuse)
    monkeypatch.setattr(Gtk.UriLauncher, "launch", refuse)


@pytest.fixture
def answers(monkeypatch):
    """Sustituye los diálogos de confirmación (ver `fakes.Answers`)."""
    fake = Answers()
    monkeypatch.setattr(Gtk.AlertDialog, "choose", lambda *args: fake.choose(*args))
    monkeypatch.setattr(Gtk.AlertDialog, "show", lambda dialog, _parent: fake.show(dialog))
    yield fake
    assert not fake.pending, "han sobrado respuestas: no se ha preguntado"


# --- GnoMilestone ------------------------------------------------------------


@pytest.fixture(scope="session")
def app():
    application = GnoMilestoneApplication()
    assert application.register(None)
    return application


@pytest.fixture(autouse=True)
def clean_data(isolation):
    for path in (settings.SETTINGS_PATH, store.DB_PATH):
        path.unlink(missing_ok=True)
    sync._oyentes_fallo_envio.clear()


@pytest.fixture(autouse=True)
def github(monkeypatch):
    """GitHub de mentira: ninguna petición sale, todas quedan anotadas."""
    fake = FakeGitHub()
    monkeypatch.setattr(GitHubClient, "_request", lambda _self, *a, **k: fake.request(*a, **k))
    monkeypatch.setattr(GitHubClient, "graphql", lambda _self, *a, **k: fake.graphql(*a, **k))
    monkeypatch.setattr(GitHubClient, "eliminar_issue", lambda _self, *a: fake.deleted.append(a))
    return fake


@pytest.fixture
def window(app, clean_data):
    app.activate()
    main = app.get_windows()[0]
    settle()
    yield main
    settle()
    for other in visible_windows():
        other.destroy()
    main.destroy()
    settle()
