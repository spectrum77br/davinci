from app.schemas.permissions import RESOURCES, Permissions


def test_defaults_fill_all_resources():
    p = Permissions.from_jsonb({}).to_jsonb()
    assert set(p.keys()) == set(RESOURCES)
    for r in RESOURCES:
        assert p[r] == {"view": False, "edit": False, "delete": False}


def test_cascade_delete_implies_edit_and_view():
    p = Permissions.from_jsonb({"produtos": {"delete": True}}).to_jsonb()
    assert p["produtos"] == {"view": True, "edit": True, "delete": True}


def test_cascade_edit_implies_view():
    p = Permissions.from_jsonb({"produtos": {"edit": True}}).to_jsonb()
    assert p["produtos"] == {"view": True, "edit": True, "delete": False}


def test_view_only_does_not_imply_others():
    p = Permissions.from_jsonb({"produtos": {"view": True}}).to_jsonb()
    assert p["produtos"] == {"view": True, "edit": False, "delete": False}


def test_unknown_resource_filtered():
    # Pydantic Literal validation should reject unknown keys.
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Permissions.from_jsonb({"not_a_resource": {"view": True}})


def test_cadastro_atendimento_e_uma_caixinha_que_nasce_desmarcada():
    """Prévia 176 (M-994, 17/12/2026, dono: "Caixinha própria"): Cadastros › Atendimento › Contas
    ganha a caixinha `cadastro_atendimento` (só o Ver vale), desmarcada em todos (sem migração)."""
    assert "cadastro_atendimento" in RESOURCES
    assert RESOURCES.index("cadastro_atendimento") == RESOURCES.index("cadastro_produtos") + 1
    assert Permissions.from_jsonb({}).to_jsonb()["cadastro_atendimento"] == {
        "view": False, "edit": False, "delete": False,
    }  # fmt: skip
    p = Permissions.from_jsonb({"cadastro_atendimento": {"view": True}}).to_jsonb()
    assert p["cadastro_atendimento"] == {"view": True, "edit": False, "delete": False}
