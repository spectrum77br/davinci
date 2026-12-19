"""M-726: as regras de Cadastros › Financeiro › Fornecedor / Cliente.

- Tipo: Pessoa jurídica (PJ) ou Pessoa física (PF). Sem Tipo, não há CPF/CNPJ nem Inscrição
  estadual (os nomes da carga inicial ficam assim até alguém completar).
- PJ: CNPJ com os dígitos certos (aceita o alfanumérico de 07/2026) e Inscrição estadual (números
  ou "isento").
- PF: só CPF com os dígitos certos; nunca Inscrição estadual. Trocar uma PJ para PF apaga a
  Inscrição que estava gravada (não sobra dado de PJ escondido); mandar Inscrição junto com PF é
  recusado.
- Nome e CPF/CNPJ não se repetem dentro do mesmo cadastro (fornecedor ou cliente).
- M-985 (16/12/2026): o nome é gravado sempre em letras minúsculas (pedido do dono: "Trave o
  sistema"), aqui no `conferir`, no fornecedor novo do Reembolso e na carga do financeiro.
- M-747 (Prévia 142, Parte B): o Fornecedor tem Forma de pagamento (PIX ou Transferência), Chave
  PIX, Banco, Agência e Conta. Opcionais; o campo que não vale na Forma escolhida é apagado. O
  Cliente não tem dados de pagamento (mandar algum é recusado).
- M-728 (10/12/2026): o uso conta também as tarefas da Contas › Gerente que marcam o agente
  (`pricing_tarefas.agente_ids`, sem FK): excluir o único agente marcado numa tarefa nunca pode
  virar "Todos", então o marcado não sai (409 "em uso").
- M-971 (Prévia 171, 16/12/2026): o cliente/fornecedor tem um modelo (Cliente modelo / Fornecedor
  modelo, opcional) do MESMO papel. O modelo usado por alguém não sai ("em uso em 3 clientes").
- M-1099 (Financeiro passo 3, 18/12/2026): Fornecedor e Cliente viraram um cadastro só, o PARCEIRO.
  O papel não separa mais nada: nome e CPF/CNPJ não se repetem na tabela inteira, todos aceitam os
  dados de pagamento e as recusas dizem "parceiro". O parceiro tem `ativo` (as listas de escolha
  trazem só os ativos) e a Empresa do grupo (`company_id`). A lista traz A pagar e A receber.
- M-1100 (18/12/2026): o Parceiro modelo também sem papel (qualquer parceiro usa qualquer modelo),
  com a Categoria sugerida; o uso conta todos os parceiros ("em uso em 3 parceiros").
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.company import Company
from app.models.equipe import Equipe
from app.models.financeiro_contas import (
    FinanceiroAgente,
    FinanceiroAgenteModelo,
    FinanceiroCategoria,
    FinanceiroCategoriaGrupo,
    FinanceiroConta,
)
from app.models.pricing_tarefa import AREA_CONTAS, PricingTarefa
from app.services.nfse.texto import cnpj_valido, documento_valido, normalizar_documento

NOME_DO_PAPEL = {"fornecedor": "fornecedor", "cliente": "cliente"}
# M-1099: a palavra das recusas e das listas (Fornecedor e Cliente viraram o Parceiro).
PARCEIRO = "parceiro"
PARCEIROS = "parceiros"
MSG_NAO_ENCONTRADO = "Parceiro não encontrado."
ISENTO = "isento"
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_IE = re.compile(r"^\d{2,14}$")
# DDD + 9 + 8 números, com ou sem o 55: tem 11 números como o CPF, e é o engano mais comum.
_CELULAR = re.compile(r"(55)?[1-9][1-9]9\d{8}")


def recusa(codigo: str, mensagem: str, status: int = 422) -> HTTPException:
    return HTTPException(status, detail={"code": codigo, "mensagem": mensagem})


def inscricao_limpa(valor: str) -> str:
    """'isento' (qualquer caixa) ou só os números (tira ponto, traço, barra e espaço)."""
    if valor.strip().lower() == ISENTO:
        return ISENTO
    numeros = re.sub(r"[.\-/\s]", "", valor)
    if not _IE.fullmatch(numeros):
        raise recusa("ie_invalida", 'Inscrição estadual: só números ou "isento".')
    return numeros


def cpf_certo(doc: str) -> bool:
    """CPF com os 11 dígitos iguais (111.111.111-11) passa na conta dos dígitos, mas não existe."""
    return len(doc) == 11 and doc.isdigit() and len(set(doc)) > 1 and documento_valido(doc)


def documento_errado(digitado: str, nome: str) -> str:
    """Por que o CPF ou o CNPJ não vale (15/12/2026: o celular do cliente no campo do CPF dava só
    "CPF inválido.", e quem digitou tentou com e sem traço)."""
    doc = re.sub(r"[^0-9A-Za-z]", "", digitado)
    # O documento está certo e o Tipo é que não: antes do celular, porque 1 em cada 12 CPFs tem
    # cara de celular.
    if nome == "CPF" and cnpj_valido(doc):
        return "CPF inválido: este número é um CNPJ. Confira o Tipo."
    if nome == "CNPJ" and cpf_certo(doc):
        return "CNPJ inválido: este número é um CPF. Confira o Tipo."
    if _CELULAR.fullmatch(doc):
        return f"{nome} inválido: este número parece um celular. Confira e digite o CPF ou o CNPJ."
    if not doc.isdigit():
        return f"{nome} inválido: confira e digite só o CPF ou o CNPJ."
    if len(doc) != (11 if nome == "CPF" else 14):
        return f"{nome} inválido: aqui há {len(doc)} números. O CPF tem 11 e o CNPJ tem 14."
    return f"{nome} inválido: algum número está errado. Confira e digite de novo."


def conferir(dados: dict[str, Any], mudou: set[str]) -> dict[str, Any]:
    """Confere e limpa os campos JÁ JUNTADOS (o gravado + o que mudou). Devolve os campos a gravar.
    `mudou` = os campos que vieram neste pedido (para saber se a Inscrição foi mandada agora)."""
    out = dict(dados)
    # M-985 (16/12/2026): o nome do Fornecedor e do Cliente é gravado sempre em letras minúsculas
    # ("Ç" → "ç" também). No PATCH o nome gravado passa por aqui junto: editar qualquer campo de um
    # cadastro também deixa o nome em minúsculas.
    if out.get("nome"):
        out["nome"] = out["nome"].lower()
    tipo = out.get("tipo_pessoa")

    digitado = out.get("documento")
    if digitado:
        doc = normalizar_documento(digitado)
        if not tipo:
            raise recusa(
                "tipo_obrigatorio",
                "Escolha o Tipo (Pessoa jurídica ou Pessoa física) antes do CPF / CNPJ.",
            )
        if tipo == "PJ" and not (len(doc) == 14 and cnpj_valido(doc)):
            raise recusa("cnpj_invalido", documento_errado(digitado, "CNPJ"))
        if tipo == "PF" and not cpf_certo(doc):
            raise recusa("cpf_invalido", documento_errado(digitado, "CPF"))
        out["documento"] = doc
    else:
        out["documento"] = None

    ie = out.get("inscricao_estadual")
    if ie:
        if tipo != "PJ":
            if "inscricao_estadual" in mudou:
                raise recusa("ie_so_pj", "Inscrição estadual só para Pessoa jurídica.")
            ie = None
        else:
            ie = inscricao_limpa(ie)
    out["inscricao_estadual"] = ie or None

    email = out.get("email")
    if email and not _EMAIL.fullmatch(email):
        raise recusa("email_invalido", "E-mail inválido.")
    out.update(pagamento_limpo(out))
    return out


CAMPOS_PAGAMENTO = ("forma_pagamento", "chave_pix", "banco", "agencia", "conta")
# O que vale em cada Forma (M-747): o resto fica vazio, como o campo desligado da janela.
_VALE_NA_FORMA = {"pix": ("chave_pix",), "transferencia": ("banco", "agencia", "conta")}


def pagamento_limpo(dados: dict[str, Any]) -> dict[str, Any]:
    """Os 5 campos de pagamento já coerentes: com PIX só a Chave PIX; com Transferência só Banco,
    Agência e Conta; sem Forma, nenhum. No cadastro são opcionais (quem decide se o fornecedor
    pode receber conta a pagar é `FinanceiroAgente.com_dados_de_pagamento`)."""
    forma = dados.get("forma_pagamento") or None
    valem = _VALE_NA_FORMA.get(forma or "", ())
    return {
        "forma_pagamento": forma,
        **{c: (dados.get(c) or None) if c in valem else None for c in CAMPOS_PAGAMENTO[1:]},
    }


async def conferir_repetidos(
    session: AsyncSession, nome: str, documento: str | None, ignorar: UUID | None
) -> None:
    """Nome (sem diferença de maiúscula) e CPF/CNPJ não se repetem. M-1099: na tabela inteira (o
    papel não separa mais: Fornecedor e Cliente são o mesmo Parceiro)."""
    q = select(FinanceiroAgente.nome).where(func.lower(FinanceiroAgente.nome) == nome.lower())
    if ignorar is not None:
        q = q.where(FinanceiroAgente.id != ignorar)
    if (await session.execute(q.limit(1))).scalar_one_or_none() is not None:
        raise recusa("nome_repetido", f"Já existe um {PARCEIRO} com o nome “{nome}”.", 409)
    if documento:
        q = select(FinanceiroAgente.nome).where(FinanceiroAgente.documento == documento)
        if ignorar is not None:
            q = q.where(FinanceiroAgente.id != ignorar)
        outro = (await session.execute(q.limit(1))).scalar_one_or_none()
        if outro is not None:
            raise recusa(
                "documento_repetido", f"Este CPF / CNPJ já está no {PARCEIRO} “{outro}”.", 409
            )


async def conferir_empresa(session: AsyncSession, company_id: UUID | None) -> None:
    """M-1099: a Empresa do grupo existe em Cadastros › Empresas (travada como o modelo: a exclusão
    da empresa ao mesmo tempo espera)."""
    if company_id is None:
        return
    q = select(Company.id).where(Company.id == company_id).with_for_update(read=True)
    if (await session.execute(q)).scalar_one_or_none() is None:
        raise recusa("empresa_nao_encontrada", "Empresa não encontrada.")


async def somas_em_aberto(
    session: AsyncSession, ids: list[UUID] | None = None
) -> dict[UUID, tuple[Decimal | None, Decimal | None]]:
    """M-1099: {parceiro: (A pagar, A receber)} — a soma das contas a pagar sem Pago e das contas a
    receber (todas, até o passo 4 trazer a baixa da Receber). None = nenhuma conta ("—")."""
    a_pagar = func.sum(FinanceiroConta.valor).filter(
        FinanceiroConta.tipo == "pagar", FinanceiroConta.pago_em.is_(None)
    )
    n_pagar = func.count().filter(
        FinanceiroConta.tipo == "pagar", FinanceiroConta.pago_em.is_(None)
    )
    a_receber = func.sum(FinanceiroConta.valor).filter(FinanceiroConta.tipo == "receber")
    n_receber = func.count().filter(FinanceiroConta.tipo == "receber")
    q = (
        select(FinanceiroConta.agente_id, a_pagar, n_pagar, a_receber, n_receber)
        .where(FinanceiroConta.agente_id.is_not(None))
        .group_by(FinanceiroConta.agente_id)
    )
    if ids is not None:
        if not ids:
            return {}
        q = q.where(FinanceiroConta.agente_id.in_(ids))
    saida: dict[UUID, tuple[Decimal | None, Decimal | None]] = {}
    for agente_id, pagar, np, receber, nr in (await session.execute(q)).all():
        saida[agente_id] = (
            (pagar or Decimal("0")) if np else None,
            (receber or Decimal("0")) if nr else None,
        )
    return saida


async def tarefas_do_agente(session: AsyncSession, agente_id: UUID) -> int:
    """M-728: em quantas tarefas da Contas › Gerente o cadastro está marcado (`agente_ids`)."""
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(PricingTarefa)
                .where(
                    PricingTarefa.area == AREA_CONTAS,
                    PricingTarefa.agente_ids.any(agente_id),
                )
            )
        ).scalar_one()
        or 0
    )


async def equipes_do_agente(session: AsyncSession, agente_id: UUID) -> int:
    """M-946: em quantas equipes (Cadastros › Venda › Equipe) o cadastro é o Fornecedor."""
    q = select(func.count()).select_from(Equipe).where(Equipe.fornecedor_id == agente_id)
    return int((await session.execute(q)).scalar_one() or 0)


async def juncoes_do_agente(session: AsyncSession, agente_id: UUID) -> int:
    """M-1105: em quantas Regras de lançamento (só a DUIMP tem parceiro) o cadastro é o Parceiro
    (FK RESTRICT). Sem a tabela no banco, nenhuma."""
    from app.models.financeiro_juncoes import FinanceiroJuncao
    from app.services.financeiro_juncoes import tabela_existe

    if not await tabela_existe(session):
        return 0
    q = select(func.count()).select_from(FinanceiroJuncao)
    q = q.where(FinanceiroJuncao.parceiro_id == agente_id)
    return int((await session.execute(q)).scalar_one() or 0)


async def usos_por_tipo(session: AsyncSession, agente_id: UUID) -> tuple[int, int, int, int]:
    """(contas, tarefas, equipes, junções): em quantas contas (Financeiro › Contas, M-727) o
    cadastro é o Fornecedor ou o Cliente, em quantas tarefas da Contas › Gerente (M-728) ele está
    marcado, em quantas equipes de venda (M-946) ele é o Fornecedor e (M-1105) em quantas Regras de
    lançamento ele é o Parceiro."""
    from app.services.financeiro_contas import contas_do_agente

    return (
        await contas_do_agente(session, agente_id),
        await tarefas_do_agente(session, agente_id),
        await equipes_do_agente(session, agente_id),
        await juncoes_do_agente(session, agente_id),
    )


async def usos(session: AsyncSession, agente_id: UUID) -> int:
    """Em quantas contas (Financeiro › Contas, M-727) o cadastro é o Fornecedor ou o Cliente e,
    desde a M-728, em quantas tarefas da Contas › Gerente ele está marcado, e desde a M-946 em
    quantas equipes ele é o Fornecedor (a soma). A lixeira só tira o que não tem uso (nas contas e
    nas equipes a chave do banco, RESTRICT, também não deixa; nas tarefas, só esta conta)."""
    return sum(await usos_por_tipo(session, agente_id))


def texto_dos_usos(n: int, tarefas: int = 0, equipes: int = 0, juncoes: int = 0) -> str:
    """O texto do uso: "sem uso" ou "em uso em " + o que houver de "N conta(s)", "N tarefa(s) da
    Contas › Gerente" (`tarefas`, M-728), "N equipe(s) (Cadastros › Venda › Equipe)" (`equipes`,
    M-946) e "N regra(s) de lançamento (Cadastros › Financeiro)" (`juncoes`, M-1105), juntos como
    "a, b e c" (`n` = as contas)."""
    partes = []
    if n:
        partes.append(f"{n} conta" + ("" if n == 1 else "s"))
    if tarefas:
        partes.append(f"{tarefas} tarefa" + ("" if tarefas == 1 else "s") + " da Contas › Gerente")
    if equipes:
        partes.append(
            f"{equipes} equipe" + ("" if equipes == 1 else "s") + " (Cadastros › Venda › Equipe)"
        )
    if juncoes:
        partes.append(
            f"{juncoes} regra"
            + ("" if juncoes == 1 else "s")
            + " de lançamento (Cadastros › Financeiro)"
        )
    if not partes:
        return "sem uso"
    return "em uso em " + " e ".join(x for x in (", ".join(partes[:-1]), partes[-1]) if x)


def frase_dos_usos(contas: int, tarefas: int = 0, equipes: int = 0, juncoes: int = 0) -> str:
    """O motivo do 409 "em uso" (a 1ª letra maiúscula, o resto como está: "Contas › Gerente")."""
    texto = texto_dos_usos(contas, tarefas, equipes, juncoes)
    return texto[:1].upper() + texto[1:] + "."


# ───────────── M-971 (Prévia 171, 16/12/2026): Cliente modelo e Fornecedor modelo ─────────────
# M-1100 (18/12/2026): um cadastro só, o Parceiro modelo (sem papel), com a Categoria sugerida.
# M-1117 (19/12/2026): na tela, o Parceiro modelo virou a "categoria de parceiro" (a subaba
# Categoria de Cadastros › Financeiro › Parceiro); só as frases que a pessoa lê mudam (códigos,
# rotas e tabela ficam).
NOME_DO_PAPEL_PLURAL = {"fornecedor": "fornecedores", "cliente": "clientes"}
MSG_MODELO_NAO_ENCONTRADO = "Categoria de parceiro não encontrada."
MSG_MODELO_REPETIDO = "Já existe uma categoria de parceiro com este nome."
MSG_CATEGORIA_NAO_ENCONTRADA = "Categoria não encontrada."


async def conferir_modelo(session: AsyncSession, modelo_id: UUID | None) -> None:
    """O modelo escolhido no parceiro existe (senão 422 "Categoria de parceiro não encontrada.").
    M-1100: qualquer modelo (sem papel). Trava a linha do modelo para leitura até o fim da
    transação: a lixeira do modelo (que trava para escrever) espera, e não apaga entre a
    conferência e o gravar."""
    if modelo_id is None:
        return
    q = (
        select(FinanceiroAgenteModelo.id)
        .where(FinanceiroAgenteModelo.id == modelo_id)
        .with_for_update(read=True)
    )
    if (await session.execute(q)).scalar_one_or_none() is None:
        raise recusa("modelo_nao_encontrado", MSG_MODELO_NAO_ENCONTRADO)


async def conferir_categoria(session: AsyncSession, categoria_id: UUID | None) -> None:
    """M-1100: a Categoria sugerida escolhida existe e está ATIVA (senão 422 "Categoria não
    encontrada."). Travada para leitura: a exclusão da categoria ao mesmo tempo espera."""
    if categoria_id is None:
        return
    q = (
        select(FinanceiroCategoria.ativa)
        .where(FinanceiroCategoria.id == categoria_id)
        .with_for_update(read=True)
    )
    if (await session.execute(q)).scalar_one_or_none() is not True:
        raise recusa("categoria_nao_encontrada", MSG_CATEGORIA_NAO_ENCONTRADA)


async def nome_do_modelo(session: AsyncSession, modelo_id: UUID | None) -> str | None:
    if modelo_id is None:
        return None
    return await session.scalar(
        select(FinanceiroAgenteModelo.nome).where(FinanceiroAgenteModelo.id == modelo_id)
    )


async def categorias_com_grupo(session: AsyncSession, ids: set[UUID]) -> dict[UUID, str]:
    """M-1100: {categoria: "Compras › IMPORTADO"} (sem grupo, só o nome), uma leitura só."""
    if not ids:
        return {}
    # M-1115: o grupo é o cadastro do Grupo (antes, outra categoria); o texto é o mesmo.
    linhas = await session.execute(
        select(FinanceiroCategoria.id, FinanceiroCategoria.nome, FinanceiroCategoriaGrupo.nome)
        .outerjoin(
            FinanceiroCategoriaGrupo, FinanceiroCategoriaGrupo.id == FinanceiroCategoria.grupo_id
        )
        .where(FinanceiroCategoria.id.in_(ids))
    )
    return {i: f"{g} › {n}" if g else n for i, n, g in linhas.all()}


async def usos_do_modelo(session: AsyncSession, modelo_id: UUID) -> int:
    """Quantos parceiros usam o modelo."""
    q = (
        select(func.count())
        .select_from(FinanceiroAgente)
        .where(FinanceiroAgente.modelo_id == modelo_id)
    )
    return int((await session.execute(q)).scalar_one() or 0)


async def usos_por_modelo(session: AsyncSession) -> dict[UUID, int]:
    """{modelo_id: quantos parceiros usam} (uma consulta só). M-1100: todos os parceiros."""
    q = (
        select(FinanceiroAgente.modelo_id, func.count())
        .where(FinanceiroAgente.modelo_id.is_not(None))
        .group_by(FinanceiroAgente.modelo_id)
    )
    return {modelo_id: int(n) for modelo_id, n in (await session.execute(q)).all()}


def texto_uso_do_modelo(n: int) -> str:
    """'sem uso' / 'em uso em 1 parceiro' / 'em uso em 3 parceiros'."""
    if not n:
        return "sem uso"
    return f"em uso em {n} {PARCEIRO if n == 1 else PARCEIROS}"


def frase_uso_do_modelo(n: int) -> str:
    """O motivo do 409 (a 1ª letra maiúscula, como o "Em uso em 3 contas." do cadastro)."""
    texto = texto_uso_do_modelo(n)
    return texto[:1].upper() + texto[1:] + "."
