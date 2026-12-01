"""Modelo e Certificado do produto no cadastro do Produtos 2 (M-142, 28/11/2026).

Pedido M-142 do Harry (aprovado na prévia de 28/11/2026): "Preencher o modelo do produto pela
tabela de produtos. O campo tem que ser desbloqueado para preencher na mão. Ele só vai ser
preenchido automático e ficar travado quando existir um número de certificado." e "Certificado em
tabela produtos 2. Colocar um checkbox para escolher qual certificado deseja escolher. Não é campo
obrigatório."

* O CERTIFICADO de um produto (`certificado_do_produto`, a mesma regra do ERP,
  erp_local/price_table.for_sku), pela família do código (cortado no primeiro "+" e no primeiro
  ".": dg115.ci → dg115; dg019.ra+a020.ra → dg019; uaf001m1.110 → uaf001m1):
    1. a coluna SKU de Importação › Certificações (`financeiro_suprimento_skus`) — origem
       "coluna_sku" (escolhido aqui ou na Certificações);
    2. o código desmarcado aqui (`produto_sem_certificado`) — origem "nenhum": sem certificado,
       mesmo que a linha da Tabela de Preços tenha um gravado;
    3. o gravado na linha da Tabela de Preços do produto (`pricing_products.certificacao_id`) —
       origem "linha" (sem escolha feita: vale o da linha, como antes, e abre marcado);
    4. nada — origem None.
* A ESCOLHA (`escolher`, só administrador) grava na MESMA coluna SKU: marcar outro MOVE o código
  para a nova certificação (sem erro de "já está na certificação…"); desmarcar tira o código da
  coluna e o grava em `produto_sem_certificado`. Código de kit (com "+") não escolhe: herda o da
  primeira peça. O produto que passou a OUTRO certificado com Garantia (meses) pega a garantia dele,
  pelo mesmo caminho da coluna SKU da Certificações (`garantia_de_quem_trocou_de_certificado`).
* O MODELO (`modelo_do_produto`): o do certificado, travado, quando ele tem NÚMERO e modelo; senão
  o digitado (`produto_regras.modelo`, pela chave da Cor); senão o da linha da Tabela de Preços
  (`pricing_products.model`). O digitado fica guardado e volta se o certificado sair.
  M-210 item 5 (01/12/2026): é o "Modelo do certificado" — PRODUTO SEM CERTIFICADO fica VAZIO (não
  mostra o digitado nem o modelo da linha); com certificado, como acima. O modelo nosso da mala
  passou para o Produto modelo (produto_regras.produto_modelo_id, services/produto_composicao).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FinanceiroSuprimentoSku, ProdutoSemCertificado, User
from app.services.certificacao_produto import (
    Certificacao,
    Ligacoes,
    certificado_de_cada_produto,
    familia,
    garantia_de_quem_trocou_de_certificado,
)

# O nome do certificado como a tela mostra (o DaVinci grava em minúsculas), o mesmo de
# erp_local/price_table.CERTIFICATE_NAMES.
TIPOS = {"anatel": "Anatel", "inmetro": "Inmetro", "anvisa": "Anvisa", "isento": "Isento"}

ORIGEM_COLUNA_SKU = "coluna_sku"
ORIGEM_NENHUM = "nenhum"
ORIGEM_LINHA = "linha"


def tipo(c: Certificacao) -> str:
    """ "anatel" → "Anatel"; o que não é conhecido fica como está; vazio → ""."""
    bruto = (c.certificado or "").strip()
    return TIPOS.get(bruto.lower(), bruto)


def _texto(v: str | None) -> str:
    return (v or "").strip()


def rotulo(c: Certificacao) -> str:
    """A linha do menu: Produto — Modelo — Certificado Número.
    "smartphone 4G — USM003 — Anatel 07197-26-18234"; sem modelo nem número:
    "bateria a17 — sem modelo — Anatel (sem número)"; isento: "fone com fio — UFF001 — Isento"."""
    produto = _texto(c.produto) or "sem produto"
    modelo = _texto(c.modelo) or "sem modelo"
    t = tipo(c) or "sem tipo"
    numero = _texto(c.numero)
    if t == "Isento":
        fim = "Isento"
    else:
        fim = f"{t} {numero}" if numero else f"{t} (sem número)"
    return f"{produto} — {modelo} — {fim}"


def _ordem(texto: str) -> tuple[str, str]:
    """A–Z de gente (sem acento e sem maiúsculas), como os outros menus do cadastro."""
    sem = "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))
    return (sem.casefold(), texto)


def validade(c: Certificacao) -> str | None:
    return c.fim.strftime("%d/%m/%Y") if c.fim is not None else None


def tem_numero_e_modelo(c: Certificacao | None) -> bool:
    return c is not None and bool(_texto(c.numero)) and bool(_texto(c.modelo))


def e_kit(sku: str) -> bool:
    return "+" in str(sku or "")


@dataclass(frozen=True)
class CertificadoDoProduto:
    familia: str
    cert: Certificacao | None
    origem: str | None


def certificado_do_produto(
    sku: str, linha_certificacao_id: UUID | None, ligacoes: Ligacoes
) -> CertificadoDoProduto:
    """O certificado do produto, com a regra do ERP (price_table.for_sku): a coluna SKU pela
    família; senão "nenhum" (desmarcado aqui); senão o gravado na linha do produto."""
    f = familia(sku)
    cid = ligacoes.skus.get(f)
    if cid is not None and cid in ligacoes.por_id:
        return CertificadoDoProduto(f, ligacoes.por_id[cid], ORIGEM_COLUNA_SKU)
    if f in ligacoes.nenhum:
        return CertificadoDoProduto(f, None, ORIGEM_NENHUM)
    if linha_certificacao_id is not None and linha_certificacao_id in ligacoes.por_id:
        return CertificadoDoProduto(f, ligacoes.por_id[linha_certificacao_id], ORIGEM_LINHA)
    return CertificadoDoProduto(f, None, None)


@dataclass(frozen=True)
class ModeloDoProduto:
    valor: str | None
    origem: str | None  # "certificado" | "digitado" | "linha" | None
    travado: bool


def modelo_do_produto(
    cert: Certificacao | None, digitado: str | None, modelo_da_linha: str | None
) -> ModeloDoProduto:
    """Certificado com número e modelo > digitado > o da linha da Tabela de Preços. M-210: sem
    certificado, vazio (nem o digitado nem o da linha)."""
    if cert is None:
        return ModeloDoProduto(None, None, False)
    if tem_numero_e_modelo(cert):
        return ModeloDoProduto(_texto(cert.modelo), "certificado", True)
    if _texto(digitado):
        return ModeloDoProduto(_texto(digitado), "digitado", False)
    if _texto(modelo_da_linha):
        return ModeloDoProduto(_texto(modelo_da_linha), "linha", False)
    return ModeloDoProduto(None, None, False)


def modelo_linha(linha: object | None) -> str | None:
    """O modelo da linha da Tabela de Preços (`pricing_products.model`) como `modelo_do_produto`
    o lê: sem espaços nas pontas; sem linha ou vazio → None."""
    return _texto(getattr(linha, "model", None)) or None


def nota_do_menu(f: str) -> str:
    return (
        "Escolha uma das certificações de Importação › Certificações. Vale para todos os "
        f"produtos cujo código começa por {f} (todas as tags e os kits)."
    )


def dica_do_kit(f: str) -> str:
    return f"herdado do {f}; mude no produto"


def certificacao_out(c: Certificacao) -> dict:
    return {
        "id": str(c.id),
        "rotulo": rotulo(c),
        "tipo": tipo(c) or None,
        "numero": _texto(c.numero) or None,
        "validade": validade(c),
        "fim": c.fim.isoformat() if c.fim is not None else None,
        "modelo": _texto(c.modelo) or None,
        "produto": _texto(c.produto) or None,
        "garantia_meses": c.garantia_meses,
    }


def certificado_out(sku: str, cp: CertificadoDoProduto) -> dict:
    """O bloco `certificado` do GET de um produto."""
    kit = e_kit(sku)
    return {
        "familia": cp.familia,
        "origem": cp.origem,
        **(
            certificacao_out(cp.cert)
            if cp.cert is not None
            else dict.fromkeys(
                (
                    "id",
                    "rotulo",
                    "tipo",
                    "numero",
                    "validade",
                    "fim",
                    "modelo",
                    "produto",
                    "garantia_meses",
                )
            )
        ),
        "kit": kit,
        "dica_kit": dica_do_kit(cp.familia) if kit else None,
        "nota": nota_do_menu(cp.familia),
    }


def opcoes(ligacoes: Ligacoes) -> list[dict]:
    """Todas as certificações de Importação › Certificações, uma linha cada, A–Z pelo rótulo."""
    return sorted(
        (certificacao_out(c) for c in ligacoes.certificacoes),
        key=lambda o: (_ordem(o["rotulo"]), o["id"]),
    )


# --------------------------------------------------------------- modelo digitado

MODELO_MAX = 120
_CONTROLE = re.compile(r"[\x00-\x1f\x7f]")


class ModeloInvalidoError(ValueError):
    pass


def limpar_modelo(v: object) -> str | None:
    """O Modelo como a pessoa digitou: sem espaços nas pontas; vazio (null ou "") = apaga."""
    if v is None:
        return None
    if not isinstance(v, str):
        raise ModeloInvalidoError("O modelo é um texto (ex.: M3-24).")
    texto = v.strip()
    if not texto:
        return None
    if _CONTROLE.search(texto):
        raise ModeloInvalidoError("O modelo não pode ter quebra de linha nem tabulação.")
    if len(texto) > MODELO_MAX:
        raise ModeloInvalidoError(f"O modelo cabe em até {MODELO_MAX} letras.")
    return texto


# --------------------------------------------------------------- a escolha


async def escolher(
    session: AsyncSession, sku: str, certificacao_id: UUID | None, user: User
) -> bool:
    """Grava a escolha do menu Certificado para a FAMÍLIA do código (sem commit; devolve se mudou):

    * `certificacao_id` → a família vai para essa certificação na coluna SKU (move, se estava em
      outra) e deixa de ser "nenhum";
    * None (desmarcar) → a família sai da coluna SKU e vira "nenhum" (sem certificado, mesmo com um
      gravado na linha).

    O produto da Tabela de Preços que passou a OUTRO certificado com Garantia (meses) pega a
    garantia dele (o mesmo da coluna SKU da Certificações). Quem chama confere antes que o código
    não é de kit e que a certificação existe."""
    from app.services import garantia_prazo

    f = familia(sku)
    ligada = (
        await session.execute(
            select(FinanceiroSuprimentoSku.suprimento_id).where(FinanceiroSuprimentoSku.sku == f)
        )
    ).scalar_one_or_none()
    nenhum = await session.get(ProdutoSemCertificado, f) is not None
    if certificacao_id is None and ligada is None and nenhum:
        return False
    if certificacao_id is not None and ligada == certificacao_id and not nenhum:
        return False
    antes = await certificado_de_cada_produto(session)
    tabela_skus = FinanceiroSuprimentoSku.__table__
    tabela_nenhum = ProdutoSemCertificado.__table__
    if certificacao_id is None:
        if ligada is not None:
            await session.execute(tabela_skus.delete().where(tabela_skus.c.sku == f))
        await session.execute(
            pg_insert(tabela_nenhum)
            .values(sku=f, atualizado_por=user.id)
            .on_conflict_do_nothing(index_elements=["sku"])
        )
    else:
        await session.execute(tabela_nenhum.delete().where(tabela_nenhum.c.sku == f))
        inserir = pg_insert(tabela_skus).values(sku=f, suprimento_id=certificacao_id)
        await session.execute(
            inserir.on_conflict_do_update(
                index_elements=["sku"],
                set_={"suprimento_id": inserir.excluded.suprimento_id},
                where=tabela_skus.c.suprimento_id != inserir.excluded.suprimento_id,
            )
        )
    await session.flush()
    mudancas = await garantia_de_quem_trocou_de_certificado(session, antes)
    await garantia_prazo.registrar_mudancas(session, mudancas, user)
    return True
