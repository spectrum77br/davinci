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

M-1118 (19/12/2026, migration 0712): a Categoria e o Banco vêm dos cadastros próprios
(services/contas_financeiras_cadastros.py); o banco deixa de ser digitado.
  • A conta aceita os ids (`categoria_id`, `banco_cadastro_id`). Até a tela nova entrar, o que a
    tela de hoje manda também vale: o `tipo` (vira a categoria que funciona como ele: a de mesmo
    nome, senão a primeira ativa em A–Z) e o texto do banco (na carteira, a `plataforma`), aceito
    se bater com um nome do cadastro, sem diferenciar maiúscula; texto fora do cadastro é recusado
    ("Escolha um banco do cadastro").
  • É o `funciona_como` da categoria que decide o resto, como o tipo decidia: `tipo` = ele;
    banco = empresa, banco, agência e conta; caixa = só a empresa (sem banco); carteira = o banco
    é opcional (a regra de hoje da plataforma) e a empresa também.
  • O servidor preenche `tipo`, `banco` (o nome do banco do cadastro) e, na carteira,
    `plataforma` (o mesmo nome): as travas da tabela e as listas das Contas e do Consórcio seguem
    iguais.
  • Banco de categoria diferente da conta é recusado, conferido só quando um dos dois muda (a linha
    "MP", tipo banco com o banco mercado pago da carteira, segue editável). Trocar só a categoria
    (ou só o tipo) tira o banco que não serve; agência e conta ficam; se a nova funciona como banco
    e falta dado, recusa como hoje. Inativo (categoria ou banco) não pode ser escolhido; quem já
    tem continua e segue editável.
  • O Histórico (pela ação) diz também a categoria e o banco que mudaram, nunca agência e conta.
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
from app.models.banco import (
    TIPOS_CONTA_FINANCEIRA,
    ContaFinanceiraBanco,
    ContaFinanceiraCategoria,
)
from app.security import senha_extra
from app.services.pedido_transicoes import chave_az

logger = structlog.get_logger()

LIMITE = 200  # letras em cada texto; a chave única não aceita texto enorme
SALDO_MAX = Decimal("999999999999.99")  # numeric(14, 2)

MSG_EMPRESA = "Escolha uma empresa cadastrada"
MSG_VAZIO = "Preencha banco, agência e conta"
MSG_COMPRIDO = f"Banco, agência e conta: use até {LIMITE} letras em cada"
MSG_REPETIDO = "Esse banco já está cadastrado para essa empresa"
MSG_OUTRO_CNPJ = "Esse banco não é da empresa do CNPJ desta conta"
MSG_TROCA_CNPJ = "Tire o banco desta conta antes de trocar o CNPJ"
# M-1067. M-1119 (19/12/2026): a tela diz "Categoria" e "Banco" (não mais "Tipo" e
# "plataforma"): as recusas também. Na carteira, a plataforma é o banco do cadastro; a conta de
# marketplace segue só na carteira.
MSG_TIPO = "Escolha a categoria: banco, caixa ou carteira"
MSG_NOME = "Preencha o nome"
MSG_NOME_COMPRIDO = f"Nome e banco: use até {LIMITE} letras"
MSG_SALDO = "Saldo inicial: use um número com até 2 casas (ex.: 1500,00)"
MSG_DATA = "Data do saldo: use uma data válida"
MSG_ATIVA = "Ativa: escolha sim ou não"
MSG_SO_CARTEIRA = "Conta de marketplace só na carteira"
MSG_CONCILIACAO_SEM_SALDO = "A carteira lida pela Conciliação não tem saldo inicial digitado"
MSG_CONTA_MKT = "Escolha uma conta de Cadastros › Contas"
MSG_CONTA_MKT_REPETIDA = "Essa conta de marketplace já tem carteira"
MSG_CARTEIRA_DA_CONTA = "Carteira ligada a uma conta de marketplace; a categoria não pode mudar"
# M-1118
MSG_CATEGORIA = "Escolha uma categoria do cadastro"
MSG_CATEGORIA_INATIVA = "Essa categoria está inativa: escolha outra"
MSG_BANCO_CADASTRO = "Escolha um banco do cadastro"
MSG_BANCO_INATIVO = "Esse banco está inativo: escolha outro"
MSG_BANCO_OUTRA_CATEGORIA = "Esse banco não é da categoria desta conta financeira"
MSG_CAIXA_SEM_BANCO = "O caixa não tem banco"
MSG_CATEGORIA_OUTRO_TIPO = "Essa categoria não é desse tipo"
# A trava das leituras dos cadastros: ninguém muda a categoria nem o banco no meio (FOR SHARE).
_LEITURA = {"read": True}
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


_NAO_VEIO = object()


async def _categoria(
    session: AsyncSession, banco: Banco, campos: dict[str, Any], novo: bool
) -> ContaFinanceiraCategoria:
    """M-1118: a categoria da conta. O id mandado (a escolhida agora tem de estar ativa) ou, como a
    tela de hoje, o `tipo`: fica a de hoje se ela funciona como ele; senão a que funciona como ele,
    a de mesmo nome primeiro, depois A–Z, só as ativas. Sem nenhum dos dois, a de hoje (na nova, a
    do tipo banco). Presa para leitura até o commit."""
    atual = None if novo else banco.categoria_id
    if "categoria_id" in campos:
        bruto = campos["categoria_id"]
        cid = ler_uuid(bruto) if isinstance(bruto, str) else None
        cat = (
            await session.get(ContaFinanceiraCategoria, cid, with_for_update=_LEITURA)
            if cid
            else None
        )
        if cat is None:
            raise HTTPException(400, MSG_CATEGORIA)
        if cat.id != atual and not cat.ativa:
            raise HTTPException(400, MSG_CATEGORIA_INATIVA)
        # Com os dois, a categoria manda e o tipo que vier junto tem de ser o dela.
        if campos.get("tipo") not in (None, "", cat.funciona_como):
            raise HTTPException(400, MSG_CATEGORIA_OUTRO_TIPO)
        return cat
    tipo = campos["tipo"] if "tipo" in campos else ("banco" if novo else banco.tipo)
    if tipo not in TIPOS_CONTA_FINANCEIRA:
        raise HTTPException(400, MSG_TIPO)
    if atual is not None:
        cat = await session.get(ContaFinanceiraCategoria, atual, with_for_update=_LEITURA)
        if cat is not None and cat.funciona_como == tipo:
            return cat
    candidatas = (
        await session.scalars(
            select(ContaFinanceiraCategoria)
            .where(
                ContaFinanceiraCategoria.funciona_como == tipo,
                ContaFinanceiraCategoria.ativa.is_(True),
            )
            .with_for_update(read=True)
        )
    ).all()
    if not candidatas:
        raise HTTPException(400, MSG_CATEGORIA)
    return min(candidatas, key=lambda c: (c.nome != tipo, chave_az(c.nome), str(c.id)))


async def _banco_escolhido(
    session: AsyncSession, campos: dict[str, Any], funciona_como: str
) -> Any:
    """M-1118: o banco do cadastro que veio neste pedido: o id (`banco_cadastro_id`) ou, como a
    tela de hoje, o texto (o banco; na carteira, a plataforma), que tem de bater com um nome do
    cadastro. Com os dois, o id manda e o texto tem de ser o dele. `_NAO_VEIO` = nada mandado;
    None = mandado vazio."""
    # O texto da tela de hoje: na carteira, a plataforma (sem ela, o banco); nos outros, o banco.
    textuais = ("plataforma", "banco") if funciona_como == "carteira" else ("banco",)
    campo = next((c for c in textuais if c in campos), None)
    texto = _texto(campos[campo]) if campo else ""
    bruto = campos.get("banco_cadastro_id")
    if bruto not in (None, ""):
        bid = ler_uuid(bruto) if isinstance(bruto, str) else None
        escolhido = (
            await session.get(ContaFinanceiraBanco, bid, with_for_update=_LEITURA) if bid else None
        )
        if escolhido is None or (texto and texto.casefold() != escolhido.nome.casefold()):
            raise HTTPException(400, MSG_BANCO_CADASTRO)
        return escolhido
    if campo is None and "banco_cadastro_id" not in campos:
        return _NAO_VEIO
    if not texto:
        return None
    if funciona_como == "caixa":
        raise HTTPException(400, MSG_CAIXA_SEM_BANCO)
    escolhido = await session.scalar(
        select(ContaFinanceiraBanco)
        .where(func.lower(ContaFinanceiraBanco.nome) == func.lower(texto))
        .with_for_update(read=True)
    )
    if escolhido is None:
        raise HTTPException(400, MSG_BANCO_CADASTRO)
    return escolhido


async def _banco_do_cadastro(
    session: AsyncSession,
    banco: Banco,
    campos: dict[str, Any],
    categoria: ContaFinanceiraCategoria,
    novo: bool,
) -> ContaFinanceiraBanco | None:
    """M-1118: o banco do cadastro que a conta fica tendo. Não mandado, fica o de hoje se ainda
    serve (trocar só a categoria tira o que não é dela; o caixa não tem banco). Escolhido agora:
    ativo e da mesma categoria da conta (conferido só quando o banco ou a categoria mudam)."""
    atual = None if novo else banco.banco_cadastro_id
    trocou_categoria = novo or categoria.id != banco.categoria_id
    escolhido = await _banco_escolhido(session, campos, categoria.funciona_como)
    if escolhido is _NAO_VEIO:
        if atual is None or categoria.funciona_como == "caixa":
            return None
        de_hoje = await session.get(ContaFinanceiraBanco, atual, with_for_update=_LEITURA)
        if de_hoje is None or (trocou_categoria and de_hoje.categoria_id != categoria.id):
            return None
        return de_hoje
    if escolhido is None:
        return None
    if categoria.funciona_como == "caixa":
        raise HTTPException(400, MSG_CAIXA_SEM_BANCO)
    trocou_banco = escolhido.id != atual
    if trocou_banco and not escolhido.ativo:
        raise HTTPException(400, MSG_BANCO_INATIVO)
    if (trocou_banco or trocou_categoria) and escolhido.categoria_id != categoria.id:
        raise HTTPException(400, MSG_BANCO_OUTRA_CATEGORIA)
    return escolhido


async def _nomes_cadastro(session: AsyncSession, banco: Banco) -> tuple[str | None, str | None]:
    """(categoria, banco do cadastro) de hoje da conta, para o Histórico."""
    cat = (
        await session.get(ContaFinanceiraCategoria, banco.categoria_id)
        if banco.categoria_id
        else None
    )
    cb = (
        await session.get(ContaFinanceiraBanco, banco.banco_cadastro_id)
        if banco.banco_cadastro_id
        else None
    )
    return (cat.nome if cat else None), (cb.nome if cb else None)


async def gravar(
    session: AsyncSession, banco: Banco, campos: dict[str, Any], user: Any = None
) -> str | None:
    """Confere e grava a conta financeira (nova ou não) com os campos mandados. Devolve o apelido da
    empresa (None na carteira sem empresa). Na nova, campo vazio (None) é campo não mandado."""
    novo = banco.id is None
    if novo:
        campos = {k: v for k, v in campos.items() if v is not None}

    # M-1118: a categoria decide o tipo (e o resto, como o tipo decidia).
    categoria = await _categoria(session, banco, campos, novo)
    tipo = categoria.funciona_como

    empresa_id, apelido = await _empresa(session, banco, campos)
    if empresa_id is None and tipo != "carteira":
        raise HTTPException(400, MSG_EMPRESA)

    cadastro = await _banco_do_cadastro(session, banco, campos, categoria, novo)
    textos = {"banco": cadastro.nome if cadastro else ""}
    for campo in ("agencia", "conta"):
        textos[campo] = _texto(campos.get(campo, getattr(banco, campo)))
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
    # A plataforma mandada fora da carteira é recusada (como hoje); a gravada vem do cadastro.
    plataforma_veio = _opcional(campos["plataforma"]) if "plataforma" in campos else None
    plataforma = cadastro.nome if cadastro and tipo == "carteira" else None
    if len(nome) > LIMITE:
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
        # Saindo da carteira pelo menu do Tipo (só o tipo vem): a carteira de uma conta de
        # marketplace (a da Conciliação) não muda de tipo.
        if store_info_id and "store_info_id" not in campos:
            raise HTTPException(409, MSG_CARTEIRA_DA_CONTA)
    if tipo != "carteira" and (plataforma_veio or store_info_id):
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
            raise HTTPException(
                409, f"Conta financeira em uso em {onde}; a categoria não pode mudar"
            )

    saldo_antes = None if novo else banco.saldo_inicial
    data_antes = None if novo else banco.data_saldo
    mudou_saldo = saldo != saldo_antes or data_saldo != data_antes
    categoria_antes, banco_antes = (None, None) if novo else await _nomes_cadastro(session, banco)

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
        banco.categoria_id = categoria.id
        banco.banco_cadastro_id = cadastro.id if cadastro else None
        banco.nome = nome
        banco.plataforma = plataforma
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
    # O Histórico (a tabela fica fora do gatilho): o nome e, quando mudaram, a categoria, o banco do
    # cadastro e o saldo inicial (nunca a agência e a conta).
    itens = [nome]
    banco_depois = cadastro.nome if cadastro else None
    if not novo and categoria.nome != categoria_antes:
        itens.append(f"categoria {categoria_antes or '—'} → {categoria.nome}")
    if not novo and banco_depois != banco_antes:
        itens.append(f"banco {banco_antes or '—'} → {banco_depois or '—'}")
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


async def cadastros_das_contas(
    session: AsyncSession, bancos: Sequence[Banco]
) -> dict[UUID, ContaFinanceiraCategoria]:
    """M-1118, para a resposta: {categoria: a linha dela} das categorias destas contas. Só lê."""
    ids = {b.categoria_id for b in bancos if b.categoria_id is not None}
    if not ids:
        return {}
    linhas = await session.scalars(
        select(ContaFinanceiraCategoria).where(ContaFinanceiraCategoria.id.in_(ids))
    )
    return {c.id: c for c in linhas.all()}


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
        select(Banco.id, Banco.banco, Company.apelido, Banco.nome, Banco.tipo)
        .outerjoin(Company, Company.id == Banco.company_id)
        .where(Banco.id.in_(validos))
    )
    # M-1067: a conta financeira sem banco ou sem empresa (a carteira, o caixa) vai pelo nome.
    # M-1118: a carteira também leva o nome do banco do cadastro: vai pelo nome, como antes.
    return {
        validos[i]: f"{banco} de {apelido}" if tipo == "banco" and banco and apelido else nome
        for i, banco, apelido, nome, tipo in linhas.tuples()
    }
