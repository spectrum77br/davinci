"""A lista única de plataformas do sistema (M-756, Prévia 144, 11/12/2026).

O cadastro Cadastros › Contas › Plataforma (models/plataforma.py) é a fonte: quem monta opção,
coluna, aba ou nome de plataforma no servidor lê daqui. O CÓDIGO (ml, shopee…) continua a chave de
tudo o que é gravado, comparado ou filtrado; o NOME é só o que aparece.

Uso:
    lista = await plataformas_do_cadastro(session)   # uma vez por rota/tarefa
    nome_da_plataforma("ml")                          # "ML" (a última leitura deste processo)
    nome_da_plataforma("xyz", padrao="texto de hoje") # fora do cadastro: o padrão (sem ele, o código)

- A leitura é num SAVEPOINT: se falhar, não estraga a transação de quem chamou, e vale a última
  lista lida neste processo ou, sem nenhuma, a reserva (as 11 de antes do cadastro).
- O apelido "mercadolivre" (e "mercado livre") continua valendo para ml.
- `MARKETPLACES` de models/enums.py fica como a reserva fixa; para montar tela use esta lista.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

import structlog
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.plataforma import CODIGO_MAX, NOME_MAX, Plataforma

logger = structlog.get_logger()

# As 11 de antes do cadastro, na ordem e com os nomes da migration 0617 (a reserva).
RESERVA_PLATAFORMAS: tuple[dict[str, Any], ...] = tuple(
    {"codigo": codigo, "nome": nome, "ordem": ordem, "simbolo": ""}
    for ordem, (codigo, nome) in enumerate(
        (
            ("ml", "ML"),
            ("shopee", "Shopee"),
            ("amazon", "Amazon"),
            ("aliexpress", "AliExpress"),
            ("temu", "Temu"),
            ("tiktok", "TikTok"),
            ("shein", "Shein"),
            ("magalu", "Magalu"),
            ("carrefour", "Carrefour"),
            ("netshoes", "Netshoes"),
            ("site", "Site"),
        ),
        1,
    )
)
ORDEM_FORA = 9999
APELIDOS = {"mercadolivre": "ml", "mercado_livre": "ml"}

# A última lista lida do cadastro neste processo (None = nenhuma leitura ainda).
_ultima: list[dict[str, Any]] | None = None


def _copia(lista) -> list[dict[str, Any]]:
    return [dict(p) for p in lista]


def codigo_da_plataforma(valor: Any) -> str:
    """O código como o cadastro guarda: minúsculo e sem espaço; "mercadolivre"/"Mercado Livre" → ml.
    Aceita o membro do enum (usa o `.value`)."""
    if valor is None:
        return ""
    bruto = getattr(valor, "value", valor)
    codigo = "".join(str(bruto).split()).lower()
    return APELIDOS.get(codigo, codigo)


def codigo_do_nome(nome: str) -> str:
    """O código de uma plataforma nova, gerado do nome: minúsculo, sem acento nem espaço (só letras
    e números)."""
    sem_acento = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]", "", sem_acento.lower())[:CODIGO_MAX]


def endereco_do_simbolo(codigo: str, mime: str | None, quando) -> str:
    """O endereço da imagem do cadastro (M-783) ou "" sem imagem enviada (vale o desenho de hoje)."""
    if not mime:
        return ""
    # Em milissegundos: duas trocas no mesmo segundo dão endereços diferentes (o GET guarda 1 dia).
    versao = int(quando.timestamp() * 1000) if quando is not None else 0
    return f"/api/plataformas/{codigo}/simbolo?v={versao}"


async def _ler(session: AsyncSession) -> list[dict[str, Any]]:
    linhas = (
        await session.execute(
            select(
                Plataforma.codigo,
                Plataforma.nome,
                Plataforma.ordem,
                Plataforma.simbolo_mime,
                Plataforma.simbolo_em,
            ).order_by(Plataforma.ordem, Plataforma.codigo)
        )
    ).all()
    return [
        {
            "codigo": c,
            "nome": n,
            "ordem": o,
            "simbolo": endereco_do_simbolo(c, mime, em),
        }
        for c, n, o, mime, em in linhas
    ]


async def plataformas_do_cadastro(session: AsyncSession | None = None) -> list[dict[str, Any]]:
    """[{codigo, nome, ordem, simbolo}] na ordem do cadastro. Falha (ou cadastro vazio) → a última
    lista lida neste processo ou a reserva. Sem `session`, abre uma sessão própria."""
    global _ultima
    if session is None:
        from app.db import SessionLocal

        try:
            async with SessionLocal() as propria:
                return await plataformas_do_cadastro(propria)
        except Exception as e:  # noqa: BLE001 — sem banco: a reserva
            logger.warning("plataformas_sem_leitura", erro=type(e).__name__)
            return _copia(_ultima or RESERVA_PLATAFORMAS)
    try:
        async with session.begin_nested():
            lista = await _ler(session)
    except Exception as e:  # noqa: BLE001 — a leitura não derruba quem chamou
        logger.warning("plataformas_sem_leitura", erro=type(e).__name__)
        return _copia(_ultima or RESERVA_PLATAFORMAS)
    if not lista:
        return _copia(_ultima or RESERVA_PLATAFORMAS)
    _ultima = lista
    return _copia(lista)


def _lista(plataformas) -> list[dict[str, Any]] | tuple[dict[str, Any], ...]:
    if plataformas is not None:
        return plataformas
    return _ultima or RESERVA_PLATAFORMAS


def nome_da_plataforma(codigo: Any, plataformas=None, padrao: str | None = None) -> str:
    """O Nome do cadastro pelo código ("mercadolivre" vale ml). Fora do cadastro: `padrao` ou, sem
    ele, o código como veio. Sem `plataformas`, a última leitura deste processo (ou a reserva)."""
    alvo = codigo_da_plataforma(codigo)
    for p in _lista(plataformas):
        if p["codigo"] == alvo:
            return p["nome"]
    if padrao is not None:
        return padrao
    bruto = getattr(codigo, "value", codigo)
    return "" if bruto is None else str(bruto)


def ordem_da_plataforma(codigo: Any, plataformas=None) -> int:
    """A ordem do cadastro pelo código; fora do cadastro, 9999 (vai para o fim)."""
    alvo = codigo_da_plataforma(codigo)
    for p in _lista(plataformas):
        if p["codigo"] == alvo:
            return int(p["ordem"])
    return ORDEM_FORA


def codigos_das_plataformas(plataformas=None) -> list[str]:
    """Os códigos, na ordem do cadastro."""
    return [p["codigo"] for p in _lista(plataformas)]


# ------------------------------------------------------------------ cadastro (só administrador)


def conferir_nome(nome: str | None) -> str:
    from fastapi import HTTPException, status

    limpo = " ".join((nome or "").split())
    if not limpo:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail={"code": "nome_vazio", "mensagem": "Escreva o nome da plataforma."},
        )
    if len(limpo) > NOME_MAX:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "nome_longo",
                "mensagem": f"O nome pode ter até {NOME_MAX} letras.",
            },
        )
    return limpo


async def nome_repetido(session: AsyncSession, nome: str, menos: str | None = None) -> bool:
    stmt = select(Plataforma.codigo).where(func.lower(Plataforma.nome) == nome.lower())
    if menos is not None:
        stmt = stmt.where(Plataforma.codigo != menos)
    return (await session.execute(stmt.limit(1))).first() is not None


async def aceitar_codigo_nos_enums(session: AsyncSession, codigo: str) -> None:
    """Os enums do banco que guardam o código da plataforma passam a aceitar o código novo
    (stores.marketplace e pricing_accounts.platform; no pricing_platform o ml é 'mercadolivre').
    Na mesma transação da inclusão: se ela desfaz, o valor sai junto. O código só tem a-z e 0-9."""
    if not re.fullmatch(r"[a-z0-9]+", codigo):
        raise ValueError("codigo_invalido")
    await session.execute(text(f"ALTER TYPE marketplace ADD VALUE IF NOT EXISTS '{codigo}'"))
    if codigo != "ml":
        await session.execute(
            text(f"ALTER TYPE pricing_platform ADD VALUE IF NOT EXISTS '{codigo}'")
        )


async def liberar_nas_empresas(session: AsyncSession, codigo: str) -> None:
    """M-757 (Prévia 144, 12/12/2026): "Plataforma nova = coluna nova com '+' em cada empresa".
    `companies.enabled_marketplaces` é a lista do que está LIBERADO para a empresa (o "×" vermelho
    da Empresas é a plataforma fora dela); a plataforma recém-incluída entra liberada em todas, na
    mesma transação da inclusão. Quem quiser bloquear numa empresa clica no "+" › bloquear, como
    nas outras. Empresa que já tem o código fica como está."""
    from sqlalchemy import update

    from app.models import Company

    await session.execute(
        update(Company)
        .where(~Company.enabled_marketplaces.any(codigo))
        .values(enabled_marketplaces=func.array_append(Company.enabled_marketplaces, codigo))
    )


@dataclass
class UsoPlataforma:
    contas: int = 0
    empresas: int = 0
    celulares: int = 0
    pedidos: int = 0

    @property
    def em_uso(self) -> bool:
        return bool(self.contas or self.empresas or self.celulares or self.pedidos)

    def texto(self) -> str:
        """"3 contas, 2 empresas, 1 número de celular e 40 pedidos" (só o que tem)."""
        partes = []
        for n, um, varios in (
            (self.contas, "conta", "contas"),
            (self.empresas, "empresa", "empresas"),
            (self.celulares, "número de celular", "números de celular"),
            (self.pedidos, "pedido", "pedidos"),
        ):
            if n:
                partes.append(f"{n} {um if n == 1 else varios}")
        if len(partes) <= 1:
            return "".join(partes)
        return ", ".join(partes[:-1]) + " e " + partes[-1]


def _apelidos(codigo: str) -> list[str]:
    return ["ml", "mercadolivre", "mercado livre"] if codigo == "ml" else [codigo]


async def uso_da_plataforma(session: AsyncSession, codigo: str) -> UsoPlataforma:
    """Quem usa a plataforma (a exclusão fica bloqueada enquanto houver): contas de Cadastros ›
    Contas (ativas e arquivadas), empresas com conta nela (Cadastros › Empresas), números de
    celular ligados a uma conta dela (Cadastros › Contas › Celular) e pedidos dela (os da
    Conciliação, conciliacao_pedidos)."""
    row = (
        await session.execute(
            text(
                """
                SELECT
                  (SELECT count(*) FROM store_info
                    WHERE lower(btrim(platform)) = ANY(:apelidos)) AS contas,
                  (SELECT count(DISTINCT company_id) FROM stores
                    WHERE marketplace::text = :codigo) AS empresas,
                  (SELECT count(DISTINCT c.id) FROM cadastros c
                    JOIN cadastros_stores cs ON cs.cadastro_id = c.id
                    JOIN stores s ON s.id = cs.store_id
                    WHERE c.tipo::text = 'fone' AND s.marketplace::text = :codigo) AS celulares,
                  (SELECT count(*) FROM conciliacao_pedidos
                    WHERE platform::text = :codigo) AS pedidos
                """
            ),
            {"apelidos": _apelidos(codigo), "codigo": codigo},
        )
    ).one()
    return UsoPlataforma(
        contas=row.contas, empresas=row.empresas, celulares=row.celulares, pedidos=row.pedidos
    )
