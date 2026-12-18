// M-868 (Prévia 154, parte B, aprovada pelo dono em 14/12/2026): a subaba Devolução da tela Pedidos do ERP, com as
// telas de verdade (os arquivos na ordem do index.html) num navegador de mentira (jsdom), no molde do
// pedidos2-manutencao-m694.cjs. A lista é a do DaVinci (GET /api/pedidos-venda/devolucoes, dublê em pedidos2_dubles.cjs; a
// rota de verdade: tests/test_devolucao_financeiro_m867.py, M-867). Aqui: o lugar da subaba (depois do Gerente, nunca a de
// entrada); a lista por peça; o menu Data com a bolinha; a coluna Financeiro em cada estado; marcar uma peça marca o
// PEDIDO (a chave numero + bling_id), também em outra página e fora do filtro; a caixinha do Excel separada; o que a
// janela recebe (financeiro-lancar.js, também o de verdade) e o que a tela faz depois; o clique com um menu aberto, a data
// digitada e o Voltar do navegador; quem não é administrador; o Excel; o Layout; e a lista
// grande (4 mil peças).
const {test,afterEach}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {createRequire}=require('node:module');
const {randomUUID}=require('node:crypto');
const webRequire=createRequire(path.resolve(__dirname,'../../web/package.json'));
const {JSDOM}=webRequire('jsdom');
const assets=path.resolve(__dirname,'../app/erp_local/static');
const ler=name=>fs.readFileSync(path.join(assets,name),'utf8');
const html=ler('index.html');
const scripts=[...html.matchAll(/<script src="\/assets\/([^"]+)"/g)].map(m=>m[1]);
// `janela`: false = a tela sem o financeiro-lancar.js; 'verdade' = com ele, sem mexer; senão, um dublê que guarda o que
// a tela mandou para a janela (a assinatura do contrato_financeiro_1412.md, seção 4).
const codigo=comJanela=>scripts.filter(n=>comJanela||n!=='financeiro-lancar.js').map(ler).join('\n').replace("let pvSubaba=null;","let pvSubaba='pedidos';");
const realCss=['style.css','bling-layout.css'].map(ler).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=10)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake,DEVOLUCOES,devolvida,plain}=require('./pedidos2_dubles.cjs');
const ROTA='/api/pedidos-venda/devolucoes';
// M-1015 (17/12/2026): quem tem a linha Pedidos dos grupos também tem a Manutenção (pedidos_manutencao; o /me:
// erp_manutencao), como os grupos depois da migração 0687.
const CONSULTA={id:'u-eq',name:'equipe',role:'user',status:'active',permissions:{controle_estoque:{view:true},erp_pedidos:{view:true},pedidos_manutencao:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,erp_manutencao:true,colunas:{}};

async function setup(opts={}){
 const dom=new JSDOM(opts.me?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html,{url:'http://127.0.0.1:8765/erp?embed=1#orders/store',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const ok=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>plain(data)});
 const f=fake({...opts,rotas:async x=>{
  if(x.u.pathname==='/api/auth/me'&&opts.me)return ok(200,opts.me);
  if(x.u.pathname==='/api/pedidos-consulta/lista')return ok(200,{items:[],total:0,opcoes:{plataformas:[],contas:[],equipes:[],situacoes:[],categorias:[],tags:[]}});
  if(x.u.pathname==='/api/financeiro/parceiros'||x.u.pathname==='/api/financeiro/agentes/fornecedor'||x.u.pathname==='/api/financeiro/agentes')return ok(200,x.f.fornecedores); // M-1104: a lista dos parceiros
  return opts.rotas?.(x);
 }});
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 if(!w.HTMLDialogElement.prototype.showModal){w.HTMLDialogElement.prototype.showModal=function(){this.open=true;};w.HTMLDialogElement.prototype.close=function(){this.open=false;this.dispatchEvent(new w.Event('close'));};}
 const blobs=[],downloads=[];w.URL.createObjectURL=b=>{blobs.push(b);return 'blob:x';};w.URL.revokeObjectURL=()=>{};
 w.HTMLAnchorElement.prototype.click=function(){downloads.push(this.download);};
 const tela={lista:0};
 Object.defineProperty(w.HTMLElement.prototype,'clientWidth',{configurable:true,get(){return this.matches?.('[data-pdo-frame]')?tela.lista:0;}});
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 for(const [k,v] of Object.entries(opts.guardado||{}))w.localStorage.setItem(k,v);
 const janelas=[];
 w.eval(codigo(opts.janela!==false)+`;window.__pdo={subaba:()=>pvSubaba,entrada:()=>pvSubabaDeEntrada(),marcas:()=>[...pdoMarcas.values()],hoje:()=>hojeBrasilia(),virarODia:n=>{const h=diasAntes(hojeBrasilia(),-n);hojeBrasilia=()=>h;return h;},antes:(d,n)=>diasAntes(d,n),
  desenhos:()=>{let n=0;const era=pdoDesenhar;pdoDesenhar=function(...a){n++;return era.apply(this,a);};return ()=>n;},filtrar:()=>{pdoMudou();return pdoFiltrados().length;},brasilia:t=>pdoBrasilia(t),tem:()=>typeof finLancarAbrir};`);
 if(opts.janela!==false&&opts.janela!=='verdade')w.finLancarAbrir=o=>{janelas.push(o);};
 await settle(20);
 const e={dom,w,d,f,tela,blobs,downloads,janelas,p:w.__pdo};
 e.subabas=()=>[...d.querySelectorAll('#pv-subabas [data-pv-subaba]')].map(b=>`${b.textContent}${b.classList.contains('active')?'*':''}`);
 e.calls=(p,m)=>f.calls.filter(c=>c.path===p&&(!m||c.method===m));
 e.entrar=async()=>{d.querySelector('[data-pv-subaba="devolucao"]').click();await settle();};
 e.headers=()=>[...d.querySelectorAll('table[data-pdo-grid] thead th:not(.pv-resto):not(.pv-pick)')].map(th=>th.textContent.trim());
 e.linhas=()=>[...d.querySelectorAll('tr[data-pdo-linha]')].map(tr=>tr.dataset.pdoLinha);
 e.row=id=>d.querySelector(`tr[data-pdo-linha="${id}"]`);
 e.cell=(id,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return [...e.row(id).querySelectorAll('td:not(.pv-pick):not(.pv-resto)')][i];};
 e.texto=(id,label)=>e.cell(id,label).textContent.trim();
 e.fin=id=>d.querySelector(`[data-pdo-fin="${id}"]`);
 e.botao=()=>d.querySelector('[data-pdo-financeiro]');
 e.contagem=()=>d.querySelector('[data-pdo-contagem]').textContent.replace('×','').trim();
 e.pagina=()=>d.querySelector('.pv-pager span').textContent;
 e.menu=key=>{d.querySelector(`[data-pdo-menu="${key}"]`).click();return d.querySelector(`[data-pdo-menu-box="${key}"]`);};
 e.change=(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
 e.css=el=>w.getComputedStyle(el);
 return e;
}
async function planilha(blob){
 const xml=/<sheetData>([\s\S]*?)<\/sheetData>/.exec(Buffer.from(await blob.arrayBuffer()).toString('utf8'))[1];
 return [...xml.matchAll(/<row r="(\d+)">([\s\S]*?)<\/row>/g)].map(([,,linha])=>{
  const out=[];
  for(const [,ref,attrs,corpo] of linha.matchAll(/<c r="([A-Z]+)\d+"([^>]*)>([\s\S]*?)<\/c>/g)){
   const col=[...ref].reduce((n,c)=>n*26+c.charCodeAt(0)-64,0)-1;
   out[col]=attrs.includes('inlineStr')?/<t[^>]*>([\s\S]*?)<\/t>/.exec(corpo)[1]:Number(/<v>([^<]*)<\/v>/.exec(corpo)[1]);
  }
  return Array.from(out);
 });
}
const ORDEM=['d802','d8031','d8032','d8033','d8034','d8035','d8036','d8011','d8012','d8013','d804','d805','d902','d806'];
const M803={numero:'313803',bling_id:25000000803},M802={numero:'313802',bling_id:25000000802};

test('M-868 itens 1 a 4: a subaba Devolução logo depois do Gerente, nunca a de entrada; uma linha por PEÇA, a devolução mais nova primeiro, com Pedido marketplace + copiar, Descrição, Código, Custo, Data com hora e Financeiro; a barra e a contagem',async()=>{
 const e=await setup(),d=e.d;
 assert.deepEqual(e.subabas(),['Devolução','Logística','Manutenção','Pedidos*','Reembolsos'],'sem o Gerente (o ERP sozinho), ela é a 1ª da fileira…');
 assert.equal(e.p.entrada(),'logistica','…mas a entrada continua a de antes');
 assert.equal(e.calls(ROTA).length,0,'a Pedidos não lê a Devolução');
 // O dublê vem fora de ordem: a tela é que garante a Data ↓.
 e.f.devolucoes.reverse();
 await e.entrar();
 assert.deepEqual(e.f.calls.filter(c=>c.path.startsWith(ROTA)).map(c=>[c.method,c.path]),[['GET',ROTA]],'uma leitura só');
 assert.deepEqual(e.headers(),['Pedido marketplace','Plataforma','Descrição','Código','Equipe','Centro de custo','Custo','Data','Financeiro']);
 const doPedido=new Map(DEVOLUCOES.map(i=>[i.id,i.bling_id]));
 assert.deepEqual([...new Set(e.linhas().map(id=>doPedido.get(id)))],[...new Set(ORDEM.map(id=>doPedido.get(id)))]);assert.equal(e.linhas().length,14);
 assert.equal(e.contagem(),'7 pedidos · 14 peças · 0 selecionados');assert.equal(e.pagina(),'1–14 de 14');
 assert.deepEqual([...d.querySelectorAll('#pdo-bar .catalog-bar-button')].map(b=>b.textContent.trim()),['Plataforma','Contas','Data','Visualização: Expandida','Layout','Excel','Atualizar','Financeiro']);
 const pedido=e.row('d802').querySelector('td.pv-numero');
 assert.equal(pedido.querySelector('.pv-num').textContent,'2000010000000802');assert.equal(pedido.querySelector('[data-copy]').dataset.copy,'2000010000000802');
 // M-1048: sem a dica "No sistema" e sem símbolo (a subaba tem a coluna Plataforma).
 assert.equal(pedido.querySelector('.pv-num').hasAttribute('title'),false);assert.equal(pedido.querySelector('.store-mark'),null);
 assert.deepEqual(['Descrição','Código','Custo','Data'].map(c=>e.texto('d802',c)),['Uranyx F105 12.64 - Preto','dg010','1.720,00','14/12/2026 09:05']);
 assert.equal(e.texto('d8031','Data'),'13/12/2026 22:30','a hora é a de Brasília: às 22h30 ainda é dia 13');
 // Vazio é "—" em tudo; sem número do marketplace (M-1048), o nº que o pedido já tem, com o copiar.
 assert.deepEqual(['Pedido marketplace','Descrição','Código','Custo'].map(c=>e.texto('d806',c)),['290806','—','—','—']);assert.equal(e.row('d806').querySelector('[data-copy]').dataset.copy,'290806');
 // 34px por linha; o Custo na .pv-col-total de 96px; a Financeiro de 96px é a última, centralizada.
 assert.equal(e.css(e.row('d802')).height,'34px');
 const col=k=>d.querySelector(`col[data-pdo-col="${k}"]`);
 assert.deepEqual(['codigo','custo','data','financeiro'].map(k=>e.css(col(k)).width),['120px','96px','128px','96px']);
 assert.equal(e.css(e.cell('d802','Financeiro')).textAlign,'center');
 // A Descrição leva o resto da lista.
 e.tela.lista=1400;e.w.dispatchEvent(new e.w.Event('resize'));await settle(2);
 assert.equal(col('descricao').style.width,`${1400-34-214-84-120-120-130-96-128-96}px`);
 assert.equal(e.d.querySelector('[data-pdo-grid]').style.minWidth,'1400px');
 // Voltar a ela lê de novo.
 d.querySelector('[data-pv-subaba="pedidos"]').click();await settle();await e.entrar();
 assert.equal(e.calls(ROTA).length,2);
});

test('M-868 item 2: no Pedidos de consulta a subaba não aparece e nada dela é lido',async()=>{
 const e=await setup({me:CONSULTA});
 assert.equal(e.subabas().some(s=>s.startsWith('Devolução')),false);assert.ok(e.subabas().length>=2);
 assert.equal(e.p.entrada(),'manutencao');
 assert.equal(e.f.calls.filter(c=>c.path.startsWith(ROTA)).length,0);
});

test('M-868 item 4: o menu Data — no alto a bolinha "Data do pedido" | "Data da devolução" (de fábrica), depois Limpar, os atalhos, De e Até; o dia da devolução é o de Brasília; com a Data do pedido o botão diz isso',async()=>{
 const e=await setup();await e.entrar();
 const botao=()=>e.d.querySelector('[data-pdo-menu="data"]'),box=e.menu('data');
 assert.deepEqual([...box.children].map(x=>x.className.split(' ').find(c=>/^pv-data|menu-head/.test(c))),['pv-data-por','catalog-bar-menu-head','pv-data-atalhos','pv-data']);
 const bolinhas=()=>[...e.d.querySelectorAll('[data-pdo-data-por]')].map(r=>[r.parentElement.textContent,r.type,r.checked]);
 assert.deepEqual(bolinhas(),[['Data do pedido','radio',false],['Data da devolução','radio',true]]);assert.equal(botao().textContent.trim(),'Data');
 const campo=(k,v)=>{const i=e.d.querySelector(`[data-pdo-data="${k}"]`);i.value=v;e.change(i);};
 // 13/12 às 22h30 de Brasília (já dia 14 em UTC): é do dia 13.
 campo('de','2026-12-13');campo('ate','2026-12-13');
 assert.deepEqual([...new Set(e.linhas().map(id=>id.slice(0,4)))],['d803']);assert.equal(e.contagem(),'1 pedido · 6 peças · 0 selecionados');
 assert.ok(botao().classList.contains('is-filtered'));
 // A mesma data pelo dia do PEDIDO: nenhum; em 05/12, o 2000010000000802.
 e.change(e.d.querySelector('[data-pdo-data-por="pedido"]'),true);
 assert.equal(botao().textContent.trim(),'Data do pedido');assert.equal(e.linhas().length,0);
 assert.equal(e.d.querySelector('tr.pv-vazio').textContent,'Nenhuma devolução com estes filtros.');
 campo('ate','');campo('de','2026-12-05');assert.deepEqual(e.linhas(),['d802']);
 // Limpar tira o período e deixa a bolinha onde está; sem a data do pedido, a linha só aparece sem período.
 e.d.querySelector('[data-pdo-data-limpar]').click();assert.equal(e.linhas().length,14);assert.equal(botao().textContent.trim(),'Data do pedido');
 campo('de','2000-01-01');assert.ok(!e.linhas().includes('d806'));
 e.d.querySelector('[data-pdo-data-limpar]').click();e.change(e.d.querySelector('[data-pdo-data-por="devolucao"]'),true);
 // Os atalhos: Hoje em Brasília.
 e.f.devolucoes[0].dia_devolucao=e.p.hoje();e.f.devolucoes[0].data_devolucao=`${e.p.hoje()}T00:10:00-03:00`;
 for(const i of e.f.devolucoes.slice(1)){i.dia_devolucao=e.p.antes(e.p.hoje(),40);i.data_devolucao=`${i.dia_devolucao}T10:00:00-03:00`;}
 e.d.querySelector('[data-pdo-atualizar]').click();await settle();
 e.menu('data');e.change(e.d.querySelector('[data-pdo-data-atalho="hoje"]'),true);assert.deepEqual(e.linhas(),['d802']);
 assert.equal(e.d.querySelector('[data-pdo-data="de"]').value,e.p.hoje());
 // Um instante em UTC, se um dia vier, é convertido.
 assert.deepEqual(plain(e.p.brasilia('2026-12-14T01:30:00+00:00')),{dia:'2026-12-13',hora:'22:30'});assert.deepEqual(plain(e.p.brasilia('2026-12-14T01:30:00Z')),{dia:'2026-12-13',hora:'22:30'});
 assert.deepEqual(plain(e.p.brasilia('2026-12-13T22:30:00-03:00')),{dia:'2026-12-13',hora:'22:30'});assert.deepEqual(plain(e.p.brasilia(null)),{dia:'',hora:''});
});

test('M-868 item 4: Plataforma e Contas filtram (com a busca, o Marcar todas e o Limpar); clique fora e Esc fecham o menu; o filtro volta à 1ª página',async()=>{
 const e=await setup();await e.entrar();
 let box=e.menu('plataforma');assert.deepEqual([...box.querySelectorAll('[data-pdo-opcao]')].map(i=>i.value),['','ML','Shopee','TikTok']);
 e.change(box.querySelector('[value="Shopee"]'),true);
 assert.equal(e.contagem(),'2 pedidos · 9 peças · 0 selecionados');assert.equal(e.d.querySelector('[data-pdo-menu="plataforma"]').textContent.trim(),'Plataforma (1)');
 e.d.querySelector('[data-pdo-nenhuma="plataforma"]').click();assert.equal(e.linhas().length,14);
 box=e.menu('conta');const busca=box.querySelector('[data-pdo-contas-q]');busca.focus();busca.value='fiore';busca.dispatchEvent(new e.w.Event('input',{bubbles:true}));
 assert.deepEqual([...e.d.querySelectorAll('[data-pdo-opcao="conta"]')].map(i=>i.value),['ML Fiore']);assert.equal(e.d.activeElement.dataset.pdoContasQ,'');
 e.change(e.d.querySelector('[data-pdo-opcao="conta"]'),true);assert.deepEqual(e.linhas(),['d805','d902']);
 e.d.body.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));assert.equal(e.d.querySelector('[data-pdo-menu-box]'),null);
 e.menu('conta');e.d.querySelector('.pv-pager').click();assert.equal(e.d.querySelector('[data-pdo-menu-box]'),null);
});

test('M-868: com um menu aberto, o clique (o do navegador) numa caixinha da lista fecha o menu E marca: a do Financeiro, a do Excel e a do alto',async()=>{
 const e=await setup();await e.entrar();
 // Cada clique com um menu aberto; o .click() do jsdom faz como o navegador: se a caixinha sair da página no meio, não há `change`.
 for(const menu of ['plataforma','data','layout']){
  e.menu(menu);e.fin('d802').click();
  assert.equal(e.d.querySelector('[data-pdo-menu-box]'),null,menu);assert.equal(e.d.querySelector(`[data-pdo-menu="${menu}"]`).getAttribute('aria-expanded'),'false');
  assert.equal(e.fin('d802').checked,true,menu);assert.equal(e.botao().textContent,'Financeiro (1)');e.fin('d802').click();assert.equal(e.botao().textContent,'Financeiro');
 }
 e.menu('conta');e.row('d804').querySelector('[data-pdo-pick]').click();assert.equal(e.contagem(),'7 pedidos · 14 peças · 1 selecionado');
 e.menu('data');e.d.querySelector('[data-pdo-pick-todos]').click();assert.equal(e.contagem(),'7 pedidos · 14 peças · 14 selecionados');assert.equal(e.d.querySelector('[data-pdo-menu-box]'),null);
 // O botão Financeiro, com um menu aberto, abre a janela no 1º clique.
 e.fin('d802').click();e.menu('layout');e.botao().click();assert.equal(e.janelas.length,1);assert.equal(e.d.querySelector('[data-pdo-menu-box]'),null);
});

test('M-868: digitar a data em De e Até não perde o cursor (o campo é o mesmo a cada número) e a lista, a contagem, o botão e o atalho acompanham',async()=>{
 const e=await setup();await e.entrar();e.menu('data');e.change(e.d.querySelector('[data-pdo-data-atalho="hoje"]'),true);
 const de=e.d.querySelector('[data-pdo-data="de"]');de.focus();
 // O que o navegador manda enquanto a pessoa digita 13/12/2026.
 for(const v of ['0002-12-13','0020-12-13','0202-12-13','2026-12-13']){de.value=v;e.change(de);assert.equal(e.d.querySelector('[data-pdo-data="de"]'),de,v);assert.equal(e.d.activeElement,de,v);}
 assert.equal(e.d.querySelector('[data-pdo-data-atalho="hoje"]').checked,false);
 const ate=e.d.querySelector('[data-pdo-data="ate"]');ate.value='2026-12-13';e.change(ate);
 assert.equal(e.contagem(),'1 pedido · 6 peças · 0 selecionados');assert.equal(e.linhas().length,6);assert.equal(e.pagina(),'1–6 de 6');assert.ok(e.d.querySelector('[data-pdo-menu="data"]').classList.contains('is-filtered'));
 de.value='';e.change(de);ate.value='';e.change(ate);assert.equal(e.linhas().length,14);assert.equal(e.d.querySelector('[data-pdo-menu="data"]').classList.contains('is-filtered'),false);
});

test('M-868: em Contas, o Marcar todas e o Limpar valem para as contas achadas na busca; a conta marcada que saiu da lista continua no menu, para ser desmarcada',async()=>{
 const e=await setup();await e.entrar();e.menu('conta');
 const buscar=t=>{const q=e.d.querySelector('[data-pdo-contas-q]');q.value=t;q.dispatchEvent(new e.w.Event('input',{bubbles:true}));},botao=()=>e.d.querySelector('[data-pdo-menu="conta"]').textContent.trim();
 buscar('fiore');e.d.querySelector('[data-pdo-todas="conta"]').click();assert.equal(botao(),'Contas (1)');assert.deepEqual(e.linhas(),['d805','d902']);
 buscar('');e.d.querySelector('[data-pdo-todas="conta"]').click();const todas=e.d.querySelectorAll('[data-pdo-opcao="conta"]').length;assert.equal(botao(),`Contas (${todas})`);
 buscar('fiore');e.d.querySelector('[data-pdo-nenhuma="conta"]').click();assert.equal(botao(),`Contas (${todas-1})`);
 buscar('');e.d.querySelector('[data-pdo-nenhuma="conta"]').click();assert.equal(botao(),'Contas');
 e.change(e.d.querySelector('[data-pdo-opcao="conta"][value="ML Fiore"]'),true);e.f.devolucoes=e.f.devolucoes.filter(i=>i.conta!=='ML Fiore');
 e.d.querySelector('[data-pdo-atualizar]').click();await settle();assert.equal(botao(),'Contas (1)');assert.equal(e.linhas().length,0);
 const sumida=e.menu('conta').querySelector('[value="ML Fiore"]');assert.equal(sumida.checked,true);e.change(sumida,false);assert.equal(e.linhas().length,12);
});

test('M-868: o Voltar do navegador para a Devolução lê a lista de novo, sem menu aberto; na virada do dia, o Hoje marcado passa a ser o dia novo',async()=>{
 const e=await setup();await e.entrar();e.menu('plataforma');
 e.d.querySelector('[data-pv-subaba="manutencao"]').click();await settle();
 Object.assign(e.f.devolucoes.find(i=>i.id==='d805'),{financeiro:'pode',pode_financeiro:true});
 const volta=new Promise(r=>e.w.addEventListener('popstate',r,{once:true}));e.w.history.back();await volta;await settle();
 assert.equal(e.p.subaba(),'devolucao');assert.equal(e.d.querySelector('[data-pdo-menu-box]'),null);assert.equal(e.calls(ROTA).length,2);assert.ok(e.fin('d805'),'o chamado encerrado no meio já pode ser marcado');
 e.menu('data');e.change(e.d.querySelector('[data-pdo-data-atalho="hoje"]'),true);e.menu('data');
 const amanha=e.p.virarODia(1);e.menu('data');
 assert.deepEqual(['de','ate'].map(k=>e.d.querySelector(`[data-pdo-data="${k}"]`).value),[amanha,amanha]);assert.equal(e.d.querySelector('[data-pdo-data-atalho="hoje"]').checked,true);
});

test('M-868 item 6: a coluna Financeiro em cada estado, com as dicas do texto',async()=>{
 const e=await setup();await e.entrar();
 const caixa=id=>e.cell(id,'Financeiro').querySelector('input');
 assert.ok(e.fin('d802'));assert.equal(e.fin('d802').checked,false);assert.equal(e.fin('d802').disabled,false);
 assert.equal(e.texto('d804','Financeiro'),'14/12','o lançado às 23h30 é do dia 14');assert.equal(e.cell('d804','Financeiro').title,'Lançada na Contas a pagar em 14/12/2026');assert.equal(caixa('d804'),null);
 assert.equal(e.texto('d806','Financeiro'),'Finalizado');assert.equal(e.cell('d806','Financeiro').title,'Fechado sem conta a pagar: devoluções até 30/11/2026');
 for(const [id,dica] of [['d8011','Paga depois de finalizar a manutenção'],['d8013','Paga depois de finalizar a manutenção'],['d805','Paga depois que o chamado for encerrado']]){
  assert.equal(caixa(id).disabled,true);assert.equal(caixa(id).checked,false);assert.equal(e.cell(id,'Financeiro').title,dica);assert.equal(caixa(id).title,dica);assert.equal(caixa(id).dataset.pdoFin,undefined);
 }
 assert.equal(e.botao().disabled,true);assert.equal(e.botao().title,'Marque os pedidos na coluna Financeiro');assert.equal(e.botao().classList.contains('is-filtered'),false);
 assert.equal(e.botao().previousElementSibling,e.d.querySelector('#pdo-bar [data-pdo-atualizar]'),'logo depois do Atualizar');
});

test('M-868 itens 5 e 6: marcar uma peça marca o PEDIDO inteiro, também em outra página e fora do filtro; a marca é pela chave numero + bling_id; a caixinha do Excel é outra coisa',async()=>{
 // O 313803 com peças na 1ª e na 2ª página: 60 peças no meio.
 const meio=Array.from({length:60},(_,n)=>devolvida(`x${n}`,{pedido_bling:`5${n}`,bling_id:700+n,pedido_marketplace:`MEIO${n}`,plataforma:'ML',conta:'ML Fiore',data_devolucao:'2026-12-12T23:00:00-03:00'}));
 const doze=DEVOLUCOES.map((i,n)=>i.id==='d8036'?{...i,data_devolucao:'2026-12-12T08:00:00-03:00',dia_devolucao:'2026-12-12'}:i);
 const e=await setup({devolucoes:[...doze,...meio]});await e.entrar();
 assert.equal(e.pagina(),'1–50 de 74');assert.ok(e.linhas().includes('d8031'));assert.ok(!e.linhas().includes('d8036'));
 e.fin('d8033').focus();e.change(e.fin('d8033'),true);
 assert.deepEqual(['d8031','d8032','d8033','d8034','d8035'].map(id=>e.fin(id).checked),[true,true,true,true,true],'as outras peças do pedido na página');
 assert.equal(e.d.activeElement.dataset.pdoFin,'d8033','o foco fica na caixinha clicada');
 assert.equal(e.botao().textContent,'Financeiro (1)');assert.equal(e.botao().disabled,false);assert.ok(e.botao().classList.contains('is-filtered'));
 e.d.querySelector('[data-pdo-pagina="1"]').click();
 assert.equal(e.fin('d8036').checked,true,'a peça que está na 2ª página');
 assert.deepEqual(e.contagem().split(' · ')[2],'0 selecionados','a marca do Financeiro não marca o Excel');assert.equal(e.row('d8036').querySelector('[data-pdo-pick]').checked,false);
 // O mesmo número do sistema em outro ano é OUTRO pedido.
 e.d.querySelector('[data-pdo-pagina="-1"]').click();e.change(e.fin('d802'),true);
 assert.equal(e.botao().textContent,'Financeiro (2)');e.d.querySelector('[data-pdo-pagina="1"]').click();assert.equal(e.fin('d902').checked,false);
 // Fora do filtro, as marcas ficam.
 const box=e.menu('plataforma');e.change(box.querySelector('[value="TikTok"]'),true);
 assert.deepEqual(e.linhas(),['d804']);assert.equal(e.botao().textContent,'Financeiro (2)');
 assert.deepEqual(plain(e.p.marcas()),[M803,M802],'a chave do POST: o número do sistema e o bling_id');
 e.d.querySelector('[data-pdo-nenhuma="plataforma"]').click();
 // Desmarcar por outra peça do mesmo pedido desmarca o pedido.
 e.change(e.fin('d8031'),false);assert.equal(e.fin('d8035').checked,false);assert.deepEqual(plain(e.p.marcas()),[M802]);
 // A caixinha da esquerda: só a peça dela, e nada no Financeiro; a do alto marca a página; o × limpa.
 e.change(e.row('d8032').querySelector('[data-pdo-pick]'),true);
 assert.equal(e.contagem(),'67 pedidos · 74 peças · 1 selecionado');assert.equal(e.row('d8031').querySelector('[data-pdo-pick]').checked,false);assert.equal(e.fin('d8032').checked,false);assert.equal(e.botao().textContent,'Financeiro (1)');
 e.change(e.d.querySelector('[data-pdo-pick-todos]'),true);assert.equal(e.contagem(),'67 pedidos · 74 peças · 50 selecionados');assert.equal(e.botao().textContent,'Financeiro (1)');
 e.d.querySelector('[data-pdo-picks-limpar]').click();assert.equal(e.contagem(),'67 pedidos · 74 peças · 0 selecionados');assert.equal(e.botao().textContent,'Financeiro (1)','o × é do Excel');
});

test('M-868 item 8: o botão abre a janela com os pedidos marcados, a regra "devolucao" e as colunas do texto; lançado, a data aparece em todas as peças, a marca sai e a lista é relida',async()=>{
 const e=await setup();await e.entrar();
 e.change(e.fin('d802'),true);e.change(e.fin('d8032'),true);e.botao().click();
 assert.equal(e.janelas.length,1);const o=e.janelas[0];
 assert.equal(o.tabela,'devolucao');assert.equal(o.subtitulo,'2 pedidos · uma conta a pagar com o total');assert.deepEqual(plain(o.corpo),{pedidos:[M802,M803]});
 assert.deepEqual(plain(o.rotas),{previa:`${ROTA}/financeiro/previa`,lancar:`${ROTA}/financeiro`});
 assert.deepEqual(plain(o.regra.campos),[{chave:'valor_pedido',rotulo:'Valor por pedido (R$)',tipo:'dinheiro'}]);
 assert.deepEqual(plain(o.colunas).map(c=>[c.rotulo,c.chave,c.tipo||'texto']),[['Pedido','pedido','texto'],['Peças','pecas','inteiro'],['Descrição','descricao','texto'],['Data','data','datahora'],['Valor','valor','valor']]);
 assert.equal(o.mostrarCentro,false);assert.match(o.nota,/Financeiro › Contas › Pagar/);
 // Lançou: a data que o DaVinci devolveu já aparece, antes da leitura nova chegar.
 e.f.hold(ROTA);const antes=e.calls(ROTA).length;
 o.aoLancar({conta_id:'c1',lancado_em:'2026-12-14T15:00:00-03:00',total:24,linhas:2});
 assert.equal(e.texto('d802','Financeiro'),'14/12');assert.deepEqual(['d8031','d8036'].map(id=>e.texto(id,'Financeiro')),['14/12','14/12']);assert.ok(e.fin('d902'),'o mesmo número de outro ano continua livre');
 assert.equal(e.botao().textContent,'Financeiro');assert.equal(e.botao().disabled,true);assert.equal(e.calls(ROTA).length,antes+1);
 e.f.release(ROTA);await settle();
 // O que o DaVinci diz na leitura nova é o que vale.
 assert.ok(e.fin('d802'));
 // Um só: "1 pedido".
 e.change(e.fin('d802'),true);e.botao().click();assert.equal(e.janelas[1].subtitulo,'1 pedido · uma conta a pagar com o total');
 // Recusou (um pedido já lançado): a lista é relida e a marca do que não pode mais sai; a do outro fica.
 e.change(e.fin('d8031'),true);Object.assign(e.f.devolucoes.find(i=>i.id==='d802'),{financeiro:'lancado',financeiro_lancado_em:'2026-12-14T09:30:00-03:00',pode_financeiro:false});
 e.janelas[1].aoRecusar({status:409,code:'ja_lancado',message:'Pedido já lançado no Financeiro.'});await settle();
 assert.equal(e.texto('d802','Financeiro'),'14/12');assert.deepEqual(plain(e.p.marcas()),[M803]);assert.equal(e.botao().textContent,'Financeiro (1)');
});

test('M-868 item 8, com a janela de verdade (financeiro-lancar.js): 2 pedidos = R$ 24,00; um pedido que outra pessoa lançou antes é recusado dentro da janela, com a lista relida por baixo; e o lançamento',async()=>{
 const e=await setup({janela:'verdade'});await e.entrar();
 e.fin('d802').click();e.fin('d8031').click();e.botao().click();await settle();
 const j=()=>e.d.querySelector('dialog.fin-lancar-dialog'),q=s=>j().querySelector(s),txt=s=>q(s).textContent.replace(/\s/g,' ').trim();
 assert.equal(txt('.fin-lancar-sub'),'2 pedidos · uma conta a pagar com o total');assert.equal(txt('.fin-lancar-regra legend'),'Regra da Devolução');assert.equal(q('[data-fin-lancar-regra="valor_pedido"]').value,'12,00');
 assert.deepEqual([...j().querySelectorAll('thead th')].map(h=>h.textContent),['Pedido','Peças','Descrição','Data','Valor']);
 const linhas=[...j().querySelectorAll('tbody tr')].map(r=>[...r.cells].map(c=>c.textContent.replace(/\s/g,' ')));
 assert.deepEqual(linhas.map(l=>[l[1],l[4]]),[['1','+ R$ 12,00'],['6','+ R$ 12,00']],'o valor é por PEDIDO: o de 6 peças vale o mesmo que o de 1');assert.equal(linhas[1][3],'13/12/2026 22:30');
 // M-1048: a coluna Pedido com o símbolo da plataforma do pedido certo (o d902 tem o mesmo 313802, de outro ano, e outro bling_id).
 const pedidoCel=[...j().querySelectorAll('tbody tr')].map(r=>r.cells[0]);
 assert.equal(pedidoCel[0].querySelector('.store-mark svg').getAttribute('aria-label'),'ML');assert.equal(pedidoCel[0].textContent,'2000010000000802');
 assert.equal(pedidoCel[1].querySelector('.store-mark svg').getAttribute('aria-label'),'Shopee');assert.equal(pedidoCel[1].lastChild.textContent,'261124TESTE803');
 assert.equal(pedidoCel[0].querySelector('.store-mark').nextSibling.nodeType,3,'o símbolo antes do texto');
 assert.match(txt('[data-fin-lancar-total]'),/R\$ 24,00$/);assert.equal(q('[data-fin-lancar-centro]'),null);assert.equal(q('[data-fin-lancar-ir]').disabled,true,'sem fornecedor não lança');
 const agente=q('[data-fin-lancar-agente]');agente.value='22222222-2222-4222-8222-222222222222';e.change(agente);assert.equal(q('[data-fin-lancar-ir]').disabled,false);
 // Outra pessoa lançou o 313802 enquanto a janela estava aberta.
 const antes=e.calls(ROTA).length;Object.assign(e.f.devolucoes.find(i=>i.id==='d802'),{financeiro:'lancado',financeiro_lancado_em:'2026-12-14T09:30:00-03:00',pode_financeiro:false});
 e.f.devolucaoLancarResp=[409,{detail:{code:'ja_lancado',message:'O pedido 2000010000000802 já foi lançado no Financeiro em 14/12/2026.'}}];
 q('[data-fin-lancar-ir]').click();await settle();
 assert.ok(j(),'a janela fica aberta');assert.equal(q('.p2-dialog-error').hidden,false);assert.match(txt('.p2-dialog-error'),/já foi lançado no Financeiro em 14\/12\/2026/);
 assert.equal(e.calls(ROTA).length,antes+1);assert.equal(e.texto('d802','Financeiro'),'14/12');assert.deepEqual(plain(e.p.marcas()),[M803]);assert.equal(e.botao().textContent,'Financeiro (1)');
 q('[data-fin-lancar-cancelar]').click();assert.equal(j(),null);
 // Só com o que sobrou: lança, a janela fecha e a data aparece nas 6 peças.
 e.f.devolucaoLancarResp=null;e.botao().click();await settle();assert.match(txt('[data-fin-lancar-total]'),/R\$ 12,00$/);
 const outro=q('[data-fin-lancar-agente]');outro.value='22222222-2222-4222-8222-222222222222';e.change(outro);q('[data-fin-lancar-ir]').click();await settle();
 const envio=e.calls(`${ROTA}/financeiro`,'POST').at(-1);assert.deepEqual(plain(envio.body.pedidos),[M803]);assert.equal(envio.body.total,12);assert.equal(envio.body.agente_id,'22222222-2222-4222-8222-222222222222');
 assert.equal(j(),null);assert.equal(e.botao().textContent,'Financeiro');assert.equal(e.fin('d8031'),null);assert.match(e.texto('d8036','Financeiro'),/^\d{2}\/\d{2}$/);
});

test('M-868 item 8, com a janela de verdade: mudar e salvar o Valor por pedido refaz o total, deixa o valor novo no campo e libera o Lançar',async()=>{
 const e=await setup({janela:'verdade'});await e.entrar();e.fin('d802').click();e.fin('d8031').click();e.botao().click();await settle();
 const q=s=>e.d.querySelector('dialog.fin-lancar-dialog').querySelector(s),agente=q('[data-fin-lancar-agente]');agente.value='22222222-2222-4222-8222-222222222222';e.change(agente);
 const valor=q('[data-fin-lancar-regra="valor_pedido"]');valor.value='13,50';valor.dispatchEvent(new e.w.Event('input',{bubbles:true}));assert.equal(q('[data-fin-lancar-ir]').disabled,true,'a regra mudada e não salva segura o Lançar');
 q('[data-fin-lancar-salvar]').click();await settle();
 assert.deepEqual(plain(e.calls('/api/financeiro/regras/devolucao','PUT').map(c=>c.body)),[{valor_pedido:13.5}]);
 assert.equal(q('[data-fin-lancar-regra="valor_pedido"]').value,'13,50');assert.match(q('[data-fin-lancar-total]').textContent,/27,00$/);assert.equal(q('[data-fin-lancar-ir]').disabled,false);
});

test('M-868 item 8, com a janela de verdade: o envio sem resposta (pode ter sido gravado) avisa na janela e, ao fechar, a lista é relida e mostra o pedido já lançado',async()=>{
 const e=await setup({janela:'verdade'});await e.entrar();e.fin('d802').click();e.botao().click();await settle();
 const q=s=>e.d.querySelector('dialog.fin-lancar-dialog')?.querySelector(s),agente=q('[data-fin-lancar-agente]');agente.value='22222222-2222-4222-8222-222222222222';e.change(agente);
 // O DaVinci gravou, mas a resposta não chegou.
 const rede=e.w.fetch;e.w.fetch=async(url,o)=>{const r=await rede(url,o);if(String(url).endsWith('/devolucoes/financeiro'))throw new TypeError('Failed to fetch');return r;};
 q('[data-fin-lancar-ir]').click();await settle();assert.match(q('.p2-dialog-error').textContent,/Pode ter sido gravad/);assert.ok(e.fin('d802'),'a lista ainda não sabe');
 const antes=e.calls(ROTA).length;q('[data-fin-lancar-cancelar]').click();await settle();
 assert.equal(e.calls(ROTA).length,antes+1);assert.equal(e.fin('d802'),null);assert.equal(e.texto('d802','Financeiro'),'14/12');assert.equal(e.botao().textContent,'Financeiro');
});

test('M-868: o Atualizar tira a marca do pedido que saiu da lista ou voltou a esperar',async()=>{
 const e=await setup();await e.entrar();
 e.change(e.fin('d802'),true);e.change(e.fin('d8031'),true);e.change(e.fin('d902'),true);assert.equal(e.botao().textContent,'Financeiro (3)');
 e.f.devolucoes=e.f.devolucoes.filter(i=>i.id!=='d902');Object.assign(e.f.devolucoes[0],{financeiro:'espera_chamado',pode_financeiro:false});
 e.d.querySelector('[data-pdo-atualizar]').click();await settle();
 assert.deepEqual(plain(e.p.marcas()),[M803]);assert.equal(e.botao().textContent,'Financeiro (1)');
});

test('M-868 item 6: quem não é administrador não vê a coluna nem o botão, nem no Layout nem no Excel',async()=>{
 const e=await setup({administrador:false});await e.entrar();
 assert.deepEqual(e.headers(),['Pedido marketplace','Plataforma','Descrição','Código','Equipe','Centro de custo','Custo','Data']);assert.equal(e.botao(),null);assert.equal(e.d.querySelector('[data-pdo-fin]'),null);assert.equal(e.linhas().length,14);
 assert.deepEqual([...e.menu('layout').querySelectorAll('.p2-layout-row')].map(r=>r.textContent.trim()),['Plataforma','Descrição','Código','Equipe','Centro de custo','Custo','Data']);
 e.d.querySelector('[data-pdo-excel]').click();assert.deepEqual((await planilha(e.blobs[0]))[0],['Pedido marketplace','Plataforma','Descrição','Código','Equipe','Centro de custo','Custo','Data']);
 assert.doesNotMatch(e.d.querySelector('[data-pv-devolucoes]').textContent,/Financeiro/);
});

test('M-868 item 7: sem o financeiro-lancar.js, nem botão nem caixinha (os estados continuam)',async()=>{
 const e=await setup({janela:false});assert.equal(e.p.tem(),'undefined');await e.entrar();
 assert.equal(e.botao(),null);assert.equal(e.d.querySelector('.pdo-financeiro input'),null);
 assert.deepEqual(['d802','d804','d806','d8011','d805'].map(id=>e.texto(id,'Financeiro')),['—','14/12','Finalizado','—','—']);assert.equal(e.cell('d805','Financeiro').title,'Paga depois que o chamado for encerrado');
});

test('M-868 itens 3, 4 e 6: o Excel (os marcados ou a lista filtrada, as colunas do Layout na ordem; o Financeiro é a data, "Finalizado" ou vazio) e o Layout com as chaves próprias',async()=>{
 const e=await setup();await e.entrar();
 e.d.querySelector('[data-pdo-excel]').click();
 let linhas=await planilha(e.blobs[0]);assert.match(e.downloads[0],/^devolucoes-\d{4}-\d{2}-\d{2}\.xlsx$/);
 assert.deepEqual(linhas[0],['Pedido marketplace','Plataforma','Descrição','Código','Equipe','Centro de custo','Custo','Data','Financeiro']);assert.equal(linhas.length,15);
 assert.deepEqual(linhas[1],['2000010000000802','ML','Uranyx F105 12.64 - Preto','dg010','Equipe 1','Celular',1720,'14/12/2026 09:05']);
 const por=n=>linhas[1+e.linhas().indexOf(n)];
 assert.equal(por('d804')[8],'14/12/2026');assert.equal(por('d806')[8],'Finalizado');assert.equal(por('d806')[0],'290806','M-1048: sem nº da plataforma, o nº que o pedido já tem');assert.equal(por('d805')[8],undefined);
 assert.deepEqual([1,4,5].map(n=>por('d806')[n]),[undefined,undefined,undefined],'sem plataforma, equipe e centro: célula vazia');assert.equal(por('d805')[5],'Eletro');
 // Marcados: só eles, mesmo fora do filtro; a marca do Financeiro não conta.
 e.change(e.fin('d8031'),true);e.change(e.row('d804').querySelector('[data-pdo-pick]'),true);
 e.change(e.menu('plataforma').querySelector('[value="Shopee"]'),true);e.d.querySelector('[data-pdo-excel]').click();
 linhas=await planilha(e.blobs[1]);assert.deepEqual(linhas.slice(1).map(l=>l[0]),['587000000000804']);
 // Layout: esconder uma coluna e mudar a ordem valem na tabela e no Excel, com as chaves desta subaba.
 const box=e.menu('layout');assert.deepEqual([...box.querySelectorAll('.p2-layout-row')].map(r=>r.textContent.trim()),['Plataforma','Descrição','Código','Equipe','Centro de custo','Custo','Data','Financeiro']);
 e.change(box.querySelector('[data-pdo-coluna="custo"]'),false);
 assert.deepEqual(e.headers(),['Pedido marketplace','Plataforma','Descrição','Código','Equipe','Centro de custo','Data','Financeiro']);assert.equal(JSON.parse(e.w.localStorage.getItem('erp.pedidos2.devolucoes.colunas')).custo,false);
 assert.equal(e.w.localStorage.getItem('erp.pedidos2.manutencao.colunas'),null);assert.ok(e.d.querySelector('[data-pdo-menu="layout"]').classList.contains('is-filtered'));
 e.d.querySelector('[data-pdo-layout-nenhuma]').click();assert.deepEqual(e.headers(),['Pedido marketplace']);e.d.querySelector('[data-pdo-layout-todas]').click();assert.equal(e.headers().length,9);
 const g=await setup({guardado:{'erp.pedidos2.devolucoes.colunas_ordem':JSON.stringify(['data','descricao','codigo','custo','financeiro'])}});await g.entrar();
 // M-1004: a ordem guardada antes das colunas novas as recebe no lugar (depois da que vem antes delas na fábrica).
 assert.deepEqual(g.headers(),['Pedido marketplace','Plataforma','Data','Descrição','Código','Equipe','Centro de custo','Custo','Financeiro']);
});

test('M-868: carregando, erro com "Tentar de novo", o Estoque fora do ar e a lista vazia',async()=>{
 const e=await setup();e.f.hold(ROTA);await e.entrar();
 assert.equal(e.d.querySelector('tr.pv-vazio').textContent,'Carregando as devoluções…');assert.equal(e.contagem(),'Carregando…');assert.equal(e.botao(),null,'até saber quem é, sem o Financeiro');
 e.f.release(ROTA);await settle();assert.equal(e.linhas().length,14);
 const g=await setup();g.f.devolucoesResp=[503,{detail:{code:'fora',message:'A Devolução não respondeu agora.'}}];await g.entrar();
 assert.match(g.d.querySelector('.lst-erro').textContent,/A Devolução não respondeu agora\. Tentar de novo/);
 g.f.devolucoesResp=null;g.f.estoqueLido=false;g.d.querySelector('.lst-erro [data-pdo-atualizar]').click();await settle();
 assert.equal(g.d.querySelector('.lst-erro'),null);assert.match(g.d.querySelector('[data-pdo-sem-estoque]').textContent,/^Não foi possível ler o Estoque agora/);
 const v=await setup({devolucoes:[]});await v.entrar();assert.equal(v.d.querySelector('tr.pv-vazio').textContent,'Nenhuma devolução com estes filtros.');assert.equal(v.contagem(),'0 pedidos · 0 peças · 0 selecionados');assert.ok(v.botao());
});

test('M-868: 4 mil peças — só a página de 50 vai para a tela e filtrar, marcar e trocar de página é rápido',async()=>{
 const muitas=Array.from({length:4000},(_,n)=>{const p=Math.floor(n/2),dia=String(1+(p%28)).padStart(2,'0');return devolvida(`n${n}`,{pedido_bling:String(200000+p),bling_id:21000000000+p,pedido_marketplace:`2000${p}`,plataforma:p%3?'ML':'Shopee',conta:`Conta ${p%40}`,descricao:`Produto ${n%300}`,codigo:`dg${n%300}`,custo:n,data_pedido:`2026-10-${dia}`,data_devolucao:`2026-11-${dia}T${String(n%24).padStart(2,'0')}:00:00-03:00`,financeiro:p<1900?'finalizado':'pode'});});
 const e=await setup({devolucoes:muitas});await e.entrar();await settle(20);
 assert.equal(e.contagem(),'2.000 pedidos · 4.000 peças · 0 selecionados');assert.equal(e.linhas().length,50);assert.equal(e.pagina(),'1–50 de 4.000');
 const t0=performance.now();for(let n=0;n<50;n++)assert.equal(e.p.filtrar(),4000);const cada=(performance.now()-t0)/50;
 assert.ok(cada<40,`filtrar 4 mil peças: ${cada.toFixed(1)} ms`);
});

test('M-868: nenhum texto da subaba cita o Bling e nada sai com style="" (o cabeçalho de segurança do ar ignora)',async()=>{
 const fonte=ler('pedidos2-devolucoes.js').split('\n').filter(l=>!/^\s*\/\//.test(l)).join('\n');
 for(const [,t] of fonte.matchAll(/(['`][^'`]*[Bb]ling[^'`]*['`])/g))assert.match(t,/bling_id|pedido_bling/,t);
 assert.doesNotMatch(fonte,/style="/);assert.doesNotMatch(fonte,/data-pm-|data-pv-pick|pvMenu|pmMenu/,'estado próprio');
 const e=await setup();await e.entrar();for(const k of ['plataforma','conta','data','visao','layout']){e.menu(k);assert.doesNotMatch(e.d.querySelector('[data-pv-devolucoes]').outerHTML,/Bling/);e.menu(k);}
 // A linha do index.html: depois da Manutenção e do financeiro-lancar.js (quando ele existir).
 const aqui=scripts.indexOf('pedidos2-devolucoes.js');assert.ok(aqui>scripts.indexOf('pedidos2-manutencao.js'));assert.ok(aqui>scripts.indexOf('financeiro-lancar.js'));
});
