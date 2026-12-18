// 14/12/2026 (dono: "nao e para ter uma sub aba ... precisamos fazer tudo na aba que abre em envio proprio"): a etiqueta
// do Melhor Envio dentro do painel "Envio do pedido" da tela Pedidos do ERP (pedidos2-melhor-envio.js e
// pedidos2-paineis.js). Com as telas de verdade (os arquivos na ordem do index.html) num navegador de mentira (jsdom).
// O DaVinci aqui é de mentira: as rotas /api/pedidos-venda/melhor-envio… respondem como o
// routers/melhor_envio_envios.py (as etapas e as ações de services/melhor_envio_fluxo.acoes). O que se confere: o que a
// tela manda, na ordem, e o que ela mostra; nenhuma compra sai sem a janela de confirmação; o que foi digitado não se
// perde e a resposta de um pedido nunca aparece no painel de outro.
const {test,afterEach}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {createRequire}=require('node:module');
const {randomUUID}=require('node:crypto');
const webRequire=createRequire(path.resolve(__dirname,'../../web/package.json'));
const {JSDOM}=webRequire('jsdom');
const assets=path.resolve(__dirname,'../app/erp_local/static');
const html=fs.readFileSync(path.join(assets,'index.html'),'utf8');
const scripts=[...html.matchAll(/<script src="\/assets\/([^"]+)"/g)].map(m=>m[1]);
const code=scripts.map(name=>fs.readFileSync(path.join(assets,name),'utf8')).join('\n');
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=12)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake}=require('./pedidos2_dubles.cjs');
const ORIGEM='http://127.0.0.1:8765',ROTA='/api/pedidos-venda/melhor-envio';
const plain=v=>JSON.parse(JSON.stringify(v));
const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>plain(data),blob:async()=>new Blob([])});
const ADMIN={id:'u-adm',name:'adm',role:'admin',status:'active',permissions:{},stock_tags:[],erp:true,erp_movimentacao:false};
// O Pedidos de consulta (o Pedidos dos grupos): sem a linha Envios Melhor Envio; com "ver"; com "editar"; com "editar" e
// "comprar"; com "excluir".
const SO_PEDIDOS={id:'u-ped',name:'so pedidos',role:'user',status:'active',permissions:{erp_pedidos:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,colunas:{}};
const ME_VER={...SO_PEDIDOS,id:'u-mv',name:'me ver',permissions:{erp_pedidos:{view:true},melhor_envio:{view:true}}};
const ME_EDITA={...SO_PEDIDOS,id:'u-me',name:'me edita',permissions:{erp_pedidos:{view:true},melhor_envio:{view:true,edit:true}}};
// M-1015 (17/12/2026): com a linha Manutenção dos grupos (pedidos_manutencao; o /me: erp_manutencao), como a migração 0687
// deixou quem tinha a Pedidos.
const ME_COMPRA={...SO_PEDIDOS,id:'u-mc',name:'me compra',permissions:{erp_pedidos:{view:true},pedidos_manutencao:{view:true},melhor_envio:{view:true,edit:true},melhor_envio_comprar:{edit:true}},erp_manutencao:true};
const ME_EXCLUI={...SO_PEDIDOS,id:'u-mx',name:'me exclui',permissions:{erp_pedidos:{view:true},melhor_envio:{view:true,delete:true}}};
const podeDe=me=>{
 if(me.erp===true)return {ver:true,editar:true,excluir:true,comprar:true,autorizar_acima:true};
 const c=me.permissions?.melhor_envio||{},k=me.permissions?.melhor_envio_comprar||{};
 const ver=!!(c.view||c.edit||c.delete),excluir=!!c.delete,editar=excluir||!!c.edit;
 return {ver,editar:ver&&editar,excluir:ver&&excluir,comprar:ver&&!!(k.edit||k.delete),autorizar_acima:false};
};
// A mesma regra de services/melhor_envio_fluxo.acoes.
function acoesDe(e){
 if(!e)return ['salvar','cotar'];
 const s=e.status;if(s==='cancelado')return [];
 const out=[];
 if(['rascunho','cotado','autorizado'].includes(s))out.push('salvar','cotar');
 if(s==='cotado')out.push('autorizar');
 if(s==='autorizado')out.push('carrinho');
 if(s==='no_carrinho')out.push('comprar');
 if(s==='comprado')out.push('gerar');
 if(['etiqueta_gerada','impressa','postado'].includes(s))out.push('imprimir','rastreio');
 if(['rascunho','cotado','autorizado','no_carrinho','comprado','etiqueta_gerada','impressa','postado'].includes(s))out.push('cancelar');
 return out;
}
const ETAPAS=[['rascunho','Preenchido'],['cotado','Cotado'],['autorizado','Autorizado'],['no_carrinho','No carrinho'],['comprado','Comprado'],['etiqueta_gerada','Etiqueta gerada'],['impressa','Impressa'],['postado','Rastreio']].map(([chave,nome])=>({chave,nome}));
const NOMES={...Object.fromEntries(ETAPAS.map(x=>[x.chave,x.nome])),cancelado:'Cancelado'};
const CHAVE='35261212345678000199550010000123451000123456';
const DEST={name:'Fulana de Tal',document:'12345678909',company_document:'',phone:'11999990000',email:'',postal_code:'01310100',address:'Avenida Paulista',number:'1000',complement:'ap 1',district:'Bela Vista',city:'São Paulo',state_abbr:'SP'};
// O remetente como no Bling: um CPF (de mentira), sem CNPJ nem inscrição estadual.
const REM={name:'Coworking',document:'11144477735',company_document:'',phone:'1133334444',email:'',postal_code:'09750000',address:'Rua A',number:'10',complement:'',district:'Centro',city:'São Bernardo do Campo',state_abbr:'SP'};
// M-1053: o remetente que a pessoa digita na janela do remetente padrão (o "Usar o mesmo do Bling" saiu).
const OUTRO_REM={name:'Coworking de Teste',document:'52998224725',company_document:'',phone:'1100000000',email:'',postal_code:'13400853',address:'Avenida de Teste',number:'555',complement:'Sala 1',district:'Paulista',city:'Piracicaba',state_abbr:'SP'};
const PEDIDOS=[
 {numero:'312500',pedido_marketplace:'701-0952121-6741844',data:'2026-12-12T10:00:00-03:00',cliente:'Fulana de Tal',conta:'kia',plataforma:'Amazon',situacao:'Em aberto',total:'199.90'},
 {numero:'312400',pedido_marketplace:'702-1752389-4434656',data:'2026-12-11T09:00:00-03:00',cliente:'Beltrano Silva',conta:'kia',plataforma:'Amazon',situacao:'Em aberto',total:'89.90'},
];
const PROPRIO={modo:'proprio',nome:'Envio próprio',detalhe:null,fonte:'cadastro'};
// M-1098: o que o DaVinci devolve na janela do chamado (services/chamados_melhor_envio_abrir: os motivos na ordem do
// Melhor Envio, com o jeito de cada um, e o resumo da consulta de cada motivo).
const PCM_SITE='https://melhorenvio.com.br/painel/meus-envios#atendimentos';
const PCM_MOTIVOS=[{slug:'address_change',nome:'Alteração de endereço',como:'site'},{slug:'delayed_shipping',nome:'Atraso na entrega',como:'atraso'},{slug:'delivery_receipt',nome:'Comprovante de entrega',como:'comprovante'},
 {slug:'confrontation',nome:'Entrega não reconhecida',como:'acareacao'},{slug:'loss_theft_robbery',nome:'Extravio, Furto ou Roubo',como:'descricao'},{slug:'damage',nome:'Produto avariado',como:'site'}];
const PCM_CONSULTAS={
 confrontation:{situacao:'confrontation_opening_allowed',liberado:true,titulo:'Entrega confirmada, mas não recebida',texto:'Seu envio consta como entregue, mas o destinatário não recebeu?',info:null,
  detalhes:[{chave:'shipping_company',titulo:'Transportadora',valor:'Correios'},{chave:'remaining_deadline',titulo:'Prazo restante para solicitar',valor:'25 dias'}],aceita_anexos:true},
 delayed_shipping:{situacao:'shipping_not_delayed',liberado:false,titulo:'O envio ainda está no prazo',texto:'A transportadora ainda está dentro do prazo de entrega.',info:null,
  detalhes:[{chave:'deadline',titulo:'Prazo de entrega',valor:'20/12/2026'}],aceita_anexos:false},
 delivery_receipt:{situacao:'delivery_receipt_allowed',liberado:true,titulo:null,texto:null,info:null,detalhes:[],aceita_anexos:false},
};

async function setup(opts={}){
 const me=opts.me||ADMIN;
 const dom=new JSDOM(html.replace('<body>','<body data-erp-portao="1" class="embedded">'),{url:`${ORIGEM}/erp?embed=1#orders/store`,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 // O DaVinci de mentira: os envios por pedido, o que cada etapa responde e as falhas pedidas pelo teste.
 // 14/12/2026: o Imprimir guarda a etiqueta (guardar), traz o rastreio (rastreioNoImprimir) e avisa a Amazon (amazon:
 // 'avisada' | a frase de por que não foi); danfe = a DANFE simplificada já chegou.
 const r={envios:plain(opts.gravados||{}),falha:{},guardar:opts.guardar!==false,danfe:opts.danfe===true,rastreioNoImprimir:opts.rastreioNoImprimir!==false,amazon:opts.amazon||'Envio de teste (sandbox): a Amazon não é avisada.',ambiente:opts.ambiente||'sandbox',token:opts.token!==false,projetado:opts.projetado===undefined?'35.00':opts.projetado,frete:opts.frete||'32.50',remetente:opts.semRemetente?{dados:{},faltas:['Remetente: Nome','Remetente: CEP'],atualizado_por:null,atualizado_em:null}:{dados:plain(REM),faltas:[],atualizado_por:'adm',atualizado_em:'2026-12-12T20:00:00-03:00'}};
 // O saldo da conta do Melhor Envio (GET …/saldo) e o que o Imprimir fez com a situação do pedido (`pessoal`).
 r.saldo=opts.saldo===undefined?'408.78':opts.saldo;r.pessoal=opts.pessoal===undefined?null:opts.pessoal;
 r.suspensaoVira={status:'solicitada',em:'17/12/2026 10:00',por:'adm',motivo:null};
 // M-1098: o chamado no Melhor Envio pelo número do pedido (só os testes da M-1098 chamam estas rotas).
 r.pcm={falha:{},consultas:plain(PCM_CONSULTAS),protocolo:'2140001'};
 const pcmDuble=(n,acao,u)=>{
  const falha=r.pcm.falha[acao];if(falha){delete r.pcm.falha[acao];return resposta(falha[0],{detail:falha[1]});}
  const c=f.casos[n];if(!c)return resposta(404,{detail:{code:'logistica_not_found'}});
  if(acao==='preparar')return resposta(200,{envio:{id:'a3353e9f',rastreio:c.rastreio,status:'delivered',protocolo:'ORD-202612001'},motivos:plain(PCM_MOTIVOS),url_site:PCM_SITE,pedido:{conta:c.conta,pedido_marketplace:'701-0952121-6741844',rastreio:c.rastreio,localizacao:c.localizacao,entregue_em:c.entregue_em,produtos:[{sku:'MALA-P',nome:'Mala de bordo',quantidade:1}]}});
  if(acao==='consulta')return resposta(200,r.pcm.consultas[u.searchParams.get('tipo')]||{situacao:null,liberado:true,titulo:null,texto:null,info:null,detalhes:[],aceita_anexos:false});
  c.chamado={protocolo:r.pcm.protocolo,resolvido:false,origem:'melhor_envio'};c.chamado_me={pode:false,motivo:null};
  return resposta(200,{numero:n,chamado:r.pcm.protocolo,caso:plain(c)});
 };
 const cab=()=>({ambiente:r.ambiente,token:r.token,etapas:ETAPAS,pode:podeDe(me)});
 const envioOut=e=>e?{...plain(e),status_nome:NOMES[e.status],acoes:acoesDe(e),valor_a_pagar:e.me_preco||e.frete_cotado||null}:null;
 const detalhe=n=>{const p=PEDIDOS.find(x=>x.numero===n)||{numero:n,pedido_marketplace:'MK-'+n,conta:'kia',plataforma:'Amazon',situacao:'Em aberto'};
  return {...cab(),pedido:{numero:n,pedido_marketplace:p.pedido_marketplace,data:p.data,situacao:p.situacao,conta:p.conta,plataforma:p.plataforma,total:p.total,envio_modo:(opts.envioModo||['proprio'])[0],envio_nome:(opts.envioModo||['','Envio próprio'])[1],preso:r.preso||null,rastreio_logistica:opts.rastreioLogistica||null},
   sugestao:{servico_id:2,servico_nome:'SEDEX',altura:15,largura:15,comprimento:15,peso:'0.500',valor_declarado:'1000.00',destinatario:plain(DEST),remetente:plain(r.remetente.dados),produtos:[{name:'Mala de bordo',quantity:1,unitary_value:'199.90'}],
    nf_chave:CHAVE,nf_numero:'12345',nf_emitente:'LOJA KIA LTDA',nf_pelo_documento:false,...(opts.nota||{}),frete_projetado:r.projetado,avisos:opts.avisos||[]},
   envio:envioOut(r.envios[n]),acoes:acoesDe(r.envios[n]).filter(a=>!r.preso||!['carrinho','comprar','imprimir'].includes(a)),
   etiqueta_davinci:{guardada:opts.etiquetaDeAntes===true||!!r.envios[n]?.etiqueta_guardada_em,danfe:r.danfe,impressa_em:null},
   amazon:p.plataforma==='Amazon'?{avisado_em:r.envios[n]?.amazon_avisado_em||null,aviso:r.envios[n]?.amazon_aviso||null,pode_avisar:!!(r.envios[n]?.rastreio&&!r.envios[n].amazon_avisado_em&&r.envios[n].ambiente==='producao'&&r.envios[n].status!=='cancelado')}:null};};
 const avisarAmazon=e=>{if(r.amazon==='avisada'){e.amazon_avisado_em='2026-12-13T23:13:05-03:00';e.amazon_aviso=`Amazon avisada: Correios, SEDEX, ${e.rastreio}.`;}else e.amazon_aviso=r.amazon;};
 const recusa=(status,code,message)=>resposta(status,{detail:{code,message}});
 const rotas=({u,method,body})=>{
  const p=u.pathname;
  if(p==='/api/auth/me')return resposta(200,me);
  if(p==='/api/pedidos-consulta/lista')return resposta(200,{items:f.vendas,total:f.vendas.length,offset:0,limit:50,situations:{},opcoes:{plataformas:[],contas:[],equipes:[]}});
  // M-1035: o "Suspender entrega" do painel (routers/pedido_logistica.suspender_entrega): o caso volta relido.
  const sus=p.match(/^\/api\/pedidos-venda\/(\d+)\/suspender-entrega$/);
  if(sus&&method==='POST'){
   if(r.falhaSuspender){const [s,c]=r.falhaSuspender;r.falhaSuspender=null;return resposta(s,{detail:{code:c}});}
   const c=f.casos[sus[1]];if(!c)return resposta(404,{detail:{code:'logistica_not_found'}});
   c.suspensao={...r.suspensaoVira,pode:r.suspensaoVira.status==='falhou'};
   return resposta(200,{numero:sus[1],caso:plain(c)});
  }
  // M-1098: a janela "Abrir chamado no Melhor Envio" (routers/pedido_logistica.py, …/chamado-melhor-envio): os motivos,
  // a consulta e a abertura, como o DaVinci responde; `r.pcm.falha[preparar|consulta|abrir]` = [status, detail].
  const pcm=p.match(/^\/api\/pedidos-venda\/(\d+)\/chamado-melhor-envio(\/consulta)?$/);
  if(pcm)return pcmDuble(pcm[1],pcm[2]?'consulta':method==='POST'?'abrir':'preparar',u);
  if(!p.startsWith(ROTA))return null;
  if(p===ROTA)return resposta(500,{detail:'a tela não usa mais a lista'});
  if(r.fora)return resposta(r.fora,{detail:{code:'melhor_envio_sem_acesso',message:'Sem a permissão Envios Melhor Envio no DaVinci.'}});
  if(p===`${ROTA}/saldo`){if(!podeDe(me).comprar)return resposta(403,{detail:{code:'melhor_envio_sem_acesso',message:'Sem a permissão Comprar.'}});return r.saldo===null?recusa(502,'melhor_envio_erro','O Melhor Envio não respondeu a tempo.'):resposta(200,{saldo:r.saldo,ambiente:r.ambiente});}
  if(p===`${ROTA}/remetente`){
   if(method==='PUT'){r.remetente={...r.remetente,dados:plain(body?.dados||{}),atualizado_por:me.name};}
   return resposta(200,r.remetente);
  }
  const m=p.match(/^\/api\/pedidos-venda\/melhor-envio\/(\d+)(?:\/([a-z-]+))?$/);if(!m)return resposta(404,{});
  const [,n,acao]=m;
  if(method==='GET')return resposta(200,detalhe(n));
  let e=r.envios[n];
  if(method==='PUT'){
   if(r.falhaPut){const [s,c,t]=r.falhaPut;r.falhaPut=null;return recusa(s,c,t);}
   if(!e)e=r.envios[n]={status:'rascunho',ambiente:r.ambiente,historico:[]};
   // Como o DaVinci: a caixa, o valor ou um CEP mudou depois de cotar → a cotação de antes não vale mais.
   const pede=x=>JSON.stringify([Number(x.servico_id),Number(x.altura),Number(x.largura),Number(x.comprimento),Number(x.peso),Number(x.valor_declarado),x.destinatario?.postal_code,x.remetente?.postal_code]);
   if(['cotado','autorizado'].includes(e.status)&&pede(e)!==pede(body))Object.assign(e,{status:'rascunho',frete_cotado:null,autorizado_em:null});
   Object.assign(e,{servico_id:body.servico_id,servico_nome:body.servico_id===1?'PAC':'SEDEX',altura:body.altura,largura:body.largura,comprimento:body.comprimento,peso:body.peso,valor_declarado:body.valor_declarado,destinatario:body.destinatario,remetente:body.remetente,produtos:body.produtos,nf_chave:body.nf_chave,erro:null});
   if(body.remetente_padrao)r.remetente={...r.remetente,dados:plain(body.remetente),faltas:[],atualizado_por:me.name};
   e.historico.push({etapa:'formulário salvo',quando:'2026-12-13T23:10:00-03:00',quem:me.name});
   return resposta(200,detalhe(n));
  }
  if(r.falha[acao]){const [s,c,t]=r.falha[acao];delete r.falha[acao];if(e){e.erro=t;e.erro_etapa=acao;}return recusa(s,c,t);}
  if(acao==='avisar-amazon'){if(!e?.rastreio)return recusa(409,'sem_aviso','Só pedido da Amazon com o rastreio dos Correios é avisado.');if(!e.amazon_avisado_em)avisarAmazon(e);return resposta(200,detalhe(n));}
  if(!acoesDe(e).includes(acao))return recusa(409,'etapa_fora_de_ordem','Não dá para fazer isso agora.');
  if(acao==='cotar')Object.assign(e,{status:'cotado',frete_cotado:r.frete,prazo_dias:2,frete_projetado:r.projetado,autorizado_em:null});
  else if(acao==='autorizar'){
   const acima=!r.projetado||Number(r.frete)>Number(r.projetado);
   if(acima&&!(body.forcar&&podeDe(me).autorizar_acima))return recusa(409,r.projetado?'acima_do_projetado':'sem_projetado',r.projetado?`O frete R$ ${r.frete} passou do projetado R$ ${r.projetado}.`:'O pedido não tem frete lançado para comparar: só o administrador autoriza.');
   Object.assign(e,{status:'autorizado',autorizado_em:'2026-12-13T23:11:00-03:00',autorizado_por:me.name,autorizacao_texto:acima?'O frete passou do projetado; o administrador autorizou.':'O frete cabe no frete projetado.'});
  }
  else if(acao==='carrinho')Object.assign(e,{status:'no_carrinho',me_id:'9b0c-me',me_protocolo:'ORD-202612001',me_preco:r.frete});
  else if(acao==='comprar'){
   if(String(body.valor)!==String(e.me_preco))return recusa(409,'valor_mudou','O valor mudou.');
   Object.assign(e,{status:'etiqueta_gerada',comprado_em:'2026-12-13T23:12:00-03:00',comprado_por:me.name,gerado_em:'2026-12-13T23:12:01-03:00'});
  }
  else if(acao==='gerar')Object.assign(e,{status:'etiqueta_gerada'});
  else if(acao==='imprimir'){
   Object.assign(e,{status:e.rastreio?'postado':'impressa',etiqueta_url:'https://sandbox.melhorenvio.com.br/imprimir/abc.pdf',impresso_em:'2026-12-13T23:13:00-03:00'});
   if(r.guardar)e.etiqueta_guardada_em='2026-12-13T23:13:01-03:00';
   if(r.rastreioNoImprimir&&!e.rastreio){Object.assign(e,{status:'postado',rastreio:'AA123456789BR'});avisarAmazon(e);}
   e.erro=null;const x=detalhe(n);if(r.pessoal?.mudou)x.pedido.situacao='Em digitação';return resposta(200,{...x,pessoal:plain(r.pessoal)});
  }
  else if(acao==='rastreio'){if(!e.rastreio){Object.assign(e,{status:'postado',rastreio:'AA123456789BR'});}if(!e.amazon_avisado_em)avisarAmazon(e);}
  else if(acao==='cancelar'){Object.assign(e,{status:'cancelado',cancelado_em:'2026-12-13T23:14:00-03:00',cancelado_por:me.name});const d2=detalhe(n);delete r.envios[n];return resposta(200,{...d2,envio:null,acoes:acoesDe(null)});}
  e.erro=null;
  return resposta(200,detalhe(n));
 };
 const f=fake({rotas});
 // As duas primeiras linhas da lista: pedidos da Amazon da Kia, de envio próprio (a 3ª, 311214, é Flex).
 const base=f.vendas.find(v=>v.bling_number==='311299');
 f.vendas=[...PEDIDOS.map(x=>({...plain(base),number:x.pedido_marketplace,bling_number:x.numero,channel:'amazon',plataforma:'Amazon',store:'kia',store_id:'loja-kia',buyer:x.cliente,total:x.total})),...f.vendas];
 f.envios={...f.envios,'312500':PROPRIO,'312400':PROPRIO};
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const abertas=[];w.open=(url)=>{abertas.push(url);return null;};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 // M-1098: o POST do chamado vai em multipart (FormData) e o dublê lê JSON: os campos chegam como {campo: [valores]} (o
 // arquivo como {name, type, size}); os cabeçalhos ficam os que a tela mandou.
 w.fetch=(url,options)=>{
  if(!(options?.body instanceof w.FormData))return f.handle(url,options);
  const campos={};for(const [k,v] of options.body.entries())(campos[k]??=[]).push(typeof v==='string'?v:{name:v.name,type:v.type,size:v.size});
  return f.handle(url,{...options,body:JSON.stringify(campos)});
 };
 if(opts.guardado)w.localStorage.setItem(...opts.guardado);
 if(opts.historico)w.history.replaceState(opts.historico,'');
 w.eval(code+';window.__pme={barrados:()=>erpBarrados,subaba:()=>pvSubaba,porSubaba:v=>{pvSubaba=v;pvRender();},abrirSubaba:v=>{pvAbrirSubaba(v);},pessoa:()=>erpPessoa,painel:()=>pvPainel,envio:()=>pmeAtual(),pendente:()=>pmePendente(),mexido:()=>pmeMexido(pmeAtual()),redesenhar:()=>{pvPainelDesenhar();},abrirPainel:(t,c)=>{pvPainelAbrir(t,c);},fecharPainel:()=>{pvPainelFechar();},pedido:(numero,venda,pedido)=>{const m=pmeNovo(numero,venda);if(pedido!==undefined)m.dados={pedido};return {texto:pmePedido(m),html:pmePedidoHtml(m),url:pmeUrl(m,"cotar")};}};');
 await settle(20);
 const e={dom,w,d,f,r,abertas};
 e.calls=(p,m)=>f.calls.filter(c=>c.path===p&&(!m||c.method===m));
 e.meCalls=()=>f.calls.filter(c=>c.path.startsWith(ROTA)&&c.path!==`${ROTA}/saldo`).map(c=>`${c.method} ${c.path.slice(ROTA.length)||'/'}`);
 e.subabas=()=>[...d.querySelectorAll('#pv-subabas [data-pv-subaba]')].map(b=>`${b.textContent}${b.classList.contains('active')?'*':''}`);
 e.entrar=async()=>{d.querySelector('[data-pv-subaba="pedidos"]')?.click();await settle(30);};
 e.painel=()=>d.getElementById('pv-painel');
 e.linha=n=>[...d.querySelectorAll('tr[data-pv-row]')].find(tr=>tr.dataset.pvRow.endsWith('|'+(PEDIDOS.find(x=>x.numero===n)?.pedido_marketplace||n)));
 e.celula=n=>e.linha(n)?.querySelector('td.pv-envio');
 e.abrir=async n=>{const b=e.celula(n)?.querySelector('button[data-pv-envio]');assert.ok(b,'o Envio do pedido '+n+' na lista');b.click();await settle(30);};
 e.titulo=()=>d.getElementById('pv-painel-titulo')?.textContent||'';
 e.botoes=()=>[...d.querySelectorAll('[data-pme-botoes] button')].map(b=>b.textContent.trim());
 e.botao=t=>[...d.querySelectorAll('[data-pme-botoes] button')].find(b=>b.textContent.trim().startsWith(t));
 e.clicar=async t=>{const b=e.botao(t);assert.ok(b,'botão: '+t);b.click();await settle(30);};
 e.campo=k=>d.querySelector(`#pv-painel [data-pme-campo="${k}"]`);
 e.digitar=async(k,v)=>{const el=e.campo(k);el.value=v;el.dispatchEvent(new w.Event('input',{bubbles:true}));el.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();};
 e.feitas=()=>[...d.querySelectorAll('.pme-etapa.is-feita')].map(li=>li.dataset.pmeEtapa);
 e.atual=()=>d.querySelector('.pme-etapa.is-atual')?.dataset.pmeEtapa||null;
 e.cartao=k=>(d.querySelector(`#pv-painel [data-pme-cartao="${k}"]`)?.textContent||'').replace(/\u00a0/g,' ');
 e.resumo=()=>(d.querySelector('[data-pme-lugar="resumo"]')?.textContent||'').replace(/\u00a0/g,' ');
 e.saldo=()=>(d.querySelector('[data-pme-lugar="saldo"]')?.textContent||'').replace(/\u00a0/g,' ');
 e.avisos=()=>[...d.querySelectorAll('#pv-painel .pv-painel-corpo .pme-aviso')].map(p=>p.textContent);
 e.janela=()=>d.querySelector('dialog.pme-dialog');
 e.naJanela=async sel=>{const b=e.janela().querySelector(sel);assert.ok(b,sel);b.click();await settle(30);};
 e.erro=()=>d.querySelector('[data-pme-erro]')?.textContent||'';
 e.notice=()=>d.getElementById('notice').textContent;
 e.esc=async()=>{(d.activeElement||d.body).dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));await settle();};
 return e;
}

test('Melhor Envio in the Envio panel (owner, 14/12/2026: "nao e para ter uma sub aba"): the subaba is gone from the tabs, also for who has the line of the groups; who had it open in the navigation, in a message or in a link falls in Pedidos, never in an empty screen',async()=>{
 const e=await setup();
 assert.deepEqual(e.subabas(),['Gerente*','Devolução','Logística','Manutenção','Pedidos','Reembolsos']);
 assert.ok(!html.includes('melhorenvio'));
 // O passo da navegação (o Voltar do navegador, o F5) que ainda diz 'melhorenvio'.
 e.w.__pme.porSubaba('melhorenvio');await settle(20);
 assert.equal(e.w.__pme.subaba(),'pedidos');assert.deepEqual(e.subabas(),['Gerente','Devolução','Logística','Manutenção','Pedidos*','Reembolsos']);
 assert.ok(e.linha('312500'),'a lista de Pedidos aparece');
 // O ?subaba=melhorenvio e a mensagem do DaVinci.
 const l=await setup();l.w.__pme.abrirSubaba('melhorenvio');await settle(30);
 assert.equal(l.w.__pme.subaba(),'pedidos');assert.ok(l.linha('312500'));
 const c=await setup({me:ME_COMPRA});assert.deepEqual(c.subabas().map(s=>s.replace('*','')),['Manutenção','Pedidos']);
 c.w.__pme.porSubaba('melhorenvio');await settle(20);assert.equal(c.w.__pme.subaba(),'pedidos');
 for(const x of [e,l,c])assert.equal(x.calls(ROTA).length,0,'a lista dos envios não é mais lida');
});

test('Melhor Envio in the Envio panel: one click on "Envio próprio" in the list opens the side panel with everything, with no button in the way — Tipo de envio, Status, Envio and Situação as before and, below them, the steps, the warnings, Pacote, Frete, Destinatário, Remetente, Nota, Produtos; the form already filled (SEDEX, 15×15×15 cm, 0,500 kg, R$ 1.000); Salvar and Cotar frete in the fixed foot; Flex orders are as they were',async()=>{
 const e=await setup({avisos:['O pedido está sem frete lançado: não há frete projetado para comparar.']}),{d}=e;
 await e.entrar();await e.abrir('312500');
 assert.deepEqual(e.meCalls(),['GET /312500']);
 assert.match(e.titulo(),/701-0952121-6741844/);assert.equal(d.querySelectorAll('#pv-painel').length,1);
 assert.equal(d.querySelector('[data-pme-painel]'),null,'sem botão para abrir');
 // A ordem: os blocos de hoje e, depois da Situação, o Melhor Envio.
 const blocos=[...d.querySelectorAll('#pv-painel .pv-grupo-titulo')].map(h=>h.textContent);
 assert.equal(blocos[0],'Tipo de envio');
 assert.deepEqual(blocos.slice(blocos.indexOf('Etiqueta do Melhor Envio')),['Etiqueta do Melhor Envio','Pacote','Frete e etiqueta','Destinatário','Remetente','Nota fiscal','Produtos']);
 assert.ok(e.calls('/api/pedidos-venda/312500/logistica').length===1,'o Status continua sendo lido');
 assert.equal(d.querySelector('.pme-ambiente').textContent,'Sandbox (teste)');
 assert.equal(e.campo('servico_id').value,'2');assert.equal(e.campo('servico_id').selectedOptions[0].textContent,'SEDEX (Correios)');
 assert.deepEqual(['altura','largura','comprimento','peso','valor_declarado'].map(k=>e.campo(k).value),['15','15','15','0,500','1000,00']);
 assert.equal(e.campo('destinatario.name').value,'Fulana de Tal');assert.equal(e.campo('destinatario.postal_code').value,'01310100');
 // Como no Bling: o remetente com um documento só e sem inscrição estadual; a nota é só informação, não um campo.
 assert.equal(e.campo('remetente.document').value,'11144477735');assert.match(e.cartao('remetente'),/CPF ou CNPJ/);
 for(const k of ['destinatario.state_register','remetente.state_register','remetente.company_document','nf_chave'])assert.equal(e.campo(k),null,k);
 assert.equal(e.cartao('nota'),`Nota fiscalNF 12345 · LOJA KIA LTDAChave ${CHAVE}`);assert.doesNotMatch(e.painel().textContent,/Correios pedem/);
 assert.match(e.cartao('produtos'),/Mala de bordo.*1.*R\$ 199,90/);
 assert.deepEqual([...d.querySelectorAll('.pme-etapa')].map(li=>li.textContent.replace(/^\d/,'')),['Preenchido','Cotado','Autorizado','No carrinho','Comprado','Etiqueta gerada','Impressa','Rastreio']);
 assert.deepEqual(e.feitas(),[]);assert.equal(e.atual(),null);
 // Os botões no pé, fora da parte que rola.
 assert.deepEqual(e.botoes(),['Salvar','Cotar frete']);
 const pe=d.querySelector('[data-pme-botoes]').closest('[data-pme-pe]');
 assert.equal(pe.parentElement,e.painel());assert.equal(pe.previousElementSibling.className,'pv-painel-corpo');
 assert.equal(e.resumo(),'Ainda não salvo');
 assert.match(e.cartao('frete'),/Frete projetadoR\$ 35,00 \(lançado no pedido\)/);
 assert.match(e.avisos().join(' '),/sem frete lançado: não há frete projetado/);
 assert.equal(d.querySelector('[data-pme-padrao]'),null,'no padrão, sem o "Voltar ao padrão"');
 // O Flex ao lado: o painel de sempre, sem Melhor Envio nem pé.
 await e.abrir('2000019863142634');
 assert.equal(d.querySelector('#pv-painel [data-pme]'),null);assert.equal(d.querySelector('[data-pme-pe]'),null);
 assert.deepEqual(e.meCalls(),['GET /312500']);
 // Produção: o selo verde. Sem o token: o aviso em vermelho.
 const prod=await setup({ambiente:'producao',token:false});await prod.entrar();await prod.abrir('312500');
 assert.equal(prod.d.querySelector('.pme-ambiente').textContent,'Produção');
 assert.match(prod.d.querySelector('.pv-painel-corpo .pme-aviso.is-erro').textContent,/Falta o token do Melhor Envio/);
});

test('Melhor Envio in the Envio panel: an envio already saved (the 314361 of the owner, step Preenchido, saved before this screen) opens as it is — its own numbers, the step, the two warnings, Salvar, Cotar frete and Cancelar envio — and a canceled one shows who canceled',async()=>{
 const rascunho={status:'rascunho',ambiente:'producao',servico_id:2,servico_nome:'SEDEX',altura:20,largura:16,comprimento:17,peso:'0.700',valor_declarado:'1000.00',destinatario:{...DEST,number:'45'},remetente:{},produtos:[{name:'Mala',quantity:2,unitary_value:'99.95'}],nf_chave:CHAVE,historico:[{etapa:'formulário salvo',quando:'2026-12-14T11:12:00-03:00',quem:'adm'}]};
 const e=await setup({gravados:{'312500':rascunho},ambiente:'producao',projetado:null,semRemetente:true,avisos:['O pedido está sem frete lançado: não há frete projetado para comparar.','Sem remetente cadastrado: preencha em “Ver ou mudar o remetente padrão” (ou aqui; fica guardado como padrão).']}),{d}=e;
 await e.entrar();await e.abrir('312500');
 assert.equal(e.atual(),'rascunho');assert.deepEqual(e.botoes(),['Salvar','Cotar frete','Cancelar envio']);
 assert.deepEqual(['altura','largura','comprimento','peso','destinatario.number','remetente.name'].map(k=>e.campo(k).value),['20','16','17','0,700','45','']);
 assert.equal(e.avisos().length,2);assert.match(e.resumo(),/^Preenchido$/);assert.match(e.cartao('frete'),/o pedido está sem frete lançado/);
 assert.equal(e.w.__pme.pendente(),false,'abrir não conta como mexer');
 // Sem nenhum remetente padrão: "Guardar como remetente padrão" já marcado (é o que o aviso diz), e só vale preenchido.
 assert.equal(d.querySelector('[data-pme-guardar]').checked,true);
 await e.digitar('altura','21');await e.clicar('Salvar');
 assert.equal(e.calls(`${ROTA}/312500`,'PUT')[0].body.remetente_padrao,false,'em branco não vira o padrão');
 for(const [k,v] of Object.entries(REM))if(k!=='company_document')await e.digitar(`remetente.${k}`,v);
 await e.clicar('Salvar');
 const corpo=e.calls(`${ROTA}/312500`,'PUT')[1].body;
 assert.equal(corpo.remetente_padrao,true);assert.deepEqual(corpo.remetente,REM);
 assert.equal(d.querySelector('[data-pme-guardar]').checked,false,'já há um padrão: o próximo é escolha da pessoa');
 const x=await setup({gravados:{'312500':{...rascunho,status:'cancelado',cancelado_em:'2026-12-14T11:30:00-03:00',cancelado_por:'adm'}}});await x.entrar();await x.abrir('312500');
 assert.match(x.avisos()[0],/Envio cancelado por adm em 14\/12\/2026,? 11:30/);
});

test('Melhor Envio in the Envio panel: the width of each field comes from a class of bling-layout.css, never from style="" — the CSP of the ERP (style-src self, erp_local/api.py) drops style="" and the fields came out squeezed in production (14/12/2026)',async()=>{
 const api=fs.readFileSync(path.resolve(__dirname,'../app/erp_local/api.py'),'utf8');
 assert.match(api,/style-src 'self'; /,'se a política mudar, rever este teste');
 const e=await setup(),{d}=e;
 await e.entrar();await e.abrir('312500');
 const confere=(raiz,onde)=>{
  assert.deepEqual([...raiz.querySelectorAll('[style]')].map(x=>x.outerHTML.slice(0,120)),[],`${onde}: nada de style=""`);
  const campos=[...raiz.querySelectorAll('.pme-campo')];assert.ok(campos.length,`${onde}: tem campos`);
  for(const c of campos){
   const l=[...c.classList].find(x=>/^pme-l\d+$/.test(x)),nome=c.querySelector('span').textContent;
   assert.ok(l,`${onde}: ${nome} sem a classe da largura`);
   assert.ok(realCss.includes(`.${l}{grid-column:span ${l.slice(5)}}`),`${onde}: .${l} (${nome}) não está no bling-layout.css`);
  }
  return campos.length;
 };
 assert.equal(confere(d.querySelector('#pv-painel'),'painel'),29);
 d.querySelector('[data-pme-remetente]').click();await settle(20);
 assert.deepEqual([...e.janela().querySelectorAll('[style]')],[],'janela do remetente: nada de style=""');
});

test('Melhor Envio in the Envio panel: the default sender (there is no list anymore) is seen and changed from the Remetente block — saving it fills the envio whose sender is blank and the link "Preencher com o remetente padrão" brings it when the sender is another; who only sees has no Gravar',async()=>{
 const e=await setup({semRemetente:true}),{d}=e;
 await e.entrar();await e.abrir('312500');
 assert.equal(e.campo('remetente.name').value,'');assert.equal(d.querySelector('[data-pme-usar-padrao]'),null);
 await e.digitar('destinatario.complement','casa 2');
 d.querySelector('[data-pme-remetente]').click();await settle(20);
 assert.match(e.janela().textContent,/Falta: Nome, CEP/);
 for(const [k,v] of Object.entries(REM))if(k!=='company_document')e.janela().querySelector(`[data-pme-rem="${k}"]`).value=v;
 await e.naJanela('[data-pme-ir]');
 assert.equal(e.janela(),null);assert.deepEqual(e.calls(`${ROTA}/remetente`,'PUT')[0].body.dados,REM);
 assert.equal(e.campo('remetente.document').value,REM.document);
 assert.equal(e.campo('destinatario.complement').value,'casa 2','o que estava digitado fica');
 assert.equal(d.querySelector('[data-pme-guardar]').checked,false,'o padrão acabou de ser gravado');
 assert.match(e.notice(),/Falta salvar o envio/);assert.match(e.resumo(),/mudanças não salvas/);
 await e.digitar('remetente.name','Outra Loja');
 const usar=d.querySelector('[data-pme-usar-padrao]');assert.ok(usar);usar.click();await settle();
 assert.equal(e.campo('remetente.name').value,REM.name);assert.equal(d.querySelector('[data-pme-usar-padrao]'),null);
 const v=await setup({me:ME_VER});await v.entrar();await v.abrir('312500');
 const b=v.d.querySelector('[data-pme-remetente]');assert.equal(b.textContent,'Ver o remetente padrão');b.click();await settle(20);
 assert.equal(v.janela().querySelector('[data-pme-ir]'),null);assert.ok(v.janela().querySelector('[data-pme-rem="name"]').disabled);
 assert.equal(v.janela().querySelector('[data-pme-rem-bling]'),null,'o botão do remetente de outro sistema saiu (M-1053)');
});

test('Melhor Envio in the Envio panel (owner, 14/12/2026, "com base igual a do bling"): there is one sender for all — the envio saved with a blank sender (the 314361) opens with the default one, without counting as a change, and Cotar saves it; the one who has another sender keeps it; a sender of before with a CNPJ shows it in the only document field',async()=>{
 const rascunho={status:'rascunho',ambiente:'producao',servico_id:2,altura:15,largura:15,comprimento:15,peso:'0.500',valor_declarado:'1000.00',destinatario:DEST,remetente:{name:'',document:'',postal_code:''},produtos:[{name:'Mala',quantity:1,unitary_value:'99.95'}],nf_chave:null,historico:[]};
 const e=await setup({gravados:{'312500':rascunho,'312400':{...rascunho,remetente:{...REM,name:'Outra Loja',document:'',company_document:'12345678000199'}}}}),{d,w}=e;
 await e.entrar();await e.abrir('312500');
 assert.deepEqual(['name','document','postal_code','number'].map(k=>e.campo(`remetente.${k}`).value),[REM.name,REM.document,REM.postal_code,REM.number]);
 assert.equal(w.__pme.pendente(),false);assert.equal(d.querySelector('[data-pme-usar-padrao]'),null);
 await e.clicar('Cotar frete');
 assert.deepEqual(e.calls(`${ROTA}/312500`,'PUT')[0].body.remetente,REM);assert.equal(e.atual(),'cotado');
 await e.abrir('312400');
 assert.deepEqual(['name','document'].map(k=>e.campo(`remetente.${k}`).value),['Outra Loja','12345678000199']);
 assert.ok(d.querySelector('[data-pme-usar-padrao]'),'o padrão a um clique');
 // A nota: achada só pelo CPF, escrito ao lado dela; sem nenhuma, uma frase, e o envio segue.
 const cpf=await setup({nota:{nf_pelo_documento:true}});await cpf.entrar();await cpf.abrir('312500');
 assert.match(cpf.cartao('nota'),/pode ser de outra compra dele/);assert.deepEqual(cpf.avisos(),[]);
 const sem=await setup({nota:{nf_chave:'',nf_numero:null,nf_emitente:null}});await sem.entrar();await sem.abrir('312500');
 assert.equal(sem.cartao('nota'),'Nota fiscalNenhuma nota achada para este pedido. A etiqueta não depende dela.');
 await sem.clicar('Cotar frete');await sem.clicar('Autorizar');assert.equal(sem.atual(),'no_carrinho');assert.ok(sem.botao('Comprar etiqueta'));
});

test('M-1053 (17/12/2026, Prévia 185): the window of the default sender has no "Usar o mesmo do Bling" and reads nothing from another system — the person types and Gravar saves by the PUT, as before',async()=>{
 const e=await setup({semRemetente:true}),{d}=e;
 await e.entrar();await e.abrir('312500');
 d.querySelector('[data-pme-remetente]').click();await settle(20);
 const j=e.janela();
 assert.equal(j.querySelector('[data-pme-rem-bling]'),null);assert.equal(j.querySelector('[data-pme-rem-origem]'),null);
 assert.doesNotMatch(j.textContent,/Bling/);
 assert.equal(e.calls(`${ROTA}/remetente/bling`).length,0);
 for(const [k,v] of Object.entries(OUTRO_REM)){const i=j.querySelector(`[data-pme-rem="${k}"]`);if(i)i.value=v;}
 await e.naJanela('[data-pme-ir]');
 assert.deepEqual(e.calls(`${ROTA}/remetente`,'PUT').map(c=>c.body.dados),[OUTRO_REM]);
 assert.equal(e.campo('remetente.document').value,OUTRO_REM.document);assert.match(e.notice(),/Falta salvar o envio/);
 assert.equal(e.calls(`${ROTA}/remetente/bling`).length,0);
});

test('Melhor Envio in the Envio panel: what is being typed is never lost — a redraw, the refresh of the list, the Status that arrives late and a refusal keep the text, the focus and the cursor; the note "mudanças não salvas" comes and goes; changing the box and clicking a button right after works in the first click',async()=>{
 const e=await setup(),{d,w}=e;
 e.f.hold('/api/pedidos-venda/312500/logistica');
 await e.entrar();await e.abrir('312500');
 const c=e.campo('destinatario.complement');c.focus();c.value='fundos';c.setSelectionRange(3,3);c.dispatchEvent(new w.Event('input',{bubbles:true}));await settle();
 assert.equal(e.campo('destinatario.complement'),c,'digitar não redesenha');assert.match(e.resumo(),/mudanças não salvas/);
 const corpo=d.querySelector('.pv-painel-corpo');corpo.scrollTop=321;
 e.f.release('/api/pedidos-venda/312500/logistica');await settle(20);
 const n=e.campo('destinatario.complement');assert.notEqual(n,c,'o Status chegou e o painel foi redesenhado');
 assert.equal(n.value,'fundos');assert.equal(d.activeElement,n);assert.equal(n.selectionStart,3);assert.equal(d.querySelector('.pv-painel-corpo').scrollTop,321);
 // O Atualizar da lista (e a leitura de tempos em tempos) não mexe no painel.
 d.querySelector('#pv-bar [data-pv-reload],#pv-bar .catalog-bar-primary')?.click();await settle(30);
 assert.equal(e.campo('destinatario.complement').value,'fundos');assert.equal(e.meCalls().length,1,'o formulário não é lido de novo por cima');
 // Voltou ao que era: a nota some.
 await e.digitar('destinatario.complement','ap 1');assert.doesNotMatch(e.resumo(),/não salvas/);assert.equal(w.__pme.pendente(),false);
 // A recusa deixa o que foi digitado.
 await e.digitar('peso','0,900');assert.ok(d.querySelector('[data-pme-padrao]'),'o "Voltar ao padrão" aparece sem redesenhar');
 const cotar=e.botao('Cotar frete');e.r.falhaPut=[500,'erro','O DaVinci não respondeu.'];
 // O campo de número avisa que mudou (change) no aperto do mouse, antes do clique: o botão tem de ser o mesmo.
 const p=e.campo('peso');p.value='0,950';p.dispatchEvent(new w.Event('input',{bubbles:true}));p.dispatchEvent(new w.Event('change',{bubbles:true}));
 assert.ok(cotar.isConnected,'o botão embaixo do mouse continua o mesmo');cotar.click();await settle(30);
 assert.match(e.erro(),/não respondeu/);assert.equal(e.campo('peso').value,'0,950');assert.match(e.resumo(),/mudanças não salvas/);
 // Enquanto o DaVinci responde, nada se digita nem se clica duas vezes.
 e.f.hold(`${ROTA}/312500`);e.botao('Salvar').click();await settle();
 assert.ok(e.campo('peso').disabled);assert.deepEqual(e.botoes(),['Aguarde…','Cotar frete']);assert.ok([...d.querySelectorAll('[data-pme-botoes] button')].every(b=>b.disabled));
 e.f.release(`${ROTA}/312500`);await settle(30);
 assert.equal(e.campo('peso').value,'0,950');assert.equal(e.notice(),'Envio salvo.');assert.doesNotMatch(e.resumo(),/não salvas/);
});

test('Melhor Envio in the Envio panel: leaving with something typed and not saved asks first — ×, Esc, another order, another subaba, another screen of the menu: Voltar stays, "Sair sem salvar" goes, "Salvar e sair" saves and goes; with nothing typed it just closes; a refusal of the save keeps the panel; with an action in progress it waits',async()=>{
 const e=await setup(),{d,w}=e;
 await e.entrar();await e.abrir('312500');
 // Nada mexido: fecha direto.
 d.querySelector('[data-pv-painel-fechar]').click();await settle();assert.equal(e.painel(),null);assert.equal(e.janela(),null);
 await e.abrir('312500');await e.digitar('destinatario.complement','casa 9');
 // × → Voltar: continua tudo.
 d.querySelector('[data-pv-painel-fechar]').click();await settle();
 assert.match(e.janela().textContent,/O que você mudou no envio do pedido .*701-0952121-6741844 ainda não foi salvo/);
 assert.doesNotMatch(e.janela().textContent,/312500/);assert.ok(e.janela().querySelector('.pr-pergunta .store-mark'),'o símbolo da Amazon');
 assert.deepEqual([...e.janela().querySelectorAll('.form-footer button')].map(b=>b.textContent),['Voltar','Sair sem salvar','Salvar e sair']);
 await e.naJanela('.form-footer [data-pme-fechar]');
 assert.ok(e.painel());assert.equal(e.campo('destinatario.complement').value,'casa 9');
 // Esc.
 e.campo('destinatario.complement').focus();await e.esc();assert.ok(e.janela());assert.ok(e.painel());await e.naJanela('.form-footer [data-pme-fechar]');
 // Outro pedido → Salvar e sair: grava o 312500 e abre o 312400, com os dados dele.
 e.celula('312400').querySelector('button').click();await settle();
 assert.match(e.titulo(),/701-0952121-6741844/,'o outro não abre antes da resposta');
 await e.naJanela('[data-pme-ir]');
 assert.equal(e.calls(`${ROTA}/312500`,'PUT')[0].body.destinatario.complement,'casa 9');
 assert.match(e.titulo(),/702-1752389-4434656/);assert.equal(e.campo('destinatario.complement').value,'ap 1');assert.equal(e.janela(),null);
 // O DaVinci recusa o "Salvar e sair": a janela fica com a frase e o painel também.
 await e.digitar('peso','0,600');d.querySelector('[data-pv-painel-fechar]').click();await settle();
 e.r.falhaPut=[422,'caixa_invalida','Confira: peso'];await e.naJanela('[data-pme-ir]');
 assert.match(e.janela().querySelector('.p2-dialog-error').textContent,/Confira: peso/);assert.equal(e.campo('peso').value,'0,600');
 await e.naJanela('.form-footer [data-pme-fechar]');
 // × → Salvar e sair: grava e o painel fecha (o × que a pessoa clicou já foi redesenhado pelo Salvar).
 d.querySelector('[data-pv-painel-fechar]').click();await settle();await e.naJanela('[data-pme-ir]');
 assert.equal(e.r.envios['312400'].peso,'0.600');assert.equal(e.painel(),null,'salvou e fechou');
 await e.abrir('312400');assert.equal(e.campo('peso').value,'0,600');await e.digitar('peso','0,700');
 // Esc → Salvar e sair também.
 await e.esc();await e.naJanela('[data-pme-ir]');assert.equal(e.painel(),null);assert.equal(e.r.envios['312400'].peso,'0.700');
 await e.abrir('312400');await e.digitar('peso','0,800');
 // Outra subaba → Sair sem salvar: vai, e nada foi gravado.
 const puts=e.calls(`${ROTA}/312400`,'PUT').length;
 d.querySelector('[data-pv-subaba="manutencao"]').click();await settle();assert.equal(w.__pme.subaba(),'pedidos');assert.ok(e.janela());
 await e.naJanela('[data-pme-outro]');
 assert.equal(w.__pme.subaba(),'manutencao');assert.equal(e.painel(),null);assert.equal(e.calls(`${ROTA}/312400`,'PUT').length,puts);
 // Descartado de propósito: ao abrir de novo, não volta.
 await e.entrar();await e.abrir('312400');assert.equal(e.campo('peso').value,'0,700');assert.equal(d.querySelector('[data-pme-voltou]'),null);
 // Com uma ação em curso: espera.
 e.f.hold(`${ROTA}/312400`);e.botao('Salvar').click();await settle();
 d.querySelector('[data-pv-painel-fechar]').click();await settle();
 assert.ok(e.painel());assert.equal(e.janela(),null);assert.match(e.notice(),/Aguarde/);
 e.f.release(`${ROTA}/312400`);await settle(30);
 // F5 ou fechar a aba: o aviso do navegador, só com algo por salvar.
 const sair=()=>{const ev=new w.Event('beforeunload',{cancelable:true});w.dispatchEvent(ev);return ev.defaultPrevented;};
 assert.equal(sair(),false);await e.digitar('peso','0,650');assert.equal(sair(),true);
});

test('Melhor Envio in the Envio panel: when the panel closes without a click that can ask (the Back of the browser, an order opened by another screen), what was typed comes back when the same order is opened again, with a note and "Descartar"; if the envio changed meanwhile, it does not come over the new one',async()=>{
 const e=await setup(),{d,w}=e;
 await e.entrar();await e.abrir('312500');await e.digitar('destinatario.complement','casa 9');
 w.__pme.fecharPainel();await settle();await e.abrir('312400');assert.equal(d.querySelector('[data-pme-voltou]'),null);assert.equal(e.campo('destinatario.complement').value,'ap 1');
 await e.abrir('312500');
 assert.equal(e.campo('destinatario.complement').value,'casa 9');assert.match(d.querySelector('[data-pme-voltou]').textContent,/Voltou o que você tinha digitado/);assert.match(e.resumo(),/não salvas/);
 d.querySelector('[data-pme-descartar]').click();await settle();
 assert.equal(e.campo('destinatario.complement').value,'ap 1');assert.equal(d.querySelector('[data-pme-voltou]'),null);assert.equal(w.__pme.pendente(),false);
 await e.digitar('destinatario.complement','casa 10');w.__pme.fecharPainel();
 e.r.envios['312500']={status:'rascunho',ambiente:'sandbox',servico_id:2,altura:15,largura:15,comprimento:15,peso:'0.500',valor_declarado:'1000.00',destinatario:{...DEST,complement:'gravado por outra pessoa'},remetente:REM,produtos:[],nf_chave:CHAVE,historico:[]};
 await e.abrir('312500');assert.equal(e.campo('destinatario.complement').value,'gravado por outra pessoa');assert.equal(d.querySelector('[data-pme-voltou]'),null);
});

test('Melhor Envio in the Envio panel: a late answer of one order never shows — nor buys, opens a window, puts in the cart or prints — in the panel of another',async()=>{
 const e=await setup({frete:'48.90'}),{d,w}=e;
 await e.entrar();
 // A leitura do 312500 chega depois que o 312400 abriu.
 e.f.hold(`${ROTA}/312500`);await e.abrir('312500');assert.match(d.querySelector('[data-pme]').textContent,/Carregando o envio/);assert.equal(d.querySelector('[data-pme-pe]'),null);
 await e.abrir('312400');await e.digitar('destinatario.name','Beltrano Silva');
 e.f.release(`${ROTA}/312500`);await settle(30);
 assert.equal(d.querySelector('[data-pme]').dataset.pme,'312400');assert.equal(e.campo('destinatario.name').value,'Beltrano Silva');
 // O Autorizar do 312400 (acima do projetado) responde com o painel do 312500 aberto: nenhuma janela, nada no carrinho.
 await e.clicar('Cotar frete');e.f.hold(`${ROTA}/312400/autorizar`);e.botao('Autorizar').click();await settle();
 w.__pme.abrirPainel('envio','amazon|loja-kia|701-0952121-6741844');await settle(30);
 e.f.release(`${ROTA}/312400/autorizar`);await settle(30);
 assert.equal(d.querySelector('[data-pme]').dataset.pme,'312500');assert.equal(e.janela(),null);assert.equal(e.erro(),'');assert.deepEqual(e.botoes(),['Salvar','Cotar frete']);
 assert.equal(e.calls(`${ROTA}/312400/carrinho`).length,0);
 // Dentro do projetado, o mesmo: autorizado, mas o carrinho espera a pessoa voltar a ele.
 e.r.frete='20.00';await e.clicar('Cotar frete');e.f.hold(`${ROTA}/312500/autorizar`);e.botao('Autorizar').click();await settle();
 w.__pme.abrirPainel('envio','amazon|loja-kia|702-1752389-4434656');await settle(30);e.f.release(`${ROTA}/312500/autorizar`);await settle(30);
 assert.equal(e.calls(`${ROTA}/312500/carrinho`).length,0);assert.equal(d.querySelector('[data-pme]').dataset.pme,'312400');
 await e.abrir('312500');assert.equal(e.atual(),'autorizado');assert.ok(e.botao('Pôr no carrinho'));
 // A janela do Comprar é a do pedido dela, e a resposta atrasada da compra não toca no painel do outro.
 await e.clicar('Pôr no carrinho');await e.clicar('Comprar etiqueta');assert.match(e.janela().textContent.replace(/ /g,' '),/do pedido .*701-0952121-6741844 por R\$ 20,00\?/);assert.doesNotMatch(e.janela().textContent,/312500/);
 e.f.hold(`${ROTA}/312500/comprar`);e.janela().querySelector('[data-pme-ir]').click();await settle();
 w.__pme.abrirPainel('envio','amazon|loja-kia|702-1752389-4434656');await settle(30);
 e.f.release(`${ROTA}/312500/comprar`);await settle(30);
 assert.deepEqual(e.calls(`${ROTA}/312500/comprar`).map(c=>c.body),[{valor:'20.00'}]);assert.equal(e.calls(`${ROTA}/312400/comprar`).length,0);
 assert.equal(d.querySelector('[data-pme]').dataset.pme,'312400');assert.equal(e.atual(),'cotado');assert.equal(e.janela(),null);
 // O Imprimir que responde tarde não abre o PDF de um pedido com o painel de outro na tela.
 await e.abrir('312500');e.f.hold(`${ROTA}/312500/imprimir`);e.botao('Imprimir etiqueta').click();await settle();
 w.__pme.abrirPainel('envio','amazon|loja-kia|702-1752389-4434656');await settle(30);e.f.release(`${ROTA}/312500/imprimir`);await settle(30);
 assert.deepEqual(e.abertas,[]);
});

test('Melhor Envio in the Envio panel: a reading that fails says so with "Tentar de novo" and the rest of the panel stays; when the DaVinci says the person has no access (403), the panel is the one of always',async()=>{
 const e=await setup(),{d}=e;e.r.fora=503;
 await e.entrar();await e.abrir('312500');
 assert.ok(d.querySelector('[data-pme] .lst-erro'));assert.equal(d.querySelector('[data-pme-pe]'),null);assert.match(d.querySelector('[data-pv-envio-tipo]').textContent,/Envio próprio/);
 e.r.fora=0;d.querySelector('[data-pme-reler]').click();await settle(30);
 assert.deepEqual(e.botoes(),['Salvar','Cotar frete']);
 const x=await setup();x.r.fora=403;await x.entrar();await x.abrir('312500');
 assert.equal(x.d.querySelector('[data-pme]'),null);assert.equal(x.d.querySelector('[data-pme-pe]'),null);assert.match(x.painel().textContent,/Tipo de envio/);
 assert.doesNotMatch(x.painel().textContent,/Melhor Envio/);
});

test('Melhor Envio in the Envio panel, in the Pedidos of consulta: the "Envios Melhor Envio" line of the groups opens the panel of the Envio column (also without the Controle de Estoque); without the line the column is text only (17/12: the column follows only the box of the group); "ver" only reads (no buttons, fields locked); "editar" quotes and authorizes but does not buy without "comprar"; Cancelar only with "excluir"; the access fence lets out each route by METHOD',async()=>{
 const saida=(e,url,method='GET')=>e.w.fetch(url,{method,headers:{'Content-Type':'application/json'},body:method==='GET'?undefined:'{}'}).then(()=>'saiu',()=>'barrada');
 // Sem a linha: a coluna só de texto, sem painel, com ou sem o Controle de Estoque. 17/12/2026 (Eduardo: "se marcar que e
 // para ver e para ver", "não pode ter uma trava"): antes, sem a linha e sem o Controle de Estoque, nem a coluna; agora a
 // coluna Envio só depende da caixinha do grupo (a linha do Melhor Envio segue decidindo só o painel).
 const sem=await setup({me:SO_PEDIDOS});await sem.entrar();
 assert.equal(sem.w.__pme.pessoa().melhorEnvio,false);assert.ok(sem.linha('312500'));
 assert.equal(sem.celula('312500').textContent,'Envio próprio');assert.equal(sem.celula('312500').querySelector('button'),null);
 sem.w.__pme.abrirPainel('envio','amazon|loja-kia|701-0952121-6741844');await settle();assert.equal(sem.painel(),null);
 assert.deepEqual(sem.meCalls(),[]);
 assert.equal(await saida(sem,`${ROTA}/312500`),'barrada');
 const est=await setup({me:{...SO_PEDIDOS,id:'u-es',permissions:{erp_pedidos:{view:true},controle_estoque:{view:true}}}});await est.entrar();
 assert.equal(est.celula('312500').textContent,'Envio próprio');assert.equal(est.celula('312500').querySelector('button'),null);
 est.w.__pme.abrirPainel('envio','amazon|loja-kia|701-0952121-6741844');await settle();assert.equal(est.painel(),null);
 assert.deepEqual(est.meCalls(),[]);
 // Só "ver".
 const v=await setup({me:ME_VER});await v.entrar();
 assert.equal(v.celula('2000019863142634').querySelector('button'),null,'o Flex continua só texto na consulta');
 await v.abrir('312500');
 assert.match(v.painel().textContent,/Tipo de envio/);assert.equal(v.calls('/api/pedidos-venda/312500/logistica').length,0,'o Status é do Pedidos inteiro');
 assert.deepEqual(v.botoes(),[]);assert.match(v.d.querySelector('[data-pme-botoes]').textContent,/Só consulta/);
 assert.ok(v.campo('peso').disabled);assert.ok(v.campo('destinatario.name').disabled);assert.equal(v.d.querySelector('[data-pme-guardar]'),null);
 assert.deepEqual([...v.w.__pme.barrados()],[]);
 for(const [url,m,esperado] of [[`${ROTA}/312500`,'GET','saiu'],[`${ROTA}/remetente`,'GET','saiu'],[`${ROTA}/312500`,'PUT','barrada'],[`${ROTA}/312500/cotar`,'POST','barrada'],[`${ROTA}/312500/comprar`,'POST','barrada'],[`${ROTA}/312500/cancelar`,'POST','barrada'],[`${ROTA}/remetente`,'PUT','barrada'],[`${ROTA}/312500/apagar`,'POST','barrada'],[`${ROTA}/312500/etiqueta`,'GET','saiu'],[`${ROTA}/312500/etiqueta`,'POST','barrada'],[`${ROTA}/312500/avisar-amazon`,'POST','barrada'],[`${ROTA}/remetente/etiqueta`,'GET','barrada'],[`${ROTA}/remetente/bling`,'GET','barrada']])
  assert.equal(await saida(v,url,m),esperado,`${m} ${url}`);
 // "editar" sem "comprar": cota, autoriza, põe no carrinho; o Comprar não aparece (e a cerca barra).
 const ed=await setup({me:ME_EDITA});await ed.entrar();await ed.abrir('312500');
 await ed.clicar('Cotar frete');await ed.clicar('Autorizar');assert.equal(ed.atual(),'no_carrinho');
 assert.deepEqual(ed.botoes(),[]);assert.match(ed.d.querySelector('[data-pme-botoes]').textContent,/permissão "comprar"/);
 assert.equal(ed.botao('Cancelar envio'),undefined,'sem "excluir", sem o Cancelar');
 assert.equal(await saida(ed,`${ROTA}/312500/comprar`,'POST'),'barrada');assert.equal(await saida(ed,`${ROTA}/312500/cancelar`,'POST'),'barrada');
 assert.equal(await saida(ed,`${ROTA}/312500/rastreio`,'POST'),'saiu','POST rastreio');assert.equal(await saida(ed,`${ROTA}/remetente`,'PUT'),'saiu','PUT remetente');
 assert.equal(await saida(ed,`${ROTA}/312500/avisar-amazon`,'POST'),'saiu','POST avisar-amazon');
 assert.equal(await saida(ed,`${ROTA}/remetente/bling`,'GET'),'barrada','GET remetente/bling (saiu na M-1053)');
 assert.deepEqual([...ed.w.__pme.barrados()].filter(c=>!c.endsWith('/comprar')&&!c.endsWith('/cancelar')&&!c.endsWith('/remetente/bling')),[]);
 // "editar" e "comprar": compra (com a janela).
 const c=await setup({me:ME_COMPRA});await c.entrar();await c.abrir('312500');await c.clicar('Cotar frete');await c.clicar('Autorizar');
 await c.clicar('Comprar etiqueta');await c.naJanela('[data-pme-ir]');
 assert.equal(c.atual(),'etiqueta_gerada');assert.deepEqual([...c.w.__pme.barrados()],[]);
 // "excluir": cancela.
 const x=await setup({me:ME_EXCLUI});await x.entrar();await x.abrir('312500');await x.clicar('Cotar frete');
 assert.ok(x.botao('Cancelar envio'));assert.equal(await saida(x,`${ROTA}/312500/cancelar`,'POST'),'saiu','POST cancelar');
});

test('Melhor Envio in the Envio panel: the whole path — Cotar saves the form and quotes; Autorizar (inside the projected freight) puts it in the cart by itself; Comprar opens the window with the value and nothing is bought before confirming; the purchase brings the label; Imprimir opens the PDF; Buscar rastreio shows the code; the steps light up one by one',async()=>{
 const e=await setup(),{d}=e;
 await e.entrar();await e.abrir('312500');
 // Mexe no peso (com vírgula) e no complemento: vão no PUT.
 await e.digitar('peso','0,800');await e.digitar('destinatario.complement','casa 2');
 assert.ok(d.querySelector('[data-pme-padrao]'),'fora do padrão: o "Voltar ao padrão" aparece');
 await e.clicar('Cotar frete');
 assert.deepEqual(e.meCalls(),['GET /312500','PUT /312500','POST /312500/cotar']);
 const put=e.calls(`${ROTA}/312500`,'PUT')[0].body;
 assert.deepEqual([put.servico_id,put.altura,put.largura,put.comprimento,put.peso,put.valor_declarado,put.nf_chave,put.remetente_padrao],[2,15,15,15,'0.800','1000.00',CHAVE,false]);
 assert.equal(put.destinatario.complement,'casa 2');assert.equal(put.destinatario.name,'Fulana de Tal');assert.deepEqual(put.remetente,REM);
 assert.deepEqual(put.produtos,[{name:'Mala de bordo',quantity:1,unitary_value:'199.90'}]);
 assert.deepEqual(e.feitas(),['rascunho','cotado']);assert.equal(e.atual(),'cotado');
 assert.match(d.querySelector('[data-pme-cartao="frete"]').textContent,/Frete cotadoR\$\s?32,50 · 2 dias/);
 assert.deepEqual(e.botoes(),['Salvar','Cotar de novo','Autorizar','Cancelar envio']);
 // Autorizar: dentro do projetado; o carrinho vem sozinho (não gasta).
 await e.clicar('Autorizar');
 assert.deepEqual(e.meCalls().slice(3),['POST /312500/autorizar','POST /312500/carrinho']);
 assert.deepEqual(e.calls(`${ROTA}/312500/autorizar`)[0].body,{forcar:false});
 assert.equal(e.atual(),'no_carrinho');assert.deepEqual(e.feitas(),['rascunho','cotado','autorizado','no_carrinho']);
 assert.match(d.querySelector('[data-pme-cartao="frete"]').textContent,/No Melhor EnvioORD-202612001/);
 assert.match(d.querySelector('[data-pme-cartao="frete"]').textContent,/O frete cabe no frete projetado/);
 assert.deepEqual(e.botoes().map(t=>t.replace(/\s/g,' ')),['Comprar etiqueta (R$ 32,50)','Cancelar envio']);
 assert.ok(e.campo('peso').disabled,'no carrinho o formulário não muda mais');
 // Comprar: a janela; nada sai antes de confirmar; "Voltar" fecha sem comprar.
 await e.clicar('Comprar etiqueta');
 let j=e.janela();assert.ok(j);assert.match(j.textContent.replace(/\s/g,' '),/por R\$ 32,50\?/);assert.match(j.textContent,/sandbox/);
 assert.equal(e.calls(`${ROTA}/312500/comprar`).length,0);
 j.querySelector('[data-pme-fechar].secondary').click();await settle();
 assert.equal(e.janela(),null);assert.equal(e.calls(`${ROTA}/312500/comprar`).length,0);
 await e.clicar('Comprar etiqueta');j=e.janela();
 j.querySelector('[data-pme-ir]').click();await settle(30);
 assert.deepEqual(e.calls(`${ROTA}/312500/comprar`).map(c=>c.body),[{valor:'32.50'}]);
 assert.equal(e.janela(),null);assert.equal(e.atual(),'etiqueta_gerada');
 assert.deepEqual(e.botoes(),['Imprimir etiqueta','Buscar rastreio','Cancelar envio']);
 // Imprimir (14/12/2026): a etiqueta guardada no DaVinci abre pelo DaVinci (sai junto com a DANFE simplificada) e o
 // rastreio já vem; no sandbox a Amazon não é avisada (fica escrito, sem botão).
 await e.clicar('Imprimir etiqueta');
 assert.deepEqual(e.meCalls().slice(-1),['POST /312500/imprimir']);
 assert.deepEqual(e.abertas,[`${ROTA}/312500/etiqueta`]);
 const frete=()=>d.querySelector('[data-pme-cartao="frete"]').textContent;
 assert.equal(d.querySelector('[data-pme-pdf]').getAttribute('href'),`${ROTA}/312500/etiqueta`);
 assert.equal(d.querySelector('[data-pme-pdf]').textContent,'Abrir etiqueta');
 assert.match(frete(),/A DANFE simplificada ainda não chegou ao DaVinci: por enquanto sai só a etiqueta\./);
 assert.equal(e.atual(),'postado');assert.equal(e.feitas().length,8);
 assert.match(frete(),/RastreioAA123456789BR/);
 assert.match(d.querySelector('[data-pme-amazon]').textContent,/Amazon não avisada: Envio de teste \(sandbox\): a Amazon não é avisada\./);
 assert.deepEqual(e.botoes(),['Imprimir de novo','Cancelar envio'],'com o rastreio, não cancela mais nem busca de novo; sandbox: sem "Avisar a Amazon"');
 assert.match(d.querySelector('[data-pme-cartao="historico"]').textContent,/formulário salvo/);
 assert.deepEqual([...e.w.__pme.barrados()],[]);
});

test('Melhor Envio in the Envio panel: above the projected freight the administrator authorizes in a window (forcar), and then it goes to the cart; someone else only sees the message; "Voltar ao padrão" restores SEDEX 15×15×15 0,500 R$ 1.000',async()=>{
 const e=await setup({frete:'48.90'}),{d}=e;
 await e.entrar();await e.abrir('312500');
 await e.digitar('altura','30');await e.digitar('valor_declarado','500');
 d.querySelector('[data-pme-padrao]').click();await settle();
 assert.deepEqual(['altura','valor_declarado','peso'].map(k=>e.campo(k).value),['15','1000,00','0,500']);
 await e.clicar('Cotar frete');
 assert.equal(e.calls(`${ROTA}/312500`,'PUT')[0].body.altura,15);
 assert.match(d.querySelector('[data-pme-cartao="frete"]').textContent.replace(/\s/g,' '),/passou do projetado em R\$ 13,90/);
 await e.clicar('Autorizar');
 assert.match(e.erro(),/passou do projetado/);
 let j=e.janela();assert.ok(j,'a janela do administrador');assert.match(j.textContent.replace(/\s/g,' '),/Frete cotado R\$ 48,90 · projetado R\$ 35,00/);
 assert.equal(e.calls(`${ROTA}/312500/carrinho`).length,0);
 j.querySelector('[data-pme-ir]').click();await settle(30);
 assert.deepEqual(e.calls(`${ROTA}/312500/autorizar`).map(c=>c.body),[{forcar:false},{forcar:true}]);
 assert.equal(e.calls(`${ROTA}/312500/carrinho`).length,1);assert.equal(e.atual(),'no_carrinho');
 assert.match(d.querySelector('[data-pme-cartao="frete"]').textContent,/o administrador autorizou/);
 // Quem edita mas não é administrador: só a mensagem, sem janela.
 const o=await setup({me:ME_EDITA,frete:'48.90'});await o.entrar();await o.abrir('312500');await o.clicar('Cotar frete');await o.clicar('Autorizar');
 assert.match(o.erro(),/passou do projetado/);assert.equal(o.janela(),null);
 assert.deepEqual(o.calls(`${ROTA}/312500/autorizar`).map(c=>c.body),[{forcar:false}]);
 assert.equal(o.atual(),'cotado');
 // Sem frete projetado na conta: também só o administrador.
 const s=await setup({projetado:null});await s.entrar();await s.abrir('312500');await s.clicar('Cotar frete');await s.clicar('Autorizar');
 assert.match(s.erro(),/não tem frete lançado/);assert.ok(s.janela());
});

test('Melhor Envio in the Envio panel: a refusal of the Melhor Envio (502) shows in red and stays on the step; the cart error leaves "Pôr no carrinho" to try again; Cancelar asks the reason and sends it; the default sender window saves with PUT',async()=>{
 const e=await setup(),{d}=e;
 await e.entrar();await e.abrir('312500');
 e.r.falha.cotar=[502,'melhor_envio_erro','O Melhor Envio recusou (422): CEP de destino inválido.'];
 await e.clicar('Cotar frete');
 assert.match(e.erro(),/CEP de destino inválido/);assert.deepEqual(e.feitas(),['rascunho']);
 assert.deepEqual(e.botoes(),['Salvar','Cotar frete','Cancelar envio']);
 await e.clicar('Cotar frete');assert.equal(e.erro(),'');assert.equal(e.atual(),'cotado');
 e.r.falha.carrinho=[502,'melhor_envio_erro','O Melhor Envio recusou (422): Saldo insuficiente.'];
 await e.clicar('Autorizar');
 assert.equal(e.atual(),'autorizado');assert.match(e.erro(),/Saldo insuficiente/);
 assert.ok(e.botao('Pôr no carrinho'));
 assert.ok(d.querySelector('.pme-etapa.is-erro[data-pme-etapa="no_carrinho"]'),'a etapa que falhou em vermelho');
 await e.clicar('Pôr no carrinho');assert.equal(e.atual(),'no_carrinho');
 // Cancelar: a janela pede o motivo.
 await e.clicar('Cancelar envio');
 const j=e.janela();assert.match(j.textContent,/sai do carrinho do Melhor Envio/);
 j.querySelector('[data-pme-motivo]').value='cliente cancelou';j.querySelector('[data-pme-ir]').click();await settle(30);
 assert.deepEqual(e.calls(`${ROTA}/312500/cancelar`).map(c=>c.body),[{motivo:'cliente cancelou'}]);
 assert.deepEqual(e.botoes(),['Salvar','Cotar frete'],'cancelado: começa outro');
 // O remetente padrão.
 d.querySelector('#pv-painel [data-pme-remetente]').click();await settle(20);
 const r=e.janela();assert.equal(r.querySelector('[data-pme-rem="document"]').value,REM.document);assert.equal(r.querySelectorAll('[data-pme-rem]').length,11);
 r.querySelector('[data-pme-rem="number"]').value='20';r.querySelector('[data-pme-ir]').click();await settle(20);
 assert.equal(e.calls(`${ROTA}/remetente`,'PUT')[0].body.dados.number,'20');assert.equal(e.notice(),'Remetente padrão gravado.');
 // "Guardar como remetente padrão" no formulário vai no PUT.
 await e.abrir('312400');
 const marca=d.querySelector('[data-pme-guardar]');marca.checked=true;marca.dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle();
 await e.clicar('Salvar');
 assert.equal(e.calls(`${ROTA}/312400`,'PUT')[0].body.remetente_padrao,true);assert.equal(e.notice(),'Envio salvo.');
});

test('Melhor Envio in the Envio panel: what the person types after Cotar is never thrown away — Autorizar (and Pôr no carrinho) saves it first; when the change asks for a new freight it stops and says so; with nothing changed, no extra save',async()=>{
 const puts=e=>e.calls(`${ROTA}/312500`,'PUT');
 // Só o número da casa: grava antes e segue; o carrinho recebe o endereço certo e o campo fica como foi digitado.
 const a=await setup();await a.entrar();await a.abrir('312500');await a.clicar('Cotar frete');
 await a.digitar('destinatario.number','999');await a.clicar('Autorizar');
 assert.deepEqual(a.meCalls().slice(-3),['PUT /312500','POST /312500/autorizar','POST /312500/carrinho']);
 assert.equal(puts(a)[1].body.destinatario.number,'999');assert.equal(a.r.envios['312500'].destinatario.number,'999');
 assert.equal(a.campo('destinatario.number').value,'999');assert.equal(a.atual(),'no_carrinho');
 // O CEP muda o frete: fica gravado, não autoriza, e a frase diz o que fazer. Cotado de novo, segue.
 const b=await setup();await b.entrar();await b.abrir('312500');await b.clicar('Cotar frete');
 await b.digitar('destinatario.postal_code','20040020');await b.clicar('Autorizar');
 assert.equal(b.calls(`${ROTA}/312500/autorizar`).length,0);assert.match(b.erro(),/foi gravado, mas muda o frete: cote de novo/);
 assert.equal(b.campo('destinatario.postal_code').value,'20040020');assert.deepEqual(b.botoes().slice(0,2),['Salvar','Cotar frete']);
 await b.clicar('Cotar frete');await b.clicar('Autorizar');assert.equal(b.atual(),'no_carrinho');
 // O DaVinci recusou gravar: nada segue e o que foi digitado continua na tela.
 const c=await setup();await c.entrar();await c.abrir('312500');await c.clicar('Cotar frete');
 await c.digitar('destinatario.number','77');c.r.falhaPut=[422,'caixa_invalida','Confira: peso'];await c.clicar('Autorizar');
 assert.equal(c.calls(`${ROTA}/312500/autorizar`).length,0);assert.match(c.erro(),/Confira: peso/);assert.equal(c.campo('destinatario.number').value,'77');
 // Autorizado com o carrinho que falhou: mexer e "Pôr no carrinho" também grava antes.
 const f=await setup();await f.entrar();await f.abrir('312500');await f.clicar('Cotar frete');
 f.r.falha.carrinho=[502,'melhor_envio_erro','Fora do ar.'];await f.clicar('Autorizar');
 assert.equal(puts(f).length,1,'nada mudou: o Autorizar não grava de novo');
 await f.digitar('destinatario.complement','fundos');await f.clicar('Pôr no carrinho');
 assert.equal(f.r.envios['312500'].destinatario.complement,'fundos');assert.equal(f.atual(),'no_carrinho');
});

test('Melhor Envio in the Envio panel: a pedido Cancelado or in Aguardando cancelamento shows no Comprar, no Imprimir and no link to the label (neither the DaVinci one nor the Melhor Envio one); Cancelar stays',async()=>{
 const e=await setup();await e.entrar();await e.abrir('312500');
 await e.clicar('Cotar frete');await e.clicar('Autorizar');await e.clicar('Comprar etiqueta');e.janela().querySelector('[data-pme-ir]').click();await settle(30);
 await e.clicar('Imprimir etiqueta');assert.ok(e.d.querySelector('[data-pme-pdf]'));
 e.r.preso='Este pedido está em “Aguardando cancelamento”: não dá para comprar nem imprimir a etiqueta.';
 e.r.falha.imprimir=[409,'pedido_aguardando_cancelamento',e.r.preso];
 await e.clicar('Imprimir de novo');await settle(30);
 assert.match(e.erro(),/Aguardando cancelamento/);
 assert.equal(e.d.querySelector('[data-pme-pdf]'),null);assert.deepEqual(e.botoes(),['Cancelar envio']);
 assert.match(e.d.querySelector('[data-pme-cartao="frete"]').textContent,/Etiquetanão pode ser impressa/);
});

test('Melhor Envio in the Envio panel: the Comprar window warns, in red, when the pedido already has a tracking code in the Logística or a label kept in the DaVinci (bought somewhere else); without them, no warning; the refusal of the DaVinci stays in the window',async()=>{
 const ateComprar=async o=>{const e=await setup(o);await e.entrar();await e.abrir('312500');await e.clicar('Cotar frete');await e.clicar('Autorizar');await e.clicar('Comprar etiqueta');return e;};
 const aviso=e=>e.janela().querySelector('[data-pme-dobro]')?.textContent||'';
 assert.equal(aviso(await ateComprar({})),'');
 const a=await ateComprar({rastreioLogistica:'AE123456789BR'});
 assert.match(aviso(a),/a Logística já tem o rastreio AE123456789BR.*SEGUNDA etiqueta/);
 assert.ok(a.janela().querySelector('[data-pme-dobro]').classList.contains('is-erro'));
 assert.equal(a.calls(`${ROTA}/312500/comprar`).length,0);
 assert.match(aviso(await ateComprar({etiquetaDeAntes:true})),/já existe uma etiqueta guardada no DaVinci/);
 assert.match(aviso(await ateComprar({envioModo:['dba','DBA']})),/não é de envio próprio \(DBA\)/);
 // Quem leu o aviso e clica: o DaVinci recebe que é mesmo assim.
 a.janela().querySelector('[data-pme-ir]').click();await settle(30);
 assert.deepEqual(a.calls(`${ROTA}/312500/comprar`)[0].body,{valor:'32.50',mesmo_assim:true});
 // Comprada no Bling com a ficha já aberta aqui: o DaVinci recusa e diz; só o clique seguinte vai "mesmo assim".
 const b=await ateComprar({});assert.equal(aviso(b),'');
 b.r.falha.comprar=[409,'ja_tem_etiqueta','A Logística já tem o rastreio AE1BR para este pedido. Nada foi comprado.'];
 b.janela().querySelector('[data-pme-ir]').click();await settle(30);
 assert.match(b.janela().querySelector('.p2-dialog-error').textContent,/já tem o rastreio AE1BR/);
 delete b.r.falha.comprar;b.janela().querySelector('[data-pme-ir]').click();await settle(30);
 assert.deepEqual(b.calls(`${ROTA}/312500/comprar`).map(c=>c.body.mesmo_assim),[undefined,true]);
 // A compra que não deu para confirmar: a frase fica na janela, que continua aberta, e na ficha do pedido.
 const e=await ateComprar({});
 e.r.falha.comprar=[502,'compra_incerta','O Melhor Envio não respondeu a tempo. Não deu para saber se a compra entrou.'];
 e.janela().querySelector('[data-pme-ir]').click();await settle(30);
 assert.match(e.janela().querySelector('.p2-dialog-error').textContent,/Não deu para saber se a compra entrou/);
 assert.match(e.erro(),/Não deu para saber se a compra entrou/);
 assert.equal(e.atual(),'no_carrinho');
 // Cancelar depois disso não diz que "nada foi pago": o DaVinci pergunta antes ao Melhor Envio.
 e.janela().querySelector('[data-pme-fechar]').click();await settle();
 await e.clicar('Cancelar envio');
 assert.match(e.janela().textContent,/só cancela se não foi/);assert.doesNotMatch(e.janela().textContent,/nada foi pago/);
 // O aviso igual à falha (nada para o RS) sai uma vez só.
 const RS='Nada vai pelos Correios para o Rio Grande do Sul (regra da empresa): não dá para fazer.';
 const s=await setup({avisos:[RS]});await s.entrar();await s.abrir('312500');
 const vezes=()=>[...s.d.querySelectorAll('.pme-aviso')].filter(x=>x.textContent===RS).length;
 assert.equal(vezes(),1);
 s.r.falha.cotar=[422,'correios_rs',RS];await s.clicar('Cotar frete');
 assert.equal(s.erro(),RS);assert.equal(vezes(),1);
});

test('Melhor Envio in the Envio panel after the label (owner, 14/12/2026: "1, 3 e igual sempre, fazemos no bling 104, pegamos a danfe simplficada e anexamos junto, com a etiqueta melhor envio"): the label kept in the DaVinci opens with the DANFE simplificada; the Amazon is told by itself (Correios, SEDEX and the code) and, when it was not, the reason shows in red with "Avisar a Amazon"; without the label kept, the Melhor Envio link and a warning; without the code yet, "Buscar rastreio"',async()=>{
 const ate=async e=>{await e.entrar();await e.abrir('312500');await e.clicar('Cotar frete');await e.clicar('Autorizar');await e.clicar('Comprar etiqueta');e.janela().querySelector('[data-pme-ir]').click();await settle(30);};
 // Produção, com a DANFE já no DaVinci e a Amazon avisada.
 const a=await setup({ambiente:'producao',danfe:true,amazon:'avisada'});await ate(a);
 await a.clicar('Imprimir etiqueta');
 assert.deepEqual(a.abertas,[`${ROTA}/312500/etiqueta`]);
 const fa=a.d.querySelector('[data-pme-cartao="frete"]').textContent;
 assert.equal(a.d.querySelector('[data-pme-pdf]').textContent,'Abrir etiqueta + DANFE');
 assert.match(fa,/Sai junto com a DANFE simplificada\./);assert.doesNotMatch(fa,/Bling/);
 assert.match(fa,/Amazonavisada em 13\/12\/2026,? 23:13/);
 assert.match(fa,/Amazon avisada: Correios, SEDEX, AA123456789BR\./);
 assert.equal(a.d.querySelector('[data-pme-amazon]'),null);
 // Já com o rastreio ainda dá para desistir (o Melhor Envio recusa se foi postada); a janela lembra da Amazon.
 assert.deepEqual(a.botoes(),['Imprimir de novo','Cancelar envio']);
 await a.clicar('Cancelar envio');
 assert.match(a.janela().textContent,/já foi comprada.*antes da postagem/);
 assert.match(a.janela().textContent,/A Amazon já foi avisada com este rastreio.*Seller Central/);
 a.janela().querySelector('[data-pme-fechar]').click();await settle();
 // Produção, a Amazon recusou: a frase em vermelho e o botão; de novo, avisada.
 const b=await setup({ambiente:'producao',amazon:'A Amazon recusou o aviso (400): Rastreio ruim'});await ate(b);
 await b.clicar('Imprimir etiqueta');
 assert.match(b.d.querySelector('[data-pme-amazon]').textContent,/Amazon não avisada: A Amazon recusou o aviso \(400\): Rastreio ruim/);
 assert.deepEqual(b.botoes(),['Imprimir de novo','Avisar a Amazon','Cancelar envio']);
 assert.match(b.botao('Avisar a Amazon').title,/Correios, SEDEX e o rastreio/);
 b.r.amazon='avisada';
 await b.clicar('Avisar a Amazon');
 assert.deepEqual(b.meCalls().slice(-1),['POST /312500/avisar-amazon']);
 assert.equal(b.d.querySelector('[data-pme-amazon]'),null);
 assert.deepEqual(b.botoes(),['Imprimir de novo','Cancelar envio']);
 // A etiqueta não ficou guardada e o rastreio ainda não veio: o link do Melhor Envio, o aviso e o "Buscar rastreio".
 const c=await setup({guardar:false,rastreioNoImprimir:false});await ate(c);
 await c.clicar('Imprimir etiqueta');
 assert.deepEqual(c.abertas,['https://sandbox.melhorenvio.com.br/imprimir/abc.pdf']);
 assert.equal(c.d.querySelector('[data-pme-pdf]').textContent,'Abrir o PDF');
 assert.match(c.d.querySelector('[data-pme-cartao="frete"]').textContent,/A etiqueta não ficou guardada no DaVinci: abra pelo Melhor Envio e imprima a DANFE simplificada à parte\./);
 assert.equal(c.atual(),'impressa');assert.deepEqual(c.botoes(),['Imprimir de novo','Buscar rastreio','Cancelar envio']);
 await c.clicar('Buscar rastreio');
 assert.equal(c.atual(),'postado');assert.match(c.d.querySelector('[data-pme-cartao="frete"]').textContent,/RastreioAA123456789BR/);
 assert.deepEqual(c.botoes(),['Imprimir de novo','Cancelar envio']);
 await c.clicar('Cancelar envio');assert.doesNotMatch(c.janela().textContent,/Seller Central/);
 // Cancelada: o link do PDF que não vale mais some da ficha.
 assert.ok(c.d.querySelector('[data-pme-pdf]'));
 c.janela().querySelector('[data-pme-ir]').click();await settle(30);
 assert.deepEqual(c.botoes(),['Salvar','Cotar frete']);assert.equal(c.d.querySelector('[data-pme-pdf]'),null);
 for(const e of [a,b,c])assert.deepEqual([...e.w.__pme.barrados()],[]);
});

// 14/12/2026 (Eduardo): "quando eu clicar em imprimir e sair a etiqueta, ja colocar em digitação ... para o pessoal
// imprimir a etiqueta, e coloque valor do melhor envio tbm" (o saldo da conta).
const ateImprimir=async(opts,depois)=>{const e=await setup(opts);await e.entrar();await e.abrir('312500');await e.clicar('Cotar frete');await e.clicar('Autorizar');await e.clicar('Comprar etiqueta');e.janela().querySelector('[data-pme-ir]').click();await settle(30);if(depois)depois(e);await e.clicar('Imprimir etiqueta');return e;};
const situacaoNaLista=e=>e.linha('312500').querySelector('[data-pv-situacoes]').textContent;

test('Melhor Envio in the Envio panel: printing sends the pedido to Em digitação — the panel and the list say it without a reload, and the message tells the staff can print; when the DaVinci did not change it, the reason appears and the situation stays; a pedido already there says nothing',async()=>{
 const a=await ateImprimir({ambiente:'producao',pessoal:{mudou:true,aviso:null}});
 assert.equal(situacaoNaLista(a),'Em digitação');
 assert.match(a.notice(),/^Pedido Amazon 701-0952121-6741844 passou para Em digitação: a etiqueta já aparece para o pessoal imprimir/);
 assert.match(a.painel().textContent,/Em digitação/);
 assert.deepEqual(a.abertas,[`${ROTA}/312500/etiqueta`]);
 // Só o Imprimir muda: nada de outro pedido de mudança de situação saindo da tela.
 assert.equal(a.calls('/api/pedidos-venda/312500/situacao','POST').length,0);
 // Sem a DANFE simplificada: a frase, e o pedido continua como estava.
 const b=await ateImprimir({ambiente:'producao',pessoal:{mudou:false,aviso:'A DANFE simplificada ainda não chegou ao DaVinci: o pedido continua em Em aberto.'}});
 assert.match(b.notice(),/A DANFE simplificada ainda não chegou/);assert.notEqual(situacaoNaLista(b),'Em digitação');
 assert.deepEqual(b.abertas,[`${ROTA}/312500/etiqueta`],'a etiqueta abre do mesmo jeito');
 // O envio de teste não mexe no pedido.
 const c=await ateImprimir({pessoal:null});
 assert.notEqual(situacaoNaLista(c),'Em digitação');assert.doesNotMatch(c.notice(),/pessoal/);
 for(const e of [a,b,c])assert.deepEqual([...e.w.__pme.barrados()],[]);
});

test('Melhor Envio in the Envio panel: the balance of the Melhor Envio account shows next to the buttons and in the Comprar window, is read again after buying, turns red when it does not pay the label, and its failure stops nothing; who cannot buy neither sees nor asks for it',async()=>{
 const e=await setup({ambiente:'producao'}),lidas=()=>e.calls(`${ROTA}/saldo`).length;
 e.f.hold(`${ROTA}/saldo`);await e.entrar();await e.abrir('312500');
 assert.equal(e.saldo(),'Saldo no Melhor Envio: lendo…');assert.ok(e.campo('peso'),'o painel não espera pelo saldo');
 const peso=e.campo('peso');peso.focus();e.f.release(`${ROTA}/saldo`);await settle(30);
 assert.equal(e.saldo(),'Saldo no Melhor Envio: R$ 408,78');assert.equal(e.campo('peso'),peso,'o saldo entra sem redesenhar o painel');
 await e.clicar('Cotar frete');await e.clicar('Autorizar');
 assert.equal(lidas(),1);assert.equal(e.saldo(),'Saldo no Melhor Envio: R$ 408,78');
 await e.clicar('Comprar etiqueta');
 assert.equal(e.janela().querySelector('[data-pme-saldo-compra]').textContent.replace(/ /g,' '),'Saldo agora: R$ 408,78. Depois da compra: R$ 376,28.');
 e.r.saldo='376.28';e.janela().querySelector('[data-pme-ir]').click();await settle(30);
 assert.equal(lidas(),2);assert.equal(e.saldo(),'Saldo no Melhor Envio: R$ 376,28');
 // Saldo menor que a etiqueta: em vermelho, com quanto falta.
 const p=await setup({ambiente:'producao',saldo:'10.00'});await p.entrar();await p.abrir('312500');await p.clicar('Cotar frete');await p.clicar('Autorizar');
 assert.equal(p.saldo(),'Saldo no Melhor Envio: R$ 10,00 faltam R$ 22,50 para esta etiqueta');assert.ok(p.d.querySelector('.pme-falta'));
 await p.clicar('Comprar etiqueta');assert.match(p.janela().querySelector('[data-pme-sem-saldo]').textContent.replace(/ /g,' '),/O saldo é R\$ 10,00: faltam R\$ 22,50/);
 // O Melhor Envio não disse o saldo: a linha avisa e a compra segue possível.
 const f=await setup({ambiente:'producao',saldo:null});await f.entrar();await f.abrir('312500');
 assert.match(f.saldo(),/não foi possível ler agora\. Tentar de novo$/);assert.equal(f.erro(),'');
 f.r.saldo='50.00';f.d.querySelector('[data-pme-saldo-reler]').click();await settle(30);assert.equal(f.saldo(),'Saldo no Melhor Envio: R$ 50,00');
 f.r.saldo=null;f.d.querySelector('[data-pme-reler]')?.click();await f.abrir('312400');await f.abrir('312500');assert.match(f.saldo(),/não foi possível ler agora/);
 await f.clicar('Cotar frete');await f.clicar('Autorizar');await f.clicar('Comprar etiqueta');
 assert.equal(f.janela().querySelector('[data-pme-saldo-compra],[data-pme-sem-saldo]'),null);assert.ok(!f.janela().querySelector('[data-pme-ir]').disabled);
 // Quem edita mas não compra.
 const o=await setup({me:ME_EDITA});await o.entrar();await o.abrir('312500');
 assert.equal(o.saldo(),'');assert.equal(o.calls(`${ROTA}/saldo`).length,0);
 for(const x of [e,p,f,o])assert.deepEqual([...x.w.__pme.barrados()],[]);
});

// ─── M-1035 (17/12/2026): Suspender entrega no painel "Envio do pedido" ────────────────────────────────────────────────
const CASO_KIA={plataforma:'Amazon',conta:'kia',status:'Shipped',status_linhas:[],status_lido_em:null,rastreio:'AE310579636BR',localizacao:null,correios:true,localizacao_em:null,rastreio_lido_em:null,
 servico_envio:'SEDEX',postagem:null,previsao_transportadora:null,entregar_ate:null,entregue_em:null,problema:null,volta:null,situacao:'Em andamento',divergencia:null,
 regra:{casou:true,resumo:[],monitorar:false,resolvido:false},chamado:null,suspensao:{status:null,em:null,por:null,motivo:null,pode:true}};
const saidaDe=(e,url,method='GET')=>e.w.fetch(url,{method,headers:{'Content-Type':'application/json'},body:method==='GET'?undefined:'{}'}).then(()=>'saiu',()=>'barrada');
const suspensaoDe=e=>{const l=e.d.querySelector('#pv-painel [data-pv-suspensao]');return l?{grupo:l.closest('.pv-grupo').querySelector('.pv-grupo-titulo').textContent,valor:l.querySelector('.pv-valor').textContent.replace(/\u00a0/g,' '),
 botao:l.querySelector('[data-pv-suspender]')?.textContent||null,rodape:l.querySelector('.pv-status-rodape')?.textContent||null}:null;};

test('M-1035: the Envio panel has the line Suspensão in the group Envio, after Previsão de entrega, with "Suspender entrega" (red outline) for who can; the window asks first, with Voltar; the answer shows in the line and in the notice; a refusal stays in the window',async()=>{
 const e=await setup(),{d}=e;e.f.casos['312500']=plain(CASO_KIA);
 await e.entrar();await e.abrir('312500');
 assert.deepEqual(suspensaoDe(e),{grupo:'Envio',valor:'—Suspender entrega',botao:'Suspender entrega',rodape:'Pede ao Melhor Envio para o pacote voltar quando chegar à agência. Só Amazon Envio próprio, Correios, antes da entrega.'});
 const rotulos=[...d.querySelector('#pv-painel [data-pv-suspensao]').closest('.pv-grupo').querySelectorAll('.pv-rotulo')].map(x=>x.textContent);
 assert.equal(rotulos.at(-1),'Suspensão');assert.equal(rotulos.at(-2),'Previsão de entrega');
 const b=d.querySelector('[data-pv-suspender]');
 assert.equal(e.w.getComputedStyle(b).color,'rgb(185, 28, 28)');
 // A janela: o título com o nº da plataforma, o rastreio, o motivo, Voltar e o botão vermelho. Voltar não pede nada.
 b.click();await settle(20);
 let j=e.janela();assert.equal(j.id,'pv-suspender');
 assert.equal(j.querySelector('h2').textContent,'Suspender a entrega do pedido 701-0952121-6741844?');
 assert.match(j.textContent,/Rastreio AE310579636BR \(Correios\)\. O Melhor Envio pede aos Correios para o pacote voltar quando chegar à agência de destino\./);
 assert.match(j.textContent,/Motivo enviado: "Meu cliente desistiu da compra"\. No Melhor Envio não tem volta e o frete não é devolvido\./);
 assert.deepEqual([...j.querySelectorAll('.form-footer button')].map(x=>[x.textContent,x.className]),[['Voltar','secondary'],['Suspender entrega','danger']]);
 await e.naJanela('.form-footer [data-pme-fechar]');assert.equal(e.janela(),null);
 assert.equal(e.calls('/api/pedidos-venda/312500/suspender-entrega').length,0);
 // Recusa: a frase fica na janela, que continua aberta.
 d.querySelector('[data-pv-suspender]').click();await settle(20);
 e.r.falhaSuspender=[422,'logistica_ja_entregue'];
 await e.naJanela('[data-pme-ir]');j=e.janela();
 assert.ok(j);assert.equal(j.querySelector('.p2-dialog-error').textContent,'O pacote já foi entregue: não dá para suspender.');assert.equal(j.querySelector('.p2-dialog-error').hidden,false);
 // Deu certo: fecha, relê o painel e a linha mostra quem pediu e quando; o aviso curto da Logística.
 const lidas=e.calls('/api/pedidos-venda/312500/logistica').length;
 await e.naJanela('[data-pme-ir]');
 assert.equal(e.janela(),null);
 assert.deepEqual(e.calls('/api/pedidos-venda/312500/suspender-entrega').map(c=>[c.method,c.credentials]),[['POST','same-origin'],['POST','same-origin']]);
 assert.equal(e.calls('/api/pedidos-venda/312500/logistica').length,lidas+1,'relê o painel');
 assert.deepEqual(suspensaoDe(e),{grupo:'Envio',valor:'solicitada em 17/12/2026 10:00 · adm',botao:null,rodape:null});
 assert.equal(e.w.getComputedStyle(d.querySelector('.pv-suspensao')).color,'rgb(21, 128, 61)');
 assert.match(e.notice(),/Suspensão pedida ao Melhor Envio/);
 assert.doesNotMatch(e.painel().querySelector('[data-pv-suspensao]').textContent,/Bling/);
 assert.deepEqual([...e.w.__pme.barrados()],[]);
});

test('M-1035: pendente, falhou (with "Tentar de novo") and no "pode" show as the Logística did; the Status panel and the panel of the consulta have no Suspensão; the route is only for who has the Logística "editar"',async()=>{
 const e=await setup(),{d}=e;
 e.f.casos['312500']={...plain(CASO_KIA),suspensao:{status:'pendente',em:'17/12/2026 09:05',por:null,motivo:null,pode:false}};
 await e.entrar();await e.abrir('312500');
 assert.deepEqual(suspensaoDe(e),{grupo:'Envio',valor:'na fila do robô desde 17/12 09:05',botao:null,rodape:null});
 e.f.casos['312500']={...plain(CASO_KIA),suspensao:{status:'falhou',em:'17/12/2026 09:05',por:null,motivo:'o Melhor Envio recusou a suspensão: Envio já entregue.',pode:true}};
 e.r.suspensaoVira={status:'pendente',em:'17/12/2026 10:01',por:null,motivo:null};
 d.querySelector('[data-pv-painel-fechar]').click();await settle();await e.abrir('312500');
 const s=suspensaoDe(e);assert.equal(s.valor,'falhou: o Melhor Envio recusou a suspensão: Envio já entregue.Tentar de novo');assert.equal(s.botao,'Tentar de novo');
 assert.equal(e.w.getComputedStyle(d.querySelector('.pv-suspensao')).color,'rgb(190, 18, 60)');
 // Tentar de novo sem o acesso ao Melhor Envio: vai ao robô.
 e.f.casos['312500'].suspensao=null;
 d.querySelector('[data-pv-suspender]').click();await settle(20);await e.naJanela('[data-pme-ir]');
 assert.match(e.notice(),/Suspensão enviada ao robô/);
 // Sem "pode" (já entregue, outro canal, sem a Logística "editar"): só o "—".
 e.f.casos['312500']={...plain(CASO_KIA),suspensao:{status:null,em:null,por:null,motivo:null,pode:false}};
 d.querySelector('[data-pv-painel-fechar]').click();await settle();await e.abrir('312500');
 assert.deepEqual(suspensaoDe(e),{grupo:'Envio',valor:'—',botao:null,rodape:null});
 // O servidor antigo (sem o bloco): nada de linha.
 delete e.f.casos['312500'].suspensao;d.querySelector('[data-pv-painel-fechar]').click();await settle();await e.abrir('312500');
 assert.equal(suspensaoDe(e),null);
 // O painel Status (o clique na coluna Status) não tem a linha.
 e.f.casos['312500']=plain(CASO_KIA);d.querySelector('[data-pv-painel-fechar]').click();await settle();
 e.w.__pme.abrirPainel('status','amazon|loja-kia|701-0952121-6741844');await settle(30);
 assert.equal(e.painel().dataset.tipo,'status');assert.equal(suspensaoDe(e),null);
 // A consulta não lê o Status (nem a linha); a rota nova só sai com a Logística "editar" (nivel.js).
 const v=await setup({me:ME_EDITA});v.f.casos['312500']=plain(CASO_KIA);await v.entrar();await v.abrir('312500');
 assert.equal(suspensaoDe(v),null);assert.equal(v.calls('/api/pedidos-venda/312500/logistica').length,0);
 assert.equal(await saidaDe(v,'/api/pedidos-venda/312500/suspender-entrega','POST'),'barrada');
 const LOG_VE={...ME_EDITA,id:'u-lv',permissions:{...ME_EDITA.permissions,logistica:{view:true}}};
 const LOG_EDITA={...ME_EDITA,id:'u-le',permissions:{...ME_EDITA.permissions,logistica:{view:true,edit:true}}};
 const lv=await setup({me:LOG_VE});await lv.entrar();assert.equal(await saidaDe(lv,'/api/pedidos-venda/312500/suspender-entrega','POST'),'barrada');
 const le=await setup({me:LOG_EDITA});await le.entrar();
 assert.equal(await saidaDe(le,'/api/pedidos-venda/312500/suspender-entrega','POST'),'saiu');
 assert.equal(await saidaDe(le,'/api/pedidos-venda/312500/suspender-entrega','GET'),'barrada');
 assert.equal(await saidaDe(le,'/api/pedidos-venda/3125x/suspender-entrega','POST'),'barrada');
});

test('M-1053: the windows say the pedido by the platform number with the symbol (HTML) or the name (text), never the number of today beside it; without the platform number, the number the sale has; the balcão only its number, with no symbol',async()=>{
 const e=await setup();
 const de=(numero,venda,pedido)=>{const {texto,html}=e.w.__pme.pedido(numero,venda,pedido);return {texto,html};};
 let r=de('312500',{channel:'amazon',number:'701-0952121-6741844',plataforma:'Amazon'});
 assert.equal(r.texto,'Amazon 701-0952121-6741844');assert.match(r.html,/class="store-mark/);assert.match(r.html,/<span class="pv-mono">701-0952121-6741844<\/span>$/);
 r=de('313900',{channel:'shopee',number:'2612162AWPSD54',plataforma:'Shopee'});
 assert.equal(r.texto,'Shopee 2612162AWPSD54');assert.match(r.html,/store-mark/);
 // O nº que o DaVinci devolve (o do pedido) vale mais que o da lista.
 r=de('312500',{channel:'amazon',number:'',plataforma:'Amazon'},{pedido_marketplace:'702-1550178-4351412'});
 assert.equal(r.texto,'Amazon 702-1550178-4351412');
 // Sem o nº da plataforma (ou igual ao de hoje): o número que a venda tem, sem palavra nem símbolo.
 r=de('312600',{channel:'amazon',number:'',plataforma:'Amazon'},{pedido_marketplace:null});
 assert.deepEqual(r,{texto:'312600',html:'312600'});
 r=de('312600',{channel:'amazon',number:'312600',plataforma:'Amazon'});
 assert.deepEqual(r,{texto:'312600',html:'312600'});
 // Balcão: o número da venda é o de hoje: só ele.
 r=de('313800',{channel:'presencial',number:'313800',plataforma:'Balcão'},{pedido_marketplace:'313800'});
 assert.deepEqual(r,{texto:'313800',html:'313800'});
 r=de('313800',{channel:'presencial',number:'X-1',plataforma:'Balcão'},{pedido_marketplace:'X-1'});
 assert.deepEqual(r,{texto:'313800',html:'313800'});
 // O que a tela guarda e pede continua pelo nº de hoje.
 assert.equal(e.w.__pme.pedido('312500',{channel:'amazon',number:'701-0952121-6741844'}).url,`${ROTA}/312500/cotar`);
});

// ─── M-1098 (18/12/2026): Abrir chamado no Melhor Envio no painel "Envio do pedido" ─────────────────────────────────────
// O caso com o bloco novo do DaVinci (M-1097: `chamado_me`); o CASO_KIA de cima fica como o servidor de antes (sem ele).
const CASO_PCM={...CASO_KIA,localizacao:'Objeto entregue ao destinatário',entregue_em:'16/12/2026 12:00',suspensao:{status:null,em:null,por:null,motivo:null,pode:false},chamado:null,chamado_me:{pode:true,motivo:null}};
const PCM_ROTA='/api/pedidos-venda/312500/chamado-melhor-envio';
const PCM_RODAPE_TEXTO='Abre o atendimento no Melhor Envio e o chamado na aba Chamados. Só Amazon Envio próprio, Correios.';
const PCM_TEXTO='Bom dia, o cliente entrou em contato e informa que não recebeu o produto. Pedimos a acareação da entrega junto aos Correios.';
const pcmTexto=el=>(el?.textContent||'').replace(/\u00a0/g,' ');
// Os dois lugares do botão no painel: a linha Chamado do grupo Envio e o grupo Chamado.
const pcmLugares=e=>{
 const l=e.d.querySelector('#pv-painel [data-pv-chamado-me]'),g=e.d.querySelector('#pv-painel [data-pcm-grupo]');
 return {linha:l?{grupo:pcmTexto(l.closest('.pv-grupo').querySelector('.pv-grupo-titulo')),rotulo:pcmTexto(l.querySelector('.pv-rotulo')),valor:pcmTexto(l.querySelector('.pv-valor'))}:null,
  grupo:g?{titulo:pcmTexto(g.querySelector('.pv-grupo-titulo')),rotulo:pcmTexto(g.querySelector('.pv-rotulo')),valor:pcmTexto(g.querySelector('.pv-valor')),rodape:pcmTexto(g.querySelector('.pv-status-rodape'))}:null,
  botoes:[...e.d.querySelectorAll('#pv-painel [data-pcm-abrir]')].map(b=>b.textContent)};
};
// O grupo Chamado que já tem chamado (o de sempre): rótulo → valor.
const pcmGrupoChamado=e=>{const s=[...e.d.querySelectorAll('#pv-painel .pv-grupo')].find(x=>pcmTexto(x.querySelector('.pv-grupo-titulo'))==='Chamado');
 return s?Object.fromEntries([...s.querySelectorAll('.pv-campo')].map(c=>[pcmTexto(c.querySelector('.pv-rotulo')),pcmTexto(c.querySelector('.pv-valor'))])):null;};
const pcmJanela=e=>e.d.getElementById('pcm-janela');
const pcmNa=(e,sel)=>pcmJanela(e)?.querySelector(sel)||null;
const pcmErro=e=>{const x=pcmNa(e,'.p2-dialog-error');return x&&!x.hidden?x.textContent:'';};
const pcmFaltaTexto=e=>{const x=pcmNa(e,'[data-pcm-falta]');return x&&!x.hidden?x.textContent:'';};
const pcmBotoes=e=>[...pcmJanela(e).querySelectorAll('.form-footer button')].filter(b=>!b.hidden).map(b=>`${b.textContent}${b.disabled?' (desligado)':''}`);
const pcmMotivo=async(e,slug)=>{const s=pcmNa(e,'[data-pcm-motivo]');assert.ok(s,'o seletor do motivo');s.value=slug;s.dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle(30);};
const pcmDigitar=async(e,sel,valor)=>{const el=pcmNa(e,sel);assert.ok(el,sel);el.focus();el.value=valor;el.dispatchEvent(new e.w.Event('input',{bubbles:true}));await settle();return el;};
const pcmAnexar=async(e,arquivos)=>{const input=pcmNa(e,'[data-pcm-arquivos]');assert.ok(input,'o Anexar arquivo');Object.defineProperty(input,'files',{value:arquivos,configurable:true});input.dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle();};
// O Esc com o foco fora da janela, como no Chrome: o × de um anexo redesenha a janela e, enviando, os botões desligam; nos
// dois casos o foco cai no body. O Chrome manda o keydown ao body (sobe ao document: pedidos2.js → pvPainelEsc) e depois o
// pedido de fechar ao <dialog> aberto ("cancel"; sem preventDefault, "close"). O jsdom não tem o showModal nem deixa o
// campo desligado sem foco: o teste tira o foco e faz os dois passos.
const pcmEscFora=async e=>{
 e.d.activeElement?.blur?.();assert.equal(e.d.activeElement,e.d.body,'o foco no body');
 const ev=new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true});e.d.body.dispatchEvent(ev);
 const j=pcmJanela(e);
 if(!ev.defaultPrevented&&j){const c=new e.w.Event('cancel',{cancelable:true});j.dispatchEvent(c);if(!c.defaultPrevented)j.dispatchEvent(new e.w.Event('close'));}
 await settle();
};
const pcmAbrirPainel=async(opts={},caso=CASO_PCM)=>{const e=await setup(opts);e.f.casos['312500']=plain(caso);await e.entrar();await e.abrir('312500');return e;};

test('M-1098: the Envio panel has "Abrir chamado no Melhor Envio" in two places only with the pode of the DaVinci — the line Chamado of the group Envio (after Suspensão, outside it) and the group Chamado with "Protocolo —" and the footer; never in the Status panel nor in the consulta; with a chamado, no button and the Origem "Melhor Envio" in both panels',async()=>{
 const e=await pcmAbrirPainel(),{d}=e;
 assert.deepEqual(pcmLugares(e),{linha:{grupo:'Envio',rotulo:'Chamado',valor:'—Abrir chamado no Melhor Envio'},grupo:{titulo:'Chamado',rotulo:'Protocolo',valor:'—Abrir chamado no Melhor Envio',rodape:PCM_RODAPE_TEXTO},botoes:['Abrir chamado no Melhor Envio','Abrir chamado no Melhor Envio']});
 // A linha logo depois da Suspensão, em bloco próprio (fora do da Suspensão).
 const rotulos=[...d.querySelector('#pv-painel [data-pv-chamado-me]').closest('.pv-grupo').querySelectorAll('.pv-rotulo')].map(x=>x.textContent);
 assert.equal(rotulos[rotulos.indexOf('Suspensão')+1],'Chamado');
 assert.equal(d.querySelector('#pv-painel [data-pv-suspensao] [data-pcm-abrir]'),null);
 // O grupo Chamado é o último do painel, depois da Situação.
 const grupos=[...d.querySelectorAll('#pv-painel .pv-grupo-titulo')].map(h=>h.textContent);
 assert.equal(grupos[grupos.indexOf('Situação')+1],'Chamado');
 // O botão do painel (pv-botao), sem o vermelho do Suspender, embaixo do "—".
 for(const b of d.querySelectorAll('#pv-painel [data-pcm-abrir]')){assert.match(b.className,/\bpv-botao\b/);assert.equal(e.w.getComputedStyle(b).color,'rgb(15, 23, 41)');assert.equal(e.w.getComputedStyle(b).display,'flex');}
 assert.doesNotMatch(pcmTexto(e.painel()),/Bling/);
 // Sem o "pode" (sem o rastreio dos Correios, outro canal, sem a Logística "editar"): nada; o grupo Chamado não aparece.
 const sem=async caso=>{e.f.casos['312500']=plain(caso);d.querySelector('[data-pv-painel-fechar]').click();await settle();await e.abrir('312500');return pcmLugares(e);};
 assert.deepEqual(await sem({...CASO_PCM,chamado_me:{pode:false,motivo:'O pedido ainda não tem o rastreio dos Correios.'}}),{linha:null,grupo:null,botoes:[]});
 assert.equal(pcmGrupoChamado(e),null);
 // O servidor de antes (sem o bloco): como hoje.
 const antes=plain(CASO_PCM);delete antes.chamado_me;assert.deepEqual(await sem(antes),{linha:null,grupo:null,botoes:[]});
 // Com chamado (de qualquer origem), sem botão mesmo que o bloco dissesse que pode; a Origem do Melhor Envio com o nome dele.
 assert.deepEqual(await sem({...CASO_PCM,chamado:{protocolo:'2140001',resolvido:false,origem:'melhor_envio'}}),{linha:null,grupo:null,botoes:[]});
 assert.deepEqual(pcmGrupoChamado(e),{Protocolo:'2140001',Estado:'Aberto',Origem:'Melhor Envio'});
 // O painel Status: a mesma Origem e nunca o botão.
 d.querySelector('[data-pv-painel-fechar]').click();await settle();
 e.w.__pme.abrirPainel('status','amazon|loja-kia|701-0952121-6741844');await settle(30);
 assert.equal(e.painel().dataset.tipo,'status');assert.deepEqual(pcmGrupoChamado(e),{Protocolo:'2140001',Estado:'Aberto',Origem:'Melhor Envio'});
 e.f.casos['312500']=plain(CASO_PCM);d.querySelector('[data-pv-painel-fechar]').click();await settle();
 e.w.__pme.abrirPainel('status','amazon|loja-kia|701-0952121-6741844');await settle(30);
 assert.equal(e.painel().dataset.tipo,'status');assert.deepEqual(pcmLugares(e),{linha:null,grupo:null,botoes:[]});
 // Outra origem fica como vem.
 e.f.casos['312500']={...CASO_PCM,chamado:{protocolo:null,resolvido:false,origem:'devolucao'}};d.querySelector('[data-pv-painel-fechar]').click();await settle();await e.abrir('312500');
 assert.equal(pcmGrupoChamado(e).Origem,'devolucao');
 // A consulta (quem tem só o Pedidos dos grupos, mesmo com o Melhor Envio) não lê o Status: nenhum botão, nenhuma rota.
 const v=await pcmAbrirPainel({me:ME_EDITA});
 assert.deepEqual(pcmLugares(v),{linha:null,grupo:null,botoes:[]});assert.equal(v.calls(PCM_ROTA).length,0);
 for(const x of [e,v])assert.deepEqual([...x.w.__pme.barrados()],[]);
 assert.equal(e.calls(PCM_ROTA).length,0,'abrir o painel não chama o Melhor Envio');
});

test('M-1098: the window, from a to g — the gray box of the pedido without the products, "Buscando o envio…", the motivos in the order of the server, the consulta in blue or yellow with label and value without colon, the fields of each motivo with the limits and the ready text, the gray box of what comes next, what is missing in the foot; Esc closes only the window, never the panel',async()=>{
 const e=await pcmAbrirPainel(),{d}=e;
 e.f.hold(PCM_ROTA);
 d.querySelector('#pv-painel [data-pv-chamado-me] [data-pcm-abrir]').click();await settle(20);
 const j=pcmJanela(e);assert.ok(j,'a janela abriu');
 assert.equal(j.querySelector('h2').textContent,'Abrir chamado no Melhor Envio · 701-0952121-6741844');
 // a) a caixa cinza com o pedido (o caso do painel), sem os produtos.
 const caixa=pcmNa(e,'[data-pcm-caixa]');
 assert.deepEqual([...caixa.children].map(pcmTexto),['kia · Amazon Envio próprio · pedido 701-0952121-6741844','Correios AE310579636BR · Objeto entregue ao destinatário','entregue 16/12/2026 12:00']);
 assert.equal(e.w.getComputedStyle(caixa).backgroundColor,'rgb(249, 250, 251)');
 // b) buscando: só o Voltar segue.
 assert.equal(pcmTexto(pcmNa(e,'[data-pcm-buscando]')),'Buscando o envio no Melhor Envio…');
 assert.deepEqual(pcmBotoes(e),['Voltar','Abrir chamado no Melhor Envio (desligado)']);
 e.f.release(PCM_ROTA);await settle(30);
 assert.equal(pcmNa(e,'[data-pcm-buscando]'),null);
 assert.deepEqual(e.calls(PCM_ROTA).map(c=>[c.method,c.credentials]),[['GET','same-origin']]);
 assert.doesNotMatch(pcmTexto(j),/Mala de bordo/,'sem os produtos');
 // c) os motivos na ordem do servidor.
 const sel=pcmNa(e,'[data-pcm-motivo]');
 assert.deepEqual([...sel.options].map(o=>[o.textContent,o.disabled]),[['Escolha o motivo',true],...PCM_MOTIVOS.map(m=>[m.nome,false])]);
 assert.match(pcmTexto(sel.closest('label')),/O que houve com o envio\?Os motivos são os do Melhor Envio/);
 assert.equal(pcmFaltaTexto(e),'');assert.deepEqual(pcmBotoes(e),['Voltar','Abrir chamado no Melhor Envio (desligado)']);
 // d) Entrega não reconhecida: consulta o Melhor Envio; liberado = quadro azul.
 e.f.hold(`${PCM_ROTA}/consulta`);
 await pcmMotivo(e,'confrontation');
 assert.equal(pcmTexto(pcmNa(e,'[data-pcm-consultando]')),'Consultando o Melhor Envio…');
 assert.equal(pcmFaltaTexto(e),'Consultando o Melhor Envio…');assert.deepEqual(pcmBotoes(e),['Voltar','Abrir chamado no Melhor Envio (desligado)']);
 e.f.release(`${PCM_ROTA}/consulta`);await settle(30);
 assert.deepEqual(e.calls(`${PCM_ROTA}/consulta`).map(c=>c.search),['?tipo=confrontation']);
 let q=pcmNa(e,'[data-pcm-consulta]');
 assert.equal(q.querySelector('strong').textContent,'Entrega confirmada, mas não recebida');assert.equal(q.querySelector('p').textContent,'Seu envio consta como entregue, mas o destinatário não recebeu?');
 assert.deepEqual([...q.querySelectorAll('.pcm-detalhes > *')].map(x=>`${x.tagName}:${x.textContent}`),['DT:Transportadora','DD:Correios','DT:Prazo restante para solicitar','DD:25 dias']);
 assert.doesNotMatch(pcmTexto(q),/:/,'rótulo e valor sem dois-pontos');
 assert.equal(e.w.getComputedStyle(q).color,'rgb(12, 74, 110)');assert.equal(e.w.getComputedStyle(q).backgroundColor,'rgb(240, 249, 255)');
 // e) os campos da acareação: quem recebeu, a descrição com o texto pronto e os anexos.
 assert.equal(pcmNa(e,'[data-pcm-recebedor]').value,'Não informado');assert.equal(pcmNa(e,'[data-pcm-recebedor]').maxLength,120);
 const desc=pcmNa(e,'[data-pcm-descricao]');assert.equal(desc.value,PCM_TEXTO);assert.equal(desc.maxLength,2048);
 assert.equal(pcmTexto(desc.closest('label').querySelector('span')),'Descrição da ocorrência');
 assert.equal(pcmNa(e,'[data-pcm-conta]').textContent,`${PCM_TEXTO.length}/2048`);
 assert.match(pcmTexto(pcmNa(e,'.pcm-anexar')),/^Anexar arquivoopcional — print da conversa com o cliente, foto… \(jpg, png, gif ou pdf, até 3 MB, no máximo 10\)$/);
 assert.equal(pcmNa(e,'[data-pcm-arquivos]').accept,'image/jpeg,image/png,image/gif,application/pdf');
 // f) o quadro cinza do depois de abrir.
 const depois=pcmNa(e,'[data-pcm-depois]');
 assert.equal(depois.textContent,'O chamado entra na aba Chamados ligado ao pedido 701-0952121-6741844, o painel mostra o protocolo e a IA de Chamado acompanha as respostas do Melhor Envio.');
 assert.equal(e.w.getComputedStyle(depois).backgroundColor,'rgb(249, 250, 251)');
 // g) nada falta: o botão liga.
 assert.equal(pcmFaltaTexto(e),'');assert.deepEqual(pcmBotoes(e),['Voltar','Abrir chamado no Melhor Envio']);
 // O que falta, digitando (o cursor fica no campo: só o pé muda).
 let el=await pcmDigitar(e,'[data-pcm-descricao]','curta');
 assert.equal(pcmFaltaTexto(e),'A descrição precisa ter de 10 a 2048 letras.');assert.equal(pcmNa(e,'[data-pcm-conta]').textContent,'5/2048');
 assert.equal(d.activeElement,el,'o mesmo campo, com o foco');assert.deepEqual(pcmBotoes(e),['Voltar','Abrir chamado no Melhor Envio (desligado)']);
 await pcmDigitar(e,'[data-pcm-descricao]','O cliente diz que não recebeu o pacote.');assert.equal(pcmFaltaTexto(e),'');
 el=await pcmDigitar(e,'[data-pcm-recebedor]','Ana');assert.equal(pcmFaltaTexto(e),'O nome de quem recebeu precisa ter de 6 a 120 letras.');assert.equal(d.activeElement,el);
 await pcmDigitar(e,'[data-pcm-recebedor]','');assert.equal(pcmFaltaTexto(e),'','sem nome também vale');
 await pcmDigitar(e,'[data-pcm-recebedor]','Não informado');
 // Os anexos, com o × de tirar.
 await pcmAnexar(e,[new e.w.File(['png'],'conversa.png',{type:'image/png'}),new e.w.File(['txt'],'nota.txt',{type:'text/plain'})]);
 assert.deepEqual([...j.querySelectorAll('[data-pcm-anexos] li')].map(li=>pcmTexto(li)),['conversa.png×','nota.txt×']);
 assert.equal(pcmFaltaTexto(e),'nota.txt: só jpg, png, gif ou pdf de até 3 MB.');
 j.querySelectorAll('[data-pcm-tirar]')[1].click();await settle();
 assert.deepEqual([...j.querySelectorAll('[data-pcm-anexos] li span')].map(s=>s.textContent),['conversa.png']);assert.equal(pcmFaltaTexto(e),'');
 // Atraso: o Melhor Envio não libera (amarelo) e a frase do atraso; a descrição é opcional; sem quem recebeu nem anexos.
 await pcmMotivo(e,'delayed_shipping');
 q=pcmNa(e,'[data-pcm-consulta]');assert.equal(q.querySelector('strong').textContent,'O envio ainda está no prazo');
 assert.equal(e.w.getComputedStyle(q).color,'rgb(120, 53, 15)');assert.equal(e.w.getComputedStyle(q).backgroundColor,'rgb(255, 251, 235)');
 assert.equal(pcmFaltaTexto(e),'O Melhor Envio só libera o chamado de atraso depois do prazo.');assert.deepEqual(pcmBotoes(e),['Voltar','Abrir chamado no Melhor Envio (desligado)']);
 assert.equal(pcmTexto(pcmNa(e,'[data-pcm-descricao]').closest('label').querySelector('span')),'Descrição (opcional)');
 assert.equal(pcmNa(e,'[data-pcm-recebedor]'),null);assert.equal(pcmNa(e,'[data-pcm-arquivos]'),null);
 // Comprovante: liberado, sem quadro (o Melhor Envio não disse nada), sem campos.
 await pcmMotivo(e,'delivery_receipt');
 assert.equal(pcmNa(e,'[data-pcm-consulta]'),null);assert.equal(pcmNa(e,'[data-pcm-descricao]'),null);
 assert.match(pcmTexto(pcmNa(e,'[data-pcm-corpo]')),/Pede ao Melhor Envio o comprovante de entrega deste envio \(sem texto\)\./);
 assert.ok(pcmNa(e,'[data-pcm-depois]'));assert.deepEqual(pcmBotoes(e),['Voltar','Abrir chamado no Melhor Envio']);
 // Endereço e avaria: só pelo site deles (amarelo, com o link), sem o quadro do depois, sem o que falta e sem consulta.
 const consultas=e.calls(`${PCM_ROTA}/consulta`).length;
 for(const slug of ['address_change','damage']){
  await pcmMotivo(e,slug);
  const site=pcmNa(e,'[data-pcm-site]');
  assert.equal(pcmTexto(site),'Esse motivo tem formulário próprio no Melhor Envio (campo a campo). Abrir pelo site do Melhor Envio — depois ele entra sozinho na aba Chamados.');
  const a=site.querySelector('a');assert.deepEqual([a.textContent,a.href,a.target,a.rel],['Abrir pelo site do Melhor Envio',PCM_SITE,'_blank','noopener']);
  assert.equal(e.w.getComputedStyle(site).color,'rgb(120, 53, 15)');
  assert.equal(pcmNa(e,'[data-pcm-depois]'),null);assert.equal(pcmFaltaTexto(e),'');assert.deepEqual(pcmBotoes(e),['Voltar','Abrir chamado no Melhor Envio (desligado)']);
 }
 assert.equal(e.calls(`${PCM_ROTA}/consulta`).length,consultas);
 // Extravio: só a descrição (obrigatória), sem consulta.
 await pcmMotivo(e,'loss_theft_robbery');await pcmDigitar(e,'[data-pcm-descricao]','');
 assert.equal(pcmFaltaTexto(e),'A descrição precisa ter de 10 a 2048 letras.');assert.equal(e.calls(`${PCM_ROTA}/consulta`).length,consultas);
 assert.doesNotMatch(pcmTexto(j),/Bling/);
 // Esc: fecha a janela; o painel de trás continua aberto.
 const s=pcmNa(e,'[data-pcm-motivo]');s.focus();
 const ev=new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true});s.dispatchEvent(ev);await settle();
 assert.equal(pcmJanela(e),null);assert.ok(ev.defaultPrevented);
 assert.ok(e.painel(),'o painel fica');assert.equal(e.w.__pme.painel()?.tipo,'envio');
 // Voltar também fecha, sem pedir nada; a janela abre de novo pelo grupo Chamado.
 d.querySelector('#pv-painel [data-pcm-grupo] [data-pcm-abrir]').click();await settle(30);
 assert.ok(pcmJanela(e));pcmNa(e,'.form-footer [data-pcm-fechar]').click();await settle();
 assert.equal(pcmJanela(e),null);assert.equal(e.calls(PCM_ROTA,'POST').length,0);
 // O Esc com o foco fora da janela (o × de um anexo a redesenha e o foco cai no body): fecha só a janela; o painel fica.
 d.querySelector('#pv-painel [data-pcm-abrir]').click();await settle(30);
 await pcmMotivo(e,'confrontation');
 await pcmAnexar(e,[new e.w.File(['png'],'conversa.png',{type:'image/png'}),new e.w.File(['png'],'foto.png',{type:'image/png'})]);
 const x=pcmJanela(e).querySelectorAll('[data-pcm-tirar]')[0];x.focus();x.click();await settle();
 assert.deepEqual([...pcmJanela(e).querySelectorAll('[data-pcm-anexos] li span')].map(s=>s.textContent),['foto.png']);
 await pcmEscFora(e);
 assert.equal(pcmJanela(e),null,'a janela fecha');
 assert.ok(e.painel(),'o painel fica');assert.equal(e.w.__pme.painel()?.tipo,'envio');
 assert.deepEqual(pcmLugares(e).botoes,['Abrir chamado no Melhor Envio','Abrir chamado no Melhor Envio']);
 assert.equal(e.calls(PCM_ROTA,'POST').length,0);
 // Sem a janela, o Esc fora dela fecha o painel, como sempre.
 await pcmEscFora(e);assert.equal(e.painel(),null);
 assert.deepEqual([...e.w.__pme.barrados()],[]);
});

test('M-1098: errors stay in the open window, in red — the phrase of the DaVinci (detail.mensagem); without it, 401, 404, 403 and the rest; a refusal of the Melhor Envio when opening leaves only Voltar',async()=>{
 const e=await pcmAbrirPainel(),{d}=e;
 const abrir=async(falha)=>{if(pcmJanela(e))pcmNa(e,'.form-footer [data-pcm-fechar]').click();e.r.pcm.falha.preparar=falha;d.querySelector('#pv-painel [data-pcm-abrir]').click();await settle(30);};
 // A recusa do servidor (o pedido já tem atendimento): a frase dele, em vermelho, e só o Voltar.
 await abrir([409,{code:'chamado_ja_aberto',mensagem:'Este pedido já tem o atendimento 2134149 na aba Chamados.'}]);
 assert.equal(pcmErro(e),'Este pedido já tem o atendimento 2134149 na aba Chamados.');
 const erro=pcmNa(e,'.p2-dialog-error');assert.equal(e.w.getComputedStyle(erro).color,'rgb(185, 28, 28)');
 assert.deepEqual(pcmBotoes(e),['Voltar']);assert.equal(pcmNa(e,'[data-pcm-motivo]'),null);assert.ok(pcmNa(e,'[data-pcm-caixa]'));
 // Sem a frase: as da Pedidos.
 for(const [falha,frase] of [[[401,{code:'not_authenticated'}],'Sua sessão terminou. Entre de novo no DaVinci.'],[[404,{code:'logistica_not_found'}],'A Logística não acompanha este pedido.'],
  [[403,{code:'forbidden'}],'Sem permissão para abrir o chamado.'],[[502,{code:'melhor_envio_500'}],'Não foi possível agora. Tente de novo.'],[[500,'erro'],'Não foi possível agora. Tente de novo.']]){
  await abrir(falha);assert.equal(pcmErro(e),frase,JSON.stringify(falha));assert.deepEqual(pcmBotoes(e),['Voltar']);
 }
 // A consulta que falha: a frase, e o formulário fica.
 await abrir(null);
 e.r.pcm.falha.consulta=[502,{code:'melhor_envio_500',mensagem:'O Melhor Envio não respondeu à consulta (HTTP 500).'}];
 await pcmMotivo(e,'confrontation');
 assert.equal(pcmErro(e),'O Melhor Envio não respondeu à consulta (HTTP 500).');assert.ok(pcmNa(e,'[data-pcm-motivo]'));
 assert.deepEqual(pcmBotoes(e),['Voltar','Abrir chamado no Melhor Envio (desligado)']);
 // Outro motivo limpa o erro; a consulta de novo, certa.
 await pcmMotivo(e,'loss_theft_robbery');assert.equal(pcmErro(e),'');
 await pcmMotivo(e,'confrontation');assert.equal(pcmErro(e),'');assert.deepEqual(pcmBotoes(e),['Voltar','Abrir chamado no Melhor Envio']);
 // O POST recusado: a janela fica aberta, com o erro, e os botões voltam.
 e.r.pcm.falha.abrir=[502,{code:'melhor_envio_422',mensagem:'O Melhor Envio recusou: description: muito curta'}];
 pcmNa(e,'[data-pcm-ir]').click();await settle(30);
 assert.ok(pcmJanela(e));assert.equal(pcmErro(e),'O Melhor Envio recusou: description: muito curta');
 assert.deepEqual(pcmBotoes(e),['Voltar','Abrir chamado no Melhor Envio']);assert.equal(pcmJanela(e).dataset.busy,'');
 assert.ok(pcmNa(e,'[data-pcm-descricao]').value,'o que foi digitado fica');
 e.r.pcm.falha.abrir=[500,{}];pcmNa(e,'[data-pcm-ir]').click();await settle(30);
 assert.equal(pcmErro(e),'Não foi possível agora. Tente de novo.');
 e.r.pcm.falha.abrir=[403,{code:'forbidden',resource:'logistica',action:'edit'}];pcmNa(e,'[data-pcm-ir]').click();await settle(30);
 assert.equal(pcmErro(e),'Sem permissão para abrir o chamado.');
 assert.equal(e.f.casos['312500'].chamado,null,'nada aberto');
 assert.doesNotMatch(pcmTexto(pcmJanela(e)),/Bling/);
 assert.deepEqual([...e.w.__pme.barrados()],[]);
});

test('M-1098: "Abrir chamado no Melhor Envio" sends the multipart POST (tipo, descricao, recebedor and files, no Content-Type by hand), shows "Abrindo…" with everything off and Esc stopped, closes, rereads the panel (the protocol appears and the buttons go away) and says the protocol in the notice',async()=>{
 const e=await pcmAbrirPainel(),{d}=e;
 d.querySelector('#pv-painel [data-pcm-grupo] [data-pcm-abrir]').click();await settle(30);
 await pcmMotivo(e,'confrontation');
 await pcmAnexar(e,[new e.w.File(['png-falso'],'conversa.png',{type:'image/png'})]);
 const lidas=e.calls('/api/pedidos-venda/312500/logistica').length;
 e.f.hold(PCM_ROTA);
 pcmNa(e,'[data-pcm-ir]').click();await settle(20);
 const j=pcmJanela(e);
 assert.equal(j.dataset.busy,'1');assert.deepEqual(pcmBotoes(e),['Voltar (desligado)','Abrindo… (desligado)']);
 assert.ok(pcmNa(e,'[data-pcm-motivo]').disabled&&pcmNa(e,'[data-pcm-descricao]').disabled&&pcmNa(e,'[data-pcm-recebedor]').disabled);
 // Enviando, o Esc não fecha nada (nem a janela, nem o painel).
 pcmNa(e,'[data-pcm-descricao]').dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));await settle();
 assert.ok(pcmJanela(e));assert.ok(e.painel());
 // No Chrome o botão desligado perde o foco (vai ao body): o Esc também não fecha nada, e o painel relê no fim.
 await pcmEscFora(e);
 assert.ok(pcmJanela(e),'a janela fica (busy)');assert.equal(pcmJanela(e).dataset.busy,'1');
 assert.ok(e.painel(),'o painel fica');const antesDoFim=e.w.__pme.painel();assert.equal(antesDoFim?.tipo,'envio');
 e.f.release(PCM_ROTA);await settle(40);
 assert.equal(e.w.__pme.painel(),antesDoFim,'o mesmo painel');
 assert.equal(pcmJanela(e),null);
 const [post]=e.calls(PCM_ROTA,'POST');
 assert.deepEqual(post.body,{tipo:['confrontation'],descricao:[PCM_TEXTO],recebedor:['Não informado'],files:[{name:'conversa.png',type:'image/png',size:9}]});
 assert.equal(post.headers.Accept,'application/json');assert.ok(!Object.keys(post.headers).some(k=>/^content-type$/i.test(k)),'sem Content-Type à mão (o navegador põe o do multipart)');assert.equal(post.credentials,'same-origin');
 assert.equal(e.calls('/api/pedidos-venda/312500/logistica').length,lidas+1,'relê o painel');
 assert.equal(e.notice(),'Chamado 2140001 aberto no Melhor Envio. Já está na aba Chamados; a IA de Chamado acompanha as respostas.');
 assert.deepEqual(pcmLugares(e),{linha:null,grupo:null,botoes:[]});
 assert.deepEqual(pcmGrupoChamado(e),{Protocolo:'2140001',Estado:'Aberto',Origem:'Melhor Envio'});
 // O comprovante vai só com o tipo; o extravio, com a descrição (sem quem recebeu nem anexos).
 for(const [slug,texto,corpo] of [['delivery_receipt',null,{tipo:['delivery_receipt']}],['loss_theft_robbery','Pacote extraviado nos Correios.',{tipo:['loss_theft_robbery'],descricao:['Pacote extraviado nos Correios.']}]]){
  const x=await pcmAbrirPainel();
  x.d.querySelector('#pv-painel [data-pcm-abrir]').click();await settle(30);
  await pcmMotivo(x,slug);if(texto)await pcmDigitar(x,'[data-pcm-descricao]',texto);
  pcmNa(x,'[data-pcm-ir]').click();await settle(40);
  assert.deepEqual(x.calls(PCM_ROTA,'POST').map(c=>c.body),[corpo]);assert.equal(pcmJanela(x),null);
  assert.match(x.notice(),/^Chamado 2140001 aberto no Melhor Envio\./);
 }
 assert.doesNotMatch(e.notice(),/Bling/);
 assert.deepEqual([...e.w.__pme.barrados()],[]);
});
