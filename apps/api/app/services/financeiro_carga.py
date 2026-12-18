"""M-726 e M-727: a carga inicial do Financeiro. SÓ SIMULA por padrão.

Passo 1 (M-726): os cadastros de Fornecedor e Cliente. Passo 2 (M-727): as contas das telas antigas
(Contas a pagar = `faturas`; Contas a receber = `financeiro_contas_a_receber`) copiadas para
Financeiro › Contas (`financeiro_contas`). As tabelas antigas ficam como estão.

O texto do pedido (Prévia 137): "o Fornecedor começa com os nomes que já estão na Contas a pagar
(coluna Serviço), no nome curto. O nome curto é o texto antes de ' - ' ('company hero - endereço
fiscal' vira 'company hero', 'higgsfield - 3 planos' vira 'higgsfield') (...) O Cliente começa com
os nomes da Contas a receber. Os demais campos ficam vazios. Não inventar dados."

Regras daqui:
- nome curto = o texto antes do PRIMEIRO " - " (com os espaços), sem os espaços das pontas; sem
  " - ", o Serviço inteiro;
- o mesmo nome com outra caixa ("Mega" e "mega") é UM fornecedor: fica a grafia que aparece em mais
  linhas (empate: a primeira em ordem alfabética, maiúscula antes);
- Serviço vazio não cria nada (aparece em "vazios");
- nome que já está no cadastro (sem diferença de caixa) não é criado de novo (rodar duas vezes não
  cria nada);
- depois que a carga já gravou uma vez (`carga_ja_rodou`, uma marca só para os dois passos: o
  evento do `--gravar` no Histórico, que o desfazer e a tela não apagam — fica os 365 dias do
  Histórico —, ou o que sobrou dela: cadastro com `origem = 'carga_m726'` ou conta copiada), nome
  que falta NÃO é recriado: foi
  apagado ou renomeado na tela ("hostinguer" → "Hostinger Ltda") ou tirado pelo desfazer, e
  recriar faria um cadastro repetido. Aparece como "pulado" na simulação; `--de-novo` cria mesmo
  assim (todos os que faltam, inclusive os renomeados: conferir antes);
- Contas a receber: o Cliente é o Pagador, inteiro (o nome curto é só do Fornecedor, como o pedido
  diz). Conta sem Pagador não cria Cliente (a Descrição não é nome de ninguém: aparece em "vazios");
- o que a carga cria fica com `origem = 'carga_m726'`. O desfazer só apaga esses, e só os que
  ninguém mexeu: sem uso, nunca editados (`updated_at = created_at`) e com todos os outros campos
  vazios. O que a equipe já preencheu fica.

M-727, o texto do pedido: "As 24 da Contas a pagar são SÓ CONTAS (...) todas ficam com Parcela '—'.
Serviço vira Fornecedor com o nome curto (antes de ' - '). O resto do Serviço vai no começo da
Observação, seguido dos Detalhes. Ex.: 'endereço fiscal:' + 'atlas - tatuapé (SP)'; higgsfield fica
com '3 planos'. Vencimento e Valor iguais. Plano e Status não passam. Centro de custo e Emissão
ficam '—' (...) A Contas a receber migra do mesmo jeito para a aba Receber, com o Cliente."
Regras daqui:
- a conta copiada guarda o MESMO id da linha antiga (o aviso de vencimento já dado não se repete;
  rodar duas vezes não copia de novo) e `origem` = 'fatura' ou 'conta_a_receber';
- depois que a carga já gravou uma vez (a mesma marca), a conta antiga que não está mais na Contas
  nova NÃO é copiada de novo: foi apagada na tela (paga, por exemplo) ou pelo desfazer. Aparece
  como "pulada" na simulação; `--de-novo` copia mesmo assim;
- Observação da fatura = "resto do Serviço: Detalhes" (os Detalhes com as quebras de linha); só um
  dos dois, ele sozinho; nenhum, vazia. Da conta a receber = a Descrição (o Pagador vira o Cliente;
  a data de recebimento não passa, como o Status: a simulação avisa a conta já recebida, que entra
  em aberto na aba Receber);
- Observação com mais de 2.000 caracteres (o limite da tela nova) não é copiada (aparece como
  problema na simulação);
- o valor passa como está: a Pagar aceita zero e negativo (crédito), como a Contas a pagar de antes;
  na Receber, valor vazio, zero ou negativo não é copiado (aparece como problema na simulação; a
  Contas a receber de antes já não aceitava, então hoje não há nenhum);
- o desfazer apaga primeiro as contas copiadas que ninguém editou e depois os cadastros que ficaram
  sem uso.

Quem roda: scripts/financeiro_carga.py (simula por padrão; --gravar grava; --desfazer mostra o que
sairia e --desfazer --gravar apaga), depois do OK do Eduardo. O que grava vai para o Histórico como
"Sistema" (app/historico/sistema.py).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import and_, any_, delete, exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico.sistema import NOME_SISTEMA, VIA_SISTEMA
from app.models import ContaAReceber, Fatura, HistoricoEvento
from app.models.equipe import Equipe
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroConta
from app.models.pricing_tarefa import AREA_CONTAS, PricingTarefa
from app.services import financeiro_agentes

ORIGEM_CARGA = "carga_m726"
ORIGEM_FATURA = "fatura"
ORIGEM_RECEBER = "conta_a_receber"
ORIGENS_COPIA = (ORIGEM_FATURA, ORIGEM_RECEBER)
# O evento que o `--gravar` deixa no Histórico (scripts/financeiro_carga.py): a marca de "já rodou"
# que nada apaga (o do desfazer é "Carga do Financeiro desfeita: …", que não começa assim).
ROTA_CARGA = "/api/financeiro/contas"
ACAO_CARGA = "Carga do Financeiro: "
SEPARADOR = " - "


def nome_curto(texto: str | None) -> tuple[str, str]:
    """(nome curto, o resto): 'company hero - endereço fiscal' → ('company hero', 'endereço
    fiscal'); sem ' - ', (texto, '')."""
    t = (texto or "").strip()
    antes, sep, depois = t.partition(SEPARADOR)
    return antes.strip(), depois.strip() if sep else ""


def _grafia(contagem: Counter[str]) -> str:
    """A grafia que aparece em mais linhas; empate: a primeira em ordem (maiúscula antes)."""
    return sorted(contagem.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


@dataclass
class Nome:
    papel: str
    nome: str
    linhas: int
    grafias: list[str]
    origens: list[str]
    ja_existe: bool = False
    pulado: bool = False  # a carga já rodou e o nome não está mais no cadastro: não recria


@dataclass
class PlanoAgentes:
    nomes: list[Nome] = field(default_factory=list)
    vazios: list[str] = field(default_factory=list)

    @property
    def criar(self) -> list[Nome]:
        return [n for n in self.nomes if not n.ja_existe and not n.pulado]


def planejar_agentes(
    servicos: list[str | None],
    receber: list[tuple[str | None, str | None]],
    existentes: dict[str, set[str]],
    ja_rodou: bool = False,
) -> PlanoAgentes:
    """O plano da carga, sem banco: `servicos` = a coluna Serviço de cada fatura; `receber` =
    (pagador, descrição) de cada conta a receber; `existentes` = papel → nomes já cadastrados (em
    minúsculas); `ja_rodou` = a carga já gravou antes (o nome que falta fica "pulado")."""
    plano = PlanoAgentes()
    # (papel, o texto do nome, como chamar a linha se o nome vier vazio)
    fontes: list[tuple[str, str | None, str]] = [
        ("fornecedor", s, "Serviço em branco") for s in servicos
    ]
    for pagador, descricao in receber:
        fontes.append(("cliente", pagador, f"conta a receber “{descricao}” sem Pagador"))
    grupos: dict[tuple[str, str], tuple[Counter[str], list[str]]] = {}
    for papel, texto, rotulo in fontes:
        # Fornecedor: o nome curto (antes de " - "); Cliente: o Pagador inteiro.
        curto = nome_curto(texto)[0] if papel == "fornecedor" else (texto or "").strip()
        if not curto:
            plano.vazios.append(f"{papel}: {rotulo}")
            continue
        contagem, origens = grupos.setdefault((papel, curto.lower()), (Counter(), []))
        contagem[curto] += 1
        if texto and texto.strip() not in origens:
            origens.append(texto.strip())
    for (papel, chave), (contagem, origens) in sorted(grupos.items()):
        plano.nomes.append(
            Nome(
                papel=papel,
                nome=_grafia(contagem),
                linhas=sum(contagem.values()),
                grafias=sorted(contagem),
                origens=origens,
                ja_existe=chave in existentes.get(papel, set()),
            )
        )
    for n in plano.nomes:
        n.pulado = ja_rodou and not n.ja_existe
    return plano


async def carga_ja_rodou(session: AsyncSession) -> bool:
    """A carga já gravou antes: o evento do `--gravar` no Histórico OU o que sobrou dela (um
    cadastro dela, uma conta copiada). O evento é o que vale depois do desfazer que tira tudo, ou
    da equipe que apaga todas as contas copiadas (pagas): sem ele, a conta paga voltaria em aberto.
    UMA marca para os dois passos, lida UMA vez antes de gravar (ver `planejar`): o passo 1 grava
    cadastros com a origem da carga, e reler a marca depois dele pularia as contas da rodada."""
    evento = exists().where(
        HistoricoEvento.rota == ROTA_CARGA,
        HistoricoEvento.via == VIA_SISTEMA,
        HistoricoEvento.ator_nome == NOME_SISTEMA,
        HistoricoEvento.acao.startswith(ACAO_CARGA, autoescape=True),
        HistoricoEvento.n_alteracoes > 0,
    )
    cadastro = exists().where(FinanceiroAgente.origem == ORIGEM_CARGA)
    conta = exists().where(FinanceiroConta.origem.in_(ORIGENS_COPIA))
    return bool(await session.scalar(select(evento | cadastro | conta)))


async def planejar(
    session: AsyncSession, de_novo: bool = False
) -> tuple[PlanoAgentes, list[Copia]]:
    """Os dois passos, com a mesma marca de "já rodou" (`de_novo` = como se nunca tivesse rodado:
    recria os nomes e copia as contas que faltam)."""
    ja_rodou = False if de_novo else await carga_ja_rodou(session)
    agentes = await ler_plano_agentes(session, ja_rodou=ja_rodou)
    return agentes, await ler_plano_contas(session, ja_rodou=ja_rodou)


async def ler_plano_agentes(session: AsyncSession, *, ja_rodou: bool) -> PlanoAgentes:
    servicos = list((await session.scalars(select(Fatura.servico))).all())
    receber = [
        (p, d)
        for p, d in (
            await session.execute(select(ContaAReceber.pagador, ContaAReceber.descricao))
        ).all()
    ]
    # M-1099 (18/12/2026): o nome não se repete na tabela inteira (o Parceiro, sem papel): o nome
    # que já existe vale para os dois papéis do plano.
    todos = {nome.lower() for nome in (await session.scalars(select(FinanceiroAgente.nome))).all()}
    existentes: dict[str, set[str]] = {"fornecedor": todos, "cliente": todos}
    return planejar_agentes(servicos, receber, existentes, ja_rodou)


async def gravar_agentes(session: AsyncSession, plano: PlanoAgentes) -> int:
    """Cria os nomes que faltam (só o nome; o resto vazio). Devolve quantos criou de fato."""
    criados = 0
    for n in plano.criar:
        r = await session.execute(
            insert(FinanceiroAgente)
            # M-985: grava em minúsculas; o plano continua mostrando a grafia lida. M-1099: o papel
            # fica só como informação; o nome é único na tabela inteira (lower(nome)).
            .values(papel=n.papel, nome=n.nome.lower(), origem=ORIGEM_CARGA)
            .on_conflict_do_nothing(index_elements=[func.lower(FinanceiroAgente.nome)])
            .returning(FinanceiroAgente.id)
        )
        if r.scalar_one_or_none() is not None:
            criados += 1
    return criados


def _intocado():
    """A linha da carga que ninguém mexeu: nunca editada e com tudo vazio além do nome."""
    return and_(
        FinanceiroAgente.origem == ORIGEM_CARGA,
        FinanceiroAgente.updated_at == FinanceiroAgente.created_at,
        *(
            getattr(FinanceiroAgente, campo).is_(None)
            for campo in (
                "tipo_pessoa",
                "documento",
                "inscricao_estadual",
                "endereco",
                "email",
                "telefone",
                "contato",
            )
        ),
    )


# ---------------------------------------------------------------- passo 2 (M-727): as contas


def observacao_da_fatura(servico: str | None, detalhes: str | None) -> str | None:
    """ "company hero - endereço fiscal" + "atlas - tatuapé (SP)" → "endereço fiscal: atlas -
    tatuapé (SP)"; "higgsfield - 3 planos" sem Detalhes → "3 planos"."""
    resto = nome_curto(servico)[1]
    det = (detalhes or "").strip()
    if resto and det:
        return f"{resto}: {det}"
    return resto or det or None


@dataclass
class Copia:
    id: UUID
    tipo: str
    agente: str | None
    observacao: str | None
    vencimento: date
    valor: Decimal | None
    origem: str
    ja_existe: bool = False
    problema: str | None = None
    pulada: bool = False  # a cópia já rodou e a conta não está mais na Contas: não copia de novo
    aviso: str | None = None  # copia, mas o Eduardo precisa ver (ex.: conta já recebida)

    @property
    def copiar(self) -> bool:
        return not self.ja_existe and self.problema is None and not self.pulada


OBSERVACAO_MAX = 2000  # o mesmo limite da tela nova (schemas/financeiro_contas.Observacao)


def planejar_contas(
    faturas: list[tuple[UUID, str | None, str | None, Decimal | None, date]],
    receber: list[tuple[UUID, str | None, str | None, Decimal | None, date, date | None]],
    ja_copiadas: set[UUID],
    ja_rodou: bool = False,
) -> list[Copia]:
    """As contas a copiar, sem banco: `faturas` = (id, serviço, detalhes, valor, vencimento);
    `receber` = (id, pagador, descrição, valor, vencimento, data de recebimento); `ja_copiadas` =
    ids que já estão na Contas nova; `ja_rodou` = a cópia já gravou antes (a conta que falta fica
    "pulada")."""
    copias: list[Copia] = []
    for id_, servico, detalhes, valor, venc in faturas:
        copias.append(
            Copia(
                id_,
                "pagar",
                nome_curto(servico)[0] or None,
                observacao_da_fatura(servico, detalhes),
                venc,
                valor,
                ORIGEM_FATURA,
            )
        )
    for id_, pagador, descricao, valor, venc, recebida in receber:
        copias.append(
            Copia(
                id_,
                "receber",
                (pagador or "").strip() or None,
                (descricao or "").strip() or None,
                venc,
                valor,
                ORIGEM_RECEBER,
                aviso=(
                    f"já recebida em {recebida.strftime('%d/%m/%Y')}: entra em aberto na Receber "
                    "(o Recebimento não passa)"
                    if recebida
                    else None
                ),
            )
        )
    for c in copias:
        c.ja_existe = c.id in ja_copiadas
        c.pulada = ja_rodou and not c.ja_existe
        # A Pagar aceita zero e negativo (crédito), como antes; a Receber de antes já não tinha.
        if c.tipo == "receber" and (c.valor is None or c.valor <= 0):
            c.problema = "valor vazio, zero ou negativo: a Receber só aceita valor maior que zero"
        elif c.observacao and len(c.observacao) > OBSERVACAO_MAX:
            c.problema = (
                f"Observação com {len(c.observacao)} caracteres: a tela nova aceita até "
                f"{OBSERVACAO_MAX}"
            )
    return copias


async def ler_plano_contas(session: AsyncSession, *, ja_rodou: bool) -> list[Copia]:
    faturas = [
        tuple(r)
        for r in (
            await session.execute(
                select(
                    Fatura.id, Fatura.servico, Fatura.detalhes, Fatura.valor, Fatura.data_vencimento
                ).order_by(Fatura.data_vencimento, Fatura.servico, Fatura.id)
            )
        ).all()
    ]
    receber = [
        tuple(r)
        for r in (
            await session.execute(
                select(
                    ContaAReceber.id,
                    ContaAReceber.pagador,
                    ContaAReceber.descricao,
                    ContaAReceber.valor,
                    ContaAReceber.vencimento,
                    ContaAReceber.data_recebimento,
                ).order_by(ContaAReceber.vencimento, ContaAReceber.id)
            )
        ).all()
    ]
    ja = set((await session.scalars(select(FinanceiroConta.id))).all())
    return planejar_contas(faturas, receber, ja, ja_rodou)  # type: ignore[arg-type]


async def gravar_contas(session: AsyncSession, copias: list[Copia]) -> int:
    """Copia as contas que faltam (depois do passo 1: o Fornecedor/Cliente já existe). Devolve
    quantas copiou de fato. Cadastro que não existe = erro (nada é gravado)."""
    # M-1099: o cadastro pelo nome só (o Parceiro, sem papel).
    ids = {
        nome.lower(): id_
        for id_, nome in (
            await session.execute(select(FinanceiroAgente.id, FinanceiroAgente.nome))
        ).all()
    }
    copiadas = 0
    for c in copias:
        if not c.copiar:
            continue
        agente_id = None
        if c.agente:
            agente_id = ids.get(c.agente.lower())
            if agente_id is None:
                raise RuntimeError(
                    f"Cadastro não encontrado para a conta {c.id}: {c.agente!r} (apagado ou"
                    " renomeado depois da carga? Nada foi gravado. --de-novo recria TODOS os nomes"
                    " que faltam, inclusive os renomeados: conferir antes)"
                )
        r = await session.execute(
            insert(FinanceiroConta)
            .values(
                id=c.id,
                tipo=c.tipo,
                agente_id=agente_id,
                observacao=c.observacao,
                vencimento=c.vencimento,
                valor=c.valor,
                parcela_tipo="so_conta",
                origem=c.origem,
            )
            .on_conflict_do_nothing(index_elements=[FinanceiroConta.id])
            .returning(FinanceiroConta.id)
        )
        if r.scalar_one_or_none() is not None:
            copiadas += 1
    return copiadas


# ---------------------------------------------------------------- desfazer (os dois passos)


def _conta_intocada():
    return and_(
        FinanceiroConta.origem.in_(ORIGENS_COPIA),
        FinanceiroConta.updated_at == FinanceiroConta.created_at,
    )


@dataclass
class PlanoDesfazer:
    sair: list[tuple[str, str]] = field(default_factory=list)  # (papel, nome)
    ficam: list[tuple[str, str, str]] = field(default_factory=list)  # (papel, nome, motivo)
    ids: list[Any] = field(default_factory=list)
    contas_sair: list[str] = field(default_factory=list)
    contas_ficam: list[tuple[str, str]] = field(default_factory=list)  # (conta, motivo)
    contas_ids: list[Any] = field(default_factory=list)


async def planejar_desfazer(session: AsyncSession) -> PlanoDesfazer:
    """O que o desfazer apagaria (só lê). Contas: as copiadas que ninguém editou. Cadastros: os da
    carga, intocados e sem uso (sem contar as contas que saem junto). O resto fica, com o
    motivo."""
    plano = PlanoDesfazer()
    contas = (
        await session.execute(
            select(
                FinanceiroConta.id,
                FinanceiroConta.tipo,
                FinanceiroConta.agente_id,
                FinanceiroAgente.nome,
                FinanceiroConta.vencimento,
                FinanceiroConta.updated_at == FinanceiroConta.created_at,
            )
            .outerjoin(FinanceiroAgente, FinanceiroAgente.id == FinanceiroConta.agente_id)
            .where(FinanceiroConta.origem.in_(ORIGENS_COPIA))
            .order_by(FinanceiroConta.tipo, FinanceiroConta.vencimento, FinanceiroConta.id)
        )
    ).all()
    saem_do_agente: Counter[Any] = Counter()
    for id_, tipo, agente_id, nome, venc, intocada in contas:
        texto = f"{tipo} · {nome or '—'} · {venc.strftime('%d/%m/%Y')}"
        if intocada:
            plano.contas_sair.append(texto)
            plano.contas_ids.append(id_)
            if agente_id is not None:
                saem_do_agente[agente_id] += 1
        else:
            plano.contas_ficam.append((texto, "editada pela equipe"))
    intocados = set((await session.scalars(select(FinanceiroAgente.id).where(_intocado()))).all())
    linhas = (
        await session.execute(
            select(FinanceiroAgente.id, FinanceiroAgente.papel, FinanceiroAgente.nome)
            .where(FinanceiroAgente.origem == ORIGEM_CARGA)
            .order_by(FinanceiroAgente.papel, func.lower(FinanceiroAgente.nome))
        )
    ).all()
    for id_, papel, nome in linhas:
        # M-728: as tarefas da Contas › Gerente que marcam o cadastro também seguram (sem FK).
        # M-946: as equipes de venda de que ele é o Fornecedor também (chave RESTRICT).
        n_contas, *outros = await financeiro_agentes.usos_por_tipo(session, id_)
        n_contas -= saem_do_agente[id_]
        if n_contas or any(outros):
            texto = financeiro_agentes.texto_dos_usos(n_contas, *outros)
            plano.ficam.append((papel, nome, texto))
        elif id_ not in intocados:
            plano.ficam.append((papel, nome, "editado pela equipe"))
        else:
            plano.sair.append((papel, nome))
            plano.ids.append(id_)
    return plano


async def desfazer(session: AsyncSession, plano: PlanoDesfazer) -> tuple[int, int]:
    """Apaga o que o plano listou, conferindo de novo na hora: primeiro as contas (intocadas),
    depois os cadastros (intocados e sem nenhuma conta). Devolve (contas, cadastros) apagados."""
    contas = 0
    if plano.contas_ids:
        r = await session.execute(
            delete(FinanceiroConta)
            .where(FinanceiroConta.id.in_(plano.contas_ids), _conta_intocada())
            .returning(FinanceiroConta.id)
        )
        contas = len(r.scalars().all())
    cadastros = 0
    if plano.ids:
        # M-728: trava os cadastros (FOR UPDATE, na ordem do id) ANTES do DELETE. Quem grava ao mesmo
        # tempo uma tarefa da Contas › Gerente marcando um deles (FOR KEY SHARE) termina primeiro, e
        # o DELETE, um comando novo com uma foto nova do banco, já vê a tarefa e deixa o cadastro.
        # Sem a trava, o DELETE conferia a foto de antes e só esperava a linha: apagava o marcado.
        await session.execute(
            select(FinanceiroAgente.id)
            .where(FinanceiroAgente.id.in_(plano.ids))
            .order_by(FinanceiroAgente.id)
            .with_for_update()
        )
        r = await session.execute(
            delete(FinanceiroAgente)
            .where(
                FinanceiroAgente.id.in_(plano.ids),
                _intocado(),
                ~exists().where(FinanceiroConta.agente_id == FinanceiroAgente.id),
                # M-728: nem o marcado numa tarefa da Contas › Gerente (`agente_ids`, sem FK).
                ~exists().where(
                    PricingTarefa.area == AREA_CONTAS,
                    FinanceiroAgente.id == any_(PricingTarefa.agente_ids),
                ),
                # M-946: nem o Fornecedor de uma equipe (a chave RESTRICT derrubaria o DELETE todo).
                ~exists().where(Equipe.fornecedor_id == FinanceiroAgente.id),
            )
            .returning(FinanceiroAgente.id)
        )
        cadastros = len(r.scalars().all())
    return contas, cadastros
