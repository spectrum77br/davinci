# ruff: noqa: S608 — o schema e a tabela da cópia são os do teste (conftest), não do usuário.
"""M-293 item 5 (02/12/2026): a carga única — a Prioridade da Tabela de Preços passa para o produto
(scripts/prioridade_produto_carga_m293).

- A LEITURA é a do mapa do robô de hoje (congelada no script): cada código da coluna SKU, com ou sem
  a tag, do kit a 1ª peça, vira o número; o mesmo número com tags diferentes é conflito.
- O PLANO é função pura: grava o número com tag de venda e sem prioridade no produto; não grava e
  lista ".us ou .cd", "Conflito entre linhas" e "Já tinha no produto" (a mesma tag: nada a fazer;
  outra: diferença); "Tag sem produto ativo" grava e avisa; o EXEMPLO (os 4 números = sp).
- CONFERIR (o padrão) só lê, por uma conexão que o banco não deixa gravar.
- GRAVAR: trava e confere, a cópia antes, cria como o PUT (o resto da linha que existia não muda),
  um commit só; sem Histórico; IDEMPOTENTE (a 2ª vez nada grava e "Diferenças: 0"); ERRO no meio:
  nada gravado, nem a cópia; desfaz pela cópia (os dois comandos do topo do script).
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.config import get_settings
from app.models import (
    HistoricoAlteracao,
    PricingProduct,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from scripts import prioridade_produto_carga_m293 as carga

pytestmark = pytest.mark.asyncio

DIA = date(2026, 12, 2)
COPIA = "produto_regras_backup_m293_20261202"
SCHEMA = get_settings().database_schema
A17 = "dg052,dg053,dg054,dg115"


class _Comandos:
    """Guarda os comandos SQL mandados ao banco durante o bloco."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    def __enter__(self):
        event.listen(_db.engine.sync_engine, "before_cursor_execute", self._guarda)
        return self

    def __exit__(self, *exc):
        event.remove(_db.engine.sync_engine, "before_cursor_execute", self._guarda)

    def _guarda(self, conn, cursor, statement, *args, **kwargs) -> None:
        self.sql.append(statement.lstrip().split(None, 1)[0].upper())


def _linha(sku: str, prio: str, nome: str = "linha") -> carga.Linha:
    return carga.Linha(id=f"id-{sku}-{prio}", sku=sku, nome=nome, prioridade=prio)


def _ativo(sku: str, estoque: int = 10) -> carga.Alvo:
    return carga.Alvo(sku, ativo=True, estoque=estoque)


# ================================================================ a leitura e o plano (sem banco)


async def test_a_leitura_e_a_do_mapa_de_hoje():
    assert carga.numero_de(" DG053.CI ") == "dg053"
    assert carga.numero_de("dg053") == "dg053"
    assert carga.numero_de("dg053.ci+a001.ci") == "dg053"  # do kit, a 1ª peça
    assert carga.numero_de("b001.12.sp") == "b001.12"  # tamanho não é tag
    assert carga.numero_de("uaf001m1.110") == "uaf001m1.110"  # voltagem não é tag
    assert carga.numero_de("a017.us") == "a017"


async def test_plano_o_exemplo_do_pedido_os_4_numeros_sp_nada_mais():
    linhas = [_linha(A17, "sp", "uranyx A17 pro max 12.128")]
    alvos = {f"{b}.sp": _ativo(f"{b}.sp", 155) for b in ("dg052", "dg053", "dg054", "dg115")}
    plano = carga.planejar(linhas, {}, alvos)
    assert [(n.base, n.tag) for n in plano.gravam] == [
        ("dg052", "sp"),
        ("dg053", "sp"),
        ("dg054", "sp"),
        ("dg115", "sp"),
    ]
    assert all(not plano.com_motivo(m) for m in carga.MOTIVOS)
    assert plano.sem_ativo == [] and plano.diferencas == 4
    saida: list[str] = []
    carga.imprimir(plano, gravar=False, saida=saida.append)
    assert saida[0].startswith(
        "M-293 — Prioridade da Tabela de Preços → produto (Estoque): CONFERIR"
    )
    assert "\nA gravar no produto (4) — número → tag:" in saida
    assert (
        "  dg054 → .sp — “dg052,dg053,dg054,dg115” (uranyx A17 pro max 12.128) — dg054.sp: 155 "
        "em estoque"
    ) in saida
    for motivo in carga.MOTIVOS:
        assert f"\nNão gravo — {motivo} (0):" in saida
    assert "\nTag sem produto ativo — gravo e aviso (0):" in saida
    assert saida[-2].startswith("\nDiferenças entre a Tabela e o produto: 4 ")
    # Revisão da M-293: junto do total, o que passa a trocar na publicação sem estar na Tabela.
    assert saida[-1] == (
        "Começam a trocar pedidos quando a M-293 for publicada, sem estar na Tabela (só no "
        "produto): 0 — no EXEMPLO de 02/12, 0"
    )


async def test_plano_as_regras_que_nao_gravam_e_o_aviso():
    linhas = [
        _linha(A17, "sp", "A17"),
        _linha("dg053", "ci", "só o dg053"),  # conflito com a A17: o mapa de hoje descarta
        _linha("a017, a018.us", "us", "usado"),  # .us não é tag de venda
        _linha("z0001", "CD", "cd"),  # maiúscula: mesmo assim .cd
        _linha("x001.sp+a001.sp", ".ci", "kit"),  # do kit, a 1ª peça (x001)
        _linha("dg010", "sp", "dg010"),  # já tem .sp no produto: nada a fazer
        _linha("dg019", "sp", "dg019"),  # já tem .ra no produto: fica a dele (diferença)
        _linha("dg115", "sp", "repetida"),  # a mesma tag em duas linhas: não é conflito
    ]
    no_produto = {"dg010": "sp", "dg019": "ra", "a019": "pi"}
    alvos = {
        "dg052.sp": _ativo("dg052.sp"),
        "dg054.sp": carga.Alvo("dg054.sp", ativo=False, estoque=3),  # inativo
        "dg115.sp": _ativo("dg115.sp"),
    }
    plano = carga.planejar(linhas, no_produto, alvos)
    assert [n.base for n in plano.gravam] == ["dg052", "dg054", "dg115", "x001"]
    assert [n.base for n in plano.com_motivo(carga.MOTIVO_CONFLITO)] == ["dg053"]
    assert [n.base for n in plano.com_motivo(carga.MOTIVO_US_CD)] == ["a017", "a018", "z0001"]
    assert [n.base for n in plano.com_motivo(carga.MOTIVO_JA_TINHA)] == ["dg010", "dg019"]
    # Tag sem produto ativo: grava e avisa (inativo ou sem o código no Estoque).
    assert [n.base for n in plano.sem_ativo] == ["dg054", "x001"]
    assert plano.so_no_produto == {"a019": "pi"}
    # Diferenças: os 4 que gravam + o dg019 (o produto tem outra tag); o dg010 é igual.
    assert plano.diferencas == 5
    saida: list[str] = []
    carga.imprimir(plano, gravar=False, saida=saida.append)
    assert "  dg053: .ci em “dg053” (só o dg053) × .sp em “dg052,dg053,dg054,dg115” (A17)" in saida
    assert "  a017 → .us — “a017, a018.us” (usado)" in saida
    assert "  dg010 → .sp — “dg010” (dg010) — o produto já tem .sp: a mesma (nada a fazer)" in saida
    assert "  dg019 → .sp — “dg019” (dg019) — o produto já tem .ra: fica a dele" in saida
    assert (
        "  x001 → .ci — “x001.sp+a001.sp” (kit) — AVISO: não há x001.ci simples e ativo no "
        "Estoque (gravo assim mesmo)"
    ) in saida
    assert "\nTag sem produto ativo — gravo e aviso (2):" in saida
    assert "  a019 → .pi" in saida
    # Revisão da M-293: o a019 (só no produto, gravado pelo PUT da M-292) fica fora das Diferenças,
    # mas passa a trocar pedidos na publicação — sai numa linha própria junto do total.
    assert saida[-2] == (
        "\nDiferenças entre a Tabela e o produto: 5 (o que a carga grava + o produto com outra tag)"
    )
    assert saida[-1] == (
        "Começam a trocar pedidos quando a M-293 for publicada, sem estar na Tabela (só no "
        "produto): 1 — no EXEMPLO de 02/12, 0"
    )


# ================================================================ com banco


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """A Tabela de Preços de 02/12 (só a A17 com sp) + uma linha .us e uma em conflito; o Estoque
    com os .sp (o dg115.sp inativo: grava e avisa); o dg052 já com uma linha em produto_regras (a
    Cor de uma pessoa) e o a019 com prioridade escolhida no Estoque."""
    dono = await make_user(role=UserRole.ADMIN)
    pessoa = await make_user(role=UserRole.ADMIN)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tag)
    raiz = Segment(name="Celular", slug="celular", sort_order=0)
    db.add(raiz)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in (".ci", ".pi", ".ra", ".sp"))
    folha = Segment(name="Cel + Fone", slug="cel-fone", parent_id=raiz.id, sort_order=1)
    db.add(folha)
    await db.flush()
    for sku, prio in (
        (A17, "sp"),
        ("a017", "us"),
        ("dg070", "sp"),
        ("dg070.ci", "ci"),
        ("dg080", None),
    ):
        db.add(
            PricingProduct(
                user_id=dono.id,
                sku=sku,
                name=f"Linha {sku}",
                segment_id=folha.id,
                prioridade_estoque=prio,
            )
        )
    for sku, sit, estoque in (
        ("dg052.ci", "A", 20),
        ("dg052.sp", "A", 40),
        ("dg053.ci", "A", 30),
        ("dg053.sp", "A", 0),
        ("dg054.ci", "A", 117),
        ("dg054.sp", "A", 155),
        ("dg115.ci", "A", 9),
        ("dg115.sp", "I", 4),
    ):
        db.add(
            Product(
                user_id=dono.id,
                sku=sku,
                name=f"Produto {sku}",
                formato="S",
                situacao=sit,
                stock=estoque,
            )
        )
    db.add(ProdutoRegra(sku_base="dg052", margem_min=0.1, atualizado_por=pessoa.id))
    db.add(ProdutoRegra(sku_base="a019", prioridade_estoque="pi"))
    await db.commit()
    # Os ids guardados já: _prioridades expira a sessão (expire_all).
    yield SimpleNamespace(dono_id=dono.id, pessoa_id=pessoa.id)
    await db.rollback()
    await db.execute(text(f'DROP TABLE IF EXISTS "{SCHEMA}"."{COPIA}"'))
    await db.commit()


async def _prioridades(db: AsyncSession) -> dict[str, str | None]:
    db.expire_all()
    rows = (await db.execute(select(ProdutoRegra.sku_base, ProdutoRegra.prioridade_estoque))).all()
    return dict(rows)


async def _copia_existe(db: AsyncSession) -> bool:
    return bool(
        (
            await db.execute(
                text(
                    "SELECT 1 FROM information_schema.tables WHERE table_schema = :s "
                    "AND table_name = :t"
                ),
                {"s": SCHEMA, "t": COPIA},
            )
        ).first()
    )


async def test_conferir_so_le_e_lista(db: AsyncSession, cena):
    antes = await _prioridades(db)
    saida: list[str] = []
    with _Comandos() as comandos:
        plano, feito = await carga.rodar(db, gravar=False, saida=saida.append)
    assert comandos.sql and set(comandos.sql) <= {"SELECT"}, Counter(comandos.sql)
    assert feito == Counter() and await _prioridades(db) == antes
    assert {n.base: n.tag for n in plano.gravam} == {
        "dg052": "sp",
        "dg053": "sp",
        "dg054": "sp",
        "dg115": "sp",
    }
    assert [n.base for n in plano.com_motivo(carga.MOTIVO_US_CD)] == ["a017"]
    assert [n.base for n in plano.com_motivo(carga.MOTIVO_CONFLITO)] == ["dg070"]
    assert [n.base for n in plano.sem_ativo] == ["dg115"]
    assert plano.so_no_produto == {"a019": "pi"}
    assert (
        "  dg053 → .sp — “dg052,dg053,dg054,dg115” (Linha dg052,dg053,dg054,dg115) — "
        "dg053.sp: 0 em estoque" in saida
    )
    assert saida[-1] == "\nCONFERIR — nada foi gravado. Para gravar: --gravar"
    assert not await _copia_existe(db)


async def test_a_conexao_do_conferir_e_so_leitura(db: AsyncSession, cena, capsys):
    antes = await _prioridades(db)
    await carga._rodar(carga._argumentos([]))
    fora = capsys.readouterr().out
    assert "CONFERIR, nada é gravado" in fora
    assert "\nA gravar no produto (4) — número → tag:" in fora
    assert await _prioridades(db) == antes
    engine = carga._engine_so_leitura()
    try:
        async with engine.connect() as conn:
            with pytest.raises(Exception, match="read-only"):
                await conn.execute(
                    text(f'UPDATE "{SCHEMA}".produto_regras SET prioridade_estoque = NULL')
                )
    finally:
        await engine.dispose()
    assert carga._argumentos(["conferir"]).gravar is False
    assert carga._argumentos(["gravar"]).gravar is True
    assert carga._argumentos(["--gravar"]).gravar is True
    with pytest.raises(SystemExit):
        carga._argumentos(["--conferir", "--gravar"])
    with pytest.raises(SystemExit):
        carga._argumentos(["conferir", "--gravar"])


async def test_gravar_guarda_a_copia_cria_como_o_put_e_e_idempotente(db: AsyncSession, cena):
    saida: list[str] = []
    plano, feito = await carga.rodar(db, gravar=True, saida=saida.append, dia=DIA)
    assert await _prioridades(db) == {
        "dg052": "sp",
        "dg053": "sp",
        "dg054": "sp",
        "dg115": "sp",  # sem dg115.sp ativo: grava e avisa
        "a019": "pi",  # escolhida no Estoque: a carga não mexe
    }
    assert feito["números gravados"] == 4
    assert feito["  (linha criada, como o PUT)"] == 3
    assert feito["  (linha que já existia)"] == 1
    assert feito["números gravados — .sp"] == 4
    assert feito["números gravados sem o produto da tag ativo (aviso)"] == 1
    assert feito["linhas na cópia"] == 4
    # O resto da linha que existia não muda; sem pessoa (a carga não é pedido de pessoa).
    regra = await db.get(ProdutoRegra, "dg052", populate_existing=True)
    assert (float(regra.margem_min), regra.atualizado_por) == (0.1, None)
    nova = await db.get(ProdutoRegra, "dg053", populate_existing=True)
    assert (nova.margem_min, nova.cor_id, nova.atualizado_por) == (None, None, None)
    copia = (
        await db.execute(
            text(
                "SELECT sku_base, existia, prioridade_antes, prioridade_nova, atualizado_por "
                f'FROM "{SCHEMA}"."{COPIA}" ORDER BY sku_base'
            )
        )
    ).all()
    assert [tuple(r) for r in copia] == [
        ("dg052", True, None, "sp", cena.pessoa_id),
        ("dg053", False, None, "sp", None),
        ("dg054", False, None, "sp", None),
        ("dg115", False, None, "sp", None),
    ]
    assert f"\nGravado. Cópia das linhas em {COPIA} (4 linhas)." in saida
    # Sem Histórico: a carga não tem pessoa.
    assert (
        await db.execute(
            select(HistoricoAlteracao).where(HistoricoAlteracao.tabela == "produto_regras")
        )
    ).first() is None

    # De novo: nada muda, nenhuma cópia nova; os 4 já têm a mesma ("Já tinha no produto") e o
    # "conferir" depois da carga dá "Diferenças: 0".
    saida2: list[str] = []
    plano2, feito2 = await carga.rodar(db, gravar=True, saida=saida2.append, dia=DIA)
    assert plano2.gravam == [] and feito2 == Counter()
    assert [n.base for n in plano2.com_motivo(carga.MOTIVO_JA_TINHA)] == [
        "dg052",
        "dg053",
        "dg054",
        "dg115",
    ]
    assert plano2.diferencas == 0
    assert any(t.startswith("\nDiferenças entre a Tabela e o produto: 0 ") for t in saida2)
    assert saida2[-1] == (
        f"\nRECUSADO — a carga já foi gravada (cópia em {COPIA}): depois da carga, só conferir. "
        "Nada foi gravado."
    )
    n = (await db.execute(text(f'SELECT count(*) FROM "{SCHEMA}"."{COPIA}"'))).scalar_one()
    assert n == 4

    # Depois de publicar, alguém DESMARCA o dg053 no Estoque: o "gravar" de novo (outro dia)
    # recusa e não devolve a prioridade; o "conferir" mostra a diferença para o dono ver.
    await db.execute(
        text(
            f'UPDATE "{SCHEMA}".produto_regras SET prioridade_estoque = NULL '
            "WHERE sku_base = 'dg053'"
        )
    )
    await db.commit()
    saida3: list[str] = []
    plano3, feito3 = await carga.rodar(db, gravar=True, saida=saida3.append, dia=date(2026, 12, 9))
    assert [n.base for n in plano3.gravam] == ["dg053"] and feito3 == Counter()
    assert saida3[-1].startswith("\nRECUSADO — a carga já foi gravada")
    assert (await _prioridades(db))["dg053"] is None
    assert not (await carga.copias_anteriores(db))[1:]  # nenhuma cópia nova (a do dia 9)
    plano4, _ = await carga.rodar(db, gravar=False, saida=lambda _t: None)
    assert plano4.diferencas == 1

    # Alguém escolhe .ci no dg054 depois; desfazer pela cópia (os dois comandos do topo do
    # script) volta o que a carga gravou e deixa a escolha da pessoa.
    await db.execute(
        text(
            f"UPDATE \"{SCHEMA}\".produto_regras SET prioridade_estoque = 'ci' "
            "WHERE sku_base = 'dg054'"
        )
    )
    await db.execute(
        text(
            f'UPDATE "{SCHEMA}".produto_regras r SET prioridade_estoque = b.prioridade_antes, '
            "atualizado_por = b.atualizado_por, "
            "atualizado_em = coalesce(b.atualizado_em, r.atualizado_em) "
            f'FROM "{SCHEMA}"."{COPIA}" b WHERE b.sku_base = r.sku_base '
            "AND r.prioridade_estoque IS NOT DISTINCT FROM b.prioridade_nova"
        )
    )
    await db.execute(
        text(
            f'DELETE FROM "{SCHEMA}".produto_regras r USING "{SCHEMA}"."{COPIA}" b '
            "WHERE b.sku_base = r.sku_base AND NOT b.existia "
            "AND NOT EXISTS (SELECT 1 FROM jsonb_each(to_jsonb(r) - 'sku_base' - 'sku' "
            "- 'atualizado_por' - 'atualizado_em') c WHERE c.value <> 'null'::jsonb "
            # M-518/M-525 (06/12/2026, 0580): Compras Não e Vendas Sim são o padrão (não contam).
            "AND (c.key, c.value) NOT IN (('compras', 'false'), ('vendas', 'true')))"
        )
    )
    await db.commit()
    assert await _prioridades(db) == {"dg052": None, "dg054": "ci", "a019": "pi"}
    regra = await db.get(ProdutoRegra, "dg052", populate_existing=True)
    assert (float(regra.margem_min), regra.atualizado_por) == (0.1, cena.pessoa_id)


async def test_gravar_sem_nada_a_gravar_nao_cria_copia(db: AsyncSession, cena):
    await db.execute(text(f'UPDATE "{SCHEMA}".pricing_products SET prioridade_estoque = NULL'))
    await db.commit()
    saida: list[str] = []
    plano, feito = await carga.rodar(db, gravar=True, saida=saida.append, dia=DIA)
    assert plano.numeros == [] and feito == Counter()
    assert saida[-1] == "\nNada a gravar (nenhum número muda): nenhuma cópia criada."
    assert not await _copia_existe(db)


async def test_erro_no_meio_nada_gravado_nem_a_copia(db: AsyncSession, cena, monkeypatch):
    aplicar = carga.aplicar

    async def grava_um_e_quebra(session: AsyncSession, plano: carga.Plano) -> Counter:
        um = carga.Plano(plano.linhas, plano.gravam[:1], {})
        await aplicar(session, um)
        raise RuntimeError("queda no meio da carga")

    monkeypatch.setattr(carga, "aplicar", grava_um_e_quebra)
    antes = await _prioridades(db)
    saida: list[str] = []
    with pytest.raises(RuntimeError, match="queda no meio"):
        await carga.rodar(db, gravar=True, saida=saida.append, dia=DIA)
    assert saida[-1] == "\nERRO — nada foi gravado (nem a cópia)."
    assert await _prioridades(db) == antes
    assert not await _copia_existe(db)


async def test_gravar_nao_mexe_no_numero_que_ganhou_prioridade_no_meio(
    db: AsyncSession, cena, monkeypatch
):
    carregar = carga.carregar_plano

    async def carregar_e_alguem_escolhe(session: AsyncSession) -> carga.Plano:
        plano = await carregar(session)
        async with _db.SessionLocal() as outra:
            outra.add(ProdutoRegra(sku_base="dg054", prioridade_estoque="ci"))
            await outra.commit()
        return plano

    monkeypatch.setattr(carga, "carregar_plano", carregar_e_alguem_escolhe)
    saida: list[str] = []
    plano, feito = await carga.rodar(db, gravar=True, saida=saida.append, dia=DIA)
    prioridades = await _prioridades(db)
    assert prioridades["dg054"] == "ci", "a escolha da pessoa fica"
    assert prioridades["dg053"] == "sp"
    assert feito["números gravados"] == 3 and feito[carga.ROTULO_MUDARAM] == 1
    assert [n.base for n in plano.mudaram] == ["dg054"]
    assert any(t.startswith("\nGanharam prioridade durante a carga — NÃO mexi") for t in saida)
    assert "  dg054: a Tabela diz .sp; o produto ficou com .ci" in saida
    copia = (
        await db.execute(text(f'SELECT sku_base FROM "{SCHEMA}"."{COPIA}" ORDER BY sku_base'))
    ).scalars()
    assert list(copia) == ["dg052", "dg053", "dg115"]


async def test_depois_da_carga_o_robo_le_o_mesmo_mapa_de_antes(db: AsyncSession, cena):
    """A carga grava exatamente o que o mapa de hoje (a Tabela) dava, menos o .us e o conflito
    (que o robô de hoje também não usava: o .us trocaria o usado pelo novo)."""
    from app.services import prioridade_estoque as prio

    await carga.rodar(db, gravar=True, saida=lambda _t: None, dia=DIA)
    assert await prio._mapa_prioridades(db) == {
        "dg052": "sp",
        "dg053": "sp",
        "dg054": "sp",
        "dg115": "sp",
        "a019": "pi",
    }
