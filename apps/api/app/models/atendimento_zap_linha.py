"""Os 36 telefones do Zap (M-855 S, Harry 13/12/2026, Prévia 152; migration 0639).

Cadastros › Atendimento › Zap passa a mostrar TODOS os telefones de Cadastros › Contas › Celular
(cadastros tipo fone), ligados pelo número (só dígitos), com ou sem a Meta. Esta tabela guarda o
que é do DaVinci para cada telefone: o nome (a "Conta", minúscula, única — vazio repete), o símbolo
(imagem própria; sem ela vale o desenho do WhatsApp) e o resultado do último envio da foto do perfil
à Meta (M-861, só com a chave `zap_foto_perfil_ativo` ligada).

Uma linha por telefone (`telefone` único). Ela nasce sozinha quando o telefone aparece no Celular
(services/atendimento/zap_linhas.sincronizar) e NUNCA é apagada por sair do Celular: "nenhum dos
23 sai". O `id` da linha de um número ligado à Meta é o MESMO id do `atendimento_zap_numeros`
(a carga da 0639 cria assim), então `/api/atendimento/zap/numeros/{id}/...` vale para os 36.

Nada aqui fala com a Meta: o nome e o símbolo são só do DaVinci.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Index, LargeBinary, String, Text, func, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

# O estado do último envio da foto do perfil (M-861). NULL = nunca enviado.
FOTO_ENVIANDO = "enviando"
FOTO_ENVIADA = "enviada"
FOTO_ERRO = "erro"


class AtendimentoZapLinha(Base, TimestampMixin):
    __tablename__ = "atendimento_zap_linhas"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    # Só dígitos, como o `codigo` do Celular ("11951090424").
    telefone: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    # A Conta: minúscula; NULL = sem nome ("—"). Única sem caixa (índice parcial abaixo).
    nome: Mapped[str | None] = mapped_column(String(120), nullable=True)
    simbolo: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    simbolo_mime: Mapped[str | None] = mapped_column(String(64), nullable=True)
    simbolo_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # M-861: o último envio da foto do perfil (estado, quando deu certo, a mensagem da Meta).
    foto_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    foto_enviada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    foto_tentativa_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    foto_mensagem: Mapped[str | None] = mapped_column(Text, nullable=True)


Index(
    "uq_atendimento_zap_linhas_nome",
    func.lower(AtendimentoZapLinha.nome),
    unique=True,
    postgresql_where=text("nome IS NOT NULL"),
)
