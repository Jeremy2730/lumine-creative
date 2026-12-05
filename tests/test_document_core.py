"""tests/test_document_core.py

Responsabilidad:
    - ``core/document``: creación y validación de ``DocumentMetadata``, identidad y revisión de
      ``Document``, ``DocumentEditor`` como única puerta de mutación y contrato de
      ``DocumentEvent``. No necesita Tk ni imágenes.
"""
import dataclasses
import logging
import math

import pytest

from core.document import (
    Document,
    DocumentEditor,
    DocumentError,
    DocumentEvent,
    DocumentEventKind,
    DocumentMetadata,
)
from core.document.metadata import MAX_CANVAS_SIDE, MAX_DPI, MAX_ICC_BYTES, MAX_NAME_LENGTH


def meta(**overrides):
    values = {"canvas_width": 40, "canvas_height": 30}
    values.update(overrides)
    return DocumentMetadata(**values)


def new_doc(**overrides):
    document = Document(meta(**overrides))
    return document, DocumentEditor(document)


def listen(document):
    seen = []
    document.subscribe(seen.append)
    return seen


# ------------------------------------------------------------------ DocumentMetadata
def test_metadata_valid_defaults():
    m = meta()
    assert m.canvas_size == (40, 30)
    assert m.dpi is None and m.icc_profile is None and m.name == ""


def test_metadata_full_valid():
    m = meta(dpi=300, icc_profile=b"icc", name="Cartel")
    assert (m.dpi, m.icc_profile, m.name) == (300.0, b"icc", "Cartel")
    assert isinstance(m.dpi, float)  # 72 y 72.0 se normalizan al mismo tipo


@pytest.mark.parametrize("bad", [0, -1, MAX_CANVAS_SIDE + 1, 1.5, "10", None, True])
@pytest.mark.parametrize("field", ["canvas_width", "canvas_height"])
def test_metadata_rejects_bad_canvas(field, bad):
    with pytest.raises(DocumentError):
        meta(**{field: bad})


def test_metadata_canvas_limits_are_inclusive():
    assert meta(canvas_width=1, canvas_height=MAX_CANVAS_SIDE).canvas_size == (1, MAX_CANVAS_SIDE)


@pytest.mark.parametrize("bad", [0, -72, math.inf, -math.inf, math.nan, MAX_DPI + 1, "300", True, [72]])
def test_metadata_rejects_bad_dpi(bad):
    with pytest.raises(DocumentError):
        meta(dpi=bad)


@pytest.mark.parametrize(
    "bad",
    [b"", "icc", bytearray(b"icc"), 5, pytest.param(b"x" * (MAX_ICC_BYTES + 1), id="mayor-que-el-maximo")],
)
def test_metadata_rejects_bad_icc(bad):
    with pytest.raises(DocumentError):
        meta(icc_profile=bad)


@pytest.mark.parametrize("bad", [5, None, "a" * (MAX_NAME_LENGTH + 1), "dos\nlíneas", "tab\t"])
def test_metadata_rejects_bad_name(bad):
    with pytest.raises(DocumentError):
        meta(name=bad)


def test_metadata_is_immutable_and_replace_revalidates():
    m = meta()
    with pytest.raises(dataclasses.FrozenInstanceError):
        m.dpi = 300
    assert dataclasses.replace(m, dpi=150).dpi == 150.0
    with pytest.raises(DocumentError):
        dataclasses.replace(m, dpi=-1)


def test_metadata_repr_does_not_dump_icc():
    text = repr(meta(icc_profile=b"SECRETPROFILE" * 100))
    assert "SECRETPROFILE" not in text and "1300 bytes" in text


def test_metadata_holds_no_view_state():
    names = {f.name for f in dataclasses.fields(DocumentMetadata)}
    assert names == {"canvas_width", "canvas_height", "dpi", "icc_profile", "name"}
    for ui in ("zoom", "pan", "scroll", "selection", "active_tool", "panel"):
        assert not any(ui in n for n in names)


# ------------------------------------------------------------------ Document: identidad y revisión
def test_document_initial_state():
    document = Document(meta())
    assert document.revision == 0
    assert document.metadata == meta()
    assert isinstance(document.id, str) and document.id


def test_documents_get_distinct_ids():
    assert Document(meta()).id != Document(meta()).id


def test_document_id_is_stable_across_edits():
    document, editor = new_doc()
    original_id = document.id
    editor.update_metadata(name="A")
    editor.update_metadata(dpi=300)
    assert document.id == original_id


def test_document_accepts_explicit_id():
    assert Document(meta(), document_id="abc-123").id == "abc-123"


@pytest.mark.parametrize("bad", ["", " ", " x", "x ", 5, b"x"])
def test_document_rejects_bad_id(bad):
    with pytest.raises(DocumentError):
        Document(meta(), document_id=bad)


def test_document_rejects_non_metadata():
    with pytest.raises(DocumentError):
        Document({"canvas_width": 1, "canvas_height": 1})


def test_document_is_read_only_from_outside():
    document = Document(meta())
    for name in ("id", "metadata", "revision"):
        with pytest.raises(AttributeError):
            setattr(document, name, 1)
    with pytest.raises(AttributeError):
        document.extra = 1  # __slots__: no se pueden añadir atributos
    public_mutators = [
        n for n in dir(Document) if not n.startswith("_") and callable(getattr(Document, n))
    ]
    assert public_mutators == ["subscribe"]  # lo único público y callable no modifica el documento


# ------------------------------------------------------------------ DocumentEditor
def test_editor_changes_metadata_and_bumps_revision_by_one():
    document, editor = new_doc()
    event = editor.update_metadata(name="Cartel", dpi=300)
    assert document.revision == 1
    assert (document.metadata.name, document.metadata.dpi) == ("Cartel", 300.0)
    assert event.revision == 1
    editor.update_metadata(dpi=150)
    assert document.revision == 2


def test_editor_keeps_unchanged_fields():
    document, editor = new_doc(dpi=72, icc_profile=b"icc", name="X")
    editor.update_metadata(name="Y")
    assert document.metadata == meta(dpi=72, icc_profile=b"icc", name="Y")
    assert document.metadata.canvas_size == (40, 30)


def test_editor_can_clear_optional_fields():
    document, editor = new_doc(dpi=72, icc_profile=b"icc")
    editor.update_metadata(dpi=None, icc_profile=None)
    assert document.metadata.dpi is None and document.metadata.icc_profile is None


def test_editor_noop_does_not_bump_revision_or_emit():
    document, editor = new_doc(dpi=72, name="X")
    seen = listen(document)
    assert editor.update_metadata(dpi=72, name="X") is None
    assert editor.update_metadata(dpi=72.0) is None  # 72 == 72.0
    assert editor.update_metadata() is None
    assert document.revision == 0 and seen == []


@pytest.mark.parametrize(
    "changes",
    [
        {"dpi": -5},
        {"dpi": "alto"},
        {"name": "a\nb"},
        {"icc_profile": b""},
        {"name": "ok", "dpi": math.nan},  # una parte válida no salva a la inválida
    ],
)
def test_editor_rejects_invalid_edit_without_corrupting_state(changes):
    document, editor = new_doc(dpi=72, name="Base")
    before = document.metadata
    seen = listen(document)
    with pytest.raises(DocumentError):
        editor.update_metadata(**changes)
    assert document.metadata == before and document.metadata is before
    assert document.revision == 0 and seen == []
    editor.update_metadata(name="Despues")  # sigue funcionando
    assert document.revision == 1


@pytest.mark.parametrize("field", ["canvas_width", "canvas_height", "canvas_size", "id", "revision", "zoom"])
def test_editor_rejects_non_editable_fields(field):
    document, editor = new_doc()
    seen = listen(document)
    with pytest.raises(DocumentError, match="no editables"):
        editor.update_metadata(**{field: 5})
    assert document.revision == 0 and document.metadata == meta() and seen == []


@pytest.mark.parametrize("label", ["", "   ", None, 5])
def test_editor_rejects_bad_label(label):
    document, editor = new_doc()
    with pytest.raises(DocumentError):
        editor.update_metadata(label=label, name="X")
    assert document.revision == 0


def test_only_one_editor_per_document():
    document = Document(meta())
    DocumentEditor(document)
    with pytest.raises(DocumentError, match="ya tiene un editor"):
        DocumentEditor(document)


def test_editor_requires_a_document():
    with pytest.raises(DocumentError):
        DocumentEditor(object())


def test_document_commit_rejects_foreign_editor():
    document, _ = new_doc()
    other = DocumentEditor(Document(meta()))  # editor de OTRO documento
    with pytest.raises(DocumentError, match="editor asociado"):
        document._commit(
            other,
            meta(name="Intruso"),
            kind=DocumentEventKind.METADATA,
            label="x",
            changed=("name",),
        )
    assert document.revision == 0 and document.metadata.name == ""


def test_editors_of_different_documents_are_independent():
    (d1, e1), (d2, e2) = new_doc(), new_doc()
    e1.update_metadata(name="uno")
    assert d1.revision == 1 and d2.revision == 0 and d2.metadata.name == ""
    assert d1.id != d2.id


# ------------------------------------------------------------------ DocumentEvent
def test_event_contents():
    document, editor = new_doc(dpi=72)
    seen = listen(document)
    returned = editor.update_metadata(label="Cambiar resolución", dpi=300, name="N")
    assert seen == [returned]
    assert returned == DocumentEvent(
        kind=DocumentEventKind.METADATA,
        document_id=document.id,
        revision=1,
        previous_revision=0,
        label="Cambiar resolución",
        changed=("dpi", "name"),
    )


def test_event_changed_lists_only_real_changes():
    document, editor = new_doc(dpi=72, name="Igual")
    event = editor.update_metadata(name="Igual", dpi=300)
    assert event.changed == ("dpi",)


def test_event_is_immutable():
    event = new_doc()[1].update_metadata(name="X")
    with pytest.raises(dataclasses.FrozenInstanceError):
        event.revision = 99


def test_events_arrive_in_order_with_consecutive_revisions():
    document, editor = new_doc()
    seen = listen(document)
    editor.update_metadata(name="a")
    editor.update_metadata(name="b")
    assert [(e.previous_revision, e.revision) for e in seen] == [(0, 1), (1, 2)]


def test_listener_sees_the_new_state():
    document, editor = new_doc()
    observed = []
    document.subscribe(lambda e: observed.append((document.revision, document.metadata.name)))
    editor.update_metadata(name="Nuevo")
    assert observed == [(1, "Nuevo")]


def test_unsubscribe_stops_events_and_is_idempotent():
    document, editor = new_doc()
    seen = []
    unsubscribe = document.subscribe(seen.append)
    editor.update_metadata(name="a")
    unsubscribe()
    unsubscribe()
    editor.update_metadata(name="b")
    assert len(seen) == 1


def test_failing_listener_is_logged_and_does_not_break_others_or_the_change(caplog):
    document, editor = new_doc()
    seen = []

    def broken(event):
        raise RuntimeError("falla del suscriptor")

    document.subscribe(broken)
    document.subscribe(seen.append)
    with caplog.at_level(logging.ERROR, logger="core.document.document"):
        event = editor.update_metadata(name="X")
    assert seen == [event] and document.revision == 1 and document.metadata.name == "X"
    assert "suscriptor del documento falló" in caplog.text


def test_listener_cannot_edit_the_document_while_notified():
    document, editor = new_doc()
    errors = []

    def reentrant(event):
        try:
            editor.update_metadata(name="otra vez")
        except DocumentError as exc:
            errors.append(exc)

    document.subscribe(reentrant)
    editor.update_metadata(name="primera")
    assert len(errors) == 1
    assert document.revision == 1 and document.metadata.name == "primera"
    document.subscribe(lambda e: None)
    editor.update_metadata(name="segunda")  # el bloqueo se libera al terminar el aviso
    assert document.revision == 2


def test_notifying_flag_released_even_if_listener_fails():
    document, editor = new_doc()
    document.subscribe(lambda e: 1 / 0)
    editor.update_metadata(name="a")
    editor.update_metadata(name="b")
    assert document.revision == 2
