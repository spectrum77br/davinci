# ruff: noqa: E501 — uma rota por linha
"""O que cada rota do DaVinci é para o Gerentão (`gerente_regras` diz como isto vale).

Saiu da leitura do código de cada rota com login de pessoa, em 15/12/2026. Rota que não está em
nenhuma tabela é cadastro comum: grava com o aviso geral. `tests/test_gerente_api.py` confere que
toda rota escrita aqui existe e que rota nova com cara de senha, acesso ou pagamento não entra sem
alguém decidir de que lado ela fica.

BLOQUEADAS: rota -> senha | acesso | dinheiro (só do Eduardo).
CUIDADOS: rota -> (fora | fiscal | loja | estoque | financeiro | apaga | massa, o aviso dela).
"""

from __future__ import annotations

BLOQUEADAS: dict[str, str] = {
    # M-1067 (17/12/2026): a IA do Gerente não exclui nem altera conta financeira (Cadastros › Banco).
    "DELETE /api/bancos/{banco_id}": "dinheiro",
    "DELETE /api/claude-conector/{conector_id}": "acesso",
    "DELETE /api/companies/{company_id}/certificates/{cert_id}": "senha",
    "DELETE /api/conciliacao/melhor-envio/token": "senha",
    # M-1093 (17/12/2026): a IA do Gerente não exclui nem altera categoria financeira (Cadastros ›
    # Financeiro › Categoria); ler e incluir (com aviso, em CUIDADOS) pode.
    "DELETE /api/financeiro/categorias/{categoria_id}": "dinheiro",
    # M-1118 (19/12/2026): a IA do Gerente não cadastra, não altera nem exclui banco nem categoria
    # da conta financeira (Cadastros › Financeiro › Conta financeira › Banco e Categoria), como a
    # conta financeira (/api/bancos); ler pode.
    "DELETE /api/financeiro/contas-financeiras/bancos/{banco_id}": "dinheiro",
    "DELETE /api/financeiro/contas-financeiras/categorias/{categoria_id}": "dinheiro",
    # M-1115 (19/12/2026): nem o Grupo e o Tipo da categoria (ler e incluir com aviso pode).
    "DELETE /api/financeiro/categoria-grupos/{grupo_id}": "dinheiro",
    "DELETE /api/financeiro/categoria-tipos/{tipo_id}": "dinheiro",
    "DELETE /api/financeiro/contas/pagar/{id_}/pago": "dinheiro",
    "DELETE /api/gerentes-openbot/{gerente_id}": "acesso",
    "DELETE /api/redes-sociais/{rede_id}/conectar": "senha",
    "DELETE /api/users/{user_id}": "acesso",
    "GET /api/atendimento/zap/apps/{app_ref}/verify-token": "senha",
    "GET /api/atendimento/zap/numeros/{numero_ref}/pin": "senha",
    "GET /api/companies/{company_id}/proxy/senha": "senha",
    "GET /api/integrations/magalu/start": "senha",
    "GET /api/integrations/ml/start": "senha",
    "GET /api/integrations/shopee/start": "senha",
    "GET /api/integrations/tiktok/start": "senha",
    "GET /api/ip-celular/links/{link_id}/qr": "senha",
    "GET /api/marcas/{marca_id}/senha": "senha",
    "GET /api/nf-cadastro/faturadores/{faturador_id}/senha": "senha",
    "GET /api/oauth/{provider}/start": "senha",
    "GET /api/pricing/store-info/{store_info_id}/password": "senha",
    "GET /api/redes-sociais/marca/{marca_id}/sac-senha": "senha",
    "GET /api/redes-sociais/{rede_id}/senha": "senha",
    "PATCH /api/acesso/grupos/{grupo_id}": "acesso",
    "PATCH /api/bancos/{banco_id}": "dinheiro",
    "PATCH /api/celulares/{celular_id}": "senha",
    "PATCH /api/companies/{company_id}/certificates/{cert_id}": "senha",
    "PATCH /api/financeiro/categorias/{categoria_id}": "dinheiro",
    "PATCH /api/financeiro/contas-financeiras/bancos/{banco_id}": "dinheiro",
    "PATCH /api/financeiro/contas-financeiras/categorias/{categoria_id}": "dinheiro",
    "PATCH /api/financeiro/categoria-grupos/{grupo_id}": "dinheiro",
    "PATCH /api/financeiro/categoria-tipos/{tipo_id}": "dinheiro",
    "PATCH /api/gerentes-openbot/{gerente_id}": "acesso",
    "PATCH /api/mail/mailboxes/{mailbox_id}/settings": "acesso",
    "PATCH /api/marketing/accounts/{account_id}/schedule": "dinheiro",
    "PATCH /api/users/{user_id}": "acesso",
    "PATCH /api/users/{user_id}/permissions": "acesso",
    "POST /api/acesso/grupos": "acesso",
    "POST /api/acesso/grupos/excluir-varios": "acesso",
    "POST /api/atendimento/conversas/{conversa_id}/reclamacoes/{reclamacao_id}/responder": "dinheiro",
    "POST /api/atendimento/conversas/{conversa_id}/reembolsos": "dinheiro",
    "POST /api/atendimento/reembolsos/{refund_id}/aprovar": "dinheiro",
    "POST /api/atendimento/zap/apps": "senha",
    "POST /api/atendimento/zap/apps/{app_ref}/segredo": "senha",
    "POST /api/atendimento/zap/apps/{app_ref}/verify-token": "senha",
    "POST /api/atendimento/zap/contas": "senha",
    "POST /api/atendimento/zap/contas/{conta_ref}/token": "senha",
    "POST /api/atendimento/zap/numeros/{numero_ref}/registrar": "senha",
    "POST /api/bancos": "dinheiro",
    "POST /api/bancos/excluir-varios": "dinheiro",
    "POST /api/auth/senha": "senha",
    "POST /api/celulares": "senha",
    "POST /api/celulares/{celular_id}/abrir": "senha",
    "POST /api/claude-conector": "senha",
    "POST /api/companies/unlock": "senha",
    "POST /api/companies/{company_id}/certificates": "senha",
    "POST /api/companies/{company_id}/certificates/{cert_id}/download": "senha",
    "POST /api/conciliacao/amazon/upload/chave": "senha",
    "POST /api/equipes/excluir-varios": "acesso",
    "POST /api/financeiro/categorias/excluir-varios": "dinheiro",
    "POST /api/financeiro/contas-financeiras/bancos": "dinheiro",
    "POST /api/financeiro/contas-financeiras/bancos/excluir-varios": "dinheiro",
    "POST /api/financeiro/contas-financeiras/categorias": "dinheiro",
    "POST /api/financeiro/contas-financeiras/categorias/excluir-varios": "dinheiro",
    "POST /api/financeiro/categoria-grupos/excluir-varios": "dinheiro",
    "POST /api/financeiro/categoria-tipos/excluir-varios": "dinheiro",
    "POST /api/financeiro/contas/pagar/{id_}/pago": "dinheiro",
    "POST /api/financeiro/valuation/unlock": "senha",
    "POST /api/gerentes-openbot": "acesso",
    "POST /api/ip-celular/links": "senha",
    "POST /api/ip-celular/links/{link_id}/cortar": "acesso",
    "POST /api/ip-celular/links/{link_id}/soltar": "acesso",
    "POST /api/mail/mailboxes": "senha",
    "POST /api/mail/mailboxes/{mailbox_id}/token": "senha",
    "POST /api/marketing/accounts/{account_id}/commands": "dinheiro",
    "POST /api/marketing/schedules/{account_id}/copy": "dinheiro",
    "POST /api/nfse/prestadores/{company_id}/nfeio/integrar": "senha",
    "POST /api/nfse/unlock": "senha",
    "POST /api/pedidos-venda/melhor-envio/{numero}/autorizar": "dinheiro",
    "POST /api/pedidos-venda/melhor-envio/{numero}/cancelar": "dinheiro",
    "POST /api/pedidos-venda/melhor-envio/{numero}/comprar": "dinheiro",
    "POST /api/pricing/mega/login": "senha",
    "POST /api/redes-sociais/{rede_id}/conectar": "senha",
    "POST /api/redes-sociais/{rede_id}/shopee/iniciar": "senha",
    "POST /api/sistema-mudancas/{mudanca_id}/aprovar": "acesso",
    "POST /api/users": "senha",
    "POST /api/users/desabilitar-varios": "acesso",
    "POST /api/users/excluir-varios": "acesso",
    "POST /api/users/{user_id}/password": "senha",
    "PUT /api/atendimento/email/admin/usuarios/{user_id}": "acesso",
    "PUT /api/companies/{company_id}/proxy": "senha",
    "PUT /api/conciliacao/melhor-envio/token": "senha",
    "PUT /api/historico/acesso/{user_id}": "acesso",
    "PUT /api/mail/mailboxes/{mailbox_id}/leitores": "acesso",
    # 18/12/2026: a caixinha Mudanças (Ver) do administrador; já é só dos aprovadores.
    "PUT /api/sistema-mudancas/quem-ve/{user_id}": "acesso",
    "PUT /api/marketing/schedules/{account_id}": "dinheiro",
    "PUT /api/users/{user_id}/grupos": "acesso",
}

CUIDADOS: dict[str, tuple[str, str]] = {
    "DELETE /api/app-uranyx/{resto:path}": (
        "fora",
        "Apaga conteúdo do aplicativo dos clientes, sem lixeira no DaVinci; só com pedido claro do dono.",
    ),
    "DELETE /api/atendimento/modelos/{modelo_id}": (
        "apaga",
        "Apaga a resposta pronta da equipe sem volta; prefira desativar com PATCH ativo=false.",
    ),
    "DELETE /api/atendimento/regras/{regra_id}": (
        "apaga",
        "Apaga a regra sem volta e muda como a IA responde; prefira desativar com PATCH ativa=false.",
    ),
    "DELETE /api/atendimento/zap/numeros/{linha_id}/simbolo": (
        "apaga",
        "Apaga a imagem deste número no DaVinci, que não guarda cópia; baixe antes. A foto que o cliente já vê no WhatsApp não muda.",
    ),
    "DELETE /api/audit/runs/{run_id}": (
        "apaga",
        "O resultado dessa auditoria de preços some de vez.",
    ),
    "DELETE /api/audit/uploads/{upload_id}": ("apaga", "A planilha some de vez."),
    "DELETE /api/automacoes/{automacao_id}": (
        "apaga",
        "Apaga a ficha sem volta, e isso não desliga a automação de verdade.",
    ),
    "DELETE /api/cadastros/{cadastro_id}": (
        "apaga",
        "Apaga de vez o cadastro e os vínculos com as lojas; veja antes quais lojas usam.",
    ),
    "DELETE /api/centros-custo/{centro_id}": (
        "apaga",
        "Apaga o centro de custo sem volta; confira o uso antes.",
    ),
    "DELETE /api/chamados/anexos/{anexo_id}": (
        "apaga",
        "A foto, que pode ser prova do caso, some de vez.",
    ),
    "DELETE /api/chamados/ia/decisoes/{mensagem_id}/avaliacao": (
        "apaga",
        "Apaga a correção que ensina a IA, e ela pode repetir o erro nos chamados; a instrução já mandada continua valendo.",
    ),
    "DELETE /api/chamados/ia/regras/{regra_id}": (
        "apaga",
        "Apaga a regra da IA de vez; se a ideia é só parar de usar, desative.",
    ),
    "DELETE /api/chamados/mensagens/{mensagem_id}": (
        "apaga",
        "Some do histórico e da leitura da IA, sem botão para voltar; resposta que ainda não saiu é cancelada e não vai mais.",
    ),
    "DELETE /api/chamados/{chamado_id}": (
        "apaga",
        "Apaga o chamado com todas as mensagens, sem volta.",
    ),
    "DELETE /api/companies/{company_id}": (
        "apaga",
        "Apaga a empresa de vez com contas e certificados ligados a ela: não tem lixeira, só com ordem do dono.",
    ),
    "DELETE /api/devolutions/acompanhamento/{pedido_bling}/video": (
        "apaga",
        "Perde o link do vídeo que a equipe já mandou; confira se já foi usado.",
    ),
    "DELETE /api/devolutions/anexos/{anexo_id}": (
        "apaga",
        "A prova da devolução some para sempre; guarde uma cópia antes.",
    ),
    "DELETE /api/devolutions/{devolution_id}": (
        "loja",
        "Apaga a devolução para sempre e desfaz estoque e situação no Bling; confira antes se é mesmo a do pedido.",
    ),
    "DELETE /api/email-padroes/{padrao_id}": (
        "apaga",
        "Apaga o modelo de e-mail sem lixeira; copie o texto antes.",
    ),
    "DELETE /api/estoque/pedidos/{pedido_bling}/video": (
        "apaga",
        "Apaga o link do vídeo que serve de prova em disputa: guarde o link antes.",
    ),
    "DELETE /api/financeiro/agente-modelos/{papel}/{modelo_id}": (
        "apaga",
        "Apaga o modelo sem volta (só sai se nenhum cliente ou fornecedor usar).",
    ),
    "DELETE /api/financeiro/agentes/{papel}/{id_}": (
        "apaga",
        "Apaga o cadastro com a chave PIX e a conta dele, sem lixeira; confirme o nome antes.",
    ),
    # M-1099/M-1100 (18/12/2026): o Parceiro e o Parceiro modelo (as chaves antigas acima ficam).
    # M-1117 (19/12/2026): o Parceiro modelo virou a "categoria de parceiro" (só o texto).
    "DELETE /api/financeiro/parceiro-modelos/{modelo_id}": (
        "apaga",
        "Apaga a categoria de parceiro sem volta (só sai se nenhum parceiro usar).",
    ),
    "DELETE /api/financeiro/parceiros/{id_}": (
        "apaga",
        "Apaga o parceiro com a chave PIX e a conta dele, sem lixeira; confirme o nome antes.",
    ),
    "DELETE /api/financeiro/consorcio/{row_id}": (
        "apaga",
        "Apaga o consórcio de vez, sem lixeira: confira qual é antes.",
    ),
    "DELETE /api/financeiro/contas/{tipo}/{id_}": (
        "apaga",
        "Apaga a conta do financeiro sem volta; anote os dados antes e confira se não é conta já paga.",
    ),
    "DELETE /api/financeiro/dnp/produtos/{row_id}": (
        "apaga",
        "Apaga o produto e a foto de vez, sem lixeira.",
    ),
    "DELETE /api/financeiro/dnp/produtos/{row_id}/foto": (
        "apaga",
        "Apaga a foto de vez: baixe uma cópia antes se ainda precisar dela.",
    ),
    "DELETE /api/financeiro/simulacao/{row_id}": (
        "apaga",
        "Apaga a simulação de importação de vez: gere o PDF antes se quiser guardar.",
    ),
    "DELETE /api/financeiro/suprimentos/{row_id}": (
        "apaga",
        "Apaga o certificado e o PDF de vez e mexe na garantia dos produtos ligados: baixe o PDF antes.",
    ),
    "DELETE /api/importacao/cotacao/fabricantes/{row_id}": (
        "apaga",
        "Some a coluna inteira do fabricante com todos os preços cotados e não tem volta.",
    ),
    "DELETE /api/importacao/cotacao/produtos/{row_id}": (
        "apaga",
        "Apaga o produto da cotação com todos os preços dele e não tem volta.",
    ),
    "DELETE /api/importacao/lotes/{lote_id}": (
        "apaga",
        "Apaga o lote inteiro de importação sem volta, e o estoque que ele já lançou continua no sistema.",
    ),
    "DELETE /api/importacao/lotes/{lote_id}/di-pdf": (
        "apaga",
        "Apaga o PDF da DI do lote; tenha o arquivo guardado em outro lugar antes.",
    ),
    "DELETE /api/importacao/lotes/{lote_id}/simulacao-pdf": (
        "apaga",
        "Apaga o PDF da simulação do lote; tenha o arquivo guardado em outro lugar antes.",
    ),
    "DELETE /api/importacao/products/{row_id}": (
        "apaga",
        "Apaga o produto e também as linhas dele em todos os lotes; veja antes a prévia de exclusão.",
    ),
    "DELETE /api/importacao/resumo/{row_id}": (
        "apaga",
        "Apaga a linha do resumo de pagamentos da importação e não tem volta.",
    ),
    "DELETE /api/integrations/{integration_id}": (
        "apaga",
        "Desliga a loja e apaga a chave dela: pedidos, estoque e preço param até o Eduardo entrar de novo na plataforma. Para parar uma loja, prefira arquivar.",
    ),
    "DELETE /api/juridico/movimentacoes/{mov_id}": (
        "apaga",
        "Apaga a movimentação do processo de vez: copie o texto antes.",
    ),
    "DELETE /api/juridico/processos/{processo_id}": (
        "apaga",
        "Apaga o processo e todo o histórico dele, sem volta: confira o número do processo.",
    ),
    "DELETE /api/listing-requests/{request_id}": (
        "apaga",
        "Apaga o pedido de anúncio de vez: se for só para encerrar, mude o status.",
    ),
    "DELETE /api/logistica/anexos/{anexo_id}": (
        "apaga",
        "Apaga a imagem sem volta; baixe uma cópia antes.",
    ),
    "DELETE /api/logistica/status/{status_id}": (
        "apaga",
        "Apaga a regra sem volta, e os pedidos que ela cuidava deixam de ter ação automática.",
    ),
    "DELETE /api/logistica/{logistica_id}": (
        "apaga",
        "Apaga o caso da Logística e o histórico dele sem volta.",
    ),
    "DELETE /api/mail/drafts/{draft_id}": ("apaga", "O rascunho some e não vai para a lixeira."),
    "DELETE /api/marcas/{marca_id}": (
        "apaga",
        "Leva junto senhas e e-mails da marca, sem volta; prefira inativar.",
    ),
    "DELETE /api/marcas/{marca_id}/logo": (
        "apaga",
        "O arquivo do logo some; guarde uma cópia antes.",
    ),
    "DELETE /api/marketing-insumos/{insumo_id}": (
        "apaga",
        "Apaga o insumo sem volta; anote nome, valor e vencimento antes.",
    ),
    "DELETE /api/marketing-tipos/{tipo_id}": (
        "apaga",
        "Apaga o tipo sem volta (só sai se nenhum insumo usar).",
    ),
    "DELETE /api/marketing/creatives/{creative_id}": (
        "apaga",
        "Apaga o criativo com os arquivos dele.",
    ),
    "DELETE /api/marketing/creatives/{creative_id}/arquivo/{file_id}": (
        "apaga",
        "Apaga o arquivo do criativo; baixe uma cópia antes.",
    ),
    "DELETE /api/marketing/legendas/{modelo_id}": (
        "apaga",
        "Apaga a variação de legenda; copie o texto antes.",
    ),
    "DELETE /api/marketing/lives/{live_id}": ("apaga", "Apaga a live do cadastro."),
    "DELETE /api/marketing/personagens/{personagem_id}": (
        "apaga",
        "Apaga o personagem com as fotos e a voz dele.",
    ),
    "DELETE /api/marketing/personagens/{personagem_id}/arquivo/{arquivo_id}": (
        "apaga",
        "Apaga a foto ou a voz do personagem; baixe uma cópia antes.",
    ),
    "DELETE /api/marketing/postagens/{postagem_id}": (
        "massa",
        "Cancela a postagem agendada; ela fica no histórico, mas não sai mais.",
    ),
    "DELETE /api/marketing/roteiros/{roteiro_id}": (
        "apaga",
        "Apaga o roteiro que a agência está usando.",
    ),
    "DELETE /api/marketing/roteiros/{roteiro_id}/personagem/{personagem_id}": (
        "fora",
        "O personagem some do roteiro que a agência lê, e ela pode já estar gravando com ele; confira antes (dá para ligar de novo).",
    ),
    "DELETE /api/marketing/roteiros/{roteiro_id}/referencia/{ref_id}": (
        "apaga",
        "Apaga a referência do roteiro; baixe uma cópia antes.",
    ),
    "DELETE /api/nf-cadastro/catalogo-mala/{catalogo_id}": (
        "fiscal",
        "Sem esta linha a nota dessa mala perde o valor cadastrado; não tem volta.",
    ),
    "DELETE /api/nf-cadastro/etiquetas/{etiqueta_id}": (
        "apaga",
        "As lojas que usam este cadastro ficam sem o caminho da etiqueta; veja antes quais usam.",
    ),
    "DELETE /api/nf-cadastro/faturadores/{faturador_id}": (
        "fiscal",
        "As lojas que usam este faturador param de ter nota emitida e a senha se perde; não tem volta.",
    ),
    "DELETE /api/nf-cadastro/impressoes/{impressao_id}": (
        "apaga",
        "As lojas que usam este tipo perdem a regra do que sai impresso com a etiqueta; não tem volta.",
    ),
    "DELETE /api/nfse/compras/produtos/{produto_id}": (
        "apaga",
        "O produto e os dados fiscais dele somem de vez.",
    ),
    "DELETE /api/nfse/compras/{pedido_id}": (
        "apaga",
        "A compra some de vez; se quiser guardar, use cancelar.",
    ),
    "DELETE /api/nfse/modelos/{modelo_id}": (
        "fiscal",
        "Tira o modelo de nota do ar e, se nunca foi usado, apaga de vez.",
    ),
    "DELETE /api/nfse/tomadores/{tomador_id}": (
        "fiscal",
        "O cliente some das listas de quem emite nota de serviço; as notas antigas ficam e dá para reativar. Confira se não há nota fixa dele.",
    ),
    "DELETE /api/origens-fiscais/{codigo}": (
        "apaga",
        "Apaga a origem fiscal do cadastro de vez: são as 9 origens oficiais da SEFAZ, não há motivo comum para excluir.",
    ),
    "DELETE /api/pedido-servicos/{servico_id}": (
        "apaga",
        "Apaga o serviço de manutenção da lista de vez: anote o nome e o valor máximo antes.",
    ),
    "DELETE /api/pedido-transicoes/{transicao_id}": (
        "estoque",
        "Apaga sem volta uma regra de reserva de estoque e pode mudar o saldo de muitos produtos.",
    ),
    "DELETE /api/pedidos-venda/reembolsos/{id_}": (
        "apaga",
        "Apaga o reembolso do pedido; confira o número do pedido e o valor.",
    ),
    "DELETE /api/pedidos-venda/reembolsos/{id_}/conta": (
        "apaga",
        "A conta sai do financeiro e ninguém paga nem cobra; dá para gerar outra, mas confira antes.",
    ),
    "DELETE /api/plataformas/{codigo}": (
        "apaga",
        "Apaga a plataforma do cadastro sem volta; veja o uso antes.",
    ),
    "DELETE /api/plataformas/{codigo}/simbolo": (
        "apaga",
        "A imagem enviada some de vez e volta o desenho padrão; baixe uma cópia antes.",
    ),
    "DELETE /api/pricing/accounts/{account_id}": (
        "apaga",
        "Some a coluna de preços da conta com as margens dela, sem volta.",
    ),
    "DELETE /api/pricing/mega/products/{product_id}/pasta": (
        "massa",
        "Tira do produto o link das fotos, vídeos e embalagens (nada some no MEGA); anote o caminho da pasta antes, para poder ligar de novo.",
    ),
    "DELETE /api/pricing/overrides": (
        "apaga",
        "O preço fixado se perde e não dá para digitar de novo, porque o preço manual foi desligado.",
    ),
    "DELETE /api/pricing/products/{product_id}": (
        "apaga",
        "Apaga o produto da tabela de preços e joga as fotos dele na lixeira do MEGA.",
    ),
    "DELETE /api/pricing/store-info/{store_info_id}": (
        "apaga",
        "Apaga o cadastro da loja com a senha, sem volta; prefira arquivar.",
    ),
    "DELETE /api/pricing/store-info/{store_info_id}/department/{slug}": (
        "apaga",
        "Tirar o tipo apaga a coluna de preços e as margens daquela loja; não é só uma etiqueta.",
    ),
    "DELETE /api/pricing/tarefas/{tarefa_id}": (
        "apaga",
        "A cobrança dessa tarefa para de sair e não tem lixeira; para pausar, desligue a tarefa.",
    ),
    "DELETE /api/product-links/{link_id}": (
        "apaga",
        "O anúncio para de receber estoque do sistema e pode vender sem ter; confirme qual é o anúncio.",
    ),
    "DELETE /api/products/{product_id}": (
        "apaga",
        "Apaga o produto e os vínculos com os anúncios sem lixeira; só se o pedido disser isso com clareza.",
    ),
    "DELETE /api/produto-cadastros/categorias-venda/{venda_id}": (
        "apaga",
        "Apaga a categoria e muda margem e frete de várias contas, o que pode mexer em preço.",
    ),
    "DELETE /api/produto-cadastros/{cadastro_id}": (
        "apaga",
        "O cadastro some de vez; veja antes o uso dele.",
    ),
    "DELETE /api/produto-regras/{sku}/condicoes/{condicao_id}": (
        "apaga",
        "Sem a condição especial, pedidos com margem menor voltam a ser segurados; anote período e margem antes.",
    ),
    "DELETE /api/redes-sociais-cadastro/{rede_id}/simbolo": (
        "apaga",
        "Apaga a imagem do símbolo da rede; guarde o arquivo antes, porque o sistema não tem cópia.",
    ),
    "DELETE /api/redes-sociais/{rede_id}": (
        "apaga",
        "Apaga a conta da rede com a senha e a conexão dela; para voltar, só o Eduardo reconectando.",
    ),
    "DELETE /api/segments/{segment_id}": (
        "apaga",
        "O segmento some de vez; confira se há produtos e contas nele.",
    ),
    "DELETE /api/stores/{store_id}": (
        "apaga",
        "Apaga a loja e os dados da conta, inclusive a senha salva, sem volta; só com pedido claro do dono.",
    ),
    "DELETE /api/tarefas/{tarefa_id}": (
        "apaga",
        "Apaga a tarefa sem volta; se terminou, prefira marcar como concluída.",
    ),
    "DELETE /api/threema/contatos/{contato_id}": (
        "apaga",
        "Apaga o contato sem volta; anote o ID do Threema antes, ou só desative.",
    ),
    "DELETE /api/threema/envios/{chave}/regras/{status_id}": (
        "fora",
        "O aviso dessa regra passa a ir para a lista padrão; confira quem está nela e anote a lista antiga.",
    ),
    "DELETE /api/threema/grupos/{grupo_id}": (
        "apaga",
        "Apaga o grupo sem volta; anote os membros antes.",
    ),
    "GET /api/atendimento/zap/contas/{conta_ref}/numeros-da-meta": (
        "massa",
        "Pergunta à Meta agora: se ela recusar a chave, a conta do WhatsApp para de enviar até o Eduardo colar outra. Os números já cadastrados estão em GET /api/atendimento/zap/numeros.",
    ),
    "GET /api/denuncia/relatorios/{dia}": (
        "massa",
        "Ler o relatório de um dia passado fecha esse relatório para sempre.",
    ),
    "GET /api/denuncia/relatorios/{dia}/excel": (
        "massa",
        "Baixar o relatório de um dia passado fecha esse relatório para sempre.",
    ),
    "GET /api/estoque/pedidos/{pedido_bling}/etiqueta": (
        "loja",
        "Marca a etiqueta como impressa; para só olhar, use o filtro carimbar=false, que não pede confirmação.",
    ),
    "GET /api/logistica/tracken/alvos": (
        "massa",
        "Com o filtro leitura, toma a vez do robô de rastreio; use sem esse filtro.",
    ),
    "GET /api/margens/marketplace/lookup": (
        "massa",
        "Com force_refresh=true, refaz os números da margem do pedido, até os guardados na aprovação, e os antigos não voltam; para só ver, não use esse filtro.",
    ),
    "GET /api/midias-dimensoes": (
        "fora",
        "Cria link público no MEGA para cada arquivo que ainda não tem.",
    ),
    "GET /api/nfse/compras/{pedido_id}/planilha": (
        "fiscal",
        "Marca a planilha da compra como baixada.",
    ),
    "PATCH /api/app-uranyx/{resto:path}": (
        "fora",
        "Muda na hora o que o cliente vê no aplicativo; leia o valor atual antes.",
    ),
    "PATCH /api/atendimento/automacoes/{automacao}/{integration_id}": (
        "fora",
        "No modo enviar, o robô passa a mandar mensagem de verdade para os clientes desta loja: confira texto, horário e limite antes.",
    ),
    "PATCH /api/atendimento/canais/{canal_id}": (
        "fora",
        "Ligar o automático faz a IA responder clientes sozinha naquela loja; só se o pedido disser isso, e desligue se algo sair errado.",
    ),
    "PATCH /api/atendimento/conversas/{conversa_id}": (
        "fora",
        "Tirar a pausa da IA ou o responsável pode fazer a IA responder o cliente sozinha; fechar ou marcar que não precisa de resposta tira a conversa da fila.",
    ),
    "PATCH /api/atendimento/email/pastas/{pasta_id}": (
        "massa",
        "Mudar a categoria da pasta puxa de volta os e-mails guardados dela; marcar ignorar faz a equipe parar de receber os novos.",
    ),
    "PATCH /api/atendimento/modelos/{modelo_id}": (
        "fora",
        "Muda na hora o texto que a equipe usa com os clientes, e a IA também pode usar; leia e guarde o texto antigo antes de trocar.",
    ),
    "PATCH /api/atendimento/regras/{regra_id}": (
        "fora",
        "Muda o que a IA responde sozinha aos clientes; guarde o texto antigo antes de trocar.",
    ),
    "PATCH /api/atendimento/zap/numeros/{numero_ref}": (
        "fora",
        "Pode ligar o envio de mensagens desse número de WhatsApp; confira o número antes.",
    ),
    "PATCH /api/centros-custo/{centro_id}": (
        "massa",
        "O sistema acha alguns centros pelo nome: trocar o nome do Insumos muda as regras dos produtos dele. Anote o nome antigo e confira o uso.",
    ),
    "PATCH /api/centros-custo/{centro_id}/tabela-precos": (
        "massa",
        "Marcar cria o centro na tela Vendas para toda a equipe; desmarcar tira ele de lá e apaga o segmento principal dele. Confira o centro.",
    ),
    "PATCH /api/chamados/ia": (
        "fora",
        "Liga ou desliga a IA que responde os chamados de verdade nas plataformas: não mexa sem ordem.",
    ),
    "PATCH /api/chamados/ia/regras/{regra_id}": (
        "fora",
        "Muda na hora o que a IA faz nos chamados de verdade; guarde o texto antigo antes de trocar.",
    ),
    "PATCH /api/chamados/{chamado_id}": (
        "fora",
        "Ligar a réplica automática faz o sistema mandar mensagem sozinho de tempos em tempos; valor recuperado cria reembolso na lista.",
    ),
    "PATCH /api/companies/{company_id}": (
        "fiscal",
        "CNPJ, razão social ou IE errados saem na nota fiscal, e trocar o IP mexe no navegador logado da conta: confira dado por dado antes.",
    ),
    "PATCH /api/conciliacao/movimentos/{mov_id}": (
        "massa",
        "Diz de qual pedido é esse dinheiro do extrato e recalcula a loja inteira; o robô não corrige depois. Confira o valor e o pedido antes.",
    ),
    "PATCH /api/conciliacao/pedidos/{pedido}": (
        "financeiro",
        "Zerar o custo muda o lucro do pedido, e finalizar ou marcar conferido tira a pendência da lista e do aviso da equipe; diga o motivo.",
    ),
    "PATCH /api/devolutions/{devolution_id}": (
        "fora",
        "Mudar um campo pode estornar estoque, encerrar chamado ou mandar mensagem; mude só o campo pedido.",
    ),
    "PATCH /api/equipes/{equipe_id}": (
        "massa",
        "O nome muda em todas as telas, filtros e avisos do Threema; mande só o campo errado e confira a comissão com quem pediu.",
    ),
    "PATCH /api/financeiro/agentes/{papel}/{id_}": (
        "financeiro",
        "Muda o cadastro de quem recebe ou paga; confira se é a pessoa certa.",
    ),
    # M-1105 (18/12/2026): a Regra de lançamento (Cadastros › Financeiro), o mesmo cuidado das rotas
    # de regra de antes (PUT /api/financeiro/regras e a da Conferência).
    "PATCH /api/financeiro/juncoes/{chave}": (
        "financeiro",
        "Muda como as próximas contas de uma junção são lançadas: o valor (Devolução, Manutenção, Conferência), a empresa, a categoria, o centro de custo ou o parceiro da DUIMP. Leia a junção antes (GET /api/financeiro/juncoes) e anote como estava.",
    ),
    "PATCH /api/financeiro/parceiros/{id_}": (
        "financeiro",
        "Muda o cadastro do parceiro (quem recebe ou paga); confira se é a pessoa certa. Pix e conta bancária só o Eduardo.",
    ),
    "PATCH /api/financeiro/contas/{tipo}/{id_}": (
        "financeiro",
        "Muda uma conta já lançada; anote como estava. O valor e quem recebe só o Eduardo troca.",
    ),
    "PATCH /api/financeiro/suprimentos/{row_id}": (
        "massa",
        "Mudar garantia ou SKUs do certificado muda a garantia de todos os produtos ligados a ele.",
    ),
    "PATCH /api/importacao/config": (
        "massa",
        "Muda a sugestão de reposição de todos os produtos do departamento, na Compras e na Tabela de Preços; anote os prazos de antes.",
    ),
    "PATCH /api/importacao/cotacao/params": (
        "massa",
        "Câmbio, frete e adicional mudam o custo previsto de toda a cotação e já entram nos lotes novos de celular; anote os valores de antes.",
    ),
    "PATCH /api/importacao/cotacao/produto/{produto_id}": (
        "financeiro",
        "O valor em dólar daqui entra no custo dos lotes de celular em que o item está sem valor, e desse custo sai a conta a pagar.",
    ),
    "PATCH /api/importacao/lote_item/{item_id}": (
        "financeiro",
        "Marcar pago tira o item do frete a pagar mesmo sem ninguém ter pago, e o custo digitado entra no valor da conta do lote.",
    ),
    "PATCH /api/importacao/lotes/{lote_id}": (
        "financeiro",
        "Realizado, taxa e frete daqui formam a conta a pagar do lote, e data de fechamento vazia reabre o lote; mande só o campo pedido.",
    ),
    "PATCH /api/importacao/products/{row_id}": (
        "estoque",
        "O código daqui diz em qual produto a mercadoria entra quando o lote fecha: código errado dá entrada no produto errado. Mude só o campo pedido.",
    ),
    "PATCH /api/importacao/resumo/{row_id}": (
        "financeiro",
        "Muda o saldo já lançado, e preencher a transportadora tira a linha do Resumo e põe no frete a pagar; anote os valores antigos.",
    ),
    "PATCH /api/integrations/{integration_id}": (
        "loja",
        "Modo férias e envio de estoque e preço da loja mudam na hora; mande só o campo que quer mudar.",
    ),
    "PATCH /api/logistica/status/{status_id}": (
        "fora",
        "Muda uma regra que age sozinha em muitos pedidos; anote como estava antes.",
    ),
    "PATCH /api/logistica/{logistica_id}": (
        "loja",
        "O robô age por este caso em até 5 minutos: número, conta ou status errado pode mudar o pedido errado no Bling e abrir chamado. Observação é só anotação.",
    ),
    "PATCH /api/mail/mailboxes/{mailbox_id}": (
        "fora",
        "Pode ligar o envio de e-mail de verdade ou tirar endereços da caixa; mande a lista completa, senão os que faltarem saem.",
    ),
    "PATCH /api/marcas/{marca_id}": (
        "massa",
        "Tirar um e-mail da lista apaga a caixa dele; mande só o campo que quer mudar.",
    ),
    "PATCH /api/margens/marketplace/status/{pedido_bling}": (
        "loja",
        "Aprovar solta o pedido para nota e envio, e reprovar leva ao cancelamento; confira a margem e o número do pedido.",
    ),
    "PATCH /api/margens/{margem_id}": (
        "loja",
        "Mudar o status aqui mexe no pedido no Bling, não é só anotação.",
    ),
    "PATCH /api/marketing-insumos/{insumo_id}": (
        "financeiro",
        "Muda valor ou vencimento de um insumo já lançado; com a data errada ninguém é avisado e domínio ou servidor pode cair. Anote como estava.",
    ),
    "PATCH /api/marketing/creatives/{creative_id}": (
        "fora",
        "Se o vídeo já está aprovado, a legenda e a marca daqui são as que o robô publica; o recado aparece para a agência. Guarde o texto antigo.",
    ),
    "PATCH /api/marketing/legendas/{modelo_id}": (
        "fora",
        "Muda o texto das próximas postagens das redes sociais; guarde o texto antigo.",
    ),
    "PATCH /api/marketing/personagens/{personagem_id}": (
        "fora",
        "Muda na hora o que todas as agências veem desse personagem, e ativo=false tira ele do portal e dos roteiros; guarde o texto antigo.",
    ),
    "PATCH /api/marketing/postagens/{postagem_id}": (
        "fora",
        "Muda a legenda ou o horário de um vídeo que ainda vai ao ar.",
    ),
    "PATCH /api/marketing/roteiros/{roteiro_id}": (
        "fora",
        "A agência vê a mudança na hora; trocar texto, destino ou ativo pode tirar o roteiro dela, e trocar o tipo muda também os vídeos já entregues.",
    ),
    "PATCH /api/nf-cadastro/catalogo-mala/{catalogo_id}": (
        "fiscal",
        "Muda o valor que sai nas próximas notas de mala; anote o valor antigo antes.",
    ),
    "PATCH /api/nf-cadastro/etiquetas/{etiqueta_id}": (
        "massa",
        "Muda por onde saem as etiquetas de todas as lojas que usam este cadastro; modo errado deixa os pedidos sem etiqueta. Anote como estava.",
    ),
    "PATCH /api/nf-cadastro/faturadores/{faturador_id}": (
        "fiscal",
        "Percentual, nota cheia e NCM daqui mudam as próximas notas das lojas ligadas; anote como estava.",
    ),
    "PATCH /api/nf-cadastro/impressoes/{impressao_id}": (
        "fiscal",
        "O tipo decide quando o robô emite a nota do Mercado Livre (correios emite todo dia, até domingo) em todas as lojas ligadas; anote como estava.",
    ),
    "PATCH /api/nfse/modelos/{modelo_id}": (
        "fiscal",
        "Muda o que sai nas próximas notas feitas com esse modelo.",
    ),
    "PATCH /api/nfse/tomadores/{tomador_id}": (
        "fiscal",
        "Muda os dados do cliente que saem nas próximas notas de serviço.",
    ),
    "PATCH /api/ouvidoria/robos/{chave}": (
        "fora",
        "Ligar um robô faz ele mandar mensagem ou abrir chamado sozinho; desligar deixa a equipe sem aviso.",
    ),
    "PATCH /api/pedidos-venda/manutencao/{lancamento_id}": (
        "fora",
        "Mudar os serviços muda o valor cobrado da plataforma e pode abrir chamado lá fora; confira os valores.",
    ),
    "PATCH /api/pricing/accounts/{account_id}": (
        "loja",
        "Margens, taxas e custos daqui formam todos os preços da conta; anote os valores antigos antes.",
    ),
    "PATCH /api/pricing/products/{product_id}": (
        "loja",
        "O custo daqui forma o preço em todas as contas, e a garantia pode mudar a de todos os produtos do certificado; mande só o campo pedido.",
    ),
    "PATCH /api/pricing/resumo/{resumo_id}/melhoria-equipe": (
        "fora",
        "A IA gerente da conta lê e segue este texto na próxima rodada; escreva só orientação aprovada pelo Eduardo. Vazio apaga a atual.",
    ),
    "PATCH /api/pricing/store-info/{store_info_id}": (
        "fiscal",
        "Muda o cadastro da loja, inclusive CNPJ e faturador da nota; mande só o campo que quer mudar.",
    ),
    "PATCH /api/pricing/tarefas/{tarefa_id}": (
        "fora",
        "Muda a mensagem que a equipe recebe no Threema e para quem ela vai; confira antes de salvar.",
    ),
    "PATCH /api/product-links/{link_id}/estoque-virtual": (
        "loja",
        "Muda na hora o estoque publicado no anúncio; número maior que o real pode vender o que não existe.",
    ),
    "PATCH /api/products/{product_id}": (
        "estoque",
        "Pode trocar saldo, preço e custo do produto; mande só o campo que quer mudar.",
    ),
    "PATCH /api/produto-cadastros/categorias-venda/{venda_id}": (
        "massa",
        "Trocar a regra de margem mínima recalcula todas as contas do centro.",
    ),
    "PATCH /api/produto-cadastros/{cadastro_id}": (
        "massa",
        "O nome novo vale em todos os produtos que usam; mudar uma Tag de envio muda a leitura dos códigos em estoque, custo e nota.",
    ),
    "PATCH /api/redes-sociais/marca/{marca_id}": (
        "massa",
        "Muda os contatos do SAC da marca que a equipe usa; anote como estava.",
    ),
    "PATCH /api/redes-sociais/{rede_id}": (
        "fora",
        "Ligar a postagem automática faz o robô publicar sozinho, e trocar marca, @ ou loja desconecta a conta.",
    ),
    "PATCH /api/segments/{segment_id}": (
        "massa",
        "Ligar ou desligar a categoria recalcula todas as contas do centro.",
    ),
    "PATCH /api/settings": (
        "loja",
        "Tema pode mudar à vontade; não mexa na sincronização diária, que manda estoque para todas as lojas.",
    ),
    "PATCH /api/stores/{store_id}": (
        "loja",
        "Integração ou nº da loja do Bling errado liga os pedidos à loja errada e atrapalha saldo e margem; mande só o campo que quer mudar.",
    ),
    "PATCH /api/tarefas/{tarefa_id}": (
        "fora",
        "Trocar o responsável abre um aviso na tela da outra pessoa na hora; o texto novo entra no lugar do antigo, que fica só no Histórico do sistema.",
    ),
    "PATCH /api/threema/contatos/{contato_id}": (
        "fora",
        "Trocar o ID manda os próximos avisos internos para outra pessoa; confira o ID letra por letra.",
    ),
    "PATCH /api/threema/envios/{chave}": (
        "fora",
        "Pode calar um aviso importante ou mandá-lo para a pessoa errada; anote quem recebia antes.",
    ),
    "PATCH /api/threema/grupos/{grupo_id}": (
        "fora",
        "Muda quem recebe todos os avisos que usam esse grupo; anote os membros antes.",
    ),
    "POST /api/alerts/read-all": (
        "massa",
        "Some com todos os avisos novos do sino de uma vez e não dá para voltar; leia os avisos antes.",
    ),
    "POST /api/anuncios-lixeira/excluir-varios": (
        "massa",
        "Tira vários anúncios do DaVinci de uma vez; confira a lista com so_conferir antes (dá para restaurar, mas pode voltar incompleto).",
    ),
    "POST /api/anuncios-lixeira/restaurar-varios": (
        "massa",
        "Restaura vários anúncios de uma vez; confira depois quais voltaram completos.",
    ),
    "POST /api/anuncios/atualizar-contas": (
        "massa",
        "Roda em todas as contas marcadas por até 80 minutos, trava as outras rodadas grandes, e o anúncio que for vinculado passa a receber estoque no próximo envio.",
    ),
    "POST /api/anuncios/atualizar-um": (
        "loja",
        "Não é só leitura: o anúncio de código igual fica ligado ao produto e passa a receber o estoque do DaVinci; confira o que foi vinculado.",
    ),
    "POST /api/anuncios/vincular-ao-abrir": (
        "massa",
        "Vincula anúncios de todas as contas de uma vez e vínculo errado manda estoque para o anúncio errado; só use se pedirem.",
    ),
    "POST /api/app-uranyx/{resto:path}": (
        "fora",
        "Mexe no aplicativo que os clientes usam: pode congelar ou apagar a conta de um cliente e mandar e-mail; não faça contas/ nem reclamacoes/ sem o dono pedir.",
    ),
    "POST /api/atendimento/automacoes/{automacao}/simular-nas-lojas-do-duoke": (
        "massa",
        "Mexe na regra de todas as lojas do Duoke de uma vez, só em simulação: confira se é isso mesmo.",
    ),
    "POST /api/atendimento/avaliacoes/{avaliacao_id}/responder": (
        "fora",
        "A resposta fica pública no anúncio para todo mundo ler e pode não dar para apagar: mostre o texto antes.",
    ),
    "POST /api/atendimento/avaliacoes/{avaliacao_id}/tratada": (
        "massa",
        "Tira a avaliação da fila de pendentes sem responder ao cliente, e não há botão para voltar; só marque se o caso já foi cuidado.",
    ),
    "POST /api/atendimento/banco/revisao/{rascunho_id}": (
        "fora",
        "A correção entra no banco de respostas e a IA passa a usá-la com outros clientes; só texto verdadeiro, conferido na ficha do produto.",
    ),
    "POST /api/atendimento/brindes/{integration_id}/{pedido}/adicionar": (
        "fiscal",
        "O brinde entra na nota e reserva estoque; confira o pedido e o produto antes.",
    ),
    "POST /api/atendimento/brindes/{integration_id}/{pedido}/dispensar": (
        "fiscal",
        "Libera a nota sem o brinde e não dá para voltar atrás; confirme que o cliente realmente não vai receber.",
    ),
    "POST /api/atendimento/comentarios/{comentario_id}/ocultar": (
        "fora",
        "Muda o que o público vê na rede social; esconder reclamação pode piorar a situação com o cliente.",
    ),
    "POST /api/atendimento/comentarios/{comentario_id}/responder": (
        "fora",
        "A resposta fica pública na rede social da empresa; releia o texto e confira a conta antes de enviar.",
    ),
    "POST /api/atendimento/comentarios/{comentario_id}/responder-direct": (
        "fora",
        "Vai direto para o cliente, só pode uma vez por comentário e não dá para desfazer; confirme o texto antes.",
    ),
    "POST /api/atendimento/conversas/{conversa_id}/amazon-copia": (
        "massa",
        "Dizer que foi esta grava a resposta da loja, tira a conversa da fila e não tem volta; só marque depois de ver no Seller Central.",
    ),
    "POST /api/atendimento/conversas/{conversa_id}/etiqueta": (
        "fora",
        "A etiqueta ajuda a decidir se a IA responde sozinha: tirar reclamação, devolução ou cancelamento pode soltar a resposta automática ao cliente.",
    ),
    "POST /api/atendimento/conversas/{conversa_id}/ficha/comprador": (
        "massa",
        "Só corrige a ficha guardada no ERP: a loja, a etiqueta e a nota seguem com o dado antigo, então não conte com isto para mudar a entrega.",
    ),
    "POST /api/atendimento/conversas/{conversa_id}/foto": (
        "fora",
        "O cliente recebe na hora e não dá para apagar: confira a conversa e o arquivo.",
    ),
    "POST /api/atendimento/conversas/{conversa_id}/lida": (
        "loja",
        "Marca como lida também na loja ou no WhatsApp: o cliente pode ver que foi lida; só marque se alguém vai responder.",
    ),
    "POST /api/atendimento/conversas/{conversa_id}/rascunho": (
        "massa",
        "Gasta crédito pago da IA e troca a sugestão que estava pendente; nada vai ao cliente. Não repita em seguida.",
    ),
    "POST /api/atendimento/conversas/{conversa_id}/responder": (
        "fora",
        "Manda a mensagem de verdade ao cliente, e em avaliação ela fica pública; releia o texto e confira o cliente e o pedido antes.",
    ),
    "POST /api/atendimento/email/conversas/{conversa_id}/agrupar": (
        "massa",
        "Junta dois chamados para sempre; tenha certeza de que são da mesma cliente e do mesmo assunto.",
    ),
    "POST /api/atendimento/email/conversas/{conversa_id}/lixeira": (
        "massa",
        "Manda todos os e-mails dessa conversa para a lixeira do DaVinci; o cliente pode estar esperando resposta (dá para restaurar, um por um).",
    ),
    "POST /api/atendimento/email/conversas/{conversa_id}/vincular": (
        "massa",
        "Se o pedido já tem conversa, as mensagens passam para ela de vez, e o pedido ligado não troca mais; confira o número.",
    ),
    "POST /api/atendimento/email/emails/{message_id}/ignorar": (
        "massa",
        "Tira o e-mail da fila e nenhum botão traz de volta; confira antes se não é cliente ou plataforma esperando resposta.",
    ),
    "POST /api/atendimento/email/emails/{message_id}/loja": (
        "massa",
        "O e-mail entra no atendimento dessa loja e depois não dá para trocar; confira a loja pelo endereço que recebeu.",
    ),
    "POST /api/atendimento/email/emails/{message_id}/reprocessar": (
        "massa",
        "Redistribui o e-mail pelo cadastro de agora e, achando a loja, ele entra nela de vez; corrija o cadastro antes.",
    ),
    "POST /api/atendimento/email/emails/{message_id}/vincular": (
        "massa",
        "Se o pedido já tem conversa, as mensagens passam para ela de vez, e o pedido ligado não troca mais; confira o número.",
    ),
    "POST /api/atendimento/email/envios/{job_id}/resolver": (
        "massa",
        "A decisão é definitiva: se disser que não saiu e tinha saído, a equipe responde de novo e o cliente recebe dois e-mails; confira no Tuta antes.",
    ),
    "POST /api/atendimento/email/lixeira-lote": (
        "massa",
        "Tira até 100 conversas da caixa de uma vez; confira a lista, porque pode ter cliente esperando resposta.",
    ),
    "POST /api/atendimento/email/marcar-todos-lidos": (
        "massa",
        "Some com o aviso de não lido da fila inteira para a equipe e não há botão para desfazer.",
    ),
    "POST /api/atendimento/email/reprocessar": (
        "massa",
        "Refaz a distribuição de até 500 e-mails de uma vez; use só depois de corrigir o cadastro das lojas.",
    ),
    "POST /api/atendimento/fatos": (
        "fora",
        "O que for escrito aqui a IA passa a afirmar aos clientes; só crie o que for verdade confirmada, de preferência com ativo=false.",
    ),
    "POST /api/atendimento/fatos/{fato_id}/aprovar": (
        "fora",
        "Aprovar libera a IA a dizer isso aos clientes; confira se a informação está certa antes.",
    ),
    "POST /api/atendimento/fatos/{fato_id}/reprovar": (
        "fora",
        "Se o fato já estava valendo, a IA deixa de dizer isso aos clientes na hora; leia o texto e veja se ele está ativo antes.",
    ),
    "POST /api/atendimento/mensagens/{mensagem_id}/apagar": (
        "loja",
        "Apaga a mensagem na Shopee para o comprador e não dá para desfazer; a conversa volta para a fila.",
    ),
    "POST /api/atendimento/mensagens/{mensagem_id}/conferir": (
        "massa",
        "Se disser que não saiu e saiu, o cliente pode receber duas vezes; se disser que saiu e não saiu, ele fica sem resposta. Veja na plataforma antes.",
    ),
    "POST /api/atendimento/modelos": (
        "fora",
        "A equipe usa esse texto com os clientes e a IA também pode usar; só crie com informação confirmada, de preferência com ativo=false.",
    ),
    "POST /api/atendimento/pedidos/{numero_bling}/troca": (
        "fiscal",
        "Troca o produto do pedido no Bling e a nota sai sozinha em poucos minutos: confira pedido e produto antes.",
    ),
    "POST /api/atendimento/pedidos/{numero_bling}/troca/oferta": (
        "fora",
        "O cliente recebe a oferta de troca na hora: confira texto, produto e pedido.",
    ),
    "POST /api/atendimento/pedidos/{numero_bling}/troca/previa": (
        "massa",
        "Só consulta, não troca nada, mas lê o Bling e a Shopee na hora e gasta o limite deles: peça uma vez por pedido.",
    ),
    "POST /api/atendimento/rascunhos/{rascunho_id}/avaliacao": (
        "fora",
        "Ensina a IA: a nota e a correção passam a valer nas respostas a outros clientes de toda a plataforma; só avalie com certeza.",
    ),
    "POST /api/atendimento/regras": (
        "fora",
        "A regra passa a valer para o que a IA responde sozinha aos clientes; crie desligada, releia o texto e só ligue se o pedido mandar.",
    ),
    "POST /api/atendimento/sincronizar": (
        "massa",
        "Lê na hora as conversas de todas as lojas e gasta o limite delas; a leitura já roda sozinha a cada 2 minutos, então não repita.",
    ),
    "POST /api/atendimento/transcrever": (
        "fora",
        "Manda o áudio para um serviço de fora e cada envio é pago; não envie áudio com dado de cliente.",
    ),
    "POST /api/atendimento/trocas/{troca_id}/retomar": (
        "fiscal",
        "Continua uma troca parada: muda o pedido no Bling e libera a nota. Veja antes por que parou.",
    ),
    "POST /api/atendimento/zap/contas/{conta_ref}/inscrever": (
        "fora",
        "Muda na Meta quem recebe as mensagens dessa conta do WhatsApp; confira a conta antes.",
    ),
    "POST /api/atendimento/zap/contatos/apagar-por-telefone": (
        "apaga",
        "Apaga para sempre as conversas desse telefone em todos os números; confira o telefone dígito por dígito.",
    ),
    "POST /api/atendimento/zap/contatos/{contato_ref}/apagar": (
        "apaga",
        "Apaga para sempre toda a conversa desse cliente; só quando o cliente pediu a exclusão dos dados.",
    ),
    "POST /api/atendimento/zap/eventos/reprocessar": (
        "massa",
        "Reprocessa todos os eventos parados de uma vez; descubra antes por que pararam.",
    ),
    "POST /api/atendimento/zap/numeros": (
        "massa",
        "Liga o número ao Atendimento: as mensagens paradas dele entram na caixa, e não há como excluir o número depois. Confira número, conta e marca.",
    ),
    "POST /api/atendimento/zap/numeros/pausar-todos": (
        "massa",
        "Para o envio de mensagens de todos os números do WhatsApp; é botão de emergência e cada número tem de ser religado.",
    ),
    "POST /api/atendimento/zap/numeros/{linha_id}/foto": (
        "fora",
        "Publica a foto de perfil que os clientes veem no WhatsApp.",
    ),
    "POST /api/atendimento/zap/numeros/{linha_id}/simbolo": (
        "fora",
        "Pode trocar a foto que os clientes veem no WhatsApp; confira a imagem antes.",
    ),
    "POST /api/atendimento/zap/numeros/{numero_ref}/pausar": (
        "massa",
        "Este número para na hora de responder os clientes e só volta quando alguém religar o envio. Confira se é o número certo.",
    ),
    "POST /api/atendimento/zerar-nao-lidas": (
        "massa",
        "Zera os não lidos de todo mundo se for sem filtro, e conversa esperando resposta pode passar despercebida.",
    ),
    "POST /api/audit/findings/{finding_id}/fix-price": (
        "loja",
        "Muda o preço do anúncio na loja na hora: confira o valor.",
    ),
    "POST /api/audit/runs/{run_id}/fix-prices": (
        "loja",
        "Sem filtro muda o preço de todos os anúncios divergentes de uma vez: mande a lista escolhida.",
    ),
    "POST /api/cadastros/excluir-varios": (
        "apaga",
        "Apaga vários cadastros sem volta; rode antes com so_conferir e mostre a lista.",
    ),
    "POST /api/celulares/{celular_id}/encerrar": (
        "massa",
        "Derruba na hora a tela do celular de quem estiver usando, e só abre de novo com a senha extra; confira o celular e se tem alguém nele.",
    ),
    "POST /api/centros-custo/excluir-varios": (
        "apaga",
        "Apaga vários centros de custo sem volta; rode antes com so_conferir.",
    ),
    "POST /api/chamados": (
        "massa",
        "Só anota o caso, não abre nada na plataforma, e pode fazer o robô não abrir o dele; veja se o pedido já tem chamado.",
    ),
    "POST /api/chamados/atualizar": (
        "fora",
        "Relê todos os chamados e pode responder sozinho à Shopee e à TikTok; o sistema já faz isso de hora em hora.",
    ),
    "POST /api/chamados/emails/{message_id}/ligar": (
        "massa",
        "Prende o e-mail a esse chamado e não há botão para desligar; confira se a loja, o pedido e o cliente são os mesmos.",
    ),
    "POST /api/chamados/excluir-varios": (
        "loja",
        "Apaga vários chamados sem volta e mexe no Bling: rode primeiro com so_conferir e mostre a lista.",
    ),
    "POST /api/chamados/ia/regras": (
        "fora",
        "A regra já nasce ligada e a IA passa a segui-la nos chamados de verdade; releia o texto antes e avise no fim o que ela passou a fazer.",
    ),
    "POST /api/chamados/ia/regras/ativar-varios": (
        "massa",
        "A IA passa a seguir todas essas regras nos chamados de verdade: leia cada regra antes de ativar.",
    ),
    "POST /api/chamados/ia/regras/desativar-varios": (
        "massa",
        "A IA deixa de seguir essas regras na hora e pode responder diferente nos chamados: anote quais desligou.",
    ),
    "POST /api/chamados/ia/regras/excluir-varios": (
        "apaga",
        "Apaga várias regras da IA de uma vez e sem volta: prefira desativar e confira a lista antes.",
    ),
    "POST /api/chamados/{chamado_id}/alterar-status-bling": (
        "loja",
        "Muda o pedido no Bling de verdade; a situação errada pode soltar nota ou parar o envio.",
    ),
    "POST /api/chamados/{chamado_id}/anexos-auto": (
        "fora",
        "Essa foto passa a ir para a plataforma em toda réplica automática do chamado.",
    ),
    "POST /api/chamados/{chamado_id}/excluir": (
        "loja",
        "Mexe no pedido e no estoque do Bling e apaga o histórico sem volta; veja antes a prévia de exclusão.",
    ),
    "POST /api/chamados/{chamado_id}/instrucao": (
        "fora",
        "O robô vai agir na plataforma com base no que você escrever: seja exato.",
    ),
    "POST /api/chamados/{chamado_id}/juridico": (
        "fora",
        "Avisa o jurídico no Threema e cria um link que abre o caso sem senha.",
    ),
    "POST /api/chamados/{chamado_id}/mensagens": (
        "fora",
        "A plataforma recebe como resposta oficial da loja, sem volta: confira o texto.",
    ),
    "POST /api/chamados/{chamado_id}/reler": (
        "fora",
        "Não é só leitura: se a plataforma estiver pedindo prova ou resposta, o sistema responde sozinho.",
    ),
    "POST /api/chamados/{chamado_id}/resolver": (
        "loja",
        "Fecha o caso e pode mudar o pedido no Bling e lançar reembolso: confira situação e valor.",
    ),
    "POST /api/chamados/{chamado_id}/revisao": (
        "massa",
        "Fixo ou Encerrar tira o caso dos lembretes da IA e ele pode perder prazo; a marca vale para todos os pedidos do caso.",
    ),
    "POST /api/comissao/financeiro/lancar": (
        "financeiro",
        "Cria a conta a pagar da comissão de cada equipe e congela o mês; só com pedido do Eduardo, conferindo pendências, estorno e valor.",
    ),
    "POST /api/companies": (
        "fiscal",
        "CNPJ, razão social e IE daqui saem nas notas, e o IP é o do navegador das contas; confira tudo e veja se a empresa já não existe.",
    ),
    "POST /api/companies/excluir-varios": (
        "apaga",
        "Apaga várias empresas de vez, sem volta: rode antes com so_conferir e confira a lista, nome por nome, com o pedido.",
    ),
    "POST /api/conciliacao/amazon/upload": (
        "massa",
        "Importa centenas de lançamentos e recalcula a loja: confira se o arquivo é da conta certa.",
    ),
    "POST /api/conciliacao/carga-inicial": (
        "massa",
        "Pode recarregar a conciliação de todas as lojas e gastar o limite da fatura do Mercado Livre.",
    ),
    "POST /api/conciliacao/dias/{dia}/fechar": (
        "massa",
        "Diz que o extrato do dia foi conferido e trava as linhas dele; o robô já fecha sozinho o dia que bate, então veja antes por que este não fechou.",
    ),
    "POST /api/conciliacao/dias/{dia}/reabrir": (
        "massa",
        "Depois de reaberto à mão, o robô não fecha mais esse dia: alguém tem de conferir e fechar de novo.",
    ),
    "POST /api/conciliacao/lojas/{conta}/buscar-transacoes": (
        "massa",
        "Manda o robô abrir a loja e recarregar as transações; não peça várias vezes seguidas.",
    ),
    "POST /api/conciliacao/lojas/{conta}/sincronizar": (
        "massa",
        "Recalcula a loja inteira e ocupa o limite de leitura; espere terminar antes de pedir de novo.",
    ),
    "POST /api/conciliacao/rateios": (
        "massa",
        "Divide a despesa entre vários pedidos, muda o lucro de cada um e recalcula a loja; faça a prévia antes e confira a lista e a soma.",
    ),
    "POST /api/conciliacao/rateios/{rateio_id}/desfazer": (
        "massa",
        "Tira a despesa dos pedidos e muda de novo o lucro de todos eles; se a linha ficar sem destino num dia fechado, o dia reabre.",
    ),
    "POST /api/conciliacao/sonda/extrato/pedir": (
        "loja",
        "Grava configuração de relatório na conta do Mercado Pago da loja; não mexe em dinheiro, mas não repita à toa.",
    ),
    "POST /api/denuncia/casos/criar": (
        "massa",
        "Cria muitos casos de denúncia de uma vez e ocupa o robô do Mac mini: confira a lista de lojas.",
    ),
    "POST /api/denuncia/casos/{caso_id}/anexos": (
        "fora",
        "A prova vai para o robô do Mac mini e o MEGA, pode seguir na pasta do advogado e não dá para apagar daqui; confira o caso e o arquivo.",
    ),
    "POST /api/denuncia/casos/{caso_id}/enviar": (
        "fora",
        "Manda um e-mail de verdade para o advogado com a pasta do caso: não tem como desfazer, confira a pasta antes.",
    ),
    "POST /api/denuncia/casos/{caso_id}/excluir": (
        "apaga",
        "Tira o caso da lista e o Mac mini o marca como excluído; o DaVinci não tem botão para trazer de volta. Confira o número do caso.",
    ),
    "POST /api/denuncia/casos/{caso_id}/pasta": (
        "massa",
        "O robô do Mac mini monta o dossiê agora (até 30 minutos). Nada é enviado, mas esta pasta nova passa a ser a que vai ao advogado.",
    ),
    "POST /api/denuncia/casos/{caso_id}/principal": (
        "massa",
        "Muda o anúncio que vai na lista de compra de prova e na pasta do advogado; depois da compra não dá mais para trocar.",
    ),
    "POST /api/denuncia/relatorios/{dia}/threema/teste": (
        "fora",
        "Apesar do nome teste, manda mensagem de verdade no Threema.",
    ),
    "POST /api/denuncia/robo/automatico": (
        "fora",
        "Ligado, o robô passa a denunciar sozinho todo dia em nome da empresa: só com ordem do dono.",
    ),
    "POST /api/denuncia/robo/ocorrencias/tratar": (
        "massa",
        "Some da lista, cala o aviso por 3 dias e o robô anota o problema como resolvido; só marque depois de resolver de verdade.",
    ),
    "POST /api/denuncia/robo/passo": (
        "fora",
        "Faz o robô denunciar anúncios ou protocolar na Anatel agora, em nome da empresa, e não dá para voltar atrás.",
    ),
    "POST /api/devolucoes-painel/{pedido_bling}/abrir-chamado": (
        "fora",
        "Sim manda contestação para a plataforma e não volta; Não encerra o chamado sem contestar e pode perder o prazo.",
    ),
    "POST /api/devolucoes-painel/{pedido_bling}/chamado/decisao": (
        "fora",
        "O texto vai para a plataforma ou para o comprador e não dá para apagar; leia a prévia antes.",
    ),
    "POST /api/devolucoes-painel/{pedido_bling}/instrucao": (
        "fora",
        "A instrução vira ação da IA na plataforma; escreva com clareza e só com o que o dono pediu.",
    ),
    "POST /api/devolucoes-painel/{pedido_bling}/resolver": (
        "loja",
        "Com a situação preenchida muda o pedido no Bling de verdade; confira o número do pedido e a situação.",
    ),
    "POST /api/devolutions": (
        "fora",
        "Registrar devolução mexe no Bling, no estoque e pode abrir chamado e escrever ao comprador; só com o produto conferido na mão.",
    ),
    "POST /api/devolutions/acompanhamento/{pedido_bling}/video/solicitar": (
        "apaga",
        "Pede o vídeo à equipe e apaga o link antigo, se houver; guarde o link antes.",
    ),
    "POST /api/devolutions/backfill-addresses": (
        "massa",
        "Regrava endereço de até 200 pedidos e gasta consultas do Bling; não rode em horário de movimento.",
    ),
    "POST /api/devolutions/pedido/{pedido_bling}/situacao-bling": (
        "loja",
        "Muda o pedido no Bling e pode mexer com estoque e nota; confira número e situação.",
    ),
    "POST /api/devolutions/remover-lancamentos": (
        "loja",
        "Apaga até 1.000 devoluções e estorna estoque no Bling de uma vez; use so_conferir antes e mostre a lista.",
    ),
    "POST /api/devolutions/stock-correction": (
        "loja",
        "Soma estoque de verdade no Bling e pode criar produto; confira SKU, tag e quantidade, e nunca repita a chamada.",
    ),
    "POST /api/devolutions/{devolution_id}/anexos": (
        "fora",
        "A foto pode disparar o chamado na plataforma na hora; confira se é a foto certa do pedido certo.",
    ),
    "POST /api/devolutions/{devolution_id}/estoque/ja-entrou": (
        "loja",
        "Só use depois de ver no Bling que o estoque já entrou; se não entrou, a peça some da conta.",
    ),
    "POST /api/devolutions/{devolution_id}/estoque/tentar-de-novo": (
        "loja",
        "Se o primeiro lançamento entrou, este dobra o estoque; confira no Bling antes.",
    ),
    "POST /api/devolutions/{devolution_id}/senha/pedir-de-novo": (
        "fora",
        "Manda mensagem de verdade ao comprador; não repita várias vezes.",
    ),
    "POST /api/email-padroes/{padrao_id}/enviar-teste": (
        "fora",
        "Manda um e-mail de verdade; confira o endereço, porque não dá para cancelar depois.",
    ),
    "POST /api/equipes": (
        "massa",
        "A equipe aparece na hora nos filtros e avisos de todos e o número não volta atrás; veja antes se ela já existe com outro nome.",
    ),
    "POST /api/estoque/atualizar-bling": (
        "estoque",
        "Regrava o saldo de todos os produtos ativos, demora e pesa no Bling: rode uma vez e espere terminar.",
    ),
    "POST /api/estoque/check": (
        "massa",
        "Com section=envio, marca o dia como conferido (desmarcar volta a contar pelos produtos); com section=estoque, só marque o que foi contado de verdade.",
    ),
    "POST /api/estoque/check/lote": (
        "massa",
        "Marca muitos produtos como conferidos sem ninguém ter contado: só use se a contagem foi feita.",
    ),
    "POST /api/estoque/conferencia/financeiro/lancar": (
        "massa",
        "Cria contas a pagar e marca os pedidos dos dias como pagos: rode a prévia antes e confira período e valor.",
    ),
    "POST /api/estoque/entradas": (
        "loja",
        "Lança entrada de estoque direto no Bling; confira produto, depósito e quantidade e nunca repita sem conferir se a primeira entrou.",
    ),
    "POST /api/estoque/pedidos/chamados-atraso": (
        "fora",
        "Abre chamados de atraso em várias lojas de uma vez: rode a rota de preview antes e confira a lista.",
    ),
    "POST /api/estoque/pedidos/etiquetas": (
        "massa",
        "Marca todas as etiquetas do lote como impressas e o armazém pode achar que já saíram: só use para imprimir de verdade.",
    ),
    "POST /api/estoque/pedidos/previsoes/impressas": (
        "massa",
        "Marca a previsão de todos os pedidos da lista como impressa e não há como desmarcar; só use depois que o papel saiu de verdade.",
    ),
    "POST /api/estoque/pedidos/{pedido_bling}/abrir-chamado": (
        "fora",
        "Abre um chamado de verdade no Mercado Livre pela conta da loja: confira o pedido e o motivo antes.",
    ),
    "POST /api/estoque/saidas": (
        "loja",
        "Baixa o estoque de verdade no Bling; confira código, armazém e quantidade e, se ficar sem confirmação, não repita sem olhar o saldo.",
    ),
    "POST /api/estoque/sync-stocks": (
        "estoque",
        "Regrava o saldo de todos os produtos do filtro e gasta o limite do Bling: não repita em seguida.",
    ),
    "POST /api/estoque/transferencias": (
        "loja",
        "Move estoque de verdade no Bling; rode antes o /conferir e mostre origem, destino e quantidade.",
    ),
    "POST /api/estoque/transferencias/conferir": (
        "massa",
        "Só confere, não transfere nada, mas lê o saldo no Bling na hora e gasta o limite dele: mande todas as linhas de uma vez.",
    ),
    "POST /api/estoque/transferencias/linhas/{linha_id}/resolver": (
        "loja",
        "Tentar de novo pode dobrar o lançamento; confira o saldo no Bling antes.",
    ),
    "POST /api/estoque/videos-pendentes/{pedido_bling}": (
        "massa",
        "O link vira prova na disputa com a plataforma; só mande o vídeo certo, e não diga que não tem sem perguntar.",
    ),
    "POST /api/financeiro/agentes/{papel}": (
        "financeiro",
        "Cria fornecedor ou cliente do financeiro; confira se ele já não existe com outro nome.",
    ),
    "POST /api/financeiro/agente-modelos/{papel}/excluir-varios": (
        "apaga",
        "Apaga vários modelos sem volta; rode antes com so_conferir.",
    ),
    "POST /api/financeiro/agentes/{papel}/excluir-varios": (
        "apaga",
        "Apaga vários cadastros com dados bancários de uma vez e não tem volta; mostre a lista antes.",
    ),
    "POST /api/financeiro/parceiro-modelos/excluir-varios": (
        "apaga",
        "Apaga várias categorias de parceiro sem volta (só sai a que nenhum parceiro usar); rode"
        " antes com so_conferir.",
    ),
    "POST /api/financeiro/parceiros": (
        "financeiro",
        "Cria parceiro do financeiro; confira se ele já não existe com outro nome. Pix e conta bancária só o Eduardo.",
    ),
    "POST /api/financeiro/parceiros/excluir-varios": (
        "apaga",
        "Apaga vários parceiros com dados bancários de uma vez e não tem volta; rode antes com so_conferir e mostre a lista.",
    ),
    # M-1093: incluir categoria financeira pode, com aviso (alterar e excluir estão em BLOQUEADAS).
    "POST /api/financeiro/categorias": (
        "financeiro",
        "Cria categoria financeira; confira na lista se ela já não existe com outro nome ou em outro grupo.",
    ),
    # M-1115: incluir grupo e tipo da categoria pode, com aviso (alterar e excluir estão em BLOQUEADAS).
    "POST /api/financeiro/categoria-grupos": (
        "financeiro",
        "Cria grupo de categoria financeira; confira na lista se ele já não existe com outro nome.",
    ),
    "POST /api/financeiro/categoria-tipos": (
        "financeiro",
        "Cria tipo de categoria financeira; o Aparece em decide em que aba (Pagar, Receber) as categorias dele podem ser escolhidas, e o efeito no lucro vale para o balancete. Confira na lista se ele já não existe com outro nome.",
    ),
    "POST /api/financeiro/consorcio/excluir-varios": (
        "apaga",
        "Apaga vários consórcios sem volta: rode antes com so_conferir e mostre a lista.",
    ),
    "POST /api/financeiro/contas/{tipo}": (
        "financeiro",
        "Lança uma conta a pagar ou a receber; confira se ela já não existe.",
    ),
    "POST /api/financeiro/contas/{tipo}/excluir-varios": (
        "apaga",
        "Apaga várias contas do financeiro sem volta; mostre a lista e o total antes.",
    ),
    "POST /api/financeiro/dnp/produtos/{row_id}/foto": (
        "apaga",
        "Se o produto já tem foto, a nova entra no lugar e a antiga some de vez; baixe a antiga antes.",
    ),
    "POST /api/financeiro/simulacao/{row_id}/anexar-lote": (
        "apaga",
        "Troca o PDF da simulação que já estava no lote pelo de agora, e o antigo não volta; baixe o antigo na Importação antes.",
    ),
    "POST /api/financeiro/suprimentos": (
        "massa",
        "Criar o certificado com garantia muda a garantia de todos os produtos informados: confira os SKUs.",
    ),
    "POST /api/financeiro/suprimentos/anatel/sincronizar": (
        "massa",
        "Relê e regrava todos os certificados da Anatel: rode uma vez e espere terminar.",
    ),
    "POST /api/financeiro/suprimentos/excluir-varios": (
        "apaga",
        "Apaga vários certificados e PDFs sem volta: rode antes com so_conferir e mostre a lista.",
    ),
    "POST /api/financeiro/suprimentos/inmetro/sincronizar": (
        "massa",
        "Relê e regrava todos os certificados do Inmetro: rode uma vez e espere terminar.",
    ),
    "POST /api/financeiro/suprimentos/{row_id}/pdf": (
        "apaga",
        "Se o certificado já tem PDF, o novo entra no lugar e o antigo some de vez; baixe o antigo antes e confira a linha.",
    ),
    "POST /api/flex/emergencia": (
        "loja",
        "Só administrador. O Flex de todas as tags fica desligado até ser ligado de novo em Estoque › Anúncios › Flex (e desliga também as contas do Flex sem tag): só em emergência e com ordem do dono.",
    ),
    "POST /api/flex/pedidos/{bling_id}/acertado": (
        "estoque",
        "Só marque depois de acertar o estoque deste pedido no Bling, senão o saldo do Flex fica maior do que existe.",
    ),
    "POST /api/flex/sincronizar": (
        "loja",
        "Roda o robô do Flex agora em todas as contas liberadas e pode ligar ou desligar Flex em muitos anúncios.",
    ),
    "POST /api/flex/tag-por-conta/{integration_id}/liberar": (
        "loja",
        "Com confirmar, o robô passa a ligar e desligar Flex nesta conta: chame antes sem confirmar e mostre quantos anúncios mudariam.",
    ),
    "POST /api/garantias/sac/{sac_id}/confirmar": (
        "massa",
        "Aciona a garantia e não há como desconfirmar nem mudar o caso de garantia depois; confira o pedido e o prazo antes.",
    ),
    "POST /api/garantias/sac/{sac_id}/laudo/gerar": (
        "massa",
        "Escreve um rascunho novo por cima do laudo do caso; leia o que já está lá antes e não refaça o que a equipe salvou.",
    ),
    "POST /api/garantias/sac/{sac_id}/vincular": (
        "financeiro",
        "Leva o custo do caso para o reembolso do pedido dessa garantia e junta a conversa a ela; confira se é a compra certa.",
    ),
    "POST /api/garantias/{garantia_id}/atendimentos": (
        "massa",
        "Fica para sempre no histórico da garantia, sem editar nem apagar; confira a conversa, as mensagens e a solução antes.",
    ),
    "POST /api/imobilizado/transferir": (
        "massa",
        "Muda o responsável de todos os bens da pessoa de uma vez; para um bem só, edite o bem.",
    ),
    "POST /api/imobilizado/{item_id}/baixa": (
        "apaga",
        "A baixa é definitiva: o bem nunca mais pode ser mudado; confirme qual é o item.",
    ),
    "POST /api/importacao/kit/mark/{mark_id}/resync": (
        "loja",
        "Manda criar o kit no Bling outra vez; confira antes se ele já não existe lá.",
    ),
    "POST /api/importacao/kit/mark/{mark_id}/resync-pricing": (
        "loja",
        "Põe o código do kit numa linha da Tabela de Preços, nova ou que já existe, e é dela que sai o preço da loja; confira depois em qual entrou.",
    ),
    "POST /api/importacao/kit/variations": (
        "massa",
        "Cria uma coluna nova na aba Kit para todos os produtos e não há botão para apagar depois; confira o código e o nome antes.",
    ),
    "POST /api/importacao/lote_ajuste": (
        "financeiro",
        "Soma na hora no frete a pagar da transportadora, e repetir lança em dobro; confira valor, lote e transportadora.",
    ),
    "POST /api/importacao/lotes/{lote_id}/di": (
        "apaga",
        "O PDF novo entra no lugar do que já estava no lote, e o antigo some; baixe uma cópia antes e confira se é o lote certo.",
    ),
    # M-1108/M-1109 (18/12/2026): a DUIMP lança em Contas › Pagar (não vai mais ao Bling).
    "POST /api/importacao/lotes/{lote_id}/di-pagamento": (
        "financeiro",
        "Lança as contas a pagar da DUIMP em Contas › Pagar, no nome do parceiro escolhido, e o lote fica lançado (não lança de novo); confira o parceiro, o valor total, as parcelas e o 1º vencimento com o pedido.",
    ),
    "POST /api/importacao/lotes/{lote_id}/fechar": (
        "estoque",
        "Soma a importação inteira no estoque de venda e cria as contas; só feche quando a mercadoria chegou e foi contada.",
    ),
    "POST /api/importacao/lotes/{lote_id}/fechar/retentar": (
        "estoque",
        "Soma no estoque o que faltou do lote; confira antes quais partes já entraram.",
    ),
    "POST /api/importacao/lotes/{lote_id}/simulacao": (
        "apaga",
        "O PDF novo entra no lugar do que já estava no lote, e o antigo some; baixe uma cópia antes e confira se é o lote certo.",
    ),
    "POST /api/importacao/products/{row_id}/sync-bling": (
        "loja",
        "Cria produto novo no Bling de verdade; confira código e nome para não duplicar.",
    ),
    "POST /api/importacao/resumo": (
        "financeiro",
        "Soma no total de pagamentos da importação, e repetir lança em dobro; confira se o lote já não lançou essa linha ao fechar.",
    ),
    "POST /api/informar/{contexto}/enviar": (
        "fora",
        "Manda Threema para a equipe na hora e não dá para desfazer; em 'margem' pode sair uma mensagem por pedido.",
    ),
    "POST /api/integrations": (
        "loja",
        "Cria a ligação com uma loja; a chave dela quem põe é o Eduardo.",
    ),
    "POST /api/integrations/excluir-varios": (
        "apaga",
        "Pode desligar todas as lojas de uma vez, sem volta; nunca sem o dono conferir a lista.",
    ),
    "POST /api/integrations/{integration_id}/test": (
        "massa",
        "Só testa, não muda nada na loja, mas pode renovar a chave guardada e grava se a conta está boa ou com erro; teste uma por vez e não repita.",
    ),
    "POST /api/jobs/auto-import-link": (
        "massa",
        "Importa e vincula muitos anúncios de uma vez; não repita enquanto outro estiver rodando.",
    ),
    "POST /api/jobs/auto-link": (
        "massa",
        "Cria vínculos em massa; vínculo errado leva estoque e preço para o anúncio errado.",
    ),
    "POST /api/jobs/backfill-ml-stock": (
        "massa",
        "Regrava muitos vínculos do Mercado Livre de uma vez; não envia nada à loja.",
    ),
    "POST /api/jobs/refresh-bling-stock": (
        "estoque",
        "Troca o estoque do DaVinci pelo do Bling em massa, e os dois não batem hoje. Não rode sem o dono.",
    ),
    "POST /api/jobs/sync-all": (
        "loja",
        "Manda estoque para todos os anúncios de todas as contas; estoque errado aqui vira venda sem produto.",
    ),
    "POST /api/juridico/atualizar": (
        "massa",
        "Manda o robô do Mac mini abrir o Jusbrasil com o login da empresa para ler todos os processos; só aceita um pedido a cada 2 horas, não insista.",
    ),
    "POST /api/juridico/leituras": (
        "massa",
        "Só registra que o Diário foi lido, não lê nada: registro sem leitura de verdade cala o aviso de que o Diário não foi lido hoje.",
    ),
    "POST /api/juridico/processos/excluir-varios": (
        "apaga",
        "Apaga vários processos com o histórico, sem volta: rode antes com so_conferir e mostre a lista.",
    ),
    "POST /api/juridico/processos/{processo_id}/atualizar": (
        "massa",
        "Manda o robô do Mac mini abrir o Jusbrasil com o login da empresa para ler este processo; só aceita um pedido a cada 30 minutos.",
    ),
    "POST /api/juridico/processos/{processo_id}/diario": (
        "massa",
        "Grava como publicação oficial do Diário tudo o que você mandar; só use com o que veio do Diário e confira o número do processo.",
    ),
    "POST /api/logistica": (
        "loja",
        "O robô passa a seguir este caso e em até 5 minutos pode mudar o pedido no Bling, abrir chamado e mandar Threema. Veja antes se o pedido já não está lá.",
    ),
    "POST /api/logistica/17track/register": (
        "massa",
        "Gasta a cota do 17track com todos os rastreios pendentes; não rode repetido.",
    ),
    "POST /api/logistica/17track/sonda-temu": (
        "fora",
        "Manda CPF de comprador para um serviço de fora e gasta crédito; só com ordem do dono.",
    ),
    "POST /api/logistica/agent/comandos/{comando_id}/resultado": (
        "fora",
        "Rota só do robô: um resultado inventado manda Threema e dá como feito o que não foi; não chame.",
    ),
    "POST /api/logistica/agent/heartbeat": (
        "massa",
        "Rota só do robô: um sinal de vida falso esconde da equipe que o robô do Melhor Envio parou, e a suspensão de entrega fica na fila; não chame.",
    ),
    "POST /api/logistica/agent/lease": (
        "massa",
        "Rota só do robô: chamar à mão tira tarefas dele por 30 minutos (suspensão de entrega, recado ao comprador); não chame.",
    ),
    "POST /api/logistica/excluir-varios": (
        "apaga",
        "Apaga vários casos sem volta; rode antes com so_conferir e mostre a lista.",
    ),
    "POST /api/logistica/mensagens-cliente/{evento}/enviar-agora": (
        "fora",
        "Manda e-mail para o cliente de verdade e não dá para desfazer; confira o pedido e o texto.",
    ),
    "POST /api/logistica/mensagens-cliente/{evento}/teste": (
        "fora",
        "Manda um e-mail de verdade para o endereço informado; use só endereço da casa, nunca o do cliente.",
    ),
    "POST /api/logistica/recarregar": (
        "fora",
        "Não é só atualizar a tela: abre chamados, manda Threema e muda pedidos no Bling; já roda sozinho a cada 5 minutos, então quase nunca precisa.",
    ),
    "POST /api/logistica/status": (
        "fora",
        "Cria uma regra que age sozinha em todos os pedidos que casarem, em até 5 minutos; confira plataforma, status e ações antes.",
    ),
    "POST /api/logistica/status/excluir-varios": (
        "apaga",
        "Apaga várias regras sem volta; rode antes com so_conferir.",
    ),
    "POST /api/logistica/status/{status_id}/anexos": (
        "fora",
        "A imagem passa a ir junto nos chamados que esta regra abrir sozinha nas plataformas, e pode juntar duas regras iguais numa só; confira a regra.",
    ),
    "POST /api/logistica/status/{status_id}/enviar-threema": (
        "fora",
        "Manda Threema para as pessoas da regra na hora; confira quem recebe.",
    ),
    "POST /api/logistica/tracken/resultado": (
        "fora",
        "Rota do robô: uma leitura errada pode mandar mensagem a clientes reais; não chame à mão.",
    ),
    "POST /api/logistica/{logistica_id}/alterar-status-bling": (
        "loja",
        "Muda a situação do pedido no Bling, o que pode soltar ou segurar outras rotinas; veja a prévia e não use forcar.",
    ),
    "POST /api/logistica/{logistica_id}/atualizar-rastreio": (
        "fora",
        "Pode gastar um crédito do 17track e mandar Threema se houver problema grave; não repita em seguida.",
    ),
    "POST /api/logistica/{logistica_id}/enviar-chamado": (
        "fora",
        "Abre uma reclamação de verdade no Mercado Livre; veja se já não há chamado aberto.",
    ),
    "POST /api/logistica/{logistica_id}/enviar-threema": (
        "fora",
        "Manda Threema sobre o pedido na hora; veja se o aviso já não saiu.",
    ),
    "POST /api/logistica/{logistica_id}/flex-nao-entregue": (
        "fora",
        "Manda mensagem ao cliente e abre chamado; confira na prévia (GET) se o pedido não foi entregue mesmo.",
    ),
    "POST /api/logistica/{logistica_id}/melhor-envio/abrir": (
        "fora",
        "Abre um atendimento real no Melhor Envio; confira o motivo e se já não existe um aberto.",
    ),
    "POST /api/logistica/{logistica_id}/mensagem-bling": (
        "loja",
        "Escreve no pedido dentro do Bling; veja a prévia antes.",
    ),
    "POST /api/logistica/{logistica_id}/suspender-entrega": (
        "loja",
        "O pacote volta e não dá para desfazer, e o frete não é devolvido; só se o cliente desistiu mesmo.",
    ),
    "POST /api/mail/mailboxes/{mailbox_id}/send": (
        "fora",
        "O e-mail sai de verdade em nome da empresa; confirme destinatários, texto e anexos antes.",
    ),
    "POST /api/mail/messages/{message_id}/reply": (
        "fora",
        "O e-mail sai de verdade e não volta; releia o texto e confira o destinatário antes.",
    ),
    "POST /api/mail/outbox/{job_id}/resolve": (
        "massa",
        "É definitivo: dizer que não saiu libera outra resposta e o cliente pode receber duas. Só use com o envio conferido no Tuta.",
    ),
    "POST /api/marcas": (
        "massa",
        "Cria uma marca que passa a aparecer nas telas e no atendimento.",
    ),
    "POST /api/marcas/ativar-varios": (
        "massa",
        "Volta várias marcas de uma vez; confira se alguma foi desligada de propósito.",
    ),
    "POST /api/marcas/excluir-varios": (
        "apaga",
        "Apaga várias marcas com senhas e e-mails, sem volta; use so_conferir e mostre a lista.",
    ),
    "POST /api/marcas/inativar-varios": (
        "massa",
        "Some com várias marcas das telas e do atendimento; confira a lista (dá para ativar de novo).",
    ),
    "POST /api/marcas/{marca_id}/logo": (
        "fora",
        "Troca a foto que os clientes veem no WhatsApp da marca.",
    ),
    "POST /api/margens/marketplace/buscar-saldo": (
        "massa",
        "Busca o saldo de até 300 pedidos de uma vez e gasta limite das plataformas; peça só o necessário.",
    ),
    "POST /api/margens/marketplace/refresh": (
        "fora",
        "Parece só atualizar a tela, mas segura pedidos no Bling e manda mensagem no Threema da equipe; não fique repetindo.",
    ),
    "POST /api/margens/marketplace/{bling_order_item_id}/sync-from-marketplace": (
        "loja",
        "Troca valor, taxa e frete do item no DaVinci pelos da plataforma: muda o faturamento e a margem, que decide se o pedido é segurado. Anote os antigos.",
    ),
    "POST /api/margens/marketplace/{bling_order_item_id}/sync-saldo-final": (
        "loja",
        "Muda o valor da venda na margem e pode aprovar o pedido sozinho no Bling.",
    ),
    "POST /api/marketing-insumos": (
        "financeiro",
        "Lança um insumo com valor e vencimento, e é essa data que avisa a hora de pagar. Confira se ele já não existe, porque o nome pode repetir.",
    ),
    "POST /api/marketing-insumos/excluir-varios": (
        "apaga",
        "Apaga vários insumos sem volta; o nome pode se repetir, então confira pelo vencimento.",
    ),
    "POST /api/marketing-tipos/excluir-varios": (
        "apaga",
        "Apaga vários tipos sem volta; rode antes com so_conferir.",
    ),
    "POST /api/marketing/conferencia-shopee/atualizar": (
        "massa",
        "Manda o robô abrir várias lojas para conferir; cada loja só pode ser aberta uma vez por dia.",
    ),
    "POST /api/marketing/conferencia-shopee/contas": (
        "massa",
        "A conta passa a entrar em todas as próximas conferências, e o robô vai ler essa loja sozinho; confira se é a loja certa.",
    ),
    "POST /api/marketing/conferencia-shopee/execucoes": (
        "massa",
        "Manda o robô abrir várias lojas para conferir; cada loja só pode ser aberta uma vez por dia.",
    ),
    "POST /api/marketing/conferencia-shopee/execucoes/{execucao_id}/cancelar": (
        "massa",
        "Para a conferência no meio; as lojas que faltam ficam sem leitura.",
    ),
    "POST /api/marketing/conferencia-shopee/execucoes/{execucao_id}/recalcular": (
        "massa",
        "Refaz o relatório pronto com a classificação de hoje dos produtos, e os números antigos se perdem; baixe o Excel antes.",
    ),
    "POST /api/marketing/creatives/{creative_id}/aprovar": (
        "fora",
        "Aprova o vídeo e manda o arquivo para a pasta do MEGA; a aprovação é de quem cuida do Marketing.",
    ),
    "POST /api/marketing/creatives/{creative_id}/arquivo": (
        "apaga",
        "O criativo volta para pendente e sai da fila do robô até ser aprovado de novo; arquivo com o mesmo nome substitui o antigo sem guardar cópia.",
    ),
    "POST /api/marketing/legendas": (
        "fora",
        "O texto entra no rodízio das próximas postagens das redes sociais.",
    ),
    "POST /api/marketing/legendas/excluir-varios": (
        "apaga",
        "Apaga várias legendas de uma vez; copie os textos antes.",
    ),
    "POST /api/marketing/lives": (
        "massa",
        "Cadastrar já põe o robô do Mac mini para gravar a live inteira; confira o link e se ela já não está na lista.",
    ),
    "POST /api/marketing/lives/excluir-varios": (
        "apaga",
        "Apaga várias lives do cadastro de uma vez.",
    ),
    "POST /api/marketing/lives/{live_id}/regravar": (
        "massa",
        "Põe a live de volta na fila do robô do Mac mini e apaga o erro anotado; corrija o link antes, senão ele falha de novo.",
    ),
    "POST /api/marketing/metricas/atualizar": (
        "massa",
        "Manda ler de novo os números dos vídeos da última semana em todas as redes; só aceita um pedido a cada 10 minutos, não repita.",
    ),
    "POST /api/marketing/personagens": (
        "fora",
        "O personagem já nasce ligado e aparece na hora para todas as agências no portal; confira nome, descrição e link do vídeo.",
    ),
    "POST /api/marketing/personagens/excluir-varios": (
        "apaga",
        "Apaga vários personagens com fotos e vozes.",
    ),
    "POST /api/marketing/personagens/requisicoes/{requisicao_id}/aprovar": (
        "fora",
        "A agência vê que foi aprovado; a aprovação é de quem cuida do Marketing.",
    ),
    "POST /api/marketing/personagens/requisicoes/{requisicao_id}/recusar": (
        "fora",
        "A agência lê o motivo da recusa; confira o texto.",
    ),
    "POST /api/marketing/personagens/{personagem_id}/arquivo": (
        "fora",
        "Todas as agências podem baixar essa foto ou voz, e arquivo com o mesmo nome substitui o antigo; só envie o que a empresa pode usar.",
    ),
    "POST /api/marketing/postagens": (
        "fora",
        "Publica vídeo nas redes sociais da marca, e sem horário marcado sai na hora; confira contas, vídeo e legenda.",
    ),
    "POST /api/marketing/postagens/{postagem_id}/retentar": (
        "fora",
        "Publica de novo um vídeo que falhou; olhe na rede social se ele já não saiu.",
    ),
    "POST /api/marketing/roteiros": (
        "fora",
        "Com texto escrito, o roteiro já aparece no portal da agência, e sem equipe_destino aparece para as duas; confira marca, texto e destino.",
    ),
    "POST /api/marketing/roteiros/excluir-varios": ("apaga", "Apaga vários roteiros de uma vez."),
    "POST /api/marketing/roteiros/requisicoes/{requisicao_id}/aprovar": (
        "fora",
        "Cria o roteiro para a agência; a aprovação é de quem cuida do Marketing.",
    ),
    "POST /api/marketing/roteiros/requisicoes/{requisicao_id}/recusar": (
        "fora",
        "A agência lê o motivo da recusa; confira o texto.",
    ),
    "POST /api/marketing/roteiros/{roteiro_id}/personagem": (
        "fora",
        "Muda o roteiro que a agência lê: o personagem, com fotos e voz, passa a aparecer nele; confira se é o certo.",
    ),
    "POST /api/marketing/roteiros/{roteiro_id}/referencia": (
        "fora",
        "A agência passa a ver e baixar essas imagens no portal, e arquivo com o mesmo nome substitui o antigo; não envie nada particular.",
    ),
    "POST /api/marketing/roteiros/{roteiro_id}/referencia/link": (
        "fora",
        "O link aparece na hora para a agência no portal, dentro do roteiro; confira se ele abre o produto certo.",
    ),
    "POST /api/marketing/seed": ("massa", "Cria dados de exemplo no Marketing: não use."),
    "POST /api/marketing/sync-all": (
        "massa",
        "Lê os anúncios pagos de todas as lojas de uma vez e gasta o limite delas; não repita em seguida.",
    ),
    "POST /api/marketing/sync-amazon-all": (
        "massa",
        "Lê os anúncios pagos de todas as contas da Amazon; não repita em seguida.",
    ),
    "POST /api/marketing/sync-amazon/{integration_id}": (
        "massa",
        "Pede o relatório de anúncios pagos desta conta à Amazon e regrava os números dela; pode demorar, não repita em seguida.",
    ),
    "POST /api/marketing/sync-ml-all": (
        "massa",
        "Lê os anúncios pagos de todas as contas do Mercado Livre; não repita em seguida.",
    ),
    "POST /api/marketing/sync-ml/{integration_id}": (
        "massa",
        "Regrava os últimos dias dos anúncios pagos desta conta e gasta o limite do Mercado Livre; não repita em seguida.",
    ),
    "POST /api/marketing/sync-shopee-all": (
        "massa",
        "Lê os anúncios pagos de todas as contas da Shopee; não repita em seguida.",
    ),
    "POST /api/marketing/sync-shopee/{integration_id}": (
        "massa",
        "Se bater no limite da Shopee, a leitura automática de anúncios pagos de todas as lojas para por cerca de 1 hora; não repita.",
    ),
    "POST /api/marketing/trigger-all": (
        "massa",
        "Roda a análise de anúncios pagos em todas as contas; hoje é só simulação.",
    ),
    "POST /api/marketing/trigger-cycle/{account_id}": (
        "massa",
        "Roda a análise de anúncios pagos desta conta; hoje é só simulação.",
    ),
    "POST /api/metrics/reset": (
        "apaga",
        "Zera os números de acompanhamento das integrações e o histórico deles não volta.",
    ),
    "POST /api/midias-dimensoes/upload": (
        "fora",
        "Deixa o arquivo público na internet para quem tiver o link; não suba nada com dados de cliente ou da empresa.",
    ),
    "POST /api/nf-cadastro/catalogo-mala": (
        "fiscal",
        "O valor e o NCM gravados aqui vão para a nota fiscal das malas; confira os números.",
    ),
    "POST /api/nf-cadastro/excluir-varios": (
        "fiscal",
        "Pode deixar várias lojas sem emitir nota ou etiqueta de uma vez e não tem volta.",
    ),
    "POST /api/nf-cadastro/faturadores": (
        "fiscal",
        "Cria um faturador: o percentual e o NCM daqui vão para as notas.",
    ),
    "POST /api/nf-cadastro/faturamento/conferir-frete/auto": (
        "massa",
        "Só consulta, mas cada produto do pedido gasta uma leitura do limite do Bling; faça um pedido por vez e não repita.",
    ),
    "POST /api/nf-cadastro/faturamento/conferir-frete/pedido": (
        "massa",
        "Só cota, não compra; cada produto do pedido gasta uma leitura do limite do Bling, então faça um pedido por vez e não repita.",
    ),
    "POST /api/nf-cadastro/faturamento/enfileirar": (
        "fiscal",
        "Manda emitir nota fiscal de verdade e pode mudar no Bling o pedido sem estoque; confira a lista de pedidos antes.",
    ),
    "POST /api/nf-cadastro/faturamento/gerar-planilha": (
        "fiscal",
        "Importar essa planilha no Bling gera nota, e o DaVinci não marca o pedido: se ele também for enfileirado, a nota sai em dobro.",
    ),
    "POST /api/nf/upload": (
        "fiscal",
        "Manda a nota para o Mercado Livre de verdade. Só com pedido claro do dono e XML conferido.",
    ),
    "POST /api/nf/upload-multiple": (
        "fiscal",
        "Manda várias notas para o Mercado Livre de uma vez. Só com pedido claro do dono e a lista conferida.",
    ),
    "POST /api/nfse/compras": (
        "fiscal",
        "Estes dados viram a nota fiscal: confira empresa, CFOP e valores.",
    ),
    "POST /api/nfse/compras/planilha": (
        "fiscal",
        "Importar essa planilha no Bling e também mandar o robô emitir gera nota em dobro.",
    ),
    "POST /api/nfse/compras/produtos": (
        "fiscal",
        "NCM ou CFOP errado faz a nota sair errada ou ser recusada.",
    ),
    "POST /api/nfse/compras/{pedido_id}/cancelar": (
        "fiscal",
        "Cancela só aqui dentro; se já existe nota, ela continua valendo no Bling.",
    ),
    "POST /api/nfse/compras/{pedido_id}/desfazer-nf": (
        "fiscal",
        "Só tira a anotação; a nota continua valendo no Bling e emitir de novo gera nota em dobro.",
    ),
    "POST /api/nfse/compras/{pedido_id}/emitir": (
        "fiscal",
        "A nota é emitida de verdade pelo robô; confira comprador, vendedor e valores antes.",
    ),
    "POST /api/nfse/compras/{pedido_id}/nf": (
        "fiscal",
        "Marca a compra como tendo nota; número ou chave errados atrapalham a contabilidade.",
    ),
    "POST /api/nfse/compras/{pedido_id}/parar-robo": (
        "fiscal",
        "Parar no meio não garante que a nota não saiu: olhe no Bling antes de emitir outra.",
    ),
    "POST /api/nfse/compras/{pedido_id}/reabrir": (
        "fiscal",
        "A compra volta a poder emitir nota; confira se já não existe nota dela.",
    ),
    "POST /api/nfse/compras/{pedido_id}/tirar-da-fila": (
        "fiscal",
        "A nota deixa de ser emitida até alguém mandar de novo.",
    ),
    "POST /api/nfse/emissoes/{emissao_id}/cancelar": (
        "fiscal",
        "Cancela a nota fiscal de verdade e não dá para desfazer; só se o pedido disser isso com clareza.",
    ),
    "POST /api/nfse/emissoes/{emissao_id}/enviar-email": (
        "fora",
        "Manda a nota por e-mail para o cliente; confira o endereço antes.",
    ),
    "POST /api/nfse/emissoes/{emissao_id}/reenviar": (
        "fiscal",
        "Emite de novo uma nota fiscal; use conferir antes para não sair em dobro.",
    ),
    "POST /api/nfse/emitir": (
        "fiscal",
        "Emite nota fiscal de serviço de verdade e gera imposto; use a prévia antes e só emita se o pedido mandar.",
    ),
    "POST /api/nfse/modelos": (
        "fiscal",
        "O modelo define descrição, valor e códigos da nota de serviço; confira antes de alguém emitir com ele.",
    ),
    "POST /api/nfse/nfeio/atualizar-ligadas": (
        "fiscal",
        "Sobrescreve os dados fiscais de todas as empresas ligadas de uma vez.",
    ),
    "POST /api/nfse/nfeio/sincronizar": (
        "fiscal",
        "Refaz a ligação de todas as empresas com a NFE.io de uma vez; confira a lista depois.",
    ),
    "POST /api/nfse/prestadores/{company_id}/nfeio/atualizar": (
        "fiscal",
        "Sobrescreve os dados fiscais da empresa com os da NFE.io; confira depois se regime e ambiente ficaram certos.",
    ),
    "POST /api/nfse/prestadores/{company_id}/nfeio/ligar": (
        "fiscal",
        "Define por qual cadastro da NFE.io a empresa emite; ligar errado faz a nota sair pelo CNPJ errado.",
    ),
    "POST /api/nfse/tomadores": (
        "fiscal",
        "O documento e o endereço do cliente saem na nota; digite exatamente como estão no cadastro oficial.",
    ),
    "POST /api/notas-fiscais/export-job": (
        "massa",
        "Consulta o Bling nota por nota, até 3.000 de uma vez, e gasta o limite dele; peça período curto e só as contas necessárias.",
    ),
    "POST /api/origens-fiscais/excluir-varios": (
        "apaga",
        "Apaga várias origens fiscais oficiais de uma vez: rode antes com so_conferir e confira a lista com o pedido.",
    ),
    "POST /api/ouvidoria/ocorrencias/{ocorrencia_id}/ignorar": (
        "massa",
        "O robô nunca mais avisa esse problema, a não ser que alguém reabra à mão; se já foi resolvido, use tratar.",
    ),
    "POST /api/ouvidoria/ocorrencias/{ocorrencia_id}/tratar": (
        "massa",
        "Só marque depois de resolver de verdade: o robô para de avisar esse problema por pelo menos 24 horas.",
    ),
    "POST /api/ouvidoria/robos/{chave}/rodar": (
        "fora",
        "Roda mesmo com o robô desligado e pode mandar mensagem à equipe ou criar chamado; confira o que aquele robô faz.",
    ),
    "POST /api/pedido-servicos/excluir-varios": (
        "apaga",
        "Apaga vários serviços de manutenção sem volta: rode antes com so_conferir e mostre a lista.",
    ),
    "POST /api/pedido-transicoes": (
        "estoque",
        "Muda a regra que reserva estoque para todos os pedidos em cerca de um minuto; só se o pedido disser isso com clareza.",
    ),
    # M-1095 (18/12/2026): o Atualizar da barra da Pedidos.
    "POST /api/pedidos-venda/atualizar-status": (
        "massa",
        "Consulta as plataformas de até 200 pedidos; não rode repetido, o robô já relê a cada 5 minutos.",
    ),
    "POST /api/pedidos-venda/devolucoes/financeiro": (
        "massa",
        "Cria uma conta a pagar e marca todos os pedidos da lista; confira total, vencimento e quem recebe e use sempre a mesma chave se precisar repetir.",
    ),
    "POST /api/pedidos-venda/manutencao/do-estoque": (
        "estoque",
        "Tira a peça do estoque de venda na hora e a põe na Manutenção; confirme código e quantidade.",
    ),
    "POST /api/pedidos-venda/manutencao/financeiro": (
        "financeiro",
        "Cria uma conta a pagar com o total das peças, e cada peça só entra uma vez; rode a prévia e confira fornecedor, data e total.",
    ),
    "POST /api/pedidos-venda/manutencao/{lancamento_id}/finalizar": (
        "estoque",
        "A peça volta a contar no estoque para venda e a condição não pode ser trocada depois; confirme condição e armazém.",
    ),
    "POST /api/pedidos-venda/melhor-envio/{numero}/avisar-amazon": (
        "loja",
        "Marca o pedido como enviado na Amazon e o cliente é avisado; confira o rastreio.",
    ),
    "POST /api/pedidos-venda/melhor-envio/{numero}/carrinho": (
        "loja",
        "Põe o frete no carrinho real do Melhor Envio; não paga, mas alguém pode comprar de lá.",
    ),
    "POST /api/pedidos-venda/melhor-envio/{numero}/cotar": (
        "massa",
        "Não compra nada, mas cotar de novo apaga a autorização do frete, e o Eduardo precisa autorizar outra vez.",
    ),
    "POST /api/pedidos-venda/melhor-envio/{numero}/gerar": (
        "loja",
        "Gera a etiqueta no Melhor Envio; confira endereço e peso antes.",
    ),
    "POST /api/pedidos-venda/melhor-envio/{numero}/imprimir": (
        "loja",
        "Não é só abrir o PDF: muda o pedido no Bling e pode avisar a Amazon que saiu.",
    ),
    "POST /api/pedidos-venda/melhor-envio/{numero}/rastreio": (
        "loja",
        "Pode marcar o pedido como enviado na Amazon; só depois da etiqueta certa.",
    ),
    "POST /api/pedidos-venda/reembolsos": (
        "financeiro",
        "Lança um reembolso no pedido; confira número, valor e se já não foi lançado.",
    ),
    "POST /api/pedidos-venda/reembolsos/excluir-varios": (
        "apaga",
        "Apaga vários reembolsos de uma vez; use so_conferir antes e mostre a lista.",
    ),
    "POST /api/pedidos-venda/reembolsos/{id_}/conta": (
        "financeiro",
        "Cria a conta a pagar do reembolso; confira valor e quem recebe.",
    ),
    # M-1097 (18/12/2026): o "Abrir chamado no Melhor Envio" do painel da Pedidos, pelo número.
    "POST /api/pedidos-venda/{numero}/chamado-melhor-envio": (
        "fora",
        "Abre um atendimento real no Melhor Envio; confira o motivo e se já não existe um aberto.",
    ),
    "POST /api/pedidos-venda/{numero}/devolucao": (
        "estoque",
        "Devolve peças ao estoque e muda a situação do pedido, e só pode ser feito uma vez; confira as peças na prévia.",
    ),
    "POST /api/pedidos-venda/{numero}/incluir-produto": (
        "fiscal",
        "O produto incluído entra na nota e reserva estoque; confira pedido, SKU, quantidade e valor.",
    ),
    "POST /api/pedidos-venda/{numero}/situacao": (
        "loja",
        "Muda o pedido de verdade no Bling e isso pode soltar nota, etiqueta ou estoque; com peças de devolução, também soma no estoque: confira o número e a situação de agora.",
    ),
    "POST /api/pedidos-venda/{numero}/suspender-entrega": (
        "loja",
        "O pacote volta e não dá para desfazer, e o frete não é devolvido; só se o cliente desistiu mesmo.",
    ),
    "POST /api/pedidos-venda/{numero}/tirar-produto": (
        "fiscal",
        "Tira o produto do pedido, da nota e, em alguns casos, do pedido no Bling; confira se a nota já saiu.",
    ),
    "POST /api/pedidos-venda/{numero}/trocar-produto": (
        "fiscal",
        "Muda o produto que sai na nota e na separação; confira se a nota já foi emitida ou a caixa já saiu antes de trocar.",
    ),
    "POST /api/plataformas": (
        "massa",
        "Libera a plataforma nova em todas as empresas de uma vez, e o código criado nunca muda; confira o nome antes.",
    ),
    "POST /api/plataformas/excluir-varios": (
        "apaga",
        "Apaga várias plataformas sem volta; rode antes com so_conferir.",
    ),
    "POST /api/pricing/accounts": (
        "loja",
        "Cria a coluna de preços de uma conta; margem e taxa erradas viram preço errado na loja.",
    ),
    "POST /api/pricing/accounts/auto-match": (
        "massa",
        "Liga contas pelo nome em massa; ligação errada manda preço para a loja errada.",
    ),
    "POST /api/pricing/accounts/excluir-varios": (
        "apaga",
        "Apaga várias contas de preço sem volta e não tem modo de só conferir; confira a lista com o pedido antes.",
    ),
    "POST /api/pricing/accounts/{account_id}/catalogo": (
        "apaga",
        "Desligar apaga as margens próprias do catálogo; religar começa do zero.",
    ),
    "POST /api/pricing/accounts/{account_id}/department": (
        "loja",
        "Leva a conta para outra aba de preços, com outros produtos e outras categorias, e as margens dela passam a valer para essas categorias.",
    ),
    "POST /api/pricing/conferencia": (
        "massa",
        "Lê os preços de todas as contas do departamento nas lojas e substitui a conferência anterior: escolha só as contas que precisa.",
    ),
    "POST /api/pricing/jobs/sync-bling-costs": (
        "massa",
        "Regrava o custo do Bling em toda a tabela e faz uma consulta por produto; rode fora do horário de movimento.",
    ),
    "POST /api/pricing/mega/counts/refresh": (
        "massa",
        "Reconta o MEGA inteiro e demora; para um produto só, use o recontar dele.",
    ),
    "POST /api/pricing/mega/products/{product_id}/{tipo}/upload": (
        "fora",
        "Os arquivos ficam numa pasta com link público e o sistema não apaga do MEGA; não envie nada particular.",
    ),
    "POST /api/pricing/mega/scaffold": (
        "fora",
        "Cria até 300 pastas com link público no MEGA e o sistema não apaga depois; confira os nomes.",
    ),
    "POST /api/pricing/mega/sync": (
        "fora",
        "Cria links públicos de pastas do MEGA em vários produtos; rode primeiro a prévia (dry_run) e não mude a pasta raiz.",
    ),
    "POST /api/pricing/products": (
        "loja",
        "Custo errado vira preço errado em todas as contas; se a linha já nasce do cadastro do produto, o sistema recusa e o certo é cadastrar lá.",
    ),
    "POST /api/pricing/products/import": (
        "massa",
        "Sobrescreve custo e dados de todos os produtos da lista; campo vazio apaga o que havia.",
    ),
    "POST /api/pricing/push": (
        "loja",
        "Muda o preço publicado na hora, e o cliente já compra por ele; confira o valor calculado antes.",
    ),
    "POST /api/pricing/push-batch": (
        "loja",
        "Muda o preço de muitos anúncios de uma vez e não há botão de voltar; comece com poucos e confira.",
    ),
    "POST /api/pricing/resumo/excluir-varios": (
        "apaga",
        "Perde o registro do erro e a orientação escrita pelo dono naquelas linhas; não tem volta.",
    ),
    "POST /api/pricing/store-info": (
        "fiscal",
        "Cria o cadastro da loja; CNPJ e faturador errados saem na nota.",
    ),
    "POST /api/pricing/store-info/arquivar-varios": (
        "loja",
        "Para o envio de estoque e preço de várias lojas de uma vez; confira a lista.",
    ),
    "POST /api/pricing/store-info/desarquivar-varios": (
        "loja",
        "Várias lojas voltam a receber estoque e preço; confira se alguma foi parada de propósito.",
    ),
    "POST /api/pricing/store-info/excluir-varios": (
        "apaga",
        "Apaga várias lojas com senhas e regras, sem volta; prefira arquivar e confira a lista.",
    ),
    "POST /api/pricing/store-info/{store_info_id}/archive": (
        "loja",
        "A loja some das telas e o estoque publicado fica parado; se ainda vende, pode vender sem ter.",
    ),
    "POST /api/pricing/store-info/{store_info_id}/department": (
        "loja",
        "Cria a coluna de preços da loja nesse tipo ou liga uma de nome igual; confira margens e taxas depois, e saiba que tirar o tipo apaga tudo.",
    ),
    "POST /api/pricing/store-info/{store_info_id}/unarchive": (
        "loja",
        "A loja volta a receber estoque e preço; confira se a conta não está suspensa.",
    ),
    "POST /api/pricing/tarefas": (
        "fora",
        "A tarefa já nasce ligada e vai mandar mensagem para a equipe todos os dias no horário; confirme texto, horário e quem recebe.",
    ),
    "POST /api/pricing/tarefas/excluir-varios": (
        "apaga",
        "Apaga várias tarefas e as cobranças delas param, sem volta; mostre a lista antes.",
    ),
    "POST /api/product-links/bulk-delete": (
        "apaga",
        "Desliga até 2.000 anúncios do estoque de uma vez, sem volta; só se o pedido disser isso com clareza.",
    ),
    "POST /api/product-links/{link_id}/estoque-virtual": (
        "loja",
        "Muda na hora o estoque publicado no anúncio; número maior que o real pode vender o que não existe.",
    ),
    "POST /api/products": (
        "estoque",
        "Cria produto com saldo e pode ligar anúncios com o mesmo SKU; confira SKU e quantidade.",
    ),
    "POST /api/products/bulk-delete": (
        "apaga",
        "Apaga até 1.000 produtos de uma vez sem volta; rode antes com so_conferir e confira a lista, nome por nome, com o pedido.",
    ),
    "POST /api/produto-cadastros": (
        "massa",
        "Uma Tag de envio nova muda a leitura dos códigos em estoque, custo e nota, e o fornecedor dela recebe a conta a pagar.",
    ),
    "POST /api/produto-cadastros/categorias-venda": (
        "massa",
        "Criar uma categoria recalcula o custo de todas as contas daquele centro.",
    ),
    "POST /api/produto-cadastros/categorias-venda/excluir-varios": (
        "apaga",
        "Apaga várias categorias sem volta e mexe na margem e no frete das contas.",
    ),
    "POST /api/produto-cadastros/excluir-varios": (
        "apaga",
        "Apaga até mil cadastros sem volta: rode primeiro com so_conferir.",
    ),
    "POST /api/produto-midias/{sku}/{quadro}/upload": (
        "fora",
        "Os arquivos ficam numa pasta com link público e o sistema não apaga do MEGA; não envie nada particular.",
    ),
    "POST /api/produto-regras/{sku}/condicoes": (
        "loja",
        "Libera venda abaixo da margem mínima no período e solta pedidos já segurados; sem a margem preenchida, passa até com prejuízo.",
    ),
    "POST /api/produtos-incluir": (
        "estoque",
        "Cria o produto no Estoque e, se for celular, os kits dele junto. Confira código, custo, NCM e DUIMP; se repetir, use a mesma Idempotency-Key.",
    ),
    "POST /api/produtos/trocar-tag": (
        "loja",
        "Está desligada por decisão do dono (regra sem tag): não tente usar nem religar.",
    ),
    "POST /api/produtos/trocar-tag/previa": (
        "loja",
        "Está desligada por decisão do dono (regra sem tag) e só devolve recusa: não tente usar nem religar.",
    ),
    "POST /api/redes-sociais": (
        "fora",
        "Cadastra a conta da rede; com postagem automática ligada, o robô publica sozinho.",
    ),
    "POST /api/redes-sociais-cadastro/excluir-varios": (
        "massa",
        "Desliga várias redes: não recebem conta nova, e a que já tem conta fica na tela como desligada. Rode antes com so_conferir; para voltar, inclua de novo com o mesmo nome.",
    ),
    "POST /api/redes-sociais/{rede_id}/shopee/liberar": (
        "fora",
        "Libera o robô para publicar vídeos em público na Shopee; confirme antes que o motivo do bloqueio foi resolvido.",
    ),
    "POST /api/segments": (
        "massa",
        "Criar uma categoria dentro de um centro recalcula todas as contas dele.",
    ),
    "POST /api/sistema-mudancas/{mudanca_id}/cancelar": (
        "fora",
        "Cancela uma publicação já aprovada e avisa os envolvidos; é decisão do dono.",
    ),
    "POST /api/sistema-mudancas/{mudanca_id}/recusar": (
        "fora",
        "Derruba um pedido de mudança pronto e avisa quem pediu; é decisão do dono.",
    ),
    "POST /api/stores": (
        "loja",
        "O nº da loja do Bling diz de quem são os pedidos; e desfazer é pior, porque excluir a conta apaga junto os dados e a senha da loja.",
    ),
    "POST /api/stores/account": (
        "loja",
        "Cria a conta em Empresas e em Contas e ocupa o telefone, o e-mail e o servidor escolhidos; excluir depois apaga tudo da loja.",
    ),
    "POST /api/stores/{store_id}/unlink-integration": (
        "loja",
        "Sem a ligação, os pedidos dessa loja podem ficar sem saldo e sem conferência de envio; anote antes qual integração estava ligada.",
    ),
    "POST /api/sync/reset-lock": (
        "massa",
        "Com force mata a sincronização no meio do caminho; use só se ela estiver mesmo travada.",
    ),
    "POST /api/tarefas": (
        "fora",
        "A pessoa escolhida recebe na hora um aviso na tela com esse texto; confira o responsável e a redação.",
    ),
    "POST /api/tarefas/excluir-varios": (
        "apaga",
        "Apaga várias tarefas sem volta e sem prévia; confira a lista com o pedido antes.",
    ),
    "POST /api/threema/contatos": (
        "fora",
        "Se o ID for de um contato desativado, ele é religado e volta a receber os avisos das listas em que ainda está; confira o ID letra por letra.",
    ),
    "POST /api/threema/contatos/excluir-varios": (
        "apaga",
        "Apaga vários contatos sem volta; rode antes com so_conferir.",
    ),
    "POST /api/threema/emergencia": (
        "fora",
        "Muda de uma vez quem recebe todos os avisos do Threema; é botão de emergência, só com ordem do dono.",
    ),
    "POST /api/threema/envios/{chave}/teste": (
        "fora",
        "Manda uma mensagem de teste de verdade para a equipe, mesmo com o envio desligado.",
    ),
    "POST /api/threema/grupos/excluir-varios": (
        "apaga",
        "Apaga vários grupos sem volta; rode antes com so_conferir.",
    ),
    "POST /api/vinculos/depois-da-exclusao": (
        "loja",
        "É o passo depois de excluir produto: zera os anúncios dele nas lojas; só use com produto que foi mesmo excluído.",
    ),
    "POST /api/vinculos/desfazer-por-produtos": (
        "loja",
        "Zera e desliga os anúncios desses produtos em todas as lojas; rode primeiro com simular e confira a lista com o pedido.",
    ),
    "POST /api/vinculos/manual": (
        "loja",
        "Liga o produto ao anúncio e já muda o estoque publicado na loja; confira se o anúncio é mesmo desse produto.",
    ),
    "POST /api/vinculos/manual/desfazer": (
        "loja",
        "Desliga o anúncio do produto e pode zerar o estoque publicado, parando a venda.",
    ),
    "PUT /api/app-uranyx/{resto:path}": (
        "fora",
        "Troca na hora o que o cliente vê no aplicativo; confira o texto atual e guarde uma cópia antes.",
    ),
    "PUT /api/atendimento/email/regras": (
        "massa",
        "Uma palavra errada muda a classificação de todas as pastas de e-mail de uma vez.",
    ),
    "PUT /api/atendimento/zap/numeros/{linha_id}/simbolo": (
        "fora",
        "Pode trocar a foto que os clientes veem no WhatsApp; confira a imagem antes.",
    ),
    "PUT /api/cadastros/{cadastro_id}/stores": (
        "massa",
        "Troca a lista inteira de lojas desse cadastro: loja que não for na lista perde a ligação. Leia a lista atual e mande todas.",
    ),
    "PUT /api/chamados/ia/decisoes/{mensagem_id}/avaliacao": (
        "fora",
        "Marcar como errado faz a IA refazer a decisão no chamado aberto; mande refazer falso se for só para registrar a avaliação.",
    ),
    "PUT /api/denuncia/casos/{caso_id}/extra": (
        "massa",
        "A resposta do selo Anatel vai no dossiê do advogado e o nº do pedido guia o robô da compra; só dado conferido, e campo vazio apaga.",
    ),
    "PUT /api/denuncia/casos/{caso_id}/status": (
        "massa",
        "Vale por cima do automático e muda o que o robô acompanha; Com jurídico abre o processo no Jurídico, e voltar atrás apaga a data do envio.",
    ),
    "PUT /api/denuncia/robo/agenda/{acao}": (
        "fora",
        "Muda quando o robô denuncia ou protocola na Anatel sozinho: confira a ação e o horário.",
    ),
    "PUT /api/denuncia/robo/janela": (
        "fora",
        "Abrir a janela libera o robô para denunciar em mais horários: confira o início e o fim.",
    ),
    "PUT /api/estoque/conferencia/financeiro/regra": (
        "financeiro",
        "É o valor pago por pedido a cada armazém e vale para todas as próximas contas da Conferência; anote o valor de antes.",
    ),
    "PUT /api/estoque/consulta/produto": (
        "massa",
        "Vale para o produto em todos os armazéns, e medida nova recalcula os kits dele. Mande só o campo que vai mudar e anote como estava.",
    ),
    "PUT /api/estoque/pedidos/{pedido_bling}/video": (
        "apaga",
        "Se o pedido já tem vídeo, o link antigo é trocado e some da tela; ele é prova em disputa, então leia e guarde o link antes.",
    ),
    "PUT /api/financeiro/consorcio/imposto": (
        "massa",
        "O % vale para todas as cotas de uma vez: muda o Imposto e o Crédito líquido de cada uma na tela. Anote o % antigo.",
    ),
    "PUT /api/financeiro/regras/{tabela}": (
        "financeiro",
        "Muda quanto se paga nas próximas contas: na Manutenção, os valores e os dias de prazo da peça; na Devolução, o valor por pedido. Anote a regra antiga.",
    ),
    "PUT /api/flex/ajustes": (
        "loja",
        "Muda o modo do robô do Flex: em piloto ou ativo ele liga e desliga o Flex nos anúncios de verdade, e a lista de contas enviada substitui a lista inteira.",
    ),
    "PUT /api/flex/local": (
        "loja",
        "Trocar o local de saída faz o robô mexer em outras contas e usar outro estoque, e o que ficar ligado fora do local ele deixa de controlar.",
    ),
    "PUT /api/flex/tags/{tag_id}": (
        "loja",
        "Desliga o Flex de todas as contas da tag até um administrador ligar de novo; só com ordem do dono.",
    ),
    "PUT /api/garantias/sac/{sac_id}/custo": (
        "financeiro",
        "O valor vira prejuízo nos reembolsos do pedido e muda o lucro dele; confira o valor e o protocolo.",
    ),
    "PUT /api/garantias/sac/{sac_id}/laudo": (
        "massa",
        "Troca o laudo técnico do caso, que vai no PDF e responde ao cliente; leia o que está salvo antes e mande `visto`.",
    ),
    "PUT /api/garantias/{garantia_id}": (
        "massa",
        "Trocar o pedido refaz entrega e prazo e solta as conversas e os casos ligados a ela; mande só o campo errado.",
    ),
    "PUT /api/importacao/kit/mark": (
        "loja",
        "Marcar cria um kit no Bling, e desmarcar depois não apaga o que foi criado lá.",
    ),
    "PUT /api/importacao/lotes/{lote_id}/items": (
        "estoque",
        "Esta é a quantidade que entra no estoque e na conta quando o lote fecha; zero apaga o item do lote com o custo dele.",
    ),
    "PUT /api/informar/{contexto}": (
        "fora",
        "Muda quem recebe avisos no Threema. Se a lista já mora em Cadastros › Threema, o sistema recusa: mude lá, com ordem do Eduardo.",
    ),
    "PUT /api/integrations/{integration_id}/temu-writes": (
        "loja",
        "Ligar faz o sistema gravar estoque na Temu de verdade; desligar congela o estoque publicado lá.",
    ),
    "PUT /api/juridico/processos/{processo_id}": (
        "massa",
        "Encerrar ou trocar o número faz o robô parar de ler as publicações certas, e um prazo pode passar sem aviso; campo vazio apaga o que havia.",
    ),
    "PUT /api/logistica/mensagens-cliente/{evento}": (
        "fora",
        "Muda o e-mail que os próximos clientes vão receber sozinhos; guarde o texto antigo e faça um teste antes.",
    ),
    "PUT /api/marca-emails/{marca_id}": (
        "fora",
        "Muda o e-mail que recebe e responde os clientes da marca. Mande sempre sac e admin: o que ficar de fora ou vazio é apagado.",
    ),
    "PUT /api/marcas/{marca_id}/logo": (
        "fora",
        "Troca a foto que os clientes veem no WhatsApp da marca.",
    ),
    "PUT /api/margens/marketplace/{bling_order_item_id}/saldo-manual": (
        "loja",
        "Um saldo digitado errado pode aprovar sozinho um pedido no prejuízo; confira o valor na plataforma.",
    ),
    "PUT /api/marketing/conferencia-shopee/contas/{conta_id}": (
        "massa",
        "Ligar, desligar ou trocar grupo, integração ou loja do Bling muda as próximas conferências e os números da conta; anote como estava.",
    ),
    "PUT /api/marketing/creatives/fila": (
        "massa",
        "Troca a ordem de publicação da marca inteira; mande a lista completa.",
    ),
    "PUT /api/nfse/compras/produtos/{produto_id}": (
        "fiscal",
        "Muda o dado fiscal das próximas notas desse produto.",
    ),
    "PUT /api/nfse/compras/{pedido_id}": (
        "fiscal",
        "Muda os dados que vão na nota fiscal e substitui os itens antigos.",
    ),
    "PUT /api/nfse/prestadores/{company_id}/fiscal": (
        "fiscal",
        "Muda os dados fiscais que saem nas próximas notas de serviço; confirme com a contabilidade antes.",
    ),
    "PUT /api/pedido-transicoes/{transicao_id}": (
        "estoque",
        "Muda a regra que reserva estoque para todos os pedidos; anote como estava antes.",
    ),
    "PUT /api/pedidos-venda/melhor-envio/remetente": (
        "massa",
        "Troca o remetente que sai nas próximas etiquetas de todas as contas e substitui todos os campos; mande o cadastro completo e guarde o antigo.",
    ),
    "PUT /api/pedidos-venda/melhor-envio/{numero}": (
        "loja",
        "Endereço, peso e valor daqui vão para a etiqueta de verdade; mudar a caixa, o serviço ou o CEP apaga a cotação e a autorização do frete.",
    ),
    "PUT /api/plataformas/{codigo}/simbolo": (
        "apaga",
        "A imagem nova entra no lugar da atual, que some de vez, e aparece para todos no DaVinci; baixe uma cópia da atual antes.",
    ),
    "PUT /api/pricing/accounts/{account_id}/comissao-ml": (
        "loja",
        "A comissão entra no preço calculado de todos os produtos da conta; mande sempre Clássico e Premium, porque vazio apaga.",
    ),
    "PUT /api/pricing/conferencia/margem": (
        "massa",
        "Não corrige preço: muda para todos quando a Tabela avisa que o preço está fora; folga alta ou caixa desligada esconde preço errado.",
    ),
    "PUT /api/pricing/conferencia/margem/produto/{pricing_product_id}": (
        "massa",
        "Não corrige preço: só muda a folga do aviso deste produto em todas as contas; folga alta esconde preço errado.",
    ),
    "PUT /api/pricing/mega/products/{product_id}/pasta": (
        "fora",
        "Deixa a pasta escolhida com link público e troca as fotos do produto; confira se é a pasta certa.",
    ),
    "PUT /api/pricing/overrides": (
        "apaga",
        "Sempre apaga o preço fixado da célula, que não dá para digitar de novo; o próximo envio usa o preço calculado.",
    ),
    "PUT /api/pricing/overrides/cell-status": (
        "loja",
        "NA ou desligado faz o produto parar de receber preço nesta conta, e tirar a marca libera o envio; confira a conta e o produto.",
    ),
    "PUT /api/produto-regras/{sku}": (
        "fiscal",
        "NCM e DUIMP daqui vão para a nota fiscal, e a prioridade de estoque troca pedidos no Bling; vale para o número em todos os armazéns.",
    ),
    "PUT /api/produto-regras/{sku}/prioridade-regras": (
        "loja",
        "Em poucos minutos o robô troca o armazém dos pedidos em aberto no Bling, e desmarcar não desfaz os já trocados.",
    ),
    "PUT /api/stores/account/email": (
        "massa",
        "Troca o e-mail da loja no DaVinci, que os robôs do AdsPower leem; na plataforma não muda nada. Confira se lá já é este e-mail.",
    ),
    "PUT /api/threema/envios/{chave}/regras/{status_id}": (
        "fora",
        "Muda quem recebe o aviso dessa regra e pode juntar duas regras iguais numa só.",
    ),
}

# Leituras que gravam alguma coisa de verdade: pedem a confirmação, como uma gravação.
LEITURAS_QUE_GRAVAM: frozenset[str] = frozenset(
    {
        "GET /api/atendimento/zap/contas/{conta_ref}/numeros-da-meta",
        "GET /api/denuncia/relatorios/{dia}",
        "GET /api/denuncia/relatorios/{dia}/excel",
        "GET /api/estoque/pedidos/{pedido_bling}/etiqueta",
        "GET /api/logistica/tracken/alvos",
        "GET /api/margens/marketplace/lookup",
        "GET /api/midias-dimensoes",
        "GET /api/nfse/compras/{pedido_id}/planilha",
    }
)

# Parecem senha, acesso ou pagamento pelo nome, foram lidas em 15/12/2026 e são comuns.
CONFERIDAS: frozenset[str] = frozenset(
    {
        "GET /api/acesso/grupos",
        "GET /api/claude-conector",
        "GET /api/companies/{company_id}/certificates",
        "GET /api/companies/{company_id}/proxy",
        "GET /api/conciliacao/amazon/upload/chave",
        "GET /api/conciliacao/melhor-envio/token",
        "GET /api/estoque/pedidos/etiquetas/baixar/{chave}",
        "GET /api/flex/acesso",
        "GET /api/historico/acesso",
        # Só leitura, e o Gerentão não vê o Histórico (não está na lista nem em grupo): 404 para ele.
        "GET /api/historico/excel",
        # M-1109 (18/12/2026): só a prévia da janela "Pagamento da DUIMP" (parceiro sugerido, empresa,
        # categoria, centro, nº e origem; sem PIX nem conta) — leitura liberada; lançar é o POST (CUIDADOS).
        "GET /api/importacao/lotes/{lote_id}/di-pagamento",
        "GET /api/ouvidoria/robos/{chave}",
        "GET /api/threema/envios/{chave}",
        "GET /api/threema/envios/{chave}/quem-recebe",
        "GET /api/threema/envios/{chave}/quem-recebe/regras",
        "GET /api/threema/envios/{chave}/registros",
        "GET /api/threema/grupos",
        "GET /api/users",
        "GET /api/users/excluir-varios/previa",
        "GET /api/users/me/permissions",
        "GET /api/users/{user_id}",
        "POST /api/conciliacao/melhor-envio/token/testar",
        "POST /api/threema/grupos",
    }
)

# Usam POST só para levar os filtros no corpo ou calcular uma prévia: não gravam, então não pedem
# a confirmação (lidas e relidas em 15/12/2026).
SO_CONSULTA: frozenset[str] = frozenset(
    {
        "POST /api/atendimento/automacoes/previa",
        "POST /api/atendimento/email/lixeira-selecao",
        "POST /api/audit/parse",
        "POST /api/chamados/por-pedidos",
        "POST /api/conciliacao/export.xlsx",
        "POST /api/conciliacao/fechamento.xlsx",
        "POST /api/conciliacao/melhor-envio/token/testar",
        "POST /api/conciliacao/rateios/previa",
        "POST /api/devolucoes-painel/{pedido_bling}/chamado/previa",
        "POST /api/email-padroes/preview",
        "POST /api/email-padroes/{padrao_id}/render",
        "POST /api/estoque/conferencia/financeiro/previa",
        "POST /api/estoque/pedidos/chamados-atraso/preview",
        "POST /api/financeiro/contas/{tipo}/previa",
        "POST /api/garantias/resumo",
        "POST /api/importacao/lotes/{lote_id}/fechar/contas-previa",
        "POST /api/importacao/previa-exclusao",
        "POST /api/logistica/export.xlsx",
        "POST /api/logistica/sugestao",
        "POST /api/logistica/temu/sonda-api",
        "POST /api/marketing/legendas/preview",
        "POST /api/nf-cadastro/faturamento/conferir-frete",
        "POST /api/nfse/compras/lote/arquivos",
        "POST /api/nfse/compras/lote/imprimir",
        "POST /api/nfse/emissoes/{emissao_id}/link",
        "POST /api/nfse/previa",
        "POST /api/notas-fiscais/pos-vendas/notas-produto",
        "POST /api/pedidos-consulta/lista",
        "POST /api/pedidos-venda/chamados",
        "POST /api/pedidos-venda/devolucoes/financeiro/previa",
        "POST /api/pedidos-venda/enviados",
        "POST /api/pedidos-venda/expedicao",
        "POST /api/pedidos-venda/expedicao/numeros",
        "POST /api/pedidos-venda/logistica",
        "POST /api/pedidos-venda/manutencao/financeiro/previa",
        "POST /api/pricing/previa-exclusao",
        "POST /api/produto-regras/lista",
        "POST /api/produtos-copiar",
        "POST /api/produtos-copiar/previa",
        "POST /api/produtos-incluir/previa",
    }
)
