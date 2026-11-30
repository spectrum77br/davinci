"""A carga da Cor e da Condição do Produtos 2 (30/11/2026): scripts/produto_cor_condicao_carga.

- EM SECO (o padrão) só lê: nenhum comando de escrita vai ao banco e nada muda.
- As regras: (a) todo código que a Devolução criou recebe Avulso, e Salvado quando a devolução é
  Usado — também o que não está ativo; (b) produto ativo com AVULSO / SALVADO / AVARIAD* no título;
  (c) sem condição e sem sinal não grava nada (Novo não entra em massa); (d) Cor só para produto
  ativo sem cor: a do título, e o kit sem cor no título herda a da peça principal; nunca troca.
- `--commit` grava exatamente o que o seco mostrou e rodar de novo não grava nada (idempotente).
- `--so` restringe aos códigos do arquivo.
- As dúvidas: z sem sinal; AVULSO em código que não é z; cor do campo diferente da do título; e
  o código criado como outra tag do mesmo produto (não marcado).
- Produto que JÁ tem condição marcada: vale o campo — a carga não acrescenta o que o título ou a
  devolução dizem (nem desfaz o que a pessoa desmarcou), só lista a dúvida; com o código na lista
  do `--so` (a aprovação do dono) acrescenta.
- Tags do mesmo produto com cores diferentes no título: NENHUMA grava (a cor é da chave, vale para
  todas as tags) e todas saem nas dúvidas, também com `--so` parcial.
Só dados FALSOS (os títulos são os de exemplo do pedido); nenhuma rede.
"""

from __future__ import annotations

from collections import Counter
from types import SimpleNamespace

import pytest_asyncio
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.models import (
    Devolution,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_COR, CHAVE_TAG_ENVIO
from app.services import produto_condicao as pc
from scripts import produto_cor_condicao_carga as carga

TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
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

# (código, título, situação no Bling)
PRODUTOS = [
    ("dg019.ra", "Uranyx A17 Pro Max 12.128 - Vermelho + Relogio", "A"),
    ("dg019.sp", "Uranyx A17 Pro Max 12.128 - Vermelho + Relogio", "A"),
    ("z0001.sp", "Uranyx C2 4+256 Roxo AVULSO", "A"),
    ("z0002", "Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14) AVULSO SALVADO", "A"),
    ("z0003", "Fone Uranyx UFB10 - Branco", "A"),  # z sem sinal: dúvida
    ("a050.ra", "leite em po danone neoforte 400g AVULSO", "A"),  # AVULSO fora do z: dúvida
    ("b001.12", "Kit Malas Listrada M1 tamanho 12.24 Polegadas - Branca", "A"),
    ("dg050.ra", "Uranyx F105 12.64 - Preto + cartão 64GB", "A"),  # campo Azul × título Preto
    ("dg019.ra+a020.ra", "Kit Uranyx A17 + Capa", "A"),  # kit: a cor do título da peça
    ("dg060.ra+a020.ra", "Kit Uranyx F + Capa", "A"),  # kit: a cor do campo da peça
    ("ins01", "Bobina Stretch 50cmx0,25 micras - 3kg", "A"),
    ("dg070.sp", "Uranyx Z 8.256 - Verde", "A"),  # criado como outra tag do dg070
    ("z0004", "Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12 AVULSO SALVADO", "A"),
    ("a060.ra", "Mala Sinal P8 tamanho 24 AVARIADA", "A"),
    ("z0010", "Uranyx velho - Preto AVULSO", "I"),  # inativo e sem devolução: fora
    ("z0012", "Uranyx excluído - Preto AVULSO", "E"),  # excluído, mas a devolução criou
]

# (código criado, ação, condição da devolução, sku original)
DEVOLUCOES = [
    ("z0001.sp", "product_created_avulso", "Novo", "dg019.ra"),
    ("z0011.sp", "product_created_avulso", "Usado", "dg019.sp"),  # nem está em products
    ("z0012", "product_created_usado", "Novo", "dg050.ra"),
    ("dg070.sp", "product_created_suffix", "Novo", "dg070.ra"),  # a MESMA chave do original
    ("z0099", "entry_existing", "Usado", "dg019.ra"),  # não criou: fora
    (None, "product_created_avulso", "Usado", "dg019.ra"),  # sem código: fora
]

PROPOSTAS = {
    "a050.ra": (["avulso"], None),
    "a060.ra": (["salvado"], None),
    "b001.12": ([], "Branco"),
    "dg019.ra": ([], "Vermelho"),
    "dg019.ra+a020.ra": ([], "Vermelho"),
    "dg060.ra+a020.ra": ([], "Dourado"),
    "dg070.sp": ([], "Verde"),
    "z0001.sp": (["avulso"], "Roxo"),
    "z0002": (["avulso", "salvado"], "Cinza Escuro"),
    "z0003": ([], "Branco"),
    "z0004": (["avulso", "salvado"], None),
    "z0011.sp": (["avulso", "salvado"], None),
    "z0012": (["avulso"], None),
}

MARCADAS = [
    ("a050", "Avulso"),
    ("a060", "Salvado"),
    ("z0001", "Avulso"),
    ("z0002", "Avulso"),
    ("z0002", "Salvado"),
    ("z0004", "Avulso"),
    ("z0004", "Salvado"),
    ("z0011", "Avulso"),
    ("z0011", "Salvado"),
    ("z0012", "Avulso"),
]

CORES_ANTES = {"dg050": "Azul", "dg060": "Dourado"}
CORES_DEPOIS = {
    **CORES_ANTES,
    "b001.12": "Branco",
    "dg019": "Vermelho",
    "dg019+a020": "Vermelho",
    "dg060+a020": "Dourado",
    "dg070": "Verde",
    "z0001": "Roxo",
    "z0002": "Cinza Escuro",
    "z0003": "Branco",
}


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    dono = await make_user(role=UserRole.ADMIN)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    cor = ProdutoCadastroTipo(nome="Cor", chave=CHAVE_COR)
    cond = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([tag, cor, cond])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    cores = {c: ProdutoCadastro(tipo_id=cor.id, nome=c) for c in CORES}
    condicoes = {n: ProdutoCadastro(tipo_id=cond.id, nome=n) for n in ("Avulso", "Novo", "Salvado")}
    db.add_all([*cores.values(), *condicoes.values()])
    await db.flush()
    # Cor que já está no campo: dg050 (diferente da do título) e dg060 (a peça de um kit).
    db.add(ProdutoRegra(sku_base="dg050", cor_id=cores["Azul"].id))
    db.add(ProdutoRegra(sku_base="dg060", cor_id=cores["Dourado"].id))
    db.add_all(
        Product(user_id=dono.id, sku=sku, name=nome, situacao=sit) for sku, nome, sit in PRODUTOS
    )
    db.add_all(
        Devolution(
            conta="Loja",
            sku=original,
            condicao_produto=condicao,
            quantidade=1,
            estoque_mov_sku=criado,
            estoque_mov_action=acao,
        )
        for criado, acao, condicao, original in DEVOLUCOES
    )
    await db.commit()
    return SimpleNamespace(dono=dono, cores=cores, cond=condicoes)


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


def _propostas(plano: carga.Plano) -> dict[str, tuple[list[str], str | None]]:
    return {linha.sku: (linha.condicoes, linha.cor) for linha in plano.linhas if linha.grava}


# ================================================================ em seco


async def test_em_seco_nao_grava_nada_e_mostra_o_plano(db: AsyncSession, cena):
    saida: list[str] = []
    with _Comandos() as comandos:
        plano, feito = await carga.rodar(db, commit=False, saida=saida.append)
    # Nenhum comando de escrita foi mandado (nem para ser desfeito depois).
    assert comandos.sql and set(comandos.sql) == {"SELECT"}, Counter(comandos.sql)
    assert feito == Counter()
    await db.rollback()
    assert await _marcadas(db) == []
    assert await _cores(db) == CORES_ANTES
    # O plano.
    assert _propostas(plano) == PROPOSTAS
    texto = "\n".join(saida)
    assert saida[0].startswith("CARGA EM SECO: só mostra — NADA é gravado")
    assert saida[-1] == "\nEM SECO — nada foi gravado. Passe --commit para gravar."
    assert f"Propostas ({len(PROPOSTAS)}):" in texto
    assert "ponha o código na lista do --so" not in texto  # só quando o campo e o título brigam
    assert (
        "  z0002: Condição +Avulso +Salvado (título diz AVULSO; título diz SALVADO)"
        " | Cor +Cinza Escuro (título) — Mala Lisa M2 tamanho 20 - Cinza Escuro"
        " (DT - DTLG014 - DT14) AVULSO SALVADO"
    ) in saida
    assert (
        "  z0011.sp: Condição +Avulso +Salvado (devolução criou o código; devolução: condição"
        " Usado) — (não é produto ativo)"
    ) in saida
    assert (
        "  dg019.ra+a020.ra: Cor +Vermelho (peça principal (dg019.ra)) — Kit Uranyx A17 + Capa"
    ) in saida


async def test_as_regras_do_plano(db: AsyncSession, cena):
    plano = await carga.planejar(db)
    por_sku = {linha.sku: linha for linha in plano.linhas}
    # (a) a devolução criou: Avulso; Usado → também Salvado; vale para o que não está ativo.
    assert por_sku["z0001.sp"].origem_condicao == ["devolução criou o código"]
    assert por_sku["z0011.sp"].nome is None
    assert por_sku["z0011.sp"].origem_condicao == [
        "devolução criou o código",
        "devolução: condição Usado",
    ]
    assert por_sku["z0012"].condicoes == ["avulso"]  # excluído no Bling, mas a devolução criou
    assert "z0099" not in por_sku  # entrada em produto existente não é criação
    # (b) o título do produto ATIVO; o inativo sem devolução fica fora.
    assert por_sku["z0004"].origem_condicao == ["título diz AVULSO", "título diz SALVADO"]
    assert por_sku["a060.ra"].condicoes == ["salvado"]  # AVARIADA
    assert "z0010" not in por_sku
    # (c) sem sinal: nada de condição — "Novo" nunca é proposto.
    assert all("novo" not in linha.condicoes for linha in plano.linhas)
    for sem_sinal in ("dg019.ra", "b001.12", "z0003", "dg070.sp"):
        assert por_sku[sem_sinal].condicoes == [], sem_sinal
    assert "ins01" not in por_sku and "dg019.sp" not in por_sku
    # (d) a cor: do título; o kit herda a da peça principal (campo ou título dela).
    assert (por_sku["b001.12"].cor, por_sku["b001.12"].origem_cor) == ("Branco", "título")
    assert por_sku["dg019.ra+a020.ra"].origem_cor == "peça principal (dg019.ra)"
    assert por_sku["dg060.ra+a020.ra"].origem_cor == "peça principal (dg060.ra)"
    assert por_sku["dg050.ra"].cor is None  # já tem cor no campo: nunca troca
    # (f) as dúvidas.
    assert {linha.sku: linha.duvidas for linha in plano.duvidas} == {
        "a050.ra": ["AVULSO em código que não é z"],
        "dg050.ra": ["cor do campo diferente da do título (campo: Azul; título: Preto)"],
        "dg070.sp": ["a devolução criou outra tag do mesmo produto: não marquei"],
        "z0003": ["código z sem AVULSO no título e sem devolução"],
    }
    assert plano.nao_achados == [] and plano.sem_cadastro == []
    assert dict(plano.totais) == {
        "produtos ativos": 14,
        "códigos criados pela devolução": 4,
        "códigos criados pela devolução que não são produto ativo": 2,
        "condição Avulso a marcar": 6,
        "condição Salvado a marcar": 4,
        "produtos ativos sem condição e sem sinal (nada gravado)": 9,
        "produtos ativos sem cor no campo e sem cor no título": 4,
        "cor a gravar": 8,
        "cor a gravar: do título": 6,
        "cor a gravar: da peça principal do kit": 2,
        "cor igual à de outra tag do mesmo produto (uma gravação só)": 1,
        "linhas com dúvida": 4,
    }


async def test_planejar_tem_numero_fixo_de_consultas(db: AsyncSession, cena):
    with _Comandos() as poucos:
        await carga.planejar(db)
    db.add_all(
        Product(user_id=cena.dono.id, sku=f"z{n}.sp", name=f"Fone {n} - Preto AVULSO", situacao="A")
        for n in range(2000, 2060)
    )
    await db.commit()
    with _Comandos() as muitos:
        plano = await carga.planejar(db)
    assert plano.totais["produtos ativos"] == 74
    assert len(muitos.sql) == len(poucos.sql) and len(poucos.sql) <= 8, (poucos.sql, muitos.sql)


# ================================================================ --commit


async def test_commit_grava_o_que_o_seco_mostrou_e_e_idempotente(db: AsyncSession, cena):
    saida: list[str] = []
    plano, feito = await carga.rodar(db, commit=True, saida=saida.append)
    assert saida[0] == "CARGA (--commit): gravando Cor e Condição do Produtos 2"
    assert _propostas(plano) == PROPOSTAS
    assert dict(feito) == {
        "condição Avulso marcada": 6,
        "condição Salvado marcada": 4,
        "produtos com condição marcada agora": 7,
        "cor gravada": 8,
    }
    assert saida[-5:] == [
        "\nGravado:",
        "  produtos com condição marcada agora: 7",
        "  condição Avulso marcada: 6",
        "  condição Salvado marcada: 4",
        "  cor gravada: 8",
    ]
    assert await _marcadas(db) == MARCADAS
    assert await _cores(db) == CORES_DEPOIS  # a cor do campo de dg050 (Azul) não foi trocada
    # O sistema passa a responder pelo campo — e igual ao que o título dizia.
    leitor = await pc.carregar_leitor(db)
    assert leitor.eh_avulso("z0002") and leitor.eh_salvado("z0002")
    assert leitor.eh_avulso("z0001.ra") and not leitor.eh_salvado("z0001.ra", "x SALVADO")
    assert not leitor.marcado("dg019.ra") and leitor.cor("dg019.pi") == "Vermelho"
    assert not leitor.marcado("dg070.ra")  # a outra tag do mesmo produto não virou avulso

    # De novo, em seco e gravando: nada a propor, nada gravado, o banco igual.
    plano2, feito2 = await carga.rodar(db, commit=False, saida=lambda _t: None)
    assert _propostas(plano2) == {} and feito2 == Counter()
    with _Comandos() as comandos:
        plano3, feito3 = await carga.rodar(db, commit=True, saida=lambda _t: None)
    assert _propostas(plano3) == {}
    assert sum(feito3.values()) == 0
    assert not {"INSERT", "UPDATE", "DELETE"} & set(comandos.sql), Counter(comandos.sql)
    assert plano3.totais["condição Avulso já marcada"] == 6
    assert plano3.totais["condição Salvado já marcada"] == 4
    assert plano3.totais["cor a gravar"] == 0
    assert await _marcadas(db) == MARCADAS
    assert await _cores(db) == CORES_DEPOIS
    # As dúvidas continuam sendo mostradas (são para a pessoa olhar).
    com_duvida = sorted(linha.sku for linha in plano3.duvidas)
    assert com_duvida == ["a050.ra", "dg050.ra", "dg070.sp", "z0003"]


async def test_so_acrescenta_nao_desmarca_o_que_a_pessoa_marcou(db: AsyncSession, cena):
    # A pessoa já marcou z0003 (z sem sinal) como Novo e z0002 como Avulso, e pôs Preto no z0001.
    db.add(ProdutoRegraCondicao(sku_base="z0003", condicao_id=cena.cond["Novo"].id))
    db.add(ProdutoRegraCondicao(sku_base="z0002", condicao_id=cena.cond["Avulso"].id))
    db.add(ProdutoRegra(sku_base="z0001", cor_id=cena.cores["Preto"].id))
    await db.commit()
    plano, feito = await carga.rodar(db, commit=True, saida=lambda _t: None)
    por_sku = {linha.sku: linha for linha in plano.linhas}
    # z0002 já tem condição marcada: o campo fica — o Salvado do título não entra, vira dúvida.
    assert por_sku["z0002"].condicoes == []
    assert por_sku["z0002"].cor == "Cinza Escuro"  # a cor não depende da condição
    assert por_sku["z0002"].duvidas == [
        "condição do campo diferente da do título/devolução: o campo fica, não marquei"
        " (campo: Avulso; faltaria: Salvado [título diz SALVADO])"
    ]
    assert "z0003" not in {linha.sku for linha in plano.duvidas}  # já tem condição: sem dúvida
    assert por_sku["z0001.sp"].cor is None
    assert por_sku["z0001.sp"].duvidas == [
        "cor do campo diferente da do título (campo: Preto; título: Roxo)"
    ]
    marcadas = await _marcadas(db)
    assert ("z0003", "Novo") in marcadas and ("z0003", "Avulso") not in marcadas
    assert ("z0002", "Avulso") in marcadas and ("z0002", "Salvado") not in marcadas
    assert (await _cores(db))["z0001"] == "Preto"
    assert feito["condição Avulso marcada"] == 5 and feito["condição Salvado marcada"] == 3
    assert feito["cor gravada"] == 7
    assert plano.totais["condição do título/devolução fora do campo (não marcada)"] == 1


async def test_com_condicao_marcada_vale_o_campo_a_carga_so_lista_a_duvida(db: AsyncSession, cena):
    """Achado da revisão: produto que JÁ tem condição marcada responde pelo campo. A carga não
    pode mudar essa resposta com o que o título (regra b) ou a devolução (regra a) dizem, nem
    desfazer numa nova rodada o que a pessoa desmarcou. Só com o código na lista do `--so`."""
    titulo = "Uranyx C2 4+256 Roxo AVULSO"
    db.add(Product(user_id=cena.dono.id, sku="dg1000.pi", name=titulo, situacao="A"))
    # dg1000: título AVULSO, a pessoa marcou só Novo.
    db.add(ProdutoRegraCondicao(sku_base="dg1000", condicao_id=cena.cond["Novo"].id))
    # z0002: título AVULSO SALVADO, a pessoa deixou só Avulso (desmarcou o Salvado).
    db.add(ProdutoRegraCondicao(sku_base="z0002", condicao_id=cena.cond["Avulso"].id))
    # z0011: a devolução (Usado) criou; a pessoa deixou só Avulso.
    db.add(ProdutoRegraCondicao(sku_base="z0011", condicao_id=cena.cond["Avulso"].id))
    # z0004: título AVULSO SALVADO, com uma condição criada na tela (sem chave fixa).
    outra = ProdutoCadastro(tipo_id=cena.cond["Novo"].tipo_id, nome="Vitrine")
    db.add(outra)
    await db.flush()
    db.add(ProdutoRegraCondicao(sku_base="z0004", condicao_id=outra.id))
    await db.commit()
    antes = await _marcadas(db)
    leitor = await pc.carregar_leitor(db)
    assert not leitor.eh_avulso("dg1000.pi", titulo)  # o campo (Novo) vence o título

    saida: list[str] = []
    plano, feito = await carga.rodar(db, commit=True, saida=saida.append)
    por_sku = {linha.sku: linha for linha in plano.linhas}
    nao_marquei = "condição do campo diferente da do título/devolução: o campo fica, não marquei"
    assert por_sku["dg1000.pi"].condicoes == []
    assert por_sku["dg1000.pi"].duvidas == [
        f"{nao_marquei} (campo: Novo; faltaria: Avulso [título diz AVULSO])",
        "AVULSO em código que não é z",
    ]
    assert por_sku["z0002"].condicoes == []
    assert por_sku["z0002"].duvidas == [
        f"{nao_marquei} (campo: Avulso; faltaria: Salvado [título diz SALVADO])"
    ]
    assert por_sku["z0011.sp"].condicoes == []
    assert por_sku["z0011.sp"].duvidas == [
        f"{nao_marquei} (campo: Avulso; faltaria: Salvado [devolução: condição Usado])"
    ]
    assert por_sku["z0004"].condicoes == []
    assert por_sku["z0004"].duvidas == [
        f"{nao_marquei} (campo: outra condição; faltaria: Avulso [título diz AVULSO],"
        " Salvado [título diz SALVADO])"
    ]
    assert plano.totais["condição do título/devolução fora do campo (não marcada)"] == 5
    assert (
        f"  dg1000.pi: {nao_marquei} (campo: Novo; faltaria: Avulso [título diz AVULSO]);"
        f" AVULSO em código que não é z — {titulo}"
    ) in saida
    # A saída diz como aprovar (e só aparece quando há esse tipo de dúvida).
    como_aprovar = (
        "\nCondição do campo diferente da do título/devolução: o produto já tem condição"
        " marcada e o campo fica. Para acrescentar mesmo assim, ponha o código na lista do --so."
    )
    assert como_aprovar in saida
    # Nada disso foi gravado: o campo continua respondendo como a pessoa deixou.
    marcadas = await _marcadas(db)
    for intacto in ("dg1000", "z0002", "z0004", "z0011"):
        assert [m for m in marcadas if m[0] == intacto] == [m for m in antes if m[0] == intacto]
    leitor = await pc.carregar_leitor(db)
    assert not leitor.eh_avulso("dg1000.pi", titulo)
    assert leitor.eh_avulso("z0002") and not leitor.eh_salvado("z0002", "x AVULSO SALVADO")
    assert not leitor.eh_salvado("z0011.sp")
    # O que não tinha condição nenhuma continua entrando normalmente.
    assert ("z0001", "Avulso") in marcadas and ("a060", "Salvado") in marcadas

    # Nova rodada: continua sem gravar (não desfaz o que a pessoa desmarcou) e a dúvida fica.
    plano2, feito2 = await carga.rodar(db, commit=True, saida=lambda _t: None)
    assert _propostas(plano2) == {} and sum(feito2.values()) == 0
    assert await _marcadas(db) == marcadas
    assert {"dg1000.pi", "z0002", "z0004", "z0011.sp"} <= {linha.sku for linha in plano2.duvidas}

    # Com o código na lista do --so (a aprovação do dono) a carga acrescenta — e avisa.
    saida = []
    plano3, feito3 = await carga.rodar(db, commit=True, so={"z0002"}, saida=saida.append)
    assert _propostas(plano3) == {"z0002": (["salvado"], None)}
    assert como_aprovar not in saida  # aprovado: não há o que explicar
    assert [linha.duvidas for linha in plano3.linhas] == [
        [
            "condição do campo diferente da do título/devolução: está na lista (--so), acrescento"
            " (campo: Avulso; acrescento: Salvado [título diz SALVADO])"
        ]
    ]
    assert dict(feito3) == {
        "condição Salvado marcada": 1,
        "produtos com condição marcada agora": 1,
    }
    depois = await _marcadas(db)
    assert ("z0002", "Salvado") in depois
    assert [m for m in depois if m[0] != "z0002"] == [m for m in marcadas if m[0] != "z0002"]
    # E fica idempotente: na lista de novo, nada a fazer e sem dúvida.
    plano4, feito4 = await carga.rodar(db, commit=True, so={"z0002"}, saida=lambda _t: None)
    assert plano4.linhas == [] and sum(feito4.values()) == 0


async def test_tags_do_mesmo_produto_com_cores_diferentes_no_titulo_nenhuma_grava(
    db: AsyncSession, cena
):
    """Achado da revisão: a cor é da chave (sku_base) e vale para todas as tags. Duas tags
    ativas com cores diferentes no título: NENHUMA propõe nem grava (antes a primeira gravava a
    dela na chave e só a segunda dizia "não gravei") — e a dúvida sai também com `--so` parcial."""
    db.add_all(
        Product(user_id=cena.dono.id, sku=sku, name=nome, situacao="A")
        for sku, nome in (
            ("dg900.ra", "Cel Y - Azul"),
            ("dg900.sp", "Cel Y - Preto"),
            ("dg900.pi", "Cel Y"),  # sem cor no título: não entra na conta
            ("dg900.ra+a020.ra", "Kit Cel Y + Capa"),  # kit: a peça principal está em dúvida
            ("dg901.ra", "Cel W - Verde"),
            ("dg901.sp", "Cel W"),  # uma tag sem cor no título não é divergência
            ("dg902.ra", "Cel K - Branca"),
            ("dg902.sp", "Cel K - Branco"),  # a variante é a mesma cor
        )
    )
    await db.commit()
    duvida = (
        "tags do mesmo produto com cores diferentes no título: não gravei"
        " (dg900.ra: Azul; dg900.sp: Preto)"
    )
    saida: list[str] = []
    plano, feito = await carga.rodar(db, commit=True, saida=saida.append)
    por_sku = {linha.sku: linha for linha in plano.linhas}
    for tag in ("dg900.ra", "dg900.sp"):
        assert por_sku[tag].cor is None and not por_sku[tag].grava, tag
        assert por_sku[tag].duvidas == [duvida], tag
    assert "dg900.pi" not in por_sku
    # O kit não herda a cor de uma peça principal cujas tags discordam.
    kit = por_sku["dg900.ra+a020.ra"]
    assert kit.cor is None and not kit.grava
    assert kit.duvidas == [
        "peça principal do kit com cores diferentes entre as tags: não gravei"
        " (dg900.ra: Azul; dg900.sp: Preto)"
    ]
    assert f"  dg900.ra: {duvida} — Cel Y - Azul" in saida
    assert f"  dg900.sp: {duvida} — Cel Y - Preto" in saida
    assert not any(t.startswith("  dg900.") and "Cor +" in t for t in saida)
    assert plano.totais["tags do mesmo produto com cores diferentes no título (nada gravado)"] == 3
    cores = await _cores(db)
    assert "dg900" not in cores and "dg900+a020" not in cores
    assert (cores["dg901"], cores["dg902"]) == ("Verde", "Branco")
    assert por_sku["dg901.ra"].cor == "Verde" and por_sku["dg902.ra"].cor == "Branco"
    assert feito["cor gravada"] == 10  # as 8 de sempre + dg901 + dg902

    # --so só com UMA das tags (qualquer uma): não grava e a dúvida aparece do mesmo jeito.
    for so in ({"dg900.ra"}, {"dg900.sp"}, {"dg900.ra", "dg900.sp"}):
        plano, feito = await carga.rodar(db, commit=True, so=so, saida=lambda _t: None)
        assert _propostas(plano) == {}, so
        assert {linha.sku: linha.duvidas for linha in plano.duvidas} == {s: [duvida] for s in so}
        assert feito["cor gravada"] == 0
        assert "dg900" not in await _cores(db)

    # A pessoa resolve pondo a cor no campo: passa a valer a dúvida de sempre (campo × título).
    db.add(ProdutoRegra(sku_base="dg900", cor_id=cena.cores["Azul"].id))
    await db.commit()
    plano = await carga.planejar(db)
    assert {linha.sku: linha.duvidas for linha in plano.duvidas if linha.base == "dg900"} == {
        "dg900.sp": ["cor do campo diferente da do título (campo: Azul; título: Preto)"]
    }
    # …e o kit volta a herdar, agora a cor do CAMPO da peça principal.
    assert _propostas(plano) == {"dg900.ra+a020.ra": ([], "Azul")}


async def test_so_parcial_com_tags_que_concordam_grava_pela_tag_listada(db: AsyncSession, cena):
    # dg019.ra e dg019.sp dizem Vermelho: listar só a segunda grava a cor da chave.
    plano, feito = await carga.rodar(db, commit=True, so={"dg019.sp"}, saida=lambda _t: None)
    assert _propostas(plano) == {"dg019.sp": ([], "Vermelho")}
    assert plano.duvidas == [] and feito["cor gravada"] == 1
    assert await _cores(db) == {**CORES_ANTES, "dg019": "Vermelho"}


# ================================================================ --so


async def test_so_restringe_aos_codigos_listados(db: AsyncSession, cena, tmp_path):
    arquivo = tmp_path / "aprovados.txt"
    arquivo.write_text(
        "# aprovados pelo dono em 30/11\nz0002\n  Z0011.SP  \n\n"
        "dg019.ra # com comentário\nnaoexiste\n",
        encoding="utf-8",
    )
    so = carga.ler_lista(arquivo)
    assert so == {"z0002", "z0011.sp", "dg019.ra", "naoexiste"}
    saida: list[str] = []
    plano, feito = await carga.rodar(db, commit=True, so=so, saida=saida.append)
    assert _propostas(plano) == {
        "dg019.ra": ([], "Vermelho"),
        "z0002": (["avulso", "salvado"], "Cinza Escuro"),
        "z0011.sp": (["avulso", "salvado"], None),
    }
    assert plano.nao_achados == ["naoexiste"]
    assert "\nNa lista (--so) e não achados (1): naoexiste" in saida
    assert plano.totais["códigos na lista (--so)"] == 4
    assert plano.duvidas == []  # as dúvidas dos códigos fora da lista não aparecem
    assert await _marcadas(db) == [
        ("z0002", "Avulso"),
        ("z0002", "Salvado"),
        ("z0011", "Avulso"),
        ("z0011", "Salvado"),
    ]
    assert await _cores(db) == {**CORES_ANTES, "dg019": "Vermelho", "z0002": "Cinza Escuro"}
    assert feito["produtos com condição marcada agora"] == 2 and feito["cor gravada"] == 2


async def test_linha_de_comando_seco_por_padrao_e_commit_grava(
    db: AsyncSession, cena, tmp_path, capsys
):
    arquivo = tmp_path / "aprovados.txt"
    arquivo.write_text("z0004\n", encoding="utf-8")
    assert carga._argumentos([]).commit is False
    # Seco (o padrão), com a lista.
    assert await carga._rodar(carga._argumentos(["--so", str(arquivo)])) == 0
    fora = capsys.readouterr().out
    assert "CARGA EM SECO" in fora and "z0004: Condição +Avulso +Salvado" in fora
    assert await _marcadas(db) == []
    # Gravando.
    assert await carga._rodar(carga._argumentos(["--so", str(arquivo), "--commit"])) == 0
    assert "Gravado:" in capsys.readouterr().out
    assert await _marcadas(db) == [("z0004", "Avulso"), ("z0004", "Salvado")]
    # Lista que não existe ou vazia: sai com erro e não grava.
    sem_arquivo = carga._argumentos(["--so", str(tmp_path / "nada.txt"), "--commit"])
    assert await carga._rodar(sem_arquivo) == 1
    vazia = tmp_path / "vazia.txt"
    vazia.write_text("# nada\n\n", encoding="utf-8")
    assert await carga._rodar(carga._argumentos(["--so", str(vazia), "--commit"])) == 1
    assert await _marcadas(db) == [("z0004", "Avulso"), ("z0004", "Salvado")]


async def test_sem_as_condicoes_no_cadastro_avisa_e_nao_marca(db: AsyncSession, cena):
    for c in cena.cond.values():
        await db.delete(c)
    await db.commit()
    saida: list[str] = []
    plano, feito = await carga.rodar(db, commit=True, saida=saida.append)
    assert plano.sem_cadastro == ["Avulso", "Salvado"]
    assert any(
        t.startswith("\nATENÇÃO: não existe em Cadastros › Produtos a condição Avulso / Salvado")
        for t in saida
    )
    assert await _marcadas(db) == []
    assert feito["produtos com condição marcada agora"] == 0
    assert feito["cor gravada"] == 8  # a cor não depende das condições
