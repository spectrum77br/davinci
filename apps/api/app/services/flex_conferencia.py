"""M-368 (03/12/2026): a conferência da tag por conta do Flex — SÓ LEITURA.

O que o robô do Flex ligaria e desligaria em cada conta pela tag de envio dela, para o dono olhar
antes de valer. A conta é a da rodada de observar (`flex_tag_conta.calcular`), feita na hora; aqui
nada é gravado. Quem usa: GET /api/flex/tag-por-conta (routers/flex_conferencia).

* DIFERENTE DE HOJE compara com o mesmo motor pelo local único, que é o robô de hoje (em "ativo", a
  conta em uso já segue a tag dela). Na conta que ele não move, são os que ligaria e desligaria.
* Conta em que o robô não mexeria: "—" nos números. Se ele a move hoje, Anúncios e Ligados hoje.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from io import BytesIO
from typing import Any
from uuid import UUID

from openpyxl import Workbook
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FlexConta, FlexTagConta
from app.services import (
    flex_config,
    flex_local,
    flex_motor,
    flex_tag_conta,
    flex_tag_em_uso,
    flex_textos,
)
from app.services.flex_motor import LIGADO, Anuncio, Decisao
from app.services.flex_tag_conta import AnuncioTag, ContaTag
from app.services.flex_tag_em_uso import Situacao
from app.services.prioridade_conferencia import _SP, POR_PAGINA, VAZIO, _aba
from app.services.store_info_flex import ROTULOS

# As colunas, na ordem (a chave da resposta → o título no Excel).
COLUNAS_CONTAS = {
    "plataforma": "Plataforma",
    "conta": "Conta",
    "tag": "Tag",
    "cidade_tag": "Cidade da tag",
    "cidade_saida": "Cidade de saída",
    "anuncios": "Anúncios",
    "ligados_hoje": "Ligados hoje",
    "sem_leitura": "Sem leitura",
    "ligaria": "Ligaria",
    "desligaria": "Desligaria",
    "diferente_de_hoje": "Diferente de hoje",
    "situacao": "Situação",
    "tag_em_uso": "Tag em uso",
    "desde": "Desde",
    "espera_liberacao": "Espera liberação",
    "falta_de_saldo": "Desligaria: falta de saldo",
    "sem_vinculo": "Desligaria: sem vínculo",
    "sem_produto_na_tag": "Desligaria: sem produto na tag",
    "outros": "Desligaria: outros",
}
COLUNAS_ANUNCIOS = {
    "plataforma": "Plataforma",
    "conta": "Conta",
    "anuncio": "Anúncio",
    "produto": "Produto",
    "tag": "Tag",
    "menor_saldo": "Menor saldo",
    "hoje": "Hoje",
    "ficaria": "Ficaria",
    "motivo": "Motivo",
}


async def _sem_conta(session: AsyncSession, contas: Iterable[ContaTag]) -> list[ContaTag]:
    """As integrações que o robô move hoje e nenhuma conta do cadastro alcança (a conta que não
    guarda o id da integração foi renomeada): ficariam de fora."""
    integracoes = await flex_motor.integracoes_permitidas(
        session, flex_config.contas() - {c.integration_id for c in contas}
    )
    linhas = await session.scalars(
        select(FlexConta).where(FlexConta.integration_id.in_(integracoes))
    )
    movidas = [
        integracoes[f.integration_id]
        for f in linhas
        if not flex_motor.por_que_nao_mexe(
            f.plataforma, flex_motor.conta_flex_da_linha(f), f.integration_id
        )
    ]
    return [
        ContaTag(
            store_id=i.id,  # não tem
            plataforma=i.platform.value,
            conta=i.name,
            integration_id=i.id,
            tag=None,
            cidade=None,
            cidade_saida=None,
            motivo="Sem conta em Cadastros › Contas",
            movida_hoje=True,
        )
        for i in sorted(movidas, key=lambda i: (i.platform.value, i.name.lower()))
    ]


async def _hoje(
    session: AsyncSession, contas: Iterable[ContaTag]
) -> tuple[list[Anuncio], dict[tuple[UUID, str], Decisao]]:
    """O robô de hoje, pelo local único, em todas as contas que ele move: os anúncios das que
    ficariam de fora (`calcular` não os traz) e a decisão de cada anúncio."""
    movidas = [c for c in contas if c.movida_hoje]
    ids = {c.integration_id for c in movidas if c.motivo}
    de_fora = flex_motor._com_estado(
        await flex_motor.montar_anuncios(
            session, await flex_motor.integracoes_permitidas(session, ids)
        ),
        await flex_motor._fotos_dos_estados(session, ids),
    )
    shopee = flex_config.shopee_escrita()
    de_fora = [replace(a, pode_ligar=shopee or a.plataforma != "shopee") for a in de_fora]
    todos = {a.chave: a for a in [*de_fora, *(a.anuncio for c in movidas for a in c.anuncios)]}
    cfg = flex_motor.ConfigFlex.das_configuracoes()
    skus = flex_motor._skus_sp(todos.values(), cfg)
    saldos = await flex_motor.calcular_saldos(session, skus)
    hoje = flex_motor.decidir_lote(todos.values(), saldos, cfg)
    for c in movidas:  # em "ativo" (M-370), já pela tag em uso
        em_uso = flex_local.da_conta(c.integration_id)
        if em_uso and c.tag == f".{em_uso.lote}":
            hoje |= {a.anuncio.chave: a.decisao for a in c.anuncios}
    return de_fora, hoje


def _situacao(c: ContaTag, local: flex_local.LocalFlex) -> str:
    if c.motivo:
        return c.motivo
    local = flex_local.da_conta(c.integration_id) or local
    # Sem Cidade só passa a Shopee: vale a do local.
    na_cidade = not c.cidade or flex_local.mesma_cidade(c.cidade, local.cidade)
    igual = c.movida_hoje and c.tag == f".{local.lote}" and na_cidade
    return "Igual a hoje" if igual else "Muda"


def _linha(colunas: Iterable[str], valores: Mapping[str, Any]) -> dict[str, Any]:
    """A linha inteira, com "—" no que falta."""
    return {k: VAZIO if valores.get(k) in (None, "") else valores[k] for k in colunas}


def _da_conta(
    c: ContaTag,
    local: flex_local.LocalFlex,
    de_fora: Iterable[Anuncio],
    hoje: Mapping[tuple[UUID, str], Decisao],
    em_uso: Situacao | None,
) -> dict[str, Any]:
    valores: dict[str, Any] = {
        "plataforma": ROTULOS[c.plataforma],
        "conta": c.conta,
        "tag": c.tag,
        "situacao": _situacao(c, local),
    }
    if em_uso:
        valores |= {
            "tag_em_uso": em_uso.tag,
            "desde": em_uso.desde and em_uso.desde.astimezone(_SP).replace(tzinfo=None),
            "espera_liberacao": "Sim" if em_uso.espera_liberacao else None,
        }
    if c.plataforma == "ml":
        valores |= {"cidade_tag": c.cidade, "cidade_saida": c.cidade_saida}
    anuncios = [a.anuncio for a in c.anuncios]
    if c.motivo:
        anuncios = [a for a in de_fora if a.integration_id == c.integration_id]
    if c.movida_hoje or not c.motivo:
        valores |= {
            "anuncios": len(anuncios),
            "ligados_hoje": sum(a.observado == LIGADO for a in anuncios),
        }
    if not c.motivo:
        diferente = c.ligaria + c.desligaria
        if c.movida_hoje:
            diferente = sum(
                (a.decisao.desejado == LIGADO) != (hoje[a.anuncio.chave].desejado == LIGADO)
                for a in c.anuncios
            )
        valores |= {
            "sem_leitura": c.sem_leitura,
            "ligaria": c.ligaria,
            "desligaria": c.desligaria,
            "diferente_de_hoje": diferente,
            **c.desligaria_por_motivo,
        }
    return _linha(COLUNAS_CONTAS, valores)


def _produto(a: AnuncioTag, tag: flex_local.TagDaConta) -> str | None:
    """O código da variação com menos: a que a frase do motor cita, por ele ou pelo da tag."""
    variacoes, motivo = a.anuncio.variacoes, a.decisao.motivo
    for v in variacoes:  # a que barra vem no começo, pelo nome ("id 33", se não tem código)
        nome = flex_motor._nome_variacao(v)
        if motivo.startswith((f"variação {nome} ", f"{nome}: ")):
            return v.sku
    citados = {p.strip("():") for p in motivo.split()}
    for sku in (v.sku for v in variacoes if v.sku):
        da_tag = flex_motor.analisar_sku(sku, kits=True, tag=tag)
        if sku.strip().lower() in citados or (isinstance(da_tag, tuple) and da_tag[1] in citados):
            return sku
    return variacoes[0].sku if len(variacoes) == 1 else None


def _do_anuncio(c: ContaTag, a: AnuncioTag) -> dict[str, Any]:
    tag = flex_local.TagDaConta(cidade=c.cidade or c.tag or "", lote=(c.tag or "").lstrip("."))
    with flex_local.fixar(tag):  # a frase diz a cidade da tag
        motivo = flex_textos.motivo_claro(a.decisao.motivo)
    valores = {
        "plataforma": ROTULOS[c.plataforma],
        "conta": c.conta,
        "anuncio": a.anuncio.external_id,
        "produto": _produto(a, tag),
        "tag": c.tag,
        "menor_saldo": a.decisao.saldo,
        "hoje": "Ligado" if a.anuncio.observado == LIGADO else "Desligado",
        "ficaria": "Ligado" if a.acao == "ligar" else "Desligado",
        "motivo": motivo,
    }
    return _linha(COLUNAS_ANUNCIOS, valores)


def _avisos(contas: Sequence[ContaTag]) -> list[str]:
    avisos = []
    for c in contas:
        if c.movida_hoje and c.motivo:
            porque = c.motivo.partition(":")[0]  # "Sem tag: não mexe" → "sem tag"
            porque = porque[0].lower() + porque[1:]
            conta = f"{ROTULOS[c.plataforma]} {c.conta}"
            avisos.append(f"O robô move hoje e ficaria de fora: {conta} ({porque}).")
    tags = sorted({c.tag for c in contas if c.plataforma == "ml" and c.tag and not c.cidade})
    if tags:
        lista = " e ".join(x for x in (", ".join(tags[:-1]), tags[-1]) if x)
        avisos.append(f"Tag sem Cidade: {lista}.")
    if n := sum(c.sem_leitura for c in contas):
        quantos, esses = ("1 anúncio", "esse") if n == 1 else (f"{n} anúncios", "esses")
        avisos.append(f"Sem leitura: {quantos}. Ligaria e Desligaria não contam {esses}.")
    return avisos


async def conferir(
    session: AsyncSession,
    *,
    conta: UUID | None = None,
    plataforma: str | None = None,
    pagina: int | None = None,
) -> dict[str, Any]:
    """A resposta da rota. `conta`: a integração. `pagina` None traz todos os anúncios (o Excel)."""
    local = flex_local.atual()
    todas = await flex_tag_conta.calcular(session)
    sem_conta = await _sem_conta(session, todas)
    de_fora, hoje = await _hoje(session, [*todas, *sem_conta])

    def pedida(c: ContaTag) -> bool:
        return conta in (None, c.integration_id) and plataforma in (None, c.plataforma)

    contas = [c for c in todas if pedida(c)]
    em_uso = await flex_tag_em_uso.situacao(session, contas)
    ultima = None
    if await flex_tag_conta._no_ar(session, FlexTagConta):
        ultima = await session.scalar(
            select(func.timezone(_SP.key, func.max(FlexTagConta.calculado_em)))
        )
    mudam = sorted(
        ((c, a) for c in contas for a in c.anuncios if a.acao),
        key=lambda x: (x[0].conta.lower(), x[1].anuncio.external_id),
    )
    total = len(mudam)
    if pagina:
        mudam = mudam[(pagina - 1) * POR_PAGINA : pagina * POR_PAGINA]
    return {
        "chave": flex_config.tag_por_conta(),
        "modo": flex_config.modo(),
        "local": {"cidade": local.cidade, "tag": f".{local.lote}"},
        "ultima_rodada": ultima or VAZIO,
        "avisos": _avisos([*contas, *filter(pedida, sem_conta)]),
        "contas": [_da_conta(c, local, de_fora, hoje, em_uso.get(c.store_id)) for c in contas],
        "total": total,
        "anuncios": [_do_anuncio(c, a) for c, a in mudam],
    }


def planilha(dados: Mapping[str, Any]) -> bytes:
    contas = dados["contas"]
    total: dict[str, Any] = {"plataforma": "Total"}
    for k in COLUNAS_CONTAS:
        numeros = [c[k] for c in contas if isinstance(c[k], int)]
        if numeros:
            total[k] = sum(numeros)
    linhas = [*contas, _linha(COLUNAS_CONTAS, total)] if contas else []
    wb = Workbook()
    wb.remove(wb.active)
    _aba(
        wb,
        "Contas",
        list(COLUNAS_CONTAS.values()),
        (12, 22, 7, 24, 24, *(12,) * 6, 48, 12, 17, 17, *(16,) * 4),
        (linha.values() for linha in linhas),
    )
    _aba(
        wb,
        "Anúncios",
        list(COLUNAS_ANUNCIOS.values()),
        (12, 22, 18, 26, 7, 12, 11, 11, 100),
        (linha.values() for linha in dados["anuncios"]),
    )
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
