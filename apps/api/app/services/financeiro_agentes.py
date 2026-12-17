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
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.equipe import Equipe
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroAgenteModelo
from app.models.pricing_tarefa import AREA_CONTAS, PricingTarefa
from app.services.nfse.texto import cnpj_valido, documento_valido, normalizar_documento

NOME_DO_PAPEL = {"fornecedor": "fornecedor", "cliente": "cliente"}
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
    session: AsyncSession, papel: str, nome: str, documento: str | None, ignorar: UUID | None
) -> None:
    """Nome (sem diferença de maiúscula) e CPF/CNPJ não se repetem no mesmo cadastro."""
    quem = NOME_DO_PAPEL[papel]
    q = select(FinanceiroAgente.nome).where(
        FinanceiroAgente.papel == papel, func.lower(FinanceiroAgente.nome) == nome.lower()
    )
    if ignorar is not None:
        q = q.where(FinanceiroAgente.id != ignorar)
    if (await session.execute(q.limit(1))).scalar_one_or_none() is not None:
        raise recusa("nome_repetido", f"Já existe um {quem} com o nome “{nome}”.", 409)
    if documento:
        q = select(FinanceiroAgente.nome).where(
            FinanceiroAgente.papel == papel, FinanceiroAgente.documento == documento
        )
        if ignorar is not None:
            q = q.where(FinanceiroAgente.id != ignorar)
        outro = (await session.execute(q.limit(1))).scalar_one_or_none()
        if outro is not None:
            raise recusa("documento_repetido", f"Este CPF / CNPJ já está no {quem} “{outro}”.", 409)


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


async def usos_por_tipo(session: AsyncSession, agente_id: UUID) -> tuple[int, int, int]:
    """(contas, tarefas, equipes): em quantas contas (Financeiro › Contas, M-727) o cadastro é o
    Fornecedor ou o Cliente, em quantas tarefas da Contas › Gerente (M-728) ele está marcado e em
    quantas equipes de venda (M-946) ele é o Fornecedor."""
    from app.services.financeiro_contas import contas_do_agente

    return (
        await contas_do_agente(session, agente_id),
        await tarefas_do_agente(session, agente_id),
        await equipes_do_agente(session, agente_id),
    )


async def usos(session: AsyncSession, agente_id: UUID) -> int:
    """Em quantas contas (Financeiro › Contas, M-727) o cadastro é o Fornecedor ou o Cliente e,
    desde a M-728, em quantas tarefas da Contas › Gerente ele está marcado, e desde a M-946 em
    quantas equipes ele é o Fornecedor (a soma). A lixeira só tira o que não tem uso (nas contas e
    nas equipes a chave do banco, RESTRICT, também não deixa; nas tarefas, só esta conta)."""
    return sum(await usos_por_tipo(session, agente_id))


def texto_dos_usos(n: int, tarefas: int = 0, equipes: int = 0) -> str:
    """O texto do uso: "sem uso" ou "em uso em " + o que houver de "N conta(s)", "N tarefa(s) da
    Contas › Gerente" (`tarefas`, M-728) e "N equipe(s) (Cadastros › Venda › Equipe)" (`equipes`,
    M-946), juntos como "a, b e c" (`n` = as contas)."""
    partes = []
    if n:
        partes.append(f"{n} conta" + ("" if n == 1 else "s"))
    if tarefas:
        partes.append(f"{tarefas} tarefa" + ("" if tarefas == 1 else "s") + " da Contas › Gerente")
    if equipes:
        partes.append(
            f"{equipes} equipe" + ("" if equipes == 1 else "s") + " (Cadastros › Venda › Equipe)"
        )
    if not partes:
        return "sem uso"
    return "em uso em " + " e ".join(x for x in (", ".join(partes[:-1]), partes[-1]) if x)


def frase_dos_usos(contas: int, tarefas: int = 0, equipes: int = 0) -> str:
    """O motivo do 409 "em uso" (a 1ª letra maiúscula, o resto como está: "Contas › Gerente")."""
    texto = texto_dos_usos(contas, tarefas, equipes)
    return texto[:1].upper() + texto[1:] + "."


# ───────────── M-971 (Prévia 171, 16/12/2026): Cliente modelo e Fornecedor modelo ─────────────
NOME_DO_PAPEL_PLURAL = {"fornecedor": "fornecedores", "cliente": "clientes"}
MSG_MODELO_NAO_ENCONTRADO = "Modelo não encontrado."
MSG_MODELO_REPETIDO = "Já existe um modelo com este nome."


async def conferir_modelo(session: AsyncSession, papel: str, modelo_id: UUID | None) -> None:
    """O modelo escolhido no cliente/fornecedor existe e é do MESMO papel (senão 422 "Modelo não
    encontrado."). Trava a linha do modelo para leitura até o fim da transação: a lixeira do modelo
    (que trava para escrever) espera, e não apaga entre a conferência e o gravar."""
    if modelo_id is None:
        return
    q = (
        select(FinanceiroAgenteModelo.id)
        .where(FinanceiroAgenteModelo.id == modelo_id, FinanceiroAgenteModelo.papel == papel)
        .with_for_update(read=True)
    )
    if (await session.execute(q)).scalar_one_or_none() is None:
        raise recusa("modelo_nao_encontrado", MSG_MODELO_NAO_ENCONTRADO)


async def nome_do_modelo(session: AsyncSession, modelo_id: UUID | None) -> str | None:
    if modelo_id is None:
        return None
    return await session.scalar(
        select(FinanceiroAgenteModelo.nome).where(FinanceiroAgenteModelo.id == modelo_id)
    )


async def usos_do_modelo(session: AsyncSession, modelo_id: UUID) -> int:
    """Quantos clientes/fornecedores usam o modelo."""
    q = (
        select(func.count())
        .select_from(FinanceiroAgente)
        .where(FinanceiroAgente.modelo_id == modelo_id)
    )
    return int((await session.execute(q)).scalar_one() or 0)


async def usos_por_modelo(session: AsyncSession, papel: str) -> dict[UUID, int]:
    """{modelo_id: quantos usam} dos clientes/fornecedores do papel (uma consulta só)."""
    q = (
        select(FinanceiroAgente.modelo_id, func.count())
        .where(FinanceiroAgente.papel == papel, FinanceiroAgente.modelo_id.is_not(None))
        .group_by(FinanceiroAgente.modelo_id)
    )
    return {modelo_id: int(n) for modelo_id, n in (await session.execute(q)).all()}


def texto_uso_do_modelo(papel: str, n: int) -> str:
    """'sem uso' / 'em uso em 1 cliente' / 'em uso em 3 fornecedores'."""
    if not n:
        return "sem uso"
    quem = NOME_DO_PAPEL[papel] if n == 1 else NOME_DO_PAPEL_PLURAL[papel]
    return f"em uso em {n} {quem}"


def frase_uso_do_modelo(papel: str, n: int) -> str:
    """O motivo do 409 (a 1ª letra maiúscula, como o "Em uso em 3 contas." do cadastro)."""
    texto = texto_uso_do_modelo(papel, n)
    return texto[:1].upper() + texto[1:] + "."
