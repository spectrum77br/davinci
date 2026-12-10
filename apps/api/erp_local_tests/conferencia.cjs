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
 assert.deepEqual([...d.querySelectorAll('#products-view-tabs [data-products-view]')].map(b=>b.textContent),['Anúncios','Produto x Anúncio','Produtos','Movimentação','Conferência']);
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
 // Só a rota da M-633, só leitura.
 assert.deepEqual([...new Set(sem.match(/\/api\/[\w/-]+/g))],['/api/estoque/conferencia']);assert.doesNotMatch(sem,/method\s*:/);
});

// ─── M-258: atrás do portão, quem não é administrador vê a Conferência ao lado da Movimentação (só das suas tags) ───
const EU={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true}},stock_tags:['pi'],erp:false,erp_movimentacao:true};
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

async function setupPortao(me,prepara){
 const pagina=html.replace('<body>','<body data-erp-portao="1" class="embedded">');
 const dom=new JSDOM(pagina,{url:'http://127.0.0.1:8765/erp?embed=1#products',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake();f.me=me;prepara?.(f);
 w.Date=class extends w.Date{constructor(...a){if(a.length)super(...a);else super(Date.parse(AGORA));}static now(){return Date.parse(AGORA);}};
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(code+`
;window.__nivel={nivel:()=>erpNivel,barrados:()=>erpBarrados.slice(),rotas:()=>ERP_ROTAS_MOVIMENTACAO.slice()};
window.__confTeste={planilhas:[],baixados:[],refresh:()=>render(),estado:()=>({confMenu,movMenu})};
xlsxWorkbook=(o=>(...a)=>{window.__confTeste.planilhas.push(JSON.parse(JSON.stringify(a)));return o(...a);})(xlsxWorkbook);
xlsxDownload=(nome)=>{window.__confTeste.baixados.push(nome);};`);
 await settle(12);
 const e=ajudantes({dom,w,d,f,n:w.__nivel,t:w.__confTeste});
 e.caminhos=()=>f.calls.map(c=>c.path);
 e.abas=()=>[...d.querySelectorAll('#products-view-tabs [role=tab]')].map(b=>b.textContent);
 e.aba=async k=>{d.querySelector(`[data-so-aba="${k}"]`).click();await settle();};
 return e;
}

test('M-634 itens 1 e 5 (M-258): quem só tem acesso por tag vê a Conferência depois da Movimentação; "Tags: .pi" travado; Centro de custo da rota',async()=>{
 const e=await setupPortao(EU,f=>{f.tags=['.pi'];f.centros=['Eletro','Celular'];}),{d}=e;
 assert.equal(e.n.nivel(),'movimentacao');
 assert.ok(e.n.rotas().includes('/api/estoque/conferencia'),'a rota liberada no nivel.js');
 assert.deepEqual(e.abas(),['Movimentação','Conferência','Gerente']);assert.equal(e.leituras().length,0,'só lê ao entrar na aba');
 await e.aba('conferencia');
 assert.equal(d.querySelector('[role=tab][aria-selected=true]').textContent,'Conferência');assert.equal(d.body.dataset.productsTab,'conferencia');
 assert.equal(d.getElementById('title').textContent,'Estoque');
 assert.deepEqual(e.ultima(),{de:'2026-12-01',ate:'2026-12-07',centros:[]});
 // Nada barrado no caminho; só o /me e as rotas das abas.
 assert.equal(JSON.stringify(e.n.barrados()),'[]');
 assert.ok(e.caminhos().every(c=>['/api/auth/me','/api/estoque/movimentacao','/api/estoque/conferencia'].includes(c)),JSON.stringify(e.caminhos()));
 // Tags: uma só = rótulo cinza, sem seta, travado (sem menu).
 const tag=d.querySelector('[data-conf-tag-fixa]');
 assert.equal(tag.textContent,'Tags: .pi');assert.ok(tag.disabled);assert.equal(tag.querySelector('svg'),null);assert.ok(tag.classList.contains('mov-tag-fixa'));
 assert.equal(d.querySelector('[data-conf-menu=tag]'),null);
 assert.deepEqual(e.cabeca(),[['Data','Pedidos conferidos'],['.pi']]);assert.deepEqual(e.total(),['Total','4']);assert.equal(e.count(),'7 dias · 4 pedidos conferidos');
 // O Centro de custo vem da rota (também para quem só tem acesso por tag) e lê de novo com ?centro=.
 await e.menu('centro');assert.deepEqual(e.opcoes('centro'),[['Celular',false],['Eletro',false]]);
 await e.marca('centro','Eletro');assert.deepEqual(e.ultima().centros,['Eletro']);assert.equal(e.count(),'7 dias · 2 pedidos conferidos');
 // Layout e Excel também.
 await e.coluna('data',false);assert.deepEqual(e.total(),['2']);
 const [,cab,lin]=await e.excel();assert.deepEqual(cab,['.pi']);assert.equal(lin.at(-1)[0],2);
 assert.ok(!/Bling/.test(d.getElementById('content').textContent));
 // De volta à Movimentação, e à Conferência de novo (relê).
 await e.aba('movimentacao');assert.ok(d.querySelector('[data-mov-tela]'));assert.equal(d.body.dataset.productsTab,'movimentacao');
 const n=e.leituras().length;await e.aba('conferencia');assert.equal(e.leituras().length,n+1);
 assert.equal(JSON.stringify(e.n.barrados()),'[]');
});

test('M-634 (M-258): com Produtos e Movimentação, as três abas; só Produtos, sem a Conferência; 403 = sem acesso, sem "Tentar de novo"',async()=>{
 const tres=await setupPortao({...EU,erp_produtos:true,permissions:{...EU.permissions,estoque_produtos:{view:true}}});
 assert.deepEqual(tres.abas(),['Produtos','Movimentação','Conferência','Gerente']);
 const so=await setupPortao({...EU,erp_movimentacao:false,erp_produtos:true,permissions:{estoque_produtos:{view:true}}});
 assert.deepEqual(so.abas(),['Produtos','Gerente']);
 const e=await setupPortao(EU,f=>{f.status=403;}),{d}=e;await e.aba('conferencia');
 const aviso=d.querySelector('[data-conf-sem-acesso]');
 assert.equal(aviso.textContent,'Você não tem acesso à Conferência.');assert.equal(aviso.getAttribute('role'),'alert');
 assert.equal(d.querySelector('[data-conf-retry]'),null);assert.equal(e.tabela(),null);
 // Com duas tags, o menu (as da rota).
 const duas=await setupPortao({...EU,stock_tags:['pi','ci']},f=>{f.tags=['.pi','.ci'];});await duas.aba('conferencia');
 assert.equal(duas.d.querySelector('[data-conf-tag-fixa]'),null);await duas.menu('tag');assert.deepEqual(duas.opcoes('tag'),[['.ci',false],['.pi',false]]);
});
