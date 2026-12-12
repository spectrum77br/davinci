"""Cadastros › Contas › Plataforma (M-756, Prévia 144, 11/12/2026; migration 0617).

O cadastro único das plataformas (marketplaces) do sistema: no lugar das listas fixas
(models/enums.py Marketplace/MARKETPLACES, composables/useMarketplaces.ts), quem monta opção,
coluna ou nome de plataforma lê daqui (services/plataformas.py; tela: composables/
usePlataformas.ts; ERP: erp_local/plataformas.py). Nasce com os 11 códigos de antes, na mesma
ordem: ml=ML, shopee=Shopee, amazon=Amazon, aliexpress=AliExpress, temu=Temu, tiktok=TikTok,
shein=Shein, magalu=Magalu, carrefour=Carrefour, netshoes=Netshoes, site=Site.

- `codigo`: a chave de tudo o que é gravado, comparado ou filtrado (contas, pedidos, ?plataforma=).
  Fixo: gerado do nome ao incluir (minúsculo, sem acento nem espaço) e nunca muda depois.
- `nome`: só o que aparece. Único sem olhar maiúsculas.
- `ordem`: a ordem do cadastro (colunas, abas, listas).
- `simbolo`/`simbolo_mime`/`simbolo_em` (M-783): a imagem enviada (bytes no banco, como o logo das
  Marcas), o tipo dela e quando foi trocada (vai no endereço, para o navegador não ficar com a
  velha). Sem imagem = o desenho de hoje (components/AtendimentoIconePlataforma.vue).

`EnumDePlataforma`: o tipo das colunas que guardam o código da plataforma num enum do banco
(stores.marketplace, pricing_accounts.platform). O enum do banco ganha o código novo quando a
plataforma é incluída (services/plataformas.aceitar_codigo_nos_enums); na leitura, código que não
está no enum fixo do Python vem como `CodigoPlataforma` (um str com `.value`/`.name`, como um membro
do enum) em vez de derrubar a consulta.
"""

from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import DateTime, Enum, Index, Integer, LargeBinary, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from app.models.base import Base

NOME_MAX = 40
CODIGO_MAX = 40


class Plataforma(Base):
    __tablename__ = "plataformas"
    __table_args__ = (Index("uq_plataformas_nome", text("lower(nome)"), unique=True),)

    codigo: Mapped[str] = mapped_column(String(CODIGO_MAX), primary_key=True)
    nome: Mapped[str] = mapped_column(String(NOME_MAX), nullable=False)
    ordem: Mapped[int] = mapped_column(Integer, nullable=False)
    # Só vem quando alguém pede (GET do símbolo): a lista não carrega as imagens.
    simbolo: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    simbolo_mime: Mapped[str | None] = mapped_column(Text, nullable=True)
    simbolo_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class CodigoPlataforma(str):
    """Código do cadastro de Plataforma que não é um dos membros do enum fixo do Python. Age como
    o membro: `str` igual ao código, com `.value` (o código) e `.name` (o código em maiúsculas)."""

    __slots__ = ()

    @property
    def value(self) -> str:
        return str.__str__(self)

    @property
    def name(self) -> str:
        return str.__str__(self).upper()


def como_plataforma(valor, enum_cls: type[enum.Enum]):
    """O membro do enum quando o código é dele; senão `CodigoPlataforma` (None fica None)."""
    if valor is None or isinstance(valor, enum_cls):
        return valor
    try:
        return enum_cls(valor)
    except ValueError:
        return CodigoPlataforma(valor)


class EnumDePlataforma(TypeDecorator):
    """O enum do banco (`nome`) com os valores do enum do Python (`enum_cls`), aceitando também
    código do cadastro fora dele (ver o topo do arquivo)."""

    impl = Enum
    cache_ok = True

    def __init__(self, enum_cls: type[enum.Enum], nome: str):
        self.enum_cls = enum_cls
        self.nome = nome
        super().__init__(
            enum_cls,
            name=nome,
            schema=None,
            create_type=False,
            values_callable=lambda x: [e.value for e in x],
            validate_strings=False,
        )

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return value.value if isinstance(value, enum.Enum | CodigoPlataforma) else str(value)

    def result_processor(self, dialect, coltype):
        enum_cls = self.enum_cls

        def process(value):
            return como_plataforma(value, enum_cls)

        return process
