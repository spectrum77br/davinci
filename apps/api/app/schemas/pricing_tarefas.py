"""Tabela de Preços › Tarefas e Resumo (M-218/M-221, 01/12/2026): o que as rotas recebem e
devolvem (`routers/pricing_tarefas.py`). As regras ficam em `services/precos_tarefas.py`.

Os corpos de criar e editar não travam valores aqui (vezes por dia, dia da semana, tipo de
cobrança, plataformas): quem confere é o serviço, que recusa com 422 e uma frase curta em pt-BR."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel
from pydantic.json_schema import WithJsonSchema

# 1x por semana (M-345): 0 = segunda … 6 = domingo; null = diária. Chega como veio, SEM a
# conversão do pydantic ("3", 3.0 e true virariam 3, 3 e 1): o serviço recusa com a frase dele.
DiaDaSemanaIn = Annotated[
    Any,
    WithJsonSchema({"anyOf": [{"type": "integer", "minimum": 0, "maximum": 6}, {"type": "null"}]}),
]


class ContaDaTarefaOut(BaseModel):
    id: UUID
    nome: str
    # Valor de PricingPlatform ('amazon', 'mercadolivre'...).
    plataforma: str
    # O rótulo da coluna Equipe da aba Contas: "1", "1 / 2" ou None (sem equipe).
    equipe: str | None = None


class UsuarioDaCobrancaOut(BaseModel):
    id: UUID
    nome: str


class TarefaOut(BaseModel):
    id: UUID
    segment_id: UUID
    plataformas: list[str]
    contas: list[ContaDaTarefaOut]
    tarefa: str
    vezes_por_dia: int
    fim_de_semana: bool
    # 1x por semana (M-345): 0 = segunda … 6 = domingo; null = diária. Sempre vem.
    dia_da_semana: int | None = None
    cobranca_tipo: str
    cobranca_usuario: UsuarioDaCobrancaOut | None = None
    ativo: bool
    criado_em: datetime
    criado_por_nome: str | None = None
    ultimo_disparo_em: datetime | None = None


class TarefaCreate(BaseModel):
    segment_id: UUID
    plataformas: list[str] = []
    conta_ids: list[UUID] = []
    tarefa: str | None = None
    vezes_por_dia: int | None = None
    fim_de_semana: bool = False
    # Ausente = null (diária).
    dia_da_semana: DiaDaSemanaIn = None
    cobranca_tipo: str | None = None
    cobranca_usuario_id: UUID | None = None


class TarefaPatch(BaseModel):
    """Só os campos enviados mudam (o `segment_id` não muda). Tirar uma plataforma tira as
    contas dela na mesma gravação. `dia_da_semana`: ausente não mexe; null volta a diária."""

    plataformas: list[str] | None = None
    conta_ids: list[UUID] | None = None
    tarefa: str | None = None
    vezes_por_dia: int | None = None
    fim_de_semana: bool | None = None
    dia_da_semana: DiaDaSemanaIn = None
    cobranca_tipo: str | None = None
    cobranca_usuario_id: UUID | None = None
    ativo: bool | None = None


class PlataformaOpcao(BaseModel):
    valor: str
    rotulo: str


class EquipeDaCobranca(BaseModel):
    """O rodapé do menu Cobrança: quem recebe a parte de cada equipe pelo Threema."""

    equipe: int
    nomes: list[str]


class TarefasOpcoesOut(BaseModel):
    plataformas: list[PlataformaOpcao]
    contas: list[ContaDaTarefaOut]
    usuarios: list[UsuarioDaCobrancaOut]
    equipes: list[EquipeDaCobranca]


class ResumoOut(BaseModel):
    id: UUID
    lote_id: UUID
    tarefa_id: UUID | None = None
    conta_id: UUID | None = None
    plataforma: str
    conta: str
    # Como na aba Contas: "2", "1 / 2" ou None (sem equipe) — a equipe GRAVADA no disparo.
    equipe: str | None = None
    tarefa: str
    executada_em: datetime
    modo: str
    resumo: str | None = None
    erro: bool
    erro_detalhe: str | None = None
    melhoria: str | None = None
    melhoria_por_nome: str | None = None
    melhoria_em: datetime | None = None


class ResumoListaOut(BaseModel):
    linhas: list[ResumoOut]
    # True = havia mais linhas que o teto (`services/precos_tarefas.TETO_RESUMO`).
    cortado: bool


class MelhoriaIn(BaseModel):
    melhoria: str | None = None
