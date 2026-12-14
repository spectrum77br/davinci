"""Schemas de Cadastros › Marketing › Redes sociais (M-720, 10/12/2026)."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict


class RedeCadastroIn(BaseModel):
    """Incluir e renomear: só o nome (o código é do servidor e nunca muda)."""

    nome: str


class RedeCadastroOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    codigo: str
    nome: str
    ordem: int
    ativo: bool
    # Quantas contas das marcas estão nesta rede (a janela da lixeira avisa antes de desligar).
    contas: int = 0
    # As 6 de hoje conectam e publicam; rede nova, não.
    conecta: bool = False
    # Incluir religou uma rede desligada (com o nome novo), em vez de criar outra.
    religada: bool = False
    # M-855: o endereço público do símbolo (com ?v=); None = sem imagem própria ("—" + Trocar).
    simbolo: str | None = None
