# ruff: noqa: E501, S608  (texto SQL; o schema vem das settings, nunca do usuário)
"""SQL do Histórico: as funções e o gatilho que gravam antes/depois no banco.

Usado pela migration 0331 (produção) e pelo conftest (testes), para os dois
terem exatamente o mesmo gatilho.

Por que gatilho no banco e não gancho no ORM: o mapeamento de 25/09/2026
achou 24 rotas de pessoas que gravam por comando direto (`delete()` em massa,
SQL em `text()`) — ex. APAGAR PREÇO da Tabela de preços — e cascatas que o
ORM nunca vê. O gatilho enxerga tudo isso, com o valor anterior.

Por que não pesa para os robôs: o gatilho tem `WHEN (a marca existe)`. O
robô não marca a transação, então o Postgres nem chama a função — só avalia
`current_setting` por linha. Os robôs fazem ~1 milhão de gravações por dia;
isso custa ~1 segundo por DIA no total.
"""

from __future__ import annotations

import re

from app.historico.mascara import _EXATOS, _LIVRES, _NEUTRO, _PALAVRA, _SUFIXO, REGRAS_TEXTO

NOME_GATILHO = "historico_captura"

# Até quantas linhas um único pedido detalha. Acima disso fica uma linha
# "e mais alterações" (ex. importar uma planilha de 5 mil produtos) e as
# demais só são contadas — cada linha detalhada custa uma subtransação.
TETO_POR_PEDIDO = 200

# Tabelas que nunca recebem o gatilho: as do próprio Histórico (menos
# historico_acesso: liberar alguém também fica registrado), as de
# máquina (logs, filas, eventos, carimbos), as de segredo puro e as cópias
# de segurança. O resto do schema recebe — inclusive tabelas criadas no
# futuro, pelo `garantir_gatilhos` diário do worker.
#
# Atendimento (25/09/2026): as tabelas que guardam TEXTO DE COMPRADOR (e a
# nossa resposta a ele) ficam de fora — a máscara do Histórico esconde
# segredo, não dado pessoal, e cada resposta pela tela copiaria para cá, por
# 365 dias, o CPF/endereço/telefone que o cliente escreveu
# (`ultima_mensagem_resumo`, `texto`, `fatos`, `texto_final`). Ficam COM o
# gatilho `atendimento_canais`, `atendimento_regras` e `atendimento_modelos`:
# trocar o modo da loja e mudar o manual da IA é exatamente o que o
# Histórico serve para mostrar (e `atendimento_categorias`, a lista de
# assuntos do manual base, pelo mesmo motivo). Parte 2 (28/09/2026): os
# índices do cartão "Cliente" também ficam de fora — `atendimento_avaliacoes_
# loja` guarda o usuário e o texto da avaliação do comprador, e os dois
# (`atendimento_pedidos_comprador` junto) são escritos pela MÁQUINA a cada
# hora: no Histórico seriam milhares de linhas que ninguém mudou.
# Etiqueta (01/10/2026, migration 0353): `atendimento_etiquetas_historico` JÁ
# é a trilha da etiqueta (de, para, motivo, quem — a troca à mão grava a
# pessoa), escrita junto com a mudança; e `atendimento_reclamacoes` é o
# espelho da plataforma, regravado pela máquina a cada leitura. Fora as duas.
# Avaliações (02/10/2026, migration 0358): `atendimento_avaliacoes_loja`
# ganhou a pendência, a mídia e a opinião do ML — continua fora (já estava):
# é texto de comprador regravado pela máquina a cada 30 min. O "marcar como
# tratada" da pessoa fica na própria linha (`tratada_por`/`tratada_em`).
# Carrinho e redes (02/10/2026, migration 0362): `atendimento_carrinhos`
# guarda o retrato do LOJISTA (nome, e-mail, telefone) e é regravado pela
# máquina a cada leitura do site; `atendimento_comentarios` é texto de
# pessoa (o comentário público) e `atendimento_publicacoes` o espelho da rede,
# os dois regravados pelo leitor das redes. Fora as três. O "marcar como
# resolvido" do carrinho fica na própria linha (`tratado_por`/`tratado_em`).
# Mensagens automáticas (05/10/2026, migration 0366): o REGISTRO
# (`atendimento_automacao_registros`) é escrito pela máquina — ~1.500 linhas
# por dia, cada uma inserida, decidida e comparada (4 a 5 mil "alterações"
# por dia que ninguém fez), com o id do comprador e o pedido. Fora. A REGRA
# (`atendimento_automacao_regras`: o modo da loja, o texto, o horário) fica
# COM o gatilho: quem ligou o envio de qual automação em qual loja é
# exatamente o que o Histórico serve para mostrar.
# Flex (02/10/2026, migration 0367): `flex_pedido` (o shipment check regrava a
# cada minuto), `flex_anuncio_estado` (a varredura recalcula toda rodada) e
# `flex_log` (já É a trilha: antes/depois, modo e resultado) são da máquina,
# como `flex_conta` (a assinatura relida de hora em hora) e `flex_emergencia`
# (o andamento do job, regravado a cada poucos segundos — quem apertou fica na
# própria linha e na trilha). A aprovação de uma pessoa fica na própria linha
# (`aprovado_por`) e no log. A tabela de override manual, quando existir, fica
# COM o gatilho.
# Conferência Shopee (06/10/2026, migration 0375): a execução (prazos, relatório
# congelado), a coleta (a fila do executor do Mac, regravada a cada passo) e o
# saldo de Ads lido em cada coleta são da máquina; quem apertou "Gerar agora"
# fica na própria execução (`criado_por`).
# Garantias (07/10/2026, migration 0380): o cadastro guarda NOME e CPF do
# cliente, e o atendimento copia o TEXTO e os anexos da conversa — mesma razão
# do atendimento. As quatro já têm trilha própria (`garantia_log`: quem
# consultou, cadastrou, alterou — CPF mascarado — e o robô que recalculou), e
# o Histórico geral continua com o evento de cada ação (nomes.ACOES).
# Troca de produto (07/10/2026, migration 0383): `atendimento_trocas` guarda a
# resposta do comprador colada como prova do aceite (`aceite_texto`) e JÁ É a
# trilha da troca (quem, quando, cada passo no Bling). Fora. O que a troca muda
# em `bling_orders` e `nf_faturamento` continua no Histórico, em nome de quem
# clicou (cada commit dos passos nasce marcado pelo `after_begin`).
# E-mail no /atendimento (08/10/2026, migration 0387): o que a PONTE decide de
# cada e-mail (`mail_message_meta`) e as pastas que ela vê (`mail_folders`) são
# escritos pela máquina a cada minuto. Fora. A configuração da caixa
# (`mail_mailbox_settings`: quem ligou a ponte, quem passou o envio para
# "real"), a ligação fila ↔ conversa (`mail_outbox_meta`: quem resolveu um
# envio incerto) e a regra de palavras das pastas são de pessoa: ficam. O que o
# conector v2 escreve a cada volta (`mail_agente_v2`, `mail_message_tuta`,
# `mail_reconciliation`) também é máquina: fora.
# Aba E-mail › Caixas (09/10/2026, migration 0388): o índice leve da caixa
# (`mail_caixa_indice`: a pasta e a loja provável de cada e-mail) é cache
# escrito pela máquina a cada minuto. Fora.
# Agente de atendimento (20/10/2026, migration 0420): `atendimento_pares` (a
# pergunta × resposta da equipe, texto de comprador generalizado, refeito de
# hora em hora), `atendimento_agente_replay` (o replay noturno, 30 dias) e
# `atendimento_site_produtos` (o instantâneo dos sites da marca, relido toda
# madrugada) são da máquina. Fora. `atendimento_fatos` fica COM o gatilho,
# como `atendimento_regras`: quem aprovou ou corrigiu um fato é exatamente o
# que o Histórico serve para mostrar.
# Zap (19/10/2026, migration 0430 — docs/zap/desenho.md §4.3): o contato
# (`atendimento_zap_contatos`: telefone, BSUID, nome do perfil), a caixa de
# entrada do webhook (`atendimento_zap_eventos`: o texto do cliente no
# `payload`) e a mídia (`atendimento_zap_midias`: o nome do arquivo) ficam
# FORA — senão "apagar os dados deste contato" (LGPD), "reprocessar" e o
# vínculo copiariam para cá, por 365 dias, exatamente o que a exclusão manda
# apagar. O app, a WABA e o número (`atendimento_zap_(apps|contas|numeros)`)
# ficam COM: os `*_enc` são BYTEA e saem como `{_arquivo: true}`, e pausar o
# envio de um número, trocar a etapa ou o token é o que o Histórico mostra.
EXCLUIDAS = re.compile(
    r"^(historico_(evento|alteracao)$|sync_logs|background_job|alembic_version$|auth_codes$"
    r"|oauth_states$|pricing_push_idempotency$|pricing_push_confirmacao$|pricing_conferencia$"
    r"|marketing_agent_heartbeat$|alerts$|verificar_margem$|perfis$"
    # O "lido" por pessoa dos alertas (M-19, 0505): um "marcar todos lidos"
    # viraria milhares de linhas aqui; os alertas já ficam fora.
    r"|alerta_leituras$"
    # trilhas que o próprio sistema já grava junto com a mudança da pessoa
    r"|products_audit$|product_links_audit$|audit_em_andamento_data$|margem_audit$"
    r"|bling_envio_evento$|bling_envio_correcao$|prioridade_estoque_movimentos$|nfse_chamada$"
    # Flex: estado e trilha escritos pela máquina
    r"|flex_(pedido|anuncio_estado|log|conta|emergencia|tag_conta|tag_leitura)$"
    # Sistema › Mudanças (0493): o pedido é escrito pelo robô e já é a trilha
    # (quem pediu/aprovou/recusou e quando); o diff inteiro seria copiado a
    # cada passo. `sistema_mudanca_aprovador` (quem aprova) fica COM.
    r"|sistema_mudanca$"
    # Perfis do AdsPower que o robô já viu (0594): escrita só pela máquina; o cadastro que ela
    # cria em `cadastros` continua com o gatilho.
    r"|adspower_servidor_auto$"
    # Produtos › Organizar (0500): a marca já é a trilha (quem ocultou e quem
    # mostrou de novo, e quando); com o gatilho, um "Ocultar 7.208 itens"
    # viraria 7.208 linhas aqui. A prévia guarda só ids por 30 min. A ação
    # continua no Histórico pelo rótulo (historico/nomes.ACOES).
    r"|organizar_(ocultos|previas)$"
    # Conciliação › rateio de despesa (0504, tarefa 14): o cabeçalho já é a trilha
    # (quem rateou, quem desfez, quando e por quê); com o gatilho, um rateio semanal do
    # Ads entre dezenas de pedidos viraria dezenas de linhas aqui. A ação continua no
    # Histórico pelo rótulo (historico/nomes.ACOES) e pelo recálculo dos pedidos.
    r"|conciliacao_rateio(s|_origens|_partes)$"
    # Conferência Shopee: rodadas, coletas e saldos lidos pela máquina (a lista
    # de lojas, `conferencia_shopee_conta`, é editada por pessoas: fica COM)
    r"|conferencia_shopee_(execucao|coleta|saldo)$"
    # e os números de cada dia que ela lê (0561)
    r"|conferencia_dia$"
    # texto de comprador (atendimento) e os índices que a máquina escreve
    r"|atendimento_(mensagens|rascunhos|avaliacoes|conversas|avaliacoes_loja"
    r"|pedidos_comprador|etiquetas_historico|reclamacoes|carrinhos|publicacoes|comentarios"
    r"|automacao_registros|trocas|pares|agente_replay|site_produtos|zap_(contatos|eventos|midias))$"
    # a ponte do e-mail: o que a máquina decide de cada e-mail e as pastas
    r"|mail_(message_meta|folders|agente_v2|message_tuta|reconciliation|caixa_indice|bridge_identities)$"
    # Garantias: nome, CPF e texto do comprador (trilha própria em garantia_log)
    # (28/10/2026: o ponteiro conversa × garantia e as pendências do robô —
    # escritos pela máquina; 06/11/2026: o caso do SAC, com o CPF e o endereço
    # do formulário — quem confirmou e encerrou fica no garantia_log)
    r"|garantias$|garantia_(atendimentos|atendimento_anexos|log|conversas|pendencias|sac)$"
    # Prazo da garantia por produto (06/11/2026): a vigência JÁ É a trilha da
    # mudança (quem, de quanto para quanto); a mudança da pessoa na linha da
    # Tabela (`pricing_products.garantia_meses`) continua no Histórico.
    r"|pricing_garantia_prazo$"
    # Envios do Threema (tarefa 16, migration 0505): o registro de cada envio
    # é escrito pela máquina e já é, ele mesmo, a trilha (quem, quando, para
    # quem). Mostrado no Histórico pela alternância "Envios Threema".
    r"|threema_envio_registro$"
    # Anúncios por variação (M-157, migration 0529): o que a leitura das
    # lojas viu e cada leitura — escritos pela máquina, dezenas de milhares
    # de linhas por dia na varredura das 10h.
    r"|listing_(variations|leituras)$"
    # Situações dos pedidos (M-173/M-180, migration 0532): o histórico de
    # situação de cada pedido (~460 trocas por dia, quase todas de robô) e as
    # alterações dentro do pedido JÁ SÃO a trilha (quem, quando, de, para).
    # O quadro `pedido_transicoes` (Cadastros, só administrador) fica COM.
    # O CEP da entrega que a loja diz (0535, 30/11/2026): escrito pelo
    # shipment check a cada leitura que muda — máquina, e é dado do cliente.
    # A situação dona no DaVinci (0684, M-1011): a troca já vai para o histórico de situação
    # (origem DaVinci, quem, quando, de, para), na mesma transação da marca.
    # A nota do pedido (0685, M-1012): só se acrescenta linha, e cada linha já diz quem, quando e o quê.
    r"|pedido_(situacao_historico|alteracoes|cep_loja|situacao_local|nota_linha)$"
    # Agenda de envio do ML e o prazo que sai dela (0536, 30/11/2026): lidas e
    # recalculadas pela máquina (a agenda todo dia, o prazo a cada minuto).
    r"|ml_(agenda_envio|prazo_agenda)$"
    # Cadastros › Banco (0562, M-439): agência e conta não vão para log, e só administrador vê. A
    # ação continua no Histórico pelo rótulo (historico/nomes.ACOES).
    r"|bancos$"
    # O que as regras de prioridade mudariam em cada pedido (0555, 03/12/2026): escrito pelo robô da
    # prioridade a cada rodada. As regras (`produto_prioridade_regras`), de pessoas, ficam COM.
    r"|prioridade_regras_registro$"
    # O que a Conferência do Estoque já pagou (0647, M-870): uma linha por armazém × pedido — um
    # lançamento de 5 dias são ~500 linhas de uma vez, e a própria linha já diz quem lançou e
    # quando. A conta a pagar gerada (`financeiro_contas`) continua COM o gatilho.
    r"|conferencia_pagamentos$"
    # Os pedidos que formaram a comissão de um mês (0664, M-955): mais de mil linhas por equipe a
    # cada lançamento; a foto (`comissao_pagamentos`) e a conta a pagar continuam COM o gatilho. E a
    # contagem diária das Pendências, escrita pelo robô.
    r"|comissao_(pagamento_pedidos|pendencias)$"
    # A trava das tentativas de senha (0667, M-948): escrita pela máquina a cada tentativa. A senha
    # nova posta pelo administrador já aparece pela própria pessoa (`users`).
    r"|senha_travas$"
    # O nome de quem foi excluído (0678, M-976): a linha 'D' de `users` já diz quem saiu.
    r"|usuarios_excluidos$)"
    r"|(_bak|bkp|backup)",
    re.I,
)

# Colunas que mudam sozinhas e não dizem nada a quem lê.
# last_used_at/ultimo_erro: carimbos do conector do Claude, gravados em toda
# conversa (até só de leitura) — não são mudança de ninguém.
# midias_contadas_em (pricing_products, 29/09/2026): toda recontagem do MEGA
# carimba TODAS as linhas com pasta, mesmo sem número novo. Um clique em
# "Recontar fotos e embalagens" virava ~86 "alterações" em nome de quem
# clicou; as contagens em si continuam registradas quando mudam.
_RUIDO = ("updated_at", "atualizado_em", "last_used_at", "ultimo_erro", "midias_contadas_em")
# codigo_vinculo (store_info, M-1005, 17/12/2026): o número próprio da conta é escondido (nenhuma
# tela mostra) e nunca muda depois de nascer: fica fora da linha inteira da conta criada/apagada.
_RUIDO_CRIACAO = ("updated_at", "atualizado_em", "created_at", "criado_em", "codigo_vinculo")

# Colunas que identificam a linha na tela ("dg053", "kia", "pedido 293114").
_IDENT = (
    "id", "sku", "apelido", "nome", "name", "account_name", "titulo", "numero", "codigo",
    "razao_social", "slug", "label", "email", "pedido", "numero_pedido", "bling_id",
    "marketplace", "platform", "plataforma", "pedido_bling", "pedido_marketplace",
    "apelido_override", "tarefa",
)
# Mesma ordem de routers/historico._ROTULOS (nome da linha na tela).
_ROTULO = (
    "sku", "apelido", "nome", "name", "account_name", "titulo", "numero", "codigo",
    "razao_social", "slug", "label", "pedido_bling", "pedido_marketplace",
    "apelido_override", "tarefa",
)


def _limpa_texto_sql(tipos=("token", "palavra")) -> str:
    expr = "t"
    for _py, _troca, pg, troca_pg, flags, tipo in REGRAS_TEXTO:
        if tipo not in tipos:
            continue
        assert "'" not in pg and "'" not in troca_pg
        expr = f"regexp_replace({expr}, '{pg}', '{troca_pg}', '{flags}')"
    return expr


def _lista(valores) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in sorted(valores))


def funcoes(schema: str) -> list[str]:
    """CREATE OR REPLACE das funções, na ordem em que dependem umas das outras."""
    s = schema
    return [
        # --- é segredo? (mesma regra de mascara.e_segredo) -----------------
        f"""
CREATE OR REPLACE FUNCTION {s}.historico_e_segredo(k text) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN lower(k) IN ({_lista(_LIVRES)}) THEN false
    WHEN lower(k) IN ({_lista(_EXATOS)}) THEN true
    WHEN lower(k) ~ '{_NEUTRO.pattern}' THEN false
    ELSE lower(k) ~ '{_PALAVRA.pattern}' OR lower(k) ~ '{_SUFIXO.pattern}'
  END
$$""",
        # --- texto livre: senha escrita, token, link com chave ----------------
        # Gerado de mascara.REGRAS_TEXTO (a mesma lista do corpo dos pedidos).
        f"""
CREATE OR REPLACE FUNCTION {s}.historico_limpa_texto(t text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
  SELECT {_limpa_texto_sql()}
$$""",
        # --- nome da linha (rótulo, identificação): só as regras de token ------
        # ("Camiseta Basic Feminina" e "PIN-001" têm de continuar buscáveis)
        f"""
CREATE OR REPLACE FUNCTION {s}.historico_limpa_rotulo(t text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
  SELECT {_limpa_texto_sql(("token",))}
$$""",
        # --- JSON: limpa chave secreta em qualquer profundidade --------------
        f"""
CREATE OR REPLACE FUNCTION {s}.historico_limpa_json(j jsonb) RETURNS jsonb
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE
  r jsonb;
  k text;
  x jsonb;
BEGIN
  CASE jsonb_typeof(j)
    WHEN 'string' THEN
      RETURN to_jsonb({s}.historico_limpa_texto(j #>> '{{}}'));
    WHEN 'object' THEN
      r := '{{}}'::jsonb;
      FOR k, x IN SELECT e.key, e.value FROM jsonb_each(j) e LOOP
        IF {s}.historico_e_segredo(k) AND x <> 'null'::jsonb THEN
          r := r || jsonb_build_object(k, jsonb_build_object('_oculto', true));
        ELSE
          r := r || jsonb_build_object(k, {s}.historico_limpa_json(x));
        END IF;
      END LOOP;
      RETURN r;
    WHEN 'array' THEN
      SELECT coalesce(jsonb_agg({s}.historico_limpa_json(e.value) ORDER BY e.i), '[]'::jsonb)
        INTO r FROM jsonb_array_elements(j) WITH ORDINALITY AS e(value, i);
      RETURN r;
    ELSE
      RETURN j;
  END CASE;
END
$$""",
        # --- um valor de coluna, pronto para guardar -------------------------
        f"""
CREATE OR REPLACE FUNCTION {s}.historico_valor(k text, v jsonb, binario boolean) RETURNS jsonb
LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
  IF v IS NULL OR v = 'null'::jsonb THEN
    RETURN 'null'::jsonb;
  END IF;
  IF binario THEN
    RETURN jsonb_build_object('_arquivo', true, 'bytes', greatest((length(v #>> '{{}}') - 2) / 2, 0));
  END IF;
  IF {s}.historico_e_segredo(k) THEN
    RETURN jsonb_build_object('_oculto', true);
  END IF;
  IF length(v::text) > 20000 THEN
    RETURN jsonb_build_object('_longo', true, 'caracteres', length(v::text));
  END IF;
  v := {s}.historico_limpa_json(v);
  IF length(v::text) > 4000 THEN
    RETURN jsonb_build_object('_longo', true, 'caracteres', length(v::text));
  END IF;
  RETURN v;
END
$$""",
        # --- o gatilho --------------------------------------------------------
        f"""
CREATE OR REPLACE FUNCTION {s}.historico_captura() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  v_ator_txt text;
  v_req_txt text;
  v_conta text;
  v_n int;
  v_ator uuid;
  v_req uuid;
  v_old jsonb;
  v_new jsonb;
  v_linha jsonb;
  v_antes jsonb := '{{}}'::jsonb;
  v_depois jsonb := '{{}}'::jsonb;
  v_ident jsonb;
  v_bin text[];
  k text;
BEGIN
  -- Nada aqui fora pode dar erro: só leitura de marca e contagem.
  v_ator_txt := current_setting('davinci.ator', true);
  IF v_ator_txt IS NULL OR v_ator_txt !~ '^[0-9a-fA-F-]{{36}}$' THEN
    RETURN NULL;
  END IF;
  v_req_txt := coalesce(current_setting('davinci.req', true), '');

  -- Teto POR PEDIDO (não por transação: rota que comita a cada linha não
  -- escapa). A marca de sessão guarda "pedido:n"; na primeira linha do pedido
  -- nesta conexão (cada commit pode pegar outra do pool) o ponto de partida é
  -- o que o pedido já gravou. Checado antes de qualquer trabalho: acima do
  -- teto a linha só conta.
  v_conta := coalesce(current_setting('davinci.hist_conta', true), '');
  IF v_req_txt <> '' AND split_part(v_conta, ':', 1) = v_req_txt
     AND split_part(v_conta, ':', 2) ~ '^[0-9]+$' THEN
    v_n := split_part(v_conta, ':', 2)::int + 1;
  ELSIF v_req_txt ~ '^[0-9a-fA-F-]{{36}}$' THEN
    SELECT count(*)::int + 1 INTO v_n FROM {s}.historico_alteracao WHERE req_id = v_req_txt::uuid;
  ELSE
    v_n := 1;
  END IF;
  PERFORM set_config('davinci.hist_conta', v_req_txt || ':' || v_n, false);
  IF v_n > {TETO_POR_PEDIDO} THEN
    IF v_n = {TETO_POR_PEDIDO} + 1 THEN
      BEGIN
        INSERT INTO {s}.historico_alteracao (req_id, ator_id, tabela, operacao, rotulo, app)
        VALUES (nullif(v_req_txt, '')::uuid, v_ator_txt::uuid, TG_TABLE_NAME, 'X',
                'mais alterações nesta ação (não detalhadas)', current_setting('application_name', true));
      EXCEPTION WHEN OTHERS THEN
        RAISE WARNING 'historico_captura falhou em %: %', TG_TABLE_NAME, SQLERRM;
      END;
    END IF;
    RETURN NULL;
  END IF;

  -- Bloco protegido: se registrar der erro (tipo estranho, disco, o que for),
  -- a mudança da pessoa passa assim mesmo — o Histórico nunca trava ninguém.
  BEGIN
    v_ator := v_ator_txt::uuid;
    v_req := nullif(v_req_txt, '')::uuid;
    IF TG_OP <> 'INSERT' THEN v_old := to_jsonb(OLD); END IF;
    IF TG_OP <> 'DELETE' THEN v_new := to_jsonb(NEW); END IF;
    v_linha := coalesce(v_new, v_old);

    SELECT coalesce(array_agg(a.attname::text), '{{}}') INTO v_bin
      FROM pg_attribute a
     WHERE a.attrelid = TG_RELID AND a.attnum > 0 AND NOT a.attisdropped
       AND a.atttypid = 'bytea'::regtype;

    IF TG_OP = 'UPDATE' THEN
      FOR k IN SELECT jsonb_object_keys(v_new) LOOP
        CONTINUE WHEN k IN ({_lista(_RUIDO)});
        IF (v_new -> k) IS DISTINCT FROM (v_old -> k) THEN
          v_antes := v_antes || jsonb_build_object(k, {s}.historico_valor(k, v_old -> k, k = ANY(v_bin)));
          v_depois := v_depois || jsonb_build_object(k, {s}.historico_valor(k, v_new -> k, k = ANY(v_bin)));
        END IF;
      END LOOP;
      IF v_depois = '{{}}'::jsonb THEN
        -- só mudou carimbo de horário: devolve a vaga do teto
        PERFORM set_config('davinci.hist_conta', v_req_txt || ':' || (v_n - 1), false);
        RETURN NULL;
      END IF;
    ELSE
      FOR k IN SELECT jsonb_object_keys(v_linha) LOOP
        CONTINUE WHEN k IN ({_lista(_RUIDO_CRIACAO)}) OR (v_linha -> k) = 'null'::jsonb;
        IF TG_OP = 'INSERT' THEN
          v_depois := v_depois || jsonb_build_object(k, {s}.historico_valor(k, v_linha -> k, k = ANY(v_bin)));
        ELSE
          v_antes := v_antes || jsonb_build_object(k, {s}.historico_valor(k, v_linha -> k, k = ANY(v_bin)));
        END IF;
      END LOOP;
    END IF;

    -- Identificação da linha, com texto limpo (nome com "senha 1234" também).
    SELECT coalesce(jsonb_object_agg(
             e.key,
             CASE WHEN jsonb_typeof(e.value) = 'string'
                  THEN to_jsonb({s}.historico_limpa_rotulo(e.value #>> '{{}}'))
                  ELSE e.value END), '{{}}'::jsonb)
      INTO v_ident
      FROM jsonb_each(v_linha) e
     WHERE (e.key IN ({_lista(_IDENT)}) OR e.key LIKE '%\\_id' ESCAPE '\\')
       AND NOT {s}.historico_e_segredo(e.key)
       AND jsonb_typeof(e.value) IN ('string', 'number');

    INSERT INTO {s}.historico_alteracao
      (req_id, ator_id, tabela, operacao, registro_id, rotulo, antes, depois, ident, app)
    VALUES (
      v_req, v_ator, TG_TABLE_NAME, left(TG_OP, 1), v_linha ->> 'id',
      left({s}.historico_limpa_rotulo(coalesce({", ".join(f"nullif(v_linha ->> '{c}', '')" for c in _ROTULO)})), 200),
      nullif(v_antes, '{{}}'::jsonb), nullif(v_depois, '{{}}'::jsonb), v_ident,
      current_setting('application_name', true)
    );
  EXCEPTION WHEN OTHERS THEN
    RAISE WARNING 'historico_captura falhou em %: %', TG_TABLE_NAME, SQLERRM;
  END;
  RETURN NULL;
END
$$""",
    ]


def criar_gatilho(schema: str, tabela: str) -> str:
    q = '"' + tabela.replace('"', '""') + '"'
    return (
        f"CREATE TRIGGER {NOME_GATILHO} AFTER INSERT OR UPDATE OR DELETE ON {schema}.{q} "
        f"FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '') "
        f"EXECUTE FUNCTION {schema}.historico_captura()"
    )


# Tabelas comuns e particionadas (não as partições: o gatilho da mãe vale
# para elas) que ainda não têm o gatilho.
TABELAS_SEM_GATILHO = """
SELECT c.relname
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = :schema
   AND c.relkind IN ('r', 'p')
   AND NOT c.relispartition
   AND NOT EXISTS (
     SELECT 1 FROM pg_trigger t WHERE t.tgrelid = c.oid AND t.tgname = :gatilho
   )
 ORDER BY c.relname
"""


# As que JÁ têm o gatilho (mesmo filtro: a partição herda o da mãe e só sai por ela).
TABELAS_COM_GATILHO = """
SELECT c.relname
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = :schema
   AND c.relkind IN ('r', 'p')
   AND NOT c.relispartition
   AND EXISTS (
     SELECT 1 FROM pg_trigger t WHERE t.tgrelid = c.oid AND t.tgname = :gatilho
   )
 ORDER BY c.relname
"""


def remover_gatilho(schema: str, tabela: str) -> str:
    q = '"' + tabela.replace('"', '""') + '"'
    return f"DROP TRIGGER IF EXISTS {NOME_GATILHO} ON {schema}.{q}"


def a_cobrir(nomes: list[str]) -> list[str]:
    return [n for n in nomes if not EXCLUIDAS.search(n)]


# Só as tabelas do rateio (tarefa 14), o registro do robô da prioridade (M-356), o histórico por
# dia da Conferência (M-433) e os bancos (M-439) perdem o gatilho sozinhos: entraram na EXCLUIDAS
# junto com a criação.
# Outras tabelas da EXCLUIDAS que hoje estão com o gatilho na produção
# (organizar_ocultos/organizar_previas e mail_bridge_identities, conferido no dump de 19/11) ficam
# como estão: tirar delas muda o Histórico de outra tela e precisa do OK do dono, item a item.
_TIRAR_GATILHO = re.compile(
    r"^(conciliacao_rateio(s|_origens|_partes)|prioridade_regras_registro|conferencia_dia"
    # M-955: um worker de antes, subindo com a 0664 já no banco, poria o gatilho nas duas.
    r"|comissao_pagamento_pedidos|comissao_pendencias|bancos"
    # M-948: o mesmo com a 0667; M-976, com a 0678.
    r"|senha_travas|usuarios_excluidos)$"
)


def a_descobrir(nomes: list[str]) -> list[str]:
    """Das tabelas COM o gatilho, as que a EXCLUIDAS manda tirar (por ora, só as
    do _TIRAR_GATILHO)."""
    return [n for n in nomes if EXCLUIDAS.search(n) and _TIRAR_GATILHO.search(n)]
