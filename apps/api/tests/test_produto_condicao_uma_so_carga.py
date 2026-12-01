# ruff: noqa: S608 — o schema e a tabela da cópia são os do teste (conftest), não do usuário.
"""M-201 item 1 (30/11/2026): a carga única que deixa UMA Condição só
(scripts/produto_condicao_uma_so_carga).

- SIMULAR (o padrão) só lê: nenhum comando de escrita vai ao banco; a conexão da linha de comando
  abre com `default_transaction_read_only=on` (o banco recusa escrita).
- Regra 1: AVULSO e SALVADO/AVARIAD* no nome + Avulso e Salvado gravados → só Salvado (a outra a
  mais sai junto); vale para ativo, inativo, excluído no Bling e o código que só tem o nome no
  products_audit.
- Regra 2: fora disso, 2+ condições: a regra pelo nome dá uma das gravadas → só ela; senão não
  mexe e lista (nome sem AVULSO/SALVADO, nome que diz uma que não está gravada, sem nome, tags
  com nomes que dizem condições diferentes).
- GRAVAR: a cópia (tabela com a data, 'sai'/'fica') antes, a gravação pelo caminho do PUT, sem
  Histórico (carga sem pessoa) e com o criado_por da linha que fica; IDEMPOTENTE.
- GRAVAR confere JÁ COM A TRAVA (revisão de 30/11, achado 1): o produto que alguém mudou entre a
  leitura do plano e a trava não é mexido nem copiado e vai para a lista "Mudaram durante a carga".
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.config import get_settings
from app.models import (
    HistoricoAlteracao,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegraCondicao,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_TAG_ENVIO
from app.services import produto_condicao as pcond
from scripts import produto_condicao_uma_so_carga as carga

TAGS = (".ci", ".ra", ".sp")
DIA = date(2026, 11, 30)
COPIA = "produto_regra_condicoes_backup_m201_20261130"
SCHEMA = get_settings().database_schema

# (sku, nome, situação) — os nomes são do jeito dos da produção.
PRODUTOS = [
    ("z2819", "Uranyx F110L 8.128 - Preto AVULSO SALVADO", "A"),
    ("z2817.mala", "Mala Chanfrada M3 tamanho 24 - Branca AVULSO SALVADO", "A"),
    ("zABS-03", "Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12 AVULSO SALVADO", "A"),
    ("z0292.mala", "Mala Chanfrada M3 tamanho 24 - Prata AVULSO SALVADO", "E"),
    ("z0500", "Mala Sinal P8 tamanho 24 - Preto AVULSO AVARIADA", "I"),
    ("z0510", "Uranyx C3 16.128 - Dourado AVULSO SALVADO", "A"),  # três gravadas
    ("z0600", "Uranyx C2 16.128 - Dourado AVULSO", "A"),  # Avulso + Novo → Avulso
    ("dg019.ra", "Uranyx A17 Pro Max 12.64 - Preto", "A"),  # Novo + Salvado, nome sem nada
    ("z0700", "Mala Lisa M2 tamanho 20 - Prata SALVADO", "A"),  # Avulso + Novo, nome Salvado
    ("b050.ra", "Mala B AVULSO", "A"),  # as tags dizem coisas diferentes
    ("b050.sp", "Mala B SALVADO", "A"),
    ("z0900", "Uranyx F105 12.64 - Preto AVULSO SALVADO", "A"),  # uma só gravada: fora
]
# Só no products_audit (o DaVinci apagou o produto): o nome mais novo vale.
AUDIT = [
    ("z0317.mala", "Mala Arco P2 tamanho 14 - Rose Gold AVULSO", datetime(2026, 10, 1, tzinfo=UTC)),
    (
        "Z0317.mala",
        "Mala Arco P2 tamanho 14 - Rose Gold (DT - PPDT804 - DT02) AVULSO SALVADO",
        datetime(2026, 11, 1, tzinfo=UTC),
    ),
    (
        "z2819",
        "nome antigo de um produto que existe: não é usado",
        datetime(2026, 11, 2, tzinfo=UTC),
    ),
]
# chave → condições gravadas
GRAVADAS = {
    "z2819": ("Avulso", "Salvado"),
    "z2817.mala": ("Avulso", "Salvado"),
    "zabs-03": ("Avulso", "Salvado"),
    "z0292.mala": ("Avulso", "Salvado"),
    "z0317.mala": ("Avulso", "Salvado"),
    "z0500": ("Avulso", "Salvado"),
    "z0510": ("Avulso", "Novo", "Salvado"),
    "z0600": ("Avulso", "Novo"),
    "dg019": ("Novo", "Salvado"),
    "z0700": ("Avulso", "Novo"),
    "b050": ("Avulso", "Salvado"),
    "z0800": ("Avulso", "Salvado"),  # sem nome em lugar nenhum
    "z0900": ("Avulso",),
    "a001": ("Novo",),
}
MUDAM = {
    "z2819": "Salvado",
    "z2817.mala": "Salvado",
    "zabs-03": "Salvado",
    "z0292.mala": "Salvado",
    "z0317.mala": "Salvado",
    "z0500": "Salvado",
    "z0510": "Salvado",
    "z0600": "Avulso",
}
FICAM = {
    "b050": "tags do mesmo código com nomes que dizem condições diferentes: não mexo",
    "dg019": "o nome não diz AVULSO nem SALVADO/AVARIADO: não mexo",
    "z0700": "o nome diz Salvado, que não está entre as gravadas: não mexo",
    "z0800": "sem nome no DaVinci (nem em products nem em products_audit): não mexo",
}


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    dono = await make_user(role=UserRole.ADMIN)
    pessoa = await make_user(role=UserRole.ADMIN)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    cond = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([tag, cond])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    condicoes = {n: ProdutoCadastro(tipo_id=cond.id, nome=n) for n in ("Avulso", "Novo", "Salvado")}
    db.add_all(condicoes.values())
    await db.flush()
    db.add_all(
        Product(user_id=dono.id, sku=sku, name=nome, situacao=sit) for sku, nome, sit in PRODUTOS
    )
    db.add_all(
        ProdutoRegraCondicao(sku_base=base, condicao_id=condicoes[n].id, criado_por=pessoa.id)
        for base, nomes in GRAVADAS.items()
        for n in nomes
    )
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{SCHEMA}".products_audit (id bigserial PRIMARY KEY, '
            "deleted_at timestamptz NOT NULL DEFAULT now(), sku text, name text)"
        )
    )
    for sku, nome, quando in AUDIT:
        await db.execute(
            text(
                f'INSERT INTO "{SCHEMA}".products_audit (sku, name, deleted_at) '
                "VALUES (:sku, :nome, :quando)"
            ),
            {"sku": sku, "nome": nome, "quando": quando},
        )
    await db.commit()
    yield SimpleNamespace(dono=dono, pessoa=pessoa, cond=condicoes)
    await db.rollback()
    await db.execute(text(f'DROP TABLE IF EXISTS "{SCHEMA}".products_audit'))
    await db.execute(text(f'DROP TABLE IF EXISTS "{SCHEMA}"."{COPIA}"'))
    await db.commit()


async def _marcadas(db: AsyncSession) -> dict[str, tuple[str, ...]]:
    rows = (
        await db.execute(
            select(ProdutoRegraCondicao.sku_base, ProdutoCadastro.nome)
            .join(ProdutoCadastro, ProdutoCadastro.id == ProdutoRegraCondicao.condicao_id)
            .order_by(ProdutoRegraCondicao.sku_base, ProdutoCadastro.nome)
        )
    ).all()
    out: dict[str, tuple[str, ...]] = {}
    for base, nome in rows:
        out[base] = (*out.get(base, ()), nome)
    return out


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


# ================================================================ simular


async def test_simular_nao_grava_nada_e_mostra_o_plano(db: AsyncSession, cena):
    saida: list[str] = []
    with _Comandos() as comandos:
        plano, feito = await carga.rodar(db, gravar=False, saida=saida.append)
    assert comandos.sql and set(comandos.sql) <= {"SELECT"}, Counter(comandos.sql)
    assert feito == Counter()
    assert await _marcadas(db) == {b: tuple(sorted(n)) for b, n in GRAVADAS.items()}
    # Só os de 2+ entram no plano (z0900 e a001 têm uma só).
    assert sorted(p.base for p in plano.produtos) == sorted(set(MUDAM) | set(FICAM))
    assert {p.base: p.fica.nome for p in plano.mudam} == MUDAM
    assert {p.base: p.motivo for p in plano.ficam} == FICAM
    regras = {p.base: p.regra for p in plano.mudam}
    assert regras["z0600"] == carga.REGRA_NOME
    assert {b for b, r in regras.items() if r == carga.REGRA_AVULSO_SALVADO} == set(MUDAM) - {
        "z0600"
    }
    sit = {p.base: p.situacao for p in plano.produtos}
    assert (sit["z2819"], sit["z0292.mala"], sit["z0500"], sit["z0317.mala"]) == (
        "A",
        "E",
        "I",
        "-",
    )
    assert sit["z0800"] == ""
    # O nome do products_audit: o mais novo, só para quem não tem produto na tabela.
    z0317 = next(p for p in plano.produtos if p.base == "z0317.mala")
    assert z0317.nomes == [
        (
            "Z0317.mala",
            "Mala Arco P2 tamanho 14 - Rose Gold (DT - PPDT804 - DT02) AVULSO SALVADO",
            "-",
        )
    ]
    assert plano.totais["com 2 ou mais condições gravadas"] == 12
    assert plano.totais["mudam (total)"] == 8
    assert plano.totais["mudam — ativo"] == 5  # z2819, z2817.mala, zabs-03, z0510, z0600
    assert plano.totais["mudam — inativo"] == 1
    assert plano.totais["mudam — excluído no Bling"] == 1
    assert plano.totais["mudam — fora da tabela"] == 1
    assert plano.totais["ficam como estão (lista para o dono)"] == 4
    # O texto.
    assert saida[0].startswith("M-201 — Condição com um valor só: SIMULAÇÃO, nada é gravado")
    assert saida[-1] == "\nSIMULAÇÃO — nada foi gravado. Para gravar: --gravar"
    assert (
        "  z2819 (ativo): Avulso, Salvado → Salvado — Uranyx F110L 8.128 - Preto AVULSO SALVADO"
    ) in saida
    assert "  z0510 (ativo): Avulso, Novo, Salvado → Salvado — " + PRODUTOS[5][1] in saida
    assert "  z0600 (ativo): Avulso, Novo → Avulso — Uranyx C2 16.128 - Dourado AVULSO" in saida
    assert (
        "  b050 (ativo): Avulso, Salvado → não mexo — Mala B AVULSO | Mala B SALVADO"
        f" [{FICAM['b050']}]"
    ) in saida
    assert f"  z0800 (sem nome): Avulso, Salvado → não mexo — (sem nome) [{FICAM['z0800']}]" in (
        saida
    )


async def test_a_conexao_da_simulacao_e_so_leitura(db: AsyncSession, cena, capsys):
    # A linha de comando sem opção: simula, por uma conexão que o banco não deixa gravar.
    await carga._rodar(carga._argumentos([]))
    fora = capsys.readouterr().out
    assert (
        "SIMULAÇÃO, nada é gravado" in fora and "z2819 (ativo): Avulso, Salvado → Salvado" in fora
    )
    assert await _marcadas(db) == {b: tuple(sorted(n)) for b, n in GRAVADAS.items()}
    engine = carga._engine_so_leitura()
    try:
        async with engine.connect() as conn:
            with pytest.raises(Exception, match="read-only"):
                await conn.execute(
                    text(f'DELETE FROM "{SCHEMA}".produto_regra_condicoes WHERE false')
                )
    finally:
        await engine.dispose()
    with pytest.raises(SystemExit):
        carga._argumentos(["--simular", "--gravar"])


# ================================================================ gravar


async def test_gravar_guarda_a_copia_grava_pelo_caminho_do_put_e_e_idempotente(
    db: AsyncSession, cena
):
    saida: list[str] = []
    plano, feito = await carga.rodar(db, gravar=True, saida=saida.append, dia=DIA)
    assert feito["produtos gravados"] == 8
    assert feito["linhas na cópia"] == 2 * 7 + 3
    depois = await _marcadas(db)
    for base, fica in MUDAM.items():
        assert depois[base] == (fica,), base
    for base in FICAM:
        assert depois[base] == tuple(sorted(GRAVADAS[base])), f"{base}: não mexeu"
    assert depois["z0900"] == ("Avulso",) and depois["a001"] == ("Novo",)
    assert f"\nGravado. Cópia das linhas em {COPIA} (17 linhas)." in saida
    # A cópia: todas as linhas dos que mudaram, com 'sai'/'fica', quem e quando marcou.
    copia = (
        await db.execute(
            text(
                f'SELECT sku_base, condicao_nome, acao, criado_por FROM "{SCHEMA}"."{COPIA}" '
                "ORDER BY sku_base, condicao_nome"
            )
        )
    ).all()
    assert [(b, n, a) for b, n, a, _ in copia if b in ("z0510", "z0600")] == [
        ("z0510", "Avulso", "sai"),
        ("z0510", "Novo", "sai"),
        ("z0510", "Salvado", "fica"),
        ("z0600", "Avulso", "fica"),
        ("z0600", "Novo", "sai"),
    ]
    assert {r[3] for r in copia} == {cena.pessoa.id}
    assert {r[0] for r in copia} == set(MUDAM)
    # A linha que fica continua com quem a marcou; nada no Histórico (carga sem pessoa).
    criado_por = (
        await db.execute(
            select(ProdutoRegraCondicao.criado_por).where(ProdutoRegraCondicao.sku_base == "z2819")
        )
    ).scalar_one()
    assert criado_por == cena.pessoa.id
    historico = (
        await db.execute(
            select(HistoricoAlteracao).where(HistoricoAlteracao.tabela == "produto_regra_condicoes")
        )
    ).all()
    assert historico == []
    # De novo: nada muda, nenhuma cópia nova; os "ficam" continuam listados.
    saida2: list[str] = []
    plano2, feito2 = await carga.rodar(db, gravar=True, saida=saida2.append, dia=DIA)
    assert plano2.mudam == [] and feito2 == Counter()
    assert {p.base for p in plano2.ficam} == set(FICAM)
    assert saida2[-1] == "\nNada a gravar (nenhum produto muda): nenhuma cópia criada."
    n = (await db.execute(text(f'SELECT count(*) FROM "{SCHEMA}"."{COPIA}"'))).scalar_one()
    assert n == 17
    assert await _marcadas(db) == depois


async def test_desfazer_pela_copia_volta_ao_que_era(db: AsyncSession, cena):
    antes = await _marcadas(db)
    await carga.rodar(db, gravar=True, saida=lambda _t: None, dia=DIA)
    await db.execute(
        text(
            f'INSERT INTO "{SCHEMA}".produto_regra_condicoes (sku_base, condicao_id, criado_por, '
            f'criado_em) SELECT sku_base, condicao_id, criado_por, criado_em FROM "{SCHEMA}".'
            f"\"{COPIA}\" WHERE acao = 'sai' ON CONFLICT DO NOTHING"
        )
    )
    await db.commit()
    assert await _marcadas(db) == antes


async def test_gravar_nao_mexe_no_produto_que_mudou_entre_o_plano_e_a_trava(
    db: AsyncSession, cena, monkeypatch
):
    # Revisão de 30/11, achado 1: depois da leitura do plano e antes da vez do z2819, um
    # administrador desmarca o Salvado no cadastro (o mesmo caminho do PUT condicao_desmarcar, em
    # outra conexão) e o produto fica só com Avulso. Antes a carga tirava o Avulso e marcava de novo
    # o Salvado (sem criado_por), desfazendo a escolha da pessoa; a cópia dizia sai=Avulso /
    # fica=Salvado e o desfazer deixava as duas. Agora: não mexe, não copia e lista.
    planejar = carga.planejar

    async def planejar_e_alguem_grava(session: AsyncSession) -> carga.Plano:
        plano = await planejar(session)
        async with _db.SessionLocal() as outra:
            assert await pcond.gravar_condicoes(
                outra, "z2819", ator=cena.dono.id, desmarcar=cena.cond["Salvado"].id
            )
            await outra.commit()
        return plano

    monkeypatch.setattr(carga, "planejar", planejar_e_alguem_grava)
    saida: list[str] = []
    plano, feito = await carga.rodar(db, gravar=True, saida=saida.append, dia=DIA)
    depois = await _marcadas(db)
    assert depois["z2819"] == ("Avulso",), "a escolha da pessoa fica"
    assert feito["produtos gravados"] == 7
    assert feito["linhas na cópia"] == 17 - 2
    assert feito[carga.ROTULO_MUDARAM] == 1
    assert [p.base for p in plano.mudaram] == ["z2819"]
    assert "z2819" not in {p.base for p in plano.mudam} | {p.base for p in plano.ficam}
    for base, fica in MUDAM.items():
        if base != "z2819":
            assert depois[base] == (fica,), base
    assert (
        "  z2819 (ativo): o plano viu Avulso, Salvado; na hora de gravar, Avulso — "
        "Uranyx F110L 8.128 - Preto AVULSO SALVADO"
    ) in saida
    assert any(t.startswith("\nMudaram durante a carga — NÃO mexi") for t in saida)
    # A cópia não tem o z2819: o desfazer não mexe nele.
    copia = (
        await db.execute(text(f'SELECT DISTINCT sku_base FROM "{SCHEMA}"."{COPIA}"'))
    ).scalars()
    assert set(copia) == set(MUDAM) - {"z2819"}
    await db.execute(
        text(
            f'INSERT INTO "{SCHEMA}".produto_regra_condicoes (sku_base, condicao_id, criado_por, '
            f'criado_em) SELECT sku_base, condicao_id, criado_por, criado_em FROM "{SCHEMA}".'
            f"\"{COPIA}\" WHERE acao = 'sai' ON CONFLICT DO NOTHING"
        )
    )
    await db.commit()
    assert (await _marcadas(db))["z2819"] == ("Avulso",)


async def test_gravar_quando_todos_mudaram_no_meio_nao_grava_nada(
    db: AsyncSession, cena, monkeypatch
):
    # Todos os que mudariam foram mexidos por alguém entre o plano e a trava: nada é gravado e
    # nenhuma cópia é criada.
    planejar = carga.planejar

    async def planejar_e_alguem_grava(session: AsyncSession) -> carga.Plano:
        plano = await planejar(session)
        async with _db.SessionLocal() as outra:
            for p in plano.mudam:
                assert await pcond.gravar_condicoes(
                    outra, p.base, ator=cena.dono.id, lista={p.condicoes[0].id}
                )
            await outra.commit()
        return plano

    monkeypatch.setattr(carga, "planejar", planejar_e_alguem_grava)
    saida: list[str] = []
    plano, feito = await carga.rodar(db, gravar=True, saida=saida.append, dia=DIA)
    assert feito == Counter({carga.ROTULO_MUDARAM: 8})
    assert {p.base for p in plano.mudaram} == set(MUDAM) and plano.mudam == []
    assert saida[-1] == "\nNada gravado: todos mudaram durante a carga; nenhuma cópia criada."
    existe = (
        await db.execute(text("SELECT to_regclass(:t)"), {"t": f'"{SCHEMA}"."{COPIA}"'})
    ).scalar()
    assert existe is None
