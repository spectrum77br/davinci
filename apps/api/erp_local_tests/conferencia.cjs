// 07/12/2026 (M-634): Estoque › aba Conferência, com as telas de verdade do ERP (os arquivos na ordem do index.html)
// num navegador de mentira (jsdom), no molde do movimentacao.cjs. Nada sai daqui: o fetch dublê responde a rota da
// M-633 (GET /api/estoque/conferencia?de=&ate=&centro=…) com dados de mentira e guarda o que a tela pediu.
// O computador fica em UTC e o relógio da tela é o do teste: 12:00 de 07/12 em Brasília (Últimos 7 dias = 01 a 07/12).
//   NODE_PATH=…/apps/web/node_modules node erp_local_tests/conferencia.cjs
process.env.TZ='UTC';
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
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=8)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const plain=v=>JSON.parse(JSON.stringify(v));

const AGORA='2026-12-07T15:00:00Z';
// As tags e os centros chegam fora de ordem (a tela põe em A–Z).
const TAGS=['.sp','.cd','.ci','.dv','.pi','.ra'],TAGS_AZ=['.cd','.ci','.dv','.pi','.ra','.sp'];
const CENTROS=['Mala','Celular','Eletro'];
// Os pedidos conferidos de mentira: [dia, tag, números, centro]. O 400001 está em dois armazéns (.cd e .sp): conta
// nas duas colunas e uma vez só no contador. O 04/12 da .cd tem 1.234 pedidos (o ponto de milhar), todos de Mala.
const SEQ=(de,n)=>Array.from({length:n},(_,i)=>String(de+i));
const PEDIDOS=[
 ['2026-12-01','.cd',['400001','400002'],'Celular'],['2026-12-01','.pi',['400003'],'Celular'],['2026-12-01','.sp',['400001'],'Eletro'],
 ['2026-12-03','.ci',['400010'],'Celular'],['2026-12-03','.pi',['400011','400012'],'Eletro'],
 ['2026-12-04','.cd',SEQ(500000,1234),'Mala'],
 ['2026-12-05','.sp',['400020'],'Celular'],['2026-12-05','.ci',['400021'],'Celular'],
 ['2026-12-07','.pi',['400030'],'Celular'],['2026-12-07','.cd',['400031'],'Eletro'],
];
const DIAS7=['01/12/2026','02/12/2026','03/12/2026','04/12/2026','05/12/2026','06/12/2026','07/12/2026'];
const diasDe=(de,ate)=>{const out=[];for(let t=Date.parse(de+'T00:00:00Z');t<=Date.parse(ate+'T00:00:00Z');t+=864e5)out.push(new Date(t).toISOString().slice(0,10));return out;};
// A resposta da M-633: todos os dias do período (aqui, do mais novo para o mais antigo: a tela ordena), listas vazias
// sem pedido; com ?centro=, só os pedidos daqueles centros (a lista de centros não encolhe).
function resposta(de,ate,centros,f){
 const tags=f.tags||TAGS;
 const dias=diasDe(de,ate).reverse().map(data=>({data,pedidos:Object.fromEntries(tags.map(t=>[t,PEDIDOS.filter(([d,tag,,c])=>d===data&&tag===t&&(!centros.length||centros.includes(c))).flatMap(p=>p[2])]))}));
 return {de,ate,tags,centros:f.centros||CENTROS,dias};
}
function fake(){
 const f={calls:[],status:200,hold:null,pending:[],tags:null,centros:null,
  state:{products:[{sku:'dg088.ci',name:'Celular DG088',kind:'simple',components:[],balances:[{depot:'geral',physical:'9',reserved:'0',available:'9'}]}],deposits:[{id:'geral',name:'Geral'}],orders:[],purchases:[],movements:[],events:[],accounts:[]}};
 f.handle=async(url,options={})=>{
  const u=new URL(url,'http://127.0.0.1:8765'),method=String(options.method||'GET').toUpperCase(),params=Object.fromEntries(u.searchParams),centros=u.searchParams.getAll('centro');
  f.calls.push({path:u.pathname,params,centros,method,credentials:options.credentials});
  const reply=(status,data)=>({ok:status<400,status,json:async()=>plain(data)});
  let r;
  if(u.pathname==='/api/erp-local/state')r=reply(200,f.state);
  else if(u.pathname==='/api/estoque/conferencia')r=f.status===200?reply(200,resposta(params.de,params.ate,centros,f)):reply(f.status,{detail:{code:'movimentacao_indisponivel',message:'Não foi possível ler a movimentação.'}});
  else if(u.pathname==='/api/estoque/movimentacao')r=reply(200,{data:[],periodo:{de:params.de,ate:params.ate},tags_envio:[]});
  else if(u.pathname==='/api/estoque/consulta')r=reply(200,{data:[],tags_envio:[]});
  else if(u.pathname==='/api/auth/me'){r=reply(200,f.me??null);}
  else if(/^\/api\/(produto-regras|produto-cadastros|produto-midias)\//.test(u.pathname))r=reply(503,{});
  else r=reply(404,{});
  if(f.hold&&f.hold(u.pathname,params))return new Promise(res=>f.pending.push({path:u.pathname,params,centros,soltar:()=>res(r)}));
  return r;
 };
 return f;
}
function ajudantes(e){
 const {d,w,f}=e;
 e.leituras=()=>f.calls.filter(c=>c.path==='/api/estoque/conferencia');
 e.ultima=()=>{const c=e.leituras().at(-1),{centro,...p}=c.params;return {...p,centros:c.centros};};
 e.tabela=()=>d.querySelector('table.conf-grid');
 e.cabeca=()=>[...d.querySelectorAll('table.conf-grid thead tr')].map(tr=>[...tr.children].map(th=>th.textContent));
 e.linhas=()=>[...d.querySelectorAll('table.conf-grid tbody tr')].map(tr=>[...tr.children].map(td=>td.textContent));
 e.total=()=>[...d.querySelectorAll('table.conf-grid tfoot td')].map(td=>td.textContent);
 e.count=()=>d.querySelector('[data-conf-count]').textContent;
 e.botoes=()=>[...d.querySelectorAll('#conferencia-bar > .catalog-bar-filter > button, #conferencia-bar > button')].map(b=>b.textContent.trim());
 e.menu=async k=>{d.querySelector(`[data-conf-menu="${k}"]`).click();await settle();};
 e.change=async(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();};
 e.opcoes=k=>[...d.querySelectorAll(`[data-conf-menu-box="${k}"] .catalog-bar-options label`)].map(l=>[l.textContent,l.querySelector('input').checked]);
 e.marca=async(k,v,on=true)=>{if(!d.querySelector(`[data-conf-menu-box="${k}"]`))await e.menu(k);await e.change(d.querySelector(`[data-conf-marca="${k}"][value="${v}"]`),on);};
 e.layout=async()=>{if(!d.querySelector('[data-conf-menu-box=layout]'))await e.menu('layout');return d.querySelector('[data-conf-menu-box=layout]');};
 e.coluna=async(k,on)=>{await e.layout();await e.change(d.querySelector(k==='data'?'[data-conf-coluna=data]':`[data-conf-coluna-tag="${k}"]`),on);};
 e.filtrar=async k=>{await e.layout();if(!d.querySelector(`[data-conf-filtrar-box="${k}"]`)){d.querySelector(`[data-conf-filtrar="${k}"]`).click();await settle();}return d.querySelector(`[data-conf-filtrar-box="${k}"]`);};
 e.valores=async k=>[...(await e.filtrar(k)).querySelectorAll('label')].map(l=>[l.textContent,l.querySelector('input').checked]);
 e.desmarca=async(k,v)=>{await e.filtrar(k);await e.change(d.querySelector(`[data-conf-opcao="${k}"][value="${v}"]`),false);};
 e.atualizar=async()=>{d.querySelector('[data-conf-atualizar]').click();await settle();};
 e.abre=async k=>{if(!d.querySelector(`[data-conf-menu-box="${k}"]`))await e.menu(k);};
 e.excel=async()=>{d.querySelector('[data-conf-excel]').click();await settle();return plain(e.t.planilhas.at(-1));};
 e.notice=()=>d.getElementById('notice').textContent;
 return e;
}
// O administrador: o ERP inteiro, Estoque › Conferência. prepara(e) roda antes de entrar na aba (o que fica guardado
// no navegador, a resposta da rota).
async function setup(prepara){
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake();
 w.Date=class extends w.Date{constructor(...a){if(a.length)super(...a);else super(Date.parse(AGORA));}static now(){return Date.parse(AGORA);}};
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(code+`
;window.__confTeste={planilhas:[],baixados:[],refresh:()=>refresh(),estado:()=>({confMenu,movMenu,anuMenu,catalogMenu})};
xlsxWorkbook=(o=>(...a)=>{window.__confTeste.planilhas.push(JSON.parse(JSON.stringify(a)));return o(...a);})(xlsxWorkbook);
xlsxDownload=(nome)=>{window.__confTeste.baixados.push(nome);};`);
 await settle();
 d.querySelector('nav [data-page=products]').click();await settle();
 const e=ajudantes({dom,w,d,f,t:w.__confTeste});
 prepara?.(e);
 e.entrar=async()=>{d.querySelector('[data-products-view=conferencia]').click();await settle();};
 await e.entrar();
 return e;
}

test('M-634 itens 1, 2, 3, 7 e 8: a aba depois de Movimentação, só a rota da conferência, a barra, a tabela e o Total',async()=>{
 const e=await setup(),{d,f}=e;
 assert.deepEqual([...d.querySelectorAll('#products-view-tabs [data-products-view]')].map(b=>b.textContent),['Anúncios','Conferência','Movimentação','Produto x Anúncio','Produtos']);
 assert.equal(d.querySelector('#products-view-tabs .active').dataset.productsView,'conferencia');
 assert.equal(d.body.dataset.productsTab,'conferencia');assert.equal(d.getElementById('title').firstChild.textContent,'Estoque');
 // Item 2: uma leitura, só a rota da M-633, com o cookie, só GET (nada é gravado); Últimos 7 dias pelo dia de Brasília.
 assert.deepEqual(e.leituras().map(c=>[c.params,c.centros,c.method,c.credentials]),[[{de:'2026-12-01',ate:'2026-12-07'},[],'GET','same-origin']]);
 const depois=f.calls.slice(f.calls.findIndex(c=>c.path==='/api/estoque/conferencia'));
 assert.deepEqual([...new Set(depois.map(c=>c.path).filter(p=>!p.startsWith('/api/flex/')))],['/api/estoque/conferencia']);
 // Item 3: Data · Tags · Centro de custo · Layout · Excel · Atualizar; à direita, o contador (sem repetir o 400001).
 assert.deepEqual(e.botoes(),['Data','Tags','Centro de custo','Layout','Excel','Atualizar']);
 assert.ok(d.querySelector('[data-conf-menu=data]').classList.contains('is-filtered'),'Data: filtro sempre ligado');
 assert.ok(d.querySelector('[data-conf-atualizar]').classList.contains('catalog-bar-primary'));
 assert.equal(d.querySelectorAll('[data-conf-excel] svg').length,1);assert.ok(!d.querySelector('[data-conf-excel]').disabled);
 assert.equal(e.count(),'7 dias · 1.244 pedidos conferidos');
 assert.ok(d.querySelector('#conferencia-bar .catalog-bar-end [data-conf-count]').classList.contains('catalog-bar-count'));
 // Item 7: dois andares; "Data" ocupa os dois; "Pedidos conferidos" em cima das tags, em A–Z.
 assert.deepEqual(e.cabeca(),[['Data','Pedidos conferidos'],TAGS_AZ]);
 const [data,pedidos]=d.querySelectorAll('table.conf-grid thead tr:first-child th');
 assert.deepEqual([data.rowSpan,pedidos.colSpan],[2,6]);
 // Uma linha por dia, a mais antiga em cima (a rota manda ao contrário), com sábado e domingo; zero = "—"; ponto de milhar.
 assert.deepEqual(e.linhas(),[
  ['01/12/2026','2','—','—','1','—','1'],['02/12/2026','—','—','—','—','—','—'],['03/12/2026','—','1','—','2','—','—'],
  ['04/12/2026','1.234','—','—','—','—','—'],['05/12/2026','—','1','—','—','—','1'],['06/12/2026','—','—','—','—','—','—'],
  ['07/12/2026','1','—','—','1','—','—'],
 ]);
 // Centralizado (os armazéns são .p2-num), a Data à esquerda; colunas de mesma largura (nenhuma <col> com largura).
 const tr=d.querySelector('table.conf-grid tbody tr');
 assert.deepEqual([...tr.children].map(td=>td.className),['conf-data',...Array(6).fill('p2-num')]);
 assert.deepEqual([...d.querySelectorAll('table.conf-grid thead tr:last-child th')].map(th=>th.className),Array(6).fill('p2-num'));
 const cols=[...d.querySelectorAll('table.conf-grid col')];assert.equal(cols.length,7);assert.ok(cols.every(c=>!c.getAttribute('style')&&!c.getAttribute('width')));
 assert.equal(e.tabela().style.minWidth,'672px');
 assert.ok(e.tabela().classList.contains('p2-grid')&&e.tabela().classList.contains('p2-list'),'o visual da lista');
 // Item 8: a linha Total no tfoot, a soma das linhas à vista ("—" no zero).
 assert.deepEqual(e.total(),['Total','1.237','2','—','4','—','2']);
 assert.ok(d.querySelector('table.conf-grid tfoot tr').hasAttribute('data-conf-total'));
 assert.ok(!/Bling/.test(d.getElementById('content').textContent),'nenhum texto cita o Bling');
});

test('M-634 item 8: o CSS da aba — Total em negrito, centralizado, 40px, padding 8px 6px e o traço em cima; carregado depois da Movimentação',()=>{
 const css=fs.readFileSync(path.join(assets,'product-conferencia.css'),'utf8').replace(/\/\*[\s\S]*?\*\//g,'');
 assert.match(html,/href="\/assets\/product-movement\.css">\n {2}<link rel="stylesheet" href="\/assets\/product-conferencia\.css">/);
 assert.ok(scripts.indexOf('product-movement.js')<scripts.indexOf('product-conferencia.js')&&scripts.indexOf('product-conferencia.js')<scripts.indexOf('app.js'));
 assert.match(css,/\.conf-grid>tfoot>tr\{height:40px\}/);
 const total=/\.conf-grid>tfoot>tr>td\{([^}]*)\}/.exec(css)[1];
 for(const r of ['padding:8px 6px','border-top:1px solid rgb(229,231,235)','font-weight:700','text-align:center'])assert.ok(total.includes(r),r);
 assert.match(css,/\.conf-grid>tbody>tr>td\.conf-data\{text-align:left\}/);
 // Sem cor nova do tema escrita à mão.
 for(const azul of ['rgb(37,99,235)','rgb(29,78,216)','#285be7','rgb(239,246,255)'])assert.ok(!css.includes(azul),azul);
});

test('M-634 item 11: carregando, erro 503 com "Tentar de novo" (nunca tabela zerada), Atualizar com os mesmos filtros e a resposta atrasada',async()=>{
 const e=await setup(({f})=>{f.hold=p=>p==='/api/estoque/conferencia';}),{d,f}=e;
 // Enquanto lê: "Carregando…" no lugar da tabela e no contador; Excel desligado.
 assert.equal(d.querySelector('[data-conf-frame] .empty').textContent,'Carregando…');assert.equal(e.count(),'Carregando…');
 assert.ok(d.querySelector('[data-conf-excel]').disabled);
 f.hold=null;f.pending.shift().soltar();await settle();
 assert.equal(e.count(),'7 dias · 1.244 pedidos conferidos');
 // 503: o aviso da Movimentação, com o texto da conferência; nada de tabela, contador vazio, Excel desligado.
 f.status=503;await e.atualizar();
 const erro=d.querySelector('[data-conf-erro]');
 assert.equal(erro.textContent,'Não foi possível ler a conferência. Tentar de novo');assert.equal(erro.getAttribute('role'),'alert');
 assert.ok(erro.classList.contains('lst-erro'));assert.ok(erro.querySelector('button.lst-link[data-conf-retry]'));
 assert.equal(e.tabela(),null);assert.equal(e.count(),'');assert.ok(d.querySelector('[data-conf-excel]').disabled);
 // O redesenho não relê sozinho; o "Tentar de novo" relê.
 const n=e.leituras().length;await e.t.refresh();await settle();assert.equal(e.leituras().length,n);
 f.status=200;d.querySelector('[data-conf-retry]').click();await settle();
 assert.equal(d.querySelector('[data-conf-erro]'),null);assert.equal(e.linhas().length,7);
 // Atualizar: lê de novo, com a mesma Data e o mesmo Centro de custo.
 await e.marca('centro','Mala');assert.deepEqual(e.ultima(),{de:'2026-12-01',ate:'2026-12-07',centros:['Mala']});
 f.hold=p=>p==='/api/estoque/conferencia';await e.atualizar();
 assert.deepEqual(e.ultima(),{de:'2026-12-01',ate:'2026-12-07',centros:['Mala']});
 assert.equal(d.querySelector('[data-conf-frame] .empty').textContent,'Carregando…');assert.equal(e.count(),'Carregando…');
 // Resposta atrasada: a Data mudou antes de ela chegar; só a da Data nova vale.
 await e.menu('data');await e.change(d.querySelector('[data-conf-atalho=hoje]'),true);
 const [velha,nova]=f.pending.splice(0);assert.deepEqual([velha.params.de,nova.params.de],['2026-12-01','2026-12-07']);
 nova.soltar();await settle();velha.soltar();await settle();
 assert.deepEqual(e.linhas().map(l=>l[0]),['07/12/2026']);assert.equal(e.count(),'1 dia · 0 pedidos conferidos');
 // 503 em cima de uma tabela já lida: o erro no lugar dela.
 f.hold=null;f.status=503;await e.atualizar();assert.ok(d.querySelector('[data-conf-erro]'));assert.equal(e.tabela(),null);
});

test('M-634 item 4: Data — começa em Últimos 7 dias; Hoje, 30 dias, De e Até, Limpar e data inválida',async()=>{
 const e=await setup(),{d}=e;
 await e.menu('data');
 const box=d.querySelector('[data-conf-menu-box=data]');
 // O menu da Movimentação: Limpar; as caixinhas (periodoCaixinhas do app.js); De e Até.
 assert.deepEqual([...box.children].map(c=>c.className),['catalog-bar-menu-head','catalog-bar-options pv-data-atalhos','pv-data']);
 assert.ok(box.classList.contains('mov-menu-data')&&box.classList.contains('lst-menu'));
 const atalhos=()=>[...d.querySelectorAll('[data-conf-atalho]')].map(i=>[i.parentElement.textContent,i.checked]);
 const campos=()=>[...d.querySelectorAll('[data-conf-data]')].map(i=>i.value);
 assert.deepEqual(atalhos(),[['Hoje',false],['Últimos 7 dias',true],['Últimos 30 dias',false]]);assert.deepEqual(campos(),['2026-12-01','2026-12-07']);
 await e.change(d.querySelector('[data-conf-atalho=hoje]'),true);
 assert.deepEqual(e.ultima(),{de:'2026-12-07',ate:'2026-12-07',centros:[]});assert.ok(d.querySelector('[data-conf-menu-box=data]'),'o menu fica aberto');
 assert.deepEqual(e.linhas(),[['07/12/2026','1','—','—','1','—','—']]);assert.equal(e.count(),'1 dia · 2 pedidos conferidos');
 await e.change(d.querySelector('[data-conf-atalho="30"]'),true);
 assert.deepEqual(e.ultima(),{de:'2026-11-08',ate:'2026-12-07',centros:[]});assert.equal(e.linhas().length,30);assert.equal(e.linhas()[0][0],'08/11/2026');
 // Desmarcar o marcado volta a Últimos 7 dias; o Limpar também.
 await e.change(d.querySelector('[data-conf-atalho="30"]'),false);
 assert.deepEqual(atalhos().map(a=>a[1]),[false,true,false]);assert.deepEqual(e.ultima(),{de:'2026-12-01',ate:'2026-12-07',centros:[]});
 const n=e.leituras().length;
 const de=d.querySelector('[data-conf-data=de]');de.value='2026-12-05';await e.change(de);
 assert.deepEqual(atalhos().map(a=>a[1]),[false,false,false]);assert.deepEqual(e.ultima(),{de:'2026-12-05',ate:'2026-12-07',centros:[]});
 assert.deepEqual(e.linhas().map(l=>l[0]),['05/12/2026','06/12/2026','07/12/2026']);
 // Inválida (De depois de Até; Até no futuro): "Confira De e Até.", sem ler.
 const ate=d.querySelector('[data-conf-data=ate]');ate.value='2026-12-04';await e.change(ate);
 assert.equal(d.querySelector('[data-conf-confira]').textContent,'Confira De e Até.');assert.equal(e.leituras().length,n+1);assert.equal(e.count(),'');
 const ate2=d.querySelector('[data-conf-data=ate]');ate2.value='2026-12-08';await e.change(ate2);
 assert.ok(d.querySelector('[data-conf-confira]'));assert.equal(e.leituras().length,n+1);
 d.querySelector('[data-conf-data-limpar]').click();await settle();
 assert.deepEqual(atalhos().map(a=>a[1]),[false,true,false]);assert.deepEqual(e.ultima(),{de:'2026-12-01',ate:'2026-12-07',centros:[]});
 assert.equal(e.linhas().length,7);
});

test('M-634 item 5: Tags — as da rota em A–Z, nada marcado = todas; escolhe as colunas sem ler de novo',async()=>{
 const e=await setup(),{d}=e,n=e.leituras().length,botao=()=>d.querySelector('[data-conf-menu=tag]');
 await e.menu('tag');
 assert.deepEqual(e.opcoes('tag'),TAGS_AZ.map(t=>[t,false]));
 assert.deepEqual([...d.querySelectorAll('[data-conf-menu-box=tag] .catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 assert.equal(e.cabeca()[1].length,6,'nada marcado = todas');
 await e.marca('tag','.pi');
 assert.deepEqual(e.cabeca(),[['Data','Pedidos conferidos'],['.pi']]);assert.equal(botao().textContent,'Tags (1)');assert.ok(botao().classList.contains('is-filtered'));
 assert.deepEqual(e.total(),['Total','4']);assert.equal(e.count(),'7 dias · 4 pedidos conferidos');
 assert.ok(d.querySelector('[data-conf-menu-box=tag]'),'o menu fica aberto');
 await e.marca('tag','.cd');
 assert.deepEqual(e.cabeca()[1],['.cd','.pi']);assert.equal(e.count(),'7 dias · 1.241 pedidos conferidos');
 // O mesmo número em duas colunas à vista conta uma vez.
 await e.marca('tag','.sp');assert.deepEqual(e.total(),['Total','1.237','4','2']);assert.equal(e.count(),'7 dias · 1.242 pedidos conferidos');
 // Tags E Layout: escondida em qualquer um dos dois, ela some.
 await e.coluna('.cd',false);assert.deepEqual(e.cabeca()[1],['.pi','.sp']);
 await e.coluna('.cd',true);await e.coluna('.ci',false);assert.deepEqual(e.cabeca()[1],['.cd','.pi','.sp'],'a .ci não está marcada na Tags');
 await e.marca('tag','.ci');assert.deepEqual(e.cabeca()[1],['.cd','.pi','.sp'],'marcada na Tags, mas escondida no Layout');
 await e.coluna('.ci',true);
 await e.abre('tag');d.querySelector('[data-conf-limpar=tag]').click();await settle();
 assert.equal(e.cabeca()[1].length,6);assert.equal(botao().textContent,'Tags');assert.ok(!botao().classList.contains('is-filtered'));
 d.querySelector('[data-conf-marcar-todas=tag]').click();await settle();
 assert.ok(e.opcoes('tag').every(o=>o[1]));assert.equal(e.cabeca()[1].length,6);assert.equal(botao().textContent,'Tags');
 assert.equal(e.leituras().length,n,'as Tags não leem de novo');
});

test('M-634 item 6: Centro de custo — a lista da rota em A–Z, "Marcar todas · Limpar"; mudar lê de novo com ?centro=',async()=>{
 const e=await setup(),{d,f}=e,botao=()=>d.querySelector('[data-conf-menu=centro]');
 await e.menu('centro');
 assert.deepEqual(e.opcoes('centro'),[['Celular',false],['Eletro',false],['Mala',false]]);
 assert.deepEqual([...d.querySelectorAll('[data-conf-menu-box=centro] .catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 await e.marca('centro','Mala');
 assert.deepEqual(e.ultima(),{de:'2026-12-01',ate:'2026-12-07',centros:['Mala']});
 assert.equal(e.count(),'7 dias · 1.234 pedidos conferidos');assert.equal(botao().textContent,'Centro de custo (1)');assert.ok(botao().classList.contains('is-filtered'));
 assert.deepEqual(e.linhas().filter(l=>l.slice(1).some(v=>v!=='—')),[['04/12/2026','1.234','—','—','—','—','—']]);
 assert.deepEqual(e.total(),['Total','1.234','—','—','—','—','—']);
 // A lista não encolhe com o filtro; a caixinha fica marcada.
 assert.deepEqual(e.opcoes('centro'),[['Celular',false],['Eletro',false],['Mala',true]]);
 await e.marca('centro','Eletro');
 assert.deepEqual(e.ultima().centros,['Eletro','Mala']);assert.equal(e.count(),'7 dias · 1.238 pedidos conferidos');
 // Todas marcadas = todos (sem ?centro=, como nenhuma); Limpar também.
 d.querySelector('[data-conf-marcar-todas=centro]').click();await settle();
 assert.deepEqual(e.ultima().centros,[]);assert.equal(e.count(),'7 dias · 1.244 pedidos conferidos');assert.equal(botao().textContent,'Centro de custo');
 const n=e.leituras().length;
 d.querySelector('[data-conf-limpar=centro]').click();await settle();
 assert.equal(e.leituras().length,n,'o mesmo filtro não lê de novo');assert.deepEqual(e.opcoes('centro').map(o=>o[1]),[false,false,false]);
 // A lista vem sempre da rota (nunca fixa no código).
 f.centros=['Insumos','eletro'];await e.atualizar();await e.menu('centro');
 assert.deepEqual(e.opcoes('centro').map(o=>o[0]),['eletro','Insumos']);
});

test('M-634 item 9: Layout — Data e cada armazém, caixinha e "Filtrar"; coluna escondida sai da tabela, do Total, do contador e do Excel; guardado',async()=>{
 const e=await setup(),{d,w}=e;
 const lay=await e.layout();
 assert.ok(lay.classList.contains('p2-layout-menu'));
 assert.deepEqual([...lay.querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar','Ordem original']);
 assert.deepEqual([...lay.querySelectorAll('.p2-layout-row')].map(r=>[r.querySelector('label').textContent,r.querySelector('input').checked,r.querySelector('.p2-layout-link').textContent]),
  [['Data',true,'Filtrar'],...TAGS_AZ.map(t=>[t,true,'Filtrar'])]);
 // A Data fica à esquerda (sem alça); os armazéns mudam de ordem (a alça do app.js).
 assert.equal(lay.querySelector('[data-conf-coluna-row=data] .ordem-alca'),null);
 assert.equal(lay.querySelectorAll('.ordem-alca[data-conf-ordem]').length,6);
 // Esconder a .ci: sai da tabela, do Total e do contador; fica neste navegador.
 await e.coluna('.ci',false);
 assert.deepEqual(e.cabeca()[1],['.cd','.dv','.pi','.ra','.sp']);assert.deepEqual(e.total(),['Total','1.237','—','4','—','2']);
 assert.equal(e.count(),'7 dias · 1.242 pedidos conferidos');
 assert.deepEqual(JSON.parse(w.localStorage.getItem('erp.produtos2.conferencia.tags_escondidas')),['.ci']);
 assert.equal(w.localStorage.getItem('erp.produtos2.movimentacao.tags_escondidas'),null,'a chave da Movimentação não muda');
 // A Data escondida: as linhas continuam e o Total fica só com os números.
 await e.coluna('data',false);
 assert.deepEqual(e.cabeca(),[['Pedidos conferidos'],['.cd','.dv','.pi','.ra','.sp']]);assert.equal(e.linhas().length,7);
 assert.deepEqual(e.linhas()[0],['2','—','1','—','1']);assert.deepEqual(e.total(),['1.237','—','4','—','2']);
 assert.deepEqual(JSON.parse(w.localStorage.getItem('erp.produtos2.conferencia.colunas')),{data:false});
 // Limpar: nenhuma coluna à vista — o aviso, "N dias · 0 pedidos conferidos" e o Excel desligado.
 d.querySelector('[data-conf-colunas-limpar]').click();await settle();
 assert.equal(e.tabela().querySelector('.empty').textContent,'Nenhuma coluna à vista.');assert.equal(e.tabela().querySelector('tfoot'),null);
 assert.equal(e.count(),'7 dias · 0 pedidos conferidos');assert.ok(d.querySelector('[data-conf-excel]').disabled);
 // Só a Data também é "nenhuma coluna" (de armazém).
 await e.coluna('data',true);assert.equal(e.tabela().querySelector('.empty').textContent,'Nenhuma coluna à vista.');
 d.querySelector('[data-conf-colunas-todas]').click();await settle();
 assert.deepEqual(e.cabeca(),[['Data','Pedidos conferidos'],TAGS_AZ]);assert.ok(!d.querySelector('[data-conf-excel]').disabled);
 // Recarregar: as escolhas ficam (a tag nova nasce à vista).
 await e.coluna('.ra',false);await e.coluna('data',false);
 const guardado=['colunas','tags_escondidas'].map(k=>w.localStorage.getItem(`erp.produtos2.conferencia.${k}`));
 const novo=await setup(({w,f})=>{w.localStorage.setItem('erp.produtos2.conferencia.colunas',guardado[0]);w.localStorage.setItem('erp.produtos2.conferencia.tags_escondidas',guardado[1]);f.tags=[...TAGS,'.zz'];});
 assert.deepEqual(novo.cabeca(),[['Pedidos conferidos'],['.cd','.ci','.dv','.pi','.sp','.zz']]);
});

test('M-634 item 9: "Filtrar" de cada coluna — datas e quantidades ("—" no zero); a linha escondida sai do Total, do contador e do Excel',async()=>{
 const e=await setup(),{d}=e,botao=()=>d.querySelector('[data-conf-menu=layout]');
 assert.deepEqual(await e.valores('t:.cd'),[['—',true],['1',true],['2',true],['1.234',true]]);
 assert.deepEqual((await e.valores('data')).map(v=>v[0]),DIAS7);
 // Sem o "—" da .cd: só os dias com pedido na .cd.
 await e.desmarca('t:.cd','0');
 assert.deepEqual(e.linhas().map(l=>l[0]),['01/12/2026','04/12/2026','07/12/2026']);
 assert.deepEqual(e.total(),['Total','1.237','—','—','2','—','1']);assert.equal(e.count(),'3 dias · 1.239 pedidos conferidos');
 assert.ok(botao().classList.contains('is-filtered'));assert.equal(d.querySelector('[data-conf-filtrar="t:.cd"]').textContent,'Filtro ligado');
 assert.ok(d.querySelector('[data-conf-filtrar-box="t:.cd"]'),'o quadro fica aberto');
 // E sem o 04/12 pela Data.
 await e.desmarca('data','2026-12-04');
 assert.deepEqual(e.linhas().map(l=>l[0]),['01/12/2026','07/12/2026']);assert.deepEqual(e.total(),['Total','3','—','—','2','—','1']);
 assert.equal(e.count(),'2 dias · 5 pedidos conferidos');
 const [,cab,lin]=await e.excel();
 assert.deepEqual(cab,['Data',...TAGS_AZ]);assert.deepEqual(lin,[['01/12/2026',2,0,0,1,0,1],['07/12/2026',1,0,0,1,0,0],['Total',3,0,0,2,0,1]]);
 // Limpar o "Filtrar": nenhuma linha (o Excel fechou o menu).
 await e.filtrar('data');d.querySelector('[data-conf-nenhuma="data"]').click();await settle();
 assert.equal(d.querySelector('table.conf-grid tbody .empty').textContent,'Nenhum dia corresponde aos filtros.');
 assert.equal(e.count(),'0 dias · 0 pedidos conferidos');assert.deepEqual(e.total(),['Total','—','—','—','—','—','—']);
 d.querySelector('[data-conf-excel]').click();await settle();assert.equal(e.notice(),'Nenhum dia corresponde aos filtros.');
 await e.filtrar('data');d.querySelector('[data-conf-todas="data"]').click();await settle();
 await e.filtrar('t:.cd');d.querySelector('[data-conf-todas="t:.cd"]').click();await settle();
 assert.equal(e.linhas().length,7);assert.ok(!botao().classList.contains('is-filtered'));
 // Como na Movimentação, a coluna escondida não desliga o filtro dela.
 await e.desmarca('t:.pi','0');await e.coluna('.pi',false);
 assert.deepEqual(e.linhas().map(l=>l[0]),['01/12/2026','03/12/2026','07/12/2026']);assert.ok(botao().classList.contains('is-filtered'));
});

test('M-634 item 9: a ordem dos armazéns pelo Layout (a alça do app.js) e "Ordem original"',async()=>{
 const e=await setup(),{d,w}=e;
 w.HTMLElement.prototype.getBoundingClientRect=function(){
  const lista=this.closest('.p2-layout-menu')?.querySelector('.p2-layout-options'),r=(top,height)=>({top,height,bottom:top+height,left:0,right:0,width:0,x:0,y:top});
  if(!lista||this===lista||!lista.contains(this))return lista?r(this===lista?40:0,this===lista?24*lista.children.length:720):r(0,0);
  let linha=this;while(linha.parentElement!==lista)linha=linha.parentElement;
  return r(40+24*[...lista.children].indexOf(linha)+Number(/,\s*(-?[\d.]+)px\)/.exec(linha.style.transform)?.[1]||0),24);
 };
 const alca=t=>d.querySelector(`[data-conf-ordem="${t}"]`),meio=el=>el.getBoundingClientRect().top+12;
 const ponteiro=(tipo,alvo,y)=>alvo.dispatchEvent(new w.PointerEvent(tipo,{bubbles:true,cancelable:true,pointerId:1,buttons:tipo==='pointerup'?0:1,clientX:50,clientY:y}));
 await e.layout();
 // A .sp levada para cima da .cd.
 const sp=alca('.sp');ponteiro('pointerdown',sp,meio(sp));ponteiro('pointermove',sp,meio(alca('.cd'))-6);ponteiro('pointerup',d.body,0);
 d.querySelector('[data-conf-coluna-row] label').click();await settle();
 assert.deepEqual(e.cabeca()[1],['.sp','.cd','.ci','.dv','.pi','.ra']);
 assert.deepEqual(JSON.parse(w.localStorage.getItem('erp.produtos2.conferencia.tags_ordem')),['.sp','.cd','.ci','.dv','.pi','.ra']);
 assert.ok(d.querySelector('[data-conf-coluna=data]').checked,'o clique de soltar não desmarca');
 const [,cab]=await e.excel();assert.deepEqual(cab,['Data','.sp','.cd','.ci','.dv','.pi','.ra']);
 await e.layout();d.querySelector('[data-conf-ordem-original]').click();await settle();
 assert.deepEqual(e.cabeca()[1],TAGS_AZ);assert.equal(w.localStorage.getItem('erp.produtos2.conferencia.tags_ordem'),null);
});

test('M-634 item 10: Excel — as colunas e as linhas à vista, a linha Total no fim, números como número e o período no nome',async()=>{
 const e=await setup(),{d}=e;
 const [aba,cab,lin,opcoes]=await e.excel();
 assert.deepEqual(plain(e.t.baixados),['conferencia-2026-12-01-a-2026-12-07.xlsx']);
 assert.equal(aba,'Conferência');assert.deepEqual(cab,['Data',...TAGS_AZ]);
 assert.deepEqual(lin,[
  ['01/12/2026',2,0,0,1,0,1],['02/12/2026',0,0,0,0,0,0],['03/12/2026',0,1,0,2,0,0],['04/12/2026',1234,0,0,0,0,0],
  ['05/12/2026',0,1,0,0,0,1],['06/12/2026',0,0,0,0,0,0],['07/12/2026',1,0,0,1,0,0],['Total',1237,2,0,4,0,2],
 ]);
 assert.deepEqual(opcoes.left,[0],'a Data à esquerda; o resto centralizado');
 assert.equal(e.notice(),'Planilha com 7 dias baixada.');
 // Sem a Data e sem a .ci, só Hoje: o Total só com os números e o nome com o dia.
 await e.coluna('data',false);await e.coluna('.ci',false);
 await e.menu('data');await e.change(d.querySelector('[data-conf-atalho=hoje]'),true);
 const [,cab2,lin2,op2]=await e.excel();
 assert.equal(e.t.baixados.at(-1),'conferencia-2026-12-07.xlsx');
 assert.deepEqual(cab2,['.cd','.dv','.pi','.ra','.sp']);assert.deepEqual(lin2,[[1,0,1,0,0],[1,0,1,0,0]]);assert.deepEqual(op2.left,[]);
 assert.equal(e.notice(),'Planilha com 1 dia baixada.');
 // Só as tags marcadas na Tags.
 await e.marca('tag','.pi');const [,cab3]=await e.excel();assert.deepEqual(cab3,['.pi']);
});

test('M-634: o clique não vaza (nem para as outras abas, nem delas para cá); redesenho de cada minuto mantém foco e menu; entrar de novo relê',async()=>{
 const e=await setup(),{d,f,t}=e;
 for(const k of ['data','tag','centro','layout'])await e.menu(k);
 assert.deepEqual([t.estado().confMenu,t.estado().movMenu,t.estado().anuMenu,t.estado().catalogMenu],['layout','','',''],'os menus das outras abas não abrem');
 // Voltar à janela (foco) não lê as listas de Cadastros › Produtos nesta aba.
 const antes=f.calls.length;e.w.dispatchEvent(new e.w.Event('focus'));await settle();assert.deepEqual(f.calls.slice(antes),[]);
 // Redesenho de cada minuto: não relê; o menu e o foco ficam.
 await e.menu('tag');const caixa=d.querySelector('[data-conf-marca=tag][value=".pi"]');caixa.focus();
 const n=e.leituras().length;await t.refresh();await settle();
 assert.equal(e.leituras().length,n);assert.ok(d.querySelector('[data-conf-menu-box=tag]'));
 assert.equal(d.activeElement,d.querySelector('[data-conf-marca=tag][value=".pi"]'));assert.notEqual(d.activeElement,caixa);
 // Esc fecha o menu e devolve o foco ao botão; o clique fora também fecha.
 d.activeElement.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
 assert.equal(d.querySelector('[data-conf-menu-box]'),null);assert.equal(d.activeElement,d.querySelector('[data-conf-menu=tag]'));
 await e.menu('centro');d.body.click();assert.equal(d.querySelector('[data-conf-menu-box]'),null);
 // Na Movimentação: a barra dela e nada daqui; voltar relê, sem menu aberto.
 await e.menu('layout');
 d.querySelector('[data-products-view=movimentacao]').click();await settle();
 assert.ok(d.getElementById('movimentacao-bar'));assert.equal(d.getElementById('conferencia-bar'),null);assert.equal(d.body.dataset.productsTab,'movimentacao');
 d.querySelector('[data-mov-menu=layout]').click();await settle();
 assert.equal(t.estado().movMenu,'layout');assert.equal(d.querySelector('[data-conf-menu-box]'),null);
 const m=e.leituras().length;await e.entrar();
 assert.equal(e.leituras().length,m+1,'entrar de novo relê');assert.equal(d.querySelector('[data-conf-menu-box]'),null);
});

test('M-634: uma função só — a Data e a ordem do Layout são as do app.js; a aba só chama',()=>{
 const js=fs.readFileSync(path.join(assets,'product-conferencia.js'),'utf8'),sem=js.replace(/\/\*[\s\S]*?\*\//g,'').replace(/^\s*\/\/.*$/gm,'');
 for(const f of ['periodoDoAtalho(','periodoCaixinhas(','ordemLista(','ordemAlca(','ordemOriginal(','movPeriodoValido(','xlsxWorkbook('])assert.ok(sem.includes(f),'a aba usa '+f);
 assert.doesNotMatch(sem,/function\s+(diasAntes|hojeBrasilia|ordemLista)\b|Últimos 30 dias|Arraste para mudar a ordem|Bling/);
 // A rota da M-633 (só leitura) e, desde a M-871, a do Financeiro (M-870): o único envio da aba é o da janela
 // "Financeiro" (confFinPedir).
 assert.deepEqual([...new Set(sem.match(/\/api\/[\w/-]+/g))],['/api/estoque/conferencia','/api/estoque/conferencia/financeiro']);
 assert.equal((sem.match(/method\s*:/g)||[]).length,1);assert.match(sem,/async function confFinPedir\(metodo,rota,corpo\)\{\s*const r=await fetch\(`\$\{CONF_FIN_ROTA\}\/\$\{rota\}`,\{method:metodo,/);
});

// ─── 11/12/2026 (dono: "a aba Conferência é só do administrador"): atrás do portão, o /me decide o nível. Quem entra
// por tag (nível "movimentacao": Controle de Estoque "ver" + tag) NÃO vê a aba nem cai nela; o administrador (o ERP
// inteiro) continua igual. De 07/12 (M-634) a 11/12 ela aparecia para os dois. ───
const EU={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true}},stock_tags:['pi'],erp:false,erp_movimentacao:true};
// Eduardo 12/12/2026 ("Em estoque é pro pessoal ver só movimentação"): o Gerente do Estoque, no nível restrito, só com
// a caixinha "Estoque — aba Gerente" do grupo (permissions.estoque_gerente). EU (o pessoal do estoque de hoje) não a
// tem: só a Movimentação. EU_GERENTE: o mesmo, com a caixinha marcada no grupo.
const EU_GERENTE={...EU,permissions:{...EU.permissions,estoque_gerente:{view:true,edit:false,delete:false}}};
const ADMIN={id:'u-adm',name:'adm',role:'admin',status:'active',permissions:{},stock_tags:[],erp:true,erp_movimentacao:false};
// 08/12/2026 (Marco: "queria que fosse possível também arrastar a própria coluna"): a coluna arrastada pelo próprio
// cabeçalho na tabela (ordemTh, app.js; as regras do arrasto estão no pedidos2.cjs). Aqui cada título tem 100px, um
// ao lado do outro; leva(de,ate) solta o título `de` na borda esquerda do `ate` (entra antes dele).
function arrastaTh(w,d){
 const antes=w.HTMLElement.prototype.getBoundingClientRect,espera=ms=>new Promise(r=>setTimeout(r,ms));
 w.HTMLElement.prototype.getBoundingClientRect=function(){
  if(this.matches('thead th')){const i=[...this.parentElement.children].indexOf(this);return {left:100*i,right:100*i+100,width:100,top:10,bottom:34,height:24,x:100*i,y:10};}
  return this.matches('table')?{left:0,right:3000,width:3000,top:10,bottom:610,height:600,x:0,y:10}:antes.call(this);
 };
 const pt=(tipo,alvo,x)=>alvo.dispatchEvent(new w.PointerEvent(tipo,{bubbles:true,cancelable:true,pointerId:1,buttons:tipo==='pointerup'?0:1,clientX:x,clientY:20}));
 return async(de,ate)=>{const x=ate.getBoundingClientRect().left+2;pt('pointerdown',de,de.getBoundingClientRect().left+50);pt('pointermove',de,x);pt('pointerup',d.body,x);de.click();await espera(5);};
}
const antesDe=(lista,id,alvo)=>{const r=lista.filter(k=>k!==id);r.splice(r.indexOf(alvo),0,id);return r;};
test('08/12: Conferência — o armazém (a coluna) é arrastado pelo próprio cabeçalho; a Data e "Pedidos conferidos" ficam; o Layout e a chave seguem',async()=>{
 const e=await setup(),{d,w}=e,leva=arrastaTh(w,d);
 const ths=()=>[...d.querySelectorAll('table.conf-grid thead th[data-conf-ordem-th]')],tags=()=>ths().map(t=>t.getAttribute('data-conf-ordem-th'));
 const antes=tags();assert.deepEqual(antes,e.cabeca()[1]);assert.ok(antes.length>2);
 assert.equal(d.querySelectorAll('table.conf-grid thead tr:first-child th[data-ordem-th]').length,0);
 await leva(ths().at(-1),ths()[0]);
 const depois=[antes.at(-1),...antes.slice(0,-1)];
 assert.deepEqual(tags(),depois);assert.deepEqual(e.cabeca()[1],depois);
 assert.deepEqual(JSON.parse(w.localStorage.getItem('erp.produtos2.conferencia.tags_ordem')).filter(t=>depois.includes(t)),depois);
 const lay=await e.layout();assert.deepEqual([...lay.querySelectorAll('.ordem-alca[data-conf-ordem]')].map(a=>a.getAttribute('data-conf-ordem')).filter(t=>depois.includes(t)),depois);
});

// M-795 (11/12/2026): por tag, o Estoque abre no Gerente (a 1ª aba) de quem o vê (Eduardo 12/12: só com a caixinha do
// grupo; sem ela, na Movimentação). Os testes daqui tratam da aba que abria até
// 11/12 (Produtos de consulta, senão Movimentação): depois de abrir, o clique nela (`aba`); `aba:null` = como abriu.
async function setupPortao(me,{prepara,hash='products',aba}={}){
 const pagina=html.replace('<body>','<body data-erp-portao="1" class="embedded">');
 const dom=new JSDOM(pagina,{url:`http://127.0.0.1:8765/erp?embed=1#${hash}`,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake();f.me=me;prepara?.(f);
 w.Date=class extends w.Date{constructor(...a){if(a.length)super(...a);else super(Date.parse(AGORA));}static now(){return Date.parse(AGORA);}};
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 // Os relógios da tela (setInterval) ficam à mão: o teste bate os de 1 minuto na hora, sem esperar.
 const relogios=[],relogio=w.setInterval;w.setInterval=(fn,ms,...a)=>{relogios.push({fn,ms});return relogio.call(w,fn,ms,...a);};
 w.eval(code+`
;window.__nivel={nivel:()=>erpNivel,barrados:()=>erpBarrados.slice(),rotas:()=>ERP_ROTAS_MOVIMENTACAO.slice(),vista:()=>productsView,
 guardar:k=>{productsView=k;},desenhar:()=>render(),ir:k=>{productsView=k;render();},naTela:()=>confNaTela(),pagina:()=>conferenciaPage()};
window.__confTeste={planilhas:[],baixados:[],refresh:()=>render(),estado:()=>({confMenu,movMenu})};
xlsxWorkbook=(o=>(...a)=>{window.__confTeste.planilhas.push(JSON.parse(JSON.stringify(a)));return o(...a);})(xlsxWorkbook);
xlsxDownload=(nome)=>{window.__confTeste.baixados.push(nome);};`);
 await settle(12);
 const e=ajudantes({dom,w,d,f,n:w.__nivel,t:w.__confTeste});
 e.relogios=relogios;
 e.caminhos=()=>f.calls.map(c=>c.path);
 e.abas=()=>[...d.querySelectorAll('#products-view-tabs [role=tab]')].map(b=>b.textContent);
 e.aba=async k=>{d.querySelector(`[data-so-aba="${k}"]`).click();await settle();};
 e.marcada=()=>d.querySelector('#products-view-tabs [role=tab][aria-selected=true]').textContent;
 const qual=aba===undefined?(me?.erp_produtos?'consulta':'movimentacao'):aba,botao=qual&&d.querySelector(`[data-so-aba="${qual}"]`);
 if(botao&&botao.getAttribute('aria-selected')!=='true'){botao.click();await settle(12);}
 return e;
}
const ROTAS_DO_NIVEL=['/api/auth/me','/api/estoque/consulta','/api/estoque/movimentacao','/api/estoque/movimentacao/entradas','/api/estoque/movimentacao/saidas','/api/estoque/check'];

test('11/12 (dono): quem entra por tag não vê a Conferência — só a Movimentação (Eduardo 12/12: o Gerente só com a caixinha do grupo); a rota dela saiu das do nível (as da Movimentação ficam)',async()=>{
 const e=await setupPortao(EU,{prepara:f=>{f.tags=['.pi'];}}),{d}=e;
 assert.equal(e.n.nivel(),'movimentacao');
 assert.deepEqual(e.abas(),['Movimentação']);assert.equal(e.marcada(),'Movimentação');
 assert.equal(d.querySelector('[data-so-aba=conferencia]'),null);assert.equal(d.querySelector('[data-products-view=conferencia]'),null);
 assert.ok(!/Conferência/.test(d.getElementById('products-view-tabs').textContent));
 assert.ok(d.querySelector('[data-mov-tela]'),'a Movimentação, como antes');assert.equal(d.querySelector('[data-conf-tela]'),null);
 assert.equal(d.body.dataset.productsTab,'movimentacao');assert.equal(d.getElementById('title').textContent,'Estoque');
 assert.deepEqual(plain(e.n.rotas()),ROTAS_DO_NIVEL,'sem /api/estoque/conferencia; as da Movimentação, a consulta e o ✓ intactos');
 assert.equal(e.leituras().length,0);assert.equal(JSON.stringify(e.n.barrados()),'[]');
 // Com duas tags, igual.
 const duas=await setupPortao({...EU,stock_tags:['pi','ci']},{prepara:f=>{f.tags=['.pi','.ci'];}});
 assert.deepEqual(duas.abas(),['Movimentação']);assert.equal(duas.leituras().length,0);
 // Com a caixinha do Gerente no grupo: M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (até 12/12, Gerente e
 // Movimentação); só a Movimentação. A Conferência continua fora.
 const comGerente=await setupPortao(EU_GERENTE,{prepara:f=>{f.tags=['.pi'];}});
 assert.deepEqual(comGerente.abas(),['Movimentação']);assert.equal(comGerente.leituras().length,0);
});

test('11/12 (dono): por tag, toda tentativa de abrir a Conferência (clique, productsView guardado, relógio de 1 minuto, endereço, tecla) cai na Movimentação e a tela nunca chama /api/estoque/conferencia',async()=>{
 const e=await setupPortao(EU),{d,w}=e;
 const naMovimentacao=como=>{
  assert.equal(e.n.vista(),'movimentacao',como);assert.equal(d.body.dataset.productsTab,'movimentacao',como);
  assert.ok(d.querySelector('[data-mov-tela]'),como);assert.equal(d.querySelector('[data-conf-tela]'),null,como);assert.equal(d.getElementById('conferencia-bar'),null,como);
  assert.deepEqual(e.abas(),['Movimentação'],como);assert.equal(e.marcada(),'Movimentação',como);
  assert.equal(e.n.naTela(),false,como);assert.equal(e.leituras().length,0,como);
 };
 naMovimentacao('ao abrir');
 // 1. O clique: a aba de antes (uma tela que ficou aberta), posta à mão na fileira; e o botão das abas do ERP inteiro.
 d.getElementById('products-view-tabs').insertAdjacentHTML('beforeend','<button type="button" role="tab" data-so-aba="conferencia">Conferência</button>');
 d.querySelector('[data-so-aba=conferencia]').click();await settle();naMovimentacao('clique na aba antiga');
 d.getElementById('products-view-tabs').insertAdjacentHTML('beforeend','<button type="button" data-products-view="conferencia">Conferência</button>');
 d.querySelector('[data-products-view=conferencia]').click();await settle();e.n.desenhar();await settle();naMovimentacao('clique no botão do ERP inteiro');
 // 2. O productsView que ficou guardado de antes (um passo antigo): o desenho seguinte devolve a Movimentação.
 e.n.guardar('conferencia');assert.equal(e.n.naTela(),false,'nem com o productsView trocado por baixo a aba "está na tela"');
 e.n.desenhar();await settle();naMovimentacao('productsView guardado');
 e.n.ir('conferencia');await settle();naMovimentacao('productsView + desenho');
 // 3. Os relógios de 1 minuto da tela (o da Conferência inclusive) e o redesenho de cada minuto.
 const minuto=e.relogios.filter(r=>r.ms===60000);assert.ok(minuto.length>=2,'os relógios de 1 minuto existem');
 e.n.guardar('conferencia');for(const r of minuto)r.fn();await settle();
 await e.t.refresh();await settle();naMovimentacao('relógio e redesenho de cada minuto');
 // 4. O endereço: o hash trocado com a tela aberta e o Voltar/Avançar do navegador.
 w.location.hash='#products/conferencia';w.dispatchEvent(new w.HashChangeEvent('hashchange'));
 w.dispatchEvent(new w.PopStateEvent('popstate',{state:{erpStep:0}}));await settle();e.n.desenhar();await settle();naMovimentacao('hash e Voltar');
 // 5. A tecla: com o productsView trocado por baixo, nenhuma tecla (nem o clique fora) acorda a Conferência.
 e.n.guardar('conferencia');
 for(const key of ['Escape','Enter',' ','ArrowRight','ArrowLeft','Tab'])d.querySelector('[data-so-aba=movimentacao]').dispatchEvent(new w.KeyboardEvent('keydown',{key,bubbles:true,cancelable:true}));
 d.body.click();await settle();e.n.desenhar();await settle();naMovimentacao('tecla');
 // A função da aba, chamada à força, não lê (confEnsure).
 e.n.pagina();await settle();assert.equal(e.leituras().length,0,'conferenciaPage() à força não lê');
 e.n.desenhar();await settle();naMovimentacao('depois de tudo');
 // Nunca pediu a rota, e nem tentou (nada ficou barrado no nivel.js): só o /me e a Movimentação.
 assert.ok(!e.caminhos().includes('/api/estoque/conferencia'));assert.equal(JSON.stringify(e.n.barrados()),'[]');
 assert.ok(e.caminhos().every(c=>['/api/auth/me','/api/estoque/movimentacao'].includes(c)),JSON.stringify(e.caminhos()));
 // E se algo da tela pedisse a rota, o nivel.js não deixaria sair.
 await assert.rejects(w.fetch('/api/estoque/conferencia?de=2026-12-01&ate=2026-12-07'),/Fora do acesso desta tela/);
 assert.deepEqual(plain(e.n.barrados()),['/api/estoque/conferencia']);assert.equal(e.leituras().length,0);
});

test('11/12 (dono): por tag, o endereço da Conferência (F5 em #products/conferencia, #conferencia) não a abre (M-795: abre a 1ª aba — o Gerente para quem tem a caixinha, Eduardo 12/12; senão a Movimentação); a Movimentação continua, sem a rota',async()=>{
 for(const hash of ['products/conferencia','conferencia','products']){
  // Eduardo 12/12: sem a caixinha do Gerente, o endereço abre a Movimentação (a única aba); a Conferência, nunca.
  const sem=await setupPortao(EU,{hash,aba:null});
  assert.deepEqual(sem.abas(),['Movimentação'],hash);assert.equal(sem.marcada(),'Movimentação',hash);assert.equal(sem.n.vista(),'movimentacao',hash);
  assert.ok(sem.d.querySelector('[data-mov-tela]'),hash);assert.equal(sem.d.querySelector('[data-conf-tela]'),null,hash);assert.equal(sem.d.getElementById('gerente-moldura'),null,hash);
  assert.equal(sem.w.location.hash,'#products',hash);assert.equal(sem.leituras().length,0,hash);assert.equal(JSON.stringify(sem.n.barrados()),'[]',hash);
  // M-795: com a caixinha, o endereço abria a entrada (o Gerente, a 1ª aba). M-823 (Eduardo 12/12/2026): o Gerente é só do administrador:
  // com a caixinha, igual a sem ela — a Movimentação; a Conferência, nunca.
  const e=await setupPortao(EU_GERENTE,{hash,aba:null}),{d,w}=e;
  assert.deepEqual(e.abas(),['Movimentação'],hash);assert.equal(e.marcada(),'Movimentação',hash);assert.equal(e.n.vista(),'movimentacao',hash);
  assert.equal(d.querySelector('[data-conf-tela]'),null,hash);assert.equal(d.getElementById('gerente-moldura'),null,hash);
  assert.equal(w.location.hash,'#products',hash);assert.equal(e.leituras().length,0,hash);assert.equal(JSON.stringify(e.n.barrados()),'[]',hash);
  await e.aba('movimentacao');assert.ok(d.querySelector('[data-mov-tela]'),hash);
  assert.equal(e.leituras().length,0,hash);assert.equal(JSON.stringify(e.n.barrados()),'[]',hash);
 }
});

test('11/12 (dono): com Produtos e Movimentação, Produtos · Movimentação (e o Gerente só com a caixinha, Eduardo 12/12); só com a Produtos de consulta, a tentativa cai nela',async()=>{
 const tres=await setupPortao({...EU,erp_produtos:true,permissions:{...EU.permissions,estoque_produtos:{view:true}}});
 assert.deepEqual(tres.abas(),['Movimentação','Produtos']);assert.equal(tres.marcada(),'Produtos');
 const tresG=await setupPortao({...EU_GERENTE,erp_produtos:true,permissions:{...EU_GERENTE.permissions,estoque_produtos:{view:true}}});
 // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (até 12/12, Gerente · Movimentação · Produtos).
 assert.deepEqual(tresG.abas(),['Movimentação','Produtos']);assert.equal(tresG.marcada(),'Produtos');
 tres.n.ir('conferencia');await settle();
 assert.equal(tres.n.vista(),'movimentacao');assert.equal(tres.marcada(),'Movimentação');assert.ok(tres.d.querySelector('[data-mov-tela]'));assert.equal(tres.d.querySelector('[data-conf-tela]'),null);
 await tres.aba('consulta');assert.equal(tres.marcada(),'Produtos');assert.ok(tres.d.querySelector('[data-cons-tela]'));
 assert.equal(tres.leituras().length,0);assert.equal(JSON.stringify(tres.n.barrados()),'[]');
 const so=await setupPortao({...EU,erp_movimentacao:false,erp_produtos:true,permissions:{estoque_produtos:{view:true}}});
 assert.deepEqual(so.abas(),['Produtos']);
 so.d.getElementById('products-view-tabs').insertAdjacentHTML('beforeend','<button type="button" role="tab" data-so-aba="conferencia">Conferência</button>');
 so.d.querySelector('[data-so-aba=conferencia]').click();await settle();
 so.n.ir('conferencia');await settle();
 assert.equal(so.n.vista(),'consulta');assert.deepEqual(so.abas(),['Produtos']);assert.equal(so.marcada(),'Produtos');
 assert.ok(so.d.querySelector('[data-cons-tela]'));assert.equal(so.d.querySelector('[data-conf-tela]'),null);assert.equal(so.d.querySelector('[data-mov-tela]'),null);
 assert.equal(so.d.body.dataset.productsTab,'products');
 assert.equal(so.leituras().length,0);assert.equal(JSON.stringify(so.n.barrados()),'[]');
 assert.ok(so.caminhos().every(c=>['/api/auth/me','/api/estoque/consulta'].includes(c)),JSON.stringify(so.caminhos()));
});

test('11/12 (dono): o administrador (o ERP inteiro, atrás do portão) vê e usa a Conferência igual a antes',async()=>{
 const e=await setupPortao(ADMIN),{d}=e;
 assert.equal(e.n.nivel(),'completo');
 assert.deepEqual([...d.querySelectorAll('#products-view-tabs [data-products-view]')].map(b=>b.textContent),['Gerente','Anúncios','Conferência','Movimentação','Produto x Anúncio','Produtos']);
 assert.equal(e.leituras().length,0,'só lê ao entrar na aba');
 d.querySelector('[data-products-view=conferencia]').click();await settle();
 assert.equal(d.querySelector('#products-view-tabs .active').dataset.productsView,'conferencia');assert.equal(d.body.dataset.productsTab,'conferencia');
 assert.equal(e.n.vista(),'conferencia');assert.equal(e.n.naTela(),true);
 // A leitura, a barra, a tabela e o Total: os de sempre (todas as tags, com o menu Tags).
 assert.deepEqual(e.leituras().map(c=>[c.params,c.centros,c.method,c.credentials]),[[{de:'2026-12-01',ate:'2026-12-07'},[],'GET','same-origin']]);
 assert.deepEqual(e.botoes(),['Data','Tags','Centro de custo','Layout','Excel','Atualizar']);
 assert.equal(d.querySelector('[data-conf-tag-fixa]'),null);assert.ok(d.querySelector('[data-conf-menu=tag]'));
 assert.deepEqual(e.cabeca(),[['Data','Pedidos conferidos'],TAGS_AZ]);assert.equal(e.count(),'7 dias · 1.244 pedidos conferidos');
 assert.equal(e.total()[0],'Total');assert.equal(e.linhas().length,7);
 // Centro de custo relê com ?centro=; Layout e Excel também.
 await e.marca('centro','Eletro');assert.deepEqual(e.ultima(),{de:'2026-12-01',ate:'2026-12-07',centros:['Eletro']});assert.equal(e.count(),'7 dias · 4 pedidos conferidos');
 await e.coluna('.sp',false);assert.ok(!e.cabeca()[1].includes('.sp'));
 const [,cab,lin]=await e.excel();assert.deepEqual(cab,['Data',...TAGS_AZ.filter(t=>t!=='.sp')]);assert.equal(lin.at(-1)[0],'Total');
 // O redesenho de cada minuto fica na aba e não relê; sair e entrar de novo relê.
 const n=e.leituras().length;await e.t.refresh();await settle();
 for(const r of e.relogios.filter(r=>r.ms===60000))r.fn();await settle();
 assert.equal(e.n.vista(),'conferencia');assert.ok(d.querySelector('[data-conf-tela]'));assert.equal(e.leituras().length,n);
 d.querySelector('[data-products-view=movimentacao]').click();await settle();assert.ok(d.getElementById('movimentacao-bar'));assert.equal(d.getElementById('conferencia-bar'),null);
 d.querySelector('[data-products-view=conferencia]').click();await settle();assert.equal(e.leituras().length,n+1);assert.ok(d.querySelector('[data-conf-tela]'));
 assert.equal(JSON.stringify(e.n.barrados()),'[]');
});

test('11/12 (dono): o administrador que recebe 403 da rota vê "Você não tem acesso à Conferência.", sem "Tentar de novo" (como antes)',async()=>{
 const e=await setupPortao(ADMIN,{prepara:f=>{f.status=403;}}),{d}=e;
 d.querySelector('[data-products-view=conferencia]').click();await settle();
 const aviso=d.querySelector('[data-conf-sem-acesso]');
 assert.equal(aviso.textContent,'Você não tem acesso à Conferência.');assert.equal(aviso.getAttribute('role'),'alert');
 assert.equal(d.querySelector('[data-conf-retry]'),null);assert.equal(e.tabela(),null);
});

// ─── 14/12/2026 (M-871, Prévia 155): a coluna Financeiro (a última), o botão Financeiro depois do Atualizar e a janela
// que gera uma conta a pagar por armazém. A rota da M-870 é de mentira: `pagos` ("tag|número" → dia do lançamento) diz
// o que já foi pago; a prévia e o lançamento contam os pedidos dos dias marcados que faltam pagar. ───
const semNbsp=s=>String(s).replace(/ /g,' ');
function financeiro(e,{pagos=new Map(),fornecedores={'.cd':'mega','.ci':'Armazém CI','.pi':'Piauí Log','.sp':'SP Envios'},regra={'.cd':4.5}}={}){
 const f=e.f,antes=f.handle,fin=f.fin={pagos,fornecedores,regra,corpos:[],falha:{}};
 const dias=(de,ate,centros)=>resposta(de,ate,centros,f).dias.map(dia=>{
  const financeiro={},a_pagar={};
  for(const [t,ns] of Object.entries(dia.pedidos))for(const n of ns){const em=pagos.get(`${t}|${n}`);if(!em)a_pagar[t]=(a_pagar[t]||0)+1;else if(!financeiro[t]||em>financeiro[t])financeiro[t]=em;}
  return {...dia,financeiro,a_pagar};
 });
 f.handle=async(url,options={})=>{
  const u=new URL(url,'http://127.0.0.1:8765'),method=String(options.method||'GET').toUpperCase(),reply=(status,data)=>({ok:status<400,status,json:async()=>plain(data)});
  if(u.pathname==='/api/estoque/conferencia'&&f.status===200){
   await antes(url,options);const params=Object.fromEntries(u.searchParams),centros=u.searchParams.getAll('centro');
   return reply(200,{...resposta(params.de,params.ate,centros,f),financeiro_ativo:true,dias:dias(params.de,params.ate,centros)});
  }
  if(!u.pathname.startsWith('/api/estoque/conferencia/financeiro/'))return antes(url,options);
  const corpo=JSON.parse(options.body),rota=u.pathname.split('/').pop();
  f.calls.push({path:u.pathname,method,credentials:options.credentials});fin.corpos.push([method,rota,corpo]);
  if(fin.falha[rota]){const [status,code,message]=fin.falha[rota];return reply(status,{detail:{code,message}});}
  if(rota==='regra'){for(const [t,v] of Object.entries(corpo.valores_envio)){if(v===null)delete regra[t];else regra[t]=v;}return reply(200,{valores_envio:regra});}
  const marcados=new Set(corpo.dias),porTag={};
  for(const dia of dias(corpo.de,corpo.ate,corpo.centros))if(marcados.has(dia.data))for(const t of corpo.tags)for(const n of dia.pedidos[t]||[])if(!pagos.has(`${t}|${n}`))(porTag[t]??=[]).push(n);
  const armazens=Object.keys(porTag).sort().map(t=>({tag:t,fornecedor_id:fornecedores[t]?`id${t}`:null,fornecedor:fornecedores[t]||null,quantidade:porTag[t].length,valor_envio:regra[t]??null,valor:regra[t]?regra[t]*porTag[t].length:null}));
  if(rota==='previa')return reply(200,{armazens,dias:corpo.dias,disponivel:true,valores_envio:regra});
  for(const [t,ns] of Object.entries(porTag))for(const n of ns)pagos.set(`${t}|${n}`,'2026-12-07');
  return reply(200,{lancado_em:'2026-12-07',contas:armazens.map(a=>({tag:a.tag,quantidade:a.quantidade}))});
 };
 return fin;
}
// A última célula de cada linha do corpo: ['data'|'caixa'|'desligada', texto ou marcada, dica].
const colunaFin=d=>[...d.querySelectorAll('table.conf-grid tbody tr')].map(tr=>{
 const td=tr.lastElementChild,cx=td.querySelector('input'),sp=td.querySelector('span');
 return sp?['data',sp.textContent,sp.title]:cx.disabled?['desligada',cx.checked]:['caixa',cx.checked];
});
const marcarDia=async(e,dia,on=true)=>{await e.change(e.d.querySelector(`[data-conf-fin-dia="${dia}"]`),on);};
const botaoFin=d=>d.querySelector('[data-conf-financeiro]');
const janela=d=>d.getElementById('conf-fin');
const linhasJanela=d=>[...janela(d).querySelectorAll('.conf-fin-tabela tbody tr')].map(tr=>[...tr.children].map(td=>td.querySelector('input')?td.querySelector('input').value:semNbsp(td.textContent)));
const digitar=async(e,tag,valor)=>{const el=janela(e.d).querySelector(`[data-conf-fin-envio="${tag}"]`);el.value=valor;el.dispatchEvent(new e.w.Event('input',{bubbles:true}));await settle();};

test('M-871: sem "financeiro_ativo" (servidor de antes) a aba não muda — nem coluna, nem botão, nem linha no Layout',async()=>{
 const e=await setup(),{d}=e;
 assert.deepEqual(e.cabeca(),[['Data','Pedidos conferidos'],TAGS_AZ]);assert.equal(botaoFin(d),null);
 assert.equal(d.querySelector('.conf-fin'),null);
 const lay=await e.layout();assert.equal(lay.querySelector('[data-conf-coluna=financeiro]'),null);
});

test('M-871 itens 1, 2 e 5: a coluna Financeiro, a última — caixinha, caixinha desligada ou a data; o botão conta os dias marcados; Layout e Excel',async()=>{
 // O dia 01/12 já foi pago em 05/12 (todos os pedidos, nos três armazéns).
 const pagos=new Map([['.cd|400001','2026-12-05'],['.cd|400002','2026-12-05'],['.pi|400003','2026-12-05'],['.sp|400001','2026-12-05']]);
 const e=await setup(x=>financeiro(x,{pagos})),{d,w}=e;
 // Dois andares: a Financeiro ocupa os dois, depois dos armazéns; no Total, vazia.
 assert.deepEqual(e.cabeca(),[['Data','Pedidos conferidos','Financeiro'],TAGS_AZ]);
 const th=d.querySelector('table.conf-grid thead tr:first-child').lastElementChild;
 assert.deepEqual([th.textContent,th.rowSpan,th.dataset.column],['Financeiro',2,'financeiro']);
 assert.equal(d.querySelectorAll('table.conf-grid colgroup col').length,8);assert.ok(d.querySelector('table.conf-grid colgroup').lastElementChild.classList.contains('conf-col-fin'));
 assert.deepEqual(e.total(),['Total','1.237','2','—','4','—','2','']);
 // Lançado: só a data dd/mm, a inteira na dica; sem pedido: caixinha desligada; com pedido por pagar: caixinha.
 assert.deepEqual(colunaFin(d),[['data','05/12','Pagamento gerado em 05/12/2026'],['desligada',false],['caixa',false],['caixa',false],['caixa',false],['desligada',false],['caixa',false]]);
 assert.equal(d.querySelector('[data-conf-dia="2026-12-03"] [data-conf-fin-dia]').getAttribute('aria-label'),'Financeiro de 03/12/2026');
 // O botão logo depois do Atualizar: desligado sem dia marcado; marcados, mostra quantos.
 assert.deepEqual(e.botoes(),['Data','Tags','Centro de custo','Layout','Excel','Atualizar','Financeiro']);
 assert.ok(botaoFin(d).disabled);assert.equal(botaoFin(d).previousElementSibling,d.querySelector('[data-conf-atualizar]'));
 await marcarDia(e,'2026-12-03');await marcarDia(e,'2026-12-04');
 assert.equal(botaoFin(d).textContent,'Financeiro (2)');assert.ok(!botaoFin(d).disabled);
 assert.deepEqual(colunaFin(d).map(c=>c[1]),['05/12',false,true,true,false,false,false]);
 assert.equal(e.leituras().length,1,'marcar não lê de novo');
 await marcarDia(e,'2026-12-04',false);assert.equal(botaoFin(d).textContent,'Financeiro (1)');await marcarDia(e,'2026-12-04');
 // O dia vale pelas colunas à vista: só com a .ci, o 04/12 (só .cd) fica sem pedido e a marca dele não conta.
 await e.marca('tag','.ci');
 assert.deepEqual(colunaFin(d),[['desligada',false],['desligada',false],['caixa',true],['desligada',false],['caixa',false],['desligada',false],['desligada',false]]);
 assert.equal(botaoFin(d).textContent,'Financeiro (1)');
 await e.marca('tag','.ci',false);assert.equal(botaoFin(d).textContent,'Financeiro (2)');
 // Excel: a Financeiro no fim — a data do lançamento ou "—"; vazia no Total.
 const [,cab,lin]=await e.excel();
 assert.deepEqual(cab,['Data',...TAGS_AZ,'Financeiro']);
 assert.deepEqual(lin.map(l=>l.at(-1)),['05/12/2026','—','—','—','—','—','—','']);
 // Layout: a linha Financeiro, a última, sem alça, com o "Filtrar"; escondida, somem a coluna e a conta do botão.
 const lay=await e.layout();
 assert.deepEqual([...lay.querySelectorAll('.p2-layout-row')].map(r=>r.querySelector('label').textContent),['Data',...TAGS_AZ,'Financeiro']);
 assert.equal(lay.querySelector('[data-conf-coluna-row=financeiro] .ordem-alca'),null);
 assert.deepEqual(await e.valores('financeiro'),[['05/12/2026',true],['A pagar',true],['—',true]]);
 await e.desmarca('financeiro','');
 assert.deepEqual(e.linhas().map(l=>l[0]),['01/12/2026','03/12/2026','04/12/2026','05/12/2026','07/12/2026']);
 d.querySelector('[data-conf-todas=financeiro]').click();await settle();assert.equal(e.linhas().length,7);
 await e.change(d.querySelector('[data-conf-coluna=financeiro]'),false);
 assert.deepEqual(e.cabeca(),[['Data','Pedidos conferidos'],TAGS_AZ]);assert.ok(botaoFin(d).disabled);assert.equal(botaoFin(d).textContent,'Financeiro');
 assert.deepEqual(JSON.parse(w.localStorage.getItem('erp.produtos2.conferencia.colunas')),{data:true,financeiro:false});
 await e.change(d.querySelector('[data-conf-coluna=financeiro]'),true);
 assert.deepEqual(JSON.parse(w.localStorage.getItem('erp.produtos2.conferencia.colunas')),{data:true});
 assert.equal(botaoFin(d).textContent,'Financeiro (2)');
});

test('M-871 item 3: a janela Financeiro — subtítulo, Vencimento, a regra com "Salvar regra", a tabela por armazém, o aviso do fornecedor e o Lançar travado',async()=>{
 // Sem fornecedor na .pi; a regra só tem o valor de envio da .cd.
 const e=await setup(x=>financeiro(x,{fornecedores:{'.cd':'mega','.ci':'Armazém CI'}})),{d,f}=e;
 await marcarDia(e,'2026-12-03');await marcarDia(e,'2026-12-04');
 botaoFin(d).click();await settle();
 const j=janela(d);
 assert.ok(j.classList.contains('pm-fin-dialog')&&j.classList.contains('conf-fin-dialog'));
 assert.equal(j.querySelector('h2').textContent,'Financeiro');
 assert.equal(j.querySelector('[data-conf-fin-sub]').textContent,'2 dias marcados (03/12 a 04/12) · uma conta a pagar por armazém');
 // A prévia: o período, os Centros de custo e as colunas que a tabela mostra, e só os dias marcados.
 assert.deepEqual(f.fin.corpos,[['POST','previa',{de:'2026-12-01',ate:'2026-12-07',dias:['2026-12-03','2026-12-04'],centros:[],tags:TAGS_AZ}]]);
 assert.equal(j.querySelector('[data-conf-fin-venc]').value,'2026-12-07','Vencimento: hoje');
 assert.match(j.querySelector('.conf-fin-regra').textContent,/^Regra da Conferência: Valor de envio de cada armazém × pedidos conferidosSalvar regra$/);
 assert.deepEqual([...j.querySelectorAll('.conf-fin-tabela thead th')].map(th=>th.textContent),['Armazém','Fornecedor','Pedidos conferidos','Valor de envio (R$)','Valor']);
 assert.deepEqual(linhasJanela(d),[['.cd','mega','1.234','4,50','R$ 5.553,00'],['.ci','Armazém CI','1','','—'],['.pi','— (cadastrar na Tag de envio)','2','','—']]);
 assert.deepEqual([...j.querySelectorAll('.conf-fin-tabela tfoot td')].map(td=>semNbsp(td.textContent)),['3 contas a pagar','1.237','','—']);
 assert.equal(j.querySelector('[data-conf-fin-aviso]').textContent,'Falta o fornecedor de .pi: escolha em Cadastros › Estoque › Tag de envio, coluna Fornecedor.');
 assert.ok(j.querySelector('[data-conf-fin-aviso]').classList.contains('pm-fin-aviso'));
 assert.equal(j.querySelector('[data-conf-fin-nota]').textContent,'Ao lançar: os dias recebem a data na coluna Financeiro e na Movimentação. Excluir a conta na Contas libera os dias.');
 assert.deepEqual([...j.querySelectorAll('.form-footer button')].map(b=>[b.textContent,b.disabled]),[['Cancelar',false],['Lançar',true]]);
 // Digitar o valor de envio: a conta da linha e o total na hora; inválido fica vermelho e trava o "Salvar regra".
 await digitar(e,'.ci','3');await digitar(e,'.pi','2,5');
 assert.deepEqual(linhasJanela(d).map(l=>l[4]),['R$ 5.553,00','R$ 3,00','R$ 5,00']);
 assert.equal(semNbsp(j.querySelector('[data-conf-fin-total]').textContent),'R$ 5.561,00');
 assert.ok(j.querySelector('[data-conf-fin-lancar]').disabled,'falta o fornecedor da .pi');
 await digitar(e,'.ci','abc');
 assert.ok(j.querySelector('[data-conf-fin-envio=".ci"]').classList.contains('is-invalido'));assert.ok(j.querySelector('[data-conf-fin-regra]').disabled);
 assert.equal(semNbsp(j.querySelector('[data-conf-fin-total]').textContent),'—');
 // "Salvar regra": grava os valores da janela (vazio tira) e avisa ali mesmo; nada é lançado.
 await digitar(e,'.ci','3,10');await digitar(e,'.pi','');
 j.querySelector('[data-conf-fin-regra]').click();await settle();
 assert.deepEqual(f.fin.corpos.at(-1),['PUT','regra',{valores_envio:{'.cd':4.5,'.ci':3.1,'.pi':null}}]);
 assert.equal(j.querySelector('[data-conf-fin-regra-msg]').textContent,'Regra salva.');
 assert.deepEqual(f.calls.filter(c=>c.path.includes('/financeiro/')).map(c=>[c.method,c.credentials]),[['POST','same-origin'],['PUT','same-origin']]);
 // Cancelar fecha; a tabela e as marcas ficam.
 j.querySelector('[data-conf-fin-cancelar]').click();await settle();
 assert.equal(janela(d),null);assert.equal(botaoFin(d).textContent,'Financeiro (2)');assert.equal(f.fin.pagos.size,0);
});

test('M-871 item 4: Lançar chama a rota, fecha a janela, recarrega e os dias mostram a data; 409 relê a prévia com o aviso; 422 só avisa',async()=>{
 const e=await setup(x=>financeiro(x,{regra:{'.cd':4.5,'.ci':3,'.pi':2}})),{d,f}=e;
 await marcarDia(e,'2026-12-03');await marcarDia(e,'2026-12-04');
 botaoFin(d).click();await settle();
 let j=janela(d);const ir=()=>janela(d).querySelector('[data-conf-fin-lancar]');
 assert.ok(!ir().disabled,'fornecedor e valor de envio em todos os armazéns');
 // Sem o Vencimento, o Lançar trava.
 const venc=j.querySelector('[data-conf-fin-venc]');
 venc.value='';await e.change(venc);assert.ok(ir().disabled);venc.value='2026-12-20';await e.change(venc);assert.ok(!ir().disabled);
 // 422 do servidor: o aviso na janela, sem reler.
 f.fin.falha.lancar=[422,'sem_valor_envio','Falta o valor de envio de .pi.'];
 ir().click();await settle();
 assert.equal(janela(d).querySelector('.p2-dialog-error').textContent,'Falta o valor de envio de .pi.');assert.ok(!janela(d).querySelector('.p2-dialog-error').hidden);
 assert.equal(f.fin.corpos.filter(c=>c[1]==='previa').length,1);
 // 409 (os pedidos mudaram): relê a prévia e mantém o aviso.
 f.fin.falha.lancar=[409,'mudou','Os pedidos destes dias mudaram. Abra o Financeiro de novo.'];
 ir().click();await settle();
 assert.equal(f.fin.corpos.filter(c=>c[1]==='previa').length,2);
 assert.equal(janela(d).querySelector('.p2-dialog-error').textContent,'Os pedidos destes dias mudaram. Abra o Financeiro de novo.');
 assert.equal(linhasJanela(d).length,3);
 // Agora vai: o corpo leva o Vencimento, os valores de envio e as quantidades que a janela mostrou.
 f.fin.falha={};const leituras=e.leituras().length;
 ir().click();await settle();
 assert.deepEqual(f.fin.corpos.at(-1),['POST','lancar',{de:'2026-12-01',ate:'2026-12-07',dias:['2026-12-03','2026-12-04'],centros:[],tags:TAGS_AZ,vencimento:'2026-12-20',valores_envio:{'.cd':4.5,'.ci':3,'.pi':2},quantidades:{'.cd':1234,'.ci':1,'.pi':2}}]);
 assert.equal(janela(d),null,'a janela fecha');
 assert.equal(e.notice(),'3 contas a pagar lançadas em Financeiro › Contas.');
 assert.equal(e.leituras().length,leituras+1,'recarrega');
 assert.deepEqual(colunaFin(d),[['caixa',false],['desligada',false],['data','07/12','Pagamento gerado em 07/12/2026'],['data','07/12','Pagamento gerado em 07/12/2026'],['caixa',false],['desligada',false],['caixa',false]]);
 assert.equal(botaoFin(d).textContent,'Financeiro');assert.ok(botaoFin(d).disabled);
 // Um dia só: o subtítulo no singular; Esc fecha.
 await marcarDia(e,'2026-12-05');botaoFin(d).click();await settle();j=janela(d);
 assert.equal(j.querySelector('[data-conf-fin-sub]').textContent,'1 dia marcado (05/12) · uma conta a pagar por armazém');
 assert.deepEqual(linhasJanela(d).map(l=>[l[0],l[2]]),[['.ci','1'],['.sp','1']]);
 j.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));await settle();
 assert.equal(janela(d),null);
});
