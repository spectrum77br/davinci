"""Estoque › aba Produtos de consulta: a página do produto (Ver) e a gravação dos campos combinados
(Editar) para quem não é administrador — o servidor (GET e PUT /api/estoque/consulta/produto).

Pedido do dono (11/12/2026, para o pessoal de vendas: "em estoque e em pedidos eles possam abrir";
"o pessoal de vendas podem alterar"). Decidido com ele:

  * Ver (a caixinha "Estoque — aba Produtos" do grupo): a página do produto, com a mesma cara da do
    administrador, SÓ PARA OLHAR — com o Custo (R$) só para ler (Eduardo: "pode liberar o custo
    também"; alterar custo continua só do administrador), sem a aba Fiscal, sem fornecedor, sem
    Condição de venda e sem Prioridade.
  * Editar: altera SÓ `CAMPOS` (Descrição, Cor, Produto modelo, Garantia, EAN e as medidas e o
    peso Reais). O Código (SKU), Custo, Situação, Fiscal, Tags, Estrutura do kit e Excluir continuam
    só do administrador. Excluir não libera nada a mais (services/erp_acesso.produtos_edita).
  * A cerca: só produto das tags de estoque da pessoa (a mesma da lista, `estoque_consulta.lista`:
    mov.tags_do_usuario + sku_tags.na_cerca), conferida ANTES de ler o ERP e antes de olhar
    o corpo do PUT. Fora das tags, inativo ou inexistente: o MESMO 404. Sem tag nenhuma: nada abre.
    M-982 (16/12/2026): de outro centro de custo (o da pessoa, services/centro_custo_acesso), o
    mesmo 404, na página e no PUT.
  * Gravar tem EXATAMENTE os efeitos de quando o administrador muda o mesmo campo, pelo mesmo
    caminho:
      - Descrição e medidas/peso Reais: product.update do ERP, como o Fechar da página do
        administrador (product-details.js, productSavePayload), com `todas_as_tags` dos campos
        mudados e o e-mail da pessoa em X-ERP-Actor (o mesmo que o portão carimba para o
        administrador, routers/erp_gate.py: fica em events.actor);
      - Cor, Produto modelo, Garantia e EAN: a própria rota PUT /api/produto-regras/{sku} do
        administrador (routers/produto_regras.gravar), chamada com a pessoa — gravar_campos com o
        id dela (Histórico pelo gatilho) e o mesmo acerto da linha da tela Vendas. O EAN repetido
        grava e avisa como lá, mas o aviso de quem tem cerca não diz o código nem o nome do outro
        produto (`AVISO_EAN_REPETIDO`): ele pode ser de fora das tags dela.
    O único comando do ERP que esta porta manda é product.update, só com `data` (nada de custo,
    situação, estrutura, categoria ou tipo): não cria, copia nem reativa código (regra sem tag).
  * A ordem do PUT: permissão (403) → cerca (404) → o corpo (campo fora da lista = 403; campo da
    lista que não se altera NESTE produto = 422: medidas no kit, Garantia antes da carga de Vendas,
    Produto modelo sem centro de custo, Cor/Produto modelo de coluna fechada pelo grupo) → confere a
    descrição, as medidas e a versão SEM gravar → grava o que é do DaVinci (uma transação; recusa
    = nada gravado em lugar nenhum) → grava o que é do ERP. Só uma queda do ERP nesse último passo
    deixa metade gravada, e a frase diz o que ficou.
  * A resposta sai sempre por lista fechada (`_pagina`), nunca o dicionário inteiro do
    produto-regras.
"""

from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
import structlog
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erp_local.numero import numero as numero_do_codigo
from app.models import User
from app.services import acesso_colunas, centro_custo_acesso, erp_acesso
from app.services import estoque_movimentacao as mov
from app.services.importacao_estoque import ler_indice_de_linhas, linha_do_codigo
from app.services.produto_tag_envio import tags_gravadas
from app.services.sku_tags import na_cerca, z_do_centro

logger = structlog.get_logger()

ROTA_PRODUTO = "/api/erp-local/estoque-consulta/produto"
ROTA_COMANDOS = "/api/erp-local/commands"
TABELA = "estoque_produtos"

CAMPOS_ERP = {
    "nome": "name",
    "comprimento": "length_cm",
    "largura": "width_cm",
    "altura": "height_cm",
    "peso": "gross_weight_kg",
}
CAMPOS_DAVINCI = ("cor_id", "produto_modelo_id", "garantia_meses", "ean")
CAMPOS = frozenset({*CAMPOS_ERP, *CAMPOS_DAVINCI})
MEDIDAS = ("comprimento", "largura", "altura", "peso")
CHAVES_DO_CORPO = frozenset({"sku", "versao", *CAMPOS})
COLUNA_DO_CAMPO = {"cor_id": "cor", "produto_modelo_id": "produto_modelo"}
COMANDOS_DO_ERP = frozenset({"product.update"})
# O aviso de EAN repetido de quem tem cerca: sem o código e sem o nome do OUTRO produto (a frase do
# produto-regras, produto_ean.aviso_repetido, diz os dois, e a busca dela varre os produtos de
# todas as tags, ativos, inativos e excluídos).
AVISO_EAN_REPETIDO = "Atenção: este EAN já está em outro produto."


class NaoEncontradoError(Exception):
    """Fora da cerca, inativo ou inexistente: a rota responde o mesmo 404."""


class RecusaError(Exception):
    def __init__(self, code: str, mensagem: str, status: int = 422) -> None:
        super().__init__(mensagem)
        self.code, self.mensagem, self.status = code, mensagem, status


def pode_ver(user: User) -> bool:
    return erp_acesso.liberado(user) or erp_acesso.ve_produtos(user)


def pode_editar(user: User) -> bool:
    return erp_acesso.liberado(user) or erp_acesso.produtos_edita(user)


async def _cerca(session: AsyncSession, user: User):
    tags = mov.tags_do_usuario(user)  # sem tag: 403 no_stock_tag
    return tags, (await z_do_centro(session) if tags is not None else None)


async def _no_centro(session: AsyncSession, user: User, skus: list[str]) -> set[str]:
    """M-982 (16/12/2026): os códigos de `skus` dos centros de custo da pessoa (sem cerca,
    todos)."""
    cerca = await centro_custo_acesso.da_pessoa(session, user)
    return await centro_custo_acesso.codigos_permitidos(session, cerca, skus)


def _dentro(sku: str, tags, centros) -> bool:
    return tags is None or na_cerca(sku, tags, centros)


def _codigo(sku: Any) -> str:
    texto = sku.strip() if isinstance(sku, str) else ""
    if not texto or len(texto) > 120:
        raise NaoEncontradoError
    return texto


async def _ler_erp(sku: str) -> tuple[dict, list[dict]]:
    dados = await mov.ler_erp(ROTA_PRODUTO, {"sku": sku})
    produto, codigos = dados.get("produto"), dados.get("codigos")
    if produto is None:
        raise NaoEncontradoError
    if not isinstance(produto, dict) or not isinstance(produto.get("sku"), str):
        raise mov.ErpForaError
    if not isinstance(codigos, list) or not all(
        isinstance(c, dict) and isinstance(c.get("sku"), str) for c in codigos
    ):
        raise mov.ErpForaError
    return produto, codigos


def _texto_numero(v: Any) -> str | None:
    if v in (None, ""):
        return None
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        return None
    return format(d.normalize(), "f") if d.is_finite() else None


def _num(v: Any) -> int | float | None:
    return None if v is None else mov._num(mov._dec(v))


async def _linha_e_categoria(session: AsyncSession, sku: str, categoria: str | None):
    return linha_do_codigo(await ler_indice_de_linhas(session), sku), categoria


async def _regras(session: AsyncSession, user: User, sku: str, categoria: str | None) -> dict:
    from app.routers import produto_regras as rotas

    base = await rotas._base(session, sku)
    linha, categoria = await _linha_e_categoria(session, sku, categoria)
    return await rotas._saida(session, sku, base, user, linha, categoria)


async def _codigos_da_pagina(session, codigos, tags, centros) -> list[dict[str, Any]]:
    meus = [c for c in codigos if _dentro(c["sku"], tags, centros)]
    if not meus:
        return []
    _, tags_envio = await mov._cadastros(session, [c["sku"] for c in meus])
    gravadas = await tags_gravadas(session)
    leituras = [
        (
            f"{'kit' if c.get('kit') else ''}|{numero_do_codigo(c['sku'], tags_envio)}",
            *mov.tag_do_codigo(c["sku"], c.get("categoria"), tags_envio, gravadas),
        )
        for c in meus
    ]
    na_tag = mov.tags_no_numero(leituras)
    return [
        {"sku": c["sku"], "tag_envio": t, "disponivel": _num(c.get("disponivel"))}
        for c, t in zip(meus, na_tag, strict=True)
    ]


def _centro(d: dict) -> str | None:
    herdado = (
        d.get("centro_custo_herdado") if isinstance(d.get("centro_custo_herdado"), dict) else {}
    )
    return d.get("centro_custo_id") or herdado.get("id")


def _editaveis(produto: dict, d: dict, fechadas: frozenset[str]) -> list[str]:
    campos = ["nome", "ean"]
    if not produto.get("kit"):
        campos += list(MEDIDAS)
    if "cor" not in fechadas:
        campos.append("cor_id")
    if "produto_modelo" not in fechadas and _centro(d):
        campos.append("produto_modelo_id")
    if d.get("garantia_do_produto"):
        campos.append("garantia_meses")
    return sorted(campos)


async def _opcoes(session: AsyncSession, d: dict, campos: list[str]) -> dict[str, list]:
    from app.routers import produto_cadastros as cad
    from app.services import produto_composicao as pcomp

    out: dict[str, list] = {}
    if "cor_id" in campos:
        cores = await cad.cores(None, session)  # type: ignore[arg-type]
        out["cores"] = [{"id": str(c.id), "nome": c.nome} for c in cores.cores]
    if "produto_modelo_id" in campos:
        centro = _centro(d)
        catalogo = await pcomp.carregar(session)
        out["modelos"] = [
            {"id": str(m.id), "nome": m.nome}
            for m in pcomp.ordenados(list(catalogo.modelos.values()))
            if str(m.centro_custo_id) == str(centro)
        ]
    return out


def _pagina(produto, codigos, d, fechadas, campos, opcoes) -> dict[str, Any]:
    cert = d.get("certificado") if isinstance(d.get("certificado"), dict) else {}
    cv = d.get("categoria_venda") if isinstance(d.get("categoria_venda"), dict) else {}
    herdado = (
        d.get("centro_custo_herdado") if isinstance(d.get("centro_custo_herdado"), dict) else {}
    )
    estoque = "estoque" not in fechadas
    out: dict[str, Any] = {
        "sku": produto["sku"],
        "sku_base": d.get("sku_base"),
        "kit": bool(produto.get("kit")),
        "situacao": "Ativado",
        "nome": produto.get("nome") or "",
        "versao": produto.get("versao"),
        "categoria": produto.get("categoria") or None,
        "centro_custo": d.get("centro_custo") or herdado.get("nome"),
        "categoria_venda": cv.get("nome"),
        "composicao": d.get("composicao"),
        "produto_modelo_fabricante": d.get("produto_modelo_fabricante"),
        "custo": _texto_numero(produto.get("custo")),
        "medidas": {m: _texto_numero(produto.get(m)) for m in MEDIDAS},
        "medidas_anuncio": {
            m: d.get(f"{m}_anuncio_{'kg' if m == 'peso' else 'cm'}") for m in MEDIDAS
        },
        "ean": d.get("ean_efetivo"),
        "certificado": cert.get("rotulo") or cert.get("tipo"),
        "certificado_numero": cert.get("numero"),
        "certificado_validade": cert.get("validade"),
        "modelo_certificado": d.get("modelo_efetivo") or None,
        "garantia_meses": d.get("garantia_meses"),
        "codigos": [
            c if estoque else {"sku": c["sku"], "tag_envio": c["tag_envio"]} for c in codigos
        ],
        "pode_editar": bool(campos),
        "campos": campos,
    }
    if "cor" not in fechadas:
        out["cor_id"], out["cor"] = d.get("cor_id"), d.get("cor")
    if "produto_modelo" not in fechadas:
        out["produto_modelo_id"] = d.get("produto_modelo_id")
        out["produto_modelo"] = d.get("produto_modelo")
    if "condicao" not in fechadas:
        out["condicao"] = ", ".join(d.get("condicao_nomes") or []) or None
    if estoque:
        saldos = [c["disponivel"] for c in codigos]
        out["total"] = None if any(s is None for s in saldos) else sum(saldos)
    if campos:
        out["opcoes"] = opcoes or {}
    return out


async def _produto_na_cerca(session: AsyncSession, user: User, sku: Any):
    tags, centros = await _cerca(session, user)
    codigo = _codigo(sku)
    if not _dentro(codigo, tags, centros):
        raise NaoEncontradoError
    produto, codigos = await _ler_erp(codigo)
    if not _dentro(produto["sku"], tags, centros):
        raise NaoEncontradoError
    # M-982: produto de outro centro de custo responde o MESMO 404; os outros códigos do número
    # (a tabela da página), só os dos centros da pessoa.
    no_centro = await _no_centro(session, user, [produto["sku"], *(c["sku"] for c in codigos)])
    if produto["sku"] not in no_centro:
        raise NaoEncontradoError
    codigos = [c for c in codigos if c["sku"] in no_centro]
    return produto, codigos, tags, centros


async def codigo_na_cerca(session: AsyncSession, user: User, sku: Any) -> str:
    """17/12/2026: o código que a pessoa manda para a Manutenção (o botão da página do produto)
    está nas tags de estoque e nos centros de custo dela? A mesma conferência da página
    (`_produto_na_cerca`: lê o ERP e confere o código que ELE devolve, ativo) e o código tem que ser
    um dos que a página dela lista, escrito igual (sem espaço no meio: "dg019 .pi" o ERP acharia
    como dg019.pi, mas a cerca de centro leria outra base). Fora: NaoEncontradoError, o mesmo 404
    da página; o ERP fora: mov.ErpForaError. Devolve o código como o ERP o escreve."""
    codigo = _codigo(sku)
    if any(ch.isspace() for ch in codigo):
        raise NaoEncontradoError
    produto, codigos, _tags, _centros = await _produto_na_cerca(session, user, codigo)
    da_pagina = {c["sku"].lower(): c["sku"] for c in codigos}
    da_pagina.setdefault(produto["sku"].lower(), produto["sku"])
    canonico = da_pagina.get(codigo.lower())
    if canonico is None:
        raise NaoEncontradoError
    return canonico


async def ler(session: AsyncSession, user: User, sku: Any) -> dict[str, Any]:
    produto, codigos, tags, centros = await _produto_na_cerca(session, user, sku)
    d = await _regras(session, user, produto["sku"], produto.get("categoria"))
    fechadas = acesso_colunas.ocultas(user, TABELA)
    campos = _editaveis(produto, d, fechadas) if pode_editar(user) else []
    opcoes = await _opcoes(session, d, campos) if campos else None
    return _pagina(
        produto,
        await _codigos_da_pagina(session, codigos, tags, centros),
        d,
        fechadas,
        campos,
        opcoes,
    )


def _medida_texto(v: Any, campo: str) -> str | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    msg = f"{campo.capitalize()}: use um número, ex.: 16,00."
    if isinstance(v, bool) or not isinstance(v, (str, int, float)):
        raise RecusaError("medida_invalida", msg)
    texto = str(v).strip().replace(",", ".")
    try:
        d = Decimal(texto)
    except InvalidOperation:
        raise RecusaError("medida_invalida", msg) from None
    if not d.is_finite() or d < 0:
        raise RecusaError("medida_invalida", msg)
    return texto


def _conferir_corpo(corpo: dict, campos: list[str]) -> None:
    fora = set(corpo) - CHAVES_DO_CORPO
    nao_aqui = {c for c in set(corpo) & CAMPOS if c not in campos}
    if fora or nao_aqui:
        raise RecusaError(
            "campo_nao_permitido",
            f"Campo que você não altera: {', '.join(sorted(fora | nao_aqui))}. Nada foi gravado.",
            403 if fora else 422,
        )
    if not set(corpo) & CAMPOS:
        raise RecusaError("sem_campo", "Nenhum campo para gravar.")


async def _comando(user: User, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    if kind not in COMANDOS_DO_ERP:
        raise RecusaError("comando_fora", "Comando não permitido.", 403)
    url = get_settings().erp_interno_url.rstrip("/") + ROTA_COMANDOS
    corpo = {"operation_key": f"estoque-consulta-{uuid.uuid4()}", "kind": kind, "payload": payload}
    headers = {
        "X-ERP-Local": "1",
        "X-ERP-Role": "admin",
        "X-ERP-Actor": user.email or user.open_id,
    }
    try:
        async with httpx.AsyncClient(timeout=20, transport=mov._TRANSPORTE_ERP) as client:
            r = await client.post(url, json=corpo, headers=headers)
    except httpx.HTTPError as e:
        logger.warning("estoque_consulta_produto.erp_fora", erro=type(e).__name__)
        raise mov.ErpForaError from None
    if r.status_code >= 500:
        raise mov.ErpForaError
    try:
        dados = r.json()
    except ValueError:
        raise mov.ErpForaError from None
    if r.status_code >= 400:
        dados = dados if isinstance(dados, dict) else {}
        code = str(dados.get("code") or "recusa")
        if code == "product_conflict":
            raise RecusaError(code, "O produto mudou. Atualize a página antes de salvar.", 409)
        if code == "consulta":
            raise RecusaError(code, str(dados.get("message") or "Somente consulta."), 409)
        raise RecusaError(code, str(dados.get("message") or "Confira os campos."))
    return dados if isinstance(dados, dict) else {}


def _sem_codigo_de_fora(mensagem: str, tags, centros) -> str:
    """A recusa de outro código do mesmo número chega do ERP como "dg054.sp: frase"
    (erp_local/tags_envio.recusa_de). Se esse código não é das tags da pessoa, fica só a frase."""
    codigo, dois_pontos, frase = mensagem.partition(": ")
    if dois_pontos and " " not in codigo and not _dentro(codigo, tags, centros):
        return frase
    return mensagem


def _do_erp(corpo: dict, produto: dict) -> dict[str, Any]:
    """O `data` do product.update (só Descrição e medidas/peso Reais), conferido SEM gravar: a
    versão tem de ser a que o ERP acabou de dizer (a página aberta está em dia)."""
    do_erp: dict[str, Any] = {CAMPOS_ERP[c]: corpo[c] for c in CAMPOS_ERP if c in corpo}
    if not do_erp:
        return {}
    versao = corpo.get("versao")
    if isinstance(versao, bool) or not isinstance(versao, int) or versao != produto.get("versao"):
        raise RecusaError(
            "product_conflict", "O produto mudou. Atualize a página antes de salvar.", 409
        )
    if "name" in do_erp:
        nome = do_erp["name"]
        if not isinstance(nome, str) or not nome.strip() or len(nome.strip()) > 120:
            raise RecusaError("invalid_field", "Preencha a descrição (até 120 caracteres).")
        do_erp["name"] = nome.strip()
    for c in MEDIDAS:
        if CAMPOS_ERP[c] in do_erp:
            do_erp[CAMPOS_ERP[c]] = _medida_texto(do_erp[CAMPOS_ERP[c]], c)
    return do_erp


async def gravar(session: AsyncSession, user: User, corpo: Any) -> dict[str, Any]:
    if not isinstance(corpo, dict):
        raise RecusaError("corpo_invalido", "Informe o código e os campos.")
    produto, _, tags, centros = await _produto_na_cerca(session, user, corpo.get("sku"))
    sku = produto["sku"]
    d = await _regras(session, user, sku, produto.get("categoria"))
    _conferir_corpo(corpo, _editaveis(produto, d, acesso_colunas.ocultas(user, TABELA)))
    do_erp = _do_erp(corpo, produto)
    do_davinci = {c: corpo[c] for c in CAMPOS_DAVINCI if c in corpo}
    avisos: list[str] = []
    if do_davinci:
        from app.routers import produto_regras as rotas

        linha, categoria = await _linha_e_categoria(session, sku, produto.get("categoria"))
        try:
            saida = await rotas.gravar(
                sku=sku,
                session=session,
                user=user,
                corpo=do_davinci,
                linha=linha,
                categoria=categoria,
            )
        except HTTPException as e:
            detalhe = e.detail if isinstance(e.detail, dict) else {}
            raise RecusaError(
                str(detalhe.get("code") or "recusa"),
                str(detalhe.get("message") or "Confira os campos.") + " Nada foi gravado.",
                e.status_code if e.status_code in (400, 409) else 422,
            ) from None
        if isinstance(saida.get("ean_aviso"), str):
            # Fora das tags da pessoa o outro produto responde 404: o aviso não pode dizer que ele
            # existe com tal código e tal nome. Só o administrador (sem cerca) lê a frase inteira.
            avisos.append(saida["ean_aviso"] if tags is None else AVISO_EAN_REPETIDO)
    if do_erp:
        ja = (
            " Cor, Produto modelo, Garantia e EAN já foram gravados; a descrição e as medidas, não."
            if do_davinci
            else ""
        )
        try:
            await _comando(
                user,
                "product.update",
                {
                    "sku": sku,
                    "version": produto["versao"],
                    "data": do_erp,
                    "todas_as_tags": sorted(do_erp),
                },
            )
        except RecusaError as e:
            raise RecusaError(
                e.code, _sem_codigo_de_fora(e.mensagem, tags, centros) + ja, e.status
            ) from None
        except mov.ErpForaError:
            if not ja:
                raise
            raise RecusaError("erp_fora", "Não foi possível gravar agora." + ja, 503) from None
    pagina = await ler(session, user, sku)
    pagina["avisos"] = avisos
    return pagina
