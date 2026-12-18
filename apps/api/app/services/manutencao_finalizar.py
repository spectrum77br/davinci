"""Pedidos › Manutenção › "Finalizar manutenção" (M-695, Prévia 130 Parte C, de 09/12/2026; refeita
pela M-838, parte F de 8 da "Devolução vai para Pedidos", prévia aprovada pelo dono em 13/12/2026).
As rotas estão em routers/pedido_manutencao.py.

M-863 (14/12/2026, Prévia 153, parte B de 5, aprovada pelo dono): a janela pede a CONDIÇÃO
(obrigatória, uma só) e resolve o MESMO lançamento da `devolutions`:
  * Novo: a peça volta para o PRÓPRIO código, sem z (`PlanoNovo`, `plano_do_novo`);
  * Salvado: um z NOVO, o próximo da sequência (também quando a peça já é z), como na M-838;
  * Sucata: um z novo igual ao do Salvado (Condição Salvado), mas com a Categoria de venda Avulso
    do centro e o nome terminando em " SUCATA" (é por estas três coisas que a Vendas não exige
    preço: M-864). Não é perda no Resumo de Garantia (garantia_resumo.desfecho, pela marca daqui).
O z nasce com:
  * a mesma Descrição da origem, sem " SALVADO" (e sem "AVULSO");
  * Cor, Formato Simples, Centro de custo, Categoria e Custo do cadastro da origem em Estoque ›
    Produtos (o Custo como a coluna Custo da lista, `custo_da_coluna`), NCM e DUIMP da origem;
  * Situação Ativo e Vendas = Sim, gravados explicitamente; Categoria de venda e Condição Salvado
    (na Sucata, a Categoria de venda Avulso).
  Faltou campo: a janela pergunta (422 faltam_campos, nada gravado), como antes. O Novo não pergunta
  nada.
A janela pede o ARMAZÉM (obrigatório), entre os da lista Tag de envio de Cadastros; celular nunca
.cd; no Novo, também nunca .dv (18/12/2026: no Salvado e na Sucata o celular pode ir para o .dv, o
estoque de usados da equipe dela; `fora_do_celular`). REGRA SEM TAG: o z não tem armazém no código
(o Estoque não abre armazém em z: erp_local/produto_novo.fica_no_geral); a entrada é no z sem
tag e o armazém é a Tag de envio do cadastro dele (M-463: "em qual tag conta o estoque"). Nunca
cria z2845.pi. No Novo a entrada é no mesmo produto (dg009), no armazém escolhido: o armazém vai
à parte (`peca_armazem`) e só o Estoque junta os dois, na ordem de Entrada
(devolucao_pecas.codigo_da_entrada, a mesma da parte B).

SÓ NO DAVINCI: nada vai ao Bling. O z nasce no Estoque pelo comando do Novo produto
(product.include: Ativo, sem armazém, sem kits) e no cadastro do DaVinci; a Entrada da quantidade
é a do Estoque (POST /api/erp-local/estoque/entradas), com a observação "Manutenção finalizada ·
pedido N". A peça vira Resolvido e o pedido recalcula pela pior peça (o serviço da parte B, M-834),
no lugar do recálculo antigo que mandava a situação ao Bling.

A ORDEM (retomar sem repetir):
  1. trava a linha (SELECT … FOR UPDATE) e confere: ainda em Manutenção, não finalizada, sem
     entrada sendo conferida, sem entrada anterior sem estorno. Já finalizada aqui: devolve o
     estado gravado (2 cliques, 2 abas = 1 finalização, 1 z, 1 entrada);
  2. confere tudo ANTES de gravar (o armazém, os campos do z);
  3. commit 1, a trava: o z reservado (produto_regras, chave única), o cadastro dele no DaVinci
     (com a Tag de envio = o armazém e Vendas = Sim; no Novo não há z) e a linha finalizada, marcada
     `estoque_conferir_action = "manutencao_davinci"` e "falhou" até a entrada terminar;
  4. o z e a entrada no Estoque (no Novo, só a entrada), cada um com a chave da linha (repetir não
     duplica);
  5. deu certo: "ok", a peça Resolvido e o pedido pela pior; commit.
Erro no 4 (Estoque fora, recusa): a linha fica "falhou" com o z reservado e o motivo; a coluna
Finalizado reabre a janela com o Tentar de novo (a MESMA condição, o MESMO z, as MESMAS chaves). O
robô antigo da Devolução e o Tentar de novo da tela Devolução não pegam linhas com a marca. Nenhum
texto cita o Bling nem a tela Devolução. Reembolso: nada.

As linhas finalizadas antes da M-838 (Novo num armazém, Salvado num z pelo caminho da Devolução)
continuam com a dica de antes (`resumo`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import quote
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import structlog
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.models import CentroCusto, Devolution, Product, ProdutoRegra
from app.services import devolucao_erp, devolucao_produto_novo, produto_tag_envio
from app.services import devolution_stock_return as dsr
from app.services import pedido_manutencao as pm
from app.services.importacao_estoque import codigo_sem_tag
from app.services.produto_tag_envio import tag_gravada, tags_gravadas
from app.services.sku_tag_envio import tag_do_sku, tags_de_envio

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.models import User

logger = structlog.get_logger(__name__)

_BRT = ZoneInfo("America/Sao_Paulo")
NOVO, SALVADO, SUCATA = "Novo", "Salvado", "Sucata"
CONDICOES = (NOVO, SALVADO, SUCATA)
# A condição da janela → a `manutencao_destino` (o "Usado" da Devolução é o "Salvado" daqui).
DESTINO = {NOVO: "Novo", SALVADO: "Usado", SUCATA: "Sucata"}
CONDICAO_DO_DESTINO = {destino: condicao for condicao, destino in DESTINO.items()}
# O fim do nome do z da Sucata (a Vendas reconhece a linha por ele: M-864).
FIM_SUCATA = " SUCATA"

MSG_NAO_ENCONTRADO = "Lançamento não encontrado: atualize a lista."
MSG_FORA = "Este lançamento não está mais em Manutenção: atualize a lista."
MSG_CONFERINDO = (
    "A entrada deste lançamento no estoque ainda está sendo conferida: espere alguns minutos."
)
MSG_CONDICAO = "Escolha a condição: Novo, Salvado ou Sucata."
MSG_ESTOQUE_FORA = "Não foi possível ler o Estoque agora: tente de novo em instantes."

_SITUACAO_NOME = {
    dsr.SITUACAO_RESOLVIDO: "Resolvido",
    dsr.SITUACAO_EXTRAVIADO: "Extraviado",
    dsr.SITUACAO_PERDIMENTO: "Perdimento",
    dsr.SITUACAO_MANUTENCAO: "Manutenção",
    dsr.SITUACAO_AGUARDANDO_DEVOLUCAO: "Aguardando Devolução",
}

# As perguntas do Salvado: o `campo` da janela (a chave em `campos` do POST) → a resposta do
# "Criar novo" (devolucao_produto_novo.RESPOSTAS) e o tipo.
_CAMPOS = {
    "nome": ("nome", "texto"),
    "cor": ("cor_id", "lista"),
    "centro_custo": ("centro_custo_id", "lista"),
    "categoria": ("categoria_id", "lista"),
    "custo": ("custo", "texto"),
    "ncm": ("ncm", "texto"),
    "duimp_padrao": ("duimp_padrao", "texto"),
}
_CAMPO_DA_RESPOSTA = {resposta: campo for campo, (resposta, _t) in _CAMPOS.items()}


class RecusaError(Exception):
    """A recusa da rota: {"detail": {"code", "message", ...}} com o status."""

    def __init__(self, status: int, code: str, message: str, **extra: Any):
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.extra}


def _txt(v: str | None) -> str:
    return (v or "").strip()


def dia(v: datetime | None) -> str | None:
    """O dia em Brasília (aaaa-mm-dd)."""
    if v is None:
        return None
    if v.tzinfo is None:
        return v.date().isoformat()
    return v.astimezone(_BRT).date().isoformat()


def _br(iso: str | None) -> str:
    """aaaa-mm-dd → dd/mm/aaaa."""
    if not iso:
        return ""
    a, m, d = iso.split("-")
    return f"{d}/{m}/{a}"


def unidades(n: int) -> str:
    return "1 unidade" if n == 1 else f"{n} unidades"


def quantidade(row: Devolution) -> int:
    return max(1, int(row.quantidade or 1))


def numero_e_tag(sku: str | None, tags: Sequence[str]) -> tuple[str, str | None]:
    """("dg010", ".pi") de "dg010.pi": o código sem a tag de envio do fim (com a caixa dele)."""
    codigo = _txt(sku)
    tag = tag_do_sku(codigo, list(tags))
    return (codigo[: -len(tag)] if tag else codigo), tag


def sem_tag(sku: str | None, tags: Sequence[str]) -> str:
    """O código como a tela mostra: sem a tag de envio de cada peça (importacao_estoque.
    codigo_sem_tag): dg010.pi → dg010; dg023.ci+a004.ci → dg023+a004; b030.18 e z0391 iguais."""
    return codigo_sem_tag(_txt(sku), tags)


# O armazém do código (".pi"; o kit com o acessório sem tag, ".ci" de dg077.ci+a001; o kit
# misturado, ".ci+.pi") e a tradução número + armazém → o código em que a entrada é lançada: o
# ÚNICO lugar delas é o pedido_manutencao (a mesma da coluna Custo da lista).
armazem_do_codigo = pm.armazem_do_codigo
registro_do_armazem = pm.registro_do_armazem


def armazem_de(sku: str | None, tags: Sequence[str], gravadas: Mapping[str, str]) -> str | None:
    """O armazém em que o código conta: a tag do fim (no kit, a das peças com tag; o misturado,
    ".ci+.pi"); sem ela, a Tag de envio escolhida no cadastro do produto sem tag (M-463,
    produto_tag_envio.tag_gravada)."""
    return armazem_do_codigo(sku, tags) or tag_gravada(sku, list(tags), gravadas)


def nome_do_armazem(tag: str | None) -> str | None:
    """O armazém como a tela escreve: ".ci" → "ci"; o do kit misturado, ".ci+.pi" → "ci+pi"."""
    nome = "+".join(p.strip().lstrip(".") for p in _txt(tag).split("+"))
    return nome or None


def e_z(numero: str | None) -> bool:
    return bool(dsr._Z_SEM_TAG.fullmatch(_txt(numero).lower()))


# --------------------------------------------------------------- o z (os campos do Criar novo)


def custo_da_coluna(
    sku: str | None,
    estoque: Mapping[str, pm.NoEstoque] | None,
    tags: Sequence[str],
) -> float | None:
    """O custo de UMA unidade da coluna Custo da M-694 quando ele vem do Estoque (o produto sem a
    tag ativo; senão, o registro com a tag ativo); None = vale o do lançamento (o caminho do
    "Criar novo")."""
    cc = pm.codigo_e_custo(sku, 1, None, estoque, list(tags))
    if cc.caso in ("produto", "armazem") and cc.custo and cc.custo > 0:
        return float(cc.custo)
    return None


async def _centro_pelo_codigo(session: AsyncSession, sku: str | None) -> str | None:
    """O id do centro de custo pelo começo do código (a regra da lista), se ele existe."""
    nome = pm.centro_pelo_codigo(sku)
    if not nome:
        return None
    achado = await session.scalar(
        select(CentroCusto.id).where(func.lower(CentroCusto.nome) == nome.lower()).limit(1)
    )
    return str(achado) if achado is not None else None


def respostas_da_janela(campos: Mapping[str, Any] | None) -> dict[str, Any]:
    """Os `campos` do POST (as chaves da janela, ou as do "Criar novo") → as respostas do "Criar
    novo", limpas (devolucao_produto_novo.limpar_respostas). A que não serve: Recusa 422."""
    bruto: dict[str, Any] = {}
    for chave, valor in (campos or {}).items():
        resposta = _CAMPOS.get(chave, (chave, None))[0]
        if resposta in devolucao_produto_novo.RESPOSTAS:
            bruto[resposta] = valor
    try:
        return devolucao_produto_novo.limpar_respostas(bruto)
    except devolucao_produto_novo.RespostaInvalidaError as e:
        raise RecusaError(422, e.code, e.message, campo=_campo_da_janela(e.campo)) from None


def _campo_da_janela(rotulo: str | None) -> str | None:
    """ "Cor" → "cor" (o `campo` da janela)."""
    resposta = next((k for k, v in devolucao_produto_novo.RESPOSTAS.items() if v == rotulo), None)
    return _CAMPO_DA_RESPOSTA.get(resposta) if resposta else None


# --------------------------------------------------------------- M-838: o z novo e o armazém


# A marca da linha finalizada aqui depois da M-838 (em `estoque_conferir_action`): a entrada é só no
# Estoque do DaVinci. O robô antigo da Devolução (conferir/retentar no Bling) e o "Tentar de novo"
# da tela Devolução não pegam essas linhas; o Tentar de novo é o da janela daqui.
MARCA_DAVINCI = "manutencao_davinci"
# A `estoque_mov_action` da entrada feita aqui: o z criado no Estoque do DaVinci (Salvado e Sucata)
# ou a entrada no próprio código (Novo, M-863).
ACAO_Z = "manutencao_z_davinci"
ACAO_NOVO = "manutencao_novo_davinci"
# Celular nunca vai para estes armazéns (M-838 item D; a mesma regra do Resolvido da parte B, que
# não muda). 18/12/2026 (Eduardo, o dono: "Quando ele colocar em salvado, geralmente volta para DV,
# que é o estoque dela, porque é um usado"): na janela daqui, o Salvado e a Sucata (o z novo, de
# usado) aceitam o .dv para celular; o .cd continua fora nas três. No Novo (a peça volta ao próprio
# código, estoque de venda) o celular segue sem .cd e sem .dv. O z não tem armazém no código (REGRA
# SEM TAG): o .dv é a Tag de envio do cadastro dele, e a reserva e o estoque de venda tratam o z
# pelo próprio código, como os z de celular que já estão no .dv (z2831:
# erp_local/reserva_pedidos._sem_armazem).
SEM_CELULAR = frozenset({".cd", ".dv"})
SEM_CELULAR_NO_Z = frozenset({".cd"})
CENTRO_CELULAR = "celular"
MSG_ARMAZEM = "Escolha o armazém."
MSG_ARMAZEM_CELULAR = "Celular novo não vai para o .cd nem para o .dv: escolha outro armazém."
MSG_ARMAZEM_CELULAR_NO_Z = "Celular salvado ou sucata não vai para o .cd: escolha outro armazém."
MSG_SITUACAO_FALHOU = (
    "A peça entrou no estoque, mas a situação do pedido não foi gravada: use Tentar de novo."
)
MSG_ARMAZEM_NOVO = "Esta peça não entra neste armazém no Novo: escolha um dos armazéns da janela."
MSG_ESTOQUE_SEM_RESPOSTA = "O Estoque não respondeu agora."
# A situação da peça da parte B (M-834), para as outras peças do pedido na janela.
SITUACAO_DA_PECA = {
    83953: "Entregue",
    84677: "Manutenção",
    83956: "Perdimento",
    83960: "Problemas",
    545902: "Resolvido",
}


_FIM_DE_Z = re.compile(r"(\s+SUCATA)*(\s+SALVADO)?(\s+SUCATA)*\s*$", re.IGNORECASE)


def nome_sem_salvado(nome: str | None) -> str | None:
    """A Descrição do z: a mesma da origem, sem o " SALVADO" do fim (o z antigo tem), sem o
    " SUCATA" (o z da Sucata, M-863, que foi consertado) e sem o "AVULSO"
    (devolucao_produto_novo.nome_do_novo)."""
    limpo = devolucao_produto_novo.nome_do_novo(nome, False) or ""
    return _FIM_DE_Z.sub("", limpo, count=1).strip() or None


def nome_de_sucata(nome: str | None) -> str | None:
    """PURA. M-863: a Descrição do z da Sucata: a da origem (nome_sem_salvado) com um " SUCATA" só
    no fim (cabe no limite do nome sem perder o fim)."""
    limpo = nome_sem_salvado(nome)
    if not limpo or limpo.upper() == FIM_SUCATA.strip():
        return None
    return limpo[: devolucao_produto_novo.NOME_MAX - len(FIM_SUCATA)].rstrip() + FIM_SUCATA


def nome_do_z(nome: str | None, condicao: str) -> str | None:
    """PURA. A Descrição do z pela condição."""
    return nome_de_sucata(nome) if condicao == SUCATA else nome_sem_salvado(nome)


def condicao_escolhida(condicao: str | None) -> str:
    """PURA. A condição do POST, conferida: uma das três. Recusa 422."""
    alvo = _txt(condicao).casefold()
    achada = next((c for c in CONDICOES if c.casefold() == alvo), None)
    if achada is None:
        raise RecusaError(422, "condicao_invalida", MSG_CONDICAO)
    return achada


def condicao_gravada(d: Devolution) -> str | None:
    """A condição com que a linha foi finalizada (Novo, Salvado ou Sucata), ou None."""
    destino = _txt(d.manutencao_destino)
    return CONDICAO_DO_DESTINO.get(destino, destino or None)


def fora_do_celular(condicao: str) -> frozenset[str]:
    """PURA. Os armazéns em que o celular não entra, pela condição (18/12/2026): no Novo, .cd e .dv;
    no Salvado e na Sucata (o z de usado), só o .cd."""
    return SEM_CELULAR if condicao == NOVO else SEM_CELULAR_NO_Z


def msg_armazem_celular(condicao: str) -> str:
    """PURA. A recusa do armazém que o celular não aceita, pela condição."""
    return MSG_ARMAZEM_CELULAR if condicao == NOVO else MSG_ARMAZEM_CELULAR_NO_Z


def armazens_da_janela(
    tags: Sequence[str], celular: bool, condicao: str = NOVO
) -> list[dict[str, str]]:
    """PURA. Os armazéns que a janela oferece: os da lista Tag de envio de Cadastros (os ativos),
    A–Z; celular sem os de `fora_do_celular(condicao)` (sem a condição, a regra do Novo, a mais
    estreita: sem .cd e .dv). [{armazem: ".pi", nome: "pi"}]."""
    fora = fora_do_celular(condicao) if celular else frozenset()
    out = []
    for t in sorted({_txt(t).lower() for t in tags if _txt(t)}):
        if t in fora:
            continue
        out.append({"armazem": t, "nome": nome_do_armazem(t) or t})
    return out


def armazem_escolhido(
    escolha: str | None, tags: Sequence[str], celular: bool, *, condicao: str
) -> str:
    """A tag do armazém escolhido (".pi") no z (Salvado ou Sucata), conferida: um dos da janela
    daquela condição. Recusa 422."""
    alvo = _txt(escolha).lower()
    if alvo and not alvo.startswith("."):
        alvo = f".{alvo}"
    if celular and alvo in fora_do_celular(condicao):
        raise RecusaError(422, "armazem_celular", msg_armazem_celular(condicao))
    if not any(a["armazem"] == alvo for a in armazens_da_janela(tags, celular, condicao)):
        raise RecusaError(422, "armazem_invalido", MSG_ARMAZEM)
    return alvo


async def e_celular(session: AsyncSession, row: Devolution) -> bool:
    """A peça é celular? O centro de custo do cadastro do produto; sem ele, o começo do código
    (dg/z/a), a mesma regra da coluna da lista (pedido_manutencao.centros_das_pecas)."""
    sku = _txt(row.sku)
    centro = (await pm.centros_das_pecas(session, [sku])).get(sku) if sku else None
    return (centro or "").strip().casefold() == CENTRO_CELULAR


def armazem_sugerido(row: Devolution, tags: Sequence[str], celular: bool) -> str | None:
    """O armazém que a janela já deixa marcado: o do código vendido (".pi" de dg060.pi), se ele é
    um dos da janela; senão nenhum (a pessoa escolhe). Para celular, pela regra do Novo nas três
    condições: o .dv do Salvado e da Sucata (18/12/2026) nunca vem marcado sozinho."""
    tag = armazem_do_codigo(row.sku, tags)
    janela = armazens_da_janela(tags, celular, NOVO)
    if tag and "+" not in tag and any(a["armazem"] == tag for a in janela):
        return tag
    return None


def finalizada_aqui(d: Devolution) -> bool:
    """A linha foi finalizada pela janela depois da M-838 (a entrada só no DaVinci)."""
    return _txt(d.estoque_conferir_action) == MARCA_DAVINCI


def novo_aqui(d: Devolution) -> bool:
    """M-863: finalizada aqui como Novo (a peça voltou ao próprio código, sem z)."""
    return finalizada_aqui(d) and _txt(d.manutencao_destino) == DESTINO[NOVO]


def tentar_de_novo(d: Devolution) -> bool:
    """Finalizada aqui e a criação do z ou a entrada não terminou: a janela oferece o Tentar de
    novo (o mesmo z, a mesma chave: nada duplica)."""
    return finalizada_aqui(d) and dsr.status_estoque(d) != dsr.ESTOQUE_OK


async def ficha_da_sucata(
    session: AsyncSession, salvado: devolucao_produto_novo.Ficha
) -> devolucao_produto_novo.Ficha:
    """M-863: os campos do z da Sucata, a partir dos do Salvado (que fica como está): a Categoria de
    venda AVULSO do centro (a filha ativa) no lugar da salvado e " SUCATA" no fim do nome; a
    Condição continua Salvado. O centro sem a avulso: falta a Categoria de venda (a janela pergunta
    outro centro)."""
    centro = await session.get(CentroCusto, salvado.centro_id) if salvado.centro_id else None
    cv = await devolucao_produto_novo.categoria_de_venda(session, centro, False)
    nome = nome_de_sucata(salvado.nome)
    faltam = set(salvado.faltam) - {"Categoria de venda"}
    if cv is None:
        faltam.add("Categoria de venda")
    if not nome:
        faltam.add("Nome")
    return replace(
        salvado,
        nome=nome,
        categoria_venda_id=cv.id if cv is not None else None,
        categoria_venda=cv.name if cv is not None else None,
        motivo="Sucata: Condição Salvado e Categoria de venda Avulso.",
        faltam=[c for c in devolucao_produto_novo.CAMPOS if c in faltam],
        # Só escolhe o nome da Categoria de venda no aviso ("não tem a … avulso ativa").
        usado=False,
    )


async def ficha_do_z(
    session: AsyncSession,
    row: Devolution,
    respostas: Mapping[str, Any],
    custo: float | None,
    codigo: str | None = None,
    descricao: str | None = None,
    condicao: str = SALVADO,
) -> tuple[devolucao_produto_novo.Ficha, dict[str, Any]]:
    """Os campos do z (só leitura, nada é reservado) e as respostas que vão para a linha
    (`estoque_novo_campos`): por baixo das da pessoa, o Custo da coluna e, sem centro no cadastro,
    o centro pelo começo do código. Categoria de venda e Condição: Salvado. M-838: a Descrição é a
    da origem em Estoque › Produtos (`descricao`; sem ela, a do cadastro antigo), sem " SALVADO".
    M-863: na Sucata, os de `ficha_da_sucata`."""
    padrao: dict[str, Any] = {}
    if custo:
        padrao["custo"] = custo
    juntas = {**padrao, **respostas}

    async def _montar(r: dict[str, Any]) -> devolucao_produto_novo.Ficha:
        try:
            ficha = await devolucao_produto_novo.montar(
                session,
                _txt(row.sku),
                True,
                custo_linha=row.custo_produto,
                respostas=r or None,
                codigo=codigo,
                produtos_linha=row.produtos,
            )
        except devolucao_produto_novo.RespostaInvalidaError as e:
            raise RecusaError(422, e.code, e.message, campo=_campo_da_janela(e.campo)) from None
        if descricao and not _txt((r or {}).get("nome")):
            ficha.nome = descricao
        ficha.nome = nome_sem_salvado(ficha.nome)
        if not ficha.nome and "Nome" not in ficha.faltam:
            alvo = {*ficha.faltam, "Nome"}
            ficha.faltam = [c for c in devolucao_produto_novo.CAMPOS if c in alvo]
        return ficha

    ficha = await _montar(juntas)
    if (
        "centro_custo_id" not in juntas
        and "Centro de custo" in ficha.faltam
        and (centro := await _centro_pelo_codigo(session, row.sku))
    ):
        juntas["centro_custo_id"] = centro
        ficha = await _montar(juntas)
    if condicao == SUCATA:
        ficha = await ficha_da_sucata(session, ficha)
    return ficha, juntas


async def perguntas(
    session: AsyncSession, ficha: devolucao_produto_novo.Ficha
) -> list[dict[str, Any]]:
    """O que a janela pergunta para criar o z: [{campo, rotulo, tipo, opcoes}] (as listas: cores,
    centros de custo e as Categorias que o ERP aceita, do centro da ficha)."""
    alvo = ficha.perguntas
    if not alvo:
        return []
    listas = await devolucao_produto_novo.opcoes(session, True)
    out = []
    for rotulo in alvo:
        resposta = next(k for k, v in devolucao_produto_novo.RESPOSTAS.items() if v == rotulo)
        campo = _CAMPO_DA_RESPOSTA[resposta]
        tipo = _CAMPOS[campo][1]
        opcoes: list[dict[str, Any]] = []
        if campo == "cor":
            opcoes = list(listas["cores"])
        elif campo == "centro_custo":
            opcoes = [{"id": c["id"], "nome": c["nome"]} for c in listas["centros"]]
        elif campo == "categoria":
            centro = (
                str(ficha.centro_id) if ficha.centro_id and "Centro de custo" not in alvo else None
            )
            opcoes = [
                c
                for c in listas["categorias"]
                if centro is None or c.get("centro_custo_id") in (None, centro)
            ]
        out.append({"campo": campo, "rotulo": rotulo, "tipo": tipo, "opcoes": opcoes})
    return out


async def proximo_z(session: AsyncSession, estoque: Mapping[str, pm.NoEstoque]) -> str:
    """O z previsto (a prévia; nada é reservado): o próximo da sequência que o Estoque também não
    tem."""
    n = await dsr.proximo_codigo(session)
    while f"z{n:04d}" in estoque:
        n += 1
    return f"z{n:04d}"


async def reservar_z(session: AsyncSession, estoque: Mapping[str, pm.NoEstoque]) -> str:
    """Reserva o próximo z livre em products, produto_regras (a chave única: dois finalizar ao
    mesmo tempo nunca pegam o mesmo) e no Estoque. NÃO faz commit: vai junto da trava da linha."""
    n = await dsr.proximo_codigo(session)
    while True:
        codigo = f"z{n:04d}"
        n += 1
        if codigo in estoque:
            continue
        reservado = await session.scalar(
            insert(ProdutoRegra)
            .values(sku_base=codigo)
            .on_conflict_do_nothing()
            .returning(ProdutoRegra.sku_base)
        )
        if reservado:
            return codigo


async def cadastro_do_z(
    session: AsyncSession,
    codigo: str,
    ficha: devolucao_produto_novo.Ficha,
    armazem: str,
    ator: UUID | None,
) -> None:
    """O cadastro do z no DaVinci (produto_regras): Cor, Centro de custo, Categoria de venda (a
    Salvado; na Sucata, a Avulso), NCM, DUIMP, Condição Salvado e a Origem fiscal da origem
    (devolucao_produto_novo.gravar); a Tag de envio = o armazém escolhido (o z não tem armazém no
    código: é a Tag de envio que diz onde ele conta, M-463) e Vendas = Sim, gravados explicitamente.
    NÃO faz commit."""
    ficha.tag_envio = None  # a do departamento (.dv) não: a do armazém escolhido, abaixo
    await devolucao_produto_novo.gravar(session, codigo, ficha, ator=ator)
    try:
        await produto_tag_envio.gravar(session, codigo, armazem, ator=ator)
    except produto_tag_envio.TagEnvioRecusadaError as e:
        raise RecusaError(422, "armazem_invalido", MSG_ARMAZEM) from e
    await session.execute(
        update(ProdutoRegra)
        .where(ProdutoRegra.sku_base == codigo)
        .values(vendas=True, atualizado_por=ator, atualizado_em=func.now())
    )


# --------------------------------------------------------------- o Estoque do DaVinci (o ERP)


def _erp(user: User | None) -> httpx.AsyncClient:
    """O Estoque do DaVinci (rotas de administrador, como o Novo produto: services/produto_incluir).
    Os testes trocam o transporte pelo de devolucao_erp."""
    from app.config import get_settings

    return httpx.AsyncClient(
        base_url=get_settings().erp_interno_url,
        timeout=20,
        transport=devolucao_erp._TRANSPORTE_ERP,
        headers={
            "X-ERP-Local": "1",
            "X-ERP-Role": "admin",
            "X-ERP-Actor": (user.email or user.open_id) if user is not None else "manutencao",
        },
    )


def _recusa_do_erp(r: httpx.Response) -> str:
    try:
        corpo = r.json() or {}
    except ValueError:
        corpo = {}
    texto = str(corpo.get("message") or "").strip() if isinstance(corpo, dict) else ""
    return texto[:200] or MSG_ESTOQUE_SEM_RESPOSTA


async def criar_e_dar_entrada(
    row: Devolution,
    codigo: str,
    ficha: devolucao_produto_novo.Ficha,
    qtd: int,
    user: User | None,
) -> str | None:
    """O z no Estoque do DaVinci (o comando do Novo produto, product.include: Ativo, sem armazém,
    sem kits) e a Entrada da quantidade nele, com a observação "Manutenção finalizada · pedido N".
    Cada passo com a chave da linha: repetir (o Tentar de novo, o 2º clique) não cria nem lança 2
    vezes. None = feito; o texto = o que não deu (a linha fica "falhou")."""
    obs = dsr._obs(row)[:500]
    try:
        async with _erp(user) as erp:
            r = await erp.get("/api/erp-local/estoque/disponivel", params={"sku": codigo})
            if r.status_code == 404:
                r = await erp.post(
                    "/api/erp-local/estoque/incluir",
                    headers={"Idempotency-Key": f"manutencao-z:{row.id}:{codigo}"},
                    json={
                        "sku": codigo,
                        "kind": "simple",
                        "name": _txt(ficha.nome)[: devolucao_produto_novo.NOME_MAX],
                        "cost_price": str(round(float(ficha.custo or 0), 4)),
                        "category": ficha.categoria,
                    },
                )
                if r.is_error:
                    logger.warning(
                        "manutencao_finalizar.z_recusado", sku=codigo, resposta=r.text[:200]
                    )
                    return f"O Estoque não criou o {codigo}: {_recusa_do_erp(r)}"
            elif r.is_error:
                r.raise_for_status()
            r = await erp.post(
                "/api/erp-local/estoque/entradas",
                headers={"Idempotency-Key": f"manutencao-entrada:{row.id}:{codigo}"},
                json={"sku": codigo, "quantidade": qtd, "observacao": obs},
            )
            if r.is_error:
                logger.warning(
                    "manutencao_finalizar.entrada_recusada", sku=codigo, resposta=r.text[:200]
                )
                return f"A entrada no {codigo} não entrou: {_recusa_do_erp(r)}"
    except httpx.HTTPError as exc:
        logger.warning("manutencao_finalizar.estoque_fora", sku=codigo, error=str(exc)[:200])
        return f"{MSG_ESTOQUE_SEM_RESPOSTA} O {codigo} fica reservado para esta peça."
    return None


async def entrada_no_proprio(row: Devolution, qtd: int, user: User | None) -> str | None:
    """M-863 (Novo): a Entrada da quantidade no próprio produto, no armazém escolhido (o que o
    commit 1 guardou em `peca_entrada_sku`), com a chave da linha: repetir não lança 2 vezes. O
    produto que estava inativo ou excluído volta ativo antes (`reabilitar`). Não cria z. None =
    feito; o texto = o que não deu (a linha fica "falhou")."""
    codigo, lancar = _txt(row.estoque_destino_sku), _txt(row.peca_entrada_sku)
    if (row.estoque_novo_campos or {}).get("reabilitar"):
        try:
            await reabilitar_no_erp(codigo)
        except RecusaError as e:
            return e.message.replace(" Nada foi gravado.", "")
    try:
        async with _erp(user) as erp:
            r = await erp.post(
                "/api/erp-local/estoque/entradas",
                headers={"Idempotency-Key": f"manutencao-entrada:{row.id}:{lancar}"},
                json={"sku": lancar, "quantidade": qtd, "observacao": dsr._obs(row)[:500]},
            )
            if r.is_error:
                logger.warning(
                    "manutencao_finalizar.entrada_recusada", sku=lancar, resposta=r.text[:200]
                )
                return f"A entrada no {codigo} não entrou: {_recusa_do_erp(r)}"
    except httpx.HTTPError as exc:
        logger.warning("manutencao_finalizar.estoque_fora", sku=lancar, error=str(exc)[:200])
        return MSG_ESTOQUE_SEM_RESPOSTA
    return None


async def _recusas_da_entrada(codigos: Sequence[str]) -> dict[str, str | None] | None:
    """O que o Estoque diria da Entrada em cada código (produto + armazém): o motivo da recusa, ou
    None se entra. Só lê. None no lugar do dict = o Estoque não respondeu."""
    try:
        async with _erp(None) as erp:
            r = await erp.post(
                "/api/erp-local/estoque/entradas/conferir", json={"codigos": list(codigos)}
            )
            r.raise_for_status()
            return {x["codigo"]: x.get("erro") for x in r.json()["linhas"]}
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        logger.warning("manutencao_finalizar.conferir_falhou", error=str(exc)[:200])
        return None


async def _unidades_no_estoque(codigo: str) -> int | None:
    """As unidades do código no Estoque; None = ele não respondeu."""
    try:
        async with _erp(None) as erp:
            r = await erp.get("/api/erp-local/estoque/disponivel", params={"sku": codigo})
            r.raise_for_status()
            return int(r.json()["fisico"])
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        logger.warning("manutencao_finalizar.saldo_falhou", sku=codigo, error=str(exc)[:200])
        return None


# --------------------------------------------------------------- o ERP (reabilitar)
# Usado pela parte B (M-834, devolucao_pecas._reabilitar, o Resolvido num código sem tag inativo ou
# excluído) e, desde a M-863, pelo Novo daqui (a mesma regra).


def _motivo(r: httpx.Response) -> str:
    try:
        corpo = r.json() or {}
    except ValueError:
        corpo = {}
    texto = str(corpo.get("message") or "").strip() if isinstance(corpo, dict) else ""
    return texto[:200] or f"HTTP {r.status_code}"


async def _ler_no_erp(erp: httpx.AsyncClient, sku: str) -> tuple[str, int] | None:
    r = await erp.get(f"/api/erp-local/products/{quote(sku, safe='')}/full")
    if r.status_code == 404:
        return None
    r.raise_for_status()
    det = (r.json() or {}).get("details") or {}
    versao = det.get("version")
    if not isinstance(versao, int) or isinstance(versao, bool):
        raise httpx.HTTPError("o ERP respondeu o produto sem a versão")
    return str(det.get("status") or ""), versao


async def _comando(erp: httpx.AsyncClient, tipo: str, sku: str, payload: dict) -> str | None:
    """Um comando do ERP. None = feito; o texto = recusado. Erro do ERP (5xx) levanta."""
    r = await erp.post(
        "/api/erp-local/commands",
        json={
            "operation_key": f"manutencao-finalizar:{tipo}:{sku}:{uuid4().hex}",
            "kind": tipo,
            "payload": payload,
        },
    )
    if r.status_code >= 500:
        r.raise_for_status()
    return _motivo(r) if r.is_error else None


async def reabilitar_no_erp(sku: str) -> None:
    """A peça volta ATIVA no Estoque (o padrão da M-636: product.restore, que deixa Inativo, e o
    Ativo pelo product.batch da tela do cadastro). Só a peça: os kits dela ficam como estão. Já
    ativa: nada. Recusa (409 reabilitar_recusado) ou ERP fora (503): nada foi gravado no DaVinci."""
    try:
        async with devolucao_erp._erp() as erp:
            lido = await _ler_no_erp(erp, sku)
            if lido is None:
                raise RecusaError(
                    409,
                    "reabilitar_recusado",
                    f"O {sku} não está mais no Estoque: atualize a janela. Nada foi gravado.",
                )
            situacao, versao = lido
            if situacao == "active":
                return
            if situacao == "deleted":
                recusa = await _comando(
                    erp, "product.restore", sku, {"items": [{"sku": sku, "version": versao}]}
                )
                if recusa is not None:
                    raise RecusaError(
                        409,
                        "reabilitar_recusado",
                        f"O Estoque não reabilitou o {sku}: {recusa}. Nada foi gravado.",
                    )
                lido = await _ler_no_erp(erp, sku)
                if lido is None:
                    raise httpx.HTTPError("o produto sumiu depois de restaurado")
                versao = lido[1]
            recusa = await _comando(
                erp,
                "product.batch",
                sku,
                {"items": [{"sku": sku, "version": versao}], "status": "active"},
            )
            if recusa is not None:
                raise RecusaError(
                    409,
                    "reabilitar_recusado",
                    f"O {sku} voltou Inativo no Estoque; o Ativo não entrou: {recusa}. "
                    "Nada foi gravado.",
                )
    except httpx.HTTPError as exc:
        logger.warning("manutencao_finalizar.erp_fora", sku=sku, error=str(exc))
        raise RecusaError(
            503, devolucao_produto_novo.ERRO_ERP_FORA, devolucao_produto_novo.MSG_ERP_FORA
        ) from None
    logger.info("manutencao_finalizar.reabilitado", sku=sku)


# --------------------------------------------------------------- a peça e o pedido (parte B)


async def peca_resolvida(
    session: AsyncSession, row: Devolution, user: User
) -> tuple[str | None, str | None, dict[str, Any] | None]:
    """A peça vira Resolvido e o pedido recalcula pela pior peça (Problemas › Perdimento ›
    Manutenção › Aguardando › Resolvido), só no DaVinci: o serviço da parte B (M-834,
    `finalizar_manutencao_da_peca`), no lugar do apply_order_situacao (que mandava ao Bling). A
    linha antiga (sem situação por peça, lançada na tela Devolução) entra como peça em Manutenção
    antes: o pedido passa a ser "lançado no DaVinci" (o sync não volta a situação do Bling). As
    outras linhas antigas do pedido (Novo, Não devolvido, Extraviado em 13/12) não seguravam o
    Resolvido depois de uma Manutenção finalizada (M-695): o resultado é o da regra antiga.
    Devolve (a situação do pedido, o código da peça que segura o pedido nela, o pedaço "chamado"
    da parte C — com acao "erro" o chamado não foi refeito). NÃO faz commit."""
    from app.services import devolucao_pecas

    if row.peca_situacao_id is None:
        row.peca_situacao_id = dsr.SITUACAO_MANUTENCAO
        # As outras linhas antigas do MESMO pedido ainda com o técnico (Manutenção não finalizada)
        # seguravam o pedido em Manutenção (M-695): entram também como peça em Manutenção; senão o
        # recálculo pela pior (que só olha as peças) poria o pedido em Resolvido com uma peça
        # ainda no técnico. As outras condições antigas não seguravam (regra da M-695).
        numero = _txt(row.pedido_bling)
        if numero:
            outras = (
                await session.scalars(
                    select(Devolution).where(
                        func.btrim(Devolution.pedido_bling) == numero,
                        Devolution.id != row.id,
                        Devolution.peca_situacao_id.is_(None),
                        Devolution.manutencao_finalizada_em.is_(None),
                    )
                )
            ).all()
            for outra in outras:
                if pm.com_o_tecnico(outra) and not _txt(outra.manutencao_destino):
                    outra.peca_situacao_id = dsr.SITUACAO_MANUTENCAO
        await session.flush()
    r = await devolucao_pecas.finalizar_manutencao_da_peca(
        session, row.id, usuario_id=user.id, usuario_nome=_txt(getattr(user, "name", None)) or None
    )
    situacao = (r or {}).get("situacao") or {}
    nome = situacao.get("nome") or _SITUACAO_NOME.get(situacao.get("id"))
    return nome, (r or {}).get("pior_peca"), (r or {}).get("chamado")


# --------------------------------------------------------------- o estado da linha


def pode_finalizar(d: Devolution) -> bool:
    """Ainda com o técnico (Manutenção sem destino), não finalizada, sem entrada sendo conferida
    nem pendência de entrada anterior (o que o POST recusaria); ou finalizada aqui com a entrada que
    não terminou (o Tentar de novo da janela)."""
    if tentar_de_novo(d):
        return pm.na_lista(d)
    return (
        pm.com_o_tecnico(d)
        and not _txt(d.manutencao_destino)
        and d.manutencao_finalizada_em is None
        and dsr.status_estoque(d) not in (dsr.ESTOQUE_CONFERINDO, dsr.ESTOQUE_SEM_CONFIRMACAO)
        and not dsr.estorno_pendente(d)
    )


def dia_finalizado(d: Devolution) -> str | None:
    """A data da coluna Finalizado: a "data de fechamento" da Devolução
    (routers/devolucoes_painel._fechado_em: com o técnico ou com a entrada pendente, None; depois,
    o dia da entrada no estoque); a linha finalizada aqui, o dia em que foi finalizada (é o mesmo
    da entrada). Resolvido e data só no fim: com a entrada pendente, None."""
    from app.routers.devolucoes_painel import _conta_lanc, _fechado_em

    if finalizada_aqui(d):
        if dsr.status_estoque(d) != dsr.ESTOQUE_OK:
            return None
        return dia(d.manutencao_finalizada_em)
    fechado = _fechado_em(d, _conta_lanc(d))
    if fechado is None:
        return None
    return dia(d.manutencao_finalizada_em or fechado)


def codigo_lancado(d: Devolution) -> str | None:
    """O código em que a peça entrou (ou vai entrar): o do movimento; sem ele, o destino."""
    if (
        d.estoque_mov_sku
        and d.estoque_mov_revertido_at is None
        and (
            d.estoque_mov_bling_id is not None or _txt(d.estoque_mov_action) in (ACAO_Z, ACAO_NOVO)
        )
    ):
        return _txt(d.estoque_mov_sku) or None
    return _txt(d.estoque_destino_sku) or _txt(d.estoque_conferir_sku) or None


def lancado_e_armazem(
    d: Devolution, tags: Sequence[str], gravadas: Mapping[str, str]
) -> tuple[str | None, str | None]:
    """O que a tela mostra do código em que a peça entrou (ou vai entrar): o código sem a tag e, à
    parte, o armazém ("dg010", "pi"); o z do Salvado antigo, ("z0400", None); o z novo da M-838,
    o armazém dele (a Tag de envio do cadastro: ("z2845", "pi")); o Novo da M-863, o armazém
    escolhido na janela (`peca_armazem`: ("dg009", "sp"))."""
    lancado = codigo_lancado(d) or _txt(d.sku)
    if not lancado:
        return None, None
    numero = sem_tag(lancado, tags)
    if novo_aqui(d):
        return numero, nome_do_armazem(d.peca_armazem)
    if finalizada_aqui(d):
        return numero, nome_do_armazem(tag_gravada(numero, list(tags), gravadas))
    if _txt(d.manutencao_destino) != "Novo":
        return numero, None
    return numero, nome_do_armazem(armazem_de(lancado, tags, gravadas))


def resumo(
    d: Devolution, tags: Sequence[str], gravadas: Mapping[str, str], *, criado: bool
) -> str | None:
    """A dica da coluna Finalizado, com o código sem a tag e o armazém à parte: "Resolvido em
    09/12/2026. dg010 voltou Novo ao armazém pi" / "Resolvido em 09/12/2026. z0391 voltou Salvado
    (cadastro criado)" / M-838: "Resolvido em 14/12/2026. z2845 criado (Salvado) · entrada no
    armazém pi"; M-863: "… z2845 criado (Sucata) · …" e "Resolvido em 14/12/2026 · volta ao dg009 ·
    armazém sp". Finalizada com a entrada pendente: o que falta. Com o técnico: None."""
    data = dia_finalizado(d)
    if data is None:
        if d.manutencao_finalizada_em is None:
            return None
        quando = _br(dia(d.manutencao_finalizada_em))
        st = dsr.status_estoque(d)
        if finalizada_aqui(d):
            z = _txt(d.estoque_destino_sku) or "z"
            falta = (
                f"A entrada no {z} não terminou"
                if novo_aqui(d)
                else f"O {z} ou a entrada no estoque não terminou"
            )
            return f"Finalizado em {quando}. {falta}: abra o Finalizar e use Tentar de novo."
        if st == dsr.ESTOQUE_CONFERINDO:
            return f"Finalizado em {quando}. A entrada no estoque está sendo conferida."
        if st == dsr.ESTOQUE_FALHOU:
            return (
                f"Finalizado em {quando}. A entrada no estoque falhou: use Tentar de novo "
                "na Devolução."
            )
        # A Devolução pede para conferir no extrato a entrada com ESTA observação (estoque_obs).
        return (
            f"Finalizado em {quando}. A entrada no estoque não foi confirmada: procure no extrato "
            f'do Bling a entrada "{dsr._obs(d)}" e use Já entrou ou Tentar de novo na Devolução.'
        )
    inicio = f"Resolvido em {_br(data)}."
    destino = _txt(d.manutencao_destino)
    numero, armazem = lancado_e_armazem(d, tags, gravadas)
    if novo_aqui(d):
        return f"Resolvido em {_br(data)} · volta ao {numero}" + (
            f" · armazém {armazem}" if armazem else ""
        )
    if finalizada_aqui(d):
        return f"{inicio} {numero} criado ({condicao_gravada(d)})" + (
            f" · entrada no armazém {armazem}" if armazem else ""
        )
    if destino == "Novo":
        return f"{inicio} {numero} voltou Novo" + (f" ao armazém {armazem}" if armazem else "")
    if destino == "Usado":
        return f"{inicio} {numero} voltou Salvado" + (" (cadastro criado)" if criado else "")
    if destino == "Sucata":
        return f"{inicio} {numero} foi para Sucata"
    return inicio


async def criados_aqui(session: AsyncSession, linhas: Iterable[Devolution]) -> set[UUID]:
    """Os lançamentos Salvado cujo z foi criado na finalização (o "(cadastro criado)" da dica): o
    z novo (outro número que o do lançamento) ou o próprio z que nasceu em `products` depois de
    finalizado. Uma consulta para a lista. M-838: a linha finalizada aqui cria o z (menos o Novo da
    M-863, que volta ao próprio código)."""
    out: set[UUID] = set()
    proprios: dict[str, list[Devolution]] = {}
    for d in linhas:
        if finalizada_aqui(d):
            if not novo_aqui(d):
                out.add(d.id)
            continue
        if _txt(d.manutencao_destino) != "Usado" or dsr.status_estoque(d) != dsr.ESTOQUE_OK:
            continue
        lancado = _txt(codigo_lancado(d))
        if not e_z(lancado):
            continue
        if (
            d.estoque_mov_action == "product_created_avulso"
            and lancado.lower() != _txt(d.sku).lower().split(".")[0]
        ):
            out.add(d.id)
        elif d.manutencao_finalizada_em is not None:
            proprios.setdefault(lancado.lower(), []).append(d)
    if proprios:
        nascidos = await session.execute(
            select(func.lower(Product.sku), func.min(Product.created_at))
            .where(func.lower(Product.sku).in_(sorted(proprios)))
            .group_by(func.lower(Product.sku))
        )
        for sku, criado_em in nascidos.all():
            for d in proprios.get(sku, []):
                # A linha em products nasce depois do commit 1 (a hora da finalização), na mesma
                # máquina: o z que já existia é de antes.
                if criado_em is not None and criado_em >= d.manutencao_finalizada_em:
                    out.add(d.id)
    return out


# --------------------------------------------------------------- a prévia


@dataclass
class Contexto:
    tags: list[str]
    gravadas: dict[str, str]
    estoque: dict[str, pm.NoEstoque] | None


async def contexto(session: AsyncSession) -> Contexto:
    return Contexto(
        tags=await tags_de_envio(session),
        gravadas=await tags_gravadas(session),
        estoque=await pm.ler_estoque(),
    )


async def outras_pecas(
    session: AsyncSession, row: Devolution, ctx: Contexto
) -> list[dict[str, Any]]:
    """As outras peças do mesmo pedido, já lançadas: [{codigo, condicao}], o código sem a tag
    ("a001 Novo"; o armazém só aparece onde é a entrada)."""
    pedido = _txt(row.pedido_bling)
    if not pedido:
        return []
    outras = (
        await session.scalars(
            select(Devolution)
            .where(Devolution.pedido_bling == pedido, Devolution.id != row.id)
            .order_by(Devolution.created_at, Devolution.id)
        )
    ).all()
    return [
        {
            "codigo": sem_tag(o.sku, ctx.tags) or None,
            # A peça da parte B não tem condição: a situação dela.
            "condicao": _txt(o.condicao_produto) or SITUACAO_DA_PECA.get(o.peca_situacao_id),
        }
        for o in outras
    ]


def _nome_do_cadastro(row: Devolution, ctx: Contexto) -> str | None:
    """A Descrição da peça no Estoque (pela mesma leitura da coluna Descrição da lista); sem
    cadastro, o texto do lançamento."""
    return (
        pm.descricao_do_estoque(row.sku, ctx.estoque, ctx.tags)
        or _txt(row.produtos)
        or _txt(row.sku)
        or None
    )


def _finalizado_dict(d: Devolution, ctx: Contexto, *, criado: bool) -> dict[str, Any] | None:
    if d.manutencao_finalizada_em is None and not _txt(d.manutencao_destino):
        return None
    codigo, armazem = lancado_e_armazem(d, ctx.tags, ctx.gravadas)
    return {
        "em": dia_finalizado(d) or dia(d.manutencao_finalizada_em),
        "condicao": condicao_gravada(d),
        "codigo": codigo,
        "armazem": armazem,
        "resumo": resumo(d, ctx.tags, ctx.gravadas, criado=criado),
        "estoque_status": dsr.status_estoque(d),
    }


def _texto_do_z(codigo: str, nome: str | None, qtd: int, condicao: str = SALVADO) -> str:
    descricao = f" {nome} ·" if nome else ""
    if condicao == SUCATA:
        return (
            f"Cria o {codigo} ·{descricao} Salvado, Categoria de venda Avulso, Ativo, Vendas Sim, "
            f"sem kits · Entrada de {unidades(qtd)} no armazém escolhido. Na Vendas: sem exigência "
            "de preço."
        )
    return (
        f"Cria o {codigo} ·{descricao} Salvado, Ativo, Vendas Sim, sem kits · "
        f"Entrada de {unidades(qtd)} no armazém escolhido"
    )


def _texto_do_novo(codigo: str, nome: str | None, qtd: int) -> str:
    descricao = f" {nome} ·" if nome else ""
    return (
        f"Volta para o {codigo} ·{descricao} Novo · Entrada de {unidades(qtd)} no armazém "
        "escolhido (não cria z)"
    )


# --------------------------------------------------------------- M-863: o Novo (o próprio código)


@dataclass
class PlanoNovo:
    """Para onde a peça volta no Novo: o código dela, sem a tag, e os armazéns em que o Estoque
    aceita a entrada. `lancar` = {armazém: o código da Entrada}. `erro` = por que o Novo não serve
    para esta peça (a janela mostra e o POST recusa)."""

    codigo: str
    armazens: list[dict[str, str]] = field(default_factory=list)
    lancar: dict[str, str] = field(default_factory=dict)
    armazem: str | None = None  # o que a janela já deixa marcado
    reabilitar: str | None = None  # "inativo" | "excluído": volta ativo, com Vendas Sim
    erro: str | None = None
    estoque_fora: bool = False

    @property
    def aviso(self) -> str | None:
        if self.erro or not self.reabilitar:
            return None
        return (
            f"O {self.codigo} está {self.reabilitar} no Estoque: ao finalizar ele volta ativo, com "
            "Vendas Sim."
        )


# O que o Estoque responde na conferência da Entrada (erp_local: produto_novo e estoque_proprio).
_SEM_ESTOQUE_PROPRIO = "não tem estoque próprio"
_SO_PARADO = re.compile(r"está (inativo|excluído)")


def _parado(p: pm.NoEstoque) -> str:
    return "excluído" if p.excluido else "inativo"


async def plano_do_novo(row: Devolution, ctx: Contexto, celular: bool) -> PlanoNovo:
    """M-863. O Novo da peça (só leitura). REGRA SEM TAG: a peça volta ao produto (dg009), nunca a
    um código com tag; o armazém vai à parte, e quem junta os dois é a ordem de Entrada do Estoque
    (a tradução da parte B). Regras:
      * a mala e o eletro não têm armazém (o saldo é do próprio código): só o .cd, como na parte B;
      * o z também não: o armazém é a Tag de envio do cadastro dele. Com unidades, o z fica no
        armazém em que está (mudar a tag levaria as outras junto). O z antigo que tem armazém no
        Estoque segue a regra dos outros produtos, abaixo;
      * o resto: os armazéns da janela em que o Estoque aceita a entrada (o que o produto ainda não
        tem abre na entrada); o armazém em que o produto está inativo não entra na lista;
      * kit, peça sem cadastro no Estoque ou produto parado em todos os armazéns: o Novo não serve,
        com o motivo. O código que não tem armazém e está inativo ou excluído volta ativo."""
    from app.services import devolucao_pecas

    codigo = sem_tag(row.sku, ctx.tags)
    plano = PlanoNovo(codigo=codigo)
    outra = "escolha Salvado ou Sucata"
    if ctx.estoque is None:
        plano.erro, plano.estoque_fora = MSG_ESTOQUE_FORA, True
        return plano
    if not codigo:
        plano.erro = f"A peça está sem código: {outra}."
        return plano
    if _txt(row.peca_entrada_sku):
        # A parte B já deu a entrada desta peça: uma peça entra uma vez só.
        ja = sem_tag(row.peca_entrada_sku, ctx.tags)
        plano.erro = f"Esta peça já entrou no Estoque ({ja}): não entra de novo."
        return plano
    kit = f"O {codigo} é um kit e não tem estoque próprio: {outra}."
    if "+" in codigo:
        plano.erro = kit
        return plano

    janela = armazens_da_janela(ctx.tags, celular, NOVO)
    direto = ctx.estoque.get(codigo.lower())
    no_armazem = {
        a["armazem"]: p
        for a in armazens_da_janela(ctx.tags, False)
        if (p := ctx.estoque.get(registro_do_armazem(codigo, a["armazem"]).lower())) is not None
    }
    if direto is None and not no_armazem:
        plano.erro = f"O {codigo} não tem cadastro no Estoque: cadastre o produto ou {outra}."
        return plano
    if no_armazem and not any(p.ativo for p in (*no_armazem.values(), direto) if p is not None):
        situacao = "inativo" if any(not p.excluido for p in no_armazem.values()) else "excluído"
        plano.erro = (
            f"O {codigo} está {situacao} no Estoque: ative em Estoque › Produtos ou {outra}."
        )
        return plano
    if not no_armazem and direto is not None and not direto.ativo:
        plano.reabilitar = _parado(direto)

    # Quem diz se o produto vive sem armazém (a mala, o eletro, o z) é o Estoque: só deles ele
    # aceita a entrada no número sozinho.
    entradas = {a["armazem"]: registro_do_armazem(codigo, a["armazem"]) for a in janela}
    recusas = await _recusas_da_entrada([codigo, *entradas.values()])
    if recusas is None:
        plano.erro, plano.estoque_fora = MSG_ESTOQUE_FORA, True
        return plano
    if _SEM_ESTOQUE_PROPRIO in (recusas.get(codigo) or ""):
        # O kit sem "+" no código (b040.18.20), mesmo parado: nunca volta ativo por aqui.
        plano.erro, plano.reabilitar = kit, None
        return plano

    def entra(cod: str) -> bool:
        """O Estoque aceita a entrada no código; o que está parado e volta ativo também serve,
        desde que a recusa seja só essa."""
        motivo = recusas.get(cod)
        return motivo is None or (
            plano.reabilitar is not None and _SO_PARADO.search(motivo) is not None
        )

    if e_z(codigo) and not no_armazem:
        if not entra(codigo):
            plano.erro = f"O Estoque não aceita a entrada no {codigo}: {outra}."
            return plano
        entradas = dict.fromkeys(entradas, codigo)
        atual = tag_gravada(codigo, list(ctx.tags), ctx.gravadas)
        if atual:
            tem = await _unidades_no_estoque(codigo)
            if tem is None:
                plano.erro, plano.estoque_fora = MSG_ESTOQUE_FORA, True
                return plano
            if tem > 0:
                janela = [a for a in janela if a["armazem"] == atual]
                if not janela and celular and atual in fora_do_celular(NOVO):
                    plano.erro = (
                        f"O {codigo} está no {nome_do_armazem(atual)}, e celular não vai para lá: "
                        f"acerte a Tag de envio dele ou {outra}."
                    )
                    return plano
            plano.armazem = atual
    elif not e_z(codigo) and recusas.get(codigo) is None:
        cd = devolucao_pecas.ARMAZEM_MALA
        janela = [{"armazem": cd, "nome": nome_do_armazem(cd) or cd}]
        entradas = {cd: codigo}
    else:
        janela = [
            a
            for a in janela
            if entra(entradas[a["armazem"]])
            and ((p := no_armazem.get(a["armazem"])) is None or p.ativo or p.excluido)
        ]
    plano.armazens = janela
    plano.lancar = {a["armazem"]: entradas[a["armazem"]] for a in janela}
    if not janela:
        plano.erro = f"O Estoque não aceita a entrada no {codigo} em nenhum armazém: {outra}."
        return plano
    if len(janela) == 1:
        plano.armazem = janela[0]["armazem"]
    elif plano.armazem is None:
        plano.armazem = armazem_sugerido(row, ctx.tags, celular)
    if plano.armazem not in plano.lancar:
        plano.armazem = None
    return plano


def armazem_do_novo(plano: PlanoNovo, escolha: str | None, celular: bool) -> str:
    """A tag do armazém escolhido no Novo, conferida: um dos do plano. Recusa 422."""
    alvo = _txt(escolha).lower()
    if alvo and not alvo.startswith("."):
        alvo = f".{alvo}"
    if alvo in plano.lancar:
        return alvo
    if not alvo:
        raise RecusaError(422, "armazem_invalido", MSG_ARMAZEM)
    if celular and alvo in fora_do_celular(NOVO):
        raise RecusaError(422, "armazem_celular", msg_armazem_celular(NOVO))
    raise RecusaError(422, "armazem_invalido", MSG_ARMAZEM_NOVO)


# --------------------------------------------------------------- a janela


def _opcao(condicao: str, **mais: Any) -> dict[str, Any]:
    """Uma condição da janela: o texto, os armazéns dela, o que falta responder e o porquê de não
    servir."""
    return {
        "condicao": condicao,
        "codigo": None,
        "nome": None,
        "texto": None,
        "aviso": None,
        "erro": None,
        "faltam": [],
        "armazens": [],
        "armazem": None,
        **mais,
    }


async def _opcoes_da_janela(
    session: AsyncSession, row: Devolution, ctx: Contexto, celular: bool, nome: str | None
) -> list[dict[str, Any]]:
    """As 3 condições, na ordem da janela (Novo, Salvado, Sucata)."""
    qtd = quantidade(row)
    if ctx.estoque is None:
        return [_opcao(c, erro=MSG_ESTOQUE_FORA) for c in CONDICOES]
    plano = await plano_do_novo(row, ctx, celular)
    out = [
        _opcao(
            NOVO,
            codigo=plano.codigo or None,
            nome=nome,
            texto=None if plano.erro else _texto_do_novo(plano.codigo, nome, qtd),
            aviso=plano.aviso,
            erro=plano.erro,
            armazens=plano.armazens,
            armazem=plano.armazem,
        )
    ]
    z = await proximo_z(session, ctx.estoque)
    salvado, _r = await ficha_do_z(
        session,
        row,
        {},
        custo_da_coluna(row.sku, ctx.estoque, ctx.tags),
        descricao=pm.descricao_do_estoque(row.sku, ctx.estoque, ctx.tags),
    )
    for condicao, ficha in (
        (SALVADO, salvado),
        (SUCATA, await ficha_da_sucata(session, salvado)),
    ):
        out.append(
            _opcao(
                condicao,
                codigo=z,
                nome=ficha.nome,
                texto=_texto_do_z(z, ficha.nome, qtd, condicao),
                erro=devolucao_produto_novo.MSG_ERP_FORA if ficha.erp_fora else None,
                faltam=[] if ficha.erp_fora else await perguntas(session, ficha),
                # 18/12/2026: celular com o .dv no Salvado e na Sucata (o .cd, nunca).
                armazens=armazens_da_janela(ctx.tags, celular, condicao),
                armazem=armazem_sugerido(row, ctx.tags, celular),
            )
        )
    return out


def _opcao_gravada(row: Devolution, ctx: Contexto, nome: str | None) -> dict[str, Any]:
    """A condição e o armazém da primeira vez, para o Tentar de novo da janela."""
    condicao = condicao_gravada(row) or SALVADO
    codigo = _txt(row.estoque_destino_sku)
    qtd = quantidade(row)
    if novo_aqui(row):
        tag = _txt(row.peca_armazem) or None
        texto = _texto_do_novo(codigo, nome, qtd)
    else:
        nome = _txt((row.estoque_novo_campos or {}).get("nome")) or None
        tag = tag_gravada(codigo, list(ctx.tags), ctx.gravadas)
        texto = _texto_do_z(codigo, nome, qtd, condicao)
    return _opcao(
        condicao,
        codigo=codigo or None,
        nome=nome,
        texto=texto,
        armazens=[{"armazem": tag, "nome": nome_do_armazem(tag) or tag}] if tag else [],
        armazem=tag,
    )


async def previa(session: AsyncSession, row: Devolution) -> dict[str, Any]:
    """O que a janela mostra (GET …/finalizar). Só leitura: nada é reservado nem gravado.
    `condicoes` = as 3 da janela, cada uma com o texto, os armazéns e o que falta; no Tentar de
    novo, só a da primeira vez (`condicao`)."""
    if not pm.na_lista(row):
        raise RecusaError(409, "fora_da_manutencao", MSG_FORA)
    ctx = await contexto(session)
    celular = await e_celular(session, row)
    repetir = tentar_de_novo(row)
    nome = _nome_do_cadastro(row, ctx)
    condicoes: list[dict[str, Any]] = []
    if repetir:
        condicoes = [_opcao_gravada(row, ctx, nome)]
    elif pode_finalizar(row):
        condicoes = await _opcoes_da_janela(session, row, ctx, celular, nome)
    criado = bool(await criados_aqui(session, [row]))
    return {
        "id": str(row.id),
        # O "Pedido N" da janela: o número do marketplace (o da coluna Pedido marketplace); sem
        # ele, o do sistema.
        "pedido": _txt(row.pedido_marketplace) or _txt(row.pedido_bling) or None,
        "pedido_marketplace": _txt(row.pedido_marketplace) or None,
        "pedido_bling": _txt(row.pedido_bling) or None,
        "produto": nome,
        "codigo": sem_tag(row.sku, ctx.tags) or None,  # sem a tag de envio
        "quantidade": quantidade(row),
        "valor": row.custo_manutencao,
        "outras_pecas": await outras_pecas(session, row, ctx),
        "condicoes": condicoes,
        "condicao": condicao_gravada(row),
        "celular": celular,
        "tentar_de_novo": repetir,
        "erro_entrada": (_txt(row.estoque_erro) or None) if repetir else None,
        "estoque_lido": ctx.estoque is not None,
        "estoque_status": dsr.status_estoque(row),
        "pode_finalizar": pode_finalizar(row),
        "finalizado": None if repetir else _finalizado_dict(row, ctx, criado=criado),
    }


# --------------------------------------------------------------- finalizar


def _feito(d: Devolution, codigo: str | None, armazem: str | None) -> str:
    """ "Finalizado: z2845 criado." / "Finalizado: z2845 criado (Sucata)." / "Finalizado: volta ao
    dg009 · armazém sp." """
    if not finalizada_aqui(d):
        return "Finalizado."
    if novo_aqui(d):
        return f"Finalizado: volta ao {codigo}" + (f" · armazém {armazem}." if armazem else ".")
    sucata = f" ({SUCATA})" if condicao_gravada(d) == SUCATA else ""
    return f"Finalizado: {codigo} criado{sucata}."


def _mensagem(situacao: str | None, segura: str | None, inicio: str) -> str:
    """ "Finalizado: z2845 criado. O pedido segue em Perdimento (a004)." / "… O pedido passa para
    Resolvido." """
    if not situacao:
        return f"{inicio} A situação do pedido não muda."
    if situacao == "Resolvido":
        return f"{inicio} O pedido passa para Resolvido."
    return f"{inicio} O pedido segue em {situacao}" + (f" ({segura})." if segura else ".")


async def _estado(
    session: AsyncSession,
    row: Devolution,
    ctx: Contexto | None,
    *,
    situacao: str | None = None,
    segura: str | None = None,
    terminou: bool = False,
) -> dict[str, Any]:
    """A resposta do POST: o que está gravado na linha. `terminou` = foi este POST que resolveu a
    peça: a mensagem diz também a situação do pedido."""
    tags = ctx.tags if ctx is not None else await tags_de_envio(session)
    # Lidas de novo: a Tag de envio do z (o armazém escolhido) foi gravada depois do contexto.
    gravadas = await tags_gravadas(session)
    criado = bool(await criados_aqui(session, [row]))
    codigo, armazem = lancado_e_armazem(row, tags, gravadas)
    if tentar_de_novo(row):
        erro = _txt(row.estoque_erro) or MSG_ESTOQUE_SEM_RESPOSTA
        mensagem = f"{pmfim(erro)} Use Tentar de novo no Finalizar."
    else:
        mensagem = _feito(row, codigo, armazem)
        if terminou and _txt(row.pedido_bling):  # a peça do Estoque não tem pedido
            mensagem = _mensagem(situacao, segura, mensagem)
    return {
        "id": str(row.id),
        "finalizado": dia_finalizado(row),
        "condicao": condicao_gravada(row),
        # O código sem a tag e o armazém à parte.
        "codigo": codigo,
        "armazem": armazem,
        "estoque_status": dsr.status_estoque(row),
        "tentar_de_novo": tentar_de_novo(row),
        "resumo": resumo(row, tags, gravadas, criado=criado),
        "situacao": situacao,
        "mensagem": mensagem,
    }


def pmfim(texto: str) -> str:
    t = _txt(texto)
    return t if not t or t.endswith((".", "!", "?")) else f"{t}."


async def _trava_do_pedido(session: AsyncSession, pedido_bling: Any) -> None:
    """Conferência no ar 14/12: a trava do PEDIDO (a da parte B, "devolucao_pecas:<nº>") antes da
    da linha, na ordem do Salvar da janela, da E e do PATCH dos serviços. Sem ela, o Finalizar
    (linha, depois o pedido, no finalizar_manutencao_da_peca) e o PATCH (pedido, depois a linha)
    na mesma peça se travariam. Na mesma transação a trava é reentrante; o commit a solta."""
    numero = _txt(pedido_bling)
    if numero:
        from app.services import devolucao_pecas

        await devolucao_pecas._lock(session, numero)


async def _dar_entrada(
    session: AsyncSession,
    row: Devolution,
    user: User,
    ctx: Contexto,
    ficha: devolucao_produto_novo.Ficha | None = None,
) -> dict[str, Any]:
    """O z no Estoque (no Novo, nenhum), a entrada e, deu certo, a peça Resolvido e o pedido pela
    pior (parte B).
    A linha já está travada como finalizada (commit 1); daqui em diante, nenhuma recusa: o que
    falhar fica "falhou" na linha e a janela oferece o Tentar de novo."""
    destino = _txt(row.estoque_destino_sku)  # o z novo ou, no Novo, o próprio código
    novo = novo_aqui(row)
    reabilitar = novo and bool((row.estoque_novo_campos or {}).get("reabilitar"))
    qtd = quantidade(row)
    # O Estoque confere a chave de cada passo junto com o autor: o Tentar de novo feito por outra
    # pessoa vai com o autor da primeira vez (quem finalizou), senão o Estoque recusaria a mesma
    # chave "com outros dados" e a peça ficaria presa.
    autor = user
    if row.manutencao_finalizada_por is not None and row.manutencao_finalizada_por != getattr(
        user, "id", None
    ):
        from app.models import User as Usuario

        autor = await session.get(Usuario, row.manutencao_finalizada_por) or user
    if not novo and ficha is None:
        # O Tentar de novo: os mesmos campos guardados na linha no commit 1.
        campos = dict(row.estoque_novo_campos or {})
        condicao = condicao_gravada(row) or SALVADO
        ficha, _juntas = await ficha_do_z(
            session, row, campos, None, codigo=destino, condicao=condicao
        )
        if campos.get("nome"):
            ficha.nome = nome_do_z(campos["nome"], condicao)
    if novo:
        erro = await entrada_no_proprio(row, qtd, autor)
    elif ficha.erp_fora:
        erro = devolucao_produto_novo.MSG_ERP_FORA
    elif not ficha.nome or not ficha.custo or ficha.custo <= 0 or not ficha.categoria:
        erro = (
            f"Faltam dados do {destino} (Descrição, Custo ou Categoria): abra o Finalizar de novo."
        )
    else:
        erro = await criar_e_dar_entrada(row, destino, ficha, qtd, autor)
    # Depois do commit 1 a trava do pedido saiu: pega de novo antes de mexer na linha (no Tentar
    # de novo ela já está nesta transação e não espera) e lê a linha de novo, travada: um PATCH
    # dos serviços gravado enquanto o Estoque respondia vale (senão o chamado da C seria refeito
    # com os serviços de antes, por cima do que o PATCH acabou de gravar).
    await _trava_do_pedido(session, row.pedido_bling)
    await session.flush()
    await session.refresh(row, with_for_update=True)
    if dsr.status_estoque(row) == dsr.ESTOQUE_OK:
        # Outro clique (outra aba) terminou a entrada e a peça enquanto este esperava a trava:
        # vale o dele, nada é escrito por cima (as chaves do Estoque são as mesmas: nada dobrou).
        await session.commit()
        return await _estado(session, row, ctx)
    agora = datetime.now(UTC)
    row.estoque_tentativa_at = agora
    if erro is not None:
        row.estoque_status = dsr.ESTOQUE_FALHOU
        row.estoque_erro = erro[:500]
        await session.commit()
        await session.refresh(row)
        logger.info(
            "manutencao_finalizar.entrada_falhou", id=str(row.id), destino=destino, erro=erro[:200]
        )
        return await _estado(session, row, ctx)
    row.estoque_status = dsr.ESTOQUE_OK
    row.estoque_erro = None
    row.estoque_mov_sku = destino
    row.estoque_mov_action = ACAO_NOVO if novo else ACAO_Z
    row.estoque_mov_qty = qtd
    row.data_devolvido_estoque = agora
    if novo:
        row.peca_entrada_em = agora
    try:
        if reabilitar:
            from app.services import devolucao_pecas

            await devolucao_pecas._vendas_sim(session, destino, user.id)
        situacao, segura, chamado = await peca_resolvida(session, row, user)
    except Exception as e:  # noqa: BLE001 — a entrada já foi: o Tentar de novo refaz só o resto
        await session.rollback()
        await session.refresh(row)
        row.estoque_status = dsr.ESTOQUE_FALHOU
        row.estoque_tentativa_at = agora
        row.estoque_erro = MSG_SITUACAO_FALHOU
        await session.commit()
        await session.refresh(row)
        logger.warning(
            "manutencao_finalizar.situacao_falhou",
            id=str(row.id),
            destino=destino,
            erro=type(e).__name__,
        )
        return await _estado(session, row, ctx)
    await session.commit()
    await session.refresh(row)
    logger.info(
        "manutencao_finalizar.feito",
        id=str(row.id),
        condicao=condicao_gravada(row),
        destino=destino,
        qtd=qtd,
        situacao=situacao,
    )
    estado = await _estado(session, row, ctx, situacao=situacao, segura=segura, terminou=True)
    if (chamado or {}).get("acao") == "erro" and _txt(chamado.get("texto")):
        # Conferência no ar 14/12: o chamado da parte C deu erro no sistema (o z e a peça ficaram
        # gravados): a frase dela vai junto, e a tela mostra o aviso em vermelho.
        estado["mensagem"] = f"{estado['mensagem']} {pmfim(chamado['texto'])}"
    if chamado is not None:
        estado["chamado"] = chamado
    return estado


def _como_na_primeira_vez(
    estado: dict[str, Any], condicao: str | None, armazem: str | None
) -> dict[str, Any]:
    """Outra aba, aberta antes, mandou outra condição ou outro armazém para a peça que já foi
    finalizada: vale o da primeira vez, e a mensagem diz (nada muda em silêncio)."""
    for pedido, campo, aviso in (
        (condicao, "condicao", "A condição ficou a da primeira vez"),
        (armazem, "armazem", "O armazém ficou o da primeira vez"),
    ):
        escolhido = _txt(pedido).lstrip(".").casefold()
        gravado = _txt(estado.get(campo)).lstrip(".")
        if escolhido and gravado and escolhido != gravado.casefold():
            estado["mensagem"] = f"{_txt(estado.get('mensagem'))} {aviso}: {gravado}.".strip()
    return estado


async def finalizar(
    session: AsyncSession,
    lancamento_id: UUID,
    user: User,
    *,
    condicao: str | None,
    armazem: str | None,
    campos: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """POST …/finalizar, só no DaVinci, no armazém escolhido, pela condição (M-863): Novo = a
    entrada no próprio código; Salvado ou Sucata = um z NOVO. A ordem: (1) trava a linha e confere;
    (2) a condição, o armazém e os campos do z, ANTES de gravar; (3) commit 1, a trava: o z
    reservado, o cadastro dele no DaVinci e a linha finalizada; (4) o z e a entrada no Estoque; (5)
    a peça Resolvido e o pedido pela pior. Recusa = nada gravado."""
    await _trava_do_pedido(
        session,
        (
            await session.execute(
                select(Devolution.pedido_bling).where(Devolution.id == lancamento_id)
            )
        ).scalar_one_or_none(),
    )
    row = (
        await session.execute(
            select(Devolution).where(Devolution.id == lancamento_id).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise RecusaError(404, "lancamento_nao_encontrado", MSG_NAO_ENCONTRADO)
    if not pm.na_lista(row):
        raise RecusaError(409, "fora_da_manutencao", MSG_FORA)
    ctx = await contexto(session)
    if tentar_de_novo(row):
        # O Tentar de novo da janela: a MESMA condição, o MESMO z e as mesmas chaves (nada duplica).
        estado = await _dar_entrada(session, row, user, ctx)
        return _como_na_primeira_vez(estado, condicao, armazem)
    if row.manutencao_finalizada_em is not None or _txt(row.manutencao_destino):
        if finalizada_aqui(row):
            # O mesmo POST de novo (2º clique, outra aba): o estado gravado, sem nada novo.
            return _como_na_primeira_vez(await _estado(session, row, ctx), condicao, armazem)
        destino = _txt(row.manutencao_destino)
        como = CONDICAO_DO_DESTINO.get(destino, destino) or "outra condição"
        onde = "aqui" if row.manutencao_finalizada_em is not None else "na Devolução"
        raise RecusaError(
            409,
            "ja_finalizado",
            f"Este lançamento já foi finalizado {onde} como {como}: atualize a lista.",
        )
    if not pm.com_o_tecnico(row):
        raise RecusaError(409, "fora_da_manutencao", MSG_FORA)
    escolhida = condicao_escolhida(condicao)
    st = dsr.status_estoque(row)
    if st == dsr.ESTOQUE_CONFERINDO:
        raise RecusaError(409, "estoque_conferindo", MSG_CONFERINDO)
    if dsr.estorno_pendente(row) or st == dsr.ESTOQUE_SEM_CONFIRMACAO:
        anterior = _txt(row.estoque_mov_sku) or _txt(row.estoque_destino_sku) or _txt(row.sku)
        anterior = sem_tag(anterior, ctx.tags)
        raise RecusaError(
            409,
            "entrada_anterior",
            f"Este lançamento tem uma entrada anterior no estoque ({anterior}) que não foi "
            "estornada ou confirmada: resolva antes de finalizar.",
        )
    if ctx.estoque is None:
        # Sem a leitura do Estoque não se sabe o Custo da origem nem o próximo z livre.
        raise RecusaError(503, "estoque_fora", MSG_ESTOQUE_FORA)
    celular = await e_celular(session, row)
    ficha: devolucao_produto_novo.Ficha | None = None
    if escolhida == NOVO:
        # Commit 1 do Novo: só a linha (e a Tag de envio do z que volta a ele mesmo).
        plano = await plano_do_novo(row, ctx, celular)
        if plano.erro:
            raise RecusaError(
                503 if plano.estoque_fora else 409,
                "estoque_fora" if plano.estoque_fora else "novo_indisponivel",
                plano.erro,
            )
        tag = armazem_do_novo(plano, armazem, celular)
        destino = plano.codigo
        if e_z(destino) and plano.lancar[tag] == destino:
            # O z sem armazém no Estoque: a Tag de envio é que diz onde ele conta.
            try:
                await produto_tag_envio.gravar(session, destino, tag, ator=user.id)
            except produto_tag_envio.TagEnvioRecusadaError as e:
                raise RecusaError(422, "armazem_invalido", MSG_ARMAZEM) from e
        guardar = {"reabilitar": True} if plano.reabilitar else None
        row.estoque_nova_tag = None
        row.peca_armazem = tag
        # O código da Entrada fica guardado: o Tentar de novo lança no mesmo, com a mesma chave; e
        # a parte B não dá outra entrada a esta peça.
        row.peca_entrada_sku = plano.lancar[tag]
    else:
        tag = armazem_escolhido(armazem, ctx.tags, celular, condicao=escolhida)
        ficha, juntas = await ficha_do_z(
            session,
            row,
            respostas_da_janela(campos),
            custo_da_coluna(row.sku, ctx.estoque, ctx.tags),
            descricao=pm.descricao_do_estoque(row.sku, ctx.estoque, ctx.tags),
            condicao=escolhida,
        )
        if ficha.erp_fora:
            raise RecusaError(
                503, devolucao_produto_novo.ERRO_ERP_FORA, devolucao_produto_novo.MSG_ERP_FORA
            )
        if ficha.faltam:
            raise RecusaError(
                422,
                "faltam_campos",
                ficha.aviso().replace(" Nada foi criado.", ""),
                faltam=await perguntas(session, ficha),
            )
        if not celular and _txt(ficha.centro).casefold() == CENTRO_CELULAR:
            # O centro do z veio da resposta da janela (o cadastro da peça não tinha): o z é
            # celular e também não vai para o cd (o dv, sim: 18/12/2026).
            tag = armazem_escolhido(armazem, ctx.tags, True, condicao=escolhida)
        # Commit 1 do z: o z reservado, o cadastro dele e a linha finalizada, juntos. Daqui em
        # diante, nenhuma recusa.
        destino = await reservar_z(session, ctx.estoque)
        ficha.codigo = destino
        await cadastro_do_z(session, destino, ficha, tag, user.id)
        guardar = {**juntas, "nome": ficha.nome}
        row.estoque_nova_tag = dsr.NOVA_TAG_SEM

    agora = datetime.now(UTC)
    if row.estoque_mov_revertido_at is not None:
        # A entrada antiga já foi estornada: o registro dela não vale mais.
        row.estoque_mov_sku = row.estoque_mov_bling_id = row.estoque_mov_action = None
        row.estoque_mov_qty = row.estoque_mov_revertido_at = row.estoque_mov_ref = None
    row.manutencao_destino = DESTINO[escolhida]
    row.estoque_destino_sku = destino
    row.estoque_suffix = None
    row.estoque_novo_campos = guardar
    row.devolver_estoque = True
    row.manutencao = True
    row.manutencao_finalizada_em = agora
    row.manutencao_finalizada_por = user.id
    # "falhou" até o fim da entrada: se o processo cair no meio, a janela oferece o Tentar de novo
    # (o robô antigo não pega: a marca).
    row.estoque_status = dsr.ESTOQUE_FALHOU
    row.estoque_erro = "A entrada no estoque ainda não terminou."
    row.estoque_conferir_action = MARCA_DAVINCI
    row.estoque_conferir_bling_id = None
    row.estoque_conferir_sku = None
    row.estoque_tentativa_at = agora
    row.estoque_auto_tentativas = 0
    await session.commit()
    await session.refresh(row)
    logger.info(
        "manutencao_finalizar.travada",
        id=str(row.id),
        pedido_bling=row.pedido_bling,
        condicao=escolhida,
        destino=destino,
        armazem=tag,
        qtd=quantidade(row),
    )
    return await _dar_entrada(session, row, user, ctx, ficha)
