"""Os 11 campos obrigatórios do código z que a Devolução cria (M-596, 07/12/2026).

Pedido M-596 do dono (Prévia 110 aprovada): "Criar novo" só cria o produto com os campos
obrigatórios preenchidos, tirados do produto ORIGINAL (o que voltou):

    Nome                o do original; " SALVADO" no fim se voltou Usado (o "AVULSO" sai)
    Cor                 a do original (no campo, pela chave sku_base)
    Formato             Simples
    Código              o próximo z
    Centro de custo     o do original, escolhido ou herdado (linha da Tabela de Preços/categoria)
    Categoria           a do original no ERP (pelo id); sem o ERP, a do espelho do Bling
    Categoria de venda  a "salvado" do centro se voltou Usado; senão a "avulso"
    Condição            Salvado se a Categoria de venda é a salvado; senão Novo (substitui a regra
                        antiga "original já salvado")
    Custo               o da linha da devolução; sem ele, o do produto (`_resolve_cost`); > 0
    NCM                 o do produto (produto_regras.ncm); vazio, o NCM fiscal do ERP
    DUIMP padrão        a do produto; vazia, a herdada (o cinza do cadastro)

O que o original não tem a pessoa responde na janela (`RESPOSTAS`, guardadas na linha em
`devolutions.estoque_novo_campos`, alembic 0590). Faltou algum: NADA é criado (`Ficha.faltam`,
`aviso`). A ficha é só leitura (`montar`); `gravar` escreve o cadastro do DaVinci numa transação
que quem chama abre junto com a reserva do código (services/devolution_stock_return).

07/12/2026 (M-596, revisão): a Categoria só vale se o ERP (Produtos 2) a tem e aceita (ativa, com as
de cima): a que vem pelo nome (a escolhida na janela, de Cadastros › Produtos, ou a do espelho do
Bling) ganha o id do ERP pela regra dele (categories.by_name); a que ele não tem, a inativa ou a de
nome repetido fica faltando, com o porquê. A janela só oferece as que o ERP tem. Com o ERP fora do
ar (ou de antes da rota da lista), segue como antes: pelo nome, e a recusa volta como aviso.

07/12/2026 (M-596, acabamento): (1) o Nome respondido para quem voltou Usado também ganha o
" SALVADO" (`nome_do_novo`), e sem o nome do original vale o texto "produtos" da linha da
devolução (`produtos_linha`, como antes da M-596) antes de perguntar; (2) a Categoria escolhida
de outro centro que o da ficha é recusada (`RespostaInvalidaError` "categoria_de_outro_centro"), e a
do original, com o centro trocado pela pessoa, fica faltando (vira pergunta);
(3) o ERP fora do ar ao ler o original (`Ficha.erp_fora`) não vira "Falta preencher: NCM" nem
troca a fonte da Categoria: quem chama responde o erro temporário (`MSG_ERP_FORA`) e nada é
criado; (4) o centro sem a Categoria de venda "salvado"/"avulso" ativa faz o Centro de custo
virar pergunta (`Ficha.perguntas`).

07/12/2026 (M-596, revisão): faltando a Categoria e sem nenhuma Categoria que o ERP aceite no
centro da ficha (o menu da janela ficaria vazio), o Centro de custo também vira pergunta, com o
porquê (`Ficha.centro_sem_categoria`, `texto_centro_sem_categoria`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from uuid import UUID

import structlog
from sqlalchemy import Text, cast, func, select
from sqlalchemy.dialects.postgresql import insert

from app.models import (
    CentroCusto,
    Product,
    ProductCategory,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    Segment,
)
from app.models.produto_cadastro import CHAVE_CATEGORIA, CHAVE_COR
from app.services import (
    categorias_venda,
    devolucao_erp,
    importacao_estoque,
    produto_condicao,
    produto_ncm,
    produto_origem_fiscal,
    produto_tag_envio,
)
from app.services import produto_regras as pregras
from app.services.sku_tag_envio import tags_de_envio

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger()

# Os 11 campos, na ordem da janela.
CAMPOS = (
    "Nome",
    "Cor",
    "Formato",
    "Código",
    "Centro de custo",
    "Categoria",
    "Categoria de venda",
    "Condição",
    "Custo",
    "NCM",
    "DUIMP padrão",
)
# O que a pessoa pode responder (a chave em `campos` da confirmação) → o campo.
RESPOSTAS = {
    "nome": "Nome",
    "cor_id": "Cor",
    "centro_custo_id": "Centro de custo",
    "categoria_id": "Categoria",
    "custo": "Custo",
    "ncm": "NCM",
    "duimp_padrao": "DUIMP padrão",
}
_RESPOSTA_DO_CAMPO = {campo: chave for chave, campo in RESPOSTAS.items()}
FORMATO = "Simples"
NOME_MAX = 120  # o limite do ERP (devolucao_erp._NOME_MAX)
DUIMP_MAX = 75
# A Categoria de venda do código novo, pelo que voltou (nome ou slug da filha do centro).
CV_SALVADO, CV_AVULSO = "salvado", "avulso"
_IDS = ("cor_id", "centro_custo_id", "categoria_id")
# 07/12/2026 (M-596, acabamento): o ERP não respondeu ao ler o original (Categoria e NCM vêm dele):
# nada é criado e a pessoa tenta de novo (o worker conta como tentativa adiada).
MSG_ERP_FORA = "ERP fora do ar, tente de novo em instantes."
ERRO_ERP_FORA = "erp_fora_do_ar"
_MSG_DUIMP = {
    "duimp_padrao_sem_barra": 'A DUIMP padrão não pode ter "|" (ele separa as linhas da etiqueta).',
    "duimp_padrao_muito_longo": "A DUIMP padrão cabe em até 75 letras (é o que cabe na etiqueta).",
    "duimp_padrao_caractere_invalido": (
        "A DUIMP padrão tem um caractere que a etiqueta não imprime (emoji ou símbolo)."
    ),
}


class RespostaInvalidaError(ValueError):
    """Uma resposta da janela que não serve (nada é gravado nem criado)."""

    def __init__(self, code: str, message: str, campo: str | None = None):
        super().__init__(message)
        self.code, self.message, self.campo = code, message, campo

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "campo": self.campo}


def _custo(v: Any) -> float:
    """100 / 100.5 / "100,00" / "1.234,56" → float > 0."""
    if isinstance(v, bool):
        raise ValueError(v)
    if isinstance(v, int | float):
        n = float(v)
    else:
        texto = str(v).strip().replace("R$", "").replace(" ", "")
        if "," in texto:
            texto = texto.replace(".", "").replace(",", ".")
        n = float(texto)
    if not n > 0 or n != n or n == float("inf"):
        raise ValueError(v)
    return round(n, 4)


def limpar_respostas(bruto: Any) -> dict[str, Any]:
    """As respostas da janela, limpas (o formato; se o id existe, `montar` confere). Vazio (None,
    "") = não respondeu: vale o do original. Chave desconhecida é ignorada. Resposta que não serve:
    `RespostaInvalidaError` (code, message, campo)."""
    if bruto is None:
        return {}
    if not isinstance(bruto, dict):
        raise RespostaInvalidaError("campos_invalidos", "Os campos do código novo vieram errados.")
    out: dict[str, Any] = {}
    for chave, campo in RESPOSTAS.items():
        v = bruto.get(chave)
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        if chave == "nome":
            nome = " ".join(str(v).split())
            if len(nome) > NOME_MAX:
                raise RespostaInvalidaError(
                    "nome_muito_longo", f"O nome cabe em até {NOME_MAX} letras.", campo
                )
            out[chave] = nome
        elif chave in _IDS:
            achado = pregras.uuid_ou_none(v)
            if achado is None:
                raise RespostaInvalidaError("id_invalido", f"Escolha {campo} na lista.", campo)
            out[chave] = str(achado)
        elif chave == "custo":
            try:
                out[chave] = _custo(v)
            except (TypeError, ValueError):
                raise RespostaInvalidaError(
                    "custo_invalido", "O custo tem de ser um valor maior que zero.", campo
                ) from None
        elif chave == "ncm":
            try:
                out[chave] = produto_ncm.limpar(str(v))
            except produto_ncm.NcmInvalidoError:
                raise RespostaInvalidaError(
                    "ncm_invalido",
                    "NCM inválido: use os 8 números, com ou sem pontos (ex.: 8517.13.00).",
                    campo,
                ) from None
        else:  # duimp_padrao
            from app.schemas.segments import _limpar_duimp_padrao

            try:
                out[chave] = _limpar_duimp_padrao(v)
            except ValueError as e:
                code = str(e)
                raise RespostaInvalidaError(
                    code, _MSG_DUIMP.get(code, "DUIMP padrão inválida."), campo
                ) from None
    return out


def _duimp_ou_none(v: Any) -> str | None:
    """A DUIMP que já está no cadastro, limpa; a que não serve (longa demais) conta como vazia."""
    from app.schemas.segments import _limpar_duimp_padrao

    try:
        return _limpar_duimp_padrao(v)
    except ValueError:
        return None


@dataclass
class Ficha:
    """Os 11 campos do código novo, como vão ser gravados. `faltam` = os que ninguém tem (na
    ordem de `CAMPOS`): com algum, nada é criado."""

    original: str
    usado: bool
    codigo: str | None
    nome: str | None = None
    cor_id: UUID | None = None
    cor: str | None = None
    centro_id: UUID | None = None
    centro: str | None = None
    categoria: str | None = None
    # A categoria no ERP (o id, quando ela veio de lá) e o cadastro de mesmo nome no DaVinci.
    categoria_erp_id: str | None = None
    categoria_cadastro_id: UUID | None = None
    categoria_venda_id: UUID | None = None
    categoria_venda: str | None = None
    condicao_id: UUID | None = None
    condicao: str = "Novo"
    custo: float | None = None
    ncm: str | None = None
    duimp: str | None = None
    tag_envio: str | None = None
    motivo: str = ""
    # M-596 (revisão): por que a Categoria do original (ou a escolhida) não serve no ERP.
    categoria_aviso: str | None = None
    respondidos: frozenset[str] = frozenset()
    faltam: list[str] = field(default_factory=list)
    # 07/12/2026 (M-596, acabamento): o ERP não respondeu ao ler o original: a Categoria e o NCM
    # dele não se sabem. Quem chama não cria nada e responde MSG_ERP_FORA (erro temporário).
    erp_fora: bool = False
    # 07/12/2026 (M-596, revisão): a Categoria falta e o centro da ficha não tem nenhuma Categoria
    # que o ERP aceite (o menu da janela ficaria vazio): quem resolve é outro Centro de custo.
    centro_sem_categoria: bool = False

    @property
    def perguntas(self) -> list[str]:
        """07/12/2026 (M-596, acabamento): os campos que a pessoa responde na janela para criar:
        os que faltam e têm resposta; a Categoria de venda não é perguntada, mas sai do centro, e
        faltando ela (o centro não tem a "salvado"/"avulso" ativa) quem vira pergunta é o Centro
        de custo. Na ordem de CAMPOS.

        07/12/2026 (M-596, revisão): o Centro de custo também quando falta a Categoria e o centro
        não tem nenhuma que o ERP aceite (`centro_sem_categoria`): sem isso o menu de Categoria
        ficava vazio, o centro não era perguntado e o confirmar ficava desligado para sempre."""
        alvo = set(self.faltam)
        if "Categoria de venda" in alvo or ("Categoria" in alvo and self.centro_sem_categoria):
            alvo.add("Centro de custo")
        return [c for c in CAMPOS if c in alvo and c in _RESPOSTA_DO_CAMPO]

    @property
    def categoria_erp(self) -> dict[str, Any] | None:
        """A Categoria para o ERP (devolucao_erp.entrada): o id, se veio de lá, e o nome."""
        if not self.categoria:
            return None
        return {"id": self.categoria_erp_id, "nome": self.categoria}

    def aviso(self) -> str:
        porque = (
            f" {self.categoria_aviso}"
            if self.categoria_aviso and "Categoria" in self.faltam
            else ""
        )
        if "Categoria de venda" in self.faltam and self.centro:
            # 07/12/2026 (M-596, acabamento): quem resolve é outro Centro de custo.
            alvo = CV_SALVADO if self.usado else CV_AVULSO
            porque += (
                f' O centro de custo {self.centro} não tem a categoria de venda "{alvo}" ativa: '
                "escolha outro centro."
            )
        if "Categoria" in self.faltam and self.centro_sem_categoria and self.centro:
            # 07/12/2026 (M-596, revisão): nenhuma Categoria do centro serve: outro centro.
            porque += f" {texto_centro_sem_categoria(self.centro)}"
        return f"Falta preencher: {', '.join(self.faltam)}.{porque} Nada foi criado."

    def erro(self) -> dict[str, Any]:
        """O detail do 422 de quem confirmou com campo faltando."""
        return {"code": "falta_preencher", "message": self.aviso(), "faltam": list(self.faltam)}

    def campos(self) -> list[dict[str, Any]]:
        """Os 11, na ordem da janela: {campo, resposta (a chave em `campos` da confirmação; None =
        a pessoa não muda), valor, id, falta, pergunta (M-596, acabamento: a janela pergunta;
        `perguntas`)}."""
        perguntas = set(self.perguntas)

        def _id(v: UUID | None) -> str | None:
            return str(v) if v is not None else None

        valores: dict[str, tuple[Any, str | None]] = {
            "Nome": (self.nome, None),
            "Cor": (self.cor, _id(self.cor_id)),
            "Formato": (FORMATO, None),
            "Código": (self.codigo, None),
            "Centro de custo": (self.centro, _id(self.centro_id)),
            "Categoria": (self.categoria, _id(self.categoria_cadastro_id)),
            "Categoria de venda": (self.categoria_venda, _id(self.categoria_venda_id)),
            "Condição": (self.condicao, _id(self.condicao_id)),
            "Custo": (self.custo, None),
            "NCM": (self.ncm, None),
            "DUIMP padrão": (self.duimp, None),
        }
        return [
            {
                "campo": campo,
                "resposta": _RESPOSTA_DO_CAMPO.get(campo),
                "valor": valores[campo][0],
                "id": valores[campo][1],
                "falta": campo in self.faltam,
                "pergunta": campo in perguntas,
            }
            for campo in CAMPOS
        ]


def nome_do_novo(nome: str | None, usado: bool) -> str | None:
    """O nome do original sem o "AVULSO" (M-462) e com " SALVADO" no fim se voltou Usado."""
    limpo = re.sub(r"\s+AVULSO\b", "", nome or "", flags=re.IGNORECASE).strip()
    limpo = " ".join(limpo.split())
    if not limpo:
        return None
    if usado and not limpo.upper().endswith("SALVADO"):
        limpo = f"{limpo} SALVADO"
    return limpo[:NOME_MAX].strip()


async def _local(session: AsyncSession, sku: str) -> tuple[str | None, str | None]:
    """(nome, categoria do espelho do Bling) do produto em `products` (o ativo primeiro)."""
    linha = (
        await session.execute(
            select(Product.name, ProductCategory.name)
            .outerjoin(
                ProductCategory,
                cast(ProductCategory.bling_category_id, Text) == func.btrim(Product.category),
            )
            .where(func.lower(func.btrim(Product.sku)) == sku.lower())
            .order_by((Product.situacao == "A").desc().nullslast(), Product.updated_at.desc())
            .limit(1)
        )
    ).one_or_none()
    if linha is None:
        return None, None
    return (linha[0] or "").strip() or None, (linha[1] or "").strip() or None


async def _cadastros_de_categoria(session: AsyncSession) -> list[tuple[UUID, str, UUID | None]]:
    """[(id, nome, centro)] das Categorias de Cadastros › Produtos (tipo de chave 'categoria')."""
    return [
        (i, n, c)
        for i, n, c in (
            await session.execute(
                select(ProdutoCadastro.id, ProdutoCadastro.nome, ProdutoCadastro.centro_custo_id)
                .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
                .where(ProdutoCadastroTipo.chave == CHAVE_CATEGORIA)
            )
        ).all()
    ]


def _chave(nome: str | None) -> str:
    return " ".join(str(nome or "").split()).casefold()


# `montar`/`opcoes` sem a lista do ERP: lê agora.
_LER: Any = object()


def categoria_no_erp(
    lista: list[dict[str, Any]], nome: str | None, categoria_id: str | None = None
) -> tuple[str | None, str | None]:
    """07/12/2026 (M-596, revisão): (o id no ERP, None) da Categoria que o ERP tem e aceita; (None,
    o porquê) da que não serve. Pelo id quando ele veio do ERP (a do original); senão pelo nome,
    com a regra do ERP (categories.by_name: sem maiúsculas; a de cima ganha da subcategoria de
    mesmo nome; duas iguais = não se sabe qual). Inativa (ela ou uma de cima): o ERP recusa."""
    if categoria_id:
        achadas = [c for c in lista if c.get("id") == categoria_id]
    else:
        alvo = str(nome or "").strip().casefold()
        mesmas = [c for c in lista if str(c.get("name") or "").strip().casefold() == alvo]
        achadas = [c for c in mesmas if not c.get("parent_id")] or mesmas
        if len(achadas) > 1:
            return None, f'Há mais de uma Categoria "{nome}" no ERP (Produtos 2).'
    if not achadas:
        return None, f'A Categoria "{nome}" não existe no ERP (Produtos 2).'
    if not achadas[0].get("effective_active"):
        return None, f'A Categoria "{nome}" está inativa no ERP (Produtos 2).'
    return str(achadas[0]["id"]), None


def categorias_aceitas(
    cadastros: list[tuple[UUID, str, UUID | None]], lista: list[dict[str, Any]] | None
) -> list[tuple[UUID, str, UUID | None]]:
    """As Categorias de Cadastros › Produtos que a janela oferece: só as que o ERP tem e aceita
    (`categoria_no_erp`); com o ERP sem responder (None), todas, como antes."""
    return [c for c in cadastros if lista is None or categoria_no_erp(lista, c[1])[0] is not None]


def texto_centro_sem_categoria(centro: str) -> str:
    """07/12/2026 (M-596, revisão): por que o Centro de custo vira pergunta quando falta a
    Categoria e o centro não tem nenhuma que sirva (as mesmas palavras na janela)."""
    return (
        f"O centro de custo {centro} não tem nenhuma Categoria que o ERP (Produtos 2) aceite: "
        "escolha outro centro."
    )


async def categoria_de_venda(
    session: AsyncSession, centro: CentroCusto | None, usado: bool
) -> Segment | None:
    """A Categoria de venda do código novo no centro: a filha ATIVA "salvado" (voltou Usado) ou
    "avulso" (Novo), pelo nome ou pelo slug. Centro sem departamento ou sem ela: None."""
    if centro is None or centro.segment_id is None:
        return None
    alvo = CV_SALVADO if usado else CV_AVULSO
    for filha in await categorias_venda.filhas(session, centro.segment_id):
        if filha.active and alvo in (_chave(filha.name), _chave(filha.slug)):
            return filha
    return None


def _motivo(centro: CentroCusto | None, cv: Segment | None, usado: bool) -> str:
    alvo = CV_SALVADO if usado else CV_AVULSO
    if cv is not None:
        if usado:
            return f'Categoria de venda "{cv.name}" porque voltou Usado; Condição Salvado.'
        return (
            f'Categoria de venda "{cv.name}" porque voltou Novo e o produto é criado (não tem '
            "na tabela); Condição Novo."
        )
    if centro is None:
        return (
            'Sem centro de custo: escolha o centro para achar a Categoria de venda ("salvado" se '
            'voltou Usado, "avulso" se Novo).'
        )
    return (
        f'O centro de custo {centro.nome} não tem a categoria de venda "{alvo}" ativa '
        "(Cadastros › Categorias de venda)."
    )


async def montar(
    session: AsyncSession,
    sku_original: str,
    usado: bool,
    *,
    custo_linha: float | None = None,
    respostas: dict[str, Any] | None = None,
    codigo: str | None = None,
    categorias_erp: list[dict[str, Any]] | None = _LER,
    produtos_linha: str | None = None,
) -> Ficha:
    """Os 11 campos do código novo que sai de `sku_original` (a unidade voltou Usado ou Novo),
    com as `respostas` da pessoa por cima do que vem do original. SÓ LEITURA: nada é reservado,
    gravado nem criado. Resposta com id que não existe (mais) não vale: o campo fica faltando.
    `categorias_erp` = a lista do ERP já lida (devolucao_erp.categorias); sem ela, lê agora.
    `produtos_linha` (M-596, acabamento) = o texto "produtos" da linha da devolução: o Nome sem o
    do original. A Categoria escolhida que é de outro centro de custo que o da ficha:
    `RespostaInvalidaError` ("categoria_de_outro_centro", campo "Categoria")."""
    from app.services.devolution_stock_return import (
        _resolve_cost_from_similar,
        departamento_e_tag,
    )

    original = (sku_original or "").strip()
    resp = respostas or {}
    ficha = Ficha(
        original=original,
        usado=usado,
        codigo=codigo,
        condicao="Salvado" if usado else "Novo",
        respondidos=frozenset(k for k in resp if k in RESPOSTAS),
    )
    tags = await tags_de_envio(session)
    base = pregras.sku_base(original, tags) if original else ""
    regra = await session.get(ProdutoRegra, base) if base else None
    nome_local, categoria_local = await _local(session, original) if original else (None, None)
    erp = await devolucao_erp.ler_produto(original)
    # 07/12/2026 (M-596, acabamento): o ERP não respondeu: a Categoria e o NCM do original não se
    # sabem (não viram "falta" nem saem de outro lugar); quem chama não cria e diz MSG_ERP_FORA.
    ficha.erp_fora = not erp.lido
    cadastros_cat = await _cadastros_de_categoria(session)

    # Nome (M-596, acabamento: o respondido também passa por `nome_do_novo` — " SALVADO" se voltou
    # Usado —, e sem o nome do original vale o "produtos" da linha, como antes, antes de perguntar)
    ficha.nome = nome_do_novo(resp.get("nome") or nome_local or erp.nome or produtos_linha, usado)

    # Cor (só da lista oficial, tipo Cor)
    cor_id = (
        pregras.uuid_ou_none(resp.get("cor_id"))
        if "cor_id" in resp
        else (regra.cor_id if regra is not None else None)
    )
    if cor_id is not None:
        cor = await session.get(ProdutoCadastro, cor_id)
        tipo = await session.get(ProdutoCadastroTipo, cor.tipo_id) if cor is not None else None
        if cor is not None and tipo is not None and tipo.chave == CHAVE_COR:
            ficha.cor_id, ficha.cor = cor.id, cor.nome

    # Categoria (a do original: a do ERP pelo id; sem o ERP ou sem o produto lá, a do Bling)
    if erp.lido and erp.existe:
        cat_original, cat_erp_id = erp.categoria, erp.categoria_id
    elif erp.lido:
        cat_original, cat_erp_id = categoria_local, None
    else:  # M-596 (acabamento): ERP fora do ar: a do espelho do Bling não entra no lugar
        cat_original, cat_erp_id = None, None
    if "categoria_id" in resp:
        escolhida = pregras.uuid_ou_none(resp["categoria_id"])
        achada = next((c for c in cadastros_cat if c[0] == escolhida), None)
        if achada is not None:
            ficha.categoria_cadastro_id, ficha.categoria = achada[0], achada[1]
    elif cat_original:
        ficha.categoria, ficha.categoria_erp_id = cat_original, cat_erp_id
        ficha.categoria_cadastro_id = next(
            (i for i, n, _c in cadastros_cat if _chave(n) == _chave(cat_original)), None
        )
    lista_erp: Any = categorias_erp

    async def _lista_erp() -> list[dict[str, Any]] | None:
        """A lista de categorias do ERP, lida uma vez só (e só se precisar)."""
        nonlocal lista_erp
        if lista_erp is _LER:
            lista_erp = await devolucao_erp.categorias()
        return lista_erp

    if ficha.categoria:
        # M-596 (revisão): só a que o ERP tem e aceita; ela vai para lá pelo id.
        lista = await _lista_erp()
        if lista is not None:
            erp_id, ficha.categoria_aviso = categoria_no_erp(
                lista, ficha.categoria, ficha.categoria_erp_id
            )
            ficha.categoria_erp_id = erp_id
            if erp_id is None:  # não serve: fica faltando, e o porquê vai no motivo
                ficha.categoria = ficha.categoria_cadastro_id = None

    # Centro de custo (o escolhido no original; vazio, o herdado — como o Produtos 2 mostra)
    centro: CentroCusto | None = None
    if "centro_custo_id" in resp:
        escolhido = pregras.uuid_ou_none(resp["centro_custo_id"])
        centro = await session.get(CentroCusto, escolhido) if escolhido is not None else None
    elif regra is not None and regra.centro_custo_id is not None:
        centro = await session.get(CentroCusto, regra.centro_custo_id)
    elif original:
        indice = await importacao_estoque.ler_indice_de_linhas(session)
        linha = await pregras.linha_da_tabela(
            session, pregras.uuid_ou_none(importacao_estoque.linha_do_codigo(indice, original))
        )
        centro = (await pregras.centro_herdado(session, linha, cat_original)).centro
    if centro is not None:
        ficha.centro_id, ficha.centro = centro.id, centro.nome
    # 07/12/2026 (M-596, acabamento): a Categoria tem de ser do centro da ficha. A escolhida de
    # outro centro é recusada (a janela só oferece as do centro; pela API passava qualquer uma); a
    # do original, quando a pessoa troca o centro (ex.: o dele não tem a "salvado"), fica faltando
    # e vira pergunta, com o porquê.
    respondeu = "categoria_id" in resp or "centro_custo_id" in resp
    if respondeu and ficha.categoria_cadastro_id is not None and centro is not None:
        centro_da_cat = next(
            (c for i, _n, c in cadastros_cat if i == ficha.categoria_cadastro_id), None
        )
        if centro_da_cat is not None and centro_da_cat != centro.id:
            if "categoria_id" in resp:
                raise RespostaInvalidaError(
                    "categoria_de_outro_centro",
                    f'A Categoria "{ficha.categoria}" é de outro centro de custo, não do '
                    f"{centro.nome}: escolha uma Categoria do {centro.nome}.",
                    "Categoria",
                )
            ficha.categoria_aviso = (
                f'A Categoria "{ficha.categoria}" do produto de origem é de outro centro de '
                f"custo, não do {centro.nome}."
            )
            ficha.categoria = ficha.categoria_cadastro_id = ficha.categoria_erp_id = None

    # Categoria de venda e Condição
    cv = await categoria_de_venda(session, centro, usado)
    if cv is not None:
        ficha.categoria_venda_id, ficha.categoria_venda = cv.id, cv.name
    ficha.motivo = _motivo(centro, cv, usado)
    if ficha.categoria_aviso:
        ficha.motivo = f"{ficha.motivo} {ficha.categoria_aviso} Escolha outra."
    cadastros = await produto_condicao.carregar_cadastros(session)
    ficha.condicao_id = cadastros.condicao_ids.get(
        produto_condicao.CHAVE_SALVADO if usado else produto_condicao.CHAVE_NOVO
    )

    # Custo
    if "custo" in resp:
        ficha.custo = float(resp["custo"])
    elif custo_linha and custo_linha > 0:
        ficha.custo = float(custo_linha)
    elif original:
        ficha.custo = await _resolve_cost_from_similar(session, original)

    # NCM e DUIMP padrão
    ficha.ncm = (
        resp.get("ncm")
        or produto_ncm.valido(regra.ncm if regra is not None else None)
        or (produto_ncm.valido(erp.ncm) if erp.existe else None)
    )
    ficha.duimp = resp.get("duimp_padrao") or _duimp_ou_none(
        regra.duimp_padrao if regra is not None else None
    )
    if not ficha.duimp and original:
        from app.services.nf_emissao_gerar import duimp_do_cadastro

        try:
            ficha.duimp = _duimp_ou_none((await duimp_do_cadastro(session, original)).herdada)
        except Exception as exc:  # noqa: BLE001 — sem a herdada, a pessoa preenche
            logger.warning("devolucao_novo_duimp_herdada_falhou", sku=original, error=str(exc))

    ficha.tag_envio = (await departamento_e_tag(session, original))[1] if original else None

    presentes = {
        "Nome": ficha.nome,
        "Cor": ficha.cor_id,
        "Centro de custo": ficha.centro_id,
        "Categoria": ficha.categoria,
        "Categoria de venda": ficha.categoria_venda_id,
        "Condição": ficha.condicao_id,
        "Custo": ficha.custo if ficha.custo and ficha.custo > 0 else None,
        "NCM": ficha.ncm,
        "DUIMP padrão": ficha.duimp,
    }
    ficha.faltam = [c for c in CAMPOS if c in presentes and not presentes[c]]
    if "Categoria" in ficha.faltam and centro is not None:
        # 07/12/2026 (M-596, revisão): o menu de Categoria da janela é o das que o ERP aceita, do
        # centro da ficha (sem o centro nas categorias, todas). Vazio: o Centro de custo também é
        # perguntado (`perguntas`), com o porquê.
        aceitas = categorias_aceitas(cadastros_cat, await _lista_erp())
        ficha.centro_sem_categoria = any(c for _i, _n, c in aceitas) and not any(
            c == centro.id for _i, _n, c in aceitas
        )
    return ficha


async def opcoes(
    session: AsyncSession, usado: bool, categorias_erp: list[dict[str, Any]] | None = _LER
) -> dict[str, list[dict[str, Any]]]:
    """As listas da janela: as cores (oficiais), os centros de custo (cada um com a Categoria de
    venda e a Condição que o código novo teria nele: trocar o centro recalcula as duas) e as
    Categorias de Cadastros › Produtos com o centro de cada uma. M-596 (revisão): só as que o ERP
    tem e aceita (`categoria_no_erp`); com o ERP sem responder (None), todas, como antes."""
    cadastros = await produto_condicao.carregar_cadastros(session)
    cores = sorted(
        ({"id": str(i), "nome": n} for i, n in cadastros.cores.values()),
        key=lambda c: _chave(c["nome"]),
    )
    centros = []
    for c in (await session.execute(select(CentroCusto).order_by(CentroCusto.nome))).scalars():
        cv = await categoria_de_venda(session, c, usado)
        centros.append(
            {
                "id": str(c.id),
                "nome": c.nome,
                "categoria_venda_id": str(cv.id) if cv is not None else None,
                "categoria_venda": cv.name if cv is not None else None,
                "condicao": "Salvado" if usado else "Novo",
            }
        )
    lista = await devolucao_erp.categorias() if categorias_erp is _LER else categorias_erp
    categorias = sorted(
        (
            {"id": str(i), "nome": n, "centro_custo_id": str(c) if c is not None else None}
            for i, n, c in categorias_aceitas(await _cadastros_de_categoria(session), lista)
        ),
        key=lambda c: _chave(c["nome"]),
    )
    return {"cores": cores, "centros": centros, "categorias": categorias}


async def gravar(session: AsyncSession, codigo: str, ficha: Ficha, *, ator: UUID | None) -> None:
    """O cadastro do código novo no DaVinci (produto_regras pela chave = o código, que não tem
    tag): Centro de custo, Cor, Categoria de venda, NCM e DUIMP padrão, a Condição (uma só) e,
    como antes, a Origem fiscal do original e a Tag de envio. NÃO faz commit: quem chama grava
    junto com a reserva do código, numa transação só (falhou = nada fica, nem a reserva).
    A Origem fiscal e a Tag ficam num savepoint cada: falhar nelas não desfaz o resto (como
    antes)."""
    if ficha.faltam:
        raise ValueError(ficha.aviso())
    valores = {
        "centro_custo_id": ficha.centro_id,
        "cor_id": ficha.cor_id,
        "categoria_venda_id": ficha.categoria_venda_id,
        "ncm": ficha.ncm,
        "duimp_padrao": ficha.duimp,
        "atualizado_por": ator,
        "atualizado_em": func.now(),
    }
    await session.execute(
        insert(ProdutoRegra)
        .values(sku_base=codigo, **valores)
        .on_conflict_do_update(index_elements=[ProdutoRegra.sku_base], set_=valores)
    )
    await produto_condicao.gravar_condicoes(session, codigo, ator=ator, lista={ficha.condicao_id})
    try:
        async with session.begin_nested():
            await produto_origem_fiscal.copiar_do_original(
                session, codigo, ficha.original, ator=ator
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("devolution_stock_origem_fiscal_falhou", sku_novo=codigo, error=str(exc))
    if ficha.tag_envio:
        try:
            async with session.begin_nested():
                await produto_tag_envio.gravar(
                    session, codigo, ficha.tag_envio, ator=ator, so_vazio=True
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("devolution_stock_tag_recusada", sku_novo=codigo, error=str(exc))
            ficha.tag_envio = None
