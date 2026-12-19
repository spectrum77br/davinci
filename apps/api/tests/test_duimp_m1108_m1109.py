"""M-1108 + M-1109 (Financeiro passo 3, 18/12/2026): o pagamento da DUIMP lança as parcelas em
Contas › Pagar, no nome do parceiro escolhido na janela (nada vai para fora: o Bling saiu daqui).

Cobre:
1. sem `parceiro_id` = 422 e nada gravado; o parceiro que não existe = recusa da porta; o valor
   com 3 casas = 422 e nada gravado (o total gravado no lote é sempre o das contas);
2. o exemplo do texto: mala04, 30.000 em 3 mensais → mala04/1..3, no nome do parceiro escolhido
   (não o sugerido), Empresa compradora, a categoria da linha DUIMP, o centro do lote, a observação
   "DUIMP <nº> · lote <nome>", a emissão de hoje, o Mês de referência, a origem 'duimp' + o lote, o
   `di_pagamento` (status ok, destino contas, ids) e a Origem "DUIMP · mala04" na Contas › Pagar;
3. o 2º clique recusado (pelo status e pela conta que já existe); o lote com "erro" de antes lança;
4. sem compradora grava a empresa vazia; o parceiro inativo lança; semanal; uma parcela só;
5. nada vai para fora (o Bling dublê nunca é chamado);
6. a prévia da janela (GET): o parceiro sugerido, empresa, categoria, centro, nº e origem; só lê;
7. as permissões (ver / editar Compras) e a IA do Gerente (lê; lança só com o aviso, "financeiro");
8. a frase do Histórico.
Só dados FALSOS; nada sai do DaVinci.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from decimal import Decimal
from urllib.parse import quote
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import nomes
from app.models import Company, GerenteAgente, ImportLote, UserRole
from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import (
    FinanceiroAgente,
    FinanceiroCategoria,
    FinanceiroCategoriaGrupo,
    FinanceiroConta,
)
from app.models.financeiro_juncoes import FinanceiroJuncao
from app.services import financeiro_lancar, gerente_api, gerente_regras, gerente_rotas
from tests import financeiro_categoria_apoio as cat_apoio

pytestmark = pytest.mark.asyncio

API = "/api/importacao"
HOJE = date(2026, 12, 18)
PREFIXO = "m1108 "
SENHA = "d" * 64
POST = "POST /api/importacao/lotes/{lote_id}/di-pagamento"


async def _limpar(db: AsyncSession) -> None:
    await db.execute(delete(FinanceiroJuncao))
    await db.execute(delete(FinanceiroConta))
    teste = FinanceiroCategoria.nome.startswith(PREFIXO)
    await db.execute(
        delete(FinanceiroCategoria).where(teste, FinanceiroCategoria.grupo_id.is_not(None))
    )
    await db.execute(delete(FinanceiroCategoria).where(teste))
    await db.execute(
        delete(FinanceiroCategoriaGrupo).where(FinanceiroCategoriaGrupo.nome.startswith(PREFIXO))
    )
    await db.commit()


@pytest.fixture(autouse=True)
def _hoje_e_sem_bling(monkeypatch):
    """Hoje = 18/12/2026; e o Bling, se alguém o chamasse, estoura o teste."""
    import app.services.nf_emissao_gerar as gerar

    monkeypatch.setattr(financeiro_lancar, "hoje", lambda: HOJE)

    async def _nunca(_session):
        raise AssertionError("a DUIMP não fala mais com o Bling")

    monkeypatch.setattr(gerar, "_bling_client_opt", _nunca)


@pytest_asyncio.fixture(autouse=True)
async def _limpa(db: AsyncSession):
    await _limpar(db)
    yield
    await db.rollback()
    await _limpar(db)


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user) -> dict:
    """A empresa compradora, a categoria Compras › IMPORTADO, o centro Mala, o parceiro sugerido
    (o da linha DUIMP), o escolhido, um inativo e o lote mala04 com o nº da DUIMP."""
    empresa = Company(razao_social="EMPRESA FALSA M1108 LTDA", apelido=f"m1108-{uuid4().hex[:4]}")
    # M-1115: o grupo Compras é o cadastro do Grupo (antes, uma categoria).
    grupo = FinanceiroCategoriaGrupo(nome=f"{PREFIXO}Compras")
    db.add_all([empresa, grupo])
    await db.flush()
    importado = FinanceiroCategoria(
        nome=f"{PREFIXO}IMPORTADO", tipo_id=await cat_apoio.tipo_id(db), grupo_id=grupo.id
    )
    centro = CentroCusto(nome="Mala")
    sugerido = FinanceiroAgente(nome="parceiro sugerido")
    escolhido = FinanceiroAgente(nome="parceiro escolhido")
    inativo = FinanceiroAgente(nome="parceiro inativo", ativo=False)
    db.add_all([importado, centro, sugerido, escolhido, inativo])
    await db.flush()
    db.add(
        FinanceiroJuncao(
            chave="duimp",
            nome="DUIMP",
            regra={},
            empresa_origem="lote",
            categoria_id=importado.id,
            parceiro_id=sugerido.id,
        )
    )
    lote = ImportLote(
        nome="mala04",
        categoria="mala",
        abertura=date(2026, 11, 2),
        di_numero=" 26/0000001-0 ",
        company_id=empresa.id,
    )
    db.add(lote)
    admin = await make_user(role=UserRole.ADMIN)
    compras = await make_user(
        permissions={"importacao": {"view": True, "edit": True, "delete": False}}
    )
    so_ve = await make_user(permissions={"importacao": {"view": True}})
    vendedor = await make_user()
    await db.commit()
    return {
        "empresa": empresa.id,
        "apelido": empresa.apelido,
        "grupo_nome": grupo.nome,
        "importado": importado.id,
        "importado_nome": importado.nome,
        "centro": centro.id,
        "sugerido": sugerido.id,
        "escolhido": escolhido.id,
        "inativo": inativo.id,
        "lote": lote.id,
        "admin": admin,
        "compras": compras,
        "so_ve": so_ve,
        "vendedor": vendedor,
    }


def _corpo(parceiro, valor="30000", parcelas=3, periodo="mensal", primeiro="2027-01-10"):
    corpo = {
        "valor_total": valor,
        "parcelas": parcelas,
        "periodo": periodo,
        "primeiro_vencimento": primeiro,
    }
    if parceiro is not None:
        corpo["parceiro_id"] = str(parceiro)
    return corpo


def _url(lote) -> str:
    return f"{API}/lotes/{lote}/di-pagamento"


async def _contas(db: AsyncSession) -> list[FinanceiroConta]:
    q = (
        select(FinanceiroConta)
        .order_by(FinanceiroConta.vencimento, FinanceiroConta.parcela_numero)
        .execution_options(populate_existing=True)
    )
    return list((await db.scalars(q)).all())


async def _lote(db: AsyncSession, id_) -> ImportLote:
    return await db.get(ImportLote, id_, populate_existing=True)


# ============================================================== 1. o parceiro


async def test_sem_parceiro_e_parceiro_que_nao_existe_nao_gravam(client, db, auth_as, cena):
    auth_as(cena["compras"])
    r = await client.post(_url(cena["lote"]), json=_corpo(None))
    assert r.status_code == 422, r.text
    assert any(e["loc"][-1] == "parceiro_id" for e in r.json()["detail"])
    r = await client.post(_url(cena["lote"]), json=_corpo(uuid4()))
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "agente_invalido")
    assert r.json()["detail"]["message"]
    assert await _contas(db) == []
    assert (await _lote(db, cena["lote"])).di_pagamento is None


# ============================================================== 2. o exemplo do texto


async def test_mala04_em_3_mensais_no_nome_do_escolhido(client, db, auth_as, cena):
    auth_as(cena["compras"])
    r = await client.post(_url(cena["lote"]), json=_corpo(cena["escolhido"]))
    assert r.status_code == 200, r.text
    contas = await _contas(db)
    assert [
        (
            c.tipo,
            c.agente_id,
            c.numero_documento,
            c.valor,
            c.vencimento,
            c.parcela_tipo,
            c.parcela_numero,
            c.parcela_total,
        )
        for c in contas
    ] == [
        (
            "pagar",
            cena["escolhido"],
            f"mala04/{n}",
            Decimal("10000.00"),
            date(2027, n, 10),
            "parcelamento",
            n,
            3,
        )
        for n in (1, 2, 3)
    ]
    assert all(
        (
            c.company_id,
            c.categoria_id,
            c.centro_custo_id,
            c.observacao,
            c.emissao,
            c.competencia,
            c.origem,
            c.origem_id,
            c.created_by,
        )
        == (
            cena["empresa"],
            cena["importado"],
            cena["centro"],
            "DUIMP 26/0000001-0 · lote mala04",
            HOJE,
            date(2026, 12, 1),
            "duimp",
            cena["lote"],
            cena["compras"].id,
        )
        for c in contas
    )
    assert len({c.grupo_id for c in contas}) == 1 and contas[0].grupo_id is not None
    pagamento = (await _lote(db, cena["lote"])).di_pagamento
    assert {k: v for k, v in pagamento.items() if k != "lancado_em"} == {
        "status": "ok",
        "valor_total": "30000",
        "parcelas": 3,
        "periodo": "mensal",
        "primeiro_vencimento": "2027-01-10",
        "destino": "contas",
        "conta_ids": [str(c.id) for c in contas],
    }
    assert datetime.fromisoformat(pagamento["lancado_em"]).tzinfo is not None
    assert "bling_ids" not in pagamento
    # A resposta é o lote, com o pagamento.
    assert r.json()["di_pagamento"]["status"] == "ok"

    # Na Contas › Pagar: as três, com a Origem "DUIMP · mala04".
    auth_as(cena["admin"])
    lista = (await client.get("/api/financeiro/contas/pagar")).json()
    assert sorted((c["numero_documento"], c["origem_rotulo"]) for c in lista) == [
        (f"mala04/{n}", "DUIMP · mala04") for n in (1, 2, 3)
    ]


async def test_os_centavos_vao_na_ultima_e_o_mes_sem_o_dia(client, db, auth_as, cena):
    auth_as(cena["compras"])
    # 3 casas (a IA do Gerente pela API, por exemplo; em texto ou em número): recusa sem gravar
    # nada — senão o lote guardaria um total e as contas somariam outro.
    for valor in ("1000.005", 1000.005, "0.004"):
        r = await client.post(_url(cena["lote"]), json=_corpo(cena["escolhido"], valor=valor))
        assert r.status_code == 422, r.text
        assert any(e["loc"][-1] == "valor_total" for e in r.json()["detail"]), r.text
    assert await _contas(db) == []
    assert (await _lote(db, cena["lote"])).di_pagamento is None

    r = await client.post(
        _url(cena["lote"]),
        json=_corpo(cena["escolhido"], valor="1000.01", primeiro="2027-01-31"),
    )
    assert r.status_code == 200, r.text
    contas = await _contas(db)
    assert [(c.vencimento, c.valor) for c in contas] == [
        (date(2027, 1, 31), Decimal("333.33")),
        (date(2027, 2, 28), Decimal("333.33")),
        (date(2027, 3, 31), Decimal("333.35")),
    ]
    # O total gravado no lote é o mesmo das contas.
    total = Decimal((await _lote(db, cena["lote"])).di_pagamento["valor_total"])
    assert total == sum(c.valor for c in contas) == Decimal("1000.01")


# ============================================================== 3. não lança duas vezes


async def test_o_segundo_clique_e_recusado(client, db, auth_as, cena):
    auth_as(cena["compras"])
    assert (
        await client.post(_url(cena["lote"]), json=_corpo(cena["escolhido"]))
    ).status_code == 200
    r = await client.post(_url(cena["lote"]), json=_corpo(cena["escolhido"], parcelas=1))
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "di_pagamento_ja_lancado")
    assert len(await _contas(db)) == 3
    # Sem o status "ok" (alguém mexeu no lote), a conta que existe segura do mesmo jeito.
    await db.execute(
        update(ImportLote).where(ImportLote.id == cena["lote"]).values(di_pagamento=None)
    )
    await db.commit()
    r = await client.post(_url(cena["lote"]), json=_corpo(cena["escolhido"], parcelas=1))
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "di_pagamento_ja_lancado")
    assert len(await _contas(db)) == 3


async def test_o_lote_com_erro_do_bling_de_antes_lanca(client, db, auth_as, cena):
    await db.execute(
        update(ImportLote)
        .where(ImportLote.id == cena["lote"])
        .values(di_pagamento={"status": "erro", "bling_ids": [1], "erro": "caiu"})
    )
    await db.commit()
    auth_as(cena["compras"])
    r = await client.post(_url(cena["lote"]), json=_corpo(cena["escolhido"], parcelas=1))
    assert r.status_code == 200, r.text
    assert (await _lote(db, cena["lote"])).di_pagamento["status"] == "ok"
    assert len(await _contas(db)) == 1


# ============================================================== 4. os casos do texto


async def test_sem_compradora_inativo_semanal_e_uma_so(client, db, auth_as, cena):
    await db.execute(
        update(ImportLote).where(ImportLote.id == cena["lote"]).values(company_id=None)
    )
    outro = ImportLote(nome="EL06", categoria="eletro", abertura=date(2026, 11, 2), di_numero="X1")
    db.add(outro)
    await db.commit()
    auth_as(cena["compras"])
    # Sem compradora, parceiro inativo e semanal: lança, com a empresa vazia.
    r = await client.post(
        _url(cena["lote"]),
        json=_corpo(cena["inativo"], valor="200", parcelas=2, periodo="semanal"),
    )
    assert r.status_code == 200, r.text
    contas = await _contas(db)
    assert [
        (c.agente_id, c.company_id, c.vencimento, c.valor, c.parcela_tipo, c.numero_documento)
        for c in contas
    ] == [
        (cena["inativo"], None, date(2027, 1, 10), Decimal("100.00"), "parcelamento", "mala04/1"),
        (cena["inativo"], None, date(2027, 1, 17), Decimal("100.00"), "parcelamento", "mala04/2"),
    ]
    # Uma parcela só (lote sem centro com o nome do departamento: vazio): só conta, o nº sem "/1".
    r = await client.post(_url(outro.id), json=_corpo(cena["escolhido"], valor="50", parcelas=1))
    assert r.status_code == 200, r.text
    (conta,) = [c for c in await _contas(db) if c.origem_id == outro.id]
    assert (
        conta.parcela_tipo,
        conta.parcela_numero,
        conta.grupo_id,
        conta.numero_documento,
        conta.centro_custo_id,
        conta.observacao,
    ) == ("so_conta", None, None, "EL06", None, "DUIMP X1 · lote EL06")


# ============================================================== 6. a prévia da janela


async def test_previa_da_janela_so_le(client, db, auth_as, cena):
    auth_as(cena["so_ve"])
    r = await client.get(_url(cena["lote"]))
    assert r.status_code == 200, r.text
    assert r.json() == {
        "parceiro_id": str(cena["sugerido"]),
        "parceiro": "parceiro sugerido",
        "empresa": cena["apelido"],
        "categoria": f"{cena['grupo_nome']} › {cena['importado_nome']}",
        "centro_custo": "Mala",
        "numero_documento": "mala04",
        "origem": "DUIMP · mala04",
        "lancado": False,
    }
    assert await _contas(db) == []
    # Sem a linha DUIMP: tudo o que vem dela fica vazio.
    await db.execute(delete(FinanceiroJuncao))
    await db.execute(
        update(ImportLote).where(ImportLote.id == cena["lote"]).values(company_id=None)
    )
    await db.commit()
    corpo = (await client.get(_url(cena["lote"]))).json()
    assert (corpo["parceiro_id"], corpo["parceiro"], corpo["empresa"], corpo["categoria"]) == (
        None,
        None,
        None,
        None,
    )
    auth_as(cena["compras"])
    assert (
        await client.post(_url(cena["lote"]), json=_corpo(cena["escolhido"]))
    ).status_code == 200
    assert (await client.get(_url(cena["lote"]))).json()["lancado"] is True
    assert (await client.get(_url(uuid4()))).status_code == 404


# ============================================================== 7. quem pode


async def test_permissoes(client, db, auth_as, cena):
    auth_as(cena["vendedor"])
    assert (await client.get(_url(cena["lote"]))).status_code == 403
    assert (
        await client.post(_url(cena["lote"]), json=_corpo(cena["escolhido"]))
    ).status_code == 403
    auth_as(cena["so_ve"])
    assert (await client.get(_url(cena["lote"]))).status_code == 200
    assert (
        await client.post(_url(cena["lote"]), json=_corpo(cena["escolhido"]))
    ).status_code == 403
    assert await _contas(db) == []


@pytest.fixture
def redis_falso(monkeypatch):
    import app.redis_client as rc

    class _Falso:
        def __init__(self):
            self.usados: set[str] = set()

        async def set(self, chave, _valor, ex=None, nx=False):
            if chave in self.usados:
                return None
            self.usados.add(chave)
            return True

    monkeypatch.setattr(rc, "redis", _Falso())


@pytest_asyncio.fixture
async def gerentao(db, redis_falso):
    g = GerenteAgente(
        id=uuid4(),
        nome="Gerentão",
        areas=["vendas"],
        token_hash=hashlib.sha256(SENHA.encode()).hexdigest(),
        api_toda=True,
        last_used_at=datetime.now(UTC),
    )
    u = gerente_api.usuario_do_gerente(g)
    db.add(u)
    await db.flush()
    g.user_id = u.id
    db.add(g)
    await db.commit()
    return g


async def test_ia_do_gerente_le_e_lanca_so_com_o_aviso(client, db, cena, gerentao):
    nivel, aviso_texto = gerente_rotas.CUIDADOS[POST]
    assert nivel == "financeiro"
    assert "Contas › Pagar" in aviso_texto and "Bling" not in aviso_texto
    assert POST not in gerente_rotas.BLOQUEADAS
    # O GET (a prévia da janela) está escrito em gerente_rotas como leitura conferida e liberada.
    assert "GET /api/importacao/lotes/{lote_id}/di-pagamento" in gerente_rotas.CONFERIDAS
    assert "GET /api/importacao/lotes/{lote_id}/di-pagamento" not in gerente_rotas.BLOQUEADAS
    assert "GET /api/importacao/lotes/{lote_id}/di-pagamento" not in gerente_rotas.CUIDADOS
    assert not gerente_regras.bloqueio("GET", _url(cena["lote"]))
    assert not gerente_regras.bloqueio("POST", _url(cena["lote"]))
    h = {"X-Gerente-Token": SENHA}
    assert (await client.get(_url(cena["lote"]), headers=h)).status_code == 200
    aviso = await client.post(_url(cena["lote"]), headers=h, json=_corpo(cena["escolhido"]))
    assert aviso.status_code == 428, aviso.text
    assert await _contas(db) == []
    codigo = aviso.json()["detail"]["confirmacao"]
    r = await client.post(
        _url(cena["lote"]),
        headers={
            **h,
            "X-Gerente-Confirma": codigo,
            "X-Gerente-Motivo": quote("o dono pediu no chat de hoje"),
        },
        json=_corpo(cena["escolhido"]),
    )
    assert r.status_code == 200, r.text
    assert len(await _contas(db)) == 3
    assert await db.scalar(select(func.count()).select_from(FinanceiroConta)) == 3
    assert {c.origem_id for c in await _contas(db)} == {UUID(str(cena["lote"]))}


def test_historico_tem_a_frase():
    assert nomes.ACOES[("POST", "/api/importacao/lotes/{lote_id}/di-pagamento")] == (
        "lançou o pagamento da DUIMP em Contas › Pagar (Compras)"
    )
    assert nomes.tela_da_api("/api/importacao/lotes/x/di-pagamento") == "Compras"
