"""A Devolução marca a Condição e a Cor do código que ela CRIA (30/11/2026).

services/devolution_stock_return, nos caminhos que criam produto no Bling:

- código novo (M-464: z sem tag, para tudo) com condição efetiva Novo → o nome do original e a
  Condição "Novo"; Usado → " SALVADO" no fim do nome e só "Salvado" (M-201, 30/11/2026: uma
  condição só) — também quando o Usado vem do Trocado ou da Manutenção;
- o original que JÁ é salvado (Salvado no campo; ou, sem condição marcada, SALVADO/AVARIAD* no
  nome que o z clona) voltando como Novo: o z nasce Salvado — o campo não pode desmentir o nome
  que a própria devolução escreveu;
- a Cor do produto ORIGINAL (pelo sku_base dele) é copiada para o código novo; original sem cor
  não inventa cor;
- o usado sem destino e o modal antigo (sufixo) também passam por esse caminho;
- entrada em produto que já existe não marca nada;
- uma falha na marcação NÃO derruba a volta ao estoque (aviso no log e segue);
- a marca fica gravada mesmo quando quem chamou não faz commit (a Correção de estoque) e, no
  pedido de uma pessoa, o Histórico registra com ela.
Bling de mentira; nenhuma rede.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest_asyncio
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.config import get_settings
from app.models import (
    Devolution,
    HistoricoAlteracao,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_COR, CHAVE_TAG_ENVIO
from app.routers import devolutions as devolutions_router
from app.security.jwt import issue_session_token
from app.services import devolucao_erp
from app.services import devolution_stock_return as dsr
from app.services import produto_condicao as pc
from app.services.marketplaces.bling import BlingCloudflareError
from tests.conftest import TEST_SCHEMA

TAGS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sa", ".sp")
PID_ORIGINAL = 555000
TITULO_ORIGINAL = "Uranyx A17 Pro Max 12.128 - Vermelho + Relogio"
TITULO_SALVADO = "Uranyx F105 12.64 - Preto + cartão 64GB AVULSO SALVADO"
NOME_DO_SALVADO = "Uranyx F105 12.64 - Preto + cartão 64GB SALVADO"  # sem AVULSO (M-462)


class _Bling:
    """Só o que os caminhos de criação usam. `falhas` = exceções a levantar nas próximas
    entradas de estoque, em ordem; `existem` = códigos que a busca por código acha no Bling."""

    def __init__(
        self,
        *falhas: Exception,
        existem: dict[str, int] | None = None,
        nome: str = TITULO_ORIGINAL,
    ):
        self.falhas = list(falhas)
        self.existem = dict(existem or {})
        self.nome = nome  # o nome do produto ORIGINAL no Bling (o z clona)
        self.criados: list[dict] = []
        self.entradas: list[dict] = []

    async def produtos_com_codigo(self, codigo):
        return [c for c in self.criados if c["sku"] == codigo]

    async def create_product(self, *, sku, name, price=None, category_id=None):
        self.criados.append({"sku": sku, "name": name, "id": 990000 + len(self.criados) + 1})
        return {"id": self.criados[-1]["id"]}

    async def get_product(self, pid):
        return {"nome": self.nome, "categoria": None}

    async def find_active_product_by_sku(self, sku):
        return {"id": self.existem[sku]} if sku in self.existem else None

    async def update_stock_by_id(self, pid, *, qty, operation, observacao="", custo=None, **_kw):
        self.entradas.append({"pid": pid, "qty": qty, "op": operation})
        if self.falhas:
            raise self.falhas.pop(0)
        return {}


def _wire(monkeypatch, fake: _Bling) -> _Bling:
    async def _client(_session):
        return fake

    async def _nada(*_a, **_k):
        return None

    async def _pid(_session, _client, sku):
        # O original acha pela tabela local; o que a devolução criou, pelo que o Bling devolveu.
        for c in fake.criados:
            if c["sku"] == sku:
                return c["id"]
        if sku in fake.existem:
            return fake.existem[sku]
        return None if sku.endswith(".us") else PID_ORIGINAL

    async def _situacao(_session, _pedido, **_kw):
        return None

    async def _fora_do_erp(_sku):
        return False

    monkeypatch.setattr(devolucao_erp, "existe", _fora_do_erp)
    monkeypatch.setattr(devolucao_erp, "entrada", _nada)
    monkeypatch.setattr(dsr, "_get_bling_client", _client)
    monkeypatch.setattr(dsr, "_ensure_local_product", _nada)
    monkeypatch.setattr(dsr, "_persist_cost", _nada)
    monkeypatch.setattr(dsr, "_resolve_product_id", _pid)
    monkeypatch.setattr(dsr, "apply_order_situacao", _situacao)
    monkeypatch.setattr(devolutions_router, "apply_order_situacao", _situacao)
    return fake


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """A lista de tags, as cores Vermelho e Preto e as duas condições; dg019 (o original dos
    testes) com a cor Vermelho no campo, gravada por uma das tags."""
    admin = await make_user(role=UserRole.ADMIN)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    cor = ProdutoCadastroTipo(nome="Cor", chave=CHAVE_COR)
    cond = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([tag, cor, cond])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    vermelho = ProdutoCadastro(tipo_id=cor.id, nome="Vermelho")
    preto = ProdutoCadastro(tipo_id=cor.id, nome="Preto")
    condicoes = {n: ProdutoCadastro(tipo_id=cond.id, nome=n) for n in ("Novo", "Salvado")}
    db.add_all([vermelho, preto, *condicoes.values()])
    await db.flush()
    db.add(ProdutoRegra(sku_base="dg019", cor_id=vermelho.id))
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.commit()
    return SimpleNamespace(admin=admin, vermelho=vermelho, preto=preto, cond=condicoes)


def _linha(**kw) -> Devolution:
    """Linha transiente, como a da Correção de estoque: só o que a volta ao estoque lê."""
    campos = {
        "conta": "Correção de Estoque",
        "sku": "dg019.ra",
        "produtos": "Uranyx A17 Pro Max",
        "condicao_produto": "Novo",
        "quantidade": 1,
        "custo_produto": 100,
    }
    campos.update(kw)
    return Devolution(**campos)


async def _marcadas(db: AsyncSession) -> list[tuple[str, str]]:
    rows = (
        await db.execute(
            select(ProdutoRegraCondicao.sku_base, ProdutoCadastro.nome)
            .join(ProdutoCadastro, ProdutoCadastro.id == ProdutoRegraCondicao.condicao_id)
            .order_by(ProdutoRegraCondicao.sku_base, ProdutoCadastro.nome)
        )
    ).all()
    return [tuple(r) for r in rows]


async def _cores(db: AsyncSession) -> dict[str, str]:
    rows = (
        await db.execute(
            select(ProdutoRegra.sku_base, ProdutoCadastro.nome).join(
                ProdutoCadastro, ProdutoCadastro.id == ProdutoRegra.cor_id
            )
        )
    ).all()
    return dict(rows)


# ================================================================ z000N criado pelo modal


async def test_novo_cria_o_z_com_o_nome_do_original_e_marca_novo(db, cena, monkeypatch):
    fake = _wire(monkeypatch, _Bling())
    sr = await dsr.return_product_to_bling_stock(db, _linha(estoque_nova_tag="sp"))
    assert sr["ok"] and sr["action"] == "product_created_avulso", sr
    assert sr["sku"] == "z0001"
    # A tag que a linha antiga pedia (sp) é ignorada; o nome não muda.
    assert fake.criados == [{"sku": "z0001", "name": TITULO_ORIGINAL, "id": 990001}]
    assert fake.entradas == [{"pid": 990001, "qty": 1, "op": "E"}]
    # A Condição do código novo: só Novo.
    assert await _marcadas(db) == [("z0001", "Novo")]
    leitor = await pc.carregar_leitor(db)
    assert not leitor.eh_salvado("z0001", "x AVULSO SALVADO")
    # O original não foi marcado.
    assert not leitor.marcado("dg019.ra")


async def test_usado_cria_o_z_com_salvado_no_nome_e_marca_so_salvado(db, cena, monkeypatch):
    fake = _wire(monkeypatch, _Bling())
    row = _linha(condicao_produto="Usado", estoque_nova_tag="-")
    sr = await dsr.return_product_to_bling_stock(db, row)
    assert sr["ok"] and sr["sku"] == "z0001", sr
    assert fake.criados[0]["name"] == f"{TITULO_ORIGINAL} SALVADO"
    assert await _marcadas(db) == [("z0001", "Salvado")]


async def test_usado_que_vem_do_trocado_e_da_manutencao_tambem_marca_salvado(db, cena, monkeypatch):
    fake = _wire(monkeypatch, _Bling())
    # Trocado: o item que volta é o `troca_sku`, na condição `troca_condicao`.
    trocado = _linha(
        sku="a001.sp",
        condicao_produto="Trocado",
        troca_sku="dg019.sp",
        troca_condicao="Usado",
        estoque_nova_tag="ra",
    )
    sr = await dsr.return_product_to_bling_stock(db, trocado)
    assert sr["ok"] and sr["sku"] == "z0001", sr
    # Manutenção com destino Usado.
    manutencao = _linha(
        condicao_produto="Manutenção", manutencao_destino="Usado", estoque_nova_tag="sp"
    )
    sr = await dsr.return_product_to_bling_stock(db, manutencao)
    assert sr["ok"] and sr["sku"] == "z0002", sr
    # Trocado com o item voltando Novo: só Novo.
    novo = _linha(
        condicao_produto="Trocado",
        troca_sku="dg019.ra",
        troca_condicao="Novo",
        estoque_nova_tag="-",
    )
    sr = await dsr.return_product_to_bling_stock(db, novo)
    assert sr["ok"] and sr["sku"] == "z0003", sr
    assert [c["name"].removeprefix(TITULO_ORIGINAL) for c in fake.criados] == [
        " SALVADO",
        " SALVADO",
        "",
    ]
    assert await _marcadas(db) == [
        ("z0001", "Salvado"),
        ("z0002", "Salvado"),
        ("z0003", "Novo"),
    ]
    # A cor veio do item que voltou (o troca_sku dg019), não do sku da linha (a001).
    assert await _cores(db) == {
        "dg019": "Vermelho",
        "z0001": "Vermelho",
        "z0002": "Vermelho",
        "z0003": "Vermelho",
    }


# ================================================================ o original já é salvado


async def test_original_salvado_no_campo_voltando_novo_o_z_nasce_salvado(db, cena, monkeypatch):
    """O nome do z é clonado do original e pode já dizer SALVADO: voltando Novo, o campo também diz
    Salvado (só ele, desde a M-201; o original com as duas, de antes, fica como está)."""
    db.add_all(
        ProdutoRegraCondicao(sku_base="z0050", condicao_id=cena.cond[n].id)
        for n in ("Novo", "Salvado")
    )
    await db.commit()
    fake = _wire(monkeypatch, _Bling(nome=TITULO_SALVADO))
    with capture_logs() as logs:
        sr = await dsr.return_product_to_bling_stock(db, _linha(sku="z0050", estoque_nova_tag="-"))
    assert sr["ok"] and sr["action"] == "product_created_avulso" and sr["sku"] == "z0001", sr
    nome = fake.criados[0]["name"]
    assert nome == NOME_DO_SALVADO
    assert await _marcadas(db) == [
        ("z0001", "Salvado"),
        ("z0050", "Novo"),
        ("z0050", "Salvado"),
    ]
    # O campo e o nome que a devolução escreveu dizem a mesma coisa.
    leitor = await pc.carregar_leitor(db)
    assert pc.nome_diz_salvado(nome) and leitor.eh_salvado("z0001", nome)
    marcada = [x for x in logs if x["event"] == "devolution_stock_condicao_marcada"]
    assert [(x["condicoes"], x["salvado_do_original"]) for x in marcada] == [(["salvado"], True)]


async def test_original_sem_condicao_com_salvado_no_nome_o_z_nasce_salvado(db, cena, monkeypatch):
    """O original ainda não tem condição no campo (o z antigo): vale a regra antiga do nome —
    SALVADO ou AVARIAD* no nome que o z clona."""
    fake = _wire(monkeypatch, _Bling(nome=TITULO_SALVADO))
    sr = await dsr.return_product_to_bling_stock(db, _linha(sku="z0050", estoque_nova_tag="sp"))
    assert sr["ok"] and sr["sku"] == "z0001", sr
    fake.nome = "Mala Sinal P8 tamanho 24 AVARIADA"
    sr = await dsr.return_product_to_bling_stock(db, _linha(sku="a060.ra", estoque_nova_tag="-"))
    assert sr["ok"] and sr["sku"] == "z0002", sr
    assert [c["name"] for c in fake.criados] == [
        NOME_DO_SALVADO,
        "Mala Sinal P8 tamanho 24 AVARIADA",
    ]
    assert await _marcadas(db) == [("z0001", "Salvado"), ("z0002", "Salvado")]


async def test_original_salvado_no_campo_com_o_titulo_ja_limpo_o_z_nasce_salvado(
    db, cena, monkeypatch
):
    """Quando o título for limpo (sem AVULSO/SALVADO), o Salvado do original só existe no campo:
    é dele que o z herda — pela chave (o original veio por outra tag)."""
    db.add(ProdutoRegraCondicao(sku_base="z0050", condicao_id=cena.cond["Salvado"].id))
    await db.commit()
    fake = _wire(monkeypatch, _Bling(nome="Uranyx F105 12.64 - Preto + cartão 64GB"))
    sr = await dsr.return_product_to_bling_stock(db, _linha(sku="z0050.sp", estoque_nova_tag="ra"))
    assert sr["ok"] and sr["sku"] == "z0001", sr
    assert fake.criados[0]["name"] == "Uranyx F105 12.64 - Preto + cartão 64GB"
    assert await _marcadas(db) == [("z0001", "Salvado"), ("z0050", "Salvado")]


async def test_original_com_condicao_marcada_sem_salvado_vale_o_campo_dele(db, cena, monkeypatch):
    """A regra de transição vale para o original: com condição marcada vale o campo. A pessoa
    desmarcou o Salvado do z0050 (o nome antigo ainda diz SALVADO) → o z novo não herda."""
    db.add(ProdutoRegraCondicao(sku_base="z0050", condicao_id=cena.cond["Novo"].id))
    await db.commit()
    _wire(monkeypatch, _Bling(nome=TITULO_SALVADO))
    with capture_logs() as logs:
        sr = await dsr.return_product_to_bling_stock(db, _linha(sku="z0050", estoque_nova_tag="-"))
    assert sr["ok"] and sr["sku"] == "z0001", sr
    assert await _marcadas(db) == [("z0001", "Novo"), ("z0050", "Novo")]
    marcada = [x for x in logs if x["event"] == "devolution_stock_condicao_marcada"]
    assert [x["salvado_do_original"] for x in marcada] == [False]


async def test_sem_o_nome_do_bling_vale_o_nome_da_linha_da_devolucao(db, cena, monkeypatch):
    """O Bling não devolveu o original (sem id): o nome do z vem de `row.produtos` — é ele que
    diz se o original era salvado."""
    fake = _wire(monkeypatch, _Bling())

    async def _sem_original(_session, _client, sku):
        return None

    monkeypatch.setattr(dsr, "_resolve_product_id", _sem_original)
    sr = await dsr.return_product_to_bling_stock(
        db, _linha(sku="z0050", produtos="Mala Lisa M2 AVULSO SALVADO", estoque_nova_tag="-")
    )
    assert sr["ok"] and sr["sku"] == "z0001", sr
    assert fake.criados[0]["name"] == "Mala Lisa M2 SALVADO"
    assert await _marcadas(db) == [("z0001", "Salvado")]


# ================================================================ a cor do original


async def test_a_cor_do_original_e_copiada_pelo_sku_base(db, cena, monkeypatch):
    _wire(monkeypatch, _Bling())
    # A cor foi gravada em dg019 (a chave); a devolução veio por OUTRA tag do mesmo produto.
    sr = await dsr.return_product_to_bling_stock(db, _linha(sku="dg019.sp", estoque_nova_tag="pi"))
    assert sr["ok"] and sr["sku"] == "z0001", sr
    assert await _cores(db) == {"dg019": "Vermelho", "z0001": "Vermelho"}
    assert (await pc.carregar_leitor(db)).cor("z0001") == "Vermelho"


async def test_original_sem_cor_nao_inventa_cor_e_kit_usa_a_cor_do_kit(db, cena, monkeypatch):
    _wire(monkeypatch, _Bling())
    # a020 não tem cor no campo: o z nasce sem cor (nada vem do título).
    sr = await dsr.return_product_to_bling_stock(db, _linha(sku="a020.ra", estoque_nova_tag="sp"))
    assert sr["ok"] and sr["sku"] == "z0001", sr
    # O kit tem a chave dele (dg019+a020), sem cor: não herda a da peça dg019.
    sr = await dsr.return_product_to_bling_stock(
        db, _linha(sku="dg019.ra+a020.ra", estoque_nova_tag="sp")
    )
    assert sr["ok"] and sr["sku"] == "z0002", sr
    assert await _cores(db) == {"dg019": "Vermelho"}
    # Com a cor do KIT no campo, é ela que vai.
    db.add(ProdutoRegra(sku_base="dg019+a020", cor_id=cena.preto.id))
    await db.commit()
    sr = await dsr.return_product_to_bling_stock(
        db, _linha(sku="dg019.sp+a020.sp", estoque_nova_tag="sp")
    )
    assert sr["ok"] and sr["sku"] == "z0003", sr
    assert (await _cores(db))["z0003"] == "Preto"
    assert await _marcadas(db) == [("z0001", "Novo"), ("z0002", "Novo"), ("z0003", "Novo")]


async def test_o_z_leva_a_origem_fiscal_do_original_e_0_se_ele_esta_sem(db, cena, monkeypatch):
    """M-532 (06/12/2026): o código z (número novo) leva a Origem fiscal do produto de onde sai,
    pelo sku_base (a do kit é a do kit); original sem origem gravada: a 0."""
    _wire(monkeypatch, _Bling())
    await db.execute(
        update(ProdutoRegra).where(ProdutoRegra.sku_base == "dg019").values(origem_fiscal=1)
    )
    db.add(ProdutoRegra(sku_base="dg019+a020", origem_fiscal=6))
    await db.commit()
    for sku, z in (("dg019.sp", "z0001"), ("a020.ra", "z0002"), ("dg019.ra+a020.ra", "z0003")):
        sr = await dsr.return_product_to_bling_stock(db, _linha(sku=sku, estoque_nova_tag="pi"))
        assert sr["ok"] and sr["sku"] == z, sr
    await db.commit()
    origens = dict(
        (await db.execute(select(ProdutoRegra.sku_base, ProdutoRegra.origem_fiscal))).tuples().all()
    )
    assert origens == {"dg019": 1, "dg019+a020": 6, "z0001": 1, "z0002": 0, "z0003": 6}
    # A Condição e a Cor continuam marcadas como antes.
    assert await _marcadas(db) == [("z0001", "Novo"), ("z0002", "Novo"), ("z0003", "Novo")]
    assert (await _cores(db))["z0001"] == "Vermelho"


# ================================================================ a falha não derruba


async def test_falha_na_marcacao_nao_derruba_a_volta_ao_estoque(db, cena, monkeypatch):
    fake = _wire(monkeypatch, _Bling())

    async def quebra(*_a, **_k):
        raise RuntimeError("banco fora")

    monkeypatch.setattr(pc, "marcar_produto_criado", quebra)
    with capture_logs() as logs:
        sr = await dsr.return_product_to_bling_stock(db, _linha(estoque_nova_tag="sp"))
    # A volta ao estoque aconteceu inteira: produto criado, entrada lançada, resultado ok.
    assert sr["ok"] and sr["action"] == "product_created_avulso" and sr["sku"] == "z0001", sr
    assert len(fake.criados) == 1 and len(fake.entradas) == 1
    assert await _marcadas(db) == []
    aviso = [x for x in logs if x["event"] == "devolution_stock_condicao_falhou"]
    assert len(aviso) == 1
    assert aviso[0]["log_level"] == "warning"
    assert (aviso[0]["sku_novo"], aviso[0]["error"]) == ("z0001", "banco fora")
    # A sessão de quem chamou continua boa.
    assert await _cores(db) == {"dg019": "Vermelho"}


async def test_sem_as_condicoes_no_cadastro_avisa_e_segue(db, cena, monkeypatch):
    """Banco sem Novo/Salvado em Cadastros › Produtos: nada a marcar, a volta segue (e a cor,
    que não depende disso, é copiada)."""
    _wire(monkeypatch, _Bling())
    for c in cena.cond.values():
        await db.delete(c)
    await db.commit()
    with capture_logs() as logs:
        sr = await dsr.return_product_to_bling_stock(
            db, _linha(condicao_produto="Usado", estoque_nova_tag="sp")
        )
    assert sr["ok"] and sr["sku"] == "z0001", sr
    assert await _marcadas(db) == []
    assert await _cores(db) == {"dg019": "Vermelho", "z0001": "Vermelho"}
    incompleta = [x for x in logs if x["event"] == "devolution_stock_condicao_incompleta"]
    assert len(incompleta) == 1 and incompleta[0]["sem_cadastro"] == ["salvado"]


async def test_entrada_que_falha_depois_de_criar_ja_deixou_o_z_marcado(db, cena, monkeypatch):
    """O z é marcado na criação, ANTES da entrada: se o Bling recusa a entrada, o produto existe
    e a nova tentativa entra nele, sem criar outro."""
    fake = _wire(monkeypatch, _Bling(BlingCloudflareError("status=429 cf_html=False")))
    row = Devolution(
        pedido_bling="304999",
        conta="Loja",
        sku="dg019.ra",
        produtos="Uranyx",
        condicao_produto="Usado",
        quantidade=1,
        devolver_estoque=True,
        estoque_nova_tag="sp",
        custo_produto=130,
    )
    db.add(row)
    await db.commit()

    sr = await dsr.return_product_to_bling_stock(db, row)
    dsr.registrar_resultado_estoque(row, sr, inicio=datetime.now(UTC))
    assert not sr["ok"] and row.estoque_status == "falhou"
    assert row.estoque_destino_sku == "z0001"
    assert await _marcadas(db) == [("z0001", "Salvado")]
    sr2 = await dsr.return_product_to_bling_stock(db, row)
    assert sr2["ok"] and sr2["action"] == "product_created_avulso" and sr2["sku"] == "z0001", sr2
    assert len(fake.criados) == 1
    assert await _marcadas(db) == [("z0001", "Salvado")]
    await db.commit()


# ================================================================ os caminhos antigos


async def test_usado_sem_destino_cria_o_z_salvado(db, cena, monkeypatch):
    """Caminho antigo do usado (sem escolha do modal): não existe `base.us` → cria o próximo z."""
    fake = _wire(monkeypatch, _Bling())
    sr = await dsr.return_product_to_bling_stock(db, _linha(condicao_produto="Usado"))
    assert sr["ok"] and sr["action"] == "product_created_avulso" and sr["sku"] == "z0001", sr
    assert fake.criados[0]["name"] == f"{TITULO_ORIGINAL} SALVADO"
    assert await _marcadas(db) == [("z0001", "Salvado")]
    assert (await _cores(db))["z0001"] == "Vermelho"


async def test_modal_antigo_nao_cria_mais_base_com_sufixo(db, cena, monkeypatch):
    fake = _wire(monkeypatch, _Bling())

    async def _so_o_original(_session, _client, sku):
        return PID_ORIGINAL if sku == "dg019.ra" else None

    monkeypatch.setattr(dsr, "_resolve_product_id", _so_o_original)
    sr = await dsr.return_product_to_bling_stock(db, _linha(estoque_suffix="sp"))
    assert sr["ok"] and sr["sku"] == "z0001", sr
    sr = await dsr.return_product_to_bling_stock(
        db, _linha(condicao_produto="Usado", estoque_suffix="us")
    )
    assert sr["ok"] and sr["sku"] == "z0002", sr
    assert [c["sku"] for c in fake.criados] == ["z0001", "z0002"]
    assert await _marcadas(db) == [("z0001", "Novo"), ("z0002", "Salvado")]


async def test_entrada_em_produto_que_ja_existe_nao_marca_nada(db, cena, monkeypatch):
    fake = _wire(monkeypatch, _Bling(existem={"dg019.us": 444001, "dg019.sp": 444002}))
    for linha in (
        _linha(estoque_destino_sku="z0500.sp"),  # destino escolhido no modal
        _linha(),  # Novo direto no próprio SKU
        _linha(condicao_produto="Usado"),  # usado com base.us existente
        _linha(estoque_suffix="sp"),  # modal antigo com o bin existente
    ):
        sr = await dsr.return_product_to_bling_stock(db, linha)
        assert sr["ok"] and not sr["action"].startswith("product_created"), sr
    assert fake.criados == [] and len(fake.entradas) == 4
    assert await _marcadas(db) == []
    assert await _cores(db) == {"dg019": "Vermelho"}


# ================================================================ pelas rotas


async def test_correcao_de_estoque_grava_a_marca_mesmo_sem_commit_de_quem_chama(
    client, db, cena, auth_as, make_user, monkeypatch
):
    """A Correção de estoque não grava devolução nem faz commit: a marca tem commit próprio."""
    auth_as(await make_user(permissions={"devolucoes": {"view": True, "edit": True}}))
    _wire(monkeypatch, _Bling())
    r = await client.post(
        "/api/devolutions/stock-correction",
        json={
            "sku": "dg019.ra",
            "condicao_produto": "Usado",
            "quantidade": 2,
            "produtos": "Uranyx A17 Pro Max",
            "estoque_nova_tag": "sp",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True and r.json()["sku"] == "z0001"
    assert await _marcadas(db) == [("z0001", "Salvado")]
    assert (await _cores(db))["z0001"] == "Vermelho"
    assert (await db.execute(select(Devolution))).first() is None


async def test_devolucao_lancada_pela_pessoa_fica_no_historico_com_ela(
    client, db, cena, monkeypatch
):
    """Com o login de verdade (o cookie), a marca feita na sessão própria entra no Histórico do
    pedido da pessoa e ela fica como quem marcou."""
    _wire(monkeypatch, _Bling())
    token, _, _ = issue_session_token(sub=cena.admin.open_id, role=cena.admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    r = await client.post(
        "/api/devolutions",
        json={
            "pedido_bling": f"30{uuid4().hex[:4]}",
            "conta": "Shopee KFA",
            "sku": "dg019.ra",
            "produtos": "Uranyx A17 Pro Max",
            "custo_produto": 18.9,
            "condicao_produto": "Novo",
            "devolver_estoque": True,
            "estoque_nova_tag": "sp",
            "quantidade": 1,
        },
    )
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["estoque_status"] == "ok" and out["bling_stock_result"]["sku"] == "z0001"
    assert await _marcadas(db) == [("z0001", "Novo")]
    quem = (await db.execute(select(ProdutoRegraCondicao.criado_por))).scalars().all()
    assert quem == [cena.admin.id]
    regra = await db.get(ProdutoRegra, "z0001", populate_existing=True)
    assert (regra.cor_id, regra.atualizado_por) == (cena.vermelho.id, cena.admin.id)
    alteracoes = (
        (
            await db.execute(
                select(HistoricoAlteracao)
                .where(HistoricoAlteracao.tabela.in_(("produto_regra_condicoes", "produto_regras")))
                .order_by(HistoricoAlteracao.id)
            )
        )
        .scalars()
        .all()
    )
    assert [(a.tabela, a.operacao, a.rotulo) for a in alteracoes] == [
        ("produto_regras", "I", "z0001"),  # o código reservado
        ("produto_regra_condicoes", "I", "z0001"),
        ("produto_regras", "U", "z0001"),  # a Cor
        ("produto_regras", "U", "z0001"),  # a Origem fiscal (M-532: a do dg019; sem, a 0)
        ("produto_regras", "U", "z0001"),  # a Tag de envio
    ]
    assert {a.ator_id for a in alteracoes} == {cena.admin.id}
    # M-532: o dg019 está sem origem: o z leva a 0.
    assert [(a.antes or {}).get("origem_fiscal", "-") for a in alteracoes[3:4]] == [None]
    assert [(a.depois or {}).get("origem_fiscal") for a in alteracoes[3:4]] == [0]
