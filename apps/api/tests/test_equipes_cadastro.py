"""M-918 (Prévia 165 S1, 15/12/2026): /api/equipes, o servidor de Cadastros › Venda › Equipe.

Cobre a lista das telas, a tabela da aba, incluir, renomear e a lixeira (com o destino das contas,
das pessoas, das respostas prontas e dos avisos). Só dados FALSOS.
"""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text

from app.deps.auth import require_active_user
from app.historico import nomes as historico
from app.main import app
from app.models import (
    Alert,
    AlertType,
    AtendimentoModelo,
    AtendimentoModeloDesativado,
    Equipe,
    Integration,
    IntegrationPlatform,
    User,
    UserRole,
    UserStatus,
)
from app.models.financeiro_contas import FinanceiroAgente
from app.models.pricing import StoreInfo
from app.routers import equipes as rota
from app.services import equipes as svc

ROTA = "/api/equipes"
LOTE = f"{ROTA}/excluir-varios"


async def _admin(make_user, auth_as) -> UUID:
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u.id


async def _conta(db, dono: UUID, equipe: int | None, nome: str, plataforma="shopee", **k) -> UUID:
    loja = StoreInfo(
        user_id=dono,
        platform=plataforma,
        account_name=nome,
        sales_team=equipe,
        commercial_team=None if equipe is None or equipe > 103 else equipe - 100,
        **k,
    )
    db.add(loja)
    await db.commit()
    return loja.id


async def _pessoa(db, make_user, nome, codigos, **k) -> UUID:
    """A pessoa com as Equipes do bloco Contas (`sales_teams`): a Equipe única saiu na M-977."""
    u = await make_user(**k)
    u.name, u.sales_teams = nome, codigos
    await db.commit()
    return u.id


async def _equipes_de(db, pessoa: UUID) -> list[int] | None:
    return await db.scalar(select(User.sales_teams).where(User.id == pessoa))


async def _incluir(client, nome: str) -> dict:
    r = await client.post(ROTA, json={"nome": nome})
    assert r.status_code == 201, r.text
    return r.json()


async def _janela(client, *ids: int) -> dict[str, dict]:
    r = await client.post(LOTE, json={"ids": list(ids), "so_conferir": True})
    assert r.status_code == 200, r.text
    return r.json()["detalhes"]


async def _excluir(client, *ids: int, para: int | None = None, vistos: dict | None = None):
    """Como a tela: a janela confere antes e manda o que mostrou."""
    if vistos is None:
        vistos = {i: d["texto"] for i, d in (await _janela(client, *ids)).items()}
    corpo = {
        "ids": list(ids),
        "confirmados": list(vistos),
        "vistos": vistos,
        "transferir_para": para,
    }
    return await client.post(LOTE, json=corpo)


async def _motivo(client, *ids: int, **k) -> str:
    r = await _excluir(client, *ids, **k)
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == []
    assert "mensagem" not in r.json()
    return r.json()["recusados"][0]["motivo"]


async def _cadastradas(db) -> list[int]:
    return list((await db.scalars(select(Equipe.id).order_by(Equipe.id))).all())


# --------------------------------------------------------------------- a lista


async def test_lista_em_a_z_para_quem_esta_ativo(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    for nome in ("Norte", "Equipe 10", "Ação"):
        await _incluir(client, nome)
    auth_as(await make_user())
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    assert [e["nome"] for e in r.json()] == [
        "Ação",
        "Equipe 1",
        "Equipe 2",
        "Equipe 3",
        "Equipe 10",
        "Norte",
    ]
    assert r.json()[1] == {"id": 101, "numero": 1, "nome": "Equipe 1"}
    auth_as(await make_user(status=UserStatus.PENDING))
    app.dependency_overrides.pop(require_active_user)  # a trava de verdade
    assert (await client.get(ROTA)).status_code == 403


async def test_so_o_administrador_ve_a_tabela_e_escreve(client, db, make_user, auth_as):
    tudo = {"cadastro_produtos": {"view": True, "edit": True, "delete": True}}
    auth_as(await make_user(permissions=tudo))
    respostas = [
        await client.get(f"{ROTA}/cadastro"),
        await client.post(ROTA, json={"nome": "Norte"}),
        await client.patch(f"{ROTA}/101", json={"nome": "Norte"}),
        await client.post(LOTE, json={"ids": [103]}),
        await client.post(LOTE, json={"ids": [103], "so_conferir": True}),
    ]
    assert [r.status_code for r in respostas] == [403] * 5
    assert await _cadastradas(db) == [101, 102, 103]


async def test_a_tabela_traz_contas_ativas_e_pessoas(client, db, make_user, auth_as):
    adm = await _admin(make_user, auth_as)
    await _conta(db, adm, 102, "conta 10")
    await _conta(db, adm, 102, "Conta 2", plataforma="ml")
    await _conta(db, adm, 102, "conta 2", plataforma="mercadolivre")
    await _conta(db, adm, 102, "arquivada", archived_at=func.now())
    await _conta(db, adm, None, "sem equipe")
    await _pessoa(db, make_user, "Zeca Falso", [102])
    # M-977: a das várias equipes aparece em cada uma; a da Equipe única de antes, em nenhuma.
    await _pessoa(db, make_user, "Ágata Falsa", [101, 102])
    await _pessoa(db, make_user, "Só a Única", None)
    await _pessoa(db, make_user, None, [102], email="sem-nome@example.com")
    await _pessoa(db, make_user, "Suspenso Falso", [102], status=UserStatus.SUSPENDED)
    await _pessoa(db, make_user, "Outro Adm", [102], role=UserRole.ADMIN)
    r = await client.get(f"{ROTA}/cadastro")
    assert r.status_code == 200, r.text
    um, dois, tres = r.json()
    assert (um["contas"], um["usuarios"]) == ([], ["Ágata Falsa"])
    assert (tres["id"], tres["contas"], tres["usuarios"]) == (103, [], [])
    assert (dois["id"], dois["numero"], dois["nome"]) == (102, 2, "Equipe 2")
    assert dois["contas"] == [
        {"conta": "Conta 2", "plataforma": "ML"},
        {"conta": "conta 2", "plataforma": "ML"},
        {"conta": "conta 10", "plataforma": "Shopee"},
    ]
    assert dois["usuarios"] == ["Ágata Falsa", "Zeca Falso", "—"]


# ----------------------------------------------------------- incluir e renomear


async def test_incluir_da_o_numero_seguinte(client, db, make_user, auth_as):
    adm = await _admin(make_user, auth_as)
    nova = await _incluir(client, "  Vendas   Norte ")
    assert nova == {"id": 104, "numero": 4, "nome": "Vendas Norte"}
    assert (await db.scalar(select(Equipe.criado_por).where(Equipe.id == 104))) == adm
    # A lista deste processo já vale para quem converte e mostra o nome.
    assert svc.equipe_de_vendas(4) == 104 and svc.NOMES_EQUIPES[104] == "Vendas Norte"


async def test_incluir_pula_codigo_que_alguem_ja_usa(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    assert (await _incluir(client, "A"))["id"] == 104
    # Só na pessoa: na conta o banco recusa código que não é equipe (M-921).
    await _pessoa(db, make_user, "Solta Falsa", [105, 201])
    await _pessoa(db, make_user, "Outra Falsa", [106])
    assert (await _incluir(client, "B"))["id"] == 107
    # O número de uma excluída não volta.
    assert (await _excluir(client, 107)).json()["excluidos"] == ["107"]
    assert (await _incluir(client, "C"))["id"] == 108


@pytest.mark.parametrize("nome", [None, "", "   ", "x" * 121])
async def test_nome_vazio_ou_longo(client, db, make_user, auth_as, nome):
    await _admin(make_user, auth_as)
    assert (await client.post(ROTA, json={"nome": nome})).status_code == 422
    assert (await client.patch(f"{ROTA}/101", json={"nome": nome})).status_code == 422
    assert await _cadastradas(db) == [101, 102, 103]


async def test_nome_repetido(client, db, make_user, auth_as, monkeypatch):
    await _admin(make_user, auth_as)
    await _incluir(client, "Ação")
    for nome in ("AÇÃO", "acao", " ação "):
        r = await client.post(ROTA, json={"nome": nome})
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["mensagem"] == "Já existe a equipe Ação."
        assert (await client.patch(f"{ROTA}/101", json={"nome": nome})).status_code == 409

    await _incluir(client, "Norte")

    # Duas pessoas ao mesmo tempo: a conferência passou e o índice do banco recusa.
    async def _passa(_session, bruto, menos=None):
        return bruto

    monkeypatch.setattr(rota, "_conferir_nome", _passa)
    r = await client.post(ROTA, json={"nome": "NORTE"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "equipe_ja_existe"
    r = await client.patch(f"{ROTA}/101", json={"nome": "NORTE"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "equipe_ja_existe"
    assert svc.NOMES_EQUIPES[101] == "Equipe 1"


async def _linha(client, codigo: int) -> dict:
    r = await client.get(f"{ROTA}/cadastro")
    assert r.status_code == 200, r.text
    return next(e for e in r.json() if e["id"] == codigo)


async def _agente(db, nome: str, papel: str = "fornecedor") -> str:
    a = FinanceiroAgente(papel=papel, nome=nome)
    db.add(a)
    await db.commit()
    return str(a.id)


async def _versao(db, codigo: int) -> str:
    """Muda a cada UPDATE da linha: igual = nada foi gravado."""
    return await db.scalar(text("SELECT xmin::text FROM equipes WHERE id = :i"), {"i": codigo})


async def test_o_fornecedor_da_equipe(client, db, make_user, auth_as):
    """M-946: opcional, de Cadastros › Financeiro › Fornecedor, no incluir e no editar."""
    await _admin(make_user, auth_as)
    um, dois = await _agente(db, "Fornecedor Um"), await _agente(db, "Fornecedor Dois")
    assert (await _linha(client, 101))["fornecedor"] is None
    r = await client.post(ROTA, json={"nome": "Norte", "fornecedor_id": um})
    assert r.status_code == 201 and r.json() == {"id": 104, "numero": 4, "nome": "Norte"}
    assert (await _linha(client, 104))["fornecedor"] == {"id": um, "nome": "Fornecedor Um"}
    # A lista das outras telas continua só com código, número e nome.
    assert {"id": 104, "numero": 4, "nome": "Norte"} in (await client.get(ROTA)).json()

    rota = f"{ROTA}/104"
    r = await client.patch(rota, json={"fornecedor_id": dois})
    assert r.status_code == 200 and r.json()["nome"] == "Norte"
    assert (await _linha(client, 104))["fornecedor"]["nome"] == "Fornecedor Dois"
    # Ausente não mexe (nem o nome, nem o fornecedor); o mesmo valor não grava.
    assert (await client.patch(rota, json={"nome": "Sul"})).status_code == 200
    antes = await _versao(db, 104)
    for corpo in ({}, {"fornecedor_id": dois}, {"nome": "Sul", "fornecedor_id": dois}):
        assert (await client.patch(rota, json=corpo)).json()["nome"] == "Sul"
    assert await _versao(db, 104) == antes
    linha = await _linha(client, 104)
    assert (linha["nome"], linha["fornecedor"]["id"]) == ("Sul", dois)
    # null tira.
    assert (await client.patch(rota, json={"fornecedor_id": None})).status_code == 200
    assert (await _linha(client, 104))["fornecedor"] is None


async def test_fornecedor_que_nao_e_do_cadastro_e_recusado(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    # M-1099 (18/12/2026): o Cliente virou Parceiro (vale; test_financeiro_parceiros_m1099.py); o
    # que não existe é recusado.
    for errado in (str(uuid4()),):
        for r in (
            await client.post(ROTA, json={"nome": "Norte", "fornecedor_id": errado}),
            # O nome bom, que veio junto, também não grava.
            await client.patch(f"{ROTA}/101", json={"nome": "Outro", "fornecedor_id": errado}),
        ):
            assert r.status_code == 422, r.text
            assert r.json()["detail"] == {
                "code": "fornecedor_invalido",
                "mensagem": "Escolha um parceiro de Cadastros › Financeiro › Parceiro.",
            }
    assert (await client.patch(f"{ROTA}/101", json={"fornecedor_id": "abc"})).status_code == 422
    assert await _cadastradas(db) == [101, 102, 103]
    linha = await _linha(client, 101)
    assert (linha["nome"], linha["fornecedor"]) == ("Equipe 1", None)


async def test_excluir_nao_passa_o_fornecedor_nem_a_comissao_ao_destino(
    client, db, make_user, auth_as
):
    adm = await _admin(make_user, auth_as)
    um = await _agente(db, "Fornecedor Um")
    await client.patch(f"{ROTA}/103", json={"fornecedor_id": um, "comissao": 1})
    await _conta(db, adm, 103, "um")
    assert (await _excluir(client, 103, para=102)).json()["excluidos"] == ["103"]
    linha = await _linha(client, 102)
    assert (linha["fornecedor"], linha["comissao"]) == (None, None)
    # Sem equipe nenhuma com ele, o fornecedor volta a poder sair do cadastro.
    r = await client.delete(f"/api/financeiro/agentes/fornecedor/{um}")
    assert r.status_code == 204, r.text


@pytest.mark.parametrize(
    ("valor", "fica"),
    [
        (0, 0),
        (-0.0, 0),
        (0.4, 0.4),
        ("0,40", 0.4),
        (" 0.4 ", 0.4),
        (1, 1),
        (100, 100),
        (None, None),
    ],
)
async def test_a_comissao_da_equipe(client, db, make_user, auth_as, valor, fica):
    """M-947: em % (0,4 = 0,40%), opcional, no incluir e no editar."""
    await _admin(make_user, auth_as)
    assert (await _linha(client, 101))["comissao"] is None
    r = await client.post(ROTA, json={"nome": "Norte", "comissao": valor})
    assert r.status_code == 201 and r.json() == {"id": 104, "numero": 4, "nome": "Norte"}
    assert (await _linha(client, 104))["comissao"] == fica
    assert (await client.patch(f"{ROTA}/101", json={"comissao": valor})).status_code == 200
    linha = await _linha(client, 101)
    assert (linha["nome"], linha["comissao"]) == ("Equipe 1", fica)
    # A lista das outras telas não leva a comissão.
    assert all(set(e) == {"id", "numero", "nome"} for e in (await client.get(ROTA)).json())


async def test_editar_a_comissao_so_mexe_no_que_veio(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    rota = f"{ROTA}/102"
    assert (await client.patch(rota, json={"comissao": 0.4})).status_code == 200
    antes = await _versao(db, 102)
    for corpo in ({}, {"comissao": 0.4}, {"comissao": "0,40"}, {"nome": "Equipe 2"}):
        assert (await client.patch(rota, json=corpo)).status_code == 200
    assert await _versao(db, 102) == antes
    assert (await client.patch(rota, json={"nome": "Norte"})).status_code == 200
    assert (await _linha(client, 102))["comissao"] == 0.4
    assert (await client.patch(rota, json={"comissao": 1})).status_code == 200
    linha = await _linha(client, 102)
    assert (linha["nome"], linha["comissao"]) == ("Norte", 1)
    assert (await client.patch(rota, json={"comissao": None})).status_code == 200
    assert (await _linha(client, 102))["comissao"] is None


@pytest.mark.parametrize(
    "valor",
    [
        -1,
        -0.01,
        100.01,
        101,
        0.401,
        "0,401",
        1e30,
        10**40,
        "abc",
        "",
        "-1",
        "0,40%",
        True,
        False,
        [],
    ],
)
async def test_comissao_invalida_nao_grava_nada(client, db, make_user, auth_as, valor):
    await _admin(make_user, auth_as)
    assert (await client.patch(f"{ROTA}/101", json={"comissao": 0.4})).status_code == 200
    for r in (
        await client.post(ROTA, json={"nome": "Norte", "comissao": valor}),
        await client.patch(f"{ROTA}/101", json={"nome": "Outro", "comissao": valor}),
    ):
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == {
            "code": "comissao_invalida",
            "mensagem": "Comissão inválida: use de 0 a 100, com até 2 casas.",
        }
    assert await _cadastradas(db) == [101, 102, 103]
    linha = await _linha(client, 101)
    assert (linha["nome"], linha["comissao"]) == ("Equipe 1", 0.4)


async def test_comissao_nan_e_infinito(client, make_user, auth_as):
    """O leitor de JSON do Python aceita NaN e Infinity."""
    await _admin(make_user, auth_as)
    for valor in ("NaN", "Infinity", "-Infinity"):
        r = await client.patch(
            f"{ROTA}/101",
            content=f'{{"comissao": {valor}}}',
            headers={"content-type": "application/json"},
        )
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["code"] == "comissao_invalida"


async def test_renomear_muda_so_o_nome(client, db, make_user, auth_as):
    adm = await _admin(make_user, auth_as)
    loja = await _conta(db, adm, 102, "bravo")
    r = await client.patch(f"{ROTA}/102", json={"nome": "Norte"})
    assert r.status_code == 200 and r.json() == {"id": 102, "numero": 2, "nome": "Norte"}
    assert svc.NOMES_EQUIPES[102] == "Norte"
    assert (await db.scalar(select(StoreInfo.sales_team).where(StoreInfo.id == loja))) == 102
    # O mesmo nome com outra maiúscula é dela mesma.
    assert (await client.patch(f"{ROTA}/102", json={"nome": "NORTE"})).status_code == 200
    for fora in (999, 0, -1, 10**12):
        assert (await client.patch(f"{ROTA}/{fora}", json={"nome": "X"})).status_code == 404


# -------------------------------------------------------------------- a lixeira


async def test_sem_uso_sai_e_a_ultima_fica(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    assert await _janela(client, 102, 103) == {
        str(i): {"texto": "sem uso", "em_uso": False, "contas": 0, "usuarios": 0, "respostas": 0}
        for i in (102, 103)
    }
    assert await _cadastradas(db) == [101, 102, 103]
    r = await _excluir(client, 101, 102, 103, 999)
    assert r.json()["excluidos"] == ["101", "102"]
    ultima, fora = r.json()["recusados"]
    assert (ultima["nome"], "última equipe" in ultima["motivo"]) == ("Equipe 3", True)
    assert "não encontrada" in fora["motivo"]
    assert await _cadastradas(db) == [103]
    assert sorted(svc.NOMES_EQUIPES) == [103]


async def test_em_uso_so_sai_com_destino_e_com_o_uso_que_a_janela_mostrou(
    client, db, make_user, auth_as
):
    adm = await _admin(make_user, auth_as)
    await _conta(db, adm, 103, "um")
    assert await _motivo(client, 103) == "em uso: 1 conta"
    # A janela não mostrou o uso desta.
    assert "Confira o uso" in await _motivo(client, 103, para=102, vistos={})
    # O uso mudou entre a janela e o Excluir.
    vistos = {i: d["texto"] for i, d in (await _janela(client, 103)).items()}
    await _conta(db, adm, 103, "dois")
    motivo = await _motivo(client, 103, para=102, vistos=vistos)
    assert motivo.startswith("O uso mudou desde a conferência (agora: 2 contas)")
    assert await _cadastradas(db) == [101, 102, 103]
    assert (
        await db.scalar(select(func.count(StoreInfo.id)).where(StoreInfo.sales_team == 103))
    ) == 2


async def test_destino_marcado_ou_inexistente_para_tudo(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    for para, codigo in ((103, "destino_marcado"), (999, "destino_inexistente")):
        r = await client.post(LOTE, json={"ids": [102, 103], "transferir_para": para})
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["code"] == codigo
    for para in (0, -1, 10**12):
        r = await client.post(LOTE, json={"ids": [102], "transferir_para": para})
        assert r.status_code == 422
    assert await _cadastradas(db) == [101, 102, 103]


async def test_tudo_da_equipe_vai_para_o_destino(client, db, make_user, auth_as):
    adm = await _admin(make_user, auth_as)
    ativa = await _conta(db, adm, 101, "ativa")
    velha = await _conta(db, adm, 101, "velha", archived_at=func.now())
    outra = await _conta(db, adm, 103, "da tres")
    solta = await _pessoa(db, make_user, "Ana Falsa", [101, 201])
    dupla = await _pessoa(db, make_user, "Beto Falso", [101, 102])
    so_ve = await _pessoa(db, make_user, "Caio Falso", [101, 103])
    suspenso = await _pessoa(db, make_user, "Davi Falso", [101], status=UserStatus.SUSPENDED)
    chefe = await _pessoa(db, make_user, "Eva Falsa", [101], role=UserRole.ADMIN)
    integracao = Integration(
        user_id=adm, platform=IntegrationPlatform.SHOPEE, name="ativa", credentials=b"x"
    )
    padrao = AtendimentoModelo(titulo="Geral", texto="a")
    da_um = AtendimentoModelo(titulo="Da 1", texto="b", equipe=101)
    db.add_all([integracao, padrao, da_um])
    await db.flush()
    db.add_all(
        AtendimentoModeloDesativado(modelo_id=padrao.id, equipe=codigo) for codigo in (101, 102)
    )
    comum = {"type": AlertType.LOW_STOCK, "title": "t", "escopo": "equipe", "equipe": 101}
    sem_loja = Alert(**comum)
    com_loja = Alert(**comum, integration_id=integracao.id)
    db.add_all([sem_loja, com_loja])
    await db.commit()
    avisos, resposta = (sem_loja.id, com_loja.id), da_um.id

    janela = (await _janela(client, 101))["101"]
    assert janela == {
        "texto": "2 contas · 3 usuários · 1 resposta pronta",
        "em_uso": True,
        "contas": 2,
        "usuarios": 3,
        "respostas": 1,
    }
    r = await _excluir(client, 101, para=102)
    assert r.status_code == 200, r.text
    assert (r.json()["excluidos"], r.json()["recusados"]) == (["101"], [])
    assert r.json()["mensagem"] == ("2 contas, 3 usuários e 1 resposta pronta foram para Equipe 2.")

    db.expire_all()
    contas = select(StoreInfo.id, StoreInfo.sales_team, StoreInfo.commercial_team)
    assert {i: (s, c) for i, s, c in (await db.execute(contas)).all()} == {
        ativa: (102, 2),
        velha: (102, 2),
        outra: (103, 3),
    }
    assert await _equipes_de(db, solta) == [102, 201]
    assert await _equipes_de(db, dupla) == [102]
    assert await _equipes_de(db, so_ve) == [102, 103]
    assert await _equipes_de(db, suspenso) == [102]
    assert await _equipes_de(db, chefe) is None
    assert (
        await db.scalar(select(AtendimentoModelo.equipe).where(AtendimentoModelo.id == resposta))
    ) == 102
    assert list(await db.scalars(select(AtendimentoModeloDesativado.equipe))) == [102]
    assert [await db.scalar(select(Alert.equipe).where(Alert.id == aviso)) for aviso in avisos] == [
        102,
        101,
    ]
    assert await _cadastradas(db) == [102, 103]
    assert svc.numero_da_equipe(101) is None


async def test_duas_de_uma_vez_somam_na_mensagem(client, db, make_user, auth_as):
    adm = await _admin(make_user, auth_as)
    await _conta(db, adm, 101, "um")
    await _conta(db, adm, 102, "dois")
    nova = (await _incluir(client, "Vazia"))["id"]
    r = await _excluir(client, 101, 102, nova, para=103)
    assert r.json()["excluidos"] == ["101", "102", str(nova)]
    assert r.json()["mensagem"] == "2 contas foram para Equipe 3."
    assert await _cadastradas(db) == [103]


async def test_uma_conta_so_foi(client, db, make_user, auth_as):
    adm = await _admin(make_user, auth_as)
    await _conta(db, adm, 101, "um")
    assert (await _excluir(client, 101, para=103)).json()["mensagem"] == (
        "1 conta foi para Equipe 3."
    )


async def test_sem_destino_ninguem_passa_a_ver_todas_as_contas(client, db, make_user, auth_as):
    """Só administrador e suspenso (que não contam como uso) chegam ao fim sem destino. A lista de
    equipes vazia abre TODAS as contas: o suspenso só com esta equipe guarda o código antigo, que
    não abre nenhuma."""
    await _admin(make_user, auth_as)
    chefe = await _pessoa(db, make_user, "Eva Falsa", [103], role=UserRole.ADMIN)
    so_esta = await _pessoa(db, make_user, "Davi", [103], status=UserStatus.SUSPENDED)
    com_outra = await _pessoa(db, make_user, "Gil", [102, 103], status=UserStatus.SUSPENDED)
    assert (await _janela(client, 103))["103"]["texto"] == "sem uso"
    assert (await _excluir(client, 103)).json()["excluidos"] == ["103"]
    db.expire_all()
    assert await _equipes_de(db, chefe) is None
    assert await _equipes_de(db, so_esta) == [103]
    assert await _equipes_de(db, com_outra) == [102]


async def test_destino_que_o_banco_ainda_nao_aceita(client, db, make_user, auth_as):
    """Até a M-921 (E2) o CHECK da Equipe só aceita 1, 2 e 3: recusa inteiro, nada passa."""
    adm = await _admin(make_user, auth_as)
    trava = (
        "SELECT count(*) FROM pg_constraint WHERE conname = 'ck_store_info_commercial_team_valid'"
        " AND connamespace = current_schema()::regnamespace"
    )
    tem_trava = bool(await db.scalar(text(trava)))
    loja = await _conta(db, adm, 103, "um")
    pessoa = await _pessoa(db, make_user, "Ana Falsa", [103])
    nova = (await _incluir(client, "Norte"))["id"]
    r = await _excluir(client, 103, para=nova)
    db.expire_all()
    onde = await db.scalar(select(StoreInfo.sales_team).where(StoreInfo.id == loja))
    if tem_trava:
        assert r.json()["excluidos"] == []
        assert r.json()["recusados"][0]["motivo"] == (
            "A equipe Norte ainda não pode receber contas."
        )
        assert (onde, await _equipes_de(db, pessoa)) == (103, [103])
        assert 103 in await _cadastradas(db)
    else:
        assert r.json()["mensagem"] == "1 conta e 1 usuário foram para Norte."
        assert (onde, await _equipes_de(db, pessoa)) == (104, [104])


def test_o_historico_tem_o_nome_da_tela_da_tabela_e_das_acoes():
    assert historico.tela_da_pagina("/cadastros/venda-equipe") == "Cadastros › Venda › Equipe"
    assert historico.TABELAS["equipes"] == "Equipe (Cadastros › Venda › Equipe)"
    assert {
        ("POST", "/api/equipes"),
        ("PATCH", "/api/equipes/{equipe_id}"),
        ("POST", "/api/equipes/excluir-varios"),
    } <= historico.ACOES.keys()
