// M-1096 (18/12/2026, aprovado pelo dono com as fotos da Logística: "Os demais botões estão aprovados para barra e
// painel"): o botão "Atualizar status" do painel "Envio do pedido" (pedidos2-paineis.js) e o Atualizar da barra que, para
// quem tem o Pedidos inteiro, também consulta as plataformas dos pedidos da página (pedidos2.js). As rotas são as da
// M-1095 (routers/pedido_logistica.py): POST /api/pedidos-venda/<pedido>/atualizar-status, POST
// /api/pedidos-venda/atualizar-status e GET /api/pedidos-venda/atualizar-status/<job>. Com as telas de verdade (os
// arquivos na ordem do index.html) num navegador de mentira (jsdom); o DaVinci aqui é de mentira (pedidos2_dubles.cjs) e
// nenhuma plataforma é chamada. O que se confere: quando o botão aparece, o que a tela manda e o que ela mostra.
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
const code=[...html.matchAll(/<script src="\/assets\/([^"]+)"/g)].map(m=>fs.readFileSync(path.join(assets,m[1]),'utf8')).join('\n');
const codeNaPedidos=code.replace("let pvSubaba=null;","let pvSubaba='pedidos';");
assert.notEqual(codeNaPedidos,code,'pedidos2.js: a subaba nasce null (ainda não decidida)');
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=12)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake,plain}=require('./pedidos2_dubles.cjs');
const {flexFake}=require('./flex_dubles.cjs');

const LOTE='/api/pedidos-venda/atualizar-status';
const UM=n=>`/api/pedidos-venda/${n}/atualizar-status`;
const STATE='/api/erp-local/state';
// Os pedidos da página dos dublês: 2000019863142634 (311214, ML, Flex, sem caso), 2000016301250687 (310854, ML, com caso),
// 261130KQCTTCRB (311299, Shopee, com caso), PO-029-1 (303455, Temu, sem caso) e 2611SEMNUMERO (Shopee, sem número).
const ML='2000016301250687',SHOPEE='261130KQCTTCRB',TEMU='PO-029-1',FLEX='2000019863142634';
const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>plain(data),blob:async()=>new Blob([])});
const EU_PEDIDOS={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true},erp_pedidos:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,colunas:{}};
const CONSULTA_OPCOES={plataformas:[{id:'ml',nome:'ML'},{id:'shopee',nome:'Shopee'}],contas:[],equipes:['1','2'],situacoes:[{id:6,nome:'Em aberto'}],categorias:[],tags:['.pi']};

// O DaVinci de mentira das três rotas novas (M-1095):
// - `r.um`: a resposta do pedido ([status, corpo], 'cai' = sem resposta); sem ela, o caso volta relido com `r.novo` (o
//   status depois da consulta; sem ele, o mesmo) e a coluna Status passa a ler o mesmo;
// - `r.lote`: a resposta do lote ([status, corpo]); sem ela, a rota não existe (404, a API de antes);
// - `r.jobs`: as respostas do andamento, uma por leitura ([status, corpo]); sem nenhuma, "in_progress".
function rotasNovas(r){
 return ({u,method,f})=>{
  const p=u.pathname;
  const um=p.match(/^\/api\/pedidos-venda\/(\d+)\/atualizar-status$/);
  if(um&&method==='POST'){
   if(r.um==='cai')throw new TypeError('Failed to fetch');
   if(r.um)return resposta(...r.um);
   const n=um[1],c=f.casos[n];if(!c)return resposta(404,{detail:{code:'logistica_not_found'}});
   const antes=c.status||'';
   if(r.novo!==undefined){c.status=r.novo;c.status_lido_em='18/12/2026 10:00';f.logistica[n]={...(f.logistica[n]||{}),status:r.novo};}
   return resposta(200,{numero:n,antes,caso:plain(c)});
  }
  if(p===LOTE&&method==='POST')return r.lote?resposta(...r.lote):resposta(404,{detail:'Not Found'});
  if(p.startsWith(`${LOTE}/`)&&method==='GET'){const x=r.jobs.shift();return x?resposta(...x):resposta(200,{status:'in_progress',resumo:null});}
  return null;
 };
}

async function setup(opts={}){
 const consulta=opts.me!==undefined;
 const dom=new JSDOM(consulta?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html,{url:'http://127.0.0.1:8765/erp?embed=1#orders/store',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,r={um:null,novo:undefined,lote:opts.lote||null,jobs:[]};
 const fx=opts.flex?flexFake({}):null,novas=rotasNovas(r);
 const rotas=async a=>{
  const x=await novas(a);if(x)return x;
  if(consulta){
   if(a.u.pathname==='/api/auth/me')return resposta(200,opts.me);
   if(a.u.pathname==='/api/pedidos-consulta/lista')return resposta(200,{items:a.f.vendas,total:a.f.vendas.length,offset:0,limit:50,situations:{6:'Em aberto'},opcoes:CONSULTA_OPCOES,plataformas_cadastro:a.f.plataformas});
  }
  return fx?fx.rotas(a):null;
 };
 const f=fake({rotas});opts.prepara?.(f);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 // As esperas do acompanhamento (3 s) ficam numa fila que o teste anda com `passo()`; as outras esperas da tela seguem
 // as de verdade. O relógio da tela anda com `adiantar(ms)` (os 5 minutos sem fim).
 const espera=[],setTimeoutDe=w.setTimeout.bind(w),agora=w.Date.now.bind(w.Date);let extra=0;
 w.setTimeout=(fn,ms,...a)=>{if(typeof fn==='function'&&String(fn).includes('pvAtualizarAcompanhar')){espera.push({fn,ms});return 0;}return setTimeoutDe(fn,ms,...a);};
 w.Date.now=()=>agora()+extra;
 w.eval((consulta?code:codeNaPedidos)+';window.__atu={pode:(p,c)=>pvAtualizarStatusPode(p,c),painel:()=>pvPainel,envioHtml:p=>pvEnvioHtml(p),consulta:()=>pvConsulta()};');
 await settle(20);
 if(fx&&opts.flex)opts.flex(fx);
 const e={dom,w,d,f,r,fx,espera};
 e.calls=(p,m)=>f.calls.filter(c=>c.path===p&&(!m||c.method===m));
 e.lotes=()=>e.calls(LOTE,'POST');
 e.jobs=()=>f.calls.filter(c=>c.path.startsWith(`${LOTE}/`)&&c.method==='GET');
 e.passo=async()=>{const x=espera.shift();assert.ok(x,'o acompanhamento marcou a próxima leitura');assert.equal(x.ms,3000,'de 3 em 3 s');x.fn();await settle(20);};
 e.adiantar=ms=>{extra+=ms;};
 e.headers=()=>[...d.querySelectorAll('table.pv-grid thead th:not(.pv-resto)')].map(th=>th.textContent.trim());
 e.row=n=>[...d.querySelectorAll('tr[data-pv-row]')].find(tr=>tr.dataset.pvRow.endsWith('|'+n));
 e.cell=(n,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return e.row(n).children[i];};
 e.panel=()=>d.getElementById('pv-painel');
 e.envio=async n=>{const b=e.cell(n,'Envio').querySelector('button[data-pv-envio]');assert.ok(b,'o Envio do pedido '+n);b.click();await settle(20);};
 e.status=async n=>{const b=e.cell(n,'Status').querySelector('[data-pv-status]');assert.ok(b,'o Status do pedido '+n);b.click();await settle(20);};
 e.botao=()=>d.querySelector('#pv-painel [data-pv-atualizar-status]');
 e.grupo=titulo=>[...d.querySelectorAll('#pv-painel .pv-grupo')].find(g=>g.querySelector('.pv-grupo-titulo')?.textContent===titulo);
 e.rotulos=g=>[...g.querySelectorAll('.pv-rotulo')].map(x=>x.textContent);
 e.atualizar=()=>d.querySelector('[data-pv-refresh]');
 e.notice=()=>{const n=d.getElementById('notice');return n.hidden?'':n.textContent;};
 e.vermelho=()=>d.getElementById('notice').classList.contains('error');
 return e;
}

// ─── Painel "Envio do pedido" ──────────────────────────────────────────────────────────────────────

test('M-1096 painel: "Atualizar status" (pv-botao) closes the group Status na plataforma of the Envio panel, under Lido em or, without it, under the timeline; it is not in the Status panel, without case, for another platform, in the Flex Raio-X nor for who only consults',async()=>{
 const e=await setup(),d=e.d;
 await e.envio(ML);
 const g=e.grupo('Status na plataforma');assert.ok(g);
 const b=e.botao();assert.ok(b,'o botão no painel Envio');
 assert.equal(b.textContent,'Atualizar status');assert.ok(b.classList.contains('pv-botao'));assert.equal(b.disabled,false);assert.equal(b.type,'button');
 assert.equal(b.closest('.pv-grupo'),g);assert.equal(g.lastElementChild,b.parentElement,'no fim do grupo');
 assert.equal(e.rotulos(g).at(-1),'Lido em');
 assert.equal(d.querySelectorAll('#pv-painel [data-pv-atualizar-status]').length,1);
 // Sem Lido em: embaixo da linha do tempo (o caso da Shopee não tem linhas: embaixo do Status).
 e.f.casos['311299'].status_lido_em=null;
 await e.envio(SHOPEE);
 const g2=e.grupo('Status na plataforma');assert.ok(!e.rotulos(g2).includes('Lido em'));
 assert.equal(g2.lastElementChild,e.botao().parentElement);assert.equal(e.rotulos(g2).at(-1),'Status');
 // No painel Status, o mesmo caso: sem o botão.
 await e.status(ML);assert.equal(e.panel().dataset.tipo,'status');assert.ok(e.grupo('Status na plataforma'));assert.equal(e.botao(),null);
 // Sem caso na Logística (a cópia da Temu): sem o botão.
 await e.envio(TEMU);assert.equal(e.panel().dataset.tipo,'envio');assert.match(e.panel().textContent,/A Logística não acompanha este pedido/);assert.equal(e.botao(),null);
 // Outra plataforma (a régua da Logística não conhece): sem o botão.
 e.f.casos['311299'].plataforma='Magalu';
 await e.envio(SHOPEE);assert.ok(e.grupo('Status na plataforma'));assert.equal(e.botao(),null);
 assert.equal(e.f.calls.filter(c=>/atualizar-status/.test(c.path)).length,0,'abrir os painéis não consulta nada');
});

test('M-1096 painel: the platform rule of logistica.vue (Mercado Livre, Shopee, TikTok, Amazon and Temu, any case and spaces); never for who only consults',async()=>{
 const e=await setup();
 const venda=e.f.vendas.find(v=>v.bling_number==='311299'),pode=(plataforma,tipo='envio')=>e.w.__atu.pode({tipo,venda},{plataforma});
 for(const p of ['Mercado Livre','mercadolivre','ML',' Shopee ','TikTok','tik tok','TikTok Shop','Amazon','AMAZON','Temu'])assert.equal(pode(p),true,p);
 for(const p of ['Magalu','Shein','Presencial','',null,'Mercado'])assert.equal(pode(p),false,String(p));
 assert.equal(pode('Shopee','status'),false,'só no painel Envio');
 assert.equal(e.w.__atu.pode({tipo:'envio',venda},null),false,'sem caso');
 assert.equal(e.w.__atu.pode({tipo:'envio',venda:{...venda,bling_number:null}},{plataforma:'Shopee'}),false,'sem o número do sistema não há rota');
 // Quem só consulta: o painel Envio sai sem o grupo do status, e o botão nunca aparece.
 const c=await setup({me:EU_PEDIDOS});
 assert.equal(c.w.__atu.consulta(),true);
 assert.equal(c.w.__atu.pode({tipo:'envio',venda},{plataforma:'Shopee'}),false);
 assert.match(e.w.__atu.envioHtml({tipo:'envio',venda,envio:{modo:'agencia',nome:'Agência',detalhe:null,fonte:'cadastro'},caso:plain(e.f.casos['311299']),estado:'ok'}),/data-pv-atualizar-status/,'o mesmo pedido, com o Pedidos inteiro');
 assert.doesNotMatch(c.w.__atu.envioHtml({tipo:'envio',venda,envio:{modo:'agencia',nome:'Agência',detalhe:null,fonte:'cadastro'},caso:plain(e.f.casos['311299']),estado:'ok'}),/data-pv-atualizar-status/);
 c.atualizar().click();await settle(20);
 assert.equal(c.lotes().length,0);assert.equal(c.f.calls.filter(x=>/atualizar-status/.test(x.path)).length,0);
});

test('M-1096 painel: the Flex Raio-X keeps its own buttons, without "Atualizar status"',async()=>{
 const e=await setup({flex:fx=>{fx.casos[1].pedido_bling='311214';}}),d=e.d;
 e.f.casos['311214']={...plain(e.f.casos['310854']),plataforma:'Mercado Livre'};
 const b=[...d.querySelectorAll('button[data-pv-envio]')].find(x=>x.textContent==='Flex');assert.ok(b);b.click();await settle(20);
 assert.ok(e.panel().querySelector('[data-pv-raio]'),'o Raio-X do Flex');
 assert.equal(e.botao(),null);
});

test('M-1096 painel: the click asks DaVinci for the order (POST with the login), "Consultando…" while it waits; the panel gets the case read again, the Status column reads again and the notice says what changed',async()=>{
 const e=await setup(),d=e.d;
 await e.envio(ML);
 const lidas=e.calls('/api/pedidos-venda/logistica').length;
 e.r.novo='Pago | Entregue';e.f.hold(UM('310854'));
 e.botao().click();await settle();
 assert.equal(e.botao().textContent,'Consultando…');assert.equal(e.botao().disabled,true);
 // Outro clique enquanto espera não pede de novo.
 e.botao().click();await settle();
 assert.deepEqual(e.calls(UM('310854')).map(c=>[c.method,c.credentials,c.body]),[['POST','same-origin',null]]);
 e.f.release(UM('310854'));await settle(20);
 assert.equal(e.botao().textContent,'Atualizar status');assert.equal(e.botao().disabled,false);
 assert.equal(e.notice(),'Status atualizado: Pago | Enviado → Pago | Entregue');assert.equal(e.vermelho(),false);
 const g=e.grupo('Status na plataforma');
 assert.match(g.textContent,/Lido em18\/12\/2026 10:00/);assert.match(g.textContent,/Pago \| Entregue/);
 // A coluna Status da lista se relê (o lote de sempre, com os números da página).
 assert.equal(e.calls('/api/pedidos-venda/logistica').length,lidas+1);
 assert.equal(e.cell(ML,'Status').textContent,'Pago | Entregue');
 assert.equal(e.lotes().length,0,'o botão do painel não pede o lote da barra');
 // O mesmo status: "conferido agora".
 e.botao().click();await settle(20);
 assert.equal(e.notice(),'Status conferido agora: continua Pago | Entregue');
 // Sem chave antes ou depois: "—".
 e.f.casos['310854'].status='';e.r.novo='Enviado';
 e.botao().click();await settle(20);
 assert.equal(e.notice(),'Status atualizado: — → Enviado');
 e.f.casos['310854'].status='';e.r.novo='';
 e.botao().click();await settle(20);
 assert.equal(e.notice(),'Status conferido agora: continua —');
 assert.equal(d.querySelectorAll('#pv-painel [data-pv-atualizar-status]').length,1);
});

test('M-1096 painel: TikTok, Amazon and Temu call the route of the order too (the Temu only stays out of the batch of the bar)',async()=>{
 const e=await setup();
 for(const [plataforma,status] of [['TikTok Shop','AWAITING_COLLECTION'],['Amazon','Shipped'],['Temu','Enviado']]){
  e.f.casos['311299']={...plain(e.f.casos['311299']),plataforma,status};e.r.novo=status;
  // (O clique no Envio do pedido aberto fecha o painel: abre outro antes.)
  await e.envio(ML);await e.envio(SHOPEE);
  assert.ok(e.botao(),plataforma);
  const antes=e.calls(UM('311299')).length;
  e.botao().click();await settle(20);
  assert.equal(e.calls(UM('311299')).length,antes+1,plataforma);
  assert.equal(e.notice(),`Status conferido agora: continua ${status}`);
 }
});

test('M-1096 painel: each refusal in red with its own text (422 of each code, 401, 403, 404, 502, no answer); the panel stays as it was',async()=>{
 const e=await setup();
 await e.envio(ML);
 const SEM='A plataforma deste pedido não tem consulta de status.';
 const casos=[
  [[422,{detail:{code:'logistica_sem_pedido'}}],'O pedido não tem o número da plataforma.'],
  [[422,{detail:{code:'logistica_sem_integracao'}}],'Não achei a conta deste pedido nas integrações.'],
  ...['logistica_nao_ml','logistica_nao_shopee','logistica_nao_tiktok','logistica_nao_amazon','logistica_nao_temu','plataforma_sem_atualizar'].map(code=>[[422,{detail:{code}}],SEM]),
  [[422,{detail:{code:'outro_codigo'}}],'Não foi possível consultar a plataforma agora. Tente de novo.'],
  [[401,{detail:'Not authenticated'}],'Sua sessão terminou. Entre de novo no DaVinci.'],
  [[403,{detail:{code:'erp_sem_acesso'}}],'Sem permissão para atualizar este pedido.'],
  [[404,{detail:{code:'logistica_not_found'}}],'A Logística não acompanha este pedido.'],
  ...['logistica_meli_erro','logistica_shopee_erro','logistica_tiktok_erro','logistica_amazon_erro','logistica_temu_erro'].map(code=>[[502,{detail:{code}}],'Não foi possível consultar a plataforma agora. Tente de novo.']),
  [[500,null],'Não foi possível consultar a plataforma agora. Tente de novo.'],
  [[200,{numero:'310854'}],'Não foi possível consultar a plataforma agora. Tente de novo.'],
  ['cai','Não foi possível consultar a plataforma agora. Tente de novo.'],
 ];
 const status=()=>e.grupo('Status na plataforma').textContent;
 const antes=status();
 for(const [r,texto] of casos){
  e.r.um=r;e.d.getElementById('notice').hidden=true;
  e.botao().click();await settle(20);
  assert.equal(e.notice(),texto,JSON.stringify(r));assert.equal(e.vermelho(),true,JSON.stringify(r));
  assert.equal(e.botao().textContent,'Atualizar status');assert.equal(e.botao().disabled,false);
  assert.equal(status(),antes);
 }
});

// ─── Atualizar da barra ────────────────────────────────────────────────────────────────────────────

const RESUMO={conferidos:3,mudaram:2,falharam:0,temu:0};
const LOTE_OK=[200,{job_id:'j-1',pedidos:3,por_plataforma:{ml:2,shopee:1},temu:0}];

test('M-1096 barra: for who has the whole Pedidos, Atualizar re-reads as always and, at the click, asks the platforms of the page orders (ML, Shopee, TikTok and Amazon; never the Temu); "Atualizando…" and the notice while it runs; every 3 s the job is read; at the end the list and the open panel are read again and the notice says how many',async()=>{
 const e=await setup({lote:LOTE_OK}),b=e.atualizar;
 assert.equal(b().textContent.trim(),'Atualizar');
 assert.equal(b().title,'Ler de novo os pedidos e consultar as plataformas dos pedidos desta página');
 await e.envio(ML);
 const estados=e.calls(STATE).length,casos=e.calls('/api/pedidos-venda/310854/logistica').length;
 b().click();await settle(20);
 assert.deepEqual(e.lotes().map(c=>[c.body,c.credentials]),[[{numeros:['310854','311214','311299']},'same-origin']]);
 assert.equal(e.calls(STATE).length,estados+1,'a lista é relida como sempre');
 assert.equal(b().textContent.trim(),'Atualizando…');assert.equal(b().disabled,false);
 assert.equal(e.notice(),'Consultando as plataformas dos 3 pedidos desta página (Shopee 1, Mercado Livre 2). Leva de 30 segundos a 2 minutos; a lista continua de pé enquanto isso. A Temu fica fora: use o Atualizar status do pedido.');
 assert.equal(e.vermelho(),false);
 // Ainda rodando: lê de novo daqui a 3 s.
 assert.equal(e.jobs().length,0);
 e.r.jobs.push([200,{status:'queued',resumo:null}],[200,{status:'in_progress',resumo:null}],[200,{status:'complete',resumo:RESUMO}]);
 await e.passo();await e.passo();
 assert.equal(e.jobs().length,2);assert.equal(e.jobs()[0].path,`${LOTE}/j-1`);assert.equal(b().textContent.trim(),'Atualizando…');
 await e.passo();
 assert.equal(e.jobs().length,3);assert.equal(e.espera.length,0,'acabou: não lê mais');
 assert.equal(e.calls(STATE).length,estados+2,'no fim a lista é relida');
 assert.equal(e.calls('/api/pedidos-venda/310854/logistica').length,casos+1,'e o painel Envio aberto também');
 assert.equal(e.notice(),'3 pedidos conferidos, 2 mudaram');
 assert.equal(b().textContent.trim(),'Atualizar');
 assert.equal(e.lotes().length,1);
});

test('M-1096 barra: the counts of the notice are the ones DaVinci answered (the team fence is the server\'s), one order and one change in the singular; without Temu on the page, no Temu sentence; TikTok and Amazon by name',async()=>{
 const e=await setup({lote:[200,{job_id:'j-2',pedidos:1,por_plataforma:{tiktok:1,amazon:0},temu:0}],prepara:f=>{
  f.vendas=f.vendas.filter(v=>v.channel!=='temu');
  f.vendas.push({...plain(f.vendas[0]),number:'576-TT',bling_number:'312001',channel:'tiktok',plataforma:'TikTok',store:'tt'},{...plain(f.vendas[0]),number:'701-AMZ',bling_number:'312002',channel:'amazon',plataforma:'Amazon',store:'kia'});
 }});
 e.atualizar().click();await settle(20);
 assert.deepEqual(e.lotes()[0].body,{numeros:['310854','311214','311299','312001','312002']});
 assert.equal(e.notice(),'Consultando as plataformas do pedido desta página (TikTok 1). Leva de 30 segundos a 2 minutos; a lista continua de pé enquanto isso.');
 e.r.jobs.push([200,{status:'complete',resumo:{conferidos:1,mudaram:1,falharam:0,temu:0}}]);
 await e.passo();
 assert.equal(e.notice(),'1 pedido conferido, 1 mudou');
});

test('M-1096 barra: another click while it runs only re-reads the list (no second batch); off the list the tracking stops',async()=>{
 const e=await setup({lote:LOTE_OK}),d=e.d;
 e.atualizar().click();await settle(20);
 const estados=e.calls(STATE).length;
 e.atualizar().click();await settle(20);
 assert.equal(e.lotes().length,1,'sem outro lote');assert.equal(e.calls(STATE).length,estados+1,'a lista é relida');
 assert.equal(e.atualizar().textContent.trim(),'Atualizando…');
 // Fora da lista (outra subaba): a próxima leitura não sai e o lote é esquecido.
 d.querySelector('[data-pv-subaba="manutencao"]').click();await settle(20);
 await e.passo();
 assert.equal(e.jobs().length,0);assert.equal(e.espera.length,0);
 d.querySelector('[data-pv-subaba="pedidos"]').click();await settle(20);
 assert.equal(e.atualizar().textContent.trim(),'Atualizar');
 e.atualizar().click();await settle(20);
 assert.equal(e.lotes().length,2,'de volta à lista, o Atualizar pede de novo');
});

test('M-1096 barra: 5 minutes without the end, or the tracking failing: the list is read again and the notice says it could not follow; 409: "Já está atualizando"',async()=>{
 const e=await setup({lote:LOTE_OK});
 e.atualizar().click();await settle(20);
 e.r.jobs.push([200,{status:'in_progress',resumo:null}]);await e.passo();
 const estados=e.calls(STATE).length;
 e.adiantar(5*60*1000);e.r.jobs.push([200,{status:'in_progress',resumo:null}]);await e.passo();
 assert.equal(e.notice(),'Não foi possível acompanhar a consulta às plataformas; a lista foi relida.');
 assert.equal(e.calls(STATE).length,estados+1);assert.equal(e.espera.length,0);assert.equal(e.atualizar().textContent.trim(),'Atualizar');
 // A leitura do andamento que falha (fora do ar, o job que o DaVinci não conhece, o serviço que falhou).
 for(const resp of [[503,{}],[200,{status:'not_found'}],[200,{status:'failed',resumo:null}]]){
  const f=await setup({lote:LOTE_OK});
  f.atualizar().click();await settle(20);
  f.r.jobs.push(resp);await f.passo();
  assert.equal(f.notice(),'Não foi possível acompanhar a consulta às plataformas; a lista foi relida.',JSON.stringify(resp));
  assert.equal(f.atualizar().textContent.trim(),'Atualizar');
 }
 // O serviço já rodando (a chave do DaVinci ocupada): 409.
 const j=await setup({lote:[409,{detail:{code:'ja_atualizando'}}]});
 j.atualizar().click();await settle(20);
 assert.equal(j.lotes().length,1);assert.equal(j.notice(),'Já está atualizando. Tente daqui a pouco.');
 assert.equal(j.atualizar().textContent.trim(),'Atualizar');assert.equal(j.espera.length,0);
 // O serviço que achou outro rodando (pulado): o mesmo aviso, com a lista relida.
 const p=await setup({lote:LOTE_OK});
 p.atualizar().click();await settle(20);
 p.r.jobs.push([200,{status:'complete',resumo:{pulado_ja_rodando:1}}]);await p.passo();
 assert.equal(p.notice(),'Já está atualizando. Tente daqui a pouco.');
});

test('M-1096 barra: the batch that fails to be asked (the route missing, any error, no answer) shows no notice and goes back to "Atualizar"; a page with nothing to ask (no number, only Temu) asks nothing',async()=>{
 for(const lote of [null,[500,{}],[422,{detail:'muitos'}],[200,{job_id:null,pedidos:0,por_plataforma:{},temu:0}]]){
  const e=await setup({lote});
  e.atualizar().click();await settle(20);
  assert.equal(e.lotes().length,1);assert.equal(e.notice(),'',JSON.stringify(lote));
  assert.equal(e.atualizar().textContent.trim(),'Atualizar');assert.equal(e.espera.length,0);
 }
 const t=await setup({lote:LOTE_OK,prepara:f=>{f.vendas=f.vendas.filter(v=>v.channel==='temu'||!v.bling_number);}});
 t.atualizar().click();await settle(20);
 assert.equal(t.lotes().length,0);assert.equal(t.notice(),'');assert.equal(t.atualizar().textContent.trim(),'Atualizar');
});

test('M-1096 barra: who only consults keeps the Atualizar of before (text and tip), with no batch',async()=>{
 const c=await setup({me:EU_PEDIDOS,lote:LOTE_OK});
 assert.equal(c.atualizar().textContent.trim(),'Atualizar');assert.equal(c.atualizar().title,'Ler de novo os pedidos');
 const lidas=c.calls('/api/pedidos-consulta/lista').length;
 c.atualizar().click();await settle(20);
 assert.equal(c.lotes().length,0);assert.equal(c.calls('/api/pedidos-consulta/lista').length,lidas+1);
 assert.equal(c.atualizar().textContent.trim(),'Atualizar');
});
