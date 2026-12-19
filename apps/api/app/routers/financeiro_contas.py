"""M-727: Financeiro › Contas — abas Pagar e Receber (Prévia 137, 10/12/2026).

Uma tabela só (`financeiro_contas`), separada pelo tipo da rota (`pagar` | `receber`). Substitui
as telas Contas a pagar (/api/faturas) e Contas a receber (/api/financeiro/contas-a-receber): as
linhas de lá são copiadas pelo roteiro scripts/financeiro_carga.py, com o OK do Eduardo.

- GET    /api/financeiro/contas/vencendo-count  → a bolinha do menu Contas (só a Pagar);
- GET    /api/financeiro/contas/opcoes           → as listas da janela (M-1101: empresas,
  categorias ativas, contas financeiras ativas e parceiros ativos sem PIX);
- GET    /api/financeiro/contas/{tipo}           → as contas, mais perto do vencimento primeiro
  (M-1101: filtros opcionais de Empresa, Categoria, Centro de custo, Situação e estado);
- POST   /api/financeiro/contas/{tipo}/previa    → a lista que o Incluir vai lançar (não grava);
- POST   /api/financeiro/contas/{tipo}           → lança (uma ou várias, numa transação só);
- PATCH  /api/financeiro/contas/{tipo}/{id}      → edita UMA conta;
- DELETE /api/financeiro/contas/{tipo}/{id}      → exclui uma;
- POST   /api/financeiro/contas/{tipo}/excluir-varios → a lixeira (a peça da M-550);
- POST   /api/financeiro/contas/pagar/{id}/pago  → a baixa (o botão Pago, 15/12/2026);
- DELETE /api/financeiro/contas/pagar/{id}/pago  → desfaz a baixa.

A conta paga continua na lista (a tela separa Em aberto e Pagas), sai da bolinha e dos avisos e não
se edita nem se exclui: antes é preciso desfazer o Pago.

Quem vê e mexe (M-973, Prévia 172, dono 16/12/2026: "Tudo liberado"): o administrador e quem tem a
caixinha da aba no grupo (`financeiro_pagar` na Pagar, `financeiro_receber` na Receber;
services/contas_acesso.py). Ver = a lista e a prévia; Editar = incluir, editar, Pago e desfazer o
Pago; Excluir = excluir uma ou várias. A bolinha conta para quem vê a Pagar. A IA do Gerentão segue
sem PIX e com o Pago e o desfazer bloqueados (services/gerente_rotas).
Sem a senha extra das telas de antes (valuation_locked): decisão do Eduardo, 10/12/2026 — o
Valuation e as Empresas continuam com a delas.

M-1101 (Financeiro passo 3, 18/12/2026): a conta ganha Empresa, Categoria, Nº do documento, Mês de
referência, Conta financeira prevista e o id da origem, a Situação e o rótulo da origem (regras em
services/financeiro_contas.py). Aqui todos são opcionais; a M-1102 exige Empresa e Categoria só na
conta incluída à mão (o POST /{tipo}); a prévia, o editar e as junções não exigem.

M-1120 (Prévia 204, 19/12/2026), só na Pagar: o Pago recusa a conta sem Empresa, Categoria ou
Centro de custo (422 falta_obrigatorio; a conferência é services/financeiro_contas.
conferir_obrigatorios), e o Incluir à mão pede também o Centro de custo (422 centro_obrigatorio). As
contas seguem entrando sem eles pelas junções e pelo editar; desfazer o Pago não muda.
"""

from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps.auth import require_active_user
from app.models import Banco, Company, User
from app.models.financeiro_contas import (
    TIPO_ANTIGO,
    FinanceiroAgente,
    FinanceiroAgenteModelo,
    FinanceiroCategoria,
    FinanceiroCategoriaGrupo,
    FinanceiroCategoriaTipo,
    FinanceiroConta,
)
from app.schemas.financeiro_contas import (
    ContaIn,
    ContaOut,
    ContaPatch,
    OpcaoCategoria,
    OpcaoContaFinanceira,
    OpcaoEmpresa,
    OpcaoParceiro,
    OpcoesOut,
    PagoIn,
    PreviaItem,
    TipoConta,
)
from app.services import contas_acesso as acesso
from app.services import financeiro_contas as regras
from app.services import manutencao_financeiro
from app.services.bancos import COM_BANCO
from app.services.excluir_varios import LoteIn, responder_lote
from app.services.pedido_transicoes import chave_az

logger = structlog.get_logger()
router = APIRouter(prefix="/api/financeiro/contas", tags=["financeiro"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
Pessoa = Annotated[User, Depends(require_active_user)]


# M-973: a guarda de cada rota, pela caixinha da aba do endereço ({tipo}). O administrador passa.
async def _pode_ver(tipo: TipoConta, user: Pessoa) -> User:
    return acesso.exigir(user, acesso.CHAVE_DO_TIPO[tipo], "view")


async def _pode_editar(tipo: TipoConta, user: Pessoa) -> User:
    return acesso.exigir(user, acesso.CHAVE_DO_TIPO[tipo], "edit")


async def _pode_excluir(tipo: TipoConta, user: Pessoa) -> User:
    return acesso.exigir(user, acesso.CHAVE_DO_TIPO[tipo], "delete")


async def _ve_a_pagar(user: Pessoa) -> User:
    return acesso.exigir(user, acesso.PAGAR, "view")


async def _ve_pagar_ou_receber(user: Pessoa) -> User:
    """M-1101: as listas da janela (/opcoes): quem vê a Pagar OU a Receber."""
    return acesso.exigir_alguma(user, acesso.CHAVES, "view")


async def _pago_na_pagar(user: Pessoa) -> User:
    """O Pago e o desfazer só existem na Pagar: pedem o Editar dela."""
    return acesso.exigir(user, acesso.PAGAR, "edit")


Ve = Annotated[User, Depends(_pode_ver)]
Edita = Annotated[User, Depends(_pode_editar)]
Exclui = Annotated[User, Depends(_pode_excluir)]
DaBaixa = Annotated[User, Depends(_pago_na_pagar)]


async def _ve_pix(user: Pessoa) -> bool:
    """15/12/2026: a IA do Gerentão não lê PIX nem conta de banco (igual a Fornecedor e Bancos).
    M-973: as rotas que mandam o PIX já passaram pela guarda da aba; a pessoa que tem a caixinha vê
    o PIX como o administrador ("Tudo liberado")."""
    return not user.e_gerente_openbot


VePix = Annotated[bool, Depends(_ve_pix)]

MSG_NAO_ENCONTRADA = "Conta não encontrada."


def _nao_encontrada():
    return regras.recusa("conta_nao_encontrada", MSG_NAO_ENCONTRADA, 404)


def _saida_de(
    c: FinanceiroConta,
    nomes: regras.Nomes,
    pagamentos: dict,
    motivos: dict,
    pagou: dict,
    hoje: date,
) -> ContaOut:
    origem, origem_id = regras.origem_e_id(c)
    lote = nomes.lotes.get(origem_id) if origem in regras.ORIGEM_LOTES and origem_id else None
    return ContaOut(
        id=c.id,
        tipo=c.tipo,  # type: ignore[arg-type]
        centro_custo_id=c.centro_custo_id,
        centro_custo=nomes.centros.get(c.centro_custo_id) if c.centro_custo_id else None,
        agente_id=c.agente_id,
        agente=nomes.agentes.get(c.agente_id) if c.agente_id else None,
        observacao=c.observacao,
        emissao=c.emissao,
        vencimento=c.vencimento,
        valor=c.valor,
        parcela=regras.rotulo_da_conta(c),
        parcela_tipo=c.parcela_tipo,
        parcela_numero=c.parcela_numero,
        parcela_total=c.parcela_total,
        frequencia=c.frequencia,
        grupo_id=c.grupo_id,
        origem=c.origem,
        company_id=c.company_id,
        empresa=nomes.empresas.get(c.company_id) if c.company_id else None,
        categoria_id=c.categoria_id,
        categoria=nomes.categorias.get(c.categoria_id) if c.categoria_id else None,
        numero_documento=c.numero_documento,
        competencia=c.competencia,
        banco_id=c.banco_id,
        conta_financeira=nomes.bancos.get(c.banco_id) if c.banco_id else None,
        origem_id=origem_id,
        origem_rotulo=regras.rotulo_da_origem(origem, lote),
        situacao=regras.situacao(c, hoje),  # type: ignore[arg-type]
        pagamento=pagamentos.get(c.agente_id) if c.tipo == "pagar" and c.agente_id else None,
        motivo=motivos.get(c.id) if c.tipo == "pagar" else None,
        pago_em=c.pago_em,
        pago_por=pagou.get(c.pago_por) if c.pago_por else None,
        created_at=c.created_at,
        updated_at=c.updated_at,
    )


async def _saida(
    session: AsyncSession, contas: list[FinanceiroConta], ve_pix: bool
) -> list[ContaOut]:
    nomes = await regras.nomes_dos_cadastros(session, contas)
    pagamentos = await regras.como_pagar(session, contas) if ve_pix else {}
    motivos = await regras.motivos_dos_reembolsos(session, contas)
    pagou = await regras.quem_pagou(session, contas)
    hoje = regras.hoje()
    return [_saida_de(c, nomes, pagamentos, motivos, pagou, hoje) for c in contas]


@router.get("/vencendo-count")
async def vencendo_count(
    session: Sessao, _user: Annotated[User, Depends(_ve_a_pagar)]
) -> dict[str, int]:
    """Contas a PAGAR vencidas ou vencendo (vencimento até amanhã): a bolinha do item Contas do
    menu (antes, do item Contas a pagar). Continua contando a vencida até ela ser paga, sair ou
    mudar de data. M-973: o administrador e quem vê a Pagar. M-1101: o dia é o de Brasília (o
    mesmo da Situação)."""
    limite = regras.hoje() + timedelta(days=1)
    n = (
        await session.execute(
            select(func.count())
            .select_from(FinanceiroConta)
            .where(
                FinanceiroConta.tipo == "pagar",
                FinanceiroConta.pago_em.is_(None),
                FinanceiroConta.vencimento <= limite,
            )
        )
    ).scalar_one()
    return {"count": int(n or 0)}


@router.get("/opcoes", response_model=OpcoesOut)
async def opcoes(
    session: Sessao, _user: Annotated[User, Depends(_ve_pagar_ou_receber)]
) -> OpcoesOut:
    """M-1101 (9): as listas da janela Incluir/Editar da conta, A–Z: as empresas (pelo apelido),
    as categorias ATIVAS ("Grupo › Nome", com o tipo: a tela mostra as da aba; M-1115: o grupo e o
    tipo dos cadastros, com o "Aparece em"), as contas
    financeiras ATIVAS do tipo banco com a empresa delas e os parceiros ATIVOS (sem PIX nem conta de
    banco) com a Categoria sugerida do Parceiro modelo. Quem vê a Pagar OU a Receber."""
    empresas = [
        OpcaoEmpresa(id=i, nome=a)
        for i, a in (await session.execute(select(Company.id, Company.apelido))).all()
    ]
    empresas.sort(key=lambda e: (chave_az(e.nome), str(e.id)))
    # M-1115: o grupo e o tipo vêm dos cadastros (o texto "Grupo › Nome" é o mesmo de antes).
    categorias = [
        OpcaoCategoria(
            id=i,
            nome=f"{g} › {n}" if g else n,
            grupo_id=gid,
            grupo=g,
            tipo_id=tid,
            tipo_nome=tn,
            aparece_em=a,
            tipo=TIPO_ANTIGO[a],
        )
        for i, n, gid, g, tid, tn, a in (
            await session.execute(
                select(
                    FinanceiroCategoria.id,
                    FinanceiroCategoria.nome,
                    FinanceiroCategoria.grupo_id,
                    FinanceiroCategoriaGrupo.nome,
                    FinanceiroCategoria.tipo_id,
                    FinanceiroCategoriaTipo.nome,
                    FinanceiroCategoriaTipo.aparece_em,
                )
                .join(
                    FinanceiroCategoriaTipo,
                    FinanceiroCategoriaTipo.id == FinanceiroCategoria.tipo_id,
                )
                .outerjoin(
                    FinanceiroCategoriaGrupo,
                    FinanceiroCategoriaGrupo.id == FinanceiroCategoria.grupo_id,
                )
                .where(FinanceiroCategoria.ativa.is_(True))
            )
        ).all()
    ]
    categorias.sort(key=lambda c: (chave_az(c.nome), str(c.id)))
    contas_fin = [
        OpcaoContaFinanceira(id=i, nome=n, company_id=e, empresa=a)
        for i, n, e, a in (
            await session.execute(
                select(Banco.id, Banco.nome, Banco.company_id, Company.apelido)
                .outerjoin(Company, Company.id == Banco.company_id)
                .where(COM_BANCO, Banco.ativa.is_(True))
            )
        ).all()
    ]
    contas_fin.sort(key=lambda b: (chave_az(b.empresa), chave_az(b.nome), str(b.id)))
    parceiros = [
        OpcaoParceiro(id=i, nome=n, modelo_categoria_id=c)
        for i, n, c in (
            await session.execute(
                select(
                    FinanceiroAgente.id, FinanceiroAgente.nome, FinanceiroAgenteModelo.categoria_id
                )
                .outerjoin(
                    FinanceiroAgenteModelo, FinanceiroAgenteModelo.id == FinanceiroAgente.modelo_id
                )
                .where(FinanceiroAgente.ativo.is_(True))
            )
        ).all()
    ]
    parceiros.sort(key=lambda x: (chave_az(x.nome), str(x.id)))
    return OpcoesOut(
        empresas=empresas, categorias=categorias, contas_financeiras=contas_fin, parceiros=parceiros
    )


# M-1101 (8): os filtros da lista. Cada um aceita vários (repetindo o parâmetro ou separados por
# vírgula); "sem" = a conta sem aquele campo.
SEM = "sem"
Ids = Annotated[list[str] | None, Query()]


def _filtro_de_ids(coluna, valores: list[str] | None, nome: str) -> ColumnElement[bool] | None:
    if not valores:
        return None
    ids: list[UUID] = []
    sem = False
    for bruto in valores:
        for v in str(bruto).split(","):
            v = v.strip()
            if not v:
                continue
            if v == SEM:
                sem = True
                continue
            try:
                ids.append(UUID(v))
            except ValueError as e:
                raise regras.recusa(
                    "filtro_invalido", f"Filtro {nome}: use o id ou “sem”.", 422
                ) from e
    partes = ([coluna.in_(ids)] if ids else []) + ([coluna.is_(None)] if sem else [])
    return or_(*partes) if partes else None


def _filtro_de_situacao(valores: list[str] | None, dia: date) -> ColumnElement[bool] | None:
    if not valores:
        return None
    pedidas: set[str] = set()
    for bruto in valores:
        for v in str(bruto).split(","):
            v = v.strip()
            if not v:
                continue
            if v not in regras.SITUACOES:
                raise regras.recusa(
                    "filtro_invalido",
                    "Filtro situação: em_aberto, vencendo_hoje, vencida ou paga.",
                    422,
                )
            pedidas.add(v)
    aberta = FinanceiroConta.pago_em.is_(None)
    por = {
        "paga": FinanceiroConta.pago_em.is_not(None),
        "vencida": and_(aberta, FinanceiroConta.vencimento < dia),
        "vencendo_hoje": and_(aberta, FinanceiroConta.vencimento == dia),
        "em_aberto": and_(aberta, FinanceiroConta.vencimento > dia),
    }
    return or_(*(por[v] for v in sorted(pedidas))) if pedidas else None


@router.get("/{tipo}", response_model=list[ContaOut])
async def listar(
    tipo: TipoConta,
    session: Sessao,
    _user: Ve,
    ve_pix: VePix,
    company_id: Ids = None,
    categoria_id: Ids = None,
    centro_custo_id: Ids = None,
    situacao: Annotated[list[str] | None, Query()] = None,
    estado: Literal["abertas", "pagas", "todas"] = "todas",
) -> list[ContaOut]:
    """M-1101 (8): sem filtro, todas. Empresa, Categoria e Centro de custo pelo id (vários; "sem" =
    a conta sem ele), Situação (vários) e o estado: abertas (sem o Pago), pagas ou todas — também na
    Receber (lá "pagas" fica vazio até o passo 4)."""
    filtros = [
        f
        for f in (
            _filtro_de_ids(FinanceiroConta.company_id, company_id, "empresa"),
            _filtro_de_ids(FinanceiroConta.categoria_id, categoria_id, "categoria"),
            _filtro_de_ids(FinanceiroConta.centro_custo_id, centro_custo_id, "centro de custo"),
            _filtro_de_situacao(situacao, regras.hoje()),
        )
        if f is not None
    ]
    if estado == "abertas":
        filtros.append(FinanceiroConta.pago_em.is_(None))
    elif estado == "pagas":
        filtros.append(FinanceiroConta.pago_em.is_not(None))
    q = (
        select(FinanceiroConta)
        .outerjoin(FinanceiroAgente, FinanceiroAgente.id == FinanceiroConta.agente_id)
        .where(FinanceiroConta.tipo == tipo, *filtros)
        .order_by(
            FinanceiroConta.vencimento,
            func.lower(FinanceiroAgente.nome),
            FinanceiroConta.parcela_numero,
            FinanceiroConta.id,
        )
    )
    return await _saida(session, list((await session.scalars(q)).all()), ve_pix)


async def _conferir(session: AsyncSession, tipo: str, body: ContaIn) -> list[regras.Lancamento]:
    # M-1099: a conta incluída à mão pede o parceiro ATIVO (a prévia é a mesma conferência).
    await regras.conferir_agente(session, tipo, body.agente_id, exigir_ativo=True)
    await regras.conferir_centro(session, body.centro_custo_id)
    # M-1101 (4): Empresa, Categoria (ativa e do tipo da aba) e Conta financeira (ativa, da mesma
    # empresa), quando vêm.
    await regras.conferir_empresa(session, body.company_id)
    await regras.conferir_categoria(session, tipo, body.categoria_id, exigir_ativa=True)
    await regras.conferir_banco(session, body.banco_id, body.company_id, exigir_ativa=True)
    regras.conferir_valor(tipo, body.valor)
    competencia = regras.competencia_padrao(body.competencia, body.emissao, body.vencimento)
    return regras.lancamentos(body.vencimento, body.valor, body.repeticao, competencia)


@router.post("/{tipo}/previa", response_model=list[PreviaItem])
async def previa(tipo: TipoConta, body: ContaIn, session: Sessao, _user: Ve) -> list[PreviaItem]:
    """A lista que a janela mostra antes de lançar (Parcela, Vencimento, Valor). Não grava."""
    return [
        PreviaItem(parcela=x.rotulo(tipo), vencimento=x.vencimento, valor=x.valor)
        for x in await _conferir(session, tipo, body)
    ]


@router.post("/{tipo}", response_model=list[ContaOut], status_code=status.HTTP_201_CREATED)
async def incluir(
    tipo: TipoConta, body: ContaIn, session: Sessao, user: Edita, ve_pix: VePix
) -> list[ContaOut]:
    # M-1102 (6): só a conta incluída à mão pede Empresa e Categoria (a prévia, o editar e as
    # junções não pedem).
    if body.company_id is None:
        raise regras.recusa("empresa_obrigatoria", regras.MSG_EMPRESA_OBRIGATORIA)
    if body.categoria_id is None:
        raise regras.recusa("categoria_obrigatoria", regras.MSG_CATEGORIA_OBRIGATORIA)
    # M-1120 (6): na Pagar, o Centro de custo também (a prévia segue sem recusar).
    if tipo == "pagar" and body.centro_custo_id is None:
        raise regras.recusa("centro_obrigatorio", regras.MSG_CENTRO_OBRIGATORIO)
    lista = await _conferir(session, tipo, body)
    grupo = uuid4() if len(lista) > 1 else None
    contas = [
        FinanceiroConta(
            tipo=tipo,
            centro_custo_id=body.centro_custo_id,
            agente_id=body.agente_id,
            observacao=body.observacao,
            emissao=body.emissao,
            company_id=body.company_id,
            categoria_id=body.categoria_id,
            numero_documento=body.numero_documento,
            competencia=x.competencia,
            banco_id=body.banco_id,
            vencimento=x.vencimento,
            valor=x.valor,
            parcela_tipo=x.parcela_tipo,
            parcela_numero=x.numero,
            parcela_total=x.total,
            frequencia=x.frequencia,
            grupo_id=grupo,
            created_by=user.id,
        )
        for x in lista
    ]
    session.add_all(contas)
    await session.flush()
    for c in contas:
        await session.refresh(c)
    saida = await _saida(session, contas, ve_pix)
    await session.commit()
    logger.info("financeiro_contas_incluidas", tipo=tipo, n=len(contas), grupo=str(grupo))
    return saida


async def _buscar(session: AsyncSession, tipo: str, id_: UUID) -> FinanceiroConta:
    conta = await session.get(FinanceiroConta, id_, with_for_update=True)
    if conta is None or conta.tipo != tipo:
        raise _nao_encontrada()
    return conta


@router.patch("/{tipo}/{id_}", response_model=ContaOut)
async def editar(
    tipo: TipoConta, id_: UUID, body: ContaPatch, session: Sessao, _user: Edita, ve_pix: VePix
) -> ContaOut:
    conta = await _buscar(session, tipo, id_)
    regras.conferir_aberta(conta)
    mudou = body.model_dump(exclude_unset=True)
    if "agente_id" in mudou and mudou["agente_id"] != conta.agente_id:
        # M-1099: trocar o parceiro pede um ATIVO; o que já está na conta continua (mesmo inativo).
        await regras.conferir_agente(session, tipo, mudou["agente_id"], exigir_ativo=True)
    if "centro_custo_id" in mudou:
        await regras.conferir_centro(session, mudou["centro_custo_id"])
    if "valor" in mudou:
        regras.conferir_valor(tipo, mudou["valor"])
    # M-1101 (4): a Empresa e a Categoria quando vêm (a categoria inativa é aceita no editar); a
    # Conta financeira, quando ela ou a empresa mudam: o par que fica tem que bater.
    if "company_id" in mudou:
        await regras.conferir_empresa(session, mudou["company_id"])
    if "categoria_id" in mudou:
        await regras.conferir_categoria(session, tipo, mudou["categoria_id"], exigir_ativa=False)
    empresa_final = mudou.get("company_id", conta.company_id)
    banco_final = mudou.get("banco_id", conta.banco_id)
    trocou_banco = "banco_id" in mudou and mudou["banco_id"] != conta.banco_id
    if trocou_banco or empresa_final != conta.company_id:
        await regras.conferir_banco(session, banco_final, empresa_final, exigir_ativa=trocou_banco)
    # M-1101 (5): o Mês de referência apagado volta ao padrão (o mês da emissão, senão o do
    # vencimento que ficam).
    if "competencia" in mudou and mudou["competencia"] is None:
        mudou["competencia"] = regras.competencia_padrao(
            None, mudou.get("emissao", conta.emissao), mudou.get("vencimento", conta.vencimento)
        )
    for campo, valor in mudou.items():
        if getattr(conta, campo) != valor:
            setattr(conta, campo, valor)
    await session.flush()
    await session.refresh(conta)
    (saida,) = await _saida(session, [conta], ve_pix)
    await session.commit()
    return saida


@router.post("/pagar/{id_}/pago", response_model=ContaOut)
async def marcar_paga(
    id_: UUID, body: PagoIn, session: Sessao, user: DaBaixa, ve_pix: VePix
) -> ContaOut:
    """A baixa. O 2º clique (ou outra pessoa ao mesmo tempo) é recusado com o dia que já está lá, e
    a conta que mudou enquanto a janela estava aberta, com o pedido de conferir. M-1120: a conta sem
    Empresa, Categoria ou Centro de custo é recusada (422 falta_obrigatorio), já travada."""
    conta = await _buscar(session, "pagar", id_)
    await regras.conferir_por_pagar(session, conta)
    regras.conferir_obrigatorios(conta)
    if body.visto is not None:
        await regras.conferir_visto(session, conta, body.visto)
    conta.pago_em = regras.dia_do_pagamento(body.pago_em)
    conta.pago_por = user.id
    return await _gravar(session, conta, "financeiro_conta_paga", ve_pix)


@router.delete("/pagar/{id_}/pago", response_model=ContaOut)
async def desfazer_paga(id_: UUID, session: Sessao, _user: DaBaixa, ve_pix: VePix) -> ContaOut:
    conta = await _buscar(session, "pagar", id_)
    if conta.pago_em is None:
        raise regras.recusa("nao_paga", "Esta conta já está em aberto: atualize a lista.", 409)
    conta.pago_em = None
    conta.pago_por = None
    return await _gravar(session, conta, "financeiro_conta_reaberta", ve_pix)


async def _gravar(
    session: AsyncSession, conta: FinanceiroConta, evento: str, ve_pix: bool
) -> ContaOut:
    await session.flush()
    await session.refresh(conta)
    (saida,) = await _saida(session, [conta], ve_pix)
    await session.commit()
    logger.info(evento, id=str(saida.id), pago_em=str(saida.pago_em))
    return saida


async def _remover(session: AsyncSession, conta: FinanceiroConta) -> None:
    """Apaga a conta de vez (não há lixeira para voltar). O Histórico registra pelo gatilho. M-865:
    as peças da Manutenção que entraram nela voltam a poder ser lançadas, na mesma transação. A já
    paga não sai: o que entrou nela ficaria livre para ser pago de novo."""
    regras.conferir_aberta(conta)
    id_ = conta.id
    soltas = await manutencao_financeiro.soltar(session, id_)
    await session.delete(conta)
    await session.commit()
    logger.info("financeiro_conta_excluida", id=str(id_), pecas_soltas=soltas)


@router.delete("/{tipo}/{id_}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir(tipo: TipoConta, id_: UUID, session: Sessao, _user: Exclui) -> None:
    await _remover(session, await _buscar(session, tipo, id_))


async def _nomes(session: AsyncSession, tipo: str, ids: list[str]) -> dict[str, str]:
    uids: dict[UUID, str] = {}
    for id_ in ids:
        try:
            uids[UUID(str(id_))] = id_
        except ValueError:
            continue
    if not uids:
        return {}
    contas = list(
        (
            await session.scalars(
                select(FinanceiroConta).where(
                    FinanceiroConta.id.in_(list(uids)), FinanceiroConta.tipo == tipo
                )
            )
        ).all()
    )
    agentes = (await regras.nomes_dos_cadastros(session, contas)).agentes
    return {
        uids[c.id]: regras.nome_da_conta(
            agentes.get(c.agente_id) if c.agente_id else None,
            regras.rotulo_da_conta(c),
            c.vencimento,
        )
        for c in contas
    }


@router.post("/{tipo}/excluir-varios")
async def excluir_varios(tipo: TipoConta, body: LoteIn, session: Sessao, _user: Exclui) -> dict:
    """Excluir as contas marcadas (até 1.000), cada uma pela exclusão de uma só. A janela mostra
    o que já está na tela (sem detalhe por conta): o "só conferir" não apaga nada."""

    async def fazer_um(id_: str) -> None:
        try:
            uid = UUID(str(id_))
        except (ValueError, TypeError, AttributeError) as e:
            raise _nao_encontrada() from e
        await _remover(session, await _buscar(session, tipo, uid))

    return await responder_lote(
        body,
        fazer_um=fazer_um,
        sessao=session,
        nomes=lambda ids: _nomes(session, tipo, ids),
    )
