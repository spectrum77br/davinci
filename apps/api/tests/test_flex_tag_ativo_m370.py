"""M-370 (03/12/2026): a chave da tag por conta em "ativo" — o robô do Flex segue a tag em uso.

- Desligado e observar: as mesmas consultas, decisões e escritas de antes, e nada da M-370 é lido.
- A prova: com as 10 contas de hoje postas em uso pelo comando de entrada, as rodadas em "ativo" dão
  as decisões e as escritas de hoje, anúncio por anúncio.
- Os itens do pedido, o EXEMPLO e o que não pode acontecer: ligar ou desligar em massa por engano.
Nenhuma chamada externa: clientes falsos.
"""

from __future__ import annotations

import importlib
import uuid
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from itertools import groupby

import pytest
from openpyxl import load_workbook
from sqlalchemy import delete, event, select, text, update

from app import redis_client
from app.config import get_settings
from app.historico import contexto
from app.models import (
    Alert,
    BlingKitComponent,
    FlexAnuncioEstado,
    FlexLog,
    HistoricoAlteracao,
    Integration,
    Product,
    ProductCategory,
    ProdutoCadastro,
    ProdutoTagCidade,
    StoreInfo,
    StoreInfoFlex,
    User,
    UserRole,
)
from app.services import (
    flex_config,
    flex_local,
    flex_motor,
    flex_tag_conta,
    flex_tag_em_uso,
    flex_textos,
    vigia_flex,
)
from app.services.marketplaces import flex_api
from scripts import flex_tag_entrada_m370 as entrada
from tests.test_flex_motor import FakeML
from tests.test_flex_tag_conta_m365 import SBC, Cenario, _exemplo, c  # noqa: F401 — c é a fixture

NAO_LIDAS = "Flex: tags das contas não lidas"


class _Redis:
    def __init__(self):
        self.guardado: dict[str, str] = {}

    async def get(self, chave):
        return self.guardado.get(chave)

    async def set(self, chave, valor, ex=None):
        self.guardado[chave] = valor


@pytest.fixture(autouse=True)
def _robo(c, monkeypatch):  # noqa: F811
    """O robô escrevendo (nas plataformas de mentira), com "Aprovar sozinho"; o Bling concorda com o
    banco, e as contas de mala do ML saem de Saltinho."""
    de_sempre = flex_motor.montar_cliente

    async def cliente(integ):
        cli = await de_sempre(integ)
        if integ.name in ("poofy", "m1", "m2", "m3"):
            mala = FakeML()
            mala.estado, mala.chamadas = cli.estado, cli.chamadas
            mala.desligar_resposta = cli.desligar_resposta
            mala.assinatura = replace(cli.assinatura, origem_cidade="Saltinho")
            return mala
        return cli

    async def bling(skus):
        async with flex_motor.session_scope() as s:
            q = select(Product.sku, Product.stock).where(Product.sku.in_(skus))
            return dict((await s.execute(q)).tuples().all())

    cfg = get_settings()
    monkeypatch.setattr(cfg, "flex_modo", "ativo")
    monkeypatch.setattr(cfg, "flex_aprovar_sozinho", True)
    monkeypatch.setattr(flex_motor, "saldos_bling", bling)
    monkeypatch.setattr(flex_motor, "montar_cliente", cliente)
    monkeypatch.setattr(redis_client, "redis", _Redis())
    # As provas comparam as chamadas e as consultas de duas rodadas, na ordem: o
    # desligar em paralelo (07/12/2026) embaralha a ordem com o banco de verdade.
    # Um de cada vez, a ordem é a do `_perigo`.
    monkeypatch.setattr(flex_motor, "_DESLIGAR_PARALELO", 1)


def _chave(c, valor, *, por_conta=True):  # noqa: F811
    c.mp.setattr(get_settings(), "flex_tag_por_conta", valor)
    c.mp.setattr(flex_config, "FLEX_PEDIDO_POR_CONTA", por_conta)
    flex_local.limpar_cache()


async def _entrar(*, gravar=True, fora=()) -> tuple[bool, str]:
    saida: list[str] = []
    async with flex_motor.session_scope() as s:
        ok = await entrada.rodar(s, gravar=gravar, fora=fora, saida=saida.append)
    return ok, "\n".join(saida)


async def _ativar(c: Cenario, db, *, fora=()) -> None:  # noqa: F811
    """O item 2 e a chave em "ativo"."""
    await db.commit()
    ok, saida = await _entrar(fora=fora)
    assert ok, saida
    _chave(c, "ativo")


async def _estados(db) -> dict[str, FlexAnuncioEstado]:
    await db.rollback()
    linhas = {e.external_id: e for e in (await db.execute(select(FlexAnuncioEstado))).scalars()}
    db.expunge_all()
    return linhas


async def _em_uso(db) -> dict[str, tuple[str | None, str | None]]:
    await db.rollback()
    q = select(StoreInfo.account_name, StoreInfoFlex.tag_em_uso, StoreInfoFlex.cidade_em_uso)
    linhas = await db.execute(q.join(StoreInfoFlex, StoreInfoFlex.store_info_id == StoreInfo.id))
    return {nome: (tag, cidade) for nome, tag, cidade in linhas}


async def _escolher(c: Cenario, db, conta: str, tag: str | None) -> None:  # noqa: F811
    """A tag da conta em Cadastros › Contas, direto no banco."""
    loja = select(StoreInfo.id).where(StoreInfo.account_name == conta).scalar_subquery()
    await db.execute(
        update(StoreInfoFlex)
        .where(StoreInfoFlex.store_info_id == loja)
        .values(flex_tag_id=c.tags[tag] if tag else None)
    )
    await db.commit()


async def _avisos(db, titulo=NAO_LIDAS) -> list[str]:
    await db.rollback()
    q = select(Alert.message).where(Alert.title == titulo)
    return list((await db.execute(q)).scalars())


async def _liberar(c: Cenario, conta: str, tag: str) -> dict:  # noqa: F811
    await flex_local.carregar()  # como a rota
    async with flex_motor.session_scope() as s:
        return await flex_tag_em_uso.liberar(s, c.iid[conta], tag, confirmar=True, por=c.dono)


def _escritas(c: Cenario):  # noqa: F811
    return [*c.ml.escritas, *(("shopee", e) for _a, e in c.shopee.escritas)]


async def _rodadas(c: Cenario, db) -> tuple[dict, list, list[str]]:  # noqa: F811
    """Quatro rodadas do zero (a última é a do pedido novo): as decisões e o estado de cada anúncio,
    as escritas na ordem e as consultas ao banco. Deixa tudo como estava."""
    ml, shopee = dict(c.ml.estado), {k: list(v) for k, v in c.shopee.canais.items()}
    sql: list[str] = []

    def anotar(_conexao, _cursor, comando, *_):
        sql.append(comando)

    motor_do_banco = db.get_bind()
    event.listen(motor_do_banco, "before_cursor_execute", anotar)
    try:
        for _ in range(3):
            assert (await flex_motor.rodar_motor())["rodou"]
        assert (await flex_motor.rodar_motor(ler=False, so_desligar=True))["rodou"]
    finally:
        event.remove(motor_do_banco, "before_cursor_execute", anotar)
    decisoes = {
        k: (e.desejado, e.motivo, e.saldo_sp, e.familias, e.observado, e.aguardando_aprovacao)
        for k, e in (await _estados(db)).items()
    }
    # A ordem dentro da conta é a que o banco devolver.
    por_conta = groupby(
        _escritas(c), key=lambda e: e[1][0][0] if e[0] == "shopee" else (e[0], e[1][:8])
    )
    escritas = [e for _conta, grupo in por_conta for e in sorted(grupo)]
    await db.execute(delete(FlexAnuncioEstado))
    await db.execute(delete(FlexLog).where(FlexLog.external_id.is_not(None)))
    await db.commit()
    c.ml.estado, c.shopee.canais = ml, shopee
    c.ml.chamadas.clear()
    c.shopee.chamadas.clear()
    return decisoes, escritas, sql


# ---- As duas provas ----------------------------------------------------------------------------


async def test_desligado_e_observar_iguais(c, db):  # noqa: F811
    """As mesmas consultas, decisões e escritas, sem ler nada da M-370, nem com contas em uso."""
    await _exemplo(c)
    await db.execute(update(StoreInfoFlex).values(tag_em_uso=".cd", cidade_em_uso="Saltinho"))
    await db.commit()
    _chave(c, "desligado")
    await _rodadas(c, db)  # a cidade de saída de cada conta já está lida

    def nao(*a, **k):
        raise AssertionError("só em ativo")

    for nome in ("ler", "da_rodada", "_em_uso"):
        c.mp.setattr(flex_tag_em_uso, nome, nao)
    fotos = []
    for valor in ("desligado", "observar", "qualquer"):
        _chave(c, valor)
        fotos.append(await _rodadas(c, db))
    assert fotos[0] == fotos[1] == fotos[2]
    decisoes, escritas, sql = fotos[0]
    assert len(decisoes) == 54 and len(escritas) == 26
    assert not any("store_info_flex" in x or "produto_tag_cidades" in x for x in sql)


async def test_ativo_com_as_10_contas_de_hoje_da_o_mesmo(c, db):  # noqa: F811
    await _exemplo(c)
    await db.commit()
    _chave(c, "observar")
    await _rodadas(c, db)
    hoje = await _rodadas(c, db)
    await _ativar(c, db)
    em_uso = await _em_uso(db)
    assert Counter(em_uso.values()) == {(".sp", SBC): 10, (None, None): 4}
    ativo = await _rodadas(c, db)
    assert ativo[:2] == hoje[:2]
    assert {d[0] for d in hoje[0].values()} == {"ligado", "desligado", "inelegivel"}
    assert await _em_uso(db) == em_uso and not await _avisos(db)
    # E com o limite de anúncios por família.
    c.mp.setattr(get_settings(), "flex_max_anuncios_por_familia", 2)
    limitado = await _rodadas(c, db)
    _chave(c, "desligado")
    assert (await _rodadas(c, db))[:2] == limitado[:2] != hoje[:2]


# ---- Item 2: o comando de entrada --------------------------------------------------------------


async def test_comando_de_entrada(c, db):  # noqa: F811
    await _exemplo(c)
    await c.conta("parada", ".cd", "shopee", ativo=False)  # o robô não move
    await db.commit()
    ok, saida = await _entrar(gravar=False)
    assert ok and "10 de 10 contas" in saida and "ML atlas" in saida and "poofy" not in saida
    assert set((await _em_uso(db)).values()) == {(None, None)}  # conferir não grava

    await _escolher(c, db, "loja7", None)
    await _escolher(c, db, "loja6", ".pi")
    ok, saida = await _entrar()
    assert not ok and "Shopee loja7: — (sem Cidade)" in saida
    assert "Shopee loja6: .pi (Piracicaba)" in saida
    for fora, recusa in [
        (["Shopee loja7"], "Shopee loja6"),
        (["Shopee loja7", "shopee  LOJA6", "ML atlas"], "ML atlas: está na tag do local"),
        (["Shopee loja7", "Shopee loja6", "ML poofy"], "ml poofy: o robô não move essa conta hoje"),
    ]:
        ok, saida = await _entrar(fora=fora)
        assert not ok and recusa in saida.split("RECUSADO")[1]
    assert set((await _em_uso(db)).values()) == {(None, None)}  # tudo ou nada

    for gravadas in (8, 0):  # de novo não muda nada
        ok, saida = await _entrar(fora=["Shopee loja7", "Shopee loja6"])
        assert ok and f"Gravado: {gravadas} contas" in saida
    em_uso = await _em_uso(db)
    assert em_uso["atlas"] == (".sp", SBC) and em_uso["loja7"] == (None, None) == em_uso["loja6"]
    # As de fora ficam sem tag em uso: o robô não mexe nelas.
    _chave(c, "ativo")
    await _rodadas(c, db)
    assert (await _em_uso(db))["loja6"] == (None, None)


async def test_entrada_recusa_tag_com_cidade_que_nao_e_a_do_local(c, db):  # noqa: F811
    await _exemplo(c)
    await db.execute(
        update(ProdutoTagCidade)
        .where(ProdutoTagCidade.produto_cadastro_id == c.tags[".sp"])
        .values(cidade="Santos")
    )
    await db.commit()
    ok, saida = await _entrar()
    assert not ok and "ML atlas: .sp (Santos)" in saida


# ---- Itens 1 e 3: só conta com tag em uso ------------------------------------------------------


async def test_conta_sem_tag_em_uso(c, db):  # noqa: F811
    """Depois da entrada: a nova em .sp entra sozinha; a de outra tag espera, sem ninguém mexer."""
    await _exemplo(c)
    await c.conta("nova", ".sp", "shopee", fk=False)
    await c.conta("espera", ".pi", "shopee", fk=False)
    for conta, ext in (("nova", "900"), ("espera", "901")):
        await c.anuncio(conta, ext, "dg010.sp", flex=False)
        await c.anuncio(conta, f"{ext}9", "dg030.ra", flex=True)
    await db.commit()
    ok, _ = await _entrar(fora=["Shopee espera"])
    assert ok
    nova = select(StoreInfo.id).where(StoreInfo.account_name == "nova").scalar_subquery()
    await db.execute(
        update(StoreInfoFlex).where(StoreInfoFlex.store_info_id == nova).values(tag_em_uso=None)
    )
    await db.commit()
    _chave(c, "ativo")
    for _ in range(2):
        await flex_motor.rodar_motor()
    assert (await _em_uso(db))["nova"] == (".sp", SBC)
    estados = await _estados(db)
    assert (estados["900"].observado, estados["9009"].observado) == ("ligado", "desligado")
    for ext in ("901", "9019"):
        e = estados[ext]
        assert (e.desejado, e.motivo, e.observado, e.aguardando_aprovacao) == (
            "inelegivel", flex_motor.MOTIVO_SEM_TAG_EM_USO, None, False
        )  # fmt: skip
    assert flex_textos.motivo_claro(flex_motor.MOTIVO_SEM_TAG_EM_USO).startswith("O sistema ainda")
    assert (await _em_uso(db))["poofy"] == (None, None)
    assert not any("poofy" in str(e) for e in _escritas(c))

    # Aprovar e o vigia: também não.
    with pytest.raises(flex_motor.FlexRegraError) as erro:
        await flex_motor.aprovar(c.iid["espera"], "901", por=c.dono)
    assert erro.value.codigo == "conta_fora_da_origem"
    prontas = await vigia_flex._contas_prontas(db)
    assert c.iid["nova"] in prontas and c.iid["espera"] not in prontas
    assert len(prontas) == 11
    # O botão à mão continua igual.
    r = await flex_motor.desligar(c.iid["espera"], "9019", por=c.dono)
    assert r["resultado"] == "ok"


async def test_alterar_local_nao_muda_a_conta_em_uso(c, db):  # noqa: F811
    await _exemplo(c)
    await _ativar(c, db)
    antes = await _rodadas(c, db)
    async with flex_motor.session_scope() as s:
        flex_local.usar(await flex_local.salvar(s, cidade="Piracicaba", lote="pi", por=None))
    depois = await _rodadas(c, db)
    dez = {k for k in antes[0] if not any(m in k for m in ("poofy", "m1", "m2", "m3"))}
    assert {k: antes[0][k] for k in dez} == {k: depois[0][k] for k in dez}


# ---- Itens 5 e 6: a tag muda em Contas ---------------------------------------------------------


async def test_troca_de_tag_vale_na_rodada_seguinte(c, db):  # noqa: F811
    """O EXEMPLO: a atlas troca .sp por .dv e segue o .dv; a aprovação feita com o .sp é refeita."""
    await _exemplo(c)
    await c.produto("dg020.dv", 9)
    c.mp.setattr(get_settings(), "flex_aprovar_sozinho", False)
    await _ativar(c, db)
    await flex_motor.rodar_motor()
    e = (await _estados(db))["MLBatlas0"]
    # M-707 item 6: liga sem pedir aprovação; o "tentar de novo" que ficou da
    # .sp é refeito com a .dv.
    assert (e.aguardando_aprovacao, e.saldo_sp) == (False, 16)
    await db.execute(
        update(FlexAnuncioEstado)
        .where(FlexAnuncioEstado.external_id == "MLBatlas0")
        .values(aprovado_em=datetime.now().astimezone())
    )
    # No ML, com a Cidade da tag nova: a conta sai de São Bernardo.
    await db.execute(
        update(ProdutoTagCidade)
        .where(ProdutoTagCidade.produto_cadastro_id == c.tags[".dv"])
        .values(cidade=SBC)
    )
    await _escolher(c, db, "atlas", ".dv")
    c.ml.chamadas.clear()
    await flex_motor.rodar_motor()
    estados = await _estados(db)
    assert (await _em_uso(db))["atlas"] == (".dv", SBC)
    assert (estados["MLBatlas0"].desejado, estados["MLBatlas0"].aprovado_em) == ("inelegivel", None)
    assert estados["MLBatlas0"].motivo.startswith("dg010.dv não existe ativo")
    assert (estados["MLBatlas3"].saldo_sp, estados["MLBatlas3"].aguardando_aprovacao) == (9, False)
    assert estados["MLBfiore0"].saldo_sp == 16  # as outras, como antes
    # O saldo conferido no Bling ao ligar é o da tag da conta (M-707 item 6: a
    # regra liga sozinha, nesta mesma rodada).
    assert c.ml.estado.get("MLBatlas3") is True


async def test_tag_renomeada_e_cidade_trocada(c, db):  # noqa: F811
    await _exemplo(c)
    await c.produto("dg010.sb", 5)
    await _ativar(c, db)
    await flex_motor.rodar_motor()
    sp = c.tags[".sp"]
    await db.execute(update(ProdutoCadastro).where(ProdutoCadastro.id == sp).values(nome=".sb"))
    await db.commit()
    await flex_motor.rodar_motor()
    assert Counter((await _em_uso(db)).values()) == {(".sb", SBC): 10, (None, None): 4}
    assert (await _estados(db))["MLBatlas0"].saldo_sp == 5

    cidade = update(ProdutoTagCidade).where(ProdutoTagCidade.produto_cadastro_id == sp)
    await db.execute(cidade.values(cidade="Santos"))
    await db.commit()
    c.ml.chamadas.clear()
    await flex_motor.rodar_motor()
    estados = await _estados(db)
    assert (await _em_uso(db))["atlas"] == (".sb", "Santos")
    # A conta do ML sai de outra cidade: como hoje, o robô não mexe nela.
    assert estados["MLBatlas0"].motivo.startswith("saída do Flex da conta fora de Santos")
    assert not c.ml.escritas and not await _avisos(db)
    # Excluída, a conta fica com a última cidade também.
    await db.execute(delete(StoreInfo).where(StoreInfo.account_name == "atlas"))
    await db.commit()
    await flex_motor.rodar_motor()
    motivo = (await _estados(db))["MLBatlas0"].motivo
    assert motivo.startswith("saída do Flex da conta fora de Santos")


@pytest.mark.parametrize("como", ["na_hora", "entre_rodadas"])
async def test_sem_tag_sai_na_hora(c, db, client, auth_as, como):  # noqa: F811
    await _exemplo(c)
    c.mp.setattr(get_settings(), "flex_aprovar_sozinho", False)
    await _ativar(c, db)
    await flex_motor.rodar_motor()
    # M-707 item 6: o motor não marca mais "esperando aprovação"; a marca que
    # ficou de antes (no banco) é a que a tela mostra — e sai na hora sem tag.
    await db.execute(
        update(FlexAnuncioEstado)
        .where(FlexAnuncioEstado.desejado == "ligado")
        .values(aguardando_aprovacao=True)
    )
    await db.commit()
    dono = await db.get(User, c.dono)
    db.expunge(dono)
    dono.role = UserRole.ADMIN
    auth_as(dono)

    async def esperando():
        r = await client.get("/api/flex/anuncios", params={"situacao": "aguardando", "limit": 500})
        return {i["external_id"] for i in r.json()["itens"] if i["aguardando_aprovacao"]}

    assert "MLBatlas0" in await esperando()
    if como == "na_hora":
        loja = (
            await db.execute(select(StoreInfo.id).where(StoreInfo.account_name == "atlas"))
        ).scalar_one()
        r = await client.patch(f"/api/pricing/store-info/{loja}", json={"flex_tag": None})
        assert r.status_code == 200, r.text
        assert (await _em_uso(db))["atlas"] == (None, None)
    else:
        await _escolher(c, db, "atlas", None)
    assert "MLBatlas0" not in await esperando()  # sem rodada nenhuma
    assert "MLBfiore0" in await esperando()
    for ext in list(c.ml.estado):
        c.ml.estado[ext] = True
    c.ml.chamadas.clear()
    await flex_motor.rodar_motor()
    assert (await _em_uso(db))["atlas"] == (None, None)
    assert c.ml.escritas and not any("atlas" in ext for _a, ext in c.ml.chamadas)
    assert not (await _estados(db))["MLBatlas0"].aguardando_aprovacao


async def test_sem_tag_no_meio_da_rodada_para_as_escritas(c, db):  # noqa: F811
    await _exemplo(c)
    await _ativar(c, db)
    aplicar = flex_motor._aplicar

    async def no_meio(*a, **k):
        await _escolher(c, db, "atlas", None)
        await aplicar(*a, **k)

    c.mp.setattr(flex_motor, "_aplicar", no_meio)
    r = await flex_motor.rodar_motor()
    assert r["sem_tag_em_uso"] == 4
    assert {ext[3:8] for _a, ext in c.ml.escritas} == {"fiore"}


async def test_todas_sem_tag_ou_tabela_vazia_nao_volta_ao_local(c, db):  # noqa: F811
    """Já entrou: ninguém em uso não é "como observar", ou ligaria e desligaria pelo .sp."""
    await _exemplo(c)
    await _ativar(c, db)
    await flex_motor.rodar_motor()
    antes = {k: (e.desejado, e.observado) for k, e in (await _estados(db)).items()}
    await db.execute(delete(StoreInfoFlex))
    await db.execute(update(Product).values(stock=0))
    await db.commit()
    c.ml.chamadas.clear()
    c.shopee.chamadas.clear()
    await flex_motor.rodar_motor()
    assert not _escritas(c)
    assert {k: (e.desejado, e.observado) for k, e in (await _estados(db)).items()} == antes
    assert await _avisos(db) == ["Nada foi ligado."]


# ---- Item 4: liberar, e item 8: o que já estava ligado -----------------------------------------


def _url(c, conta):  # noqa: F811
    return f"/api/flex/tag-por-conta/{c.iid[conta]}/liberar"


async def test_liberar_uma_conta(c, db, client, make_user, auth_as):  # noqa: F811
    await _exemplo(c)
    await db.commit()
    admin = await make_user(role=UserRole.ADMIN)
    db.expunge(admin)
    auth_as(admin)

    async def pedir(conta="poofy", tag=".cd", **corpo):
        r = await client.post(_url(c, conta), json={"tag": tag, **corpo})
        return r.status_code, r.json().get("detail", {}).get("code") or r.json()

    # Antes de a chave valer: só responde.
    assert (await pedir())[0] == 200
    assert await pedir(confirmar=True) == (409, "chave_desligada")
    await _ativar(c, db)
    await flex_tag_conta.observar()  # lê os anúncios das contas que esperam
    codigo, previa = await pedir()
    assert (codigo, previa) == (200, {
        "conta": "ML poofy", "tag": ".cd", "cidade": "Saltinho", "ligaria": 1,
        "desligaria": {"falta_de_saldo": 0, "sem_vinculo": 0, "sem_produto_na_tag": 1, "outros": 0},
        "sem_leitura": 0, "liberada": False,
    })  # fmt: skip
    assert (await _em_uso(db))["poofy"] == (None, None)
    assert await pedir(tag=".sp", confirmar=True) == (409, "outra_tag")
    assert await pedir("atlas", ".sp", confirmar=True) == (409, "nada_a_liberar")  # já em uso
    c.iid["nenhuma"] = uuid.uuid4()
    assert await pedir("nenhuma") == (409, "nada_a_liberar")
    assert (await client.post(_url(c, "poofy"), json={})).status_code == 422

    codigo, feita = await pedir(confirmar=True)
    assert codigo == 200 and feita == {**previa, "liberada": True}
    assert (await _em_uso(db))["poofy"] == (".cd", "Saltinho")
    assert (await _em_uso(db))["m1"] == (None, None)  # uma por vez
    log = (await db.execute(select(FlexLog).where(FlexLog.por == admin.id))).scalar_one()
    assert (log.acao, log.external_id, log.integration_id) == ("aprovar", None, c.iid["poofy"])
    assert ".cd (Saltinho)" in log.motivo
    assert await pedir(confirmar=True) == (409, "nada_a_liberar")
    c.ml.chamadas.clear()
    for _ in range(3):
        await flex_motor.rodar_motor()
    assert {k: v for k, v in c.ml.estado.items() if "poofy" in k} == {
        "MLBpoofy1": True, "MLBpoofy2": True, "MLBpoofy3": False
    }  # fmt: skip
    assert not any("m1" in ext for _a, ext in c.ml.escritas)


async def test_liberar_so_administrador(c, client, db, make_user, auth_as):  # noqa: F811
    await _exemplo(c)
    await db.commit()
    quem_ve = await make_user(role=UserRole.USER, permissions={"logistica": {"edit": True}})
    auth_as(quem_ve)
    corpo = {"tag": ".cd", "confirmar": True}
    assert (await client.post(_url(c, "poofy"), json=corpo)).status_code == 404  # não vê o Flex
    c.mp.setattr(flex_config, "pode_ver", lambda _u: True)
    r = await client.post(_url(c, "poofy"), json=corpo)
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "so_admin")
    assert set((await _em_uso(db)).values()) == {(None, None)}


async def test_conta_liberada_so_desliga_com_menos_de_1(c, db):  # noqa: F811
    """Ligado na 1ª leitura conta como do sistema: 1 peça basta. O ligado por fora depois, não."""
    for sku, stock in (("b001.18", 1), ("b003.20", 0), ("dg010.sp", 9)):
        await c.produto(sku, stock, "Mala" if sku[0] == "b" else "Celular")
    await c.conta("atlas", ".sp")
    await c.conta("poofy", ".cd", origem="Saltinho")
    await c.anuncio("poofy", "MLB1", "b001.18", flex=True)
    await c.anuncio("poofy", "MLB2", "b003.20", flex=True)
    await c.anuncio("poofy", "MLB3", "b001.18", flex=False)
    # Uma leitura velha, de quando o robô ainda mexia na conta.
    db.add(
        FlexAnuncioEstado(
            integration_id=c.iid["poofy"], external_id="MLB1", plataforma="ml",
            desejado="desligado", observado="desligado",
        )
    )  # fmt: skip
    await _ativar(c, db)
    assert (await _liberar(c, "poofy", "cd"))["liberada"]
    for _ in range(3):
        await flex_motor.rodar_motor()
    assert c.ml.escritas == [("desligar", "MLB2")]
    # Ligado por fora do DaVinci depois da liberação: precisa do saldo de ligar, como hoje.
    c.ml.estado["MLB3"] = True
    await flex_motor.rodar_motor()
    assert c.ml.escritas == [("desligar", "MLB2"), ("desligar", "MLB3")]


# ---- Item 9: a ordem das escritas --------------------------------------------------------------


async def test_ordem_das_escritas_com_conta_em_outra_tag(c, db):  # noqa: F811
    feitas: list[tuple[str, str]] = []

    async def escrever(_cli, *, external_id, acao, **_):
        feitas.append((acao, external_id))
        return "ok"

    async def nao(_iid):
        return False

    c.mp.setattr(flex_motor, "_escrever", escrever)
    c.mp.setattr(flex_motor, "_saiu_de_uso", nao)
    await c.conta("a", ".cd")
    await c.conta("b", ".sp")
    await db.commit()
    cd, sp = sorted(c.iid.values(), key=str)  # pela ordem de hoje, a do .cd viria antes
    integ = await flex_motor.integracoes_permitidas(db, {cd, sp})

    async def ordem(contas, teto, falhas=0):
        """`falhas`: as tentativas dos desligar de final 3, menos uma na do .cd
        (nunca abaixo de 0: desde 07/12/2026 o desligar que menos falhou vai antes)."""
        c.mp.setattr(get_settings(), "flex_teto_escritas_por_rodada", teto)
        feitas.clear()
        acoes = [
            flex_motor._Acao(
                iid, f"{tag}{n}", "ml", acao, True, None,
                tentativas=max(0, falhas - (tag == "cd")) if n == 3 else 0,
            )
            for acao, n in (("ligar", 1), ("desligar", 2), ("desligar", 3))
            for iid, tag in ((cd, "cd"), (sp, "sp"))
        ]  # fmt: skip
        with flex_local.fixar(flex_local.LocalFlex(contas=contas)):
            await flex_motor._aplicar(acoes, integ, {}, modo="ativo", por=None, resumo={})
        return [ext for _a, ext in feitas]

    tag = flex_local.TagDaConta
    outra = flex_local.TagsEmUso({cd: tag("Saltinho", "cd"), sp: tag(SBC, "sp")})
    todos = ["sp2", "sp3", "cd2", "cd3"]
    assert await ordem(outra, 50) == [*todos, "sp1", "cd1"]
    # 07/12/2026: o teto é só dos ligar — todo desligar sai.
    assert await ordem(outra, 1) == [*todos, "sp1"]
    assert await ordem(outra, 0) == todos
    # O que já falhou 2 vezes vem depois dos outros desligar.
    assert await ordem(outra, 50, falhas=9) == ["sp2", "cd2", "cd3", "sp3", "sp1", "cd1"]
    assert await ordem(outra, 0, falhas=9) == ["sp2", "cd2", "cd3", "sp3"]
    # Sem conta em outra tag, como hoje.
    mesma = flex_local.TagsEmUso({cd: tag(SBC, "sp"), sp: tag(SBC, "sp")})
    assert await ordem(mesma, 1) == await ordem(None, 1) == ["cd2", "cd3", "sp2", "sp3", "cd1"]


# ---- Item 10: o que não deu para ler -----------------------------------------------------------


@pytest.mark.parametrize("falha", ["tag, Cidade ou cadastro", "tudo"])
async def test_falha_ao_ler_so_desliga_e_avisa_uma_vez_por_hora(c, db, falha):  # noqa: F811
    await _exemplo(c)
    await _ativar(c, db)

    async def nao(*a, **k):
        raise RuntimeError("banco")

    with pytest.MonkeyPatch.context() as mp:
        if falha == "tudo":
            await flex_local.carregar(forcar=True)  # a última leitura boa
            mp.setattr(flex_tag_em_uso, "_em_uso", nao)
        mp.setattr(flex_tag_conta, "_contas", nao)
        for _ in range(3):
            assert (await flex_motor.rodar_motor())["rodou"]
    assert await _avisos(db) == ["Nada foi ligado."]
    # Pela última leitura boa, desligou o mesmo que desligaria; ligar, nada.
    assert len(c.ml.escritas) == 8 and {a for a, _ in c.ml.escritas} == {"desligar"}
    estados = await _estados(db)
    assert estados["MLBatlas0"].desejado == "ligado" and not c.ml.estado["MLBatlas0"]
    assert Counter((await _em_uso(db)).values())[(".sp", SBC)] == 10
    for _ in range(2):  # voltou a ler
        await flex_motor.rodar_motor()
    assert c.ml.estado["MLBatlas0"]


async def test_sem_nenhuma_leitura_a_rodada_nao_mexe(c, db):  # noqa: F811
    await _exemplo(c)
    await _ativar(c, db)

    async def nao(*a, **k):
        raise RuntimeError("banco")

    c.mp.setattr(flex_tag_em_uso, "_em_uso", nao)
    c.mp.setattr(flex_tag_conta, "_contas", nao)
    await flex_motor.rodar_motor()
    assert not c.ml.chamadas and not await _estados(db)
    assert await _avisos(db) == ["Nada foi ligado."]


async def test_ml_em_tag_sem_cidade_so_desliga_pela_anterior(c, db):  # noqa: F811
    await _exemplo(c)
    await _ativar(c, db)
    await _escolher(c, db, "atlas", ".ra")  # sem Cidade
    for _ in range(3):
        await flex_motor.rodar_motor()
    assert (await _em_uso(db))["atlas"] == (".sp", SBC)
    assert await _avisos(db) == ["Nada foi ligado em ML atlas."]
    acoes = {(a, ext[3:8]) for a, ext in c.ml.escritas}
    assert acoes == {("desligar", "atlas"), ("desligar", "fiore"), ("ligar", "fiore")}


async def test_sem_os_codigos_do_cd_a_conta_do_cd_fica_parada(c, db):  # noqa: F811
    """As malas do .cd não têm tag: sem a lista delas, todas pareceriam fora da tag."""
    await _exemplo(c)
    await _ativar(c, db)
    await _liberar(c, "poofy", ".cd")
    lidos = flex_tag_conta._sem_tag

    async def vazio(*a, **k):
        return frozenset(), frozenset()

    c.mp.setattr(flex_tag_conta, "_sem_tag", vazio)
    await flex_motor.rodar_motor()
    assert not any("poofy" in ext for _a, ext in c.ml.chamadas)
    assert await _avisos(db) == ["Nada foi ligado em contas em .cd."]
    c.mp.setattr(flex_tag_conta, "_sem_tag", lidos)
    await flex_motor.rodar_motor()
    assert c.ml.estado["MLBpoofy1"] and not c.ml.estado["MLBpoofy3"]
    # Falhou depois de já ter lido: vale a última lista, só para desligar.
    c.mp.setattr(flex_tag_conta, "_sem_tag", vazio)
    await flex_motor.rodar_motor()
    assert c.ml.estado["MLBpoofy1"] and not c.ml.estado["MLBpoofy2"]


# ---- Itens 11 e 12: quando "ativo" vale como "observar" ----------------------------------------


@pytest.mark.parametrize("caso", ["sem conta em uso", "pedido por local", "sem a tabela"])
async def test_ativo_vale_como_observar(c, db, caso):  # noqa: F811
    await _exemplo(c)
    await db.commit()
    _chave(c, "observar")
    await _rodadas(c, db)
    hoje = await _rodadas(c, db)
    if caso == "pedido por local":
        assert (await _entrar())[0]
        await _escolher(c, db, "atlas", ".dv")  # nem a troca de tag muda o robô
        await _escolher(c, db, "fiore", None)
    _chave(c, "ativo", por_conta=caso != "pedido por local")
    nome = f'"{StoreInfoFlex.__table__.schema}".store_info_flex'
    if caso == "sem a tabela":
        await db.execute(text(f"ALTER TABLE {nome} RENAME TO store_info_flex_fora"))
        await db.commit()
    try:
        assert (await _rodadas(c, db))[:2] == hoje[:2]
    finally:
        if caso == "sem a tabela":
            await db.execute(text(f"ALTER TABLE {nome}_fora RENAME TO store_info_flex"))
            await db.commit()
    assert not await _avisos(db)


def test_a_constante_do_pedido_por_conta():
    from pathlib import Path

    codigo = Path(flex_config.__file__).read_text()
    assert "\nFLEX_PEDIDO_POR_CONTA = True\n" in codigo  # M-373


async def test_conta_em_outra_tag_com_o_pedido_ainda_por_local(c, db):  # noqa: F811
    """Item 12: só desliga, pela tag dela, e avisa; o resto como hoje; em uso fica guardado."""
    await _exemplo(c)
    await _ativar(c, db)
    await _liberar(c, "poofy", ".cd")
    _chave(c, "ativo", por_conta=False)
    for _ in range(3):
        await flex_motor.rodar_motor()
    assert await _avisos(db, "Flex: conta em outra tag") == ["Nada foi ligado nas contas em .cd."]
    assert {k: v for k, v in c.ml.estado.items() if "poofy" in k} == {
        "MLBpoofy1": True, "MLBpoofy2": False, "MLBpoofy3": False
    }  # fmt: skip
    assert ("ligar", "MLBatlas0") in c.ml.escritas
    assert (await _em_uso(db))["poofy"] == (".cd", "Saltinho")
    # Devolvida ao .sp: o local de saída volta a valer para ela (a saída é em outra cidade).
    await _escolher(c, db, "poofy", ".sp")
    await flex_motor.rodar_motor()
    assert (await _estados(db))["MLBpoofy1"].motivo.startswith("saída do Flex da conta fora de São")


# ---- Item 13: a conferência --------------------------------------------------------------------


async def test_situacao_de_cada_conta(c, db):  # noqa: F811
    await _exemplo(c)
    await c.conta("sem", None, "shopee")
    await db.commit()

    async def situacao():
        async with flex_motor.session_scope() as s:
            contas = await flex_tag_conta.calcular(s)
            por_id = await flex_tag_em_uso.situacao(s, contas)
        return {x.conta: por_id[x.store_id] for x in contas}

    antes = await situacao()
    assert {n for n, x in antes.items() if x.espera_liberacao} == {"poofy", "m1", "m2", "m3"}
    assert not any(x.tag or x.desde for x in antes.values())
    await _ativar(c, db, fora=["Shopee sem"])
    depois = await situacao()
    assert depois["atlas"].tag == ".sp"
    assert depois["atlas"].desde.date() == flex_motor._agora().date()
    assert not depois["atlas"].espera_liberacao and not depois["sem"].espera_liberacao
    assert depois["poofy"].espera_liberacao


async def test_conferencia(c, db, client, make_user, auth_as):  # noqa: F811
    await _exemplo(c)
    await c.conta("kia", ".sp", "shopee", archived_at=datetime.now(UTC))
    await db.commit()
    admin = await make_user(role=UserRole.ADMIN)
    db.expunge(admin)
    auth_as(admin)

    async def ler():
        r = await client.get("/api/flex/tag-por-conta")
        assert r.status_code == 200, r.text
        return {x["conta"]: x for x in r.json()["contas"]}, r.json()["avisos"]

    def item_13(linha):
        return linha["tag_em_uso"], linha["desde"], linha["espera_liberacao"]

    contas, avisos = await ler()  # chave desligada
    assert item_13(contas["atlas"]) == ("—", "—", "—")
    assert item_13(contas["poofy"]) == ("—", "—", "Sim")
    kia = "O robô move hoje e ficaria de fora: Shopee kia (sem conta em Cadastros › Contas)."
    assert kia in avisos

    await _ativar(c, db, fora=["Shopee kia"])
    for _ in range(2):
        await flex_motor.rodar_motor()
    await flex_tag_conta.observar()
    contas, avisos = await ler()
    assert item_13(contas["atlas"])[::2] == (".sp", "—")
    assert contas["atlas"]["situacao"] == "Igual a hoje"
    assert item_13(contas["poofy"]) == ("—", "—", "Sim")
    assert (contas["poofy"]["situacao"], contas["poofy"]["diferente_de_hoje"]) == ("Muda", 2)
    assert kia not in avisos  # como no robô: sem tag em uso, ele não mexe nela

    # Liberada, o robô de hoje já é o da tag dela.
    await _liberar(c, "poofy", ".cd")
    em = datetime(2026, 12, 4, 1, 30, tzinfo=UTC)
    await db.execute(update(StoreInfoFlex).values(em_uso_desde=em))
    await db.commit()
    contas, _ = await ler()
    assert item_13(contas["poofy"]) == (".cd", "03/12/2026 22:30", "—")
    assert contas["poofy"]["situacao"] == "Igual a hoje"
    assert contas["poofy"]["diferente_de_hoje"] == 0
    r = await client.get("/api/flex/tag-por-conta", params={"formato": "xlsx"})
    titulos, *linhas = load_workbook(BytesIO(r.content))["Contas"].values
    poofy = next(dict(zip(titulos, x, strict=True)) for x in linhas if x[1] == "poofy")
    assert [poofy[t] for t in ("Tag em uso", "Desde", "Espera liberação")] == [
        ".cd", datetime(2026, 12, 3, 22, 30), "—"
    ]  # fmt: skip


# ---- Revisão (03/12/2026) ----------------------------------------------------------------------


def _falha_a_1a(c, nome="_em_uso"):  # noqa: F811
    """A 1ª leitura das tags em uso do processo cai, uma vez só."""
    ler, vezes = getattr(flex_tag_em_uso, nome), []

    async def cai(*a):
        vezes.append(1)
        if len(vezes) == 1:
            raise RuntimeError("a conexão caiu")
        return await ler(*a)

    c.mp.setattr(flex_tag_em_uso, nome, cai)


@pytest.mark.parametrize("por_conta", [True, False])
async def test_leitura_que_falha_ao_subir_nao_faz_a_entrada(c, db, por_conta):  # noqa: F811
    """Sem o comando de entrada, "ativo" vale como "observar": uma falha não põe conta em uso."""
    await _exemplo(c)
    await _escolher(c, db, "loja7", None)
    await _escolher(c, db, "loja6", ".pi")
    _chave(c, "observar")
    await _rodadas(c, db)
    hoje = await _rodadas(c, db)
    _chave(c, "ativo", por_conta=por_conta)
    _falha_a_1a(c)
    assert (await _rodadas(c, db))[:2] == hoje[:2]
    assert set((await _em_uso(db)).values()) == {(None, None)}
    assert not (await db.execute(select(FlexLog).where(FlexLog.external_id.is_(None)))).all()
    assert not await _avisos(db)


@pytest.mark.parametrize(
    "como",
    ["renomeada", "integracao renomeada", "nome repetido", "arquivada", "excluida", "conflito"],
)
async def test_conta_que_perde_a_integracao_continua_desligando(c, db, como):  # noqa: F811
    """A conta quase sempre se liga à integração pelo nome. Sem a ligação, nada é ligado, e o
    anúncio sem peça sai, mesmo com o processo reiniciado."""
    await _exemplo(c)
    await _ativar(c, db)
    for _ in range(3):
        await flex_motor.rodar_motor()
    assert c.ml.estado["MLBatlas0"] and c.ml.estado["MLBfiore0"]
    loja = update(StoreInfo).where(StoreInfo.account_name == "atlas")
    if como == "renomeada":
        await db.execute(loja.values(account_name="atlas nova"))
    elif como == "integracao renomeada":
        integ = update(Integration).where(Integration.id == c.iid["atlas"])
        await db.execute(integ.values(name="atlas nova"))
    elif como == "nome repetido":
        await c.conta("atlas", ".sp", integracao=False)
    elif como == "arquivada":
        await db.execute(loja.values(archived_at=datetime.now().astimezone()))
    elif como == "excluida":
        await db.execute(delete(StoreInfo).where(StoreInfo.account_name == "atlas"))
    else:  # duas contas na mesma integração, com tags diferentes
        await db.execute(loja.values(integration_id=c.iid["atlas"]))
        await c.conta("outra", ".pi", integracao="atlas")
    await db.execute(update(Product).where(Product.sku == "dg020.sp").values(stock=50))
    await db.execute(update(Product).where(Product.sku == "dg010.sp").values(stock=0))
    await db.commit()
    c.ml.chamadas.clear()
    flex_local.limpar_cache()
    for _ in range(3):
        await flex_motor.rodar_motor()
    assert not c.ml.estado["MLBatlas0"] and not c.ml.estado["MLBfiore0"]
    assert {ext[3:8] for a, ext in c.ml.escritas if a == "ligar"} == {"fiore"}
    nome = "atlas nova" if como == "integracao renomeada" else "atlas"
    assert await _avisos(db) == [f"Nada foi ligado em ML {nome}."]
    # "—" na conta: o robô não mexe mais nela, nem para desligar.
    if como == "renomeada":
        await _escolher(c, db, "atlas nova", None)
        c.ml.estado["MLBatlas0"] = True
        for _ in range(2):
            await flex_motor.rodar_motor()
        assert c.ml.estado["MLBatlas0"]


async def test_outra_conta_cd_na_mesma_integracao_nao_para_a_liberada(c, db):  # noqa: F811
    await _exemplo(c)
    await _ativar(c, db)
    await _liberar(c, "poofy", ".cd")
    await c.conta("poofy 2", ".cd", integracao="poofy")  # espera a liberação
    await db.commit()
    for _ in range(3):
        await flex_motor.rodar_motor()
    assert c.ml.estado["MLBpoofy2"] and not await _avisos(db)


async def test_previa_de_liberar_conta_da_shopee(c, db, client, make_user, auth_as):  # noqa: F811
    await _exemplo(c)
    await c.conta("vita", ".pi", "shopee", fk=False)
    await c.anuncio("vita", "901", "dg010.sp", flex=False)
    await c.anuncio("vita", "902", "dg030.ra", flex=True)
    await _ativar(c, db, fora=["Shopee vita"])
    await flex_motor.rodar_motor()
    await flex_tag_conta.observar()
    auth_as(await make_user(role=UserRole.ADMIN))
    r = (await client.post(_url(c, "vita"), json={"tag": ".pi"})).json()
    assert (r["ligaria"], r["sem_leitura"]) == (1, 0)
    assert r["desligaria"]["sem_produto_na_tag"] == 1
    assert not {"901", "902"} & {ext for _a, (ext, _payload) in c.shopee.escritas}


async def test_kit_sem_composicao_nao_liga_nem_desliga(c, db):  # noqa: F811
    """A composição some do cache quando o Bling responde sem a estrutura: o estoque do kit segue
    valendo para quem já está ligado."""
    await _exemplo(c)
    await _ativar(c, db)
    await _liberar(c, "poofy", ".cd")
    for _ in range(3):
        await flex_motor.rodar_motor()
    assert c.ml.estado["MLBpoofy2"]
    await c.anuncio("poofy", "MLBpoofy4", "b002.12.18", flex=False)
    await db.execute(delete(BlingKitComponent))
    await db.commit()
    for _ in range(3):
        await flex_motor.rodar_motor()
    assert c.ml.estado["MLBpoofy2"] and not c.ml.estado["MLBpoofy4"]
    assert (await _estados(db))["MLBpoofy4"].motivo == "b002.12.18: kit sem a composição"
    await db.execute(update(Product).where(Product.sku == "b002.12.18").values(stock=0))
    await db.commit()
    await flex_motor.rodar_motor()
    assert not c.ml.estado["MLBpoofy2"]


async def test_lista_do_cd_que_encolhe_de_repente_nao_vale(c, db):  # noqa: F811
    """A Categoria "Mala" perdeu o nome: as malas não deixaram de ser do .cd."""
    await _exemplo(c)
    await c.produto("u001.110", 9, "Eletro")
    await _ativar(c, db)
    await _liberar(c, "poofy", ".cd")
    for _ in range(3):
        await flex_motor.rodar_motor()
    malas = update(ProductCategory).where(ProductCategory.name != "Eletro")
    await db.execute(malas.values(name="Z"))
    await db.commit()
    await flex_motor.rodar_motor()
    assert c.ml.estado["MLBpoofy1"] and c.ml.estado["MLBpoofy2"]
    assert await _avisos(db) == ["Nada foi ligado em contas em .cd."]


async def test_tag_cd_renomeada_nao_desliga_as_malas(c, db):  # noqa: F811
    await _exemplo(c)
    await c.produto("b030.cd", 9, "Mala")
    await c.produto("b003.12.18", 9, "Mala Kit", formato="E", de=("b002.12", "b030.cd"))
    await c.anuncio("poofy", "MLBpoofy4", "b003.12.18", flex=False)
    await _ativar(c, db)
    await _liberar(c, "poofy", ".cd")
    for _ in range(3):
        await flex_motor.rodar_motor()
    assert all(c.ml.estado[f"MLBpoofy{n}"] for n in (1, 2, 4))
    cd = update(ProdutoCadastro).where(ProdutoCadastro.id == c.tags[".cd"])
    await db.execute(cd.values(nome=".ct"))
    await db.commit()
    for _ in range(2):
        await flex_motor.rodar_motor()
    assert all(c.ml.estado[f"MLBpoofy{n}"] for n in (1, 2, 4))
    assert (await _em_uso(db))["poofy"] == (".cd", "Saltinho")
    assert await _avisos(db) == ["Nada foi ligado em ML poofy."]
    # Trocar a tag da conta, com a .cd no cadastro, continua valendo na rodada seguinte.
    await db.execute(cd.values(nome=".cd"))
    await _escolher(c, db, "poofy", ".pi")
    await flex_motor.rodar_motor()
    assert (await _em_uso(db))["poofy"] == (".pi", "Piracicaba")


async def test_anuncio_novo_da_conta_liberada_segue_a_regra_de_sempre(c, db):  # noqa: F811
    """O item 8 vale para o que já estava ligado quando a conta foi liberada."""
    await c.produto("b001.18", 1, "Mala")
    await c.produto("dg010.sp", 9)
    await c.conta("atlas", ".sp")
    await c.conta("poofy", ".cd", origem="Saltinho")
    await c.anuncio("poofy", "MLB1", "b001.18", flex=True)
    await _ativar(c, db)
    await _liberar(c, "poofy", "cd")
    await flex_motor.rodar_motor()
    liberada = FlexLog.acao == "aprovar", FlexLog.external_id.is_(None)
    for linha in (await db.execute(select(FlexLog))).scalars():  # 60 dias depois
        linha.criado_em -= timedelta(days=60)
    await c.anuncio("poofy", "MLB2", "b001.18", flex=True)
    await db.commit()
    assert (await db.execute(select(FlexLog.id).where(*liberada))).scalar_one()
    for _ in range(3):
        await flex_motor.rodar_motor()
    assert c.ml.escritas == [("desligar", "MLB2")]


@pytest.mark.parametrize(
    ("no_meio", "codigo"),
    [("outro libera", "nada_a_liberar"), ("outra tag", "outra_tag"), ("sem tag", "nada_a_liberar")],
)
async def test_conta_que_muda_enquanto_libera(c, db, no_meio, codigo):  # noqa: F811
    await _exemplo(c)
    await _ativar(c, db)
    situacao = flex_tag_em_uso.situacao

    async def devagar(session, contas):
        por_id = await situacao(session, contas)
        c.mp.setattr(flex_tag_em_uso, "situacao", situacao)
        if no_meio == "outro libera":
            await _liberar(c, "poofy", ".cd")
        else:
            await _escolher(c, db, "poofy", ".pi" if no_meio == "outra tag" else None)
        return por_id

    c.mp.setattr(flex_tag_em_uso, "situacao", devagar)
    with pytest.raises(flex_motor.FlexRegraError) as erro:
        await _liberar(c, "poofy", ".cd")
    assert erro.value.codigo == codigo
    em_uso = (".cd", "Saltinho") if no_meio == "outro libera" else (None, None)
    assert (await _em_uso(db))["poofy"] == em_uso
    feitas = select(FlexLog).where(FlexLog.acao == "aprovar", FlexLog.external_id.is_(None))
    assert len((await db.execute(feitas)).all()) == (no_meio == "outro libera")


async def test_liberar_sem_a_tabela(c, db, client, make_user, auth_as):  # noqa: F811
    await _exemplo(c)
    await db.commit()
    auth_as(await make_user(role=UserRole.ADMIN))
    nome = f'"{StoreInfoFlex.__table__.schema}".store_info_flex'
    await db.execute(text(f"ALTER TABLE {nome} RENAME TO store_info_flex_fora"))
    await db.commit()
    try:
        r = await client.post(_url(c, "poofy"), json={"tag": ".cd", "confirmar": True})
        assert (r.status_code, r.json()["detail"]["code"]) == (409, "nada_a_liberar")
    finally:
        await db.execute(text(f"ALTER TABLE {nome}_fora RENAME TO store_info_flex"))
        await db.commit()


async def test_aprovacao_feita_com_a_tag_antiga_nao_passa_pelo_traco(c, db):  # noqa: F811
    """.sp aprovado, "—" e .dv liberado sem rodada no meio: a aprovação é refeita."""
    await _exemplo(c)
    await c.produto("dg010.dv", 9)
    c.mp.setattr(get_settings(), "flex_aprovar_sozinho", False)
    cidade = update(ProdutoTagCidade).where(ProdutoTagCidade.produto_cadastro_id == c.tags[".dv"])
    await db.execute(cidade.values(cidade=SBC))
    await _ativar(c, db)
    await flex_motor.rodar_motor()
    aprovado = update(FlexAnuncioEstado).where(FlexAnuncioEstado.external_id == "MLBatlas0")
    await db.execute(aprovado.values(aprovado_em=datetime.now().astimezone()))
    await _escolher(c, db, "atlas", None)
    await db.execute(
        update(StoreInfoFlex).where(StoreInfoFlex.flex_tag_id.is_(None)).values(tag_em_uso=None)
    )
    await _escolher(c, db, "atlas", ".dv")
    await db.execute(
        update(StoreInfoFlex)
        .where(StoreInfoFlex.flex_tag_id == c.tags[".dv"])
        .values(tag_em_uso=None)
    )
    await db.commit()
    await _liberar(c, "atlas", ".dv")
    for _ in range(2):
        await flex_motor.rodar_motor()
    e = (await _estados(db))["MLBatlas0"]
    # M-707 item 6: a aprovação velha some e não é ela que liga — é a regra da
    # .dv (9 peças), sem pedir aprovação.
    assert (e.aprovado_em, e.aguardando_aprovacao, e.saldo_sp) == (None, False, 9)
    assert c.ml.estado["MLBatlas0"] is True


async def test_troca_feita_pelo_robo_nao_e_de_quem_aprovou(c, db):  # noqa: F811
    """Aprovar roda o robô dentro do pedido da pessoa: a tag que ele acerta não é troca dela."""
    await _exemplo(c)
    await _ativar(c, db)
    sp = update(ProdutoCadastro).where(ProdutoCadastro.id == c.tags[".sp"])
    await db.execute(sp.values(nome=".sb"))
    await db.commit()
    ator = contexto.Ator("POST", "/api/flex", grava=True, escrita=True, user_id=c.dono)
    marca = contexto.abrir(ator)
    try:
        await flex_motor.rodar_motor()
    finally:
        contexto.fechar(marca)
    assert (await _em_uso(db))["atlas"] == (".sb", SBC)
    trocas = select(HistoricoAlteracao).where(HistoricoAlteracao.tabela == "store_info_flex")
    assert not (await db.execute(trocas)).all()


async def test_desligar_recusado_nao_segura_as_outras_contas(c, db):  # noqa: F811
    """A conta liberada tem mais anúncio recusando desligar do que cabe por hora."""
    await c.produto("b001.18", 0, "Mala")
    await c.produto("b002.18", 5, "Mala")
    await c.produto("dg010.sp", 9)
    await c.produto("dg020.sp", 9)
    await c.conta("atlas", ".sp")
    await c.conta("m1", ".cd", origem="Saltinho")
    c.mp.setattr(get_settings(), "flex_teto_escritas_por_rodada", 5)
    for n in range(21):
        await c.anuncio("m1", f"MLBm{n}", "b001.18", flex=True)
        c.ml.desligar_resposta[f"MLBm{n}"] = flex_api.ResultadoFlex(
            flex_api.INELEGIVEL, detalhe="item down", status_http=403
        )
    await c.anuncio("atlas", "MLBliga", "dg010.sp", flex=False)
    await c.anuncio("atlas", "MLBdesliga", "dg020.sp", flex=True)
    await _ativar(c, db)
    await _liberar(c, "m1", ".cd")
    await flex_motor.rodar_motor()
    await db.execute(update(Product).where(Product.sku == "dg020.sp").values(stock=0))
    await db.commit()
    agora = flex_motor._agora()
    for n in range(1, 16):
        c.mp.setattr(flex_motor, "_agora", lambda n=n: agora + timedelta(minutes=16 * n))
        await flex_motor.rodar_motor()
        assert not c.ml.estado["MLBdesliga"]  # o do local de saída vem antes
    assert c.ml.estado["MLBliga"]


# ---- Revisão final (03/12/2026) ----------------------------------------------------------------


async def _traco(c, db, client, auth_as, conta, *depois):  # noqa: F811
    """Um administrador põe a conta em "—" na tela de Contas e, em seguida, nas tags `depois`."""
    dono = await db.get(User, c.dono)
    db.expunge(dono)
    dono.role = UserRole.ADMIN
    auth_as(dono)
    loja = select(StoreInfo.id).where(StoreInfo.account_name == conta)
    url = f"/api/pricing/store-info/{(await db.execute(loja)).scalar_one()}"
    for tag in (None, *depois):
        assert (await client.patch(url, json={"flex_tag": tag})).status_code == 200


@pytest.mark.parametrize("chave", ["desligado", "observar", "ativo"])
async def test_do_traco_para_outra_tag_espera_liberacao(c, db, client, auth_as, chave):  # noqa: F811
    await _exemplo(c)
    await _ativar(c, db)
    _chave(c, chave)
    await _traco(c, db, client, auth_as, "loja0", ".pi")
    _chave(c, "ativo")
    await flex_motor.rodar_motor()
    em_uso = await _em_uso(db)
    assert (em_uso["loja0"], em_uso["loja1"]) == ((None, None), (".sp", SBC))


@pytest.mark.parametrize(
    ("conta", "antes", "recriada", "desliga"),
    [
        ("atlas", "—", "não", False),  # "—" e, depois, excluída
        ("atlas", None, None, False),  # recriada em "—"
        ("atlas", None, ".pi", False),  # espera a liberação
        ("poofy", None, ".cd", True),  # também, mas na mesma tag
    ],
)
async def test_conta_excluida(c, db, client, auth_as, conta, antes, recriada, desliga):  # noqa: F811
    """O robô só desliga, pela tag que ela tinha (`test_conta_que_perde_a_integracao...`), a não ser
    que ela tenha passado a "—" ou que a integração já seja de uma conta em outra tag."""
    await _exemplo(c)
    await _ativar(c, db)
    await _liberar(c, "poofy", ".cd")
    for _ in range(3):
        await flex_motor.rodar_motor()
    ligado = {"atlas": "MLBatlas0", "poofy": "MLBpoofy1"}[conta]
    assert c.ml.estado[ligado]
    if antes:
        await _traco(c, db, client, auth_as, conta)
    await db.execute(delete(StoreInfo).where(StoreInfo.account_name == conta))
    if recriada != "não":
        await c.conta(conta, recriada, integracao=False, fk=False)
    await db.execute(
        update(Product).where(Product.sku.in_(["dg010.sp", "b025.12"])).values(stock=0)
    )
    await db.commit()
    c.ml.chamadas.clear()
    for _ in range(2):
        await flex_motor.rodar_motor()
    assert c.ml.estado[ligado] is not desliga
    assert not any(a == "ligar" and conta in ext for a, ext in c.ml.escritas)
    assert await _avisos(db) == ([f"Nada foi ligado em ML {conta}."] if desliga else [])


async def test_lista_do_cd_vale_depois_de_reiniciar(c, db):  # noqa: F811
    """Com o processo novo, a lista que encolheu continua sendo leitura que falhou."""
    await _exemplo(c)
    await c.produto("u001.110", 9, "Eletro")
    await _ativar(c, db)
    await _liberar(c, "poofy", ".cd")
    for _ in range(3):
        await flex_motor.rodar_motor()
    malas = update(ProductCategory).where(ProductCategory.name != "Eletro")
    await db.execute(malas.values(name="Z"))
    await db.execute(update(Product).where(Product.sku == "b025.12").values(stock=0))
    await db.commit()
    flex_local.limpar_cache()
    importlib.reload(flex_tag_em_uso)
    await flex_motor.rodar_motor()
    # Pela última lista boa, desliga a sem peça e mantém o kit.
    assert not c.ml.estado["MLBpoofy1"] and c.ml.estado["MLBpoofy2"]
    assert await _avisos(db) == ["Nada foi ligado em contas em .cd."]


@pytest.mark.parametrize(
    ("chave", "motivo"),
    [
        ("desligado", "sem lote de venda"),
        ("observar", "sem lote de venda"),
        ("ativo", "kit sem a composição"),
    ],
)
async def test_kit_sem_composicao_so_muda_em_ativo(c, db, chave, motivo):  # noqa: F811
    """A conta de "observar", e a conferência, continuam as que já estavam no ar."""
    await _exemplo(c)
    await db.execute(delete(BlingKitComponent))
    _chave(c, chave)
    assert motivo in (await c.decisao("poofy", "MLBpoofy2")).motivo
