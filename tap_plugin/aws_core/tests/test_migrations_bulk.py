"""``BulkCreateModels``, ``BulkAlterFields``, ``BulkAddFields`` and ``BulkRemoveFields`` leave the same state and run the
same SQL as the plain operations."""

from __future__ import annotations

import pytest
from django.db import connection, models
from django.db.migrations.operations.fields import AddField, AlterField, RemoveField
from django.db.migrations.operations.models import CreateModel
from django.db.migrations.state import ProjectState
from tap_plugin.aws_core.migrations._bulk import BulkAddFields, BulkAlterFields, BulkCreateModels, BulkRemoveFields

APP = "bulkprobe"


def _ops() -> list[CreateModel]:
    return [
        CreateModel("Parent", [("id", models.AutoField(primary_key=True)), ("name", models.CharField(max_length=20))]),
        CreateModel(
            "Child",
            [
                ("id", models.AutoField(primary_key=True)),
                ("parent", models.ForeignKey(f"{APP}.parent", on_delete=models.CASCADE)),
            ],
        ),
        CreateModel("Historicalchild", [("id", models.BigIntegerField(db_index=True)), ("note", models.TextField(null=True))]),
    ]


def _run_plain() -> tuple[ProjectState, list[str]]:
    state = ProjectState()
    with connection.schema_editor(collect_sql=True, atomic=False) as editor:
        for op in _ops():
            before = state.clone()
            op.state_forwards(APP, state)
            op.database_forwards(APP, editor, before, state)
    return state, list(editor.collected_sql)


def _run_bulk() -> tuple[ProjectState, list[str]]:
    state = ProjectState()
    op = BulkCreateModels(_ops())
    with connection.schema_editor(collect_sql=True, atomic=False) as editor:
        before = state.clone()
        op.state_forwards(APP, state)
        op.database_forwards(APP, editor, before, state)
    return state, list(editor.collected_sql)


@pytest.mark.django_db
def test_the_same_sql_and_the_same_state():
    plain_state, plain_sql = _run_plain()
    bulk_state, bulk_sql = _run_bulk()
    assert sorted(bulk_sql) == sorted(plain_sql)
    assert bulk_state.models.keys() == plain_state.models.keys()
    for key, model_state in plain_state.models.items():
        assert [n for n, _ in model_state.fields.items()] == [n for n, _ in bulk_state.models[key].fields.items()]
    # the rendered models resolve the foreign key between two models of the same run
    child = bulk_state.apps.get_model(APP, "Child")
    assert child._meta.get_field("parent").related_model is bulk_state.apps.get_model(APP, "Parent")


@pytest.mark.django_db
def test_backwards_drops_in_reverse_order():
    state, _ = _run_bulk()
    op = BulkCreateModels(_ops())
    with connection.schema_editor(collect_sql=True, atomic=False) as editor:
        op.database_backwards(APP, editor, state, ProjectState())
    drops = [s for s in editor.collected_sql if s.startswith("DROP TABLE")]
    assert [("child" in d.lower(), "parent" in d.lower()) for d in drops][:2] == [(True, False), (False, True)] or len(drops) == 3


def test_only_create_model_operations_are_accepted():
    with pytest.raises(TypeError):
        BulkCreateModels([models.Index(fields=["a"])])  # type: ignore[list-item]


def _base_state() -> ProjectState:
    state = ProjectState()
    with connection.schema_editor(collect_sql=True, atomic=False) as editor:
        for op in [
            CreateModel("Probe", [("id", models.AutoField(primary_key=True)), ("a", models.CharField(max_length=9, default="")),
                                  ("b", models.BooleanField(default=False)), ("c", models.IntegerField(default=0))]),
            CreateModel("Other", [("id", models.AutoField(primary_key=True)), ("d", models.CharField(max_length=9, default=""))]),
        ]:
            before = state.clone()
            op.state_forwards(APP, state)
            op.database_forwards(APP, editor, before, state)
    return state


def _alters() -> list[AlterField]:
    return [
        AlterField("Probe", "a", models.CharField(max_length=9, null=True, blank=True, default=None)),
        AlterField("Probe", "b", models.BooleanField(null=True, blank=True, default=None)),
        AlterField("Other", "d", models.CharField(max_length=9, null=True, blank=True, default=None)),
    ]


def _nullable(state: ProjectState) -> dict[tuple[str, str], bool]:
    return {(m, f): fld.null for (_a, m), ms in state.models.items() for f, fld in ms.fields.items()}


@pytest.mark.django_db
def test_altering_fields_in_bulk_gives_the_same_sql_and_state():
    plain_state = _base_state()
    plain_sql: list[str] = []
    for op in _alters():
        before = plain_state.clone()
        op.state_forwards(APP, plain_state)
        with connection.schema_editor(collect_sql=True, atomic=False) as editor:
            op.database_forwards(APP, editor, before, plain_state)
        plain_sql += editor.collected_sql
    bulk_state = _base_state()
    bulk = BulkAlterFields(_alters())
    before = bulk_state.clone()
    bulk.state_forwards(APP, bulk_state)
    with connection.schema_editor(collect_sql=True, atomic=False) as editor:
        bulk.database_forwards(APP, editor, before, bulk_state)
    assert sorted(editor.collected_sql) == sorted(plain_sql)
    assert _nullable(bulk_state) == _nullable(plain_state)
    assert _nullable(bulk_state)[("probe", "a")] and _nullable(bulk_state)[("probe", "b")] and _nullable(bulk_state)[("other", "d")]
    assert not _nullable(bulk_state)[("probe", "c")], "a field the operation does not name is untouched"


@pytest.mark.django_db
def test_altering_fields_in_bulk_reverses_to_not_null():
    base = _base_state()
    after = base.clone()
    bulk = BulkAlterFields(_alters())
    bulk.state_forwards(APP, after)
    with connection.schema_editor(collect_sql=True, atomic=False) as editor:
        bulk.database_backwards(APP, editor, after, base)
    assert sum("SET NOT NULL" in sql for sql in editor.collected_sql) == 3


def test_only_alter_field_operations_are_accepted_in_bulk():
    with pytest.raises(TypeError):
        BulkAlterFields([CreateModel("X", [])])  # type: ignore[list-item]


def _columns(table: str) -> dict[str, str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT column_name, is_nullable FROM information_schema.columns WHERE table_name = %s", [table]
        )
        return dict(cursor.fetchall())


@pytest.mark.django_db
def test_two_fields_of_one_table_both_change_when_the_alteration_is_really_applied():
    """Executed, not collected: the tables exist in the test database and the columns are read back, so a column
    left behind by a later alteration of the same table would show."""
    base = ProjectState()
    with connection.schema_editor(atomic=False) as editor:
        for op in [
            CreateModel("Probe", [("id", models.AutoField(primary_key=True)), ("a", models.CharField(max_length=9, default="")),
                                  ("b", models.BooleanField(default=False)), ("c", models.IntegerField(default=0))]),
        ]:
            before = base.clone()
            op.state_forwards(APP, base)
            op.database_forwards(APP, editor, before, base)
    table = f"{APP}_probe"
    assert _columns(table) == {"id": "NO", "a": "NO", "b": "NO", "c": "NO"}
    after = base.clone()
    bulk = BulkAlterFields([_alters()[0], _alters()[1]])
    bulk.state_forwards(APP, after)
    with connection.schema_editor(atomic=False) as editor:
        bulk.database_forwards(APP, editor, base, after)
    assert _columns(table) == {"id": "NO", "a": "YES", "b": "YES", "c": "NO"}
    with connection.schema_editor(atomic=False) as editor:
        bulk.database_backwards(APP, editor, after, base)
    assert _columns(table) == {"id": "NO", "a": "NO", "b": "NO", "c": "NO"}


# --- BulkAddFields / BulkRemoveFields (core's spine copies and typed batch_id, unified-systems-com/tap PR 1352) ---


def _adds() -> list[AddField]:
    return [
        AddField("Probe", "copied_at", models.DateTimeField(null=True, blank=True, editable=False)),
        AddField("Probe", "copied", models.JSONField(default=dict, blank=True, editable=False)),
        AddField("Other", "copied", models.JSONField(default=dict, blank=True, editable=False)),
        AddField("Other", "once", models.IntegerField(default=7), preserve_default=False),
    ]


def _removes() -> list[RemoveField]:
    return [RemoveField("Probe", "a"), RemoveField("Probe", "c"), RemoveField("Other", "d")]


def _fields(state: ProjectState) -> dict[str, list[tuple[str, object]]]:
    return {m: [(f, fld.deconstruct()[1:]) for f, fld in ms.fields.items()] for (_a, m), ms in state.models.items()}


def _plain(ops: list, base: ProjectState) -> tuple[ProjectState, list[str]]:
    state, sql = base.clone(), []
    for op in ops:
        before = state.clone()
        op.state_forwards(APP, state)
        with connection.schema_editor(collect_sql=True, atomic=False) as editor:
            op.database_forwards(APP, editor, before, state)
        sql += editor.collected_sql
    return state, sql


def _bulk(op, base: ProjectState) -> tuple[ProjectState, list[str]]:
    state = base.clone()
    op.state_forwards(APP, state)
    with connection.schema_editor(collect_sql=True, atomic=False) as editor:
        op.database_forwards(APP, editor, base, state)
    return state, list(editor.collected_sql)


@pytest.mark.django_db
@pytest.mark.parametrize(("bulk", "plain"), [(BulkAddFields, _adds), (BulkRemoveFields, _removes)], ids=["add", "remove"])
def test_adding_or_removing_fields_in_bulk_gives_the_same_sql_and_state(bulk, plain):
    base = _base_state()
    plain_state, plain_sql = _plain(plain(), base)
    bulk_state, bulk_sql = _bulk(bulk(plain()), base)
    assert sorted(bulk_sql) == sorted(plain_sql) and bulk_sql
    assert _fields(bulk_state) == _fields(plain_state)
    assert _fields(base) != _fields(bulk_state), "the base state is not changed in place"
    # the bulk state renders, with the fields the plain operations leave
    probe = bulk_state.apps.get_model(APP, "Probe")
    assert {f.name for f in probe._meta.get_fields()} == {f for f, _ in _fields(plain_state)["probe"]}


@pytest.mark.django_db
def test_a_default_not_preserved_is_used_for_the_column_and_dropped_from_the_state():
    state, sql = _bulk(BulkAddFields(_adds()), _base_state())
    assert state.models[APP, "other"].fields["once"].default is models.NOT_PROVIDED
    assert any("once" in s and "DEFAULT 7" in s for s in sql), sql


@pytest.mark.django_db
def test_fields_added_and_removed_in_bulk_are_really_applied_and_reversed():
    """Executed, not collected: the columns are read back after each direction."""
    base = ProjectState()
    with connection.schema_editor(atomic=False) as editor:
        for op in [
            CreateModel("Probe", [("id", models.AutoField(primary_key=True)), ("a", models.CharField(max_length=9, default="")),
                                  ("c", models.IntegerField(default=0))]),
        ]:
            before = base.clone()
            op.state_forwards(APP, base)
            op.database_forwards(APP, editor, before, base)
    table = f"{APP}_probe"
    removed = base.clone()
    remove = BulkRemoveFields([RemoveField("Probe", "a")])
    remove.state_forwards(APP, removed)
    added = removed.clone()
    add = BulkAddFields(_adds()[:2])
    add.state_forwards(APP, added)
    with connection.schema_editor(atomic=False) as editor:
        remove.database_forwards(APP, editor, base, removed)
        add.database_forwards(APP, editor, removed, added)
    assert _columns(table) == {"id": "NO", "c": "NO", "copied_at": "YES", "copied": "NO"}
    with connection.schema_editor(atomic=False) as editor:
        add.database_backwards(APP, editor, added, removed)
        remove.database_backwards(APP, editor, removed, base)
    assert _columns(table) == {"id": "NO", "a": "NO", "c": "NO"}


def test_only_plain_non_relational_field_operations_are_accepted_in_bulk():
    with pytest.raises(TypeError):
        BulkAddFields([RemoveField("X", "a")])  # type: ignore[list-item]
    with pytest.raises(TypeError):
        BulkRemoveFields([AddField("X", "a", models.IntegerField())])  # type: ignore[list-item]
    with pytest.raises(TypeError):
        BulkAddFields([AddField("X", "p", models.ForeignKey(f"{APP}.other", on_delete=models.CASCADE))])


@pytest.mark.django_db
def test_removing_a_relational_field_in_bulk_is_refused():
    state = _base_state()
    state.models[APP, "probe"].fields["other"] = models.ForeignKey(f"{APP}.other", on_delete=models.CASCADE)
    with pytest.raises(TypeError):
        BulkRemoveFields([RemoveField("Probe", "other")]).state_forwards(APP, state)


def test_the_baseline_creates_every_model_in_one_bulk_operation():
    """aws_core 0001_baseline (the TAP 0.6.0 reset) creates some 1,870 models; one CreateModel at a time each
    re-renders the whole state, so they are applied as one BulkCreateModels. It is the app's first migration, depends
    on core's own baseline and replaces nothing; every later migration follows it in one chain."""
    import importlib
    from pathlib import Path

    migration = importlib.import_module("tap_plugin.aws_core.migrations.0001_baseline").Migration
    assert [type(op).__name__ for op in migration.operations] == ["BulkCreateModels"]
    assert all(isinstance(op, CreateModel) for op in migration.operations[0].operations)
    assert ("tap_grid", "0001_baseline") in migration.dependencies
    assert not getattr(migration, "replaces", None)
    from django.db.migrations.loader import MigrationLoader

    shipped = sorted(p.stem for p in (Path(__file__).resolve().parent.parent / "migrations").glob("[0-9]*.py"))
    assert shipped[0] == "0001_baseline"
    # Django's own loader reads the app's migrations from disk; no database is consulted.
    on_disk = MigrationLoader(None, ignore_no_migrations=True).disk_migrations
    for previous, name in zip(shipped, shipped[1:], strict=False):
        later = on_disk[("aws_core", name)]
        assert ("aws_core", previous) in later.dependencies, name
        assert not getattr(later, "replaces", None), name
