"""Auto-enfileirador de NF (sweep) — pedidos Shopee/TikTok/Temu/ML/Amazon "Em aberto".

Faz sozinho o que o botão "Enfileirar" do Painel Faturamento faz: a cada tick
varre os pedidos com situacao=6 ("Em aberto") de lojas com faturador
atribuído — Shopee/TikTok/Temu/Amazon contínuos; ML segue o HORÁRIO da tela Lojas
(correios contínuo, agência nos horários da loja, sábado uma vez só e domingo
nunca — ver `loja_emite_agora`) —, confere o ESTOQUE antes de tudo (saldo
virtual negativo = falta peça; kit com composição no cache conta SEMPRE pelos
componentes; a peça fica com os pedidos mais ANTIGOS — FIFO, ver
`routers/nf.py::_sem_estoque_fifo`) e:

  - restrição    → Shopee + produto Apple (pelo nome) + destino RJ não é
                   enviado: "restrição" nas Observações do pedido no Bling +
                   Aguardando Cancelamento + status 'restricao';
  - trava do ML  → pedido ML "Em aberto" pra UF da Restrição da loja que não
                   casa nenhuma Exceção vai pra Aguardando Cancelamento do
                   mesmo jeito, MESMO com o automático do ML desligado (a NF
                   do ML sai pelo robô do Eduardo, fora desta fila);
  - sem estoque  → só os pedidos MAIS NOVOS que estouram o saldo: "Sem
                   estoque — saldo negativo: <SKUs>" nas Observações +
                   Aguardando Cancelamento no Bling + status 'sem_estoque'
                   só se o Bling ACEITOU a 83955 (senão fica sem marca e a
                   próxima passada tenta de novo) — não emite NF/etiqueta de
                   peça que não existe. Bling recusou a 83955 5 vezes no
                   dia → status 'erro' (sai do sweep) + aviso Threema.
                   Negativo que cai num pedido FORA da passada (ex.: ML/Amazon)
                   não é movido: vira aviso Threema;
  - sem leitura  → pedido que leva produto que o Bling não respondeu (consulta
                   falhou) é ADIADO: nem 83955, nem fila, nem marca — uma
                   passada adiante confere de novo, sem teto: numa queda
                   longa do Bling ele segue candidato e entra sozinho quando
                   o Bling volta. Com 30 min sem leitura sai UM aviso
                   AGREGADO no Threema (no máximo 1 por hora) com quem está
                   esperando — nunca 83955, nunca 'erro';
  - na dúvida    → a conta com o saldo físico e a só com o virtual discordam
                   (o espelho ainda não tem todos os pedidos que reservam a
                   peça): ADIADO por até 65 min (relógio no Redis) — uma
                   volta da varredura de hora em hora, que traz o pedido cujo
                   webhook se perdeu; vencido, decide a regra do físico (com
                   kit sem composição, a do virtual) e fica o warning;
  - CEP da loja  → pedido ML/Shopee cujo CEP da entrega (o que a loja diz,
                   lido pelo shipment check) é diferente do CEP do Bling NÃO
                   entra na fila, sem marca nenhuma: aviso no sino (um por
                   pedido e par de CEPs) e, corrigido o endereço no Bling, a
                   passada seguinte enfileira sozinha (services/cep_loja;
                   chave NF_SEGURAR_CEP_LOJA). Conferido ANTES do corte das
                   vagas do tick: o segurado não toma a vaga dos novos;
  - DUIMP / NCM  → M-302: falta a DUIMP (peça Novo) ou o NCM no produto, com a
                   chave em "ativo" (NF_EXIGIR_DUIMP / NF_EXIGIR_NCM; nascem
                   "desligado" e aí nada é consultado): logo depois do CEP,
                   ANTES do corte das vagas e SEM marca nenhuma; volta sozinho
                   na passada depois do cadastro. O sino avisa todo pedido que
                   o Painel mostra bloqueado (services/nf_segurar_duimp_ncm);
  - adiados      → não ocupam as vagas do tick: o `_candidatos` pula por 5 min
                   quem foi adiado (marca no Redis) e os mais novos entram;
  - com estoque  → gera a planilha por faturador e cria os NfCommand de
                   `import_avulsa` (source='auto') — daí a cadeia normal segue
                   (import → emitir_nf_upseller → imprimir_etiqueta).

ESTOQUE DE VENDA (M-708, 10/12/2026; chave da M-705, a mesma da Prioridade e do
Flex): em Desligado, tudo acima letra por letra. Em Ligado, a conferência do
passo 1 é a do Estoque (`routers/nf.py::_conferir_pelo_estoque`: o Disponível do
Estoque, uma leitura por volta, depois da Prioridade; FIFO pelos pedidos em 6, 21
e 83962; kit pela estrutura do Estoque) — a 83955, as Observações, a marca e os
avisos de quem vai são os de sempre; quem espera (leitura incompleta, troca
recente, estrutura do kit) fica sem marca, com o motivo no painel, e o Bling não é
lido. Em Observar, a conferência de hoje segue e o que o Estoque faria só fica
anotado no motivo do painel. O pedido do Mercado Livre segue sem conferência (a
NF dele sai fora do DaVinci), mas a Prioridade troca o item dele.

MERGE do backlog: comandos `import_avulsa` pending (source='auto') que o
executor ainda não leaseou são FUNDIDOS com os candidatos novos do tick — o
faturador recebe UM xlsx com tudo em vez de N arquivos de 1 pedido ("se tiver
5 importa 5, se tiver 1 importa um"). FOR UPDATE SKIP LOCKED espelha o
/agent/lease: comando em lease é pulado aqui e vice-versa. Comando fundido é
DELETADO (nunca 'done' — done encadearia a etiqueta); bloco idêntico a um
pending existente reusa o comando antigo (anti-churn).

Tentativa automática ÚNICA por pedido: quem já tem QUALQUER
`nf_faturamento.status_faturamento` (processando/ok/erro/sem_estoque) nunca é
re-pego pelo sweep — falha exige re-enfileirar humano pelo painel. Isso também
serve de trava operacional: pra EXCLUIR um pedido do automático basta ter uma
linha em nf_faturamento com status preenchido antes de ligar a flag.

Serializado por advisory lock transacional (mesmo desenho do
marketplace_shipment_check): dois workers nunca varrem juntos. Gated pela
flag `nf_auto_enfileirar` (checada no wrapper do worker) — default DESLIGADO.
"""
from __future__ import annotations

import time
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import func, or_, select, text

from app.config import Settings, get_settings
from app.db import session_scope
from app.models import (
    BlingOrder,
    NfCommand,
    NfEtiquetaArquivo,
    NfFaturamento,
    NfImpressao,
    NfNota,
    Product,
    StoreInfo,
)
from app.redis_client import redis
from app.services import (
    cep_loja,
    nf_emissao_gerar,
    nf_segurar_duimp_ncm,
    pedido_armazem,
    threema,
    threema_envios,
)
from app.services.advisory_lock import SYNC_NAMESPACE
from app.services.equipes import equipes_do_cadastro, rotulo_da_loja
from app.services.pedido_texto import pedido_rotulo
from app.services.plataformas import plataformas_do_cadastro
from app.services.prioridade_estoque import aplicar_prioridade_estoque
from app.services.saldo_lojas_erp import LIGADO, OBSERVAR
from app.services.sku_tags import classify_sku_tag, z_do_centro
from app.services.threema_catalogo import K

logger = structlog.get_logger()

# Chave do advisory lock que serializa o sweep (namespace SYNC compartilhado).
_SWEEP_LOCK_KEY = 0x6E666165  # ascii "nfae"

# Só o "Em aberto" NATIVO do Bling (6) — é onde o pedido cai ao ser importado
# e onde fica até alguém faturar. A etiqueta enviada (21 "Em digitação";
# 83965 "Enviado Etiqueta" legado) é assunto do shipment_check — nunca entra aqui.
_SITUACAO_EM_ABERTO = "6"

# Plataformas que o fluxo automatizado cobre hoje (codes de store_info.platform).
# Temu (Eduardo, 18/11): mesmas regras da Shopee — contínua, FIFO do sem estoque
# → 83955 com aviso, prioridade de estoque; a NF sai pelo MESMO faturador
# Upseller e a cadeia da nuvem sobe o XML no pedido original (PO-0xx-…). Fica
# FORA da janela; `nf_auto_temu` (ligada por padrão) é a chave de emergência.
# A restrição Apple→RJ é da logística da SHOPEE (`_RESTRICAO_PLATAFORMAS`) e
# NÃO vale pra Temu até o Eduardo dizer que vale; a Restrição/Exceções da tela
# Lojas (passo 1b do sweep) vale pra Temu como pra qualquer loja.
_PLATAFORMAS: tuple[str, ...] = ("shopee", "tiktok", "temu", "ml", "amazon")

# ML e Amazon só entram no automático com a flag `nf_auto_ml_amazon` LIGADA
# (usuário: "nao e para ativar mercado livre ainda... vamos testar de noite").
# A flag é o interruptor mestre; QUANDO ligar, o horário de cada loja é quem
# manda (ver `loja_emite_agora`). `nf_auto_ml` liga SÓ o ML (Eduardo 15/09:
# "vamos ligar o automático igual da Shopee") — Amazon continua fora.
_PLATAFORMAS_JANELA: tuple[str, ...] = ("ml", "amazon")
_TZ_BRT = ZoneInfo("America/Sao_Paulo")

_DIA_SABADO = 5
_DIA_DOMINGO = 6


def _plataformas_ativas(*, ml_amazon: bool, so_ml: bool, temu: bool) -> tuple[str, ...]:
    """Plataformas que o sweep varre com as flags dadas (ordem de _PLATAFORMAS)."""
    liberadas = set(_PLATAFORMAS) - set(_PLATAFORMAS_JANELA)
    if ml_amazon:
        liberadas |= set(_PLATAFORMAS_JANELA)
    if so_ml:
        liberadas.add("ml")
    if not temu:
        liberadas.discard("temu")
    return tuple(p for p in _PLATAFORMAS if p in liberadas)


def plataformas_do_sweep(cfg: Settings | None = None) -> tuple[str, ...]:
    """As plataformas que o sweep varre AGORA, pelas chaves do .env. Fonte única
    pro `_candidatos` e pra quem precisa saber se o pedido entra sozinho (ex.:
    o aviso da troca no Atendimento)."""
    cfg = cfg or get_settings()
    return _plataformas_ativas(
        ml_amazon=bool(cfg.nf_auto_ml_amazon),
        so_ml=bool(getattr(cfg, "nf_auto_ml", False)),
        temu=bool(getattr(cfg, "nf_auto_temu", True)),
    )


def _agora_brt() -> datetime:
    """Agora em Brasília (função separada pra teste monkeypatchar)."""
    return datetime.now(_TZ_BRT)


def horas_de(txt: str | None) -> tuple[int, ...]:
    """"10:00, 14:00" → (10, 14). Vazio/NULL → () (= nenhuma hora marcada)."""
    horas: list[int] = []
    for parte in (txt or "").split(","):
        parte = parte.strip()
        if not parte:
            continue
        try:
            horas.append(int(parte.split(":")[0]))
        except ValueError:
            continue
    return tuple(horas)


def loja_emite_agora(
    *,
    plataforma: str | None,
    impressao: str | None,
    etiqueta_horarios: str | None,
    sabado_horario: str | None,
    agora: datetime,
) -> bool:
    """A loja emite NESTE instante? (regra da tela Lojas, decidida em 21/08)

    - Shopee, TikTok, Temu e Amazon: contínuos ("amazon é continuo"; Temu
      igual à Shopee, Eduardo 18/11).
    - ML + Impressão **correios**: contínuo todo dia, inclusive sábado e
      domingo, e sem regra de estoque.
    - ML + Impressão **agência**: dia útil nos `etiqueta_horarios` da loja;
      **sábado** só na hora de `etiqueta_sabado_horario` e só pros estoques de
      `etiqueta_sabado_tags` (filtro à parte, ver `pedido_sai_no_sabado`);
      **domingo não emite**.

    Horário em branco = o automático NÃO age (usuário, 21/08: "as que estao
    sem horario etiqueta nao faça nada") — a loja segue no enfileiramento
    manual. É o INVERSO da leitura da tela Lojas, onde vazio quer dizer
    "imprime contínuo" (migration 0222): aqui, sem horário não há quando.

    Janela = a HORA cheia (10:00–10:59): o tick de 2min dá várias passadas
    com teto de 30, drenando o acumulado.
    """
    if (plataforma or "").strip().lower() != "ml":
        return True
    if (impressao or "").strip().lower() == "correios":
        return True

    dia = agora.weekday()
    if dia == _DIA_DOMINGO:
        return False
    if dia == _DIA_SABADO:
        return agora.hour in horas_de(sabado_horario)
    return agora.hour in horas_de(etiqueta_horarios)


def tags_de(txt: str | None) -> set[str]:
    """"pi, ra" → {"pi", "ra"}. Vazio/NULL → set() (= nenhum estoque)."""
    return {t.strip().lower() for t in (txt or "").split(",") if t.strip()}


def pedido_sai_no_sabado(
    skus: list[str | None], tags: set[str], do_centro: Mapping[str, str] | None = None
) -> bool:
    """No sábado a agência só emite dos estoques marcados na loja.

    Conservador de propósito: TODO item do pedido tem que sair de um estoque
    marcado — um item de estoque fechado no sábado trava o pedido inteiro
    (não adianta emitir NF do que não vai ser despachado).
    """
    if not tags or not skus:
        return False
    return all(classify_sku_tag(sku, do_centro) in tags for sku in skus)

# Pedido mais velho que isso não entra sozinho — se ficou pra trás, é caso de
# olhar no painel e enfileirar à mão (evita o sweep ressuscitar pedido antigo
# na primeira ativação da flag).
_CANDIDATE_WINDOW = timedelta(days=7)

# Teto de pedidos NOVOS por tick: não inunda a fila (nem o Upseller) de uma
# vez quando a flag liga com backlog acumulado; o resto entra nos próximos.
_MAX_POR_TICK = 30

# Marca do aviso de negativo FORA do lote (pedido/SKU/dia) — a chave já leva o
# dia; o TTL só limpa.
_AVISO_FORA_DO_LOTE_PREFIXO = "nf:sem_estoque:fora_do_lote:"
_AVISO_FORA_DO_LOTE_TTL_S = 36 * 3600
# Aviso de kit sem composição no cache que deixou pedido na dúvida do sem
# estoque (kit/dia) — vencido o prazo decide o virtual, e sem o aviso isso
# repete em silêncio até a sync semanal dos kits.
_AVISO_KIT_SEM_COMPOSICAO_PREFIXO = "nf:sem_estoque:kit_sem_composicao:"

# Adiados do sem estoque (sem leitura no Bling / dúvida físico × virtual) não
# ocupam as vagas do tick: `_candidatos` pula por `_PULAR_ADIADO_S` quem foi
# adiado (a marca guarda a hora; a validade só limpa) e os mais novos entram.
_PULAR_ADIADO_PREFIXO = "nf:sem_estoque:pular:"
_PULAR_ADIADO_S = 5 * 60
# Relógio do 1º adiamento por motivo ("duvida" / "sem_leitura") e pedido —
# validade de um dia; zera quando o pedido sai do adiamento.
_ADIADO_DESDE_PREFIXO = "nf:sem_estoque:adiado_desde:"
_ADIADO_DESDE_TTL_S = 26 * 3600
# Dúvida físico × virtual: pelo webhook o espelho alcança o Bling em minutos,
# mas quando o webhook do pedido se perde quem o traz é a varredura de hora em
# hora (`bling_orders_period_sync_tick`, minuto :20) — até ~60 min de atraso.
# O prazo cobre uma volta dela; o pulo de `_PULAR_ADIADO_S` já impede que o
# adiado trave as vagas do tick enquanto espera.
PRAZO_DUVIDA_S = 65 * 60
# Sem leitura no Bling por mais que isso: UM aviso agregado no Threema (no
# máximo um a cada `_AVISO_SEM_LEITURA_INTERVALO_S`). O pedido NÃO ganha
# marca: segue candidato e entra sozinho quando o Bling volta.
_SEM_LEITURA_AVISO_S = 30 * 60
_AVISO_SEM_LEITURA_CHAVE = "nf:sem_estoque:sem_leitura_aviso"
_AVISO_SEM_LEITURA_INTERVALO_S = 3600
# Linhas de pedido no aviso (o Threema corta a mensagem em 3500 bytes).
_AVISO_SEM_LEITURA_MAX_LINHAS = 40
# Ninguém válido no Cadastro (Cadastros › Envios Threema, tarefa 16) para os
# avisos com marca de "já avisei" (19 a 22): a marca NÃO fica (quem acertar a
# lista recebe na passada seguinte) e a tentativa que grava o registro
# `ok=false` e acende o sino sai no máximo uma vez por hora por envio (esta
# marca guarda a hora dela; a validade só limpa).
_AVISO_NINGUEM_PREFIXO = "nf:sem_estoque:ninguem:"
_AVISO_NINGUEM_INTERVALO_S = 3600


def _agora_ts() -> float:
    """Relógio dos adiamentos (segundos; os testes trocam)."""
    return time.time()


# PATCH 83955 recusado: a passada tenta de novo (sem marca), com TETO — na
# `_MAX_RECUSAS_83955`ª recusa do dia o pedido ganha 'erro' no painel (sai do
# sweep: tentativa única) + 1 aviso. Contador no Redis, chave com o dia.
_MAX_RECUSAS_83955 = 5
_RECUSA_83955_PREFIXO = "nf:sem_estoque:recusa_83955:"
_AVISO_RECUSA_83955_PREFIXO = "nf:sem_estoque:recusa_83955_aviso:"
_RECUSA_83955_TTL_S = 26 * 3600

# Restrição Shopee: produto Apple NÃO é enviado pro Rio de Janeiro. Pedido
# que casa (loja Shopee + destino RJ + nome do item com uma das palavras)
# não gera NF/etiqueta: vai pra Aguardando Cancelamento com "restrição" nas
# Observações do pedido no Bling. Detecção pelo NOME ("pelo nome ja da pra
# saber") — qualquer item que case bloqueia o pedido inteiro.
_RESTRICAO_UF = "RJ"
_RESTRICAO_PLATAFORMAS: tuple[str, ...] = ("shopee",)
_RESTRICAO_KEYWORDS: tuple[str, ...] = (
    "apple",
    "iphone",
    "ipad",
    "macbook",
    "airpod",
    "imac",
)
_RESTRICAO_OBSERVACAO = "restrição"

# Trava do ML (Vinicius 21/10: "nao quero enviar celular para RS"): a NF e a
# etiqueta do ML saem pelo robô do Eduardo, FORA desta fila, e o automático
# do ML (nf_auto_ml) está desligado — a Restrição da loja nunca agia no ML.
# Este passo aplica SÓ a restrição por loja (Restrição + Exceções) aos
# pedidos ML "Em aberto", sem enfileirar nada: o barrado vai pra Aguardando
# Cancelamento antes de o robô emitir. Não depende do horário da loja nem de
# faturador; tentativa única igual ao resto (status 'restricao').
_TRAVA_ML_PLATAFORMAS: tuple[str, ...] = ("ml", "mercadolivre")

async def run_auto_enfileirar_nf() -> dict:
    """Uma passada do sweep. Devolve um resumo com contadores."""
    summary: dict = {
        "candidatos": 0,
        "enfileirados": 0,
        "comandos": 0,
        "sem_estoque": 0,
        "restricao": 0,
        "restricao_loja": 0,
        "restricao_ml": 0,
        "pulados": 0,
        "fundidos": 0,
    }
    # O brinde que venceu as 12 h (05/11/2026): o registro e a nota, numa transação
    # própria e curta (a do sweep segura as locks enquanto fala com o Bling). Falha
    # só loga: a trava solta pelo relógio, com ou sem este passo.
    try:
        from app.services.atendimento.brinde import expirar_vencidos

        async with session_scope() as sessao_brinde:
            expirados = await expirar_vencidos(sessao_brinde)
        if expirados:
            summary["brindes_expirados"] = expirados
    except Exception:  # noqa: BLE001
        logger.exception("nf_auto_enfileirar_brinde_expirar_falhou")
    async with session_scope() as session:
        got = (
            await session.execute(
                text("SELECT pg_try_advisory_xact_lock(:ns, :key)"),
                {"ns": SYNC_NAMESPACE, "key": _SWEEP_LOCK_KEY},
            )
        ).scalar()
        if not got:
            summary["skipped"] = "lock_busy"
            return summary

        # 0) Trava do ML ANTES dos candidatos: o barrado aqui ganha status
        #    'restricao' e já não entra no `_candidatos` (tentativa única)
        #    quando o automático do ML estiver ligado. Falha nunca derruba o
        #    sweep da Shopee/TikTok (savepoint: erro de banco aqui não deixa a
        #    transação abortada pro resto).
        try:
            async with session.begin_nested():
                summary["restricao_ml"] = await _travar_ml(session)
        except Exception:  # noqa: BLE001
            logger.exception("nf_auto_enfileirar_trava_ml_falhou")

        # O corte das vagas do tick (`_MAX_POR_TICK`) vem DEPOIS do CEP da
        # loja (1d): o pedido segurado pelo CEP pode ficar dias esperando o
        # Bling e não pode tomar a vaga dos novos (revisão de 30/11).
        numeros = await _candidatos(session, limite=None)
        numeros = await _conferir_cep_loja(session, numeros, summary)
        # 1e) M-302: falta a DUIMP ou o NCM no produto (chaves NF_EXIGIR_DUIMP e NF_EXIGIR_NCM,
        #     nascem "desligado" — aí nada é consultado). Também ANTES do corte das vagas e SEM
        #     marca, como o CEP: o bloqueado volta sozinho na passada depois do cadastro e não toma
        #     a vaga dos novos; o sino avisa todo pedido que o Painel mostra bloqueado.
        numeros = await nf_segurar_duimp_ncm.conferir_no_robo(session, numeros, summary)
        # 1f) M-406: a DUIMP do produto que não dá para ler agora (chave NF_DUIMP_SO_PRODUTO; ligada
        #     por padrão desde a M-516, 06/12/2026; desligada, nada é consultado). Também antes do
        #     corte e sem marca.
        esperam = await nf_emissao_gerar.esperam_a_duimp(session, numeros)
        if esperam:
            summary["duimp_nao_lida"] = len(esperam)
        numeros = [n for n in numeros if n not in esperam][:_MAX_POR_TICK]
        summary["candidatos"] = len(numeros)

        # Helpers do endpoint manual — mesma regra, mesmo comportamento.
        from app.routers.nf import (
            _anotar_estoque_venda,
            _em_fila,
            _marcar_aguardando_cancelamento,
            _marcar_faturamento,
            _sem_estoque_fifo,
        )

        # 0) Backlog fundível: pendings do próprio sweep que o executor ainda
        #    não leaseou. SKIP LOCKED = comando no meio de um /agent/lease é
        #    invisível aqui (e o lease pula os que travamos agora).
        pendings = (
            await session.execute(
                select(NfCommand)
                .where(
                    NfCommand.action == "import_avulsa",
                    NfCommand.status == "pending",
                    NfCommand.source == "auto",
                )
                .with_for_update(skip_locked=True)
            )
        ).scalars().all()
        pendings_por_fat: dict = {}
        for cmd in pendings:
            pendings_por_fat.setdefault(cmd.faturador_id, []).append(cmd)
        # Fragmentado = MAIS de um pending no mesmo faturador E plataforma (vale
        # fundir mesmo sem candidato novo). A plataforma entra porque o gerador
        # nunca junta duas num comando: Shopee + Temu no "upseller 2%" dá 1
        # pending de cada, que já está ótimo — refazer as duas planilhas a cada
        # passada só gastaria GET no Bling enquanto a nuvem não pega.
        plataforma_pend = await _plataforma_dos_comandos(session, pendings)
        por_chave = Counter(
            (cmd.faturador_id, plataforma_pend.get(cmd.id)) for cmd in pendings
        )
        fragmentado = any(n > 1 for n in por_chave.values())
        if not numeros and not fragmentado:
            return summary

        # 1a) Restrição Shopee Apple→RJ ANTES do check de estoque (não gasta
        #     chamada do Bling com pedido que já vai ser bloqueado). ORDEM:
        #     Observação (GET→PUT) PRIMEIRO, situação (PATCH 83955) DEPOIS —
        #     um PUT com body stale reverteria a situação recém-mudada.
        restricao = await _pedidos_restricao(session, numeros) if numeros else {}
        if restricao:
            await _escrever_observacao_restricao(session, list(restricao))
            await _marcar_aguardando_cancelamento(session, list(restricao))
            for numero, itens in restricao.items():
                await _marcar_faturamento(
                    session,
                    [numero],
                    status_txt="restricao",
                    erro=(
                        "Restrição Shopee — Apple não envia pro RJ: "
                        + ", ".join(itens)
                    ),
                )
            summary["restricao"] = len(restricao)
            logger.info(
                "nf_auto_enfileirar_restricao",
                pedidos={n: itens for n, itens in restricao.items()},
            )
        numeros = [n for n in numeros if n not in restricao]

        # 1b) Restrição POR LOJA (campos "Restrição" + "Exceções" da tela
        #     Lojas): a loja NÃO envia pras UFs de store_info.uf_restrictions;
        #     store_info.excecoes lista o que PODE ir mesmo assim. Pedido pra
        #     UF restrita que não casa nenhuma exceção é bloqueado, ADICIONAL
        #     à restrição hardcoded acima. Mesma mecânica: obs "restrição"
        #     (GET→PUT) ANTES do PATCH 83955.
        bloqueio = await _pedidos_restricao_loja(session, numeros) if numeros else {}
        if bloqueio:
            await _escrever_observacao_restricao(session, list(bloqueio))
            await _marcar_aguardando_cancelamento(session, list(bloqueio))
            for numero, motivo in bloqueio.items():
                await _marcar_faturamento(
                    session, [numero], status_txt="restricao", erro=motivo
                )
            summary["restricao_loja"] = len(bloqueio)
            logger.info(
                "nf_auto_enfileirar_restricao_loja",
                pedidos={n: motivo for n, motivo in bloqueio.items()},
            )
        numeros = [n for n in numeros if n not in bloqueio]

        # Adiados desta passada que o próximo tick não pega (`_candidatos` os
        # pula por alguns minutos): sem leitura, dúvida e os da prioridade.
        adiados_prio: set[str] = set()

        # 1c) PRIORIDADE de estoque (a do produto, no Estoque — M-293):
        #     troca o SKU do pedido pra tag prioritária ANTES do check de
        #     estoque — espelho atualizado na MESMA sessão, então o
        #     `_pedidos_sem_estoque` logo abaixo já confere o SKU novo e a
        #     NF sai com ele. Falha aqui nunca trava o enfileiramento.
        if numeros:
            try:
                prio = await aplicar_prioridade_estoque(session, numeros)
                # O Bling não respondeu sobre o estoque deste pedido: ele não
                # passa pelo check de estoque AGORA (sairia daqui para Aguardando
                # Cancelamento sem o robô ter decidido o lote); volta na próxima.
                adiados = set(prio.get("adiados") or [])
                if adiados:
                    logger.info("nf_auto_enfileirar_prioridade_adiados", pedidos=sorted(adiados))
                    summary["adiados_prioridade"] = len(adiados)
                    numeros = [n for n in numeros if n not in adiados]
                    # A espera do tipo de envio (Flex) já tem prazo próprio e
                    # curto: esses voltam no tick seguinte, sem pulo.
                    adiados_prio = adiados - set(prio.get("adiados_envio") or [])
            except Exception:  # noqa: BLE001
                logger.exception("nf_auto_enfileirar_prioridade_falhou")

        # 1) Estoque primeiro: saldo virtual negativo → Aguardando Cancelamento
        #    SÓ pros mais novos que estouram o saldo (FIFO: o antigo já tem a
        #    peça reservada e segue). Só os candidatos NOVOS — o backlog já
        #    passou no check ao entrar.
        #    Mesma ordem da restrição: recado nas Observações (GET→PUT)
        #    PRIMEIRO, situação (PATCH 83955) DEPOIS.
        conferencia = await _sem_estoque_fifo(session, numeros) if numeros else None
        sem_estoque = conferencia.lote if conferencia else {}
        # M-708: a posição do Estoque de venda nesta volta (None = Desligado, a conta de hoje). Em
        # Ligado a conferência foi a do Estoque: quem espera não é "sem leitura do Bling" (nem
        # relógio, nem o aviso de 30 min); em Observar, as anotações do que o Estoque faria. As
        # anotações vão ao motivo do painel no fim da volta (`notas`).
        posicao = conferencia.estoque_venda if conferencia else None
        notas = conferencia.notas if conferencia else {}
        if posicao is not None:
            summary["estoque_venda"] = posicao
            if posicao == OBSERVAR and notas:
                summary["observar_83955"] = len(notas)
        # Sem leitura no Bling de algum produto do pedido: ADIADO (nem 83955,
        # nem fila, nem marca) — igual à prioridade quando o Bling não responde.
        adiados_estoque = set(conferencia.adiados) if conferencia else set()
        if adiados_estoque:
            summary["adiados_estoque"] = len(adiados_estoque)
            logger.info("nf_auto_enfileirar_estoque_adiados", pedidos=sorted(adiados_estoque))
        # Dúvida físico × virtual (o espelho ainda não alcançou o Bling):
        # ADIADO até o prazo (nem 83955, nem fila, nem marca) — vencido,
        # `_sem_estoque_fifo` já devolve a decisão em `lote` ou deixa passar.
        duvidas = (
            {n: s for n, s in conferencia.duvidas.items() if n not in adiados_estoque}
            if conferencia
            else {}
        )
        if duvidas:
            summary["adiados_duvida"] = len(duvidas)
            logger.info("nf_auto_enfileirar_estoque_duvida", pedidos=duvidas)
        # Sem leitura há 30 min ou mais: só o aviso agregado (1 por hora) — o
        # pedido segue adiado, sem marca, e entra sozinho quando o Bling volta.
        # Nunca 83955, nunca 'erro'.
        longos = (
            await _sem_leitura_longa(
                session, numeros, {} if posicao == LIGADO else conferencia.adiados
            )
            if conferencia
            else {}
        )
        if longos:
            summary["sem_leitura_longa"] = len(longos)
        await marcar_adiados(adiados_prio | adiados_estoque | set(duvidas))
        if conferencia and conferencia.kits_sem_composicao:
            try:
                async with session.begin_nested():
                    await avisar_kit_sem_composicao(session, conferencia.kits_sem_composicao)
            except Exception:  # noqa: BLE001
                logger.exception("nf_sem_estoque_kit_sem_composicao_aviso_falhou")
        if sem_estoque:
            await escrever_observacoes(
                session,
                {n: observacao_sem_estoque(skus) for n, skus in sem_estoque.items()},
                evento="nf_sem_estoque_observacao",
            )
            movidos = await _marcar_aguardando_cancelamento(session, list(sem_estoque))
            # Erro por pedido com os SKUs negativos — o painel mostra no
            # tooltip do badge "Sem estoque" QUAL peça travou. Só pra quem o
            # Bling ACEITOU (igual à trava do ML): quem falhou fica sem marca,
            # fora da fila, e a próxima passada tenta de novo.
            for numero, skus in sem_estoque.items():
                if numero not in movidos:
                    continue
                await _marcar_faturamento(
                    session,
                    [numero],
                    status_txt="sem_estoque",
                    erro=(
                        "Aguardando Cancelamento — saldo negativo: "
                        + ", ".join(skus)
                    ),
                )
            falharam = sorted(set(sem_estoque) - movidos)
            if falharam:
                summary["sem_estoque_pendente"] = len(falharam)
                logger.warning("nf_auto_enfileirar_sem_estoque_pendente", pedidos=falharam)
                # Teto: na 5ª recusa do dia sai do sweep com 'erro' (o painel
                # mostra o motivo) — não ocupa as vagas do tick pra sempre.
                recusas = await _contar_recusas_83955(falharam)
                esgotados = {
                    n: sem_estoque[n]
                    for n in falharam
                    if recusas.get(n, 0) >= _MAX_RECUSAS_83955
                }
                for numero, skus in esgotados.items():
                    await _marcar_faturamento(
                        session,
                        [numero],
                        status_txt="erro",
                        erro=(
                            f"Sem estoque — o Bling recusou Aguardando Cancelamento"
                            f" {recusas[numero]} vezes hoje (saldo negativo: "
                            + ", ".join(skus)
                            + "). Mude a situação à mão no Bling."
                        ),
                    )
                if esgotados:
                    summary["sem_estoque_recusado"] = len(esgotados)
                    logger.warning(
                        "nf_auto_enfileirar_sem_estoque_recusado", pedidos=esgotados
                    )
                    try:
                        async with session.begin_nested():
                            await _avisar_recusa_83955(session, esgotados)
                    except Exception:  # noqa: BLE001
                        logger.exception("nf_sem_estoque_recusa_aviso_falhou")
            summary["sem_estoque"] = len(movidos)
            if movidos:
                logger.info(
                    "nf_auto_enfileirar_sem_estoque",
                    pedidos={n: skus for n, skus in sem_estoque.items() if n in movidos},
                )
                await _notificar_sem_estoque(
                    session, {n: s for n, s in sem_estoque.items() if n in movidos}
                )
        if conferencia and conferencia.fora_do_lote:
            # O FIFO apontou um pedido que não está nesta passada (ex.: ML/Amazon
            # que o sweep não confere): não move — avisa quem decide. Savepoint:
            # erro aqui nunca deixa a transação do sweep abortada.
            try:
                async with session.begin_nested():
                    await _avisar_negativo_fora_do_lote(session, conferencia.fora_do_lote)
            except Exception:  # noqa: BLE001
                logger.exception("nf_sem_estoque_fora_do_lote_aviso_falhou")
        restantes = [
            n
            for n in numeros
            if n not in sem_estoque and n not in adiados_estoque and n not in duvidas
        ]
        if not restantes and not fragmentado:
            await _anotar_estoque_venda(session, notas)
            return summary

        # 2) Planilha por faturador + comandos de import (cadeia normal).
        #    União: candidatos novos + números do backlog pending — o gerador
        #    reagrupa por faturador e sai UM arquivo por faturador/chunk.
        pend_numeros = [
            n
            for cmd in pendings
            for n in (cmd.numeros or [])
            if n not in restantes
        ]
        uniao = restantes + list(dict.fromkeys(pend_numeros))
        res, esperam = await nf_emissao_gerar.gerar_os_que_podem(
            nf_emissao_gerar.gerar_por_faturador, session, uniao
        )
        if esperam:
            # M-406: a DUIMP não lida depois do 1f, ou a de um pendente. Quem depende dela volta na
            # passada seguinte; o comando pendente dele fica como está (planilha pronta).
            summary["duimp_nao_lida"] = summary.get("duimp_nao_lida", 0) + len(esperam)
            pendings = [c for c in pendings if esperam.keys().isdisjoint(c.numeros or [])]

        # Pulado (ex. loja sem faturador que escapou do filtro) vira 'erro' de
        # uma vez — sem isso o mesmo pedido voltaria a cada tick pra sempre.
        if res.pulados:
            for p in res.pulados:
                await _marcar_faturamento(
                    session, [p.numero], status_txt="erro", erro=p.motivo
                )
            summary["pulados"] = len(res.pulados)
            logger.warning(
                "nf_auto_enfileirar_pulados",
                pulados=[{"numero": p.numero, "motivo": p.motivo} for p in res.pulados],
            )
        # Pedido que SAI, mas com aviso (não trava nem muda o status), num campo só
        # (`ResultadoPorFaturador.avisos`): M-278, item sem NCM no produto (faturador com
        # "NCM do produto"; segue na fila com o NCM padrão); M-284, item 8, a DUIMP não
        # coube inteira na observação da nota. Vai para o resumo e o registro, como os
        # pulados (o painel não mostra), e repete enquanto o backlog pendente é remontado
        # a cada passada. Antes de ligar o "NCM do produto" ou a "Kit pelas peças": decidir
        # onde a equipe vê este aviso e gerá-lo só para os números novos (`restantes`).
        if res.avisos:
            summary["avisos"] = len(res.avisos)
            logger.warning(
                "nf_auto_enfileirar_avisos",
                avisos=[{"numero": a.numero, "motivo": a.motivo} for a in res.avisos],
            )

        # 3) Anti-churn: bloco idêntico a UM pending do mesmo faturador reusa
        #    o comando antigo (não deleta/recria a cada tick). O resto do
        #    backlog lockado é fundido nos blocos novos e DELETADO — nunca
        #    'done' (done encadearia etiqueta como se tivesse importado).
        fundir = list(pendings)
        blocos_novos = []
        for bloco in res.blocos:
            alvo = set(bloco.numeros)
            match = next(
                (
                    c
                    for c in pendings_por_fat.get(bloco.faturador_id, [])
                    if c in fundir and set(c.numeros or []) == alvo
                ),
                None,
            )
            if match is not None:
                fundir.remove(match)
                continue
            blocos_novos.append(bloco)
        for cmd in fundir:
            await session.delete(cmd)
        if fundir:
            summary["fundidos"] = len(fundir)
            logger.info(
                "nf_auto_enfileirar_fundidos",
                comandos=[str(c.id) for c in fundir],
            )

        # Recalcula a fila DEPOIS dos deletes (autoflush emite os DELETEs
        # antes do SELECT) — sobram claimed + pendings mantidos/skip-locked.
        em_fila = await _em_fila(session, "import_avulsa")
        total_ok = 0
        for bloco in blocos_novos:
            if any(n in em_fila for n in bloco.numeros):
                # NUNCA criar comando cujos números divergem da planilha
                # congelada (o Upseller importaria o pedido extra). Conflito
                # aqui é raro (número reapareceu num comando claimed no meio
                # do tick) — fica pro próximo tick / varredura de órfãos.
                logger.warning(
                    "nf_auto_enfileirar_bloco_conflito", numeros=bloco.numeros
                )
                continue
            session.add(
                NfCommand(
                    faturador_id=bloco.faturador_id,
                    action="import_avulsa",
                    numeros=bloco.numeros,
                    planilha=bloco.planilha,
                    nome_arquivo=bloco.nome_arquivo,
                    status="pending",
                    source="auto",
                )
            )
            await _marcar_faturamento(
                session, bloco.numeros, status_txt="processando", erro=None
            )
            summary["comandos"] += 1
            total_ok += len(bloco.numeros)
        summary["enfileirados"] = total_ok
        # M-708: depois do 'processando' (que limpa o motivo), a anotação do Estoque de venda.
        await _anotar_estoque_venda(session, notas)
    # session_scope commita na saída — tudo numa transação só (o advisory
    # xact lock vive até aqui).
    return summary


async def _notificar_sem_estoque(
    session, sem_estoque: dict[str, list[str]]
) -> None:
    """Aviso Threema quando o sweep move pedido pra Aguardando Cancelamento.

    Quem recebe vem de Cadastros › Envios Threema (tarefa 16, F1; a semente
    copiou o grupo `nf_sem_estoque_threema_recipients`); todos recebem a
    mensagem completa. Desligado ou ninguém válido = não sai, e não volta: o
    pedido já foi movido (o núcleo grava o registro e acende o sino quando
    ninguém é válido). BEST-EFFORT: falha no envio só loga, nunca quebra o
    sweep.
    """
    if not sem_estoque:
        return
    try:
        texto = await _linhas_pedidos(
            session,
            sem_estoque,
            "Estoque negativo — movido pra Aguardando Cancelamento:",
        )
        result = await threema_envios.enviar(
            K.CONTROLE_ESTOQUE_NF_SEM_ESTOQUE_MOVIDO, texto, session=session
        )
        logger.info(
            "nf_auto_enfileirar_threema",
            sent=result.get("sent"),
            failed=result.get("failed"),
            motivo=result.get("motivo"),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("nf_sem_estoque_threema_falhou", erro=str(exc))


async def _linhas_pedidos(session, pedidos: dict[str, list[str]], titulo: str) -> str:
    """Texto do aviso: título + "Pedido N (loja): SKUs" por pedido."""
    # Rótulo = "plataforma conta Nome da equipe" (ex. "shopee vortan Equipe 2")
    # — nome da loja + equipe de vendas a que ela pertence (pedido do
    # usuário 17/08), com o Nome do cadastro (M-943); equipe NULL fica de fora.
    # Prévia 185 (M-1079): com o nº da plataforma, "Pedido Shopee 2612162AWPSD54 (vortan
    # Equipe 2)"; sem ele, como antes. A ordem e as chaves seguem pelo número de hoje.
    equipes = await equipes_do_cadastro(session)
    plataformas = await plataformas_do_cadastro(session)
    mostrado: dict[str, str] = {}
    lojas: dict[str, str] = {}
    for numero, plataforma, conta, equipe, numeroloja in (
        await session.execute(
            select(
                BlingOrder.numero,
                func.max(func.lower(StoreInfo.platform)),
                func.max(StoreInfo.account_name),
                func.max(StoreInfo.commercial_team),
                func.max(BlingOrder.numeroloja),
            )
            .join(StoreInfo, StoreInfo.bling_store_id == BlingOrder.loja)
            .where(BlingOrder.numero.in_(list(pedidos)))
            .group_by(BlingOrder.numero)
        )
    ).all():
        if (numeroloja or "").strip():
            mostrado[numero] = pedido_rotulo(plataforma, numeroloja, numero, plataformas)
            lojas[numero] = rotulo_da_loja(None, conta, equipe, equipes)
        else:
            lojas[numero] = rotulo_da_loja(plataforma, conta, equipe, equipes)
    linhas = [
        f"Pedido {mostrado.get(numero, numero)}"
        + (f" ({lojas[numero]})" if lojas.get(numero) else "")
        + ": " + ", ".join(skus)
        for numero, skus in sorted(pedidos.items())
    ]
    return titulo + "\n" + "\n".join(linhas)


async def _marcar_hoje(chaves: list[str], ttl_s: int, *, evento: str) -> list[str] | None:
    """SET NX de cada chave (marca de "já avisei hoje"); devolve as que eram
    NOVAS. None = Redis fora (quem chama não avisa: melhor que repetir a cada
    passada)."""
    novas: list[str] = []
    try:
        for chave in chaves:
            if await redis.set(chave, "1", nx=True, ex=ttl_s):
                novas.append(chave)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"{evento}_dedupe_falhou", erro=str(exc)[:200])
        return None
    return novas


async def _desfazer_marcas(marcas: list[str], *, evento: str) -> None:
    try:
        if marcas:
            await redis.delete(*marcas)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"{evento}_marca_ficou", erro=str(exc)[:200])


async def _enviar_aviso(
    montar_texto: Callable[[], Awaitable[str]],
    marcas: list[str],
    *,
    chave: str,
    evento: str,
    session=None,
) -> None:
    """Monta e manda o aviso `chave` pelo núcleo do Cadastro (Cadastros ›
    Envios Threema, tarefa 16, F1), que põe a marca do registro. Falhou →
    desfaz as marcas (a próxima passada tenta de novo); canal sem config →
    deixa as marcas (tentar a cada passada não adianta). Ninguém para
    receber → o núcleo já gravou o registro `ok=false` (e, no ninguém válido
    do Cadastro, acendeu o sino): desfaz as marcas — quem acertar a lista
    recebe o mesmo aviso na passada seguinte — e guarda a hora da tentativa,
    para o portão (`_pode_avisar`) não repetir registro a cada 2 min.
    Desligado no meio do caminho → desfaz as marcas (como se o portão tivesse
    fechado antes delas). Erro ao montar o texto (banco) sobe depois de
    desfazer as marcas — o savepoint de quem chama desfaz a transação. O
    envio é BEST-EFFORT."""
    try:
        texto = await montar_texto()
    except Exception:
        await _desfazer_marcas(marcas, evento=evento)
        raise
    try:
        result = await threema_envios.enviar(chave, texto, session=session)
        if result.get("motivo") == "sem_destinatarios":
            logger.warning(f"{evento}_threema_sem_destinatarios", via=result.get("via"))
            await _desfazer_marcas(marcas, evento=evento)
            await _marcar_ninguem(chave, evento=evento)
            return
        if result.get("motivo") == "desligado":
            logger.info(f"{evento}_threema_desligado")
            await _desfazer_marcas(marcas, evento=evento)
            return
        if not result.get("sent"):
            raise RuntimeError(f"nenhum envio: {result.get('failed')}")
        logger.info(f"{evento}_threema", sent=result.get("sent"), failed=result.get("failed"))
    except threema.ThreemaConfigError as exc:
        logger.warning(f"{evento}_threema_sem_config", erro=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"{evento}_threema_falhou", erro=str(exc)[:200])
        await _desfazer_marcas(marcas, evento=evento)


async def _marcar_ninguem(chave: str, *, evento: str) -> None:
    """Guarda a hora da tentativa sem ninguém para receber (ver
    `_AVISO_NINGUEM_PREFIXO`). Redis fora só loga."""
    try:
        await redis.set(
            f"{_AVISO_NINGUEM_PREFIXO}{chave}",
            f"{_agora_ts():.0f}",
            ex=2 * _AVISO_NINGUEM_INTERVALO_S,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"{evento}_ninguem_marca_falhou", erro=str(exc)[:200])


async def _pode_avisar(chave: str, session, *, repete: bool = True) -> bool:
    """O portão dos avisos com marca de "já avisei" (19 a 22), lido ANTES das
    marcas — o `if not r.ativo or not r.ids` do §4.6 do desenho. Quem recebe
    vem de Cadastros › Envios Threema (tarefa 16, F1; a semente copiou o
    `nf_sem_estoque_threema_recipients`).

    * Desligado: não passa — o aviso daquela passada se perde e o que
      continuar valendo é apontado de novo numa passada com o envio ligado
      (o `descarta` do catálogo, igual a hoje com o `.env` vazio).
    * Ninguém para receber pela configuração antiga (emergência, sem semente
      ou banco fora, com o `.env` vazio): não passa, calado, como hoje.
    * Ninguém válido no Cadastro: passa no máximo uma vez por
      `_AVISO_NINGUEM_INTERVALO_S` — o `_enviar_aviso` grava o registro
      `ok=false`, acende o sino e devolve as marcas. Nas outras passadas não
      passa, e nenhuma marca é gasta: quando alguém acerta a lista, a passada
      seguinte já avisa o mesmo pedido/kit. Redis fora = não passa.
      `repete=False` (o 22: o pedido sai da fila e o aviso não volta) passa
      sempre — cada aviso perdido fica no registro."""
    res = await threema_envios.resolver(chave, session=session)
    if not res.ativo:
        logger.info("nf_sem_estoque_aviso_desligado", chave=chave, via=res.via)
        return False
    if res.ids:
        return True
    if res.motivo != threema_envios.NINGUEM_VALIDO:
        logger.info(
            "nf_sem_estoque_aviso_sem_destinatarios", chave=chave, via=res.via, motivo=res.motivo
        )
        return False
    if not repete:
        return True
    try:
        ultimo = await redis.get(f"{_AVISO_NINGUEM_PREFIXO}{chave}")
    except Exception as exc:  # noqa: BLE001
        logger.warning("nf_sem_estoque_aviso_ninguem_dedupe_falhou", erro=str(exc)[:200])
        return False
    try:
        if ultimo is not None and _agora_ts() - float(ultimo) < _AVISO_NINGUEM_INTERVALO_S:
            return False
    except (TypeError, ValueError):
        pass
    return True


async def _avisar_negativo_fora_do_lote(session, fora: dict[str, list[str]]) -> None:
    """Aviso Threema (mesmo grupo do sem estoque) quando o FIFO aponta como
    negativo um pedido que NÃO está nesta passada — ex.: ML/Amazon, que o
    sweep não confere. Ele NÃO é movido: alguém decide (o warning
    `nf_sem_estoque_fifo_negativo_fora_do_lote` fica no log de qualquer jeito).

    Pedido que o próprio sweep ainda vai conferir (passou do teto do tick,
    adiado pela prioridade) fica de fora — ele vai pra 83955 sozinho. Um aviso
    por pedido/SKU/dia (marca no Redis, a passada é a cada 2 min); Redis fora
    = não avisa (melhor que repetir a cada passada). BEST-EFFORT.

    Quem recebe e o liga/desliga vêm de Cadastros › Envios Threema (tarefa 16,
    F1): desligado ou sem ninguém sai antes das marcas (`_pode_avisar`)."""
    if not fora:
        return
    if not await _pode_avisar(K.CONTROLE_ESTOQUE_NF_NEGATIVO_FORA_DO_LOTE, session):
        return
    vai_conferir = set(await _candidatos(session, limite=None, pular_adiados=False))
    pendentes = {n: s for n, s in fora.items() if n not in vai_conferir}
    if not pendentes:
        return
    dia = _agora_brt().strftime("%Y%m%d")
    chave_de = {
        f"{_AVISO_FORA_DO_LOTE_PREFIXO}{dia}:{numero}:{sku}": (numero, sku)
        for numero, skus in sorted(pendentes.items())
        for sku in skus
    }
    evento = "nf_sem_estoque_fora_do_lote"
    marcas = await _marcar_hoje(list(chave_de), _AVISO_FORA_DO_LOTE_TTL_S, evento=evento)
    if not marcas:
        return
    novos: dict[str, list[str]] = {}
    for chave in marcas:
        numero, sku = chave_de[chave]
        novos.setdefault(numero, []).append(sku)
    logger.info(f"{evento}_avisando", pedidos=novos)

    async def _texto() -> str:
        return await _linhas_pedidos(
            session,
            novos,
            "Estoque negativo — o pedido MAIS NOVO não está na fila automática."
            " NÃO foi movido; confira antes de emitir:",
        )

    await _enviar_aviso(
        _texto,
        marcas,
        chave=K.CONTROLE_ESTOQUE_NF_NEGATIVO_FORA_DO_LOTE,
        evento=evento,
        session=session,
    )


async def avisar_kit_sem_composicao(session, kits: list[int]) -> None:
    """Aviso Threema (grupo do sem estoque) quando um kit SEM composição no
    cache segura peça com saldo negativo e, por isso, pedido do lote ficou na
    dúvida físico × virtual (`nf_sem_estoque_duvida_fisico_virtual`): adiado
    até o prazo e, vencido, decide o virtual — o lado seguro, mas que pode
    mandar pra Aguardando Cancelamento pedido que tinha peça. Sem o aviso a
    regra repete isso em silêncio até a sync semanal dos kits. Um aviso por
    kit/dia (marca no Redis). BEST-EFFORT (vale pro sweep e pro botão
    Enfileirar).

    Quem recebe e o liga/desliga vêm de Cadastros › Envios Threema (tarefa 16,
    F1): desligado ou sem ninguém sai antes das marcas (`_pode_avisar`)."""
    if not kits:
        return
    if not await _pode_avisar(K.CONTROLE_ESTOQUE_NF_KIT_SEM_COMPOSICAO, session):
        return
    dia = _agora_brt().strftime("%Y%m%d")
    chave_de = {f"{_AVISO_KIT_SEM_COMPOSICAO_PREFIXO}{dia}:{k}": k for k in sorted(set(kits))}
    evento = "nf_sem_estoque_kit_sem_composicao_aviso"
    marcas = await _marcar_hoje(list(chave_de), _AVISO_FORA_DO_LOTE_TTL_S, evento=evento)
    if not marcas:
        return
    novos = [chave_de[c] for c in marcas]
    logger.info(f"{evento}_avisando", kits=novos)

    async def _texto() -> str:
        skus = dict(
            (
                await session.execute(
                    select(Product.bling_product_id, func.min(Product.sku))
                    .where(Product.bling_product_id.in_(novos))
                    .group_by(Product.bling_product_id)
                )
            ).all()
        )
        return (
            "Sem estoque na dúvida: kit sem composição no DaVinci segurando peça"
            " com saldo negativo (não dá pra saber qual peça ele prende). Os"
            " pedidos que dependem do saldo físico ficam adiados até"
            f" {PRAZO_DUVIDA_S // 60} min e depois decide o saldo virtual — pode ir"
            " pra Aguardando Cancelamento pedido que tinha peça. Confira a"
            " composição no Bling e rode a sync dos kits:\n"
            + "\n".join(f"Kit {skus.get(k) or 'sem SKU no DaVinci'} (id Bling {k})" for k in novos)
        )

    await _enviar_aviso(
        _texto,
        marcas,
        chave=K.CONTROLE_ESTOQUE_NF_KIT_SEM_COMPOSICAO,
        evento=evento,
        session=session,
    )


async def _sem_leitura_longa(
    session, numeros: list[str], adiados: dict[str, list[str]]
) -> dict[str, list[str]]:
    """Adiados por falta de leitura do Bling há `_SEM_LEITURA_AVISO_S` ou mais.

    NÃO ganham marca nenhuma: seguem candidatos (com o pulo de
    `_PULAR_ADIADO_S`) e entram sozinhos quando o Bling volta — numa queda
    longa (29/10 17:07 → 30/10 08:08) um 'erro' por pedido deixaria dezenas
    parados à mão. Só sai UM aviso agregado no Threema (`_avisar_sem_leitura`,
    no máximo um por hora). NUNCA 83955 (o estoque não foi conferido). Quem
    voltou a ter leitura zera o relógio. Redis fora = sem relógio nem aviso:
    segue adiado (warning)."""
    relogio = await relogio_adiamento(
        "sem_leitura", list(adiados), zerar=[n for n in numeros if n not in adiados]
    )
    if not adiados:
        return {}
    if relogio is None:
        logger.warning("nf_sem_estoque_sem_leitura_sem_relogio", pedidos=adiados)
        return {}
    longos = {
        n: skus for n, skus in adiados.items() if relogio.get(n, 0.0) >= _SEM_LEITURA_AVISO_S
    }
    if not longos:
        return {}
    logger.warning(
        "nf_auto_enfileirar_sem_leitura_longa",
        pedidos=longos,
        minutos={n: round(relogio[n] / 60, 1) for n in longos},
    )
    try:
        async with session.begin_nested():
            await _avisar_sem_leitura(session, longos)
    except Exception:  # noqa: BLE001
        logger.exception("nf_sem_estoque_sem_leitura_aviso_falhou")
    return longos


async def _avisar_sem_leitura(session, longos: dict[str, list[str]]) -> None:
    """UM aviso AGREGADO no Threema (grupo do sem estoque) quando a passada tem
    pedido sem leitura há `_SEM_LEITURA_AVISO_S`: "N pedidos esperando o Bling
    responder o estoque desde HH:MM". Dedupe: no máximo um a cada
    `_AVISO_SEM_LEITURA_INTERVALO_S` (a marca guarda a hora do último aviso).
    Ninguém precisa enfileirar à mão — quando o Bling volta, eles seguem
    sozinhos. Redis fora = não avisa (melhor que repetir a cada passada).
    BEST-EFFORT.

    Quem recebe e o liga/desliga vêm de Cadastros › Envios Threema (tarefa 16,
    F1): desligado ou sem ninguém sai antes da marca da hora (`_pode_avisar`)."""
    if not longos:
        return
    if not await _pode_avisar(K.CONTROLE_ESTOQUE_NF_SEM_LEITURA_BLING, session):
        return
    agora = _agora_ts()
    evento = "nf_sem_estoque_sem_leitura"
    try:
        ultimo = await redis.get(_AVISO_SEM_LEITURA_CHAVE)
        try:
            if ultimo is not None and agora - float(ultimo) < _AVISO_SEM_LEITURA_INTERVALO_S:
                return
        except (TypeError, ValueError):
            pass
        await redis.set(
            _AVISO_SEM_LEITURA_CHAVE, f"{agora:.0f}", ex=2 * _AVISO_SEM_LEITURA_INTERVALO_S
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"{evento}_dedupe_falhou", erro=str(exc)[:200])
        return

    async def _texto() -> str:
        esperando = await _esperando_o_bling(session, agora, longos)
        total = len(esperando)
        inicio = datetime.fromtimestamp(min(d for d, _s in esperando.values()), _TZ_BRT)
        hoje = datetime.fromtimestamp(agora, _TZ_BRT).date()
        quando = inicio.strftime("%H:%M" if inicio.date() == hoje else "%d/%m %H:%M")
        mostrar = sorted(esperando)[:_AVISO_SEM_LEITURA_MAX_LINHAS]
        texto = await _linhas_pedidos(
            session,
            {n: esperando[n][1] for n in mostrar},
            f"{total} pedido{'s' if total != 1 else ''} esperando o Bling responder o"
            f" estoque desde {quando} (mais de {_SEM_LEITURA_AVISO_S // 60} min sem"
            " leitura). Seguem adiados — sem marca, sem Aguardando Cancelamento — e"
            " entram na fila sozinhos quando o Bling responder; se o Bling não está"
            " fora, confira o produto:",
        )
        if total > len(mostrar):
            texto += f"\n… e mais {total - len(mostrar)}"
        return texto

    await _enviar_aviso(
        _texto,
        [_AVISO_SEM_LEITURA_CHAVE],
        chave=K.CONTROLE_ESTOQUE_NF_SEM_LEITURA_BLING,
        evento=evento,
        session=session,
    )


async def _esperando_o_bling(
    session, agora: float, longos: dict[str, list[str]]
) -> dict[str, tuple[float, list[str]]]:
    """numero → (desde quando, SKUs) de TODO candidato do sweep com o relógio
    do sem leitura vencido — não só os desta passada (o pulo dos adiados
    espalha a fila pelas passadas). Os desta passada vão com os SKUs sem
    leitura; os outros, com os SKUs do pedido."""
    vivos = await _candidatos(session, limite=None, pular_adiados=False)
    alvos = list(dict.fromkeys([*vivos, *longos]))
    valores = await redis.mget([f"{_ADIADO_DESDE_PREFIXO}sem_leitura:{n}" for n in alvos])
    desde: dict[str, float] = {}
    for numero, valor in zip(alvos, valores, strict=False):
        try:
            ts = float(valor)
        except (TypeError, ValueError):
            continue
        if agora - ts >= _SEM_LEITURA_AVISO_S:
            desde[numero] = ts
    for numero in longos:
        desde.setdefault(numero, agora - _SEM_LEITURA_AVISO_S)
    skus: dict[str, list[str]] = {n: list(s) for n, s in longos.items()}
    outros = [n for n in desde if n not in skus]
    if outros:
        for numero, sku in (
            await session.execute(
                select(BlingOrder.numero, BlingOrder.item_codigo)
                .where(
                    BlingOrder.numero.in_(outros),
                    BlingOrder.item_codigo.is_not(None),
                    BlingOrder.situacao.is_distinct_from("excluido"),
                )
                .order_by(BlingOrder.numero, BlingOrder.item_index)
            )
        ).all():
            lista = skus.setdefault(numero, [])
            if sku not in lista:
                lista.append(sku)
    return {n: (ts, skus.get(n, [])) for n, ts in desde.items()}


async def _contar_recusas_83955(numeros: list[str]) -> dict[str, int]:
    """numero → quantas vezes o Bling recusou a 83955 HOJE (INCR no Redis;
    chave com o dia, a validade só limpa). Redis fora = {} — ninguém atinge o
    teto e a passada segue tentando, como antes."""
    dia = _agora_brt().strftime("%Y%m%d")
    out: dict[str, int] = {}
    try:
        for numero in numeros:
            chave = f"{_RECUSA_83955_PREFIXO}{dia}:{numero}"
            n = int(await redis.incr(chave))
            # Validade no 1º do dia — e reposta se ficou sem (processo caiu
            # entre os dois comandos): contador sem validade nunca some.
            if n == 1 or await redis.ttl(chave) < 0:
                await redis.expire(chave, _RECUSA_83955_TTL_S)
            out[numero] = n
    except Exception as exc:  # noqa: BLE001
        logger.warning("nf_sem_estoque_recusa_contador_falhou", erro=str(exc)[:200])
    return out


async def _avisar_recusa_83955(session, pedidos: dict[str, list[str]]) -> None:
    """Aviso Threema (grupo do sem estoque): o Bling recusou a 83955 até o
    teto do dia e o pedido saiu da fila automática com 'erro' no painel —
    alguém muda a situação à mão. Um aviso por pedido/dia. BEST-EFFORT.

    Quem recebe e o liga/desliga vêm de Cadastros › Envios Threema (tarefa 16,
    F1): desligado ou sem ninguém sai antes das marcas (`_pode_avisar`) — o
    pedido já saiu da fila com 'erro', então o aviso se perde."""
    if not pedidos:
        return
    if not await _pode_avisar(
        K.CONTROLE_ESTOQUE_NF_RECUSA_AGUARDANDO_CANCELAMENTO, session, repete=False
    ):
        return
    dia = _agora_brt().strftime("%Y%m%d")
    chave_de = {f"{_AVISO_RECUSA_83955_PREFIXO}{dia}:{n}": n for n in sorted(pedidos)}
    evento = "nf_sem_estoque_recusa_83955"
    marcas = await _marcar_hoje(list(chave_de), _RECUSA_83955_TTL_S, evento=evento)
    if not marcas:
        return
    novos = {chave_de[c]: pedidos[chave_de[c]] for c in marcas}

    async def _texto() -> str:
        return await _linhas_pedidos(
            session,
            novos,
            f"Estoque negativo — o Bling recusou Aguardando Cancelamento {_MAX_RECUSAS_83955}"
            " vezes hoje. O pedido saiu da fila automática (Erro no painel); mude a"
            " situação à mão:",
        )

    await _enviar_aviso(
        _texto,
        marcas,
        chave=K.CONTROLE_ESTOQUE_NF_RECUSA_AGUARDANDO_CANCELAMENTO,
        evento=evento,
        session=session,
    )


async def _pedidos_restricao(
    session, numeros: list[str]
) -> dict[str, list[str]]:
    """Pedidos que caem na restrição Shopee Apple→RJ.

    Olha TODOS os itens do pedido (não só item_index=0): um item Apple
    bloqueia o pedido inteiro. Retorna numero → nomes dos itens que casaram.
    """
    if not numeros:
        return {}
    rows = (
        await session.execute(
            select(BlingOrder.numero, BlingOrder.item_descricao)
            .join(StoreInfo, StoreInfo.bling_store_id == BlingOrder.loja)
            .where(
                BlingOrder.numero.in_(numeros),
                func.lower(StoreInfo.platform).in_(_RESTRICAO_PLATAFORMAS),
                func.upper(func.trim(BlingOrder.uf_destino)) == _RESTRICAO_UF,
                BlingOrder.item_descricao.is_not(None),
                or_(
                    *[
                        BlingOrder.item_descricao.ilike(f"%{kw}%")
                        for kw in _RESTRICAO_KEYWORDS
                    ]
                ),
            )
            .distinct()
            .order_by(BlingOrder.numero, BlingOrder.item_descricao)
        )
    ).all()
    restricao: dict[str, list[str]] = {}
    for numero, descricao in rows:
        itens = restricao.setdefault(numero, [])
        if descricao not in itens:
            itens.append(descricao)
    return restricao


def _brl(valor) -> str:
    """700 → "R$ 700,00" (formato BR pra mensagem de erro do painel)."""
    txt = f"{float(valor):,.2f}".replace(",", "_").replace(".", ",")
    return "R$ " + txt.replace("_", ".")


def _centro_norm(c) -> str:
    return str(c or "").strip().lower()


# M-676: os centros que a janela da Restrição deixa escolher (schemas.pricing.RESTRICAO_CENTROS).
# Item de outro centro (ex.: Insumos) não pode ser desmarcado: na Restrição, conta como marcado.
_CENTROS_DA_JANELA = frozenset({"celular", "eletro", "mala"})


def _centro_barra(c, marcados: set[str]) -> bool:
    """M-676: o item deste centro faz a Restrição barrar? Marcado, desconhecido (vazio) ou fora
    da janela (Insumos): sim. Só um centro da janela desmarcado libera."""
    n = _centro_norm(c)
    return n not in _CENTROS_DA_JANELA or n in marcados


def avaliar_restricao_loja(
    regras: list[dict],
    *,
    uf_destino: str | None,
    ufs_restricao: list[str] | None,
    valor_total,
    itens: list[tuple[str | None, str | None]],
    centros_restricao: Iterable[str] | None = None,
    centros_itens: list[str | None] | None = None,
) -> str | None:
    """Motivo do bloqueio pela restrição da loja. None = pode faturar.

    `ufs_restricao` = store_info.uf_restrictions (campo "Restrição" da tela
    Lojas) = as UFs pras quais a loja NÃO envia. `regras` = store_info.
    excecoes (lista JSONB, ver schemas.StoreExcecao) = o que PODE ir mesmo
    assim; casou uma exceção, LIBERA. `itens` = [(sku, nome), ...] de TODOS
    os itens do pedido. Tipos:
      - "valor":   libera se o valor total do pedido < regra["valor"];
      - "sku":     libera se algum item tem SKU da lista (exato, casefold);
      - "palavra": libera se o nome de algum item contém um dos termos.
    Loja sem Restrição, UF fora dela ou loja sem exceção válida cadastrada
    ficam inertes (nunca bloqueiam). Regras antigas ainda podem carregar
    "uf" — a chave é IGNORADA (a UF vem da Restrição). Defensivo com dados
    sujos (regra não-dict, valor não-numérico, termos vazios) — regra
    malformada é ignorada, nunca derruba o sweep.

    M-676 (Harry 09/12/2026): com `centros_itens` (o Centro de custo do
    cadastro de cada item do pedido, na ordem de `itens`), o pedido só é
    barrado se ALGUM item for de um centro de `centros_restricao`
    (store_info.restricao_centros: "celular", "eletro", "mala"); basta um
    item para barrar o pedido inteiro. Item de centro DESCONHECIDO (sem
    cadastro, código que não serve de chave) ou de centro que a janela não
    mostra (Insumos) conta como marcado — na dúvida barra, como antes da
    M-676: só desmarcar Celular, Eletro ou Mala libera. Pedido sem item
    lido barra pela UF, como antes. As
    exceções continuam liberando por cima (a de valor olha o pedido
    inteiro). Sem `centros_itens` (o agente de atendimento, a leitura do
    centro que falhou), vale a regra de antes: só a UF.
    """
    uf = (uf_destino or "").strip().upper()
    ufs = {
        str(u).strip().upper()
        for u in (ufs_restricao or [])
        if str(u).strip()
    }
    if not uf or uf not in ufs or not regras:
        return None
    if centros_itens:
        marcados = {_centro_norm(c) for c in (centros_restricao or []) if _centro_norm(c)}
        if not any(_centro_barra(c, marcados) for c in centros_itens):
            return None
    validas = 0
    detalhes: list[str] = []
    termos_livres: set[str] = set()
    for regra in regras:
        if not isinstance(regra, dict):
            continue
        tipo = regra.get("tipo")
        if tipo == "valor":
            try:
                limite = float(regra.get("valor"))
            except (TypeError, ValueError):
                continue
            validas += 1
            if valor_total is None or float(valor_total) < limite:
                return None
            detalhes.append(f"valor {_brl(valor_total)} >= {_brl(limite)}")
        elif tipo in ("sku", "palavra"):
            termos = [
                str(t).strip().lower()
                for t in (regra.get("termos") or [])
                if str(t).strip()
            ]
            if not termos:
                continue
            validas += 1
            termos_livres.update(termos)
            if tipo == "sku":
                alvo = set(termos)
                casou = any(
                    sku and sku.strip().lower() in alvo for sku, _ in itens
                )
            else:
                casou = any(
                    nome and any(t in nome.lower() for t in termos)
                    for _, nome in itens
                )
            if casou:
                return None
    if not validas:
        return None
    if termos_livres:
        detalhes.append(
            "nenhum item na exceção (" + ", ".join(sorted(termos_livres)) + ")"
        )
    motivo = f"Restrição da loja: não envia pro {uf}"
    if detalhes:
        motivo += " — " + "; ".join(detalhes)
    return motivo


async def _centros_dos_itens(session, skus: list[str]) -> dict[str, str | None] | None:
    """M-676: {código: Centro de custo do cadastro} numa leitura só (a conta
    única da Importação: o escolhido; vazio, o herdado). None = a leitura
    falhou: quem chama fica com a regra de antes (só a UF), nada cai."""
    chaves = sorted({(s or "").strip() for s in skus if (s or "").strip()})
    if not chaves:
        return {}
    from app.services.importacao_estoque import centros_de_custo

    try:
        async with session.begin_nested():
            return await centros_de_custo(session, chaves)
    except Exception as e:  # noqa: BLE001 — sem o centro, a regra de antes
        logger.warning("nf_auto.restricao_centro_falhou", erro=type(e).__name__)
        return None


async def _pedidos_restricao_loja(
    session, numeros: list[str]
) -> dict[str, str]:
    """Pedidos bloqueados pela restrição de UF da loja (store_info).

    Só olha pedidos de loja COM exceções cadastradas (filtro no WHERE — loja
    com Restrição e sem exceção nenhuma fica inerte); a avaliação em si é da
    `avaliar_restricao_loja` (pura). `valorbase` = valor total do pedido,
    replicado em todas as linhas do mesmo bling_id. Retorna numero → motivo.
    M-676: o Centro de custo de cada item vem do cadastro do produto
    (`importacao_estoque.centros_de_custo`, uma leitura só, e só dos pedidos
    para UF restrita); se a leitura falhar, vale a regra de antes (só a UF).
    """
    if not numeros:
        return {}
    rows = (
        await session.execute(
            select(
                BlingOrder.numero,
                BlingOrder.uf_destino,
                BlingOrder.valorbase,
                BlingOrder.item_codigo,
                BlingOrder.item_descricao,
                StoreInfo.excecoes,
                StoreInfo.uf_restrictions,
                StoreInfo.restricao_centros,
            )
            .join(StoreInfo, StoreInfo.bling_store_id == BlingOrder.loja)
            .where(
                BlingOrder.numero.in_(numeros),
                StoreInfo.excecoes.is_not(None),
            )
            .order_by(BlingOrder.numero, BlingOrder.item_index)
        )
    ).all()
    por_pedido: dict[str, dict] = {}
    for numero, uf, valor, sku, descricao, regras, ufs_restricao, centros in rows:
        info = por_pedido.setdefault(
            numero,
            {
                "uf": uf,
                "valor": valor,
                "regras": regras,
                "ufs_restricao": ufs_restricao,
                "centros": centros,
                "itens": [],
            },
        )
        info["itens"].append((sku, descricao))
    centro_de = await _centros_dos_itens(
        session,
        [
            sku
            for info in por_pedido.values()
            if (info["uf"] or "").strip().upper()
            in {str(u).strip().upper() for u in (info["ufs_restricao"] or [])}
            for sku, _ in info["itens"]
        ],
    )
    bloqueio: dict[str, str] = {}
    for numero, info in por_pedido.items():
        motivo = avaliar_restricao_loja(
            info["regras"] or [],
            uf_destino=info["uf"],
            ufs_restricao=info["ufs_restricao"],
            valor_total=info["valor"],
            itens=info["itens"],
            centros_restricao=info["centros"],
            centros_itens=(
                None
                if centro_de is None
                else [centro_de.get((sku or "").strip()) for sku, _ in info["itens"]]
            ),
        )
        if motivo:
            bloqueio[numero] = motivo
    return bloqueio


async def _candidatos_trava_ml(session) -> list[str]:
    """Pedidos ML "Em aberto" (janela de 7 dias) de loja ativa com Restrição
    e Exceções, ainda sem status_faturamento e fora da fila. Quem decide se
    barra é a `_pedidos_restricao_loja` (UF + exceções)."""
    cutoff = datetime.now(UTC) - _CANDIDATE_WINDOW
    numeros = (
        await session.execute(
            select(BlingOrder.numero)
            .join(StoreInfo, StoreInfo.bling_store_id == BlingOrder.loja)
            .where(
                BlingOrder.situacao == _SITUACAO_EM_ABERTO,
                BlingOrder.item_index == 0,
                BlingOrder.numero.is_not(None),
                BlingOrder.data >= cutoff,
                func.lower(StoreInfo.platform).in_(_TRAVA_ML_PLATAFORMAS),
                StoreInfo.archived_at.is_(None),
                StoreInfo.excecoes.is_not(None),
                StoreInfo.uf_restrictions.is_not(None),
            )
            .distinct()
            .order_by(BlingOrder.numero)
        )
    ).scalars().all()
    if not numeros:
        return []
    ja_tratados = set(
        (
            await session.execute(
                select(NfFaturamento.pedido_bling).where(
                    NfFaturamento.pedido_bling.in_(numeros),
                    NfFaturamento.status_faturamento.is_not(None),
                )
            )
        ).scalars().all()
    )
    from app.routers.nf import _em_fila

    em_fila = await _em_fila(session, "import_avulsa")
    return [n for n in numeros if n not in ja_tratados and n not in em_fila]


async def _travar_ml(session) -> int:
    """Passo da trava do ML (ver `_TRAVA_ML_PLATAFORMAS`). Devolve quantos
    pedidos foram pra Aguardando Cancelamento nesta passada.

    Mesma mecânica da restrição por loja do sweep: obs "restrição" (GET→PUT)
    ANTES do PATCH 83955. Só marca 'restricao' no painel quem o Bling ACEITOU
    (o espelho na bling_orders só muda no sucesso): se o PATCH falhar, o
    pedido segue "Em aberto" e a próxima passada tenta de novo — no ML
    ninguém mais segura o pedido, então não dá pra desistir na 1ª falha. A
    obs não duplica (linha idêntica do dia é idempotente).
    """
    from app.routers.nf import (
        _SITUACAO_AGUARDANDO_CANCELAMENTO,
        _marcar_aguardando_cancelamento,
        _marcar_faturamento,
    )

    numeros = await _candidatos_trava_ml(session)
    bloqueio = await _pedidos_restricao_loja(session, numeros) if numeros else {}
    if not bloqueio:
        return 0
    bloqueio = dict(list(bloqueio.items())[:_MAX_POR_TICK])
    await _escrever_observacao_restricao(session, list(bloqueio))
    await _marcar_aguardando_cancelamento(session, list(bloqueio))
    travados = set(
        (
            await session.execute(
                select(BlingOrder.numero).where(
                    BlingOrder.numero.in_(list(bloqueio)),
                    BlingOrder.situacao == str(_SITUACAO_AGUARDANDO_CANCELAMENTO),
                )
            )
        ).scalars().all()
    )
    for numero, motivo in bloqueio.items():
        if numero in travados:
            await _marcar_faturamento(
                session, [numero], status_txt="restricao", erro=motivo
            )
    falharam = sorted(set(bloqueio) - travados)
    if falharam:
        logger.warning("nf_auto_enfileirar_trava_ml_pendente", pedidos=falharam)
    if travados:
        logger.info(
            "nf_auto_enfileirar_restricao_ml",
            pedidos={n: m for n, m in bloqueio.items() if n in travados},
        )
    return len(travados)


def observacao_sem_estoque(skus: list[str]) -> str:
    """Recado nas Observações do pedido segurado por falta de estoque (Vinicius
    13/10: "faz o sem estoque escrever também") — mesmo texto do badge."""
    return "Sem estoque — saldo negativo: " + ", ".join(skus)


# M-1009: quanto o recado espera a linha do pedido presa por outra transação (o botão manual, o
# Enfileirar) antes de desistir (só log): o PUT das Observações e o 83955 não ficam esperando.
_RECADO_ESPERA = "2s"


async def gravar_recado(session, textos: dict[str, str]) -> None:
    """M-1009 (Prévia 177): o recado da nota de cada pedido (`textos[numero]`, o mesmo das
    Observações) gravado no DaVinci, em `nf_faturamento.recado` e `recado_em`.

    Um INSERT … ON CONFLICT (pedido_bling) que só grava o recado e a hora: não mexe em status_*,
    erro_* nem no `updated_at` (o ON CONFLICT não roda o `onupdate` do model), que o recuperador,
    a "nota em emissão" e a marca velha do Atendimento leem. A linha nova nasce com os status
    nulos e o pedido segue candidato (como `routers/nf._anotar_estoque_venda`)."""
    from uuid import uuid4

    from sqlalchemy.dialects.postgresql import insert as pg_insert

    if not textos:
        return
    agora = datetime.now(UTC)
    stmt = pg_insert(NfFaturamento).values(
        [
            {"id": uuid4(), "pedido_bling": numero, "recado": texto, "recado_em": agora}
            for numero, texto in textos.items()
        ]
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[NfFaturamento.pedido_bling],
        set_={"recado": stmt.excluded.recado, "recado_em": stmt.excluded.recado_em},
    )
    await session.execute(stmt)


async def escrever_observacoes(session, textos: dict[str, str], *, evento: str) -> None:
    """Escreve `textos[numero]` nas Observações do pedido no Bling (linha
    datada no topo, sem apagar o que já estava).

    A API v3 não tem endpoint de Ocorrência (404 nos caminhos candidatos) —
    o usuário escolheu as Observações. Reusa o round-trip já validado da
    Mensagem Bling (GET → compose → sanitiza → PUT). BEST-EFFORT por pedido:
    falha só loga (`<evento>_falhou`), nunca segura o bloqueio (a situação muda
    mesmo assim). Chamar ANTES do PATCH de situação — o PUT leva o body
    inteiro e um GET stale reverteria o 83955.

    M-1009: antes do Bling, o mesmo recado vai ao DaVinci (`gravar_recado`, num savepoint, com no
    máximo 2 s de espera pela linha presa; a falha só loga e o PUT segue). Com
    NF_RECADO_NAS_OBSERVACOES desligada, fica só no DaVinci: sem GET nem PUT (log
    `<evento>_so_davinci`). Nasce ligada: as Observações seguem de reserva.
    """
    from app.services.logistica_bling import (
        build_observacoes_put_body,
        compose_observacoes,
    )

    numeros = list(textos)
    if not numeros:
        return
    try:
        async with session.begin_nested():
            # Espera no máximo _RECADO_ESPERA pela linha presa; depois volta o limite de antes
            # (set_config local: com erro, o savepoint desfaz a troca sozinho).
            antes = await session.scalar(text("SELECT current_setting('lock_timeout')"))
            await session.execute(
                text("SELECT set_config('lock_timeout', :v, true)"), {"v": _RECADO_ESPERA}
            )
            await gravar_recado(session, textos)
            await session.execute(text("SELECT set_config('lock_timeout', :v, true)"), {"v": antes})
    except Exception as exc:  # noqa: BLE001 - o recado no DaVinci nunca segura as Observações
        logger.warning(f"{evento}_recado_falhou", pedidos=numeros, erro=type(exc).__name__)
    if not get_settings().nf_recado_nas_observacoes:
        logger.info(f"{evento}_so_davinci", pedidos=numeros)
        return
    client = await nf_emissao_gerar._bling_client_opt(session)
    if client is None:
        logger.warning(f"{evento}_sem_bling", pedidos=numeros)
        return
    bling_ids = dict(
        (
            await session.execute(
                select(BlingOrder.numero, func.max(BlingOrder.bling_id))
                .where(BlingOrder.numero.in_(numeros))
                .group_by(BlingOrder.numero)
            )
        ).all()
    )
    for numero in numeros:
        bling_id = bling_ids.get(numero)
        if not bling_id:
            logger.warning(f"{evento}_sem_bling_id", pedido=numero)
            continue
        try:
            order = await client.get_order(int(bling_id))
            novo = compose_observacoes(order.get("observacoes"), textos[numero])
            if novo != (order.get("observacoes") or ""):
                body = build_observacoes_put_body(order, novo)
                await client.update_order(int(bling_id), body)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"{evento}_falhou", pedido=numero, erro=str(exc))


async def _escrever_observacao_restricao(
    session, numeros: list[str]
) -> None:
    """Escreve "restrição" nas Observações do pedido no Bling."""
    await escrever_observacoes(
        session,
        dict.fromkeys(numeros, _RESTRICAO_OBSERVACAO),
        evento="nf_restricao_observacao",
    )


async def _candidatos(
    session, *, limite: int | None = _MAX_POR_TICK, pular_adiados: bool = True
) -> list[str]:
    """Pedidos elegíveis pro sweep, já deduplicados contra fila e histórico.

    Elegível = "Em aberto" (6), loja ativa COM faturador atribuído, dentro
    da janela de 7 dias, e a LOJA emitindo neste instante (`loja_emite_agora`
    — horário da tela Lojas). ML/Amazon ainda dependem da flag mestre
    `nf_auto_ml_amazon`. `item_index==0` porque bling_orders tem uma linha
    por item. Dedupe duplo: comando ativo na fila OU qualquer
    status_faturamento já registrado (tentativa única); na Temu, também quem já
    tem etiqueta do fluxo manual (`_temu_feitos_a_mao`). `limite=None` = todos
    (sem o teto do tick). `pular_adiados`: fora quem o sem estoque adiou há
    menos de `_PULAR_ADIADO_S` (sem leitura / dúvida) — senão os adiados de
    número menor tomam as vagas do tick e o pedido novo nunca entra.
    """
    cutoff = datetime.now(UTC) - _CANDIDATE_WINDOW
    # Flags: sem nenhuma, o sweep segue com Shopee/TikTok/Temu; `nf_auto_ml`
    # soma o ML; `nf_auto_ml_amazon` (mestre) soma ML e Amazon;
    # `nf_auto_temu=false` tira a Temu (chave de emergência).
    plataformas = plataformas_do_sweep()
    rows = (
        await session.execute(
            select(
                BlingOrder.numero,
                func.lower(StoreInfo.platform),
                func.lower(func.coalesce(NfImpressao.tipo, "")),
                StoreInfo.etiqueta_horarios,
                StoreInfo.etiqueta_sabado_horario,
                StoreInfo.etiqueta_sabado_tags,
            )
            .join(StoreInfo, StoreInfo.bling_store_id == BlingOrder.loja)
            .join(
                NfImpressao,
                NfImpressao.id == StoreInfo.nf_impressao_id,
                isouter=True,
            )
            .where(
                BlingOrder.situacao == _SITUACAO_EM_ABERTO,
                BlingOrder.item_index == 0,
                BlingOrder.numero.is_not(None),
                BlingOrder.loja.is_not(None),
                BlingOrder.data >= cutoff,
                func.lower(StoreInfo.platform).in_(plataformas),
                StoreInfo.archived_at.is_(None),
                StoreInfo.nf_faturador_id.is_not(None),
            )
            .distinct()
            .order_by(BlingOrder.numero)
        )
    ).all()

    agora = _agora_brt()
    numeros: list[str] = []
    temu: list[str] = []
    # Sábado da agência: guarda os estoques marcados da loja pra filtrar os
    # itens depois (numero → tags).
    sabado: dict[str, set[str]] = {}
    for numero, plataforma, impressao, horarios, sab_hora, sab_tags in rows:
        if not loja_emite_agora(
            plataforma=plataforma,
            impressao=impressao,
            etiqueta_horarios=horarios,
            sabado_horario=sab_hora,
            agora=agora,
        ):
            continue
        numeros.append(numero)
        if plataforma == "temu":
            temu.append(numero)
        if (
            plataforma == "ml"
            and impressao != "correios"
            and agora.weekday() == _DIA_SABADO
        ):
            sabado[numero] = tags_de(sab_tags)
    if sabado:
        numeros = await _filtra_estoques_do_sabado(session, numeros, sabado)
    if not numeros:
        return []
    ja_tratados = set(
        (
            await session.execute(
                select(NfFaturamento.pedido_bling).where(
                    NfFaturamento.pedido_bling.in_(numeros),
                    NfFaturamento.status_faturamento.is_not(None),
                )
            )
        ).scalars().all()
    )
    from app.routers.nf import _em_fila

    em_fila = await _em_fila(session, "import_avulsa")
    numeros = [n for n in numeros if n not in ja_tratados and n not in em_fila]
    # Temu feito à mão antes do automático (avulso + etiqueta): fora, senão
    # sai a 2ª NF. Só a Temu — nas outras a etiqueta à parte tem outros usos.
    restam = set(numeros)
    temu_a_mao = await _temu_feitos_a_mao(session, [n for n in temu if n in restam])
    if temu_a_mao:
        logger.info("nf_auto_enfileirar_temu_feito_a_mao", pedidos=sorted(temu_a_mao))
        numeros = [n for n in numeros if n not in temu_a_mao]
    # O brinde do pedido não pago (05/11/2026): com a oferta enviada e sem decisão,
    # o pedido espera o botão por até 12 h. Como o adiado, é espera (`pular_adiados`):
    # os avisos ainda o contam como candidato, ele volta sozinho e não toma vaga.
    if pular_adiados and numeros:
        segurados = await _segurados_pelo_brinde(session, numeros)
        if segurados:
            logger.info("nf_auto_enfileirar_brinde_segurados", pedidos=sorted(segurados))
            numeros = [n for n in numeros if n not in segurados]
    if pular_adiados and numeros:
        recentes = await _adiados_recentes(numeros)
        if recentes:
            logger.info("nf_auto_enfileirar_adiados_pulados", pedidos=sorted(recentes))
            numeros = [n for n in numeros if n not in recentes]
    return numeros[:limite]


async def _plataforma_dos_comandos(session, cmds) -> dict:
    """id do comando → plataforma, pelo 1º pedido (loja do Bling → store_info) —
    a mesma regra do /agent/lease (o gerador nunca mistura plataformas, então o
    1º pedido vale pelo comando). Sem loja resolvível = None."""
    primeiros = {cmd.id: str(cmd.numeros[0]) for cmd in cmds if cmd.numeros}
    if not primeiros:
        return {}
    rows = (
        await session.execute(
            select(BlingOrder.numero, func.lower(func.trim(StoreInfo.platform)))
            .join(StoreInfo, StoreInfo.bling_store_id == BlingOrder.loja)
            .where(BlingOrder.numero.in_(set(primeiros.values())))
        )
    ).all()
    por_numero: dict[str, str | None] = {}
    for numero, plataforma in rows:
        por_numero.setdefault(numero, plataforma)
    return {cid: por_numero.get(numero) for cid, numero in primeiros.items()}


async def _temu_feitos_a_mao(session, numeros: list[str]) -> set[str]:
    """Pedidos Temu que JÁ passaram pelo fluxo manual: etiqueta marcada no
    nf_faturamento (`_etq_manual_marcar.py`, lote) ou guardada no
    nf_etiqueta_arquivo, sem `status_faturamento`. O avulso manual não deixa
    rastro no banco, então a etiqueta é o sinal de que a NF já saiu — se o
    PATCH pra 21 falhou, o pedido segue em 6 e o sweep emitiria a 2ª NF. No
    automático isso não acontece: o `status_faturamento` nasce no enfileirar,
    antes de qualquer etiqueta.

    21/11 (revisão antes de publicar): a NF que o coletor já casou no nf_nota
    também tira o pedido — avulso manual cuja etiqueta da Anjun se perdeu no
    passe em lote (nunca subiu) não deixava sinal nenhum e ganharia a 2ª NF."""
    if not numeros:
        return set()
    com_nota = (
        await session.execute(
            select(NfNota.pedido_bling).where(NfNota.pedido_bling.in_(numeros))
        )
    ).scalars().all()
    com_status = (
        await session.execute(
            select(NfFaturamento.pedido_bling).where(
                NfFaturamento.pedido_bling.in_(numeros),
                NfFaturamento.status_etiqueta.is_not(None),
            )
        )
    ).scalars().all()
    com_arquivo = (
        await session.execute(
            select(NfEtiquetaArquivo.pedido_bling).where(
                NfEtiquetaArquivo.pedido_bling.in_(numeros)
            )
        )
    ).scalars().all()
    return set(com_status) | set(com_arquivo) | set(com_nota)


async def _segurados_pelo_brinde(session, numeros: list[str]) -> set[str]:
    """Quem a oferta do brinde segura agora. Erro = ninguém: nunca derruba nem trava o
    sweep (savepoint; a tabela pode ainda não existir no deploy antes do alembic)."""
    try:
        from app.services.atendimento.brinde import segurados_pela_oferta

        async with session.begin_nested():
            return await segurados_pela_oferta(session, numeros)
    except Exception:  # noqa: BLE001
        logger.exception("nf_auto_enfileirar_brinde_trava_falhou")
        return set()


async def _conferir_cep_loja(session, numeros: list[str], summary: dict) -> list[str]:
    """1d) CEP da loja × CEP do Bling (dono, 30/11/2026 — pedido 311099: o
    cliente mudou o endereço na Shopee depois da compra, o Bling ficou com o
    CEP antigo e a NF sairia com ele). Devolve `numeros` sem os que não podem
    entrar agora:
      • segurados — CEP da entrega (lido pelo shipment check) CONHECIDO e
        diferente do Bling: sem marca (nem 'erro', nem 83955); a passada
        seguinte confere de novo e, com o Bling corrigido, enfileira sozinha.
        Um aviso no sino por pedido (dedupe);
      • esperando — ML/Shopee recém-chegado que o shipment check ainda não leu
        (sem prazo e sem CEP): espera a leitura (cep_loja.conferir_nf).
    Roda sobre TODOS os candidatos, ANTES do corte das vagas do tick (revisão
    de 30/11): o segurado pode ficar até os 7 dias da janela e, como o adiado e
    o brinde, não toma a vaga dos novos — os avisos continuam saindo e a
    conferência, a cada passada. Também vem antes das restrições e da
    prioridade: com o endereço do Bling errado, a UF que elas olham também
    está. CEP desconhecido passa, como antes. Falha aqui nunca trava a NF."""
    if not numeros or not getattr(get_settings(), "nf_segurar_cep_loja", True):
        return numeros
    try:
        async with session.begin_nested():
            conf = await cep_loja.conferir_nf(session, numeros, datetime.now(UTC))
    except Exception:  # noqa: BLE001
        logger.exception("nf_auto_enfileirar_cep_loja_falhou")
        return numeros
    if conf.segurados:
        # Só os números no log — os CEPs ficam no aviso.
        summary["segurados_cep"] = len(conf.segurados)
        logger.info("nf_auto_enfileirar_cep_diferente", pedidos=sorted(conf.segurados))
        avisados = await cep_loja.avisar_segurados(session, conf.segurados.values())
        if avisados:
            summary["avisos_cep"] = avisados
    if conf.esperando:
        summary["esperando_cep"] = len(conf.esperando)
        logger.info("nf_auto_enfileirar_esperando_cep", pedidos=sorted(conf.esperando))
    fora = set(conf.segurados) | conf.esperando
    return [n for n in numeros if n not in fora]


async def _adiados_recentes(numeros: list[str]) -> set[str]:
    """Quem o sem estoque adiou há menos de `_PULAR_ADIADO_S`. Redis fora =
    ninguém (o sweep segue como antes, só sem o pulo)."""
    agora = _agora_ts()
    try:
        valores = await redis.mget([f"{_PULAR_ADIADO_PREFIXO}{n}" for n in numeros])
    except Exception as exc:  # noqa: BLE001
        logger.warning("nf_sem_estoque_pular_leitura_falhou", erro=str(exc)[:200])
        return set()
    out: set[str] = set()
    for numero, valor in zip(numeros, valores, strict=False):
        try:
            if valor is not None and agora - float(valor) < _PULAR_ADIADO_S:
                out.add(numero)
        except (TypeError, ValueError):
            continue
    return out


async def marcar_adiados(numeros: Iterable[str]) -> None:
    """Marca "adiado agora": o `_candidatos` pula estes por `_PULAR_ADIADO_S`.
    BEST-EFFORT (Redis fora = sem pulo)."""
    numeros = sorted(set(numeros))
    if not numeros:
        return
    agora = f"{_agora_ts():.0f}"
    try:
        for n in numeros:
            await redis.set(f"{_PULAR_ADIADO_PREFIXO}{n}", agora, ex=_PULAR_ADIADO_S)
    except Exception as exc:  # noqa: BLE001
        logger.warning("nf_sem_estoque_pular_marca_falhou", erro=str(exc)[:200])


async def relogio_adiamento(
    motivo: str, adiar: list[str], *, zerar: Iterable[str] = ()
) -> dict[str, float] | None:
    """numero → segundos desde o 1º adiamento por `motivo` ("duvida" /
    "sem_leitura"); quem não tinha relógio começa agora (0). `zerar`: pedidos
    que saíram desse adiamento (o relógio recomeça se voltarem). None = Redis
    fora — quem chama segue adiando, sem prazo (nunca decide no escuro)."""
    agora = _agora_ts()
    zerar = sorted(set(zerar))

    def _chave(n: str) -> str:
        return f"{_ADIADO_DESDE_PREFIXO}{motivo}:{n}"

    try:
        if zerar:
            await redis.delete(*[_chave(n) for n in zerar])
        if not adiar:
            return {}
        for n in adiar:
            await redis.set(_chave(n), f"{agora:.0f}", nx=True, ex=_ADIADO_DESDE_TTL_S)
        valores = await redis.mget([_chave(n) for n in adiar])
    except Exception as exc:  # noqa: BLE001
        logger.warning("nf_sem_estoque_relogio_falhou", motivo=motivo, erro=str(exc)[:200])
        return None
    out: dict[str, float] = {}
    for n, valor in zip(adiar, valores, strict=False):
        try:
            out[n] = max(0.0, agora - float(valor)) if valor is not None else 0.0
        except (TypeError, ValueError):
            out[n] = 0.0
    return out


async def _filtra_estoques_do_sabado(
    session, numeros: list[str], sabado: dict[str, set[str]]
) -> list[str]:
    """Tira do sábado da agência os pedidos fora dos estoques marcados.

    `sabado` é numero → tags da loja; pedido que não está no dict (correios,
    outra plataforma, dia útil) passa direto.
    """
    rows = (
        await session.execute(
            # o código com o armazém que a reserva escolheu para o item que chegou sem ele
            select(BlingOrder.numero, pedido_armazem.codigo_de_saida_sql()).where(
                BlingOrder.numero.in_(list(sabado))
            )
        )
    ).all()
    skus: dict[str, list[str | None]] = {}
    for numero, sku in rows:
        skus.setdefault(numero, []).append(sku)
    manter: list[str] = []
    do_centro = await z_do_centro(session)
    for numero in numeros:
        tags = sabado.get(numero)
        if tags is None or pedido_sai_no_sabado(skus.get(numero, []), tags, do_centro):
            manter.append(numero)
    return manter
