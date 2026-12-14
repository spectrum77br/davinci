"""Cadastros › Marketing › Redes sociais (M-720, 10/12/2026, Prévia 133): o cadastro das redes.

Pedido do dono: "crie um cadastro redes sociais (instagram, facebook, x (twitter), tiktok,
youtube, shopee video)"; as colunas de rede da "Marcas x redes sociais" (M-719, a antiga aba Redes
sociais, /cadastros/redes-sociais) passam a SEGUIR este cadastro: uma coluna por rede, na ordem
daqui; rede nova cria coluna; renomear muda o título.

Uma linha por rede:
- `codigo`: a chave ESTÁVEL que `redes_sociais.plataforma` guarda (as 6 de hoje são os valores de
  enums.RedeSocialPlataforma: instagram, facebook, twitter, tiktok, youtube, shopee). NUNCA muda:
  renomear troca só o `nome`. Rede nova ganha um código novo (o "slug" do nome, sem colidir).
- `nome`: o que a tela mostra ("X (Twitter)", "Shopee Vídeo").
- `ordem`: a ordem das colunas (as 6 de hoje 1–6; a nova vai para o fim).
- `ativo`: excluir NUNCA apaga — só desliga. Desligada some do cadastro e do Incluir de conta; a
  coluna na Marcas x redes sociais continua enquanto houver conta nela (marcada "desligada").

O que NÃO muda: o robô de postagem, os tokens, a Shopee Vídeo e o Atendimento continuam
escolhendo pelo código das 6 de hoje (services/marketing/postagens.PLATAFORMAS_SUPORTADAS,
shopee_video.PLATAFORMA_SHOPEE, atendimento/redes.PLATAFORMAS_REDE…) e não leem esta tabela:
desligar uma das 6 não tira nada do robô. Rede NOVA (código fora das 6) não conecta nem publica
(routers/redes_sociais.py recusa conectar e ligar a publicação automática nela).

Migration 0610_redes_sociais_cadastro (cria a tabela com as 6; nenhum UPDATE/DELETE em
`redes_sociais`).
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, LargeBinary, String, Text, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

# O código: o mesmo formato dos de hoje (minúsculas, números e "_"), até 32 (o tamanho de
# `redes_sociais.plataforma`).
CODIGO_MAX = 32
CODIGO_FORMATO = "^[a-z0-9_]{1,32}$"
NOME_MAX = 60


class RedeSocialCadastro(Base, TimestampMixin):
    __tablename__ = "redes_sociais_cadastro"
    __table_args__ = (
        CheckConstraint(f"codigo ~ '{CODIGO_FORMATO}'", name="codigo_formato"),
        CheckConstraint("length(btrim(nome)) > 0", name="nome_preenchido"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    codigo: Mapped[str] = mapped_column(String(CODIGO_MAX), nullable=False, unique=True)
    nome: Mapped[str] = mapped_column(Text, nullable=False)
    ordem: Mapped[int] = mapped_column(Integer, nullable=False)
    ativo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    # M-855 (13/12/2026, migration 0639): o símbolo da rede (Trocar/Tirar, como o do cadastro
    # Plataforma, M-783): bytes no banco, PNG/JPG/SVG até 200 KB. `simbolo_em` muda a cada troca
    # (o ?v= do endereço público).
    simbolo: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    simbolo_mime: Mapped[str | None] = mapped_column(String(64), nullable=True)
    simbolo_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
