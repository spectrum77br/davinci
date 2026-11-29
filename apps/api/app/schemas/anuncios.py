"""Atualizar por conta (M-160): corpos e respostas de /api/anuncios/atualizar-contas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class AtualizarContasIn(BaseModel):
    # "Geral" manda as contas visíveis (dos filtros); "Por conta", as marcadas.
    # Lista vazia é recusada (400 sem_contas). O servidor só estreita: conta
    # arquivada, do Bling ou fora da equipe de quem pede é ignorada.
    integration_ids: list[UUID] = Field(max_length=500)
    # Só para o registro do job (o servidor trata as duas iguais).
    modo: Literal["geral", "por_conta"] | None = None


class AtualizarContasOut(BaseModel):
    job_id: UUID
    contas: int  # contas que a tarefa vai tratar (depois da régua)
    com_leitor: int  # dessas, as que têm leitor (as outras saem "pulada")
    ignoradas: int  # pedidas e fora da régua (arquivada, Bling, outra equipe, inexistente)


class UltimaLeituraOut(BaseModel):
    origem: str
    resultado: str  # em_andamento | lida_inteira | incompleta | erro
    motivo: str | None = None
    iniciou_em: datetime
    terminou_em: datetime | None = None


class ContaParaAtualizarOut(BaseModel):
    integration_id: UUID
    conta: str  # Integration.name
    plataforma: str  # ml, shopee, amazon, tiktok, temu, shein, magalu, carrefour
    plataforma_nome: str  # "Mercado Livre", "Shopee", …
    rotulo: str  # "conta · Plataforma" (o item do menu "Por conta")
    equipe: str | None = None  # "1" | "2" | "3" (Londres/Israel/Marrocos) ou None
    leitor: str | None = None  # "vincular" | "lista" (Carrefour) | None (sem leitor: pulada)
    tem_leitor: bool
    guarda_variacoes: bool  # a leitura grava a listing_variations (liberação por etapa)
    ultima_leitura: UltimaLeituraOut | None = None


class MassaEmAndamentoOut(BaseModel):
    job_id: str | None = None
    tipo: str | None = None
    gatilho: str | None = None
    quem: str | None = None
    desde: str | None = None
    rotulo: str | None = None
    message: str  # "Já tem o Vincular rodando, de harry, desde 14:02. Tente quando terminar."


class ContasParaAtualizarOut(BaseModel):
    contas: list[ContaParaAtualizarOut]  # A–Z por conta e plataforma
    total: int
    com_leitor: int
    pode_atualizar: bool  # Produtos › editar
    em_andamento: MassaEmAndamentoOut | None = None  # outra rodada de massa (o POST daria 409)
