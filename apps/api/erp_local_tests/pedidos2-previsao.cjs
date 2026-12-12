// 11/12/2026 (Eduardo) — Pedidos: a ampulheta ("em previsão") e o caminhão ("liberado") ao lado do número do
// pedido, os botões "Liberados (N)" e "Em previsão (N)" da barra e o filtro deles (static/pedidos2-previsao.js),
// com as telas de verdade do ERP (os arquivos na ordem do index.html) num navegador de mentira (jsdom), como o
// pedidos2.cjs. Nada sai daqui: o fetch dublê (pedidos2_dubles.cjs) responde o resto e, pela opção `rotas`, a
// leitura GET /api/pedidos-venda/previsao no formato de apps/api/app/routers/pedido_previsao.py. A regra que
// escolhe o grupo de cada pedido é do servidor: apps/api/tests/test_pedido_previsao.py.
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
// M-792 (11/12/2026): a tela Pedidos abre na subaba de ENTRADA (o Gerente; sem ele, a 1ª que a pessoa vê). Os testes
// deste arquivo são da LISTA da Pedidos: ela já começa na subaba Pedidos, como se a pessoa tivesse clicado nela
// (o mesmo de pedidos2.cjs e flex.cjs).
const codeNaPedidos=code.replace("let pvSubaba=null;","let pvSubaba='pedidos';");
if(codeNaPedidos===code)throw new Error('pedidos2.js: a subaba nasce null (ainda não decidida)');
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=10)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {FORPAPER,VORTAN,fake}=require('./pedidos2_dubles.cjs');

const PREV_ROTA='/api/pedidos-venda/previsao',LISTA='/api/erp-local/store-sales/lista',CONSULTA_ROTA='/api/pedidos-consulta/lista',EXP_ROTA='/api/pedidos-venda/expedicao';
const MIN=60000;
// Os pedidos dos dublês (número do sistema ← o da conta): 311214 ← 2000019863142634 (ML forpaper, Em aberto),
// 310854 ← 2000016301250687 (ML marquezini, Em aberto), 311299 ← 261130KQCTTCRB (Shopee, Em aberto), 303455 ←
// PO-029-1 (Temu, Em andamento) e 2611SEMNUMERO (ainda sem pedido no sistema).
const ML='2000019863142634',KIT='2000016301250687',SHOPEE='261130KQCTTCRB',TEMU='PO-029-1',SEM='2611SEMNUMERO';
// A leitura das 11:00 de 11/12/2026 em Brasília (14:00 UTC): o 311214 liberado com prazo hoje 15:00; o 311299
// (Shopee) liberado com prazo 12/12 23:59; o 310854 segurado pelo Mercado Livre até 14/12; e o 303455, que o
// DaVinci ainda acha Em aberto (a situação dele atrasa) mas a lista já mostra Em andamento.
const PREVISAO={lido_em:'2026-12-11T14:00:00+00:00',sem_icone:2,
 grupos:[{chave:'liberado',pedidos:3,numeros:['303455','311214','311299']},{chave:'previsao',pedidos:1,numeros:['310854']}],
 itens:{'311214':{grupo:'liberado',prazo:'2026-12-11T18:00:00+00:00'},'311299':{grupo:'liberado',prazo:'2026-12-13T02:59:00+00:00'},
  '303455':{grupo:'liberado',prazo:'2026-12-11T18:00:00+00:00'},'310854':{grupo:'previsao',prazo:'2026-12-14T18:00:00+00:00'}}};
const DICA_ML='Liberado para enviar: despachar até 11/12 15:00',DICA_SHOPEE='Liberado para enviar: despachar até 12/12 23:59',DICA_KIT='Em previsão: despachar até 14/12';
const copia=v=>JSON.parse(JSON.stringify(v));
const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>copia(data),blob:async()=>new Blob(['%PDF'])});

// `previsao`: o que a rota responde (false = a API de antes, 404 do dublê); f.previsaoResp = [status, corpo] troca a
// resposta depois. `me`: atrás do portão do DaVinci, a pessoa (o Pedidos de consulta); sem ele, o administrador.
async function setup(opts={}){
 const consulta=!!opts.me;
 const dom=new JSDOM(consulta?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html,{url:'http://127.0.0.1:8765/erp?embed=1#orders/store',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const rotas=({u,body,f})=>{
  if(u.pathname===PREV_ROTA)return f.previsaoResp?resposta(...f.previsaoResp):f.previsao?resposta(200,f.previsao):null;
  if(!consulta)return null;
  if(u.pathname==='/api/auth/me')return resposta(200,f.me);
  if(u.pathname!==CONSULTA_ROTA)return null;
  return resposta(200,{items:f.vendas,total:f.total,offset:body.offset,limit:body.limit,situations:{6:'Em aberto',15:'Em andamento',21:'Em digitação'},opcoes:f.opcoes});
 };
 const f=fake({...opts,rotas});
 f.previsao=opts.previsao===false?null:copia(opts.previsao||PREVISAO);f.previsaoResp=null;f.me=opts.me||null;
 f.opcoes={plataformas:[{id:'ml',nome:'Mercado Livre'},{id:'shopee',nome:'Shopee'}],contas:[{channel:'ml',store_id:FORPAPER,nome:'forpaper',plataforma:'Mercado Livre',equipe:'2'},{channel:'shopee',store_id:VORTAN,nome:'vortan',plataforma:'Shopee',equipe:'1'}],
  equipes:['1','2'],situacoes:[{id:6,nome:'Em aberto'},{id:15,nome:'Em andamento'},{id:21,nome:'Em digitação'}],categorias:['Mala','Celular'],tags:['.ci','.pi','.sp']};
 opts.prepara?.(f);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};w.HTMLAnchorElement.prototype.click=function(){};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 for(const p of opts.hold||[])f.hold(p);
 // O relógio deste navegador de mentira: `adiantar(ms)` soma ao Date.now() das telas.
 const real=w.Date.now.bind(w.Date);let adiantado=0;w.Date.now=()=>real()+adiantado;
 w.eval((opts.entrada?code:codeNaPedidos)+';window.__prev={filtro:()=>pvPrevFiltro,estado:()=>pvPrev.state,lendo:()=>pvPrev.lendo,desenhar:()=>pvRender(),conferir:()=>pvPrevConferir(),barrados:()=>erpBarrados.slice(),nivel:()=>erpNivel,carga:()=>pvLoad.error};');
 await settle(14);
 const e={dom,w,d,f};
 e.adiantar=ms=>{adiantado+=ms;};
 e.calls=p=>f.calls.filter(c=>c.path===p);
 e.listas=()=>e.calls(consulta?CONSULTA_ROTA:LISTA);
 e.ultima=()=>e.listas().at(-1).body;
 e.previsoes=()=>e.calls(PREV_ROTA);
 e.caminhos=()=>[...new Set(f.calls.map(c=>c.path))];
 e.row=n=>[...d.querySelectorAll('tr[data-pv-row]')].find(tr=>tr.dataset.pvRow.endsWith('|'+n));
 // O ícone do pedido: [grupo, dica] ou null. Sempre dentro da célula fixa do número.
 e.icone=n=>{const i=e.row(n).querySelector('td.pv-numero .pv-pedido [data-pv-prev]');return i?[i.dataset.pvPrev,i.getAttribute('title')]:null;};
 e.icones=()=>Object.fromEntries([...d.querySelectorAll('tr[data-pv-row]')].map(tr=>[tr.dataset.pvRow.split('|').pop(),tr.querySelector('[data-pv-prev]')?.dataset.pvPrev||null]));
 e.bar=()=>[...d.querySelectorAll('#pv-bar > .catalog-bar-filter > button, #pv-bar > button')].map(b=>b.textContent.trim());
 e.botao=k=>d.querySelector(`#pv-bar > [data-pv-prev-filtro="${k}"]`);
 e.botoes=()=>[...d.querySelectorAll('[data-pv-prev-filtro]')].map(b=>[b.textContent.trim(),b.getAttribute('aria-pressed'),b.classList.contains('is-filtered')]);
 // O clique da pessoa: o navegador põe o foco no botão antes.
 e.ligar=async k=>{e.botao(k).focus();e.botao(k).click();await settle();};
 e.menu=key=>{d.querySelector(`[data-pv-menu="${key}"]`).click();return d.querySelector(`[data-pv-menu-box="${key}"]`);};
 e.change=(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
 e.option=(attr,key,value)=>d.querySelector(`[${attr}="${key}"][value="${value}"]`);
 e.css=el=>w.getComputedStyle(el);
 e.erro=()=>d.querySelector('.lst-erro')?.textContent.trim()||'';
 e.prev=w.__prev;
 e.barrados=()=>copia(w.__prev.barrados());
 // A aba à vista (o jsdom nasce "escondido") e o aviso do navegador de que a pessoa voltou para ela.
 e.voltar=async()=>{Object.defineProperty(d,'hidden',{value:false,configurable:true});d.dispatchEvent(new w.Event('visibilitychange'));await settle();};
 return e;
}
const TODOS={[ML]:'liberado',[KIT]:'previsao',[SHOPEE]:'liberado',[TEMU]:null,[SEM]:null};
const NENHUM={[ML]:null,[KIT]:null,[SHOPEE]:null,[TEMU]:null,[SEM]:null};
const BARRA=['Plataforma','Contas','Equipes','Situação (1)','Data','Layout','Excel','Atualizar'];
const BARRA_COM=['Plataforma','Contas','Equipes','Situação (1)','Liberados (3)','Em previsão (1)','Data','Layout','Excel','Atualizar'];
// O Pedidos de consulta (erp_pedidos dos grupos, com o Controle de Estoque "ver") e a aba travada do armazém.
const EU={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true},erp_pedidos:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,colunas:{}};
const TRAVA={pedidos:{ocultas:['cep','chamado','produtos_categoria','total','video_devolucao','video_envio'],sem_layout:true,situacoes:[6,21,15]}};

test('the hourglass (em previsão) and the truck (liberado) sit beside the order number, right after the copy button (which stays glued to the number, M-785), only on the orders the reading brings and the list shows as Em aberto; the tip says the deadline in Brasília; the reading is one GET with the person\'s session',async()=>{
 const e=await setup(),d=e.d;
 assert.deepEqual(e.previsoes().map(c=>[c.method,c.credentials,c.body]),[['GET','same-origin',null]],'uma leitura só, junto com a lista e o estado');
 assert.deepEqual(e.icone(ML),['liberado',DICA_ML]);
 assert.deepEqual(e.icone(SHOPEE),['liberado',DICA_SHOPEE],'o prazo é o de Brasília (02:59 UTC de 13/12 = 23:59 de 12/12)');
 assert.deepEqual(e.icone(KIT),['previsao',DICA_KIT],'na previsão só o dia');
 // Sem dado, nada: a venda sem pedido no sistema e a que a lista já mostra em outra situação (o DaVinci atrasa).
 assert.equal(e.icone(SEM),null);assert.equal(e.icone(TEMU),null,'Em andamento na lista: sem caminhão');
 assert.deepEqual(e.icones(),TODOS);
 // O lugar: dentro do número fixo, logo depois do copiar; um por pedido. O copiar continua colado no número em todas
 // as linhas, com ou sem ícone (M-785: os botões de copiar um embaixo do outro), e os ícones ficam em fila depois dele.
 for(const n of [ML,KIT,SHOPEE]){
  const partes=[...e.row(n).querySelector('.pv-pedido').children].map(x=>x.matches('[data-pv-prev]')?'icone':x.matches('.pv-copiar')?'copiar':'numero');
  assert.deepEqual(partes,['numero','copiar','icone'],n);
 }
 for(const tr of d.querySelectorAll('tr[data-pv-row]')){const num=tr.querySelector('.pv-pedido>.pv-num'),copiar=tr.querySelector('.pv-pedido>.pv-copiar');if(copiar)assert.equal(num.nextElementSibling,copiar,'o copiar logo depois do número (M-785)');}
 const ampulheta=e.row(KIT).querySelector('[data-pv-prev]'),caminhao=e.row(ML).querySelector('[data-pv-prev]');
 assert.equal(ampulheta.getAttribute('role'),'img');assert.equal(ampulheta.getAttribute('aria-label'),DICA_KIT);
 assert.ok(ampulheta.querySelector('svg')&&caminhao.querySelector('svg circle'),'ampulheta e caminhão (com rodas) em desenho');
 assert.notEqual(ampulheta.innerHTML,caminhao.innerHTML);
 assert.equal(e.css(ampulheta).color,'rgb(217, 119, 6)','âmbar');assert.equal(e.css(caminhao).color,'rgb(22, 163, 74)','verde');
 // O clique no número continua abrindo o resumo e o copiar continua copiando: o ícone não é botão.
 assert.equal(ampulheta.closest('button'),null);assert.ok(e.row(KIT).querySelector('[data-pv-resumo]'));assert.ok(e.row(KIT).querySelector('.pv-copiar[data-copy]'));
 // Um prazo que não é data, um grupo desconhecido: sem ícone (nunca um desenho sem dado).
 const torto=await setup({previsao:{...PREVISAO,itens:{'311214':{grupo:'liberado',prazo:'amanhã'},'310854':{grupo:'outro',prazo:'2026-12-14T18:00:00+00:00'},'311299':{grupo:'liberado'}}}});
 assert.deepEqual(torto.icones(),NENHUM);
});

test('the bar gains "Liberados (N)" and "Em previsão (N)" with the server count, between the filters and Data; turning one on sends the group numbers and Em aberto in the list body, together with the other filters; turning it off (or touching Situação) goes back',async()=>{
 const e=await setup({flex:true}),d=e.d;
 assert.deepEqual(e.bar(),['Plataforma','Contas','Equipes','Situação (1)','Envio','Liberados (3)','Em previsão (1)','Data','Layout','Excel','Atualizar']);
 assert.deepEqual(e.botoes(),[['Liberados (3)','false',false],['Em previsão (1)','false',false]]);
 assert.match(e.botao('liberado').title,/já liberou para enviar/);assert.match(e.botao('previsao').title,/Mercado Livre ainda segura/);
 assert.match(e.botao('liberado').title,/Fora dos dois números: 2 pedidos Em aberto sem ícone \(sem prazo da plataforma, como Magalu e Temu; prazo vencido há mais de 2 dias; ou Mercado Livre com o prazo em dia futuro e sem a agenda do envio\)\.$/,'o que ficou de fora é dito');
 assert.ok(e.botao('liberado').querySelector('svg')&&e.botao('previsao').querySelector('svg'));
 const antes={situacoes:[6],offset:0,limit:50};
 assert.deepEqual(e.ultima(),antes);const lidas=e.listas().length;
 // Ligar "Em previsão": os números do grupo e a situação Em aberto; uma leitura da lista, da 1ª página.
 await e.ligar('previsao');
 assert.equal(e.prev.filtro(),'previsao');
 assert.deepEqual(e.ultima(),{numeros:['310854'],situacoes:[6],offset:0,limit:50});
 assert.equal(e.listas().length,lidas+1);
 assert.deepEqual(e.botoes(),[['Liberados (3)','false',false],['Em previsão (1)','true',true]]);
 assert.match(e.botao('previsao').title,/Ligado: a lista mostra só os Em aberto deste grupo/);
 assert.equal(d.activeElement,e.botao('previsao'),'o foco fica no botão depois do desenho');
 assert.equal(e.previsoes().length,1,'ligar não lê a previsão de novo');
 // O outro botão troca (um de cada vez).
 await e.ligar('liberado');
 assert.deepEqual(e.ultima(),{numeros:['303455','311214','311299'],situacoes:[6],offset:0,limit:50});
 assert.deepEqual(e.botoes().map(b=>b[1]),['true','false']);
 // Junto com os outros filtros: Plataforma e Data vão no mesmo corpo.
 e.menu('plataforma');e.change(e.option('data-pv-option','plataforma','ml'),true);await settle();
 assert.deepEqual(e.ultima(),{plataformas:['ml'],numeros:['303455','311214','311299'],situacoes:[6],offset:0,limit:50});
 e.menu('data');const de=d.querySelector('[data-pv-data="de"]');de.value='2026-12-01';e.change(de);await settle();
 assert.deepEqual(e.ultima(),{plataformas:['ml'],numeros:['303455','311214','311299'],situacoes:[6],data_de:'2026-12-01',offset:0,limit:50});
 d.querySelector('[data-pv-data-clear]').click();await settle();
 e.menu('plataforma');e.change(e.option('data-pv-option','plataforma','ml'),false);await settle();
 // Com o Envio: um modo marcado cruza os números; com a Agência ("todos menos") o numeros_fora continua indo.
 e.menu('envio');e.change(e.option('data-pv-option','envio','flex'),true);await settle();
 assert.deepEqual(e.ultima(),{numeros:['311214'],situacoes:[6],offset:0,limit:50},'só os que estão nos dois (Flex: 310854 e 311214)');
 e.change(e.option('data-pv-option','envio','flex'),false);e.change(e.option('data-pv-option','envio','agencia'),true);await settle();
 assert.deepEqual(e.ultima(),{numeros_fora:['310854','311214','311299'],numeros:['303455','311214','311299'],situacoes:[6],offset:0,limit:50});
 e.change(e.option('data-pv-option','envio','agencia'),false);await settle();
 // Com a Logística (Layout › Filtrar): só os que estão nos dois, e a situação fica Em aberto.
 d.querySelector('[data-pv-menu="layout"]').click();d.querySelector('[data-pv-layout-filter="logistica"]').click();
 e.change(e.option('data-pv-lvalue','logistica','monitorar'),true);await settle();
 assert.deepEqual(e.ultima(),{numeros:['311214'],situacoes:[6],offset:0,limit:50});
 e.change(e.option('data-pv-lvalue','logistica','monitorar'),false);await settle();
 d.querySelector('[data-pv-menu="layout"]').click();await settle();
 // Desligar volta ao que era.
 await e.ligar('liberado');
 assert.equal(e.prev.filtro(),'');assert.deepEqual(e.ultima(),antes);
 assert.deepEqual(e.botoes(),[['Liberados (3)','false',false],['Em previsão (1)','false',false]]);
 // Mexer na Situação com o botão ligado desliga o botão: vale a Situação que a pessoa marcou (uma leitura só).
 await e.ligar('previsao');const n=e.listas().length;
 e.menu('situacao');e.change(e.option('data-pv-option','situacao','21'),true);await settle();
 assert.equal(e.prev.filtro(),'');assert.equal(e.listas().length,n+1);
 assert.deepEqual(e.ultima(),{situacoes:[6,21],offset:0,limit:50});
 await e.ligar('previsao');
 assert.deepEqual(e.ultima(),{numeros:['310854'],situacoes:[6],offset:0,limit:50},'ligado de novo, só Em aberto (o menu fica como estava)');
 if(!d.querySelector('[data-pv-menu-box="situacao"]'))e.menu('situacao');
 d.querySelector('[data-pv-none="situacao"]').click();await settle();
 assert.equal(e.prev.filtro(),'');assert.deepEqual(e.ultima(),{offset:0,limit:50});
});

// 11/12/2026: a Data ganhou o "Dia do envio" (pedidos2.js, pvPorEnvio). Ele lista só pedidos que já saíram; os dos dois
// botões são Em aberto (ainda não saíram): juntos, a lista viria sempre vazia, sem dizer por quê.
test('with Data on "Dia do envio" and a period, the two buttons go grey (count kept, the tip says why) and the one on turns off, so the list is the shipped one and never an empty list without reason; back to Dia da compra, or Data cleared, they work again — admin and consulta',async()=>{
 const ENVIADOS=['311299','310854'];
 const e=await setup({enviados:ENVIADOS}),d=e.d;
 await e.ligar('previsao');
 assert.deepEqual(e.ultima(),{numeros:['310854'],situacoes:[6],offset:0,limit:50});
 // "Dia do envio" sem De nem Até não filtra nada: o botão segue ligado.
 e.menu('data');
 const por=k=>d.querySelector(`[data-pv-data-por="${k}"]`);
 e.change(por('envio'),true);await settle();
 assert.equal(e.prev.filtro(),'previsao');assert.equal(e.botao('previsao').disabled,false);
 // Com o De: a lista é a dos enviados no período (sem os números do botão), e os dois botões ficam apagados.
 const n=e.listas().length;
 const de=d.querySelector('[data-pv-data="de"]');de.value='2026-12-01';e.change(de);await settle(20);
 assert.equal(e.prev.filtro(),'');
 assert.equal(e.listas().length,n+1,'uma leitura só');
 assert.deepEqual(e.ultima(),{situacoes:[6],enviados:ENVIADOS,offset:0,limit:50});
 assert.deepEqual(e.botoes(),[['Liberados (3)','false',false],['Em previsão (1)','false',false]],'o número continua à vista');
 for(const k of ['liberado','previsao']){
  assert.equal(e.botao(k).disabled,true,k);
  assert.match(e.botao(k).title,/Apagado agora: a Data está no Dia do envio, que mostra só os pedidos que já saíram, e estes ainda estão Em aberto\. Para usar, volte a Data para Dia da compra ou limpe a Data\./,k);
 }
 assert.equal(e.css(e.botao('previsao')).opacity,'0.5','apagado como os outros botões desligados da barra');
 // Clicar no apagado não liga nada (nem pelo código).
 e.botao('liberado').click();await settle();e.w.eval('pvPrevAlternar("liberado")');await settle();
 assert.equal(e.prev.filtro(),'');assert.equal(e.listas().length,n+1);
 assert.equal(e.icone(KIT)[0],'previsao','os ícones ao lado do número continuam');
 // De volta ao Dia da compra: os botões voltam, desligados; ligar junta com o período da compra.
 if(!d.querySelector('[data-pv-menu-box="data"]'))e.menu('data');
 e.change(por('compra'),true);await settle();
 assert.equal(e.botao('previsao').disabled,false);assert.equal(e.prev.filtro(),'');
 assert.deepEqual(e.ultima(),{situacoes:[6],data_de:'2026-12-01',offset:0,limit:50});
 await e.ligar('previsao');
 assert.deepEqual(e.ultima(),{numeros:['310854'],situacoes:[6],data_de:'2026-12-01',offset:0,limit:50});
 // Ligado, e a pessoa passa a Data para o Dia do envio (o De já está lá): desliga na mesma leitura.
 if(!d.querySelector('[data-pv-menu-box="data"]'))e.menu('data');
 const m=e.listas().length;
 e.change(por('envio'),true);await settle(20);
 assert.equal(e.prev.filtro(),'');assert.equal(e.listas().length,m+1);
 assert.deepEqual(e.ultima(),{situacoes:[6],enviados:ENVIADOS,offset:0,limit:50});
 // Limpar a Data: os botões voltam (o "Dia do envio" sem período não filtra).
 d.querySelector('[data-pv-data-clear]').click();await settle();
 assert.equal(e.botao('previsao').disabled,false);
 await e.ligar('liberado');
 assert.deepEqual(e.ultima(),{numeros:['303455','311214','311299'],situacoes:[6],offset:0,limit:50});
 // Quem consulta: o mesmo (o servidor troca o período do envio; o corpo leva data_por e nunca os números do botão).
 const c=await setup({me:EU});
 await c.ligar('previsao');
 assert.deepEqual(c.ultima(),{numeros:['310854'],situacoes:[6],offset:0,limit:50});
 c.menu('data');c.change(c.d.querySelector('[data-pv-data-por="envio"]'),true);await settle();
 const cde=c.d.querySelector('[data-pv-data="de"]');cde.value='2026-12-01';c.change(cde);await settle(20);
 assert.equal(c.prev.filtro(),'');
 assert.deepEqual(c.ultima(),{situacoes:[6],data_de:'2026-12-01',data_por:'envio',offset:0,limit:50});
 assert.equal(c.botao('previsao').disabled,true);assert.deepEqual(c.barrados(),[]);
});

test('an empty group shows (0) and lists nothing (numeros: []), never everything; the Excel takes the same filter',async()=>{
 const vazio={...PREVISAO,sem_icone:0,grupos:[{chave:'liberado',pedidos:3,numeros:['303455','311214','311299']},{chave:'previsao',pedidos:0,numeros:[]}],itens:{'311214':PREVISAO.itens['311214']}};
 const e=await setup({previsao:vazio});
 assert.deepEqual(e.botoes().map(b=>b[0]),['Liberados (3)','Em previsão (0)']);
 assert.doesNotMatch(e.botao('liberado').title,/Fora dos dois números/);
 await e.ligar('previsao');
 assert.deepEqual(e.ultima(),{numeros:[],situacoes:[6],offset:0,limit:50});
 e.d.querySelector('[data-pv-excel]').click();await settle();
 const excel=e.calls('/api/erp-local/store-sales/excel').at(-1).body;
 assert.deepEqual([excel.numeros,excel.situacoes],[[],[6]]);
});

test('with the route failing or missing (the API of before) the screen is the one of today: no icon, no button, no error; it works again by itself when the route answers',async()=>{
 for(const prepara of [f=>{f.previsao=null;},f=>{f.previsaoResp=[500,{}];},f=>{f.previsaoResp=[403,{detail:{code:'erp_sem_acesso'}}];},f=>{f.previsaoResp=[200,{grupos:'x'}];},f=>{f.previsaoResp=[200,{...PREVISAO,lido_em:'ontem'}];},f=>{f.previsaoResp=[200,null];}]){
  const e=await setup({prepara});
  assert.equal(e.previsoes().length,1);assert.equal(e.prev.estado(),'erro');
  assert.deepEqual(e.icones(),NENHUM);assert.deepEqual(e.botoes(),[]);assert.deepEqual(e.bar(),BARRA);
  assert.equal(e.erro(),'');assert.equal(e.d.getElementById('notice').textContent,'');
  assert.equal(e.d.querySelectorAll('tr[data-pv-row]').length,5);assert.deepEqual(e.ultima(),{situacoes:[6],offset:0,limit:50});
 }
 // A rota volta: no próximo Atualizar (a leitura do estado) os ícones e os botões aparecem.
 const e=await setup({prepara:f=>{f.previsaoResp=[503,{}];}});
 assert.deepEqual(e.bar(),BARRA);
 e.f.previsaoResp=null;e.d.querySelector('[data-pv-refresh]').click();await settle(20);
 assert.equal(e.previsoes().length,2);assert.deepEqual(e.icones(),TODOS);assert.deepEqual(e.bar(),BARRA_COM);
 // E cai de novo: some tudo, sem aviso.
 e.f.previsaoResp=[503,{}];e.d.querySelector('[data-pv-refresh]').click();await settle(20);
 assert.deepEqual(e.icones(),NENHUM);assert.deepEqual(e.bar(),BARRA);assert.equal(e.erro(),'');
});

test('with a button ON a failed reading never shows the whole list: the list says why with "Tentar de novo", the button stays (without number) to be turned off, and turning it off clears the warning',async()=>{
 const e=await setup(),d=e.d;
 await e.ligar('liberado');const n=e.listas().length;
 e.f.previsaoResp=[503,{}];d.querySelector('[data-pv-refresh]').click();await settle(20);
 assert.equal(e.erro(),'Não foi possível ler a previsão de envio agora. Tentar de novo');
 assert.equal(e.listas().length,n,'a lista não é pedida sem os números do grupo');
 assert.deepEqual(e.botoes(),[['Liberados','true',true]],'só o ligado, sem número');
 assert.deepEqual(Object.values(e.icones()),[null,null,null],'a lista filtrada de antes fica, sem ícone');
 // Tentar de novo com a rota de volta: a lista filtrada, os números e os ícones.
 e.f.previsaoResp=null;d.querySelector('[data-pv-retry]').click();await settle(20);
 assert.equal(e.erro(),'');assert.deepEqual(e.ultima(),{numeros:['303455','311214','311299'],situacoes:[6],offset:0,limit:50});
 assert.deepEqual(e.botoes().map(b=>b[0]),['Liberados (3)','Em previsão (1)']);
 assert.deepEqual(e.icones(),{[ML]:'liberado',[SHOPEE]:'liberado',[TEMU]:null},'a lista do grupo, com os ícones de volta');
 // Cai de novo e a pessoa desliga o botão: o aviso sai e a lista volta à de sempre.
 e.f.previsaoResp=[503,{}];d.querySelector('[data-pv-refresh]').click();await settle(20);
 assert.match(e.erro(),/previsão de envio/);
 await e.ligar('liberado');
 assert.equal(e.erro(),'');assert.deepEqual(e.ultima(),{situacoes:[6],offset:0,limit:50});assert.deepEqual(e.botoes(),[]);
});

test('an old tab hides icons and numbers until it reads again: more than 3 minutes since the reading arrived, or the day turned in Brasília; coming back to the tab reads again; a clock set wrong on the computer hides nothing by itself',async()=>{
 const e=await setup(),d=e.d;
 assert.deepEqual(e.icones(),TODOS);assert.deepEqual(e.bar(),BARRA_COM);
 // 2 minutos: ainda vale (e um desenho depois de 1 minuto já pede a leitura nova, que fica presa aqui).
 e.f.hold(PREV_ROTA);
 e.adiantar(2*MIN);e.prev.desenhar();await settle();
 assert.equal(e.previsoes().length,2,'a leitura de mais de um minuto é refeita no desenho');
 assert.deepEqual(e.icones(),TODOS);assert.deepEqual(e.bar(),BARRA_COM);
 // 4 minutos sem resposta: somem os ícones e os números; os botões ficam, sem número.
 e.adiantar(2*MIN);e.prev.desenhar();await settle();
 assert.deepEqual(e.icones(),NENHUM);
 assert.deepEqual(e.botoes(),[['Liberados','false',false],['Em previsão','false',false]]);
 assert.equal(e.erro(),'');
 // A leitura chega: tudo de volta.
 e.f.release(PREV_ROTA);await settle(20);
 assert.deepEqual(e.icones(),TODOS);assert.deepEqual(e.bar(),BARRA_COM);
 // A pessoa volta para a aba parada há 10 minutos: some na hora e lê de novo, sem esperar o minuto.
 const n=e.previsoes().length;e.f.hold(PREV_ROTA);
 e.adiantar(10*MIN);await e.voltar();
 assert.deepEqual(e.icones(),NENHUM);assert.equal(e.previsoes().length,n+1);
 e.f.release(PREV_ROTA);await settle(20);
 assert.deepEqual(e.icones(),TODOS);
 // Voltar para a aba com a leitura fresca não pede nada.
 await e.voltar();assert.equal(e.previsoes().length,n+1);
 // A virada do dia em Brasília: lida às 23:59:30, um minuto depois já é outro dia (a ampulheta de ontem pode ser o
 // caminhão de hoje), mesmo sem ter passado dos 3 minutos.
 const noite=await setup({previsao:{...PREVISAO,lido_em:'2026-12-12T02:59:30+00:00'}});
 assert.deepEqual(noite.icones(),TODOS);
 noite.f.hold(PREV_ROTA);noite.adiantar(20000);noite.prev.desenhar();await settle();
 assert.deepEqual(noite.icones(),TODOS,'23:59:50 ainda é o mesmo dia');
 noite.adiantar(20000);noite.prev.desenhar();await settle();
 assert.deepEqual(noite.icones(),NENHUM,'00:00:10 do dia seguinte');
 assert.deepEqual(noite.botoes().map(b=>b[0]),['Liberados','Em previsão']);
 // O relógio do computador errado (lido_em "no futuro" ou "no passado" para ele) não esconde nada: a idade é contada
 // desde a chegada.
 for(const lido_em of ['2020-01-01T12:00:00+00:00','2031-06-15T12:00:00+00:00']){
  const torto=await setup({previsao:{...PREVISAO,lido_em}});
  assert.deepEqual(torto.icones(),TODOS,lido_em);assert.deepEqual(torto.bar(),BARRA_COM);
 }
});

test('with a button on, an old reading makes the list wait for the new one (never the old numbers as if they were of now), and the minute reading of the consulta reads the previsão again before the list',async()=>{
 const e=await setup({me:EU}),d=e.d;
 await e.ligar('liberado');
 assert.deepEqual(e.ultima(),{numeros:['303455','311214','311299'],situacoes:[6],offset:0,limit:50});
 const n=e.listas().length,p=e.previsoes().length;
 // O Atualizar de quem consulta: a previsão primeiro (o grupo mudou: o 310854 foi liberado), depois a lista.
 e.f.previsao={...PREVISAO,grupos:[{chave:'liberado',pedidos:4,numeros:['303455','310854','311214','311299']},{chave:'previsao',pedidos:0,numeros:[]}],
  itens:{...PREVISAO.itens,'310854':{grupo:'liberado',prazo:'2026-12-14T18:00:00+00:00'}}};
 e.f.hold(PREV_ROTA);d.querySelector('[data-pv-refresh]').click();await settle();
 assert.equal(e.previsoes().length,p+1);assert.equal(e.listas().length,n,'a lista espera a previsão');
 e.f.release(PREV_ROTA);await settle(20);
 assert.equal(e.listas().length,n+1);
 assert.deepEqual(e.ultima(),{numeros:['303455','310854','311214','311299'],situacoes:[6],offset:0,limit:50});
 assert.deepEqual(e.botoes().map(b=>b[0]),['Liberados (4)','Em previsão (0)']);
 assert.deepEqual(e.icone(KIT),['liberado','Liberado para enviar: despachar até 14/12 15:00']);
 // A leitura envelhece com o botão ligado: a tela pede a nova e a lista só sai com ela.
 e.f.hold(PREV_ROTA);e.adiantar(5*MIN);await e.voltar();
 assert.equal(e.previsoes().length,p+2);assert.equal(e.listas().length,n+1);
 assert.deepEqual(e.botoes(),[['Liberados','true',true],['Em previsão','false',false]]);
 e.f.release(PREV_ROTA);await settle(20);
 assert.deepEqual(e.botoes().map(b=>b[0]),['Liberados (4)','Em previsão (0)']);assert.equal(e.erro(),'');
});

test('consulta and the locked warehouse tab see the icons and the two buttons (they live in the bar, outside the Layout); the route is allowed by nivel.js; the locked tab body never leaves without its situations',async()=>{
 // Quem consulta pelos grupos (erp_pedidos).
 const c=await setup({me:EU});
 assert.equal(c.prev.nivel(),'movimentacao');assert.ok(c.d.querySelector('section.pv-consulta'));
 assert.deepEqual(c.barrados(),[],'a rota está liberada no nivel.js');
 assert.deepEqual(c.caminhos(),['/api/auth/me',CONSULTA_ROTA,PREV_ROTA,EXP_ROTA,'/api/pedidos-venda/logistica']);
 assert.deepEqual(c.icones(),TODOS);assert.deepEqual(c.icone(KIT),['previsao',DICA_KIT]);
 assert.deepEqual(c.bar(),['Plataforma','Contas','Equipes','Situação (1)','Liberados (3)','Em previsão (1)','Data','Layout','Atualizar']);
 // O número de quem consulta é só texto (sem resumo): o ícone fica logo depois do copiar do mesmo jeito.
 assert.deepEqual([...c.row(KIT).querySelector('.pv-pedido').children].map(x=>x.matches('[data-pv-prev]')?'icone':x.matches('.pv-copiar')?'copiar':x.tagName),['SPAN','copiar','icone']);
 await c.ligar('previsao');
 assert.deepEqual(c.ultima(),{numeros:['310854'],situacoes:[6],offset:0,limit:50});
 assert.ok(!('cerca' in c.ultima()),'a cerca é do servidor');
 // O Atualizar lê a previsão de novo junto com a lista.
 const p=c.previsoes().length;c.d.querySelector('[data-pv-refresh]').click();await settle(20);
 assert.equal(c.previsoes().length,p+1);assert.deepEqual(c.barrados(),[]);
 // O armazém travado: sem o botão Layout, com as três situações dele.
 const a=await setup({me:{...EU,permissions:{controle_estoque:{view:true,edit:true}},colunas:TRAVA}});
 assert.equal(a.d.querySelector('[data-pv-menu="layout"]'),null,'sem Layout');
 assert.deepEqual(a.bar().slice(0,6),['Plataforma','Contas','Equipes','Situação','Liberados (3)','Em previsão (1)']);
 assert.deepEqual(a.icones(),TODOS);
 const tres={situacoes:[6,21,15],offset:0,limit:50};
 assert.deepEqual(a.ultima(),tres);
 await a.ligar('liberado');
 assert.deepEqual(a.ultima(),{situacoes:[6],numeros:['303455','311214','311299'],offset:0,limit:50},'só Em aberto, que é uma das três dele');
 await a.ligar('previsao');
 assert.deepEqual(a.ultima(),{situacoes:[6],numeros:['310854'],offset:0,limit:50});
 await a.ligar('previsao');
 assert.deepEqual(a.ultima(),tres,'desligado, as três de volta: o corpo nunca sai sem as situações dele');
 assert.ok(a.listas().every(l=>Array.isArray(l.body.situacoes)&&l.body.situacoes.length));
 assert.deepEqual(a.barrados(),[]);
});

// 11/12/2026, depois de o main ganhar (no mesmo dia) o painel do pedido das três equipes de venda (o número vira
// botão para elas, pvConsultaAltera) e a trava da etiqueta em Aguardando cancelamento e Cancelado (nao_imprime).
test('beside what the main gained today: for the three sales teams the number is the button of the order panel and the icon stays right after the copy; an order the list shows in Aguardando cancelamento or Cancelado never gets a truck or an hourglass, even while the reading still brings it as Em aberto',async()=>{
 // A equipe de venda (o /me: erp_pedido_produtos): o número é o botão do painel; o ícone, logo depois do copiar.
 const v=await setup({me:{...EU,id:'u-israel',name:'israel',sales_teams:[102],erp_pedido_produtos:true}});
 assert.equal(v.prev.nivel(),'movimentacao');
 for(const n of [ML,KIT,SHOPEE]){
  const partes=[...v.row(n).querySelector('.pv-pedido').children].map(x=>x.matches('button[data-pv-resumo]')?'painel':x.matches('[data-pv-prev]')?'icone':x.matches('.pv-copiar')?'copiar':x.tagName);
  assert.deepEqual(partes,['painel','copiar','icone'],n);
 }
 assert.deepEqual(v.icones(),TODOS);assert.deepEqual(v.icone(KIT),['previsao',DICA_KIT]);
 assert.equal(v.row(KIT).querySelector('[data-pv-prev]').closest('button'),null,'o ícone não é o botão do painel');
 assert.deepEqual(v.bar().slice(3,6),['Situação (1)','Liberados (3)','Em previsão (1)']);
 assert.deepEqual(v.barrados(),[]);
 // A lista já mostra o 311214 em Aguardando cancelamento (83955) e o 311299 em Cancelado (12), e a leitura da
 // previsão (a situação do DaVinci atrasa) ainda traz os dois como liberados: sem ícone nos dois; o 310854, que
 // segue Em aberto, continua com a ampulheta. Vale para o administrador e para quem consulta.
 const cancela=f=>{f.vendas.find(x=>x.bling_number==='311214').bling_situation=83955;f.vendas.find(x=>x.bling_number==='311299').bling_situation=12;};
 for(const me of [null,EU]){
  const c=await setup({...(me?{me}:{}),prepara:cancela});
  assert.deepEqual(c.icones(),{...TODOS,[ML]:null,[SHOPEE]:null},me?'consulta':'administrador');
  assert.equal(c.row(ML).querySelector('[data-pv-prev]'),null);assert.equal(c.row(SHOPEE).querySelector('[data-pv-prev]'),null);
  assert.deepEqual(c.icone(KIT),['previsao',DICA_KIT]);
  // Com "Liberados" ligado a lista pede só Em aberto: o pedido em cancelamento não volta por este botão.
  await c.ligar('liberado');
  assert.deepEqual(c.ultima().situacoes,[6]);assert.deepEqual(c.ultima().numeros,['303455','311214','311299']);
 }
});

test('when the person\'s group closes "Horário de corte" nothing is read or drawn; if the server says so later (no group in the answer) icons and buttons leave too',async()=>{
 const fechada={pedidos:{ocultas:['corte'],sem_layout:false}};
 const e=await setup({me:{...EU,colunas:fechada}});
 assert.equal(e.d.querySelectorAll('tr[data-pv-row]').length,5);
 assert.deepEqual(e.previsoes(),[],'a rota nem é chamada');
 assert.deepEqual(e.icones(),NENHUM);assert.deepEqual(e.botoes(),[]);
 assert.deepEqual(e.bar(),['Plataforma','Contas','Equipes','Situação (1)','Data','Layout','Atualizar']);
 e.adiantar(10*MIN);await e.voltar();e.prev.conferir();e.prev.desenhar();await settle();
 assert.deepEqual(e.previsoes(),[]);
 // Outra coluna fechada não tira a previsão.
 const outra=await setup({me:{...EU,colunas:{pedidos:{ocultas:['cliente','total'],sem_layout:true}}}});
 assert.deepEqual(outra.icones(),TODOS);assert.equal(outra.botoes().length,2);
 // A aba já aberta quando o grupo fechou a coluna (o /me só é relido no F5): o servidor responde sem grupo nenhum.
 const aberta=await setup({me:EU});
 await aberta.ligar('liberado');
 aberta.f.previsao={grupos:[],itens:{},sem_icone:0,lido_em:'2026-12-11T14:05:00+00:00'};
 aberta.d.querySelector('[data-pv-refresh]').click();await settle(20);
 assert.deepEqual(aberta.icones(),NENHUM);
 assert.deepEqual(aberta.botoes(),[['Liberados','true',true]],'só o que estava ligado, para desligar');
 assert.deepEqual(aberta.ultima(),{numeros:[],situacoes:[6],offset:0,limit:50},'e a lista dele fica vazia, nunca a inteira');
 await aberta.ligar('liberado');
 assert.deepEqual(aberta.botoes(),[]);assert.deepEqual(aberta.ultima(),{situacoes:[6],offset:0,limit:50});
});

test('the reading is asked again with each reading of the state (Atualizar) and not at each redraw; the count and the icons follow the new answer; without the new file the screen of pedidos2.js stays whole',async()=>{
 const e=await setup(),d=e.d;
 assert.equal(e.previsoes().length,1);
 for(let i=0;i<3;i++){e.prev.desenhar();await settle();}
 e.menu('plataforma');await settle();d.querySelector('[data-pv-menu="plataforma"]').click();await settle();
 assert.equal(e.previsoes().length,1,'desenhar não lê de novo');
 e.f.previsao={...PREVISAO,sem_icone:0,grupos:[{chave:'liberado',pedidos:1,numeros:['311214']},{chave:'previsao',pedidos:2,numeros:['310854','311299']}],
  itens:{'311214':PREVISAO.itens['311214'],'310854':PREVISAO.itens['310854'],'311299':{grupo:'previsao',prazo:'2026-12-15T18:00:00+00:00'}}};
 d.querySelector('[data-pv-refresh]').click();await settle(20);
 assert.equal(e.previsoes().length,2);
 assert.deepEqual(e.botoes().map(b=>b[0]),['Liberados (1)','Em previsão (2)']);
 assert.deepEqual(e.icones(),{...TODOS,[SHOPEE]:'previsao'});
 assert.deepEqual(e.icone(SHOPEE),['previsao','Em previsão: despachar até 15/12']);
 // Sem o pedidos2-previsao.js (um index.html guardado de antes): os ganchos de pedidos2.js não fazem nada.
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/erp?embed=1#orders/store',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,f=fake({});
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 assert.ok(scripts.includes('pedidos2-previsao.js'),'o index.html carrega o arquivo novo');
 assert.ok(scripts.indexOf('pedidos2-previsao.js')>scripts.indexOf('pedidos2.js'),'depois do pedidos2.js');
 w.eval(scripts.filter(s=>s!=='pedidos2-previsao.js').map(name=>fs.readFileSync(path.join(assets,name),'utf8')).join('\n').replace("let pvSubaba=null;","let pvSubaba='pedidos';")); // M-792: na subaba Pedidos, como acima
 await settle(14);
 assert.equal(w.document.querySelectorAll('tr[data-pv-row]').length,5);
 assert.equal(w.document.querySelector('[data-pv-prev],[data-pv-prev-filtro]'),null);
 assert.ok(!f.calls.some(c=>c.path===PREV_ROTA));
 w.document.querySelector('[data-pv-refresh]').click();await settle(14);
 assert.equal(w.document.querySelectorAll('tr[data-pv-row]').length,5);assert.equal(w.document.querySelector('.lst-erro'),null);
});

test('M-792: the screen opens on the entry subaba (not the list); clicking Pedidos shows the hourglass and the truck of the same reading, without reading again',async()=>{
 const e=await setup({entrada:true}),d=e.d;
 assert.equal(d.querySelector('#pv-subabas [data-pv-subaba="pedidos"]').classList.contains('active'),false,'abre na subaba de entrada');
 assert.equal(d.querySelector('tr[data-pv-row]'),null,'a lista não aparece fora da subaba Pedidos');
 d.querySelector('#pv-subabas [data-pv-subaba="pedidos"]').click();await settle(14);
 assert.ok(d.querySelector('#pv-subabas [data-pv-subaba="pedidos"]').classList.contains('active'));
 assert.deepEqual(e.icones(),TODOS);
 assert.deepEqual(e.bar().filter(t=>/Liberados|Em previsão/.test(t)).length,2,'os dois botões na barra');
 assert.equal(e.previsoes().length,1,'uma leitura só');
});
