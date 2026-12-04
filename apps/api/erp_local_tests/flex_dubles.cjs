// Dublês da aba Flex do Produtos 2 (02/12/2026): as rotas /api/flex/… do DaVinci nos formatos de
// app/schemas/flex.py, em memória. Usados por flex.cjs e pela demonstração local; nada sai daqui.
const plain=v=>JSON.parse(JSON.stringify(v));
const HA=min=>new Date(Date.now()-min*60000).toISOString();
const conta=(id,nome,plataforma,o={})=>({id,nome,plataforma,existe:true,loja_id:null,flex_ativo:null,flex_status:null,flex_detalhe:null,flex_motivo:null,flex_origem_cep:null,flex_origem_cidade:null,flex_origem_ok:null,flex_lido_em:HA(20),flex_erro:null,descoberta_em:null,descoberta_ok:null,descoberta_total:null,descoberta_novos:null,descoberta_erro:null,...o});
const CONTAS=[
 conta('c-atv','ATV','shopee',{loja_id:'1111',flex_ativo:true,flex_status:'on'}),
 conta('c-atlas','atlas','ml',{flex_ativo:true,flex_status:'in',flex_origem_cep:'09750000',flex_origem_cidade:'São Bernardo do Campo',flex_origem_ok:true,descoberta_em:HA(50),descoberta_ok:true,descoberta_total:120,descoberta_novos:2}),
 conta('c-fiore','fiore','ml',{flex_ativo:true,flex_status:'in',flex_origem_cep:'13400123',flex_origem_cidade:'Piracicaba',flex_origem_ok:false}),
 conta('c-kfa','kfa','ml',{flex_ativo:false,flex_status:'out',flex_motivo:'A conta saiu do Envios Flex.'}),
 conta('c-vita','Vita','shopee',{loja_id:'2222',flex_ativo:false,flex_status:'sem_canal',flex_motivo:'A Entrega Direta está desligada na loja.'}),
 {...conta('c-velha',null,null),existe:false},
];
const CONFIG={modo:'piloto',pode_escrever:true,contas:CONTAS,n_liga:3,n_desliga:1,kits:true,aprovar_sozinho:false,max_anuncios_por_familia:0,teto_escritas_por_rodada:40,shopee_canais:['91003'],shopee_escrita:true,intervalo_min:15,pedido_no_sp:true,
 local:{cidade:'São Bernardo do Campo',lote:'sp',atualizado_em:null,atualizado_por:null},pode_alterar_local:true,cidades_vistas:['Piracicaba','São Bernardo do Campo'],lotes:['sp','pi','ci'],
 ajustes:{modo_origem:'tela',shopee_escrita_origem:'tela',pedido_no_sp_origem:'tela',kits_origem:'tela',contas_origem:'tela',aprovar_sozinho_origem:'servidor',atualizado_em:HA(60*30),atualizado_por:'Eduardo Felipe'},pode_ajustar:true,
 contas_opcoes:[{id:'c-atlas',nome:'atlas',plataforma:'ml',no_flex:true},{id:'c-fiore',nome:'fiore',plataforma:'ml',no_flex:true},{id:'c-kfa',nome:'kfa',plataforma:'ml',no_flex:true},{id:'c-poofy',nome:'Poofy',plataforma:'ml',no_flex:false},{id:'c-atv',nome:'ATV',plataforma:'shopee',no_flex:true},{id:'c-vita',nome:'Vita',plataforma:'shopee',no_flex:true}]};
const anuncio=(integration_id,contaNome,external_id,plataforma,titulo,o={})=>({integration_id,conta:contaNome,external_id,plataforma,titulo,desejado:'ligado',motivo:null,motivo_claro:null,observado:null,observado_em:HA(4),aguardando_aprovacao:false,aprovado_por:null,aprovado_em:null,aplicado_em:null,desligado_mao_em:null,desligado_mao_por:null,tentativas:0,proxima_tentativa:null,ultimo_erro:null,recusa:null,saldo_sp:202,familias:'a001',leitura_em:HA(4),leitura_falhas:0,proxima_leitura:null,status_anuncio:'active',status_em:HA(4),atualizado_em:HA(4),...o});
const FONE='202 peças livres em São Bernardo do Campo (a001.sp) — dá para ter Flex (o mínimo é 3).';
const ANUNCIOS=[
 anuncio('c-atv','ATV','58223390289','shopee','Fone De Ouvido Com Fio Uranyx UFF001 P2 3,5mm',{observado:'ligado',motivo_claro:FONE,aprovado_em:HA(900),aplicado_em:HA(890)}),
 anuncio('c-atlas','atlas','MLB5577868417','ml','Fone De Ouvido Com Fio Uranyx Uff001 P2 3,5mm',{observado:'desligado',aguardando_aprovacao:true,motivo_claro:FONE}),
 anuncio('c-atlas','atlas','MLB8082121846','ml','Hotwav A17 Pro Max Dual Sim Prateado',{desejado:'desligado',observado:'ligado',saldo_sp:0,familias:'dg054',motivo:'saldo 0 < 1',motivo_claro:'Acabou a peça em São Bernardo do Campo (dg054.sp): o Flex precisa desligar.'}),
 anuncio('c-atv','ATV','58273765472','shopee','Fone Uranyx com entrada P2 Preto S10+',{desejado:'inelegivel',observado:'desligado',recusa:'o anúncio está em promoção (Oferta Relâmpago)',motivo:'a plataforma recusou ligar: o anúncio está em promoção (Oferta Relâmpago)',motivo_claro:'A Shopee não deixa mudar o envio de anúncio em promoção (Oferta Relâmpago).',ultimo_erro:'ligar: o anúncio está em promoção (Oferta Relâmpago)'}),
 anuncio('c-fiore','fiore','MLB111222333','ml','Uranyx F109S 24.256 - Preto',{observado:'ligado',saldo_sp:10,familias:'dg017',motivo_claro:'10 peças livres em São Bernardo do Campo (dg017.sp).'}),
 anuncio('c-atlas','atlas','MLB222333444','ml','Uranyx Marine 1 12.128 - Preto',{desejado:'inelegivel',observado:'desligado',saldo_sp:7,familias:'dg093',status_anuncio:'paused',motivo:'anúncio pausado',motivo_claro:'O anúncio está pausado no Mercado Livre: anúncio que não está ativo não liga o Flex.'}),
 anuncio('c-atv','ATV','58299000111','shopee','Uranyx Flat 3C 16.128 - Azul',{observado:'desligado',saldo_sp:5,familias:'dg095',aprovado_em:HA(6),ultimo_erro:'ligar: a Shopee aceitou — esperando ela mostrar a mudança',motivo_claro:'5 peças livres em São Bernardo do Campo (dg095.sp) — dá para ter Flex (o mínimo é 3).'}),
 anuncio('c-atv','ATV','58300000222','shopee','Uranyx WP53S 16.128 - Preto',{observado:'desligado',aguardando_aprovacao:true,saldo_sp:4,familias:'dg105',desligado_mao_em:HA(60*26),desligado_mao_por:'u-1',motivo_claro:'4 peças livres em São Bernardo do Campo (dg105.sp) — dá para ter Flex (o mínimo é 3).'}),
 anuncio('c-atv','ATV','58311000333','shopee','Uranyx C68 Plus 16.128 - Dourado',{observado:'desligado',saldo_sp:9,familias:'dg061',aprovado_em:HA(30),ultimo_erro:'ligar: 200 product.error_param: The GTIN code is required for this category — o sistema não achou o código do modelo C68 Plus',proxima_tentativa:new Date(Date.now()+600000).toISOString(),motivo_claro:'9 peças livres em São Bernardo do Campo (dg061.sp) — dá para ter Flex (o mínimo é 3).'}),
 anuncio('c-vita','Vita','58322000444','shopee','Fone De Ouvido Com Fio Uranyx UFF001',{observado:null,observado_em:null,saldo_sp:1,motivo_claro:'Só 1 peça em São Bernardo do Campo — precisa de 3 para ligar.',desejado:'desligado'}),
];
const RESUMO={avaliados:24327,ligados:300,aguardando:2,desligar:1,nao_lidos:100,sem_controle:6756,com_peca:339,da_para_ter:145,conta_nao_pronta:32};

// Pedidos Flex: os casos como GET /api/logistica?envio=flex devolve (schemas/logistica.LogisticaOut, só o
// que a tela usa) e os pedidos sem peça de GET /api/flex/pedidos (FlexPedidoOut). Nomes inventados.
const HOJE=new Date().toISOString().slice(0,10),DIA=n=>new Date(Date.now()-n*86400000).toISOString().slice(0,10);
const caso=(id,pedido_bling,pedido_marketplace,plataforma,contaNome,o={})=>({id,data:HOJE,pedido_bling,pedido_marketplace,plataforma,conta:contaNome,cliente_nome:null,produtos:[],status_plataforma:'',status_detalhe:[],status_lido_em:HA(10),rastreio:null,localizacao:null,localizacao_at:null,rastreio_lido_em:null,status_bling:'Em andamento',divergencia:null,chamado:null,chamado_aba:null,volta_rastreio:null,volta_localizacao:null,volta_localizacao_em:null,volta_grave:false,tracken:null,cep_divergente:null,envio_flex:true,envio_tipo:'self_service',servico_envio:null,entregue_em:null,acao_match:true,acao_resumo:[],acao_monitorar:false,acao_resolvido:false,meli_status:{},observacao:null,chamado_auto_erro:null,chamado_auto_at:null,...o});
const CASOS_FLEX=[
 caso('l-1','311698','2000019919593776','Mercado Livre','fiore',{cliente_nome:'Cliente Um',produtos:[{nome:'Uranyx F109S 24.256 - Preto',sku:'dg017.sp',quantidade:1}],status_plataforma:'Pago | Pronto p/ envio | Etiqueta impressa',status_detalhe:[{campo:'status',rotulo:'Pagamento',valor:'Pago',em:HA(60),fonte:'plataforma'},{campo:'ship_substatus',rotulo:'Etapa do envio',valor:'Etiqueta impressa',em:HA(13),fonte:'aprox'}],status_bling:'Em digitação',tracken:{achado:false,erro:'ainda não está na transportadora',lido_em:HA(8)},rastreio:'QLKHD123456',acao_match:false}),
 caso('l-2','311439','261130NSKXS0YW','Shopee','barbosa',{data:DIA(2),cliente_nome:'Cliente Dois',produtos:[{nome:'Uranyx Flat 3C 16.128 - Azul',sku:'dg095.sp',quantidade:1}],status_plataforma:'Devolução solicitada',status_detalhe:[{campo:'order_status',rotulo:'Pedido',valor:'Devolução solicitada',em:HA(300),fonte:'aprox'}],tracken:{achado:true,status:'PEDIDO AGUARDANDO COLETA',remessa:'R-1',ultimo_evento:'PEDIDO AGUARDANDO COLETA',ultimo_em:HA(400),entregue_em:null,tentativas:0,problema:false,previsao:null,historico:[{em:HA(400),descricao:'PEDIDO AGUARDANDO COLETA',observacao:null}],lido_em:HA(20)},acao_monitorar:true,observacao:'Cliente pediu para entregar à tarde.',divergencia:'A plataforma diz devolução e a transportadora ainda não coletou'}),
 caso('l-3','311099','261129H3YNSY25','Shopee','barbosa',{data:DIA(3),cliente_nome:'Cliente Três',produtos:[{nome:'Uranyx WP53S 16.128 - Preto',sku:'dg105.sp',quantidade:2}],status_plataforma:'Aguardando confirmação',status_detalhe:[{campo:'order_status',rotulo:'Pedido',valor:'Aguardando confirmação',em:HA(1200),fonte:'plataforma'}],tracken:{achado:true,status:'EM ROTA DE ENTREGA',remessa:'R-2',ultimo_evento:'EM ROTA DE ENTREGA',ultimo_em:HA(90),entregue_em:null,tentativas:2,problema:true,previsao:HOJE,observacao:'cliente ausente',historico:[{em:HA(1300),descricao:'COLETADO',observacao:null},{em:HA(90),descricao:'EM ROTA DE ENTREGA',observacao:'2ª tentativa'}],lido_em:HA(15)},cep_divergente:{bling:'02730-000',entrega:'02731-010',nf_segura:true},rastreio:'BR261129XPTO',acao_monitorar:true,acao_resumo:['Status Bling: Problemas','Mensagem Bling','Mensagem Threema'],meli_status:{order_status:'Aguardando confirmação'},chamado_aba:{resolvido:false,chamado:'CH-77',origem:'flex'}}),
 caso('l-4','309220','261116DM18QFVX','Shopee','mega',{data:DIA(16),cliente_nome:'Cliente Quatro',produtos:[{nome:'Uranyx Marine 1 12.128 - Preto + Fone',sku:'dg093.sp+a001.sp',quantidade:1}],status_plataforma:'Cancelado',status_detalhe:[{campo:'order_status',rotulo:'Pedido',valor:'Cancelado',em:HA(60*24*15),fonte:'plataforma'}],status_bling:'Aguardando Devolução',tracken:{achado:true,status:'DEVOLVIDO',remessa:'R-3',ultimo_evento:'DEVOLVIDO AO REMETENTE',ultimo_em:HA(60*24*10),entregue_em:null,tentativas:0,problema:true,historico:[],lido_em:HA(30)},volta_rastreio:'BR261116VOLTA',volta_localizacao:'Objeto não localizado no fluxo postal',volta_localizacao_em:HA(60*24*4),volta_grave:true,acao_monitorar:true}),
 caso('l-5','308001','2000019900000001','Mercado Livre','atlas',{data:DIA(20),cliente_nome:'Cliente Cinco',produtos:[{nome:'Fone De Ouvido Uranyx UFF001',sku:'a001.sp',quantidade:1}],status_plataforma:'Pago | Entregue',status_bling:'Entregue',tracken:{achado:true,status:'ENTREGUE',remessa:'R-4',ultimo_evento:'ENTREGUE',ultimo_em:HA(60*24*19),entregue_em:HA(60*24*19),recebedor:'porteiro',tentativas:0,problema:false,historico:[],lido_em:HA(60*24*19)},acao_resolvido:true}),
 caso('l-6','307500','2000019900000002','Mercado Livre','atlas',{data:DIA(25),cliente_nome:'Cliente Seis',produtos:[{nome:'Hotwav A17 Pro Max',sku:'dg054.sp',quantidade:1}],status_plataforma:'Cancelado | Não entregue',status_bling:'Problemas',acao_resolvido:true,acao_resumo:['Abrir chamado'],meli_status:{status:'Cancelado',ship_status:'Não entregue'},chamado_auto_erro:'logistica_sem_reclamacao',chamado_auto_at:HA(120)}),
];
const SEM_PECA=[
 {bling_id:9001,numero:'311698',plataforma:'ml',integration_id:'c-fiore',conta:'fiore',numeroloja:'2000019919593776',envio_tipo:'self_service',prazo:new Date(Date.now()-3600000).toISOString(),detectado_em:HA(30),no_sp:false,lote:'sp',alerta:'Sem peça no .sp: dg017 tem 0 livres.',situacao:'Em digitação',skus:['dg017.ci'],acerto_pendente:false,acertado_em:null},
 {bling_id:9002,numero:'311000',plataforma:'shopee',integration_id:'c-atv',conta:'ATV',numeroloja:'261128ABCDEF',envio_tipo:null,prazo:null,detectado_em:HA(60*30),no_sp:false,lote:'sp',alerta:null,situacao:'Em andamento',skus:['a001.ci'],acerto_pendente:true,acertado_em:null},
];

// O estado dos dublês e as rotas. `podeAgir` false = quem só vê; `acesso` false = quem não vê o Flex.
function flexFake(opts={}){
 const st={acesso:opts.acesso!==false,podeAgir:opts.podeAgir!==false,config:plain(CONFIG),anuncios:plain(ANUNCIOS),resumo:plain(RESUMO),
  aprovarResp:null,desligarResp:null,sincronizarResp:null,localResp:null,ajustesResp:null,anunciosResp:null,emergencia:null,emergencias:{},
  casos:plain(CASOS_FLEX),pedidosSemPeca:plain(SEM_PECA),casosResp:null,atualizarResp:null,acertadoResp:null,
  // As ações dos Pedidos Flex (flex-pedidos-acoes.js). `tracken`: o que o site da transportadora responde
  // a cada consulta ([status, corpo] ou uma função do corpo enviado); `alvos`: o que a tela deve consultar.
  alvos:[],alvosResp:null,tracken:null,resultadoResp:null,avisados:0,nePreview:{},nePreviewResp:null,neResp:null,situacaoPrev:{},situacaoResp:null,
  mensagemPrev:null,mensagemResp:null,threemaResp:null,rastreioResp:null,chamadoMlResp:null,motorResp:null,motorStatus:[],opcoesResp:null,sugestaoResp:null,salvarResp:null,removerResp:null,excelResp:null};
 opts.antes?.(st); // o que muda antes da primeira leitura
 const n=()=>st.config.n_liga;
 const filtra=q=>st.anuncios.filter(a=>{
  if(q.get('plataforma')&&a.plataforma!==q.get('plataforma'))return false;
  if(q.get('integration_id')&&a.integration_id!==q.get('integration_id'))return false;
  const b=(q.get('busca')||'').toLowerCase();if(b&&!`${a.external_id} ${a.titulo} ${a.familias}`.toLowerCase().includes(b))return false;
  const pecas=q.get('pecas');if(pecas==='com'&&!((a.saldo_sp??0)>=1))return false;if(pecas==='flex'&&!((a.saldo_sp??0)>=n()))return false;
  const quer=q.get('quer');if(quer==='pode'&&a.desejado!=='ligado')return false;if(quer==='desligado'&&a.desejado!=='desligado')return false;if(quer==='nao_pode'&&a.desejado!=='inelegivel')return false;
  const acao=q.get('acao');if(acao==='aprovar'&&!a.aguardando_aprovacao)return false;if(acao==='desliga'&&!(a.observado==='ligado'&&a.desejado!=='ligado'))return false;
  if(acao==='ativado'&&!(a.observado==='ligado'&&a.desejado==='ligado'))return false;
  return true;
 });
 st.rotas=async({u,method,body})=>{
  const reply=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>plain(data),blob:async()=>new Blob([''])});
  const p=u.pathname;
  // O site da transportadora (quem consulta é o navegador): nada sai daqui.
  if(u.hostname==='tracken.app.br'){const t=typeof st.tracken==='function'?st.tracken(body):st.tracken;if(t==='cai')throw new TypeError('Failed to fetch');return reply(...(t||[200,{success:false,error:'Nenhum registro encontrado'}]));}
  if(p==='/api/logistica/tracken/alvos'){if(st.alvosResp)return reply(...st.alvosResp);const ids=u.searchParams.get('ids');return reply(200,ids?st.alvos.filter(a=>ids.split(',').includes(a.logistica_id)):st.alvos);}
  if(p==='/api/logistica/tracken/resultado'&&method==='POST'){
   if(st.resultadoResp)return reply(...st.resultadoResp);
   let achados=0;
   for(const x of body.itens){const c=st.casos.find(k=>k.id===x.logistica_id);if(!c)continue;const e=(x.lista||[])[0];if(e)achados++;
    c.tracken=x.erro?{achado:false,erro:x.erro,lido_em:new Date().toISOString()}:e?{achado:true,status:e.status||'EM ROTA',remessa:e.remessa||'R-9',ultimo_evento:e.status||'EM ROTA',ultimo_em:new Date().toISOString(),entregue_em:null,tentativas:0,problema:false,historico:[],lido_em:new Date().toISOString()}:{achado:false,erro:null,lido_em:new Date().toISOString()};}
   return reply(200,{gravados:body.itens.length,achados,avisados:st.avisados});
  }
  if(p==='/api/logistica/tracken/fim'&&method==='POST')return reply(200,{ok:true});
  if(p==='/api/logistica/recarregar'&&method==='POST')return st.motorResp?reply(...st.motorResp):reply(200,{enqueued:true,job_id:'job-1'});
  if(p.startsWith('/api/logistica/recarregar/'))return reply(200,st.motorStatus.length>1?st.motorStatus.shift():st.motorStatus[0]||{status:'complete',resumo:{enrich_updated:2,shopee_enrich_updated:1,status_aplicados:1,cleanup:0}});
  if(p==='/api/logistica/opcoes')return st.opcoesResp?reply(...st.opcoesResp):reply(200,{field_order:['status','ship_status','order_status'],field_labels:{status:'Pagamento',ship_status:'Envio',order_status:'Pedido'},field_options:{status:['Pago','Cancelado'],ship_status:['Pronto p/ envio','Entregue','Não entregue'],order_status:['Aguardando confirmação','Cancelado']},status_bling_options:['Em aberto','Em andamento','Problemas','Entregue']});
  if(p==='/api/logistica/sugestao'&&method==='POST')return st.sugestaoResp?reply(...st.sugestaoResp):reply(200,{candidatos:body.meli_status?.ship_status==='Não entregue'?[{status_bling:'Problemas',matches:12},{status_bling:'Em andamento',matches:3}]:body.meli_status?.order_status?[{status_bling:'Em andamento',matches:40}]:[]});
  if(p==='/api/logistica/export.xlsx'&&method==='POST')return st.excelResp?reply(...st.excelResp):reply(200,{});
  const acao=p.match(/^\/api\/logistica\/([^/]+)\/(flex-nao-entregue|alterar-status-bling\/preview|alterar-status-bling|mensagem-bling\/preview|mensagem-bling|enviar-threema|enviar-chamado|atualizar-rastreio)$/);
  if(acao){
   const c=st.casos.find(x=>x.id===decodeURIComponent(acao[1]));if(!c)return reply(404,{detail:{code:'nao_encontrado'}});
   const ml=/mercado/i.test(c.plataforma);
   if(acao[2]==='flex-nao-entregue'&&method==='GET')return st.nePreviewResp?reply(...st.nePreviewResp):reply(200,{plataforma:ml?'ml':'shopee',plataforma_label:ml?'Mercado Livre':'Shopee',canal_mensagem:ml?'pós-venda do Mercado Livre':'chat da Shopee',limite_cliente:ml?350:null,cliente_nome:c.cliente_nome,motivo:c.tracken?.observacao||null,tentativa_em:c.tracken?.tentativas?c.tracken.ultimo_em:null,tentativas:c.tracken?.tentativas||0,
    texto_chamado:`Pedido ${c.pedido_marketplace}: a transportadora não conseguiu entregar.`,texto_cliente:'Olá! A transportadora tentou entregar e não conseguiu. Pode confirmar o melhor horário?',chamado_acao:'aberto',chamado_id:null,avisos:[],...(st.nePreview[c.id]||{})});
   if(acao[2]==='flex-nao-entregue'){
    if(st.neResp)return reply(...st.neResp);
    c.chamado_aba={resolvido:false,chamado:null,origem:'flex',canal:'robo',created_at:new Date().toISOString()};
    return reply(200,{linha:{...c,tracken:null,cep_divergente:null},chamado_id:'t-1',chamado_acao:'aberto',mensagem_status:body.mandar_mensagem?'enviada':'nao_pedida',mensagem_erro:null});
   }
   if(acao[2]==='alterar-status-bling/preview')return reply(200,{situacao_de:'Em andamento',situacao_alvo:'Problemas',situacao_atual_nome:c.status_bling,ja_no_alvo:c.status_bling==='Problemas',override_humano:false,aplicavel:c.status_bling==='Em andamento',...(st.situacaoPrev[c.id]||{})});
   if(acao[2]==='alterar-status-bling'){if(st.situacaoResp)return reply(...st.situacaoResp);c.status_bling='Problemas';return reply(200,{ok:true});}
   if(acao[2]==='mensagem-bling/preview')return st.mensagemPrev?reply(...st.mensagemPrev):reply(200,{observacoes_novo:'[02/12] Flex: tentativa sem entrega — chamado aberto.\nobservação antiga'});
   if(acao[2]==='mensagem-bling')return st.mensagemResp?reply(...st.mensagemResp):reply(200,{ok:true});
   if(acao[2]==='atualizar-rastreio'){if(st.rastreioResp)return reply(...st.rastreioResp);c.localizacao='Objeto em trânsito — CAJAMAR/SP';return reply(200,{resultado:'atualizado',detalhe:null,linha:{...c,tracken:null,cep_divergente:null}});}
   if(acao[2]==='enviar-threema')return st.threemaResp?reply(...st.threemaResp):reply(200,{sent:['Eduardo','Jesse'],failed:[]});
   if(st.chamadoMlResp)return reply(...st.chamadoMlResp);
   c.chamado='ML-5001';return reply(200,{...c,tracken:null,cep_divergente:null});
  }
  const caso1=p.match(/^\/api\/logistica\/([^/]+)$/);
  if(caso1&&method==='PATCH'){if(st.salvarResp)return reply(...st.salvarResp);const c=st.casos.find(x=>x.id===decodeURIComponent(caso1[1]));Object.assign(c,body);return reply(200,c);}
  if(caso1&&method==='DELETE'){if(st.removerResp)return reply(...st.removerResp);st.casos=st.casos.filter(x=>x.id!==decodeURIComponent(caso1[1]));return reply(204,null);}
  // Pedidos Flex: a lista da Logística (só com envio=flex) e o "Atualizar status" de um pedido.
  if(p==='/api/logistica'&&method==='GET'){if(!st.acesso)return reply(404,{detail:'Not Found'});if(u.searchParams.get('envio')!=='flex')return reply(422,{detail:'envio'});return st.casosResp?reply(...st.casosResp):reply(200,st.casos);}
  const at=p.match(/^\/api\/logistica\/([^/]+)\/atualizar-(meli|shopee)$/);
  if(at&&method==='POST'){
   if(st.atualizarResp)return reply(...st.atualizarResp);
   const c=st.casos.find(x=>x.id===decodeURIComponent(at[1]));if(!c)return reply(404,{detail:{code:'nao_encontrado'}});
   // A rota de verdade devolve a linha sem o que a transportadora disse.
   Object.assign(c,{status_plataforma:st.novoStatus||c.status_plataforma,status_lido_em:new Date().toISOString()});
   return reply(200,{...c,tracken:null,cep_divergente:null});
  }
  if(!p.startsWith('/api/flex/'))return null;
  if(!st.acesso)return reply(404,{detail:'Not Found'});
  if(p==='/api/flex/acesso')return reply(200,{ok:true,cidade:st.config.local.cidade,lote:st.config.local.lote,pode_agir:st.podeAgir});
  if(p==='/api/flex/config')return reply(200,st.config);
  if(p==='/api/flex/anuncios'){
   if(st.anunciosResp)return reply(...st.anunciosResp);
   const itens=filtra(u.searchParams),off=Number(u.searchParams.get('offset')||0),lim=Number(u.searchParams.get('limit')||100);
   return reply(200,{total:st.total??itens.length,itens:itens.slice(off,off+lim),resumo:st.resumo});
  }
  const m=p.match(/^\/api\/flex\/anuncios\/([^/]+)\/([^/]+)\/(aprovar|desligar)$/);
  if(m&&method==='POST'){
   const a=st.anuncios.find(x=>x.integration_id===m[1]&&x.external_id===decodeURIComponent(m[2]));
   if(m[3]==='aprovar'){
    if(st.aprovarResp)return reply(...(typeof st.aprovarResp==='function'?st.aprovarResp(a):st.aprovarResp));
    Object.assign(a,{observado:'ligado',aguardando_aprovacao:false,aprovado_em:new Date().toISOString(),aprovado_por:'u-1',aplicado_em:new Date().toISOString(),recusa:null,ultimo_erro:null,desejado:'ligado'});
    return reply(200,{aprovado:true,modo:st.config.modo,aplicado:true,na_fila:false,estado:a});
   }
   if(st.desligarResp)return reply(...(typeof st.desligarResp==='function'?st.desligarResp(a):st.desligarResp));
   Object.assign(a,{observado:'desligado',desligado_mao_em:new Date().toISOString(),desligado_mao_por:'u-1'});
   return reply(200,{modo:st.config.modo,resultado:'ok',desligado:true,estado:a});
  }
  if(p==='/api/flex/sincronizar'&&method==='POST')return st.sincronizarResp?reply(...st.sincronizarResp):reply(200,{enfileirado:true,modo:st.config.modo,motivo:null});
  if(p==='/api/flex/local'&&method==='PUT'){
   if(st.localResp)return reply(...st.localResp);
   st.config.local={cidade:body.cidade,lote:body.lote,atualizado_em:new Date().toISOString(),atualizado_por:'harry potter'};
   return reply(200,{...st.config.local,ligados_fora:st.ligadosFora??0});
  }
  if(p==='/api/flex/ajustes'&&method==='PUT'){
   if(st.ajustesResp)return reply(...st.ajustesResp);
   Object.assign(st.config,{modo:body.modo,pode_escrever:body.modo==='piloto'||body.modo==='ativo',shopee_escrita:body.shopee_escrita,pedido_no_sp:body.pedido_no_sp,kits:body.kits,aprovar_sozinho:body.aprovar_sozinho});
   if(body.contas)st.config.contas_opcoes=st.config.contas_opcoes.map(o=>({...o,no_flex:body.contas.includes(o.id)}));
   st.config.ajustes={...st.config.ajustes,atualizado_em:new Date().toISOString(),atualizado_por:'harry potter'};
   return reply(200,st.config.ajustes);
  }
  if(p==='/api/flex/emergencia/ultima')return reply(200,st.emergencia);
  const e=p.match(/^\/api\/flex\/emergencia\/(\d+)$/);if(e)return reply(200,st.emergencias[e[1]]||st.emergencia);
  if(p==='/api/flex/pedidos')return reply(200,st.pedidosSemPeca||[]);
  const ac=p.match(/^\/api\/flex\/pedidos\/(\d+)\/acertado$/);
  if(ac&&method==='POST'){
   if(st.acertadoResp)return reply(...st.acertadoResp);
   st.pedidosSemPeca=st.pedidosSemPeca.filter(x=>String(x.bling_id)!==ac[1]);return reply(200,{bling_id:Number(ac[1]),acertado_em:new Date().toISOString()});
  }
  return reply(404,{detail:'Not Found'});
 };
 return st;
}
module.exports={CONTAS,CONFIG,ANUNCIOS,RESUMO,CASOS_FLEX,SEM_PECA,flexFake,plain};
