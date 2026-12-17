"""Gravação das lives da Shopee e do TikTok (Eduardo, 03/11/2026).

"gravar as lives que pessoas reais vão fazer, para medir o padrão de uma boa
live" — e, mais tarde, virar persona de IA. Por enquanto só gente de verdade
apresenta: alguém cadastra a live em Marketing › Lives com o link de
compartilhar, e o robô do Mac mini (~/Desktop/lives-gravador) pega as que estão
aguardando, grava o stream inteiro com ffmpeg e conta como foi.

O vídeo fica NO MAC (o caminho vai em `arquivo`): uma live de 2 h passa de
1 GB, e o servidor não precisa dele pra nada por enquanto. `metricas` é o
resumo que o robô junta durante a live (espectadores, curtidas, comentários,
produtos fixados) e, depois, o que sair da transcrição.

Ciclo: aguardando → gravando → gravada | erro. Só o robô muda o status; a tela
só cria, edita os campos de cadastro e apaga o que ainda não começou.

M-997 (Prévia 177, 17/12/2026; migração 0682):
- `link_mega`: o vídeo da live no MEGA. O gravador do Mac mini manda sozinho (também
  depois de "gravada"); a tela só grava enquanto o gravador não mandou.
- `metricas_manual`: o que a pessoa preencheu à mão na janela (espectadores_media,
  total_espectadores, seguidores_ganhos, inicio_em, fim_em, duracao_s e link_mega). O
  número vai também para `metricas`, na mesma chave; quando o robô manda `metricas`, a
  chave que ele manda com valor vence e a que ele não manda (ou manda vazia) fica a
  manual. É por ela que se sabe o que "veio da plataforma" (o valor de hoje é outro que o
  manual) e o que a pessoa ainda pode mudar.
- `produtos_codigos`: os produtos Simples do Estoque escolhidos, pelo código SEM a tag
  (["dg082", "dg017"]); `produtos_descricoes` guarda a Descrição de cada um no dia em que
  foi escolhido ({"dg082": "…"}), para mostrar mesmo se o produto mudar ou for excluído.
  O texto antigo `produtos` fica guardado (as lives de antes mostram ele).
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import DateTime

from app.models.base import Base, TimestampMixin

STATUS_AGUARDANDO = "aguardando"
STATUS_GRAVANDO = "gravando"
STATUS_GRAVADA = "gravada"
STATUS_ERRO = "erro"
STATUS_LIVE = (STATUS_AGUARDANDO, STATUS_GRAVANDO, STATUS_GRAVADA, STATUS_ERRO)

PLATAFORMAS_LIVE = ("shopee", "tiktok")


class MarketingLive(Base, TimestampMixin):
    __tablename__ = "marketing_lives"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    plataforma: Mapped[str] = mapped_column(String(16), nullable=False)
    link: Mapped[str] = mapped_column(Text, nullable=False)
    apresentador: Mapped[str | None] = mapped_column(Text, nullable=True)
    integration_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("integrations.id", ondelete="SET NULL"),
        nullable=True,
    )
    loja: Mapped[str | None] = mapped_column(Text, nullable=True)
    produtos: Mapped[str | None] = mapped_column(Text, nullable=True)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=STATUS_AGUARDANDO, index=True
    )
    # O que a plataforma diz da live (título, nome do canal, id da sala).
    titulo: Mapped[str | None] = mapped_column(Text, nullable=True)
    canal: Mapped[str | None] = mapped_column(Text, nullable=True)
    sala_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    inicio_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fim_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duracao_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    arquivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    tamanho_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    metricas: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    # M-997: o vídeo no MEGA, o que foi preenchido à mão e os produtos do Estoque.
    link_mega: Mapped[str | None] = mapped_column(Text, nullable=True)
    metricas_manual: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    produtos_codigos: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    produtos_descricoes: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Último sinal do robô sobre esta live (a tela mostra "parado há X min").
    robo_visto_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
