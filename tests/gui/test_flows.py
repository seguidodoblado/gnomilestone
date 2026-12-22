"""Flujos principales sobre la ventana real. No se ejecutan sueltos: los lanza tests/test_gui.py."""

import subprocess
import threading

from conftest import click, pump, settle, texts, visible_windows
from gi.repository import Gtk

from gnomilestone import settings, sync
from gnomilestone.ui.preferences import PreferencesWindow
from gnomilestone.ui.task_dialog import TaskDialog


def ventanas(tipo) -> list:
    return [w for w in visible_windows() if isinstance(w, tipo)]


def crear_proyecto(window, nombre="Proyecto de prueba", **vinculo):
    lista = window._project_list
    lista._entry.set_text(nombre)
    click(lista, "Crear proyecto")
    settle()
    proyecto = window._store.listar_proyectos()[0]
    if vinculo:
        for clave, valor in vinculo.items():
            setattr(proyecto, clave, valor)
        window._store.actualizar_proyecto(proyecto)
        proyecto = window._store.obtener_proyecto(proyecto.id)
        window._project_detail.mostrar_proyecto(proyecto)
    return proyecto


VINCULO = {"github_repo_owner": "nadie", "github_repo_name": "nada"}


def abrir_dialogo_de_tarea(window, tarea=None) -> TaskDialog:
    if tarea is None:
        click(window._project_detail, "Nueva tarea")
    else:
        window._project_detail._on_abrir_tarea_por_id(tarea.id)
    settle()
    (dialogo,) = ventanas(TaskDialog)
    return dialogo


def test_arranca_vacia(window):
    assert window.get_visible()
    assert window._detail_stack.get_visible_child_name() == "empty"
    assert window._store.listar_proyectos() == []


def test_preferencias_se_guardan_y_reinician(window, app, monkeypatch):
    lanzado, cerrado = [], []
    monkeypatch.setattr(subprocess, "Popen", lambda orden, **_k: lanzado.append(orden))
    monkeypatch.setattr(app, "quit", lambda: cerrado.append(True))
    window._open_preferences()
    settle()
    (preferencias,) = ventanas(PreferencesWindow)
    preferencias._language_dropdown.set_selected(2)
    preferencias._theme_dropdown.set_selected(2)
    preferencias._dias_estancada_spin.set_value(30)
    click(preferencias, "Aplicar y reiniciar")
    guardado = settings.read_settings()
    assert (guardado["language"], guardado["dark_mode"], guardado["dias_estancada"]) == (
        "en", True, 30,
    )
    assert lanzado == [["/proc/self/exe", "-m", "gnomilestone.app"]] and cerrado


def test_preferencias_consulta_github_en_segundo_plano(window, github, monkeypatch):
    from gnomilestone import github as github_mod

    settings.write_settings({"github_token": "token-de-prueba"})
    en_curso = threading.Event()
    liberar = threading.Event()
    hilos_token = []
    hilos_peticion = []

    original_obtener_token = github_mod.obtener_token

    def obtener_token_controlado():
        hilos_token.append(threading.current_thread())
        return original_obtener_token()

    def request_lento(*args, **_kwargs):
        github.requests.append(args)
        hilos_peticion.append(threading.current_thread())
        en_curso.set()
        assert liberar.wait(timeout=5)
        return {"login": "octocat", "name": "Octo Cat", "avatar_url": ""}

    monkeypatch.setattr(github_mod, "obtener_token", obtener_token_controlado)
    monkeypatch.setattr(github, "request", request_lento)

    window._open_preferences()
    (preferencias,) = ventanas(PreferencesWindow)
    assert "Consultando GitHub…" in texts(preferencias)

    pump(en_curso.is_set, what="que arranque la consulta a GitHub")
    assert hilos_token and hilos_token[0] is not threading.main_thread()
    assert hilos_peticion and hilos_peticion[0] is not threading.main_thread()

    liberar.set()
    settle()
    assert "Conectado como @octocat" in texts(preferencias)


def test_preferencias_cerrada_antes_de_responder_github(window, github, monkeypatch):
    settings.write_settings({"github_token": "token-de-prueba"})
    en_curso = threading.Event()
    liberar = threading.Event()

    def request_lento(*args, **_kwargs):
        github.requests.append(args)
        en_curso.set()
        assert liberar.wait(timeout=5)
        return {"login": "octocat", "name": "Octo Cat", "avatar_url": ""}

    monkeypatch.setattr(github, "request", request_lento)

    window._open_preferences()
    (preferencias,) = ventanas(PreferencesWindow)
    pump(en_curso.is_set, what="que arranque la consulta a GitHub")

    preferencias.destroy()
    liberar.set()
    settle()
    assert preferencias not in Gtk.Window.list_toplevels()
    assert preferencias._lbl_estado_gh.get_label() == "Consultando GitHub…"


def test_preferencias_muestra_token_configurado_si_falla_github(window, github):
    settings.write_settings({"github_token": "token-de-prueba"})
    window._open_preferences()
    (preferencias,) = ventanas(PreferencesWindow)
    settle()
    assert github.requests == [("user",)]
    assert "Token configurado" in texts(preferencias)


def test_acerca_de(window):
    window._open_about()
    settle()
    (acerca,) = ventanas(Gtk.AboutDialog)
    assert acerca.get_license_type() == Gtk.License.GPL_3_0


def test_crear_proyecto_y_eliminarlo(window, answers):
    pendientes = answers.pending
    proyecto = crear_proyecto(window)
    assert proyecto.nombre == "Proyecto de prueba"
    assert window._detail_stack.get_visible_child_name() == "detail"
    pendientes.append("Cancelar")
    click(window._project_list, "Eliminar proyecto")
    assert len(window._store.listar_proyectos()) == 1
    pendientes.append("Eliminar")
    click(window._project_list, "Eliminar proyecto")
    settle()
    assert window._store.listar_proyectos() == []
    assert window._detail_stack.get_visible_child_name() == "empty"


def test_asignaciones_abre_sugerencias_al_pulsar_el_campo(window):
    """Al cambiar a Asignaciones la lista no debe parpadear; un clic en el campo la abre (#94)."""
    import time

    proyecto = crear_proyecto(window)
    window._store.crear_recurso(proyecto.id, "Ana", categoria="personas")
    dialogo = abrir_dialogo_de_tarea(window)
    dialogo._notebook.set_current_page(2)  # Asignaciones
    settle()
    # El Notebook enfoca el Entry: antes eso abría la lista un instante y luego un
    # segundo clic ya no la reabría. Esperamos el retardo de ocultado y comprobamos.
    time.sleep(0.2)
    settle()
    sugerencias = dialogo._sugerencias_asignar
    assert not sugerencias._popover.get_visible()
    dialogo._asignar_entry.grab_focus()
    settle()
    assert not sugerencias._popover.get_visible()
    # El Entry trae su propio GestureClick; el nuestro abre la lista al soltar (CAPTURE).
    for controlador in dialogo._asignar_entry.observe_controllers():
        if isinstance(controlador, Gtk.GestureClick):
            controlador.emit("released", 1, 0.0, 0.0)
            settle()
            if sugerencias._popover.get_visible():
                break
    else:
        raise AssertionError("ningún GestureClick abrió las sugerencias")
    assert "Ana" in texts(sugerencias._lista)


def test_crear_editar_completar_y_eliminar_una_tarea(window, answers):
    pendientes = answers.pending
    proyecto = crear_proyecto(window)
    dialogo = abrir_dialogo_de_tarea(window)
    click(dialogo, "Guardar")
    assert dialogo.get_visible() and "El título no puede estar vacío." in texts(dialogo)
    dialogo._titulo_entry.set_text("Primera")
    click(dialogo, "Guardar")
    settle()
    (tarea,) = window._store.listar_tareas(proyecto.id)
    assert tarea.titulo == "Primera" and not dialogo.get_visible()

    dialogo = abrir_dialogo_de_tarea(window, tarea)
    dialogo._titulo_entry.set_text("Renombrada")
    click(dialogo, "Completar")
    settle()
    (tarea,) = window._store.listar_tareas(proyecto.id)
    assert (tarea.titulo, tarea.porcentaje_completado) == ("Renombrada", 100)

    dialogo = abrir_dialogo_de_tarea(window, tarea)
    pendientes.append("Cancelar")
    click(dialogo, "Eliminar")
    assert window._store.listar_tareas(proyecto.id)
    pendientes.append("Eliminar")
    click(dialogo, "Eliminar")
    settle()
    assert window._store.listar_tareas(proyecto.id, incluir_archivadas=True) == []


def test_archivar_completadas(window, answers):
    pendientes = answers.pending
    proyecto = crear_proyecto(window)
    window._store.crear_tarea(proyecto.id, "Hecha", porcentaje_completado=100)
    window._store.crear_tarea(proyecto.id, "Abierta")
    window._project_detail.refrescar()
    pendientes.append("Archivar")
    window._project_detail._on_archivar_completadas(None)
    settle()
    assert [t.titulo for t in window._store.listar_tareas(proyecto.id)] == ["Abierta"]


def test_todas_las_vistas_se_dibujan_con_datos(window):
    proyecto = crear_proyecto(window)
    padre = window._store.crear_tarea(
        proyecto.id, "Padre", fecha_inicio="2026-01-05", duracion_dias=10
    )
    window._store.crear_tarea(
        proyecto.id, "Hija", padre_id=padre.id, fecha_inicio="2026-01-06", duracion_dias=3
    )
    detalle = window._project_detail
    detalle.refrescar()
    for nombre, boton in detalle._rail_buttons.items():
        boton.set_active(True)
        vista = detalle._vista_stack.get_visible_child()
        pump(lambda v=vista: v.get_width() > 0, what=f"que se dibuje «{nombre}»")
        settle()
    window._global_button.set_active(True)
    settle()
    assert window._detail_stack.get_visible_child_name() == "global"


def test_sincronizar_en_un_hilo_muestra_los_avisos(window, answers, monkeypatch):
    mostrados = answers.shown
    hilos = []

    def pull(_self, _proyecto_id, _eleccion=None):
        hilos.append(threading.current_thread())
        return sync.SyncResult(errores=["fallo de prueba"])

    monkeypatch.setattr(sync.GitHubSyncManager, "columnas_sin_equivalente", lambda *_a: ([], []))
    monkeypatch.setattr(sync.GitHubSyncManager, "pull_proyecto", pull)
    crear_proyecto(window, **VINCULO)
    detalle = window._project_detail
    click(detalle, "Sincronizar con GitHub")
    pump(lambda: bool(mostrados), what="los avisos de la sincronización")
    assert mostrados == ["fallo de prueba"]
    assert hilos and hilos[0] is not threading.main_thread()
    assert detalle._sync_button.get_sensitive() and not detalle._sync_progress.get_visible()


def test_un_envio_fallido_se_avisa(window, github, expected_log):
    proyecto = crear_proyecto(window, **VINCULO)
    dialogo = abrir_dialogo_de_tarea(window)
    dialogo._titulo_entry.set_text("No llega")
    click(dialogo, "Guardar")
    pump(window._aviso.get_visible, what="el aviso de envío fallido")
    settle()
    assert "No llega" in window._aviso_etiqueta.get_label()
    assert github.requests
    expected_log("Error al hacer push de tarea 1 hacia GitHub")
    assert [t.titulo for t in window._store.listar_tareas(proyecto.id)] == ["No llega"]


def test_eliminar_una_tarea_vinculada_borra_su_issue(window, answers, github):
    pendientes = answers.pending
    proyecto = crear_proyecto(window, **VINCULO)
    tarea = window._store.crear_tarea(proyecto.id, "Con issue")
    window._store.vincular_issue_github(tarea.id, 7, "https://example.invalid/7")
    tarea = window._store.obtener_tarea(tarea.id)
    pendientes.append("Cancelar")
    window._project_detail._on_eliminar_tarea(tarea)
    settle()
    assert not github.deleted
    pendientes.append("Eliminar")
    window._project_detail._on_eliminar_tarea(tarea)
    settle()
    assert github.deleted == [("nadie", "nada", 7)]
