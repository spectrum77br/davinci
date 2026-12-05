# ruff: noqa: S608
"""Auto-hold da Margem: pendente "Em aberto" vira Aguardando Cancelamento.

Pedido do dono (21/08): "todo pedido que cair em margem pendente para
analisar, já deve mudar automaticamente no bling para aguardando
cancelamento, e escrever na descrição". Ou seja: a linha caiu na aba
Pendentes da Margem e o pedido AINDA está "Em aberto" (situação 6) → o robô
segura o pedido no Bling (situação 83955, que o tira das filas de
etiqueta/NF) e deixa um recado datado nas Observações com o motivo. A
decisão continua humana: a linha PERMANECE na aba Pendentes (a listagem abre
exceção pros segurados — ver o filtro em routers/margens.py) e os botões de
sempre resolvem — Aprovar devolve o pedido pro fluxo (direto para Em aberto
desde o M-174; recusada a direta, Atendido → Em aberto), Reprovar confirma o
cancelamento.

Por que só situação 6: é a janela pré-etiqueta — a mesma trava do botão
Reprovar. Pedido que já andou (Atendido, Em digitação = etiqueta enviada
[21; 83965 "Enviado Etiqueta" é o legado], ...) não é segurado. E o motivo
"frete" fica de fora porque a própria listagem da Margem o exclui (NOT
_ATTENTION_FRETE_SQL): frete só se conhece depois do envio, não há o que
segurar. ML/Shopee/TikTok nunca entram por saldo (01/09):
o saldo da plataforma é a fonte da verdade. Enquanto o líquido real não
sincroniza, a linha fica "aguardando saldo da plataforma" SÓ na aba
(_ATTENTION_SALDO_AGUARDANDO_SQL, 01/09 à noite — sem margem oficial, nada
aprova às cegas); o robô NÃO segura por esse motivo: o WHERE de
_candidatos_sql o exclui explicitamente, como faz com o frete. Antes o robô
chegou a segurar 13 pedidos saudáveis num só dia por "saldo divergente" de
centavos ou por líquido que ainda nem tinha sincronizado; a divergência
segue isenta na origem (_ATTENTION_SALDO_SQL exclui as confiáveis). Margem
baixa continua segurando ML/Shopee/TikTok normalmente — ela só existe com o
líquido real presente (nunca vem de projeção).

AMAZON SEM REPASSE (Vinicius, 15/09): a Amazon só publica as taxas 3-4 dias
DEPOIS do envio, então em triagem o líquido real de um pedido Amazon nunca
existe — todo pedido Amazon era segurado por "aguardando saldo da
plataforma" e liberado na mão (13 em 8 dias; caso 297371). Agora líquido
NULL não é pendência na Amazon: a margem oficial dos gatilhos
(routers/margens._MARGEM_OFICIAL_SQL) cai na âncora Bling (valor_base −
frete − taxa + reembolso, sobre o custo) — saudável passa sem hold, abaixo
da mínima reprova direto como em qualquer plataforma (desde 02/12/2026: segura
para análise e pergunta no Threema, como em qualquer plataforma — ver "SEGURA E
PERGUNTA"). Divergência com repasse real presente segue segurando.

Ordem das escritas por pedido: Observações primeiro (GET → compose → PUT,
a mesma caneta do fluxo Logística — preserva o texto existente e não duplica
a linha do dia), situação depois. Se um passo falhar por erro transiente
(rede, 5xx, 429), o pedido fica como está e o próximo tick (cron 30min /
botão) tenta de novo; um pedido com erro não derruba os demais. EXCEÇÃO: se o
Bling recusar o PUT das Observações com 4xx, é validação da VENDA — o PUT
reenvia o pedido inteiro e o Bling revalida tudo (caso real 291676: erro 67,
"saldo de estoque insuficiente" num dos itens; retry nunca resolveria) — aí o
recado fica de fora (logado com o corpo do erro) e o hold SEGUE para a
situação, que usa endpoint dedicado e não revalida a venda. Segurar o pedido
é o essencial; o recado é acessório. `mudado_por=None` na auditoria = ação do
robô.

Espelhos locais atualizados na hora (bling_orders + snapshot
verificar_margem): situacao='83955' e bling_status_margem='Pendente'. O
'Pendente' GRAVADO é o pino que (a) mantém a linha na aba mesmo em 83955,
(b) impede re-hold depois de um Aprovar (status vira 'Aprovado') e (c)
distingue dos 83955 do controle de estoque (status NULL → seguem fora da
Margem, e fora do aviso Threema de estoque, que filtra pelos seus próprios
marcados).

MARGEM ABAIXO DA MÍNIMA REPROVA DIRETO (11/09/2026 — SUBSTITUÍDA em
02/12/2026, ver "SEGURA E PERGUNTA" abaixo; o texto fica como histórico:
"margem 16 e mínimo
18, nesse caso ele teria que reprovar o pedido automático" — antes, desde
02/09, só a margem NEGATIVA reprovava e a baixa positiva virava 'Pendente'
pra análise humana): toda linha com o gatilho de margem baixa ativo
(marketplace_margem < margem_minima, sem Condição Especial) grava o pino
'Reprovado' em vez de 'Pendente' — mesmos passos no Bling (recado + 83955),
mas a linha SAI da aba Pendentes (igual ao Reprovar no clique) e o aviso
Threema já diz "reprovado automaticamente", com o link de aprovar pelo
celular pra desfazer. O pino 'Pendente' (segurar sem reprovar) fica só pros
outros gatilhos: saldo divergente e 'Pendente' gravado na mão. O resgate:
link do aviso, ou "Buscar pedido" na aba (o lookup não filtra situação) —
Aprovar solta o pedido no Bling nos dois caminhos (exceção do segurado em
routers/margens._apply_bling_decision_by_pedido cobre 'Pendente' E
'Reprovado').

MARGEM ABAIXO DA MÍNIMA SEGURA E PERGUNTA (02/12/2026, decisão do dono:
"precisamos remover essas regra de reprovar automaticamente" + "segura para
analise, mas manda mensagem no threema perguntando se é para reprovar ou
aprovar igual já faz"): o robô NÃO reprova mais sozinho. A margem baixa
(marketplace_margem < margem_minima, sem Condição Especial) faz os mesmos
passos no Bling (recado nas Observações + 83955), mas o pino gravado é
'Pendente' — o mesmo dos outros gatilhos —, então a linha FICA na aba
Pendentes até uma pessoa Aprovar ou Reprovar. O recado diz "pedido segurado
para análise (margem X% abaixo da mínima Y%)", nunca "reprovado
automaticamente". Por quê: o robô julga com o repasse provisório de 30 min
depois da venda (caso 297400) e reprovava venda boa; a decisão de cancelar
volta pra pessoa.
- O aviso do Threema (`margem.pedido_segurado`, mesma lista de Cadastros ›
  Envios Threema, mesmos modos ligado/silencioso/desligado) PERGUNTA:
  "pedido segurado — aprovar?", só com o link de aprovar. O de reprovar saiu
  da mensagem em 04/12/2026 (dono: "tira a opção de reprovar"): reprovar é só
  na aba Margem. A rota /api/reprovar continua no ar para os avisos já
  enviados (valem 7 dias).
- A auditoria do hold por margem baixa ganha a linha acao='status' → 'Pendente'
  (origem 'margens_auto', autor NULL), no lugar da antiga → 'Reprovado': é a
  marca de "segurado por MARGEM" (o hold por saldo divergente não a grava e
  segue igual) que a reavaliação de hora em hora usa pra também revisitar
  esses pedidos e soltá-los quando a margem oficial passar.
- Saldo divergente, margem > 60% (só alerta), exclusões de frete e de
  "aguardando saldo", regra da Amazon, Condição Especial, a conferência da
  situação ao vivo, as ocorrências de falha na Ouvidoria e os modos do robô
  NÃO mudam. Os pedidos que o robô já tinha reprovado ficam como estão (nada
  é migrado) e continuam sendo reavaliados.
- O contador `reprovados` do `run` fica no retorno (sempre 0) pra quem lê os
  contadores (o "atualizar" da aba, logs) não quebrar.

ITEM SEM MÍNIMA NÃO É LIBERADO (M-506, 05/12/2026 — o dono: "Não liberar e
informar o porquê não está liberando"): o item sem categoria de venda, sem
conta ligada em Tabela de Preços › Contas ou com a Margem mínima da conta vazia
é margem baixa com QUALQUER margem, inclusive vazia (routers/margens.
_ATTENTION_MARGEM_SQL): o robô segura como a margem baixa de sempre (pino
'Pendente', auditoria de status) e a reavaliação não o solta (continua margem
baixa, ou sem margem conhecida). Linha só "aguardando saldo" que tem esse
motivo também é segurada. O recado e o Threema dizem o porquê depois da margem,
no mesmo parêntese: "(margem 44%; loja X sem conta ligada em Tabela de Preços ›
Contas para a categoria Celular › robusto)" e "Margem: 44% (loja ...)". O
"Motivo:" do Threema, do Informar e do Vigia e o rodapé dizem "item sem margem
mínima" (não "abaixo do mínimo": ele não tem mínima); com item abaixo da mínima
no mesmo pedido, os dois.

MARGEM FORA DO NORMAL (> 60%) SÓ AVISA (Eduardo 02/09): margem alta demais
costuma ser custo errado no cadastro — o mesmo tick manda UM alerta por
pedido no Threema (destinatários do margem_auto) e não toca no pedido.
Dedup pela auditoria (margem_audit, acao='alerta_margem_alta'), gravada só
depois de pelo menos um envio bem-sucedido — Threema fora do ar → tenta de
novo no próximo tick.

REAVALIAÇÃO DOS REPROVADOS PELO ROBÔ (Vinicius, 16/09/2026 — caso 297400):
o robô reprova 30 min depois de o pedido entrar, com o repasse que a
plataforma informava NAQUELE instante. Na Shopee esse número é provisório:
o 297400 (Hotwav, Condição Especial ≥16% vigente) foi reprovado às 14:17 com
margem < 16% e horas depois o escrow subiu pra R$ 585,07 (17,1%) — os 13
pedidos irmãos do mesmo produto passaram pela condição; só ele ficou preso,
porque nada revisitava um 'Reprovado'. Decisão: NÃO mexer na reprovação
imediata (regra de 11/09), mas o robô passa a REAVALIAR, de hora em hora
(cron `margem_reavaliar_reprovados`), os pedidos que ELE reprovou, que ainda
estão em Aguardando Cancelamento e cuja reprovação tem mais de
REAVALIACAO_IDADE_MINIMA. Antes de julgar, rebusca o financeiro do pedido na
plataforma e refresca o snapshot (`_atualizar_financeiro`), pra não depender
do re-sync de hora em hora. Se a margem oficial agora passa (mínima OU
Condição Especial) e nada mais pende → libera como o botão Aprovar (recado nas
Observações, 83955 → Em aberto — direto desde o M-174, ou → Atendido → Em
aberto se a direta for recusada —, pino 'Aprovado', auditoria do robô)
e avisa no Threema (`margem_auto`). Se passa mas sobrou saldo divergente →
só troca o pino pra 'Pendente' (fica segurado, volta pra aba pra alguém
decidir). Se continua baixa ou sem margem conhecida → não faz nada e não
avisa. Reprovação/aprovação feita por PESSOA nunca é reavaliada
(bling_orders.aprovado_por preenchido ou auditoria humana posterior), e o
robô nunca aprova só localmente: se o Bling recusar a situação, o pedido fica
como está e a próxima hora tenta de novo.
DESDE 02/12/2026 a mesma revisão também olha os pedidos que o robô SEGUROU
por margem baixa (pino 'Pendente' + auditoria acao='status' → 'Pendente' do
robô, ainda em 83955, sem decisão de pessoa): margem oficial passou (mínima
OU Condição Especial) e nada mais pende → libera como o Aprovar e avisa
(`margem.reavaliacao`); passou mas o saldo diverge → já está na aba, não faz
nada; continua baixa → não faz nada. O candidato só entra se o pino ainda é
o que o robô gravou por último (a última auditoria de status do robô) —
'Pendente' posto por pessoa, ou qualquer decisão humana, fica de fora.
TRAVA POR PEDIDO NA REVISÃO (02/12/2026): esses segurados são justamente os
que as pessoas reprovam pelo link novo ou pela aba, e a liberação leva alguns
segundos de Bling entre a conferência e o UPDATE. Uma reprovação gravada
nesse meio era sobrescrita pelo 'Aprovado' do robô (venda seguindo pra NF com
a página dizendo "reprovado ✓"). Agora a conferência TRAVA as linhas do
pedido (verificar_margem.travar_pedido, FOR UPDATE até o commit) — como os
dois links e o seletor de status da aba — e quem chegar depois espera e lê a
decisão de quem chegou antes. Segunda guarda: o UPDATE da liberação só vale
sobre o pino do robô sem autor; se não pegar nenhuma linha (alguém gravou sem
travar), não sobrescreve e vira ocorrência na Ouvidoria (o Bling já foi pra
Em aberto). O hold também passou a zerar `aprovado_por`/`verificado` junto do
pino 'Pendente' (segurar = sem decisão): o pedido aprovado e devolvido a
'Pendente' no seletor da aba guardava o autor e o link de Reprovar do aviso
novo nunca funcionava.

FALHA DO ROBÔ VIRA OCORRÊNCIA (22/09/2026): quando um pedido não consegue ser
segurado/reprovado/liberado, o `logger.warning` continua, mas agora o ponto da
falha também abre `falha:<pedido>` no Robô da Margem da Ouvidoria
(`services/vigia_margem.py`) — o pedido ficava no limbo (a Margem achando que
está segurado, o Bling achando que não) e ninguém lia o log. O ponto de
SUCESSO da mesma operação fecha a ocorrência. Nenhuma regra de hold, reprovo
ou reavaliação muda por causa disso: os helpers são best-effort e engolem o
próprio erro.

UM BOTÃO SÓ (25/09/2026): o robô e o fiscal dele viraram o mesmo "Robô da
Margem" da Ouvidoria (chave `vigia_margem`). Antes eram três chaves — o
kill-switch MARGEM_AUTO_HOLD e o MARGEM_REAVALIAR_REPROVADOS no .env (só o
admin do servidor mexia) e o modo do fiscal no painel, que desligado não
parava nada disto (o Cairo desligou pra testar e a Margem seguiu segurando).
Agora o modo do painel manda em tudo:
- `ligado`: segura, reprova, revisa, alerta e avisa no Threema;
- `silencioso`: age igual, mas NENHUM Threema sai (nem o do link de aprovar);
- `desligado`: `run` e `reavaliar_reprovados` saem sem tocar em nada — vale
  pro cron, pro "atualizar" da aba e pro auto-refresh da página.
E uma lista só: os avisos na hora vão pra lista "Avisar" do robô na
Ouvidoria (a mesma que o modal Informar da aba Margem edita — o contexto
`margem_auto` do Informar virou uma janela pra ela, migração 0325).

CADASTROS › ENVIOS THREEMA (tarefa 16, F3/C10b): quem recebe os avisos na
hora — pedido segurado ou reprovado (`margem.pedido_segurado`), reavaliação
(`margem.reavaliacao`) e margem fora do normal (`margem.margem_alta`) — vem
do Cadastro, escolhido só por admin ("só ADM altera quem recebe", decisão do
dono em 23/11). A lista "Avisar" do robô fica congelada como reserva de
emergência e fonte da semente. O modo do robô continua valendo ANTES (o
"depende de": `silencioso` age e cala). Desligado no Cadastro: o aviso do
pedido segurado/reavaliado se perde (o pedido já foi tratado) e a margem alta
não grava a auditoria (ao religar, avisa o que estiver alto). Ninguém válido
no Cadastro: o núcleo grava o registro `ok=false` e acende o sino dos admins;
nada de auditoria. A configuração antiga vazia (emergência) fica calada.

CONFERE A SITUAÇÃO AO VIVO ANTES DE SEGURAR (02/10/2026 — caso 291997): a
seleção vem do snapshot, que pode estar velho, e o hold escrevia sem olhar a
situação do GET — o 291997 ganhou duas trilhas `margens_auto` 6→83955 com 21
min de diferença (24/08), e um pedido já em Aguardando Cancelamento por falta
de estoque (sweep de NF), ou que já tinha andado (9/21/15), recebia recado,
pino e trilha como se o robô o tivesse segurado. Agora `_hold_one` lê a
situação no GET que já fazia: diferente de Em aberto (inclusive ausente) →
nada vai ao Bling; a situação que o Bling informou corrige o espelho e o
snapshot (GET sem situação não apaga nada) e o pedido sai dos candidatos. E o
PATCH que volta "já estava nessa situação" (alguém moveu entre o PUT do
recado e o PATCH — ou entre o GET e o PATCH, quando o recado já estava lá e
não houve PUT) não grava pino nem trilha. Os dois casos contam como
`pulados` no `run`, sem aviso no Threema.
RISCO CONHECIDO (crítica M3; já existia antes): o PUT do recado leva a
situação que veio no GET (`build_observacoes_put_body`). Se alguém puser o
pedido em 83955 entre o GET e o PUT (ex.: o sweep de NF), o PUT pode
devolvê-lo para Em aberto — aí o PATCH do robô muda de verdade e grava pino
e trilha `margens_auto`, e o pedido sem estoque aparece como trava da Margem.
A janela é de uma chamada HTTP. Inverter a ordem (PATCH antes do PUT) foi
avaliado e não entrou: com o PUT falhando depois do PATCH, o pedido ficaria
em 83955 sem pino nem trilha e viraria "movido à mão" visível.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta

import httpx
import structlog
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BlingOrder,
    Integration,
    IntegrationPlatform,
    OuvidoriaOcorrencia,
    OuvidoriaRobo,
)
from app.security.cipher import decrypt_json
from app.services import aprovar_link, informar, threema_envios
from app.services.liberacao_em_aberto import liberar_para_em_aberto
from app.services.logistica_bling import build_observacoes_put_body, compose_observacoes
from app.services.margem_audit import record_margem_audit
from app.services.marketplaces.bling import BlingClient
from app.services.pedido_situacao_historico import ROBO_MARGEM, quem_fez
from app.services.threema_catalogo import K
from app.services.verificar_margem import (
    BLING_ORDERS_TABLE,
    SITUACAO_BLING_TABLE,
    SNAPSHOT_TABLE,
    patch_status_for_pedido,
    qualified_table,
    travar_pedido,
)

logger = structlog.get_logger()

SITUACAO_EM_ABERTO = 6
# Atendido: o degrau que a liberação usava SEMPRE para sair de Aguardando
# Cancelamento (o código supunha que o Bling recusa 83955 → 6). Desde o M-174
# (29/11/2026) a liberação tenta a direta e só passa por aqui se ela for
# recusada (services/liberacao_em_aberto, a mesma do Aprovar da aba e da troca
# do Atendimento); o pedido parado aqui por uma tentativa anterior segue com o
# passo que falta (só o 6).
SITUACAO_ATENDIDO = 9
SITUACAO_AGUARDANDO_CANCELAMENTO = 83955

# Margem acima disto é "fora do normal" (provável custo errado no cadastro):
# alerta no Threema, sem mexer no pedido. Fração, como o snapshot (0.60 = 60%).
MARGEM_ALTA_LIMIAR = 0.60

# Reavaliação dos reprovados pelo robô (ver docstring): idade mínima da
# reprovação antes da primeira revisita — dá tempo de a plataforma consolidar
# o repasse — e até quando insistir (mesma janela da aba Pendentes).
REAVALIACAO_IDADE_MINIMA = timedelta(minutes=90)
REAVALIACAO_JANELA_DIAS = 30

_MARGEM_AUDIT_TABLE = qualified_table("margem_audit")

# O Robô da Margem na Ouvidoria: o modo dele liga/desliga ESTE robô e a lista
# "Avisar" dele é quem recebe os avisos (ver docstring do módulo).
_OUVIDORIA_ROBO = "vigia_margem"


def _mensagem(motivo: str) -> str:
    # 02/12/2026: um texto só — o robô não reprova mais (ver docstring "SEGURA
    # E PERGUNTA"); a margem baixa também é "segurado para análise".
    return (
        f"Margem DaVinci: pedido segurado para análise ({motivo}) — "
        "situação movida para Aguardando Cancelamento. "
        "Aprovar na aba Margem devolve o pedido ao fluxo."
    )


def _pct(v: float) -> str:
    """Percentual em pt-BR como a aba e o Threema (`informar._pct`): inteiro
    sem casas (`5%`), senão 1 casa (`17,1%`). Arredonda antes de decidir."""
    v = round(float(v), 1)
    return f"{int(v)}%" if v == int(v) else f"{v:.1f}%".replace(".", ",")


def _motivo_recado(r: Mapping) -> str:
    """O motivo do RECADO nas Observações do Bling (02/12/2026): na margem
    baixa vai com os números — "margem 5% abaixo da mínima 10%" —, porque no
    Bling não há a linha "Margem: X (mínimo Y)" que o Threema tem. Os outros
    motivos (saldo) ficam iguais ao `_motivo`.

    M-506 (05/12/2026): o item sem categoria de venda, sem conta ou sem Margem
    mínima na conta é margem baixa sem mínima. As frases dele vão DEPOIS do
    texto de margem, no mesmo parêntese, com "; ", sem repetir: "margem 44%;
    loja ..." (só item com motivo: a margem sem "abaixo da mínima", porque não
    há mínima) ou "margem 20% abaixo da mínima 25%; loja ..." (com item abaixo
    da mínima também). Margem vazia: "margem em branco; loja ..."."""
    frases = informar.frases_sem_minima(r.get("frases_sem_minima"))
    if r["margem_baixa"] and r["margem"] is not None and r["minima"] is not None:
        partes = [f"margem {_pct(r['margem'])} abaixo da mínima {_pct(r['minima'])}"]
    elif r["margem_baixa"] and frases:
        margem = _pct(r["margem"]) if r["margem"] is not None else informar.MARGEM_EM_BRANCO
        partes = [f"margem {margem}"]
    else:
        return _motivo(
            bool(r["margem_baixa"]), bool(r["saldo_divergente"]), bool(r["saldo_pendente"])
        )
    resto = _motivo(False, bool(r["saldo_divergente"]), bool(r["saldo_pendente"]))
    if resto != "pendente de análise":
        partes.append(resto)
    return "; ".join([" e ".join(partes), *frases])


# M-506 (05/12/2026): o porquê curto do item em margem baixa só por falta de mínima (sem
# categoria de venda, sem conta ou sem Margem mínima na conta) — ele não tem mínima, então
# "margem abaixo do mínimo" contradizia a linha "Margem: 44% (loja ... sem conta ligada ...)".
MOTIVO_SEM_MINIMA = "item sem margem mínima"


def _motivo(
    margem_baixa: bool,
    saldo_divergente: bool,
    saldo_pendente: bool,
    *,
    abaixo_da_minima: bool = True,
    sem_minima: bool = False,
) -> str:
    """O motivo curto do hold (Threema "Motivo:", Informar, log do robô).

    M-506 (05/12/2026): na margem baixa, `abaixo_da_minima` diz se algum item
    está abaixo da mínima em número (o pedido tem mínima) e `sem_minima` se
    algum está em margem baixa por falta de mínima (as frases). Só sem mínima →
    "item sem margem mínima"; os dois → "margem abaixo do mínimo e item sem
    margem mínima". Quem não passa os dois fica como antes."""
    partes = []
    if margem_baixa:
        if abaixo_da_minima or not sem_minima:
            partes.append("margem abaixo do mínimo")
        if sem_minima:
            partes.append(MOTIVO_SEM_MINIMA)
    if saldo_divergente:
        partes.append("saldo divergente")
    if saldo_pendente:
        # Ramo "líquido NULL" do gatilho: nada diverge AINDA — o marketplace
        # não confirmou o repasse (Amazon liquida dias depois). O recado no
        # Bling precisa dizer isso, não acusar divergência que não existe.
        partes.append("aguardando saldo da plataforma")
    # 'Pendente' gravado sem gatilho ativo (hold manual da edição de saldo).
    return " e ".join(partes) or "pendente de análise"


def _candidatos_sql() -> str:
    # Import tardio DE PROPÓSITO: a definição canônica de "Pendente" (gatilhos
    # de atenção) mora em routers/margens.py, que por sua vez importa serviços
    # — importar aqui em cima criaria ciclo. Buscar lá garante que o robô
    # segura EXATAMENTE o que a aba mostra como pendente (se a regra da aba
    # mudar, o robô muda junto).
    from app.routers.margens import (
        _ATTENTION_FRETE_SQL,
        _ATTENTION_MARGEM_SQL,
        _ATTENTION_SALDO_AGUARDANDO_SQL,
        _ATTENTION_SALDO_SQL,
        _LUCRO_OFICIAL_SQL,
        _MARGEM_MINIMA_SQL,
        _MARGEM_OFICIAL_SQL,
        _MOTIVO_SEM_MINIMA_FRASE_SQL,
        NEEDS_ATTENTION_SQL,
    )

    # NOT _ATTENTION_SALDO_AGUARDANDO_SQL: linha de plataforma confiável
    # (ML/Shopee/TikTok) só aguardando o líquido real fica na aba, mas NÃO é
    # motivo de hold (ver docstring). A exclusão é por LINHA: um pedido misto
    # ainda entra pelas linhas com gatilho real. A margem baixa por número
    # exige líquido presente e nunca coexiste com "aguardando" na mesma linha;
    # a do item sem mínima (M-506, 05/12/2026: sem categoria de venda, sem
    # conta ou sem Margem mínima na conta) vale com qualquer margem, inclusive
    # vazia — essa linha segura mesmo aguardando o repasse ("não liberar").
    return f"""
        SELECT v.pedido_bling,
               MAX(v.bling_id)                  AS bling_id,
               MAX(COALESCE(v.plataforma_bling, v.plataforma_financeiro))
                                                AS plataforma,
               MAX(v.loja_nome)                 AS conta,
               -- Margem baixa: segura com pino 'Pendente' e o aviso pergunta
               -- aprovar/reprovar (02/12/2026; de 11/09 a 02/12 reprovava
               -- direto — ver docstring).
               BOOL_OR({_ATTENTION_MARGEM_SQL}) AS margem_baixa,
               BOOL_OR({_ATTENTION_SALDO_SQL}
                       AND v.marketplace_liquido_base_margem_item IS NOT NULL)
                                                AS saldo_divergente,
               BOOL_OR({_ATTENTION_SALDO_SQL}
                       AND v.marketplace_liquido_base_margem_item IS NULL)
                                                AS saldo_pendente,
               -- ×100: o snapshot guarda margens como FRAÇÃO (0.069 = 6,9%);
               -- a mensagem mostra em % como a aba faz. Margem/lucro
               -- OFICIAIS: real da plataforma; Amazon sem repasse → Bling.
               -- M-506: a dos itens abaixo da mínima; sem nenhum, a dos itens
               -- sem mínima (que podem ter margem vazia).
               COALESCE(MIN({_MARGEM_OFICIAL_SQL})
                            FILTER (WHERE {_ATTENTION_MARGEM_SQL}
                                      AND ({_MARGEM_MINIMA_SQL}) IS NOT NULL),
                        MIN({_MARGEM_OFICIAL_SQL})
                            FILTER (WHERE {_ATTENTION_MARGEM_SQL})) * 100 AS margem,
               -- Mínima (M-497): a maior entre os itens em margem baixa (o
               -- item sem mínima, M-506, não entra: a dele é vazia).
               MAX({_MARGEM_MINIMA_SQL})
                   FILTER (WHERE {_ATTENTION_MARGEM_SQL}) * 100 AS minima,
               -- M-506: as frases dos itens em margem baixa sem mínima, sem
               -- repetir (o recado e o Threema as põem depois da margem).
               array_agg(DISTINCT {_MOTIVO_SEM_MINIMA_FRASE_SQL})
                   FILTER (WHERE {_ATTENTION_MARGEM_SQL}
                             AND {_MOTIVO_SEM_MINIMA_FRASE_SQL} IS NOT NULL)
                                                AS frases_sem_minima,
               SUM({_LUCRO_OFICIAL_SQL})        AS lucro,
               string_agg(DISTINCT NULLIF(btrim(v.produto), ''), '; ')
                                                AS produto,
               -- SKU(s) do pedido pro aviso que pergunta aprovar/reprovar
               -- (02/12/2026: "pedido, conta, produto/SKU, margem e mínima").
               string_agg(DISTINCT NULLIF(btrim(v.sku), ''), '; ')
                                                AS sku
        FROM {SNAPSHOT_TABLE} v
        WHERE v.situacao = '{SITUACAO_EM_ABERTO}'
          AND v.bling_id IS NOT NULL
          AND NOT {_ATTENTION_FRETE_SQL}
          AND (NOT {_ATTENTION_SALDO_AGUARDANDO_SQL} OR {_ATTENTION_MARGEM_SQL})
          AND (v.bling_status_margem = 'Pendente'
               OR (v.bling_status_margem IS NULL AND {NEEDS_ATTENTION_SQL}))
        GROUP BY v.pedido_bling
        ORDER BY v.pedido_bling
    """


async def _bling_client(session: AsyncSession) -> BlingClient | None:
    integ = (
        await session.execute(
            select(Integration)
            .where(Integration.platform == IntegrationPlatform.BLING)
            .where(Integration.status == "active")
            .where(Integration.store_id.is_(None))
            .order_by(Integration.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if integ is None:
        return None
    return BlingClient(decrypt_json(integ.credentials), integration_id=integ.id)


async def _espelhar_situacao(session: AsyncSession, *, bling_id: int, situacao: str) -> None:
    """Grava nos espelhos locais (bling_orders + snapshot) a situação que o
    Bling informou, SEM tocar no pino — é o caminho de quando o robô não
    segura (ver docstring do módulo). Não faz commit."""
    await session.execute(
        update(BlingOrder).where(BlingOrder.bling_id == bling_id).values(situacao=situacao)
    )
    await session.execute(
        text(
            f"UPDATE {SNAPSHOT_TABLE} "
            "SET situacao = :sit, "
            "    situacao_nome = COALESCE("
            f"       (SELECT s.nome FROM {SITUACAO_BLING_TABLE} s"
            "         WHERE s.id::text = :sit), situacao_nome) "
            "WHERE bling_id = :bling_id"
        ),
        {"sit": situacao, "bling_id": bling_id},
    )


async def _hold_one(
    session: AsyncSession,
    client: BlingClient,
    *,
    pedido_bling: str,
    bling_id: int,
    motivo: str,
    hoje: date | None,
    margem_baixa: bool = False,
) -> bool:
    """Segura um pedido no Bling. True = o robô segurou agora; False = pulou
    sem pino nem trilha (o Bling já não tinha o pedido em Em aberto, ou o
    PATCH voltou "já estava"). Erro de Bling propaga.

    `margem_baixa` (02/12/2026; era `reprovar` até então): o pino é 'Pendente'
    como em qualquer hold — o robô não reprova mais —, mas grava também a
    auditoria acao='status' → 'Pendente', a marca que a reavaliação de hora em
    hora usa pra revisitar o pedido segurado por MARGEM (ver docstring)."""
    # 0) Situação AO VIVO (02/10, caso 291997): o candidato vem do snapshot,
    #    que pode estar velho. Só Em aberto é segurado; qualquer outra —
    #    inclusive ausente — não escreve NADA no Bling. A situação que veio
    #    corrige os espelhos (o pedido sai dos candidatos); GET sem situação
    #    não grava vazio — fica como está e o próximo tick confere de novo.
    order = await client.get_order(bling_id)
    situacao_bling = str((order.get("situacao") or {}).get("id") or "").strip()
    if situacao_bling != str(SITUACAO_EM_ABERTO):
        if situacao_bling:
            await _espelhar_situacao(session, bling_id=bling_id, situacao=situacao_bling)
            await session.commit()
        logger.info(
            "margem_auto_hold_situacao_mudou",
            pedido_bling=pedido_bling,
            bling_id=bling_id,
            situacao_bling=situacao_bling or None,
        )
        return False

    # 1) Observações (o recado) — antes da situação: se o PUT falhar por erro
    #    transiente, o pedido continua candidato e o próximo tick refaz os dois
    #    passos. 4xx (menos 429) = o Bling recusou a VENDA em validação (ex.:
    #    erro 67, estoque insuficiente) — determinístico, retry não resolve:
    #    loga o corpo do erro e segue pro passo essencial (segurar).
    atual = order.get("observacoes")
    novo = compose_observacoes(atual, _mensagem(motivo), hoje=hoje)
    if novo != (atual or "").strip():
        try:
            await client.update_order(bling_id, build_observacoes_put_body(order, novo))
        except httpx.HTTPStatusError as e:
            status = e.response.status_code
            if status >= 500 or status == 429:
                raise
            logger.warning(
                "margem_auto_hold_obs_rejeitada",
                pedido_bling=pedido_bling,
                bling_id=bling_id,
                status=status,
                bling=e.response.text[:300],
            )

    # 2) Situação: endpoint dedicado do Bling (não reenvia o pedido). False =
    #    "a venda possui a mesma situação": alguém pôs o pedido em 83955 depois
    #    do PUT do recado (ou do GET, sem PUT) — ex.: o sweep de NF por falta
    #    de estoque. O hold não é do robô, então nada de pino nem trilha
    #    `margens_auto`; só o espelho acompanha o Bling. Entre o GET e o PUT, o
    #    PUT com a situação do GET pode desfazer o 83955 (risco conhecido,
    #    docstring do módulo). `is False` de propósito: None é sucesso.
    with quem_fez(ROBO_MARGEM):
        mudou = await client.update_order_situacao(bling_id, SITUACAO_AGUARDANDO_CANCELAMENTO)
    if mudou is False:
        await _espelhar_situacao(
            session, bling_id=bling_id, situacao=str(SITUACAO_AGUARDANDO_CANCELAMENTO)
        )
        await session.commit()
        logger.info("margem_auto_hold_ja_estava", pedido_bling=pedido_bling, bling_id=bling_id)
        return False

    # 3) Espelhos locais (todas as linhas-item do pedido) + auditoria.
    #    Pino 'Pendente' SEMPRE (02/12/2026): a linha fica na aba Pendentes pra
    #    uma pessoa Aprovar ou Reprovar — inclusive a de margem baixa, que de
    #    11/09 a 02/12 ganhava 'Reprovado' e saía da aba (ver docstring).
    #    Segurar = "sem decisão" (02/12/2026): zera `aprovado_por` e
    #    `verificado`, como o `_mark_pedido_pendente_by_pedido` da aba. O pedido
    #    só é candidato com pino vazio ou 'Pendente' — com autor, é alguém que
    #    aprovou e depois o devolveu a 'Pendente' no seletor da aba (que não
    #    limpa o autor). Sem zerar, o link de Reprovar do aviso que sai agora
    #    nunca funcionava (lê autor = "já decidido") e a revisão de hora em
    #    hora nunca soltava o pedido.
    pino = "Pendente"
    await session.execute(
        update(BlingOrder)
        .where(BlingOrder.bling_id == bling_id)
        .values(
            situacao=str(SITUACAO_AGUARDANDO_CANCELAMENTO),
            status=pino,
            aprovado_por=None,
            verificado=False,
        )
    )
    await session.execute(
        text(
            f"UPDATE {SNAPSHOT_TABLE} "
            "SET situacao = :sit, bling_status_margem = :pino, "
            "    aprovado_por = NULL, verificado = false, "
            "    situacao_nome = COALESCE("
            f"       (SELECT s.nome FROM {SITUACAO_BLING_TABLE} s"
            "         WHERE s.id::text = :sit), situacao_nome) "
            "WHERE bling_id = :bling_id"
        ),
        {"sit": str(SITUACAO_AGUARDANDO_CANCELAMENTO), "bling_id": bling_id, "pino": pino},
    )
    await record_margem_audit(
        session,
        acao="situacao",
        pedido_bling=pedido_bling,
        bling_id=bling_id,
        sku=None,
        valor_antigo=str(SITUACAO_EM_ABERTO),
        valor_novo=str(SITUACAO_AGUARDANDO_CANCELAMENTO),
        origem="margens_auto",
        mudado_por=None,
    )
    if margem_baixa:
        # A marca do "segurado por margem" (a reavaliação lê): mesma forma da
        # antiga linha → 'Reprovado', agora → 'Pendente'. O hold por saldo
        # divergente não a grava — segue igual e a revisão não o solta.
        await record_margem_audit(
            session,
            acao="status",
            pedido_bling=pedido_bling,
            bling_id=bling_id,
            sku=None,
            valor_antigo=None,
            valor_novo=pino,
            origem="margens_auto",
            mudado_por=None,
        )
    await session.commit()
    return True


def _loja(r: Mapping) -> str:
    return " ".join(
        p
        for p in (
            str(r["plataforma"] or "").strip(),
            str(r["conta"] or "").strip(),
        )
        if p
    )


async def _modo_do_robo(session: AsyncSession) -> str:
    """Modo do Robô da Margem na Ouvidoria — o ÚNICO botão do robô desde
    25/09 (ver docstring do módulo). Import tardio como os ganchos abaixo."""
    from app.services import ouvidoria

    return await ouvidoria.modo(session, _OUVIDORIA_ROBO)


async def _robo_ligado(session: AsyncSession) -> bool:
    """Os avisos NA HORA só saem com o Robô da Margem `ligado` na Ouvidoria:
    `silencioso` age e cala, como todo robô do painel. É o "depende de" dos
    envios 25 a 27 no Cadastro (sem linha = `ligado`, `ouvidoria.modo`)."""
    robo = await session.get(OuvidoriaRobo, _OUVIDORIA_ROBO)
    modo = robo.modo if robo is not None else await _modo_do_robo(session)
    return modo == "ligado"


async def _pode_avisar(session: AsyncSession, chave: str) -> bool:
    """O portão dos avisos NA HORA (segurado, reprovado com o link de
    aprovar, liberado pela revisão, margem alta), lido ANTES de montar o
    aviso e de gravar qualquer coisa — o `if not r.ativo or not r.ids` do
    §4.6 do desenho. Quem recebe e o liga/desliga vêm de Cadastros › Envios
    Threema (tarefa 16, F3/C10b; a semente copiou a lista "Avisar" do Robô da
    Margem, que fica congelada como reserva).

    * Robô fora do `ligado`: não passa (silencioso age e cala).
    * Desligado no Cadastro (no 27, a caixinha "avisar margem alta"): não
      passa.
    * Ninguém pela configuração antiga (emergência, sem semente ou banco
      fora, com a lista vazia): não passa, calado, como hoje.
    * Ninguém válido no Cadastro: passa — o `threema_envios.enviar` grava o
      registro `ok=false` e acende o sino dos admins, sem mandar nada."""
    if not await _robo_ligado(session):
        return False
    res = await threema_envios.resolver(chave, session=session)
    if not res.ativo:
        logger.info("margem_threema_desligado", chave=chave, via=res.via)
        return False
    if res.ids:
        return True
    if res.motivo != threema_envios.NINGUEM_VALIDO:
        logger.info("margem_threema_sem_destinatarios", chave=chave, via=res.via, motivo=res.motivo)
        return False
    return True


async def _avisar_threema(
    session: AsyncSession, r: Mapping, motivo: str, *, margem_baixa: bool = False
) -> None:
    """Aviso Threema NA HORA do hold (`margem.pedido_segurado`), para quem
    está em Cadastros › Envios Threema (`_pode_avisar`). Uma mensagem
    por pedido, com conta, motivo, margem vs mínima e lucro — pedido do
    Eduardo (02/09): avisar na hora pra ele decidir do celular.
    `margem_baixa` (02/12/2026, era `reprovado`): o robô só segurou e o aviso
    PERGUNTA "aprovar?", com o link de aprovar (o de reprovar saiu em
    04/12/2026, pedido do dono). O hold por saldo divergente segue com o
    aviso de antes.
    Best-effort: desligado ou sem ninguém não manda nada (o aviso se perde:
    o `descarta` do catálogo); falha de envio é logada e NÃO desfaz nem conta
    contra o hold (o essencial é segurar)."""
    if not await _pode_avisar(session, K.MARGEM_PEDIDO_SEGURADO):
        return
    pedido = str(r["pedido_bling"])
    frases = informar.frases_sem_minima(r.get("frases_sem_minima"))
    if margem_baixa:
        cabecalho = "DaVinci — Margem: pedido segurado — aprovar?"
        # M-506 (05/12/2026): o item sem mínima não está "abaixo da mínima" —
        # o rodapé diz o mesmo porquê da linha "Motivo:".
        por = " e ".join(
            (["margem abaixo da mínima"] if r.get("minima") is not None or not frases else [])
            + ([MOTIVO_SEM_MINIMA] if frases else [])
        )
        rodape = (
            f"Segurado para análise por {por} — situação movida para "
            "Aguardando Cancelamento. Aprovar devolve o pedido ao fluxo.\n"
            # Link público assinado (services/aprovar_link.py): abre a página de
            # confirmação e aprova sem precisar logar.
            f"Aprovar pelo celular: {aprovar_link.url_aprovar(pedido)}"
        )
    else:
        cabecalho = "DaVinci — Margem: pedido segurado para análise"
        rodape = (
            "Situação movida para Aguardando Cancelamento. Aprovar devolve o pedido ao fluxo.\n"
            # Link público assinado — abre a página de confirmação e aprova
            # sem precisar logar (services/aprovar_link.py).
            f"Aprovar pelo celular: {aprovar_link.url_aprovar(pedido)}"
        )
    msg = informar.mensagem_margem_pedido(
        informar.MargemPedido(
            pedido=pedido,
            loja=_loja(r),
            motivo=motivo,
            margem=None if r["margem"] is None else float(r["margem"]),  # type: ignore[arg-type]
            minima=None if r["minima"] is None else float(r["minima"]),  # type: ignore[arg-type]
            lucro=None if r["lucro"] is None else float(r["lucro"]),  # type: ignore[arg-type]
            produto=r.get("produto"),
            # Só na pergunta da margem baixa (02/12/2026); o aviso do saldo
            # divergente fica como era.
            sku=r.get("sku") if margem_baixa else None,
            # M-506: as frases do item sem mínima, na linha "Margem: X (...)".
            frases_sem_minima=frases,
        ),
        cabecalho=cabecalho,
        rodape=rodape,
    )
    try:
        # O remetente ("margem") vem do catálogo.
        result = await threema_envios.enviar(K.MARGEM_PEDIDO_SEGURADO, msg, session=session)
        logger.info(
            "margem_auto_hold_threema",
            pedido_bling=str(r["pedido_bling"]),
            sent=result.get("sent", []),
            failed=result.get("failed", []),
            via=result.get("via"),
            motivo=result.get("motivo"),
        )
    except Exception as e:  # noqa: BLE001 — aviso é acessório, hold já feito
        logger.warning(
            "margem_auto_hold_threema_falhou",
            pedido_bling=str(r["pedido_bling"]),
            erro=str(e)[:200],
        )


# --- Ouvidoria: a falha do robô vira ocorrência (ver docstring do módulo) --


async def _ouvidoria_falha(
    session: AsyncSession,
    *,
    pedido_bling: str,
    bling_id: int | None,
    operacao: str,
    erro: str,
    plataforma: str | None = None,
    conta: str | None = None,
) -> None:
    """Abre/carimba `falha:<pedido>` no Robô da Margem da Ouvidoria.

    `operacao` ('segurar' | 'reprovar' | 'liberar' | 'voltar_pendente') vai em
    `dados`: é por ela que a rodada do robô sabe qual situação do pedido
    significa "já resolveu" (a chave é UMA por pedido, e o mesmo pedido pode
    falhar ao segurar hoje e ao liberar semanas depois). `tentativas` conta
    quantas vezes a mesma operação falhou.

    Três cuidados, todos porque este helper roda DENTRO do tratamento de erro
    do loop: (a) import tardio de `ouvidoria`/`vigia_margem`, como os outros
    imports tardios deste módulo; (b) try/except amplo com rollback — o
    índice único parcial de ocorrências pode levantar IntegrityError se dois
    caminhos (cron do snapshot e botão "atualizar" da tela) tratarem o mesmo
    pedido ao mesmo tempo, e uma segunda exceção aqui envenenaria a sessão e
    levaria junto o resto do lote; (c) commit próprio, porque `registrar` só
    dá flush e a última volta do loop pode não ter mais nenhum commit depois.
    """
    from app.services import ouvidoria
    from app.services.vigia_margem import (
        ACAO_CONFERIR_BLING,
        PREFIXO_FALHA,
        link_margem,
        titulo_falha,
    )

    chave = f"{PREFIXO_FALHA}{pedido_bling}"
    try:
        if not await ouvidoria.ativo(session, _OUVIDORIA_ROBO):
            return
        aberta = (
            await session.execute(
                select(OuvidoriaOcorrencia).where(
                    OuvidoriaOcorrencia.robo_chave == _OUVIDORIA_ROBO,
                    OuvidoriaOcorrencia.chave == chave,
                    OuvidoriaOcorrencia.fechada_em.is_(None),
                )
            )
        ).scalar_one_or_none()
        tentativas = int((aberta.dados or {}).get("tentativas") or 0) + 1 if aberta else 1
        await ouvidoria.registrar(
            session,
            _OUVIDORIA_ROBO,
            chave,
            plataforma=(str(plataforma).strip()[:20] or None) if plataforma else None,
            conta=(str(conta).strip()[:120] or None) if conta else None,
            pedido=pedido_bling[:80],
            titulo=titulo_falha(operacao, pedido_bling),
            detalhe=erro,
            acao=ACAO_CONFERIR_BLING,
            link=link_margem(pedido_bling),
            severidade="pessoa",
            precisa_pessoa=True,
            dados={
                "bling_id": bling_id,
                "operacao": operacao,
                "erro": erro,
                "tentativas": tentativas,
            },
        )
        await session.commit()
    except Exception as e:  # noqa: BLE001 — ocorrência nunca derruba o robô
        await session.rollback()
        logger.warning(
            "margem_ouvidoria_falha_nao_registrada",
            pedido_bling=pedido_bling,
            operacao=operacao,
            erro=str(e)[:200],
        )


async def _ouvidoria_falha_resolvida(session: AsyncSession, pedido_bling: str) -> None:
    """A operação que vinha falhando deu certo → fecha `falha:<pedido>`.

    É o par do `_ouvidoria_falha`: ocorrência de EVENTO não fecha por tempo
    nem pelo `fechar_nao_vistas` da rodada (que só julga as chaves de estado),
    quem fecha é o ponto de sucesso. Best-effort pelos mesmos motivos — um
    erro aqui não pode desfazer um hold que já foi ao Bling."""
    from app.services import ouvidoria
    from app.services.vigia_margem import PREFIXO_FALHA

    try:
        if not await ouvidoria.ativo(session, _OUVIDORIA_ROBO):
            return
        if await ouvidoria.fechar_por_chave(
            session, _OUVIDORIA_ROBO, f"{PREFIXO_FALHA}{pedido_bling}"
        ):
            await session.commit()
    except Exception as e:  # noqa: BLE001 — ocorrência nunca derruba o robô
        await session.rollback()
        logger.warning(
            "margem_ouvidoria_falha_nao_fechada",
            pedido_bling=pedido_bling,
            erro=str(e)[:200],
        )


def _alerta_margem_alta_sql() -> str:
    # Situação 6 = janela de triagem (mesma do hold): pedido novo, cadastro
    # ainda corrigível antes de faturar. MAX = a MAIOR margem entre os itens.
    # NOT EXISTS na auditoria = um alerta por pedido, pra sempre.
    return f"""
        SELECT v.pedido_bling,
               MAX(COALESCE(v.plataforma_bling, v.plataforma_financeiro))
                                                AS plataforma,
               MAX(v.loja_nome)                 AS conta,
               MAX(v.marketplace_margem) * 100  AS margem,
               SUM(v.marketplace_lucro)         AS lucro,
               string_agg(DISTINCT NULLIF(btrim(v.produto), ''), '; ')
                                                AS produto
        FROM {SNAPSHOT_TABLE} v
        WHERE v.situacao = '{SITUACAO_EM_ABERTO}'
          AND v.marketplace_margem > {MARGEM_ALTA_LIMIAR}
          AND NOT EXISTS (
                SELECT 1 FROM {_MARGEM_AUDIT_TABLE} a
                 WHERE a.pedido_bling = v.pedido_bling
                   AND a.acao = 'alerta_margem_alta')
        GROUP BY v.pedido_bling
        ORDER BY v.pedido_bling
    """


async def _alertar_margem_alta(session: AsyncSession) -> int:
    """Margem fora do normal (> 60%): SÓ avisa no Threema — nada muda no
    pedido (Eduardo 02/09: "margem fora do normal acima de 60% enviar
    mensagem de alerta"). Margem alta assim costuma ser custo errado no
    cadastro. A auditoria (acao='alerta_margem_alta') é o dedup: gravada
    apenas quando pelo menos um destinatário recebeu — Threema fora do ar ou
    sem ninguém para receber → nada gravado, tenta de novo no próximo tick.
    12/11/2026 (Vinicius): só com a caixinha "Avisar margem fora do normal" do Robô da
    Margem ligada (nasce desligada) — desligada, nada sai e nada é
    gravado, então ligar de novo avisa o que estiver alto naquela hora.
    Desde a F3/C10b (tarefa 16) a caixinha é o liga/desliga do envio
    `margem.margem_alta` em Cadastros › Envios Threema (gravado direto no
    robô, só admin), e quem recebe vem de lá (`_pode_avisar`). Ninguém
    válido: o núcleo grava o registro `ok=false` e acende o sino UMA vez por
    rodada (não uma por pedido) e nada vai para a auditoria."""
    if not await _pode_avisar(session, K.MARGEM_MARGEM_ALTA):
        return 0
    rows = (await session.execute(text(_alerta_margem_alta_sql()))).mappings().all()
    if not rows:
        return 0
    enviados = 0
    for r in rows:
        margem = float(r["margem"])
        msg = informar.mensagem_margem_pedido(
            informar.MargemPedido(
                pedido=str(r["pedido_bling"]),
                loja=_loja(r),
                motivo="margem fora do normal (acima de 60%)",
                margem=margem,
                minima=None,
                lucro=None if r["lucro"] is None else float(r["lucro"]),  # type: ignore[arg-type]
                produto=r.get("produto"),
            ),
            cabecalho="DaVinci — Margem: margem fora do normal",
            rodape=(
                "Nada foi alterado no pedido — margem alta assim geralmente é "
                "custo errado. Confira o cadastro do produto.\n"
                # Sem ação de aprovar aqui; o link abre o pedido na aba Margem
                # (Eduardo 03/09: "o link na mensagem não está chegando").
                f"Ver no DaVinci: {aprovar_link.url_margem(str(r['pedido_bling']))}"
            ),
        )
        try:
            result = await threema_envios.enviar(K.MARGEM_MARGEM_ALTA, msg, session=session)
        except Exception as e:  # noqa: BLE001 — um pedido não derruba os demais
            logger.warning(
                "margem_alerta_alta_falhou",
                pedido_bling=str(r["pedido_bling"]),
                erro=str(e)[:200],
            )
            continue
        if result.get("motivo"):
            # Desligado no meio da rodada, ou ninguém para receber (o núcleo
            # já gravou o registro `ok=false` e acendeu o sino): sem
            # auditoria, e os demais pedidos ficam para o próximo tick — um
            # registro por rodada, não um por pedido.
            logger.info(
                "margem_alerta_alta_sem_envio",
                pedido_bling=str(r["pedido_bling"]),
                motivo=result.get("motivo"),
                via=result.get("via"),
            )
            break
        logger.info(
            "margem_alerta_alta_threema",
            pedido_bling=str(r["pedido_bling"]),
            margem=margem,
            sent=result.get("sent", []),
            failed=result.get("failed", []),
            via=result.get("via"),
        )
        if not result.get("sent"):
            continue  # ninguém recebeu → sem dedup, retenta no próximo tick
        await record_margem_audit(
            session,
            acao="alerta_margem_alta",
            pedido_bling=str(r["pedido_bling"]),
            bling_id=None,
            sku=None,
            valor_antigo=None,
            valor_novo=f"{margem:.1f}%",
            origem="margens_auto",
            mudado_por=None,
        )
        await session.commit()
        enviados += 1
    return enviados


async def run(
    session: AsyncSession,
    *,
    client: BlingClient | None = None,
    hoje: date | None = None,
) -> dict:
    """Segura os pendentes "Em aberto" e alerta margens fora do normal.
    Retorna contadores p/ log/response (`pulados` = candidatos que o Bling, ao
    vivo, já não tinha em Em aberto — ver `_hold_one`; `reprovados` fica
    sempre 0 desde 02/12/2026, o robô não reprova mais). Robô da
    Margem `desligado` na Ouvidoria → não faz nada (vale pro cron, pro
    "atualizar" da aba e pro auto-refresh da página)."""
    if await _modo_do_robo(session) == "desligado":
        return {
            "held": 0,
            "reprovados": 0,
            "pulados": 0,
            "failed": 0,
            "alertas": 0,
            "skipped": "desligado",
        }

    rows = (await session.execute(text(_candidatos_sql()))).mappings().all()
    held = pulados = failed = 0
    skipped: str | None = None
    if rows:
        client = client or await _bling_client(session)
        if client is None:
            logger.warning("margem_auto_hold_sem_bling", candidatos=len(rows))
            failed = len(rows)
            skipped = "bling_integration_missing"
            rows = []
    for r in rows:
        # Todo gatilho só SEGURA (pino 'Pendente'): a margem abaixo da mínima
        # deixou de reprovar direto em 02/12/2026 — o aviso pergunta.
        margem_baixa = bool(r["margem_baixa"])
        motivo = _motivo(
            bool(r["margem_baixa"]),
            bool(r["saldo_divergente"]),
            bool(r["saldo_pendente"]),
            # M-506: a mínima do pedido só vem de item abaixo dela em número;
            # as frases, de item sem mínima.
            abaixo_da_minima=r.get("minima") is not None,
            sem_minima=bool(informar.frases_sem_minima(r.get("frases_sem_minima"))),
        )
        try:
            segurou = await _hold_one(
                session,
                client,
                pedido_bling=str(r["pedido_bling"]),
                bling_id=int(r["bling_id"]),
                # O recado no Bling leva os números da margem (02/12/2026).
                motivo=_motivo_recado(r),
                hoje=hoje,
                margem_baixa=margem_baixa,
            )
            if not segurou:
                # O Bling já não tinha o pedido em Em aberto (ou "já estava"
                # em 83955): o robô não segurou nada — sem Threema, e a
                # ocorrência de falha (se houver) não é fechada aqui, porque
                # não foi a operação que deu certo.
                pulados += 1
                continue
            held += 1
            logger.info(
                "margem_auto_hold_pedido",
                pedido_bling=str(r["pedido_bling"]),
                bling_id=int(r["bling_id"]),
                motivo=motivo,
                margem_baixa=margem_baixa,
            )
            # Deu certo agora: se este pedido tinha uma falha aberta na
            # Ouvidoria (tick anterior), ela fecha aqui.
            await _ouvidoria_falha_resolvida(session, str(r["pedido_bling"]))
            await _avisar_threema(session, r, motivo, margem_baixa=margem_baixa)
        except Exception as e:  # noqa: BLE001 — um pedido não derruba os demais
            failed += 1
            await session.rollback()
            erro = str(e)[:200]
            if isinstance(e, httpx.HTTPStatusError):
                # o corpo da resposta do Bling diz O QUE foi rejeitado
                erro = f"{erro} | bling: {e.response.text[:300]}"
            logger.warning(
                "margem_auto_hold_falhou",
                pedido_bling=str(r["pedido_bling"]),
                erro=erro,
            )
            # Depois do rollback (a transação está suja) e do log: o pedido
            # ficou no limbo — a Margem acha que está segurado, o Bling não.
            await _ouvidoria_falha(
                session,
                pedido_bling=str(r["pedido_bling"]),
                bling_id=int(r["bling_id"]),
                # Sempre "segurar" desde 02/12/2026 ("reprovar" fica no vigia
                # pras ocorrências antigas).
                operacao="segurar",
                erro=erro,
                plataforma=r["plataforma"],
                conta=r["conta"],
            )
    # Alerta de margem fora do normal (> 60%): independe do Bling (não toca
    # no pedido) — roda mesmo sem candidatos de hold ou sem integração.
    alertas = await _alertar_margem_alta(session)
    out: dict = {
        "held": held,
        # Sempre 0 desde 02/12/2026 (o robô não reprova mais); a chave fica
        # pra quem lê os contadores não quebrar.
        "reprovados": 0,
        "pulados": pulados,
        "failed": failed,
        "alertas": alertas,
    }
    if skipped:
        out["skipped"] = skipped
    return out


# --- Reavaliação dos reprovados/segurados pelo robô (ver docstring) ---------

# Pinos que a revisão de hora em hora revisita, se foi o ROBÔ quem os gravou
# por último: 'Reprovado' (regra de 11/09 a 02/12/2026 — os que ainda existem)
# e 'Pendente' (margem baixa segura e pergunta, desde 02/12/2026; e o
# reprovado que a própria revisão devolveu pra análise).
_PINOS_REAVALIADOS = ("Reprovado", "Pendente")


def _reavaliacao_candidatos_sql() -> str:
    # Fonte do pino é bling_orders (sobrevive ao rebuild do snapshot). A
    # ÚLTIMA auditoria de status do ROBÔ no pedido (acao='status', origem
    # margens_auto, mudado_por NULL) diz o que ele gravou por último e dá a
    # idade; o pedido só entra se esse último pino do robô é 'Reprovado' ou
    # 'Pendente' E o pino atual ainda é ele (02/12/2026: 'Pendente' posto por
    # pessoa na aba, ou o pino 'Aprovado' de uma liberação anterior, não
    # casam). O hold por saldo divergente não grava auditoria de status —
    # nunca entra. `aprovado_por IS NULL`: Aprovar/Reprovar no clique (e nos
    # links do Threema) grava o autor (mesmo quando o Bling não é tocado,
    # ex.: confirmar a reprovação de um 83955), então autor preenchido =
    # pessoa decidiu, não revisita. O NOT EXISTS cobre qualquer outra ação
    # humana depois do robô. O recorte da janela dentro da CTE só descarta
    # auditorias MAIS VELHAS — a última continua sendo a última.
    pinos = ", ".join(f"'{p}'" for p in _PINOS_REAVALIADOS)
    return f"""
        WITH ultima AS (
            SELECT DISTINCT ON (a.pedido_bling)
                   a.pedido_bling, a.created_at, a.valor_novo
            FROM {_MARGEM_AUDIT_TABLE} a
            WHERE a.acao = 'status'
              AND a.origem = 'margens_auto'
              AND a.mudado_por IS NULL
              AND a.created_at >= :inicio_janela
            ORDER BY a.pedido_bling, a.created_at DESC
        )
        SELECT bo.numero            AS pedido_bling,
               MAX(bo.bling_id)     AS bling_id,
               r.created_at         AS robo_em,
               r.valor_novo         AS pino
        FROM {BLING_ORDERS_TABLE} bo
        JOIN ultima r ON r.pedido_bling = bo.numero
        WHERE bo.situacao = '{SITUACAO_AGUARDANDO_CANCELAMENTO}'
          AND r.valor_novo IN ({pinos})
          AND bo.status = r.valor_novo
          AND bo.aprovado_por IS NULL
          AND bo.bling_id IS NOT NULL
          AND r.created_at <= :limite
          AND NOT EXISTS (
                SELECT 1 FROM {_MARGEM_AUDIT_TABLE} h
                 WHERE h.pedido_bling = bo.numero
                   AND h.mudado_por IS NOT NULL
                   AND h.created_at > r.created_at)
        GROUP BY bo.numero, r.created_at, r.valor_novo
        ORDER BY bo.numero
    """


def _reavaliacao_julgar_sql() -> str:
    # Mesmos gatilhos da aba/robô (fonte única em routers/margens.py), agregados
    # por pedido. `margem_conhecida` exige margem oficial em TODAS as linhas:
    # sem repasse real não há o que julgar (nunca libera às cegas).
    from app.routers.margens import (
        _ATTENTION_MARGEM_SQL,
        _ATTENTION_SALDO_SQL,
        _LUCRO_OFICIAL_SQL,
        _MARGEM_DATA_ESPECIAL_SQL,
        _MARGEM_MINIMA_SQL,
        _MARGEM_OFICIAL_SQL,
        _SITUACOES_SALDO_DIVERGENTE_IN,
    )

    # Saldo divergente só é triado em Em aberto/etiqueta (o pedido segurado
    # está em 83955, onde o gatilho é sempre falso). A pergunta aqui é "se eu
    # devolver pra Em aberto, o saldo vai pender?" — então o recorte de
    # situação é neutralizado só nesta expressão.
    guarda = f"(v.situacao IN ({_SITUACOES_SALDO_DIVERGENTE_IN})"
    if guarda not in _ATTENTION_SALDO_SQL:  # pragma: no cover — trava de manutenção
        raise RuntimeError("_ATTENTION_SALDO_SQL mudou de forma; ajuste a reavaliação")
    saldo_como_em_aberto = _ATTENTION_SALDO_SQL.replace(guarda, "(TRUE", 1)

    return f"""
        SELECT COUNT(*)                         AS linhas,
               MAX(COALESCE(v.plataforma_bling, v.plataforma_financeiro))
                                                AS plataforma,
               MAX(v.loja_nome)                 AS conta,
               BOOL_AND({_MARGEM_OFICIAL_SQL} IS NOT NULL)
                                                AS margem_conhecida,
               BOOL_OR({_ATTENTION_MARGEM_SQL}) AS margem_baixa,
               BOOL_OR({_MARGEM_DATA_ESPECIAL_SQL})
                                                AS condicao_especial,
               BOOL_OR({saldo_como_em_aberto}
                       AND v.marketplace_liquido_base_margem_item IS NOT NULL)
                                                AS saldo_divergente,
               MIN({_MARGEM_OFICIAL_SQL}) * 100 AS margem,
               -- Mínima (M-497): a maior entre os itens em margem baixa; sem
               -- item em margem baixa, a maior do pedido.
               COALESCE(MAX({_MARGEM_MINIMA_SQL})
                            FILTER (WHERE {_ATTENTION_MARGEM_SQL}),
                        MAX({_MARGEM_MINIMA_SQL})) * 100
                                                AS minima,
               SUM({_LUCRO_OFICIAL_SQL})        AS lucro,
               string_agg(DISTINCT NULLIF(btrim(v.produto), ''), '; ')
                                                AS produto
        FROM {SNAPSHOT_TABLE} v
        WHERE v.bling_id = :bling_id
    """


async def _atualizar_financeiro(session: AsyncSession, bling_id: int) -> None:
    """Rebusca o repasse do pedido na plataforma e refresca o snapshot dele.

    A reprovação foi decidida com o número que a plataforma dava 30 min depois
    da venda; a reavaliação só faz sentido com o número de agora. Best-effort:
    API fora → loga e o julgamento segue com o snapshot atual (empate = nada
    muda, tenta de novo na próxima hora). Import tardio: marketplace_financials
    importa verificar_margem, como este módulo — evita ciclo no import.

    Mesmo advisory lock por pedido do job `sync_marketplace_financials_for_
    order_run` (worker.py): a fila do financeiro pode estar buscando este
    pedido neste instante (re-sync do Bling); sem o lock, dois upserts da mesma
    linha se atropelam."""
    from app.services.marketplace_financials import (
        run_sync_marketplace_financials_for_bling_order,
    )
    from app.services.verificar_margem import refresh_for_bling_id

    try:
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
            {"k": f"marketplace_financials:{bling_id}"},
        )
        await run_sync_marketplace_financials_for_bling_order(
            session, bling_order_id=bling_id, trigger="reavaliacao"
        )
        await session.commit()  # solta o lock junto
        await refresh_for_bling_id(session, bling_id)
    except Exception as e:  # noqa: BLE001 — julga com o que tem
        await session.rollback()
        logger.warning("margem_reavaliar_financeiro_falhou", bling_id=bling_id, erro=str(e)[:200])


class DecisaoNoMeioError(RuntimeError):
    """Uma pessoa decidiu o pedido entre a conferência e o UPDATE da liberação
    (02/12/2026) — só acontece se alguém gravou sem `travar_pedido`."""


def _mensagem_liberado(motivo: str, pino: str = "Reprovado") -> str:
    # 02/12/2026: o pedido segurado por margem baixa ('Pendente') também é
    # revisto — o recado diz o que foi revisto, sem falar em reprovação.
    revisto = (
        "pedido segurado para análise revisto"
        if pino == "Pendente"
        else "reprovação anterior revista"
    )
    return (
        f"Margem DaVinci: pedido liberado automaticamente ({motivo}) — "
        f"{revisto} com o repasse atualizado da plataforma; "
        "situação devolvida para Em aberto."
    )


async def _liberar_one(
    session: AsyncSession,
    client: BlingClient,
    *,
    pedido_bling: str,
    bling_id: int,
    motivo: str,
    hoje: date | None,
    pino: str = "Reprovado",
) -> bool:
    """Desfaz a reprovação automática — ou, desde 02/12/2026, solta o pedido
    que o robô segurou por margem baixa (`pino`='Pendente') — como o Aprovar
    da aba faria.

    Lê o pedido no Bling e só age se ele AINDA está em Aguardando
    Cancelamento (ou parado no degrau Atendido de uma tentativa anterior):
    situação diferente = alguém mexeu no painel do Bling, o robô não toca e
    devolve False. Ordem das escritas igual ao hold: Observações primeiro
    (4xx = validação da venda, recado fica de fora), depois a situação —
    83955 → Em aberto direto (M-174; recusada a direta e ainda em 83955,
    → Atendido → Em aberto; noutra situação, não mexe e devolve False); do
    degrau Atendido, só o → Em aberto. Falha na situação propaga: NADA local muda
    (o robô nunca aprova só no DaVinci — deixaria a venda presa no Bling com
    pino Aprovado) e a próxima hora tenta de novo."""
    order = await client.get_order(bling_id)
    situacao_bling = str((order.get("situacao") or {}).get("id") or "").strip()
    if situacao_bling and situacao_bling not in (
        str(SITUACAO_AGUARDANDO_CANCELAMENTO),
        str(SITUACAO_ATENDIDO),
    ):
        logger.info(
            "margem_reavaliar_situacao_inesperada",
            pedido_bling=pedido_bling,
            bling_id=bling_id,
            situacao_bling=situacao_bling,
        )
        return False

    atual = order.get("observacoes")
    novo = compose_observacoes(atual, _mensagem_liberado(motivo, pino), hoje=hoje)
    if novo != (atual or "").strip():
        try:
            await client.update_order(bling_id, build_observacoes_put_body(order, novo))
        except httpx.HTTPStatusError as e:
            status = e.response.status_code
            if status >= 500 or status == 429:
                raise
            logger.warning(
                "margem_reavaliar_obs_rejeitada",
                pedido_bling=pedido_bling,
                bling_id=bling_id,
                status=status,
                bling=e.response.text[:300],
            )

    with quem_fez(ROBO_MARGEM):
        if situacao_bling == str(SITUACAO_ATENDIDO):
            await client.update_order_situacao(bling_id, SITUACAO_EM_ABERTO)
        else:
            liberacao = await liberar_para_em_aberto(
                client, bling_id, pedido=pedido_bling, origem="margem_robo"
            )
            if not liberacao.ok:
                # A direta foi recusada e a releitura achou outra situação: alguém
                # mexeu no pedido no meio — o robô não toca (como acima).
                logger.info(
                    "margem_reavaliar_situacao_inesperada",
                    pedido_bling=pedido_bling,
                    bling_id=bling_id,
                    situacao_bling=liberacao.situacao_lida,
                )
                return False

    # Só grava por cima do pino que o robô deixou, sem autor (02/12/2026). A
    # trava de `_ainda_como_o_robo_deixou` já faz o link/aba esperarem; isto é
    # a segunda guarda pra quem decidir sem travar. Se uma pessoa decidiu no
    # meio, o Bling JÁ foi pra Em aberto: não sobrescreve a decisão dela e
    # levanta — vira ocorrência na Ouvidoria pra alguém conferir o pedido.
    gravou = await session.execute(
        update(BlingOrder)
        .where(
            BlingOrder.bling_id == bling_id,
            BlingOrder.status == pino,
            BlingOrder.aprovado_por.is_(None),
        )
        .values(situacao=str(SITUACAO_EM_ABERTO), status="Aprovado")
    )
    if not gravou.rowcount:
        raise DecisaoNoMeioError(
            "uma pessoa decidiu o pedido enquanto o robô o liberava; o Bling já está em "
            "Em aberto e a decisão dela foi mantida no DaVinci — confira o pedido"
        )
    await patch_status_for_pedido(
        session,
        pedido_bling=pedido_bling,
        status="Aprovado",
        situacao=str(SITUACAO_EM_ABERTO),
    )
    await record_margem_audit(
        session,
        acao="situacao",
        pedido_bling=pedido_bling,
        bling_id=bling_id,
        sku=None,
        valor_antigo=str(SITUACAO_AGUARDANDO_CANCELAMENTO),
        valor_novo=str(SITUACAO_EM_ABERTO),
        origem="margens_auto",
        mudado_por=None,
    )
    await record_margem_audit(
        session,
        acao="status",
        pedido_bling=pedido_bling,
        bling_id=bling_id,
        sku=None,
        # O pino de antes ('Reprovado' ou 'Pendente'): o vigia conta os dois
        # como "liberado" (vigia_margem._acoes_sql).
        valor_antigo=pino,
        valor_novo="Aprovado",
        origem="margens_auto",
        mudado_por=None,
    )
    await session.commit()
    return True


async def _voltar_pendente_one(session: AsyncSession, *, pedido_bling: str, bling_id: int) -> bool:
    """Margem passou, mas sobrou outra pendência (saldo divergente): o pedido
    continua segurado no Bling, só o pino vira 'Pendente' — a linha volta pra
    aba Pendentes (exceção do segurado na listagem) pra alguém decidir.

    False = uma pessoa decidiu no meio (02/12/2026: o UPDATE só vale sobre o
    'Reprovado' do robô sem autor; a trava de `_ainda_como_o_robo_deixou` já
    cobre link e aba) — nada é gravado e o Bling não foi tocado."""
    gravou = await session.execute(
        update(BlingOrder)
        .where(
            BlingOrder.bling_id == bling_id,
            BlingOrder.status == "Reprovado",
            BlingOrder.aprovado_por.is_(None),
        )
        .values(status="Pendente")
    )
    if not gravou.rowcount:
        await session.rollback()
        return False
    await patch_status_for_pedido(session, pedido_bling=pedido_bling, status="Pendente")
    await record_margem_audit(
        session,
        acao="status",
        pedido_bling=pedido_bling,
        bling_id=bling_id,
        sku=None,
        valor_antigo="Reprovado",
        valor_novo="Pendente",
        origem="margens_auto",
        mudado_por=None,
    )
    await session.commit()
    return True


async def _avisar_threema_reavaliacao(
    session: AsyncSession,
    r: Mapping,
    *,
    pedido_bling: str,
    motivo: str,
    liberado: bool,
    pino: str = "Reprovado",
) -> None:
    """Aviso da reavaliação (`margem.reavaliacao`), para quem está em
    Cadastros › Envios Threema (`_pode_avisar`; a semente copiou a mesma
    lista do hold). Best-effort como o do hold: desligado ou sem ninguém não
    manda (o aviso se perde, `descarta`); falha de envio não desfaz nada."""
    if not await _pode_avisar(session, K.MARGEM_REAVALIACAO):
        return
    if liberado:
        cabecalho = "DaVinci — Margem: pedido liberado automaticamente"
        # 02/12/2026: o segurado por margem baixa ('Pendente') não foi
        # reprovado — o texto diz o que foi revisto.
        revisto = (
            "Pedido segurado para análise revisto"
            if pino == "Pendente"
            else "Reprovação anterior revista"
        )
        rodape = (
            f"{revisto} com o repasse atualizado da plataforma — "
            "situação devolvida para Em aberto, o pedido segue o fluxo normal.\n"
        )
    else:
        cabecalho = "DaVinci — Margem: pedido reprovado voltou para análise"
        rodape = (
            "A margem passou a atender, mas o saldo continua divergente — o pedido "
            "segue em Aguardando Cancelamento, na aba Pendentes, para decisão.\n"
        )
    msg = informar.mensagem_margem_pedido(
        informar.MargemPedido(
            pedido=pedido_bling,
            loja=_loja(r),
            motivo=motivo,
            margem=None if r["margem"] is None else float(r["margem"]),  # type: ignore[arg-type]
            minima=None if r["minima"] is None else float(r["minima"]),  # type: ignore[arg-type]
            lucro=None if r["lucro"] is None else float(r["lucro"]),  # type: ignore[arg-type]
            produto=r.get("produto"),
        ),
        cabecalho=cabecalho,
        rodape=rodape + f"Ver no DaVinci: {aprovar_link.url_margem(pedido_bling)}",
    )
    try:
        result = await threema_envios.enviar(K.MARGEM_REAVALIACAO, msg, session=session)
        logger.info(
            "margem_reavaliar_threema",
            pedido_bling=pedido_bling,
            liberado=liberado,
            sent=result.get("sent", []),
            failed=result.get("failed", []),
            via=result.get("via"),
            motivo=result.get("motivo"),
        )
    except Exception as e:  # noqa: BLE001 — aviso é acessório
        logger.warning(
            "margem_reavaliar_threema_falhou", pedido_bling=pedido_bling, erro=str(e)[:200]
        )


async def _soltar(session: AsyncSession) -> None:
    """Desiste do pedido travado sem gravar nada: o rollback solta a trava
    (02/12/2026). Nada pendente se perde — o refetch do financeiro já fez o
    commit dele antes da trava."""
    await session.rollback()


async def _ainda_como_o_robo_deixou(
    session: AsyncSession, *, pedido_bling: str, bling_id: int, pino: str
) -> bool:
    """Reconfere o espelho DEPOIS do refetch (que re-sincroniza o pedido): se
    o Bling já moveu o pedido ou alguém decidiu no meio, não toca. `pino` é o
    que o robô gravou ('Reprovado' ou, desde 02/12/2026, 'Pendente').

    TRAVA o pedido antes de ler (02/12/2026, verificar_margem.travar_pedido) e
    a trava fica até o commit da liberação (ou o rollback de quem desiste, no
    laço de `reavaliar_reprovados`): o segurado 'Pendente' agora é revisto e é
    justamente o que as pessoas reprovam pelo link ou pela aba. Sem a trava, a
    reprovação gravada durante as chamadas ao Bling era sobrescrita pelo
    'Aprovado' do robô; com ela, o link/aba esperam e leem 'Aprovado'."""
    await travar_pedido(session, pedido_bling=pedido_bling, bling_id=bling_id)
    row = (
        await session.execute(
            select(BlingOrder.situacao, BlingOrder.status, BlingOrder.aprovado_por)
            .where(BlingOrder.bling_id == bling_id)
            .order_by(BlingOrder.item_index.asc().nullsfirst())
            .limit(1)
        )
    ).first()
    return (
        row is not None
        and str(row.situacao or "") == str(SITUACAO_AGUARDANDO_CANCELAMENTO)
        and (row.status or "") == pino
        and row.aprovado_por is None
    )


async def reavaliar_reprovados(
    session: AsyncSession,
    *,
    client: BlingClient | None = None,
    hoje: date | None = None,
    agora: datetime | None = None,
) -> dict:
    """Revisita os pedidos reprovados — e, desde 02/12/2026, os segurados por
    margem baixa — pelo robô, ainda em Aguardando Cancelamento (ver docstring
    do módulo). Retorna contadores p/ log (`segue_pendente` = segurado cuja
    margem passou, mas o saldo diverge: já está na aba, nada a fazer)."""
    if await _modo_do_robo(session) == "desligado":
        return {"avaliados": 0, "liberados": 0, "pendentes": 0, "failed": 0, "skipped": "desligado"}

    agora = agora or datetime.now(UTC)
    rows = (
        (
            await session.execute(
                text(_reavaliacao_candidatos_sql()),
                {
                    "limite": agora - REAVALIACAO_IDADE_MINIMA,
                    "inicio_janela": agora - timedelta(days=REAVALIACAO_JANELA_DIAS),
                },
            )
        )
        .mappings()
        .all()
    )
    out: dict = {
        "avaliados": len(rows),
        "liberados": 0,
        "pendentes": 0,
        "ainda_baixa": 0,
        "sem_margem": 0,
        "segue_pendente": 0,
        "failed": 0,
    }
    if not rows:
        return out

    for cand in rows:
        pedido_bling = str(cand["pedido_bling"])
        bling_id = int(cand["bling_id"])
        pino = str(cand["pino"])
        # Qual operação está em curso quando o `except` pegar. A reavaliação
        # tem dois desfechos — devolver pra aba Pendentes (saldo divergente) e
        # liberar — e a ocorrência precisa dizer qual NÃO deu: é por
        # `dados['operacao']` que a rodada do vigia sabe qual situação/pino
        # significa "já resolveu" (vigia_margem._OPERACOES). Registrar tudo
        # como "liberar" dava título errado e ocorrência que nunca fecha.
        operacao = "liberar"
        try:
            await _atualizar_financeiro(session, bling_id)
            # A partir daqui o pedido está TRAVADO (02/12/2026): todo caminho
            # que desiste sem gravar faz rollback (`_soltar`) — solta a trava
            # na hora em vez de segurá-la até o próximo pedido do laço.
            if not await _ainda_como_o_robo_deixou(
                session, pedido_bling=pedido_bling, bling_id=bling_id, pino=pino
            ):
                await _soltar(session)
                logger.info("margem_reavaliar_pulou_mexido", pedido_bling=pedido_bling)
                continue
            r = (
                (await session.execute(text(_reavaliacao_julgar_sql()), {"bling_id": bling_id}))
                .mappings()
                .one()
            )
            if not r["linhas"] or not r["margem_conhecida"]:
                await _soltar(session)
                out["sem_margem"] += 1
                continue
            if r["margem_baixa"]:
                await _soltar(session)
                out["ainda_baixa"] += 1
                continue

            motivo = (
                "margem passou a atender a Condição de venda do produto"
                if r["condicao_especial"]
                else "margem passou a atender o mínimo"
            )
            if r["saldo_divergente"] and pino == "Pendente":
                # Segurado (já na aba Pendentes): a margem passou, mas o saldo
                # diverge — não há o que soltar nem pra onde devolver; a
                # pessoa decide (02/12/2026). Sem aviso (sem spam por hora).
                await _soltar(session)
                out["segue_pendente"] += 1
                logger.info("margem_reavaliar_segue_pendente", pedido_bling=pedido_bling)
                continue
            if r["saldo_divergente"]:
                operacao = "voltar_pendente"
                if not await _voltar_pendente_one(
                    session, pedido_bling=pedido_bling, bling_id=bling_id
                ):
                    logger.info("margem_reavaliar_pulou_mexido", pedido_bling=pedido_bling)
                    continue
                out["pendentes"] += 1
                logger.info("margem_reavaliar_pendente", pedido_bling=pedido_bling, motivo=motivo)
                # A reavaliação terminou (o pedido voltou pra aba): uma falha
                # aberta deste pedido não tem mais o que cobrar.
                await _ouvidoria_falha_resolvida(session, pedido_bling)
                await _avisar_threema_reavaliacao(
                    session, r, pedido_bling=pedido_bling, motivo=motivo, liberado=False
                )
                continue

            client = client or await _bling_client(session)
            if client is None:
                await _soltar(session)
                logger.warning("margem_reavaliar_sem_bling", pedido_bling=pedido_bling)
                out["failed"] += 1
                out["skipped"] = "bling_integration_missing"
                continue
            liberado = await _liberar_one(
                session,
                client,
                pedido_bling=pedido_bling,
                bling_id=bling_id,
                motivo=motivo,
                hoje=hoje,
                pino=pino,
            )
            if not liberado:
                await _soltar(session)
                continue
            out["liberados"] += 1
            logger.info(
                "margem_reavaliar_liberado",
                pedido_bling=pedido_bling,
                bling_id=bling_id,
                motivo=motivo,
                margem=None if r["margem"] is None else float(r["margem"]),
                minima=None if r["minima"] is None else float(r["minima"]),
            )
            await _ouvidoria_falha_resolvida(session, pedido_bling)
            await _avisar_threema_reavaliacao(
                session, r, pedido_bling=pedido_bling, motivo=motivo, liberado=True, pino=pino
            )
        except Exception as e:  # noqa: BLE001 — um pedido não derruba os demais
            out["failed"] += 1
            await session.rollback()
            erro = str(e)[:200]
            if isinstance(e, httpx.HTTPStatusError):
                erro = f"{erro} | bling: {e.response.text[:300]}"
            logger.warning("margem_reavaliar_falhou", pedido_bling=pedido_bling, erro=erro)
            # `cand` só traz pedido/bling_id/robo_em/pino: plataforma e conta
            # vão vazias e o `registrar` não sobrescreve o que já houver.
            await _ouvidoria_falha(
                session,
                pedido_bling=pedido_bling,
                bling_id=bling_id,
                operacao=operacao,
                erro=erro,
            )
    return out
