"""07/12/2026 (M-618): o produto excluído no cadastro do ERP fica "E" na cópia products.

Pedido do dono (Prévia 113): "Não pode acontecer de apagar um produto na tabela de produto e eles
continuarem ativos em outras tabelas, pois as tabelas são reflexo da tabela de produto."

- A função pública da parte da M-617 (`marcar_na_copia`): só os códigos "deleted" no cadastro do
  ERP (conferido na hora, pela leitura da M-615; com a tag, sem diferenciar maiúscula: dg115.ci ≠
  dg115.sp) ficam "E", todas as linhas do código; o resto não muda; nada é apagado; idempotente;
  com a chave desligada (o padrão) ou `simular`, só simula; o cadastro fora do ar: nada muda.
- O efeito nas lojas (anúncios vivos, os que vão a 0, unidades, estoque somado por família).
- A trava (item 2): a sincronização, o refresh do Bling e a leitura diária não tiram o "E" (nem
  reativam o "I") do código "deleted"; o código que não está "deleted" muda como antes.
- A limpeza única (scripts/produtos_excluidos_copia_m618): simula por conexão só de leitura;
  --gravar grava, e rodar de novo não muda nada.
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.models import (
    BackgroundJob,
    BackgroundJobType,
    Integration,
    IntegrationPlatform,
    Product,
    ProductLink,
)
from app.security.cipher import encrypt_json
from app.services import bling_produtos_novos as novos
from app.services import produto_excluido_copia as copia
from app.services import refresh_bling_stock as refresh
from app.services.pricing import linhas_do_cadastro_leitura as leitura
from scripts import produtos_excluidos_copia_m618 as script
from tests.conftest import TEST_SCHEMA
from tests.test_sku_excluido_zera import _H


def _erp(*pares: tuple[str, str]) -> list[leitura.ProdutoErp]:
    """O cadastro do ERP como o CSV de produtos chega: (código, situação)."""
    return [
        leitura.ProdutoErp(sku=sku, nome=f"Produto {sku}", tipo="simple", situacao=situacao)
        for sku, situacao in pares
    ]


class _Cadastro:
    """O cadastro do ERP que a M-618 lê (`produto_excluido_copia._cadastro`); None = falhou."""

    def __init__(self) -> None:
        self.produtos: list[leitura.ProdutoErp] | None = []
        self.leituras = 0

    async def __call__(self) -> list[leitura.ProdutoErp] | None:
        self.leituras += 1
        return self.produtos


@pytest.fixture
def cadastro(monkeypatch: pytest.MonkeyPatch) -> _Cadastro:
    c = _Cadastro()
    monkeypatch.setattr(copia, "_cadastro", c)
    return c


@pytest.fixture
def envios(monkeypatch: pytest.MonkeyPatch) -> list[list[tuple]]:
    """O envio do 0 às lojas (fila de sync) fica registrado aqui, sem fila de verdade."""
    feitos: list[list[tuple]] = []

    async def _enfileirar(session, lista):
        feitos.append(list(lista))
        return len(lista)

    monkeypatch.setattr(copia, "_enfileirar", _enfileirar)
    return feitos


def _chave(monkeypatch: pytest.MonkeyPatch, valor: bool) -> None:
    monkeypatch.setattr(get_settings(), "copia_marca_excluido_do_erp", valor)


async def _integracao(db: AsyncSession, dono, plataforma, *, arquivada=False) -> Integration:
    integ = Integration(
        user_id=dono.id,
        platform=plataforma,
        name=f"{plataforma.value} {uuid4().hex[:4]}",
        status="active",
        credentials=encrypt_json({"access_token": "x"}),
        archived_at=datetime.now(UTC) if arquivada else None,
    )
    db.add(integ)
    await db.flush()
    return integ


def _produto(dono, sku: str, situacao: str | None = "A", stock: int = 0, bpid=None) -> Product:
    return Product(
        user_id=dono.id,
        sku=sku,
        name=f"Produto {sku}",
        situacao=situacao,
        formato="S",
        stock=stock,
        bling_product_id=bpid,
    )


def _anuncio(dono, produto, integ, *, stock=None, morto=False) -> ProductLink:
    return ProductLink(
        user_id=dono.id,
        product_id=produto.id,
        integration_id=integ.id,
        platform=integ.platform,
        external_id=uuid4().hex[:10],
        stock=stock,
        morto_desde=datetime.now(UTC) if morto else None,
    )


async def _situacoes(db: AsyncSession) -> dict[tuple[str, str], str | None]:
    db.expire_all()
    return {
        (str(p.user_id), p.sku): p.situacao for p in (await db.execute(select(Product))).scalars()
    }


@pytest.fixture
async def cena(db: AsyncSession, make_user):
    """Dois donos; z2828 "A" com anúncios (ML vivo com 3, Shopee encerrado, conta arquivada,
    vínculo do Bling), Z2828 do outro dono "I"; dg115.ci "I" (excluído) e dg115.sp "A" (não);
    s003 já "E"; b031.20 "A" sem estar excluído; o cadastro: z2828, dg115.ci, s003 e x999 (sem
    linha na cópia) "deleted", o resto ativo."""
    dono = await make_user()
    outro = await make_user()
    ml = await _integracao(db, dono, IntegrationPlatform.ML)
    shopee = await _integracao(db, dono, IntegrationPlatform.SHOPEE)
    velha = await _integracao(db, dono, IntegrationPlatform.MAGALU, arquivada=True)
    bling = await _integracao(db, dono, IntegrationPlatform.BLING)
    z = _produto(dono, "z2828", "A", 3, bpid=111)
    z_outro = _produto(outro, "Z2828 ", "I", 0)
    ci = _produto(dono, "dg115.ci", "I", 0)
    sp = _produto(dono, "dg115.sp", "A", 4)
    s003 = _produto(dono, "S003", "E", 0)
    vivo = _produto(dono, "b031.20", "A", 7)
    db.add_all([z, z_outro, ci, sp, s003, vivo])
    await db.flush()
    db.add_all(
        [
            _anuncio(dono, z, ml, stock=3),
            _anuncio(dono, z, shopee, stock=3, morto=True),
            _anuncio(dono, z, velha, stock=3),
            _anuncio(dono, z, bling, stock=3),
            _anuncio(dono, ci, ml, stock=5),  # o último número sabido; hoje o "I" mostra 0
            _anuncio(dono, sp, shopee, stock=4),
            _anuncio(dono, vivo, ml, stock=7),
        ]
    )
    await db.commit()
    # Os ids em texto: `_situacoes` expira a sessão (o objeto não recarrega fora do greenlet).
    return str(dono.id), str(outro.id)


@pytest.fixture
def erp_da_cena(cadastro: _Cadastro) -> _Cadastro:
    cadastro.produtos = _erp(
        ("z2828", "deleted"),
        ("dg115.ci", "deleted"),
        ("dg115.sp", "active"),
        ("S003", "deleted"),
        ("x999", "deleted"),
        ("b031.20", "active"),
    )
    return cadastro


# ─── a função pública (a parte da M-617) ──────────────────────────────────────


async def test_chave_nasce_desligada():
    assert Settings.model_fields["copia_marca_excluido_do_erp"].default is False


async def test_chave_desligada_so_simula(db, cena, erp_da_cena, envios):
    antes = await _situacoes(db)
    r = await copia.marcar_na_copia(["z2828", "dg115.ci", "dg115.sp", "S003", "x999"])
    assert r["situacao"] == "desligada" and r["chave"] is False
    assert r["a_marcar"] == 3 and r["a_marcar_por_situacao"] == {"A": 1, "I": 2}
    assert r["nao_excluidos"] == ["dg115.sp"]
    assert (r["ja_e"], r["sem_copia"]) == (1, 1)
    assert await _situacoes(db) == antes
    assert envios == []


async def test_simular_nao_grava_mesmo_com_a_chave(db, cena, erp_da_cena, envios, monkeypatch):
    _chave(monkeypatch, True)
    antes = await _situacoes(db)
    r = await copia.marcar_na_copia(["z2828"], simular=True)
    assert r["situacao"] == "simulado" and r["a_marcar"] == 2
    assert await _situacoes(db) == antes
    assert envios == []


async def test_marca_so_os_excluidos_no_cadastro(db, cena, erp_da_cena, envios, monkeypatch):
    dono, outro = cena
    _chave(monkeypatch, True)
    r = await copia.marcar_na_copia(
        ["Z2828", " z2828", "DG115.CI", "dg115.sp", "b031.20", "s003", "x999"]
    )
    assert r["situacao"] == "marcado" and r["marcados"] == 3
    assert r["pedidos"] == 6  # sem repetir, sem diferenciar maiúscula
    assert sorted(r["nao_excluidos"]) == ["b031.20", "dg115.sp"]
    sit = await _situacoes(db)
    # As duas linhas do código (dois donos, maiúscula e espaço diferentes) e o .ci: "E".
    assert sit[(dono, "z2828")] == "E"
    assert sit[(outro, "Z2828 ")] == "E"
    assert sit[(dono, "dg115.ci")] == "E"
    # Outra tag do mesmo número, o código ativo no cadastro e o que já era "E": como estavam.
    assert sit[(dono, "dg115.sp")] == "A"
    assert sit[(dono, "b031.20")] == "A"
    assert sit[(dono, "S003")] == "E"
    # Nada é apagado.
    assert len(sit) == 6
    vinculos = text(f"SELECT count(*) FROM {TEST_SCHEMA}.product_links")  # noqa: S608
    assert (await db.execute(vinculos)).scalar() == 7
    # O envio do 0: só os marcados que têm anúncio vivo (o Z2828 do outro dono não tem).
    assert len(envios) == 1
    assert sorted(sku for _id, _dono, sku in envios[0]) == ["dg115.ci", "z2828"]


async def test_idempotente(db, cena, erp_da_cena, envios, monkeypatch):
    _chave(monkeypatch, True)
    assert (await copia.marcar_na_copia(["z2828"]))["situacao"] == "marcado"
    antes = await _situacoes(db)
    r = await copia.marcar_na_copia(["z2828", "Z2828"])
    assert r["situacao"] == "nada_a_fazer" and r["a_marcar"] == 0 and r["ja_e"] == 1
    assert await _situacoes(db) == antes
    assert len(envios) == 1  # o segundo não manda nada


async def test_aplicar_nao_regrava_o_que_outra_volta_ja_marcou(db, cena, erp_da_cena, envios):
    excluidos = await copia.excluidos_no_cadastro(idade_maxima=0)
    plano = await copia.planejar(db, ["z2828"], excluidos)
    assert len(plano.marcar) == 2
    await db.execute(
        text(f"UPDATE {TEST_SCHEMA}.products SET situacao = 'E' WHERE sku = 'Z2828 '")  # noqa: S608
    )
    feitos = await copia.aplicar(db, plano)
    assert [sku for _i, _d, sku in feitos] == ["z2828"]


async def test_codigo_que_voltou_a_ativo_no_cadastro_nao_muda(
    db, cena, erp_da_cena, envios, monkeypatch
):
    """A M-617 mandou o código, mas antes da vez dele a pessoa restaurou o produto: confere de
    novo na hora e não marca."""
    _chave(monkeypatch, True)
    erp_da_cena.produtos = _erp(("z2828", "active"))
    antes = await _situacoes(db)
    r = await copia.marcar_na_copia(["z2828"])
    assert r["situacao"] == "nada_a_fazer" and r["nao_excluidos"] == ["z2828"]
    assert await _situacoes(db) == antes


async def test_outro_registro_vivo_com_o_mesmo_codigo_nao_e_excluido(
    db, cena, cadastro, envios, monkeypatch
):
    """A regra da M-615: "deleted" com outro registro não excluído do mesmo código não conta."""
    _chave(monkeypatch, True)
    cadastro.produtos = _erp(("Z2828", "deleted"), ("z2828", "active"))
    r = await copia.marcar_na_copia(["z2828"])
    assert r["situacao"] == "nada_a_fazer" and r["nao_excluidos"] == ["z2828"]


async def test_cadastro_fora_do_ar_nada_muda(db, cena, cadastro, envios, monkeypatch):
    _chave(monkeypatch, True)
    cadastro.produtos = None
    antes = await _situacoes(db)
    r = await copia.marcar_na_copia(["z2828"])
    assert r["situacao"] == "erp_fora" and r["situacao"] in copia.TENTA_DE_NOVO
    assert await _situacoes(db) == antes


def _m617_manda_de_novo(situacao: object) -> bool:
    """A regra da M-617 (services/produtos_excluidos._de_novo, no ramo dela): a parte que devolve
    "erro" ou uma situação do acerto da Vendas que tenta de novo volta ao vigia."""
    from app.services.pricing import linhas_do_cadastro_acerto as acerto

    tenta = getattr(acerto, "TENTA_DE_NOVO", (acerto.OCUPADO, acerto.MUDOU, acerto.ERP_FORA))
    return situacao == "erro" or situacao in tenta


async def test_erp_fora_volta_ao_vigia_da_m617_ligada_numa_linha(
    db, cena, cadastro, envios, monkeypatch
):
    """07/12/2026 (M-618, revisão): o ERP não respondeu só na vez da M-618 (a Vendas, depois,
    conseguiu). Devolvia "sem_cadastro", que a M-617 não conhece: o código ficava como visto e
    nunca mais voltava. Agora é o mesmo texto do acerto da Vendas, e o lote volta ao vigia."""
    from app.services.pricing import linhas_do_cadastro_acerto as acerto

    assert copia.ERP_FORA == acerto.ERP_FORA
    for ligada in (False, True):
        _chave(monkeypatch, ligada)
        cadastro.produtos = None
        copia.limpar_cache()
        r = await copia.marcar_na_copia(["z2828"])
        assert _m617_manda_de_novo(r["situacao"]), r
    # O que não precisa de outra volta não volta (senão a M-617 repetiria o lote 30 vezes).
    cadastro.produtos = _erp(("z2828", "deleted"))
    copia.limpar_cache()
    for ligada, esperado in ((False, "desligada"), (True, "marcado"), (True, "nada_a_fazer")):
        _chave(monkeypatch, ligada)
        r = await copia.marcar_na_copia(["z2828"])
        assert r["situacao"] == esperado and not _m617_manda_de_novo(r["situacao"])
    assert not _m617_manda_de_novo((await copia.marcar_na_copia([" "]))["situacao"])


async def test_sem_codigo(cadastro):
    assert (await copia.marcar_na_copia([" ", ""]))["situacao"] == "vazio"
    assert cadastro.leituras == 0


async def test_confere_o_cadastro_de_novo_a_cada_chamada(db, cena, erp_da_cena, envios):
    await copia.marcar_na_copia(["z2828"])
    await copia.marcar_na_copia(["z2828"])
    assert erp_da_cena.leituras == 2


# ─── o efeito nas lojas ───────────────────────────────────────────────────────


async def test_efeito_nos_anuncios(db, cena, erp_da_cena):
    excluidos = await copia.excluidos_no_cadastro(idade_maxima=0)
    plano = await copia.planejar(db, ["z2828", "dg115.ci"], excluidos)
    por_sku = {ln.sku: ln for ln in plano.marcar}
    z = por_sku["z2828"]
    # Vivo = fora do Bling, não encerrado, conta não arquivada: só o do ML. Hoje mostra 3 → 0.
    assert (z.anuncios, z.a_zero, z.unidades, z.ultimo_na_loja) == (1, 1, 3, 3)
    # O "I" com estoque 0 já mostra 0: o anúncio conta, mas não "vai a 0" (o último sabido, 5).
    ci = por_sku["dg115.ci"]
    assert (ci.anuncios, ci.a_zero, ci.unidades, ci.ultimo_na_loja) == (1, 0, 0, 5)
    assert por_sku["Z2828 "].anuncios == 0
    d = plano.como_dict()
    assert (d["anuncios"], d["anuncios_a_zero"], d["unidades_a_zero"], d["ultimo_na_loja"]) == (
        2,
        1,
        3,
        8,
    )


async def test_estoque_somado_por_familia(db, make_user, cadastro, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "estoque_familia_ativo", True)
    monkeypatch.setattr(s, "estoque_familia_prefixos", "")
    dono = await make_user()
    ml = await _integracao(db, dono, IntegrationPlatform.ML)
    ci = _produto(dono, "dg200.ci", "A", 6)
    sp = _produto(dono, "dg200.sp", "A", 1)
    db.add_all([ci, sp])
    await db.flush()
    db.add_all([_anuncio(dono, ci, ml, stock=7), _anuncio(dono, sp, ml, stock=7)])
    await db.commit()
    cadastro.produtos = _erp(("dg200.ci", "deleted"), ("dg200.sp", "active"))
    excluidos = await copia.excluidos_no_cadastro(idade_maxima=0)
    plano = await copia.planejar(db, ["dg200.ci"], excluidos)
    # O anúncio do .ci mostra o total da família (7) e vai a 0; o do .sp deixa de somar as 6.
    (ln,) = plano.marcar
    assert (ln.a_zero, ln.unidades) == (1, 7)
    assert (plano.familia_unidades, plano.familia_anuncios) == (6, 1)


# ─── a trava (item 2) ─────────────────────────────────────────────────────────


async def test_trava_so_segura_o_deleted(cadastro):
    cadastro.produtos = _erp(("DG115.ci", "deleted"), ("dg115.sp", "active"), ("z1", "inactive"))
    assert await copia.segurados(["dg115.CI ", "dg115.sp", "z1", "nao-existe", None]) == {
        "dg115.ci"
    }
    assert await copia.pode_voltar("dg115.sp")
    assert not await copia.pode_voltar("Dg115.Ci")
    assert await copia.segurados([]) == frozenset()


async def test_trava_guarda_o_deleted_e_confere_o_resto(cadastro, monkeypatch):
    cadastro.produtos = _erp(("a1", "deleted"))
    assert await copia.segurados(["a1"]) == {"a1"}
    assert await copia.segurados(["a1"]) == {"a1"}
    assert cadastro.leituras == 1  # o "deleted" guardado segura sem ler de novo
    # Excluído agora há pouco: o guardado diz que não, a trava confere antes de soltar.
    monkeypatch.setattr(copia, "CONFIRMA_SEGUNDOS", -1.0)
    cadastro.produtos = _erp(("a1", "deleted"), ("b2", "deleted"))
    assert await copia.segurados(["b2"]) == {"b2"}
    assert cadastro.leituras == 2


async def test_trava_com_o_cadastro_fora_do_ar(cadastro, monkeypatch):
    cadastro.produtos = None
    assert await copia.segurados(["a1"]) == frozenset()  # sem leitura boa: como antes
    assert await copia.segurados(["a1"]) == frozenset()
    assert cadastro.leituras == 1  # falhou há pouco: não espera o ERP de novo agora
    # Com uma leitura boa antes, a falha usa a última boa.
    copia.limpar_cache()
    cadastro.produtos = _erp(("a1", "deleted"))
    assert await copia.segurados(["a1"]) == {"a1"}
    monkeypatch.setattr(copia, "CACHE_SEGUNDOS", -1.0)
    monkeypatch.setattr(copia, "CONFIRMA_SEGUNDOS", -1.0)
    cadastro.produtos = None
    assert await copia.segurados(["a1", "b2"]) == {"a1"}


async def test_sincronizacao_nao_revive_o_excluido_no_cadastro(monkeypatch, cadastro):
    h = _H(monkeypatch)
    p, _ = h.produto(situacao="E", stock=0)
    p.sku = "z2828"
    cadastro.produtos = _erp(("z2828", "deleted"))
    h.smart = {"stock": 9, "raw": {"id": 1, "situacao": "A"}, "found_via": "direct"}
    await h.run("sequential")
    assert p.situacao == "E"
    assert h.loja.calls == [(IntegrationPlatform.ML, 0, True)]


@pytest.mark.parametrize("mode", ["sequential", "parallel"])
async def test_sincronizacao_revive_quem_nao_esta_excluido(monkeypatch, cadastro, mode):
    """Para o código que não está "deleted" nada muda: volta como antes da M-618."""
    h = _H(monkeypatch)
    p, _ = h.produto(situacao="E", stock=0)
    p.sku = "z2829"
    cadastro.produtos = _erp(("z2828", "deleted"), ("z2829", "active"))
    h.smart = {"stock": 9, "raw": {"id": 1, "situacao": "A"}, "found_via": "direct"}
    await h.run(mode)
    assert p.situacao == "A"
    assert h.loja.calls == [(IntegrationPlatform.ML, 9, False)]


async def test_sincronizacao_achado_por_codigo_nao_revive(monkeypatch, cadastro):
    """Recriado no Bling com outro id: o número do Bling muda, mas o "E" fica."""
    h = _H(monkeypatch)
    p, _ = h.produto(situacao="E", stock=0)
    p.sku = "z2828"
    cadastro.produtos = _erp(("z2828", "deleted"))
    h.smart = {"stock": 6, "raw": {"id": 99}, "found_via": "sku_search", "bling_product_id": 99}
    await h.run("sequential")
    assert p.situacao == "E" and p.bling_product_id == 99
    assert h.loja.calls == [(IntegrationPlatform.ML, 0, True)]


async def test_refresh_do_bling_nao_ressuscita_o_excluido(db, make_user, cadastro):
    dono = await make_user()
    preso = _produto(dono, "z2828", "E", 0, bpid=111)
    volta = _produto(dono, "z2829", "E", 0, bpid=222)
    db.add_all([preso, volta])
    await db.commit()
    cadastro.produtos = _erp(("z2828", "deleted"), ("z2829", "active"))
    job = BackgroundJob(type=BackgroundJobType.SYNC_ALL, created_by=dono.id)
    db.add(job)
    await db.commit()
    resumo = {
        "reconcile_candidates": 0,
        "reconciled_excluido": 0,
        "reconciled_healed": 0,
        "reconciled_resurrected": 0,
    }
    await refresh._reconcile_excluidos(
        db, [object()], {111: preso, 222: volta}, {111, 222}, job, resumo
    )
    await db.refresh(preso)
    await db.refresh(volta)
    assert (preso.situacao, volta.situacao) == ("E", "A")
    assert resumo["reconciled_resurrected"] == 1
    assert resumo["resurrect_segurados_erp"] == ["z2828"]


@pytest.mark.parametrize("antes", ["E", "I"])
async def test_leitura_diaria_nao_reativa_o_excluido(db, make_user, cadastro, antes):
    dono = await make_user()
    preso = _produto(dono, "z2828", antes, 0, bpid=111)
    volta = _produto(dono, "z2829", antes, 0, bpid=222)
    db.add_all([preso, volta])
    await db.commit()
    cadastro.produtos = _erp(("z2828", "deleted"), ("z2829", "active"))
    assert await novos._reativar(db, 111, "z2828") == 0
    assert await novos._reativar(db, 222, "z2829") == 1
    await db.refresh(preso)
    await db.refresh(volta)
    assert (preso.situacao, volta.situacao) == (antes, "A")


# ─── a limpeza única (script) ─────────────────────────────────────────────────


def _csv(*pares: tuple[str, str]) -> str:
    linhas = ["Código;Descrição;Tipo;Situação"]
    linhas += [f"{sku};Produto {sku};simple;{sit}" for sku, sit in pares]
    return "\n".join(linhas) + "\n"


async def test_script_simula_por_conexao_so_leitura(db, cena, tmp_path, capsys):
    antes = await _situacoes(db)
    arquivo = tmp_path / "produtos.csv"
    arquivo.write_text(
        _csv(
            ("z2828", "deleted"),
            ("dg115.ci", "deleted"),
            ("S003", "deleted"),
            ("x999", "deleted"),
            ("dg115.sp", "active"),
        ),
        encoding="utf-8",
    )
    assert await script._rodar(script._argumentos(["--produtos-csv", str(arquivo)])) == 0
    fora = capsys.readouterr().out
    assert "SIMULAÇÃO, nada é gravado" in fora and "Para gravar: --gravar" in fora
    assert 'Códigos "deleted" no cadastro do ERP: 4' in fora
    assert 'passam para "E": 3 linhas (A: 1, I: 2)' in fora
    assert "mostram hoje mais que 0 e vão a 0: 1 anúncios, 3 unidades" in fora
    assert "  z2828; A; 3; 1; 1; 3" in fora
    assert await _situacoes(db) == antes
    engine = script._engine_so_leitura()
    try:
        async with engine.connect() as conn:
            with pytest.raises(Exception, match="read-only"):
                await conn.execute(
                    text(f"UPDATE {TEST_SCHEMA}.products SET situacao = situacao")  # noqa: S608
                )
    finally:
        await engine.dispose()
    with pytest.raises(SystemExit):
        script._argumentos(["--simular", "--gravar"])
    assert not script._argumentos([]).gravar


async def test_script_gravar_marca_e_de_novo_nao_muda(db, cena, envios):
    dono, outro = cena
    cadastro = _erp(("z2828", "deleted"), ("dg115.ci", "deleted"), ("dg115.sp", "active"))
    saida: list[str] = []
    plano, feitos = await script.rodar(db, cadastro, gravar=True, saida=saida.append)
    assert len(feitos) == 3 and 'Gravado: 3 linhas passaram para "E"' in saida
    sit = await _situacoes(db)
    assert sit[(dono, "z2828")] == sit[(outro, "Z2828 ")] == "E"
    assert sit[(dono, "dg115.sp")] == "A"
    assert len(envios) == 1
    plano2, feitos2 = await script.rodar(db, cadastro, gravar=True, saida=lambda _: None)
    assert (plano2.marcar, feitos2) == ([], [])
    assert len(envios) == 1


async def test_script_gravar_sem_envio(db, cena, envios):
    cadastro = _erp(("z2828", "deleted"))
    _plano, feitos = await script.rodar(
        db, cadastro, gravar=True, enviar=False, saida=lambda _: None
    )
    assert len(feitos) == 2 and envios == []


# ─── a rede de segurança (cron de 1 h, só com a chave ligada) ─────────────────


async def test_rede_com_a_chave_desligada_nem_le_o_cadastro(db, cena, erp_da_cena, envios):
    antes = await _situacoes(db)
    assert await copia.rede_de_seguranca() == {"situacao": "desligada", "chave": False}
    assert erp_da_cena.leituras == 0
    assert await _situacoes(db) == antes
    assert envios == []


async def test_rede_pega_o_excluido_enquanto_a_chave_estava_desligada(
    db, cena, erp_da_cena, envios, monkeypatch
):
    """A M-617 mandou o z2828 com a chave desligada ("desligada": não volta ao vigia). Ligada a
    chave, a rede marca todos os excluídos do cadastro que faltam; o resto fica como estava."""
    dono, outro = cena
    assert (await copia.marcar_na_copia(["z2828"]))["situacao"] == "desligada"
    _chave(monkeypatch, True)
    r = await copia.rede_de_seguranca()
    assert r["situacao"] == "marcado" and r["marcados"] == 3
    assert (r["excluidos_no_cadastro"], r["ja_e"], r["sem_copia"]) == (4, 1, 1)
    assert r["nao_excluidos"] == []
    sit = await _situacoes(db)
    assert sit[(dono, "z2828")] == sit[(outro, "Z2828 ")] == sit[(dono, "dg115.ci")] == "E"
    assert (sit[(dono, "dg115.sp")], sit[(dono, "b031.20")], sit[(dono, "S003")]) == ("A", "A", "E")
    assert len(sit) == 6  # nada é apagado
    assert len(envios) == 1
    assert sorted(sku for _id, _dono, sku in envios[0]) == ["dg115.ci", "z2828"]
    # A próxima volta (e a M-617 com o mesmo código) não acha nada: nem grava nem manda de novo.
    antes = await _situacoes(db)
    assert (await copia.rede_de_seguranca())["situacao"] == "nada_a_fazer"
    assert (await copia.marcar_na_copia(["z2828"]))["situacao"] == "nada_a_fazer"
    assert await _situacoes(db) == antes
    assert len(envios) == 1


async def test_rede_mesmo_plano_da_simulacao_do_script(db, cena, erp_da_cena, envios, monkeypatch):
    """O que a simulação do script mostra é o que a rede faz na 1ª volta depois de ligar."""
    saida: list[str] = []
    plano, _ = await script.rodar(db, erp_da_cena.produtos, gravar=False, saida=saida.append)
    assert any("a rede de segurança de 1 h faz esta mesma limpeza" in ln for ln in saida)
    _chave(monkeypatch, True)
    r = await copia.rede_de_seguranca()
    assert r["a_marcar"] == len(plano.marcar) == r["marcados"]
    assert r["codigos"] == [ln.sku for ln in plano.marcar]
    assert (r["anuncios"], r["anuncios_a_zero"], r["unidades_a_zero"]) == (
        plano.anuncios,
        plano.anuncios_a_zero,
        plano.unidades_a_zero,
    )


async def test_rede_com_o_erp_fora_nada_muda(db, cena, cadastro, envios, monkeypatch):
    _chave(monkeypatch, True)
    cadastro.produtos = None
    antes = await _situacoes(db)
    assert (await copia.rede_de_seguranca())["situacao"] == "erp_fora"
    assert await _situacoes(db) == antes
    assert envios == []


async def test_rede_sem_excluido_no_cadastro(db, cena, cadastro, envios, monkeypatch):
    _chave(monkeypatch, True)
    cadastro.produtos = _erp(("z2828", "active"), ("dg115.ci", "inactive"))
    antes = await _situacoes(db)
    assert (await copia.rede_de_seguranca())["situacao"] == "nada_a_fazer"
    assert await _situacoes(db) == antes


def test_rede_agendada_de_hora_em_hora_no_worker_default():
    from app.worker import WorkerSettings

    crons = {c.name: c for c in WorkerSettings.cron_jobs}
    cron = crons["cron:produtos_excluidos_copia_rede"]
    assert (cron.minute, cron.hour, cron.run_at_startup) == (47, None, False)


async def test_rede_no_worker_nunca_levanta(monkeypatch):
    from app import worker

    async def _caiu():
        raise RuntimeError("caiu")

    monkeypatch.setattr(copia, "rede_de_seguranca", _caiu)
    assert await worker.produtos_excluidos_copia_rede({}) == {"situacao": "erro"}


async def test_m618_ligada_na_m617_erp_fora_devolve_o_lote_ao_vigia(monkeypatch):
    # 07/12/2026 (M-618): ligada nas PARTES da M-617. ERP fora na parte da cópia → o lote volta
    # ao vigia (esquecer), mesmo com a Vendas acertada.
    from app.services import produtos_excluidos as pe

    async def _erp_fora(codigos, *, simular=False):
        return {"situacao": copia.ERP_FORA}

    async def _ok(codigos):
        return {"situacao": "ok"}

    esquecidos = []

    async def _esquecer(codigos):
        esquecidos.append(list(codigos))

    monkeypatch.setattr(copia, "marcar_na_copia", _erp_fora)
    monkeypatch.setattr(pe, "vendas", _ok)
    monkeypatch.setattr(pe, "esquecer", _esquecer)
    monkeypatch.setattr(
        pe, "PARTES", (("copia_products", pe.copia_products), ("vendas", pe.vendas))
    )
    out = await pe.depois_da_exclusao(["z2828"])
    assert out["copia_products"]["situacao"] == "erp_fora"
    assert esquecidos == [["z2828"]]
