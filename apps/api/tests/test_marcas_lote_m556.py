"""M-556 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): Cadastros › Marcas exclui,
inativa e ativa as marcas MARCADAS de uma vez — POST /api/marcas/excluir-varios, /inativar-varios e
/ativar-varios (contrato em app/services/excluir_varios.py).

Cada marca passa pela mesma conferência da ação de uma marca de hoje:
- a permissão de hoje, separada: excluir = `marcas:delete` (a lixeira); inativar e ativar =
  `marcas:edit` (o botão da coluna Ativo). Sem ela: 403 e nada muda; quem não é administrador mas
  tem a permissão faz como hoje;
- os mesmos efeitos: a exclusão leva junto as redes sociais e os padrões de e-mail (FK CASCADE);
  inativar grava inativa FIXO (nunca alterna): a que já estava inativa não muda e volta com
  "já estava inativa" (e o reverso no ativar);
- a marca que já não existe (excluída em outra aba) conta como feita, com a nota; a que deu erro no
  meio volta recusada e inteira (nada dela sai) e as outras seguem;
- até 1.000 de uma vez: 1.001 recusa todas sem mexer em nenhuma;
- o "só conferir" (a mesma URL, `so_conferir`): na lixeira, o detalhe de cada marca (quantas redes
  sociais e padrões de e-mail ela leva) sem apagar nada; no Inativar/Ativar (sem detalhe), recusado
  sem ler nem gravar nada;
- o Histórico registra cada marca como hoje registra a ação de uma (o gatilho das tabelas).
Só marcas criadas pelo próprio teste (TESTE-MARCA-A, TESTE-MARCA-B…), no banco de teste.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import HistoricoAlteracao, Marca, MarcaEmail, MarcaEmailPadrao, RedeSocial, UserRole
from app.routers import marcas as rota_marcas
from app.security.jwt import issue_session_token
from app.services.excluir_varios import LIMITE, MOTIVO_FALHA, MOTIVO_LIMITE, MOTIVO_SEM_CONFERENCIA

pytestmark = pytest.mark.asyncio

BASE = "/api/marcas"
NAO_ENCONTRADA = "não encontrada (já tinha sido excluída)"


def _perms(*, view: bool = True, edit: bool = False, delete: bool = False) -> dict:
    return {"marcas": {"view": view, "edit": edit, "delete": delete}}


async def _admin(make_user, auth_as):
    eu = await make_user(role=UserRole.ADMIN)
    auth_as(eu)
    return eu


async def _marcas(db, *, b_inativa: bool = False) -> dict[str, Marca]:
    """TESTE-MARCA-A (com a rede @teste-marca-a, o sac@ em "E-mails das marcas" e um modelo de
    e-mail), TESTE-MARCA-B (sem nada; inativa se pedido) e TESTE-MARCA-C (fica: nunca marcada)."""
    a = Marca(nome="TESTE-MARCA-A", slug=f"teste-marca-a-{uuid.uuid4().hex[:6]}")
    b = Marca(
        nome="TESTE-MARCA-B", slug=f"teste-marca-b-{uuid.uuid4().hex[:6]}", ativo=not b_inativa
    )
    c = Marca(nome="TESTE-MARCA-C", slug=f"teste-marca-c-{uuid.uuid4().hex[:6]}")
    db.add_all([a, b, c])
    await db.flush()
    db.add_all(
        [
            RedeSocial(marca_id=a.id, plataforma="instagram", conta="teste-marca-a", senha_enc="x"),
            MarcaEmail(marca_id=a.id, tipo="sac", email="sac@teste-marca-a.test"),
            MarcaEmailPadrao(marca_id=a.id, contexto="sac", nome="SAC", assunto="a", corpo="b"),
            RedeSocial(marca_id=c.id, plataforma="instagram", conta="teste-marca-c"),
        ]
    )
    await db.commit()
    return {"a": a, "b": b, "c": c}


async def _foto(db):
    """Tudo o que as três ações mexem: nada pode mudar quando a rota recusa ou só confere."""
    return {
        m.__name__: (
            await db.execute(
                select(*m.__table__.columns).order_by(*m.__table__.primary_key.columns)
            )
        ).all()
        for m in (Marca, RedeSocial, MarcaEmail, MarcaEmailPadrao)
    }


async def _ids_de(db, modelo, marca_id) -> list:
    return (
        (
            await db.execute(
                select(modelo.id)
                .where(modelo.marca_id == marca_id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


async def _marca(db, marca_id) -> Marca | None:
    return (
        await db.execute(
            select(Marca).where(Marca.id == marca_id).execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


# ─────────────────────────────────────────── excluir


async def test_excluir_as_marcadas_leva_redes_e_padroes_como_o_delete_de_hoje(
    db, client, make_user, auth_as
):
    """(e) A e B, lixeira: as duas saem; a rede, o e-mail e o modelo de e-mail da A somem junto;
    a C (não marcada) e a rede dela ficam."""
    await _admin(make_user, auth_as)
    m = await _marcas(db)
    a, b = str(m["a"].id), str(m["b"].id)

    r = await client.post(f"{BASE}/excluir-varios", json={"ids": [a, b]})
    assert r.status_code == 200, r.text
    assert r.json() == {"excluidos": [a, b], "recusados": [], "notas": []}

    assert await _marca(db, m["a"].id) is None and await _marca(db, m["b"].id) is None
    for modelo in (RedeSocial, MarcaEmail, MarcaEmailPadrao):
        assert await _ids_de(db, modelo, m["a"].id) == [], f"{modelo.__name__} da A foi junto"
    assert await _marca(db, m["c"].id) is not None, "a não marcada fica"
    assert len(await _ids_de(db, RedeSocial, m["c"].id)) == 1, "e a rede dela também"
    lista = {x["id"] for x in (await client.get(BASE)).json()}
    assert lista == {str(m["c"].id)}


async def test_so_conferir_conta_redes_e_padroes_e_nao_apaga_nada(db, client, make_user, auth_as):
    """A janela da lixeira pergunta pela MESMA URL com `so_conferir`: volta quantas redes sociais e
    padrões de e-mail cada marca leva e nada sai (nem com `confirmados`); a que já não existe vem
    recusada com o motivo."""
    await _admin(make_user, auth_as)
    m = await _marcas(db)
    db.add(RedeSocial(marca_id=m["c"].id, plataforma="tiktok", conta="teste-marca-c"))
    await db.commit()
    a, b, c = str(m["a"].id), str(m["b"].id), str(m["c"].id)
    sumida = str(uuid.uuid4())
    antes = await _foto(db)

    r = await client.post(
        f"{BASE}/excluir-varios",
        json={"ids": [a, b, c, sumida], "so_conferir": True, "confirmados": [a, b, c]},
    )
    assert r.status_code == 200, r.text
    assert r.json() == {
        "detalhes": {
            a: "1 rede social, 2 padrões de e-mail",
            b: "nenhuma rede social, nenhum padrão de e-mail",
            c: "2 redes sociais, nenhum padrão de e-mail",
        },
        "recusados": [{"id": sumida, "nome": sumida, "motivo": rota_marcas.MOTIVO_NAO_ENCONTRADA}],
    }
    assert await _foto(db) == antes, "conferir não apaga nada"


async def test_marca_excluida_em_outra_aba_conta_como_feita_com_a_nota(
    db, client, make_user, auth_as
):
    """(g) B excluída em outra aba antes do Excluir: A sai; B volta com o motivo (nota) e conta como
    feita (sai da seleção). O id estragado também."""
    await _admin(make_user, auth_as)
    m = await _marcas(db)
    a, b = str(m["a"].id), str(m["b"].id)
    assert (await client.delete(f"{BASE}/{b}")).status_code == 204  # a "outra aba"

    r = await client.post(f"{BASE}/excluir-varios", json={"ids": [a, b, "abc"]})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "excluidos": [a, b, "abc"],
        "recusados": [],
        "notas": [
            {"id": b, "nome": b, "motivo": NAO_ENCONTRADA},
            {"id": "abc", "nome": "abc", "motivo": NAO_ENCONTRADA},
        ],
    }
    assert await _marca(db, m["a"].id) is None


async def test_marca_com_erro_no_meio_volta_recusada_e_inteira(
    db, client, make_user, auth_as, monkeypatch
):
    """A marca que cai no meio da exclusão (depois de apagar) volta recusada e inteira — ela, a
    rede, o e-mail e o modelo de e-mail; a seguinte sai. A recusada tem o nome para a tela."""
    await _admin(make_user, auth_as)
    m = await _marcas(db)
    a, b = str(m["a"].id), str(m["b"].id)
    original = rota_marcas._excluir_marca

    async def cai_na_a(session, marca):
        await original(session, marca)  # já apagou (e cascateou)…
        if str(marca.id) == a:
            raise RuntimeError("caiu no meio")  # …e caiu antes do commit

    monkeypatch.setattr(rota_marcas, "_excluir_marca", cai_na_a)
    r = await client.post(f"{BASE}/excluir-varios", json={"ids": [a, b]})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "excluidos": [b],
        "recusados": [{"id": a, "nome": "TESTE-MARCA-A", "motivo": MOTIVO_FALHA}],
        "notas": [],
    }
    assert await _marca(db, m["a"].id) is not None, "a recusada ficou"
    for modelo in (RedeSocial, MarcaEmail, MarcaEmailPadrao):
        assert len(await _ids_de(db, modelo, m["a"].id)) == 1, f"e o {modelo.__name__} dela"
    assert await _marca(db, m["b"].id) is None


# ─────────────────────────────────────────── inativar e ativar


async def test_inativar_grava_inativa_fixo_e_a_ja_inativa_nao_muda(db, client, make_user, auth_as):
    """(d)/(g) A ativa e B já inativa (outra aba): as duas contam como inativadas; B volta "já
    estava inativa" e NÃO é reativada. De novo: as duas com a nota, nada alterna."""
    await _admin(make_user, auth_as)
    m = await _marcas(db, b_inativa=True)
    a, b = str(m["a"].id), str(m["b"].id)

    r = await client.post(f"{BASE}/inativar-varios", json={"ids": [a, b]})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "inativados": [a, b],
        "recusados": [],
        "notas": [{"id": b, "nome": "TESTE-MARCA-B", "motivo": "já estava inativa"}],
    }
    assert (await _marca(db, m["a"].id)).ativo is False
    assert (await _marca(db, m["b"].id)).ativo is False
    assert (await _marca(db, m["c"].id)).ativo is True, "a não marcada fica"
    # Vão para Inativas.
    inativas = {x["id"] for x in (await client.get(f"{BASE}?ativo=false")).json()}
    assert {a, b} <= inativas

    r = await client.post(f"{BASE}/inativar-varios", json={"ids": [a, b]})
    assert r.json()["inativados"] == [a, b]
    assert [n["motivo"] for n in r.json()["notas"]] == ["já estava inativa"] * 2
    assert (await _marca(db, m["a"].id)).ativo is False, "nunca alterna"
    assert (await _marca(db, m["b"].id)).ativo is False


async def test_ativar_grava_ativa_fixo_e_a_ja_ativa_nao_muda(db, client, make_user, auth_as):
    """Em Inativas, Ativar devolve; a que já estava ativa volta "já estava ativa" e não é
    inativada."""
    await _admin(make_user, auth_as)
    m = await _marcas(db, b_inativa=True)
    a, b = str(m["a"].id), str(m["b"].id)

    r = await client.post(f"{BASE}/ativar-varios", json={"ids": [b, a]})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "ativados": [b, a],
        "recusados": [],
        "notas": [{"id": a, "nome": "TESTE-MARCA-A", "motivo": "já estava ativa"}],
    }
    assert (await _marca(db, m["a"].id)).ativo is True
    assert (await _marca(db, m["b"].id)).ativo is True


async def test_inativar_marca_excluida_em_outra_aba_conta_como_feita(
    db, client, make_user, auth_as
):
    await _admin(make_user, auth_as)
    m = await _marcas(db)
    b = str(m["b"].id)
    assert (await client.delete(f"{BASE}/{b}")).status_code == 204

    for acao, chave in (("inativar-varios", "inativados"), ("ativar-varios", "ativados")):
        r = await client.post(f"{BASE}/{acao}", json={"ids": [b]})
        assert r.status_code == 200, r.text
        assert r.json() == {
            chave: [b],
            "recusados": [],
            "notas": [{"id": b, "nome": b, "motivo": NAO_ENCONTRADA}],
        }, acao
    assert await _marca(db, m["b"].id) is None, "não volta a existir"


# ─────────────────────────────────────────── permissões, limite e "só conferir"


@pytest.mark.parametrize(
    ("acao", "perms", "falta"),
    [
        ("excluir-varios", _perms(view=True, edit=True, delete=False), "delete"),
        ("inativar-varios", _perms(view=True, edit=False, delete=True), "edit"),
        ("ativar-varios", _perms(view=True, edit=False, delete=True), "edit"),
    ],
)
async def test_sem_a_permissao_de_hoje_recusa_e_nada_muda(
    db, client, make_user, auth_as, acao, perms, falta
):
    """Quem não é administrador e não tem a permissão de hoje daquela ação (a lixeira pede
    `delete`; o Ativar/Inativar pede `edit`) é recusado e nada muda."""
    await _admin(make_user, auth_as)
    m = await _marcas(db, b_inativa=acao == "ativar-varios")
    vendedor = await make_user(permissions=perms)
    auth_as(vendedor)
    antes = await _foto(db)

    for corpo in ({}, {"so_conferir": True}):
        r = await client.post(
            f"{BASE}/{acao}", json={"ids": [str(m["a"].id), str(m["b"].id)], **corpo}
        )
        assert r.status_code == 403, r.text
        assert r.json()["detail"] == {"code": "forbidden", "resource": "marcas", "action": falta}
    assert await _foto(db) == antes


@pytest.mark.parametrize(
    ("acao", "perms", "chave"),
    [
        ("excluir-varios", _perms(view=True, delete=True), "excluidos"),
        ("inativar-varios", _perms(view=True, edit=True), "inativados"),
    ],
)
async def test_quem_tem_a_permissao_de_hoje_faz_sem_ser_administrador(
    db, client, make_user, auth_as, acao, perms, chave
):
    await _admin(make_user, auth_as)
    m = await _marcas(db)
    auth_as(await make_user(permissions=perms))

    r = await client.post(f"{BASE}/{acao}", json={"ids": [str(m["b"].id)]})
    assert r.status_code == 200, r.text
    assert r.json()[chave] == [str(m["b"].id)]


@pytest.mark.parametrize("acao", ["excluir-varios", "inativar-varios", "ativar-varios"])
async def test_mil_e_uma_marcas_recusa_todas_sem_mexer(db, client, make_user, auth_as, acao):
    await _admin(make_user, auth_as)
    m = await _marcas(db, b_inativa=acao == "ativar-varios")
    ids = [str(m["a"].id), str(m["b"].id), *(str(uuid.uuid4()) for _ in range(LIMITE - 1))]
    antes = await _foto(db)

    r = await client.post(f"{BASE}/{acao}", json={"ids": ids})
    assert r.status_code == 200, r.text
    corpo = r.json()
    chave = {"excluir-varios": "excluidos", "inativar-varios": "inativados"}.get(acao, "ativados")
    assert corpo[chave] == []
    assert len(corpo["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert await _foto(db) == antes


@pytest.mark.parametrize("acao", ["inativar-varios", "ativar-varios"])
async def test_so_conferir_no_inativar_e_ativar_recusa_sem_gravar(
    db, client, make_user, auth_as, acao
):
    """O Inativar e o Ativar não têm detalhe na janela: a consulta "só conferir" (a mesma URL) é
    recusada e nenhuma marca muda de estado."""
    await _admin(make_user, auth_as)
    m = await _marcas(db, b_inativa=True)
    ids = [str(m["a"].id), str(m["b"].id)]
    antes = await _foto(db)

    r = await client.post(
        f"{BASE}/{acao}", json={"ids": ids, "so_conferir": True, "confirmados": ids}
    )
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == MOTIVO_SEM_CONFERENCIA
    assert await _foto(db) == antes


# ─────────────────────────────────────────── o Histórico, como hoje


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _alteracoes(db, tabela: str, operacao: str) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.tabela == tabela, HistoricoAlteracao.operacao == operacao)
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return (await db.execute(q)).scalars().all()


async def test_historico_de_cada_marca_como_a_acao_de_uma(db, client, make_user):
    """Pelo login de verdade: o Histórico de cada marca do lote é o da ação de uma marca de hoje —
    inativar grava a alteração da marca (a já inativa, nenhuma); excluir grava a marca e o que foi
    junto (a rede, o e-mail, o modelo), tudo da pessoa."""
    eu = await make_user(role=UserRole.ADMIN)
    _logar(client, eu)
    m = await _marcas(db)
    a, b, c = str(m["a"].id), str(m["b"].id), str(m["c"].id)

    # Hoje (uma marca): o botão da coluna Ativo inativa e ativa a C.
    assert (await client.patch(f"{BASE}/{c}", json={"ativo": False})).status_code == 200
    assert (await client.patch(f"{BASE}/{c}", json={"ativo": True})).status_code == 200
    de_uma = [x for x in await _alteracoes(db, "marcas", "U") if x.registro_id == c]
    assert len(de_uma) == 2
    antes = len(await _alteracoes(db, "marcas", "U"))

    # As marcadas: A e B inativam (uma alteração cada); de novo, nenhuma.
    assert (await client.post(f"{BASE}/inativar-varios", json={"ids": [a, b]})).json()[
        "inativados"
    ] == [a, b]
    novas = (await _alteracoes(db, "marcas", "U"))[antes:]
    assert sorted(x.registro_id for x in novas) == sorted([a, b])
    assert all(x.depois["ativo"] is False for x in novas)
    assert {x.ator_id for x in novas} == {eu.id}
    await client.post(f"{BASE}/inativar-varios", json={"ids": [a, b]})
    assert len(await _alteracoes(db, "marcas", "U")) == antes + 2, "a já inativa não grava nada"

    # Excluir: a marca e o que foi junto, como o DELETE de hoje (C pelo DELETE; A e B pelo lote).
    assert (await client.delete(f"{BASE}/{c}")).status_code == 204
    r = await client.post(f"{BASE}/excluir-varios", json={"ids": [a, b]})
    assert r.json()["excluidos"] == [a, b]
    apagadas = await _alteracoes(db, "marcas", "D")
    assert sorted(x.registro_id for x in apagadas) == sorted([a, b, c])
    assert {x.ator_id for x in apagadas} == {eu.id}
    for tabela in ("redes_sociais", "marca_emails", "marca_email_padroes"):
        assert all(x.ator_id == eu.id for x in await _alteracoes(db, tabela, "D")), tabela
    redes = await _alteracoes(db, "redes_sociais", "D")
    assert len(redes) == 2, "a rede da C (pelo DELETE) e a da A (pelo lote)"
    assert len(await _alteracoes(db, "marca_emails", "D")) == 1
    assert len(await _alteracoes(db, "marca_email_padroes", "D")) == 1


async def test_recusada_no_comeco_nao_atrapalha_as_seguintes(db, client, make_user, monkeypatch):
    """Pelo login de verdade (a pessoa lida na mesma sessão do lote): a 1ª marcada cai no meio
    (rollback); as seguintes saem e o Histórico de cada uma é da pessoa."""
    eu = await make_user(role=UserRole.ADMIN)
    _logar(client, eu)
    m = await _marcas(db)
    a, b, c = str(m["a"].id), str(m["b"].id), str(m["c"].id)
    original = rota_marcas._excluir_marca

    async def cai_na_a(session, marca):
        await original(session, marca)
        if str(marca.id) == a:
            raise RuntimeError("caiu no meio")

    monkeypatch.setattr(rota_marcas, "_excluir_marca", cai_na_a)
    r = await client.post(f"{BASE}/excluir-varios", json={"ids": [a, b, c]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [b, c]
    assert [x["id"] for x in r.json()["recusados"]] == [a]

    apagadas = await _alteracoes(db, "marcas", "D")
    assert sorted(x.registro_id for x in apagadas) == sorted([b, c])
    assert {x.ator_id for x in apagadas} == {eu.id}
