"""Cadastros › Banco: banco, agência e conta de cada empresa (M-439; a tabela é da M-438).

As recusas são frases prontas para a tela (`detail` em texto), sempre sem a agência e a conta.

M-1067 (Financeiro fase 1, 17/12/2026): a linha é a CONTA FINANCEIRA (models/banco.py): tipo
('banco' | 'caixa' | 'carteira'), nome, saldo inicial, data do saldo, ativa e, só na carteira, a
plataforma e a conta de marketplace (`store_info_id`). Banco, agência e conta são obrigatórios só no
tipo 'banco'; a empresa, em 'banco' e 'caixa'. Sem nome no POST de um banco, vale o sugerido
"empresa · banco" em minúsculas (a tela de antes não manda nome). O saldo inicial e a data do saldo
só mudam com a senha extra (`senha`, a mesma de Empresas e do Valuation) e a mudança fica no
Histórico (o evento da ação diz "saldo inicial"/"data do saldo" com o antes e o depois). A carteira
lida pela Conciliação (com conta de marketplace) não tem saldo inicial digitado. As listas de
escolha das Contas e do Consórcio seguem só com o que tem banco (as carteiras novas não entram).

M-1101 (Financeiro passo 3, 18/12/2026): a conta a pagar/receber aponta para a Conta financeira
prevista (`financeiro_contas.banco_id`, RESTRICT): a usada não sai, não muda de empresa nem deixa de
ser banco, e o motivo diz "N contas a pagar/receber".
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

import structlog
from fastapi import HTTPException
from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, aliased

from app.db import is_unique_violation
from app.historico.contexto import anotar_itens
from app.models import Banco, Company, FinanceiroConsorcio, FinanceiroConta, StoreInfo
from app.models.banco import TIPOS_CONTA_FINANCEIRA
from app.security import senha_extra
from app.services.pedido_transicoes import chave_az

logger = structlog.get_logger()

TEXTOS = ("banco", "agencia", "conta")
LIMITE = 200  # letras em cada texto; a chave única não aceita texto enorme
SALDO_MAX = Decimal("999999999999.99")  # numeric(14, 2)

MSG_EMPRESA = "Escolha uma empresa cadastrada"
MSG_VAZIO = "Preencha banco, agência e conta"
MSG_COMPRIDO = f"Banco, agência e conta: use até {LIMITE} letras em cada"
MSG_REPETIDO = "Esse banco já está cadastrado para essa empresa"
MSG_OUTRO_CNPJ = "Esse banco não é da empresa do CNPJ desta conta"
MSG_TROCA_CNPJ = "Tire o banco desta conta antes de trocar o CNPJ"
# M-1067
MSG_TIPO = "Escolha o tipo: banco, caixa ou carteira"
MSG_NOME = "Preencha o nome"
MSG_NOME_COMPRIDO = f"Nome e plataforma: use até {LIMITE} letras"
MSG_SALDO = "Saldo inicial: use um número com até 2 casas (ex.: 1500,00)"
MSG_DATA = "Data do saldo: use uma data válida"
MSG_ATIVA = "Ativa: escolha sim ou não"
MSG_SO_CARTEIRA = "Plataforma e conta de marketplace só na carteira"
MSG_CONCILIACAO_SEM_SALDO = "A carteira lida pela Conciliação não tem saldo inicial digitado"
MSG_CONTA_MKT = "Escolha uma conta de Cadastros › Contas"
MSG_CONTA_MKT_REPETIDA = "Essa conta de marketplace já tem carteira"
MSG_CARTEIRA_DA_CONTA = "Carteira ligada a uma conta de marketplace; o tipo não pode mudar"
SENHA_OBRIGATORIA = "senha_obrigatoria"
SENHA_ERRADA = "senha_errada"
MUITAS_TENTATIVAS = "muitas_tentativas"
MSG_SENHA = {
    SENHA_OBRIGATORIA: "Digite a senha extra para mudar o saldo inicial",
    SENHA_ERRADA: "Senha extra errada",
    MUITAS_TENTATIVAS: "Muitas tentativas: espere 15 minutos",
}
ESCOPO_SENHA = "contas_financeiras"


def ler_uuid(v: Any) -> UUID | None:
    try:
        return UUID(str(v))
    except ValueError:
        return None


def _texto(valor: Any) -> str:
    """Sem espaço nas pontas e sem o que o Postgres não grava (o \\x00 e o Unicode partido)."""
    if not isinstance(valor, str):
        return ""
    return valor.replace("\x00", "").encode("utf-8", "ignore").decode().strip()


def digitos_cnpj(cnpj: str | None) -> str:
    return re.sub(r"\D", "", cnpj or "")


async def listar(
    session: AsyncSession, *filtros: ColumnElement[bool]
) -> list[tuple[Banco, str | None]]:
    """Cada conta financeira com o apelido da empresa (a carteira sem empresa: None), A–Z por
    empresa, banco e nome (empate: a mais antiga)."""
    linhas = await session.execute(
        select(Banco, Company.apelido)
        .outerjoin(Company, Company.id == Banco.company_id)
        .where(*filtros)
        .order_by(Banco.created_at, Banco.id)
    )
    return sorted(
        linhas.tuples(),
        key=lambda x: (chave_az(x[1]), chave_az(x[0].banco), chave_az(x[0].nome)),
    )


# M-1067: as listas de escolha das Contas e do Consórcio são só das contas financeiras do tipo banco
# (as de hoje); caixa e carteira não entram, mesmo com o texto do banco guardado (a linha MP que a
# carga faz carteira, um banco sem uso que virou caixa).
COM_BANCO = and_(Banco.tipo == "banco", Banco.banco.is_not(None))


async def opcoes_de_escolha(session: AsyncSession) -> list[tuple[Banco, str | None]]:
    return await listar(session, COM_BANCO)


async def bancos_do_cnpj(session: AsyncSession, cnpj: str | None) -> list[Banco]:
    """Os bancos que uma conta com este CNPJ pode usar: os da empresa com o mesmo CNPJ. Só os
    dígitos contam, dos dois lados; CNPJ sem dígito não tem banco."""
    digitos = digitos_cnpj(cnpj)
    if not digitos:
        return []
    da_empresa = func.regexp_replace(func.coalesce(Company.cnpj, ""), r"\D", "", "g") == digitos
    return [banco for banco, _ in await listar(session, da_empresa, COM_BANCO)]


async def extras(
    session: AsyncSession, bancos: Sequence[Banco]
) -> tuple[dict[UUID, str], dict[UUID, list[dict[str, Any]]]]:
    """M-1067, para a lista: ({carteira: nome da conta financeira do banco da conta de marketplace
    dela}, {banco: as contas de Cadastros › Contas ligadas a ele}). Só lê."""
    carteiras = [b.id for b in bancos if b.store_info_id is not None]
    saca: dict[UUID, str] = {}
    if carteiras:
        destino = aliased(Banco)
        linhas = await session.execute(
            select(Banco.id, destino.nome)
            .join(StoreInfo, StoreInfo.id == Banco.store_info_id)
            .join(destino, destino.id == StoreInfo.banco_id)
            .where(Banco.id.in_(carteiras))
        )
        saca = dict(linhas.tuples().all())
    ids = [b.id for b in bancos]
    contas: dict[UUID, list[dict[str, Any]]] = {}
    if ids:
        linhas = await session.execute(
            select(
                StoreInfo.banco_id,
                StoreInfo.id,
                StoreInfo.account_name,
                StoreInfo.platform,
                StoreInfo.archived_at,
            ).where(StoreInfo.banco_id.in_(ids))
        )
        for banco_id, sid, nome, plataforma, arquivada in linhas.tuples():
            contas.setdefault(banco_id, []).append(
                {
                    "id": sid,
                    "nome": (nome or "").strip() or "—",
                    "plataforma": plataforma or "",
                    "arquivada": arquivada is not None,
                }
            )
        for lista in contas.values():
            lista.sort(
                key=lambda c: (c["arquivada"], chave_az(c["plataforma"]), chave_az(c["nome"]))
            )
    return saca, contas


async def nomes_das_contas(session: AsyncSession, store_ids: Sequence[UUID]) -> dict[UUID, str]:
    """{conta: nome do banco}, só das que têm."""
    linhas = await session.execute(
        select(StoreInfo.id, Banco.banco)
        .join(Banco, Banco.id == StoreInfo.banco_id)
        .where(StoreInfo.id.in_(store_ids))
    )
    return dict(linhas.tuples().all())


async def prender(session: AsyncSession, banco_id: UUID) -> Banco | None:
    """O banco escolhido (None = não existe). Até o commit ele não muda nem é excluído."""
    trava = {"read": True, "key_share": True}
    return await session.get(Banco, banco_id, with_for_update=trava)


async def conferir_conta(session: AsyncSession, row: StoreInfo, data: dict[str, Any]) -> None:
    """PATCH da conta: o banco tem de ser da empresa do CNPJ que fica gravado. Só confere quando o
    banco ou os números do CNPJ mudam."""
    banco_id = data.get("banco_id", row.banco_id)
    cnpj = data.get("cnpj", row.cnpj)
    trocou_banco = banco_id != row.banco_id
    if banco_id is None or not (trocou_banco or digitos_cnpj(cnpj) != digitos_cnpj(row.cnpj)):
        return
    if trocou_banco:
        await prender(session, banco_id)
    if all(b.id != banco_id for b in await bancos_do_cnpj(session, cnpj)):
        raise HTTPException(400, MSG_OUTRO_CNPJ if trocou_banco else MSG_TROCA_CNPJ)


async def obter(session: AsyncSession, banco_id: UUID) -> Banco:
    """Preso até o commit: nenhuma conta ou cota passa a usar o banco enquanto ele muda."""
    banco = await session.get(Banco, banco_id, with_for_update=True)
    if banco is None:
        raise HTTPException(404, "Banco não encontrado")
    return banco


async def _em_uso(
    session: AsyncSession, ligacao: InstrumentedAttribute[UUID | None], banco_id: UUID, nome: str
) -> str:
    """ "1 conta", "3 contas"; "" quando ninguém usa o banco."""
    n = await session.scalar(select(func.count()).where(ligacao == banco_id))
    return f"{n} {nome}{'s' if n > 1 else ''}" if n else ""


def _opcional(valor: Any) -> str | None:
    return _texto(valor) or None


# "1.500", "10.000", "1.500.000": o ponto de milhar do jeito brasileiro, sem centavos.
_SO_MILHAR = re.compile(r"[-+]?[1-9]\d{0,2}(\.\d{3})+")


def _saldo(valor: Any) -> Decimal | None:
    """O saldo inicial: número (1500.5) ou texto ("1.500,50", "1.500", "1500.50"); vazio = None.
    Texto com vírgula, ou só com ponto de milhar ("1.500" = mil e quinhentos, não 1,50), é lido do
    jeito brasileiro; os outros pontos são de centavos ("1500.50")."""
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None
    try:
        if isinstance(valor, bool) or not isinstance(valor, (int, float, str)):
            raise InvalidOperation
        texto = str(valor).strip().replace(" ", "")
        if isinstance(valor, str) and ("," in texto or _SO_MILHAR.fullmatch(texto)):
            texto = texto.replace(".", "").replace(",", ".")
        numero = Decimal(texto)
        if not numero.is_finite() or numero.quantize(Decimal("0.01")) != numero:
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        raise HTTPException(400, MSG_SALDO) from None
    if abs(numero) > SALDO_MAX:
        raise HTTPException(400, MSG_SALDO)
    return numero.quantize(Decimal("0.01"))


def _data(valor: Any) -> date | None:
    """A data do saldo (aaaa-mm-dd); vazio = None."""
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None
    try:
        if not isinstance(valor, str):
            raise ValueError
        return date.fromisoformat(valor.strip()[:10])
    except ValueError:
        raise HTTPException(400, MSG_DATA) from None


def _brl(valor: Decimal | None) -> str:
    if valor is None:
        return "—"
    return f"{valor:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _dia(valor: date | None) -> str:
    return valor.strftime("%d/%m/%Y") if valor else "—"


async def _conferir_senha(senha: Any, user: Any) -> None:
    """A senha extra (a mesma de Empresas e do Valuation) para mudar o saldo inicial. 403 e não
    401: 401 derruba a sessão no navegador (mesmo motivo do Admin › Celulares)."""
    if not isinstance(senha, str) or not senha.strip():
        raise HTTPException(
            403, {"code": SENHA_OBRIGATORIA, "mensagem": MSG_SENHA[SENHA_OBRIGATORIA]}
        )
    try:
        await senha_extra.conferir_senha(
            senha, user_id=getattr(user, "id", None), escopo=ESCOPO_SENHA
        )
    except HTTPException as e:
        code = MUITAS_TENTATIVAS if e.status_code == 429 else SENHA_ERRADA
        status = 429 if e.status_code == 429 else 403
        raise HTTPException(status, {"code": code, "mensagem": MSG_SENHA[code]}) from None


async def _empresa(
    session: AsyncSession, banco: Banco, campos: dict[str, Any]
) -> tuple[UUID | None, str | None]:
    """(empresa, apelido). Vazio = sem empresa (só a carteira aceita); o que não é uma empresa
    cadastrada = 400. Presa até o commit: duas gravações iguais ao mesmo tempo não passam pela
    conferência do repetido (a recusa da chave única escreveria a agência e a conta no log do banco
    de dados)."""
    if "company_id" in campos:
        bruto = campos["company_id"]
        empresa_id = None if bruto in (None, "") else ler_uuid(bruto)
        if bruto not in (None, "") and (empresa_id is None or not isinstance(bruto, str)):
            raise HTTPException(400, MSG_EMPRESA)
    else:
        empresa_id = banco.company_id
    if empresa_id is None:
        return None, None
    apelido = await session.scalar(
        select(Company.apelido).where(Company.id == empresa_id).with_for_update(key_share=True)
    )
    if apelido is None:
        raise HTTPException(400, MSG_EMPRESA)
    return empresa_id, apelido


async def _conta_de_marketplace(
    session: AsyncSession, banco: Banco, campos: dict[str, Any]
) -> UUID | None:
    if "store_info_id" not in campos:
        return banco.store_info_id
    bruto = campos["store_info_id"]
    if bruto in (None, ""):
        return None
    sid = ler_uuid(bruto) if isinstance(bruto, str) else None
    if sid is None or await session.get(StoreInfo, sid) is None:
        raise HTTPException(400, MSG_CONTA_MKT)
    if sid != banco.store_info_id:
        outra = select(Banco.id).where(Banco.store_info_id == sid, Banco.id != banco.id)
        if await session.scalar(outra.with_for_update()):
            raise HTTPException(409, MSG_CONTA_MKT_REPETIDA)
    return sid


async def gravar(
    session: AsyncSession, banco: Banco, campos: dict[str, Any], user: Any = None
) -> str | None:
    """Confere e grava a conta financeira (nova ou não) com os campos mandados. Devolve o apelido da
    empresa (None na carteira sem empresa). Na nova, campo vazio (None) é campo não mandado."""
    novo = banco.id is None
    if novo:
        campos = {k: v for k, v in campos.items() if v is not None}

    tipo = campos["tipo"] if "tipo" in campos else (banco.tipo or "banco")
    if tipo not in TIPOS_CONTA_FINANCEIRA:
        raise HTTPException(400, MSG_TIPO)

    empresa_id, apelido = await _empresa(session, banco, campos)
    if empresa_id is None and tipo != "carteira":
        raise HTTPException(400, MSG_EMPRESA)

    textos = {campo: _texto(campos.get(campo, getattr(banco, campo))) for campo in TEXTOS}
    if tipo == "banco" and not all(textos.values()):
        raise HTTPException(400, MSG_VAZIO)
    if max(map(len, textos.values())) > LIMITE:
        raise HTTPException(400, MSG_COMPRIDO)

    if "nome" in campos:
        nome = _texto(campos["nome"])
    else:
        nome = banco.nome or ""
    if not nome and novo and tipo == "banco":
        nome = f"{apelido} · {textos['banco']}".lower()[:LIMITE]  # o sugerido: "atlas · stone"
    if not nome:
        raise HTTPException(400, MSG_NOME)
    plataforma = _opcional(campos["plataforma"]) if "plataforma" in campos else banco.plataforma
    if max(len(nome), len(plataforma or "")) > LIMITE:
        raise HTTPException(400, MSG_NOME_COMPRIDO)

    ativa = campos.get("ativa")
    if ativa is None:
        ativa = True if novo else banco.ativa
    elif not isinstance(ativa, bool):
        raise HTTPException(400, MSG_ATIVA)

    saldo = _saldo(campos["saldo_inicial"]) if "saldo_inicial" in campos else banco.saldo_inicial
    data_saldo = _data(campos["data_saldo"]) if "data_saldo" in campos else banco.data_saldo

    store_info_id = await _conta_de_marketplace(session, banco, campos)
    if not novo and banco.tipo == "carteira" and tipo != "carteira":
        # Saindo da carteira pelo menu do Tipo (só o tipo vem): a plataforma sai junto; a
        # carteira de uma conta de marketplace (a da Conciliação) não muda de tipo.
        if store_info_id and "store_info_id" not in campos:
            raise HTTPException(409, MSG_CARTEIRA_DA_CONTA)
        if "plataforma" not in campos:
            plataforma = None
    if tipo != "carteira" and (plataforma or store_info_id):
        raise HTTPException(400, MSG_SO_CARTEIRA)
    if store_info_id and (saldo is not None or data_saldo is not None):
        raise HTTPException(400, MSG_CONCILIACAO_SEM_SALDO)

    if not novo and empresa_id != banco.company_id:
        # M-1101: também a conta a pagar/receber que a tem de Conta financeira prevista (a conta e
        # a conta financeira são da mesma empresa).
        contas = _juntar(
            [
                await _em_uso(session, StoreInfo.banco_id, banco.id, "conta"),
                await _contas_a_pagar_receber(session, banco.id),
            ]
        )
        if contas:
            raise HTTPException(409, f"Banco em uso em {contas}; a empresa não pode mudar")
    if not novo and banco.tipo == "banco" and tipo != "banco":
        onde = await _onde_em_uso(session, banco.id)
        if onde:
            raise HTTPException(409, f"Conta financeira em uso em {onde}; o tipo não pode mudar")

    saldo_antes = None if novo else banco.saldo_inicial
    data_antes = None if novo else banco.data_saldo
    mudou_saldo = saldo != saldo_antes or data_saldo != data_antes

    repetido = select(Banco.id).where(
        Banco.company_id == empresa_id,
        Banco.id != banco.id,
        *(func.lower(func.btrim(getattr(Banco, c))) == func.lower(v) for c, v in textos.items()),
    )
    try:
        if all(textos.values()) and empresa_id and await session.scalar(repetido):
            raise HTTPException(409, MSG_REPETIDO)
        # Por último, com tudo conferido: a senha extra só quando o saldo inicial ou a data mudam.
        if mudou_saldo:
            await _conferir_senha(campos.get("senha"), user)
        for campo, valor in textos.items():
            setattr(banco, campo, valor or None)
        banco.company_id = empresa_id
        banco.tipo = tipo
        banco.nome = nome
        banco.plataforma = plataforma if tipo == "carteira" else None
        banco.store_info_id = store_info_id
        banco.saldo_inicial = saldo
        banco.data_saldo = data_saldo
        banco.ativa = ativa
        session.add(banco)
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if is_unique_violation(e):
            raise HTTPException(409, MSG_REPETIDO) from None
        raise HTTPException(400, MSG_EMPRESA) from None
    except DBAPIError as e:  # o texto do erro vai para o log e levaria a agência e a conta
        e.hide_parameters = True
        raise
    # O Histórico (a tabela fica fora do gatilho): o nome e, quando mudou, o saldo inicial.
    itens = [nome]
    if mudou_saldo:
        itens.append(
            f"saldo inicial {_brl(saldo_antes)} → {_brl(saldo)},"
            f" data do saldo {_dia(data_antes)} → {_dia(data_saldo)}"
        )
        logger.info(
            "conta_financeira_saldo_inicial",
            banco_id=str(banco.id),
            user_id=str(getattr(user, "id", "")),
        )
    anotar_itens([" · ".join(itens)])
    return apelido


def _juntar(partes: list[str]) -> str:
    """ "a", "a e b", "a, b e c" (as vazias saem)."""
    cheias = [p for p in partes if p]
    if len(cheias) <= 1:
        return "".join(cheias)
    return f"{', '.join(cheias[:-1])} e {cheias[-1]}"


async def _contas_a_pagar_receber(session: AsyncSession, banco_id: UUID) -> str:
    """M-1101: "1 conta a pagar/receber", "3 contas a pagar/receber" (a Conta financeira prevista
    da conta); "" quando nenhuma."""
    contas = await _em_uso(session, FinanceiroConta.banco_id, banco_id, "conta")
    return f"{contas} a pagar/receber" if contas else ""


async def _onde_em_uso(session: AsyncSession, banco_id: UUID) -> str:
    """Onde o banco está em uso, como o 409 da exclusão conta: "2 contas e 1 cota do Consórcio"
    (as contas arquivadas também; a parte com zero sai); "" quando ninguém usa. M-1101: + "N
    contas a pagar/receber" ("2 contas, 1 cota do Consórcio e 3 contas a pagar/receber")."""
    contas = await _em_uso(session, StoreInfo.banco_id, banco_id, "conta")
    cotas = await _em_uso(session, FinanceiroConsorcio.banco_id, banco_id, "cota")
    return _juntar(
        [
            contas,
            f"{cotas} do Consórcio" if cotas else "",
            await _contas_a_pagar_receber(session, banco_id),
        ]
    )


async def excluir(session: AsyncSession, banco_id: UUID) -> None:
    """A exclusão de UM banco (o DELETE e cada item do excluir vários da M-554): o commit é o
    último passo, e o RESTRICT das contas e das cotas segura o banco em uso."""
    await session.delete(await obter(session, banco_id))
    try:
        await session.commit()
    except IntegrityError:  # o RESTRICT das contas e das cotas (M-438)
        await session.rollback()
        onde = await _onde_em_uso(session, banco_id) or "outro cadastro"
        raise HTTPException(409, f"Banco em uso em {onde}; troque antes de excluir") from None


# ---------------------------------------------------------------- M-554: excluir vários

SEM_USO = "sem uso"


async def uso_para_excluir(session: AsyncSession, banco_id: UUID) -> str:
    """M-554: o detalhe da janela "Excluir selecionados": "em uso em 2 contas e 1 cota do
    Consórcio" (a contagem do 409, sem o "Banco" do começo) ou "sem uso". Só lê: nada sai, nada
    fica preso."""
    if await session.get(Banco, banco_id) is None:
        raise HTTPException(404, "Banco não encontrado")
    onde = await _onde_em_uso(session, banco_id)
    return f"em uso em {onde}" if onde else SEM_USO


async def nomes_para_lote(session: AsyncSession, ids: Sequence[str]) -> dict[str, str]:
    """M-554: "Itaú de alfa" (banco de empresa, como a pergunta da lixeira de hoje) de cada id que
    existe; nunca a agência nem a conta."""
    validos = {u: id_ for id_ in ids if (u := ler_uuid(id_)) is not None}
    if not validos:
        return {}
    linhas = await session.execute(
        select(Banco.id, Banco.banco, Company.apelido, Banco.nome)
        .outerjoin(Company, Company.id == Banco.company_id)
        .where(Banco.id.in_(validos))
    )
    # M-1067: a conta financeira sem banco ou sem empresa (a carteira, o caixa) vai pelo nome.
    return {
        validos[i]: f"{banco} de {apelido}" if banco and apelido else nome
        for i, banco, apelido, nome in linhas.tuples()
    }
