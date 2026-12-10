"""O que a tela Celulares deixa no Histórico (Sistema › Histórico).

O middleware do Histórico só grava pedido HTTP que deu certo ou mudou o banco;
o WebSocket nem passa por ele, e "abrir" não muda o banco. Por isso cada
abertura, encerramento, falha e fim de sessão é gravado aqui, direto, com
quem, qual celular, início e fim. Cadastro e edição do celular ficam pelo
gatilho do banco (a tabela `celulares` tem o gatilho; as colunas *_enc saem
mascaradas).

Frases (coluna "ação"):
- "abriu a tela do celular"
- "não abriu a tela do celular" (itens: o motivo)
- "encerrou a tela do celular" (botão Encerrar)
- "a tela do celular fechou" (tempo máximo, sem uso, aba fechada, celular caiu…;
  com "via São Paulo" quando a tela passou pela ponte de São Paulo)
"""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import structlog

import app.db as _db
from app.historico.mascara import limpar_texto

logger = structlog.get_logger()

TELA = "Admin › Celulares"
PAGINA = "/celulares"
_SP = ZoneInfo("America/Sao_Paulo")

ABRIU = "abriu a tela do celular"
NAO_ABRIU = "não abriu a tela do celular"
ENCERROU = "encerrou a tela do celular"
FECHOU = "a tela do celular fechou"
# Item a mais no FECHOU quando os bytes passaram pela ponte de São Paulo.
VIA_SP = "via São Paulo"

# Motivo (código) → texto da coluna "itens".
MOTIVOS = {
    "wrong_password": "código errado",
    "codigo_obrigatorio": "sem o segundo código",
    "chave_em_dois_lugares": "chave do celular usada em dois lugares (aviso do túnel)",
    "chaves_desatualizadas": "arquivo de chaves do túnel desatualizado",
    "nao_conectou": "a tela não conectou (aba fechada ou rede caiu)",
    "muitas_tentativas": "código errado demais (travado 15 min)",
    "senha_nao_configurada": "segundo código não configurado no servidor",
    "muitas_aberturas": "aberturas demais seguidas",
    "inativo": "celular desativado",
    "sem_chave": "celular sem chave (não preparado)",
    "sem_senha_vnc": "celular sem senha da tela",
    "em_uso": "em uso por outra pessoa",
    "celular_offline": "celular fora do ar",
    "celular_sem_resposta": "celular não respondeu",
    "celular_erro": "celular deu erro ao ligar a tela",
    "celular_resposta_invalida": "celular respondeu errado",
    "ticket_invalido": "ticket inválido, vencido ou já usado",
    "sessao_trocada": "a sessão não está mais reservada",
    "sem_tela": "a tela do celular não abriu",
    "botao": "Encerrar",
    "tempo_maximo": "tempo máximo",
    "ocioso": "sem uso",
    "fechou": "aba fechada",
    "celular_caiu": "o celular caiu",
    "substituida": "aberta de novo em outra aba",
    "sumiu": "encerrada em outra tela",
    "desativado": "celular desativado/alterado",
    "erro": "erro na ponte",
    "desligar_falhou": "o celular não confirmou que parou a tela",
    "ponte_sp_parou": "a ponte de São Paulo parou de responder",
    "captura_de_outra_sessao": "a tela não foi parada: o celular já estava aberto em outra sessão",
}


def hora(dt: datetime | None) -> str:
    if dt is None:
        return "?"
    return dt.astimezone(_SP).strftime("%d/%m %H:%M")


def duracao(inicio: datetime | None, fim: datetime | None) -> str:
    if inicio is None or fim is None:
        return ""
    s = max(0, int((fim - inicio).total_seconds()))
    return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"


def item_celular(celular) -> str:
    nome = getattr(celular, "nome", None) or f"celular {getattr(celular, 'id', '?')}"
    titular = getattr(celular, "titular", None)
    return f"{nome} ({titular})" if titular else nome


async def registrar(
    *,
    user,
    acao: str,
    celular,
    status: int,
    itens: list[str],
    rota: str,
    caminho: str,
    metodo: str = "POST",
    ip: str | None = None,
) -> None:
    """Grava um evento. Nunca derruba quem chamou (o erro só vai ao log)."""
    texto = " · ".join([item_celular(celular), *[i for i in itens if i]])
    try:
        async with _db.SessionLocal() as s:
            from app.models import HistoricoEvento

            s.add(
                HistoricoEvento(
                    req_id=uuid4(),
                    ator_id=getattr(user, "id", None),
                    ator_nome=getattr(user, "name", None) or getattr(user, "email", None),
                    via="tela",
                    metodo=metodo,
                    rota=rota,
                    caminho=caminho,
                    tela=TELA,
                    pagina=PAGINA,
                    acao=acao,
                    status=status,
                    ip=ip,
                    corpo=None,
                    n_alteracoes=0,
                    itens_texto=limpar_texto(texto)[:1000],
                )
            )
            await s.commit()
    except Exception as e:  # noqa: BLE001 - o Histórico nunca derruba a tela
        logger.warning("celulares_historico_falhou", erro=type(e).__name__, acao=acao)
