from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class MargemAuditOut(BaseModel):
    id: UUID
    created_at: datetime
    acao: str
    pedido_bling: str
    # Nº do pedido NA PLATAFORMA e o código da loja (shopee, mercadolivre…),
    # lidos do espelho pelo nº de hoje; null quando o pedido não está lá ou é
    # balcão/interno (a tela mostra o pedido_bling).
    pedido_plataforma: str | None = None
    plataforma: str | None = None
    bling_id: str | None = None
    sku: str | None = None
    valor_antigo: str | None = None
    valor_novo: str | None = None
    origem: str
    mudado_por: UUID | None = None
    mudado_por_nome: str | None = None


class MargemAuditPage(BaseModel):
    items: list[MargemAuditOut]
    total: int
    limit: int
    offset: int
