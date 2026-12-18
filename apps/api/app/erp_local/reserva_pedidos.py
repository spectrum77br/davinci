"""M-540 + M-544 (06/12/2026): o Reservado do ERP calculado pelos pedidos do DaVinci.

Pedido do dono (M-540, respostas da M-538): "A reserva de estoque é feita no momento que o pedido
chega ao DaVinci, no caso, status em aberto." Correção da M-544: a reserva segue as caixinhas
Lançar reserva e Retornar reserva do quadro de transições (criadas pela M-543), e não mais
Estornar/Lançar estoque. Desenho: relatorios/mudancas_06dez/m540/desenho_m540.md.

- O livro guarda o que cada pedido reservou: `reserva_pedidos` (uma linha por pedido, com os itens
  e as peças de cada item) e `reserva_pedidos_pecas` (as peças VIVAS, uma linha por pedido e peça).
  Com a chave ligada ou pausada, o Reservado de cada Simples (`balances.reserved`, depósito geral)
  é a soma das peças vivas do livro (`invariante`; o release acusa `reserva_pedidos_mismatch`).
- As regras são funções puras (M-544): `efeito_da_linha` (Lançar = nasce, tirando antes a viva;
  só Retornar = sai; nenhuma = continua), `caixinhas_da_troca` (vale a cópia das caixinhas gravada
  com a troca, a partir do marco da carga da M-543; antes dele, a regra derivada do que a linha
  guardou), `efeito_da_troca` (com a regra d do menor caminho único, D1), `compor` e
  `replay_pedido` (o histórico inteiro de um pedido, usado pela correção e pelo refazer).
- Os comandos `stock.reserva.*` gravam pelo `LocalERP.execute_in`, sempre com físico 0 e
  `livre_negativo` (a trava de saldo nunca recusa a reserva; o Disponível pode ficar negativo).
  Nunca pela porta HTTP (api.py recusa com 403) e sem prévia de anúncios (core.execute_in).
- O motor (`rodada`) roda a cada 60 s numa thread do erp_worker (service_loop.reserva_loop): lê o
  DaVinci numa consulta só, READ ONLY, e só age com a chave ligada. Um pedido que falha fica
  segurado (`reserva_pedidos_pendentes`) e é refeito pelo histórico inteiro dele, sem limite.
- A correção única (reserva_pedidos_m540.py) usa `sql_correcao`, `sql_carga_m543`,
  `livro_desejado`, `motivos_da_leitura`, `gravar_livro`, `gravar_lotes`, `ligar_gravacao`,
  `desfazer_gravacao`, `pausar`, `retomar` e `refazer_agora`, sempre com a `trava_da_rodada`
  tomada. A API está descrita em relatorios/mudancas_06dez/m540/interface_nucleo.md.
- 07/12/2026 (M-592): o pedido vivo no livro que não existe mais tem a reserva solta pelo motor,
  só com a ausência confirmada (excluído no espelho, 404 do Bling com contraprova ou sumido do
  espelho 24 h; rede, 401, 429 e 5xx nunca soltam). Histórico: "Reserva solta: pedido N não existe
  mais". O motor lê o Bling (`ler_no_bling`, só GET) apenas do sumido, do vivo sem situação e do
  parado há 30 dias; as respostas ficam em `reserva_pedidos_bling`. Um pedido só, à mão:
  reserva_pedidos_soltar --nao-existe.
- 07/12/2026 (M-592, revisão): a falha de leitura não apaga a última resposta do Bling (200/404
  numa coluna, a última falha em outra). O 200 depois do sumiço segura as 24 h, mesmo que a
  releitura falhe; e as 24 h só soltam depois de o Bling ter sido perguntado desde o sumiço (até
  lá, a rodada espera).
- 07/12/2026 (M-592, revisão 2): o pedido PRÓPRIO do ERP (compat_ids 'order', inclusive o copiado
  do Bling na troca de sistema, com o id de lá) nunca solta pelas 24 h de sumido nem pelo Bling:
  só quando o próprio ERP diz que ele não existe mais (`proprios_fora_do_erp`: na lixeira ou sem o
  pedido na tabela). E a rodada não lê mais o Bling com a trava tomada: ela deixa os pedidos a
  ler na fila (`reserva_pedidos_bling_fila`); a rodada só usa as respostas guardadas em
  `reserva_pedidos_bling`.
- 07/12/2026 (M-592, revisão 3): o "excluido" do espelho também não solta o pedido próprio (o ERP
  nunca manda exclusão: para ele o "excluido" só vem do Bling, da cópia velha apagada lá depois
  da troca de sistema). E a fila é lida no Bling num fio próprio do erp_worker
  (service_loop.reserva_bling_loop, a cada minuto, `ler_fila_no_bling` com a `trava_do_bling`);
  o fio da rodada nunca chama o Bling, e o Bling lento ou em 429 não atrasa a reserva dos
  pedidos novos.
- 07/12/2026 (M-592, revisão 4): o 404 guardado não vale mais para sempre. Só solta se foi lido
  DEPOIS do último sinal de vida do pedido (a última troca no histórico/livro e a última
  atualização do espelho, `_vida`); se é de antes (o pedido renasceu depois do 404), a resposta é
  descartada e o pedido volta para a fila de leitura do Bling (`_sem_404_velho`).
- 14/12/2026 (Marco: "quando o pedido entra mas está em aguardando pagamento está caindo a
  reserva já"; "Sim, segura"): o pedido da AliExpress ou da Shein que entra no sistema já em Em
  aberto com a loja ainda esperando o pagamento NÃO reserva (o 314432 reservou 25 min assim). Quem
  diz é a planilha do UpSeller, a única leitura dessas duas lojas (`upseller_orders`: `state` =
  "Não Pago", `last_seen` = a última planilha que trouxe a venda), e só vale enquanto o robô a
  repete (`NAO_PAGO_VALE`): robô parado ou venda fora da janela dele, o pedido reserva como antes.
  O pedido fica em `reserva_pedidos_nao_pagos`, fora de todos os passos da rodada (como o
  segurado); quando a loja recebe (ou a planilha para de dizer), o motor o refaz pelo histórico
  inteiro. Só segura quem ainda não tem reserva viva: a viva nunca sai por isso. Shopee, Mercado
  Livre, TikTok, Amazon e Temu ficam de fora (só entram no sistema pagos; a leitura do ERP é que
  chega minutos depois e a regra atrasaria a reserva deles).

Nada é escrito no Bling nem no DaVinci.
"""

# ruff: noqa: S608 — o SQL montado aqui só leva nomes fixos de tabela, o schema conferido por regex
# e números inteiros nossos.

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
import unicodedata
from collections import Counter, defaultdict, deque
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.erp_local import armazem
from app.erp_local.core import ERPError, dumps, number, sku_taken, text

log = logging.getLogger("erp.reserva")

DEPOT = "geral"
EM_ABERTO = "6"
# Em aberto, Em digitação e Verificar Cancelamento: o pedido parte vivo nelas ("partida igual": o
# de antes do histórico e, desde 07/12/2026, o lido novo já numa delas) e o relatório não aponta
# reserva viva nelas. Regra g da M-544: nem em destino de linha com Lançar reserva (`vivas_ok`).
VIVAS_FIXAS = frozenset({"6", "21", "83962"})
# De onde vieram as caixinhas de uma decisão (`reserva_pedidos_eventos.fonte`, item 4.3):
# copia = a cópia gravada com a troca (a partir do marco da carga da M-543); derivada = cópia
# antiga ou da janela 0585 → carga (destino Em aberto lança; Estornar/Lançar estoque retorna);
# quadro = a linha do quadro atual (troca sem cópia); caminho = o menor caminho único (regra d);
# sem_caminho = nenhum ou vários menores caminhos; autolaco = de igual a para; sem_de = 1ª leitura
# sem situação de antes; novo = pedido lido novo já em Em aberto, Em digitação ou Verificar
# Cancelamento (`VIVAS_FIXAS`); ausente = 07/12/2026 (M-592): o pedido não existe mais (excluído
# no espelho, 404 no Bling ou sumido do espelho há 24 h) e a reserva foi solta.
FONTES = (
    "copia",
    "derivada",
    "quadro",
    "caminho",
    "sem_caminho",
    "autolaco",
    "sem_de",
    "novo",
    "ausente",
)
ESTADOS = ("desligada", "ligada", "pausada")
COMMANDS = (
    "stock.reserva.pedido",
    "stock.reserva.ajuste",
    "stock.reserva.correcao",
    "stock.reserva.desfazer",
)
# core.execute_in: estes comandos não gravam a prévia dos anúncios (stock_intents).
SEM_PREVIA = frozenset(COMMANDS)
ACOES = ("nasce", "sai", "refaz", "acerta", "nada")
ORIGENS = ("historico", "novo", "itens", "codigo", "conferencia", "refazer", "correcao")
ATOR = "reserva pelos pedidos"
LIMITE_CAMINHOS = 50
LIMITE_LEITURA = 5000
SOBREPOSICAO = 500
DIVERGENCIA = timedelta(minutes=15)
ESPERA_PRIMEIRA = 60
ESPERA_MAXIMA = 3600
TENTATIVAS_NO_RELATORIO = 6
HORA_DO_RELATORIO = (10, 50)  # UTC: 07:50 em Brasília; o DaVinci avisa às 08:15
TRAVA_ESPERA = 120.0
MAIORES = 20
LISTA_MAXIMA = 200
# Os nomes da carga (models/pedido_situacao.SITUACOES_DA_CARGA), para quando a leitura não traz.
NOMES = {
    "6": "Em aberto",
    "9": "Atendido",
    "12": "Cancelado",
    "15": "Em andamento",
    "21": "Em digitação",
    "83953": "Entregue",
    "83955": "Aguardando Cancelamento",
    "83956": "Perdimento",
    "83957": "Aguardando Devolução",
    "83960": "Problemas",
    "83962": "Verificar Cancelamento",
    "84677": "Manutenção",
    "545902": "Resolvido",
    "excluido": "Excluído",
}
# Resultado de cada item do pedido no livro (`reserva_pedidos.itens`).
RESULTADOS = (
    "pecas",
    "nao_encontrado",
    "quantidade",
    "servico",
    "estrutura",
    "conferencia",
    "sem_codigo",
)
# Itens que são abertos de novo a cada rodada: quando passam a reservar, o pedido é refeito (D13).
REABRE = frozenset({"nao_encontrado", "conferencia", "estrutura"})
MOTIVO_NASCE = "Reserva pedido {numero}"
MOTIVO_SAI = "Reserva pedido {numero} saiu: {texto}"
MOTIVO_ZERA = "M-540: tira o Reservado parado (era {era})"
MOTIVO_DESFAZ = "M-540 desfeito: tira a reserva dos pedidos e volta o parado ({alvo})"
ESPELHO_SO_ESTOQUE = "reserva pelos pedidos ligada: o espelho copia só o Estoque"
QUADRO_SEM_LANCAR = (
    "quadro sem Lançar reserva: nenhuma troca faz a reserva nascer (grave a carga da M-543)"
)
# 07/12/2026 (M-592), pedido do dono: "não precisa mexer no bling, só excluir do davinci". Pedido
# vivo no livro que não existe mais tem a reserva solta pelo próprio motor, só com a ausência
# confirmada: o espelho do DaVinci marcou "excluido" (webhook pedido.exclusao do Bling), a leitura
# do pedido no Bling deu 404 (com a contraprova de um pedido que o Bling tem) ou o pedido sumiu do
# espelho e ficou sumido 24 h seguidas. Rede, 401, 429 e 5xx nunca soltam. Nada vai para o Bling.
FONTE_AUSENTE = "ausente"
MOTIVO_SOLTA = "Reserva solta: pedido {numero} não existe mais"
PORQUE_EXCLUIDO = "excluído no Bling (o espelho do DaVinci marcou excluído)"
PORQUE_404 = "o Bling respondeu 404 em {quando}"
PORQUE_SUMIDO = "sumido do espelho do DaVinci desde {quando}"
# 07/12/2026 (M-592, revisão 2): o pedido próprio do ERP só solta pelo que o próprio ERP diz dele.
PORQUE_ERP_LIXEIRA = "pedido próprio do ERP, excluído no ERP (lixeira)"
PORQUE_ERP_SEM = "pedido próprio do ERP que o ERP não tem mais"
# `reserva_pedidos_divergencias.davinci` do pedido vivo que não veio na leitura do espelho: a linha
# guarda desde quando (`desde`) e sai quando ele volta ou quando a reserva é solta.
SUMIDO = "sumido"
SUMIDO_CONFIRMA = timedelta(hours=24)
# Mais sumidos que isto numa rodada é leitura do espelho com defeito, não pedido apagado: nenhum
# solta pelas 24 h enquanto durar (o 404 do Bling e o excluído seguem valendo).
SUMIDOS_DEMAIS = 20
# Quem é lido no Bling: o sumido (antes das 24 h), o vivo sem situação no espelho e o vivo há mais
# de PARADO no espelho (o 216692 era de 15/09/2025, parado em Em digitação). O pedido próprio do
# ERP (compat_ids 'order') nunca: o Bling não o tem e responderia 404. Desde 07/12/2026 (M-592,
# revisão 2) a rodada só deixa o pedido na fila (`reserva_pedidos_bling_fila`); quem lê é
# `ler_fila_no_bling`, no fio próprio da leitura do Bling (07/12/2026, M-592, revisão 3:
# service_loop.reserva_bling_loop), nunca no fio da rodada.
PARADO = timedelta(days=30)
RELER_EXISTE = timedelta(hours=24)
RELER_FALHA = timedelta(hours=1)
BLING_LOTE = 19  # + a contraprova = 20 chamadas, o lote do bling_payables (BATCH)
BLING_ESPERA = 90  # segundos para a leitura no Bling (compat_shadow.host_reader)
# Sem a contraprova o Bling nem é chamado: a resposta não é guardada (não conta como pergunta).
SEM_CONTRAPROVA = "falhou: sem contraprova"
BRASILIA = ZoneInfo("America/Sao_Paulo")
# 14/12/2026: o pedido que a loja ainda não recebeu (ver o cabeçalho). As lojas lidas só pela
# planilha do UpSeller, o "Estado do Pedido" que segura (sem acento e sem maiúsculas) e por quanto
# tempo a última planilha vale (o robô manda uma a cada 10 min).
NAO_PAGO_CANAIS = ("aliexpress", "shein")
NAO_PAGO = "nao pago"
NAO_PAGO_VALE = timedelta(minutes=30)
PASSO_PAGAMENTO = "pagamento"

SCHEMA = """
CREATE TABLE IF NOT EXISTS reserva_pedidos_meta (
 id INTEGER PRIMARY KEY CHECK (id=1),
 estado TEXT NOT NULL DEFAULT 'desligada' CHECK (estado IN ('desligada','ligada','pausada')),
 mudou_em TEXT, mudou_por TEXT, gravacao TEXT, calculo_em TEXT, inicio_historico TEXT,
 carga_m543_em TEXT,
 cursor INTEGER NOT NULL DEFAULT 0, ultima_rodada_em TEXT, ultima_rodada TEXT, relatorio_dia TEXT);
INSERT OR IGNORE INTO reserva_pedidos_meta(id) VALUES (1);
CREATE TABLE IF NOT EXISTS reserva_pedidos (
 bling_id INTEGER PRIMARY KEY, numero TEXT NOT NULL,
 estado TEXT NOT NULL CHECK (estado IN ('viva','saiu','desfeita')),
 versao INTEGER NOT NULL DEFAULT 0, situacao TEXT, itens TEXT NOT NULL,
 nasceu_em TEXT, nasceu_origem TEXT, nasceu_troca TEXT, nasceu_hist INTEGER,
 saiu_em TEXT, saiu_origem TEXT, saiu_troca TEXT, saiu_hist INTEGER,
 ultima_troca TEXT, ultima_troca_em TEXT, ultima_hist INTEGER, ultimo_efeito TEXT,
 alerta TEXT, operation_key TEXT, atualizado_em TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reserva_pedidos_pecas (
 bling_id INTEGER NOT NULL REFERENCES reserva_pedidos(bling_id) ON DELETE CASCADE,
 sku TEXT NOT NULL, quantidade TEXT NOT NULL, PRIMARY KEY (bling_id, sku));
CREATE INDEX IF NOT EXISTS reserva_pedidos_pecas_sku ON reserva_pedidos_pecas(sku);
CREATE TABLE IF NOT EXISTS reserva_pedidos_eventos (
 id INTEGER PRIMARY KEY AUTOINCREMENT, gravacao TEXT NOT NULL, hist_id INTEGER,
 bling_id INTEGER NOT NULL, numero TEXT, origem TEXT NOT NULL, de TEXT, para TEXT, quando TEXT,
 efeito TEXT NOT NULL, fonte TEXT, caixinhas TEXT, perdida TEXT, caminho TEXT,
 operation_key TEXT, feito_em TEXT NOT NULL, UNIQUE (gravacao, hist_id));
CREATE INDEX IF NOT EXISTS reserva_pedidos_eventos_pedido ON reserva_pedidos_eventos(bling_id, id);
CREATE TABLE IF NOT EXISTS reserva_pedidos_pendentes (
 gravacao TEXT NOT NULL, bling_id INTEGER NOT NULL, numero TEXT, passo TEXT NOT NULL,
 desde_hist INTEGER, tentativas INTEGER NOT NULL, primeira_em TEXT NOT NULL,
 ultima_em TEXT NOT NULL, proxima_em TEXT NOT NULL, ultimo_erro TEXT,
 PRIMARY KEY (gravacao, bling_id));
CREATE TABLE IF NOT EXISTS reserva_pedidos_divergencias (
 gravacao TEXT NOT NULL, bling_id INTEGER NOT NULL, numero TEXT, conhecida TEXT,
 davinci TEXT NOT NULL, desde TEXT NOT NULL, aplicada_em TEXT, PRIMARY KEY (gravacao, bling_id));
CREATE TABLE IF NOT EXISTS reserva_pedidos_copia_m540 (
 id INTEGER PRIMARY KEY AUTOINCREMENT, gravacao TEXT UNIQUE NOT NULL, feito_em TEXT NOT NULL,
 quem TEXT NOT NULL, estado TEXT NOT NULL CHECK (estado IN ('gravando','gravada','desfeita')),
 calculo TEXT NOT NULL, antes TEXT NOT NULL, alvo TEXT NOT NULL,
 feitos TEXT NOT NULL DEFAULT '[]', depois TEXT, desfeito_em TEXT, desfeito_por TEXT,
 desfeito TEXT);
CREATE TABLE IF NOT EXISTS reserva_pedidos_relatorios (
 dia TEXT PRIMARY KEY, feito_em TEXT NOT NULL, dados TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reserva_pedidos_bling (
 bling_id INTEGER PRIMARY KEY, numero TEXT, resposta TEXT, lido_em TEXT, falha TEXT,
 falhou_em TEXT);
CREATE TABLE IF NOT EXISTS reserva_pedidos_bling_fila (
 bling_id INTEGER PRIMARY KEY, numero TEXT, pedido_em TEXT NOT NULL, controle INTEGER);
CREATE TABLE IF NOT EXISTS reserva_pedidos_nao_pagos (
 bling_id INTEGER PRIMARY KEY, numero TEXT, numero_loja TEXT NOT NULL, canal TEXT NOT NULL,
 desde TEXT NOT NULL);
"""
COLUNAS_LIVRO = (
    "bling_id",
    "numero",
    "estado",
    "versao",
    "situacao",
    "itens",
    "nasceu_em",
    "nasceu_origem",
    "nasceu_troca",
    "nasceu_hist",
    "saiu_em",
    "saiu_origem",
    "saiu_troca",
    "saiu_hist",
    "ultima_troca",
    "ultima_troca_em",
    "ultima_hist",
    "ultimo_efeito",
    "alerta",
    "operation_key",
    "atualizado_em",
)


# --------------------------------------------------------------- pequenos


def _sit(valor) -> str | None:
    """Uma situação como texto ('6', '83962', 'excluido'), ou None."""
    if valor is None:
        return None
    if isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        return str(valor)
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    texto = str(valor).strip()
    if not texto:
        return None
    if re.fullmatch(r"\d+(\.0+)?", texto):
        return str(int(Decimal(texto)))
    return texto


def _instante(valor) -> datetime | None:
    if isinstance(valor, datetime):
        return valor.astimezone(UTC) if valor.tzinfo else valor.replace(tzinfo=UTC)
    if not valor:
        return None
    try:
        momento = datetime.fromisoformat(str(valor).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return momento.astimezone(UTC) if momento.tzinfo else momento.replace(tzinfo=UTC)


_MINIMO = datetime.min.replace(tzinfo=UTC)


def _iso(momento: datetime) -> str:
    return momento.astimezone(UTC).isoformat(timespec="seconds")


def _agora(agora=None) -> datetime:
    return _instante(agora) if agora is not None else datetime.now(UTC)


def _qtd(texto_valor) -> str:
    """Decimal como texto, sem expoente e sem zeros à direita ("1", "2.5")."""
    d = Decimal(str(texto_valor))
    if d == 0:
        return "0"
    return format(d.normalize(), "f")


def _quantidade(bruto) -> Decimal | None:
    """A quantidade de um item que reserva (> 0, finita), ou None."""
    if bruto is None or isinstance(bruto, bool):
        return None
    try:
        valor = Decimal(str(bruto).strip())
    except (InvalidOperation, ValueError):
        return None
    if not valor.is_finite() or valor <= 0 or valor > Decimal("9999999"):
        return None
    return valor


def _inteiro(valor, nome) -> int:
    if isinstance(valor, bool):
        raise ERPError("reserva_campos", f"{nome} inválido.")
    try:
        numero_ = int(str(valor).strip())
    except (TypeError, ValueError):
        raise ERPError("reserva_campos", f"{nome} inválido.") from None
    if numero_ <= 0:
        raise ERPError("reserva_campos", f"{nome} inválido.")
    return numero_


def _nomes(lidos=None) -> dict[str, str]:
    out = dict(NOMES)
    for chave, nome in (lidos or {}).items():
        s = _sit(chave)
        if s and nome:
            out[s] = str(nome)
    return out


def nome_da_situacao(sit, nomes=None) -> str:
    s = _sit(sit)
    if s is None:
        return "sem situação"
    return (nomes or NOMES).get(s) or NOMES.get(s) or s


def _ordem_sit(sit) -> tuple[int, str]:
    return len(str(sit)), str(sit)


def _seta(de, para, nomes) -> str:
    return f"{nome_da_situacao(de, nomes)} → {nome_da_situacao(para, nomes)}"


def _tabelas(db) -> set[str]:
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


# --------------------------------------------------------------- a chave


def meta(db) -> dict:
    """A linha da chave (com os padrões quando a tabela ainda não existe: banco antigo em ro)."""
    try:
        row = db.execute("SELECT * FROM reserva_pedidos_meta WHERE id=1").fetchone()
    except sqlite3.OperationalError:
        row = None
    if not row:
        return {"estado": "desligada", "gravacao": None, "cursor": 0, "ultima_rodada": None}
    out = dict(row)
    out["ultima_rodada"] = json.loads(out["ultima_rodada"]) if out.get("ultima_rodada") else None
    return out


def estado(db) -> str:
    return meta(db)["estado"]


def ligada(db) -> bool:
    return estado(db) == "ligada"


def do_livro(db) -> bool:
    """Com a chave ligada ou pausada o Reservado é do livro: o espelho copia só o Estoque."""
    return estado(db) != "desligada"


class RodadaOcupadaError(ERPError):
    def __init__(self):
        super().__init__("reserva_rodada_ocupada", "Outra rodada de reserva está em curso.", 409)


def _trava_path(erp) -> Path:
    return Path(f"{erp.database}.reserva.lock")


@contextmanager
def trava_da_rodada(erp, esperar: float = 0.0):
    """Nunca duas rodadas (nem a correção) ao mesmo tempo: flock num arquivo ao lado do banco, como
    bling_mirror.stock_lock (vale entre threads e entre contêineres do mesmo volume). Com `esperar`
    0, quem não pega desiste na hora (RodadaOcupadaError); a correção espera até TRAVA_ESPERA.
    Ordem das travas, sempre: esta, depois a do saldo."""
    with _travar(_trava_path(erp), esperar, RodadaOcupadaError):
        yield


@contextmanager
def _travar(caminho, esperar, ocupada):
    import fcntl

    handle = open(caminho, "a+b")  # noqa: SIM115 - fechado abaixo, o que solta a trava
    try:
        limite = time.monotonic() + esperar
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= limite:
                    raise ocupada() from None
                time.sleep(0.05)
        yield
    finally:
        handle.close()


class LeituraOcupadaError(ERPError):
    def __init__(self):
        super().__init__(
            "reserva_bling_ocupada", "Outra leitura do Bling da reserva está em curso.", 409
        )


@contextmanager
def trava_do_bling(erp):
    """07/12/2026 (M-592, revisão 2): uma leitura do Bling da reserva por vez (flock próprio ao
    lado do banco). É outra trava, separada da `trava_da_rodada`: a leitura nunca segura a rodada.
    Quem não pega desiste na hora (LeituraOcupadaError)."""
    with _travar(Path(f"{erp.database}.reserva_bling.lock"), 0.0, LeituraOcupadaError):
        yield


# --------------------------------------------------------------- as regras (puras, M-544)


@dataclass(frozen=True)
class Linha:
    """Uma linha do quadro de transições (pedido_transicoes): as caixinhas de reserva da M-543 e o
    Status. Ativa ou Inativa, as duas valem (regra b da M-544, D2)."""

    retornar: bool
    lancar: bool
    ativa: bool = True

    def json(self) -> dict:
        return {"retornar": self.retornar, "lancar": self.lancar, "linha_ativa": self.ativa}


@dataclass(frozen=True)
class Caixinhas:
    """As caixinhas de reserva que valem para uma linha do histórico (regra e da M-544).
    `fonte`: 'copia' (a gravada com a troca) ou 'derivada' (D30); `janela`: a linha tem as chaves
    novas mas é de antes do marco (janela 0585 → carga da M-543, cópia vazia ignorada)."""

    retornar: bool
    lancar: bool
    linha_ativa: bool | None
    fonte: str
    janela: bool = False

    def json(self) -> dict:
        return {"retornar": self.retornar, "lancar": self.lancar, "linha_ativa": self.linha_ativa}


@dataclass(frozen=True)
class Efeito:
    """O efeito de uma troca na reserva do pedido: nasce, sai, nada ou alerta (regra d sem caminho
    único e destino que não é Em aberto: a reserva continua e o pedido vai para a lista).
    `fonte` diz de onde vieram as caixinhas (FONTES); `caixinhas` as usadas ({retornar, lancar,
    linha_ativa}); `caminho` o menor caminho único e `passos` as linhas dele, cada uma com as suas
    caixinhas (regra d); `caminhos` os menores caminhos quando não há um só."""

    acao: str
    fonte: str = ""
    caixinhas: dict | None = None
    caminho: tuple = ()
    passos: tuple = ()
    caminhos: tuple = ()
    alerta: bool = False
    janela: bool = False


def quadro_de(linhas) -> dict[tuple[str, str], Linha]:
    """O quadro de transições como {(de, para): Linha}, com as linhas Ativas E Inativas (regra b).
    Cada linha lida traz `retornar` e `lancar` (as colunas retornar_reserva e lancar_reserva da
    0585) e `ativa`."""
    out = {}
    for linha in linhas or []:
        de, para = _sit(linha.get("de")), _sit(linha.get("para"))
        if de and para:
            out[(de, para)] = Linha(
                bool(linha.get("retornar")),
                bool(linha.get("lancar")),
                bool(linha.get("ativa", True)),
            )
    return out


def vivas_ok(quadro) -> frozenset[str]:
    """Regra g da M-544: onde a reserva viva não vai para a lista do dia. Em aberto, Em digitação,
    Verificar Cancelamento e todo destino de linha (Ativa ou Inativa) com Lançar reserva (D19)."""
    return VIVAS_FIXAS | {para for (_de, para), linha in (quadro or {}).items() if linha.lancar}


def sem_lancar(quadro) -> bool:
    """D34: nenhuma linha do quadro tem Lançar reserva (a carga da M-543 não foi gravada, ou foi
    desfeita): as trocas não fazem nascer reserva nenhuma."""
    return not any(linha.lancar for linha in (quadro or {}).values())


def efeito_da_linha(retornar, lancar) -> str:
    """Regras a, b e c da M-544. Lançar reserva (com ou sem Retornar) = nasce: todo nascer tira
    antes a viva, então "as duas" = Retornar e depois Lançar, termina com 1. Só Retornar = sai.
    Nenhuma = nada (a reserva continua)."""
    if lancar:
        return "nasce"
    if retornar:
        return "sai"
    return "nada"


def _de(linha) -> str | None:
    return _sit(linha.get("de", linha.get("de_id")))


def _para(linha) -> str | None:
    return _sit(linha.get("para", linha.get("para_id")))


def _acoes(linha) -> dict | None:
    """`acoes_previstas` da linha do histórico; SQL NULL e JSON null chegam os dois como None."""
    a = (linha or {}).get("acoes_previstas")
    if isinstance(a, str):
        try:
            a = json.loads(a)
        except ValueError:
            return None
    return a if isinstance(a, dict) else None


def caixinhas_da_troca(linha, marco) -> Caixinhas | None:
    """Regra e da M-544: as caixinhas de reserva que valem para a linha do histórico (D20, D30).

    - Sem cópia (`acoes_previstas` nula: sem linha no quadro; Inativa antes da M-543): None, e a
      troca é decidida pelo quadro atual (D33).
    - Cópia com as chaves novas e `quando` igual ou depois do marco da carga da M-543: a cópia.
    - Cópia antiga (sem as chaves novas) ou gravada antes do marco (a janela 0585 → carga, com as
      chaves ainda vazias), ou sem marco: a regra da carga da M-543 aplicada ao que a linha guardou
      (destino Em aberto → Lançar; senão Estornar ou Lançar estoque → Retornar; senão nenhuma)."""
    a = _acoes(linha)
    if a is None:
        return None
    novas = "retornar_reserva" in a or "lancar_reserva" in a
    quando, desde = _instante(linha.get("quando")), _instante(marco)
    if novas and desde is not None and quando is not None and quando >= desde:
        return Caixinhas(
            bool(a.get("retornar_reserva")),
            bool(a.get("lancar_reserva")),
            a.get("linha_ativa"),
            "copia",
        )
    lancar = _para(linha) == EM_ABERTO
    retornar = not lancar and bool(a.get("estornar_estoque") or a.get("lancar_estoque"))
    return Caixinhas(retornar, lancar, a.get("linha_ativa", True), "derivada", janela=novas)


def menores_caminhos(de, para, quadro, limite=LIMITE_CAMINHOS) -> list[list[str]]:
    """Todos os menores caminhos de `de` a `para` no grafo do quadro (busca em largura, sem peso,
    cada linha conta 1; linhas Ativas e Inativas; sem autolaço), até `limite`. Em ordem estável."""
    de, para = _sit(de), _sit(para)
    if de is None or para is None or de == para:
        return []
    vizinhos = defaultdict(list)
    for a, b in sorted(quadro):
        if a != b:
            vizinhos[a].append(b)
    distancia, antes, fila = {de: 0}, {de: []}, deque([de])
    while fila:
        u = fila.popleft()
        for v in vizinhos.get(u, ()):
            if v not in distancia:
                distancia[v] = distancia[u] + 1
                antes[v] = [u]
                fila.append(v)
            elif distancia[v] == distancia[u] + 1:
                antes[v].append(u)
    if para not in distancia:
        return []
    out = []

    def volta(v, resto):
        if len(out) >= limite:
            return
        if v == de:
            out.append([de, *resto])
            return
        for anterior in antes[v]:
            volta(anterior, [v, *resto])

    volta(para, [])
    return out


def caminho_unico(de, para, quadro) -> list[str] | None:
    """D1 (DECISÃO PADRÃO): o menor caminho, se for um só; None se não há caminho ou se há 2 ou
    mais menores. (A variante "todos os menores dão o mesmo resultado" mudaria só esta função.)"""
    caminhos = menores_caminhos(de, para, quadro, limite=2)
    return caminhos[0] if len(caminhos) == 1 else None


def passos(caminho, quadro) -> tuple[dict, ...]:
    """As linhas do caminho, cada uma com as caixinhas do quadro atual e o efeito dela."""
    out = []
    for u, v in zip(caminho, caminho[1:], strict=False):
        linha = quadro.get((u, v)) or Linha(False, False)
        out.append(
            {
                "de": u,
                "para": v,
                **linha.json(),
                "efeito": efeito_da_linha(linha.retornar, linha.lancar),
            }
        )
    return tuple(out)


def resultado(caminho, quadro) -> str:
    """Aplicar em ordem as caixinhas das linhas do caminho dá o mesmo estado que aplicar só o último
    passo que não é "nada" (cada nascer refaz a reserva, cada sair a mata)."""
    final = "nada"
    for passo in passos(caminho, quadro):
        if passo["efeito"] != "nada":
            final = passo["efeito"]
    return final


def efeito_da_troca(de, para, quadro, copia: Caixinhas | None = None) -> Efeito:
    """Regras a–d da M-544 para uma troca de → para. Só as caixinhas de reserva decidem (regra f:
    Estornar e Lançar estoque não mexem mais na reserva, a não ser na cópia antiga, D30).

    - `de` nulo (1ª leitura sem situação de antes): nasce se o destino é Em aberto, senão nada
      (D31);
    - autolaço (6→6, 9→9): nada, não é troca (D18, D31);
    - com `copia` (caixinhas_da_troca da linha do histórico): a cópia (regra e);
    - a linha de → para no quadro atual, Ativa ou Inativa (D33);
    - regra d: com um só menor caminho, as caixinhas das linhas dele em ordem, passe ou não por Em
      aberto; sem caminho único e destino Em aberto, nasce; senão "alerta" (a reserva continua)."""
    de, para = _sit(de), _sit(para)
    if de is None:
        return Efeito("nasce" if para == EM_ABERTO else "nada", fonte="sem_de")
    if de == para:
        return Efeito("nada", fonte="autolaco")
    if copia is not None:
        return Efeito(
            efeito_da_linha(copia.retornar, copia.lancar),
            fonte=copia.fonte,
            caixinhas=copia.json(),
            janela=copia.janela,
        )
    linha = quadro.get((de, para))
    if linha is not None:
        return Efeito(
            efeito_da_linha(linha.retornar, linha.lancar), fonte="quadro", caixinhas=linha.json()
        )
    caminhos = menores_caminhos(de, para, quadro)
    if len(caminhos) == 1:
        caminho = caminhos[0]
        return Efeito(
            resultado(caminho, quadro),
            fonte="caminho",
            caminho=tuple(caminho),
            passos=passos(caminho, quadro),
        )
    return Efeito(
        "nasce" if para == EM_ABERTO else "alerta",
        fonte="sem_caminho",
        caminhos=tuple(tuple(c) for c in caminhos),
    )


def compor(passos_) -> Efeito:
    """Passos em sequência (a troca perdida e depois a linha): aplicar todos dá o mesmo estado que
    aplicar o último "nasce" ou "sai"; sem nenhum, "nada". Um passo "alerta" não muda a reserva
    (ela continua como estava naquele ponto): o resultado leva `alerta=True` e, se nenhum passo
    decide, é o próprio alerta."""
    decide = [p for p in passos_ if p.acao in ("nasce", "sai")]
    alertas = [p for p in passos_ if p.acao == "alerta"]
    if decide:
        final = decide[-1]
        return Efeito(
            final.acao,
            final.fonte,
            final.caixinhas,
            final.caminho,
            final.passos,
            final.caminhos,
            bool(alertas),
            final.janela,
        )
    if alertas:
        final = alertas[-1]
        return Efeito(
            "alerta", final.fonte, None, final.caminho, final.passos, final.caminhos, True
        )
    ultimo = passos_[-1] if passos_ else Efeito("nada")
    return Efeito(
        "nada",
        ultimo.fonte,
        ultimo.caixinhas,
        ultimo.caminho,
        ultimo.passos,
        (),
        False,
        ultimo.janela,
    )


def texto_do_efeito(de, para, efeito: Efeito, nomes=None) -> str:
    """'Cancelado → Entregue (pelo quadro: Cancelado → Atendido → Em aberto → Entregue)'."""
    texto = _seta(de, para, nomes)
    if efeito.fonte == "caminho" and efeito.caminho:
        texto += " (pelo quadro: " + " → ".join(nome_da_situacao(x, nomes) for x in efeito.caminho)
        texto += ")"
    return texto


def texto_com_perdida(conhecida, de, para, perdida: Efeito, linha: Efeito, nomes=None) -> str:
    """'Em aberto → Entregue (troca perdida: Em aberto → Em andamento, achada em Em andamento →
    Entregue)'."""
    return (
        f"{_seta(conhecida, para, nomes)} (troca perdida: "
        f"{texto_do_efeito(conhecida, de, perdida, nomes)}, achada em "
        f"{texto_do_efeito(de, para, linha, nomes)})"
    )


def caminho_json(efeito: Efeito) -> dict | None:
    """O que vai para `reserva_pedidos_eventos.caminho`: os passos do caminho único (com as
    caixinhas de cada linha) ou os menores caminhos (sem caminho único)."""
    if efeito.fonte == "caminho":
        return {"fonte": "caminho", "caminho": list(efeito.caminho), "passos": list(efeito.passos)}
    if efeito.fonte == "sem_caminho":
        return {"fonte": "sem_caminho", "menores": [list(c) for c in efeito.caminhos]}
    return None


def perdida_json(de, para, efeito: Efeito) -> dict:
    """A troca perdida aplicada antes da linha (D23), para `reserva_pedidos_eventos.perdida`."""
    out = {"de": de, "para": para, "efeito": efeito.acao, "fonte": efeito.fonte}
    if efeito.caixinhas is not None:
        out["caixinhas"] = efeito.caixinhas
    if efeito.fonte in ("caminho", "sem_caminho"):
        out["caminho"] = caminho_json(efeito)
    return out


def replay_pedido(pedido, linhas, quadro, inicio_historico, marco=None, nomes=None) -> dict:
    """O estado devido de um pedido pelo histórico inteiro dele (correção, item 5.2; refazer de um
    pedido segurado, item 4.4 passo 2). A mesma decisão da 1ª aplicação pelo motor.

    Partida: o `de` da 1ª linha (por quando, id) ou, sem linha, a situação de hoje. Viva na
    partida: se a partida é Em aberto, Em digitação ou Verificar Cancelamento ("partida igual"),
    seja o pedido de antes do histórico ou criado depois. Até 07/12/2026 o criado depois só partia
    vivo em Em aberto (regra e, D3): o pedido que o DaVinci lia pela 1ª vez já em Em digitação
    (312983 e 312988 naquele dia) ficava sem reserva aqui e com reserva no Bling, e o Disponível
    saía 1 acima. Depois, linha a linha: se o `de` difere do `para` da anterior, aplica antes a
    troca perdida pelo quadro atual (D23); depois a própria linha, com a cópia das caixinhas DELA
    (`caixinhas_da_troca` com o `marco` da carga da M-543). Não aplica a diferença entre o último
    `para` e a situação de hoje (isso é do motor, com os 15 min).

    Linhas: {id, de|de_id, para|para_id, quando, acoes_previstas}."""
    nomes = nomes or NOMES
    ordem = sorted(
        linhas or [],
        key=lambda x: (
            _instante(x.get("quando")) or _MINIMO,
            int(x["id"]),
        ),
    )
    partida = _de(ordem[0]) if ordem else _sit(pedido.get("situacao"))
    criado, inicio = _instante(pedido.get("criado_em")), _instante(inicio_historico)
    antes_do_historico = inicio is None or criado is None or criado < inicio
    viva = partida in VIVAS_FIXAS
    troca = f"partida: {nome_da_situacao(partida, nomes)}" if viva else None
    troca_hist, troca_em = None, None
    anterior, por_linha, alertas, caminhos, perdidas = partida, [], [], [], 0
    for linha in ordem:
        de, para = _de(linha), _para(linha)
        passos_, perdida = [], None
        if anterior is not None and de is not None and de != anterior:
            perdida = efeito_da_troca(anterior, de, quadro)
            passos_.append(perdida)
            perdidas += 1
        propria = efeito_da_troca(de, para, quadro, caixinhas_da_troca(linha, marco))
        passos_.append(propria)
        final = compor(passos_)
        if perdida is not None:
            texto = texto_com_perdida(anterior, de, para, perdida, propria, nomes)
        else:
            texto = texto_do_efeito(de, para, propria, nomes)
        if final.acao == "nasce":
            viva, troca = True, texto
            troca_hist, troca_em = int(linha["id"]), linha.get("quando")
        elif final.acao == "sai":
            viva, troca = False, texto
            troca_hist, troca_em = int(linha["id"]), linha.get("quando")
        hid = int(linha["id"])
        if final.alerta:
            alertas.append({"hist_id": hid, "de": de, "para": para, "texto": texto})
        for passo in (perdida, propria):
            if passo is not None and passo.fonte == "caminho":
                caminhos.append(
                    {"hist_id": hid, "efeito": passo.acao, "texto": texto, **caminho_json(passo)}
                )
        por_linha.append(
            {
                "id": hid,
                "de": de,
                "para": para,
                "quando": linha.get("quando"),
                "efeito": final.acao,
                "fonte": propria.fonte,
                "caixinhas": propria.caixinhas,
                "janela": propria.janela,
                "caminho": caminho_json(propria),
                "perdida": perdida_json(anterior, de, perdida) if perdida is not None else None,
                "texto": texto,
            }
        )
        anterior = para if para is not None else anterior
    # A última troca aplicada (a que deixou o pedido onde está; o relatório aponta a viva fora de
    # Em aberto, Em digitação e Verificar Cancelamento "com a troca que a deixou"). `troca` é a do
    # nascer ou do sair; sem linha, as duas são a partida.
    ultima = por_linha[-1] if por_linha else None
    return {
        "viva": viva,
        "partida": partida,
        "antes_do_historico": antes_do_historico,
        "situacao": anterior if ordem else partida,
        "troca": troca,
        "troca_hist": troca_hist,
        "troca_em": troca_em,
        "ultima_troca": ultima["texto"] if ultima else troca,
        "ultima_em": ultima["quando"] if ultima else None,
        "ultima_hist": ultima["id"] if ultima else None,
        "linhas": por_linha,
        "alertas": alertas,
        "caminhos": caminhos,
        "perdidas": perdidas,
    }


# --------------------------------------------------------------- a regra antiga (só comparação)


def quadro_antigo_de(linhas) -> dict[tuple[str, str], tuple[bool, bool]]:
    """O quadro pela regra da 1ª versão da M-540 (Estornar/Lançar estoque): {(de, para): (ee, le)},
    das chaves `ee` e `le` da leitura. Só para o item 16 do relatório da correção."""
    out = {}
    for linha in linhas or []:
        de, para = _sit(linha.get("de")), _sit(linha.get("para"))
        if de and para:
            out[(de, para)] = (bool(linha.get("ee")), bool(linha.get("le")))
    return out


def _efeito_antigo(de, para, quadro_antigo) -> str:
    """A regra da 1ª versão: destino Em aberto nasce; a linha com Estornar ou Lançar estoque sai;
    sem linha, os menores caminhos que passam todos por Em aberto e dão o mesmo resultado; senão
    continua."""
    de, para = _sit(de), _sit(para)
    if para == EM_ABERTO:
        return "nasce"
    if de is None or de == para:
        return "nada"
    if (de, para) in quadro_antigo:
        return "sai" if any(quadro_antigo[(de, para)]) else "nada"
    grafo = dict.fromkeys(quadro_antigo, Linha(False, False))
    caminhos = menores_caminhos(de, para, grafo)
    if caminhos and all(EM_ABERTO in c[:-1] for c in caminhos):
        finais = set()
        for c in caminhos:
            final = "nada"
            for u, v in zip(c, c[1:], strict=False):
                e = "nasce" if v == EM_ABERTO else ("sai" if any(quadro_antigo[(u, v)]) else "nada")
                final = e if e != "nada" else final
            finais.add(final)
        if len(finais) == 1:
            return finais.pop()
    return "nada"


def replay_antigo(pedido, linhas, quadro_antigo, inicio_historico) -> bool:
    """Viva ou não pela regra da 1ª versão (Estornar/Lançar estoque), com a mesma partida: o item 16
    do relatório da correção ("pedidos cujo resultado muda")."""
    ordem = sorted(
        linhas or [],
        key=lambda x: (
            _instante(x.get("quando")) or _MINIMO,
            int(x["id"]),
        ),
    )
    partida = _de(ordem[0]) if ordem else _sit(pedido.get("situacao"))
    viva = partida in VIVAS_FIXAS  # a mesma partida de `replay_pedido`
    anterior = partida
    for linha in ordem:
        de, para = _de(linha), _para(linha)
        trocas = (
            [(anterior, de)] if anterior is not None and de is not None and de != anterior else []
        )
        for a, b in [*trocas, (de, para)]:
            efeito = _efeito_antigo(a, b, quadro_antigo)
            viva = True if efeito == "nasce" else (False if efeito == "sai" else viva)
        anterior = para if para is not None else anterior
    return viva


# --------------------------------------------------------------- as peças (item 4.2)


class _Grafo:
    """product_structures.graph(db), lido uma vez e só se algum item for kit."""

    def __init__(self, db):
        self.db, self._valor = db, None

    def __call__(self):
        if self._valor is None:
            from app.erp_local import product_structures

            self._valor = product_structures.graph(self.db)
        return self._valor


def _em_conferencia(db, peca) -> bool:
    data = armazem.origem(db, *armazem.onde(db, peca))
    if not data:
        return False
    return data.get("catalog_state") != "ready" or data.get("stock_state") != "known"


# Pedido sem o armazém no código (10/12/2026, Marco): "o pedido chega sem e escolhe o armazém com
# maior qt pra dar baixa"; continuam valendo "pedido Flex sai do armazém Flex da conta" e "celular
# não sai de .cd nem .dv". Só entra quando o código do item não existe no Estoque e é o número de
# um produto que tem registro por armazém (dg019+a001 → dg019.ra+a001.ra, dg019.sp+a001.sp): o
# item que chega com o armazém, e a mala e o eletro (o código sem armazém É o registro), seguem
# como eram.
#
# 11/12/2026 (Marco): "acompanhar o armazém do produto principal… celular + fone segue o maior do
# celular e bota o mesmo do fone". Cada item escolhia o seu maior, e o pedido de celular + fone
# marcava dois armazéns (dg053 no .ci e a001 no .sp). Agora o item sem o armazém no código segue o
# armazém do produto principal do pedido (`seguir_principal`): o celular escolhe como sempre e os
# outros itens saem do mesmo armazém, quando têm registro ativo ali e a quantidade cabe no
# Disponível dali; sem caber, ficam no de maior Disponível, como antes. O pedido Flex não muda (o
# armazém é o da conta, para todos os itens), nem o item que já chega com o armazém no código.
#
# 18/12/2026 (Eduardo, o dono, no chat): à pergunta "Acessório só sai do CD quando nenhum outro
# armazém tiver a peça?", respondeu "Sim, faça a mudança". O .cd passa a ser o ÚLTIMO RECURSO de
# todo produto que não é celular: sai da escolha sempre que algum outro armazém ativo do produto
# tem Disponível que cubra a quantidade do item (entre os outros vale o de maior Disponível, como
# antes); só quando nenhum outro cobre fica o .cd, gravado com a regra "cd_ultimo_recurso" na
# `saida` (para se ver no livro). Quando nem o .cd cobre, vale a frase do dono: o .cd sai se outro
# armazém tem a peça (Disponível > 0); só ele com a peça, o .cd; ninguém com a peça, o maior de
# antes. Gatilho: o pedido 314459 (o fone a003 sozinho) reservado no .cd pelo "maior", embora o
# .cd fique fora do número dos anúncios desde 10/12 (estoque_venda). Isto muda, para o .cd, o
# item 2 da M-1025 ("A exclusão FORA_DO_CELULAR continua só para celular"); o .dv não muda (o
# dono só aprovou o CD). Ficam como estavam: o celular (nunca .cd nem .dv); quem mora no geral —
# mala, eletro e código z, M-1023 a M-1025 — sai do geral (na tag dele, .cd) ou dos armazéns
# dele pela regra de antes; o Flex (o armazém da conta); o item que segue o celular do pedido
# (vai para onde o celular foi); a reserva já feita (fica onde nasceu). No pedido sem celular, o
# item que segue o produto principal não vai para o .cd por causa do principal: só pela escolha
# dele mesmo, quando nenhum outro armazém o cobre.
FORA_DO_CELULAR = frozenset({".cd", ".dv"})
CD = ".cd"
REGRA_MAIOR, REGRA_PEDIDO, REGRA_RESERVA = "maior", "pedido", "reserva"
REGRA_PRINCIPAL = "principal"
REGRA_CD = "cd_ultimo_recurso"
# As regras da escolha geral (sem o pedido dizer o armazém): as que seguem o produto principal.
REGRAS_DA_ESCOLHA = (REGRA_MAIOR, REGRA_CD, REGRA_PRINCIPAL)


def _ativo(db, sku) -> bool:
    row = db.execute("SELECT data FROM product_details WHERE sku=?", (sku,)).fetchone()
    if row and row[0]:
        return (json.loads(row[0]).get("status") or "active") == "active"
    row = db.execute("SELECT data FROM catalog_origin WHERE sku=?", (sku,)).fetchone()
    return bool(json.loads(row[0]).get("sellable", True)) if row and row[0] else True


def _celular(db, sku) -> bool:
    row = db.execute(
        "SELECT c.name FROM own_product_categories p JOIN own_categories c ON c.id=p.category_id"
        " WHERE p.sku=?",
        (sku,),
    ).fetchone()
    return bool(row) and str(row[0] or "").strip().lower().startswith("celular")


_FIM_FORA = re.compile(r".\.[a-z]{2}$")  # fim fora do cadastro (.us, .sa): não é número sem armazém


def _no_armazem(codigo, tag, tags) -> str | None:
    """O código no armazém `tag`, peça a peça e na mesma ordem (dg019+a001 → dg019.ra+a001.ra);
    None quando alguma peça já traz um armazém da lista, termina num fim fora do cadastro (.us)
    ou está vazia."""
    pecas = [p.strip() for p in str(codigo or "").split("+")]
    for peca in pecas:
        baixa = peca.lower()
        com_armazem = any(len(baixa) > len(t) and baixa.endswith(t) for t in tags)
        if not peca or com_armazem or _FIM_FORA.search(baixa):
            return None
    return "+".join(p + tag for p in pecas)


def armazens_do_item(db, codigo) -> dict[str, str]:
    """{armazém: código do registro} dos registros ativos do número `codigo`, que veio sem o
    armazém; {} quando o código traz armazém, tem fim fora do cadastro (.us) ou não há a lista de
    Cadastros › Tag de envio (tags_envio.lidas). Com a base já sem o armazém no código (armazem.py),
    são os armazéns ativos do produto, e o código é o que o Bling tem naquele armazém."""
    from app.erp_local import tags_envio

    achado = armazem.local(db, codigo)
    if achado and achado[1] is None:
        return {
            tag: armazem.codigo_de(achado[0], tag)
            for tag, info in armazem.do_produto(db, achado[0]).items()
            if info["status"] == armazem.ATIVO
        }
    if achado and achado[1] == armazem.GERAL and armazem.nova(db):
        return _com_o_geral(db, achado[0])
    tags = tuple(t for t in tags_envio.lidas(db) if str(t).startswith("."))
    out = {}
    for tag in sorted(tags):
        nome = _no_armazem(codigo, tag, tags)
        if nome is None:
            return {}
        achado = sku_taken(db, nome)
        if achado and _ativo(db, achado):
            out[tag] = achado
    return out


def _com_o_geral(db, sku) -> dict[str, str]:
    """M-1025 (17/12/2026): {armazém: código do registro} de quem mora no geral (mala, eletro, z;
    produto_novo.fica_no_geral) e tem armazéns ativos abertos pelo Transferir (M-1023): os armazéns
    e o geral, na tag em que a tela o mostra (produto_novo.tag_do_geral: a do campo Tag de envio,
    senão .cd), com o próprio código sem tag (z2845). Sem armazém ativo: {} (segue só no geral, como
    sempre). Se a tag do geral também for um armazém aberto (o campo mudou depois), o geral entra
    como "geral"."""
    from app.erp_local import produto_novo

    ativos = {
        tag: armazem.codigo_de(sku, tag)
        for tag, info in armazem.do_produto(db, sku).items()
        if info["status"] == armazem.ATIVO
    }
    if not ativos or not produto_novo.fica_no_geral(db, sku):
        return {}
    tag = produto_novo.tag_do_geral(db, sku)
    return {**ativos, (armazem.GERAL if tag in ativos else tag): sku}


def _ficha_ativa(db, sku) -> bool:
    """A Situação da ficha do código sem tag (o geral de mala, eletro e z) está Ativo?"""
    from app.erp_local import product_details

    return product_details.details(db, sku)["status"] == "active"


def _do_geral(registros, codigo) -> str | None:
    """A tag em que `registros` (armazens_do_item) põe o geral do código, ou None."""
    return next((t for t, c in registros.items() if c == codigo), None)


def _abrir_registro(db, codigo, bruto, grafo) -> dict:
    """O item lido no registro de um armazém (dg019.sp, z2845.sp) ou no geral de quem mora nele
    (z2845): direto onde ele está, sem escolher o armazém de novo (o geral daria laço)."""
    achado = armazem.local(db, codigo)
    if achado and achado[1]:
        return _no_lugar(db, codigo, bruto, achado, grafo)
    return pecas_do_item(db, {"codigo": codigo, "quantidade": bruto}, grafo)


def _folga(db, lido) -> Decimal:
    """Quantas unidades do item cabem no Disponível (Físico − Reservado) das peças dele: no kit, a
    menor peça."""
    q = Decimal(lido["quantidade"])
    menor = None
    for peca in lido.get("pecas") or []:
        row = db.execute(
            "SELECT physical,reserved FROM balances WHERE sku=? AND depot=?",
            armazem.onde(db, peca["sku"]),
        ).fetchone()
        disponivel = Decimal(str(row[0])) - Decimal(str(row[1])) if row else Decimal(0)
        por_unidade = Decimal(peca["quantidade"]) / q if q > 0 else Decimal(1)
        cabem = disponivel / por_unidade if por_unidade > 0 else disponivel
        menor = cabem if menor is None else min(menor, cabem)
    return menor if menor is not None else Decimal(0)


def _nivel(folga, lido) -> int:
    """Para o .cd como último recurso (18/12/2026): 2 = o Disponível (`folga`, de _folga) cobre a
    quantidade do item; 1 = tem a peça, sem cobrir; 0 = não tem."""
    return 2 if folga >= Decimal(lido["quantidade"]) else int(folga > 0)


def _sem_o_cd(folgas, lidos) -> bool:
    """O .cd sai da escolha (18/12/2026, o dono): outro armazém tem a peça e está pelo menos tão
    bem quanto o .cd — cobre a quantidade; ou, quando nem o .cd cobre, tem alguma. `folgas` =
    {armazém: _folga} dos candidatos que reservam."""
    outros = [_nivel(f, lidos[t]) for t, f in folgas.items() if t != CD]
    melhor = max(outros, default=0)
    return CD in folgas and melhor > 0 and melhor >= _nivel(folgas[CD], lidos[CD])


def _sem_armazem(db, item, codigo, bruto, grafo) -> dict | None:
    """O item cujo código não tem o armazém, aberto no registro de um armazém do número: o que o
    pedido diz (`armazem` no item: o Flex da conta, ou o que a reserva já tinha escolhido, para a
    baixa); sem isso, o de maior Disponível para o item (empate: o primeiro em ordem alfabética),
    fora .cd e .dv no celular e, fora do celular, o .cd só quando nenhum outro armazém cobre a
    quantidade nem, se o .cd também não cobre, tem a peça (18/12/2026, `_sem_o_cd`: regra
    "cd_ultimo_recurso"; quem mora no geral segue como antes).
    Devolve o item lido nesse registro com `saida` = {armazem, codigo, regra, pedido}; None quando
    o número não tem registro por armazém."""
    registros = armazens_do_item(db, codigo)
    if not registros:
        return None
    grafo = grafo or _Grafo(db)

    def abrir(tag):
        return _abrir_registro(db, registros[tag], bruto, grafo)

    pedido = str((item or {}).get("armazem") or "").strip().lower()
    if pedido in registros:
        tag, regra = pedido, (item or {}).get("regra") or REGRA_PEDIDO
        lido = abrir(tag)
    else:
        candidatos, geral = sorted(registros), _do_geral(registros, codigo)
        # A categoria é do produto: do registro hoje, do número com a base sem o armazém no código.
        produtos = {(armazem.local(db, registros[t]) or (registros[t],))[0] for t in candidatos}
        celular = any(_celular(db, sku) for sku in produtos)
        if celular:
            # M-1025: o geral do z celular (o z2831, na tag .dv do campo) sempre vendeu: só os
            # armazéns .cd e .dv ficam de fora.
            candidatos = [t for t in candidatos if t not in FORA_DO_CELULAR or t == geral]
        # 18/12/2026 (o dono): fora do celular, o .cd é o último recurso; quem mora no geral
        # (mala, eletro, z: `geral` não é None) segue como antes.
        cd_por_ultimo = not celular and geral is None
        # M-1025: os armazéns entram só ativos; o geral inativo (a ficha) sai se sobra outro.
        if geral in candidatos and len(candidatos) > 1 and not _ficha_ativa(db, registros[geral]):
            candidatos = [t for t in candidatos if t != geral]
        if not candidatos:
            return {
                "resultado": "nao_encontrado",
                "dica": None,
                "motivo": "só há registro no .cd ou no .dv, que não recebem pedido de celular",
            }
        lidos = {t: abrir(t) for t in candidatos}
        # Na ordem dos candidatos: no empate, o primeiro em ordem alfabética.
        folgas = {t: _folga(db, lidos[t]) for t in candidatos if lidos[t]["resultado"] == "pecas"}
        if cd_por_ultimo and _sem_o_cd(folgas, lidos):
            del folgas[CD]
        tag = max(folgas, key=folgas.get) if folgas else candidatos[0]
        regra = REGRA_CD if cd_por_ultimo and tag == CD else REGRA_MAIOR
        lido = lidos[tag]
    saida = {"armazem": tag, "codigo": registros[tag], "regra": regra, "pedido": pedido}
    return {k: v for k, v in lido.items() if k not in ("codigo", "quantidade")} | {"saida": saida}


def _produtos_do_aberto(db, aberto) -> set[str]:
    """Os produtos de um item aberto: o do código (o registro do armazém, quando foi escolhido) e
    os das peças. A categoria é deles (`_celular`)."""
    saida = aberto.get("saida")
    codigo = saida.get("codigo") if isinstance(saida, dict) else aberto.get("codigo")
    produtos = set()
    if codigo:
        produtos.add((armazem.local(db, codigo) or (codigo,))[0])
    for peca in aberto.get("pecas") or []:
        produtos.add(armazem.onde(db, peca["sku"])[0])
    return produtos


def _tem_celular(db, aberto) -> bool:
    return any(_celular(db, sku) for sku in _produtos_do_aberto(db, aberto))


def _armazem_do_aberto(db, aberto) -> str | None:
    """O armazém em que o item reserva: o escolhido (`saida`) ou o que o código traz; None no item
    que não reserva e no produto sem armazém (mala, eletro)."""
    if aberto.get("resultado") != "pecas":
        return None
    saida = aberto.get("saida")
    if isinstance(saida, dict):
        return str(saida.get("armazem") or "") or None
    codigo = aberto.get("codigo")
    achado = armazem.local(db, codigo)
    if achado and armazem.e_armazem(achado[1]):
        return achado[1]
    return armazem.ler(codigo, armazem.armazens(db))[1] or None


def _principal(db, abertos) -> tuple[int, str] | None:
    """(posição, armazém) do produto principal do pedido: o primeiro item com celular que reserva
    num armazém; sem celular no pedido, o primeiro item que reserva num armazém."""
    com = [(i, tag) for i, a in enumerate(abertos) if (tag := _armazem_do_aberto(db, a))]
    for i, tag in com:
        if _tem_celular(db, abertos[i]):
            return i, tag
    return com[0] if com else None


def _no_principal(db, aberto, tag, grafo, celular=False) -> dict | None:
    """O item que a regra geral abriu sem o armazém no código ("maior" ou "cd_ultimo_recurso"; ou
    "principal", de um principal que mudou), conferido com o armazém `tag` do produto principal
    (`celular`: o principal é celular). Devolve o item no armazém do principal (regra "principal")
    quando o número tem registro ativo ali e a quantidade cabe no Disponível dali; sem isso (ou
    celular no .cd e no .dv, ou, desde 18/12/2026, o principal sem celular no .cd e o item fora do
    geral: o .cd é o último recurso, que só a escolha do próprio item alcança), o item onde está,
    só com a marca `principal` na `saida`: foi conferido e não é de novo enquanto o principal for
    esse (a reserva fica onde nasceu, mesmo se a peça chegar depois ao armazém do principal).
    None = nada a fazer: o pedido disse o armazém (Flex), a baixa repete o da reserva, o item já
    está no armazém do principal ou já foi conferido com ele."""
    saida = aberto.get("saida")
    if (
        aberto.get("resultado") != "pecas"
        or not isinstance(saida, dict)
        or saida.get("regra") not in REGRAS_DA_ESCOLHA
        or saida.get("armazem") == tag
        or saida.get("principal") == tag
    ):
        return None
    ficou = {**aberto, "saida": {**saida, "principal": tag}}
    codigo, bruto = aberto.get("codigo"), aberto.get("quantidade")
    q = _quantidade(bruto)
    registros = armazens_do_item(db, codigo)
    if q is None or tag not in registros:
        return ficou
    geral = _do_geral(registros, codigo)
    if tag in FORA_DO_CELULAR and _tem_celular(db, aberto) and tag != geral:
        return ficou
    # 18/12/2026 (o dono): o .cd é o último recurso de quem não mora no geral. Se nenhum outro
    # armazém cobrisse o item, a escolha dele já o teria posto no .cd ("cd_ultimo_recurso"); o
    # principal sem celular no .cd não o leva para lá (nem a reserva já feita em outro armazém).
    # O item que segue o celular vai para onde o celular foi, como antes.
    if tag == CD and geral is None and not celular:
        return ficou
    lido = _abrir_registro(db, registros[tag], bruto, grafo)
    if lido["resultado"] != "pecas" or _folga(db, lido) < q:
        return ficou
    nova = {
        **saida,
        "armazem": tag,
        "codigo": registros[tag],
        "regra": REGRA_PRINCIPAL,
        "principal": tag,
    }
    fixo = {k: aberto[k] for k in ("codigo", "quantidade") if k in aberto}
    return (
        fixo
        | {k: v for k, v in lido.items() if k not in ("codigo", "quantidade")}
        | {"saida": nova}
    )


def seguir_principal(db, abertos, grafo=None) -> tuple[list[dict], list[int]]:
    """11/12/2026 (Marco): os itens abertos de um pedido, com os que chegaram sem o armazém no
    código no armazém do produto principal (ver o bloco acima). Devolve (os itens, na mesma ordem;
    as posições mexidas: as que mudaram de armazém e as que só ganharam a marca `principal`)."""
    abertos = list(abertos or [])
    achado = _principal(db, abertos) if len(abertos) > 1 else None
    if achado is None:
        return abertos, []
    grafo = grafo or _Grafo(db)
    posicao, tag = achado
    celular = _tem_celular(db, abertos[posicao])
    mexidos = []
    for i, aberto in enumerate(abertos):
        novo = None if i == posicao else _no_principal(db, aberto, tag, grafo, celular)
        if novo is not None:
            abertos[i] = novo
            mexidos.append(i)
    return abertos, mexidos


def segue_agora(db, livro_itens, grafo=None) -> bool:
    """Algum item do livro ainda não foi conferido com o armazém do produto principal: a reserva
    viva que nasceu antes da regra (11/12/2026). Uma vez só por item e principal."""
    itens = [i for i in livro_itens or [] if isinstance(i, dict)]
    regras = {i["saida"].get("regra") for i in itens if isinstance(i.get("saida"), dict)}
    if len(itens) < 2 or not regras & set(REGRAS_DA_ESCOLHA):
        return False
    return bool(seguir_principal(db, itens, grafo)[1])


def _mudou_saida(davinci, livro) -> bool:
    """O pedido passou a dizer de onde sai (o Flex da conta, lido depois de a reserva nascer) e o
    item do livro foi aberto, sem o armazém no código, com outra indicação."""
    saida = (livro or {}).get("saida")
    if not isinstance(saida, dict):
        return False
    return str((davinci or {}).get("armazem") or "").strip().lower() != (saida.get("pedido") or "")


def saidas_para_o_davinci(db, depois="") -> dict:
    """Só leitura, para o DaVinci (separação, etiqueta e cerca por equipe leem o armazém pelo
    código do item): o armazém em que ficou cada item que chegou sem o armazém no código.

    {"ate": o maior `atualizado_em` lido, "pedidos": [{"bling_id", "itens": [{"codigo",
    "armazem"}]}]}. Sem `depois` é a carga inteira: só os pedidos que têm algum item assim. Com
    ele, todo pedido do livro mexido desde então, com a lista vazia quando não tem mais nenhum (o
    DaVinci tira o armazém que tinha guardado)."""
    sql = "SELECT bling_id,itens,atualizado_em FROM reserva_pedidos WHERE "
    try:
        if depois:
            rows = db.execute(sql + "atualizado_em>=? ORDER BY atualizado_em", (depois,)).fetchall()
        else:
            rows = db.execute(sql + "instr(itens,'\"saida\"')>0 ORDER BY atualizado_em").fetchall()
    except sqlite3.OperationalError:  # a reserva pelos pedidos nunca rodou nesta base
        rows = []
    pedidos, ate = [], depois or ""
    for bling_id, itens, atualizado_em in rows:
        escolhas = {}
        for item in json.loads(itens) or []:
            saida = item.get("saida") if isinstance(item, dict) else None
            if isinstance(saida, dict) and saida.get("armazem"):
                codigo = str(item.get("codigo") or "").strip().lower()
                escolhas.setdefault(codigo, str(saida["armazem"]))
        itens_ = [{"codigo": c, "armazem": a} for c, a in sorted(escolhas.items())]
        pedidos.append({"bling_id": int(bling_id), "itens": itens_})
        ate = max(ate, str(atualizado_em or ""))
    return {"ate": ate, "pedidos": pedidos}


def saidas_do_livro(db, bling_id) -> dict[tuple[str, str], list[str]]:
    """{(código, quantidade): [armazém, …]} dos itens que a reserva do pedido abriu sem o armazém
    no código: a baixa sai do mesmo armazém em que a reserva ficou."""
    try:
        livro = _livro(db, bling_id)
    except sqlite3.OperationalError:  # base sem as tabelas da reserva
        return {}
    out = defaultdict(list)
    for item in (livro or {}).get("itens") or []:
        saida = item.get("saida")
        if isinstance(saida, dict) and saida.get("armazem"):
            out[_chave_item(item)].append(saida["armazem"])
        elif tag := _no_geral_de_antes(db, item):
            out[_chave_item(item)].append(tag)
    return out


def _no_geral_de_antes(db, item) -> str | None:
    """M-1025: o item que reservou no geral quando o produto (mala, eletro, z) ainda não tinha
    armazém, sem `saida`: a tag do geral, para a baixa sair de onde a reserva ficou, mesmo que
    depois um armazém dele tenha mais. Vale quando as peças da reserva são as que o geral daria
    hoje (no kit de mala com peça presa a um armazém pela estrutura, bp1+a7 com a a7 do .ra, as
    duas chaves). None para todo o resto."""
    if not isinstance(item, dict) or item.get("resultado") != "pecas" or not item.get("pecas"):
        return None
    codigo = str(item.get("codigo") or "").strip()
    achado = armazem.local(db, codigo)
    if not achado or achado[1] != armazem.GERAL or not armazem.nova(db):
        return None
    tag = _do_geral(_com_o_geral(db, achado[0]), achado[0])
    if tag is None:
        return None
    lido = _no_lugar(db, codigo, item.get("quantidade"), achado, None)

    def chaves(aberto):
        return sorted(str(p.get("sku")) for p in aberto.get("pecas") or [] if isinstance(p, dict))

    return tag if lido.get("resultado") == "pecas" and chaves(lido) == chaves(item) else None


ITEM_SQL = (
    "json_strip_nulls(json_build_object('codigo',o.item_codigo,"
    "'quantidade',o.item_quantidade,'armazem','.'||lower(btrim(f.lote))))"
)


def flex_sql(s) -> str:
    """A junção que dá ao item do pedido (ITEM_SQL), nas leituras da reserva e da baixa, o armazém
    de onde o pedido Flex sai: `flex_pedido.lote`, menos o de conta que não sai da cidade da tag
    dela (`tag_da_conta` falsa). Uma linha por pedido (a chave de flex_pedido é o bling_id): não
    repete item. Sem Flex, o item é o de sempre: {codigo, quantidade}."""
    return (
        f" LEFT JOIN {s}.flex_pedido f ON f.bling_id=o.bling_id"
        " AND coalesce((to_jsonb(f)->>'tag_da_conta')::boolean,true)"
    )


def pecas_do_item(db, item, grafo=None) -> dict:
    """Um item do DaVinci ({codigo, quantidade}) como o livro o guarda: o resultado e, quando
    reserva, as peças Simples × quantidade (kit Composto pela estrutura de AGORA, que é o momento
    do nascer; Simples, inclusive kit com "+" ainda Simples, no próprio código). Código exato,
    tirando só os espaços das pontas (D5); o código sem o armazém, que o Estoque não tem, abre no
    registro de um armazém do número (`_sem_armazem`) e guarda qual em `saida`."""
    codigo = str((item or {}).get("codigo") or "").strip()
    bruto = (item or {}).get("quantidade")
    q = _quantidade(bruto)
    out = {"codigo": codigo, "quantidade": _qtd(q) if q is not None else _bruto(bruto)}
    if not codigo:
        return {**out, "resultado": "sem_codigo"}
    if q is None:
        return {**out, "resultado": "quantidade"}
    # Onde o código mora (armazem.local): hoje o próprio código, no depósito geral; com a base sem
    # o armazém no código, o número e o depósito do armazém. `depot` None = o produto tem armazéns
    # e o código não disse qual: escolhe, como o código que o Estoque não tem.
    achado = armazem.local(db, codigo)
    # M-1025 (17/12/2026): quem mora no geral (mala, eletro, z) e tem armazéns abertos pelo
    # Transferir também escolhe, contando o geral na tag dele (armazens_do_item); sem armazém
    # ativo, segue no geral como sempre.
    do_geral = (
        achado is not None
        and achado[1] == armazem.GERAL
        and armazem.nova(db)
        and bool(armazem.do_produto(db, achado[0]))
    )
    if achado is None or achado[1] is None or do_geral:
        dica = (sku_taken(db, codigo) or armazem.parecido(db, codigo)) if achado is None else None
        if dica is None:
            escolhido = _sem_armazem(db, item, codigo, bruto, grafo)
            if escolhido is not None:
                return {**out, **escolhido}
        if not do_geral:
            return {**out, "resultado": "nao_encontrado", "dica": dica if dica != codigo else None}
    return _no_lugar(db, codigo, bruto, achado, grafo)


def _no_lugar(db, codigo, bruto, achado, grafo) -> dict:
    """O item lido onde ele mora (`achado` = (sku, depósito) de armazem.local): as peças Simples ×
    quantidade, na chave daquele depósito (o kit pela estrutura de agora)."""
    q = _quantidade(bruto)
    out = {"codigo": codigo, "quantidade": _qtd(q) if q is not None else _bruto(bruto)}
    if q is None:
        return {**out, "resultado": "quantidade"}
    sku, depot = achado
    row = db.execute("SELECT sku,kind FROM products WHERE sku=?", (sku,)).fetchone()
    if row["kind"] == "service":
        return {**out, "tipo": "servico", "resultado": "servico"}
    tipo = "kit" if row["kind"] == "kit" else "simples"
    extra = {}
    if tipo == "kit":
        from app.erp_local import product_structures

        produtos, receitas = (grafo or _Grafo(db))()
        try:
            partes = product_structures.expand(produtos, receitas, sku)
        except ERPError as erro:
            return {**out, "tipo": tipo, "resultado": "estrutura", "erro": erro.message}
        versao = db.execute("SELECT version FROM product_structures WHERE sku=?", (sku,)).fetchone()
        extra["estrutura_versao"] = versao[0] if versao else 0
        # A peça sai do depósito do kit; a que a estrutura prende a um armazém ("depot"), dele.
        fisicas = [
            (p["sku"], p.get("depot") or depot, Decimal(p["quantity"]) * q)
            for p in partes
            if produtos.get(p["sku"], {}).get("kind") == "simple"
        ]
        if not fisicas:
            return {**out, "tipo": tipo, "resultado": "estrutura", "erro": "kit sem peça física"}
        for peca, onde, _n in fisicas:
            if armazem.e_armazem(onde) and onde not in armazem.do_produto(db, peca):
                erro = f"a peça {peca} não tem o armazém {onde}"
                return {**out, "tipo": tipo, "resultado": "estrutura", "erro": erro}
        pecas = [(armazem.chave(peca, onde), n) for peca, onde, n in fisicas]
    else:
        pecas = [(armazem.chave(sku, depot), q)]
    pendentes = sorted({sku for sku, _ in pecas if _em_conferencia(db, sku)})
    if pendentes:
        return {**out, "tipo": tipo, "resultado": "conferencia", "pendentes": pendentes, **extra}
    juntas = defaultdict(Decimal)
    for sku, n in pecas:
        juntas[sku] += n
    return {
        **out,
        "tipo": tipo,
        "resultado": "pecas",
        **extra,
        "pecas": [{"sku": s, "quantidade": _qtd(n)} for s, n in sorted(juntas.items())],
    }


def _bruto(valor) -> str:
    return "" if valor is None else str(valor).strip()[:40]


def pecas_do_pedido(db, itens, grafo=None) -> list[dict]:
    """Os itens do pedido como o livro guarda: um a um (pecas_do_item) e, depois, os que
    chegaram sem o armazém no código no armazém do produto principal (seguir_principal)."""
    grafo = grafo or _Grafo(db)
    abertos = [pecas_do_item(db, item, grafo) for item in itens or []]
    return seguir_principal(db, abertos, grafo)[0]


def somar(itens) -> dict[str, Decimal]:
    """As peças do pedido somadas (D17: uma linha por pedido e peça), só dos itens que reservam."""
    total = defaultdict(Decimal)
    for item in itens or []:
        if item.get("resultado") == "pecas":
            for peca in item.get("pecas") or []:
                total[peca["sku"]] += Decimal(peca["quantidade"])
    return {sku: q for sku, q in sorted(total.items()) if q > 0}


def _chave_item(item) -> tuple[str, str]:
    codigo = str((item or {}).get("codigo") or "").strip()
    bruto = (item or {}).get("quantidade")
    q = _quantidade(bruto)
    return codigo, _qtd(q) if q is not None else _bruto(bruto)


def itens_diferem(davinci, livro) -> bool:
    """O multiconjunto (código, quantidade) dos itens do DaVinci difere do livro, ou o pedido
    passou a dizer outro armazém para um item aberto sem o armazém no código (`_mudou_saida`)."""
    if Counter(_chave_item(i) for i in davinci or []) != Counter(
        _chave_item(i) for i in livro or []
    ):
        return True
    fila = defaultdict(list)
    for item in davinci or []:
        fila[_chave_item(item)].append(item)
    for antigo in livro or []:
        iguais = fila.get(_chave_item(antigo))
        if iguais and _mudou_saida(iguais.pop(0), antigo):
            return True
    return False


def casar_itens(davinci, livro) -> dict:
    """Refaz item a item (D24): casa os itens do DaVinci com os do livro pelo multiconjunto
    (código, quantidade). Devolve, na ordem do DaVinci, `mantidos` (casado com peças: ficam as do
    nascer), `reabrir` (casado sem peças: aberto de novo agora), `novos` (sem par: aberto agora) e,
    do livro, `sumidos` (as peças deles saem)."""
    sobra = defaultdict(list)
    for item in livro or []:
        sobra[_chave_item(item)].append(item)
    plano = {"ordem": [], "mantidos": [], "reabrir": [], "novos": [], "sumidos": []}
    trocados = []  # o pedido passou a dizer outro armazém: o do livro sai e o item abre de novo
    for item in davinci or []:
        chave = _chave_item(item)
        if sobra.get(chave) and _mudou_saida(item, sobra[chave][0]):
            trocados.append(sobra[chave].pop(0))
            plano["novos"].append(item)
            plano["ordem"].append(("novos", item))
        elif sobra.get(chave):
            antigo = sobra[chave].pop(0)
            tipo = "mantidos" if antigo.get("resultado") == "pecas" else "reabrir"
            plano[tipo].append(antigo if tipo == "mantidos" else item)
            plano["ordem"].append((tipo, antigo if tipo == "mantidos" else item))
        else:
            plano["novos"].append(item)
            plano["ordem"].append(("novos", item))
    plano["sumidos"] = [*trocados, *(i for itens in sobra.values() for i in itens)]
    return plano


def reabre_agora(db, livro_itens, grafo=None) -> bool:
    """Algum item que não reservava (código não encontrado, peça em conferência, estrutura com
    erro) reserva agora (D13)."""
    grafo = grafo or _Grafo(db)
    return any(
        i.get("resultado") in REABRE and pecas_do_item(db, i, grafo).get("resultado") == "pecas"
        for i in livro_itens or []
    )


# --------------------------------------------------------------- o livro


def _livro(db, bling_id) -> dict | None:
    row = db.execute("SELECT * FROM reserva_pedidos WHERE bling_id=?", (bling_id,)).fetchone()
    if not row:
        return None
    out = dict(row)
    out["itens"] = json.loads(out["itens"] or "[]")
    return out


def _pecas_vivas(db, bling_id) -> dict[str, Decimal]:
    return {
        r["sku"]: Decimal(r["quantidade"])
        for r in db.execute(
            "SELECT sku,quantidade FROM reserva_pedidos_pecas WHERE bling_id=? ORDER BY sku",
            (bling_id,),
        )
    }


def _salvar_livro(db, linha: dict) -> None:
    colunas = COLUNAS_LIVRO
    db.execute(
        f"INSERT INTO reserva_pedidos({','.join(colunas)}) VALUES "
        f"({','.join('?' * len(colunas))}) ON CONFLICT(bling_id) DO UPDATE SET "
        + ",".join(f"{c}=excluded.{c}" for c in colunas[1:]),
        [dumps(linha.get(c)) if c == "itens" else linha.get(c) for c in colunas],
    )


def _repor_pecas(db, bling_id, pecas: dict[str, Decimal]) -> None:
    db.execute("DELETE FROM reserva_pedidos_pecas WHERE bling_id=?", (bling_id,))
    db.executemany(
        "INSERT INTO reserva_pedidos_pecas VALUES (?,?,?)",
        [(bling_id, sku, _qtd(q)) for sku, q in sorted(pecas.items()) if q > 0],
    )


def trocar_codigo(db, old, new) -> int:
    """Troca de código no ERP (catalog_follow.move_code: product.retag, product.rename e o robô do
    Bling): as peças que cada pedido reservou, dentro do JSON `reserva_pedidos.itens`, vão para o
    código novo, como `reserva_pedidos_pecas`, o saldo e os movimentos (que o move_code leva pela
    coluna `sku`). Sem isso, o refazer item a item (`_refazer_itens`) tiraria do código antigo (que
    não existe mais: nada sai) e gravaria de volta a peça antiga no livro, e o Reservado do código
    novo ficaria preso ou em dobro. O código do item (o do Bling, `codigo`) fica como foi vendido.
    Na transação de quem chama. Devolve quantos pedidos mudaram.

    Só os pedidos com peça do código, pelo índice de reserva_pedidos_pecas (o move_code roda até
    200 códigos numa transação de escrita: nada de varrer o livro inteiro a cada um). O laço das
    tabelas com `sku` do move_code já passou as peças para o código novo, daí os dois códigos.
    Peça no JSON sem linha de peça só fica num pedido que não está mais com reserva viva, e esse
    JSON não é lido de novo (se a reserva nascer outra vez, os itens são abertos de novo)."""
    if not old or old == new:
        return 0
    mudou = 0
    # A peça num armazém ("código@armazém", armazem.chave) segue o código do produto do mesmo jeito.
    # Pelo índice: "código@" até antes de "códigoA" ("A" é a letra seguinte ao "@").
    db.execute(
        "UPDATE OR IGNORE reserva_pedidos_pecas SET sku=?||substr(sku,?) WHERE sku>=? AND sku<?",
        (new, len(old) + 1, old + "@", old + "A"),
    )
    for row in db.execute(
        "SELECT bling_id,itens FROM reserva_pedidos WHERE bling_id IN "
        "(SELECT bling_id FROM reserva_pedidos_pecas WHERE sku IN (?,?)"
        " UNION SELECT bling_id FROM reserva_pedidos_pecas WHERE sku>=? AND sku<?)"
        " ORDER BY bling_id",
        (old, new, new + "@", new + "A"),
    ).fetchall():
        itens = json.loads(row[1] or "[]")
        trocou = False
        for item in itens:
            for peca in item.get("pecas") or []:
                sku, depot = armazem.de_chave(peca.get("sku"))
                if sku == old:
                    peca["sku"] = armazem.chave(new, depot)
                    trocou = True
        if trocou:
            db.execute(
                "UPDATE reserva_pedidos SET itens=? WHERE bling_id=?", (dumps(itens), row[0])
            )
            mudou += 1
    return mudou


def _feito(db, gravacao, hist_id) -> bool:
    return bool(
        db.execute(
            "SELECT 1 FROM reserva_pedidos_eventos WHERE gravacao=? AND hist_id=?",
            (gravacao, hist_id),
        ).fetchone()
    )


def _evento(db, gravacao, bling_id, numero, troca, efeito, key, feito_em, *, hist_id=None) -> None:
    """Uma linha de `reserva_pedidos_eventos`, na transação do comando: com a gravação e o
    `hist_id` (UNIQUE: uma troca nunca é aplicada duas vezes na mesma gravação), a fonte das
    caixinhas e as caixinhas usadas (M-544), a troca perdida e o caminho da regra d."""
    perdida = troca.get("perdida")
    caminho = troca.get("caminho")
    caixinhas = troca.get("caixinhas")
    db.execute(
        "INSERT INTO reserva_pedidos_eventos(gravacao,hist_id,bling_id,numero,origem,de,para,"
        "quando,efeito,fonte,caixinhas,perdida,caminho,operation_key,feito_em) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            gravacao,
            hist_id,
            bling_id,
            numero,
            troca.get("origem") or "historico",
            troca.get("de"),
            troca.get("para"),
            troca.get("quando"),
            efeito,
            troca.get("fonte") or None,
            dumps(caixinhas) if caixinhas else None,
            dumps(perdida) if perdida else None,
            dumps(caminho) if caminho else None,
            key,
            feito_em,
        ),
    )


def reservando(db, sku) -> list[dict]:
    """Os pedidos vivos do livro que seguram esta peça, do mais novo para o mais velho (Histórico do
    produto, "Reservado em")."""
    # O código com o armazém (dg019.sp), na base sem a tag, é a peça "dg019@.sp" do livro.
    numero, depot = armazem.onde(db, sku)
    if depot != armazem.GERAL:
        sku = armazem.chave(numero, depot)
    try:
        rows = db.execute(
            "SELECT r.numero,p.quantidade FROM reserva_pedidos_pecas p JOIN reserva_pedidos r "
            "ON r.bling_id=p.bling_id WHERE (p.sku=? OR substr(p.sku,1,?)=?) AND r.estado='viva'",
            (sku, len(sku) + 1, sku + "@"),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    ordem = sorted(rows, key=lambda r: (len(str(r[0])), str(r[0])), reverse=True)
    return [{"number": str(r[0]), "quantity": _qtd(r[1])} for r in ordem]


def invariante(db) -> list[dict]:
    """Com a chave ligada ou pausada: Reservado de cada Simples (depósito geral e, com a base sem
    o armazém no código, o de cada armazém) = soma das peças vivas do livro. Devolve as diferenças
    ({codigo, livro, reservado}); `codigo` é a peça como o livro a guarda (armazem.chave)."""
    livro = defaultdict(Decimal)
    for row in db.execute(
        "SELECT p.sku,p.quantidade FROM reserva_pedidos_pecas p JOIN reserva_pedidos r "
        "ON r.bling_id=p.bling_id WHERE r.estado='viva'"
    ):
        livro[row[0]] += Decimal(row[1])
    saldo = {
        armazem.chave(row[0], row[2]): Decimal(row[1])
        for row in db.execute(
            "SELECT b.sku,b.reserved,b.depot FROM balances b JOIN products p ON p.sku=b.sku "
            "WHERE p.kind='simple' AND (b.depot=? OR substr(b.depot,1,1)='.')",
            (DEPOT,),
        )
    }
    out = []
    for sku in sorted(set(livro) | set(saldo)):
        a, b = livro.get(sku, Decimal(0)), saldo.get(sku, Decimal(0))
        if a != b:
            out.append({"codigo": sku, "livro": _qtd(a), "reservado": _qtd(b)})
    return out


# --------------------------------------------------------------- os comandos (item 3.2)


def apply(erp, db, key, kind, p):
    if kind == "stock.reserva.pedido":
        return _comando_pedido(erp, db, key, p)
    if kind == "stock.reserva.ajuste":
        return _comando_ajuste(erp, db, key, p)
    if kind == "stock.reserva.correcao":
        return _comando_correcao(erp, db, key, p)
    if kind == "stock.reserva.desfazer":
        return _comando_desfazer(erp, db, key, p)
    raise ERPError("unsupported_command", "Essa operação não está disponível no ERP local.")


CAMPOS_PEDIDO = frozenset({"bling_id", "numero", "gravacao", "acao", "versao", "itens", "troca"})


def _troca(bruto) -> dict:
    if not isinstance(bruto, dict):
        raise ERPError("reserva_campos", "Informe a troca do pedido.")
    origem = bruto.get("origem")
    if origem not in ORIGENS:
        raise ERPError("reserva_campos", "Origem da troca inválida.")
    out = dict(bruto)
    out["de"], out["para"] = _sit(bruto.get("de")), _sit(bruto.get("para"))
    hist = bruto.get("hist_id")
    out["hist_id"] = _inteiro(hist, "Linha do histórico") if hist is not None else None
    out["hist_ids"] = [_inteiro(h, "Linha do histórico") for h in bruto.get("hist_ids") or []]
    ultima = bruto.get("ultima_hist")
    out["ultima_hist"] = _inteiro(ultima, "Linha do histórico") if ultima is not None else None
    out["texto"] = str(bruto.get("texto") or _seta(out["de"], out["para"], None))[:500]
    return out


def _mover(erp, db, key, peca, delta, motivo) -> None:
    sku, depot = armazem.onde(db, peca)
    erp.move(db, key, sku, depot, Decimal(0), delta, motivo[:500], livre_negativo=True)


def _reservado(erp, db, peca) -> Decimal:
    return erp.balance(db, *armazem.onde(db, peca))[1]


def _nascer(erp, db, key, numero, itens) -> dict[str, Decimal]:
    pecas = somar(itens)
    for sku, q in pecas.items():
        _mover(erp, db, key, sku, q, MOTIVO_NASCE.format(numero=numero))
    return pecas


def _tirar(erp, db, key, numero, pecas, texto, motivo=None) -> dict[str, str]:
    """Tira as peças, cada uma até o Reservado atual (D7): o que faltou volta na lista. `motivo`:
    a linha do Histórico do produto inteira (M-592: "Reserva solta: pedido N não existe mais");
    sem ele, "Reserva pedido N saiu: texto"."""
    faltou = {}
    motivo = motivo or MOTIVO_SAI.format(numero=numero, texto=texto)
    for sku, q in sorted(pecas.items()):
        row = db.execute(
            "SELECT kind FROM products WHERE sku=?", (armazem.onde(db, sku)[0],)
        ).fetchone()
        atual = _reservado(erp, db, sku) if row and row["kind"] == "simple" else Decimal(0)
        tira = min(q, max(atual, Decimal(0)))
        if tira > 0:
            _mover(erp, db, key, sku, -tira, motivo)
        if tira < q:
            faltou[sku] = _qtd(q - tira)
    return faltou


def _listados(itens) -> list[dict]:
    out = []
    for item in itens or []:
        if item.get("resultado") == "pecas":
            continue
        entrada = {
            "codigo": item.get("codigo"),
            "quantidade": item.get("quantidade"),
            "resultado": item.get("resultado"),
        }
        if item.get("dica"):
            entrada["dica"] = item["dica"]
        out.append(entrada)
    return out


def _refazer_itens(erp, db, key, numero, livro, itens_davinci) -> tuple[list, dict, dict, bool]:
    """Refaz item a item (D24): os itens casados com peças ficam com as do nascer; os outros são
    abertos agora; as peças dos itens que sumiram saem. Devolve (itens do livro, peças vivas,
    faltou, mudou)."""
    plano = casar_itens(itens_davinci, livro["itens"])
    grafo = _Grafo(db)
    tipos = [tipo for tipo, _item in plano["ordem"]]
    abertos = [
        item if tipo == "mantidos" else pecas_do_item(db, item, grafo)
        for tipo, item in plano["ordem"]
    ]
    # 11/12/2026: o item sem o armazém no código segue o armazém do produto principal. O que já
    # estava reservado em outro armazém sai de lá e entra no do principal.
    novos_itens, mexidos = seguir_principal(db, abertos, grafo)
    seguiram = [
        i for i in mexidos if novos_itens[i]["saida"]["armazem"] != abertos[i]["saida"]["armazem"]
    ]
    movidos = [abertos[i] for i in seguiram if tipos[i] == "mantidos"]
    entram = defaultdict(Decimal)
    for i, aberto in enumerate(novos_itens):
        if tipos[i] != "mantidos" or i in seguiram:
            for sku, q in somar([aberto]).items():
                entram[sku] += q
    saem = somar([*plano["sumidos"], *movidos])
    faltou = {}
    if saem:
        sumidos = ", ".join(i.get("codigo") or "sem código" for i in plano["sumidos"])
        vieram = ", ".join(i.get("codigo") or "sem código" for i in plano["novos"])
        texto = f"{sumidos} → {vieram or 'item tirado do pedido'}" if plano["sumidos"] else ""
        if movidos:
            seguem = ", ".join(
                f"{novos_itens[i].get('codigo')} {abertos[i]['saida']['armazem']} → "
                f"{novos_itens[i]['saida']['armazem']}"
                for i in seguiram
                if tipos[i] == "mantidos"
            )
            texto = "; ".join(
                x for x in (texto, f"segue o armazém do produto principal ({seguem})") if x
            )
        faltou = _tirar(erp, db, key, numero, saem, texto)
    for sku, q in sorted(entram.items()):
        _mover(erp, db, key, sku, q, MOTIVO_NASCE.format(numero=numero))
    mudou = bool(saem or entram) or novos_itens != livro["itens"]
    return novos_itens, somar(novos_itens), faltou, mudou


def _comando_pedido(erp, db, key, p):
    """stock.reserva.pedido (item 3.2 a): uma decisão do motor sobre um pedido, com todas as peças
    juntas, na transação de quem chama. Recusa com a chave fora de 'ligada' ou de outra gravação
    (`reserva_desligada`) e com o livro em outra versão (`reserva_versao`)."""
    if (
        not isinstance(p, dict)
        or not CAMPOS_PEDIDO <= set(p)
        or set(p) - CAMPOS_PEDIDO - {"devido"}
    ):
        raise ERPError("reserva_campos", "Comando de reserva incompleto.")
    bling_id = _inteiro(p["bling_id"], "Pedido")
    numero = str(p.get("numero") or bling_id).strip()[:40]
    acao = p["acao"]
    if acao not in ACOES:
        raise ERPError("reserva_campos", "Ação de reserva inválida.")
    versao = p["versao"]
    if type(versao) is not int or versao < 0:
        raise ERPError("reserva_campos", "Versão do livro inválida.")
    itens = p["itens"]
    if (
        not isinstance(itens, list)
        or len(itens) > 500
        or not all(isinstance(i, dict) for i in itens)
    ):
        raise ERPError("reserva_campos", "Itens do pedido inválidos.")
    troca = _troca(p["troca"])
    gravacao = p["gravacao"]
    m = meta(db)
    if m["estado"] != "ligada" or not gravacao or gravacao != m["gravacao"]:
        raise ERPError(
            "reserva_desligada", "A reserva pelos pedidos não está ligada nesta gravação.", 409
        )
    livro = _livro(db, bling_id)
    if versao != (livro["versao"] if livro else 0):
        raise ERPError("reserva_versao", "O pedido mudou no livro; a rodada seguinte relê.", 409)
    hist_id = troca["hist_id"]
    if hist_id is not None and _feito(db, gravacao, hist_id):
        raise ERPError("reserva_repetida", "Essa troca já foi aplicada nesta gravação.", 409)
    agora = erp.now()
    viva = livro is not None and livro["estado"] == "viva"
    vivas = _pecas_vivas(db, bling_id) if viva else {}
    texto = troca["texto"]
    if acao == "acerta":
        devido = p.get("devido")
        if devido not in ("viva", "morta"):
            raise ERPError("reserva_campos", "Informe o estado devido do pedido.")
        if devido == "viva":
            acao = "refaz" if viva else "nasce"
        else:
            acao = "sai" if viva else "nada"
    linha = dict(livro) if livro else None
    pecas, novas_pecas, faltou, listados, efeito = vivas, None, {}, [], "nada"
    if acao == "nasce":
        # D18/D31: o autolaço nunca chega aqui (o motor manda "nada"); se chegar com viva, não é
        # troca real: só o evento. Troca real (de ≠ para, troca perdida, pedido novo, acerto):
        # tira antes a viva e nasce de novo, mesmo com as mesmas peças (regra a: nunca em dobro).
        igual = (
            viva
            and troca["origem"] == "historico"
            and troca["de"] is not None
            and troca["de"] == troca["para"]
            and not troca.get("perdida")
            and not troca.get("novo")
        )
        if igual:
            efeito = "igual"
        else:
            if viva:  # regra a: todo nascer tira antes a reserva viva (D18: mesmo as mesmas peças)
                faltou = _tirar(erp, db, key, numero, vivas, texto)
            itens_livro = pecas_do_pedido(db, itens)
            pecas = novas_pecas = _nascer(erp, db, key, numero, itens_livro)
            listados = _listados(itens_livro)
            efeito = "renasce" if viva else "nasce"
            linha = {
                **(linha or {}),
                "bling_id": bling_id,
                "estado": "viva",
                "itens": itens_livro,
                "nasceu_em": agora,
                "nasceu_origem": "novo" if troca.get("novo") else troca["origem"],
                "nasceu_troca": texto,
                "nasceu_hist": hist_id,
                "saiu_em": None,
                "saiu_origem": None,
                "saiu_troca": None,
                "saiu_hist": None,
            }
    elif acao == "sai":
        if not viva:
            efeito = "sem_viva"  # regra b: sem reserva viva, não mexe
        else:
            # 07/12/2026 (M-592): o pedido que não existe mais tem a linha própria no Histórico.
            motivo = None
            if troca.get("fonte") == FONTE_AUSENTE:
                motivo = MOTIVO_SOLTA.format(numero=numero)
            faltou = _tirar(erp, db, key, numero, vivas, texto, motivo)
            pecas, novas_pecas, efeito = {}, {}, "sai"
            linha.update(
                estado="saiu",
                saiu_em=agora,
                saiu_origem=troca["origem"],
                saiu_troca=texto,
                saiu_hist=hist_id,
            )
    elif acao == "refaz":
        if viva:
            novos_itens, pecas, faltou, mudou = _refazer_itens(erp, db, key, numero, livro, itens)
            novas_pecas = pecas
            efeito = "refaz" if mudou else "nada"
            listados = _listados(novos_itens)
            linha["itens"] = novos_itens
    else:  # nada (inclui o "sem_viva" e o "alerta" decididos pelo motor)
        dica = troca.get("efeito")
        efeito = dica if dica in ("sem_viva", "alerta") else "nada"
    if linha is not None:
        so_itens = troca["origem"] in ("itens", "codigo")
        if not so_itens:
            # A linha da `ultima_troca` (refazer: a última por quando); sem ela, a de maior id.
            ultima = troca["ultima_hist"]
            if ultima is None:
                ultima = max(troca["hist_ids"]) if troca["hist_ids"] else linha.get("ultima_hist")
            linha.update(
                situacao=troca["para"] if troca["para"] is not None else linha.get("situacao"),
                ultima_troca=str(troca.get("ultima_texto") or texto)[:500],
                ultima_troca_em=troca.get("ultima_quando") or troca.get("quando") or agora,
                ultima_hist=hist_id if hist_id is not None else ultima,
                alerta=troca.get("alerta") or None,
            )
        linha.update(ultimo_efeito=efeito, versao=(livro["versao"] if livro else 0) + 1)
        _salvar_livro(db, _completar(linha, numero, agora, key))
        if novas_pecas is not None:
            _repor_pecas(db, bling_id, novas_pecas)
    if p["acao"] == "acerta":
        # As linhas do pedido que o replay cobriu e que ainda não tinham evento nesta gravação.
        coberta = {**troca, "fonte": None, "caixinhas": None, "caminho": None}
        for h in troca["hist_ids"]:
            if not _feito(db, gravacao, h):
                _evento(db, gravacao, bling_id, numero, coberta, "replay", key, agora, hist_id=h)
        _evento(db, gravacao, bling_id, numero, troca, efeito, key, agora)
    else:
        _evento(db, gravacao, bling_id, numero, troca, efeito, key, agora, hist_id=hist_id)
    if troca.get("alerta"):
        listados.append({"alerta": troca["alerta"]})
    return {
        "bling_id": bling_id,
        "numero": numero,
        "efeito": efeito,
        "pecas": {sku: _qtd(q) for sku, q in pecas.items()},
        "faltou": faltou,
        "listados": listados,
        "external_writes": False,
    }


def _completar(linha, numero, agora, key) -> dict:
    out = {c: linha.get(c) for c in COLUNAS_LIVRO}
    out["numero"] = numero
    out["itens"] = linha.get("itens") or []
    out["versao"] = linha.get("versao") or 0
    out["estado"] = linha.get("estado") or "viva"
    out["operation_key"] = key
    out["atualizado_em"] = agora
    return out


def _simples(erp, db, sku):
    sku = text(sku, "SKU")
    if erp.product(db, armazem.onde(db, sku)[0])["kind"] != "simple":
        raise ERPError("reserva_simples", f"{sku} não é Simples: a reserva fica nas peças.")
    return sku


def _so_desligada(db):
    if estado(db) != "desligada":
        raise ERPError(
            "reserva_ligada", "A correção só grava com a reserva pelos pedidos desligada.", 409
        )


def _comando_ajuste(erp, db, key, p):
    """Põe o Reservado do Simples igual a `alvo` (a correção usa alvo 0: tira o parado)."""
    if not isinstance(p, dict) or set(p) != {"sku", "alvo", "motivo", "gravacao"}:
        raise ERPError("reserva_campos", "Informe produto, alvo, motivo e gravação.")
    _so_desligada(db)
    sku = _simples(erp, db, p["sku"])
    alvo = number(p["alvo"], zero=True)
    motivo = text(p["motivo"], "motivo", 200)
    atual = _reservado(erp, db, sku)
    if alvo != atual:
        _mover(erp, db, key, sku, alvo - atual, motivo)
    return {"sku": sku, "antes": _qtd(atual), "alvo": _qtd(alvo), "external_writes": False}


def _comando_correcao(erp, db, key, p):
    """A reserva de um pedido numa peça, gravada pela correção ("Reserva pedido N")."""
    campos = {"sku", "bling_id", "numero", "quantidade", "gravacao", "nasceu_troca"}
    if not isinstance(p, dict) or set(p) != campos:
        raise ERPError("reserva_campos", "Informe produto, pedido, quantidade e gravação.")
    _so_desligada(db)
    sku = _simples(erp, db, p["sku"])
    _inteiro(p["bling_id"], "Pedido")
    numero = text(str(p["numero"]), "pedido", 40)
    q = number(p["quantidade"])
    _mover(erp, db, key, sku, q, MOTIVO_NASCE.format(numero=numero))
    return {"sku": sku, "numero": numero, "quantidade": _qtd(q), "external_writes": False}


def _prefixos(gravacao) -> tuple[str, str]:
    return f"m540:{gravacao}:", f"reserva-v1:{gravacao}:"


def soma_da_gravacao(db, gravacao, sku) -> Decimal:
    """O Reservado que a gravação lançou no código (os movimentos seguem a troca de código)."""
    a, b = _prefixos(gravacao)
    total = Decimal(0)
    onde = armazem.onde(db, sku)
    for row in db.execute(
        "SELECT reserved_delta FROM movements WHERE sku=? AND depot=? AND"
        " (substr(operation_key,1,?)=? OR substr(operation_key,1,?)=?)",
        (*onde, len(a), a, len(b), b),
    ):
        total += Decimal(row[0])
    return total


def _comando_desfazer(erp, db, key, p):
    """Volta o Reservado do código ao de antes da gravação mais o que outros gravaram depois:
    atual − Σ dos movimentos da gravação (D27). Ponto fixo: rodar de novo dá o mesmo alvo."""
    if not isinstance(p, dict) or set(p) != {"sku", "gravacao"}:
        raise ERPError("reserva_campos", "Informe produto e gravação.")
    _so_desligada(db)
    sku = _simples(erp, db, p["sku"])
    gravacao = text(p["gravacao"], "gravação", 60)
    atual = _reservado(erp, db, sku)
    alvo = atual - soma_da_gravacao(db, gravacao, sku)
    negativo = alvo < 0
    alvo = max(alvo, Decimal(0))
    if alvo != atual:
        _mover(erp, db, key, sku, alvo - atual, MOTIVO_DESFAZ.format(alvo=_qtd(alvo)))
    return {
        "sku": sku,
        "antes": _qtd(atual),
        "alvo": _qtd(alvo),
        "negativo": negativo,
        "external_writes": False,
    }


# --------------------------------------------------------------- a leitura do DaVinci


def _schema() -> str:
    try:
        from app.config import get_settings

        return get_settings().database_schema
    except Exception:  # noqa: BLE001 - sem settings (testes): o schema da produção
        return "davinci"


def _ident(schema) -> str:
    if not isinstance(schema, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", schema):
        raise ERPError("reserva_schema", "Schema do DaVinci inválido.")
    return f'"{schema}"'


def _lista_sql(ids) -> str:
    return (
        "'{" + ",".join(str(int(i)) for i in sorted({int(i) for i in ids or ()})) + "}'::bigint[]"
    )


MARCA_RODADA = "/* rodada de reserva (M-540) */"
MARCA_CORRECAO = "/* correção da reserva (M-540) */"


def sql_rodada(schema, desde=0, vivas=(), replay=()) -> str:
    """A leitura de uma rodada do motor (item 4.4): as linhas do histórico depois de `desde` (até
    5000, com a situação anterior de cada uma e a cópia das caixinhas, `acoes_previstas`), o quadro
    com as caixinhas de reserva da M-543 (colunas da 0585: sem elas o Postgres recusa e a rodada
    vale como leitura que falhou), os nomes e os pedidos do alvo (os do histórico lido, os `vivas`
    do livro, os `replay` e os em 6, 21 ou 83962), pelas colunas de item; as linhas inteiras só dos
    `replay`. Uma consulta, um retrato. Só números nossos no texto."""
    s = _ident(schema)
    desde = int(desde)
    vivas_, replay_ = _lista_sql(vivas), _lista_sql(replay)
    return (
        f"{MARCA_RODADA} WITH h AS (SELECT x.id,x.bling_id,x.numero,x.de_id,x.para_id,x.quando,"
        "x.origem,x.fora_da_tabela,x.acoes_previstas,"
        f"(SELECT y.para_id FROM {s}.pedido_situacao_historico y WHERE y.bling_id=x.bling_id"
        " AND (y.quando,y.id) < (x.quando,x.id) ORDER BY y.quando DESC,y.id DESC LIMIT 1)"
        f" AS anterior_para FROM {s}.pedido_situacao_historico x WHERE x.id > {desde}"
        f" ORDER BY x.id LIMIT {LIMITE_LEITURA}),"
        f" alvo AS (SELECT bling_id FROM h UNION SELECT unnest({vivas_})"
        f" UNION SELECT unnest({replay_})"
        f" UNION SELECT DISTINCT bling_id FROM {s}.bling_orders"
        " WHERE situacao IN ('6','21','83962'))"
        " SELECT json_build_object("
        "'agora', statement_timestamp(),"
        f"'maior_id', (SELECT coalesce(max(id),0) FROM {s}.pedido_situacao_historico),"
        f"'inicio_historico', (SELECT min(quando) FROM {s}.pedido_situacao_historico),"
        "'historico', (SELECT coalesce(json_agg(h ORDER BY id),'[]') FROM h),"
        "'quadro', (SELECT coalesce(json_agg(json_build_object('de',origem_situacao_id,"
        "'para',destino_situacao_id,'retornar',retornar_reserva,'lancar',lancar_reserva,"
        f"'ativa',ativa) ORDER BY origem_situacao_id,destino_situacao_id),'[]')"
        f" FROM {s}.pedido_transicoes),"
        f"'nomes', (SELECT json_object_agg(id,nome) FROM {s}.situacao_bling),"
        "'pedidos', (SELECT coalesce(json_agg(p),'[]') FROM ("
        "SELECT o.bling_id, min(o.numero) numero, min(o.situacao) situacao,"
        " min(o.created_at) criado_em, max(o.updated_at) atualizado_em,"
        # 14/12/2026: o número do pedido na loja, para o pedido que ela ainda não recebeu.
        " min(o.numeroloja) numero_loja,"
        " json_agg("
        f"{ITEM_SQL}"
        " ORDER BY o.item_index) FILTER (WHERE o.item_codigo IS NOT NULL) itens,"
        f" (SELECT json_build_object('id',x.id,'de',x.de_id) FROM {s}.pedido_situacao_historico x"
        " WHERE x.bling_id=o.bling_id ORDER BY x.quando,x.id LIMIT 1) primeiro,"
        " (SELECT json_build_object('id',x.id,'para',x.para_id,'quando',x.quando)"
        f" FROM {s}.pedido_situacao_historico x"
        " WHERE x.bling_id=o.bling_id ORDER BY x.quando DESC,x.id DESC LIMIT 1) ultimo,"
        f" CASE WHEN o.bling_id = ANY({replay_}) THEN"
        " (SELECT json_agg(json_build_object('id',x.id,'de',x.de_id,'para',x.para_id,"
        "'quando',x.quando,'acoes_previstas',x.acoes_previstas) ORDER BY x.quando,x.id)"
        f" FROM {s}.pedido_situacao_historico x WHERE x.bling_id=o.bling_id) END linhas"
        f" FROM {s}.bling_orders o{flex_sql(s)}"
        " WHERE o.bling_id IN (SELECT bling_id FROM alvo)"
        " GROUP BY o.bling_id) p))"
    )


def sql_correcao(schema) -> str:
    """A leitura da correção (item 5.2): TODO o histórico (por quando, id, com a cópia das
    caixinhas), o quadro (as caixinhas de reserva da M-543 e, só para comparar com a regra antiga,
    `ee`/`le` = Estornar/Lançar estoque), os nomes e os pedidos com histórico ou em 6, 21 ou 83962,
    sem janela de dias, pelas colunas de item; o momento, o maior id e o começo do histórico. Uma
    consulta, um retrato. Sem as colunas da 0585 o Postgres recusa (publique a M-543 antes)."""
    s = _ident(schema)
    return (
        f"{MARCA_CORRECAO} WITH h AS (SELECT id,bling_id,numero,de_id AS de,para_id AS para,quando,"
        f"acoes_previstas FROM {s}.pedido_situacao_historico),"
        " alvo AS (SELECT bling_id FROM h UNION SELECT DISTINCT bling_id FROM"
        f" {s}.bling_orders WHERE situacao IN ('6','21','83962'))"
        " SELECT json_build_object("
        "'agora', statement_timestamp(),"
        "'maior_id', (SELECT coalesce(max(id),0) FROM h),"
        "'inicio_historico', (SELECT min(quando) FROM h),"
        "'historico', (SELECT coalesce(json_agg(h ORDER BY quando,id),'[]') FROM h),"
        "'quadro', (SELECT coalesce(json_agg(json_build_object('de',origem_situacao_id,"
        "'para',destino_situacao_id,'retornar',retornar_reserva,'lancar',lancar_reserva,"
        "'ee',estornar_estoque,'le',lancar_estoque,'ativa',ativa)"
        f" ORDER BY origem_situacao_id,destino_situacao_id),'[]') FROM {s}.pedido_transicoes),"
        f"'nomes', (SELECT json_object_agg(id,nome) FROM {s}.situacao_bling),"
        "'pedidos', (SELECT coalesce(json_agg(p ORDER BY p.bling_id),'[]') FROM ("
        "SELECT o.bling_id, min(o.numero) numero, min(o.situacao) situacao,"
        " min(o.created_at) criado_em, max(o.updated_at) atualizado_em,"
        " json_agg("
        f"{ITEM_SQL}"
        " ORDER BY o.item_index) FILTER (WHERE o.item_codigo IS NOT NULL) itens"
        f" FROM {s}.bling_orders o{flex_sql(s)}"
        " WHERE o.bling_id IN (SELECT bling_id FROM alvo)"
        " GROUP BY o.bling_id) p))"
    )


COPIA_M543 = "pedido_transicoes_backup_m543_20261206"


def sql_carga_m543(schema) -> str:
    """O que a correção confere da M-543 antes de ler (5.3): se o quadro tem as colunas da 0585
    (`retornar_reserva` e `lancar_reserva`) e se a cópia da carga existe (sem ela não há marco).
    Só o catálogo: roda mesmo sem a M-543."""
    _ident(schema)
    return (
        f"{MARCA_CORRECAO} SELECT json_build_object("
        "'colunas', (SELECT count(*) FROM information_schema.columns"
        f" WHERE table_schema='{schema}' AND table_name='pedido_transicoes'"
        " AND column_name IN ('retornar_reserva','lancar_reserva')) = 2,"
        f"'copia', to_regclass('{_ident(schema)}.{COPIA_M543}') IS NOT NULL)"
    )


def sql_marco_m543(schema) -> str:
    """O marco da carga da M-543 (D30): `gravado_em` da cópia (igual em todas as linhas, carimbado
    depois do commit da carga); quantas linhas ainda sem marco e se a carga foi desfeita. Só rodar
    quando `sql_carga_m543` disse que a cópia existe."""
    s = _ident(schema)
    return (
        f"{MARCA_CORRECAO} SELECT json_build_object('marco', max(gravado_em),"
        " 'linhas', count(*), 'sem_marco', count(*) FILTER (WHERE gravado_em IS NULL),"
        " 'desfeita', coalesce(bool_or(desfeito_em IS NOT NULL), false))"
        f" FROM {s}.{COPIA_M543}"
    )


def ler_carga_m543(reader, schema=None) -> dict:
    """{colunas, copia, marco (ISO ou None), linhas, sem_marco, desfeita} pela leitura do DaVinci
    (`reader(sql)` devolve o JSON da consulta). Duas consultas: a segunda só se a cópia existe."""
    schema = schema or _schema()
    tem = reader(sql_carga_m543(schema))
    tem = json.loads(tem) if isinstance(tem, str) else (tem or {})
    out = {
        "colunas": bool(tem.get("colunas")),
        "copia": bool(tem.get("copia")),
        "marco": None,
        "linhas": 0,
        "sem_marco": 0,
        "desfeita": False,
    }
    if out["copia"]:
        dados = reader(sql_marco_m543(schema))
        dados = json.loads(dados) if isinstance(dados, str) else (dados or {})
        marco = _instante(dados.get("marco"))
        out.update(
            marco=marco.isoformat() if marco else None,
            linhas=int(dados.get("linhas") or 0),
            sem_marco=int(dados.get("sem_marco") or 0),
            desfeita=bool(dados.get("desfeita")),
        )
    return out


def _leitura(dados) -> dict:
    """A resposta de sql_rodada conferida: sem ela inteira, a rodada não grava nada."""
    if isinstance(dados, str):
        dados = json.loads(dados)
    if not isinstance(dados, dict) or not isinstance(dados.get("historico"), list):
        raise ERPError("source_unavailable", "Leitura dos pedidos do DaVinci incompleta.", 502)
    if not isinstance(dados.get("pedidos"), list) or dados.get("maior_id") is None:
        raise ERPError("source_unavailable", "Leitura dos pedidos do DaVinci incompleta.", 502)
    if not isinstance(dados.get("quadro"), list) or not dados["quadro"]:
        # Sem o quadro, toda troca viraria alerta: melhor não decidir nada nesta rodada.
        raise ERPError("source_unavailable", "Leitura sem o quadro de transições.", 502)
    if not all(isinstance(x, dict) and {"retornar", "lancar"} <= set(x) for x in dados["quadro"]):
        # M-544: sem as caixinhas de reserva da M-543 (0585), nenhuma troca é decidida.
        raise ERPError("source_unavailable", "Quadro sem Retornar/Lançar reserva (M-543).", 502)
    return dados


# --------------------------------------------------------------- o motor (item 4.4)


def _chave(gravacao, bling_id, versao, acao, sufixo) -> str:
    return f"reserva-v1:{gravacao}:{bling_id}:{versao + 1}:{acao}:{sufixo}"


def _acao_do_efeito(final: Efeito) -> str:
    return final.acao if final.acao in ("nasce", "sai") else "nada"


def _dica(final: Efeito) -> str:
    return "alerta" if final.acao == "alerta" else final.acao


def _item_do_comando(item) -> dict:
    """O item como vai no comando: código e quantidade e, só quando o pedido diz de onde sai (o
    Flex da conta), o armazém. Sem isso o comando é o de sempre."""
    out = {"codigo": item.get("codigo"), "quantidade": item.get("quantidade")}
    armazem = str(item.get("armazem") or "").strip().lower()
    if armazem:
        out["armazem"] = armazem
    return out


def _payload(gravacao, bling_id, numero, acao, versao, itens, troca, devido=None) -> dict:
    out = {
        "bling_id": bling_id,
        "numero": str(numero or bling_id),
        "gravacao": gravacao,
        "acao": acao,
        "versao": versao,
        "itens": [_item_do_comando(i) for i in itens or []],
        "troca": troca,
    }
    if devido is not None:
        out["devido"] = devido
    return out


# --------------------------------------------------------------- pedido que não existe mais (M-592)


def _hora(momento) -> str:
    """'15/09/2025 13:22', no horário de Brasília."""
    m = _instante(momento)
    return m.astimezone(BRASILIA).strftime("%d/%m/%Y %H:%M") if m else "?"


def leitor_bling(request):
    """07/12/2026 (M-592): a leitura do Bling do ERP (compat_shadow.host_reader: o
    bling_shadow_probe, só GET, sem renovar o token, na vez do DaVinci), com espera curta. Desde
    07/12/2026 (M-592, revisão 3) só o fio da leitura do Bling (service_loop.reserva_bling_loop)
    a usa; o fio da rodada nunca."""
    from app.erp_local import compat_shadow

    return compat_shadow.host_reader(request, timeout=BLING_ESPERA)


def _nao_encontrado(corpo) -> bool:
    """O 404 do próprio Bling para o pedido ({"error": {"type": "RESOURCE_NOT_FOUND"}}, o mesmo que
    a API compatível imita). Outro 404 (rota errada, proxy na frente) não confirma nada."""
    erro = corpo.get("error") if isinstance(corpo, dict) else None
    return isinstance(erro, dict) and erro.get("type") == "RESOURCE_NOT_FOUND"


def ler_no_bling(bling, ids, controle) -> dict[int, str]:
    """07/12/2026 (M-592): lê no Bling os pedidos `ids` (até BLING_LOTE) pelo `bling` (leitor_bling
    na produção; o mesmo caminho do bling_objects, com as esperas do 429 do bling_payables). Devolve
    {bling_id: resposta}: "404" (o Bling não tem o pedido), "200" (tem) ou "falhou: motivo".

    A 1ª chamada é a contraprova: `controle`, um pedido que o Bling tem com certeza (o mais novo do
    espelho). Sem 200 nela, nenhum 404 vale: uma rota errada ou um Bling que respondesse 404 para
    tudo soltaria o livro inteiro. Rede, 401 (o leitor devolve token_expired), 429 depois das três
    esperas e 5xx: tudo "falhou", e falha nunca solta."""
    from app.erp_local.bling_payables import UnavailableError, _read

    ids = [int(b) for b in ids][:BLING_LOTE]
    if not ids:
        return {}
    if controle is None:
        return dict.fromkeys(ids, SEM_CONTRAPROVA)
    chamadas = [(f"/pedidos/vendas/{int(c)}", []) for c in (controle, *ids)]
    try:
        lidos = _read(bling, chamadas)
    except UnavailableError as erro:
        return dict.fromkeys(ids, f"falhou: {erro}")
    except Exception as erro:  # noqa: BLE001 - leitura que não chegou (rede, SSH, tempo): nada solta
        return dict.fromkeys(ids, f"falhou: {type(erro).__name__}")
    if lidos[0]["status"] != 200:
        return dict.fromkeys(ids, f"falhou: contraprova {lidos[0]['status']}")
    out = {}
    for bid, lido in zip(ids, lidos[1:], strict=True):
        if lido["status"] == 200:
            out[bid] = "200"
        elif _nao_encontrado(lido.get("body")):
            out[bid] = "404"
        else:
            out[bid] = "falhou: 404 sem RESOURCE_NOT_FOUND"
    return out


def gravar_leituras(db, respostas, numeros, agora) -> None:
    """As leituras do Bling de cada pedido (`reserva_pedidos_bling`), na transação de quem chama.
    Vale para qualquer gravação. 07/12/2026 (M-592, revisão 4): o 404 guardado vale só até o
    próximo sinal de vida do pedido (`_sem_404_velho`); depois dele, a rodada o descarta e o pedido
    volta para a fila de leitura.

    07/12/2026 (M-592, revisão): a resposta do Bling ("200"/"404", `resposta` e `lido_em`) e a
    última falha (`falha` e `falhou_em`) ficam em colunas separadas. A falha não apaga a última
    resposta boa: um 200 depois do sumiço, com a releitura das 24 h falhando (401, 429, 5xx, rede),
    soltava a reserva de um pedido que o Bling confirmou que tem. Sem a contraprova o Bling nem
    foi chamado: nada é guardado."""
    for bid, resposta in sorted(respostas.items()):
        if resposta == SEM_CONTRAPROVA:
            continue
        boa = resposta in ("200", "404")
        db.execute(
            "INSERT INTO reserva_pedidos_bling (bling_id,numero,"
            + ("resposta,lido_em" if boa else "falha,falhou_em")
            + ") VALUES (?,?,?,?) ON CONFLICT(bling_id) DO UPDATE SET numero=excluded.numero,"
            + (
                "resposta=excluded.resposta,lido_em=excluded.lido_em"
                if boa
                else "falha=excluded.falha,falhou_em=excluded.falhou_em"
            ),
            (int(bid), str(numeros.get(bid) or bid), resposta[:200], _iso(agora)),
        )


def _precisa_ler(lido, agora) -> bool:
    """O pedido que o Bling tem é lido de novo depois de 24 h; o que falhou (a última leitura foi
    falha), depois de 1 h."""
    if not lido:
        return True
    respondeu = _instante(lido.get("lido_em"))
    falhou = _instante(lido.get("falhou_em"))
    if falhou is not None and (respondeu is None or falhou >= respondeu):
        return agora - falhou >= RELER_FALHA
    quando = respondeu or _MINIMO
    return agora - quando >= (RELER_EXISTE if lido.get("resposta") == "200" else RELER_FALHA)


def _existe_desde(lido, desde) -> bool:
    """07/12/2026 (M-592, revisão): o Bling disse que tem o pedido (200) em `desde` ou depois.
    Basta ter tido: a falha de uma leitura mais nova não desfaz."""
    return (
        lido is not None
        and lido.get("resposta") == "200"
        and (_instante(lido.get("lido_em")) or _MINIMO) >= desde
    )


def _perguntado_desde(lido, desde) -> bool:
    """07/12/2026 (M-592, revisão): o Bling foi perguntado sobre o pedido em `desde` ou depois
    (respondeu ou falhou)."""
    if lido is None:
        return False
    tentativas = [_instante(lido.get("lido_em")), _instante(lido.get("falhou_em"))]
    return any(t is not None and t >= desde for t in tentativas)


def _vida(livro, pedido=None) -> datetime | None:
    """07/12/2026 (M-592, revisão 4): o sinal de vida mais novo do pedido: a última troca dele no
    livro (`ultima_troca_em`) e no histórico do DaVinci (`ultimo.quando` do espelho) e a última
    atualização do espelho (`atualizado_em`, o maior updated_at do bling_orders). Troca nova e
    espelho atualizado só vêm do Bling: provam que ele tinha o pedido naquela hora. O sumido do
    espelho só tem o livro. Sem nenhum: None."""
    momentos = [_instante((livro or {}).get("ultima_troca_em"))]
    if pedido:
        momentos.append(_instante((pedido.get("ultimo") or {}).get("quando")))
        momentos.append(_instante(pedido.get("atualizado_em")))
    return max((m for m in momentos if m is not None), default=None)


def _sem_404_velho(lido, vida) -> tuple[dict | None, bool]:
    """07/12/2026 (M-592, revisão 4): o 404 guardado só vale se foi lido DEPOIS do último sinal de
    vida do pedido (`_vida`). Antes, o 404 valia para sempre: um 404 errado uma vez (mesmo com a
    contraprova 200) soltava a reserva e, cada vez que o pedido renascia (Em aberto → Aguardando
    Cancelamento → Em aberto, trocas novas que só vêm do Bling), ele era solto de novo na mesma
    rodada.

    Devolve (lido, velho). 404 lido antes ou na mesma hora do sinal de vida: velho = True e a
    resposta sai do `lido` (a rodada não solta e manda o pedido para a fila de leitura de novo). A
    falha também sai se é de antes do sinal de vida; a de depois fica (o pedido já foi perguntado
    depois e falhou: espera RELER_FALHA, como qualquer falha). Nada é apagado da tabela: a leitura
    seguinte grava a resposta nova por cima."""
    if lido is None or lido.get("resposta") != "404" or vida is None:
        return lido, False
    lido_em = _instante(lido.get("lido_em"))
    if lido_em is not None and lido_em > vida:
        return lido, False
    out = dict(lido, resposta=None, lido_em=None)
    falhou = _instante(lido.get("falhou_em"))
    if falhou is None or falhou <= vida:
        out.update(falha=None, falhou_em=None)
    return out, True


def _porque_404(lido) -> str:
    return PORQUE_404.format(quando=_hora(lido["lido_em"]))


def _parado(pedido, agora) -> bool:
    criado = _instante(pedido.get("criado_em"))
    return criado is not None and agora - criado >= PARADO


def pedidos_proprios(db) -> set[int]:
    """Os pedidos que nasceram no ERP (API compatível, compat_ids 'order'): o Bling não os tem."""
    try:
        return {
            int(r[0]) for r in db.execute("SELECT numeric_id FROM compat_ids WHERE kind='order'")
        }
    except sqlite3.OperationalError:
        return set()


def proprios_fora_do_erp(db) -> dict[int, str]:
    """07/12/2026 (M-592, revisão 2): os pedidos próprios do ERP com reserva viva que o PRÓPRIO
    ERP diz que não existem mais, com o porquê: na lixeira (order.discard grava `discarded` no
    pedido) ou sem o pedido na tabela de pedidos do ERP (`documents`). É o critério do 404 da API
    compatível (bling_compat._find_order). O pedido próprio que o ERP tem não entra: para ele, nem
    as 24 h de sumido do espelho nem o Bling valem (o copiado do Bling na troca de sistema fica
    com o id do Bling, mas quem responde por ele agora é o ERP). Com a pergunta impossível (banco
    sem as tabelas), nenhum entra: na dúvida, a reserva fica. 07/12/2026 (M-592, revisão 3): nem o
    "excluido" do espelho vale para o pedido próprio; só o que está aqui solta."""
    try:
        linhas = db.execute(
            "SELECT c.numeric_id, d.id AS documento, "
            "CASE WHEN json_valid(d.data) THEN json_type(d.data,'$.discarded') END AS lixeira "
            "FROM compat_ids c "
            "JOIN reserva_pedidos r ON r.bling_id=c.numeric_id AND r.estado='viva' "
            "LEFT JOIN documents d ON d.id=c.local_id AND d.kind='order' "
            "WHERE c.kind='order'"
        ).fetchall()
    except sqlite3.OperationalError:
        return {}
    out = {}
    for linha in linhas:
        if linha["documento"] is None:
            out[int(linha["numeric_id"])] = PORQUE_ERP_SEM
        elif linha["lixeira"] not in (None, "null", "false"):
            out[int(linha["numeric_id"])] = PORQUE_ERP_LIXEIRA
    return out


def _resumo_bling(ids, respostas) -> dict:
    falhas = sorted({r for r in respostas.values() if r not in ("200", "404")})
    out = {
        "lidos": len(ids),
        "existem": sum(1 for r in respostas.values() if r == "200"),
        "nao_existem": sum(1 for r in respostas.values() if r == "404"),
        "falharam": sum(1 for r in respostas.values() if r not in ("200", "404")),
    }
    if falhas:
        out["falha"] = falhas[0][:120]
    return out


def ler_fila_no_bling(erp, bling=None, agora=None) -> dict | None:
    """07/12/2026 (M-592, revisão 2): lê no Bling (`bling`, padrão `leitor_bling`) os pedidos que
    a rodada deixou na fila (`reserva_pedidos_bling_fila`: os de bling_id menor primeiro, até
    BLING_LOTE, com a contraprova que a rodada escolheu no espelho) e guarda as respostas em
    `reserva_pedidos_bling` (`gravar_leituras`), com a hora em que a leitura começou. A rodada só
    usa o que ficou guardado; a regra de quando soltar é a mesma.

    07/12/2026 (M-592, revisão 3): quem chama é o fio próprio da leitura do Bling no erp_worker
    (service_loop.reserva_bling_loop, a cada minuto), nunca a rodada. Na revisão 2 a rodada chamava
    esta leitura antes de rodar, no mesmo fio: fora da trava, mas o motor esperava do mesmo jeito
    (até 4 chamadas de BLING_ESPERA mais as esperas do 429, uns 6,5 min sem reserva para o pedido
    novo). Agora o Bling lento ou em 429 só segura este fio.

    Quem foi perguntado sai da fila (respondeu ou falhou); sem a contraprova o Bling nem é chamado
    e a fila fica. Outra leitura em curso (`trava_do_bling`), chave fora de ligada ou fila vazia:
    não lê. Devolve o resumo da leitura ou None."""
    bling = bling or leitor_bling
    agora = _agora(agora)
    try:
        with trava_do_bling(erp):
            with erp.connection() as db:
                if meta(db)["estado"] != "ligada":
                    return None
                # O pedido que virou próprio do ERP depois de entrar na fila (troca de sistema no
                # meio) não é lido: o Bling não responde mais por ele.
                proprios = pedidos_proprios(db)
                fila = [
                    dict(r)
                    for r in db.execute(
                        "SELECT bling_id,numero,controle FROM reserva_pedidos_bling_fila "
                        "ORDER BY bling_id"
                    )
                    if r["bling_id"] not in proprios
                ][:BLING_LOTE]
            if not fila:
                return None
            ids = [int(f["bling_id"]) for f in fila]
            numeros = {int(f["bling_id"]): f["numero"] for f in fila}
            # A rodada refaz a fila inteira com uma contraprova só.
            respostas = ler_no_bling(bling, ids, fila[0]["controle"])
            with erp.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    gravar_leituras(db, respostas, numeros, agora)
                    db.executemany(
                        "DELETE FROM reserva_pedidos_bling_fila WHERE bling_id=?",
                        [(b,) for b, r in sorted(respostas.items()) if r != SEM_CONTRAPROVA],
                    )
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
    except LeituraOcupadaError:
        return None
    return _resumo_bling(ids, respostas)


def _sem_acento(texto) -> str:
    plano = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in plano if not unicodedata.combining(c)).strip().casefold()


def nao_pago_na_loja(db, numero_loja, agora) -> str | None:
    """14/12/2026: a loja (aliexpress, shein) quando a planilha do UpSeller disse, há menos de
    `NAO_PAGO_VALE`, que esta venda está "Não Pago". None em todo o resto: paga, cancelada, venda
    de outra loja, planilha velha (robô parado, venda fora da janela dele) ou base sem planilha
    nenhuma. Na dúvida o pedido reserva."""
    numero = str(numero_loja or "").strip()
    if not numero:
        return None
    marcas = ",".join("?" * len(NAO_PAGO_CANAIS))
    try:
        row = db.execute(
            "SELECT platform,state,last_seen FROM upseller_orders "
            f"WHERE platform IN ({marcas}) AND number=? ORDER BY last_seen DESC LIMIT 1",
            (*NAO_PAGO_CANAIS, numero),
        ).fetchone()
    except sqlite3.OperationalError:  # a tabela nasce com a 1ª planilha
        return None
    if not row or _sem_acento(row[1]) != NAO_PAGO:
        return None
    visto = _instante(row[2])
    if visto is None or _agora(agora) - visto > NAO_PAGO_VALE:
        return None
    return str(row[0])


class _Rodada:
    """Uma passada do motor: lida uma vez, cada pedido decidido numa transação própria."""

    def __init__(self, erp, gravacao, agora, leitura, resumo, marco=None):
        self.erp, self.g, self.agora = erp, gravacao, agora
        # O marco da carga da M-543 (D30), gravado pela correção no meta: a cópia das caixinhas com
        # as chaves novas só vale a partir dele.
        self.marco = marco
        self.quadro = quadro_de(leitura.get("quadro"))
        self.nomes = _nomes(leitura.get("nomes"))
        self.inicio = leitura.get("inicio_historico")
        self.pedidos = {}
        for p in leitura.get("pedidos") or []:
            try:
                self.pedidos[int(p["bling_id"])] = p
            except (KeyError, TypeError, ValueError):
                continue
        self.historico = sorted(leitura.get("historico") or [], key=lambda r: int(r["id"]))
        self.resumo = resumo
        self.efeitos = Counter()
        self.segurados = set()
        # As linhas da sobreposição (cursor − SOBREPOSICAO) já decididas nesta gravação: puladas sem
        # tomar a trava do saldo nem abrir transação (o `_feito` dentro dela continua a garantia).
        self.ja_feitas = set()
        # 14/12/2026: os pedidos que a loja ainda não recebeu (`pagamento`), fora dos outros passos.
        self.nao_pagos = set()

    # -- passo 1 (14/12/2026): o pedido que a loja ainda não recebeu
    def pagamento(self, antes, pagos, vivas):
        """`antes`: {bling_id: linha} de `reserva_pedidos_nao_pagos`; `pagos`: os de `antes` que a
        planilha já não dá como "Não Pago" (a rodada os pediu no `replay`); `vivas`: os pedidos
        com reserva viva (nunca seguram). Guarda quem continua e quem entra agora (os pedidos da
        leitura sem reserva viva que a planilha dá como não pagos), põe todos entre os segurados e
        devolve os liberados no formato dos segurados vencidos, para o `refazer`."""
        ficam = {b: x for b, x in antes.items() if b not in pagos and b not in vivas}
        entram = {}
        with self.erp.connection() as db:
            for bid, pedido in self.pedidos.items():
                if bid in vivas or bid in antes:
                    continue
                canal = nao_pago_na_loja(db, pedido.get("numero_loja"), self.agora)
                if canal:
                    entram[bid] = (
                        bid,
                        str(pedido.get("numero") or bid),
                        str(pedido.get("numero_loja")).strip(),
                        canal,
                        _iso(self.agora),
                    )
            saem = [b for b in antes if b not in ficam]
            if entram or saem:
                db.execute("BEGIN IMMEDIATE")
                try:
                    db.executemany(
                        "DELETE FROM reserva_pedidos_nao_pagos WHERE bling_id=?",
                        [(b,) for b in saem],
                    )
                    db.executemany(
                        "INSERT OR REPLACE INTO reserva_pedidos_nao_pagos VALUES (?,?,?,?,?)",
                        list(entram.values()),
                    )
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
        for linha in entram.values():
            log.info("reserva: pedido %s não reserva, a loja (%s) não recebeu", linha[1], linha[3])
        self.nao_pagos = set(ficam) | set(entram)
        self.segurados |= self.nao_pagos
        if self.nao_pagos:
            numeros = [x["numero"] for x in ficam.values()] + [x[1] for x in entram.values()]
            self.resumo["nao_pagos"] = sorted(str(n) for n in numeros)[:LISTA_MAXIMA]
        liberados = [
            {
                "bling_id": bid,
                "numero": antes[bid]["numero"],
                "passo": PASSO_PAGAMENTO,
                "desde_hist": None,
                "primeira_em": antes[bid]["desde"],
            }
            for bid in sorted(pagos)
            if bid in self.pedidos and bid not in vivas
        ]
        if liberados:
            self.resumo["pagos"] = len(liberados)
        return liberados

    # -- uma transação por pedido
    def decidir(self, bling_id, numero, passo, montar, *, desde_hist=None, linha=None):
        """`montar(db, livro)` devolve (chave, payload, depois) ou None (nada a fazer). Falhou: o
        pedido fica segurado (regra f) e as linhas seguintes dele esperam o refazer."""
        from app.erp_local.bling_mirror import stock_lock

        try:
            with stock_lock(self.erp), self.erp.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    feito = montar(db, _livro(db, bling_id))
                    if feito is None:
                        db.rollback()
                        return None
                    chave, payload, depois = feito
                    resultado_ = self.erp.execute_in(
                        db, chave, "stock.reserva.pedido", payload, ATOR
                    )
                    if depois:
                        depois(db)
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
        except Exception as erro:  # noqa: BLE001 - o pedido fica segurado; os outros seguem
            self.segurar(bling_id, numero, passo, erro, desde_hist=desde_hist, linha=linha)
            return None
        self.efeitos[resultado_.get("efeito") or "nada"] += 1
        self.resumo["comandos"] += 1
        return resultado_

    def segurar(self, bling_id, numero, passo, erro, *, desde_hist=None, linha=None):
        self.segurados.add(bling_id)
        self.resumo["segurados"] += 1
        mensagem = f"{getattr(erro, 'code', type(erro).__name__)}: "
        mensagem += str(getattr(erro, "message", None) or erro)
        segurar(
            self.erp,
            self.g,
            bling_id,
            numero,
            passo,
            mensagem[:300],
            self.agora,
            desde_hist=desde_hist,
            linha=linha,
        )

    def nome(self, sit):
        return nome_da_situacao(sit, self.nomes)

    # -- passo 2: os segurados vencidos, pelo histórico inteiro do pedido
    def refazer(self, vencidos):
        for pend in vencidos:
            bid = pend["bling_id"]
            pedido = self.pedidos.get(bid)
            if pedido is None:
                self.segurar(
                    bid,
                    pend["numero"],
                    pend["passo"],
                    ERPError("pedido_sumido", "o pedido não veio do DaVinci"),
                    desde_hist=pend["desde_hist"],
                )
                continue
            linhas = pedido.get("linhas") or []
            devido = replay_pedido(pedido, linhas, self.quadro, self.inicio, self.marco, self.nomes)
            hist_ids = [int(x["id"]) for x in linhas]
            # Um episódio de segurado por chave: um pedido sem livro que é segurado de novo depois
            # (versão 0 de novo) não esbarra na chave do refazer anterior.
            episodio = re.sub(r"\D", "", str(pend.get("primeira_em") or ""))[:20] or "0"

            def montar(
                db, livro, pedido=pedido, devido=devido, hist_ids=hist_ids, bid=bid, ep=episodio
            ):
                versao = livro["versao"] if livro else 0
                troca = {
                    "origem": "refazer",
                    "hist_id": None,
                    "de": livro["situacao"] if livro else None,
                    "para": devido["situacao"],
                    "quando": None,
                    "texto": "refeito pelo histórico do pedido: "
                    + (devido["troca"] or f"situação {self.nome(devido['situacao'])}"),
                    "hist_ids": hist_ids,
                    "efeito": "viva" if devido["viva"] else "morta",
                }
                if devido["alertas"]:
                    troca["alerta"] = "fora do quadro: " + devido["alertas"][-1]["texto"]
                ultima = devido["linhas"][-1] if devido["linhas"] else None
                if ultima:
                    troca.update(fonte=ultima["fonte"], caixinhas=ultima["caixinhas"])
                    # A última troca do histórico fica como `ultima_troca` do livro (a que deixou o
                    # pedido onde está), não o texto do refazer; `ultima_hist` é o id dessa mesma
                    # linha (a última por quando, que pode não ser a de maior id).
                    troca.update(
                        ultima_texto=ultima["texto"],
                        ultima_quando=ultima["quando"],
                        ultima_hist=devido["ultima_hist"],
                    )
                payload = _payload(
                    self.g,
                    bid,
                    pedido.get("numero"),
                    "acerta",
                    versao,
                    pedido.get("itens"),
                    troca,
                    "viva" if devido["viva"] else "morta",
                )

                def depois(db, bid=bid):
                    db.execute(
                        "DELETE FROM reserva_pedidos_pendentes WHERE gravacao=? AND bling_id=?",
                        (self.g, bid),
                    )
                    db.execute(
                        "DELETE FROM reserva_pedidos_divergencias WHERE gravacao=? AND bling_id=?",
                        (self.g, bid),
                    )

                return _chave(self.g, bid, versao, "acerta", f"refazer:{ep}"), payload, depois

            if self.decidir(
                bid, pend["numero"], pend["passo"], montar, desde_hist=pend["desde_hist"]
            ):
                self.resumo["refeitos"] += 1

    # -- passo 3: o histórico, por id
    def historico_(self):
        for r in self.historico:
            bid, hid = int(r["bling_id"]), int(r["id"])
            if bid in self.segurados:
                self.resumo["seguradas_puladas"] += 1
                continue
            if hid in self.ja_feitas:
                self.resumo["ja_feitas"] += 1
                continue
            pedido = self.pedidos.get(bid) or {}

            def montar(db, livro, r=r, bid=bid, hid=hid, pedido=pedido):
                if _feito(db, self.g, hid):
                    return None
                de, para = _sit(r.get("de_id")), _sit(r.get("para_id"))
                anterior = _sit(r.get("anterior_para"))
                conhecida = livro["situacao"] if livro else anterior
                passos_, perdida, perdida_ef, novo = [], None, None, False
                if livro is None and anterior is None and de in VIVAS_FIXAS:
                    # Regra a: o pedido foi lido novo já em Em aberto (1ª linha, de = 6) ou, desde
                    # 07/12/2026, já em Em digitação ou Verificar Cancelamento.
                    passos_.append(Efeito("nasce", fonte="novo"))
                    novo = True
                elif conhecida is not None and de is not None and conhecida != de:
                    # D23: a troca perdida (conhecida → de), pelo quadro atual (não há cópia dela).
                    perdida_ef = efeito_da_troca(conhecida, de, self.quadro)
                    passos_.append(perdida_ef)
                    perdida = perdida_json(conhecida, de, perdida_ef)
                # Regra e da M-544: a própria linha, com a cópia das caixinhas gravada com ela.
                propria = efeito_da_troca(de, para, self.quadro, caixinhas_da_troca(r, self.marco))
                passos_.append(propria)
                final = compor(passos_)
                if perdida_ef is not None:
                    texto = texto_com_perdida(conhecida, de, para, perdida_ef, propria, self.nomes)
                else:
                    texto = texto_do_efeito(de, para, propria, self.nomes)
                acao = _acao_do_efeito(final)
                troca = {
                    "origem": "historico",
                    "hist_id": hid,
                    "de": de,
                    "para": para,
                    "de_nome": self.nome(de),
                    "para_nome": self.nome(para),
                    "quando": r.get("quando"),
                    "texto": texto,
                    "fonte": propria.fonte,
                    "caixinhas": propria.caixinhas,
                    "perdida": perdida,
                    "caminho": caminho_json(propria),
                    "efeito": _dica(final),
                }
                if novo:
                    troca["novo"] = True
                if final.alerta:
                    troca["alerta"] = f"fora do quadro: {texto}"
                versao = livro["versao"] if livro else 0
                payload = _payload(
                    self.g,
                    bid,
                    r.get("numero") or pedido.get("numero"),
                    acao,
                    versao,
                    pedido.get("itens"),
                    troca,
                )
                return _chave(self.g, bid, versao, acao, hid), payload, None

            self.decidir(
                bid,
                r.get("numero") or pedido.get("numero"),
                "historico",
                montar,
                desde_hist=hid,
                linha=r,
            )
            self.resumo["linhas"] += 1

    # -- passo 4: os novos já em Em aberto, Em digitação ou Verificar Cancelamento, sem linha no
    # histórico
    def novos(self, no_livro):
        for bid, pedido in self.pedidos.items():
            sit = _sit(pedido.get("situacao"))
            if (
                sit not in VIVAS_FIXAS
                or pedido.get("primeiro")
                or bid in no_livro
                or bid in self.segurados
            ):
                continue

            def montar(db, livro, bid=bid, pedido=pedido, sit=sit):
                if livro is not None:
                    return None
                # 07/12/2026: o pedido que chega ao DaVinci já em Em digitação (ou Verificar
                # Cancelamento), sem passar por Em aberto, não tem troca no histórico; no Bling ele
                # segura o estoque, então nasce aqui também.
                texto = "pedido novo em Em aberto"
                if sit != EM_ABERTO:
                    texto = f"pedido novo já em {self.nome(sit)}"
                troca = {
                    "origem": "novo",
                    "hist_id": None,
                    "de": None,
                    "para": sit,
                    "quando": pedido.get("criado_em"),
                    "texto": texto,
                    "fonte": "novo",
                    "efeito": "nasce",
                }
                payload = _payload(
                    self.g, bid, pedido.get("numero"), "nasce", 0, pedido.get("itens"), troca
                )
                return _chave(self.g, bid, 0, "nasce", "novo"), payload, None

            if self.decidir(bid, pedido.get("numero"), "novo", montar):
                self.resumo["novos"] += 1

    # -- passo 5: itens mudados num pedido vivo
    def itens(self):
        with self.erp.connection() as db:
            vivos = [
                (r["bling_id"], json.loads(r["itens"] or "[]"))
                for r in db.execute(
                    "SELECT bling_id,itens FROM reserva_pedidos WHERE estado='viva'"
                )
            ]
            grafo = _Grafo(db)
            mudados = []
            for bid, livro_itens in vivos:
                pedido = self.pedidos.get(bid)
                if pedido is None or bid in self.segurados:
                    continue
                if itens_diferem(pedido.get("itens"), livro_itens):
                    mudados.append((bid, "itens"))
                elif reabre_agora(db, livro_itens, grafo):
                    mudados.append((bid, "codigo"))
                elif segue_agora(db, livro_itens, grafo):
                    mudados.append((bid, "principal"))
        for bid, origem in mudados:
            pedido = self.pedidos[bid]

            def montar(db, livro, bid=bid, pedido=pedido, origem=origem):
                if livro is None or livro["estado"] != "viva":
                    return None
                versao = livro["versao"]
                troca = {
                    # "principal" é só a chave do comando: no livro a origem é "itens".
                    "origem": "itens" if origem == "principal" else origem,
                    "hist_id": None,
                    "de": livro["situacao"],
                    "para": livro["situacao"],
                    "quando": pedido.get("atualizado_em"),
                    "texto": {
                        "itens": "itens do pedido mudaram",
                        "principal": "item segue o armazém do produto principal",
                    }.get(origem, "código passou a reservar"),
                    "efeito": "refaz",
                }
                payload = _payload(
                    self.g, bid, pedido.get("numero"), "refaz", versao, pedido.get("itens"), troca
                )
                return _chave(self.g, bid, versao, "refaz", origem), payload, None

            if self.decidir(bid, pedido.get("numero"), "itens", montar):
                self.resumo["itens"] += 1

    # -- passo 6: o acerto pela situação do DaVinci (D25) e, desde 07/12/2026 (M-592), a reserva
    # solta do pedido que não existe mais
    def conferencia(self):
        with self.erp.connection() as db:
            livros = {
                r["bling_id"]: dict(r)
                for r in db.execute(
                    "SELECT bling_id,numero,estado,situacao,versao,ultima_troca_em "
                    "FROM reserva_pedidos"
                )
            }
            abertas = {
                r["bling_id"]: dict(r)
                for r in db.execute(
                    "SELECT * FROM reserva_pedidos_divergencias WHERE gravacao=?", (self.g,)
                )
            }
            lidos = {
                r["bling_id"]: dict(r) for r in db.execute("SELECT * FROM reserva_pedidos_bling")
            }
            proprios = pedidos_proprios(db)
            fora_do_erp = proprios_fora_do_erp(db)
        listas = self.resumo["listas"]
        # M-592: {bling_id: (número, porquê, situação que fica no livro)} com a ausência confirmada,
        # e {bling_id: número} dos que a rodada deixa na fila de leitura do Bling.
        ausentes, no_bling = {}, {}
        # 07/12/2026 (M-592, revisão 4): os pedidos com o 404 guardado lido antes do último sinal
        # de vida (`_sem_404_velho`): a resposta é descartada e eles voltam para a fila.
        velhos = []
        sumidos = [b for b, x in livros.items() if x["estado"] == "viva" and b not in self.pedidos]
        demais = len(sumidos) > SUMIDOS_DEMAIS
        for bid in sumidos:
            listas["sumidos"].append(bid)
            livro, aberta = livros[bid], abertas.get(bid)
            if aberta is None or aberta["davinci"] != SUMIDO:
                desde = self.agora
                self._divergencia(bid, (livro["numero"], livro["situacao"], SUMIDO, _iso(desde)))
            else:
                desde = _instante(aberta["desde"]) or self.agora
            if bid in proprios:
                # 07/12/2026 (M-592, revisão 2): o pedido próprio do ERP (inclusive o copiado do
                # Bling na troca de sistema) não solta pelas 24 h de sumido nem pelo Bling. Só
                # quando o próprio ERP diz que ele não existe mais.
                if bid in fora_do_erp:
                    ausentes[bid] = (livro["numero"], fora_do_erp[bid], None)
                continue
            # 07/12/2026 (M-592, revisão 4): o sumido só tem o livro como sinal de vida. O 404 de
            # antes da última troca dele não vale; sem a resposta, `_precisa_ler` o põe na fila.
            lido, velho = _sem_404_velho(lidos.get(bid), _vida(livro))
            if velho:
                velhos.append(bid)
            if lido and lido["resposta"] == "404":
                ausentes[bid] = (livro["numero"], _porque_404(lido), None)
                continue
            # O Bling disse que tem o pedido depois que ele sumiu: as 24 h não confirmam nada,
            # nem se a releitura mais nova falhou (07/12/2026, M-592, revisão).
            vencido = (
                self.agora - desde >= SUMIDO_CONFIRMA
                and not demais
                and not _existe_desde(lido, desde)
            )
            # 07/12/2026 (M-592, revisão): as 24 h só soltam com o Bling perguntado depois do
            # sumiço (o 200 de pouco antes não conta e a releitura dele só vencia perto das 24 h).
            # Não perguntado: o pedido vai para a fila e o fio da leitura do Bling o lê (revisão
            # 3: service_loop.reserva_bling_loop, a cada minuto); até lá, não solta. A falha não
            # solta por si: perguntado e sem 200 desde o sumiço, valem as 24 h.
            if vencido and _perguntado_desde(lido, desde):
                ausentes[bid] = (livro["numero"], PORQUE_SUMIDO.format(quando=_hora(desde)), None)
            elif vencido or _precisa_ler(lido, self.agora):
                no_bling[bid] = livro["numero"]
        if demais:
            self.resumo.setdefault("avisos", []).append(
                f"{len(sumidos)} pedidos vivos sumidos do espelho de uma vez: nenhum solta "
                "pelas 24 h"
            )
        for bid, pedido in self.pedidos.items():
            davinci = _sit(pedido.get("situacao"))
            livro = livros.get(bid)
            viva = livro is not None and livro["estado"] == "viva"
            aberta = abertas.get(bid)
            if aberta is not None and aberta["davinci"] == SUMIDO:
                self._divergencia(bid, None)  # voltou ao espelho: as 24 h começam de novo
                aberta = None
            if viva:
                # 07/12/2026 (M-592, revisão 4): o 404 lido antes do último sinal de vida (troca
                # no histórico/livro ou espelho atualizado depois da leitura) não solta: a resposta
                # é descartada e o pedido volta para a fila de leitura do Bling.
                lido, velho = _sem_404_velho(lidos.get(bid), _vida(livro, pedido))
                numero = pedido.get("numero") or livro["numero"]
                if bid in proprios:
                    # 07/12/2026 (M-592, revisão 2): o pedido próprio só pelo próprio ERP.
                    # 07/12/2026 (M-592, revisão 3): ANTES do "excluido" do espelho. O ERP nunca
                    # manda exclusão; para o pedido próprio o "excluido" só vem do Bling (a cópia
                    # velha apagada lá depois da troca de sistema) e o ERP pode ter o pedido vivo.
                    if bid in fora_do_erp:
                        ausentes[bid] = (numero, fora_do_erp[bid], None)
                elif davinci == "excluido":
                    ausentes[bid] = (numero, PORQUE_EXCLUIDO, "excluido")
                elif lido and lido["resposta"] == "404":
                    ausentes[bid] = (numero, _porque_404(lido), None)
                else:
                    if velho:
                        velhos.append(bid)
                    # O de 404 velho volta para a fila mesmo sem ser parado nem sem situação.
                    ler = velho or davinci is None or _parado(pedido, self.agora)
                    if ler and _precisa_ler(lido, self.agora):
                        no_bling[bid] = numero
            if davinci is None or davinci == "excluido":
                if viva:
                    listas["excluidos"].append(bid)
                continue
            if bid in ausentes or bid in self.segurados:
                continue
            ultimo = pedido.get("ultimo") or {}
            conhecida = livro["situacao"] if livro else _sit(ultimo.get("para"))
            if conhecida is None:
                continue
            if conhecida == davinci:
                if aberta:
                    self._divergencia(bid, None)
                continue
            if aberta is None or (aberta["conhecida"], aberta["davinci"]) != (conhecida, davinci):
                self._divergencia(
                    bid,
                    (pedido.get("numero"), conhecida, davinci, _iso(self.agora)),
                )
                self.resumo["divergencias"] += 1
                continue
            self.resumo["divergencias"] += 1
            if aberta["aplicada_em"]:
                continue
            desde = _instante(aberta["desde"])
            if desde is None or self.agora - desde < DIVERGENCIA:
                continue
            ultimo_em = _instante(ultimo.get("quando"))
            if ultimo_em is not None and ultimo_em > desde:
                continue
            self._acertar(bid, pedido, conhecida, davinci, aberta["desde"])
        if velhos:
            self.resumo["bling_404_velhos"] = sorted(velhos)[:LISTA_MAXIMA]
        soltos = set()
        for bid, (numero, porque, para) in sorted(ausentes.items()):
            if self._soltar(bid, numero, porque, para):
                soltos.add(bid)
        evitar = set(ausentes) | proprios | {b for b, x in lidos.items() if x["resposta"] == "404"}
        self._pedir_no_bling(no_bling, evitar)
        listas["sumidos"] = [b for b in listas["sumidos"] if b not in soltos]
        listas["excluidos"] = [b for b in listas["excluidos"] if b not in soltos]

    def _soltar(self, bid, numero, porque, para) -> bool:
        """M-592: tira a reserva viva do pedido que não existe mais, pelo comando do motor (ação
        "sai", fonte "ausente": a linha do Histórico do produto é "Reserva solta: pedido N não
        existe mais"). O livro guarda o porquê (`saiu_troca`); a situação conhecida fica a do
        espelho ("excluido") ou a de antes. O segurado e a linha de sumido do pedido saem junto."""
        texto = f"não existe mais: {porque}"

        def montar(db, livro):
            if livro is None or livro["estado"] != "viva":
                return None
            versao = livro["versao"]
            troca = {
                "origem": "conferencia",
                "hist_id": None,
                "de": livro["situacao"],
                "para": para or livro["situacao"],
                "quando": None,
                "texto": texto,
                "fonte": FONTE_AUSENTE,
                "efeito": "sai",
            }
            payload = _payload(self.g, bid, numero or livro["numero"], "sai", versao, [], troca)

            def depois(db):
                for tabela in ("reserva_pedidos_pendentes", "reserva_pedidos_divergencias"):
                    db.execute(
                        f"DELETE FROM {tabela} WHERE gravacao=? AND bling_id=?", (self.g, bid)
                    )

            return _chave(self.g, bid, versao, "sai", FONTE_AUSENTE), payload, depois

        feito = self.decidir(bid, numero, FONTE_AUSENTE, montar)
        if not feito or feito.get("efeito") != "sai":
            return False
        self.resumo["soltos"] += 1
        self.resumo["listas"]["soltos"].append(
            {"bling_id": bid, "numero": str(numero or bid), "porque": porque}
        )
        return True

    def _pedir_no_bling(self, no_bling, evitar) -> None:
        """M-592: os pedidos de `no_bling` vão para a fila de leitura do Bling. 07/12/2026 (M-592,
        revisão 2): a rodada não lê mais o Bling (com a trava tomada, o Bling lento ou em 429
        segurava a rodada por minutos e os pedidos novos ficavam sem reserva). Quem lê é
        `ler_fila_no_bling`, no fio próprio da leitura do Bling (07/12/2026, M-592, revisão 3:
        service_loop.reserva_bling_loop), nunca no fio da rodada; a resposta fica em
        `reserva_pedidos_bling` e a rodada seguinte solta pelo 404 guardado (07/12/2026, M-592,
        revisão 4: só o lido depois do último sinal de vida do pedido).

        A fila é refeita a cada rodada (sai quem já não precisa ser lido), com a contraprova: o
        pedido mais novo do espelho em Em aberto, Em digitação ou Verificar Cancelamento, fora de
        `evitar`. Igual à que já está lá: nada é gravado."""
        fora = set(evitar) | set(no_bling)
        controle = max(
            (
                bid
                for bid, p in self.pedidos.items()
                if _sit(p.get("situacao")) in VIVAS_FIXAS and bid not in fora
            ),
            default=None,
        )
        desejada = {int(b): str(n or b) for b, n in no_bling.items()}
        if desejada:
            self.resumo["bling_fila"] = len(desejada)
        with self.erp.connection() as db:
            atual = {
                r["bling_id"]: dict(r)
                for r in db.execute("SELECT * FROM reserva_pedidos_bling_fila")
            }
            if set(atual) == set(desejada) and all(
                x["controle"] == controle for x in atual.values()
            ):
                return
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute("DELETE FROM reserva_pedidos_bling_fila")
                db.executemany(
                    "INSERT INTO reserva_pedidos_bling_fila (bling_id,numero,pedido_em,controle) "
                    "VALUES (?,?,?,?)",
                    [
                        (
                            bid,
                            numero,
                            (atual.get(bid) or {}).get("pedido_em") or _iso(self.agora),
                            controle,
                        )
                        for bid, numero in sorted(desejada.items())
                    ],
                )
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def _divergencia(self, bid, nova):
        with self.erp.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "DELETE FROM reserva_pedidos_divergencias WHERE gravacao=? AND bling_id=?",
                (self.g, bid),
            )
            if nova is not None:
                numero, conhecida, davinci, desde = nova
                db.execute(
                    "INSERT INTO reserva_pedidos_divergencias VALUES (?,?,?,?,?,?,NULL)",
                    (self.g, bid, numero, conhecida, davinci, desde),
                )
            db.commit()

    def _acertar(self, bid, pedido, conhecida, davinci, desde):
        efeito = efeito_da_troca(conhecida, davinci, self.quadro)
        acao = _acao_do_efeito(efeito)
        texto = texto_do_efeito(conhecida, davinci, efeito, self.nomes)
        texto += " (pela situação do DaVinci, sem troca no histórico)"
        marca = re.sub(r"\D", "", desde)[:14]

        def montar(db, livro):
            versao = livro["versao"] if livro else 0
            troca = {
                "origem": "conferencia",
                "hist_id": None,
                "de": conhecida,
                "para": davinci,
                "de_nome": self.nome(conhecida),
                "para_nome": self.nome(davinci),
                "quando": pedido.get("atualizado_em"),
                "texto": texto,
                "fonte": efeito.fonte,
                "caixinhas": efeito.caixinhas,
                "caminho": caminho_json(efeito),
                "efeito": _dica(efeito),
            }
            if efeito.acao == "alerta":
                troca["alerta"] = f"fora do quadro: {texto}"
            payload = _payload(
                self.g, bid, pedido.get("numero"), acao, versao, pedido.get("itens"), troca
            )

            def depois(db):
                db.execute(
                    "UPDATE reserva_pedidos_divergencias SET aplicada_em=? "
                    "WHERE gravacao=? AND bling_id=?",
                    (_iso(self.agora), self.g, bid),
                )

            sufixo = f"conferencia:{conhecida}-{davinci}:{marca}"
            return _chave(self.g, bid, versao, acao, sufixo), payload, depois

        if self.decidir(bid, pedido.get("numero"), "conferencia", montar):
            self.resumo["acertos"] += 1


def segurar(erp, gravacao, bling_id, numero, passo, erro, agora, *, desde_hist=None, linha=None):
    """O pedido fica segurado (regra f, D14): espera de 1 min dobrando até 60 min, sem limite de
    tentativas; a partir da 6ª entra no relatório do dia."""
    agora = _agora(agora)
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            antes = db.execute(
                "SELECT * FROM reserva_pedidos_pendentes WHERE gravacao=? AND bling_id=?",
                (gravacao, bling_id),
            ).fetchone()
            tentativas = (antes["tentativas"] if antes else 0) + 1
            espera = min(ESPERA_PRIMEIRA * 2 ** (tentativas - 1), ESPERA_MAXIMA)
            db.execute(
                "INSERT OR REPLACE INTO reserva_pedidos_pendentes VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    gravacao,
                    bling_id,
                    str(numero or (antes["numero"] if antes else "") or bling_id),
                    antes["passo"] if antes else passo,
                    antes["desde_hist"] if antes and antes["desde_hist"] else desde_hist,
                    tentativas,
                    antes["primeira_em"] if antes else _iso(agora),
                    _iso(agora),
                    _iso(agora + timedelta(seconds=espera)),
                    erro,
                ),
            )
            db.execute(
                "INSERT INTO reserva_pedidos_eventos(gravacao,hist_id,bling_id,numero,origem,de,"
                "para,quando,efeito,perdida,caminho,operation_key,feito_em) "
                "VALUES (?,NULL,?,?,?,?,?,?,'segurado',NULL,?,NULL,?)",
                (
                    gravacao,
                    bling_id,
                    str(numero or bling_id),
                    passo,
                    _sit((linha or {}).get("de_id")),
                    _sit((linha or {}).get("para_id")),
                    (linha or {}).get("quando"),
                    dumps({"linha": desde_hist, "erro": erro, "tentativa": tentativas}),
                    _iso(agora),
                ),
            )
            db.commit()
        except BaseException:
            db.rollback()
            raise


def rodada(erp, reader, *, trava_tomada=False, agora=None, schema=None) -> dict:
    """Uma rodada do motor (item 4.4). Sem a trava da rodada (outra em curso): não faz nada.
    `trava_tomada`: quem chama (a correção) já a tem. A leitura que falha sobe (o laço espera e
    tenta de novo); nada é gravado antes dela.

    07/12/2026 (M-592, revisão 3): a rodada nunca chama o Bling. Ela deixa na fila os pedidos a
    confirmar (`reserva_pedidos_bling_fila`) e solta só pelo que já está guardado em
    `reserva_pedidos_bling` (o excluído do espelho, o 404 guardado e o sumido há 24 h sobre o qual
    o Bling já foi perguntado depois do sumiço). 07/12/2026 (M-592, revisão 4): o 404 guardado só
    vale se foi lido depois do último sinal de vida do pedido (`_sem_404_velho`). Quem lê a fila é
    o fio próprio da leitura do Bling (`ler_fila_no_bling`, service_loop.reserva_bling_loop)."""
    if trava_tomada:
        return _rodada(erp, reader, _agora(agora), schema)
    try:
        with trava_da_rodada(erp):
            return _rodada(erp, reader, _agora(agora), schema)
    except RodadaOcupadaError:
        return {"estado": "ocupada", "nota": "outra rodada em curso"}


def _rodada(erp, reader, agora, schema) -> dict:
    resumo = {"em": _iso(agora)}
    with erp.connection() as db:
        m = meta(db)
    # D10 pausava o motor aqui quando havia loja trocada para o ERP, porque a venda da loja
    # reservava sozinha (order.import) e contaria em dobro. Desde 07/12/2026 (pedido_estoque.py) o
    # pedido próprio não mexe no saldo com o motor fora de "desligada": pausar deixava a reserva
    # sem dono no dia da troca (o motor parado e o pedido sem reservar). O motor segue; a correção
    # (`motivos_para_nao_gravar`) continua recusando LIGAR o motor com loja já trocada, porque aí
    # os pedidos próprios nascidos com ele desligado já reservaram sozinhos.
    resumo["estado"] = m["estado"]
    if m["estado"] != "ligada":
        if m["estado"] == "pausada":
            feito = relatorio_se_hora(erp, agora)
            if feito:
                resumo["relatorio"] = feito
        return resumo
    g = m["gravacao"]
    cursor = int(m["cursor"] or 0)
    with erp.connection() as db:
        vivas = [
            r[0] for r in db.execute("SELECT bling_id FROM reserva_pedidos WHERE estado='viva'")
        ]
        vencidos = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM reserva_pedidos_pendentes WHERE gravacao=? AND proxima_em<=? "
                "ORDER BY proxima_em,bling_id",
                (g, _iso(agora)),
            )
        ]
        abertas = [
            r[0]
            for r in db.execute(
                "SELECT bling_id FROM reserva_pedidos_divergencias WHERE gravacao=? "
                "AND aplicada_em IS NULL AND davinci<>?",
                (g, SUMIDO),
            )
        ]
        pendentes = {
            r[0]
            for r in db.execute(
                "SELECT bling_id FROM reserva_pedidos_pendentes WHERE gravacao=?", (g,)
            )
        }
        # 14/12/2026: os pedidos que a loja ainda não tinha recebido e os que ela já recebeu (ou
        # que a planilha parou de dar como não pagos): estes são refeitos pelo histórico inteiro.
        nao_pagos = {
            r["bling_id"]: dict(r) for r in db.execute("SELECT * FROM reserva_pedidos_nao_pagos")
        }
        pagos = {
            bid
            for bid, x in nao_pagos.items()
            if nao_pago_na_loja(db, x["numero_loja"], agora) is None
        }
    desde = max(cursor - SOBREPOSICAO, 0)
    replay = {p["bling_id"] for p in vencidos} | set(abertas) | pagos
    leitura = _leitura(reader(sql_rodada(schema or _schema(), desde, vivas, replay)))
    resumo.update(
        gravacao=g,
        lidas=len(leitura["historico"]),
        maior_id=int(leitura["maior_id"] or 0),
        comandos=0,
        segurados=0,
        refeitos=0,
        linhas=0,
        seguradas_puladas=0,
        ja_feitas=0,
        novos=0,
        itens=0,
        divergencias=0,
        acertos=0,
        soltos=0,
        listas={"sumidos": [], "excluidos": [], "soltos": []},
    )
    r = _Rodada(erp, g, agora, leitura, resumo, m.get("carga_m543_em"))
    # O quadro desta leitura, curto, para o relatório do dia (regra g, D19; D34).
    resumo["quadro"] = {
        "linhas": len(r.quadro),
        "retornar": sum(1 for x in r.quadro.values() if x.retornar),
        "lancar": sum(1 for x in r.quadro.values() if x.lancar),
        "lancar_em": sorted(
            {para for (_de, para), x in r.quadro.items() if x.lancar}, key=_ordem_sit
        ),
    }
    if sem_lancar(r.quadro):
        resumo["avisos"] = [QUADRO_SEM_LANCAR]
    liberados = r.pagamento(nao_pagos, pagos, set(vivas))
    vencidos = [p for p in vencidos if p["bling_id"] not in r.nao_pagos]
    r.segurados |= pendentes - {p["bling_id"] for p in vencidos}
    r.refazer(vencidos + [p for p in liberados if p["bling_id"] not in pendentes])
    with erp.connection() as db:
        r.segurados |= {
            row[0]
            for row in db.execute(
                "SELECT bling_id FROM reserva_pedidos_pendentes WHERE gravacao=?", (g,)
            )
        }
        no_livro = {row[0] for row in db.execute("SELECT bling_id FROM reserva_pedidos")}
        r.ja_feitas = {
            row[0]
            for row in db.execute(
                "SELECT hist_id FROM reserva_pedidos_eventos WHERE gravacao=? AND hist_id>?",
                (g, desde),
            )
        }
    r.historico_()
    r.novos(no_livro)
    r.itens()
    r.conferencia()
    resumo["efeitos"] = dict(r.efeitos)
    with erp.connection() as db:
        resumo["listas"] = listas_do_livro(db, g, resumo["listas"], vivas_ok(r.quadro))
    lidos = [int(x["id"]) for x in leitura["historico"]]
    novo_cursor = max(lidos) if len(lidos) >= LIMITE_LEITURA else int(leitura["maior_id"] or 0)
    novo_cursor = max(novo_cursor, cursor)
    resumo["cursor"] = novo_cursor
    resumo["nomes"] = {k: v for k, v in r.nomes.items() if k not in NOMES or NOMES[k] != v}
    with erp.connection() as db:
        # Nunca regrava o estado: um desfazer ou um pausar no meio da rodada continua valendo.
        db.execute(
            "UPDATE reserva_pedidos_meta SET cursor=?,ultima_rodada_em=?,ultima_rodada=? "
            "WHERE id=1 AND estado='ligada' AND gravacao=?",
            (novo_cursor, _iso(agora), dumps(resumo), g),
        )
    feito = relatorio_se_hora(erp, agora)
    if feito:
        resumo["relatorio"] = feito
    return resumo


def listas_do_livro(db, gravacao, listas=None, vivas=None) -> dict:
    """As listas da rodada (sem gravar reserva): viva fora de `vivas` (regra g da M-544:
    `vivas_ok(quadro)`; sem quadro, Em aberto, Em digitação e Verificar Cancelamento); sumidos e
    excluídos com viva; divergências abertas; pendentes; alertas; livro × saldo. Cada lista com no
    máximo LISTA_MAXIMA pedidos."""
    listas = dict(listas or {})
    vivas = frozenset(vivas) if vivas is not None else VIVAS_FIXAS
    fora = [
        {
            "bling_id": r["bling_id"],
            "numero": r["numero"],
            "situacao": r["situacao"],
            "troca": r["ultima_troca"],
            "quando": r["ultima_troca_em"],
        }
        for r in db.execute(
            "SELECT bling_id,numero,situacao,ultima_troca,ultima_troca_em FROM reserva_pedidos "
            "WHERE estado='viva' ORDER BY bling_id"
        )
        if _sit(r["situacao"]) not in vivas
    ]
    listas["vivas_fora"] = fora[:LISTA_MAXIMA]
    listas["vivas_fora_total"] = len(fora)
    listas["alertas"] = [
        {"bling_id": r[0], "numero": r[1], "alerta": r[2]}
        for r in db.execute(
            "SELECT bling_id,numero,alerta FROM reserva_pedidos WHERE alerta IS NOT NULL "
            "AND estado='viva' ORDER BY bling_id LIMIT ?",
            (LISTA_MAXIMA,),
        )
    ]
    listas["divergencias"] = db.execute(
        "SELECT count(*) FROM reserva_pedidos_divergencias WHERE gravacao=? "
        "AND aplicada_em IS NULL AND davinci<>?",
        (gravacao, SUMIDO),
    ).fetchone()[0]
    listas["pendentes"] = db.execute(
        "SELECT count(*) FROM reserva_pedidos_pendentes WHERE gravacao=?", (gravacao,)
    ).fetchone()[0]
    listas["sumidos"] = sorted(set(listas.get("sumidos") or []))[:LISTA_MAXIMA]
    listas["excluidos"] = sorted(set(listas.get("excluidos") or []))[:LISTA_MAXIMA]
    listas["soltos"] = list(listas.get("soltos") or [])[:LISTA_MAXIMA]
    diferencas = invariante(db)
    listas["livro_x_saldo"] = diferencas[:LISTA_MAXIMA]
    return listas


# --------------------------------------------------------------- o relatório (item 6)


def _simples_saldos(db) -> dict[str, tuple[Decimal, Decimal]]:
    """{peça: (físico, reservado)} de TODOS os Simples (0 sem linha): no depósito geral e, com a
    base sem o armazém no código, em cada armazém do produto (a peça como o livro a guarda)."""
    out, com_armazem = {}, set()
    if armazem.nova(db):
        for sku, depot in db.execute(
            f"SELECT a.sku,a.depot FROM {armazem.TABELA} a JOIN products p ON p.sku=a.sku"  # noqa: S608
            " WHERE p.kind='simple'"
        ):
            out[armazem.chave(sku, depot)] = (Decimal(0), Decimal(0))
            com_armazem.add(sku)
    for sku, depot, fisico, reservado in db.execute(
        "SELECT p.sku,b.depot,b.physical,b.reserved FROM products p LEFT JOIN balances b "
        "ON b.sku=p.sku AND (b.depot=? OR substr(b.depot,1,1)='.') WHERE p.kind='simple'",
        (DEPOT,),
    ):
        if depot is not None:
            out[armazem.chave(sku, depot)] = (Decimal(fisico or 0), Decimal(reservado or 0))
        elif sku not in com_armazem:
            out[sku] = (Decimal(0), Decimal(0))
    return dict(sorted(out.items()))


def resumo_reserva(db, *, antes, depois, pedidos, nomes=None, vivas=None) -> dict:
    """As seções comuns ao relatório do dia e à simulação da correção (itens 1–4, 6–9 da 5.2).

    `antes`/`depois`: {código Simples: Reservado (Decimal)}; `pedidos`: os pedidos vivos, cada um
    {bling_id, numero, situacao, itens (como o livro guarda), troca, quando}; `vivas`: onde a
    reserva viva não vai para a lista (regra g: `vivas_ok(quadro)`; padrão: 6, 21 e 83962)."""
    nomes = nomes or NOMES
    vivas = frozenset(vivas) if vivas is not None else VIVAS_FIXAS
    saldos = _simples_saldos(db)
    codigos = sorted(set(antes) | set(depois))
    mudaram = []
    for c in codigos:
        a, d = Decimal(antes.get(c, 0)), Decimal(depois.get(c, 0))
        if a != d:
            mudaram.append(
                {"codigo": c, "antes": _qtd(a), "depois": _qtd(d), "diferenca": _qtd(d - a)}
            )
    mudaram.sort(key=lambda x: (-abs(Decimal(x["diferenca"])), x["codigo"]))
    por_situacao = {}
    nao_encontrados, ignorados, fora = {}, [], []
    unidades_pecas = Decimal(0)
    for p in pedidos:
        sit = _sit(p.get("situacao"))
        unidades = sum(
            (
                Decimal(i["quantidade"])
                for i in p.get("itens") or []
                if _quantidade(i.get("quantidade"))
            ),
            Decimal(0),
        )
        grupo = por_situacao.setdefault(
            sit or "", {"nome": nome_da_situacao(sit, nomes), "pedidos": 0, "unidades": "0"}
        )
        grupo["pedidos"] += 1
        grupo["unidades"] = _qtd(Decimal(grupo["unidades"]) + unidades)
        unidades_pecas += sum(somar(p.get("itens")).values(), Decimal(0))
        for item in p.get("itens") or []:
            res = item.get("resultado")
            if res == "nao_encontrado":
                n = nao_encontrados.setdefault(
                    item["codigo"],
                    {
                        "codigo": item["codigo"],
                        "pedidos": [],
                        "unidades": "0",
                        "dica": item.get("dica"),
                    },
                )
                n["pedidos"].append(str(p.get("numero")))
                q = _quantidade(item.get("quantidade")) or Decimal(0)
                n["unidades"] = _qtd(Decimal(n["unidades"]) + q)
            elif res and res != "pecas":
                ignorados.append(
                    {
                        "pedido": str(p.get("numero")),
                        "codigo": item.get("codigo"),
                        "quantidade": item.get("quantidade"),
                        "resultado": res,
                        "detalhe": item.get("erro")
                        or ", ".join(item.get("pendentes") or [])
                        or None,
                    }
                )
        if sit not in vivas:
            fora.append(
                {
                    "pedido": str(p.get("numero")),
                    "situacao": sit,
                    "nome": nome_da_situacao(sit, nomes),
                    "troca": p.get("troca"),
                    "quando": p.get("quando"),
                }
            )
    negativo = []
    for c, (fisico, _reservado) in saldos.items():
        d = Decimal(depois.get(c, 0))
        if fisico - d < 0:
            negativo.append(
                {
                    "codigo": c,
                    "estoque": _qtd(fisico),
                    "reservado": _qtd(d),
                    "disponivel": _qtd(fisico - d),
                }
            )
    return {
        "reservado": {
            "antes": _qtd(sum((Decimal(v) for v in antes.values()), Decimal(0))),
            "depois": _qtd(sum((Decimal(v) for v in depois.values()), Decimal(0))),
            "pedidos": len(pedidos),
            "unidades": _qtd(unidades_pecas),
        },
        "mudaram_total": len(mudaram),
        "mudaram": mudaram,
        "maiores": mudaram[:MAIORES],
        "por_situacao": por_situacao,
        "nao_encontrados": sorted(nao_encontrados.values(), key=lambda x: x["codigo"]),
        "ignorados": ignorados,
        "disponivel_negativo": negativo,
        "vivas_fora": fora,
    }


def _hoje(agora) -> str:
    return agora.astimezone(UTC).date().isoformat()


def relatorio_se_hora(erp, agora=None) -> dict | None:
    """Na primeira rodada depois de 10:50 UTC, uma vez por dia, com a chave ligada ou pausada."""
    agora = _agora(agora)
    if (agora.hour, agora.minute) < HORA_DO_RELATORIO:
        return None
    with erp.connection() as db:
        m = meta(db)
    if m["estado"] == "desligada" or m.get("relatorio_dia") == _hoje(agora):
        return None
    try:
        dados = relatorio_do_dia(erp, _hoje(agora), agora=agora)
    except Exception as erro:  # noqa: BLE001 - o motor segue; tenta de novo na rodada seguinte
        log.warning("relatório da reserva não feito: %s", type(erro).__name__)
        return {"estado": "falhou", "erro": type(erro).__name__}
    return {"dia": dados["dia"], "texto": dados["texto"]} if dados else None


def relatorio_do_dia(erp, dia, *, agora=None, pasta=None) -> dict | None:
    """O relatório do dia (item 6), montado no ERP: grava `reserva_pedidos_relatorios` e
    `{pasta}/reserva-pedidos-{dia}.json` (pasta = a do banco). O DaVinci o lê às 08:15 e avisa os
    administradores. None com a chave desligada."""
    agora = _agora(agora)
    with erp.connection() as db:
        db.execute("BEGIN")
        m = meta(db)
        if m["estado"] == "desligada":
            db.rollback()
            return None
        g = m["gravacao"]
        saldos = _simples_saldos(db)
        depois = {c: r for c, (_f, r) in saldos.items() if r != 0}
        anterior = db.execute(
            "SELECT dia,feito_em,dados FROM reserva_pedidos_relatorios WHERE dia<? "
            "ORDER BY dia DESC LIMIT 1",
            (dia,),
        ).fetchone()
        # As trocas "do dia": desde o relatório anterior (no 1º, as últimas 24 h).
        desde_eventos = anterior["feito_em"] if anterior else _iso(agora - timedelta(days=1))
        if anterior:
            base = json.loads(anterior["dados"]).get("foto") or {}
            antes = {c: Decimal(v) for c, v in base.items()}
            antes_de = anterior["dia"]
        else:
            copia = db.execute(
                "SELECT antes FROM reserva_pedidos_copia_m540 WHERE gravacao=?", (g,)
            ).fetchone()
            base = json.loads(copia["antes"]) if copia else {}
            antes = {c: Decimal(v[1]) for c, v in base.items() if Decimal(v[1]) != 0}
            antes_de = "antes da correção"
        ultima = m.get("ultima_rodada") or {}
        nomes = _nomes(ultima.get("nomes"))
        # Regra g da M-544 (D19): o quadro da última rodada (os destinos com Lançar reserva).
        quadro = ultima.get("quadro")
        vivas = VIVAS_FIXAS | set((quadro or {}).get("lancar_em") or [])
        pedidos = [
            {
                "bling_id": r["bling_id"],
                "numero": r["numero"],
                "situacao": r["situacao"],
                "itens": json.loads(r["itens"] or "[]"),
                "troca": r["ultima_troca"],
                "quando": r["ultima_troca_em"],
            }
            for r in db.execute(
                "SELECT * FROM reserva_pedidos WHERE estado='viva' ORDER BY bling_id"
            )
        ]
        dados = resumo_reserva(
            db, antes=antes, depois=depois, pedidos=pedidos, nomes=nomes, vivas=vivas
        )

        def eventos(condicao):
            return [
                dict(r)
                for r in db.execute(
                    "SELECT bling_id,numero,origem,de,para,quando,efeito,fonte,caixinhas,perdida,"
                    "caminho,feito_em "
                    f"FROM reserva_pedidos_eventos WHERE gravacao=? AND feito_em>=? AND {condicao} "
                    "ORDER BY id LIMIT ?",
                    (g, desde_eventos, LISTA_MAXIMA),
                )
            ]

        listas = listas_do_livro(db, g, ultima.get("listas"), vivas)
        # M-592: as reservas soltas porque o pedido não existe mais, com o porquê do livro.
        soltos = [
            dict(r)
            for r in db.execute(
                "SELECT e.bling_id,e.numero,e.feito_em,r.saiu_troca AS porque "
                "FROM reserva_pedidos_eventos e LEFT JOIN reserva_pedidos r "
                "ON r.bling_id=e.bling_id WHERE e.gravacao=? AND e.feito_em>=? AND e.fonte=? "
                "AND e.efeito='sai' ORDER BY e.id LIMIT ?",
                (g, desde_eventos, FONTE_AUSENTE, LISTA_MAXIMA),
            )
        ]
        esperando = [
            dict(r)
            for r in db.execute(
                "SELECT bling_id,numero,passo,tentativas,primeira_em,ultima_em,proxima_em,"
                "ultimo_erro FROM reserva_pedidos_pendentes WHERE gravacao=? AND tentativas>=? "
                "ORDER BY primeira_em",
                (g, TENTATIVAS_NO_RELATORIO),
            )
        ]
        from app.erp_local import estoque_proprio

        dados.update(
            dia=dia,
            feito_em=_iso(agora),
            chave=m["estado"],
            gravacao=g,
            antes_de=antes_de,
            pausada_desde=m.get("mudou_em") if m["estado"] == "pausada" else None,
            trocas_alerta=eventos("efeito='alerta'"),
            # Regra d resolvida pelo menor caminho único (informativo, com o caminho).
            trocas_caminho=eventos("(fonte='caminho' OR perdida LIKE '%\"fonte\":\"caminho\"%')"),
            perdidas=eventos("perdida IS NOT NULL"),
            acertos=eventos(f"origem='conferencia' AND coalesce(fonte,'')<>'{FONTE_AUSENTE}'"),
            excluidos=listas.get("excluidos") or [],
            sumidos=listas.get("sumidos") or [],
            soltos=soltos,
            esperando_refazer=esperando,
            livro_x_saldo=listas.get("livro_x_saldo") or [],
            motor={
                "estado": m["estado"],
                "ultima_rodada_em": m.get("ultima_rodada_em"),
                "cursor": m.get("cursor"),
                "maior_id": ultima.get("maior_id"),
                "pendentes": listas.get("pendentes"),
                "divergencias": listas.get("divergencias"),
            },
            espelho=ESPELHO_SO_ESTOQUE if not estoque_proprio.cut() else None,
            vivas_permitidas=sorted(vivas, key=_ordem_sit),
            quadro=quadro,
            quadro_sem_lancar=bool(quadro) and not quadro.get("lancar"),
            foto={c: _qtd(v) for c, v in depois.items()},
        )
        db.rollback()
    dados["texto"] = texto_do_relatorio(dados)
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT OR REPLACE INTO reserva_pedidos_relatorios VALUES (?,?,?)",
            (dia, _iso(agora), dumps(dados)),
        )
        db.execute("UPDATE reserva_pedidos_meta SET relatorio_dia=? WHERE id=1", (dia,))
        db.commit()
    arquivo = Path(pasta or erp.database.parent) / f"reserva-pedidos-{dia}.json"
    try:
        arquivo.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as erro:
        log.warning("relatório da reserva sem arquivo: %s", type(erro).__name__)
    return dados


def texto_do_relatorio(dados) -> str:
    """'Reserva pelos pedidos (ERP) 07/12: Reservado 855 → 861, 12 produtos mudaram, 3 com
    Disponível negativo, 2 códigos não encontrados'."""
    dia = dados.get("dia") or ""
    curto = f"{dia[8:10]}/{dia[5:7]}" if len(dia) == 10 else dia
    r = dados.get("reservado") or {}
    partes = [
        f"Reservado {r.get('antes', '0')} → {r.get('depois', '0')}",
        f"{dados.get('mudaram_total', 0)} produtos mudaram",
        f"{len(dados.get('disponivel_negativo') or [])} com Disponível negativo",
        f"{len(dados.get('nao_encontrados') or [])} códigos não encontrados",
    ]
    if dados.get("vivas_fora"):
        partes.append(f"{len(dados['vivas_fora'])} pedidos com reserva fora de Em aberto")
    if dados.get("esperando_refazer"):
        partes.append(f"{len(dados['esperando_refazer'])} pedidos esperando refazer")
    if dados.get("livro_x_saldo"):
        partes.append(f"{len(dados['livro_x_saldo'])} produtos com o Reservado fora do livro")
    if dados.get("trocas_alerta"):
        partes.append(f"{len(dados['trocas_alerta'])} trocas fora do quadro")
    if dados.get("soltos"):
        partes.append(f"{len(dados['soltos'])} reservas soltas de pedidos que não existem mais")
    if dados.get("quadro_sem_lancar"):
        partes.append(QUADRO_SEM_LANCAR)
    if dados.get("chave") == "pausada":
        partes.append(f"motor pausado desde {dados.get('pausada_desde') or '?'}")
    return f"Reserva pelos pedidos (ERP) {curto}: " + ", ".join(partes)


def relatorio_guardado(db, dia) -> tuple[str, dict | None]:
    """(estado da chave, relatório do dia ou None), para a rota GET do relatório."""
    m = meta(db)
    try:
        row = db.execute(
            "SELECT dados FROM reserva_pedidos_relatorios WHERE dia=?", (str(dia),)
        ).fetchone()
    except sqlite3.OperationalError:
        row = None
    return m["estado"], (json.loads(row[0]) if row else None)


# --------------------------------------------------------------- a correção (item 5)


def nova_gravacao(agora=None) -> str:
    """O id de uma gravação da correção: 20261207T113000-ab12cd."""
    return _agora(agora).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:6]


def motivos_para_nao_gravar(db) -> list[str]:
    """Por que a correção não grava agora (vazio = pode). A ponte cortada (estoque_proprio.cut) é
    conferida aqui também."""
    from app.erp_local import bling_mirror, estoque_proprio

    out = []
    m = meta(db)
    if m["estado"] != "desligada":
        out.append(f"a reserva pelos pedidos já está {m['estado']}")
    for row in db.execute(
        "SELECT gravacao,estado FROM reserva_pedidos_copia_m540 WHERE estado<>'desfeita'"
    ):
        if row["estado"] == "gravando":
            out.append(
                f"a gravação {row['gravacao']} ficou pela metade: rode --desfazer --gravar e "
                "grave de novo"
            )
        else:
            out.append(f"a gravação {row['gravacao']} já está gravada")
    if db.execute("SELECT 1 FROM reserva_pedidos WHERE estado<>'desfeita' LIMIT 1").fetchone():
        out.append("o livro tem pedidos de outra gravação")
    if bling_mirror.switched(db):
        out.append("há loja trocada para o ERP (a venda da loja já reserva no ERP)")
    if not estoque_proprio.cut():
        out.append("a ponte do Estoque com o Bling está ligada (ERP_ESTOQUE_PONTE)")
    return out


def motivos_da_leitura(leitura, marco, *, colunas=True) -> list[str]:
    """Por que o `--gravar` para pela leitura do DaVinci (5.3, M-544), vazio = pode: o quadro sem as
    colunas da M-543 (0585), nenhuma linha com Lançar reserva (carga da M-543 não gravada ou
    desfeita, D34), sem o marco da carga (D30) ou com ele depois da leitura."""
    out = []
    if not colunas:
        return ["o quadro não tem Retornar/Lançar reserva: publique a M-543 antes"]
    if isinstance(leitura, str):
        leitura = json.loads(leitura)
    quadro = quadro_de((leitura or {}).get("quadro"))
    if sem_lancar(quadro):
        out.append("nenhuma linha do quadro tem Lançar reserva: grave a carga da M-543 antes")
    desde, agora = _instante(marco), _instante((leitura or {}).get("agora"))
    if desde is None:
        out.append(
            "falta o marco da carga da M-543 (a cópia dela ou --carga-m543-em AAAA-MM-DDTHH:MM:SSZ)"
        )
    elif agora is not None and desde > agora:
        out.append("o marco da carga da M-543 é depois desta leitura do DaVinci")
    return out


def livro_desejado(db, leitura, *, marco=None) -> dict:
    """A correção calculada (item 5.2): para cada pedido da leitura de `sql_correcao`, o
    `replay_pedido` (com a cópia das caixinhas de cada linha a partir do `marco` da carga da M-543;
    sem marco, todas pela regra derivada, com aviso) e, se viva, as peças pelos itens de agora e
    pela estrutura de agora. O alvo é a soma das peças vivas por Simples (TODOS os Simples; kit e
    serviço ficam fora).

    Devolve {calculo (com carga_m543_em), nomes, quadro, vivas_ok, pedidos: {bling_id: {...}},
    vivos: [...], antes: {sku: (físico, reservado)}, alvo: {sku: Decimal}, fora_dos_simples,
    historico, caixinhas (item 15), regra_d (item 10), regra_antiga (item 16), avisos}."""
    if isinstance(leitura, str):
        leitura = json.loads(leitura)
    quadro = quadro_de(leitura.get("quadro"))
    antigo = quadro_antigo_de(leitura.get("quadro"))
    tem_antigo = any("ee" in x or "le" in x for x in leitura.get("quadro") or [])
    nomes = _nomes(leitura.get("nomes"))
    inicio = leitura.get("inicio_historico")
    historico = list(leitura.get("historico") or [])
    por_pedido = defaultdict(list)
    for linha in historico:
        por_pedido[int(linha["bling_id"])].append(linha)
    grafo = _Grafo(db)
    pedidos, vivos, mudam, alertas, caminhos = {}, [], [], [], []
    por_fonte, janela, difere = Counter(), [], []
    for p in leitura.get("pedidos") or []:
        bid = int(p["bling_id"])
        linhas = por_pedido.get(bid, [])
        r = replay_pedido(p, linhas, quadro, inicio, marco, nomes)
        numero = str(p.get("numero") or bid)
        for x in r["linhas"]:
            por_fonte[x["fonte"]] += 1
            if x["janela"]:
                janela.append(
                    {"hist_id": x["id"], "pedido": numero, "de": x["de"], "para": x["para"]}
                )
            atual = quadro.get((x["de"], x["para"]))
            if x["fonte"] == "copia" and atual is not None:
                gravada = (x["caixinhas"]["retornar"], x["caixinhas"]["lancar"])
                if gravada != (atual.retornar, atual.lancar):
                    difere.append(
                        {
                            "hist_id": x["id"],
                            "pedido": numero,
                            "par": _seta(x["de"], x["para"], nomes),
                            "copia": x["caixinhas"],
                            "quadro": atual.json(),
                        }
                    )
        alertas += [{**a, "pedido": numero} for a in r["alertas"]]
        caminhos += [{**c, "pedido": numero} for c in r["caminhos"]]
        entrada = {
            "bling_id": bid,
            "numero": numero,
            "davinci": _sit(p.get("situacao")),
            "situacao": r["situacao"],
            "criado_em": p.get("criado_em"),
            "com_historico": bool(linhas),
            "antes_do_historico": r["antes_do_historico"],
            "partida": r["partida"],
            "viva": r["viva"],
            "troca": r["troca"],
            "troca_hist": r["troca_hist"],
            "quando": r["troca_em"],
            "ultima_troca": r["ultima_troca"],
            "ultima_em": r["ultima_em"],
            "linhas": r["linhas"],
            "alertas": r["alertas"],
            "perdidas": r["perdidas"],
            "itens": pecas_do_pedido(db, p.get("itens") or [], grafo) if r["viva"] else None,
        }
        if tem_antigo:
            entrada["viva_antiga"] = replay_antigo(p, linhas, antigo, inicio)
            if entrada["viva_antiga"] != r["viva"]:
                mudam.append(
                    {
                        "bling_id": bid,
                        "pedido": numero,
                        "situacao": r["situacao"],
                        "antiga": "viva" if entrada["viva_antiga"] else "sem reserva",
                        "nova": "viva" if r["viva"] else "sem reserva",
                    }
                )
        pedidos[bid] = entrada
        if r["viva"]:
            vivos.append(entrada)
    saldos = _simples_saldos(db)
    pecas = defaultdict(Decimal)
    for p in vivos:
        for sku, q in somar(p["itens"]).items():
            pecas[sku] += q
    desde = _instante(marco)
    depois_do_marco = sorted(
        (
            x
            for p in pedidos.values()
            for x in p["linhas"]
            if desde is not None and (_instante(x["quando"]) or _MINIMO) >= desde
        ),
        key=lambda x: (_instante(x["quando"]) or _MINIMO, x["id"]),
    )[:10]
    avisos = []
    if desde is None:
        avisos.append(
            "sem o marco da carga da M-543: todas as cópias das caixinhas foram tratadas como "
            "antigas (regra derivada)"
        )
    if sem_lancar(quadro):
        avisos.append(QUADRO_SEM_LANCAR)
    return {
        "calculo": {
            "agora": leitura.get("agora"),
            "maior_id": int(leitura.get("maior_id") or 0),
            "inicio_historico": inicio,
            "carga_m543_em": desde.isoformat() if desde else None,
            "pedidos": len(pedidos),
            "vivos": len(vivos),
            "linhas": len(historico),
        },
        "nomes": nomes,
        "quadro": quadro,
        "vivas_ok": vivas_ok(quadro),
        "pedidos": pedidos,
        "vivos": vivos,
        "antes": saldos,
        "alvo": {sku: pecas.get(sku, Decimal(0)) for sku in saldos},
        "fora_dos_simples": {sku: q for sku, q in pecas.items() if sku not in saldos},
        "historico": historico,
        "caixinhas": {
            "marco": desde.isoformat() if desde else None,
            "por_fonte": dict(por_fonte),
            "janela": janela,
            "difere_do_quadro": difere,
            "primeiras_depois_do_marco": [
                {
                    "hist_id": x["id"],
                    "de": x["de"],
                    "para": x["para"],
                    "quando": x["quando"],
                    "fonte": x["fonte"],
                    "caixinhas": x["caixinhas"],
                }
                for x in depois_do_marco
            ],
        },
        "regra_d": {"alertas": alertas, "caminhos": caminhos},
        "regra_antiga": {"comparou": tem_antigo, "mudam": mudam},
        "avisos": avisos,
    }


def gravar_livro(erp, gravacao, desejado, quem) -> dict:
    """Transação A (item 5.3.2): a cópia ('gravando', com antes e alvo), o livro (uma linha viva por
    pedido, com as peças de cada item) e um evento 'correcao' por linha do histórico lido (o motor
    não as aplica de novo). Chamar com a trava da rodada tomada."""
    from app.erp_local.bling_mirror import stock_lock

    agora = erp.now()
    chave = f"m540:{gravacao}:livro"
    with stock_lock(erp), erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            motivos = motivos_para_nao_gravar(db)
            if motivos:
                raise ERPError("reserva_parei", "Parei: " + "; ".join(motivos) + ".", 409)
            saldos = _simples_saldos(db)
            calculo = desejado["calculo"]
            db.execute(
                "INSERT INTO reserva_pedidos_copia_m540(gravacao,feito_em,quem,estado,calculo,"
                "antes,alvo) VALUES (?,?,?,'gravando',?,?,?)",
                (
                    gravacao,
                    agora,
                    quem,
                    dumps(calculo),
                    dumps({c: [_qtd(f), _qtd(r)] for c, (f, r) in saldos.items()}),
                    dumps({c: _qtd(q) for c, q in desejado["alvo"].items()}),
                ),
            )
            db.execute("DELETE FROM reserva_pedidos_pecas")
            db.execute("DELETE FROM reserva_pedidos")
            db.execute("DELETE FROM reserva_pedidos_pendentes")
            db.execute("DELETE FROM reserva_pedidos_divergencias")
            for p in desejado["vivos"]:
                linha = {
                    "bling_id": p["bling_id"],
                    "numero": p["numero"],
                    "estado": "viva",
                    "versao": 1,
                    "situacao": p["situacao"],
                    "itens": p["itens"],
                    "nasceu_em": agora,
                    "nasceu_origem": "correcao",
                    "nasceu_troca": p["troca"],
                    "nasceu_hist": p["troca_hist"],
                    "ultima_troca": p["ultima_troca"],
                    "ultima_troca_em": p["ultima_em"],
                    "ultima_hist": p["linhas"][-1]["id"] if p["linhas"] else None,
                    "ultimo_efeito": "nasce",
                    "alerta": ("fora do quadro: " + p["alertas"][-1]["texto"])
                    if p["alertas"]
                    else None,
                    "operation_key": chave,
                    "atualizado_em": agora,
                }
                _salvar_livro(db, linha)
                _repor_pecas(db, p["bling_id"], somar(p["itens"]))
            efeitos = {
                linha["id"]: linha for p in desejado["pedidos"].values() for linha in p["linhas"]
            }
            for h in desejado["historico"]:
                hid = int(h["id"])
                feito = efeitos.get(hid) or {}
                db.execute(
                    "INSERT INTO reserva_pedidos_eventos(gravacao,hist_id,bling_id,numero,origem,"
                    "de,para,quando,efeito,fonte,caixinhas,perdida,caminho,operation_key,"
                    "feito_em) VALUES (?,?,?,?,'correcao',?,?,?,?,?,?,?,?,?,?)",
                    (
                        gravacao,
                        hid,
                        int(h["bling_id"]),
                        h.get("numero"),
                        _de(h),
                        _para(h),
                        h.get("quando"),
                        feito.get("efeito") or "nada",
                        feito.get("fonte"),
                        dumps(feito["caixinhas"]) if feito.get("caixinhas") else None,
                        dumps(feito["perdida"]) if feito.get("perdida") else None,
                        dumps(feito["caminho"]) if feito.get("caminho") else None,
                        chave,
                        agora,
                    ),
                )
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return {
        "gravacao": gravacao,
        "pedidos": len(desejado["vivos"]),
        "eventos": len(desejado["historico"]),
    }


def codigos_da_gravacao(db) -> list[str]:
    """Os Simples que a gravação B toca: Reservado atual ≠ 0 ou peça viva no livro."""
    parados = {c for c, (_f, r) in _simples_saldos(db).items() if r != 0}
    vivos = {
        r[0]
        for r in db.execute(
            "SELECT DISTINCT p.sku FROM reserva_pedidos_pecas p JOIN reserva_pedidos r "
            "ON r.bling_id=p.bling_id WHERE r.estado='viva'"
        )
    }
    return sorted(parados | vivos)


def gravar_lotes(erp, gravacao, quem, *, lote=25, ao_lote=None) -> dict:
    """Transações B (item 5.3.3), em lotes de `lote` códigos, cada um com a trava do saldo: por
    código, "M-540: tira o Reservado parado (era X)" (se ≠ 0) e uma "Reserva pedido N" por pedido
    vivo nessa peça. Uma falha para tudo ("Parei no código X"); os lotes de antes ficam e a cópia
    continua 'gravando'. `ao_lote(feitos)` é chamado depois de cada lote (o roteiro imprime)."""
    from app.erp_local.bling_mirror import stock_lock

    with erp.connection() as db:
        codigos = codigos_da_gravacao(db)
    feitos, zerados, linhas = [], 0, 0
    for comeco in range(0, len(codigos), lote):
        parte = codigos[comeco : comeco + lote]
        atual_codigo = None
        try:
            with stock_lock(erp), erp.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    for sku in parte:
                        atual_codigo = sku
                        reservado = _reservado(erp, db, sku)
                        if reservado != 0:
                            erp.execute_in(
                                db,
                                f"m540:{gravacao}:zera:{sku}",
                                "stock.reserva.ajuste",
                                {
                                    "sku": sku,
                                    "alvo": "0",
                                    "motivo": MOTIVO_ZERA.format(era=_qtd(reservado)),
                                    "gravacao": gravacao,
                                },
                                quem,
                            )
                            zerados += 1
                        for row in db.execute(
                            "SELECT r.bling_id,r.numero,r.nasceu_troca,p.quantidade FROM "
                            "reserva_pedidos_pecas p JOIN reserva_pedidos r "
                            "ON r.bling_id=p.bling_id "
                            "WHERE p.sku=? AND r.estado='viva' ORDER BY r.numero,r.bling_id",
                            (sku,),
                        ).fetchall():
                            erp.execute_in(
                                db,
                                f"m540:{gravacao}:{sku}:{row['bling_id']}",
                                "stock.reserva.correcao",
                                {
                                    "sku": sku,
                                    "bling_id": row["bling_id"],
                                    "numero": row["numero"],
                                    "quantidade": row["quantidade"],
                                    "gravacao": gravacao,
                                    "nasceu_troca": row["nasceu_troca"],
                                },
                                quem,
                            )
                            linhas += 1
                    copia = db.execute(
                        "SELECT feitos FROM reserva_pedidos_copia_m540 WHERE gravacao=?",
                        (gravacao,),
                    ).fetchone()
                    ja = json.loads(copia["feitos"]) if copia else []
                    db.execute(
                        "UPDATE reserva_pedidos_copia_m540 SET feitos=? WHERE gravacao=?",
                        (dumps(ja + parte), gravacao),
                    )
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
        except ERPError as erro:
            raise ERPError(
                "reserva_parei", f"Parei no código {atual_codigo}: {erro.message}", 409
            ) from erro
        feitos.extend(parte)
        if ao_lote:
            ao_lote(list(feitos))
    return {"codigos": len(feitos), "zerados": zerados, "linhas": linhas}


def ligar_gravacao(erp, gravacao, calculo, quem) -> dict:
    """Transação C (item 5.3.4): liga a chave (cursor = maior id da leitura), marca a cópia
    'gravada' com o depois e confere a invariante; se não bate, nada é ligado ("Parei")."""
    from app.erp_local.bling_mirror import stock_lock

    agora = erp.now()
    with stock_lock(erp), erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            copia = db.execute(
                "SELECT estado FROM reserva_pedidos_copia_m540 WHERE gravacao=?", (gravacao,)
            ).fetchone()
            if not copia or copia["estado"] != "gravando":
                raise ERPError("reserva_parei", "Parei: a gravação não está pela metade.", 409)
            if not _instante(calculo.get("carga_m543_em")):
                raise ERPError("reserva_parei", "Parei: falta o marco da carga da M-543.", 409)
            db.execute(
                "UPDATE reserva_pedidos_meta SET estado='ligada',mudou_em=?,mudou_por=?,"
                "gravacao=?,calculo_em=?,inicio_historico=?,carga_m543_em=?,cursor=?,"
                "ultima_rodada=NULL,relatorio_dia=NULL WHERE id=1",
                (
                    agora,
                    quem,
                    gravacao,
                    calculo.get("agora"),
                    calculo.get("inicio_historico"),
                    calculo.get("carga_m543_em"),
                    int(calculo.get("maior_id") or 0),
                ),
            )
            depois = {c: _qtd(r) for c, (_f, r) in _simples_saldos(db).items()}
            db.execute(
                "UPDATE reserva_pedidos_copia_m540 SET estado='gravada',depois=? WHERE gravacao=?",
                (dumps(depois), gravacao),
            )
            diferencas = invariante(db)
            if diferencas:
                lista = ", ".join(
                    f"{d['codigo']} (livro {d['livro']}, Reservado {d['reservado']})"
                    for d in diferencas[:20]
                )
                raise ERPError(
                    "reserva_parei", f"Parei: o Reservado não bate com o livro: {lista}.", 409
                )
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return {"gravacao": gravacao, "estado": "ligada"}


def gravacao_atual(db) -> dict | None:
    """A cópia da gravação que não foi desfeita (a mais nova), ou None."""
    row = db.execute(
        "SELECT * FROM reserva_pedidos_copia_m540 WHERE estado<>'desfeita' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return dict(row) if row else None


def plano_desfazer(db, gravacao) -> list[dict]:
    """O que o desfazer faria, código a código (pelo código ATUAL: os movimentos seguem a troca de
    código): {codigo, atual, da_gravacao, volta, negativo, pula}. `pula` diz o código que o
    desfazer não toca, sem parar nos outros: 'nada' (a gravação somou 0 nele, seja a reserva que
    entrou e saiu, seja o parado tirado que se anula com as reservas lançadas: nada a voltar) e
    'nao_simples' (virou Composto ou serviço, ou não existe mais: a reserva não volta nele; o que
    a gravação lançou fica listado para conferir à mão). Sem `pula` (None), volta pelo
    stock.reserva.desfazer."""
    a, b = _prefixos(gravacao)
    codigos = sorted(
        {
            armazem.chave(r[0], r[1])
            for r in db.execute(
                "SELECT DISTINCT sku,depot FROM movements WHERE substr(operation_key,1,?)=? "
                "OR substr(operation_key,1,?)=?",
                (len(a), a, len(b), b),
            )
        }
    )
    out = []
    for sku in codigos:
        onde = armazem.onde(db, sku)
        row = db.execute("SELECT reserved FROM balances WHERE sku=? AND depot=?", onde).fetchone()
        atual = Decimal(row[0]) if row else Decimal(0)
        soma = soma_da_gravacao(db, gravacao, sku)
        tipo = db.execute("SELECT kind FROM products WHERE sku=?", (onde[0],)).fetchone()
        if soma == 0:
            pula = "nada"
        elif tipo and tipo[0] == "simple":
            pula = None
        else:
            pula = "nao_simples"
        volta = atual - soma if pula is None else atual
        out.append(
            {
                "codigo": sku,
                "atual": _qtd(atual),
                "da_gravacao": _qtd(soma),
                "volta": _qtd(max(volta, Decimal(0))),
                "negativo": volta < 0,
                "pula": pula,
            }
        )
    return out


def desfazer_gravacao(erp, quem, *, gravacao=None, gravar=False, lote=25) -> dict:
    """Item 5.4. Sem `gravar`: só o plano. Com `gravar`: (1) desliga a chave; (2) em lotes, cada
    código com movimento da gravação volta a atual − Σ dos movimentos dela (o que outros gravaram
    fica); os códigos com soma 0 e os que deixaram de ser Simples ficam de fora (`plano_desfazer`,
    `pula`; os 'nao_simples' vão em `nao_simples`, para conferir à mão); (3) livro 'desfeita',
    peças apagadas, cópia 'desfeita'. Chamar com a trava da rodada tomada."""
    from app.erp_local.bling_mirror import stock_lock

    with erp.connection() as db:
        if gravacao is None:
            atual = gravacao_atual(db)
            gravacao = atual["gravacao"] if atual else None
        if not gravacao:
            raise ERPError("reserva_parei", "Parei: não há gravação da M-540 para desfazer.", 409)
        copia = db.execute(
            "SELECT estado FROM reserva_pedidos_copia_m540 WHERE gravacao=?", (gravacao,)
        ).fetchone()
        if not copia:
            raise ERPError("reserva_parei", f"Parei: a gravação {gravacao} não existe.", 409)
        if copia["estado"] == "desfeita":
            raise ERPError("reserva_parei", f"Parei: a gravação {gravacao} já foi desfeita.", 409)
        plano = plano_desfazer(db, gravacao)
    if not gravar:
        return {"gravacao": gravacao, "estado": "simulado", "plano": plano}
    agora = erp.now()
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "UPDATE reserva_pedidos_meta SET estado='desligada',mudou_em=?,mudou_por=? WHERE id=1",
            (agora, quem),
        )
        db.commit()
    # Só os que voltam: o código em que a gravação somou 0 não muda, e o que deixou de ser Simples
    # não recebe reserva (o stock.reserva.desfazer recusaria e o desfazer pararia para sempre nele).
    codigos = [p["codigo"] for p in plano if p["pula"] is None]
    pulados = [
        {"codigo": p["codigo"], "da_gravacao": p["da_gravacao"]}
        for p in plano
        if p["pula"] == "nao_simples"
    ]
    voltaram, zerados = [], []
    for comeco in range(0, len(codigos), lote):
        parte = codigos[comeco : comeco + lote]
        atual_codigo = None
        try:
            with stock_lock(erp), erp.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    for sku in parte:
                        atual_codigo = sku
                        r = erp.execute_in(
                            db,
                            f"m540:{gravacao}:desfazer:{sku}",
                            "stock.reserva.desfazer",
                            {"sku": sku, "gravacao": gravacao},
                            quem,
                        )
                        voltaram.append({"codigo": sku, "antes": r["antes"], "volta": r["alvo"]})
                        if r.get("negativo"):
                            zerados.append(sku)
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
        except ERPError as erro:
            raise ERPError(
                "reserva_parei", f"Parei no código {atual_codigo}: {erro.message}", 409
            ) from erro
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute("UPDATE reserva_pedidos SET estado='desfeita'")
            db.execute("DELETE FROM reserva_pedidos_pecas")
            db.execute("DELETE FROM reserva_pedidos_pendentes WHERE gravacao=?", (gravacao,))
            db.execute("DELETE FROM reserva_pedidos_divergencias WHERE gravacao=?", (gravacao,))
            db.execute(
                "UPDATE reserva_pedidos_copia_m540 SET estado='desfeita',desfeito_em=?,"
                "desfeito_por=?,desfeito=? WHERE gravacao=?",
                (
                    erp.now(),
                    quem,
                    dumps({"voltaram": voltaram, "zerados": zerados, "nao_simples": pulados}),
                    gravacao,
                ),
            )
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return {
        "gravacao": gravacao,
        "estado": "desfeito",
        "voltaram": voltaram,
        "zerados": zerados,
        "nao_simples": pulados,
    }


def pausar(erp, quem) -> dict:
    """Só de 'ligada' para 'pausada' (D15): o motor para, o Reservado fica, o espelho segue só no
    Estoque. Chamar com a trava da rodada tomada."""
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            agora_ = estado(db)
            if agora_ != "ligada":
                raise ERPError(
                    "reserva_parei", f"Parei: só pausa com a reserva ligada (está {agora_}).", 409
                )
            db.execute(
                "UPDATE reserva_pedidos_meta SET estado='pausada',mudou_em=?,mudou_por=? "
                "WHERE id=1",
                (erp.now(), quem),
            )
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return {"estado": "pausada"}


def retomar(erp, quem) -> dict:
    """Só de 'pausada', com a cópia da gravação 'gravada' (D15); o motor recupera pelo cursor.
    Chamar com a trava da rodada tomada."""
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            m = meta(db)
            if m["estado"] != "pausada":
                raise ERPError(
                    "reserva_parei",
                    f"Parei: só retoma com a reserva pausada (está {m['estado']}).",
                    409,
                )
            copia = db.execute(
                "SELECT estado FROM reserva_pedidos_copia_m540 WHERE gravacao=?", (m["gravacao"],)
            ).fetchone()
            if not copia or copia["estado"] != "gravada":
                raise ERPError(
                    "reserva_parei", "Parei: a gravação da reserva não está gravada.", 409
                )
            db.execute(
                "UPDATE reserva_pedidos_meta SET estado='ligada',mudou_em=?,mudou_por=? WHERE id=1",
                (erp.now(), quem),
            )
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return {"estado": "ligada"}


def refazer_agora(erp, agora=None) -> int:
    """--refazer-agora: os pedidos segurados tentam de novo na rodada seguinte."""
    with erp.connection() as db:
        g = meta(db)["gravacao"]
        return db.execute(
            "UPDATE reserva_pedidos_pendentes SET proxima_em=? WHERE gravacao=?",
            (_iso(_agora(agora)), g),
        ).rowcount
