"""Guarda da regra sem tag (10/12/2026): o ERP nunca cria sozinho o mesmo produto em outro armazém.

A regra nova da equipe (10/12/2026): o produto não tem armazém no código (dg054, não dg054.ci e
dg054.sp); a tag de envio só serve para escolher de qual armazém sai a baixa. A M-686 (84a740e5,
revertida no eecc6664) fazia o contrário. Ao criar, ativar ou dar a 1ª Categoria a um produto, ao
mudar a lista de Cadastros › Tag de envio e ao criar um kit, ela gravava o mesmo número em todos os
armazéns (dg300.ci, dg300.pi..., dg117.ci+a020.ci) e trazia de volta o código excluído (dg301.ra).

Estes testes passam no código de hoje e falham com a M-686. Eles existem para que nenhuma mudança
futura, feita por pessoa ou por robô, volte a fazer isso sem ninguém perceber. Se um deles falhar,
não ajuste o teste: a mudança está criando (ou trazendo de volta) produto em outro armazém. Fale
com o Eduardo antes. Só a montagem pode mudar, e sem afrouxar a conta: quando a lista de Tag de
envio sair do ERP, por exemplo, troque rodada_do_robo pelo caminho novo.

Cada teste monta o próprio SQLite (fixture `erp` do conftest, que também bloqueia a rede): nenhum
depende de outro nem da ordem.
"""

import logging
import threading

import pytest
from test_core import run

from app.erp_local import categories, product_details, tags_envio

# A lista de Cadastros › Tag de envio como está em produção (10/12/2026).
TAGS = [".cd", ".ci", ".dv", ".pi", ".ra", ".sp"]


def davinci_falso(tags, campos=None):
    """O que o robô lê do DaVinci (só leitura): a lista de Cadastros › Tag de envio e o campo Tag de
    envio do cadastro (`produto_regras.tag_envio_id`, M-463) dos produtos sem tag no código, como
    as malas com .cd. Outra leitura fica sem resposta, como com o DaVinci fora do ar."""

    def ler(sql):
        if "produto_regras" in sql:
            return dict(campos or {})
        if sql == tags_envio.TAGS_SQL:
            return list(tags)
        ler.desconhecidas.append(sql)
        raise LookupError("leitura que o DaVinci de teste não conhece")

    ler.desconhecidas = []
    return ler


def rodada_do_robo(erp, tags, campos=None):
    """Uma volta do robô do ERP (service_loop chama tags_envio.atualizar a cada volta). Espera o que
    ela deixar rodando em segundo plano antes de contar os produtos."""
    from unittest import mock

    from app.erp_local import bling_mirror

    falso = davinci_falso(tags, campos)
    avisos = []

    class Guarda(logging.Handler):
        def emit(self, record):
            avisos.append(record.getMessage())

    guarda = Guarda(logging.WARNING)
    logging.getLogger("erp").addHandler(guarda)
    try:
        with mock.patch.object(bling_mirror, "read_local", falso):
            antes = set(threading.enumerate())
            tags_envio.atualizar(erp, falso)
            for fio in set(threading.enumerate()) - antes:
                fio.join(timeout=120)
                assert not fio.is_alive(), "o robô deixou trabalho rodando"
    finally:
        logging.getLogger("erp").removeHandler(guarda)
    # O robô engole os erros (nunca para a rodada): leitura nova ou erro escondido aqui faria a
    # guarda passar sem provar nada. Ensine o DaVinci falso a responder a leitura nova.
    assert not falso.desconhecidas, falso.desconhecidas
    assert not avisos, avisos
    with erp.connection() as db:
        # A lista chegou ao ERP. Sem ela a M-686 não fazia nada, e a guarda não provaria nada.
        assert set(tags_envio.lidas(db)) == set(tags)


def retrato(erp):
    """Todo registro de produto do ERP com a situação dele. O excluído também entra: trazer de volta
    um código excluído de outro armazém também é criar produto lá."""
    with erp.connection() as db:
        return {
            sku: product_details.details(db, sku)["status"]
            for (sku,) in db.execute("SELECT sku FROM products")
        }


def criar(erp, sku, **extra):
    run(erp, "product.create", {"sku": sku, "name": "Produto " + sku, **extra})


def garantir(erp, sku):
    """Cria a peça se ela ainda não existe. Assim, uma mudança que já crie o número inteiro na
    montagem não para o teste com "código repetido": quem acusa é a conta do próprio teste."""
    if sku not in retrato(erp):
        criar(erp, sku)


def versao(erp, sku):
    with erp.connection() as db:
        return product_details.details(db, sku)["version"]


def situacao(erp, sku, status):
    data = {"status": status}
    run(erp, "product.update", {"sku": sku, "version": versao(erp, sku), "data": data})


def excluir(erp, sku):
    run(erp, "product.delete", {"items": [{"sku": sku, "version": versao(erp, sku)}]})


def dar_categoria(erp, sku, category_id):
    with erp.connection() as db:
        v = categories.document_snapshot(db, sku)["version"]
    item = {"sku": sku, "version": v, "category_id": category_id}
    run(erp, "category.assign", {"items": [item]})
    with erp.connection() as db:
        assert categories.document_snapshot(db, sku)["id"] == category_id


@pytest.fixture
def base(erp):
    """O ERP de teste (conftest: SQLite temporário, cenário demo) com a lista de Tag de envio já
    lida pelo robô, como em produção."""
    rodada_do_robo(erp, TAGS)
    return erp


@pytest.fixture
def cats(base):
    nomes = ("Celular", "Celular Kit", "Mala", "Eletro", "Acessórios")
    return {n: run(base, "category.save", {"data": {"name": n}})["id"] for n in nomes}


# --------------------------------------------------------------- 1. criar


@pytest.mark.parametrize(
    "codigo,campo",
    [
        ("dg300.sp", None),  # celular com a tag no código
        ("bp050", ".cd"),  # mala sem tag no código, com o campo Tag de envio .cd no cadastro
    ],
)
def test_criar_um_codigo_grava_um_produto_so(base, codigo, campo):
    # Guarda da regra sem tag (10/12/2026): product.create grava 1 registro. Nenhum outro código do
    # mesmo número (dg300.ci, bp050.sp...) aparece.
    if campo:
        rodada_do_robo(base, TAGS, {codigo: campo})
    antes = retrato(base)
    criar(base, codigo, cost_price="50")
    assert retrato(base) == {**antes, codigo: "active"}


# --------------------------------------------------------------- 2. ativar


@pytest.mark.parametrize(
    "codigo,categoria,irmao_excluido",
    [
        ("dg301.sp", None, "dg301.ra"),  # celular com a tag no código
        ("e051", "Eletro", "e051.ra"),  # eletro sem tag no código
    ],
)
def test_ativar_um_inativo_nao_cria_nem_traz_de_volta_outro_codigo(
    base, cats, codigo, categoria, irmao_excluido
):
    # Guarda da regra sem tag (10/12/2026): inativo → ativo muda só a situação dele. Nenhum código
    # novo do número aparece, e o excluído de outro armazém continua excluído.
    criar(base, codigo, status="inactive")
    criar(base, irmao_excluido, status="inactive")
    excluir(base, irmao_excluido)
    if categoria:
        dar_categoria(base, codigo, cats[categoria])
    antes = retrato(base)
    assert antes[codigo] == "inactive" and antes[irmao_excluido] == "deleted"
    situacao(base, codigo, "active")
    assert retrato(base) == {**antes, codigo: "active"}


# --------------------------------------------------------------- 3. a 1ª Categoria


@pytest.mark.parametrize("codigo,categoria", [("bp051", "Mala"), ("e052", "Eletro")])
def test_primeira_categoria_de_codigo_sem_tag_nao_cria_outros_codigos(
    base, cats, codigo, categoria
):
    # Guarda da regra sem tag (10/12/2026): a mala ou o eletro sem tag que ganha a 1ª Categoria
    # continua um registro só. A Categoria não faz dele o .cd nem cria bp051.ci, e052.sp...
    criar(base, codigo)
    antes = retrato(base)
    dar_categoria(base, codigo, cats[categoria])
    assert retrato(base) == antes


# --------------------------------------------------------------- 4. a lista de Cadastros


def test_mudar_a_lista_de_tag_de_envio_nao_cria_produto(base, cats):
    # Guarda da regra sem tag (10/12/2026): armazém novo, apagado ou renomeado em Cadastros › Tag
    # de envio (o que o robô lê a cada volta) não cria produto nenhum, nem na volta seguinte.
    criar(base, "bp003")
    dar_categoria(base, "bp003", cats["Mala"])
    criar(base, "dg117.sp")
    criar(base, "a020.sp")
    kit = "dg117.sp+a020.sp"
    pecas = [{"sku": "dg117.sp", "quantity": "1"}, {"sku": "a020.sp", "quantity": "1"}]
    criar(base, kit, kind="kit", components=pecas)
    antes = retrato(base)
    com_rj = [*TAGS, ".rj"]
    rodada_do_robo(base, com_rj)  # armazém novo
    assert retrato(base) == antes
    rodada_do_robo(base, com_rj)  # a volta seguinte do robô
    assert retrato(base) == antes
    rodada_do_robo(base, [t for t in com_rj if t != ".dv"])  # armazém apagado
    assert retrato(base) == antes
    renomeada = [".pr" if t == ".pi" else t for t in com_rj if t != ".dv"]
    rodada_do_robo(base, renomeada)  # armazém renomeado
    assert retrato(base) == antes


# --------------------------------------------------------------- 5. o kit


def test_kit_criado_com_pecas_nao_gera_kits_irmaos(base):
    # Guarda da regra sem tag (10/12/2026): criar o kit dg117.sp+a020.sp grava só ele, mesmo com
    # as peças também no .ci. Peça nova em outro armazém também não cria o kit de lá.
    for peca in ("dg117.sp", "a020.sp", "dg117.ci", "a020.ci"):
        garantir(base, peca)
    antes = retrato(base)
    kit = "dg117.sp+a020.sp"
    pecas = [{"sku": "dg117.sp", "quantity": "1"}, {"sku": "a020.sp", "quantity": "1"}]
    criar(base, kit, kind="kit", components=pecas)
    assert retrato(base) == {**antes, kit: "active"}
    antes = retrato(base)
    criar(base, "dg117.pi")
    criar(base, "a020.pi")
    assert retrato(base) == {**antes, "dg117.pi": "active", "a020.pi": "active"}


# ------------------------------------------- 6. outras portas de entrada (revisão de 10/12/2026)


def test_criar_com_irmao_excluido_nao_traz_o_irmao_de_volta(base):
    # Guarda da regra sem tag (10/12/2026): criar dg305.sp não traz de volta o dg305.ra excluído.
    criar(base, "dg305.ra")
    excluir(base, "dg305.ra")
    antes = retrato(base)
    criar(base, "dg305.sp", cost_price="50")
    assert retrato(base) == {**antes, "dg305.sp": "active"}


def test_clonar_grava_so_o_codigo_pedido(base):
    # Guarda da regra sem tag (10/12/2026): Clonar grava só o código novo, nunca os outros armazéns.
    criar(base, "dg310.sp")
    antes = retrato(base)
    run(base, "product.clone", {"sku": "dg310.sp", "new_sku": "dg311.sp", "name": "Clone"})
    assert retrato(base) == {**antes, "dg311.sp": "active"}


def test_ativar_em_massa_nao_traz_de_volta_o_excluido(base):
    # Guarda da regra sem tag (10/12/2026): Ativar em massa muda só a situação do código escolhido.
    criar(base, "dg313.sp", status="inactive")
    criar(base, "dg313.ra", status="inactive")
    excluir(base, "dg313.ra")
    antes = retrato(base)
    item = {"sku": "dg313.sp", "version": versao(base, "dg313.sp")}
    run(base, "product.batch", {"items": [item], "status": "active"})
    assert retrato(base) == {**antes, "dg313.sp": "active"}


def test_ler_a_lista_com_produtos_ja_cadastrados_nao_cria_nada(erp):
    # Guarda da regra sem tag (10/12/2026): ler a lista (1ª e 2ª vez) não completa armazéns.
    criar(erp, "dg314.sp")
    antes = retrato(erp)
    rodada_do_robo(erp, TAGS)
    rodada_do_robo(erp, TAGS)
    assert retrato(erp) == antes
