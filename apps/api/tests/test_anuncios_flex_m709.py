"""M-709 (10/12/2026): a leitura do Flex que o robô do ERP guarda para Estoque › Anúncios
(app/erp_local/anuncios_flex.ler), contra o banco do DaVinci: só SELECT.

- armazém de cada integração = a coluna Flex de Cadastros › Contas (store_info_flex); conta com
  "—", arquivada, de outra plataforma ou integração com armazéns diferentes: fora;
- o Flex lido de cada anúncio = flex_anuncio_estado (o robô do Flex), só das contas com armazém;
  as leituras do Observar da M-365 (flex_tag_leitura) não contam;
- a Tag de envio do cadastro dos códigos sem tag (produto_regras.tag_envio_id).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.erp_local import anuncios_flex
from app.models import (
    FlexAnuncioEstado,
    FlexTagLeitura,
    Integration,
    IntegrationPlatform,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    StoreInfo,
    StoreInfoFlex,
)
from app.security.cipher import encrypt_json
from app.services.flex_tag_conta import _RELER_EM


async def _tabelas(db):
    contagens = {}
    for modelo in (FlexAnuncioEstado, FlexTagLeitura, StoreInfo, StoreInfoFlex, ProdutoRegra):
        contagens[modelo.__tablename__] = (
            await db.execute(select(func.count()).select_from(modelo))
        ).scalar()
    return contagens


async def test_le_contas_estados_e_tags_do_cadastro(db, make_user):
    dono = (await make_user()).id
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave="tag_envio")
    db.add(tipo)
    await db.flush()
    tags = {}
    for nome in (".sp", ".cd", ".ci"):
        t = ProdutoCadastro(tipo_id=tipo.id, nome=nome)
        db.add(t)
        await db.flush()
        tags[nome] = t.id

    async def integracao(nome, plataforma=IntegrationPlatform.ML):
        i = Integration(
            user_id=dono, platform=plataforma, name=nome, credentials=encrypt_json({"t": "t"})
        )
        db.add(i)
        await db.flush()
        return i.id

    async def conta(nome, iid, tag, plataforma="ml", arquivada=False):
        s = StoreInfo(
            user_id=dono,
            platform=plataforma,
            account_name=nome,
            integration_id=iid,
            archived_at=datetime.now(UTC) if arquivada else None,
        )
        db.add(s)
        await db.flush()
        if tag:
            db.add(StoreInfoFlex(store_info_id=s.id, flex_tag_id=tags[tag]))

    atlas, kfa, fiore = (
        await integracao("atlas"),
        await integracao("kfa"),
        await integracao("fiore"),
    )
    mega = await integracao("mega", IntegrationPlatform.SHOPEE)
    mista = await integracao("mista", IntegrationPlatform.SHOPEE)
    velha = await integracao("velha")
    await conta("atlas", atlas, ".sp")
    await conta("kfa", kfa, ".cd")
    await conta("fiore", fiore, None)  # "—"
    await conta("mega 1", mega, ".sp", "shopee")
    await conta("mega 2", mega, ".cd", "shopee")  # dois armazéns na mesma integração: nenhum
    await conta("mista 1", mista, ".ci", "shopee")
    await conta("mista 2", mista, None, "shopee")  # .ci e "—" na mesma integração: nenhum
    await conta("velha", velha, ".sp", arquivada=True)

    agora = datetime.now(UTC)

    def estado(iid, ext, observado, quando):
        return FlexAnuncioEstado(
            integration_id=iid,
            external_id=ext,
            plataforma="ml",
            desejado="ligado",
            observado=observado,
            observado_em=quando,
        )

    def leitura(iid, ext, observado, lida):
        return FlexTagLeitura(
            integration_id=iid, external_id=ext, observado=observado, reler_em=lida + _RELER_EM
        )

    db.add_all(
        [
            estado(atlas, "MLB1", "ligado", agora - timedelta(hours=1)),
            estado(atlas, "MLB2", "desligado", agora - timedelta(minutes=5)),
            estado(atlas, "MLB4", None, None),  # ainda não lido
            estado(kfa, "MLB5", "desligado", agora),
            # As leituras do Observar da M-365 não contam (o exemplo: kfa sem leitura).
            leitura(kfa, "MLB6", "ligado", agora),
            leitura(atlas, "MLB1", "desligado", agora),
            estado(fiore, "MLB9", "ligado", agora),  # conta sem Flex: fora
            estado(velha, "MLB8", "ligado", agora),  # arquivada: fora
        ]
    )
    db.add(ProdutoRegra(sku_base="b061.20", tag_envio_id=tags[".cd"]))
    db.add(ProdutoRegra(sku_base="b070.20"))  # sem tag no cadastro
    await db.commit()

    antes = await _tabelas(db)
    lido = await anuncios_flex.ler(db)
    assert await _tabelas(db) == antes  # só lê
    assert lido["contas"] == {str(atlas): ".sp", str(kfa): ".cd"}
    assert lido["anuncios"] == {
        str(atlas): {"ligado": ["MLB1"], "desligado": ["MLB2"]},
        str(kfa): {"ligado": [], "desligado": ["MLB5"]},
    }
    assert lido["tags_produto"] == {"b061.20": ".cd"}
    # O que o ERP guarda passa na conferência como veio.
    assert anuncios_flex.conferir(lido) == lido


async def test_sem_contas_com_flex_nada_de_estados(db, make_user):
    lido = await anuncios_flex.ler(db)
    assert lido == {"contas": {}, "anuncios": {}, "tags_produto": {}}
