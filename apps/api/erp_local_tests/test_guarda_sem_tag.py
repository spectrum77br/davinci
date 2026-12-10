"""Guarda da regra sem tag (10/12/2026): o ERP nunca cria sozinho o mesmo produto em outro armazém.

A regra nova da equipe (10/12/2026): o produto não tem armazém no código (dg054, não dg054.ci e
dg054.sp); a tag de envio só serve para escolher de qual armazém sai a baixa. A M-686 (84a740e5,
revertida no eecc6664) fazia o contrário. Ao criar, clonar, copiar para uma tag, ativar (um ou em
massa) ou dar a 1ª Categoria a um produto, ao mudar a lista de Cadastros › Tag de envio e ao criar
um kit, ela gravava o mesmo número em todos os armazéns (dg300.ci, dg300.pi..., dg117.ci+a020.ci)
e trazia de volta o código excluído (dg301.ra).

Estes testes passam no código de hoje e falham com a M-686. Eles existem para que nenhuma mudança
futura, feita por pessoa ou por robô, volte a fazer isso sem ninguém perceber. Se um deles falhar,
não ajuste o teste: a mudança está criando (ou trazendo de volta) produto em outro armazém. Fale
com o Eduardo antes. Só a montagem pode mudar, e sem afrouxar a conta: quando a lista de Tag de
envio sair do ERP, por exemplo, troque rodada_do_robo pelo caminho novo; quando o robô passar a
ler outra coisa do DaVinci, ensine a leitura nova ao davinci_falso (nunca tire a conferência).

Cada teste monta o próprio SQLite (fixture `erp` do conftest, que também bloqueia a rede): nenhum
depende de outro nem da ordem.
"""

import logging
import threading
import time
from unittest import mock

import pytest
from test_core import run

from app.erp_local import bling_mirror, categories, estoque_proprio, product_details, tags_envio
from app.erp_local.core import ERPError

# A lista de Cadastros › Tag de envio como está em produção (10/12/2026).
TAGS = [".cd", ".ci", ".dv", ".pi", ".ra", ".sp"]


def davinci_falso(tags, campos=None):
    """O que o robô lê do DaVinci (só leitura): a lista de Cadastros › Tag de envio e o campo Tag de
    envio do cadastro (`produto_regras.tag_envio_id`, M-463) dos produtos sem tag no código, como
    as malas com .cd. Outra leitura fica sem resposta, como com o DaVinci fora do ar, e é anotada
    em `desconhecidas`: a volta do robô a acusa."""

    def ler(sql):
        if "produto_regras" in sql:
            return dict(campos or {})
        if sql == tags_envio.TAGS_SQL:
            return list(tags)
        ler.desconhecidas.append(sql)
        raise LookupError("leitura que o DaVinci de teste não conhece")

    ler.desconhecidas = []
    return ler


class _Avisos(logging.Handler):
    """Os avisos e erros do ERP (logger "erp" e filhos) durante uma volta do robô: os do fio do
    teste e os dos fios que a volta abriu. Fio que já rodava antes (de outro teste da suíte) não
    conta, para não dar falso alarme."""

    def __init__(self, de_fora):
        super().__init__(logging.WARNING)
        self.de_fora = de_fora
        self.vistos = []

    def emit(self, record):
        if record.thread not in self.de_fora:
            self.vistos.append(f"{record.name}: {record.getMessage()}")


def rodada_do_robo(erp, tags, campos=None):
    """Uma volta do robô do ERP (service_loop chama tags_envio.atualizar a cada volta). Espera o que
    ela deixar rodando em segundo plano antes de contar os produtos.

    O robô engole os erros (a volta nunca para): uma leitura nova do DaVinci que o falso não
    conhece, ou um erro escondido no log, faria a guarda contar "nada criado" sem provar nada. Por
    isso a volta acusa as duas coisas, e quem ler o DaVinci por fora do `reader` (direto pelo
    bling_mirror.read_local) também cai no falso."""
    falso = davinci_falso(tags, campos)
    eu = threading.current_thread()
    antes = set(threading.enumerate())
    avisos = _Avisos({fio.ident for fio in antes if fio is not eu})
    erp_log = logging.getLogger("erp")
    erp_log.addHandler(avisos)
    try:
        with mock.patch.object(bling_mirror, "read_local", falso):
            tags_envio.atualizar(erp, falso)
            # Espera também o fio aberto por outro fio da volta; no máximo 120 s no total.
            prazo = time.monotonic() + 120
            while novos := set(threading.enumerate()) - antes - {eu}:
                for fio in novos:
                    fio.join(timeout=max(0.0, prazo - time.monotonic()))
                vivos = sorted(fio.name for fio in novos if fio.is_alive())
                assert not vivos, f"o robô deixou trabalho rodando depois de 120 s: {vivos}"
    finally:
        erp_log.removeHandler(avisos)
    assert not falso.desconhecidas, f"leitura nova do DaVinci: {falso.desconhecidas}"
    assert not avisos.vistos, f"aviso ou erro do ERP na volta do robô: {avisos.vistos}"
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


def excluido(erp, sku, **extra):
    """Um código do número que existiu em outro armazém e foi excluído. Nenhum comando pode
    trazê-lo de volta."""
    criar(erp, sku, status="inactive", **extra)
    excluir(erp, sku)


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


# --------------------------------------------------------------- 1. criar, clonar, copiar


@pytest.mark.parametrize(
    "codigo,campo,irmao_excluido",
    [
        ("dg300.sp", None, "dg300.ra"),  # celular com a tag no código
        ("bp050", ".cd", "bp050.ci"),  # mala sem tag no código, com o campo Tag de envio .cd
    ],
)
def test_criar_um_codigo_grava_um_produto_so(base, codigo, campo, irmao_excluido):
    # Guarda da regra sem tag (10/12/2026): product.create grava 1 registro. Nenhum outro código do
    # mesmo número (dg300.ci, bp050.sp...) aparece, e o excluído de outro armazém continua excluído.
    if campo:
        rodada_do_robo(base, TAGS, {codigo: campo})
    excluido(base, irmao_excluido)
    antes = retrato(base)
    assert antes[irmao_excluido] == "deleted"
    criar(base, codigo, cost_price="50")
    assert retrato(base) == {**antes, codigo: "active"}


def test_clonar_grava_so_o_codigo_novo(base):
    # Guarda da regra sem tag (10/12/2026): Clonar dg310.sp como dg311.sp grava só o dg311.sp (a
    # M-686 criava junto dg311.cd, .ci, .dv, .pi e .ra), e o dg311.ra excluído continua excluído.
    excluido(base, "dg311.ra")
    criar(base, "dg310.sp")
    antes = retrato(base)
    run(base, "product.clone", {"sku": "dg310.sp", "new_sku": "dg311.sp", "name": "Clone"})
    assert retrato(base) == {**antes, "dg311.sp": "active"}


def test_copiar_para_uma_tag_nao_grava_nada(base):
    # Guarda da regra sem tag (10/12/2026): com a M-686, o próprio criar do dg312.ci já criava o
    # dg312.sp e os outros (e trazia o dg312.ra de volta): por isso a montagem é conferida. Com o
    # M-741 (main 71093123) o Copiar saiu: o product.tag_copy responde 410 e não grava nada.
    excluido(base, "dg312.ra")
    criar(base, "dg312.ci")
    antes = retrato(base)
    do_numero = {sku: s for sku, s in antes.items() if sku.startswith("dg312")}
    assert do_numero == {"dg312.ci": "active", "dg312.ra": "deleted"}
    with pytest.raises(ERPError) as recusa:
        run(base, "product.tag_copy", {"sku": "dg312.ci", "tag": ".sp", "tags": TAGS})
    assert (recusa.value.status, recusa.value.message) == (410, estoque_proprio.COPIAR_SAIU)
    assert retrato(base) == antes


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
    excluido(base, irmao_excluido)
    if categoria:
        dar_categoria(base, codigo, cats[categoria])
    antes = retrato(base)
    assert antes[codigo] == "inactive" and antes[irmao_excluido] == "deleted"
    situacao(base, codigo, "active")
    assert retrato(base) == {**antes, codigo: "active"}


def test_ativar_em_massa_nao_cria_nem_traz_de_volta_outro_codigo(base):
    # Guarda da regra sem tag (10/12/2026): Ativar em massa (product.batch com a situação) muda só
    # a situação dos escolhidos. A M-686 trazia de volta o dg313.ra excluído.
    criar(base, "dg313.sp", status="inactive")
    excluido(base, "dg313.ra")
    antes = retrato(base)
    assert antes["dg313.sp"] == "inactive" and antes["dg313.ra"] == "deleted"
    item = {"sku": "dg313.sp", "version": versao(base, "dg313.sp")}
    run(base, "product.batch", {"items": [item], "status": "active"})
    assert retrato(base) == {**antes, "dg313.sp": "active"}


# --------------------------------------------------------------- 3. a 1ª Categoria


@pytest.mark.parametrize(
    "codigo,categoria,irmao_excluido",
    [("bp051", "Mala", "bp051.ci"), ("e052", "Eletro", "e052.sp")],
)
def test_primeira_categoria_de_codigo_sem_tag_nao_cria_outros_codigos(
    base, cats, codigo, categoria, irmao_excluido
):
    # Guarda da regra sem tag (10/12/2026): a mala ou o eletro sem tag que ganha a 1ª Categoria
    # continua um registro só. A Categoria não faz dele o .cd, não cria bp051.sp, e052.ci... e não
    # traz de volta o excluído de outro armazém.
    criar(base, codigo)
    excluido(base, irmao_excluido)
    antes = retrato(base)
    assert antes[irmao_excluido] == "deleted"
    dar_categoria(base, codigo, cats[categoria])
    assert retrato(base) == antes


# --------------------------------------------------------------- 4. a lista de Cadastros


def test_mudar_a_lista_de_tag_de_envio_nao_cria_produto(base, cats):
    # Guarda da regra sem tag (10/12/2026): armazém novo, apagado ou renomeado em Cadastros › Tag
    # de envio (o que o robô lê a cada volta) não cria produto nenhum, nem na volta seguinte, nem
    # traz de volta o código excluído do armazém novo (dg117.rj).
    criar(base, "bp003")
    dar_categoria(base, "bp003", cats["Mala"])
    criar(base, "dg117.sp")
    criar(base, "a020.sp")
    excluido(base, "dg117.rj")
    kit = "dg117.sp+a020.sp"
    pecas = [{"sku": "dg117.sp", "quantity": "1"}, {"sku": "a020.sp", "quantity": "1"}]
    criar(base, kit, kind="kit", components=pecas)
    antes = retrato(base)
    assert antes["dg117.rj"] == "deleted"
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
    rodada_do_robo(base, renomeada)  # a volta seguinte do robô
    assert retrato(base) == antes


def test_primeira_leitura_da_lista_com_produtos_ja_cadastrados_nao_cria_produto(erp):
    # Guarda da regra sem tag (10/12/2026): o robô que lê a lista pela 1ª vez (ERP novo, ou a
    # lista guardada perdida) com produtos já cadastrados não trata os armazéns como novos.
    criar(erp, "dg314.sp")
    antes = retrato(erp)
    rodada_do_robo(erp, TAGS)
    assert retrato(erp) == antes
    rodada_do_robo(erp, TAGS)  # a volta seguinte do robô
    assert retrato(erp) == antes


# --------------------------------------------------------------- 5. o kit


def test_kit_criado_com_pecas_nao_gera_kits_irmaos(base):
    # Guarda da regra sem tag (10/12/2026): criar o kit dg117.sp+a020.sp grava só ele, mesmo com
    # as peças também no .ci, e o kit dg117.ci+a020.ci excluído continua excluído. Peça nova em
    # outro armazém também não cria o kit de lá.
    for peca in ("dg117.sp", "a020.sp", "dg117.ci", "a020.ci"):
        garantir(base, peca)
    kit_ci = "dg117.ci+a020.ci"
    pecas_ci = [{"sku": "dg117.ci", "quantity": "1"}, {"sku": "a020.ci", "quantity": "1"}]
    excluido(base, kit_ci, kind="kit", components=pecas_ci)
    antes = retrato(base)
    assert antes[kit_ci] == "deleted"
    kit = "dg117.sp+a020.sp"
    pecas = [{"sku": "dg117.sp", "quantity": "1"}, {"sku": "a020.sp", "quantity": "1"}]
    criar(base, kit, kind="kit", components=pecas)
    assert retrato(base) == {**antes, kit: "active"}
    antes = retrato(base)
    criar(base, "dg117.pi")
    criar(base, "a020.pi")
    assert retrato(base) == {**antes, "dg117.pi": "active", "a020.pi": "active"}
