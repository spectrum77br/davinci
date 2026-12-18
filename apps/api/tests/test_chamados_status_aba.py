"""Coluna Status verdadeira. 18/09 (Eduardo: "atualmente está uma zona, precisamos
de mais organização com os status verdadeiros") e 19/09 (Vinicius: cinco status —
Análise Humano / Análise Robô / Aguard. Plataforma / Encerrado / Concluído; "primeiro
o robô, gente só quando o robô desiste"). Cada caso aqui é uma linha que aparecia
errada na aba."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.models import Chamado, ChamadoMensagem
from app.services import chamados as svc

T0 = datetime(2026, 9, 18, 8, 0, tzinfo=UTC)


def _ch(**kw) -> Chamado:
    base = {"pedido_bling": "1", "origem": "devolucao", "canal": "api", "resolvido": False}
    base.update(kw)
    return Chamado(**base)


def _msg(direcao: str, *, status: str = "enviada", erro: str | None = None,
         canal: str = "api", minutos: int = 0, tipo: str = "abertura", texto: str = "x",
         tentativas: int = 0) -> ChamadoMensagem:
    quando = T0 + timedelta(minutes=minutos)
    return ChamadoMensagem(direcao=direcao, status=status, erro=erro, canal=canal, tipo=tipo,
                           texto=texto, created_at=quando, tentativas=tentativas,
                           enviada_at=quando if status == "enviada" else None)


def _status(ch, fala, analise=None, humano=False, esperar=False, instrucao=None):
    return svc.status_e_motivo_da_aba(ch, ultima_fala=fala, ultima_analise=analise,
                                      analise_pede_humano=humano, analise_pede_esperar=esperar,
                                      instrucao_pendente=instrucao)


def test_shopee_sem_motivo_liberado_e_analise_robo_por_outro_caminho():
    """292270/293406/292535/293135/293749: pendente com shopee_motivo_indisponivel.
    18/09 virou "esperando liberar"; 19/09 (Vinicius): o robô tem outro caminho —
    é Análise Robô, e a coluna diz o porquê."""
    fala = _msg("enviada", status="pendente", erro="shopee_motivo_indisponivel")
    cod, _, motivo = _status(_ch(), fala)
    assert cod == svc.ABA_ANALISE_ROBO
    assert "Shopee" in motivo and "outro caminho" in motivo


def test_bloqueio_que_o_robo_leu_e_decidiu_aguardar_e_aguard_plataforma():
    fala = _msg("enviada", status="pendente", erro="tiktok_aguardando_pacote", minutos=0)
    analise = _msg("sistema", tipo="analise", minutos=5, texto="… → aguardar a plataforma")
    cod, quando, motivo = _status(_ch(), fala, analise, esperar=True)
    assert cod == svc.ABA_AGUARD_PLATAFORMA and quando == analise.created_at
    assert "trânsito" in motivo and "aguardar" in motivo
    # análise ANTERIOR à fala presa não conta
    velha = _msg("sistema", tipo="analise", minutos=-5, texto="… → aguardar a plataforma")
    assert _status(_ch(), fala, velha, esperar=True)[0] == svc.ABA_ANALISE_ROBO


def test_falta_foto_pede_humano_e_quebra_cabeca_e_verificacao():
    cod, _, motivo = _status(_ch(), _msg("enviada", status="pendente", erro="devolucao_sem_foto"))
    assert (cod, motivo) == (svc.ABA_ANALISE_HUMANO, "falta foto na devolução")
    # 18/12/2026 (Marco): o captcha tem status próprio, Verificação.
    for st in ("falhou", "pendente", "registrada"):
        fala = _msg("enviada", status=st, erro="shopee_captcha_humano", canal="robo")
        cod, _, motivo = _status(_ch(), fala)
        assert cod == svc.ABA_VERIFICACAO and "quebra-cabeça" in motivo, st


def test_analise_que_pede_gente_por_captcha_e_verificacao():
    """18/12/2026 (Marco: "os do captcha da pra dxar diferet tipo precisa captcha
    algo assim? verificacao ne?"). Frases reais das análises do Gerente."""
    fala = _msg("recebida", status="registrada")
    captcha = [
        "Análise da Gerente de Chamados [tiktok_bloqueado_conferir_quebra_cabeca]: Não saiu: a TikTok "
        "Barbosa (perfil 131) abriu logada, mas com quebra-cabeça na página inicial → precisa de humano",
        "Análise da Gerente de Chamados [x]: Não saiu: captcha na página inicial do TikTok Barbosa (131) "
        "em 17/12 às 08:19 → precisa de humano",
        "Análise [x]: a Shopee pediu o código de verificação enviado por SMS → precisa de humano",
        "Análise [x]: tela de verificação de segurança (não sou um robô) → precisa de humano",
    ]
    for texto in captcha:
        analise = _msg("sistema", tipo="analise", minutos=1, texto=texto)
        cod, quando, motivo = _status(_ch(canal="robo"), fala, analise, humano=True)
        assert cod == svc.ABA_VERIFICACAO and quando == analise.created_at, texto
        assert "verificação" in motivo, texto
    analise = _msg("sistema", tipo="analise", minutos=1, texto=captcha[0])
    assert "perfil 131" in _status(_ch(canal="robo"), fala, analise, humano=True)[2]
    gente = [
        # "em verificação" do ML é a análise DELE — não é captcha (299483)
        "Análise da Gerente de Chamados [ml_caixa_vazia_em_verificacao]: nada mudou → precisa de humano",
        "Análise [x]: perfil abriu sem captcha, mas a loja pede a senha → precisa de humano",
        "Análise [x]: não apareceu o quebra-cabeça; o canal está bloqueado → precisa de humano",
        "Análise [x]: representante legal precisa assinar → precisa de humano",
    ]
    for texto in gente:
        analise = _msg("sistema", tipo="analise", minutos=1, texto=texto)
        cod, _, motivo = _status(_ch(canal="robo"), fala, analise, humano=True)
        assert (cod, motivo) == (svc.ABA_ANALISE_HUMANO, "o robô pediu revisão humana"), texto
    # Sem pedir gente, a palavra não muda nada (o robô segue).
    analise = _msg("sistema", tipo="analise", minutos=1, texto=captcha[1])
    assert _status(_ch(canal="robo"), fala, analise)[0] != svc.ABA_VERIFICACAO


def test_erro_de_envio_com_captcha_e_verificacao():
    ch = _ch(canal="robo")
    for erro in ("humano: captcha na tela do ML", "captcha apareceu e não passou"):
        cod, _, _ = _status(ch, _msg("enviada", status="falhou", erro=erro))
        assert cod == svc.ABA_VERIFICACAO, erro
    cod, _, _ = _status(ch, _msg("enviada", status="falhou", erro="humano: não achei o perfil da loja"))
    assert cod == svc.ABA_ANALISE_HUMANO
    # Ainda na fila (o robô tenta de novo): segue Robô.
    fala = _msg("enviada", status="pendente", erro="captcha apareceu", tentativas=1)
    assert _status(ch, fala)[0] == svc.ABA_ANALISE_ROBO
    # A IA passou e mandou aguardar depois: Aguard. Plataforma, como os outros.
    aguardar = _msg("sistema", tipo="analise", minutos=60, texto="Feito na tela … → aguardar a plataforma")
    fala = _msg("enviada", status="falhou", erro="shopee_captcha_humano")
    assert _status(ch, fala, aguardar, esperar=True)[0] == svc.ABA_AGUARD_PLATAFORMA


def test_replica_com_foto_que_o_robo_do_ml_nao_anexa_pede_humano():
    """293800: "Envio falhou" — na verdade era coisa pra gente decidir."""
    erro = "tem foto anexada: o robô da página do ML ainda não anexa arquivo — reenvie sem foto"
    cod, _, _ = _status(_ch(), _msg("enviada", status="falhou", erro=erro, canal="robo", tipo="replica"))
    assert cod == svc.ABA_ANALISE_HUMANO


def test_fila_de_verdade_e_analise_robo_e_diz_se_e_robo_ou_api():
    cod, _, motivo = _status(_ch(), _msg("enviada", status="pendente", canal="robo"))
    assert (cod, motivo) == (svc.ABA_ANALISE_ROBO, "na fila do robô")
    cod, _, motivo = _status(_ch(), _msg("enviada", status="pendente", canal="api"))
    assert (cod, motivo) == (svc.ABA_ANALISE_ROBO, "saindo pela API")
    # 19/09: voltou pra fila depois de uma tentativa que falhou — a coluna conta
    fala = _msg("enviada", status="pendente", canal="robo", erro="formulário mudou", tentativas=1)
    cod, _, motivo = _status(_ch(), fala)
    assert cod == svc.ABA_ANALISE_ROBO
    assert motivo == "na fila do robô — tentativa 1 de 3 falhou: formulário mudou"


def test_envio_falhou_de_vez_e_humano():
    """Só fica `falhou` quando o robô esgotou as tentativas (ou o erro pede gente)."""
    fala = _msg("enviada", status="falhou", erro="formulário mudou", canal="robo")
    cod, _, motivo = _status(_ch(), fala)
    assert cod == svc.ABA_ANALISE_HUMANO and motivo == "envio falhou: formulário mudou"


def test_falha_que_o_acompanhamento_segue_nao_e_envio_falhou():
    cod, _, _ = _status(_ch(), _msg("enviada", status="falhou", erro="shopee_ja_contestada"))
    assert cod == svc.ABA_AGUARD_PLATAFORMA
    # 19/09: fala da API substituída pelo robô (outro caminho) também não é falha
    fala = _msg("enviada", status="falhou", erro="substituida_pelo_robo")
    assert _status(_ch(canal="robo"), fala)[0] == svc.ABA_AGUARD_PLATAFORMA


def test_tarefa_sem_api_registrada_pede_humano_e_nao_aguardando():
    """Amazon / réplica Shopee-TikTok sem API: a mensagem nunca saiu."""
    cod, _, motivo = _status(_ch(), _msg("enviada", status="registrada", erro="plataforma_sem_api"))
    assert cod == svc.ABA_ANALISE_HUMANO and "sem API" in motivo


def test_plataforma_respondeu_e_do_robo_se_ha_robo_senao_de_gente():
    """Canal robô e manual do ML têm robô (o cérebro assume os manuais do ML);
    canal api e manual de outra plataforma não — é gente no Seller Center."""
    fala = _msg("recebida", status="registrada")
    cod, _, motivo = _status(_ch(canal="robo", plataforma="ml"), fala)
    assert cod == svc.ABA_ANALISE_ROBO and "robô" in motivo
    cod, _, motivo = _status(_ch(canal="manual", plataforma="ml"), fala)
    assert cod == svc.ABA_ANALISE_ROBO
    cod, _, motivo = _status(_ch(canal="api", plataforma="shopee"), fala)
    assert cod == svc.ABA_ANALISE_HUMANO and "Seller Center" in motivo
    cod, _, _ = _status(_ch(canal="manual", plataforma="shopee"), fala)
    assert cod == svc.ABA_ANALISE_HUMANO


def test_robo_leu_a_resposta_e_decidiu_aguardar():
    """294068 / 288409: "Plataforma respondeu" mesmo depois de o robô decidir aguardar."""
    fala = _msg("recebida", status="registrada", minutos=0)
    analise = _msg("sistema", tipo="analise", minutos=5, texto="… → aguardar a plataforma")
    cod, _, motivo = _status(_ch(canal="robo"), fala, analise, esperar=True)
    assert cod == svc.ABA_AGUARD_PLATAFORMA and "aguardar" in motivo
    # sem análise depois da fala, continua com o robô
    cod, _, _ = _status(_ch(canal="robo"), fala)
    assert cod == svc.ABA_ANALISE_ROBO


def test_status_oficial_e_resposta_ja_analisada():
    ch = _ch(canal="robo", status_plataforma=svc.STATUS_EM_ANALISE,
             status_plataforma_at=T0 - timedelta(days=1))
    fala = _msg("recebida", status="registrada")
    analise = _msg("sistema", tipo="analise", minutos=2)
    cod, quando, motivo = _status(ch, fala, analise, esperar=True)
    assert (cod, quando) == (svc.ABA_AGUARD_PLATAFORMA, ch.status_plataforma_at)
    assert motivo == "em análise na plataforma"
    assert _status(ch, fala)[0] == svc.ABA_ANALISE_ROBO
    ch.status_plataforma = svc.STATUS_REEMBOLSO_PAGO
    assert _status(ch, _msg("enviada", minutos=-1))[2] == "reembolso pago — 24 h de carência"


def test_cerebro_pediu_humano_continua_valendo():
    fala = _msg("recebida", status="registrada")
    analise = _msg("sistema", tipo="analise", minutos=1)
    cod, _, motivo = _status(_ch(canal="robo"), fala, analise, humano=True)
    assert cod == svc.ABA_ANALISE_HUMANO and motivo == "o robô pediu revisão humana"


def test_shopee_pediu_prova_e_humano_ate_mandarmos_algo():
    """Decisão do Vinicius 19/09: prova é humano."""
    ch = _ch(status_plataforma=svc.STATUS_PROVA, status_plataforma_at=T0)
    cod, _, motivo = _status(ch, _msg("recebida", status="registrada", minutos=1))
    assert (cod, motivo) == (svc.ABA_ANALISE_HUMANO, "Shopee pediu prova adicional")
    # a prova saiu (o acompanhamento manda as fotos pela API) → bola com a Shopee
    cod, _, motivo = _status(ch, _msg("enviada", minutos=2, tipo="replica"))
    assert cod == svc.ABA_AGUARD_PLATAFORMA and "prova enviada" in motivo


def test_prova_ja_enviada_e_shopee_respondeu_cai_na_regra_7():
    """19/09 (ajuste A6): a prova saiu e a Shopee respondeu em seguida — a ÚLTIMA fala
    é dela, mas já mandamos algo depois do pedido; não é "pediu prova" de novo, é a
    regra 7 (plataforma respondeu → robô se há robô, senão gente). A listagem olha o
    histórico inteiro e passa `nossa_fala_apos_status`."""
    resposta = _msg("recebida", status="registrada", minutos=5, tipo="resposta")
    # canal api (devolução Shopee): sem robô que responda → gente, no Seller Center
    ch = _ch(canal="api", plataforma="shopee", status_plataforma=svc.STATUS_PROVA,
             status_plataforma_at=T0)
    cod, quando, motivo = _status(ch, resposta)
    assert (cod, motivo) == (svc.ABA_ANALISE_HUMANO, "Shopee pediu prova adicional")
    cod, quando, motivo = svc.status_e_motivo_da_aba(
        ch, ultima_fala=resposta, ultima_analise=None, analise_pede_humano=False,
        nossa_fala_apos_status=True,
    )
    assert cod == svc.ABA_ANALISE_HUMANO and quando == resposta.created_at
    assert motivo == "plataforma respondeu — responder no Seller Center"
    # canal robô: o robô analisa
    ch_robo = _ch(canal="robo", plataforma="shopee", status_plataforma=svc.STATUS_PROVA,
                  status_plataforma_at=T0)
    cod, _, motivo = svc.status_e_motivo_da_aba(
        ch_robo, ultima_fala=resposta, ultima_analise=None, analise_pede_humano=False,
        nossa_fala_apos_status=True,
    )
    assert cod == svc.ABA_ANALISE_ROBO and "robô analisa" in motivo
    # o robô já leu e decidiu aguardar → Aguard. Plataforma com o motivo oficial
    analise = _msg("sistema", tipo="analise", minutos=6, texto="… → aguardar a plataforma")
    cod, quando, motivo = svc.status_e_motivo_da_aba(
        ch_robo, ultima_fala=resposta, ultima_analise=analise, analise_pede_humano=False,
        analise_pede_esperar=True, nossa_fala_apos_status=True,
    )
    assert (cod, quando) == (svc.ABA_AGUARD_PLATAFORMA, T0)
    assert motivo == "prova enviada — a Shopee analisa"


def test_instrucao_pendente_manda_pro_robo_mesmo_com_humano_pedido():
    fala = _msg("recebida", status="registrada")
    analise = _msg("sistema", tipo="analise", minutos=1)
    texto = "Responde que o pacote foi entregue dia 12 e anexa o comprovante da transportadora"
    instrucao = _msg("sistema", tipo="instrucao", minutos=3, texto=texto)
    cod, quando, motivo = _status(_ch(canal="api"), fala, analise, humano=True, instrucao=instrucao)
    assert cod == svc.ABA_ANALISE_ROBO and quando == instrucao.created_at
    assert motivo.startswith("instrução pendente pro robô: Responde que o pacote")
    assert motivo.endswith("…")


def test_sem_fala_nenhuma_e_humano_registrado_a_mao():
    cod, _, motivo = _status(_ch(), None)
    assert cod == svc.ABA_ANALISE_HUMANO and "registrado à mão" in motivo


def test_encerrado_e_concluido():
    """Encerrado = a plataforma decidiu e falta gente fechar; Concluído = pessoa fechou."""
    ch = _ch(status_plataforma=svc.STATUS_GANHAMOS, status_plataforma_at=T0)
    cod, quando, motivo = _status(ch, _msg("recebida", status="registrada", minutos=5))
    assert (cod, quando, motivo) == (svc.ABA_ENCERRADO, T0, "ganhamos")
    ch.valor_sugerido = Decimal("728.22")
    assert _status(ch, None)[2] == "ganhamos · robô sugere lucro de R$ 728,22"
    ch.status_plataforma = svc.STATUS_ENCERRADO
    assert _status(ch, None)[2].startswith("plataforma encerrou sem decisão")
    # 21/09 (Vinicius): instrução pendente TIRA do Encerrado — "qualquer status que
    # esteja, se eu mandar pro robô tem que ir pra análise dele". Quando o cérebro
    # consome (análise mais nova), a linha volta pro Encerrado.
    instrucao = _msg("sistema", tipo="instrucao", minutos=3, texto="olha de novo")
    cod, quando, motivo = _status(ch, None, instrucao=instrucao)
    assert (cod, quando) == (svc.ABA_ANALISE_ROBO, instrucao.created_at)
    assert motivo == "instrução pendente pro robô: olha de novo"
    assert _status(ch, None, instrucao=None)[0] == svc.ABA_ENCERRADO
    # pessoa fechou
    ch.resolvido = True
    ch.resolvido_at = T0 + timedelta(days=1)
    ch.valor_recuperado = Decimal("-50")
    cod, quando, motivo = _status(ch, _msg("enviada"))
    assert (cod, quando) == (svc.ABA_CONCLUIDO, ch.resolvido_at)
    assert motivo == "sem decisão da plataforma — prejuízo de R$ 50,00"
    ch.status_plataforma = svc.STATUS_PERDEMOS
    assert _status(ch, None)[2] == "perdemos — prejuízo de R$ 50,00"


def test_wrapper_antigo_devolve_so_codigo_e_data():
    cod, quando = svc.status_da_aba(_ch(), ultima_fala=_msg("enviada"), ultima_analise=None,
                                    analise_pede_humano=False)
    assert cod == svc.ABA_AGUARD_PLATAFORMA and quando == T0


def test_recusa_registrada_e_aguardando_plataforma_com_motivo():
    """296936 (Vinicius 18/09): a recusa que mandamos virava "Ganhamos". O sync grava
    `aguardando` como status oficial e a coluna diz por quê."""
    ch = _ch(canal="api", plataforma="tiktok", status_plataforma=svc.STATUS_AGUARDANDO,
             status_plataforma_at=T0)
    cod, quando, motivo = _status(ch, _msg("enviada", status="enviada", minutos=-5))
    assert (cod, quando) == (svc.ABA_AGUARD_PLATAFORMA, T0)
    assert motivo == "nossa recusa registrada — o comprador ainda pode recorrer"
    # o comprador falou DEPOIS da recusa → é a vez de alguém ler (canal api: gente)
    cod, _, _ = _status(ch, _msg("recebida", status="registrada", minutos=30))
    assert cod == svc.ABA_ANALISE_HUMANO
    # nota antiga do comprador (anterior à recusa) não muda nada
    cod, _, _ = _status(ch, _msg("recebida", status="registrada", minutos=-600))
    assert cod == svc.ABA_AGUARD_PLATAFORMA


def test_tarefa_sem_api_que_a_ia_fez_e_mandou_aguardar_e_aguard_plataforma():
    """09/11/2026 (304026/305794, Amazon Poofy): o aviso "abrir a SAFE-T à mão"
    deixava o chamado em Análise Humano mesmo depois de a IA abrir na tela e
    mandar aguardar. Análise ANTERIOR ao aviso não destrava."""
    fala = _msg("enviada", status="registrada", erro="plataforma_sem_api", minutos=0)
    analise = _msg("sistema", tipo="analise", minutos=60,
                   texto="Análise da IA de Chamado [x]: Feito na tela … → aguardar a plataforma")
    cod, quando, motivo = _status(_ch(canal="manual"), fala, analise, esperar=True)
    assert cod == svc.ABA_AGUARD_PLATAFORMA and quando == analise.created_at
    assert "aguardar" in motivo
    velha = _msg("sistema", tipo="analise", minutos=-5, texto="… → aguardar a plataforma")
    assert _status(_ch(canal="manual"), fala, velha, esperar=True)[0] == svc.ABA_ANALISE_HUMANO
    # A IA pediu gente depois do aviso: segue humano.
    assert _status(_ch(canal="manual"), fala, analise, humano=True)[0] == svc.ABA_ANALISE_HUMANO


# ─── coluna Última ação (09/11/2026) ─────────────────────────────────────

FEZ = [
    # frases reais das análises de 09/11 (o começo)
    "Análise da IA de Chamado [amazon_safet_aberta_mala_danificada]: Feito na tela (Poofy - Amazon), pela instrução do Cairo: a Amazon reembolsou … abri a SAFE-T 17991-75373-0306254 → aguardar a plataforma",
    "Análise da IA de Chamado [x]: Pela instrução do Cairo (prazo hoje 06/11), respondi ao mediador na reclamação 5595136030",
    "Análise da IA de Chamado [x]: A resposta pela API falhou, então mandei pela tela (Marquezini - Mercado Livre)",
    "Análise da IA de Chamado [x]: Respondido e negado (perfil 74, Forpaper - Mercado Livre): a consulta nova é a 493505447",
    "Análise da IA de Chamado [x]: Aberto na tela (perfil 91, Dream 2 - Mercado Livre), pela instrução do Israel: consulta 492602634",
    "Análise da IA de Chamado [x]: 2ª disputa pedida e aberta: no Assistente do Vendedor (Vortan - Shopee)",
    "Análise da IA de Chamado [x]: Contestação da devolução do Uranyx F105 12.64 Preto (voltou com a tela quebrada) aberta hoje às 12:54 na Shopee",
    "Análise da IA de Chamado [x]: 2ª disputa rejeitada em 04/11 (falta prova da preparação do envio). Hoje 18:10 pedi a reavaliação à atendente",
    "Análise da IA de Chamado [x]: A TikTok decidiu a arbitragem a favor do comprador em 26/10 15:28 e reembolsou R$ 801,64. Abri o Recorrer (Gerenciar devoluções)",
]
SO_LEU = [
    "Análise da IA de Chamado [x]: Conferido na tela (perfil 72, Aguiar - Mercado Livre), pela instrução do Cairo: as vendas …",
    "Análise da IA de Chamado [x]: Sem novidade: a contestação da devolução, aberta hoje às 09:41 com 6 fotos",
    "Análise da IA de Chamado [x]: Ganhamos: a Shopee reconheceu que enviamos o pacote corretamente",
    "Análise da IA de Chamado [x]: O comprador pediu a devolução alegando celular diferente do comprado",
    "Análise da IA de Chamado [x]: Tentei de novo (Barbosa - Shopee); nada saiu. Erros: 1) Assistente: pedi atendente 3 vezes",
    "Análise da IA de Chamado [x]: Não saiu: na reclamação 5595136030 a caixa existe, escrevi o texto e anexei as 4 fotos",
    "Análise da IA de Chamado [x]: Fui abrir o caso no suporte ao vendedor (KFA - Amazon), mas nada saiu.",
    "Análise da IA de Chamado [x]: Perfil em uso, tento na próxima rodada: o Mega - Shopee foi aberto por outro robô",
    "Análise da IA de Chamado [x]: Na tela (Atv - Tiktok) o reembolso segue. Pedimos o reembolso de R$ 220,00. → precisa de humano",
    "Análise da IA de Chamado [x]: Se pedir evidência (Upload Evidence), mandamos as fotos. → aguardar a plataforma",
    "Análise do robô [manual_confirmacao]: ML só confirmou/está analisando — aguardando → aguardar a plataforma",
]


def test_ia_fez_algo_pelo_texto_da_analise():
    for t in FEZ:
        assert svc.ia_fez_algo(t), t
    for t in SO_LEU:
        assert not svc.ia_fez_algo(t), t


def test_ultima_acao_conta_o_que_a_ia_fez_e_nao_a_tarefa_a_mao():
    """304026: aviso "abrir à mão" (05/11) → instrução do Cairo → a IA abriu a
    SAFE-T na tela (06/11): a última ação é a da IA, não o aviso."""
    aviso = _msg("enviada", status="registrada", erro="plataforma_sem_api", minutos=0)
    aviso.autor_nome = "sistema"
    instr = _msg("sistema", tipo="instrucao", status="registrada", minutos=60, texto="revisar na tela")
    instr.autor_nome = "cairo sa"
    feito = _msg("sistema", tipo="analise", status="registrada", minutos=72, texto=FEZ[0])
    feito.autor_nome = "IA de Chamado"
    conferiu = _msg("sistema", tipo="analise", status="registrada", minutos=500, texto=SO_LEU[0])
    msgs = [aviso, instr, feito, conferiu]
    quando, tipo, quem, resumo = svc.ultima_acao(msgs)
    assert (quando, tipo, quem) == (feito.created_at, "ia", "IA de Chamado")
    assert resumo.startswith("Feito na tela")
    # Só o aviso e a instrução: vale a instrução.
    assert svc.ultima_acao([aviso, instr])[1:3] == ("instrucao", "cairo sa")
    # Só o aviso (tarefa que ninguém fez): nenhuma ação. O lembrete automático
    # (instrução do "sistema") também não é ação.
    assert svc.ultima_acao([aviso]) is None
    lembrete = _msg("sistema", tipo="instrucao", status="registrada", minutos=900, texto="conferir o recurso")
    lembrete.autor_nome = "sistema"
    assert svc.ultima_acao(msgs + [lembrete])[1] == "ia"
    # A plataforma falando depois ganha.
    resp = _msg("recebida", status="recebida", minutos=600)
    assert svc.ultima_acao(msgs + [resp])[1] == "plataforma"
    # Fala nossa que não saiu não é ação.
    presa = _msg("enviada", status="pendente", minutos=700)
    assert svc.ultima_acao(msgs + [resp, presa])[1] == "plataforma"


def test_fala_que_nao_saiu_e_a_ia_mandou_aguardar_e_aguard_plataforma():
    """09/11/2026 (307410 e mais 10): a abertura/réplica não saiu ("humano: não
    achei o perfil", envio que falhou) e DEPOIS a IA fez na tela e mandou
    aguardar: Aguard. Plataforma. Sem a análise depois, segue Análise Humano."""
    ch = _ch(canal="robo")
    aguardar = _msg("sistema", tipo="analise", minutos=60, texto="Feito na tela … → aguardar a plataforma")
    velha = _msg("sistema", tipo="analise", minutos=-5, texto="… → aguardar a plataforma")
    casos = [
        _msg("enviada", status="falhou", erro="humano: não achei o perfil da loja victor mei"),
        _msg("enviada", status="falhou", erro="chamado_sem_acao"),
        _msg("enviada", status="pendente", erro="sem_perfil_adspower"),
    ]
    for fala in casos:
        cod, quando, motivo = _status(ch, fala, aguardar, esperar=True)
        assert cod == svc.ABA_AGUARD_PLATAFORMA and quando == aguardar.created_at, fala.erro
        assert "aguardar" in motivo
        assert _status(ch, fala, velha, esperar=True)[0] == svc.ABA_ANALISE_HUMANO, fala.erro
        assert _status(ch, fala)[0] == svc.ABA_ANALISE_HUMANO, fala.erro
    # Registrado à mão (sem fala nenhuma): a IA mandou aguardar → Aguard.
    assert _status(_ch(canal="manual"), None, aguardar, esperar=True)[0] == svc.ABA_AGUARD_PLATAFORMA
    assert _status(_ch(canal="manual"), None)[0] == svc.ABA_ANALISE_HUMANO
    # A IA pediu gente depois da fala presa: humano.
    pede = _msg("sistema", tipo="analise", minutos=60, texto="… → precisa de humano")
    assert _status(ch, casos[0], pede, humano=True)[0] == svc.ABA_ANALISE_HUMANO
