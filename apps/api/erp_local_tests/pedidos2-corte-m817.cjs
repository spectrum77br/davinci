// M-817 (12/12/2026, aprovado pelo dono com fotos) — Pedidos › Pedidos: saem os botões "Liberados"/"Em previsão" e a
// ampulheta/o caminhão ao lado do número (a previsão de 11/12); entram na barra, depois de Situação/Envio e antes de
// Data, os filtros rápidos "Corte ▾" (static/pedidos2-corte.js, lido de GET /api/pedidos-venda/cortes, a M-816) e
// "Etiqueta ▾" (Aguardando / Disponível, que era o "Filtrar" da Etiqueta no Layout). Com as telas de verdade do ERP (os
// arquivos na ordem do index.html) num navegador de mentira (jsdom), como o pedidos2.cjs. Nada sai daqui: o fetch
// dublê (pedidos2_dubles.cjs) responde a lista e o Corte. A regra de quais pedidos entram em cada dia é do servidor:
// apps/api/tests/test_pedido_cortes.py.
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
// M-792: a porta da tela abre na subaba de entrada; os testes daqui são da lista: começam na subaba Pedidos.
const codeNaPedidos=code.replace("let pvSubaba=null;","let pvSubaba='pedidos';");
if(codeNaPedidos===code)throw new Error('pedidos2.js: a subaba nasce null (ainda não decidida)');
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=12)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {FORPAPER,VORTAN,fake}=require('./pedidos2_dubles.cjs');

const CORTE_ROTA='/api/pedidos-venda/cortes',LISTA='/api/erp-local/store-sales/lista',CONSULTA_ROTA='/api/pedidos-consulta/lista';
// Os pedidos dos dublês (número do sistema ← o da conta): 311214 ← 2000019863142634 (ML forpaper), 310854 ←
// 2000016301250687 (ML marquezini), 311299 ← 261130KQCTTCRB (Shopee) e 303455 ← PO-029-1 (Temu).
const ML='2000019863142634',KIT='2000016301250687',SHOPEE='261130KQCTTCRB',TEMU='PO-029-1';
// Os dias contam a partir de hoje em Brasília (a tela confere o dia pela hora do servidor, `lido_em`).
const HOJE=new Intl.DateTimeFormat('en-CA',{timeZone:'America/Sao_Paulo',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
const dia=n=>new Date(Date.parse(`${HOJE}T12:00:00Z`)+n*86400000).toISOString().slice(0,10);
const SEMANA=['Dom','Seg','Ter','Qua','Qui','Sex','Sáb'];
const ddmm=d=>`${d.slice(8,10)}/${d.slice(5,7)}`;
const rotulo=d=>`${SEMANA[new Date(`${d}T12:00:00Z`).getUTCDay()]} ${ddmm(d)}`;
// A leitura: dois atrasados (anteontem o 303455 e ontem o 999001, que não está na página), hoje o 311214, amanhã o
// 311299, daqui a 3 dias o 310854; sem corte o 999002 (fora da página).
const leitura=()=>({lido_em:new Date().toISOString(),hoje:HOJE,
 dias:[{dia:dia(-2),pedidos:1,numeros:['303455']},{dia:dia(-1),pedidos:1,numeros:['999001']},{dia:HOJE,pedidos:1,numeros:['311214']},{dia:dia(1),pedidos:1,numeros:['311299']},{dia:dia(3),pedidos:1,numeros:['310854']}],
 sem_corte:{pedidos:1,numeros:['999002']}});
const copia=v=>JSON.parse(JSON.stringify(v));
const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>copia(data),blob:async()=>new Blob(['%PDF'])});
// O Pedidos de consulta (erp_pedidos dos grupos, com o Controle de Estoque "ver") e a aba travada do armazém.
const EU={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true},erp_pedidos:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,colunas:{}};
const TRAVA={pedidos:{ocultas:['cep','chamado','produtos_categoria','total','video_devolucao','video_envio'],sem_layout:true,situacoes:[6,21,15]}};

// `cortes`: o que a rota responde (false = a API de antes, 404 do dublê); f.cortesResp = [status, corpo] troca a
// resposta depois. `me`: atrás do portão do DaVinci, a pessoa (o Pedidos de consulta); sem ele, o administrador.
async function setup(opts={}){
 const consulta=!!opts.me;
 const dom=new JSDOM(consulta?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html,{url:'http://127.0.0.1:8765/erp?embed=1#orders/store',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const rotas=({u,body,f})=>{
  if(!consulta)return null;
  if(u.pathname==='/api/auth/me')return resposta(200,f.me);
  if(u.pathname!==CONSULTA_ROTA)return null;
  const so=Array.isArray(body.numeros)?new Set(body.numeros):null,items=so?f.vendas.filter(v=>so.has(String(v.bling_number))):f.vendas;
  return resposta(200,{items,total:so?items.length:f.total,offset:body.offset,limit:body.limit,situations:{6:'Em aberto',15:'Em andamento',21:'Em digitação'},opcoes:f.opcoes});
 };
 const f=fake({...opts,cortes:opts.cortes===false?null:opts.cortes||leitura(),rotas});
 f.me=opts.me||null;
 f.opcoes={plataformas:[{id:'ml',nome:'Mercado Livre'},{id:'shopee',nome:'Shopee'}],contas:[{channel:'ml',store_id:FORPAPER,nome:'forpaper',plataforma:'Mercado Livre',equipe:'2'},{channel:'shopee',store_id:VORTAN,nome:'vortan',plataforma:'Shopee',equipe:'1'}],
  equipes:['1','2'],situacoes:[{id:6,nome:'Em aberto'},{id:15,nome:'Em andamento'},{id:21,nome:'Em digitação'}],categorias:['Mala','Celular'],tags:['.ci','.pi','.sp']};
 opts.prepara?.(f);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const downloads=[];w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};w.HTMLAnchorElement.prototype.click=function(){downloads.push(this.download);};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 for(const p of opts.hold||[])f.hold(p);
 // O relógio deste navegador de mentira: `adiantar(ms)` soma ao Date.now() das telas.
 const real=w.Date.now.bind(w.Date);let adiantado=0;w.Date.now=()=>real()+adiantado;
 w.eval(codeNaPedidos+';window.__corte={espera:()=>pvLoad.waiting,estado:()=>pvCorte.state,lendo:()=>pvCorte.lendo,conferir:()=>pvCorteConferir(),barrados:()=>erpBarrados.slice(),nivel:()=>erpNivel,carga:()=>pvLoad.error};');
 await settle(14);
 const e={dom,w,d,f,downloads};
 e.adiantar=ms=>{adiantado+=ms;};
 e.calls=p=>f.calls.filter(c=>c.path===p);
 e.listas=()=>e.calls(consulta?CONSULTA_ROTA:LISTA);
 e.ultima=()=>e.listas().at(-1).body;
 e.cortes=()=>e.calls(CORTE_ROTA);
 e.caminhos=()=>[...new Set(f.calls.map(c=>c.path))];
 e.row=n=>[...d.querySelectorAll('tr[data-pv-row]')].find(tr=>tr.dataset.pvRow.endsWith('|'+n));
 e.linhas=()=>[...d.querySelectorAll('tr[data-pv-row]')].map(tr=>tr.dataset.pvRow.split('|').pop());
 e.bar=()=>[...d.querySelectorAll('#pv-bar > .catalog-bar-filter > button, #pv-bar > button')].map(b=>b.textContent.trim());
 e.botao=()=>d.querySelector('[data-pv-menu="corte"]');
 e.caixa=k=>d.querySelector(`[data-pv-corte-dia="${k}"]`);
 // As caixinhas do menu Corte: [chave, texto, marcada].
 e.caixas=()=>[...d.querySelectorAll('[data-pv-corte-dia]')].map(i=>[i.dataset.pvCorteDia,i.closest('label').textContent.trim(),i.checked]);
 e.abrir=async key=>{d.querySelector(`[data-pv-menu="${key}"]`).click();await settle();return d.querySelector(`[data-pv-menu-box="${key}"]`);};
 e.change=(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
 e.marcar=async(k,checked=true)=>{e.change(e.caixa(k),checked);await settle();};
 e.ate=async v=>{const i=d.querySelector('[data-pv-corte-ate]');i.value=v;e.change(i);await settle();};
 e.option=(attr,key,value)=>d.querySelector(`[${attr}="${key}"][value="${value}"]`);
 e.erro=()=>d.querySelector('.lst-erro')?.textContent.trim()||'';
 e.css=el=>w.getComputedStyle(el);
 e.barrados=()=>copia(w.__corte.barrados());
 e.estado=()=>w.__corte.estado();
 // A aba à vista (o jsdom nasce "escondido") e o aviso do navegador de que a pessoa voltou para ela.
 e.voltar=async()=>{Object.defineProperty(d,'hidden',{value:false,configurable:true});d.dispatchEvent(new w.Event('visibilitychange'));await settle();};
 return e;
}
const BARRA=['Plataforma','Contas','Equipes','Situação (1)','Corte','Etiqueta','Data','Layout','Excel','Atualizar'];

test('M-817: the bar has Corte and Etiqueta between Situação and Data; the hourglass/truck and the Liberados/Em previsão buttons are gone; nothing reads the Corte until the menu opens',async()=>{
 const e=await setup(),d=e.d;
 assert.deepEqual(e.bar(),BARRA);
 assert.equal(d.querySelector('[data-pv-prev],[data-pv-prev-filtro],.pv-prev,.pv-prev-botao'),null,'sem ícones e sem os botões da previsão');
 assert.equal(e.cortes().length,0,'quem não usa o Corte não pede nada');
 // O botão: o estilo dos filtros da barra (o mesmo da Situação), a dica diz o que entra.
 const b=e.botao();
 assert.ok(b.classList.contains('catalog-bar-button'));assert.ok(!b.classList.contains('is-filtered'));assert.equal(b.getAttribute('aria-haspopup'),'true');
 assert.match(b.title,/^Pedidos a enviar \(Em aberto, Em digitação e Enviado Etiqueta\) pelo dia do Corte/);
 // O número do pedido ficou só com ele e o copiar.
 assert.deepEqual([...e.row(ML).querySelector('td.pv-numero').querySelectorAll('button,span,svg')].filter(x=>x.matches('[data-pv-prev],.pv-prev')),[]);
});

test('M-817: the Corte menu reads the route once and lists Atrasados (all days before today together), Hoje, each next day as "Seg 14/12 (N)" and Sem corte, with the date field "Tudo até o dia"; nothing marked = no filter',async()=>{
 const e=await setup(),d=e.d;
 const box=await e.abrir('corte');
 assert.equal(e.cortes().length,1);assert.equal(e.cortes()[0].method,'GET');
 assert.deepEqual(e.caixas(),[['atrasados','Atrasados (2)',false],[HOJE,`Hoje ${ddmm(HOJE)} (1)`,false],[dia(1),`${rotulo(dia(1))} (1)`,false],[dia(3),`${rotulo(dia(3))} (1)`,false],['sem','Sem corte (1)',false]]);
 assert.deepEqual([...box.querySelectorAll('.pv-menu-grupo')].map(g=>g.textContent),['Tudo até o dia (inclui os atrasados)','Ou por dia']);
 assert.equal(box.querySelector('[data-pv-corte-ate]').type,'date');
 assert.deepEqual([...box.querySelectorAll('.catalog-bar-menu-head button')].map(x=>x.textContent),['Marcar todas','Limpar']);
 assert.match(box.querySelector('.pv-log-nota').textContent,/junto com a Situação marcada/);
 const antes=e.listas().length;
 // Fechar e abrir de novo dentro do minuto: a mesma leitura.
 d.querySelector('[data-pv-menu="corte"]').click();await settle();await e.abrir('corte');
 assert.equal(e.cortes().length,1);assert.equal(e.listas().length,antes,'abrir o menu não filtra');
 assert.equal('numeros' in e.ultima(),false);
});

test('M-817: the date marks every day up to it, inclusive, and the late ones; the list gets those numbers, only the orders to send and together with Situação; a box touched after the date goes on from what the date marked',async()=>{
 const e=await setup(),d=e.d;
 await e.abrir('corte');
 await e.ate(dia(1));
 assert.equal(e.botao().textContent.trim(),`Corte (até ${ddmm(dia(1))})`);assert.ok(e.botao().classList.contains('is-filtered'));
 assert.deepEqual(e.caixas().map(c=>[c[0],c[2]]),[['atrasados',true],[HOJE,true],[dia(1),true],[dia(3),false],['sem',false]]);
 let b=e.ultima();
 assert.deepEqual(b.numeros,['303455','311214','311299','999001']);
 // Os dois filtros somam: a Situação de fábrica (Em aberto) com o Corte = só os Em aberto desses dias.
 assert.deepEqual(b.situacoes.map(Number),[6]);
 assert.deepEqual(e.linhas().sort(),[ML,SHOPEE,TEMU].sort());
 assert.ok(d.querySelector('[data-pv-menu-box="corte"]'),'o menu não fecha ao escolher');
 // Desmarcar Atrasados depois da data: ficam Hoje e amanhã, como caixinhas.
 await e.marcar('atrasados',false);
 assert.equal(e.botao().textContent.trim(),'Corte (2)');assert.equal(d.querySelector('[data-pv-corte-ate]').value,'');
 assert.deepEqual(e.ultima().numeros,['311214','311299']);
 // Limpar: sem filtro de novo (a Situação fica como estava).
 d.querySelector('[data-pv-corte-limpar]').click();await settle();
 assert.equal(e.botao().textContent.trim(),'Corte');assert.equal('numeros' in e.ultima(),false);assert.deepEqual(e.ultima().situacoes.map(Number),[6]);
});

test('M-817: by day filters by the numbers of the marked boxes; "Marcar todas" is still a filter (only the orders to send); nothing in common = empty list, never the whole list; a Situação out of the orders to send also empties it',async()=>{
 const e=await setup(),d=e.d;
 await e.abrir('corte');
 await e.marcar(dia(3));
 assert.equal(e.botao().textContent.trim(),'Corte (1)');assert.deepEqual(e.ultima().numeros,['310854']);assert.deepEqual(e.linhas(),[KIT]);
 await e.marcar('sem');
 assert.deepEqual(e.ultima().numeros,['310854','999002']);
 // Só o Sem corte: o 999002 não está na página → nenhum pedido.
 await e.marcar(dia(3),false);
 assert.deepEqual(e.ultima().numeros,['999002']);assert.deepEqual(e.linhas(),[]);
 // Marcar todas: todos os dias e o Sem corte, e continua só nos pedidos a enviar.
 d.querySelector('[data-pv-corte-todas]').click();await settle();
 assert.equal(e.botao().textContent.trim(),'Corte (5)');
 assert.deepEqual(e.ultima().numeros,['303455','310854','311214','311299','999001','999002']);assert.deepEqual(e.ultima().situacoes.map(Number),[6]);
 // A Situação só com Em andamento (que já saiu): com o Corte, nada.
 d.querySelector('[data-pv-menu="situacao"]').click();await settle();
 e.change(e.option('data-pv-option','situacao','6'),false);await settle();
 e.change(e.option('data-pv-option','situacao','15'),true);await settle();
 assert.deepEqual(e.ultima().situacoes,[],'Em andamento não é a enviar: a lista vem vazia');
});

test('M-817: with Data on "Dia do envio" (orders that already left) the Corte goes grey with the reason in its tip and what was marked comes off',async()=>{
 const e=await setup({enviados:['311214']}),d=e.d;
 await e.abrir('corte');await e.marcar(HOJE);
 assert.deepEqual(e.ultima().numeros,['311214']);
 d.querySelector('[data-pv-menu="data"]').click();await settle();
 d.querySelector('[data-pv-data-por="envio"]').click();e.change(d.querySelector('[data-pv-data-por="envio"]'),true);await settle();
 const de=d.querySelector('[data-pv-data="de"]');de.value=dia(-1);e.change(de);await settle();await settle();
 const b=e.botao();
 assert.ok(b.disabled);assert.equal(b.textContent.trim(),'Corte');assert.ok(!b.classList.contains('is-filtered'));
 assert.match(b.title,/Apagado agora: a Data está no Dia do envio/);
 assert.equal('numeros' in e.ultima(),false,'o Corte saiu da lista');
 b.click();await settle();assert.equal(d.querySelector('[data-pv-menu-box="corte"]'),null);
 // A Data de volta ao dia da compra: o Corte volta, desmarcado.
 d.querySelector('[data-pv-data-clear]').click();await settle();
 d.querySelector('[data-pv-menu="data"]')?.click();await settle();
 if(!d.querySelector('[data-pv-data-por="compra"]'))d.querySelector('[data-pv-menu="data"]').click();
 d.querySelector('[data-pv-data-por="compra"]').click();e.change(d.querySelector('[data-pv-data-por="compra"]'),true);await settle();
 assert.equal(e.botao().disabled,false);assert.equal(e.botao().textContent.trim(),'Corte');
});

test('M-817: a reading that fails with the filter on warns "Não foi possível ler o Corte agora." with "Tentar de novo" (the list is not asked again without it); Atualizar reads it again; with the menu open, a failure says so inside it',async()=>{
 const e=await setup(),d=e.d;
 await e.abrir('corte');await e.marcar(HOJE);
 e.f.cortesResp=[503,{}];
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.equal(e.cortes().length,2,'o Atualizar lê o Corte de novo');
 assert.match(e.erro(),/^Não foi possível ler o Corte agora\. Tentar de novo$/);
 const antes=e.listas().length;
 await e.voltar();e.adiantar(30000);await e.voltar();
 assert.equal(e.listas().length,antes,'sem o Corte, a lista não é pedida de novo');
 // O menu aberto diz o mesmo (sem pedir de novo dentro do minuto).
 const box=await e.abrir('corte');assert.equal(box.querySelector('.catalog-bar-note').textContent,'Não foi possível ler agora.');assert.equal(e.cortes().length,2);
 e.f.cortesResp=null;
 d.querySelector('[data-pv-retry]').click();await settle();await settle();
 assert.equal(e.cortes().length,3);assert.equal(e.erro(),'');assert.deepEqual(e.ultima().numeros,['311214']);
 // Com o filtro desligado, a falha não atrapalha a lista.
 e.f.cortesResp=[503,{}];e.adiantar(61000);
 await e.abrir('corte');d.querySelector('[data-pv-corte-limpar]').click();await settle();
 assert.equal(e.erro(),'');assert.equal('numeros' in e.ultima(),false);
});

test('M-817: with the filter on the reading is asked again each minute with the tab in view (and when the person comes back to it); the old reading (over 3 min) holds the list until the new one arrives',async()=>{
 const e=await setup(),d=e.d;
 await e.abrir('corte');await e.marcar(HOJE);
 d.querySelector('[data-pv-menu="corte"]').click();await settle();
 await e.voltar();assert.equal(e.cortes().length,1,'dentro do minuto, nada');
 e.adiantar(61000);await e.voltar();
 assert.equal(e.cortes().length,2);
 e.adiantar(200000);
 e.f.hold(CORTE_ROTA);
 const listas=e.listas().length;
 e.w.__corte.conferir();await settle();
 assert.equal(e.cortes().length,3);assert.equal(e.listas().length,listas,'a lista espera a leitura nova');
 // A leitura nova traz mais um pedido para hoje: a lista é pedida de novo com ele (a mesma leitura não pediria).
 e.f.cortes.dias.find(x=>x.dia===HOJE).numeros.push('310854');
 e.f.release(CORTE_ROTA);await settle();await settle();
 assert.equal(e.listas().length,listas+1);assert.deepEqual(e.ultima().numeros,['310854','311214']);
 // Sem o filtro e sem o menu aberto, nada é relido.
 d.querySelector('[data-pv-menu="corte"]').click();await settle();d.querySelector('[data-pv-corte-limpar]').click();await settle();
 d.querySelector('[data-pv-menu="corte"]').click();await settle();
 e.adiantar(120000);await e.voltar();assert.equal(e.cortes().length,3);
});

test('M-817: Excel of the filtered list goes with the Corte numbers',async()=>{
 const e=await setup(),d=e.d;
 await e.abrir('corte');await e.marcar(dia(1));
 d.querySelector('[data-pv-excel]').click();await settle();
 const x=e.calls('/api/erp-local/store-sales/excel').at(-1).body;
 assert.deepEqual(x.numeros,['311299']);assert.deepEqual(x.situacoes.map(Number),[6]);
});

test('M-817: the Etiqueta filter of the bar keeps what is MARKED (nothing or both = no filter), like the other bar filters; the Layout keeps only the box to show the column',async()=>{
 const e=await setup(),d=e.d;
 const box=await e.abrir('etiqueta');
 assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['Aguardando','Disponível']);
 assert.deepEqual([...box.querySelectorAll('.catalog-bar-menu-head button')].map(x=>x.textContent),['Marcar todas','Limpar']);
 assert.equal('etiqueta' in e.ultima(),false);
 e.change(e.option('data-pv-option','etiqueta','aguardando'),true);await settle();
 assert.deepEqual(e.ultima().etiqueta,['aguardando']);
 const botao=d.querySelector('[data-pv-menu="etiqueta"]');assert.equal(botao.textContent.trim(),'Etiqueta (1)');assert.ok(botao.classList.contains('is-filtered'));
 e.change(e.option('data-pv-option','etiqueta','disponivel'),true);await settle();
 assert.equal('etiqueta' in e.ultima(),false,'as duas marcadas = sem filtro');
 d.querySelector('[data-pv-none="etiqueta"]')?.click();await settle();
 assert.equal('etiqueta' in e.ultima(),false);
 // O Layout: a Etiqueta só com a caixinha de mostrar.
 d.querySelector('[data-pv-menu="layout"]').click();await settle();
 assert.ok(d.querySelector('[data-pv-column="etiqueta"]'));assert.equal(d.querySelector('[data-pv-layout-filter="etiqueta"]'),null);
 // Corte e Etiqueta não ficam guardados: recarregar zera.
 assert.doesNotMatch(JSON.stringify(Object.entries(e.w.localStorage)),/corte|"etiqueta":\[/i);
});

test('M-817 consulta: the person (and the locked warehouse tab) gets Corte and Etiqueta in the bar; /cortes is in the screen routes (not barred); the list of the person gets the numbers and the situations together',async()=>{
 const c=await setup({me:EU}),d=c.d;
 assert.equal(c.w.__corte.nivel(),'movimentacao');
 // 17/12/2026 (Eduardo: "se marcar que e para ver e para ver"): o Envio da barra também na consulta (pedidos2.cjs).
 assert.deepEqual(c.bar(),['Plataforma','Contas','Equipes','Situação (1)','Envio','Corte','Etiqueta','Data','Layout','Atualizar']);
 await c.abrir('corte');
 assert.equal(c.cortes().length,1);assert.equal(c.estado(),'ok');assert.deepEqual(c.barrados(),[]);
 await c.marcar(HOJE);
 assert.deepEqual(c.ultima().numeros,['311214']);assert.deepEqual(c.ultima().situacoes.map(Number),[6]);assert.deepEqual(c.linhas(),[ML]);
 d.querySelector('[data-pv-menu="corte"]').click();await settle();
 const box=await c.abrir('etiqueta');c.change(box.querySelector('[data-pv-option="etiqueta"][value="disponivel"]'),true);await settle();
 assert.deepEqual(c.ultima().etiqueta,['disponivel']);
 // A aba travada do armazém (só Em aberto, Em digitação e Em andamento; sem Layout): Corte e Etiqueta também.
 const a=await setup({me:{...EU,permissions:{controle_estoque:{view:true,edit:true}},colunas:TRAVA}});
 const barra=a.bar();
 // 17/12/2026: depois da Situação, o Envio (a coluna Envio é das de trabalho do armazém); depois dele, o Corte.
 assert.ok(barra.indexOf('Envio')===barra.findIndex(t=>t.startsWith('Situação'))+1,JSON.stringify(barra));
 assert.ok(barra.indexOf('Corte')===barra.indexOf('Envio')+1,JSON.stringify(barra));
 assert.equal(barra[barra.indexOf('Corte')+1],'Etiqueta');assert.equal(barra[barra.indexOf('Etiqueta')+1],'Data');
 await a.abrir('corte');assert.equal(a.estado(),'ok');assert.deepEqual(a.barrados(),[]);
 await a.marcar('atrasados');
 // O armazém lê Em aberto, Em digitação e Em andamento; com o Corte, só as a enviar delas.
 assert.deepEqual(a.ultima().numeros,['303455','999001']);
 assert.ok(a.ultima().situacoes.every(s=>[6,21,83965].includes(Number(s))),JSON.stringify(a.ultima().situacoes));
});

test('M-817: a group without the Corte column (Cadastros › Usuários grupos) does not see the Corte filter nor reads it; without the Etiqueta column, no Etiqueta filter; the admin always has both',async()=>{
 const fechada={pedidos:{ocultas:['corte','etiqueta']}};
 const c=await setup({me:{...EU,colunas:fechada}});
 assert.deepEqual(c.bar(),['Plataforma','Contas','Equipes','Situação (1)','Envio','Data','Layout','Atualizar']);
 assert.equal(c.d.querySelector('[data-pv-menu="corte"],[data-pv-menu="etiqueta"]'),null);
 await c.voltar();c.adiantar(120000);await c.voltar();
 assert.equal(c.cortes().length,0);
 assert.equal('etiqueta' in c.ultima(),false);
 const so={pedidos:{ocultas:['corte']}};
 const s=await setup({me:{...EU,colunas:so}});
 assert.deepEqual(s.bar(),['Plataforma','Contas','Equipes','Situação (1)','Envio','Etiqueta','Data','Layout','Atualizar']);
});

test('M-817: the API without the route yet (404) — the menu says it could not read, Marcar todas turns nothing on, the list works as before',async()=>{
 const e=await setup({cortes:false}),d=e.d;
 const box=await e.abrir('corte');
 assert.equal(box.querySelector('.catalog-bar-note').textContent,'Não foi possível ler agora.');
 assert.equal(e.caixas().length,0);
 d.querySelector('[data-pv-corte-todas]').click();await settle();
 assert.equal(e.botao().textContent.trim(),'Corte');assert.equal('numeros' in e.ultima(),false);assert.equal(e.erro(),'');
});

// Revisão de 13/12: a releitura de fundo não esmaece a lista; o dia marcado que some continua à vista; a leitura presa
// não prende a lista (o Atualizar pede outra); o Excel com a leitura velha pede a nova.
test('M-817 (review): the background re-read with a reading still valid does not hold nor dim the list; a marked day that left the reading stays in the menu as (0); Atualizar unsticks a stuck reading; Excel with an old reading asks a new one',async()=>{
 const e=await setup(),d=e.d;
 await e.abrir('corte');await e.marcar(dia(1));
 d.querySelector('[data-pv-menu="corte"]').click();await settle();
 // 1) Mais de um minuto depois, um desenho qualquer (o Layout) pede a leitura de fundo; a lista não espera por ela.
 e.adiantar(65000);e.f.hold(CORTE_ROTA);
 d.querySelector('[data-pv-menu="layout"]').click();await settle();
 d.querySelector('[data-pv-menu="layout"]').click();await settle();
 assert.equal(e.w.__corte.espera(),false);assert.equal(d.querySelector('section.pv-list.is-loading'),null);
 // 2) A leitura nova chega sem o dia marcado (os pedidos dele saíram): o dia continua no menu, marcado, com (0).
 e.f.cortes.dias=e.f.cortes.dias.filter(x=>x.dia!==dia(1));
 e.f.release(CORTE_ROTA);await settle();await settle();
 assert.equal(e.w.__corte.espera(),false);assert.equal(d.querySelector('section.pv-list.is-loading'),null,'a lista não fica esmaecida');
 assert.deepEqual(e.ultima().numeros,[],'nada daquele dia: lista vazia, nunca a lista inteira');
 await e.abrir('corte');
 assert.deepEqual(e.caixas().find(c=>c[0]===dia(1)),[dia(1),`${rotulo(dia(1))} (0)`,true]);
 assert.equal(e.botao().textContent.trim(),'Corte (1)');
 await e.marcar(dia(1),false);
 assert.equal(e.caixas().find(c=>c[0]===dia(1)),undefined,'desmarcado, sai do menu');assert.equal(e.botao().textContent.trim(),'Corte');
 // 3) Leitura presa com a lista esperando (a leitura venceu): o Atualizar pede outra.
 await e.marcar(HOJE);d.querySelector('[data-pv-menu="corte"]').click();await settle();
 e.adiantar(200000);e.f.hold(CORTE_ROTA);
 const n=e.cortes().length;
 await e.voltar();
 assert.equal(e.cortes().length,n+1);assert.equal(e.w.__corte.espera(),true,'a leitura venceu: a lista espera a nova');
 d.querySelector('[data-pv-refresh]').click();await settle();
 assert.equal(e.cortes().length,n+2,'o Atualizar pede outra leitura');
 e.f.release(CORTE_ROTA);await settle();await settle();
 assert.equal(e.w.__corte.espera(),false);assert.deepEqual(e.ultima().numeros,['311214']);
 // 4) O Excel com a leitura velha avisa e pede a nova.
 e.adiantar(200000);
 const m=e.cortes().length;
 d.querySelector('[data-pv-excel]').click();await settle();
 assert.equal(d.getElementById('notice').textContent,'Lendo o Corte; tente de novo em instantes.');
 assert.equal(e.cortes().length,m+1);
 d.querySelector('[data-pv-excel]').click();await settle();
 assert.deepEqual(e.calls('/api/erp-local/store-sales/excel').at(-1).body.numeros,['311214']);
});
