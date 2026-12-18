"""Tabela de Preços › Tarefas e Resumo (M-218/M-221, 01/12/2026): o que as rotas recebem e
devolvem (`routers/pricing_tarefas.py`). As regras ficam em `services/precos_tarefas.py`.

Os corpos de criar e editar não travam valores aqui (vezes por dia, dia da semana, tipo de
cobrança, plataformas, centros): quem confere é o serviço, que recusa com 422 e uma frase curta em
pt-BR.

M-501 (05/12/2026): a tarefa tem um ou mais centros de custo (`segment_ids`). O `segment_id`
continua entrando e saindo, para a tela de antes não quebrar: na entrada, sozinho, vale como
lista de um; na saída, é o primeiro centro (A–Z pelo nome) gravado na tarefa.

M-504 (05/12/2026): a cobrança aceita também "nenhuma" e a tarefa ganha o Informativo
(`informativo_tipo`: "nenhum", "equipe" ou "usuario"; `informativo_usuario_id` só no "usuario").
Criar sem o campo = "nenhum"; editar sem o campo não mexe. A tela de antes não manda nem lê.

M-722 (10/12/2026): a tarefa da Marketing não tem centro (`segment_id` null e `segment_ids` vazio),
plataforma, conta nem cobrança: tem as marcas (`marca_ids`, ids de Cadastros › Marcas) e as redes
sociais (`redes`, os códigos). As outras áreas não mandam nem leem esses campos.

M-728 (10/12/2026): a tarefa da Contas (Financeiro › Contas › Gerente) não tem o centro da Vendas,
plataforma nem conta: tem os centros de custo do CADASTRO (`centro_custo_ids`, vários, opcional) e
o Agente (`agente_tipo`: "todos", "fornecedor" ou "cliente"; `agente_ids`: os marcados, vazio =
todos os do tipo). As outras áreas recebem as chaves novas com o padrão vazio ([] e "todos")."""

from datetime import datetime
from typing import Annotated, Any, Literal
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
    # M-501: o centro de custo da conta (`pricing_accounts.segment_id`), para o menu de contas
    # separado por centro. A tela de antes não lê.
    segment_id: UUID | None = None


class UsuarioDaCobrancaOut(BaseModel):
    id: UUID
    nome: str


class MarcaDaTarefaOut(BaseModel):
    """M-722: uma marca de Cadastros › Marcas (o nome de hoje; a tarefa guarda só o id)."""

    id: UUID
    nome: str


class CentroDaTarefaOut(BaseModel):
    """M-728: um centro de custo de Cadastros › Centro de custo (o nome de hoje)."""

    id: UUID
    nome: str


class AgenteDaTarefaOut(BaseModel):
    """M-728: um agente de Cadastros › Financeiro › Fornecedor / Cliente (`papel`: "fornecedor"
    ou "cliente"). M-1099: um Parceiro; o `papel` é só informação (vazio no parceiro novo)."""

    id: UUID
    nome: str
    papel: str | None = None


# M-728: o tipo do Agente da Contas (o serviço também confere, com a frase dele). M-1099: os três
# ainda entram (a tela antiga), mas o gravado é sempre "todos".
TipoAgenteIn = Literal["todos", "fornecedor", "cliente"]


class TarefaOut(BaseModel):
    id: UUID
    # O primeiro centro (A–Z pelo nome), gravado na tarefa só para compatibilidade (M-501).
    # M-722: null na Marketing (sem centro).
    segment_id: UUID | None = None
    # Os centros de custo da tarefa, A–Z pelo nome do centro (M-501). Sempre vem, com 1 ou mais
    # (M-722: vazio na Marketing).
    segment_ids: list[UUID]
    plataformas: list[str]
    contas: list[ContaDaTarefaOut]
    tarefa: str
    vezes_por_dia: int
    fim_de_semana: bool
    # 1x por semana (M-345): 0 = segunda … 6 = domingo; null = diária. Sempre vem.
    dia_da_semana: int | None = None
    cobranca_tipo: str
    cobranca_usuario: UsuarioDaCobrancaOut | None = None
    # M-504: o Informativo ("nenhum", "equipe" ou "usuario"). O usuário vem pelo id e, como o
    # da cobrança, com o nome; tipo "usuario" sem usuário = a pessoa foi apagada.
    informativo_tipo: str = "nenhum"
    informativo_usuario_id: UUID | None = None
    informativo_usuario: UsuarioDaCobrancaOut | None = None
    ativo: bool
    criado_em: datetime
    criado_por_nome: str | None = None
    ultimo_disparo_em: datetime | None = None
    # M-718 (10/12/2026): de qual Gerente é a tarefa ("vendas", "estoque"…).
    area: str = "vendas"
    # M-722: as marcas (as que ainda existem, A–Z) e as redes (códigos, na ordem das colunas).
    marcas: list[MarcaDaTarefaOut] = []
    redes: list[str] = []
    # M-728 (Contas): os ids GRAVADOS (os centros do cadastro e os agentes marcados, como estão na
    # tarefa) e, deles, os que ainda existem: os centros na ordem do cadastro e os agentes A–Z
    # pelo nome. Nas outras áreas, vazios e "todos".
    centro_custo_ids: list[UUID] = []
    centros_custo: list[CentroDaTarefaOut] = []
    agente_tipo: str = "todos"
    agente_ids: list[UUID] = []
    agentes: list[AgenteDaTarefaOut] = []


class TarefaCreate(BaseModel):
    # M-501: `segment_ids` (pelo menos um; repetido conta uma vez). Sem ele, o `segment_id`
    # sozinho vale como lista de um (a tela de antes). Os dois juntos: vale o `segment_ids`.
    segment_id: UUID | None = None
    segment_ids: list[UUID] | None = None
    plataformas: list[str] = []
    conta_ids: list[UUID] = []
    tarefa: str | None = None
    vezes_por_dia: int | None = None
    fim_de_semana: bool = False
    # Ausente = null (diária).
    dia_da_semana: DiaDaSemanaIn = None
    cobranca_tipo: str | None = None
    cobranca_usuario_id: UUID | None = None
    # M-504: ausente (ou null) = "nenhum".
    informativo_tipo: str | None = None
    informativo_usuario_id: UUID | None = None
    # M-718: o Gerente da tarefa nova; ausente (ou null) = a Vendas. Não muda na edição.
    area: str | None = None
    # M-722: só na Marketing (pelo menos uma de cada).
    marca_ids: list[UUID] | None = None
    redes: list[str] | None = None
    # M-728: só na Contas — os centros do cadastro (opcional; [] = nenhum), o tipo do Agente
    # (ausente = "todos") e os agentes marcados (vazio = todos os do tipo).
    centro_custo_ids: list[UUID] | None = None
    agente_tipo: TipoAgenteIn | None = None
    agente_ids: list[UUID] | None = None


class TarefaPatch(BaseModel):
    """Só os campos enviados mudam. Tirar uma plataforma tira as contas dela na mesma
    gravação. `dia_da_semana`: ausente não mexe; null volta a diária.

    M-501: os centros mudam com `segment_ids` (pelo menos um) ou, sem ele, com o `segment_id`
    sozinho (lista de um). Tirar um centro tira as contas dele na mesma gravação.

    M-504: `informativo_tipo` e `informativo_usuario_id` como a cobrança — ausente não mexe;
    tipo diferente de "usuario" limpa o usuário."""

    segment_id: UUID | None = None
    segment_ids: list[UUID] | None = None
    plataformas: list[str] | None = None
    conta_ids: list[UUID] | None = None
    tarefa: str | None = None
    vezes_por_dia: int | None = None
    fim_de_semana: bool | None = None
    dia_da_semana: DiaDaSemanaIn = None
    cobranca_tipo: str | None = None
    cobranca_usuario_id: UUID | None = None
    informativo_tipo: str | None = None
    informativo_usuario_id: UUID | None = None
    ativo: bool | None = None
    # M-722: só na Marketing.
    marca_ids: list[UUID] | None = None
    redes: list[str] | None = None
    # M-728: só na Contas. Trocar o tipo sem mandar os agentes tira os que não cabem no tipo novo.
    centro_custo_ids: list[UUID] | None = None
    agente_tipo: TipoAgenteIn | None = None
    agente_ids: list[UUID] | None = None


class PlataformaOpcao(BaseModel):
    valor: str
    rotulo: str


class EquipeDaCobranca(BaseModel):
    """O rodapé do menu Cobrança: quem recebe a parte de cada equipe pelo Threema."""

    equipe: int
    # M-932: o Nome do cadastro; None = o número não está no cadastro.
    nome: str | None = None
    nomes: list[str]


class TarefasOpcoesOut(BaseModel):
    plataformas: list[PlataformaOpcao]
    contas: list[ContaDaTarefaOut]
    usuarios: list[UsuarioDaCobrancaOut]
    equipes: list[EquipeDaCobranca]
    # M-722 (só na Marketing): as marcas ativas de Cadastros › Marcas (A–Z; quem vê a Marketing
    # não lê /api/marcas) e as redes sociais (código e nome, na ordem das colunas).
    marcas: list[MarcaDaTarefaOut] = []
    redes: list[PlataformaOpcao] = []
    # M-728 (só na Contas): os centros de Cadastros › Centro de custo (na ordem do cadastro) e os
    # agentes de Cadastros › Financeiro › Fornecedor e Cliente (A–Z): quem abre o Gerente da Contas
    # não lê /api/centros-custo nem /api/financeiro/agentes.
    centros_custo: list[CentroDaTarefaOut] = []
    agentes: list[AgenteDaTarefaOut] = []


class EquipeDoResumoOut(BaseModel):
    """M-928: uma equipe GRAVADA no disparo. `nome` = o Nome do cadastro de agora; None = o número
    não está mais no cadastro (equipe excluída)."""

    numero: int
    nome: str | None = None


class ResumoOut(BaseModel):
    id: UUID
    lote_id: UUID
    tarefa_id: UUID | None = None
    conta_id: UUID | None = None
    plataforma: str
    conta: str
    # Como na aba Contas: "2", "1 / 2" ou None (sem equipe) — a equipe GRAVADA no disparo.
    equipe: str | None = None
    # M-928: as mesmas equipes, uma a uma (número e Nome), em ordem numérica.
    equipes: list[EquipeDoResumoOut] = []
    tarefa: str
    executada_em: datetime
    modo: str
    resumo: str | None = None
    erro: bool
    erro_detalhe: str | None = None
    melhoria: str | None = None
    melhoria_por_nome: str | None = None
    melhoria_em: datetime | None = None
    # M-828 (13/12/2026): a Melhoria da equipe (a orientação ao gerente; a tela mostra esta, não a
    # `melhoria` antiga).
    melhoria_equipe: str | None = None
    melhoria_equipe_por_nome: str | None = None
    melhoria_equipe_em: datetime | None = None
    # M-718: a área da linha (a da tarefa no disparo).
    area: str = "vendas"
    # M-722 (Marketing): as marcas (nomes) e as redes (códigos) da tarefa da linha, de hoje.
    marcas: list[str] = []
    redes: list[str] = []
    # M-728 (Contas): o centro de custo (os nomes, ", ") e o Agente (o rótulo da coluna) da tarefa
    # da linha, de hoje.
    centro_custo: str | None = None
    agente: str | None = None


class ResumoListaOut(BaseModel):
    linhas: list[ResumoOut]
    # True = havia mais linhas que o teto (`services/precos_tarefas.TETO_RESUMO`).
    cortado: bool


class MelhoriaIn(BaseModel):
    melhoria: str | None = None


class MelhoriaEquipeIn(BaseModel):
    """M-828: a orientação da equipe na linha; vazia (ou só espaços) limpa."""

    melhoria_equipe: str | None = None
