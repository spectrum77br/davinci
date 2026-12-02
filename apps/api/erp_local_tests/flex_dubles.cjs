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

// O estado dos dublês e as rotas. `podeAgir` false = quem só vê; `acesso` false = quem não vê o Flex.
function flexFake(opts={}){
 const st={acesso:opts.acesso!==false,podeAgir:opts.podeAgir!==false,config:plain(CONFIG),anuncios:plain(ANUNCIOS),resumo:plain(RESUMO),
  aprovarResp:null,desligarResp:null,sincronizarResp:null,localResp:null,ajustesResp:null,anunciosResp:null,emergencia:null,emergencias:{}};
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
  return reply(404,{detail:'Not Found'});
 };
 return st;
}
module.exports={CONTAS,CONFIG,ANUNCIOS,RESUMO,flexFake,plain};
