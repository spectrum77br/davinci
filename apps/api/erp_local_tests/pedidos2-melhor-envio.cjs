// 13/12/2026 (pedido do dono): a subaba Envios Melhor Envio da tela Pedidos do ERP (pedidos2-melhor-envio.js). Com as
// telas de verdade (os arquivos na ordem do index.html) num navegador de mentira (jsdom), como o
// pedidos2-logistica-m794.cjs. O DaVinci aqui é de mentira: as rotas /api/pedidos-venda/melhor-envio… respondem como o
// routers/melhor_envio_envios.py (as etapas e as ações de services/melhor_envio_fluxo.acoes). O que se confere: o que a
// tela manda, na ordem, e o que ela mostra; nenhuma compra sai sem a janela de confirmação.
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
const ME_COMPRA={...SO_PEDIDOS,id:'u-mc',name:'me compra',permissions:{erp_pedidos:{view:true},melhor_envio:{view:true,edit:true},melhor_envio_comprar:{edit:true}}};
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
const DEST={name:'Fulana de Tal',document:'12345678909',company_document:'',state_register:'',phone:'11999990000',email:'',postal_code:'01310100',address:'Avenida Paulista',number:'1000',complement:'ap 1',district:'Bela Vista',city:'São Paulo',state_abbr:'SP'};
const REM={name:'Loja Kia',document:'',company_document:'12345678000199',state_register:'123456789',phone:'1133334444',email:'',postal_code:'09750000',address:'Rua A',number:'10',complement:'',district:'Centro',city:'São Bernardo do Campo',state_abbr:'SP'};
const PEDIDOS=[
 {numero:'312500',pedido_marketplace:'701-0952121-6741844',data:'2026-12-12T10:00:00-03:00',cliente:'Fulana de Tal',cidade:'São Paulo',uf:'SP',conta:'kia',plataforma:'Amazon',situacao:'Em aberto',total:'199.90',itens:1,rastreio_logistica:null,envio:null},
 {numero:'312400',pedido_marketplace:'702-1752389-4434656',data:'2026-12-11T09:00:00-03:00',cliente:'Beltrano Silva',cidade:'Campinas',uf:'SP',conta:'kia',plataforma:'Amazon',situacao:'Em aberto',total:'89.90',itens:1,rastreio_logistica:null,envio:null},
];

async function setup(opts={}){
 const me=opts.me||ADMIN;
 const dom=new JSDOM(html.replace('<body>','<body data-erp-portao="1" class="embedded">'),{url:`${ORIGEM}/erp?embed=1#orders/store`,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 // O DaVinci de mentira: os envios por pedido, o que cada etapa responde e as falhas pedidas pelo teste.
 // 14/12/2026: o Imprimir guarda a etiqueta (guardar), traz o rastreio (rastreioNoImprimir) e avisa a Amazon (amazon:
 // 'avisada' | a frase de por que não foi); danfe = a DANFE simplificada já chegou.
 const r={envios:{},falha:{},guardar:opts.guardar!==false,danfe:opts.danfe===true,rastreioNoImprimir:opts.rastreioNoImprimir!==false,amazon:opts.amazon||'Envio de teste (sandbox): a Amazon não é avisada.',ambiente:opts.ambiente||'sandbox',token:opts.token!==false,projetado:opts.projetado===undefined?'35.00':opts.projetado,frete:opts.frete||'32.50',remetente:{dados:plain(REM),faltas:[],atualizado_por:'adm',atualizado_em:'2026-12-12T20:00:00-03:00'}};
 const cab=()=>({ambiente:r.ambiente,token:r.token,etapas:ETAPAS,pode:podeDe(me)});
 const envioOut=e=>e?{...plain(e),status_nome:NOMES[e.status],acoes:acoesDe(e),valor_a_pagar:e.me_preco||e.frete_cotado||null}:null;
 const detalhe=n=>{const p=PEDIDOS.find(x=>x.numero===n)||{numero:n,pedido_marketplace:'MK-'+n,conta:'kia',plataforma:'Amazon',situacao:'Em aberto'};
  return {...cab(),pedido:{numero:n,pedido_marketplace:p.pedido_marketplace,data:p.data,situacao:p.situacao,conta:p.conta,plataforma:p.plataforma,total:p.total,envio_modo:(opts.envioModo||['proprio'])[0],envio_nome:(opts.envioModo||['','Envio próprio'])[1],preso:r.preso||null,rastreio_logistica:opts.rastreioLogistica||null},
   sugestao:{servico_id:2,servico_nome:'SEDEX',altura:15,largura:15,comprimento:15,peso:'0.500',valor_declarado:'1000.00',destinatario:plain(DEST),remetente:plain(REM),produtos:[{name:'Mala de bordo',quantity:1,unitary_value:'199.90'}],
    nf_chave:CHAVE,nf_numero:'12345',nf_emitente:'LOJA KIA LTDA',frete_projetado:r.projetado,avisos:opts.avisos||[]},
   envio:envioOut(r.envios[n]),acoes:acoesDe(r.envios[n]).filter(a=>!r.preso||!['carrinho','comprar','imprimir'].includes(a)),
   etiqueta_davinci:{guardada:opts.etiquetaDeAntes===true||!!r.envios[n]?.etiqueta_guardada_em,danfe:r.danfe,impressa_em:null},
   amazon:p.plataforma==='Amazon'?{avisado_em:r.envios[n]?.amazon_avisado_em||null,aviso:r.envios[n]?.amazon_aviso||null,pode_avisar:!!(r.envios[n]?.rastreio&&!r.envios[n].amazon_avisado_em&&r.envios[n].ambiente==='producao'&&r.envios[n].status!=='cancelado')}:null};};
 const avisarAmazon=e=>{if(r.amazon==='avisada'){e.amazon_avisado_em='2026-12-13T23:13:05-03:00';e.amazon_aviso=`Amazon avisada: Correios, SEDEX, ${e.rastreio}.`;}else e.amazon_aviso=r.amazon;};
 const recusa=(status,code,message)=>resposta(status,{detail:{code,message}});
 const rotas=({u,method,body})=>{
  const p=u.pathname;
  if(p==='/api/auth/me')return resposta(200,me);
  if(p==='/api/pedidos-consulta/lista')return resposta(200,{items:[],total:0,offset:0,limit:50,situations:{},opcoes:{plataformas:[],contas:[],equipes:[]}});
  if(!p.startsWith(ROTA))return null;
  if(p===ROTA&&method==='GET'){
   const filtro=u.searchParams.get('filtro')||'a_fazer';
   const lista=PEDIDOS.map(x=>({...plain(x),envio:envioOut(r.envios[x.numero])})).filter(x=>filtro==='todos'||!['impressa','postado'].includes(x.envio?.status));
   return resposta(200,{...cab(),dias:Number(u.searchParams.get('dias')||30),filtro,total:lista.length,pedidos:lista});
  }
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
   e.historico.push({etapa:'formulário salvo',quando:'2026-12-13T23:10:00-03:00',quem:me.name});
   return resposta(200,detalhe(n));
  }
  if(r.falha[acao]){const [s,c,t]=r.falha[acao];delete r.falha[acao];if(e){e.erro=t;e.erro_etapa=acao;}return recusa(s,c,t);}
  if(acao==='avisar-amazon'){if(!e?.rastreio)return recusa(409,'sem_aviso','Só pedido da Amazon com o rastreio dos Correios é avisado.');if(!e.amazon_avisado_em)avisarAmazon(e);return resposta(200,detalhe(n));}
  if(!acoesDe(e).includes(acao))return recusa(409,'etapa_fora_de_ordem','Não dá para fazer isso agora.');
  if(acao==='cotar')Object.assign(e,{status:'cotado',frete_cotado:r.frete,prazo_dias:2,frete_projetado:r.projetado,autorizado_em:null});
  else if(acao==='autorizar'){
   const acima=!r.projetado||Number(r.frete)>Number(r.projetado);
   if(acima&&!(body.forcar&&podeDe(me).autorizar_acima))return recusa(409,r.projetado?'acima_do_projetado':'sem_projetado',r.projetado?`O frete R$ ${r.frete} passou do projetado R$ ${r.projetado}.`:'A conta não tem frete projetado.');
   Object.assign(e,{status:'autorizado',autorizado_em:'2026-12-13T23:11:00-03:00',autorizado_por:me.name,autorizacao_texto:acima?'O frete passou do projetado; o administrador autorizou.':'O frete cabe no frete projetado da Tabela de Preços.'});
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
  }
  else if(acao==='rastreio'){if(!e.rastreio){Object.assign(e,{status:'postado',rastreio:'AA123456789BR'});}if(!e.amazon_avisado_em)avisarAmazon(e);}
  else if(acao==='cancelar'){Object.assign(e,{status:'cancelado',cancelado_em:'2026-12-13T23:14:00-03:00',cancelado_por:me.name});const d2=detalhe(n);delete r.envios[n];return resposta(200,{...d2,envio:null,acoes:acoesDe(null)});}
  e.erro=null;
  return resposta(200,detalhe(n));
 };
 const f=fake({rotas});
 if(opts.envios)f.envios={...f.envios,...opts.envios};
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const abertas=[];w.open=(url)=>{abertas.push(url);return null;};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(code+';window.__pme={temSubaba:id=>pvTemSubaba(id),barrados:()=>erpBarrados,subaba:()=>pvSubaba,pessoa:()=>erpPessoa,aberto:()=>pmeAberto};');
 await settle(20);
 const e={dom,w,d,f,r,abertas};
 e.calls=(p,m)=>f.calls.filter(c=>c.path===p&&(!m||c.method===m));
 e.meCalls=()=>f.calls.filter(c=>c.path.startsWith(ROTA)).map(c=>`${c.method} ${c.path.slice(ROTA.length)||'/'}`);
 e.subabas=()=>[...d.querySelectorAll('#pv-subabas [data-pv-subaba]')].map(b=>`${b.textContent}${b.classList.contains('active')?'*':''}`);
 e.entrar=async()=>{d.querySelector('[data-pv-subaba="melhorenvio"]').click();await settle(20);};
 e.linhas=()=>[...d.querySelectorAll('tr[data-pme-linha]')].map(tr=>tr.dataset.pmeLinha);
 e.abrir=async n=>{d.querySelector(`[data-pme-abrir="${n}"]`).click();await settle(20);};
 e.botoes=()=>[...d.querySelectorAll('[data-pme-botoes] button')].map(b=>b.textContent.trim());
 e.botao=t=>[...d.querySelectorAll('[data-pme-botoes] button')].find(b=>b.textContent.trim().startsWith(t));
 e.clicar=async t=>{const b=e.botao(t);assert.ok(b,'botão: '+t);b.click();await settle(30);};
 e.campo=k=>d.querySelector(`[data-pme-campo="${k}"]`);
 e.digitar=async(k,v)=>{const el=e.campo(k);el.value=v;el.dispatchEvent(new w.Event('input',{bubbles:true}));el.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();};
 e.feitas=()=>[...d.querySelectorAll('.pme-etapa.is-feita')].map(li=>li.dataset.pmeEtapa);
 e.atual=()=>d.querySelector('.pme-etapa.is-atual')?.dataset.pmeEtapa||null;
 e.janela=()=>d.querySelector('dialog.pme-dialog');
 e.erro=()=>d.querySelector('[data-pme-erro]')?.textContent||'';
 e.notice=()=>d.getElementById('notice').textContent;
 return e;
}

test('Envios Melhor Envio: for the whole Pedidos the subaba comes right after Gerente (alphabetical, never the entry one); entering reads the envio-próprio list once (90 days, every step); the list has the pattern of the other lists of Pedidos (owner, 13/12/2026: "o mesmo padrão de linhas organizacional do nosso sistema"): search, Plataforma, Contas, Etapa, Data, Layout, Excel, Remetente padrão and the blue Atualizar; the checkbox, Pedido marketplace with copy and the Layout columns; 50 per page with Anterior | Próxima; every filter works on the screen without reading again',async()=>{
 const e=await setup(),{d,w}=e;
 assert.deepEqual(e.subabas(),['Gerente*','Envios Melhor Envio','Logística','Manutenção','Pedidos','Reembolsos']);
 assert.equal(e.calls(ROTA).length,0,'nada lido antes de entrar');
 await e.entrar();
 assert.deepEqual(e.subabas(),['Gerente','Envios Melhor Envio*','Logística','Manutenção','Pedidos','Reembolsos']);
 assert.deepEqual(e.meCalls(),['GET /']);assert.equal(e.calls(ROTA)[0].search,'?dias=90&filtro=todos');
 assert.equal(d.getElementById('pv-subabas').nextElementSibling,d.getElementById('pme-bar'));
 // A barra: a mesma ordem e os mesmos botões das outras listas (o Atualizar azul).
 const barra=()=>[...d.querySelectorAll('#pme-bar .catalog-bar-search input,#pme-bar>.catalog-bar-filter>button,#pme-bar>button')].map(b=>b.matches('input')?'busca':b.textContent.trim());
 assert.deepEqual(barra(),['busca','Plataforma','Contas','Etapa (7)','Data','Layout','Excel','Remetente padrão','Atualizar']);
 assert.ok(d.querySelector('#pme-bar [data-pme-reler]').classList.contains('catalog-bar-primary'));
 assert.equal(d.querySelector('[data-pme-busca]').placeholder,'Buscar por número ou nome...');
 assert.equal(d.querySelector('.pme-ambiente').textContent,'Sandbox (teste)');
 assert.equal(d.querySelector('#pme-bar .catalog-bar-count').textContent,'2 pedidos · 0 selecionados');
 // A tabela: a caixinha, o Pedido marketplace (o número do sistema na dica, o copiar) e as colunas do Layout.
 const cabeca=()=>[...d.querySelectorAll('.pme-grid thead th')].map(th=>th.textContent);
 assert.deepEqual(cabeca(),['','Pedido marketplace','Data','Plataforma','Conta','Cliente','Cidade / UF','Situação','Etapa','Frete (R$)','Rastreio','']);
 assert.deepEqual([...d.querySelectorAll('.pme-grid col')].map(c=>c.className),['pv-col-pick','pv-col-pedido_marketplace','pv-col-data','pv-col-plataforma','pv-col-conta','pv-col-cliente','pme-col-cidade','pme-col-situacao','pme-col-etapa','pv-col-total','pme-col-rastreio','pv-col-resto']);
 assert.deepEqual(e.linhas(),['312500','312400']);
 const tr=d.querySelector('tr[data-pme-linha="312500"]');
 assert.deepEqual([...tr.children].map(td=>td.textContent.trim()).filter((_,n)=>n!==3),['','701-0952121-6741844','12/12/2026','kia','Fulana de Tal','São Paulo / SP','Em aberto','A fazer','—','—','']);
 assert.equal(tr.querySelector('.pv-plataforma').title,'Amazon');
 assert.equal(tr.querySelector('.pv-num').title,'No sistema: 312500');
 assert.equal(tr.querySelector('[data-copy]').dataset.copy,'701-0952121-6741844');
 assert.ok(tr.querySelector('input[data-pme-pick="312500"]'));
 assert.equal(d.querySelector('.pv-pager span').textContent,'1–2 de 2');
 assert.ok(d.querySelector('[data-pme-pagina="-1"]').disabled&&d.querySelector('[data-pme-pagina="1"]').disabled);
 // A busca filtra na tela (sem ler de novo), com o foco na busca.
 const buscar=async v=>{const b=d.querySelector('[data-pme-busca]');b.focus();b.value=v;b.dispatchEvent(new w.Event('input',{bubbles:true}));await settle();};
 await buscar('beltrano');
 assert.deepEqual(e.linhas(),['312400']);assert.equal(e.calls(ROTA).length,1);
 assert.equal(d.activeElement,d.querySelector('[data-pme-busca]'),'o foco fica na busca');
 await buscar('');assert.deepEqual(e.linhas(),['312500','312400']);
 const menu=async k=>{d.querySelector(`[data-pme-menu="${k}"]`).click();await settle();};
 const marcar=async(k,v,on=true)=>{const c=d.querySelector(`[data-pme-opcao="${k}"][value="${v}"]`);c.focus();c.checked=on;c.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();};
 // Etapa: abre com as que ainda pedem etiqueta (7 marcadas); "A fazer" desmarcada, nenhum; Marcar todas; Limpar = todas.
 await menu('etapa');
 assert.deepEqual([...d.querySelectorAll('[data-pme-menu-box="etapa"] label')].map(l=>`${l.textContent}${l.querySelector('input').checked?'*':''}`),['A fazer*','Preenchido*','Cotado*','Autorizado*','No carrinho*','Comprado*','Etiqueta gerada*','Impressa','Rastreio','Envio cancelado','Rastreio já na Logística','Pedido cancelado']);
 await marcar('etapa','a_fazer',false);
 assert.deepEqual(e.linhas(),[]);assert.match(d.querySelector('.pme-grid .pv-vazio').textContent,/Nenhum pedido de envio próprio com estes filtros/);
 assert.equal(d.querySelector('[data-pme-menu="etapa"]').textContent.trim(),'Etapa (6)');
 assert.equal(d.activeElement?.dataset.pmeOpcao,'etapa','o foco fica na caixinha');
 d.querySelector('[data-pme-todas="etapa"]').click();await settle();
 assert.equal(d.querySelector('[data-pme-menu="etapa"]').textContent.trim(),'Etapa (12)');assert.deepEqual(e.linhas(),['312500','312400']);
 d.querySelector('[data-pme-nenhuma="etapa"]').click();await settle();
 assert.equal(d.querySelector('[data-pme-menu="etapa"]').textContent.trim(),'Etapa');assert.deepEqual(e.linhas(),['312500','312400'],'nada marcado = todas');
 // Esc fecha o menu; o clique fora também.
 d.querySelector('[data-pme-menu="etapa"]').dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));await settle();
 assert.equal(d.querySelector('[data-pme-menu-box]'),null);
 // Plataforma e Contas: o nome escrito; a conta tem a busca.
 await menu('plataforma');
 assert.deepEqual([...d.querySelectorAll('[data-pme-menu-box="plataforma"] label')].map(l=>l.textContent),['Amazon']);
 await marcar('plataforma','Amazon');assert.equal(d.querySelector('[data-pme-menu="plataforma"]').textContent.trim(),'Plataforma (1)');
 d.querySelector('.pme-grid').click();await settle();assert.equal(d.querySelector('[data-pme-menu-box]'),null,'o clique fora fecha');
 await menu('conta');assert.ok(d.querySelector('[data-pme-contas-q]'));
 await marcar('conta','kia');assert.deepEqual(e.linhas(),['312500','312400']);
 // Data: o dia da venda (no horário de Brasília).
 await menu('data');
 const de=d.querySelector('[data-pme-data="de"]');de.value='2026-12-12';de.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();
 assert.deepEqual(e.linhas(),['312500']);assert.ok(d.querySelector('[data-pme-menu="data"]').classList.contains('is-filtered'));
 d.querySelector('[data-pme-data-limpar]').click();await settle();assert.deepEqual(e.linhas(),['312500','312400']);
 // Layout: esconder a coluna (guardado no navegador, chave própria) e Marcar todas.
 await menu('layout');
 assert.deepEqual([...d.querySelectorAll('[data-pme-menu-box="layout"] .p2-layout-row')].map(r=>r.textContent),['Data','Plataforma','Conta','Cliente','Cidade / UF','Situação','Etapa','Frete (R$)','Rastreio']);
 assert.ok(d.querySelector('[data-pme-menu-box="layout"] .ordem-alca[data-pme-ordem="cliente"]'),'a alça de mudar a ordem');
 const col=d.querySelector('[data-pme-coluna="cliente"]');col.checked=false;col.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();
 assert.ok(!cabeca().includes('Cliente'));assert.equal(JSON.parse(w.localStorage.getItem('erp.pedidos2.melhorenvio.colunas')).cliente,false);
 d.querySelector('[data-pme-layout-todas]').click();await settle();assert.ok(cabeca().includes('Cliente'));
 // A caixinha e o Excel: os marcados (ou a lista filtrada), Pedido marketplace, o número do sistema e as colunas.
 let planilha=null;w.xlsxWorkbook=(aba,cab,corpo,op)=>{planilha={aba,cab,corpo,op};return new Uint8Array(1);};w.xlsxDownload=nome=>{planilha.nome=nome;};
 const pick=d.querySelector('input[data-pme-pick="312400"]');pick.checked=true;pick.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();
 assert.match(d.querySelector('#pme-bar .catalog-bar-count').textContent,/^2 pedidos · 1 selecionado/);
 d.querySelector('[data-pme-excel]').click();await settle();
 assert.equal(planilha.aba,'Envios Melhor Envio');assert.match(planilha.nome,/^envios-melhor-envio-\d{4}-\d{2}-\d{2}\.xlsx$/);
 assert.deepEqual(plain(planilha.cab),['Pedido marketplace','Pedido no sistema','Data','Plataforma','Conta','Cliente','Cidade / UF','Situação','Etapa','Frete (R$)','Rastreio']);
 assert.deepEqual(plain(planilha.corpo),[['702-1752389-4434656','312400','11/12/2026','Amazon','kia','Beltrano Silva','Campinas / SP','Em aberto','A fazer',null,null]]);
 assert.deepEqual(plain(planilha.op.money),[9]);
 // A caixinha e o copiar não abrem o envio; a linha abre.
 pick.click();await settle();d.querySelector('tr[data-pme-linha="312400"] [data-copy]').click();await settle();
 assert.equal(e.w.__pme.aberto(),'');
 // Atualizar lê de novo.
 d.querySelector('[data-pme-reler]').click();await settle(20);assert.equal(e.calls(ROTA).length,2);
 assert.deepEqual([...e.w.__pme.barrados()],[]);
 // Produção: o selo verde.
 const prod=await setup({ambiente:'producao'});await prod.entrar();
 assert.equal(prod.d.querySelector('.pme-ambiente').textContent,'Produção');
 // Sem o token: o aviso, em vermelho.
 const sem=await setup({token:false});await sem.entrar();
 assert.match(sem.d.querySelector('.pme-aviso.is-erro').textContent,/Falta o token do Melhor Envio/);
});

test('Envios Melhor Envio: a canceled envio does not count in the list — the pedido goes back to "A fazer" (it was vanishing, with the box still to ship), without the old freight and tracking; with a canceled pedido or another tracking code it is "Envio cancelado", off by default',async()=>{
 const e=await setup(),{d}=e;
 const morto=()=>({status:'cancelado',cancelado_em:'2026-12-14T09:00:00-03:00',me_preco:'28.90',frete_cotado:'28.90',rastreio:'AA123456789BR',historico:[]});
 e.r.envios['312500']=morto();e.r.envios['312400']=morto();
 const antes=PEDIDOS[1].situacao;PEDIDOS[1].situacao='Cancelado';
 try{
  await e.entrar();
  assert.deepEqual(e.linhas(),['312500']);
  const linha=n=>d.querySelector(`tr[data-pme-linha="${n}"]`);
  assert.equal(linha('312500').querySelector('.pme-selo').textContent,'A fazer');
  assert.doesNotMatch(linha('312500').textContent,/28,90|AA123456789BR/);
  d.querySelector('[data-pme-menu="etapa"]').click();await settle();
  d.querySelector('[data-pme-todas="etapa"]').click();await settle();
  assert.deepEqual(e.linhas(),['312500','312400']);
  assert.equal(linha('312400').querySelector('.pme-selo').textContent,'Envio cancelado');
 }finally{PEDIDOS[1].situacao=antes;}
});

test('Envios Melhor Envio: opening a pedido shows the form already filled — SEDEX, 15×15×15 cm, 0,500 kg, R$ 1.000 declared — with the recipient of the pedido, the sender, the NF key and the products; the 8 steps, none done; only Salvar and Cotar frete; the warnings of the answer',async()=>{
 const e=await setup({avisos:['A nota foi emitida por outro CNPJ (X) que não o do remetente: confira.']}),{d}=e;
 await e.entrar();await e.abrir('312500');
 assert.deepEqual(e.meCalls(),['GET /','GET /312500']);
 assert.equal(e.w.__pme.aberto(),'312500');
 assert.match(d.querySelector('.pme-topo h2').textContent,/Envio do pedido 312500/);
 assert.match(d.querySelector('.pme-topo p').textContent,/701-0952121-6741844 · kia · Amazon · Em aberto/);
 assert.equal(e.campo('servico_id').value,'2');assert.equal(e.campo('servico_id').selectedOptions[0].textContent,'SEDEX (Correios)');
 assert.deepEqual(['altura','largura','comprimento','peso','valor_declarado'].map(k=>e.campo(k).value),['15','15','15','0,500','1000,00']);
 assert.equal(e.campo('destinatario.name').value,'Fulana de Tal');assert.equal(e.campo('destinatario.postal_code').value,'01310100');
 assert.equal(e.campo('destinatario.state_register'),null,'o destinatário não tem inscrição estadual');
 assert.equal(e.campo('remetente.company_document').value,'12345678000199');assert.equal(e.campo('remetente.state_register').value,'123456789');
 assert.equal(e.campo('nf_chave').value,CHAVE);assert.match(d.querySelector('[data-pme-cartao="nota"]').textContent,/NF 12345 · LOJA KIA LTDA/);
 assert.match(d.querySelector('[data-pme-cartao="produtos"]').textContent,/Mala de bordo.*1.*R\$\s?199,90/);
 assert.deepEqual([...d.querySelectorAll('.pme-etapa')].map(li=>li.textContent.replace(/^\d/,'')),['Preenchido','Cotado','Autorizado','No carrinho','Comprado','Etiqueta gerada','Impressa','Rastreio']);
 assert.deepEqual(e.feitas(),[]);assert.equal(e.atual(),null);
 assert.deepEqual(e.botoes(),['Salvar','Cotar frete']);
 assert.match(d.querySelector('[data-pme-cartao="frete"]').textContent,/Frete projetado \(Tabela de Preços\)R\$\s?35,00/);
 assert.match([...d.querySelectorAll('.pme-aviso')].map(p=>p.textContent).join(' '),/outro CNPJ/);
 assert.equal(d.querySelector('[data-pme-padrao]'),null,'no padrão, sem o "Voltar ao padrão"');
 // ← Envios volta à lista.
 d.querySelector('[data-pme-voltar]').click();await settle(20);
 assert.deepEqual(e.linhas(),['312500','312400']);assert.equal(e.w.__pme.aberto(),'');
});

test('Envios Melhor Envio: the whole path — Cotar saves the form and quotes; Autorizar (inside the projected freight) puts it in the cart by itself; Comprar opens the window with the value and nothing is bought before confirming; the purchase brings the label; Imprimir opens the PDF; Buscar rastreio shows the code; the steps light up one by one',async()=>{
 const e=await setup(),{d}=e;
 await e.entrar();await e.abrir('312500');
 // Mexe no peso (com vírgula) e no complemento: vão no PUT.
 await e.digitar('peso','0,800');await e.digitar('destinatario.complement','casa 2');
 assert.ok(d.querySelector('[data-pme-padrao]'),'fora do padrão: o "Voltar ao padrão" aparece');
 await e.clicar('Cotar frete');
 assert.deepEqual(e.meCalls().slice(2),['PUT /312500','POST /312500/cotar']);
 const put=e.calls(`${ROTA}/312500`,'PUT')[0].body;
 assert.deepEqual([put.servico_id,put.altura,put.largura,put.comprimento,put.peso,put.valor_declarado,put.nf_chave,put.remetente_padrao],[2,15,15,15,'0.800','1000.00',CHAVE,false]);
 assert.equal(put.destinatario.complement,'casa 2');assert.equal(put.destinatario.name,'Fulana de Tal');assert.equal(put.remetente.state_register,'123456789');
 assert.deepEqual(put.produtos,[{name:'Mala de bordo',quantity:1,unitary_value:'199.90'}]);
 assert.deepEqual(e.feitas(),['rascunho','cotado']);assert.equal(e.atual(),'cotado');
 assert.match(d.querySelector('[data-pme-cartao="frete"]').textContent,/Frete cotadoR\$\s?32,50 · 2 dias/);
 assert.deepEqual(e.botoes(),['Salvar','Cotar de novo','Autorizar','Cancelar envio']);
 // Autorizar: dentro do projetado; o carrinho vem sozinho (não gasta).
 await e.clicar('Autorizar');
 assert.deepEqual(e.meCalls().slice(4),['POST /312500/autorizar','POST /312500/carrinho']);
 assert.deepEqual(e.calls(`${ROTA}/312500/autorizar`)[0].body,{forcar:false});
 assert.equal(e.atual(),'no_carrinho');assert.deepEqual(e.feitas(),['rascunho','cotado','autorizado','no_carrinho']);
 assert.match(d.querySelector('[data-pme-cartao="frete"]').textContent,/Pedido no Melhor EnvioORD-202612001/);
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
 // A lista, de volta: a etapa e o frete do pedido.
 d.querySelector('[data-pme-voltar]').click();await settle(20);
 assert.deepEqual(e.linhas(),['312400'],'com o rastreio, sai da Etapa de sempre (o que ainda pede etiqueta)');
 d.querySelector('[data-pme-menu="etapa"]').click();await settle();d.querySelector('[data-pme-todas="etapa"]').click();await settle();
 const tds=[...d.querySelector('tr[data-pme-linha="312500"]').children].map(td=>td.textContent.trim().replace(/\s/g,' '));
 assert.deepEqual(tds.slice(8,11),['Rastreio','32,50','AA123456789BR']);
});

test('Envios Melhor Envio: above the projected freight the administrator authorizes in a window (forcar), and then it goes to the cart; someone else only sees the message; "Voltar ao padrão" restores SEDEX 15×15×15 0,500 R$ 1.000',async()=>{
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
 assert.match(s.erro(),/não tem frete projetado/);assert.ok(s.janela());
});

test('Envios Melhor Envio: a refusal of the Melhor Envio (502) shows in red and stays on the step; the cart error leaves "Pôr no carrinho" to try again; Cancelar asks the reason and sends it; the default sender window saves with PUT',async()=>{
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
 d.querySelector('[data-pme-voltar]').click();await settle(20);
 d.querySelector('[data-pme-remetente]').click();await settle(20);
 const r=e.janela();assert.equal(r.querySelector('[data-pme-rem="company_document"]').value,'12345678000199');
 r.querySelector('[data-pme-rem="number"]').value='20';r.querySelector('[data-pme-ir]').click();await settle(20);
 assert.equal(e.calls(`${ROTA}/remetente`,'PUT')[0].body.dados.number,'20');assert.equal(e.notice(),'Remetente padrão gravado.');
 // "Guardar como remetente padrão" no formulário vai no PUT.
 await e.abrir('312400');
 const marca=d.querySelector('[data-pme-guardar]');marca.checked=true;marca.dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle();
 await e.clicar('Salvar');
 assert.equal(e.calls(`${ROTA}/312400`,'PUT')[0].body.remetente_padrao,true);assert.equal(e.notice(),'Envio salvo.');
});

test('Envios Melhor Envio: what the person types after Cotar is never thrown away — Autorizar (and Pôr no carrinho) saves it first; when the change asks for a new freight it stops and says so; with nothing changed, no extra save',async()=>{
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

test('Envios Melhor Envio: a pedido Cancelado or in Aguardando cancelamento shows no Comprar, no Imprimir and no link to the label (neither the DaVinci one nor the Melhor Envio one); Cancelar stays',async()=>{
 const e=await setup();await e.entrar();await e.abrir('312500');
 await e.clicar('Cotar frete');await e.clicar('Autorizar');await e.clicar('Comprar etiqueta');e.janela().querySelector('[data-pme-ir]').click();await settle(30);
 await e.clicar('Imprimir etiqueta');assert.ok(e.d.querySelector('[data-pme-pdf]'));
 e.r.preso='O pedido 312500 está em “Aguardando cancelamento”: não dá para comprar nem imprimir a etiqueta.';
 e.r.falha.imprimir=[409,'pedido_aguardando_cancelamento',e.r.preso];
 await e.clicar('Imprimir de novo');await settle(30);
 assert.match(e.erro(),/Aguardando cancelamento/);
 assert.equal(e.d.querySelector('[data-pme-pdf]'),null);assert.deepEqual(e.botoes(),['Cancelar envio']);
 assert.match(e.d.querySelector('[data-pme-cartao="frete"]').textContent,/Etiquetanão pode ser impressa/);
});

test('Envios Melhor Envio: the Comprar window warns, in red, when the pedido already has a tracking code in the Logística or a label kept in the DaVinci (bought somewhere else); without them, no warning; the refusal of the DaVinci stays in the window',async()=>{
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

test('Envios Melhor Envio in the Pedidos of consulta: only with the "Envios Melhor Envio" line of the groups; "ver" only reads (no buttons, fields locked); "editar" quotes and authorizes but does not buy without "comprar"; Cancelar only with "excluir"; the access fence lets out each route by METHOD',async()=>{
 const sem=await setup({me:SO_PEDIDOS});
 assert.deepEqual(sem.subabas().map(s=>s.replace('*','')),['Manutenção','Pedidos']);assert.equal(sem.w.__pme.pessoa().melhorEnvio,false);
 const saida=(e,url,method='GET')=>e.w.fetch(url,{method,headers:{'Content-Type':'application/json'},body:method==='GET'?undefined:'{}'}).then(()=>'saiu',()=>'barrada');
 assert.equal(await saida(sem,ROTA),'barrada');
 // Só "ver".
 const v=await setup({me:ME_VER});
 assert.deepEqual(v.subabas().map(s=>s.replace('*','')),['Envios Melhor Envio','Manutenção','Pedidos']);
 await v.entrar();assert.deepEqual(v.linhas(),['312500','312400']);
 await v.abrir('312500');
 assert.deepEqual(v.botoes(),[]);assert.match(v.d.querySelector('[data-pme-botoes]').textContent,/Só consulta/);
 assert.ok(v.campo('peso').disabled);assert.ok(v.campo('destinatario.name').disabled);assert.equal(v.d.querySelector('[data-pme-guardar]'),null);
 assert.deepEqual([...v.w.__pme.barrados()],[]);
 for(const [url,m,esperado] of [[ROTA,'GET','saiu'],[`${ROTA}/312500`,'GET','saiu'],[`${ROTA}/remetente`,'GET','saiu'],[`${ROTA}/312500`,'PUT','barrada'],[`${ROTA}/312500/cotar`,'POST','barrada'],[`${ROTA}/312500/comprar`,'POST','barrada'],[`${ROTA}/312500/cancelar`,'POST','barrada'],[`${ROTA}/remetente`,'PUT','barrada'],[`${ROTA}/312500/apagar`,'POST','barrada'],[`${ROTA}/312500/etiqueta`,'GET','saiu'],[`${ROTA}/312500/etiqueta`,'POST','barrada'],[`${ROTA}/312500/avisar-amazon`,'POST','barrada'],[`${ROTA}/remetente/etiqueta`,'GET','barrada']])
  assert.equal(await saida(v,url,m),esperado,`${m} ${url}`);

 // "editar" sem "comprar": cota, autoriza, põe no carrinho; o Comprar não aparece (e a cerca barra).
 const ed=await setup({me:ME_EDITA});await ed.entrar();await ed.abrir('312500');
 await ed.clicar('Cotar frete');await ed.clicar('Autorizar');assert.equal(ed.atual(),'no_carrinho');
 assert.deepEqual(ed.botoes(),[]);assert.match(ed.d.querySelector('[data-pme-botoes]').textContent,/permissão "comprar"/);
 assert.equal(await saida(ed,`${ROTA}/312500/comprar`,'POST'),'barrada');assert.equal(await saida(ed,`${ROTA}/312500/cancelar`,'POST'),'barrada');
 assert.equal(await saida(ed,`${ROTA}/312500/rastreio`,'POST'),'saiu','POST rastreio');assert.equal(await saida(ed,`${ROTA}/remetente`,'PUT'),'saiu','PUT remetente');
 assert.equal(await saida(ed,`${ROTA}/312500/avisar-amazon`,'POST'),'saiu','POST avisar-amazon');
 assert.deepEqual([...ed.w.__pme.barrados()].filter(c=>!c.endsWith('/comprar')&&!c.endsWith('/cancelar')),[]);
 // "editar" e "comprar": compra (com a janela).
 const c=await setup({me:ME_COMPRA});await c.entrar();await c.abrir('312500');await c.clicar('Cotar frete');await c.clicar('Autorizar');
 await c.clicar('Comprar etiqueta');c.janela().querySelector('[data-pme-ir]').click();await settle(30);
 assert.equal(c.atual(),'etiqueta_gerada');assert.deepEqual([...c.w.__pme.barrados()],[]);
 // "excluir": cancela.
 const x=await setup({me:ME_EXCLUI});await x.entrar();await x.abrir('312500');await x.clicar('Cotar frete');
 assert.ok(x.botao('Cancelar envio'));assert.equal(await saida(x,`${ROTA}/312500/cancelar`,'POST'),'saiu','POST cancelar');
 assert.equal(ed.botao('Cancelar envio'),undefined,'sem "excluir", sem o Cancelar');
});

test('Envios Melhor Envio from the "Envio do pedido" panel: an envio-próprio order gets the button "Fazer a etiqueta no Melhor Envio", which opens that order\'s form in the subaba; other kinds of shipment do not; without the subaba (consulta without the line) no button',async()=>{
 const e=await setup({envios:{'311299':{modo:'proprio',nome:'Envio próprio',detalhe:null,fonte:'plataforma'}}}),{d}=e;
 d.querySelector('[data-pv-subaba="pedidos"]').click();await settle(30);
 const linha=n=>[...d.querySelectorAll('tr[data-pv-row]')].find(tr=>tr.dataset.pvRow.endsWith('|'+n));
 const envio=n=>linha(n)?.querySelector('button[data-pv-envio]');
 assert.ok(envio('261130KQCTTCRB'),'a coluna Envio do pedido de envio próprio');
 envio('2000019863142634').click();await settle(20);
 assert.equal(d.querySelector('#pv-painel [data-pme-painel]'),null,'o Flex não tem o botão');
 envio('261130KQCTTCRB').click();await settle(20);
 const b=d.querySelector('#pv-painel [data-pv-envio-tipo] [data-pme-painel]');
 assert.ok(b);assert.equal(b.textContent,'Fazer a etiqueta no Melhor Envio');assert.equal(b.dataset.pmePainel,'311299');
 assert.equal(d.querySelector('#pv-painel [data-pv-envio-tipo] strong').textContent,'Envio próprio');
 b.click();await settle(30);
 assert.equal(e.w.__pme.subaba(),'melhorenvio');assert.equal(e.w.__pme.aberto(),'311299');
 assert.equal(d.getElementById('pv-painel'),null,'o painel fecha');
 assert.deepEqual(e.meCalls(),['GET /311299']);
 assert.match(d.querySelector('.pme-topo h2').textContent,/Envio do pedido 311299/);
 assert.deepEqual(e.botoes(),['Salvar','Cotar frete']);
 // ← Envios: a lista (lida agora).
 d.querySelector('[data-pme-voltar]').click();await settle(20);
 assert.deepEqual(e.meCalls(),['GET /311299','GET /']);assert.deepEqual(e.linhas(),['312500','312400']);
 // Na consulta sem a linha dos grupos: sem o botão.
 const s=await setup({me:SO_PEDIDOS,envios:{'311299':{modo:'proprio',nome:'Envio próprio',detalhe:null,fonte:'plataforma'}}});
 assert.equal(s.w.__pme.temSubaba('melhorenvio'),false);
});

test('Envios Melhor Envio after the label (owner, 14/12/2026: "1, 3 e igual sempre, fazemos no bling 104, pegamos a danfe simplficada e anexamos junto, com a etiqueta melhor envio"): the label kept in the DaVinci opens with the DANFE simplificada; the Amazon is told by itself (Correios, SEDEX and the code) and, when it was not, the reason shows in red with "Avisar a Amazon"; without the label kept, the Melhor Envio link and a warning; without the code yet, "Buscar rastreio"',async()=>{
 const ate=async e=>{await e.entrar();await e.abrir('312500');await e.clicar('Cotar frete');await e.clicar('Autorizar');await e.clicar('Comprar etiqueta');e.janela().querySelector('[data-pme-ir]').click();await settle(30);};
 // Produção, com a DANFE já no DaVinci e a Amazon avisada.
 const a=await setup({ambiente:'producao',danfe:true,amazon:'avisada'});await ate(a);
 await a.clicar('Imprimir etiqueta');
 assert.deepEqual(a.abertas,[`${ROTA}/312500/etiqueta`]);
 const fa=a.d.querySelector('[data-pme-cartao="frete"]').textContent;
 assert.equal(a.d.querySelector('[data-pme-pdf]').textContent,'Abrir etiqueta + DANFE');
 assert.match(fa,/Sai junto com a DANFE simplificada do Bling 104\./);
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
