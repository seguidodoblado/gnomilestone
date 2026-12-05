"""Flujos principales sobre la ventana real. No se ejecutan sueltos: los lanza tests/test_gui.py,
que les da un servidor X, un bus D-Bus y carpetas temporales."""

import logging
import os
import subprocess
import sys
import threading
import time

import gi
import pytest

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from gnomilestone import settings, store, sync
from gnomilestone.app import GnoMilestoneApplication
from gnomilestone.github import GitHubClient, GitHubError
from gnomilestone.ui.preferences import PreferencesWindow
from gnomilestone.ui.task_dialog import TaskDialog


def girar(condicion=lambda: False, espera: float = 10, que: str = ""):
    """Hace girar el bucle de GTK hasta que se cumpla `condicion`."""
    contexto = GLib.MainContext.default()
    limite = time.monotonic() + espera
    while not condicion():
        if time.monotonic() > limite:
            pytest.fail(f"Se agotó el tiempo esperando: {que}")
        if not contexto.iteration(False):
            time.sleep(0.01)


def asentar():
    """Espera a los hilos de trabajo y despacha lo que hayan dejado para la interfaz."""
    girar(
        lambda: all(
            h is threading.current_thread() or h.name.startswith("gnomilestone-img")
            for h in threading.enumerate()
        ),
        que="que terminen los hilos",
    )
    contexto = GLib.MainContext.default()
    for _ in range(200):
        if not contexto.iteration(False):
            break


def recorrer(widget):
    yield widget
    hijo = widget.get_first_child()
    while hijo is not None:
        yield from recorrer(hijo)
        hijo = hijo.get_next_sibling()


def pulsar(widget, texto: str):
    """Pulsa el botón con esa etiqueta o, si es de solo icono, con esa ayuda emergente."""
    botones = [
        w for w in recorrer(widget)
        if isinstance(w, Gtk.Button) and texto in (w.get_label(), w.get_tooltip_text())
    ]
    assert botones, f"no hay ningún botón «{texto}»"
    botones[0].emit("clicked")


def textos(widget) -> list[str]:
    return [w.get_text() for w in recorrer(widget) if isinstance(w, Gtk.Label)]


def ventanas(tipo) -> list:
    return [w for w in Gtk.Window.list_toplevels() if isinstance(w, tipo) and w.get_visible()]


@pytest.fixture(scope="session")
def app():
    # Salvaguarda: sin el entorno aislado se escribiría sobre los datos reales
    assert os.environ.get("GNOMILESTONE_GUI") == "1"
    for ruta in (settings.SETTINGS_PATH, store.DB_PATH):
        assert "gnomilestone-pruebas-" in str(ruta)
    aplicacion = GnoMilestoneApplication()
    assert aplicacion.register(None)
    return aplicacion


@pytest.fixture(autouse=True)
def vigilancia(monkeypatch, caplog):
    """Una excepción en un callback o un hilo (GTK solo las imprime), o un error registrado por
    la aplicación, hacen fallar la prueba. Nada abre enlaces ni lanza procesos."""
    errores = []
    monkeypatch.setattr(sys, "excepthook", lambda _t, error, _tb: errores.append(repr(error)))
    monkeypatch.setattr(threading, "excepthook", lambda a: errores.append(repr(a.exc_value)))

    def prohibido(*args, **_kwargs):
        errores.append(f"proceso o enlace externo: {args}")
        raise OSError("las pruebas de interfaz no lanzan procesos ni abren enlaces")

    monkeypatch.setattr(subprocess, "Popen", prohibido)
    monkeypatch.setattr(Gtk.UriLauncher, "launch", prohibido)
    yield
    errores += [r.getMessage() for r in caplog.get_records("call") if r.levelno >= logging.ERROR]
    assert not errores


@pytest.fixture
def respuestas(monkeypatch):
    """Sustituye los diálogos de confirmación: cada uno consume la siguiente respuesta (el texto
    del botón) y queda anotado."""
    pendientes: list[str] = []
    preguntas: list[str] = []

    class Respondido:
        def __init__(self, indice):
            self.indice = indice

        def choose_finish(self, _resultado):
            return self.indice

    def elegir(dialogo, _padre, _cancelable, callback, *datos):
        preguntas.append(dialogo.get_message())
        callback(Respondido(list(dialogo.get_buttons()).index(pendientes.pop(0))), None, *datos)

    monkeypatch.setattr(Gtk.AlertDialog, "choose", elegir)
    monkeypatch.setattr(
        Gtk.AlertDialog, "show", lambda dialogo, _padre: preguntas.append(dialogo.get_detail())
    )
    yield pendientes, preguntas
    assert not pendientes, "han sobrado respuestas: no se ha preguntado"


@pytest.fixture
def ventana(app, vigilancia):
    settings.SETTINGS_PATH.unlink(missing_ok=True)
    store.DB_PATH.unlink(missing_ok=True)
    sync._oyentes_fallo_envio.clear()
    app.activate()
    principal = app.get_windows()[0]
    asentar()
    yield principal
    asentar()
    for abierta in list(Gtk.Window.list_toplevels()):
        if isinstance(abierta, Gtk.Window):
            abierta.destroy()
    asentar()


def crear_proyecto(ventana, nombre="Proyecto de prueba", **vinculo):
    lista = ventana._project_list
    lista._entry.set_text(nombre)
    pulsar(lista, "Crear proyecto")
    asentar()
    proyecto = ventana._store.listar_proyectos()[0]
    if vinculo:
        for clave, valor in vinculo.items():
            setattr(proyecto, clave, valor)
        ventana._store.actualizar_proyecto(proyecto)
        proyecto = ventana._store.obtener_proyecto(proyecto.id)
        ventana._project_detail.mostrar_proyecto(proyecto)
    return proyecto


VINCULO = {"github_repo_owner": "nadie", "github_repo_name": "nada"}


def abrir_dialogo_de_tarea(ventana, tarea=None) -> TaskDialog:
    if tarea is None:
        pulsar(ventana._project_detail, "Nueva tarea")
    else:
        ventana._project_detail._on_abrir_tarea_por_id(tarea.id)
    asentar()
    (dialogo,) = ventanas(TaskDialog)
    return dialogo


def test_arranca_vacia(ventana):
    assert ventana.get_visible()
    assert ventana._detail_stack.get_visible_child_name() == "empty"
    assert ventana._store.listar_proyectos() == []


def test_preferencias_se_guardan_y_reinician(ventana, app, monkeypatch):
    lanzado, cerrado = [], []
    monkeypatch.setattr(subprocess, "Popen", lambda orden, **_k: lanzado.append(orden))
    monkeypatch.setattr(app, "quit", lambda: cerrado.append(True))
    ventana._open_preferences()
    asentar()
    (preferencias,) = ventanas(PreferencesWindow)
    preferencias._language_dropdown.set_selected(2)
    preferencias._theme_dropdown.set_selected(2)
    preferencias._dias_estancada_spin.set_value(30)
    pulsar(preferencias, "Aplicar y reiniciar")
    guardado = settings.read_settings()
    assert (guardado["language"], guardado["dark_mode"], guardado["dias_estancada"]) == (
        "en", True, 30,
    )
    assert lanzado == [["/proc/self/exe", "-m", "gnomilestone.app"]] and cerrado


def test_acerca_de(ventana):
    ventana._open_about()
    asentar()
    (acerca,) = ventanas(Gtk.AboutDialog)
    assert acerca.get_license_type() == Gtk.License.GPL_3_0


def test_crear_proyecto_y_eliminarlo(ventana, respuestas):
    pendientes, _preguntas = respuestas
    proyecto = crear_proyecto(ventana)
    assert proyecto.nombre == "Proyecto de prueba"
    assert ventana._detail_stack.get_visible_child_name() == "detail"
    pendientes.append("Cancelar")
    pulsar(ventana._project_list, "Eliminar proyecto")
    assert len(ventana._store.listar_proyectos()) == 1
    pendientes.append("Eliminar")
    pulsar(ventana._project_list, "Eliminar proyecto")
    asentar()
    assert ventana._store.listar_proyectos() == []
    assert ventana._detail_stack.get_visible_child_name() == "empty"


def test_crear_editar_completar_y_eliminar_una_tarea(ventana, respuestas):
    pendientes, _preguntas = respuestas
    proyecto = crear_proyecto(ventana)
    dialogo = abrir_dialogo_de_tarea(ventana)
    pulsar(dialogo, "Guardar")
    assert dialogo.get_visible() and "El título no puede estar vacío." in textos(dialogo)
    dialogo._titulo_entry.set_text("Primera")
    pulsar(dialogo, "Guardar")
    asentar()
    (tarea,) = ventana._store.listar_tareas(proyecto.id)
    assert tarea.titulo == "Primera" and not dialogo.get_visible()

    dialogo = abrir_dialogo_de_tarea(ventana, tarea)
    dialogo._titulo_entry.set_text("Renombrada")
    pulsar(dialogo, "Completar")
    asentar()
    (tarea,) = ventana._store.listar_tareas(proyecto.id)
    assert (tarea.titulo, tarea.porcentaje_completado) == ("Renombrada", 100)

    dialogo = abrir_dialogo_de_tarea(ventana, tarea)
    pendientes.append("Cancelar")
    pulsar(dialogo, "Eliminar")
    assert ventana._store.listar_tareas(proyecto.id)
    pendientes.append("Eliminar")
    pulsar(dialogo, "Eliminar")
    asentar()
    assert ventana._store.listar_tareas(proyecto.id, incluir_archivadas=True) == []


def test_archivar_completadas(ventana, respuestas):
    pendientes, _preguntas = respuestas
    proyecto = crear_proyecto(ventana)
    ventana._store.crear_tarea(proyecto.id, "Hecha", porcentaje_completado=100)
    ventana._store.crear_tarea(proyecto.id, "Abierta")
    ventana._project_detail.refrescar()
    pendientes.append("Archivar")
    ventana._project_detail._on_archivar_completadas(None)
    asentar()
    assert [t.titulo for t in ventana._store.listar_tareas(proyecto.id)] == ["Abierta"]


def test_todas_las_vistas_se_dibujan_con_datos(ventana):
    proyecto = crear_proyecto(ventana)
    padre = ventana._store.crear_tarea(
        proyecto.id, "Padre", fecha_inicio="2026-01-05", duracion_dias=10
    )
    ventana._store.crear_tarea(
        proyecto.id, "Hija", padre_id=padre.id, fecha_inicio="2026-01-06", duracion_dias=3
    )
    detalle = ventana._project_detail
    detalle.refrescar()
    for nombre, boton in detalle._rail_buttons.items():
        boton.set_active(True)
        vista = detalle._vista_stack.get_visible_child()
        girar(lambda v=vista: v.get_width() > 0, que=f"que se dibuje «{nombre}»")
        asentar()
    ventana._global_button.set_active(True)
    asentar()
    assert ventana._detail_stack.get_visible_child_name() == "global"


def test_sincronizar_en_un_hilo_muestra_los_avisos(ventana, respuestas, monkeypatch):
    _pendientes, mostrados = respuestas
    hilos = []

    def pull(_self, _proyecto_id, _eleccion=None):
        hilos.append(threading.current_thread())
        return sync.SyncResult(errores=["fallo de prueba"])

    monkeypatch.setattr(sync.GitHubSyncManager, "columnas_sin_equivalente", lambda *_a: ([], []))
    monkeypatch.setattr(sync.GitHubSyncManager, "pull_proyecto", pull)
    crear_proyecto(ventana, **VINCULO)
    detalle = ventana._project_detail
    pulsar(detalle, "Sincronizar con GitHub")
    girar(lambda: bool(mostrados), que="los avisos de la sincronización")
    assert mostrados == ["fallo de prueba"]
    assert hilos and hilos[0] is not threading.main_thread()
    assert detalle._sync_button.get_sensitive() and not detalle._sync_progress.get_visible()


def test_un_envio_fallido_se_avisa(ventana, monkeypatch):
    def fallar(*_args, **_kwargs):
        raise GitHubError("sin conexión")

    monkeypatch.setattr(GitHubClient, "_request", fallar)
    monkeypatch.setattr(GitHubClient, "graphql", fallar)
    proyecto = crear_proyecto(ventana, **VINCULO)
    dialogo = abrir_dialogo_de_tarea(ventana)
    dialogo._titulo_entry.set_text("No llega")
    # El fallo se registra como error: es el comportamiento esperado aquí
    monkeypatch.setattr(sync.log, "disabled", True)
    pulsar(dialogo, "Guardar")
    girar(ventana._aviso.get_visible, que="el aviso de envío fallido")
    assert "No llega" in ventana._aviso_etiqueta.get_label()
    assert [t.titulo for t in ventana._store.listar_tareas(proyecto.id)] == ["No llega"]


def test_eliminar_una_tarea_vinculada_borra_su_issue(ventana, respuestas, monkeypatch):
    pendientes, _preguntas = respuestas
    borrados = []
    monkeypatch.setattr(GitHubClient, "eliminar_issue", lambda _self, *a: borrados.append(a))
    proyecto = crear_proyecto(ventana, **VINCULO)
    tarea = ventana._store.crear_tarea(proyecto.id, "Con issue")
    ventana._store.vincular_issue_github(tarea.id, 7, "https://example.invalid/7")
    tarea = ventana._store.obtener_tarea(tarea.id)
    pendientes.append("Cancelar")
    ventana._project_detail._on_eliminar_tarea(tarea)
    asentar()
    assert not borrados
    pendientes.append("Eliminar")
    ventana._project_detail._on_eliminar_tarea(tarea)
    asentar()
    assert borrados == [("nadie", "nada", 7)]
