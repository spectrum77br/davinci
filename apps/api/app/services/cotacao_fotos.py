"""M-989 (Prévia 157, Parte C; 16/12/2026): as Fotos da Cotação de Compras, guardadas no MEGA.

Cada linha da Cotação (cotacao_itens, M-988) tem uma pasta no MEGA:

    <raiz do departamento>/Cotação/<produto>
    ex.: /uranyx/Cotação/airfryer vidro UAF001 M1 110-220v

As raízes são as de sempre (services/mega_midias.RAIZ_POR_DEPARTAMENTO: /Celular, /Malas e
/uranyx). O "/" do nome do produto vira "-" (como na pasta nova da Tabela de Preços): com ele, o
MEGA criaria uma pasta dentro da outra. A pasta nasce no primeiro envio (o /upload do sidecar faz
`mega-mkdir -p`) e fica gravada na linha (`pasta_mega`): renomear o produto não espalha as fotos.

Os arquivos ficam em `cotacao_arquivos` (nome, tipo foto/pdf, caminho no MEGA, tamanho, quem
enviou e quando): é dela que sai a lista e o número da coluna Fotos. O nome que já existe na pasta
ganha " (2)", " (3)"… (o MEGA guardaria os dois com o mesmo nome, e o ✕ não saberia qual tirar).
O envio é o mesmo das fotos do produto (sidecar /upload, services/mega_fotos.sidecar_request); o
✕ manda o arquivo para a LIXEIRA do MEGA (sidecar /lixeira_arquivo, recuperável), nunca apaga.

"Usar fator" (POST /cotacao-itens/{id}/usar-fator): além do fator, o PDF da simulação
(services/simulacao_pdf.montar_pdf, com os números que valeram) sobe na mesma pasta como
"Simulação · fator 2,03 · US$ 19,30 × 2.270 · 16-12-2026.pdf"; cada simulação é um PDF a mais.
Se o MEGA falhar, o fator fica gravado e a resposta avisa que o PDF não subiu.
"""

from __future__ import annotations

import io
import os
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, BinaryIO
from uuid import UUID

import structlog
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CotacaoArquivo, CotacaoItem, User
from app.services import simulacao_pdf
from app.services.compras_simulador import objeto_da_conta
from app.services.mega_fotos import MegaError, sidecar_request
from app.services.mega_midias import EXT_IMAGEM, RAIZ_POR_DEPARTAMENTO, extensao

logger = structlog.get_logger()

PASTA_COTACAO = "Cotação"
# Fotos (as mesmas imagens do quadro Fotos, sem vídeo) e PDF.
EXT_ACEITAS = EXT_IMAGEM | {"pdf"}
ARQUIVOS_POR_ENVIO = 60
_MAX_NOME = 150
_PROIBIDOS = re.compile(r'[/\\:*?"<>|\x00-\x1f\x7f]')
NOME_DO_DEPARTAMENTO = {"celular": "Celular", "eletro": "Eletro", "mala": "Mala"}


# ── nomes ──────────────────────────────────────────────────────────────


def nome_de_pasta(produto: str | None) -> str:
    """O nome do produto como nome de pasta: "/" e os outros caracteres que não servem viram "-",
    um espaço entre as palavras, sem ponto no fim; vazio = "sem nome"."""
    limpo = " ".join(_PROIBIDOS.sub("-", produto or "").split())[:_MAX_NOME].rstrip(" .")
    return limpo or "sem nome"


def pasta_padrao(item: CotacaoItem) -> str:
    raiz = RAIZ_POR_DEPARTAMENTO[item.categoria].rstrip("/")
    return f"{raiz}/{PASTA_COTACAO}/{nome_de_pasta(item.produto)}"


class SemProdutoError(Exception):
    """A linha não tem nome de produto: as fotos não têm pasta (seria uma "sem nome" de todos)."""


MENSAGEM_SEM_PRODUTO = (
    "Dê um nome ao produto antes de anexar fotos: elas ficam numa pasta com o nome dele."
)

# O PDF do "Usar fator" é pequeno: espera pouco pelo MEGA (o envio segura a trava da pasta e a
# conexão do banco até o commit). As fotos da janela seguem com o tempo das Fotos do produto.
TIMEOUT_PDF_S = 60.0
TIMEOUT_FOTOS_S = 3600.0


def pasta_do_item(item: CotacaoItem) -> str:
    """Onde estão (e vão ficar) os arquivos da linha: a gravada no 1º envio ou a padrão."""
    return item.pasta_mega or pasta_padrao(item)


def nome_de_arquivo(bruto: str | None) -> str:
    """O nome do arquivo enviado, sem pasta ("C:\\fakepath\\x.jpg" → "x.jpg") e sem o que não
    serve em nome do MEGA."""
    base = re.split(r"[/\\]", bruto or "")[-1]
    limpo = " ".join(_PROIBIDOS.sub("-", base).split()).strip(" .")
    if len(limpo) > _MAX_NOME:
        raiz, ext = os.path.splitext(limpo)
        limpo = raiz[: _MAX_NOME - len(ext)] + ext
    return limpo or "arquivo"


def aceito(nome: str | None) -> bool:
    return extensao(nome) in EXT_ACEITAS


def tipo_do_arquivo(nome: str) -> str:
    return "pdf" if extensao(nome) == "pdf" else "foto"


def _com_numero(nome: str, n: int) -> str:
    raiz, ext = os.path.splitext(nome)
    return f"{raiz} ({n}){ext}"


async def nomes_livres(session: AsyncSession, pasta: str, nomes: list[str]) -> list[str]:
    """Os nomes que não repetem na pasta (nem entre si): o repetido ganha " (2)", " (3)"…
    Comparação sem maiúscula (o MEGA e o Windows de quem baixa)."""
    usados = {
        c.lower()
        for c in (
            await session.execute(
                select(CotacaoArquivo.caminho).where(CotacaoArquivo.caminho.like(f"{pasta}/%"))
            )
        ).scalars()
    }
    livres: list[str] = []
    for nome in nomes:
        final, n = nome, 1
        while f"{pasta}/{final}".lower() in usados:
            n += 1
            final = _com_numero(nome, n)
        usados.add(f"{pasta}/{final}".lower())
        livres.append(final)
    return livres


# ── guardar, listar, tirar ─────────────────────────────────────────────


@dataclass
class Envio:
    nome: str
    conteudo: BinaryIO
    content_type: str
    tamanho: int | None


async def guardar(
    session: AsyncSession,
    item: CotacaoItem,
    envios: list[Envio],
    user: User | None,
    *,
    timeout: float = TIMEOUT_FOTOS_S,
) -> list[CotacaoArquivo]:
    """Sobe os arquivos para a pasta da linha (criada no 1º envio) e grava cada um (sem commit).
    Erro do MEGA sobe como MegaError e nada é gravado. Linha sem pasta e sem nome de produto →
    SemProdutoError (antes de tocar no MEGA)."""
    if not item.pasta_mega and not (item.produto or "").strip():
        raise SemProdutoError(MENSAGEM_SEM_PRODUTO)
    pasta = pasta_do_item(item)
    # Um envio por pasta de cada vez, até o commit (o duplo clique no "Usar fator", duas linhas
    # do mesmo produto): sem a trava, os dois escolheriam o mesmo nome livre.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:chave))"), {"chave": f"cotacao:{pasta}"}
    )
    finais = await nomes_livres(session, pasta, [nome_de_arquivo(e.nome) for e in envios])
    await sidecar_request(
        "POST",
        "/upload",
        data={"dest": pasta},
        files=[
            ("files", (f, e.conteudo, e.content_type)) for f, e in zip(finais, envios, strict=True)
        ],
        timeout=timeout,
    )
    item.pasta_mega = pasta
    linhas = [
        CotacaoArquivo(
            item_id=item.id,
            nome=f,
            tipo=tipo_do_arquivo(f),
            caminho=f"{pasta}/{f}",
            tamanho=e.tamanho,
            enviado_por=user.id if user is not None else None,
        )
        for f, e in zip(finais, envios, strict=True)
    ]
    session.add_all(linhas)
    await session.flush()
    logger.info("cotacao_fotos_enviadas", item_id=str(item.id), pasta=pasta, arquivos=len(linhas))
    return linhas


async def contagem(session: AsyncSession, ids: list[UUID]) -> dict[UUID, int]:
    """Quantos arquivos cada linha tem (o número da coluna Fotos)."""
    if not ids:
        return {}
    linhas = await session.execute(
        select(CotacaoArquivo.item_id, func.count())
        .where(CotacaoArquivo.item_id.in_(ids))
        .group_by(CotacaoArquivo.item_id)
    )
    return {i: int(n) for i, n in linhas.all()}


async def listar(session: AsyncSession, item: CotacaoItem) -> list[dict[str, Any]]:
    linhas = await session.execute(
        select(CotacaoArquivo, User.name)
        .outerjoin(User, User.id == CotacaoArquivo.enviado_por)
        .where(CotacaoArquivo.item_id == item.id)
        .order_by(CotacaoArquivo.enviado_em, CotacaoArquivo.nome)
    )
    return [
        {
            "id": a.id,
            "nome": a.nome,
            "tipo": a.tipo,
            "tamanho": a.tamanho,
            "enviado_por_nome": quem,
            "enviado_em": a.enviado_em,
        }
        for a, quem in linhas.all()
    ]


async def tirar(session: AsyncSession, arquivo: CotacaoArquivo) -> tuple[bool, str | None]:
    """Tira da lista e manda o arquivo para a lixeira do MEGA (sem commit). Se o MEGA falhar, sai
    da lista do mesmo jeito: devolve (False, o aviso)."""
    caminho = arquivo.caminho
    aviso = None
    try:
        await sidecar_request("POST", "/lixeira_arquivo", json={"path": caminho}, timeout=180.0)
    except MegaError as exc:
        logger.warning("cotacao_fotos_lixeira_falhou", caminho=caminho, erro=exc.message[:300])
        aviso = f"Tirado da lista, mas o arquivo ficou no MEGA ({caminho}): {exc.message[:200]}"
    await session.delete(arquivo)
    return aviso is None, aviso


# ── o PDF da simulação ("Usar fator") ──────────────────────────────────


def numero_br(v: float | Decimal, casas: int = 2) -> str:
    s = f"{float(v):,.{casas}f}"
    return s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def nome_do_pdf(fator: float, valor_usd: Decimal, quantidade: int, dia: date) -> str:
    """ "Simulação · fator 2,03 · US$ 19,30 × 2.270 · 16-12-2026.pdf" """
    return (
        f"Simulação · fator {numero_br(fator)} · US$ {numero_br(valor_usd)}"
        f" × {numero_br(quantidade, 0)} · {dia:%d-%m-%Y}.pdf"
    )


def pdf_da_simulacao(
    item: CotacaoItem,
    *,
    fornecedor_nome: str | None,
    valores: dict[str, Decimal],
    cambio: Decimal,
    cambio_do_produto: bool,
    data_cambio: date | None,
    valor_usd: Decimal,
    quantidade: int,
    fator: float,
    dia: date,
) -> bytes:
    """O PDF A4 com os números que valeram: o Simulador com o que o produto mudou por cima, o
    Valor USD, o MOQ (quantidade) e o câmbio usado."""
    if cambio_do_produto:
        origem = "digitado neste produto"
    elif data_cambio is not None:
        origem = f"PTAX venda {data_cambio:%d/%m/%Y}"
    else:
        origem = "câmbio do dia"
    # "-" e não travessão: a fonte do PDF (helv) só tem o Latin-1.
    preco = "-" if item.valor_brl is None else f"R$ {numero_br(item.valor_brl)}"
    return simulacao_pdf.montar_pdf(
        objeto_da_conta(valores, cambio, valor_usd, Decimal(quantidade)),
        titulo="Simulação de Importação · Cotação",
        cabecalho=[
            ("Produto", (item.produto or "-")[:90]),
            ("Fornecedor", (fornecedor_nome or "-")[:90]),
            ("Depto.", NOME_DO_DEPARTAMENTO.get(item.categoria, item.categoria)),
            ("Data", f"{dia:%d/%m/%Y}"),
        ],
        mercadoria=[
            ("Valor USD", f"US$ {numero_br(valor_usd)}"),
            ("MOQ (quantidade)", numero_br(quantidade, 0)),
            ("Taxa de Câmbio", f"{numero_br(cambio, 4)} ({origem})"),
            ("Fator", numero_br(fator)),
            ("Preço base", f"{preco} (não muda com o fator)"),
        ],
        sem_linhas=frozenset({"Outras Taxas"}),
    )


async def subir_pdf(
    session: AsyncSession, item: CotacaoItem, nome: str, pdf: bytes, user: User | None
) -> tuple[CotacaoArquivo | None, str | None]:
    """Sobe o PDF para as Fotos da linha (sem commit). MEGA fora: (None, o aviso)."""
    try:
        (arquivo,) = await guardar(
            session,
            item,
            [
                Envio(
                    nome=nome,
                    conteudo=io.BytesIO(pdf),
                    content_type="application/pdf",
                    tamanho=len(pdf),
                )
            ],
            user,
            timeout=TIMEOUT_PDF_S,
        )
    except SemProdutoError:
        return None, "O fator foi gravado, mas o PDF não foi para as Fotos: dê um nome ao produto."
    except MegaError as exc:
        logger.warning("cotacao_pdf_nao_subiu", item_id=str(item.id), erro=exc.message[:300])
        return None, f"O fator foi gravado, mas o PDF não subiu para o MEGA: {exc.message[:200]}"
    return arquivo, None
