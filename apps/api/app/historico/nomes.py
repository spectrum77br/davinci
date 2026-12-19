"""Nomes que o Eduardo reconhece, em vez de rota e nome de coluna.

Um lugar só para os dicionários (lição da Auditoria de pedidos, que tinha 3
rótulos para 9 origens e mostrava código cru). Todo nome tem plano B legível:
o que não está aqui aparece com "_" trocado por espaço.
"""

from __future__ import annotations

import re

from app.services.pricing.posicoes import POSICOES

# --- tela em que a pessoa estava (página do front, pelo Referer) ------------
# Nome do MENU ou da ABA, que é o que a pessoa clica. Prefixo mais longo vence.
# M-966 (16/12/2026): o CAMINHO INTEIRO, item do menu › aba › subaba, sem o título da seção do menu
# e sem repetir o nível igual ao de cima ("Cadastros › Contas › Contas" = "Cadastros › Contas").
# Trocou um nome aqui? O de antes vai para TELAS_RENOMEADAS. Os nomes que o site e o ERP podem
# mandar no cabeçalho X-DaVinci-Local estão em locais.py.
PAGINAS: dict[str, str] = {
    "/celulares": "Celulares",
    # M-527 (06/12/2026): a Tabela de preços virou "Vendas" (só o nome; a rota fica). Os registros
    # antigos ficam com "Tabela de preços" e o filtro acha os dois (TELAS_RENOMEADAS, abaixo).
    "/pricing/contas": "Vendas › Contas",
    "/pricing/produtos": "Vendas › Produtos",
    # Concorrência saiu em 13/11/2026; fica para os registros antigos.
    "/pricing/concorrencia": "Vendas › Concorrência",
    # Faturamento virou botão da Tabela de Preços em 13/11/2026.
    "/pricing/faturamento": "Vendas › Faturamento",
    # M-956 (15/12/2026): a Comissão é subaba do Faturamento.
    "/pricing/comissao": "Vendas › Faturamento › Comissão",
    "/pricing/conferencia": "Vendas › Ads",
    "/pricing/tarefas": "Vendas › Gerente › Tarefas",
    "/pricing/resumo": "Vendas › Gerente › Resumo",
    "/pricing/chamados": "Vendas › Gerente › Chamados",
    "/pricing": "Vendas",
    "/produtos": "Produtos",
    # Anúncios virou aba de Produtos em 13/11/2026 (/anuncios redireciona).
    "/anuncios": "Produtos › Anúncios",
    "/marketing": "Marketing",
    "/margem-audit": "Auditoria de pedidos",
    "/margem": "Conciliação › Margem",
    "/conciliacao": "Conciliação",
    "/faturamento": "Vendas › Faturamento",
    "/controle-estoque": "Controle de Estoque",
    # 16/11/2026: a tela de antes (abas Acompanhamento/Fraude/Lançamentos) ficou
    # guardada fora do menu; o painel novo passou a morar em /devolucoes.
    "/devolucoes-antigo": "Devoluções (tela antiga)",
    "/devolucoes": "Devoluções",
    "/reembolso": "Reembolso",
    "/logistica": "Logística",
    # Notas fiscais virou aba da Logística em 17/11/2026 (Novos procedimentos 7;
    # /notas-fiscais redireciona para /logistica?tab=notas).
    "/notas-fiscais": "Logística › Notas fiscais",
    "/chamados": "Chamados",
    # M-727 (10/12/2026): Contas a pagar e Contas a receber viraram as abas Pagar e Receber de
    # Financeiro › Contas; os endereços antigos levam à aba certa.
    "/financeiro/contas": "Financeiro › Contas",
    "/financeiro/contas/pagar": "Financeiro › Contas › Pagar",
    "/financeiro/contas/receber": "Financeiro › Contas › Receber",
    "/financeiro/contas/gerente": "Financeiro › Contas › Gerente",
    # M-805 (11/12/2026): o Consórcio virou a aba Consórcio da Contas (/financeiro/contas/consorcio;
    # /financeiro/consorcio leva para lá).
    "/financeiro/contas/consorcio": "Financeiro › Contas › Consórcio",
    "/financeiro/contas-a-pagar": "Financeiro › Contas › Pagar",
    "/financeiro/contas-a-receber": "Financeiro › Contas › Receber",
    "/financeiro/valuation": "Valuation",
    "/financeiro/consorcio": "Financeiro › Contas › Consórcio",
    "/financeiro/suprimentos": "Compras › Certificações",
    "/financeiro/simulacao": "Simulação",
    "/financeiro/dnp": "DNP",
    "/imobilizado": "Cadastros › Imobilizado",
    "/cadastro-produtos": "Cadastros › Estoque",
    "/cadastro-centro-custo": "Cadastros › Conciliação › Centro de custo",
    "/garantias": "Atendimento › Garantia",
    # M-517 (05/12/2026): a tela Importação virou "Compras" (só o nome; a rota fica). Os registros
    # antigos ficam com "Importação" e o filtro acha os dois (TELAS_RENOMEADAS, abaixo).
    "/importacao": "Compras",
    # Integrações virou aba de Cadastros em 17/11/2026, com o Histórico dentro (antes Sistema ›
    # Histórico). M-966 (16/12/2026): o Histórico passa a Cadastros › Usuários.
    "/sincronizacoes": "Cadastros › Integrações › Sincronizações",
    "/integrations": "Cadastros › Integrações",
    "/alertas": "Cadastros › Integrações › Alertas",
    "/sync-logs": "Sync logs",
    "/historico": "Cadastros › Usuários › Histórico",
    "/usuarios-historico": "Cadastros › Usuários › Histórico",
    "/companies": "Cadastros › Empresas",
    "/bancos": "Cadastros › Banco",
    "/cadastros": "Cadastros",
    # M-148 (28/11/2026): Cadastros virou grupo com 11 sub-abas, cada uma em /cadastros/<sub-aba>
    # (a tela Cadastros virou Lojas e-mail/celular/servidor e a de Cadastros › Produtos, Produtos
    # categoria/condições/cor, Tag de envio e Categoria de venda). Os endereços de antes ficam
    # para os registros antigos.
    # M-181 (29/11/2026): "Lojas" virou "Contas" (só o nome; as rotas ficam). Como na troca de
    # 17/11 (Sistema › Histórico → Integrações › Histórico), os registros antigos ficam com o nome
    # que tinham ("Cadastros › Lojas…", "viu a senha da loja"): nada muda no banco (a leitura mostra
    # o nome de hoje, M-966).
    # M-654 (08/12/2026): Categoria de venda virou Venda categoria e Produtos categoria/condições/
    # cor/composição/modelo viraram Estoque … (só o nome; as rotas ficam). Os registros antigos
    # ficam com o nome de antes e o filtro acha os dois (TELAS_RENOMEADAS, abaixo).
    # M-692 (10/12/2026): as 15 sub-abas viraram 6 grupos (Conciliação, Contas, Estoque, Marketing,
    # Pedidos, Venda) e a aba ganhou o nome de dentro do grupo: "Contas celular" → "Contas › Celular".
    "/cadastros/categoria-venda": "Cadastros › Venda › Categoria",
    # M-918 (15/12/2026, migration 0658): as equipes de venda.
    "/cadastros/venda-equipe": "Cadastros › Venda › Equipe",
    "/cadastros/centro-custo": "Cadastros › Conciliação › Centro de custo",
    # M-726 (10/12/2026): o grupo Financeiro, com Fornecedor e Cliente.
    "/cadastros/financeiro-cliente": "Cadastros › Financeiro › Cliente",
    "/cadastros/financeiro-fornecedor": "Cadastros › Financeiro › Fornecedor",
    # M-972 (16/12/2026): os modelos (o casamento é por trecho inteiro: não caem nos de cima).
    "/cadastros/financeiro-cliente-modelo": "Cadastros › Financeiro › Cliente modelo",
    "/cadastros/financeiro-fornecedor-modelo": "Cadastros › Financeiro › Fornecedor modelo",
    # M-1068 (17/12/2026): a aba Banco (/bancos, acima, fica para os registros antigos) virou a Conta
    # financeira do grupo Financeiro.
    "/cadastros/financeiro-conta-financeira": "Cadastros › Financeiro › Conta financeira",
    # M-1119 (19/12/2026): a aba Conta financeira ganhou as subabas Banco e Categoria (os cadastros da
    # M-1118); a subaba Conta financeira segue "Cadastros › Financeiro › Conta financeira" (o nome não
    # repete).
    "/cadastros/financeiro-conta-banco": "Cadastros › Financeiro › Conta financeira › Banco",
    "/cadastros/financeiro-conta-categoria": "Cadastros › Financeiro › Conta financeira › Categoria",
    # M-1094 (Financeiro fase 2, 17/12/2026): a aba Categoria (a categoria financeira).
    # M-1116 (19/12/2026): virou a subaba Categoria de Cadastros › Financeiro › Contas, ao lado
    # do Grupo e do Tipo (o nome de antes, em TELAS_RENOMEADAS).
    "/cadastros/financeiro-categoria": "Cadastros › Financeiro › Contas › Categoria",
    "/cadastros/financeiro-categoria-grupo": "Cadastros › Financeiro › Contas › Grupo",
    "/cadastros/financeiro-categoria-tipo": "Cadastros › Financeiro › Contas › Tipo",
    # M-1103 (Financeiro passo 3, 18/12/2026): Fornecedor e Cliente viraram o Parceiro, e os modelos
    # o Parceiro modelo (as abas de cima ficam para os registros antigos; o casamento é por trecho
    # inteiro: o Parceiro não pega o Parceiro modelo).
    "/cadastros/financeiro-parceiro": "Cadastros › Financeiro › Parceiro",
    # M-1117 (19/12/2026): o Parceiro modelo virou a subaba Categoria de Cadastros › Financeiro ›
    # Parceiro (a categoria de parceiro; o nome de antes, em TELAS_RENOMEADAS). A subaba Parceiro
    # segue "Cadastros › Financeiro › Parceiro" (o nome não repete).
    "/cadastros/financeiro-parceiro-modelo": "Cadastros › Financeiro › Parceiro › Categoria",
    # M-1106 (Financeiro fase 3, 18/12/2026): a aba Regra de lançamento (as 7 junções). M-1121
    # (19/12/2026): a aba saiu (o endereço leva a Cadastros › Financeiro); fica para os registros
    # antigos.
    "/cadastros/financeiro-regra-lancamento": "Cadastros › Financeiro › Regra de lançamento",
    "/cadastros/lojas-celular": "Cadastros › Contas › Celular",
    "/cadastros/lojas-email": "Cadastros › Contas › E-mail",
    "/cadastros/lojas-servidor": "Cadastros › Contas › Servidor",
    # M-756 (11/12/2026, migration 0617): o cadastro único das plataformas.
    "/cadastros/plataforma": "Cadastros › Contas › Plataforma",
    # M-857 (13/12/2026): a aba "Marcas" virou "Marcas x sites" (só o nome; o caminho fica), com o
    # grupo no meio. O nome de antes vai para TELAS_RENOMEADAS.
    "/cadastros/marcas": "Cadastros › Marketing › Marcas x sites",
    # M-533 (06/12/2026): as origens fiscais da M-532 (só administrador).
    "/cadastros/origem-fiscal": "Cadastros › Estoque › Origem fiscal",
    # M-172 (29/11/2026, migration 0532): o quadro de transições de situação dos pedidos.
    # M-692 (10/12/2026): as situações ativas dos pedidos, só de ver.
    # M-746 (11/12/2026): os tipos de reembolso, só de ver.
    # M-832 (13/12/2026): a aba Reembolso saiu (a página só redireciona); fica para o histórico antigo.
    "/cadastros/pedidos-reembolso": "Cadastros › Pedidos › Reembolso",
    # M-832 (13/12/2026, migration 0633): os serviços da Manutenção, com o Valor máximo.
    "/cadastros/pedidos-servicos": "Cadastros › Pedidos › Serviços",
    "/cadastros/pedidos-situacao": "Cadastros › Pedidos › Situação",
    "/cadastros/pedidos-transicoes": "Cadastros › Pedidos › Transições",
    "/cadastros/produtos-categoria": "Cadastros › Estoque › Categoria",
    # M-208 (01/12/2026, migration 0538): as composições e os modelos de cada centro de custo.
    "/cadastros/produtos-composicao": "Cadastros › Estoque › Composição",
    "/cadastros/produtos-condicoes": "Cadastros › Estoque › Condições",
    "/cadastros/produtos-cor": "Cadastros › Estoque › Cor",
    "/cadastros/produtos-modelo": "Cadastros › Estoque › Modelo",
    # M-719 (10/12/2026): a aba "Redes sociais" virou "Marcas x redes sociais" (só o nome; o
    # caminho fica), com o grupo no meio como as mensagens ("Cadastros › Marketing › Marcas x redes
    # sociais"). Os dois nomes de antes vão para TELAS_RENOMEADAS.
    "/cadastros/redes-sociais": "Cadastros › Marketing › Marcas x redes sociais",
    # M-720 (10/12/2026, migration 0610): o cadastro das redes (as colunas da Marcas x redes
    # sociais). Com "Marketing" no meio: "Cadastros › Redes sociais" é o nome de antes da Marcas x
    # redes sociais (TELAS_RENOMEADAS) e o filtro por tela misturaria as duas.
    "/cadastros/redes-sociais-cadastro": "Cadastros › Marketing › Redes sociais",
    # M-788 (11/12/2026, migration 0620): Cadastros › Marketing › Insumos e › Tipos.
    "/cadastros/marketing-insumos": "Cadastros › Marketing › Insumos",
    "/cadastros/marketing-tipos": "Cadastros › Marketing › Tipos",
    "/cadastros/tag-envio": "Cadastros › Estoque › Tag de envio",
    # M-731 (10/12/2026): o grupo Atendimento, no fim de Cadastros — Contas (as caixas de todas
    # as contas, que eram a aba "Contas e modo" do Atendimento) e Zap (números do WhatsApp e
    # Apps da Meta).
    "/cadastros/atendimento-contas": "Cadastros › Atendimento › Contas",
    "/cadastros/atendimento-zap": "Cadastros › Atendimento › Zap",
    "/store-info": "Cadastros › Contas",
    # A aba Segmentos saiu em 05/12/2026 (M-496); fica para os registros antigos.
    "/admin/segments": "Cadastros › Segmentos",
    "/marcas": "Cadastros › Marketing › Marcas x sites",
    "/emissao-servico": "Cadastros › Contabilidade",
    "/redes-sociais": "Cadastros › Marketing › Marcas x redes sociais",
    # M-857 (13/12/2026): a aba E-mails saiu; o endereço leva à Marcas x sites, onde a janela do e-mail faz o
    # que ela fazia. O nome de antes vai para TELAS_RENOMEADAS.
    "/email-padroes": "Cadastros › Marketing › Marcas x sites",
    "/legendas": "Cadastros › Legendas",
    # Cadastros › Envios Threema (tarefa 16): quem recebe cada aviso do Threema.
    # M-350 (03/12/2026): a aba virou "Threema" (só o nome; a rota fica). O nome da tela é
    # GRAVADO no evento: os registros antigos ficam com "Cadastros › Envios Threema" e o filtro
    # por tela do Histórico acha os dois (TELAS_RENOMEADAS, abaixo).
    "/envios-threema": "Cadastros › Threema",
    "/threema-envios": "Cadastros › Threema › Envios",
    "/nf-cadastros": "Faturador",
    "/nf-faturamento": "Faturador › Faturamento NF",
    "/ouvidoria": "Ouvidoria › Robôs",
    # M-825 (13/12/2026): o Jurídico (Processos e, para o administrador, o Gerente) caía em Robôs.
    "/ouvidoria/juridico": "Ouvidoria › Jurídico",
    # Usuários e Permissões saíram de Configurações em 08/12/2026: são Cadastros › Usuários e
    # Cadastros › Usuários › Grupos (as permissões por grupo). Os endereços de antes levam às
    # sub-abas novas; os registros antigos ficam com o nome de antes (TELAS_RENOMEADAS).
    "/usuarios-grupos": "Cadastros › Usuários › Grupos",
    "/usuarios": "Cadastros › Usuários",
    # (os dois de baixo valeram umas horas em 08/12/2026; ficam para os registros desse dia)
    "/cadastros/usuarios-grupos": "Cadastros › Usuários › Grupos",
    "/cadastros/usuarios": "Cadastros › Usuários",
    "/users": "Cadastros › Usuários",
    "/permissoes": "Cadastros › Usuários › Grupos",
    "/tarefas": "Cadastros › Usuários › Tarefas",
    # M-718 (10/12/2026): a aba Gerente das telas (Estoque, Pedidos…) é a página /gerente num
    # quadro; com a área, "<tela> › Gerente" (tela_da_pagina, abaixo).
    "/gerente": "Gerente",
    "/configuracoes": "Configurações",
    "/faturas": "Financeiro › Contas › Pagar",
    "/onboarding": "Primeiros passos",
}

# --- plano B: pelo endereço da API (Claude conectado, pedido sem Referer) ---
API: dict[str, str] = {
    "/api/celulares": "Celulares",
    # M-1118 (19/12/2026): /api/bancos é a Conta financeira (desde a M-1067); "Banco" fica para o
    # cadastro novo, abaixo. Os eventos antigos ficam com "Cadastros › Banco".
    "/api/bancos": "Cadastros › Financeiro › Conta financeira",
    "/api/pricing/store-info": "Cadastros › Contas",
    "/api/pricing": "Vendas",
    "/api/products": "Produtos",
    # Botões da tela Produtos (17/11/2026; a tela saiu na M-1037): os registros antigos.
    "/api/produtos": "Produtos",
    "/api/product-links": "Produtos",
    # M-158 (29/11/2026): vínculo manual por variação, chamado da aba Anúncios do Produtos 2.
    "/api/vinculos": "Estoque › Anúncios",
    # M-160 (29/11/2026): Atualizar por conta, chamado das abas do Produtos 2.
    "/api/anuncios": "Estoque › Anúncios",
    "/api/anuncio": "Produtos",
    "/api/sync": "Produtos",
    "/api/jobs": "Cadastros › Integrações › Sincronizações",
    "/api/listings": "Produtos › Anúncios",
    "/api/listing-requests": "Produtos › Anúncios",
    "/api/margens": "Conciliação › Margem",
    "/api/estoque": "Controle de Estoque",
    "/api/nf/": "Faturador",
    "/api/devolutions": "Devoluções",
    "/api/devolucoes-painel": "Devoluções",
    "/api/logistica": "Logística",
    "/api/conciliacao": "Conciliação",
    "/api/notas-fiscais": "Logística › Notas fiscais",
    "/api/chamados": "Chamados",
    "/api/informar": "Informar (Threema)",
    # M-727: /api/financeiro/contas/{pagar|receber} (antes /api/faturas e
    # /api/financeiro/contas-a-receber, que saíram).
    "/api/financeiro/contas": "Financeiro › Contas",
    "/api/financeiro/contas/pagar": "Financeiro › Contas › Pagar",
    "/api/financeiro/contas/receber": "Financeiro › Contas › Receber",
    "/api/financeiro/regras": "Financeiro › Regras",
    "/api/financeiro/valuation": "Valuation",
    "/api/financeiro/consorcio": "Financeiro › Contas › Consórcio",
    "/api/financeiro/suprimentos": "Compras › Certificações",
    "/api/financeiro/simulacao": "Simulação",
    "/api/financeiro/ncm": "Simulação",
    "/api/financeiro/dnp": "DNP",
    "/api/importacao": "Compras",
    "/api/integrations": "Cadastros › Integrações",
    "/api/automacoes": "Cadastros › Integrações › Automações",
    "/api/alerts": "Cadastros › Integrações › Alertas",
    "/api/companies": "Cadastros › Empresas",
    "/api/ip-celular": "Cadastros › Empresas",
    "/api/cadastros": "Cadastros",
    "/api/stores": "Cadastros › Empresas",
    "/api/segments": "Cadastros › Segmentos",
    "/api/marcas": "Cadastros › Marketing › Marcas x sites",
    # M-74 (26/11/2026): chamadas do cadastro do produto do Produtos 2 (a página do ERP, /erp, é
    # a mesma do Pedidos 2, então o nome vem do endereço da API).
    "/api/produto-regras": "Estoque › Cadastro do produto",
    # M-126 (28/11/2026): os quadros "Fotos medidas" e "Fotos salvado" do mesmo cadastro.
    "/api/produto-midias": "Estoque › Cadastro do produto",
    # M-230 (02/12/2026): Produtos 2 (hoje Estoque) › Incluir › Copiar produto.
    "/api/produtos-copiar": "Estoque › Copiar produto",
    # M-741 (10/12/2026): Estoque › Incluir › Novo produto (no lugar do Copiar, que saiu).
    "/api/produtos-incluir": "Estoque › Novo produto",
    # M-252 (02/12/2026): Estoque (antigo Produtos 2) › painel de estoque › Saída.
    "/api/estoque/saidas": "Estoque › Saída de estoque",
    "/api/nfse/compras": "Cadastros › Contabilidade › Compra",
    "/api/nfse": "Cadastros › Contabilidade",
    "/api/redes-sociais": "Cadastros › Marketing › Marcas x redes sociais",
    # M-720 (10/12/2026): prefixo próprio (o casamento é por trecho inteiro do caminho, então não
    # cai no "/api/redes-sociais" de cima).
    "/api/redes-sociais-cadastro": "Cadastros › Marketing › Redes sociais",
    # M-788 (11/12/2026): prefixos próprios (fora de "/api/marketing", que é "Marketing").
    "/api/marketing-insumos": "Cadastros › Marketing › Insumos",
    "/api/marketing-tipos": "Cadastros › Marketing › Tipos",
    # M-857: as caixas SAC/Admin e a assinatura agora são gravadas pela janela do e-mail da Marcas x sites.
    "/api/marca-emails": "Cadastros › Marketing › Marcas x sites",
    "/api/email-padroes": "Cadastros › Marketing › Marcas x sites",
    "/api/marketing/legendas": "Cadastros › Legendas",
    "/api/threema": "Cadastros › Threema",
    "/api/marketing": "Marketing",
    "/api/portal": "Marketing",
    "/api/nf-cadastro/faturamento": "Faturador › Faturamento NF",
    "/api/nf-cadastro": "Faturador",
    "/api/ouvidoria": "Ouvidoria › Robôs",
    "/api/users": "Cadastros › Usuários",
    "/api/acesso/grupos": "Cadastros › Usuários › Grupos",
    "/api/tarefas": "Cadastros › Usuários › Tarefas",
    "/api/imobilizado": "Cadastros › Imobilizado",
    "/api/produto-cadastros": "Cadastros › Estoque",
    "/api/centros-custo": "Cadastros › Conciliação › Centro de custo",
    "/api/plataformas": "Cadastros › Contas › Plataforma",
    # M-532 (06/12/2026): Cadastros › Origem fiscal (as 9 origens da SEFAZ).
    "/api/origens-fiscais": "Cadastros › Estoque › Origem fiscal",
    # M-172 (29/11/2026): o quadro de transições (Cadastros › Pedidos transições).
    "/api/pedido-transicoes": "Cadastros › Pedidos › Transições",
    # M-832 (13/12/2026): Cadastros › Pedidos › Serviços (prefixo próprio, fora de /api/pedidos-venda).
    "/api/pedido-servicos": "Cadastros › Pedidos › Serviços",
    # M-918 (15/12/2026): Cadastros › Venda › Equipe.
    "/api/equipes": "Cadastros › Venda › Equipe",
    "/api/comissao": "Vendas › Faturamento › Comissão",
    # M-173/M-179/M-180 (29/11/2026): o que o Pedidos 2 lê e faz no DaVinci pelo número do
    # pedido (situações, frete, alterações e o "Alterar" do produto).
    # 02/12/2026: o menu passou a chamar a tela de "Pedidos" (era "Pedidos 2").
    "/api/pedidos-venda": "Pedidos",
    "/api/garantias": "Atendimento › Garantia",
    "/api/claude-conector": "Cadastros › Usuários › Tarefas › Conector do Claude",
    "/api/claude-mcp": "Claude (conector)",
    # Porta de leitura dos gerentes do OpenBot (Eduardo, 14/12/2026): o cadastro das senhas, e o
    # endereço que os agentes leem (só GET: quase nada dele chega ao Histórico).
    "/api/gerentes-openbot": "Cadastros › Usuários › Tarefas › Gerentes do OpenBot",
    "/api/gerente-agente": "Gerentes do OpenBot (porta de leitura)",
    "/api/settings": "Configurações",
    # Zap (Onda 4, 27/10/2026): a tela ficava em Atendimento › Lojas e modo; desde a M-731
    # (10/12/2026), em Cadastros › Atendimento › Zap (o nome de antes em TELAS_RENOMEADAS).
    "/api/atendimento/zap": "Cadastros › Atendimento › Zap",
    "/api/atendimento": "Atendimento",
    "/api/mail": "Atendimento › E-mail",
    "/api/denuncia": "Ouvidoria › Denúncia",
    # M-726 (10/12/2026): Cadastros › Financeiro › Fornecedor e Cliente.
    "/api/financeiro/agentes/fornecedor": "Cadastros › Financeiro › Fornecedor",
    "/api/financeiro/agentes/cliente": "Cadastros › Financeiro › Cliente",
    # M-971 (16/12/2026): Cadastros › Financeiro › Cliente modelo e Fornecedor modelo.
    "/api/financeiro/agente-modelos/fornecedor": "Cadastros › Financeiro › Fornecedor modelo",
    "/api/financeiro/agente-modelos/cliente": "Cadastros › Financeiro › Cliente modelo",
    # M-1093 (Financeiro fase 2, 17/12/2026): Cadastros › Financeiro › Categoria.
    # M-1116: Cadastros › Financeiro › Contas › Categoria.
    "/api/financeiro/categorias": "Cadastros › Financeiro › Contas › Categoria",
    # M-1115 (19/12/2026): o Grupo e o Tipo da categoria, cadastros próprios (as telas: M-1116, as
    # subabas de Cadastros › Financeiro › Contas).
    "/api/financeiro/categoria-grupos": "Cadastros › Financeiro › Contas › Grupo",
    "/api/financeiro/categoria-tipos": "Cadastros › Financeiro › Contas › Tipo",
    # M-1099/M-1100 (18/12/2026): o Parceiro e o Parceiro modelo (as rotas de cima ficam, com os
    # nomes de antes, para os eventos antigos).
    "/api/financeiro/parceiros": "Cadastros › Financeiro › Parceiro",
    "/api/financeiro/parceiro-modelos": "Cadastros › Financeiro › Parceiro › Categoria",
    # M-1105 (18/12/2026): Cadastros › Financeiro › Regra de lançamento. M-1121: a rota saiu; fica
    # para os registros antigos.
    "/api/financeiro/juncoes": "Cadastros › Financeiro › Regra de lançamento",
    # M-1118 (19/12/2026): os cadastros Banco e Categoria da conta financeira.
    "/api/financeiro/contas-financeiras/bancos": (
        "Cadastros › Financeiro › Conta financeira › Banco"
    ),
    "/api/financeiro/contas-financeiras/categorias": (
        "Cadastros › Financeiro › Conta financeira › Categoria"
    ),
    "/api/historico": "Cadastros › Usuários › Histórico",
}


def _por_prefixo(tabela: dict[str, str], caminho: str) -> str | None:
    melhor = None
    for prefixo, nome in tabela.items():
        casa = caminho == prefixo or caminho.startswith(prefixo.rstrip("/") + "/")
        if casa and (melhor is None or len(prefixo) > len(melhor[0])):
            melhor = (prefixo, nome)
    return melhor[1] if melhor else None


# M-718: a tela de cada área do Gerente (models/pricing_tarefa.AREAS), para "Estoque › Gerente".
GERENTE_DAS_AREAS: dict[str, str] = {
    "vendas": "Vendas",
    "estoque": "Estoque",
    "marketing": "Marketing",
    "conciliacao": "Conciliação",
    "pedidos": "Pedidos",
    "contas": "Financeiro › Contas",
    "atendimento": "Atendimento",
    # M-801 (11/12/2026): o Gerente da Financeiro › Valuation e o da Compras.
    "valuation": "Valuation",
    "compras": "Compras",
    # M-825 (13/12/2026): o Gerente da Ouvidoria › Jurídico.
    "juridico": "Ouvidoria › Jurídico",
    # M-830 (13/12/2026): o Gerente da Pós-venda › Chamados.
    "chamados": "Chamados",
}


def tela_da_pagina(pagina: str | None) -> str | None:
    if not pagina:
        return None
    if pagina == "/":
        return "Dashboard"
    caminho, _, consulta = pagina.partition("?")
    if caminho == "/gerente":
        tela = GERENTE_DAS_AREAS.get(consulta.removeprefix("area="))
        return f"{tela} › Gerente" if tela else "Gerente"
    return _por_prefixo(PAGINAS, pagina)


def tela_da_api(caminho: str) -> str | None:
    return _por_prefixo(API, caminho)


# Tela que mudou de nome (nome gravado antes → nome de hoje). `historico_evento.tela` é gravado
# na hora do evento e nada é reescrito no banco: a leitura troca pelo nome de hoje (M-966) e o
# filtro por tela do Histórico procura pelos dois (historico/lista.py).
TELAS_RENOMEADAS: dict[str, str] = {
    "NF Faturador": "Faturador",
    "NF Faturador › Faturamento NF": "Faturador › Faturamento NF",
    # M-755 (11/12/2026): a aba E-mails saiu da primeira fileira e virou Cadastros › Atendimento ›
    # E-mails (a mesma tela).
    "Cadastros › E-mails": "Cadastros › Marketing › Marcas x sites",
    # M-857 (13/12/2026): a aba E-mails saiu do Cadastros › Atendimento (a janela do e-mail da Marcas x sites).
    "Cadastros › Atendimento › E-mails": "Cadastros › Marketing › Marcas x sites",
    # M-350 (03/12/2026): Cadastros › Envios Threema virou Cadastros › Threema.
    "Cadastros › Envios Threema": "Cadastros › Threema",
    # M-517 (05/12/2026): Importação virou Compras.
    "Importação": "Compras",
    # 08/12/2026: Usuários e Permissões saíram de Configurações e viraram sub-abas de Cadastros.
    "Configurações › Usuários": "Cadastros › Usuários",
    "Configurações › Permissões": "Cadastros › Usuários › Grupos",
    # M-527 (06/12/2026): Tabela de preços virou Vendas (a tela e as abas).
    "Tabela de preços": "Vendas",
    "Tabela de preços › Contas": "Vendas › Contas",
    "Tabela de preços › Produtos": "Vendas › Produtos",
    "Tabela de preços › Concorrência": "Vendas › Concorrência",
    "Tabela de preços › Faturamento": "Vendas › Faturamento",
    # M-654 (08/12/2026): sub-abas de Cadastros no padrão "tabela + o que é".
    "Cadastros › Categoria de venda": "Cadastros › Venda categoria",
    "Cadastros › Produtos categoria": "Cadastros › Estoque categoria",
    "Cadastros › Produtos condições": "Cadastros › Estoque condições",
    "Cadastros › Produtos cor": "Cadastros › Estoque cor",
    "Cadastros › Produtos composição": "Cadastros › Estoque composição",
    "Cadastros › Produtos modelo": "Cadastros › Estoque modelo",
    # M-692 (10/12/2026): as sub-abas de Cadastros em 6 grupos; a aba com o nome de dentro do grupo.
    # As da M-654 de cima chegam aqui pela cadeia (tela_de_hoje segue até o nome de hoje).
    "Cadastros › Contas celular": "Cadastros › Contas › Celular",
    "Cadastros › Contas e-mail": "Cadastros › Contas › E-mail",
    "Cadastros › Contas servidor": "Cadastros › Contas › Servidor",
    "Cadastros › Estoque categoria": "Cadastros › Estoque › Categoria",
    "Cadastros › Estoque composição": "Cadastros › Estoque › Composição",
    "Cadastros › Estoque condições": "Cadastros › Estoque › Condições",
    "Cadastros › Estoque cor": "Cadastros › Estoque › Cor",
    "Cadastros › Estoque modelo": "Cadastros › Estoque › Modelo",
    "Cadastros › Pedidos transições": "Cadastros › Pedidos › Transições",
    "Cadastros › Venda categoria": "Cadastros › Venda › Categoria",
    # M-731 (10/12/2026): os números do WhatsApp foram para Cadastros › Atendimento › Zap.
    "Atendimento › Números do WhatsApp": "Cadastros › Atendimento › Zap",
    # M-727 (10/12/2026): Contas a pagar e Contas a receber viraram abas de Financeiro › Contas.
    "Financeiro › Contas a pagar": "Financeiro › Contas › Pagar",
    "Financeiro › Contas a receber": "Financeiro › Contas › Receber",
    # M-719 (10/12/2026): Redes sociais virou Marketing › Marcas x redes sociais. Dois nomes de
    # antes: o de /redes-sociais e /api/redes-sociais (S maiúsculo, desde 15/09) e o da sub-aba
    # (M-148/M-692).
    # O cadastro novo da M-720 NÃO pode usar nenhum dos dois (o filtro misturaria as telas).
    "Cadastros › Redes Sociais": "Cadastros › Marketing › Marcas x redes sociais",
    "Cadastros › Redes sociais": "Cadastros › Marketing › Marcas x redes sociais",
    # M-857 (13/12/2026): Marcas virou Marketing › Marcas x sites.
    "Cadastros › Marcas": "Cadastros › Marketing › Marcas x sites",
    # M-966 (16/12/2026): o caminho inteiro, do menu até a subaba.
    "Cadastros › Cadastros": "Cadastros",
    "Cadastros › Centro de custo": "Cadastros › Conciliação › Centro de custo",
    "Cadastros › Origem fiscal": "Cadastros › Estoque › Origem fiscal",
    "Cadastros › Produtos": "Cadastros › Estoque",
    "Cadastros › Tag de envio": "Cadastros › Estoque › Tag de envio",
    "Cadastros › Usuários grupos": "Cadastros › Usuários › Grupos",
    "Certificações": "Compras › Certificações",
    "Consórcio": "Financeiro › Contas › Consórcio",
    "Contas › Gerente": "Financeiro › Contas › Gerente",
    "Faturamento": "Vendas › Faturamento",
    "Integrações": "Cadastros › Integrações",
    "Integrações › Alertas": "Cadastros › Integrações › Alertas",
    "Integrações › Automações": "Cadastros › Integrações › Automações",
    "Integrações › Histórico": "Cadastros › Usuários › Histórico",
    "Cadastros › Integrações › Histórico": "Cadastros › Usuários › Histórico",
    "Integrações › Sincronizações": "Cadastros › Integrações › Sincronizações",
    "Jurídico › Gerente": "Ouvidoria › Jurídico › Gerente",
    "Margem": "Conciliação › Margem",
    "Pós-venda › Garantias": "Atendimento › Garantia",
    "Tarefas": "Cadastros › Usuários › Tarefas",
    "Tarefas › Conector do Claude": "Cadastros › Usuários › Tarefas › Conector do Claude",
    "Tarefas › Gerentes do OpenBot": "Cadastros › Usuários › Tarefas › Gerentes do OpenBot",
    # M-1116 (19/12/2026): a aba Categoria do Financeiro virou a subaba Categoria de
    # Financeiro › Contas.
    "Cadastros › Financeiro › Categoria": "Cadastros › Financeiro › Contas › Categoria",
    # M-1117 (19/12/2026): o Parceiro modelo virou a subaba Categoria do Parceiro.
    "Cadastros › Financeiro › Parceiro modelo": "Cadastros › Financeiro › Parceiro › Categoria",
    # Nomes de telas que já tinham mudado antes, sem entrar aqui (estão nos registros antigos).
    "Admin › Celulares": "Celulares",
    "Admin › Faturas": "Financeiro › Contas › Pagar",
    "Admin › Usuários": "Cadastros › Usuários",
    "Administração · Permissões": "Cadastros › Usuários › Grupos",
    "Anúncios": "Produtos › Anúncios",
    "Cadastros › Emissão de Serviço": "Cadastros › Contabilidade › Emissão de Serviço",
    "Cadastros › Lojas": "Cadastros › Contas",
    "Produtos 2 › Cadastro do produto": "Estoque › Cadastro do produto",
    "Sistema › Histórico": "Cadastros › Usuários › Histórico",
    # A aba da Valuation, sem o nome do sistema de fora.
    "Valuation › Estoque Bling": "Valuation › Estoque",
}


def tela_de_hoje(tela: str) -> str:
    """O nome de hoje de uma tela gravada com o nome de antes. Segue a cadeia (M-692: "Cadastros ›
    Produtos cor" → "Cadastros › Estoque cor" → "Cadastros › Estoque › Cor")."""
    vistos = {tela}
    while tela in TELAS_RENOMEADAS and TELAS_RENOMEADAS[tela] not in vistos:
        tela = TELAS_RENOMEADAS[tela]
        vistos.add(tela)
    return tela


def telas_do_filtro(tela: str) -> list[str]:
    """Os nomes gravados que o filtro por `tela` acha: o de hoje e todos os de antes (escolher
    qualquer um deles acha as linhas antigas e as novas)."""
    hoje = tela_de_hoje(tela)
    return [hoje, *(antes for antes in TELAS_RENOMEADAS if antes != hoje and tela_de_hoje(antes) == hoje)]


# Frase que mudou (gravada antes → de hoje), M-966: a tela não cita o sistema de fora. Como nas
# telas, o banco fica como está e a troca é na leitura (lista, detalhe, filtro, busca e Excel).
FRASES_RENOMEADAS: dict[str, str] = {
    "mandou puxar o estoque do Bling": "mandou puxar o estoque (Sincronizações)",
    "mandou puxar os custos do Bling": "mandou puxar os custos (Vendas)",
    "corrigiu estoque no Bling": "corrigiu o estoque",
    "escreveu nas observações do pedido no Bling": "escreveu nas observações do pedido",
    "disparou o Atualizar da tela Produtos (produtos novos do Bling e anúncios)": (
        "disparou o Atualizar da tela Produtos (produtos novos e anúncios)"
    ),
}


def frase_de_hoje(frase: str | None) -> str | None:
    return FRASES_RENOMEADAS.get(frase, frase) if frase else frase


# --- ações que não mudam o banco mas importam -------------------------------
# (método, rota) → frase. Sem estas, o evento só fica se o banco mudou.
ACOES: dict[tuple[str, str], str] = {
    # Usar este IP no celular (16/11/2026): tudo no Redis, nada no banco — sem
    # isto não ficaria rastro de quem gerou, cortou ou soltou.
    ("POST", "/api/ip-celular/links"): "gerou link para usar o IP da empresa no celular",
    ("POST", "/api/ip-celular/links/{link_id}/cortar"): "cortou o IP da empresa no celular",
    ("POST", "/api/ip-celular/links/{link_id}/soltar"): "soltou o IP do celular preso a um link",
    # Admin › Celulares (09/12/2026): abrir, encerrar, falhas e o fim da sessão
    # (WebSocket) são gravados pela própria tela (app/celulares/historico.py),
    # com início e fim — por isso não entram aqui (sairiam duplicados).
    ("POST", "/api/pricing/push"): "enviou preço ao marketplace",
    ("POST", "/api/pricing/push-batch"): "enviou preços em lote ao marketplace",
    ("POST", "/api/pricing/push-report"): "mandou o resumo do envio de preços",
    ("POST", "/api/pricing/jobs/sync-bling-costs"): "mandou puxar os custos (Vendas)",
    ("POST", "/api/jobs/auto-link"): "disparou o vínculo automático de anúncios",
    (
        "POST",
        "/api/anuncios/atualizar-contas",
    ): "disparou o Atualizar por conta da tela Estoque (lê os anúncios e vincula pelo SKU)",
    (
        "POST",
        "/api/anuncios/atualizar-um",
    ): "pediu o Atualizar › Um anúncio (lê o anúncio nas lojas e vincula pelo código, se achar)",
    (
        "POST",
        "/api/anuncios/vincular-ao-abrir",
    ): "abriu a aba Anúncios (vínculo automático dos anúncios já lidos)",
    ("POST", "/api/jobs/auto-import-link"): "disparou a importação automática de vínculos",
    ("POST", "/api/jobs/sync-all"): "disparou a sincronização geral de estoque",
    ("POST", "/api/jobs/backfill-ml-stock"): "disparou o reparo de estoque do Mercado Livre",
    ("POST", "/api/jobs/refresh-bling-stock"): "mandou puxar o estoque (Sincronizações)",
    ("POST", "/api/sync/reset-lock"): "destravou a sincronização",
    ("POST", "/api/marketing/metricas/atualizar"): "pediu a atualização das métricas",
    ("POST", "/api/nf/upload"): "subiu XML de nota fiscal no Mercado Livre",
    ("POST", "/api/nf/upload-multiple"): "subiu XMLs de nota fiscal no Mercado Livre",
    ("POST", "/api/devolutions/stock-correction"): "corrigiu o estoque",
    ("POST", "/api/logistica/status/{status_id}/enviar-threema"): "enviou mensagem no Threema",
    # Envios do Threema sem rótulo até a tarefa 16 (C2): o botão da linha do
    # pedido, o Encaminhar ao jurídico e o teste do relatório da Denúncia. O
    # que saiu (para quem, se chegou) fica em Histórico › Envios Threema.
    (
        "POST",
        "/api/logistica/{logistica_id}/enviar-threema",
    ): "enviou a mensagem da regra no Threema (pelo pedido)",
    ("POST", "/api/chamados/{chamado_id}/juridico"): "encaminhou o chamado ao jurídico (Threema)",
    (
        "POST",
        "/api/denuncia/relatorios/{dia}/threema/teste",
    ): "mandou o teste do relatório da Denúncia no Threema",
    ("POST", "/api/logistica/mensagens-cliente/{evento}/teste"): "enviou e-mail de teste",
    ("POST", "/api/logistica/recarregar"): "mandou recarregar a Logística",
    (
        "POST",
        "/api/logistica/{logistica_id}/mensagem-bling",
    ): "escreveu nas observações do pedido",
    ("POST", "/api/notas-fiscais/export-job"): "exportou notas fiscais",
    ("POST", "/api/ouvidoria/robos/{chave}/rodar"): "mandou rodar um robô",
    ("POST", "/api/informar/{contexto}/enviar"): "enviou relatório no Threema",
    # Cadastros › Envios Threema (tarefa 16, C7). O teste não muda o banco (o
    # registro do envio fica fora do Histórico): sem esta linha não ficaria
    # rastro de quem mandou.
    ("PATCH", "/api/threema/envios/{chave}"): "alterou um envio do Threema",
    (
        "PUT",
        "/api/threema/envios/{chave}/regras/{status_id}",
    ): "mudou quem recebe a mensagem de uma regra (Threema)",
    (
        "DELETE",
        "/api/threema/envios/{chave}/regras/{status_id}",
    ): "voltou a regra para quem recebe o padrão (Threema)",
    ("POST", "/api/threema/envios/{chave}/teste"): "mandou o teste de um envio do Threema",
    ("POST", "/api/threema/grupos"): "criou um grupo do Threema",
    ("PATCH", "/api/threema/grupos/{grupo_id}"): "alterou um grupo do Threema",
    ("DELETE", "/api/threema/grupos/{grupo_id}"): "apagou um grupo do Threema",
    ("POST", "/api/threema/contatos"): "cadastrou um contato externo do Threema",
    ("PATCH", "/api/threema/contatos/{contato_id}"): "alterou um contato externo do Threema",
    ("DELETE", "/api/threema/contatos/{contato_id}"): "apagou um contato externo do Threema",
    (
        "POST",
        "/api/threema/emergencia",
    ): "ligou ou desligou a emergência do Threema (configuração antiga)",
    ("POST", "/api/email-padroes/{padrao_id}/enviar-teste"): "enviou e-mail de teste",
    ("POST", "/api/metrics/reset"): "zerou as métricas",
    # Conciliação › rateio de despesa (19/11/2026, tarefa 14). As tabelas do rateio
    # ficam fora do gatilho (o cabeçalho é a trilha): o evento vem daqui.
    ("POST", "/api/conciliacao/rateios"): "rateou uma despesa entre pedidos (Conciliação)",
    (
        "POST",
        "/api/conciliacao/rateios/{rateio_id}/desfazer",
    ): "desfez um rateio de despesa entre pedidos (Conciliação)",
    # Desde 25/09 baixar o certificado é POST com a senha dele no corpo.
    (
        "POST",
        "/api/companies/{company_id}/certificates/{cert_id}/download",
    ): "baixou o certificado digital",
    # NFS-e (desde 29/09 pela NFE.io): o que vai e volta da NFE.io.
    ("POST", "/api/nfse/emitir"): "emitiu nota fiscal de serviço (NFS-e)",
    ("POST", "/api/nfse/emissoes/{emissao_id}/reenviar"): "reenviou nota fiscal de serviço (NFS-e)",
    ("POST", "/api/nfse/emissoes/{emissao_id}/conferir"): "atualizou nota de serviço da NFE.io",
    ("POST", "/api/nfse/emissoes/{emissao_id}/cancelar"): "cancelou nota fiscal de serviço (NFS-e)",
    # Desde 30/09 o e-mail sai pelo DaVinci (os endereços ficam no corpo do evento).
    (
        "POST",
        "/api/nfse/emissoes/{emissao_id}/enviar-email",
    ): "enviou a nota de serviço por e-mail (manual)",
    ("POST", "/api/nfse/emissoes/lote/arquivos"): "baixou notas de serviço em lote (PDF/XML)",
    ("POST", "/api/nfse/emissoes/lote/imprimir"): "imprimiu notas de serviço em lote",
    # Compra (04/11/2026): a DANFE e o XML da NF de compra em lote (nada muda no banco).
    ("POST", "/api/nfse/compras/lote/arquivos"): "baixou NFs de compra em lote (PDF/XML)",
    ("POST", "/api/nfse/compras/lote/imprimir"): "imprimiu NFs de compra em lote",
    ("POST", "/api/nfse/prestadores/{company_id}/nfeio/ligar"): "ligou a empresa na NFE.io",
    ("POST", "/api/nfse/prestadores/{company_id}/nfeio/integrar"): "integrou a empresa na NFE.io",
    ("POST", "/api/nfse/prestadores/{company_id}/nfeio/atualizar"): "atualizou a empresa da NFE.io",
    ("POST", "/api/nfse/nfeio/sincronizar"): "sincronizou as empresas com a NFE.io",
    # Atendimento (01/10/2026): o botão AdsPower abre o perfil da loja no
    # computador de quem clicou — o DaVinci só fica sabendo pelo aviso da tela
    # (nada muda no banco). O corpo leva só conversa, resultado e código.
    ("POST", "/api/atendimento/adspower/aberto"): "abriu o perfil da conta no AdsPower",
    # Garantias (07/10/2026): as tabelas ficam fora do gatilho (nome/CPF/texto
    # do comprador), então o evento vem daqui — sem o corpo (SEM_CORPO). O
    # detalhe (quem e o quê) fica no log da própria garantia.
    ("POST", "/api/garantias"): "cadastrou uma garantia",
    ("PUT", "/api/garantias/{garantia_id}"): "corrigiu uma garantia",
    ("POST", "/api/garantias/{garantia_id}/recalcular"): "conferiu a entrega de uma garantia",
    ("POST", "/api/garantias/{garantia_id}/atendimentos"): "vinculou atendimento a uma garantia",
    # Garantia × SAC (06/11/2026): o caso do SAC fica fora do gatilho (CPF e
    # endereço do formulário); quem e o quê, no log da garantia.
    ("POST", "/api/garantias/sac/{sac_id}/confirmar"): "confirmou o atendimento do SAC (garantia)",
    ("POST", "/api/garantias/sac/{sac_id}/encerrar"): "encerrou o atendimento do SAC (garantia)",
    ("POST", "/api/garantias/sac/{sac_id}/reabrir"): "reabriu o atendimento do SAC (garantia)",
    ("POST", "/api/garantias/sac/{sac_id}/vincular"): "vinculou o SAC a uma garantia",
    # Zap — a tela "Números do WhatsApp" (Onda 4, 27/10/2026, docs/zap/desenho.md
    # §8.5). O app, a conta e o número têm o gatilho (o que mudou aparece; os
    # `*_enc` saem como arquivo); a frase diz o que a pessoa fez, inclusive
    # quando nada mudou no banco (pausar todos sem nenhum ligado, inscrever,
    # testar) e quando o que mudou está FORA do gatilho (a exclusão LGPD mexe só
    # em tabelas com dado do cliente — e não guarda o corpo: SEM_CORPO).
    ("POST", "/api/atendimento/zap/apps"): "cadastrou um app do WhatsApp (Meta)",
    (
        "POST",
        "/api/atendimento/zap/apps/{app_ref}/verify-token",
    ): "gerou outro código de verificação do webhook do WhatsApp",
    (
        "POST",
        "/api/atendimento/zap/apps/{app_ref}/segredo",
    ): "trocou a chave secreta do app do WhatsApp",
    ("POST", "/api/atendimento/zap/contas"): "cadastrou uma conta do WhatsApp (token da Meta)",
    (
        "POST",
        "/api/atendimento/zap/contas/{conta_ref}/token",
    ): "trocou o token da conta do WhatsApp",
    (
        "POST",
        "/api/atendimento/zap/contas/{conta_ref}/inscrever",
    ): "inscreveu o app do DaVinci na conta do WhatsApp (Meta)",
    (
        "POST",
        "/api/atendimento/zap/contas/{conta_ref}/conferir-inscricao",
    ): "conferiu os apps inscritos na conta do WhatsApp",
    ("POST", "/api/atendimento/zap/numeros"): "cadastrou um número do WhatsApp",
    (
        "POST",
        "/api/atendimento/zap/numeros/{numero_ref}/testar",
    ): "testou a conexão do número do WhatsApp",
    ("PATCH", "/api/atendimento/zap/numeros/{numero_ref}"): "alterou o número do WhatsApp",
    (
        "POST",
        "/api/atendimento/zap/numeros/{numero_ref}/pausar",
    ): "pausou o envio do número do WhatsApp",
    (
        "POST",
        "/api/atendimento/zap/numeros/pausar-todos",
    ): "pausou o envio de todos os números do WhatsApp",
    (
        "POST",
        "/api/atendimento/zap/numeros/{numero_ref}/registrar",
    ): "tentou registrar o número do WhatsApp na Meta",
    (
        "POST",
        "/api/atendimento/zap/eventos/{evento_id}/reprocessar",
    ): "reprocessou um evento do WhatsApp",
    (
        "POST",
        "/api/atendimento/zap/eventos/reprocessar",
    ): "reprocessou os eventos parados do WhatsApp",
    (
        "POST",
        "/api/atendimento/zap/contatos/{contato_ref}/apagar",
    ): "apagou os dados de um contato do Zap",
    (
        "POST",
        "/api/atendimento/zap/contatos/apagar-por-telefone",
    ): "apagou os dados de um contato do Zap (pelo telefone)",
    # M-180 (29/11/2026): o "Alterar" do produto no resumo do Pedidos 2. A tabela
    # `pedido_alteracoes` fica fora do gatilho (é a trilha): o evento vem daqui.
    (
        "POST",
        "/api/pedidos-venda/{numero}/trocar-produto",
    ): "trocou o produto do pedido (Pedidos)",
    # M-188/M-189 (30/11/2026): o "Incluir" e a lixeira do mesmo resumo.
    (
        "POST",
        "/api/pedidos-venda/{numero}/incluir-produto",
    ): "incluiu produto no pedido (Pedidos)",
    (
        "POST",
        "/api/pedidos-venda/{numero}/tirar-produto",
    ): "tirou produto do pedido (Pedidos)",
    # 30/11/2026: mudar a situação pelo resumo do pedido, também no Pedidos 2.
    (
        "POST",
        "/api/pedidos-venda/{numero}/situacao",
    ): "mudou a situação do pedido (Pedidos)",
    # M-834 (13/12/2026): o Salvar da janela "Devolução do pedido N" (a devolução por peça). As
    # peças vêm do gatilho, nas linhas da `devolutions`.
    (
        "POST",
        "/api/pedidos-venda/{numero}/devolucao",
    ): "salvou a devolução do pedido por peça (Pedidos)",
    # M-694 (10/12/2026): Técnico, Serviço ou Valor na subaba Manutenção do Pedidos. O antes e o
    # depois vêm do gatilho, na linha da `devolutions` (o mesmo lançamento da Devolução).
    (
        "PATCH",
        "/api/pedidos-venda/manutencao/{lancamento_id}",
    ): "mudou o técnico, o serviço ou o valor da manutenção (Pedidos)",
    # 16/12/2026: o botão "Manutenção" do quadro do Estoque (a peça sai do Estoque, sem pedido).
    (
        "POST",
        "/api/pedidos-venda/manutencao/do-estoque",
    ): "mandou uma peça do estoque para a manutenção (Estoque)",
    # M-695 (10/12/2026): a janela "Finalizar manutenção" (Novo ou Salvado). O antes e o depois
    # vêm do gatilho, na linha da `devolutions`; a entrada no estoque é a da Devolução.
    (
        "POST",
        "/api/pedidos-venda/manutencao/{lancamento_id}/finalizar",
    ): "finalizou a manutenção (Pedidos)",
    # M-865 (14/12/2026): o botão Financeiro da Manutenção. A conta e as peças vêm do gatilho, nas
    # linhas de `financeiro_contas` e da `devolutions`; a regra, na de `configuracoes_seguras`.
    (
        "POST",
        "/api/pedidos-venda/manutencao/financeiro",
    ): "lançou uma conta a pagar das manutenções (Pedidos › Manutenção)",
    # 15/12/2026: a baixa da conta a pagar (o botão Pago). O antes e o depois vêm do gatilho.
    (
        "POST",
        "/api/financeiro/contas/pagar/{id_}/pago",
    ): "marcou uma conta a pagar como paga (Financeiro › Contas)",
    (
        "DELETE",
        "/api/financeiro/contas/pagar/{id_}/pago",
    ): "desfez o Pago de uma conta a pagar (Financeiro › Contas)",
    ("PUT", "/api/financeiro/regras/{tabela}"): "mudou a regra do Financeiro de uma tabela",
    # M-867 (14/12/2026): o botão Financeiro da subaba Devolução. A conta e os pedidos dela vêm do
    # gatilho, nas linhas de `financeiro_contas` e de `devolucao_pedido_financeiro`.
    (
        "POST",
        "/api/pedidos-venda/devolucoes/financeiro",
    ): "lançou uma conta a pagar com pedidos da Devolução (Pedidos)",
    # M-748 a M-751 (11/12/2026): a subaba Pedidos › Reembolsos e a janela "Reembolsos do pedido".
    # O antes e o depois vêm do gatilho, nas linhas de `reembolsos` e de `financeiro_contas`.
    ("POST", "/api/pedidos-venda/reembolsos"): "incluiu um reembolso (Pedidos › Reembolsos)",
    (
        "POST",
        "/api/pedidos-venda/reembolsos/excluir-varios",
    ): "excluiu reembolsos (Pedidos › Reembolsos)",
    (
        "DELETE",
        "/api/pedidos-venda/reembolsos/{id_}",
    ): "estornou um reembolso do pedido (Pedidos)",
    (
        "POST",
        "/api/pedidos-venda/reembolsos/{id_}/conta",
    ): "gerou a conta de um reembolso (Pedidos › Reembolsos)",
    (
        "DELETE",
        "/api/pedidos-venda/reembolsos/{id_}/conta",
    ): "estornou a conta de um reembolso (Pedidos › Reembolsos)",
    # M-439 (04/12/2026): a tabela `bancos` fica fora do gatilho e o corpo não fica (SEM_CORPO),
    # por causa da agência e da conta.
    # 08/12/2026: Cadastros › Usuários grupos (as permissões por grupo).
    ("POST", "/api/acesso/grupos"): "criou um grupo de usuários",
    ("PATCH", "/api/acesso/grupos/{grupo_id}"): "alterou um grupo de usuários",
    ("POST", "/api/acesso/grupos/excluir-varios"): "excluiu grupos de usuários",
    ("PUT", "/api/users/{user_id}/grupos"): "trocou os grupos de um usuário",
    # M-976 (16/12/2026): a lixeira e o DELETE APAGAM a pessoa (antes desabilitavam).
    ("POST", "/api/users/excluir-varios"): "excluiu usuários",
    ("DELETE", "/api/users/{user_id}"): "excluiu um usuário",
    # M-918 (15/12/2026): Cadastros › Venda › Equipe.
    ("POST", "/api/equipes"): "cadastrou uma equipe de venda",
    ("PATCH", "/api/equipes/{equipe_id}"): "alterou uma equipe de venda",
    ("POST", "/api/equipes/excluir-varios"): "excluiu equipes de venda",
    # M-955 (15/12/2026): o botão Financeiro da Comissão. As contas e a foto vêm do gatilho.
    (
        "POST",
        "/api/comissao/financeiro/lancar",
    ): "lançou a comissão das equipes no Financeiro (Vendas › Faturamento › Comissão)",
    # M-1108/M-1109 (18/12/2026): o pagamento da DUIMP vai para Contas › Pagar (antes, o Bling).
    # As contas e o lote vêm do gatilho, nas linhas de `financeiro_contas` e de `import_lotes`.
    (
        "POST",
        "/api/importacao/lotes/{lote_id}/di-pagamento",
    ): "lançou o pagamento da DUIMP em Contas › Pagar (Compras)",
    # M-532 (06/12/2026): Cadastros › Origem fiscal.
    ("POST", "/api/origens-fiscais"): "cadastrou uma origem fiscal",
    ("PATCH", "/api/origens-fiscais/{codigo}"): "alterou uma origem fiscal",
    ("DELETE", "/api/origens-fiscais/{codigo}"): "excluiu uma origem fiscal",
    # M-1118 (19/12/2026): /api/bancos é a conta financeira; "banco" fica para o cadastro novo (os
    # eventos antigos ficam com a frase de antes).
    ("POST", "/api/bancos"): "cadastrou uma conta financeira",
    ("PATCH", "/api/bancos/{banco_id}"): "alterou uma conta financeira",
    ("DELETE", "/api/bancos/{banco_id}"): "excluiu uma conta financeira",
    # M-554 (07/12/2026): a lixeira de vários de uma vez. Como a tabela fica fora do gatilho, a rota
    # diz quais saíram ("Itaú de alfa · …"); o "só conferir" e o lote todo recusado não ficam.
    ("POST", "/api/bancos/excluir-varios"): "excluiu contas financeiras (várias de uma vez)",
}

# Só a frase (o evento fica se o banco mudou): GET que carimba e retorno de
# login de marketplace.
FRASES: dict[tuple[str, str], str] = {
    # M-741 (10/12/2026): o cadastro que o Novo produto grava do produto e dos kits dele.
    ("POST", "/api/produtos-incluir"): "Incluído pelo Novo produto",
    ("POST", "/api/auth/senha"): "trocou a própria senha",
    ("GET", "/api/estoque/pedidos/{pedido_bling}/etiqueta"): "imprimiu a etiqueta",
    ("GET", "/api/nfse/compras/{pedido_id}/planilha"): "baixou a planilha da compra",
    ("GET", "/api/integrations/ml/callback"): "conectou conta do Mercado Livre",
    ("GET", "/api/integrations/tiktok/callback"): "conectou conta do TikTok",
    ("GET", "/api/integrations/magalu/callback"): "conectou conta da Magalu",
    ("GET", "/api/integrations/shopee/callback/{state}"): "conectou conta da Shopee",
    ("GET", "/api/oauth/{provider}/callback"): "conectou conta de marketplace",
    ("POST", "/api/aprovar/{token}"): "aprovou o pedido pelo celular (Threema)",
    # 02/12/2026: o par do link de aprovar no aviso da Margem (o robô não reprova mais sozinho).
    ("POST", "/api/reprovar/{token}"): "reprovou o pedido pelo celular (Threema)",
    # Reembolso ao cliente pela conversa (Novos procedimentos 3/6, 17/11/2026). O corpo
    # não fica (SEM_CORPO: leva os dados do Pix); a linha nova, sim (o Pix vai cifrado).
    (
        "POST",
        "/api/atendimento/conversas/{conversa_id}/reembolsos",
    ): "lançou reembolso ao cliente pela conversa",
    ("POST", "/api/atendimento/reembolsos/{refund_id}/aprovar"): "aprovou reembolso ao cliente",
    # Porta de leitura dos gerentes do OpenBot (14/12/2026).
    ("POST", "/api/gerentes-openbot"): "cadastrou um gerente do OpenBot",
    ("PATCH", "/api/gerentes-openbot/{gerente_id}"): "trocou as áreas de um gerente do OpenBot",
    ("DELETE", "/api/gerentes-openbot/{gerente_id}"): "revogou a senha de um gerente do OpenBot",
    # M-1093 (17/12/2026): Cadastros › Financeiro › Categoria, a frase de cada ação. Só a frase: o
    # antes e o depois vêm do gatilho (migration 0699, linhas de `financeiro_categorias`) e o evento
    # fica só quando algo mudou (o "só conferir" da lixeira e o lote todo recusado não ficam).
    ("POST", "/api/financeiro/categorias"): "cadastrou uma categoria financeira",
    ("PATCH", "/api/financeiro/categorias/{categoria_id}"): "alterou uma categoria financeira",
    ("DELETE", "/api/financeiro/categorias/{categoria_id}"): "excluiu uma categoria financeira",
    (
        "POST",
        "/api/financeiro/categorias/excluir-varios",
    ): "excluiu categorias financeiras (várias de uma vez)",
    # M-1118 (19/12/2026): os cadastros Banco e Categoria da conta financeira. Só a frase: o antes e
    # o depois vêm do gatilho (migration 0712); o "só conferir" e o lote todo recusado não ficam.
    ("POST", "/api/financeiro/contas-financeiras/bancos"): "cadastrou um banco de conta financeira",
    (
        "PATCH",
        "/api/financeiro/contas-financeiras/bancos/{banco_id}",
    ): "alterou um banco de conta financeira",
    (
        "DELETE",
        "/api/financeiro/contas-financeiras/bancos/{banco_id}",
    ): "excluiu um banco de conta financeira",
    (
        "POST",
        "/api/financeiro/contas-financeiras/bancos/excluir-varios",
    ): "excluiu bancos de conta financeira (vários de uma vez)",
    (
        "POST",
        "/api/financeiro/contas-financeiras/categorias",
    ): "cadastrou uma categoria de conta financeira",
    (
        "PATCH",
        "/api/financeiro/contas-financeiras/categorias/{categoria_id}",
    ): "alterou uma categoria de conta financeira",
    (
        "DELETE",
        "/api/financeiro/contas-financeiras/categorias/{categoria_id}",
    ): "excluiu uma categoria de conta financeira",
    (
        "POST",
        "/api/financeiro/contas-financeiras/categorias/excluir-varios",
    ): "excluiu categorias de conta financeira (várias de uma vez)",
    # M-1115 (19/12/2026): o Grupo e o Tipo da categoria. Só a frase: o antes e o depois vêm do
    # gatilho (migration 0711, linhas de `financeiro_categoria_grupos` e `_tipos`).
    ("POST", "/api/financeiro/categoria-grupos"): "cadastrou um grupo de categoria financeira",
    (
        "PATCH",
        "/api/financeiro/categoria-grupos/{grupo_id}",
    ): "alterou um grupo de categoria financeira",
    (
        "DELETE",
        "/api/financeiro/categoria-grupos/{grupo_id}",
    ): "excluiu um grupo de categoria financeira",
    (
        "POST",
        "/api/financeiro/categoria-grupos/excluir-varios",
    ): "excluiu grupos de categoria financeira (vários de uma vez)",
    ("POST", "/api/financeiro/categoria-tipos"): "cadastrou um tipo de categoria financeira",
    (
        "PATCH",
        "/api/financeiro/categoria-tipos/{tipo_id}",
    ): "alterou um tipo de categoria financeira",
    (
        "DELETE",
        "/api/financeiro/categoria-tipos/{tipo_id}",
    ): "excluiu um tipo de categoria financeira",
    (
        "POST",
        "/api/financeiro/categoria-tipos/excluir-varios",
    ): "excluiu tipos de categoria financeira (vários de uma vez)",
    # M-1105 (18/12/2026): a Regra de lançamento. Só a frase: o antes e o depois vêm do gatilho
    # (migration 0703, linhas de `financeiro_juncoes`); o PATCH que não muda nada não fica. M-1121
    # (19/12/2026): a rota saiu; a frase fica para os registros antigos.
    (
        "PATCH",
        "/api/financeiro/juncoes/{chave}",
    ): "alterou uma regra de lançamento (Cadastros › Financeiro)",
}

# Ver uma senha ou baixar um certificado: não muda nada, mas precisa ficar.
REVELACOES: dict[tuple[str, str], str] = {
    ("GET", "/api/pricing/store-info/{store_info_id}/password"): "viu a senha da conta",
    ("GET", "/api/nf-cadastro/faturadores/{faturador_id}/senha"): "viu a senha do faturador de NF",
    ("GET", "/api/marcas/{marca_id}/senha"): "viu a senha da marca",
    ("GET", "/api/redes-sociais/marca/{marca_id}/sac-senha"): "viu a senha do SAC da marca",
    ("GET", "/api/redes-sociais/{rede_id}/senha"): "viu a senha da rede social",
    ("GET", "/api/companies/{company_id}/proxy/senha"): "viu a senha do proxy da empresa",
    # Usar este IP no celular: o QR de novo é o link de uso único (só quem gerou).
    ("GET", "/api/ip-celular/links/{link_id}/qr"): "viu de novo o QR do IP da empresa no celular",
    # Garantias (§6 "quem consultou"): abrir o detalhe mostra nome e CPF.
    ("GET", "/api/garantias/{garantia_id}"): "abriu uma garantia (dados do cliente)",
    # Garantia automática (28/10/2026): o histórico mostra as conversas do
    # cliente ligadas à garantia (lidas na hora do Atendimento).
    ("GET", "/api/garantias/{garantia_id}/historico"): "abriu o histórico de uma garantia",
    # O "ao informar o pedido" do cadastro sugere nome e — para quem tem
    # "Ver o CPF completo" — o CPF do pedido, antes de existir garantia (sem
    # log próprio onde gravar): fica aqui.
    ("GET", "/api/garantias/pedido"): "consultou pedido para cadastrar garantia (dados do cliente)",
    # Zap (Onda 4, 27/10/2026, §4.3): o código que o Eduardo cola na Meta e o
    # PIN do número — mostrados só sob clique, e cada vez fica aqui.
    (
        "GET",
        "/api/atendimento/zap/apps/{app_ref}/verify-token",
    ): "viu o código de verificação do webhook do WhatsApp",
    ("GET", "/api/atendimento/zap/numeros/{numero_ref}/pin"): "viu o PIN do número do WhatsApp",
}

# Pedidos de pessoa que na verdade rodam robô: o recarregar automático da
# Margem dispara o auto-hold, que muda situação de pedido — atribuir isso a
# quem só estava com a tela aberta seria mentir.
ROTAS_DE_ROBO: set[tuple[str, str]] = {
    ("POST", "/api/margens/marketplace/refresh"),
    # NFS-e (30/09/2026): a tela pergunta a cada ~4 s se a nota saiu (só GET na
    # NFE.io) e a prévia só monta — não mudam nada que a pessoa fez.
    ("POST", "/api/nfse/emissoes/atualizar"),
    ("POST", "/api/nfse/previa"),
    # Conciliação (19/11/2026): a prévia do rateio só calcula as partes, não grava nada.
    ("POST", "/api/conciliacao/rateios/previa"),
    # M-865 (14/12/2026): a prévia da janela Financeiro só faz a conta das peças marcadas.
    ("POST", "/api/pedidos-venda/manutencao/financeiro/previa"),
    # M-867 (14/12/2026): a janela Financeiro da Devolução só soma os pedidos, não grava nada.
    ("POST", "/api/pedidos-venda/devolucoes/financeiro/previa"),
    # M-814 (13/12/2026): a tela chama sozinha ao abrir a aba Anúncios (e quase sempre o servidor
    # recusa: chave desligada, sem permissão, recente ou ocupado) — não é ação da pessoa.
    ("POST", "/api/anuncios/vincular-ao-abrir"),
}

# GET que muda coisa e é de pessoa: marca a etiqueta como impressa, o
# retorno do login de marketplace (reconectar conta) e a planilha da compra
# (04/11/2026: carimba `planilha_baixada_em`). Casado no endereço cru, antes de
# o roteador escolher a rota.
GET_QUE_GRAVA = re.compile(
    r"^/api/(estoque/pedidos/[^/]+/etiqueta$|integrations/[a-z]+/callback(/|$)|oauth/[a-z]+/callback$"
    r"|nfse/compras/[^/]+/planilha$)"
)

# Corpo nunca guardado (senha, código de login, segredo no caminho; e a
# resposta ao comprador do Atendimento, que pode ter nome e endereço dele).
SEM_CORPO = re.compile(
    r"^/api/(auth/|pricing/mega/login|companies/unlock|financeiro/valuation/unlock|nfse/unlock"
    r"|claude-mcp/|webhooks/|aprovar/|atendimento/(conversas|rascunhos|mensagens)/"
    # 02/12/2026: o link de reprovar pelo celular é o par do de aprovar (token
    # no caminho) — mesma regra.
    r"|reprovar/"
    # Zap (19/10/2026, docs/zap/desenho.md §4.3): o corpo leva os parâmetros
    # do modelo, a busca do vínculo por CPF e o pedido de exclusão LGPD.
    r"|atendimento/zap/(conversas|contatos)/)"
    # Garantias (07/10/2026): o corpo leva nome, CPF e a solução do atendimento.
    r"|^/api/garantias(/|$)"
    r"|/callback|/certificates/[^/]+/download$"
    # Proxy da empresa (26/09/2026): o corpo leva usuário/senha, e colar a
    # linha "ip:porta:usuario:senha" no campo IP escaparia da máscara.
    r"|^/api/companies/[^/]+/proxy$"
    # Cadastros › Banco (M-439): o corpo leva a agência e a conta.
    r"|^/api/bancos(/|$)"
    # Incluir reembolso e gerar a conta dele (15/12/2026): o corpo leva o CPF e a
    # chave PIX ou a conta do banco do cliente que recebe.
    r"|^/api/pedidos-venda/reembolsos(/[^/]+/conta)?$"
    # Admin › Celulares (09/12/2026): o corpo leva o segundo código, a senha da
    # tela e a chave de acesso do celular.
    r"|^/api/celulares(/|$)"
    # Gerentes do OpenBot (14/12/2026): o corpo leva a digital da senha (e a própria senha, se
    # colarem a errada: as duas têm 64 letras). A linha da tabela já mostra o nome e as áreas.
    r"|^/api/gerentes-openbot(/|$)"
)

# Parâmetro de caminho que é segredo: vira *** no endereço guardado.
PARAMETROS_SECRETOS = {"token", "secret", "state"}

# Endereço que abre algo SEM LOGIN só com o código dele (aprovar pelo celular, dossiê do Jurídico, o
# Excel do Threema…). A pessoa abre o link e clica: o endereço inteiro fica gravado na página do
# evento. A leitura troca o código por *** (leitura.sem_codigo, M-966); o banco fica como está.
# Rota nova assim? tests/test_historico_sem_codigo.py avisa.
LINK_SEM_LOGIN = re.compile(
    r"(/api/(?:aprovar|reprovar|ipcel|claude-mcp|webhooks/17track|sites/midia/a"
    r"|chamados/juridico/dossie|marketing/creatives/video"
    r"|(?:integrations|redes-sociais)/shopee/callback)/"
    r"|/api/[^\s?\"'<>]+/excel/link\?(?:[^\s\"'<>]*&)?t=)[^/\s?&#\"'<>]+"
)


# --- o que mudou -------------------------------------------------------------
TABELAS: dict[str, str] = {
    # Admin › Celulares (09/12/2026, migration 0597).
    "celulares": "Celular",
    "pricing_overrides": "Preço da célula",
    "pricing_accounts": "Conta (Vendas)",
    "pricing_products": "Produto (Vendas)",
    "audit_dismissed_skus": "Pendência dispensada (Vendas)",
    "audit_uploads": "Planilha da auditoria de preços",
    "audit_runs": "Rodada da auditoria de preços",
    "pricing_product_variant": "Variação de produto (Vendas)",
    # M-2 (17/11/2026, migration 0499): a margem de erro da conferência.
    "pricing_conferencia_margem": "Margem de erro geral (Vendas)",
    "pricing_conferencia_margem_produto": "Margem de erro do produto (Vendas)",
    # M-12 (18/11/2026, migration 0503): o Ads da aba Contas.
    "pricing_ads_conta": "Ads da conta (Vendas)",
    "pricing_ads_produto": "Ads do produto (Vendas)",
    # M-218/M-221 (01/12/2026, migration 0542): as sub-abas Tarefas e Resumo.
    "pricing_tarefas": "Tarefa (Vendas)",
    "pricing_tarefas_resumo": "Resumo das tarefas (Vendas)",
    # M-501 (05/12/2026, migration 0573): os centros de custo de cada tarefa.
    "pricing_tarefa_centros": "Centro de custo da tarefa (Vendas)",
    "store_info": "Conta (Cadastros › Contas)",
    # M-357 (03/12/2026, migration 0557): a coluna Flex (o nome da linha é o da conta).
    "store_info_flex": "Flex da conta (Cadastros › Contas)",
    # M-1112 (18/12/2026, migration 0710): o botão Flex de Estoque › Anúncios (a linha é a tag).
    "flex_tag_desligada": "Flex da tag desligado (Estoque › Anúncios › Flex)",
    "stores": "Conta de marketplace",
    "companies": "Empresa",
    "company_certificates": "Certificado digital",
    "cadastros": "Cadastro",
    "segments": "Segmento",
    # M-76 (25/11/2026, migration 0514): Cadastros › Centro de custo.
    "centros_custo": "Centro de custo",
    # M-756 (11/12/2026, migration 0617): Cadastros › Contas › Plataforma.
    "plataformas": "Plataforma (Cadastros › Contas)",
    # M-532 (06/12/2026, migration 0581): Cadastros › Origem fiscal.
    "origens_fiscais": "Origem fiscal (Cadastros)",
    "marcas": "Marca",
    "redes_sociais": "Rede social",
    # M-720 (10/12/2026, migration 0610): Cadastros › Marketing › Redes sociais.
    "redes_sociais_cadastro": "Rede social (Cadastros)",
    # M-788 (11/12/2026, migration 0620): Cadastros › Marketing › Insumos e › Tipos.
    "marketing_insumos": "Insumo (Cadastros › Marketing)",
    "marketing_tipos": "Tipo (Cadastros › Marketing)",
    "marca_emails": "E-mail da marca (Tuta)",
    "users": "Usuário",
    # Cadastros › Usuários grupos (08/12/2026, migration 0592).
    "acesso_grupos": "Grupo de usuários",
    "acesso_grupo_membros": "Pessoa no grupo",
    # Cadastros › Envios Threema (tarefa 16, migration 0506).
    "threema_envio": "Envio do Threema",
    "threema_envio_destinatario": "Quem recebe (Threema)",
    "threema_contato": "Contato externo do Threema",
    "threema_grupo": "Grupo do Threema",
    "threema_grupo_membro": "Membro de grupo do Threema",
    "threema_cadastro_estado": "Emergência do Threema",
    "products": "Produto",
    "product_links": "Vínculo de anúncio",
    # M-158 (29/11/2026, migration 0530): a chave cujo vínculo foi desfeito à mão.
    "vinculo_desfeito": "Vínculo desfeito à mão",
    # M-172 (29/11/2026, migration 0532): Cadastros › Pedidos transições. O nome da linha vem
    # das duas situações (origem_situacao_id e destino_situacao_id, historico/leitura.ITEM_FKS).
    # O histórico de situação e as alterações do pedido ficam FORA do Histórico
    # (historico/sql.EXCLUIDAS).
    "pedido_transicoes": "Transição de situação (Cadastros › Pedidos › Transições)",
    # M-832 (13/12/2026, migration 0633): Cadastros › Pedidos › Serviços.
    "pedido_servicos": "Serviço (Cadastros › Pedidos › Serviços)",
    # M-918 (15/12/2026, migration 0658): Cadastros › Venda › Equipe.
    "equipes": "Equipe (Cadastros › Venda › Equipe)",
    # M-955 (15/12/2026, migration 0664): a comissão lançada de uma equipe no mês.
    "comissao_pagamentos": "Comissão (Vendas › Faturamento)",
    "listings": "Anúncio",
    "listing_requests": "Solicitação de anúncio",
    "bling_orders": "Pedido",
    "refunds": "Reembolso",
    "devolutions": "Devolução",
    "logistica": "Logística",
    "logistica_status": "Regra de status (Logística)",
    "chamados": "Chamado",
    "chamado_mensagem": "Mensagem do chamado",
    "tarefas": "Tarefa",
    "imobilizado": "Item do imobilizado",
    # M-29 (24/11/2026, migration 0508): Cadastros › Produtos.
    "produto_cadastro_tipos": "Tipo (Cadastros › Produtos)",
    # M-208 (01/12/2026, migration 0538): também a composição e o modelo.
    "produto_cadastros": (
        "Categoria, tag, cor, condição, composição ou modelo (Cadastros › Produtos)"
    ),
    # M-361 (03/12/2026): a Cidade de cada tag de envio (o item é a tag: leitura.ITEM_FKS).
    "produto_tag_cidades": "Cidade da tag de envio (Cadastros › Tag de envio)",
    # M-869 (14/12/2026): o Fornecedor de cada tag de envio (o item é a tag: leitura.ITEM_FKS).
    "produto_tag_fornecedores": "Fornecedor da tag de envio (Cadastros › Tag de envio)",
    # M-74 (26/11/2026, migration 0516): Margem mín, DUIMP padrão e Condição especial por
    # produto, no cadastro do Produtos 2. O nome do produto vem da coluna `sku` (= sku_base).
    # M-123 (28/11/2026): a Condição especial do produto passa a se chamar "Condição de venda" na
    # tela; o nome é montado na hora de mostrar, então os registros antigos também aparecem com o
    # nome novo (nada é reescrito). A "Condição Especial" do SEGMENTO (segment_special_dates,
    # Cadastros › Segmentos) era outra e saiu na M-499 (05/12/2026).
    "produto_regras": "Regras do produto (Estoque)",
    "produto_condicoes_especiais": "Condição de venda (Estoque)",
    # M-122 (28/11/2026, migration 0522): a Condição do produto (Avulso, Novo, Salvado…); cada
    # marca é uma linha nova e cada desmarca apaga a linha (o nome vem da FK para
    # produto_cadastros; o produto, da coluna `sku`).
    "produto_regra_condicoes": "Condição (Estoque)",
    # M-126 (28/11/2026, migration 0524): os quadros "Fotos medidas" e "Fotos salvado" do produto
    # (a pasta no MEGA, o link e a contagem; o produto vem da coluna `sku`).
    "produto_midias": "Fotos medidas / Fotos salvado (Estoque)",
    # M-142 (28/11/2026, migration 0525): o código desmarcado no menu Certificado do cadastro do
    # Produtos 2 (fica sem certificado); a escolha de um certificado grava na coluna SKU da
    # Certificações (financeiro_suprimento_skus), que também aparece com nome de gente.
    "produto_sem_certificado": "Sem certificado (Estoque)",
    # M-356 (03/12/2026, migration 0555): as regras de prioridade do produto, a geral (a ordem das
    # tags do 2º em diante) e as específicas por dia e horário. O 1º é a "Prioridade de estoque" de
    # produto_regras.
    "produto_prioridade_regras": "Regra de prioridade (Estoque)",
    # M-230 (02/12/2026, migration 0545): cada cópia do Produtos 2 (hoje Estoque) › Incluir ›
    # Copiar produto.
    "produto_copias": "Cópia de produto (Estoque)",
    # M-252 (02/12/2026, migration 0547): cada saída manual do painel de estoque do Estoque.
    "estoque_saidas": "Saída de estoque (Estoque)",
    "financeiro_suprimento_skus": "SKU da certificação (Compras › Certificações)",
    "garantias": "Garantia",
    "garantia_atendimentos": "Atendimento da garantia",
    "garantia_atendimento_anexos": "Anexo do atendimento da garantia",
    "garantia_log": "Log da garantia",
    "imobilizado_historico": "Histórico do imobilizado",
    # Faturas e Contas a receber: as tabelas de antes da M-727 (ficam de reserva; a carga copia).
    "faturas": "Fatura",
    "financeiro_contas_a_receber": "Conta a receber",
    # M-727: Financeiro › Contas (o tipo diz se é a pagar ou a receber).
    "financeiro_contas": "Conta (Financeiro › Contas)",
    # M-726: Cadastros › Financeiro. M-1099 (18/12/2026): Fornecedor e Cliente viraram o Parceiro.
    "financeiro_agentes": "Parceiro (Cadastros › Financeiro)",
    # M-971 (migration 0675): Cadastros › Financeiro › Cliente modelo e Fornecedor modelo. M-1100: o
    # Parceiro modelo. M-1117 (19/12/2026): a categoria de parceiro.
    "financeiro_agente_modelos": "Categoria de parceiro (Cadastros › Financeiro)",
    # M-1093 (migration 0699): Cadastros › Financeiro › Categoria.
    "financeiro_categorias": "Categoria financeira (Cadastros › Financeiro)",
    # M-1115 (migration 0711): o Grupo e o Tipo da categoria financeira.
    "financeiro_categoria_grupos": "Grupo da categoria financeira (Cadastros › Financeiro)",
    "financeiro_categoria_tipos": "Tipo da categoria financeira (Cadastros › Financeiro)",
    # M-1105 (migration 0703): Cadastros › Financeiro › Regra de lançamento.
    "financeiro_juncoes": "Regra de lançamento (Cadastros › Financeiro)",
    # M-1118 (migration 0712): os cadastros da conta financeira.
    "conta_financeira_categorias": "Categoria da conta financeira (Cadastros › Financeiro)",
    "conta_financeira_bancos": "Banco da conta financeira (Cadastros › Financeiro)",
    # M-746: Cadastros › Pedidos › Reembolso (os tipos de reembolso).
    "reembolso_tipos": "Tipo de reembolso (Cadastros › Pedidos)",
    # M-748: os reembolsos da tabela nova (Pedidos › Reembolsos) e a marca da virada.
    "reembolsos": "Reembolso (Pedidos › Reembolsos)",
    "reembolso_virada": "Virada dos reembolsos (migração da tela antiga)",
    # M-867 (14/12/2026, migration 0650): o pedido da Devolução pago por uma conta a pagar.
    "devolucao_pedido_financeiro": "Pedido da Devolução no Financeiro",
    "integrations": "Integração",
    "claude_conectores": "Conector do Claude",
    # Porta de leitura dos gerentes do OpenBot (14/12/2026, migration 0654).
    "gerente_agentes": "Gerente do OpenBot",
    "nf_faturador": "Faturador de NF",
    "margem_saldo_manual": "Saldo manual (Margem)",
    "historico_acesso": "Acesso ao Histórico",
    # Importação (02/11/2026): a chave antiga "importacao_lotes" não era a tabela.
    # M-517 (05/12/2026): a tela virou "Compras" (só os nomes; as tabelas ficam).
    "import_lotes": "Lote de compras",
    "import_lote_items": "Item do lote de compras",
    # M-739 (10/12/2026): Fechar lote — quanto de cada produto foi para cada armazém.
    "import_lote_divisoes": "Divisão do lote por armazém (Compras)",
    "import_products": "Produto de Compras",
    "import_kit_bases": "Base de kit (Compras)",
    "import_kit_variations": "Variação de kit (Compras)",
    "import_kit_marks": "Marca de kit (Compras)",
    "import_config": "Prazos de Compras",
    "import_cotacao_params": "Parâmetros da cotação (Compras)",
    # M-987/M-988/M-989 (16/12/2026): o Simulador e a Cotação em lista, com as fotos.
    "compras_simulador": "Simulador de importação (Compras)",
    "cotacao_itens": "Produto da cotação (Compras)",
    "cotacao_arquivos": "Foto da cotação (Compras)",
    "import_resumo": "Resumo de Compras",
    "company_fiscal": "Dados fiscais da empresa (NFS-e)",
    "nfse_tomador": "Tomador de NFS-e",
    "nfse_modelo": "Modelo de NFS-e mensal",
    "nfse_emissao": "Nota fiscal de serviço (NFS-e)",
    "nfse_evento": "Cancelamento de NFS-e",
    # Zap (Onda 4): só as três com o gatilho (contato, evento e mídia ficam fora).
    "atendimento_zap_apps": "App do WhatsApp (Meta)",
    "atendimento_zap_contas": "Conta do WhatsApp (WABA)",
    "atendimento_zap_numeros": "Número do WhatsApp",
}

CAMPOS: dict[str, str] = {
    "price_override": "Preço manual",
    "duimp_padrao": "DUIMP padrão",
    "cell_status": "Situação da célula",
    "cell_color": "Cor da célula",
    "commission": "Comissão",
    "kit_number": "Nº de kits",
    "listing_type": "Tipo de anúncio",
    "observation": "Observação",
    "observacao": "Observação",
    "obs": "Observação",
    "name": "Nome",
    "nome": "Nome",
    "sku": "SKU",
    "apelido": "Apelido",
    "razao_social": "Razão social",
    "cnpj": "CNPJ",
    "inscricao_estadual": "Inscrição estadual",
    # M-747: os dados de pagamento do Fornecedor.
    "forma_pagamento": "Forma de pagamento",
    "chave_pix": "Chave PIX",
    "banco": "Banco",
    "agencia": "Agência",
    "conta": "Conta",
    "ip": "IP",
    "situacao": "Situação",
    "status": "Status",
    "email": "E-mail",
    "phone": "Telefone",
    "telefone": "Telefone",
    "permissions": "Permissões",
    # 09/12/2026 (migration 0593): as colunas das tabelas por grupo e o resultado na pessoa.
    "colunas": "Colunas das tabelas",
    "colunas_grupo": "Colunas das tabelas (pelos grupos)",
    "role": "Papel",
    "is_active": "Ativo",
    "ativo": "Ativo",
    "prioridade_estoque": "Prioridade de estoque",
    # M-356 (03/12/2026, migration 0555): colunas só de produto_prioridade_regras.
    "dias": "Dias da semana",
    "hora_inicio": "Das",
    "hora_fim": "Às",
    "tags": "Tags de envio, em ordem",
    "valorbase": "Saldo final",
    "taxacomissao": "Taxa de comissão",
    "custofrete": "Custo do frete",
    "reembolso": "Reembolso",
    "prejuizo": "Prejuízo",
    "pedido_bling": "Pedido (Bling)",
    "pedido_marketplace": "Pedido (marketplace)",
    "tarefa": "Tarefa",
    "description": "Descrição",
    "descricao": "Descrição",
    "model": "Modelo",
    # Também o EAN digitado no cadastro do Produtos 2 (M-186, 30/11/2026, migration 0533:
    # produto_regras.ean); o da Tabela de Preços (pricing_products.ean) tem o mesmo nome.
    "ean": "EAN",
    "segment_id": "Segmento",
    "discount": "Desconto",
    # Aba Contas da Tabela de Preços (M-11, 18/11/2026, migration 0502).
    "desconto_ate": "Desconto até",
    "cupom_ate": "Cupom até",
    "afiliado_pct": "Afiliado (%)",
    "oferta_limite_pct": "Oferta limite (%)",
    # M-53/M-55/M-56 (25/11/2026, migration 0511).
    "desconto_pct": "Desconto (%)",
    "custo_total_pct": "Custo total (%)",
    "par_id": "Par Clássico + Premium (ML)",
    # M-85 (26/11/2026, migration 0519): em % como o Custo total (25 = 25%).
    "margem_minima_pct": "Margem mínima (%)",
    # M-947 (15/12/2026, migration 0662): a Comissão da equipe de venda (equipes), em %.
    "comissao_pct": "Comissão (%)",
    # M-322 (03/12/2026, migration 0552): a caixinha da Categoria de venda (segments).
    "obedece_margem_minima": "Obedece a margem mínima",
    # M-586 (07/12/2026, migration 0587): a caixinha Salvado da aba Contas (pricing_accounts).
    "exige_anuncio_salvado": "Salvado (exige anúncio)",
    # M-361 (03/12/2026): a tag dona da Cidade (produto_tag_cidades).
    "produto_cadastro_id": "Tag de envio",
    # M-869 (14/12/2026): o Fornecedor da tag (produto_tag_fornecedores; a FK mostra o nome).
    "fornecedor_id": "Fornecedor",
    # M-74 (26/11/2026, migration 0516): regras do produto no Produtos 2.
    "margem_min": "Margem mín (%)",
    # M-73 (26/11/2026, migration 0518): o Centro de custo escolhido no cadastro do Produtos 2 (a
    # FK para centros_custo faz o Histórico mostrar o nome do centro, não o id).
    "centro_custo_id": "Centro de custo",
    # M-107 (27/11/2026, migration 0521): a Cor do produto no cadastro do Produtos 2 (a FK para
    # produto_cadastros faz o Histórico mostrar o nome da cor, não o id).
    "cor_id": "Cor",
    # M-122 (28/11/2026, migration 0522): a Condição do produto (Avulso, Novo, Salvado…), pela FK
    # para produto_cadastros (mostra o nome, não o id).
    "condicao_id": "Condição",
    # M-124 (28/11/2026, migration 0523): as medidas do ANÚNCIO do cadastro do Produtos 2 (a Real é
    # a do ERP/Bling, que não passa por aqui).
    "comprimento_anuncio_cm": "Comprimento anúncio (cm)",
    "largura_anuncio_cm": "Largura anúncio (cm)",
    "altura_anuncio_cm": "Altura anúncio (cm)",
    "peso_anuncio_kg": "Peso anúncio (kg)",
    # M-142 (28/11/2026, migration 0525): o Modelo digitado no cadastro do Produtos 2 (e o da
    # Certificações, que tem o mesmo nome); a certificação de um SKU (a FK mostra o nome).
    "modelo": "Modelo",
    "suprimento_id": "Certificação",
    # M-143 (28/11/2026, migration 0526): a Categoria de venda guardada no produto sem linha (a FK
    # para segments mostra o nome da categoria).
    "categoria_venda_id": "Categoria de venda",
    # M-208 (01/12/2026, migration 0538): a estrutura da Composição (Cadastros › Produtos
    # composição: "+a001").
    "estrutura": "Estrutura",
    # M-210 (01/12/2026, migration 0539): a Composição escolhida e o Produto modelo do produto no
    # cadastro do Produtos 2 (a FK para produto_cadastros mostra o nome, não o id).
    "composicao_id": "Composição",
    "produto_modelo_id": "Produto modelo",
    # M-250 (02/12/2026, migration 0546): o Produto modelo fabricante digitado no cadastro do
    # Produtos 2 (texto livre; não é o Produto modelo acima).
    "produto_modelo_fabricante": "Produto modelo fabricante",
    # M-452 (04/12/2026, migration 0565): o link do vídeo de medidas no cadastro do Estoque.
    "videos_medidas_url": "Vídeos medidas",
    # M-463 (04/12/2026, migration 0567): a Tag de envio do produto sem tag no código.
    "tag_envio_id": "Tag de envio",
    # M-273 (02/12/2026, migration 0550): o NCM do produto no cadastro do Estoque
    # (produto_regras.ncm, só os 8 algarismos); o da Importação (import_products.ncm) tem o mesmo
    # nome.
    "ncm": "NCM",
    # M-153 (28/11/2026, migration 0528): a caixinha "Tabela de Preços" do Centro de custo
    # (M-527, 06/12/2026: a caixinha se chama "Vendas", como a tela).
    "tabela_precos": "Vendas",
    # M-158 (29/11/2026, migration 0530): vínculo manual (product_links / vinculo_desfeito).
    "origem": "Origem",
    "origem_por": "Origem definida por",
    "origem_em": "Origem definida em",
    "auto_anterior_product_id": "Produto do automático de antes",
    "ultimo_product_id": "Produto do vínculo desfeito",
    "desfeito_por": "Desfeito por",
    "desfeito_em": "Desfeito em",
    # M-159 (29/11/2026, migration 0531): estoque virtual por vínculo (product_links).
    "estoque_virtual_ligado": "Estoque virtual ligado",
    "estoque_virtual": "Estoque virtual",
    "estoque_virtual_por": "Estoque virtual mudado por",
    "estoque_virtual_em": "Estoque virtual mudado em",
    # M-152 (28/11/2026, migration 0527): as classes do INPI da marca (1 a 45, até 6).
    "classes_inpi": "Classes do INPI",
    # M-126 (28/11/2026, migration 0524): colunas só de produto_midias.
    "quadro": "Quadro (medidas ou salvado)",
    "pasta_mega": "Pasta no MEGA",
    "link_mega": "Link da pasta (MEGA)",
    # M-123 (28/11/2026): colunas só de produto_condicoes_especiais (a do produto, "Condição de
    # venda" na tela); o segmento usa outras (date_start/date_end/min_margin).
    "pedido_de": "Condição de venda: de (data do pedido)",
    "pedido_ate": "Condição de venda: até (data do pedido)",
    "piso": "Condição de venda: margem mínima (%)",
    # Ads da aba Contas (M-12, 18/11/2026, migration 0503).
    "ads_geral_ligada": "Ads geral ligado",
    "ads_por_produto_ligada": "Ads por produto ligado",
    "pode_gastar_pct": "Ads: pode gastar (%)",
    "gasto_dia": "Ads: gasto por dia",
    "platform": "Plataforma",
    "server": "Servidor",
    "password_enc": "Senha",
    "senha_enc": "Senha",
    "password": "Senha",
    "credentials": "Credenciais",
    "responsavel_nome": "Responsável",
    "responsavel_id": "Responsável",
    "numero": "Número",
    "valor": "Valor",
    "baixa_data": "Data da baixa",
    "baixa_motivo": "Motivo da baixa",
    "pode_gerenciar": "Pode liberar outras pessoas",
    "user_id": "Pessoa",
    "pricing_product_id": "Produto",
    "pricing_account_id": "Conta",
    # M-357 (03/12/2026, migration 0557): a coluna Flex de Cadastros › Contas (a FK para
    # produto_cadastros mostra a tag, não o id).
    "store_info_id": "Conta",
    "flex_tag_id": "Flex (tag de envio)",
    # M-438 (04/12/2026, migration 0562): o banco da conta e da cota (a FK mostra o nome, não o id).
    "banco_id": "Banco",
    # M-370: o que o robô do Flex usa na conta.
    "tag_em_uso": "Flex: tag em uso",
    "cidade_em_uso": "Flex: cidade em uso",
    "em_uso_desde": "Flex: em uso desde",
    # NFS-e de percentual (29/09): "Base padrao"/"Base calculo" sem acento ficava feio.
    "tipo_valor": "Tipo de valor (fixo ou %)",
    "base_padrao": "Base sugerida",
    "base_calculo": "Base de cálculo",
    # Porcentagem da empresa (Cadastros › Empresas, 29/09): % padrão da NFS-e.
    "percentual_servico": "Porcentagem (nota de serviço)",
    # Importação (02/11/2026): as colunas do Bling viraram Produto, Custo e Estoque.
    "modelo_bling": "Produto",
    "custo_bling": "Custo",
    "estoque_bling": "Estoque",
    "tempo_reposicao": "Tempo de reposição (dias)",
    "tempo_estoque": "Tempo de estoque (dias)",
    # Margem de erro da conferência (M-2, 17/11/2026).
    "margem_pct": "Margem de erro (%)",
    "geral_ligada": "Margem geral ligada",
    "por_produto_ligada": "Margem por produto ligada",
    "department": "Departamento",
    "atualizado_por": "Atualizado por",
    # Catálogo ML (06/10/2026).
    "preco_catalogo": "Catálogo (custo)",
    "canal": "Canal (kit/catálogo)",
    "conta_base_id": "Conta de kit (base do catálogo)",
    # Zap — a tela "Números do WhatsApp" (Onda 4, 27/10/2026).
    "envio_ligado": "Envio ligado",
    "etapa": "Etapa",
    "caso_migracao": "Caso da migração",
    "teto_dia": "Teto do dia",
    "destinos_teste": "Celulares de teste",
    "nome_na_barra": "Nome na barra",
    "segredo_enc": "Chave secreta",
    "verify_token_enc": "Código de verificação",
    "token_enc": "Token",
    "pin_enc": "PIN",
    "inscrito_em": "Inscrito em",
    "registro_tentativas": "Tentativas de registro",
    # M-172 (29/11/2026, migration 0532): Cadastros › Pedidos transições, com os nomes da tela.
    "origem_situacao_id": "Situação de origem",
    "destino_situacao_id": "Situação de destino",
    "estornar_contas": "Estornar contas",
    "estornar_estoque": "Estornar estoque",
    "lancar_estoque": "Lançar estoque",
    # M-543 (06/12/2026, migration 0585): as três caixinhas novas do quadro.
    "lancar_contas": "Lançar contas",
    "retornar_reserva": "Retornar reserva",
    "lancar_reserva": "Lançar reserva",
    # M-504 (05/12/2026, migration 0574): o Informativo da tarefa da Tabela de Preços (a FK para
    # users mostra o nome, não o id).
    "informativo_tipo": "Informativo",
    "informativo_usuario_id": "Usuário do informativo",
    # Admin › Celulares (09/12/2026, migration 0597).
    "titular": "Titular",
    "chave_publica": "Chave do celular",
    "senha_vnc_enc": "Senha da tela",
    "ultimo_sinal_em": "Último sinal",
    "alerta_liberado_em": "Aviso de chave conferido em",
}
# M-93: as 10 posições de margem/frete da conta (services/pricing/posicoes).
for _i in POSICOES:
    CAMPOS[f"margin{_i}"] = f"Margem {_i}"
    CAMPOS[f"shipping{_i}"] = f"Frete {_i}"
for _i in range(1, 9):
    CAMPOS[f"cost_kit{_i}"] = f"Custo kit {_i}"


def nome_tabela(t: str) -> str:
    return TABELAS.get(t) or t.replace("_", " ").capitalize()


# M-518/M-525 (06/12/2026, migration 0580): nomes que só valem numa tabela (há "vendas" número em
# outras, como denuncia.vendas e conferencia_shopee.vendas; a Garantia da linha da Tabela de Preços
# continua com o nome de sempre).
CAMPOS_TABELA: dict[tuple[str, str], str] = {
    # M-1112 (migration 0710): o botão Flex de Estoque › Anúncios.
    ("flex_tag_desligada", "tag_id"): "Tag",
    ("flex_tag_desligada", "desligada_em"): "Desligada em",
    ("flex_tag_desligada", "desligada_por"): "Desligada por",
    ("produto_regras", "compras"): "Compras (interruptor)",
    # M-674 (09/12/2026, migration 0597): a caixinha "Compras" de Cadastros › Centro de custo.
    ("centros_custo", "compras"): "Compras",
    ("produto_regras", "vendas"): "Vendas (interruptor)",
    ("produto_regras", "garantia_meses"): "Garantia (meses)",
    # M-532 (06/12/2026, migration 0581): o Código de Cadastros › Origem fiscal.
    ("produto_regras", "origem_fiscal"): "Origem fiscal",
    # M-549 (06/12/2026, migration 0586): a marca de que o sistema desligou o Vendas (queima de
    # estoque). Some do Histórico de uma pessoa quando ela mexe no Vendas (o gatilho a apaga).
    ("produto_regras", "vendas_desligado_pelo_sistema_em"): "Vendas desligado pelo sistema",
    # M-788 (11/12/2026): as colunas da tela Cadastros › Marketing › Insumos.
    ("marketing_insumos", "tipo_id"): "Tipo",
    ("marketing_insumos", "obs"): "Obs",
    # M-971 (16/12/2026, migration 0675): o Cliente modelo / Fornecedor modelo do cadastro (a FK
    # mostra o nome do modelo).
    # M-1117 (19/12/2026): o campo se chama Categoria (a categoria de parceiro).
    ("financeiro_agentes", "modelo_id"): "Categoria",
    # M-1099 (18/12/2026, migration 0700): a Empresa do grupo e o Ativo do Parceiro.
    ("financeiro_agentes", "company_id"): "Empresa do grupo",
    ("financeiro_agentes", "ativo"): "Ativo",
    # M-1100 (18/12/2026, migration 0701): a Categoria sugerida do Parceiro modelo (a FK mostra o
    # nome).
    # M-1117: "Categoria de contas sugerida" (não confunde com a categoria de parceiro).
    ("financeiro_agente_modelos", "categoria_id"): "Categoria de contas sugerida",
    # M-1093 (17/12/2026, migration 0699): o Grupo da categoria financeira (a FK mostra o nome).
    ("financeiro_categorias", "parent_id"): "Grupo",
    # M-1115 (19/12/2026, migration 0711): o Grupo e o Tipo viraram cadastros (as FKs mostram o
    # nome); o `parent_id` e o `tipo` de antes ficam guardados, sem uso. O "Aparece em" e o efeito
    # no lucro do Tipo.
    ("financeiro_categorias", "grupo_id"): "Grupo",
    ("financeiro_categorias", "tipo_id"): "Tipo",
    ("financeiro_categoria_tipos", "aparece_em"): "Aparece em",
    ("financeiro_categoria_tipos", "efeito"): "Efeito no lucro",
    # M-1101 (18/12/2026, migration 0702): os campos novos da conta a pagar/receber (as FKs mostram
    # o nome da empresa, da categoria e da conta financeira).
    ("financeiro_contas", "company_id"): "Empresa",
    ("financeiro_contas", "categoria_id"): "Categoria",
    ("financeiro_contas", "numero_documento"): "Nº do documento",
    ("financeiro_contas", "competencia"): "Mês de referência",
    ("financeiro_contas", "banco_id"): "Conta financeira prevista",
    ("financeiro_contas", "origem_id"): "Id da origem",
    # M-1105 (18/12/2026, migration 0703): a Regra de lançamento (as FKs mostram o nome da empresa,
    # da categoria, do centro e do parceiro) e a empresa da Equipe, da Tag de envio e do lote.
    ("financeiro_juncoes", "nome"): "Junção",
    ("financeiro_juncoes", "regra"): "Regra do valor",
    ("financeiro_juncoes", "empresa_origem"): "De onde vem a empresa",
    ("financeiro_juncoes", "empresa_padrao_id"): "Empresa",
    ("financeiro_juncoes", "categoria_id"): "Categoria",
    ("financeiro_juncoes", "categoria_receber_id"): "Categoria (receber)",
    ("financeiro_juncoes", "parceiro_id"): "Parceiro",
    ("financeiro_juncoes", "atualizado_por"): "Atualizado por",
    # M-1118 (19/12/2026, migration 0712): os cadastros da conta financeira (a FK mostra o nome).
    ("conta_financeira_categorias", "funciona_como"): "O que a conta pede",
    ("conta_financeira_bancos", "categoria_id"): "Categoria",
    ("equipes", "company_id"): "Empresa pagadora",
    ("produto_tag_fornecedores", "company_id"): "Empresa pagadora",
    ("import_lotes", "company_id"): "Empresa compradora",
    # M-832 (13/12/2026): a coluna da tela Cadastros › Pedidos › Serviços.
    ("pedido_servicos", "valor_maximo"): "Valor máximo",
    # M-833 (13/12/2026, migration 0634): a Situação de Pedidos › Reembolsos (no lugar do Tipo).
    ("reembolsos", "situacao_id"): "Situação",
    # M-867 (14/12/2026, migration 0650).
    ("devolucao_pedido_financeiro", "pedido_bling"): "Pedido",
    ("devolucao_pedido_financeiro", "bling_id"): "Código do pedido",
    ("devolucao_pedido_financeiro", "financeiro_conta_id"): "Conta a pagar",
    ("devolucao_pedido_financeiro", "lancado_em"): "Lançado em",
    ("devolucao_pedido_financeiro", "lancado_por"): "Lançado por",
    ("devolucao_pedido_financeiro", "pecas"): "Peças",
    ("devolucao_pedido_financeiro", "finalizado_sem_conta_em"): "Finalizado sem conta em",
    ("devolucao_pedido_financeiro", "finalizado_motivo"): "Motivo do finalizado",
    # Porta de leitura dos gerentes do OpenBot (14/12/2026, migration 0654).
    ("gerente_agentes", "areas"): "Áreas",
    ("gerente_agentes", "token_hash"): "Digital da senha",
    ("gerente_agentes", "created_by"): "Cadastrado por",
    ("gerente_agentes", "revoked_at"): "Revogado em",
}


def nome_campo(c: str, tabela: str | None = None) -> str:
    return CAMPOS_TABELA.get((tabela or "", c)) or CAMPOS.get(c) or c.replace("_", " ").capitalize()


VERBOS = {"I": "criou", "U": "alterou", "D": "excluiu", "X": "alterou"}
