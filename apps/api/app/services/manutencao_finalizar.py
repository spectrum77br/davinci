"""Pedidos › Manutenção › "Finalizar manutenção" (M-695, Prévia 130 Parte C, aprovada pelo dono em
09/12/2026). As rotas estão em routers/pedido_manutencao.py.

A peça volta do técnico pela janela da subaba Manutenção do Pedidos, como Novo (num armazém ativo
do mesmo número) ou Salvado (num código z), e resolve o MESMO lançamento da Devolução
(`devolutions`): sem tabela nova e sem entrada nova. A condição fica na `manutencao_destino` que já
existe ("Novo"/"Usado"; a tela chama o Usado de "Salvado"); quando e quem, nas colunas
`manutencao_finalizada_em`/`_por` (migration 0605).

NOVO (`plano_novo`, PURA), na ideia nova de 10/12/2026 (o produto não tem armazém no código; o
armazém só importa na entrada e na baixa): o número é o código sem a tag de envio de cada peça
(dg010.pi → dg010; dg023.ci+a004.ci → dg023+a004), o mesmo da coluna Código da M-694. Pelo cadastro
do Estoque (o CSV do ERP, a mesma leitura da lista, pedido_manutencao.ler_estoque):
  * as opções de "Volta para" são os ARMAZÉNS cujo registro do número está ATIVO (o código onde a
    entrada é lançada sai de `registro_do_armazem`, o ÚNICO lugar dessa tradução, em
    pedido_manutencao, pelo código vendido como molde: o kit com o acessório sem tag, dg077.ci+a001,
    é o número dg077+a001 no armazém ci e volta ao próprio registro vendido; o kit misturado,
    dg088.ci+a003.pi, tem o armazém "ci+pi", só o dele); a origem (o armazém do código vendido)
    vem marcada só se estiver ativa; o produto sem tag no código ativo (mala b030.18, eletro)
    também é opção: ele é o próprio produto;
  * NUNCA reabilita registro com tag (excluído ou inativo). Nenhum armazém ativo: desligado ("Nenhum
    armazém ativo para este produto: finalize como Salvado."). Só o produto sem tag no código
    vendido (mala, eletro), excluído ou inativo, é reabilitado no ERP (o padrão da M-636:
    product.restore e o Ativo pelo product.batch; só a peça, nunca os kits dela) antes de gravar;
  * sem cadastro, ou já é um z: desligado ("Sem cadastro no Estoque" / "Produto já é salvado").
A tela mostra sempre o código sem a tag; o armazém aparece separado, só onde é a entrada ("Volta
para": "Armazém ci · Entrada de 1 unidade, no armazém de origem").
SALVADO (`plano_salvado`): o "Criar novo" da Devolução (M-464/M-596): o próximo z sem tag (o número
só é dado ao gravar), com os 11 campos obrigatórios (devolucao_produto_novo) e " SALVADO" no nome.
O Custo é o da coluna Custo (o do cadastro no Estoque); sem cadastro, o do lançamento, e o centro
de custo pelo começo do código; o que ainda faltar a janela pergunta (422 faltam_campos, nada é
gravado). Já é um z: volta ao próprio z, sem número novo (ativo: só a entrada; excluído ou inativo:
reabilita no ERP; sem cadastro: cria com o próprio código). NUNCA cria kit: o caminho da Devolução
cria só o Simples, e a reabilitação é só da peça.

A ENTRADA é a da Devolução, sem caminho próprio (devolution_stock_return.
return_product_to_bling_stock e devolucao_erp.entrada): no Bling e, no ERP, o que a Devolução
lança lá. O z, o espelho com teto no saldo do Bling. O Novo (nunca é z), no código que o ERP já
tem: desde 10/12/2026 (55bb07e6 no main, "a volta ao estoque no código do pedido entra também no
Estoque do DaVinci") a quantidade inteira, uma vez por lançamento aceito pelo Bling; numa base de
antes dele, só no Bling. A observação do movimento é "Manutenção finalizada · pedido N"
(devolution_stock_return._obs), em todo caminho que lança; a Devolução manda procurar esse texto
no extrato (DevolutionOut.estoque_obs).

A ORDEM (retomar sem repetir):
  1. trava a linha (SELECT … FOR UPDATE) e confere: ainda em Manutenção, sem destino, sem entrada
     sendo conferida, sem entrada anterior sem estorno. Já finalizada com a mesma condição: devolve
     o estado gravado e nada mais (2 cliques, 2 abas = 1 finalização, 1 entrada, 1 z);
  2. confere tudo ANTES de gravar (o armazém, os campos do z) e reabilita no ERP;
  3. commit 1, a trava: o destino, "devolver ao estoque", `manutencao_finalizada_em`/`_por` e a
     entrada "conferindo" (o 2º clique, que esperava a trava, acha a linha finalizada; o PATCH e o
     Tentar de novo da Devolução recebem 409 enquanto ela confere);
  4. a entrada e o resultado na linha (o z fica gravado na linha antes do Bling); commit;
  5. a situação do pedido pelo recálculo da Devolução (apply_order_situacao); commit.
Erro no meio: "conferindo" → o worker da Devolução confere (em 10 min vira "sem confirmação");
"falhou" → o Tentar de novo da Devolução (o mesmo destino, o mesmo z). A finalização não repete
reabilitação, entrada nem z. Reembolso: nada (o `custo_manutencao` não muda; nenhum Refund).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import quote
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import structlog
from sqlalchemy import func, select

from app.models import CentroCusto, Devolution, Product
from app.services import devolucao_erp, devolucao_produto_novo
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
NOVO, SALVADO = "Novo", "Salvado"
CONDICOES = (NOVO, SALVADO)
# A condição da janela → a `manutencao_destino` (o "Usado" da Devolução é o "Salvado" daqui).
DESTINO = {NOVO: "Novo", SALVADO: "Usado"}
CONDICAO_DO_DESTINO = {"Novo": NOVO, "Usado": SALVADO, "Sucata": "Sucata"}

SEM_CADASTRO = "Sem cadastro no Estoque"
JA_SALVADO = "Produto já é salvado"
NENHUM_ATIVO = "Nenhum armazém ativo para este produto"
# As ações do Salvado.
CRIAR, VOLTAR, REABILITAR, CRIAR_MESMO = "criar", "voltar", "reabilitar", "criar_mesmo_codigo"

MSG_NAO_ENCONTRADO = "Lançamento não encontrado: atualize a lista."
MSG_FORA = "Este lançamento não está mais em Manutenção: atualize a lista."
MSG_CONFERINDO = (
    "A entrada deste lançamento no estoque ainda está sendo conferida: espere alguns minutos."
)
MSG_CONDICAO = "Escolha a condição: Novo ou Salvado."
MSG_CODIGO = "Escolha um dos armazéns da janela."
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


# --------------------------------------------------------------- Novo


@dataclass(frozen=True)
class Armazem:
    # A tag de envio do armazém (".pi"); "" = o próprio produto, sem tag no código (b030.18).
    armazem: str
    # O código em que a entrada é lançada (registro_do_armazem), como está no Estoque. Nunca vai
    # para a tela.
    registro: str
    # O que a tela mostra ("pi"); o próprio produto: o armazém dele (a Tag de envio do cadastro,
    # M-463) ou None.
    nome: str | None
    origem: bool
    ativo: bool


@dataclass
class PlanoNovo:
    ligado: bool
    numero: str
    motivo: str | None = None
    armazens: list[Armazem] = field(default_factory=list)
    reabilita: bool = False
    # o armazém do código vendido ("pi"), para "fora do armazém de origem (pi)"
    origem_nome: str | None = None
    # excluído (True) ou inativo (False), para o texto do reabilitar
    excluido: bool = True

    def armazem(self, escolha: str | None) -> Armazem | None:
        """A opção escolhida na janela: a tag (".pi" ou "pi"); "" = o próprio produto; None =
        nenhuma."""
        if escolha is None:
            return None
        alvo = nome_do_armazem(_txt(escolha).lower())
        return next((a for a in self.armazens if nome_do_armazem(a.armazem) == alvo), None)

    @property
    def origem(self) -> Armazem | None:
        return next((a for a in self.armazens if a.origem), None)

    @property
    def aviso(self) -> str | None:
        """A frase da janela (e da recusa do POST) com o Novo desligado."""
        if self.ligado or not self.motivo:
            return None
        if self.motivo == NENHUM_ATIVO:
            return f"{NENHUM_ATIVO}: finalize como Salvado."
        return f"{self.motivo.rstrip('.')}: só pode voltar como Salvado."

    def texto(self, escolhido: Armazem | None, qtd: int) -> str | None:
        if not self.ligado or escolhido is None:
            return None
        n = unidades(qtd)
        if self.reabilita:
            como = "que foi excluído" if self.excluido else "que está inativo"
            return f"Reabilita o {self.numero}, {como}, e dá entrada de {n}"
        if not escolhido.nome:
            return f"Volta ao {self.numero} · Entrada de {n}"
        onde = f"Armazém {escolhido.nome} · Entrada de {n}"
        if escolhido.origem:
            return f"{onde}, no armazém de origem"
        if self.origem_nome and self.origem_nome != escolhido.nome:
            return f"{onde}, fora do armazém de origem ({self.origem_nome})"
        return onde


def plano_novo(
    sku: str | None,
    estoque: Mapping[str, pm.NoEstoque] | None,
    tags: Sequence[str],
    gravadas: Mapping[str, str],
) -> PlanoNovo:
    """PURA. Para onde o Novo volta (ver o começo do arquivo). `estoque` = o índice do Estoque
    (pedido_manutencao.indice_do_estoque); None = não deu para ler (desligado, com o motivo)."""
    codigo = _txt(sku)
    numero = sem_tag(codigo, tags)
    if not codigo:
        return PlanoNovo(False, numero, SEM_CADASTRO)
    if e_z(numero):
        return PlanoNovo(False, numero, JA_SALVADO)
    if estoque is None:
        return PlanoNovo(False, numero, pm.SEM_ESTOQUE)
    # O armazém do código vendido ("" = vendido sem tag: o próprio produto; o kit com o acessório
    # sem tag, o das peças com tag; o kit misturado, ".ci+.pi") e o do produto sem tag (a Tag de
    # envio do cadastro, M-463).
    vendido = armazem_do_codigo(codigo, tags) or ""
    proprio = nome_do_armazem(tag_gravada(numero, list(tags), gravadas))
    origem_nome = nome_do_armazem(vendido) or proprio
    chaves = ["", *sorted(tags)]
    if vendido not in chaves:
        chaves.append(vendido)  # o kit misturado: só o próprio registro vendido
    # O registro de cada armazém pelo código vendido (o molde: dg077.ci+a001 → dg077.sp+a001 no
    # .sp), o mesmo número que a lista (pm.no_armazem).
    registros = {a: pm.no_armazem(numero, a, codigo, estoque) for a in chaves}
    armazens = [
        Armazem(
            armazem=a,
            registro=p.sku or registro_do_armazem(numero, a, codigo),
            nome=nome_do_armazem(a) or proprio,
            origem=a == vendido,
            ativo=True,
        )
        for a, p in registros.items()
        if p is not None and p.ativo
    ]
    if armazens:
        return PlanoNovo(True, numero, armazens=armazens, origem_nome=origem_nome)
    # Nenhum armazém ativo. Registro com tag NUNCA é reabilitado; o produto vendido sem tag no
    # código (mala b030.18, eletro), sim: ele é o próprio produto (kit não: só a peça).
    p = registros[""]
    if not vendido and "+" not in numero and p is not None:
        a = Armazem("", p.sku or numero, proprio, True, False)
        return PlanoNovo(
            True,
            numero,
            armazens=[a],
            reabilita=True,
            origem_nome=origem_nome,
            excluido=p.excluido,
        )
    if any(r is not None for r in registros.values()):
        return PlanoNovo(False, numero, NENHUM_ATIVO)
    return PlanoNovo(False, numero, SEM_CADASTRO)


# --------------------------------------------------------------- Salvado


@dataclass
class PlanoSalvado:
    acao: str
    codigo: str  # o z previsto (criar) ou o próprio z
    z_proprio: str | None = None
    reabilitar: str | None = None  # o código a reabilitar no ERP (o próprio z excluído/inativo)
    excluido: bool = True

    def texto(self, qtd: int) -> str:
        n = unidades(qtd)
        if self.acao == CRIAR:
            return (
                f"Cria o {self.codigo} · Produto com a mesma Descrição, Condição Salvado, "
                f"sem kits. Entrada de {n}"
            )
        if self.acao == REABILITAR:
            como = "que foi excluído" if self.excluido else "que está inativo"
            return f"Reabilita o {self.codigo}, {como}, e dá entrada de {n}"
        if self.acao == CRIAR_MESMO:
            return (
                f"Cria o cadastro do {self.codigo} com o próprio código · Condição Salvado, "
                f"sem kits. Entrada de {n}"
            )
        return f"Volta ao {self.codigo}, sem código novo · Entrada de {n}"


async def plano_salvado(
    session: AsyncSession,
    sku: str | None,
    estoque: Mapping[str, pm.NoEstoque] | None,
    tags: Sequence[str],
) -> PlanoSalvado:
    """Para onde o Salvado volta. Já é z: o próprio (ativo no Estoque: voltar; excluído ou inativo:
    reabilitar; sem cadastro: criar com o mesmo código). Senão: o próximo z (previsto; o número só
    é dado ao gravar). Sem a leitura do Estoque, o z que está em `products` conta como ativo."""
    numero, _tag = numero_e_tag(sku, tags)
    if e_z(numero):
        p = estoque.get(numero.lower()) if estoque is not None else None
        if p is not None and p.ativo:
            return PlanoSalvado(VOLTAR, p.sku or numero, z_proprio=p.sku or numero)
        if p is not None:
            z = p.sku or numero
            return PlanoSalvado(REABILITAR, z, z_proprio=z, reabilitar=z, excluido=p.excluido)
        if estoque is None and await dsr._local_bling_product_id(session, numero):
            return PlanoSalvado(VOLTAR, numero, z_proprio=numero)
        return PlanoSalvado(CRIAR_MESMO, numero, z_proprio=numero)
    previsto = f"z{await dsr.proximo_codigo(session):04d}"
    return PlanoSalvado(CRIAR, previsto)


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


async def ficha_do_salvado(
    session: AsyncSession,
    row: Devolution,
    plano: PlanoSalvado,
    respostas: Mapping[str, Any],
    custo: float | None,
) -> tuple[devolucao_produto_novo.Ficha, dict[str, Any]]:
    """Os 11 campos do z (só leitura, nada é reservado) e as respostas que vão para a linha
    (`estoque_novo_campos`): por baixo das da pessoa, o Custo da coluna e, sem centro no cadastro,
    o centro pelo começo do código."""
    padrao: dict[str, Any] = {}
    if custo:
        padrao["custo"] = custo
    juntas = {**padrao, **respostas}

    async def _montar(r: dict[str, Any]) -> devolucao_produto_novo.Ficha:
        try:
            return await devolucao_produto_novo.montar(
                session,
                _txt(row.sku),
                True,
                custo_linha=row.custo_produto,
                respostas=r or None,
                codigo=plano.z_proprio,
                produtos_linha=row.produtos,
            )
        except devolucao_produto_novo.RespostaInvalidaError as e:
            raise RecusaError(422, e.code, e.message, campo=_campo_da_janela(e.campo)) from None

    ficha = await _montar(juntas)
    if (
        "centro_custo_id" not in juntas
        and "Centro de custo" in ficha.faltam
        and (centro := await _centro_pelo_codigo(session, row.sku))
    ):
        juntas["centro_custo_id"] = centro
        ficha = await _montar(juntas)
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


async def _z_ja_existe(session: AsyncSession, z: str) -> bool:
    """O z já existe no DaVinci (products) ou no Bling? (como o "Criar novo" confere antes de pedir
    os campos: existindo, a entrada só lança nele.) O Bling sem responder: não se sabe, e os campos
    são conferidos."""
    if await dsr._local_bling_product_id(session, z):
        return True
    try:
        async with dsr.cliente_bling_a_parte() as client:
            return client is not None and await dsr._id_no_bling(client, z) is not None
    except Exception as exc:  # noqa: BLE001
        logger.warning("manutencao_finalizar.z_sem_bling", sku=z, error=str(exc))
        return False


# --------------------------------------------------------------- o ERP (reabilitar)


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


# --------------------------------------------------------------- o estado da linha


def pode_finalizar(d: Devolution) -> bool:
    """Ainda com o técnico (Manutenção sem destino), não finalizada, sem entrada sendo conferida
    nem pendência de entrada anterior (o que o POST recusaria)."""
    return (
        _txt(d.condicao_produto) == pm.CONDICAO_MANUTENCAO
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

    fechado = _fechado_em(d, _conta_lanc(d))
    if fechado is None:
        return None
    return dia(d.manutencao_finalizada_em or fechado)


def codigo_lancado(d: Devolution) -> str | None:
    """O código em que a peça entrou (ou vai entrar): o do movimento; sem ele, o destino."""
    if d.estoque_mov_bling_id is not None and d.estoque_mov_revertido_at is None:
        return _txt(d.estoque_mov_sku) or None
    return _txt(d.estoque_destino_sku) or _txt(d.estoque_conferir_sku) or None


def lancado_e_armazem(
    d: Devolution, tags: Sequence[str], gravadas: Mapping[str, str]
) -> tuple[str | None, str | None]:
    """O que a tela mostra do código em que a peça entrou (ou vai entrar): o código sem a tag e, à
    parte, o armazém ("dg010", "pi"); o z do Salvado, ("z0400", None)."""
    lancado = codigo_lancado(d) or _txt(d.sku)
    if not lancado:
        return None, None
    numero = sem_tag(lancado, tags)
    if _txt(d.manutencao_destino) != "Novo":
        return numero, None
    return numero, nome_do_armazem(armazem_de(lancado, tags, gravadas))


def resumo(
    d: Devolution, tags: Sequence[str], gravadas: Mapping[str, str], *, criado: bool
) -> str | None:
    """A dica da coluna Finalizado, com o código sem a tag e o armazém à parte: "Resolvido em
    09/12/2026. dg010 voltou Novo ao armazém pi" /
    "Resolvido em 09/12/2026. z0391 voltou Salvado (cadastro criado)". Finalizada aqui com a
    entrada pendente: o que falta. Com o técnico: None."""
    data = dia_finalizado(d)
    if data is None:
        if d.manutencao_finalizada_em is None:
            return None
        quando = _br(dia(d.manutencao_finalizada_em))
        st = dsr.status_estoque(d)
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
    finalizado. Uma consulta para a lista."""
    out: set[UUID] = set()
    proprios: dict[str, list[Devolution]] = {}
    for d in linhas:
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
    """As outras peças do mesmo pedido, já lançadas na Devolução: [{codigo, condicao}], o código
    sem a tag ("a001 Novo"; o armazém só aparece onde é a entrada)."""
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
            "condicao": _txt(o.condicao_produto) or None,
        }
        for o in outras
    ]


def _nome_do_cadastro(row: Devolution, ctx: Contexto, plano: PlanoNovo) -> str | None:
    """O nome do cadastro que recebe (o armazém de origem do Novo, ou o próprio código); sem
    cadastro, o do lançamento."""
    if ctx.estoque is not None:
        for c in (
            plano.origem.registro if plano.origem else None,
            _txt(row.sku),
            plano.numero,
        ):
            p = ctx.estoque.get(_txt(c).lower()) if c else None
            if p is not None and p.nome:
                return p.nome
    return _txt(row.produtos) or _txt(row.sku) or None


def _finalizado_dict(d: Devolution, ctx: Contexto, *, criado: bool) -> dict[str, Any] | None:
    if d.manutencao_finalizada_em is None and not _txt(d.manutencao_destino):
        return None
    destino = _txt(d.manutencao_destino)
    codigo, armazem = lancado_e_armazem(d, ctx.tags, ctx.gravadas)
    return {
        "em": dia_finalizado(d) or dia(d.manutencao_finalizada_em),
        "condicao": CONDICAO_DO_DESTINO.get(destino, destino or None),
        "codigo": codigo,
        "armazem": armazem,
        "resumo": resumo(d, ctx.tags, ctx.gravadas, criado=criado),
        "estoque_status": dsr.status_estoque(d),
    }


async def previa(session: AsyncSession, row: Devolution) -> dict[str, Any]:
    """O que a janela mostra (GET …/finalizar). Só leitura: nada é reservado nem gravado."""
    if _txt(row.condicao_produto) != pm.CONDICAO_MANUTENCAO:
        raise RecusaError(409, "fora_da_manutencao", MSG_FORA)
    ctx = await contexto(session)
    qtd = quantidade(row)
    novo = plano_novo(row.sku, ctx.estoque, ctx.tags, ctx.gravadas)
    origem = novo.origem or (novo.armazens[0] if len(novo.armazens) == 1 else None)
    salvado = await plano_salvado(session, row.sku, ctx.estoque, ctx.tags)
    faltam: list[dict[str, Any]] = []
    erro_salvado = None
    precisa_ficha = salvado.acao in (CRIAR, CRIAR_MESMO) or not await dsr._local_bling_product_id(
        session, salvado.codigo
    )
    if precisa_ficha and pode_finalizar(row):
        ficha, _r = await ficha_do_salvado(
            session, row, salvado, {}, custo_da_coluna(row.sku, ctx.estoque, ctx.tags)
        )
        if ficha.erp_fora:
            erro_salvado = devolucao_produto_novo.MSG_ERP_FORA
        else:
            faltam = await perguntas(session, ficha)
    criado = bool(await criados_aqui(session, [row]))
    return {
        "id": str(row.id),
        # O "Pedido N" da janela (contrato): o número do marketplace (o da coluna Pedido
        # marketplace); sem ele, o do sistema.
        "pedido": _txt(row.pedido_marketplace) or _txt(row.pedido_bling) or None,
        "pedido_marketplace": _txt(row.pedido_marketplace) or None,
        "pedido_bling": _txt(row.pedido_bling) or None,
        "produto": _nome_do_cadastro(row, ctx, novo),
        "codigo": novo.numero or None,  # sem a tag de envio
        "quantidade": qtd,
        "valor": row.custo_manutencao,
        "valor_vazio_aviso": row.custo_manutencao is None,
        "outras_pecas": await outras_pecas(session, row, ctx),
        "novo": {
            "ligado": novo.ligado,
            "motivo": novo.motivo,
            "aviso": novo.aviso,
            # O armazém à parte do código: a tag (".pi"; "" = o próprio produto, sem tag no
            # código) é a escolha que o POST manda; `nome` ("pi") é o que a tela mostra. O código
            # com a tag em que a entrada é lançada não sai daqui (registro_do_armazem).
            "armazens": [
                {
                    "armazem": a.armazem,
                    "nome": a.nome,
                    "origem": a.origem,
                    "ativo": a.ativo,
                    "texto": novo.texto(a, qtd),
                }
                for a in novo.armazens
            ],
            "escolha_unica": len(novo.armazens) <= 1,
            "reabilita": novo.reabilita,
            "texto": novo.texto(origem, qtd),
        },
        "salvado": {
            "acao": salvado.acao,
            "codigo": salvado.codigo,
            "texto": salvado.texto(qtd),
            "faltam": faltam,
            "erro": erro_salvado,
        },
        "estoque_lido": ctx.estoque is not None,
        "estoque_status": dsr.status_estoque(row),
        "pode_finalizar": pode_finalizar(row),
        "finalizado": _finalizado_dict(row, ctx, criado=criado),
    }


# --------------------------------------------------------------- finalizar


def _pendencias(rows: Sequence[Devolution], row: Devolution, tags: Sequence[str]) -> list[str]:
    """As OUTRAS peças do pedido que seguram a situação fora do Resolvido (o recálculo da
    Devolução, devolution_stock_return._order_situacao_target, com as mesmas linhas: sem as
    neutras, sem as do backfill e, com esta finalizada, sem o Extraviado, que não segura o
    Resolvido; Prévia 130 item 2c)."""
    out = []
    for r in dsr.linhas_da_situacao(list(rows)):
        if r.id == row.id:
            continue
        c = _txt(r.condicao_produto)
        res = dsr._resolution_of(r)
        if res == "resolvido":
            continue
        sku = sem_tag(r.sku, tags) or "peça sem código"
        if res == "manutencao":
            porque = "em Manutenção"
        elif res == "perdimento":
            porque = "Sucata"
        elif dsr.status_estoque(r) in dsr.ESTOQUE_PENDENTES:
            porque = "entrada no estoque pendente"
        else:
            porque = "sem condição" if not c else c
        out.append(f"{sku} ({porque})")
    return out


def _sem_tag_no_erro(erro: str, row: Devolution, tags: Sequence[str]) -> str:
    """O erro da entrada (o da Devolução, que cita o registro em que ela foi lançada: "SKU dg010.pi
    não encontrado no Bling") como a tela escreve: o código sem a tag e o armazém à parte ("SKU
    dg010 (armazém pi) não encontrado no Bling"). O texto original fica na linha e no log."""
    registros = {
        _txt(c)
        for c in (row.estoque_destino_sku, row.estoque_conferir_sku, row.estoque_mov_sku)
        if _txt(c) and sem_tag(c, tags).lower() != _txt(c).lower()
    }
    for registro in sorted(registros, key=len, reverse=True):
        armazem = nome_do_armazem(armazem_do_codigo(registro, tags))
        tela = sem_tag(registro, tags) + (f" (armazém {armazem})" if armazem else "")
        erro = re.sub(
            rf"(?<![\w.+]){re.escape(registro)}(?![\w+]|\.\w)",
            lambda _m, t=tela: t,
            erro,
            flags=re.IGNORECASE,
        )
    return erro


async def _situacao_e_mensagem(
    session: AsyncSession, row: Devolution, tags: Sequence[str]
) -> tuple[str | None, str]:
    st = dsr.status_estoque(row)
    pedido = _txt(row.pedido_bling)
    rows: list[Devolution] = (
        list(
            (
                await session.scalars(
                    select(Devolution)
                    .where(Devolution.pedido_bling == pedido)
                    .execution_options(populate_existing=True)
                )
            ).all()
        )
        if pedido
        else [row]
    )
    alvo = dsr._order_situacao_target(rows)
    situacao = _SITUACAO_NOME.get(alvo) if alvo is not None else None
    if st == dsr.ESTOQUE_CONFERINDO:
        return situacao, (
            "Finalizado. A entrada no estoque está sendo conferida (até 10 min); a situação do "
            "pedido muda depois."
        )
    if st in dsr.ESTOQUE_PENDENTES:
        erro = _sem_tag_no_erro(_txt(row.estoque_erro), row, tags)
        erro = erro or "O estoque não confirmou a entrada."
        if not erro.endswith((".", "!", "?")):
            erro += "."
        return situacao, (
            f"Finalizado, mas a entrada no estoque não entrou: {erro} Use Tentar de novo na "
            "Devolução."
        )
    if alvo == dsr.SITUACAO_RESOLVIDO:
        return situacao, "Finalizado: a situação do pedido passa para Resolvido."
    pendentes = _pendencias(rows, row, tags)
    if pendentes:
        return situacao, (
            "Finalizado. A situação do pedido não passa para Resolvido: ainda pendente "
            f"{', '.join(pendentes)}."
        )
    return situacao, "Finalizado. A situação do pedido não muda."


async def _estado(session: AsyncSession, row: Devolution, ctx: Contexto | None) -> dict[str, Any]:
    """A resposta do POST: o que está gravado na linha."""
    tags = ctx.tags if ctx is not None else await tags_de_envio(session)
    gravadas = ctx.gravadas if ctx is not None else await tags_gravadas(session)
    criado = bool(await criados_aqui(session, [row]))
    situacao, mensagem = await _situacao_e_mensagem(session, row, tags)
    destino = _txt(row.manutencao_destino)
    codigo, armazem = lancado_e_armazem(row, tags, gravadas)
    return {
        "id": str(row.id),
        "finalizado": dia_finalizado(row),
        "condicao": CONDICAO_DO_DESTINO.get(destino, destino or None),
        # O código sem a tag e o armazém à parte (o do Novo; o z do Salvado não tem).
        "codigo": codigo,
        "armazem": armazem,
        "estoque_status": dsr.status_estoque(row),
        "resumo": resumo(row, tags, gravadas, criado=criado),
        "situacao": situacao,
        "mensagem": mensagem,
    }


async def finalizar(
    session: AsyncSession,
    lancamento_id: UUID,
    user: User,
    *,
    condicao: str | None,
    armazem: str | None,
    campos: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """POST …/finalizar (ver a ordem no começo do arquivo). Recusa = nada gravado."""
    row = (
        await session.execute(
            select(Devolution).where(Devolution.id == lancamento_id).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise RecusaError(404, "lancamento_nao_encontrado", MSG_NAO_ENCONTRADO)
    if _txt(row.condicao_produto) != pm.CONDICAO_MANUTENCAO:
        raise RecusaError(409, "fora_da_manutencao", MSG_FORA)
    cond = _txt(condicao).capitalize()
    if cond not in CONDICOES:
        raise RecusaError(422, "condicao_invalida", MSG_CONDICAO)
    destino_gravado = _txt(row.manutencao_destino)
    if row.manutencao_finalizada_em is not None or destino_gravado:
        if row.manutencao_finalizada_em is not None and destino_gravado == DESTINO[cond]:
            # O mesmo POST de novo (2º clique, outra aba, a tela que reenviou): o estado gravado,
            # sem nada novo.
            return await _estado(session, row, None)
        como = CONDICAO_DO_DESTINO.get(destino_gravado, destino_gravado) or "outra condição"
        onde = "aqui" if row.manutencao_finalizada_em is not None else "na Devolução"
        raise RecusaError(
            409,
            "ja_finalizado",
            f"Este lançamento já foi finalizado {onde} como {como}: atualize a lista.",
        )
    st = dsr.status_estoque(row)
    if st == dsr.ESTOQUE_CONFERINDO:
        raise RecusaError(409, "estoque_conferindo", MSG_CONFERINDO)
    if dsr.estorno_pendente(row) or st == dsr.ESTOQUE_SEM_CONFIRMACAO:
        anterior = _txt(row.estoque_mov_sku) or _txt(row.estoque_destino_sku) or _txt(row.sku)
        # A tela mostra o código sem a tag.
        anterior = sem_tag(anterior, await tags_de_envio(session))
        raise RecusaError(
            409,
            "entrada_anterior",
            f"Este lançamento tem uma entrada anterior no estoque ({anterior}) que não foi "
            "estornada ou confirmada: resolva na Devolução antes de finalizar.",
        )

    ctx = await contexto(session)
    if ctx.estoque is None:
        # Sem a leitura do Estoque não se sabe se o Novo era possível (nem o armazém, nem o
        # excluído a reabilitar), nem o Custo da coluna para o z: nenhuma das duas condições
        # grava (a janela mostra o erro temporário e o Tentar de novo).
        raise RecusaError(503, "estoque_fora", MSG_ESTOQUE_FORA)
    qtd = quantidade(row)
    reabilitar: str | None = None
    if cond == NOVO:
        plano = plano_novo(row.sku, ctx.estoque, ctx.tags, ctx.gravadas)
        if not plano.ligado:
            raise RecusaError(422, "novo_indisponivel", plano.aviso or MSG_CODIGO)
        escolhido = plano.armazem(armazem)
        if escolhido is None:
            raise RecusaError(422, "codigo_invalido", MSG_CODIGO)
        if not escolhido.ativo:
            # Só o produto sem tag no código (plano_novo): registro com tag nunca é reabilitado.
            reabilitar = escolhido.registro
        mudancas: dict[str, Any] = {
            "manutencao_destino": DESTINO[NOVO],
            # O código em que a entrada é lançada (registro_do_armazem), escolhido pelo armazém.
            "estoque_destino_sku": escolhido.registro,
            "estoque_nova_tag": None,
            "estoque_suffix": None,
            "estoque_novo_campos": None,
        }
    else:
        respostas = respostas_da_janela(campos)
        plano_s = await plano_salvado(session, row.sku, ctx.estoque, ctx.tags)
        precisa_ficha = plano_s.z_proprio is None or not await _z_ja_existe(
            session, plano_s.z_proprio
        )
        ficha, juntas = await ficha_do_salvado(
            session,
            row,
            plano_s,
            respostas,
            custo_da_coluna(row.sku, ctx.estoque, ctx.tags),
        )
        if precisa_ficha:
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
        reabilitar = plano_s.reabilitar
        mudancas = {
            "manutencao_destino": DESTINO[SALVADO],
            # O próprio z: `codigo_criado` faz a entrada usar ESSE código (e criá-lo com ele, se
            # faltar); senão o próximo z, reservado na entrada (devolution_stock_return).
            "estoque_destino_sku": plano_s.z_proprio,
            "estoque_nova_tag": dsr.NOVA_TAG_SEM,
            "estoque_suffix": None,
            "estoque_novo_campos": juntas or None,
        }
    if reabilitar:
        await reabilitar_no_erp(reabilitar)

    # Commit 1: a trava "1 finalização". Daqui em diante, nenhuma recusa.
    agora = datetime.now(UTC)
    for chave, valor in mudancas.items():
        setattr(row, chave, valor)
    if row.estoque_mov_revertido_at is not None:
        # A entrada antiga já foi estornada: o registro dela não vale mais (sem isso, o próprio z
        # dessa entrada viraria "outro código" na criação).
        row.estoque_mov_sku = row.estoque_mov_bling_id = row.estoque_mov_action = None
        row.estoque_mov_qty = row.estoque_mov_revertido_at = row.estoque_mov_ref = None
    row.devolver_estoque = True
    row.manutencao = True
    row.data_devolvido_estoque = agora
    row.manutencao_finalizada_em = agora
    row.manutencao_finalizada_por = user.id
    row.estoque_status = dsr.ESTOQUE_CONFERINDO
    row.estoque_erro = None
    row.estoque_conferir_bling_id = None
    row.estoque_conferir_sku = None
    row.estoque_conferir_action = None
    row.estoque_tentativa_at = agora
    row.estoque_auto_tentativas = 0
    await session.commit()
    await session.refresh(row)
    logger.info(
        "manutencao_finalizar.travada",
        id=str(row.id),
        pedido_bling=row.pedido_bling,
        condicao=cond,
        qtd=qtd,
        destino=row.estoque_destino_sku,
        reabilitou=reabilitar,
    )

    # A entrada, pelo caminho da Devolução (o z fica gravado na linha antes do Bling).
    inicio = datetime.now(UTC)
    sr = await dsr.return_product_to_bling_stock(session, row)
    dsr.registrar_resultado_estoque(row, sr, inicio=inicio)
    await session.commit()
    await session.refresh(row)
    logger.info(
        "manutencao_finalizar.entrada",
        id=str(row.id),
        status=row.estoque_status,
        sku=row.estoque_mov_sku,
        acao=(sr or {}).get("action"),
    )

    # A situação do pedido: o recálculo da Devolução.
    if _txt(row.pedido_bling):
        await dsr.apply_order_situacao(session, row.pedido_bling, actor_id=user.id)
        await session.commit()
        await session.refresh(row)
    return await _estado(session, row, ctx)
