// Dublês do Pedidos 2 (M-176…M-180): as vendas dos exemplos do pedido e as respostas das rotas do ERP e
// do DaVinci nos formatos do contrato (contrato_M172_M182.md §4.3, §5, §7.1–7.5). Usados por pedidos2.cjs;
// nada aqui chama servidor nenhum.
const plain=v=>JSON.parse(JSON.stringify(v));
// O created_at como as contas mandam (UTC) e `data`, o dia em Brasília que o servidor monta (o mesmo do
// filtro Data e do Excel).
// As vendas dos exemplos (contrato §3): 311214 (forpaper), 310854 (marquezini, 2 kits), 311299 (vortan),
// uma cópia da Temu e uma venda ainda sem número do sistema.
const VORTAN='1f5e1292-d9d3-4085-8397-4e3c4bb29e1a',FORPAPER='d8d14659-e53e-4c62-beac-37c43455546f',MARQUEZINI='95500628-0b3b-4d6d-ae7a-3353a47f1d0e';
const comp=(sku,nome,quantidade='1')=>({sku,nome,quantidade,por_kit:'1',categoria:'Mala',tag:''});
const VENDAS=[
 {number:'2000019863142634',channel:'ml',store_id:FORPAPER,store:'forpaper',plataforma:'ML',created_at:'2026-11-29T11:40:00+00:00',data:'29/11/2026',status:'ready_to_ship',status_nome:'Pronto para envio',total:'304.00',buyer:'Cliente Forpaper',skus:['b051.24'],bling_skus:['b051.24'],blocked:[],previsao_entrega:'03/12/2026',bling_number:'311214',bling_situation:6,equipe:'2',cep:'04567-000',
  itens:[{sku:'b051.24',nome:'Mala Bordo 24',quantidade:'1',categoria:'Mala',tag:'',kit:false,componentes:[]}],etiqueta:'disponivel',rastreio:null,copia:false},
 {number:'2000016301250687',channel:'ml',store_id:MARQUEZINI,store:'marquezini',plataforma:'ML',created_at:'2026-11-27T13:00:00+00:00',data:'27/11/2026',status:'ready_to_ship',status_nome:'Pronto para envio',total:'1315.61',buyer:'Cliente Marquezini',skus:['b115.16.20.24','b112.16.20.24'],blocked:[],bling_number:'310854',bling_situation:6,equipe:'1',cep:'01310-100',
  itens:[{sku:'b115.16.20.24',estoque:'0',nome:'Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Preto',quantidade:'1',categoria:'Mala Kit',tag:'',kit:true,componentes:[comp('b115.16','Mala 16'),comp('b115.20','Mala 20'),comp('b115.24','Mala 24')]},
         {sku:'b112.16.20.24',estoque:'-2',nome:'Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa',quantidade:'2',categoria:'Mala Kit',tag:'',kit:true,componentes:[comp('b112.16','Mala 16 Rosa','2'),comp('b112.20','Mala 20 Rosa','2'),comp('b112.24','Mala 24 Rosa','2')]}],etiqueta:'aguardando',rastreio:'AE117561356BR',copia:false},
 {number:'261130KQCTTCRB',channel:'shopee',store_id:VORTAN,store:'vortan',plataforma:'Shopee',created_at:'2026-11-29T19:00:00+00:00',data:'29/11/2026',status:'READY_TO_SHIP',status_nome:'Pronto para envio',total:'3095.00',buyer:'Alex Douglas Oliveira Pinto',skus:['dg090.pi+a001.pi'],blocked:[],previsao_entrega:'05/12/2026',bling_number:'311299',bling_situation:6,equipe:'1',cep:'',
  itens:[{sku:'dg090.pi+a001.pi',nome:'Kit DG090 + A001',quantidade:'1',categoria:'Celular Kit',tag:'.pi',kit:true,componentes:[{sku:'dg090.pi',nome:'Celular DG090',quantidade:'1',por_kit:'1',categoria:'Celular',tag:'.pi'},{sku:'a001.pi',nome:'Carregador A001',quantidade:'1',por_kit:'1',categoria:'Acessórios',tag:'.pi'}]}],etiqueta:'aguardando',rastreio:null,copia:false},
 {number:'PO-029-1',channel:'temu',store_id:'205925390',store:'Temu 205925390',plataforma:'Temu',created_at:'2026-11-09T03:00:00+00:00',data:'09/11/2026',status:'Cópia do Bling',status_nome:'',total:'47.93',buyer:'',skus:['a076'],blocked:[],bling_number:'303455',bling_situation:15,source:'bling_copy',copia:true,cep:'',itens:[{sku:'a076',nome:'Fone A076',quantidade:'1',categoria:'',tag:'',kit:false,componentes:[]}],etiqueta:null,rastreio:null},
 {number:'2611SEMNUMERO',channel:'shopee',store_id:VORTAN,store:'vortan',plataforma:'Shopee',created_at:'2026-11-29T12:00:00+00:00',data:'29/11/2026',status:'UNPAID',status_nome:'Não pago',total:'10.00',buyer:'Sem Número',skus:['a001.pi'],blocked:[],bling_number:null,bling_situation:null,cep:'',itens:[{sku:'a001.pi',nome:'Carregador A001',quantidade:'1',categoria:'Acessórios',tag:'.pi',kit:false,componentes:[]}],etiqueta:null,rastreio:null,copia:false},
];
// Uma venda das 22:30 de 28/11 em Brasília: 01:30 de 29/11 em UTC.
const NOITE={number:'261129NOITE',channel:'shopee',store_id:VORTAN,store:'vortan',plataforma:'Shopee',created_at:'2026-11-29T01:30:00+00:00',data:'28/11/2026',status:'READY_TO_SHIP',status_nome:'Pronto para envio',total:'10.00',buyer:'Cliente da Noite',skus:['a001.pi'],blocked:[],bling_number:'311600',bling_situation:6,equipe:'1',cep:'',
 itens:[{sku:'a001.pi',nome:'Carregador A001',quantidade:'1',categoria:'Acessórios',tag:'.pi',kit:false,componentes:[]}],etiqueta:'aguardando',rastreio:null,copia:false};
// Uma venda da Temu que o ERP guarda como lida da cópia do Bling (BLING_COPY): sem `source`, `copia` true
// (produção: 83 da Temu, 37 do ML Fioree, e as do UpSeller). Em digitação: etiqueta "disponível".
const COPIA_LIDA={number:'PO-211-123',channel:'temu',store_id:'205925390',store:'Barbosa',plataforma:'Temu',created_at:'2026-11-29T19:00:00+00:00',data:'29/11/2026',status:'Cópia do Bling',status_nome:'',total:'100.00',buyer:'Cliente Temu',skus:['dg090.pi'],bling_skus:[],blocked:[],bling_number:'311500',bling_situation:21,equipe:null,cep:'',
 itens:[{sku:'dg090.pi',nome:'Celular DG090',quantidade:'1',categoria:'Celular',tag:'.pi',kit:false,componentes:[]}],etiqueta:'disponivel',rastreio:null,copia:true};
const OPCOES={plataformas:[{id:'ml',nome:'ML'},{id:'shopee',nome:'Shopee'},{id:'temu',nome:'Temu'}],
 contas:[{channel:'ml',store_id:FORPAPER,nome:'forpaper',plataforma:'ML',equipe:'2'},{channel:'ml',store_id:MARQUEZINI,nome:'marquezini',plataforma:'ML',equipe:'1'},
  {channel:'shopee',store_id:'s-atlas',nome:'atlas',plataforma:'Shopee',equipe:'1'},{channel:'shopee',store_id:VORTAN,nome:'vortan',plataforma:'Shopee',equipe:'1'},{channel:'temu',store_id:'205925390',nome:'Temu 205925390',plataforma:'Temu',equipe:null}],
 equipes:['1','2','3'],situacoes:[{id:6,nome:'Em aberto'},{id:21,nome:'Em digitação'},{id:15,nome:'Em andamento'}],categorias:['Mala','Mala Kit','Celular','Celular Kit','Acessórios'],tags:['.ci','.pi','.sp']};
// Prévia 144 (M-758/M-773, 11/12/2026): o cadastro Plataforma (M-756) como o ERP entrega: no state e na lista de
// pedidos (plataformas_cadastro). Aqui, as 11 de hoje; `plataformas` (opção) troca o cadastro.
const PLATAFORMAS=[['ml','ML'],['shopee','Shopee'],['amazon','Amazon'],['aliexpress','AliExpress'],['temu','Temu'],['tiktok','TikTok'],['shein','Shein'],['magalu','Magalu'],['carrefour','Carrefour'],['netshoes','Netshoes'],['site','Site']].map(([codigo,nome],i)=>({codigo,nome,ordem:i+1,simbolo:''}));
const NOMES={6:'Em aberto',9:'Atendido',12:'Cancelado',15:'Em andamento',21:'Em digitação',83953:'Entregue',83955:'Aguardando Cancelamento'};
// O cadastro do Produtos 2: os kits de malas (12 "Kit Malas …" ativos, 1 inativo) e as peças.
// 30/11/2026: cada produto com 5 disponíveis no depósito (o "Trocar por" só oferece quem tem estoque).
const produto=(sku,name,o={})=>({sku,name,kind:o.components?'kit':'simple',components:o.components||[],balances:[{deposit_id:'geral',available:5}],details:{status:o.status||'active'},...o.extra});
const PRODUTOS=[
 produto('b111.16.20.24','Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Azul Claro',{components:[{sku:'b111.16',quantity:'1'},{sku:'b111.20',quantity:'1'},{sku:'b111.24',quantity:'1'}]}),
 produto('b111.16','Mala Onda 16 Azul Claro'),produto('b111.20','Mala Onda 20 Azul Claro'),produto('b111.24','Mala Onda 24 Azul Claro'),
 produto('b112.16.20.24','Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa',{components:[{sku:'b112.16',quantity:'1'},{sku:'b112.20',quantity:'1'},{sku:'b112.24',quantity:'1'}]}),
 produto('b115.16.20.24','Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Preto',{components:[{sku:'b115.16',quantity:'1'}]}),
 ...Array.from({length:10},(_,i)=>produto(`b2${String(i).padStart(2,'0')}.16.20.24`,`Kit Malas Viagem ${String.fromCharCode(65+i)}`)),
 produto('b299.16.20.24','Kit Malas Inativo',{status:'inactive'}),
 produto('b051.24','Mala Bordo 24'),produto('dg090.pi+a001.pi','Kit DG090 + A001',{components:[{sku:'dg090.pi',quantity:'1'},{sku:'a001.pi',quantity:'1'}]}),produto('dg090.pi','Celular DG090'),produto('a001.pi','Carregador A001'),produto('a076','Fone A076'),
];
// O que o /api/produto-regras/lista devolve (só os campos que a tela usa).
const REGRAS={'b051.24':{centro_custo:'Mala',condicao_nomes:['Novo']},'b112.16.20.24':{categoria_venda:'Viagem',centro_custo:null,centro_custo_herdado:'Mala',condicao_nomes:['Novo','Avulso']},'b115.16.20.24':{centro_custo:'Mala',condicao_nomes:[]},
 'dg090.pi+a001.pi':{centro_custo:'Celular',condicao_nomes:['Salvado']},'dg090.pi':{centro_custo:'Celular',condicao_nomes:[]},'a001.pi':{centro_custo:null,condicao_nomes:[]}};
const CHAMADOS={'311214':{estado:'aberto',chamado:'2611070MEUH6DQQ',origem:'devolucao',origem_nome:'Devolução',pedido_bling:'311214',pedido_marketplace:'2000019863142634'},
 '306472':{estado:'resolvido',chamado:'X1',origem:'margem',origem_nome:'Margem',pedido_bling:'306472',pedido_marketplace:'2611070MEUH6DQQ'}};
// 01/12/2026: o que a Logística guarda do pedido. LOGISTICA = a resposta em lote da coluna Status (só os
// pedidos com caso: o 303455, cópia da Temu, não tem); CASOS = o painel "Status do pedido N", como
// GET /api/pedidos-venda/{numero}/logistica devolve (routers/pedido_logistica.caso_out).
const LOGISTICA={'311214':{status:'Pago | Pronto para enviar | Etiqueta impressa',localizacao:'Etiqueta impressa'},
 '310854':{status:'Pago | Enviado',localizacao:'Objeto em transferência — de Unidade de Tratamento, CAJAMAR/SP para Unidade de Distribuição, SAO PAULO/SP'},
 '311299':{status:'Pronto p/ envio',localizacao:null}};
const CASOS={'310854':{plataforma:'Mercado Livre',conta:'marquezini',status:'Pago | Enviado',
  status_linhas:[{quando:'27/11/2026 10:00',aprox:false,rotulo:'Pagamento',valor:'Pago'},{quando:'28/11/2026 09:12',aprox:true,rotulo:'Envio',valor:'Enviado'},{quando:null,aprox:false,rotulo:'Destino da devolução',valor:'endereço da conta'}],
  status_lido_em:'01/12/2026 09:40',rastreio:'AE117561356BR',localizacao:'Objeto em transferência — de Unidade de Tratamento, CAJAMAR/SP para Unidade de Distribuição, SAO PAULO/SP',
  correios:true,localizacao_em:'30/11/2026 22:15',rastreio_lido_em:'01/12/2026 09:31',servico_envio:'SEDEX',postagem:'28/11/2026',previsao_transportadora:'03/12/2026',entregar_ate:null,entregue_em:null,problema:null,
  volta:null,situacao:'Em andamento',divergencia:'Plataforma diz enviado e a situação ainda é Em aberto',regra:{casou:true,resumo:['Situação: Em andamento','Mensagem Threema'],monitorar:true,resolvido:false},
  chamado:{protocolo:'2611070MEUH6DQQ',resolvido:false,origem:'devolucao'}},
 '311299':{plataforma:'Shopee',conta:'vortan',status:'Devolução solicitada',status_linhas:[],status_lido_em:'01/12/2026 09:41',rastreio:'BR2611309999X',localizacao:'Entregue',
  correios:false,localizacao_em:null,rastreio_lido_em:null,servico_envio:null,postagem:null,previsao_transportadora:null,entregar_ate:null,entregue_em:'30/11/2026 15:02',problema:'Destinatário ausente',
  volta:{rastreio:'BR2611RETURN1',localizacao:'A caminho do vendedor',em:'01/12/2026 08:00',grave:true},situacao:'Entregue',divergencia:null,regra:{casou:false,resumo:[],monitorar:false,resolvido:false},chamado:null}};
// 01/12/2026: o filtro "Logística" da barra (GET /api/pedidos-venda/logistica/urgentes): os grupos da Logística
// com os números dos pedidos de cada um.
const URGENTES={lido_em:'2026-12-01T12:40:00+00:00',grupos:[
 {chave:'problemas_sem_chamado',nome:'Problemas sem chamado',dica:'Situação "Problemas" e nenhum chamado aberto: ninguém está olhando.',grave:true,pedidos:1,numeros:['310854']},
 {chave:'problemas',nome:'Problemas',dica:'Todos os pedidos na situação "Problemas".',grave:false,pedidos:2,numeros:['303455','310854']},
 {chave:'sem_regra',nome:'Sem regra',dica:'Combinação de status que nenhuma regra da aba Status da Logística cobre: decidir lá.',grave:false,pedidos:0,numeros:[]},
 {chave:'divergencia',nome:'Divergência',dica:'A plataforma e o rastreio dizem coisas diferentes.',grave:false,pedidos:1,numeros:['311299']},
 {chave:'correios_parado',nome:'Correios parados',dica:'Sem movimento nos Correios há mais de 3 dias e ainda sem entrega.',grave:false,pedidos:1,numeros:['310854']},
 {chave:'monitorar',nome:'Monitorar',dica:'A regra da aba Status da Logística pede acompanhar.',grave:false,pedidos:1,numeros:['311214']}]};
// 02/12/2026: a coluna "Envio" (a chave `envios` da leitura em lote) e o filtro "Envio › Flex" (a chave
// `flex` da leitura dos grupos, só para quem vê o Flex: opção `flex` do setup).
const ENVIOS={'311214':{modo:'flex',nome:'Flex',detalhe:'self_service',fonte:'plataforma'},
 '310854':{modo:'agencia',nome:'Agência',detalhe:'xd_drop_off',fonte:'plataforma'},
 '311299':{modo:'correios',nome:'Correios',detalhe:'90006 · Correios',fonte:'plataforma'},
 '303455':{modo:'agencia',nome:'Agência',detalhe:null,fonte:'cadastro'}};
const FLEX={pedidos:2,numeros:['310854','311214']};
// O filtro inteiro (a chave `envio`): cada modo com os números dele; a Agência é o resto.
const ENVIO={opcoes:[
 {chave:'flex',nome:'Flex',dica:'Pedidos que a plataforma mandou pelo Flex (Mercado Livre e Shopee Entrega Direta).',numeros:['310854','311214']},
 {chave:'agencia',nome:'Agência',dica:'Os demais pedidos: os que não saíram por Flex, envio próprio nem Correios.',resto:true},
 {chave:'proprio',nome:'Envio próprio',dica:'Pedidos da Amazon com envio próprio (etiqueta pelo Melhor Envio).',numeros:[]},
 {chave:'correios',nome:'Correios',dica:'Pedidos que a plataforma mandou pelos Correios.',numeros:['311299']}],fora:[]};
const TROCAS={'311214':[
 {id:3,quando:'2026-11-29T09:13:41-03:00',data:'29/11/2026',hora:'09:13',de:{id:9,nome:'Atendido'},para:{id:6,nome:'Em aberto'},usuario:'Robô da Margem',observacao:null,fora_da_tabela:false},
 {id:2,quando:'2026-11-29T09:13:40-03:00',data:'29/11/2026',hora:'09:13',de:{id:83955,nome:'Aguardando Cancelamento'},para:{id:9,nome:'Atendido'},usuario:'Robô da Margem',observacao:null,fora_da_tabela:false},
 {id:1,quando:'2026-11-29T08:45:02-03:00',data:'29/11/2026',hora:'08:45',de:{id:6,nome:'Em aberto'},para:{id:83955,nome:'Aguardando Cancelamento'},usuario:'Robô da Margem',observacao:null,fora_da_tabela:false}],
 '310854':[{id:7,quando:'2026-11-27T17:33:00-03:00',data:'27/11/2026',hora:'17:33',de:{id:6,nome:'Em aberto'},para:{id:6,nome:'Em aberto'},usuario:'PROFESSOR',observacao:'vamos fazer um teste',fora_da_tabela:true}]};
const RESUMO={'2000016301250687':{number:'2000016301250687',channel:'ml',store_id:MARQUEZINI,store:'marquezini',plataforma:'ML',bling_number:'310854',created_at:'2026-11-27T10:00:00-03:00',source:null,
 cliente:{nome:'Cliente Marquezini',endereco:'Rua X, 123 · apto 4 · Centro',cep:'01310-100',cidade:'São Paulo / SP'},
 produtos:[{sku:'b112.16.20.24',nome:'Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa',quantidade:'1',valor_total:'639.73',kit:true,componentes:[{sku:'b112.16',nome:'Mala 16 Rosa',quantidade:'1',por_kit:'1'},{sku:'b112.20',nome:'Mala 20 Rosa',quantidade:'1',por_kit:'1'},{sku:'b112.24',nome:'Mala 24 Rosa',quantidade:'1',por_kit:'1'}]},
  {sku:'b115.16.20.24',nome:'Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Preto',quantidade:'1',valor_total:'678.88',kit:true,componentes:[{sku:'b115.16',nome:'Mala 16',quantidade:'1',por_kit:'1'}]}],
 totais:{produtos:'1318.61',desconto:'3.00',total:'1315.61'}}};
const ALTERACAO={id:1,quando:'2026-11-29T17:42:10-03:00',data:'29/11/2026',hora:'17:42',usuario:'harry potter',tipo:'produto_trocado',
 texto:'Produto trocado: Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa (b112.16.20.24) → Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Azul Claro (b111.16.20.24)',
 sku_antes:'b112.16.20.24',nome_antes:'Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa',sku_depois:'b111.16.20.24',nome_depois:'Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Azul Claro'};

// M-188/M-189: as alterações de incluir e tirar como a rota as devolve (o resto vem do pedido no teste).
const INCLUIDO={id:2,quando:'2026-11-30T10:05:00-03:00',data:'30/11/2026',hora:'10:05',usuario:'harry potter',tipo:'produto_incluido',sku_antes:null,nome_antes:null,quantidade:1,valor:0.01,sku_recebe:null};
const REMOVIDO={id:3,quando:'2026-11-30T10:10:00-03:00',data:'30/11/2026',hora:'10:10',usuario:'harry potter',tipo:'produto_removido',sku_depois:null,nome_depois:null};

// O modo consulta como o servidor de verdade o manda (consulta.state): a etiqueta fica FORA dos posts de
// leitura (baixar no Mercado Livre a marca como impressa lá). `labels: true` = a rota liberada (o que só
// muda com o OK do dono), para os testes da impressão.
// M-694 + M-703 (10/12/2026): a subaba Manutenção (GET /api/pedidos-venda/manutencao do DaVinci), os casos da prévia:
// m1 dg010.pi (o custo do registro do armazém: Ozarias, 70,00); m2 dg023.ra (o custo do produto sem tag, 2 unidades,
// Bogota, já finalizado); m3 a mala do maior nome (b030.18 inativo: o custo da Devolução); m4 sem cadastro e sem data
// da venda; m5 do Eletro. O Código vem SEMPRE sem a tag de envio (a ideia nova de 10/12/2026) e sem dica; a lista não
// traz o código do lançamento com a tag.
// M-695 (10/12/2026): os campos novos da lista (contrato m695: finalizado_resumo, pode_finalizar, estoque_status);
// m2 finalizado pela janela (com o resumo, o armazém à parte), m5 pela Devolução de antes (sem resumo).
// M-862: `entrada` = quando a peça entrou em Manutenção (a coluna Data); `data` = o dia da venda (o filtro Data).
// M-1048: `plataforma_codigo` (o símbolo antes do nº) no m1 e m5 (ML) e no m2 (Shopee); os outros sem ele, sem símbolo.
const MANUTENCAO=[
 {id:'m1',pedido_bling:'313500',pedido_marketplace:'2000018509205724',plataforma:'ML',plataforma_codigo:'ml',conta:'ML Marquezini',data:'2026-12-08',entrada:'2026-12-12T19:16:40-03:00',produto:'Uranyx F105 12.64 - Preto',quantidade:1,codigo:'dg010',custo:1720,custo_dica:'Custo do produto no Estoque',centro:'Celular',tecnico:'Ozarias',servico:null,valor:70,finalizado:null,finalizado_resumo:null,pode_finalizar:true,estoque_status:null},
 {id:'m2',pedido_bling:'313501',pedido_marketplace:'261028QWSD5BTF',plataforma:'Shopee',plataforma_codigo:'shopee',conta:'Shopee ATV',data:'2026-12-07',entrada:'2026-12-08T02:30:00+00:00',produto:'Uranyx A17 Pro Max 12.128 - Vermelho',quantidade:2,codigo:'dg023',custo:940,custo_dica:'Custo do produto no Estoque · 2 unidades de 470,00',centro:'Celular',tecnico:'Bogota',servico:null,valor:null,finalizado:'2026-12-09',finalizado_resumo:'Resolvido em 09/12/2026. dg023 voltou Novo ao armazém sp',pode_finalizar:false,estoque_status:'ok'},
 {id:'m3',pedido_bling:null,pedido_marketplace:'261119P0T83BCG',plataforma:'Shopee',conta:'Shopee Inova',data:'2026-12-05',entrada:'2026-12-06T09:05:00-03:00',produto:'Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14)',quantidade:1,codigo:'b030.18',custo:100,custo_dica:'b030.18 está inativo no Estoque: custo gravado na Devolução',centro:'Mala',tecnico:null,servico:null,valor:null,finalizado:null,finalizado_resumo:null,pode_finalizar:true,estoque_status:null},
 {id:'m4',pedido_bling:null,pedido_marketplace:'261026K38S60YH',plataforma:'TikTok',conta:'TikTok Vortan',data:null,entrada:null,produto:'Uranyx salvado',quantidade:1,codigo:'dg1017',custo:55.5,custo_dica:'dg1017 não tem cadastro no Estoque: custo gravado na Devolução',centro:'Celular',tecnico:null,servico:null,valor:null,finalizado:null,finalizado_resumo:null,pode_finalizar:true,estoque_status:null},
 {id:'m5',pedido_bling:'313510',pedido_marketplace:'2000019000000001',plataforma:'ML',plataforma_codigo:'ml',conta:'ML Fiore',data:'2026-12-01',entrada:'2026-12-02T14:00:00-03:00',produto:'Liquidificador Turbo 700W',quantidade:1,codigo:'uaf012',custo:89.9,custo_dica:'Custo do produto no Estoque',centro:'Eletro',tecnico:'Ozarias',servico:null,valor:25,finalizado:'2026-12-03',finalizado_resumo:null,pode_finalizar:false,estoque_status:'ok'},
];
// M-695 (10/12/2026): o Finalizar (contrato m695). Mais 3 lançamentos para os casos da janela: m6 em vários armazéns
// ativos (dg107: ci de origem, pi e sp), m7 já z com cadastro (z0399: volta ao próprio z) e m8 já z sem cadastro
// (z0391: cadastro com o próprio código). PREVIAS = a resposta do GET /api/pedidos-venda/manutencao/{id}/finalizar
// de cada pendente: m1 Novo num armazém só (e o Salvado cria o z2840); m3 a mala sem tag excluída (reabilita o próprio
// produto) e o Salvado com campos faltando; m4 sem cadastro (Novo desligado, Salvado cria o z2840 perguntando o NCM).
// O código sempre sem a tag; o armazém à parte (`armazem` = a escolha que o POST manda, ".pi"; "" = o próprio produto;
// `nome` = o que a tela mostra); o código com a tag em que a entrada é lançada nunca vem do DaVinci.
// M-868 (14/12/2026): a subaba Devolução (GET /api/pedidos-venda/devolucoes, o contrato da M-867): uma linha por PEÇA,
// o Financeiro igual em todas as peças do mesmo pedido. A chave do pedido é {numero: pedido_bling, bling_id}: o 313802
// existe duas vezes (o número do sistema se repete entre anos), com bling_id diferentes. Tudo inventado.
// M-1004 (17/12/2026): cada peça com a Equipe (o nome) e o Centro de custo do produto (M-1003) e o código da plataforma.
const devolvida=(id,o)=>({id,pedido_bling:null,bling_id:null,pedido_marketplace:null,plataforma:null,plataforma_codigo:null,conta:null,equipe:null,centro_custo:null,descricao:null,codigo:null,custo:null,custo_dica:null,
 data_devolucao:null,dia_devolucao:o.data_devolucao?o.data_devolucao.slice(0,10):null,data_pedido:null,situacao:'Resolvido',situacao_id:545902,financeiro:'pode',financeiro_lancado_em:null,pode_financeiro:(o.financeiro||'pode')==='pode',...o});
const P801={pedido_bling:'313801',bling_id:25000000801,pedido_marketplace:'261202TESTE801',plataforma:'Shopee',plataforma_codigo:'shopee',conta:'Shopee Atlas',equipe:'Equipe 2',centro_custo:'Celular',data_pedido:'2026-12-02',data_devolucao:'2026-12-12T19:16:00-03:00',situacao:'Manutenção',situacao_id:84677,financeiro:'espera_manutencao'};
const P803={pedido_bling:'313803',bling_id:25000000803,pedido_marketplace:'261124TESTE803',plataforma:'Shopee',plataforma_codigo:'shopee',conta:'Shopee Atlas',equipe:'Equipe 2',centro_custo:'Mala',data_pedido:'2026-11-24',data_devolucao:'2026-12-13T22:30:00-03:00'};
const DEVOLUCOES=[
 devolvida('d802',{pedido_bling:'313802',bling_id:25000000802,pedido_marketplace:'2000010000000802',plataforma:'ML',plataforma_codigo:'ml',conta:'ML Marquezini',equipe:'Equipe 1',centro_custo:'Celular',data_pedido:'2026-12-05',data_devolucao:'2026-12-14T09:05:00-03:00',descricao:'Uranyx F105 12.64 - Preto',codigo:'dg010',custo:1720,custo_dica:'Custo do produto no Estoque'}),
 ...['Mala Lisa M2 tamanho 20 - Preto','Mala Lisa M2 tamanho 20 - Rosa','Mala Lisa M2 tamanho 24 - Preto','Mala Lisa M2 tamanho 24 - Rosa','Mala Lisa M2 tamanho 28 - Preto','Mala Lisa M2 tamanho 28 - Rosa'].map((descricao,n)=>devolvida(`d803${n+1}`,{...P803,descricao,codigo:`b030.${18+n}`,custo:100})),
 ...['Uranyx S7 32.256','Carregador A001','Capa S7'].map((descricao,n)=>devolvida(`d801${n+1}`,{...P801,descricao,codigo:['dg070','a001','a009'][n],custo:[860,20,5][n]})),
 devolvida('d804',{pedido_bling:'313804',bling_id:25000000804,pedido_marketplace:'587000000000804',plataforma:'TikTok',plataforma_codigo:'tiktok',conta:'TikTok Vortan',equipe:'Equipe 3',centro_custo:'Celular',data_pedido:'2026-12-01',data_devolucao:'2026-12-11T10:00:00-03:00',descricao:'Uranyx Note 13',codigo:'dg107',custo:980,financeiro:'lancado',financeiro_lancado_em:'2026-12-14T23:30:00-03:00'}),
 devolvida('d805',{pedido_bling:'313805',bling_id:25000000805,pedido_marketplace:'2000010000000805',plataforma:'ML',plataforma_codigo:'ml',conta:'ML Fiore',centro_custo:'Eletro',data_pedido:'2026-12-01',data_devolucao:'2026-12-10T08:00:00-03:00',descricao:'Liquidificador Turbo 700W',codigo:'uaf012',custo:89.9,situacao:'Problemas',situacao_id:83960,financeiro:'espera_chamado'}),
 devolvida('d902',{pedido_bling:'313802',bling_id:19000000902,pedido_marketplace:'2000010000000902',plataforma:'ML',plataforma_codigo:'ml',conta:'ML Fiore',equipe:'Equipe 1',centro_custo:'Celular',data_pedido:'2025-12-20',data_devolucao:'2026-12-02T11:00:00-03:00',descricao:'Uranyx A17',codigo:'dg023',custo:470}),
 devolvida('d806',{pedido_bling:'290806',bling_id:24000000806,data_devolucao:'2026-11-20T15:40:00-03:00',financeiro:'finalizado'}),
];
const MANUTENCAO_M695=[...MANUTENCAO,
 {id:'m6',pedido_bling:'313520',pedido_marketplace:'587417757030843409',plataforma:'TikTok',conta:'TikTok Vortan',data:'2026-12-06',produto:'Uranyx Note 13 8.256 - Azul',quantidade:1,codigo:'dg107',custo:980,custo_dica:'Custo do produto no Estoque',centro:'Celular',tecnico:'Ozarias',servico:null,valor:150,finalizado:null,finalizado_resumo:null,pode_finalizar:true,estoque_status:null},
 {id:'m7',pedido_bling:'313521',pedido_marketplace:'2000015342626300',plataforma:'ML',conta:'ML Marquezini',data:'2026-12-04',produto:'Uranyx A17 SALVADO',quantidade:1,codigo:'z0399',custo:300,custo_dica:'Custo do produto no Estoque',centro:'Celular',tecnico:'Bogota',servico:null,valor:90,finalizado:null,finalizado_resumo:null,pode_finalizar:true,estoque_status:null},
 {id:'m8',pedido_bling:'313522',pedido_marketplace:'2000015342626301',plataforma:'ML',conta:'ML Fiore',data:'2026-12-02',produto:'Uranyx F105 salvado',quantidade:2,codigo:'z0391',custo:560,custo_dica:'z0391 não tem cadastro no Estoque: custo gravado na Devolução',centro:'Celular',tecnico:'Bogota',servico:null,valor:120,finalizado:null,finalizado_resumo:null,pode_finalizar:true,estoque_status:null},
];
const SALVADO_Z2840={acao:'criar',codigo:'z2840',texto:'Cria o z2840 · Produto com a mesma Descrição, Condição Salvado, sem kits. Entrada de 1 unidade',faltam:[]};
const OUTRAS_PECAS=[{codigo:'a001',condicao:'Novo'}];
const PREVIAS={
 m1:{id:'m1',pedido:'2000018509205724',produto:'Uranyx F105 12.64 - Preto',codigo:'dg010',quantidade:1,valor:70,valor_vazio_aviso:false,outras_pecas:OUTRAS_PECAS,
  novo:{ligado:true,motivo:null,aviso:null,armazens:[{armazem:'.pi',nome:'pi',origem:true,ativo:true,texto:'Armazém pi · Entrada de 1 unidade, no armazém de origem'}],escolha_unica:true,reabilita:false,texto:'Armazém pi · Entrada de 1 unidade, no armazém de origem'},
  salvado:SALVADO_Z2840,finalizado:null},
 m3:{id:'m3',pedido:'261119P0T83BCG',produto:'Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14)',codigo:'b030.18',quantidade:1,valor:null,valor_vazio_aviso:true,outras_pecas:[],
  novo:{ligado:true,motivo:null,aviso:null,armazens:[{armazem:'',nome:'cd',origem:true,ativo:false,texto:'Reabilita o b030.18, que foi excluído, e dá entrada de 1 unidade'}],escolha_unica:true,reabilita:true,texto:'Reabilita o b030.18, que foi excluído, e dá entrada de 1 unidade'},
  salvado:{acao:'criar',codigo:'z2840',texto:'Cria o z2840 · Produto com a mesma Descrição, Condição Salvado, sem kits. Entrada de 1 unidade',
   faltam:[{campo:'cor',rotulo:'Cor',tipo:'lista',opcoes:[{id:'cor-1',nome:'Cinza Escuro'},{id:'cor-2',nome:'Preto'}]},{campo:'ncm',rotulo:'NCM',tipo:'texto',opcoes:[]}]},finalizado:null},
 m4:{id:'m4',pedido:'261026K38S60YH',produto:'Uranyx salvado',codigo:'dg1017',quantidade:1,valor:null,valor_vazio_aviso:true,outras_pecas:[{codigo:'a001',condicao:'Extraviado'},{codigo:'a076',condicao:'Novo'}],
  novo:{ligado:false,motivo:'Sem cadastro no Estoque',aviso:'Sem cadastro no Estoque: só pode voltar como Salvado.',armazens:[],escolha_unica:true,reabilita:false,texto:null},
  salvado:{acao:'criar',codigo:'z2840',texto:'Cria o z2840 · Descrição e custo do lançamento, Condição Salvado, sem kits. Entrada de 1 unidade',faltam:[{campo:'ncm',rotulo:'NCM',tipo:'texto',opcoes:[]}]},finalizado:null},
 m6:{id:'m6',pedido:'587417757030843409',produto:'Uranyx Note 13 8.256 - Azul',codigo:'dg107',quantidade:1,valor:150,valor_vazio_aviso:false,outras_pecas:OUTRAS_PECAS,
  novo:{ligado:true,motivo:null,aviso:null,armazens:[{armazem:'.ci',nome:'ci',origem:true,ativo:true,texto:'Armazém ci · Entrada de 1 unidade, no armazém de origem'},{armazem:'.pi',nome:'pi',origem:false,ativo:true,texto:'Armazém pi · Entrada de 1 unidade, fora do armazém de origem (ci)'},{armazem:'.sp',nome:'sp',origem:false,ativo:true,texto:'Armazém sp · Entrada de 1 unidade, fora do armazém de origem (ci)'}],escolha_unica:false,reabilita:false,texto:'Armazém ci · Entrada de 1 unidade, no armazém de origem'},
  salvado:SALVADO_Z2840,finalizado:null},
 m7:{id:'m7',pedido:'2000015342626300',produto:'Uranyx A17 SALVADO',codigo:'z0399',quantidade:1,valor:90,valor_vazio_aviso:false,outras_pecas:[],
  novo:{ligado:false,motivo:'Produto já é salvado',aviso:'Produto já é salvado: só pode voltar como Salvado.',armazens:[],escolha_unica:true,reabilita:false,texto:null},
  salvado:{acao:'voltar',codigo:'z0399',texto:'Volta ao z0399, sem número novo · Entrada de 1 unidade',faltam:[]},finalizado:null},
 m8:{id:'m8',pedido:'2000015342626301',produto:'Uranyx F105 salvado',codigo:'z0391',quantidade:2,valor:120,valor_vazio_aviso:false,outras_pecas:[],
  novo:{ligado:false,motivo:'Produto já é salvado',aviso:'Produto já é salvado: só pode voltar como Salvado.',armazens:[],escolha_unica:true,reabilita:false,texto:null},
  salvado:{acao:'criar_mesmo_codigo',codigo:'z0391',texto:'Cria o cadastro do z0391 com o próprio código · Condição Salvado, sem kits. Entrada de 2 unidades',faltam:[]},finalizado:null},
};
// O POST do dublê, como o contrato: confere a condição, o armazém do Novo e os campos do Salvado; grava na linha (vale
// na próxima leitura da lista e da prévia); repetir com a mesma condição devolve o estado gravado (sem nova entrada).
const FIN_DIA='2026-12-10',FIN_DIA_BR='10/12/2026',FIN_MSG='Finalizado: a situação do pedido passa para Resolvido.';
function finalizarDuble(f,id,body){
 const item=f.manutencao.find(i=>i.id===id),previa=f.previas[id];
 const recusa=(status,code,message,mais={})=>[status,{detail:{code,message,...mais}}];
 if(!item||!previa)return recusa(404,'lancamento_nao_encontrado','Lançamento não encontrado: atualize a lista.');
 if(item.finalizado){
  if(item.fin&&item.fin.condicao===body?.condicao)return [200,{...item.fin,mensagem:FIN_MSG}];
  return recusa(409,'ja_finalizado',`Este lançamento já foi finalizado em ${item.finalizado.split('-').reverse().join('/')}.`);
 }
 if(!['Novo','Salvado'].includes(body?.condicao))return recusa(422,'condicao_invalida','Escolha a condição: Novo ou Salvado.');
 let codigo,armazem=null,resumo;
 if(body.condicao==='Novo'){
  if(!previa.novo.ligado)return recusa(422,'novo_indisponivel',previa.novo.aviso||`${previa.novo.motivo}: só pode voltar como Salvado.`);
  const a=typeof body.armazem==='string'?previa.novo.armazens.find(x=>x.armazem===body.armazem):null;
  if(!a)return recusa(422,'codigo_invalido','Escolha um dos armazéns da janela.');
  codigo=previa.codigo;armazem=a.nome;resumo=`Resolvido em ${FIN_DIA_BR}. ${previa.codigo} voltou Novo${a.nome?` ao armazém ${a.nome}`:''}`;
 }else{
  const faltam=(previa.salvado.faltam||[]).filter(c=>!String(body.campos?.[c.campo]??'').trim());
  if(faltam.length)return recusa(422,'faltam_campos',`Falta preencher: ${faltam.map(c=>c.rotulo).join(', ')}.`,{faltam});
  codigo=previa.salvado.codigo;resumo=`Resolvido em ${FIN_DIA_BR}. ${codigo} voltou Salvado${previa.salvado.acao==='voltar'?'':' (cadastro criado)'}`;
 }
 item.fin={id,finalizado:FIN_DIA,condicao:body.condicao,codigo,armazem,estoque_status:'ok',resumo,situacao:'Resolvido'};
 Object.assign(item,{finalizado:FIN_DIA,finalizado_resumo:resumo,pode_finalizar:false,estoque_status:'ok'});
 return [200,{...item.fin,mensagem:FIN_MSG}];
}

// M-913: {texto do Status na plataforma: [números do sistema]}, o do exemplo aprovado em 15/12/2026 (números inventados).
const STATUS_TODOS={'Pago | Pendente | Programado':['310854','311299'],'Pago | Pronto p/ envio | Aguardando NF':['311214']};
function contagensDe(f,body){
 const out={previsao:f.contagens.previsao};
 if(body.sim_nao)out.sim_nao=Object.fromEntries(Object.entries(body.sim_nao).map(([k,v])=>[k,f.contagens.sim_nao?.[k]||{sim:v.numeros.length,nao:f.total-v.numeros.length}]));
 if(body.status_plataforma)out.status=f.contagens.status||{'Pago | Pendente | Programado':144,'Pago | Pronto p/ envio | Aguardando NF':1,Processado:1,sem:1};
 return out;
}
function fake(opts={}){
 const consulta=opts.consulta===false?{active:false,read_posts:[]}:{active:true,reason:'automático',message:'Modo consulta: o Bling manda.',
  read_posts:['/api/erp-local/store-sales/tracking','/api/erp-local/store-sales/lista','/api/erp-local/store-sales/excel',...(opts.labels===true?['/api/erp-local/store-sales/labels']:[])],writes:['/api/erp-local/store-sales/comprador']};
 const f={calls:[],held:{},total:197,vendas:plain(VENDAS),alt:{},altResp:null,trocarResp:null,resumoResp:null,situacoesResp:null,excelResp:null,labelResp:null,
  // M-188/M-189/M-190: o que a rota das ALTERAÇÕES traz a mais por pedido (pode_incluir, pode_tirar,
  // estoque) e o que as rotas que gravam devolvem depois (`depois`, que passa a valer no GET também).
  // `aviso`: o 201 do Incluir/Tirar com o pedido mudado, mas o total ou as parcelas não (a nota segura).
  altExtra:{},cupom:{},cupomResp:null,depois:{},incluirResp:null,tirarResp:null,buscaResp:null,aviso:null,
  // M-1012: a nota do pedido no DaVinci (`f.nota[n]` = as linhas; `f.notaResp` = a resposta inteira, para o erro).
  nota:{},notaResp:null,
  // 30/11/2026: o Mudar situação (`sit`, `feitas`, `mudarResp`) e as Ocorrências do pedido.
  mudarResp:null,sit:{},feitas:{},ocorrencias:{}};
 // 01/12/2026: a coluna Status (`logistica`; `logisticaErro` = a rota não existe, a API antiga) e o
 // painel dela (`casos`, `casoResp`).
 // O filtro "Logística": `urgentes` null = a rota não existe (a API antiga); `urgentesErro` = fora do ar.
 f.urgentes=opts.urgentes===false?null:plain(opts.flex==='antiga'?{...URGENTES,flex:FLEX}:opts.flex?{...URGENTES,flex:FLEX,envio:ENVIO}:URGENTES);f.urgentesErro=false;f.envios=opts.envios===false?null:plain(ENVIOS);
 f.logistica=plain(LOGISTICA);f.casos=plain(CASOS);f.logisticaErro=opts.logisticaErro===true;f.casoResp=null;
 // 08/12/2026: etiqueta, impressão, horário de corte e vídeos (POST /api/pedidos-venda/expedicao), por número
 // do sistema (`expedicao`); `expedicaoErro` = a rota não existe (a API antiga).
 f.expedicao=plain(opts.expedicao||{});f.expedicaoErro=opts.expedicaoErro===true;
 // M-696 (10/12/2026): a coluna Reembolso (POST /api/pedidos-venda/reembolso), os pedidos com o Valor do conserto
 // digitado na Manutenção ({chave: {valor, pedido_bling, pedido_marketplace}}); `numeros` (do sistema ou do
 // marketplace) escolhe os da página e `null`, todos (o Excel). `reembolsoErro` = a rota não existe (a API antiga).
 f.reembolso=plain(opts.reembolso||{});f.reembolsoErro=opts.reembolsoErro===true;
 // M-694: a lista da Manutenção (`manutencao`), os cadastros (`tecnicos`, `servicos`: vazios até a P-683), se o
 // Estoque foi lido e se a pessoa grava; `manutencaoResp` = outra resposta da lista; `gravarResp` = a do PATCH.
 // O PATCH muda a linha do dublê (vale na próxima leitura), como o DaVinci.
 f.manutencao=plain(opts.manutencao||MANUTENCAO);f.tecnicos=plain(opts.tecnicos||[]);f.servicos=plain(opts.servicos||[]);
 f.estoqueLido=opts.estoqueLido!==false;f.podeEditar=opts.podeEditar!==false;f.manutencaoResp=null;f.gravarResp=null;
 // M-866: só com `podeFinanceiro` (o administrador) a lista traz o pode_financeiro do alto; os itens, os do teste.
 f.podeFinanceiro=opts.podeFinanceiro===true;
 // M-695: as prévias da janela Finalizar (`previas`, por id) e as respostas fora do comum: `previaResp` (o GET) e
 // `finalizarResp` ([status, corpo] ou uma função que devolve isso; null segue o dublê).
 f.previas=plain(opts.previas||PREVIAS);f.previaResp=null;f.finalizarResp=null;
 // M-868: a subaba Devolução: `devolucoes` (as linhas), `administrador` (false = quem não é: sem o Financeiro, como o
 // DaVinci responde); `devolucoesResp`, `devolucaoPreviaResp` e `devolucaoLancarResp` = outra resposta ([status, corpo]);
 // `fornecedores` e `valorPedido` = o que a janela do Financeiro lê (financeiro-lancar.js).
 f.devolucoes=plain(opts.devolucoes||DEVOLUCOES);f.administrador=opts.administrador!==false;f.devolucoesResp=null;f.devolucaoPreviaResp=null;f.devolucaoLancarResp=null;
 f.fornecedores=plain(opts.fornecedores||[{id:'11111111-1111-4111-8111-111111111111',nome:'Fornecedor Beta'},{id:'22222222-2222-4222-8222-222222222222',nome:'Fornecedor Alfa'}]);f.valorPedido=12;
 // A impressão em lote do Controle de Estoque (POST /api/estoque/pedidos/etiquetas): o PDF com as etiquetas
 // pedidas; `etiquetasResp` = outra resposta (404 sem etiqueta, 403 de outra equipe).
 f.etiquetasResp=null;
 // 11/12/2026, Data > "Dia do envio": os números (do sistema) dos pedidos enviados no período que o DaVinci devolve ao
 // administrador (POST /api/pedidos-venda/enviados); `enviadosErro` = o DaVinci fora do ar; `enviadosResp` = outra resposta.
 f.enviados=plain(opts.enviados||[]);f.enviadosErro=opts.enviadosErro===true;f.enviadosResp=null;
 // M-817 (12/12/2026): o filtro Corte da barra (GET /api/pedidos-venda/cortes): `cortes` = a leitura ({lido_em, hoje, dias,
 // sem_corte}); sem ela, a rota não existe (404, a API de antes); `cortesResp` = outra resposta.
 f.cortes=opts.cortes?plain(opts.cortes):null;f.cortesResp=null;
 f.plataformas=plain(opts.plataformas||PLATAFORMAS);f.opcoes=null;
 // M-912 (15/12/2026, Prévia 163): `contagens`, com quantos pedidos há em cada opção dos "Filtrar" do Layout: a da
 // previsão vai em toda lista (M-908); `contagens` null = o ERP de antes. `quantos(corpo)` = o total da lista com aquele
 // corpo (sem ele, ou devolvendo undefined, o de sempre).
 f.contagens=opts.contagens===null?null:plain(opts.contagens||{previsao:{vencida:0,hoje:2,amanha:2,depois:142,sem:1}});f.quantos=opts.quantos||null;
 // M-913: os números da lista inteira (DaVinci, M-910): `statusTodos` = {texto: [números]}, que o urgentes só manda com
 // ?status=1 (null = a API de antes, que não o conhece); `numerosTodos` = o POST /expedicao/numeros. As contagens de
 // `sim_nao` e `status` (M-909) só voltam para o que veio no corpo.
 f.statusTodos=opts.statusTodos===null?null:plain(opts.statusTodos||STATUS_TODOS);f.numerosTodos=plain(opts.numerosTodos||{video_envio:[],video_devolucao:[],devolucao:[]});f.numerosErro=false;
 f.state={products:plain(PRODUTOS),deposits:[{id:'geral',name:'Geral'}],orders:[],purchases:[],movements:[],events:[],accounts:[],situations:{names:NOMES,orders:{}},consulta,plataformas_cadastro:f.plataformas};
 // Segura a resposta de um caminho até f.release(caminho) (para ver o "Carregando…").
 f.hold=p=>{let open;const gate=new Promise(r=>{open=r;});f.held[p]={gate,open};};
 f.release=p=>{const h=f.held[p];delete f.held[p];h?.open();};
 f.handle=async(url,options={})=>{
  const u=new URL(url,'http://127.0.0.1:8765'),method=String(options.method||'GET').toUpperCase(),body=options.body?JSON.parse(options.body):null;
  f.calls.push({path:u.pathname,params:Object.fromEntries(u.searchParams),search:u.search,method,body,headers:options.headers||{},credentials:options.credentials});
  if(f.held[u.pathname])await f.held[u.pathname].gate;
  // `rotas` (opção): outras rotas de quem usa estes dublês (a aba Flex, flex_dubles.cjs); o que ela
  // devolver vale; sem resposta, seguem as daqui.
  if(typeof opts.rotas==='function'){const extra=await opts.rotas({u,method,body,f});if(extra)return extra;}
  const reply=(status,data,headers={})=>({ok:status<400,status,headers:{get:k=>headers[k]??null},json:async()=>plain(data),blob:async()=>new Blob(['%PDF'])});
  if(u.pathname==='/api/erp-local/state')return reply(200,f.state);
  if(/^\/api\/(produto-cadastros|produto-midias)\//.test(u.pathname))return reply(503,{});
  if(u.pathname==='/api/produto-regras/lista')return f.regrasErro?reply(503,{}):reply(200,{produtos:plain(Object.fromEntries(body.produtos.filter(p=>REGRAS[p.sku]).map(p=>[p.sku,REGRAS[p.sku]]))),ignorados:[]});
  if(u.pathname==='/api/chamados/por-pedidos')return f.chamadosErro?reply(503,{}):reply(200,{pedidos:plain(CHAMADOS)});
  if(u.pathname==='/api/pedidos-venda/logistica/urgentes')return f.urgentesErro?reply(503,{}):f.urgentes?reply(200,{...f.urgentes,...(u.searchParams.get('status')==='1'&&f.statusTodos?{status:f.statusTodos}:{})}):reply(404,{});
  if(u.pathname==='/api/pedidos-venda/expedicao/numeros')return f.numerosErro?reply(503,{}):reply(200,f.numerosTodos);
  if(u.pathname==='/api/pedidos-venda/logistica')return f.logisticaErro?reply(404,{}):reply(200,{...(f.envios?{envios:Object.fromEntries(body.numeros.filter(n=>f.envios[n]).map(n=>[n,f.envios[n]]))}:{}),pedidos:Object.fromEntries(body.numeros.filter(n=>f.logistica[n]).map(n=>[n,f.logistica[n]]))});
  if(u.pathname==='/api/pedidos-venda/expedicao')return f.expedicaoErro?reply(404,{}):reply(200,{pedidos:Object.fromEntries(body.numeros.filter(n=>f.expedicao[n]).map(n=>[n,f.expedicao[n]]))});
  if(u.pathname==='/api/pedidos-venda/manutencao'&&method==='GET'){
   if(f.manutencaoResp)return reply(...f.manutencaoResp);
   return reply(200,{itens:f.manutencao,tecnicos:f.tecnicos,servicos:f.servicos,estoque_lido:f.estoqueLido,pode_editar:f.podeEditar,pode_financeiro:f.podeFinanceiro});
  }
  if(u.pathname==='/api/pedidos-venda/devolucoes'&&method==='GET'){
   if(f.devolucoesResp)return reply(...f.devolucoesResp);
   return reply(200,{pode_financeiro:f.administrador,estoque_lido:f.estoqueLido,itens:f.administrador?f.devolucoes:f.devolucoes.map(i=>({...i,financeiro:null,financeiro_lancado_em:null,pode_financeiro:false}))});
  }
  if(u.pathname==='/api/pedidos-venda/devolucoes/financeiro/previa'||u.pathname==='/api/pedidos-venda/devolucoes/financeiro'){
   const previa=u.pathname.endsWith('/previa'),fora=previa?f.devolucaoPreviaResp:f.devolucaoLancarResp;if(fora)return reply(...fora);
   const pecas=p=>f.devolucoes.filter(i=>i.pedido_bling===p.numero&&i.bling_id===p.bling_id);
   for(const p of body.pedidos)if(pecas(p)[0]?.financeiro!=='pode')return reply(409,{detail:{code:'ja_lancado',message:`Pedido já lançado no Financeiro. Pedido ${pecas(p)[0]?.pedido_marketplace||p.numero}.`,pedidos:[p]}});
   const total=Math.round(body.pedidos.length*f.valorPedido*100)/100;
   if(previa)return reply(200,{linhas:body.pedidos.map(p=>{const l=pecas(p);return {numero:p.numero,bling_id:p.bling_id,pedido:l[0].pedido_marketplace||p.numero,pecas:l.length,descricao:[...new Set(l.map(i=>i.descricao))].join(' · '),data:l.at(-1).data_devolucao,valor:f.valorPedido};}),total,centro_custo:null,regra:{valor_pedido:f.valorPedido}});
   const em='2026-12-14T15:00:00-03:00';for(const p of body.pedidos)for(const i of pecas(p))Object.assign(i,{financeiro:'lancado',financeiro_lancado_em:em,pode_financeiro:false});
   return reply(201,{conta_id:'33333333-3333-4333-8333-333333333333',lancado_em:em,total,linhas:body.pedidos.length});
  }
  if(u.pathname==='/api/financeiro/regras/devolucao'){if(method==='PUT')f.valorPedido=Number(body.valor_pedido??body.regra?.valor_pedido);return reply(200,{tabela:'devolucao',regra:{valor_pedido:f.valorPedido}});}
  const fin=u.pathname.match(/^\/api\/pedidos-venda\/manutencao\/([^/]+)\/finalizar$/);
  if(fin){
   const id=decodeURIComponent(fin[1]);
   if(method==='GET'){
    if(f.previaResp)return reply(...f.previaResp);
    const item=f.manutencao.find(i=>i.id===id),previa=f.previas[id];
    if(!item||!previa)return reply(404,{detail:{code:'lancamento_nao_encontrado',message:'Lançamento não encontrado: atualize a lista.'}});
    return reply(200,{...previa,finalizado:item.fin?{em:item.fin.finalizado,condicao:item.fin.condicao,codigo:item.fin.codigo,armazem:item.fin.armazem,resumo:item.fin.resumo}:previa.finalizado});
   }
   if(method==='POST'){
    const extra=typeof f.finalizarResp==='function'?f.finalizarResp({id,body}):f.finalizarResp;
    return reply(...(extra||finalizarDuble(f,id,body)));
   }
  }
  if(u.pathname.startsWith('/api/pedidos-venda/manutencao/')&&method==='PATCH'){
   if(f.gravarResp)return reply(...f.gravarResp);
   const item=f.manutencao.find(i=>i.id===decodeURIComponent(u.pathname.split('/').pop()));
   if(!item)return reply(404,{detail:{code:'lancamento_nao_encontrado',message:'Lançamento não encontrado: atualize a lista.'}});
   // M-838: a aba de antes (servico/valor) recebe 409; `servicos` = a lista inteira, cada valor até o máximo do
   // cadastro (`servicos` do fake: [{nome, valor_maximo}]); o Serviço por vírgula e o Valor = a soma.
   if('servico' in body||'valor' in body)return reply(409,{detail:{code:'tela_velha',message:'A Manutenção mudou: atualize a página (F5) e escolha os serviços de novo.'}});
   if('tecnico' in body)item.tecnico=body.tecnico;
   if('servicos' in body){
    const lista=[];
    for(const s of body.servicos||[]){
     const max=f.servicos.find(x=>x.nome===s.nome)?.valor_maximo??null;
     if(max!==null&&s.valor>max)return reply(422,{detail:{code:'acima_do_maximo',message:`${s.nome}: máximo R$ ${max.toFixed(2).replace('.',',')}`}});
     lista.push({nome:s.nome,valor:s.valor,maximo:max});
    }
    item.servicos=lista;item.servico=lista.map(s=>s.nome).join(', ')||null;item.valor=lista.length?Math.round(lista.reduce((n,s)=>n+s.valor,0)*100)/100:null;
   }
   // `chamado` do fake = o pedaço da parte C na resposta (conferência no ar 14/12).
   return reply(200,{id:item.id,tecnico:item.tecnico,servicos:item.servicos||[],servico:item.servico,valor:item.valor,...(f.chamado?{chamado:f.chamado}:{})});
  }
  if(u.pathname==='/api/pedidos-venda/reembolso'){
   if(f.reembolsoErro)return reply(404,{});
   const so=Array.isArray(body?.numeros)?new Set(body.numeros):null;
   return reply(200,{pedidos:Object.fromEntries(Object.entries(f.reembolso).filter(([k,v])=>!so||[k,v.pedido_bling,v.pedido_marketplace].some(n=>so.has(n))))});
  }
  if(u.pathname==='/api/pedidos-venda/cortes')return f.cortesResp?reply(...f.cortesResp):f.cortes?reply(200,f.cortes):reply(404,{});
  if(u.pathname==='/api/pedidos-venda/enviados')return f.enviadosErro?reply(503,{}):f.enviadosResp?reply(...f.enviadosResp):reply(200,{de:body.de,ate:body.ate,numeros:f.enviados});
  if(u.pathname==='/api/estoque/pedidos/etiquetas')return f.etiquetasResp?reply(...f.etiquetasResp):reply(200,body.guardar?{baixar:`/api/estoque/pedidos/etiquetas/baixar/etiquetas_${body.incluir_relatorio?'relatorio':'lote'}_${body.pedidos.length}`,total:body.pedidos.length}:{});
  if(u.pathname==='/api/erp-local/store-sales/lista'){
   // `numeros` (o filtro "Logística"): só os pedidos com um desses números, do sistema ou da conta.
   const so=Array.isArray(body.numeros)?new Set(body.numeros):null;
   // `numeros_fora` (o filtro "Envio" com a Agência marcada): todos menos os pedidos com um desses números.
   const fora=Array.isArray(body.numeros_fora)?new Set(body.numeros_fora):null,passa=v=>!fora||!(fora.has(String(v.bling_number))||fora.has(String(v.number)));
   let items=body.q==='nada'?[]:(so?f.vendas.filter(v=>so.has(String(v.bling_number))||so.has(String(v.number))):f.vendas).filter(passa);
   // `enviados` (11/12/2026, a Data pelo dia do envio): só os pedidos com um desses números do SISTEMA.
   const enviados=Array.isArray(body.enviados)?new Set(body.enviados.map(String)):null;
   if(enviados)items=items.filter(v=>enviados.has(String(v.bling_number)));
   // `ordem` (08/12/2026, o clique no cabeçalho): o servidor ordena; aqui, qualquer ordem que não a de fábrica vem ao contrário.
   if(body.ordem&&body.ordem!=='data_desc')items=[...items].reverse();
   const quantos=f.quantos?.(body);
   return reply(200,{items,total:quantos!==undefined?quantos:body.q==='nada'?0:so||fora||enviados?items.length:f.total,offset:body.offset,limit:body.limit,...(f.contagens?{contagens:contagensDe(f,body)}:{}),...(f.fora===undefined?{}:{fora_do_filtro:f.fora}),situations:{6:'Em aberto',15:'Em andamento',21:'Em digitação'},opcoes:f.opcoes||OPCOES,plataformas_cadastro:f.plataformas,equipes_cadastro:f.equipes});
  }
  if(u.pathname==='/api/erp-local/store-sales/excel')return f.excelResp?reply(...f.excelResp):reply(200,{}, {'Content-Type':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'});
  if(u.pathname==='/api/erp-local/store-sales/labels')return f.labelResp?reply(...f.labelResp):reply(200,{},{'X-Labels-Missing':'0'});
  if(u.pathname==='/api/erp-local/store-sales/tracking')return reply(200,{tracking_number:'BR123',status:'Postado'});
  // `f.comprador` (08/12/2026): o cliente e o endereço que a janela da venda mostra; o "Alterar cliente
  // e endereço" grava em /store-sales/comprador e devolve a janela de novo, com o que mudou.
  const janela=(numero,canal,conta,mais={})=>({number:numero,channel:canal,store_id:conta,store:'conta',status:'paid',items:[],item_count:0,quantity_sum:0,items_total:'0',freight:null,discount:null,order_total:'0',orders:[numero],fulfilled_by:'MERCHANT',recipient:{},buyer:{},missing:[],manual:false,edits:[],...(f.comprador||{}),...mais});
  // `f.detalheResp` (M-787): a resposta da ficha quando ela falha (404 = a venda não foi achada).
  if(u.pathname==='/api/erp-local/store-sales/detail')return f.detalheResp?reply(...f.detalheResp):reply(200,janela(u.searchParams.get('number'),u.searchParams.get('channel'),u.searchParams.get('store')));
  if(u.pathname==='/api/erp-local/store-sales/comprador'){
   if(f.compradorResp)return reply(...f.compradorResp);
   const antes=f.comprador||{},mudou=[];
   for(const [lado,nomes] of [['buyer',{name:'Cliente',document:'CPF/CNPJ'}],['recipient',{name:'Nome',postal_code:'CEP',state:'UF',city:'Cidade',district:'Bairro',street:'Endereço',number:'Número',complement:'Complemento',phone:'Telefone'}]])for(const [k,nome] of Object.entries(nomes))if(String((antes[lado]||{})[k]??'')!==String((body[lado]||{})[k]??''))mudou.push(nome);
   f.comprador={...antes,buyer:body.buyer,recipient:body.recipient,missing:[],manual:true,edits:mudou.length?[{actor:'Marco',at:'2026-12-08T17:05:00+00:00',fields:mudou},...(antes.edits||[])]:(antes.edits||[])};
   return reply(200,janela(body.number,body.channel,body.store,{changed:mudou}));
  }
  if(u.pathname==='/api/erp-local/store-sales/ocorrencias'){const n=u.searchParams.get('numero');return reply(200,{numero:n,lido_em:f.ocorrencias[n]?'2026-11-30T13:00:00+00:00':null,ocorrencias:f.ocorrencias[n]||[]});}
  if(u.pathname==='/api/erp-local/store-sales/resumo')return f.resumoResp?reply(...f.resumoResp):RESUMO[u.searchParams.get('number')]?reply(200,RESUMO[u.searchParams.get('number')]):reply(200,{number:u.searchParams.get('number'),cliente:{nome:'',endereco:'',cep:'',cidade:''},produtos:null,totais:{produtos:null,desconto:null,total:null}});
  const m=u.pathname.match(/^\/api\/pedidos-venda\/(\d+)\/(situacoes|frete|cupom|nota|alteracoes|trocar-produto|incluir-produto|tirar-produto|produtos-com-estoque|situacao|logistica)$/);
  if(m){
   const [,n,what]=m;
   // 30/11/2026: `f.sit[n]` = as chaves novas da rota (situacao, destinos, pode_mudar, motivo); sem elas, a rota de antes.
   const trocas=()=>[...(f.feitas[n]||[]),...(TROCAS[n]||[])];
   if(what==='logistica')return f.casoResp?reply(...f.casoResp):reply(200,{numero:n,caso:f.casos[n]||null});
   if(what==='situacoes')return f.situacoesResp?reply(...f.situacoesResp):reply(200,{numero:n,trocas:trocas(),...(f.sit[n]||{})});
   if(what==='situacao'&&method==='POST'){
    if(f.mudarResp)return reply(...f.mudarResp);
    f.feitas[n]=[{id:90+(f.feitas[n]||[]).length,quando:'2026-11-30T10:15:00-03:00',data:'30/11/2026',hora:'10:15',de:{id:body.de,nome:NOMES[body.de]},para:{id:body.para,nome:NOMES[body.para]},usuario:'harry potter',observacao:body.observacao,fora_da_tabela:false},...(f.feitas[n]||[])];
    f.sit[n]={situacao:{id:body.para,nome:NOMES[body.para]},destinos:[{id:83953,nome:'Entregue'}],pode_mudar:true,motivo:null};
    return reply(200,{numero:n,trocas:trocas(),...f.sit[n]});
   }
   if(what==='frete')return reply(200,{numero:n,frete_plataforma:n==='310854'?135.75:null});
   // M-888: a aba Cupom da ficha (`f.cupom[n]` = o bloco; `f.cupomResp` = a resposta inteira, para o erro).
   if(what==='cupom')return f.cupomResp?reply(...f.cupomResp):reply(200,{numero:n,cupom:f.cupom[n]||null});
   if(what==='nota')return f.notaResp?reply(...f.notaResp):reply(200,{numero:n,linhas:f.nota[n]||[]});
   if(what==='alteracoes')return f.altResp?reply(...f.altResp):reply(200,{numero:n,pode_alterar:true,motivo:null,...(f.altExtra[n]||{}),alteracoes:f.alt[n]||[]});
   // A busca com saldo do DaVinci, sobre o cadastro dos dublês (o Disponível do depósito).
   if(what==='produtos-com-estoque'){
    if(f.buscaResp)return reply(...f.buscaResp);
    const norm=t=>String(t??'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
    const q=norm(u.searchParams.get('q')).trim(),quantidade=Number(u.searchParams.get('quantidade')||1),sem=u.searchParams.getAll('sem').map(norm);
    const disp=x=>(x.balances||[]).reduce((t,b)=>t+Number(b.available||0),0);
    const achados=q?f.state.products.filter(x=>(x.details?.status||'active')==='active'&&!sem.includes(norm(x.sku))&&(norm(x.name).includes(q)||norm(x.sku).includes(q))&&(x.balances||[]).length&&disp(x)>=quantidade)
     .sort((a,b)=>String(a.name).localeCompare(String(b.name),'pt-BR')).map(x=>({sku:x.sku,nome:x.name,disponivel:disp(x)})):[];
    return reply(200,{itens:achados.slice(0,8),total:achados.length});
   }
   const gravou=(alteracao)=>{
    f.alt[n]=[alteracao,...(f.alt[n]||[])];
    if(f.depois[n])f.altExtra[n]={...(f.altExtra[n]||{}),...f.depois[n]};
    return reply(201,{alteracao,alteracoes:f.alt[n],pode_alterar:true,motivo:null,...(f.altExtra[n]||{}),aviso:f.aviso});
   };
   if(what==='trocar-produto'&&method==='POST'){
    if(f.trocarResp)return reply(...f.trocarResp);
    return gravou(ALTERACAO);
   }
   if(what==='incluir-produto'&&method==='POST'){
    if(f.incluirResp)return reply(...f.incluirResp);
    const prod=f.state.products.find(x=>x.sku===body.sku);
    return gravou({...INCLUIDO,sku_depois:body.sku,nome_depois:prod?.name||body.sku,texto:`Produto incluído: ${prod?.name||body.sku} (${body.sku}) · Qtd 1 · 0,01`});
   }
   if(what==='tirar-produto'&&method==='POST'){
    if(f.tirarResp)return reply(...f.tirarResp);
    const item=(RESUMO['2000016301250687'].produtos||[]).find(x=>x.sku===body.sku);
    const valor=Number(item?.valor_total||0);
    return gravou({...REMOVIDO,sku_antes:body.sku,nome_antes:item?.nome||body.sku,valor,sku_recebe:body.sku_recebe,quantidade:1,
     texto:`Produto tirado: ${item?.nome||body.sku} (${body.sku}) · Qtd 1 · ${valor.toFixed(2).replace('.',',')}; ${body.sku_recebe?`o valor passou para ${body.sku_recebe}`:'o pedido ficou sem produto'}`});
   }
  }
  return reply(404,{});
 };
 return f;
}

module.exports={PLATAFORMAS,MANUTENCAO,DEVOLUCOES,devolvida,MANUTENCAO_M695,PREVIAS,VORTAN,FORPAPER,MARQUEZINI,VENDAS,NOITE,COPIA_LIDA,OPCOES,NOMES,PRODUTOS,REGRAS,CHAMADOS,LOGISTICA,CASOS,URGENTES,TROCAS,RESUMO,ALTERACAO,INCLUIDO,REMOVIDO,fake,plain};
