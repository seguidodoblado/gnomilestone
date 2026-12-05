"""Dobles de lo que las pruebas de interfaz no pueden usar de verdad."""
from gnomilestone.github import GitHubError


class FakeGitHub:
    """GitHub sin red: anota las peticiones y falla como si no hubiera conexión."""

    def __init__(self) -> None:
        self.requests: list[tuple] = []
        self.deleted: list[tuple] = []

    def request(self, *args, **_kwargs):
        self.requests.append(args)
        raise GitHubError("sin conexión")

    def graphql(self, *args, **_kwargs):
        return self.request(*args)


class _Answered:
    def __init__(self, index: int) -> None:
        self.index = index

    def choose_finish(self, _result) -> int:
        return self.index


class Answers:
    """Cada confirmación consume la siguiente respuesta de `pending` (el texto del botón)."""

    def __init__(self) -> None:
        self.pending: list[str] = []
        self.shown: list[str] = []

    def choose(self, dialog, _parent, _cancellable, callback, *data) -> None:
        index = list(dialog.get_buttons()).index(self.pending.pop(0))
        callback(_Answered(index), None, *data)

    def show(self, dialog) -> None:
        self.shown.append(dialog.get_detail())
