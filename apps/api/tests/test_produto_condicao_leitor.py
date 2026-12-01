"""Cor e Condição do produto pelo CAMPO (30/11/2026): services/produto_condicao.

- `chave_da_condicao`: Avulso, Novo e Salvado pela chave fixa, reconhecida pelo nome sem acento,
  maiúsculas e espaços nas pontas; qualquer outro nome não tem chave.
- `ler_titulo`: os títulos reais de hoje (cor depois do último traço antes do " + "; a(s)
  última(s) palavra(s); a variante "Branca"; o parêntese do fornecedor que volta no fim; AVULSO/
  SALVADO repetidos no fim) e o que NÃO é cor (o traço do lote, "3kg", cor fora da lista).
- O leitor (`carregar_leitor`): o campo vence o título; sem campo vale o título (AVULSO; SALVADO
  ou AVARIAD*, palavra inteira; M-201: AVULSO + SALVADO é só Salvado); a chave é o sku_base
  (dg019.ra e dg019.sp dividem, o kit tem a sua, tamanho de mala não junta); três consultas, não
  importa quantos produtos.
- A escrita: `marcar_condicao` só acrescenta, é idempotente e, desde a M-201, deixa uma só (o
  produto com outra fica como está); `gravar_condicoes` (a do PUT) recusa a segunda;
  `gravar_cor_se_vazia` não troca cor que existe e ignora cor fora da lista; dentro de transação
  marcada o Histórico registra.
Só dados FALSOS (os títulos são os de exemplo do pedido); nenhuma rede.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.historico.contexto import MARCAR_TRANSACAO
from app.models import (
    HistoricoAlteracao,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    UserRole,
)
from app.models.produto_cadastro import (
    CHAVE_CATEGORIA,
    CHAVE_CONDICAO,
    CHAVE_COR,
    CHAVE_TAG_ENVIO,
)
from app.services import produto_condicao as pc

TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
# A lista oficial de cores de produção (30/11/2026).
CORES = (
    "Amarelo",
    "Azul",
    "Azul Claro",
    "Azul Escuro",
    "Azul Índigo",
    "Azul Petróleo",
    "Azul Tiffany",
    "Bege",
    "Branco",
    "Burgundy",
    "Caqui",
    "Champanhe",
    "Cinza",
    "Cinza Escuro",
    "Coral",
    "Dourado",
    "Laranja",
    "Marrom",
    "Mostarda",
    "Prata",
    "Preto",
    "Rosa",
    "Rose Gold",
    "Roxo",
    "Roxo Escuro",
    "Verde",
    "Verde Claro",
    "Verde Escuro",
    "Vermelho",
)


# ================================================================ a chave da condição (puro)


@pytest.mark.parametrize(
    ("nome", "chave"),
    [
        ("Avulso", "avulso"),
        ("  AVULSO  ", "avulso"),
        ("avulso", "avulso"),
        ("Novo", "novo"),
        ("NOVO", "novo"),
        ("Salvado", "salvado"),
        ("Sálvado", "salvado"),  # sem olhar acento
        ("Avulsos", None),
        ("Usado", None),
        ("Vitrine", None),
        ("Novo de novo", None),
        ("", None),
        (None, None),
    ],
)
def test_chave_da_condicao_pelo_nome_normalizado(nome, chave):
    assert pc.chave_da_condicao(nome) == chave


def test_as_tres_chaves_sao_fixas():
    assert pc.CHAVES == ("avulso", "novo", "salvado")
    assert pc.NOMES_FIXOS == {"avulso": "Avulso", "novo": "Novo", "salvado": "Salvado"}


# ================================================================ o leitor de título (puro)

# (título de hoje, título limpo, cor oficial, como a cor estava escrita, avulso, salvado)
TITULOS_REAIS = [
    (
        "Uranyx A17 Pro Max 12.128 - Vermelho + Relogio",
        "Uranyx A17 Pro Max 12.128 + Relogio",
        "Vermelho",
        "Vermelho",
        False,
        False,
    ),
    (
        "Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14) AVULSO SALVADO",
        "Mala Lisa M2 tamanho 20 (DT - DTLG014 - DT14)",
        "Cinza Escuro",
        "Cinza Escuro",
        True,
        True,
    ),
    ("Uranyx C2 4+256 Roxo AVULSO", "Uranyx C2 4+256", "Roxo", "Roxo", True, False),
    (
        "Uranyx F105 12.64 - Preto + cartão 64GB AVULSO SALVADO AVULSO SALVADO",
        "Uranyx F105 12.64 + cartão 64GB",
        "Preto",
        "Preto",
        True,
        True,
    ),
    ("Fone Uranyx UFB10 - Branco AVULSO", "Fone Uranyx UFB10", "Branco", "Branco", True, False),
    (
        # O traço aqui NÃO é cor.
        "Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12 AVULSO SALVADO",
        "Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12",
        None,
        "",
        True,
        True,
    ),
    (
        "Uranyx A18 Pro Max - S5 Edition 16.128 - Laranja",
        "Uranyx A18 Pro Max - S5 Edition 16.128",
        "Laranja",
        "Laranja",
        False,
        False,
    ),
    (
        # Branca = a cor Branco.
        "Kit Malas Listrada M1 tamanho 12.24 Polegadas - Branca",
        "Kit Malas Listrada M1 tamanho 12.24 Polegadas",
        "Branco",
        "Branca",
        False,
        False,
    ),
    (
        "Mala Sinal P8 tamanho 24 - Preto (OM - PPB012 - Black - Premium - Extensiva / Roda"
        " Removivel)",
        "Mala Sinal P8 tamanho 24 (OM - PPB012 - Black - Premium - Extensiva / Roda Removivel)",
        "Preto",
        "Preto",
        False,
        False,
    ),
    (
        "leite em po danone neoforte 400g AVULSO",
        "leite em po danone neoforte 400g",
        None,
        "",
        True,
        False,
    ),
    (
        # "3kg" não é cor.
        "Bobina Stretch 50cmx0,25 micras - 3kg",
        "Bobina Stretch 50cmx0,25 micras - 3kg",
        None,
        "",
        False,
        False,
    ),
]


@pytest.mark.parametrize(
    ("titulo", "limpo", "cor", "cor_texto", "avulso", "salvado"),
    TITULOS_REAIS,
    ids=[t[0][:40] for t in TITULOS_REAIS],
)
def test_ler_titulo_com_os_titulos_reais(titulo, limpo, cor, cor_texto, avulso, salvado):
    lido = pc.ler_titulo(titulo, CORES)
    assert lido == pc.TituloLido(limpo, cor, cor_texto, avulso, salvado)
    # Preparar a lista uma vez (quem lê muitos títulos) dá o mesmo.
    assert pc.ler_titulo(titulo, pc.preparar_cores(CORES)) == lido


def test_ler_titulo_nunca_trata_como_cor_o_que_nao_esta_na_lista():
    # Sem a cor na lista, nem o traço nem a última palavra viram cor — e o título não é cortado.
    sem = pc.ler_titulo("Uranyx A17 Pro Max 12.128 - Vermelho + Relogio", [])
    assert (sem.cor, sem.limpo) == (None, "Uranyx A17 Pro Max 12.128 - Vermelho + Relogio")
    assert pc.ler_titulo("Capa Turquesa", CORES).cor is None
    assert pc.ler_titulo("Fone - Lilás", CORES).cor is None
    # A variante só vale quando o nome OFICIAL dela está na lista.
    assert pc.ler_titulo("Kit Malas - Branca", ["Preto"]).cor is None
    assert pc.ler_titulo("Kit Malas - Branca", ["Preto", "Branco"]).cor == "Branco"
    # A cor do brinde (depois do " + ") não é a cor do produto.
    assert pc.ler_titulo("Uranyx A17 12.128 + Capa Preto", CORES).cor is None
    # Título vazio.
    assert pc.ler_titulo(None, CORES) == pc.TituloLido("", None, "", False, False)
    assert pc.ler_titulo("   ", CORES).limpo == ""


def test_ler_titulo_ultimas_palavras_a_cor_mais_comprida_primeiro():
    lido = pc.ler_titulo("Mala Lisa M2 Cinza Escuro", CORES)
    assert (lido.cor, lido.cor_texto) == ("Cinza Escuro", "Cinza Escuro")
    assert lido.limpo == "Mala Lisa M2"
    lido = pc.ler_titulo("Fone Azul Petroleo", CORES)  # sem acento no título
    assert (lido.cor, lido.cor_texto, lido.limpo) == ("Azul Petróleo", "Azul Petroleo", "Fone")
    lido = pc.ler_titulo("Mochila Rose Gold AVULSO", CORES)
    assert (lido.cor, lido.avulso, lido.limpo) == ("Rose Gold", True, "Mochila")
    # AVARIADO no fim conta como salvado; AVULSO antes do parêntese também sai.
    lido = pc.ler_titulo("Mala P8 - Preto AVULSO AVARIADO", CORES)
    assert (lido.cor, lido.avulso, lido.salvado, lido.limpo) == ("Preto", True, True, "Mala P8")
    lido = pc.ler_titulo("Mala P8 - Preto AVULSO (OM - PPB012)", CORES)
    assert (lido.cor, lido.avulso, lido.limpo) == ("Preto", True, "Mala P8 (OM - PPB012)")


def test_regra_pelo_nome_e_palavra_inteira_sem_maiusculas():
    assert pc.nome_diz_avulso("leite em po danone neoforte 400g AVULSO")
    assert pc.nome_diz_avulso("Fone avulso Uranyx - Branco")  # em qualquer lugar do nome
    assert not pc.nome_diz_avulso("Kit AVULSOS")
    assert not pc.nome_diz_avulso("DESAVULSO")
    assert not pc.nome_diz_avulso(None)
    # M-201: com SALVADO/AVARIAD* junto, o nome diz só Salvado (a palavra AVULSO continua lá).
    for nome in ("Uranyx F110L 8.128 - Preto AVULSO SALVADO", "Mala X avulso avariada"):
        assert not pc.nome_diz_avulso(nome) and pc.nome_tem_avulso(nome), nome
        assert pc.nome_diz_salvado(nome) and pc.condicao_pelo_nome(nome) == pc.CHAVE_SALVADO
    assert pc.condicao_pelo_nome("Uranyx C2 16.128 - Dourado AVULSO") == pc.CHAVE_AVULSO
    assert pc.condicao_pelo_nome("Mala Sinal P8 AVARIADA") == pc.CHAVE_SALVADO
    # "Novo" nunca sai do nome; sem as palavras, nada.
    for nome in ("Uranyx A17 Novo - Preto", "Uranyx A17 NOVO", "Kit AVULSOS", "", None):
        assert pc.condicao_pelo_nome(nome) is None, nome
    assert pc.nome_diz_salvado("Mala Lisa M2 AVULSO SALVADO")
    assert pc.nome_diz_salvado("Mala avariada na alça")
    assert pc.nome_diz_salvado("Mala AVARIADO")
    assert not pc.nome_diz_salvado("Mala Salvador - Preto")
    assert not pc.nome_diz_salvado("Uranyx C2 4+256 Roxo AVULSO")
    assert not pc.nome_diz_salvado("")


# ================================================================ cenário (banco)


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """Os tipos da 0508 (Tag de envio com as 6 tags), a Cor da 0521 com a lista oficial e a
    Condição da 0522 com Avulso, Novo e Salvado — mais "Vitrine", criada na tela."""
    admin = await make_user(role=UserRole.ADMIN)
    cat = ProdutoCadastroTipo(nome="Categoria", chave=CHAVE_CATEGORIA)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    cor = ProdutoCadastroTipo(nome="Cor", chave=CHAVE_COR)
    cond = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([cat, tag, cor, cond])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    cores = {c: ProdutoCadastro(tipo_id=cor.id, nome=c) for c in CORES}
    condicoes = {
        n: ProdutoCadastro(tipo_id=cond.id, nome=n)
        for n in ("Avulso", "Novo", "Salvado", "Vitrine")
    }
    db.add_all([*cores.values(), *condicoes.values()])
    await db.commit()
    return SimpleNamespace(admin=admin, tipo_cor=cor, tipo_cond=cond, cores=cores, cond=condicoes)


async def _marcar_direto(db: AsyncSession, base: str, *condicoes: ProdutoCadastro) -> None:
    db.add_all(ProdutoRegraCondicao(sku_base=base, condicao_id=c.id) for c in condicoes)
    await db.commit()


async def _marcadas(db: AsyncSession) -> list[tuple[str, str]]:
    rows = (
        await db.execute(
            select(ProdutoRegraCondicao.sku_base, ProdutoCadastro.nome)
            .join(ProdutoCadastro, ProdutoCadastro.id == ProdutoRegraCondicao.condicao_id)
            .order_by(ProdutoRegraCondicao.sku_base, ProdutoCadastro.nome)
        )
    ).all()
    return [tuple(r) for r in rows]


class _Contador:
    """Conta os comandos SQL mandados ao banco durante o bloco."""

    def __init__(self) -> None:
        self.n = 0

    def __enter__(self):
        event.listen(_db.engine.sync_engine, "before_cursor_execute", self._conta)
        return self

    def __exit__(self, *exc):
        event.remove(_db.engine.sync_engine, "before_cursor_execute", self._conta)

    def _conta(self, *args, **kwargs) -> None:
        self.n += 1


# ================================================================ o leitor: campo × título


async def test_campo_vence_o_titulo(db: AsyncSession, cena):
    await _marcar_direto(db, "z0001", cena.cond["Novo"])
    await _marcar_direto(db, "z0002", cena.cond["Avulso"])
    await _marcar_direto(db, "z0003", cena.cond["Avulso"], cena.cond["Salvado"])
    await _marcar_direto(db, "z0004", cena.cond["Vitrine"])  # criada na tela: sem chave
    leitor = await pc.carregar_leitor(db)

    # Marcado Novo: o título diz AVULSO SALVADO e NÃO vale.
    titulo = "Uranyx F105 12.64 - Preto + cartão 64GB AVULSO SALVADO AVULSO SALVADO"
    assert leitor.marcado("z0001") and leitor.condicoes("z0001") == frozenset({"novo"})
    assert not leitor.eh_avulso("z0001", titulo)
    assert not leitor.eh_salvado("z0001", titulo)
    # Marcado Avulso: é avulso mesmo com o título limpo; salvado não (nem com SALVADO no título).
    assert leitor.eh_avulso("z0002", "Fone Uranyx UFB10")
    assert leitor.eh_avulso("z0002")
    assert not leitor.eh_salvado("z0002", "Fone Uranyx UFB10 AVULSO SALVADO")
    # Marcado com os dois.
    assert leitor.condicoes("z0003") == frozenset({"avulso", "salvado"})
    assert leitor.eh_avulso("z0003", "Mala") and leitor.eh_salvado("z0003", "Mala")
    # ALGUMA condição marcada (mesmo sem chave) já faz valer o campo.
    assert leitor.marcado("z0004") and leitor.condicoes("z0004") == frozenset()
    assert not leitor.eh_avulso("z0004", "Fone Uranyx UFB10 - Branco AVULSO")
    assert not leitor.eh_salvado("z0004", "Mala AVARIADA")


async def test_sem_campo_vale_o_titulo(db: AsyncSession, cena):
    await _marcar_direto(db, "z0001", cena.cond["Novo"])  # outro produto: não interfere
    leitor = await pc.carregar_leitor(db)
    assert not leitor.marcado("z0500") and leitor.condicoes("z0500") == frozenset()
    assert leitor.eh_avulso("z0500", "leite em po danone neoforte 400g AVULSO")
    assert not leitor.eh_salvado("z0500", "leite em po danone neoforte 400g AVULSO")
    minusculas = "Mala Lisa M2 tamanho 20 - Cinza Escuro (DT) avulso salvado"
    # M-201: AVULSO + SALVADO no nome = só Salvado (não é mais avulso também).
    assert not leitor.eh_avulso("z0501.sp", minusculas)
    assert leitor.eh_salvado("z0501.sp", minusculas)
    assert leitor.eh_salvado("z0502", "Mala Sinal P8 AVARIADA")
    # Sem sinal no título, ou sem título: nem avulso nem salvado.
    assert not leitor.eh_avulso("dg019.ra", "Uranyx A17 Pro Max 12.128 - Vermelho + Relogio")
    assert not leitor.eh_salvado("dg019.ra", "Uranyx A17 Pro Max 12.128 - Vermelho + Relogio")
    assert not leitor.eh_avulso("dg019.ra") and not leitor.eh_salvado("dg019.ra", None)
    # Palavra inteira.
    assert not leitor.eh_avulso("x1", "Kit AVULSOS") and not leitor.eh_salvado("x1", "Salvador")


async def test_a_chave_e_o_sku_base(db: AsyncSession, cena):
    """dg019.ra e dg019.sp dividem; o kit tem a sua; tamanho de mala não junta."""
    m = await pc.marcar_condicao(db, "dg019.ra", "avulso", None)
    assert (m.sku_base, m.marcadas) == ("dg019", ("avulso",))
    await pc.marcar_condicao(db, "dg019.ra+a020.ra", "salvado", None)
    await pc.marcar_condicao(db, "b001.12.sp", "novo", None)
    await pc.gravar_cor_se_vazia(db, "DG019.SP", "Vermelho", None)
    await pc.gravar_cor_se_vazia(db, "dg019.ra+a020.ra", "Preto", None)
    await db.commit()
    assert await _marcadas(db) == [
        ("b001.12", "Novo"),
        ("dg019", "Avulso"),
        ("dg019+a020", "Salvado"),
    ]
    leitor = await pc.carregar_leitor(db)
    for sku in ("dg019.ra", "dg019.sp", "dg019", " DG019.CI "):
        assert leitor.base(sku) == "dg019"
        assert leitor.condicoes(sku) == frozenset({"avulso"}), sku
        assert leitor.eh_avulso(sku) and not leitor.eh_salvado(sku, "x SALVADO")
        assert leitor.cor(sku) == "Vermelho", sku
    # O kit tem a condição e a cor DELE (não as da peça).
    for kit in ("dg019.ra+a020.ra", "dg019.sp+a020.sp", "dg019+a020"):
        assert leitor.condicoes(kit) == frozenset({"salvado"}), kit
        assert not leitor.eh_avulso(kit) and leitor.eh_salvado(kit)
        assert leitor.cor(kit) == "Preto"
    # A outra peça e o outro tamanho não herdam nada.
    assert not leitor.marcado("a020.ra") and leitor.cor("a020.ra") is None
    assert leitor.condicoes("b001.12") == frozenset({"novo"})
    assert not leitor.marcado("b001.24") and not leitor.marcado("b001")


async def test_leitor_faz_tres_consultas_nao_importa_quantos_produtos(db: AsyncSession, cena):
    for i in range(40):
        await pc.marcar_condicao(db, f"z{i:04d}.sp", "avulso", None)
        await pc.gravar_cor_se_vazia(db, f"z{i:04d}", "Preto", None)
    await db.commit()
    with _Contador() as c:
        leitor = await pc.carregar_leitor(db)
    assert c.n == 3, c.n  # a lista de tags, as condições marcadas e as cores
    assert sum(leitor.eh_avulso(f"z{i:04d}.ra") for i in range(40)) == 40
    assert {leitor.cor(f"z{i:04d}.ci") for i in range(40)} == {"Preto"}
    # Restrito a alguns códigos: as mesmas três consultas, só com eles.
    with _Contador() as c:
        poucos = await pc.carregar_leitor(db, ["z0001.ra", "z0002", "nada.sp"])
    assert c.n == 3, c.n
    assert poucos.eh_avulso("z0001") and poucos.cor("z0002.sp") == "Preto"
    assert not poucos.marcado("z0003") and poucos.cor("z0003") is None
    # Lista vazia: só a consulta das tags.
    with _Contador() as c:
        vazio = await pc.carregar_leitor(db, [])
    assert c.n == 1 and not vazio.marcado("z0001")
    # Quem já leu a lista de tags (os `Cadastros`) passa adiante: ela não é consultada de novo.
    cad = await pc.carregar_cadastros(db)
    with _Contador() as c:
        um = await pc.carregar_leitor(db, ["z0001.ra"], tags=cad.tags)
    assert c.n == 2, c.n
    assert um.tags == cad.tags and um.eh_avulso("z0001.sp") and um.cor("z0001") == "Preto"


# ================================================================ a escrita


async def test_marcar_condicao_so_acrescenta_uma_so_e_e_idempotente(db: AsyncSession, cena):
    um = await pc.marcar_condicao(db, "z0300.sp", "avulso", cena.admin.id)
    assert um == pc.Marcacao("z0300", marcadas=("avulso",))
    assert um.gravou
    # De novo: nada gravado.
    de_novo = await pc.marcar_condicao(db, "z0300.ra", "avulso", cena.admin.id)
    assert de_novo == pc.Marcacao("z0300", ja_tinha=("avulso",)) and not de_novo.gravou
    # M-201: uma só — com o Avulso marcado, Salvado e Novo não entram (a que está fica).
    for outra in ("salvado", "novo"):
        r = await pc.marcar_condicao(db, "z0300", outra, None)
        assert r == pc.Marcacao("z0300", motivo=pc.MOTIVO_JA_TEM_OUTRA) and not r.gravou, outra
    await db.commit()
    assert await _marcadas(db) == [("z0300", "Avulso")]
    quem = (await db.execute(select(ProdutoRegraCondicao.criado_por))).scalars().all()
    assert quem == [cena.admin.id]
    # Uma condição criada na tela (sem chave) também conta como "outra".
    await _marcar_direto(db, "z0301", cena.cond["Vitrine"])
    r = await pc.marcar_condicao(db, "z0301", "avulso", None)
    assert r.motivo == pc.MOTIVO_JA_TEM_OUTRA


async def test_marcar_condicao_recusa_o_que_nao_serve(db: AsyncSession, cena):
    for ruim in ("", "   ", "a++b", ".ra"):
        r = await pc.marcar_condicao(db, ruim, "avulso", None)
        assert (r.sku_base, r.motivo, r.gravou) == (None, "codigo_invalido", False), ruim
    with pytest.raises(ValueError, match="vitrine"):
        await pc.marcar_condicao(db, "z0300", "vitrine", None)
    # A condição saiu de Cadastros › Produtos (banco sem a carga): nada gravado para ela.
    await db.delete(cena.cond["Salvado"])
    await db.commit()
    r = await pc.marcar_condicao(db, "z0300", "salvado", None)
    assert (r.marcadas, r.sem_cadastro) == ((), ("salvado",))
    await db.commit()
    assert await _marcadas(db) == []


async def test_gravar_condicoes_uma_so_trava_e_desmarcar_sempre_pode(db: AsyncSession, cena):
    """A gravação do PUT (M-201): lista com 0 ou 1; marcar por cima de outra é recusado; desmarcar
    pode, também no produto que tem duas de antes; nada de commit."""
    av, sv, nv = (cena.cond[n].id for n in ("Avulso", "Salvado", "Novo"))
    assert await pc.gravar_condicoes(db, "z0400", ator=cena.admin.id, lista={sv})
    assert not await pc.gravar_condicoes(db, "z0400", ator=None, lista={sv}), "já estava"
    with pytest.raises(pc.CondicaoUmaSoError, match="Escolha uma condição só."):
        await pc.gravar_condicoes(db, "z0400", ator=None, lista={sv, av})
    with pytest.raises(pc.CondicaoUmaSoError):
        await pc.gravar_condicoes(db, "z0400", ator=None, marcar=av)
    assert not await pc.gravar_condicoes(db, "z0400", ator=None, marcar=sv), "a mesma: nada"
    assert await pc.gravar_condicoes(db, "z0400", ator=None, marcar=av, desmarcar=sv)
    assert await pc.gravar_condicoes(db, "z0400", ator=None, lista={nv})
    await db.commit()
    assert await _marcadas(db) == [("z0400", "Novo")]
    # As duas de antes: desmarcar uma deixa a outra; a lista com uma troca as duas.
    for c in ("Avulso", "Salvado"):
        await _marcar_direto(db, "z0401", cena.cond[c])
        await _marcar_direto(db, "z0402", cena.cond[c])
    with pytest.raises(pc.CondicaoUmaSoError):
        await pc.gravar_condicoes(db, "z0401", ator=None, marcar=nv)
    assert await pc.gravar_condicoes(db, "z0401", ator=None, desmarcar=av)
    assert await pc.gravar_condicoes(db, "z0402", ator=None, lista={sv})
    assert await pc.gravar_condicoes(db, "z0402", ator=None, lista=set())
    await db.rollback()
    assert await _marcadas(db) == [
        ("z0400", "Novo"),
        ("z0401", "Avulso"),
        ("z0401", "Salvado"),
        ("z0402", "Avulso"),
        ("z0402", "Salvado"),
    ], "não faz commit: quem chama decide"


async def test_gravar_cor_se_vazia_nao_troca_e_ignora_cor_fora_da_lista(db: AsyncSession, cena):
    r = await pc.gravar_cor_se_vazia(db, "dg050.ra", "vermelho", cena.admin.id)  # sem maiúsculas
    assert r == pc.CorGravada(True, "gravada", "dg050", "Vermelho")
    # Já tem cor: fica a que estava (também por outra tag do mesmo produto).
    r = await pc.gravar_cor_se_vazia(db, "dg050.sp", "Preto", None)
    assert r == pc.CorGravada(False, "ja_tem_cor", "dg050", "Vermelho")
    r = await pc.gravar_cor_se_vazia(db, "dg050.ra", "Vermelho", None)
    assert (r.gravou, r.motivo) == (False, "ja_tem_cor")
    # Cor fora da lista (nem a variante feminina, que é coisa do leitor de título): ignorada.
    for fora in ("Turquesa", "Branca", "Cinza Claro"):
        r = await pc.gravar_cor_se_vazia(db, "dg051.ra", fora, None)
        assert r == pc.CorGravada(False, "cor_fora_da_lista", "dg051"), fora
    assert (await pc.gravar_cor_se_vazia(db, "dg051", "  ", None)).motivo == "sem_cor"
    assert (await pc.gravar_cor_se_vazia(db, "dg051", None, None)).motivo == "sem_cor"
    assert (await pc.gravar_cor_se_vazia(db, "a++b", "Preto", None)).motivo == "codigo_invalido"
    # Um nome que existe em OUTRO tipo (a condição "Novo") não é cor.
    assert (await pc.gravar_cor_se_vazia(db, "dg051", "Novo", None)).motivo == "cor_fora_da_lista"
    await db.commit()
    regras = (await db.execute(select(ProdutoRegra))).scalars().all()
    assert [(x.sku_base, x.cor_id, x.atualizado_por) for x in regras] == [
        ("dg050", cena.cores["Vermelho"].id, cena.admin.id)
    ]


async def test_gravar_cor_preenche_a_linha_que_ja_existe_sem_mexer_no_resto(db: AsyncSession, cena):
    db.add(ProdutoRegra(sku_base="dg060", margem_min=Decimal("0.12"), duimp_padrao="DUIMP X"))
    await db.commit()
    r = await pc.gravar_cor_se_vazia(db, "dg060.sp", "Azul Índigo", cena.admin.id)
    assert r == pc.CorGravada(True, "gravada", "dg060", "Azul Índigo")
    await db.commit()
    regra = await db.get(ProdutoRegra, "dg060", populate_existing=True)
    assert (regra.margem_min, regra.duimp_padrao) == (Decimal("0.1200"), "DUIMP X")
    assert (regra.cor_id, regra.atualizado_por) == (cena.cores["Azul Índigo"].id, cena.admin.id)


async def test_escrita_nao_faz_commit_quem_chama_decide(db: AsyncSession, cena):
    await pc.marcar_condicao(db, "z0700", "avulso", None)
    await pc.gravar_cor_se_vazia(db, "z0700", "Preto", None)
    await db.rollback()
    assert await _marcadas(db) == []
    assert (await db.execute(select(ProdutoRegra))).first() is None


async def test_dentro_de_transacao_marcada_o_historico_registra(db: AsyncSession, cena):
    """O gatilho do banco é o mesmo do PUT: com a transação marcada (o pedido de uma pessoa) cada
    marca e a cor viram linha do Histórico, com quem fez; sem marca (script, robô) nada."""
    await pc.marcar_condicao(db, "z0800", "avulso", None)  # sem marca: fora do Histórico
    await db.commit()
    await db.execute(MARCAR_TRANSACAO, {"ator": str(cena.admin.id), "req": str(uuid4())})
    await pc.marcar_condicao(db, "z0801.sp", "avulso", cena.admin.id)
    await pc.marcar_condicao(db, "z0801.sp", "avulso", cena.admin.id)  # nada novo
    await pc.marcar_condicao(db, "z0801.sp", "salvado", cena.admin.id)  # outra: nada (M-201)
    # A troca pelo caminho do PUT: sai Avulso, entra Salvado.
    await pc.gravar_condicoes(db, "z0801", ator=cena.admin.id, lista={cena.cond["Salvado"].id})
    await pc.gravar_cor_se_vazia(db, "z0801.sp", "Preto", cena.admin.id)
    await db.commit()
    alteracoes = (
        (await db.execute(select(HistoricoAlteracao).order_by(HistoricoAlteracao.id)))
        .scalars()
        .all()
    )
    assert [(a.tabela, a.operacao, a.rotulo) for a in alteracoes] == [
        ("produto_regra_condicoes", "I", "z0801"),
        ("produto_regra_condicoes", "D", "z0801"),
        ("produto_regra_condicoes", "I", "z0801"),
        ("produto_regras", "I", "z0801"),
    ]
    assert {a.ator_id for a in alteracoes} == {cena.admin.id}
