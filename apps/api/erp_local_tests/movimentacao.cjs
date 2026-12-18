// M-256 (Estoque, antigo Produtos 2, 02/12/2026): a aba Movimentação, com as telas de verdade do ERP (os
// arquivos na ordem do index.html) num navegador de mentira (jsdom). Nada sai daqui: o fetch dublê
// responde as três rotas do contrato da M-253 (itens 1–3: GET /api/estoque/movimentacao,
// /movimentacao/entradas e /movimentacao/saidas) e o POST /api/estoque/check, e guarda o que a tela pediu.
// O computador fica em UTC (process.env.TZ) e o relógio da tela é o do teste: o "Hoje" tem de ser o dia
// de Brasília, nunca o do computador.
//   NODE_PATH=…/apps/web/node_modules node erp_local_tests/movimentacao.cjs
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
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const plain=v=>JSON.parse(JSON.stringify(v));
// Os títulos na ordem das colunas. M-383: o cabeçalho tem dois andares; no lugar do "Estoque", as tags e o Total.
const cabecas=d=>[...d.querySelectorAll('table.mov-grid thead tr:first-child th')].flatMap(th=>th.dataset.column==='estoque'?[...d.querySelectorAll('table.mov-grid thead tr:nth-child(2) th')]:[th]).map(th=>th.textContent);

// 22:30 de 02/12 em Brasília = 01:30 de 03/12 em UTC (o computador).
const AGORA='2026-12-03T01:30:00Z';
function linha(sku,o={}){
 return {sku,nome:o.nome??`Produto ${sku}`,descricao:o.descricao??o.nome??`Produto ${sku}`,produto_modelo:o.produto_modelo??null,cor:o.cor??null,
  categoria:o.categoria===undefined?'Celular':o.categoria,centro_custo:o.centro_custo??null,situacao:o.situacao??'Ativo',tag:o.tag===undefined?'.sp':o.tag,
  entrada:o.entrada??0,saida:o.saida??0,saldo:o.saldo??0,reserva:o.reserva??0,conferido:!!o.conferido,conferido_por:o.conferido?'harry potter':null,conferido_em:o.conferido?'2026-12-02T12:00:00-03:00':null,
  // M-379 a M-381: o que o servidor diz de cada código (sem o `o.numero`, a resposta de antes delas).
  ...(o.numero?{numero:o.numero,tag_envio:o.tag_envio??null,condicao:o.condicao??null,pedidos_enviados:o.enviados??[],pedidos_conferidos:o.conferidos??[]}:{})};
}
// As linhas fora de ordem (a tela ordena por Código, com o número na ordem) e 120 de enchimento (2 páginas).
function linhas(de,ate){
 const varios=de!==ate;
 return [
  linha('c900',{nome:'Capa <b>X</b> & "aspas"',descricao:'Capa <b>X</b> & "aspas"',categoria:null,tag:null,saldo:-2}),
  linha('b001.12',{nome:'Mala B001 12',categoria:'Mala',tag:null}),
  linha('a001.pi',{nome:'Fone A001 Preto .pi',descricao:'Fone A001',produto_modelo:'A001',cor:'Preto',categoria:'Acessórios',tag:'.pi',entrada:7,saida:4,saldo:30}),
  linha('b001.8',{nome:'Mala B001 8',categoria:'Mala',tag:null,saldo:5}),
  linha('a001.ci',{nome:'Fone A001 Preto .ci',descricao:'Fone A001',produto_modelo:'A001',cor:'Preto',categoria:'Acessórios',tag:'.ci',saida:11,saldo:423,reserva:1,conferido:varios}),
  ...Array.from({length:120},(_,i)=>linha(`f${i}`,{saldo:1})),
 ];
}
// Entradas do a001.pi: 6 lançamentos "Ajuste automático" (sem nome) e, com quem, o da pessoa.
const ENTRADAS={'a001.pi':[
 {data_hora:'2026-12-02T13:15:00Z',quem:null,quantidade:2,observacao:'Ajuste automático'},
 ...[12,11,10,9,8].map(h=>({data_hora:`2026-12-02T${h}:00:00Z`,quem:null,quantidade:1,observacao:'Ajuste automático'})),
]};
// Saídas: a001.ci = 11 pedidos (V 311841 a V 311741); a001.pi = 1 venda, 1 manual e 1 sem nome.
const SAIDAS={
 'a001.ci':Array.from({length:11},(_,i)=>({data_hora:`2026-12-02T${String(20-i).padStart(2,'0')}:00:00Z`,quem:null,quantidade:1,observacao:null,pedido:String(311841-10*i)})),
 'a001.pi':[
  {data_hora:'2026-12-02T15:00:00Z',quem:null,quantidade:1,observacao:null,pedido:'311900'},
  {data_hora:'2026-12-02T14:00:00Z',quem:'harry <i>potter</i>',quantidade:2,observacao:'avaria',pedido:null},
  {data_hora:'2026-12-02T13:00:00Z',quem:null,quantidade:1,observacao:'Ajuste automático',pedido:null},
 ],
};
function fake(){
 const f={calls:[],agora:AGORA,hold:null,pending:[],listaStatus:200,quadroStatus:200,checkStatus:200,mudar:null,envelope:false,
  state:{products:[{sku:'dg088.ci',name:'Celular DG088',kind:'simple',components:[],balances:[{depot:'geral',physical:'9',reserved:'0',available:'9'}]}],deposits:[{id:'geral',name:'Geral'}],orders:[],purchases:[],movements:[],events:[],accounts:[]}};
 f.handle=async(url,options={})=>{
  const u=new URL(url,'http://127.0.0.1:8765'),method=String(options.method||'GET').toUpperCase(),params=Object.fromEntries(u.searchParams);
  f.calls.push({path:u.pathname,params,method,credentials:options.credentials});
  const reply=(status,data)=>({ok:status<400,status,json:async()=>plain(data)});
  let r;
  if(u.pathname==='/api/erp-local/state')r=reply(200,f.state);
  else if(u.pathname==='/api/estoque/movimentacao'){
   let rows=linhas(params.de,params.ate);if(f.mudar)rows=f.mudar(rows,params);
   // f.tags: a resposta de hoje ({data, periodo, tags_envio}, M-379); sem ela, a lista sem as tags de envio.
   r=f.listaStatus===200?reply(200,f.tags?{data:rows,periodo:{de:params.de,ate:params.ate},tags_envio:f.tags}:f.envelope?{produtos:rows}:rows):reply(f.listaStatus,{detail:{code:'erp_fora',message:'Não foi possível ler a movimentação.'}});
  }else if(u.pathname==='/api/estoque/movimentacao/entradas')r=f.quadroStatus===200?reply(200,ENTRADAS[params.sku]||[]):reply(f.quadroStatus,{});
  // M-1018: f.saidas troca as Saídas de um código (as com canal e numero_loja da M-1017).
  else if(u.pathname==='/api/estoque/movimentacao/saidas')r=f.quadroStatus===200?reply(200,f.saidas?.[params.sku]||SAIDAS[params.sku]||[]):reply(f.quadroStatus,{});
  // 12/12/2026: f.checkPor(params) → [status, code] de um código só (sem ele, ou null, valem checkStatus e checkCodigo).
  else if(u.pathname==='/api/estoque/check'&&method==='POST'){const [st,cod]=f.checkPor?.(params)||[f.checkStatus,f.checkCodigo];r=st===200?reply(200,{ok:true}):reply(st,{detail:st===403?{code:cod||'forbidden'}:st===401?{code:'unauthenticated'}:'erro'});}
  // 05/12/2026: a aba Produtos só para consultar.
  else if(u.pathname==='/api/estoque/consulta')r=f.consultaStatus?reply(f.consultaStatus,{}):reply(200,{data:f.consulta||[],tags_envio:f.consultaTags||[]});
  // M-258: o /api/auth/me decide o nível atrás do portão (f.meStatus 0 = sem resposta).
  else if(u.pathname==='/api/auth/me'){if(f.meStatus===0)throw new TypeError('sem rede');r=reply(f.meStatus||200,f.me??null);}
  else if(/^\/api\/(produto-regras|produto-cadastros|produto-midias)\//.test(u.pathname))r=reply(503,{});
  // M-300: a rota leve do saldo (sem f.mudancas, como o ERP de antes: 404).
  else if(u.pathname==='/api/erp-local/stock-changes'&&f.mudancas)r=reply(200,f.mudancas(params));
  else r=reply(404,{});
  if(f.hold&&f.hold(u.pathname,params,method))return new Promise(res=>f.pending.push({path:u.pathname,params,soltar:()=>res(r)}));
  return r;
 };
 return f;
}
async function setup(){
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake();
 // O relógio da tela é o do teste (f.agora): o Date.now() e o new Date() sem nada (o hojeBrasilia() do app.js,
 // "uma função só" com o Pedidos 2, lê o new Date()).
 w.Date=class extends w.Date{constructor(...a){if(a.length)super(...a);else super(Date.parse(f.agora));}static now(){return Date.parse(f.agora);}};
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 // Um eval só; a ponte (só do teste) relê o state (o redesenho de cada minuto do modo consulta), mostra o
 // estado das outras abas e guarda as planilhas em vez de baixar.
 w.eval(code+`
;window.__movTeste={planilhas:[],baixados:[],refresh:()=>refresh(),relerJa:()=>{clearTimeout(movRelerTimer);movRelerTimer=0;movRelidoEm=-Infinity;},estado:()=>({anuMenu,catalogMenu,productBarMenu,movMenu,movAtalho,movDe,movAte})};
xlsxWorkbook=(o=>(...a)=>{window.__movTeste.planilhas.push(plainCopy(a));return o(...a);})(xlsxWorkbook);
function plainCopy(a){return JSON.parse(JSON.stringify(a));}
xlsxDownload=(nome)=>{window.__movTeste.baixados.push(nome);};`);
 await settle();
 d.querySelector('nav [data-page=products]').click();await settle();
 const e={dom,w,d,f,t:w.__movTeste};
 e.entrar=async()=>{d.querySelector('[data-products-view=movimentacao]').click();await settle();};
 e.leituras=()=>f.calls.filter(c=>c.path==='/api/estoque/movimentacao');
 e.ultima=()=>e.leituras().at(-1).params;
 e.quadros=()=>f.calls.filter(c=>c.path.startsWith('/api/estoque/movimentacao/'));
 e.checks=()=>f.calls.filter(c=>c.path==='/api/estoque/check');
 e.heads=()=>cabecas(d);
 e.skus=()=>[...d.querySelectorAll('table.mov-grid tbody tr[data-mov-row]')].map(tr=>tr.dataset.movRow);
 e.row=sku=>d.querySelector(`table.mov-grid tr[data-mov-row="${sku}"]`);
 e.cell=(sku,head)=>{const i=e.heads().indexOf(head);assert.ok(i>=0,'coluna à vista: '+head);return e.row(sku).children[i];};
 e.text=(sku,head)=>e.cell(sku,head).textContent;
 e.abrir=async(sku,head)=>{e.cell(sku,head).querySelector('button').click();await settle();};
 e.count=()=>d.querySelector('[data-mov-count]').textContent;
 e.change=async(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();};
 e.data=async(k,v)=>{const i=d.querySelector(`[data-mov-data="${k}"]`);i.value=v;await e.change(i);};
 e.atalhos=()=>[...d.querySelectorAll('[data-mov-atalho]')].map(i=>[i.parentElement.textContent,i.checked]);
 e.quadro=()=>d.querySelector('[data-mov-quadro]');
 e.quadroLinhas=()=>[...e.quadro().querySelectorAll('tbody tr')].map(tr=>[...tr.children].map(td=>td.textContent));
 e.notice=()=>d.getElementById('notice').textContent;
 e.menu=async k=>{d.querySelector(`[data-mov-menu="${k}"]`).click();await settle();};
 return e;
}

test('M-256 itens 1, 2, 3 e 5: a aba depois de Produtos, só a rota da lista, a barra e a tabela por Código',async()=>{
 const e=await setup(),{d,f}=e;
 // 07/12/2026 (M-634): e a Conferência logo depois dela (conferencia.cjs).
 assert.deepEqual([...d.querySelectorAll('#products-view-tabs [data-products-view]')].map(b=>b.textContent),['Anúncios','Conferência','Movimentação','Produto x Anúncio','Produtos']);
 const antes=f.calls.length;
 await e.entrar();
 assert.equal(d.querySelector('#products-view-tabs .active').dataset.productsView,'movimentacao');
 assert.equal(d.body.dataset.productsTab,'movimentacao','a moldura escolhe a ajuda da aba por esta marca');
 // Abre em Hoje, pelo dia de Brasília (o computador está em 03/12, UTC): uma leitura, com o cookie.
 assert.deepEqual(e.leituras().map(c=>c.params),[{de:'2026-12-02',ate:'2026-12-02'}]);
 assert.equal(e.leituras()[0].credentials,'same-origin');
 assert.deepEqual(f.calls.slice(antes).map(c=>c.path).filter(p=>!p.startsWith('/api/flex/')),['/api/estoque/movimentacao'],'sem state, /api/erp-local nem /api/produto-*');
 // A barra: só a busca, os 3 filtros (M-627: sem a Categoria), Data, Layout, Excel e Atualizar; à direita, a contagem.
 const bar=d.getElementById('movimentacao-bar');
 assert.ok(bar.classList.contains('catalog-bar'));
 assert.equal(bar.querySelector('[name=query]').getAttribute('placeholder'),'Buscar por SKU ou descrição...');
 assert.deepEqual([...bar.querySelectorAll(':scope > .catalog-bar-filter > button, :scope > button')].map(b=>b.textContent.trim()),['Estoque','Tags','Situação','Data','Layout','Excel','Atualizar']);
 assert.ok(d.querySelector('[data-mov-menu=data]').classList.contains('is-filtered'),'Data: filtro sempre ligado');
 assert.ok(d.querySelector('[data-mov-atualizar]').classList.contains('catalog-bar-primary'));
 assert.equal(d.querySelectorAll('[data-mov-excel] svg').length,1,'Excel sem a seta');
 assert.equal(e.count(),'125 produtos · 0 conferidos');
 // A tabela: Descrição à esquerda e as 14 do centro (M-383, M-386 e M-627); por Código, com o número na ordem.
 assert.deepEqual(e.heads(),['Descrição','Produto modelo','Cor','Condição','Código','Centro de custo','Produto categoria','Total','Entrada','Saída','Saldo','Reserva','Pedidos enviados','Pedidos conferidos','Conferido','Financeiro']);
 assert.deepEqual(e.skus().slice(0,6),['a001.ci','a001.pi','b001.8','b001.12','c900','f0']);
 assert.equal(e.skus()[15],'f10','f10 depois de f9');
 assert.equal(d.querySelector('table.mov-grid').style.minWidth,'1514px','240 da Descrição + 1274 das colunas');
 assert.ok(d.querySelector('table.mov-grid').classList.contains('p2-list'),'o visual da lista Produtos');
 // Vazio e zero "—", menos o Saldo; a Descrição sem clique e com o nome inteiro na dica.
 assert.deepEqual([...e.row('b001.12').children].map(td=>td.textContent),['Mala B001 12','—','—','—','b001.12','—','Mala','0','—','—','0','—','','','',''],'sem os pedidos na resposta: vazia, nunca "—"');
 assert.deepEqual(['Descrição','Produto modelo','Cor','Entrada','Saída','Saldo','Reserva'].map(h=>e.text('a001.ci',h)),['Fone A001','A001','Preto','—','11','423','1']);
 assert.equal(e.cell('a001.ci','Descrição').getAttribute('title'),'Fone A001 Preto .ci');
 assert.equal(e.cell('a001.ci','Descrição').querySelector('button,a'),null);
 assert.equal(e.text('c900','Saldo'),'-2');
 // < e >: o texto da linha é texto, nunca HTML.
 assert.equal(e.text('c900','Descrição'),'Capa <b>X</b> & "aspas"');assert.equal(e.row('c900').querySelector('b'),null);
 // Entrada e Saída com número são o link; o zero, não.
 assert.ok(e.cell('a001.pi','Entrada').querySelector('button[data-mov-abrir]'));
 assert.equal(e.cell('a001.ci','Entrada').querySelector('button'),null);
 // Páginas de 100, como a lista Produtos.
 assert.equal(d.querySelector('.mov-pager span').textContent,'1–100 de 125');
 d.querySelector('[data-mov-pagina="1"]').click();await settle();
 assert.equal(d.querySelector('.mov-pager span').textContent,'101–125 de 125');assert.equal(e.skus().length,25);
 d.querySelector('[data-mov-pagina="-1"]').click();await settle();
 assert.equal(e.skus()[0],'a001.ci');
 assert.equal(e.leituras().length,1,'páginas não releem');
});

test('M-256 item 4: Data — Hoje, os atalhos (uma só), De e Até, Limpar, data inválida e a virada do dia',async()=>{
 const e=await setup(),{d,f,t}=e;await e.entrar();
 await e.menu('data');
 const box=d.querySelector('[data-mov-menu-box=data]');
 // Ordem: Limpar; as caixinhas; o traço (.pv-data); De e Até.
 // As caixinhas são as do Pedidos 2 (periodoCaixinhas do app.js, "uma função só").
 assert.deepEqual([...box.children].map(c=>c.className),['catalog-bar-menu-head','catalog-bar-options pv-data-atalhos','pv-data']);
 assert.equal(box.querySelector('.catalog-bar-menu-head').textContent,'Limpar');
 assert.deepEqual(e.atalhos(),[['Hoje',true],['Últimos 7 dias',false],['Últimos 30 dias',false]]);
 assert.deepEqual([...box.querySelectorAll('.pv-data-linha')].map(l=>[l.querySelector('span').textContent,l.querySelector('input').value]),[['De','2026-12-02'],['Até','2026-12-02']]);
 // Marcar outra troca, preenche De e Até e lê na hora, com o menu aberto.
 await e.change(d.querySelector('[data-mov-atalho="7"]'),true);
 assert.deepEqual(e.ultima(),{de:'2026-11-26',ate:'2026-12-02'});
 assert.deepEqual(e.atalhos().map(a=>a[1]),[false,true,false]);
 assert.ok(d.querySelector('[data-mov-menu-box=data]'),'o menu continua aberto');
 await e.change(d.querySelector('[data-mov-atalho="30"]'),true);
 assert.deepEqual(e.ultima(),{de:'2026-11-03',ate:'2026-12-02'});
 // Desmarcar volta a Hoje.
 await e.change(d.querySelector('[data-mov-atalho="30"]'),false);
 assert.deepEqual(e.ultima(),{de:'2026-12-02',ate:'2026-12-02'});assert.deepEqual(e.atalhos().map(a=>a[1]),[true,false,false]);
 // Mexer em De desmarca e vale o digitado.
 await e.data('de','2026-11-20');
 assert.deepEqual(e.ultima(),{de:'2026-11-20',ate:'2026-12-02'});assert.deepEqual(e.atalhos().map(a=>a[1]),[false,false,false]);
 // Invertida, futura ou vazia: "Confira De e Até.", sem ler.
 const lidas=e.leituras().length;
 await e.data('ate','2026-11-19');
 assert.equal(d.querySelector('[data-mov-confira]').textContent,'Confira De e Até.');
 assert.equal(d.querySelector('table.mov-grid'),null,'no lugar da lista');
 await e.data('ate','2026-12-03');
 assert.ok(d.querySelector('[data-mov-confira]'),'Até no futuro (03/12 ainda não chegou em Brasília)');
 await e.data('ate','');
 assert.ok(d.querySelector('[data-mov-confira]'),'vazia');
 await e.data('de','');
 assert.ok(d.querySelector('[data-mov-confira]'),'De e Até vazios');
 assert.equal(e.leituras().length,lidas,'nada foi lido');
 // Limpar volta a Hoje.
 d.querySelector('[data-mov-data-limpar]').click();await settle();
 assert.deepEqual(e.ultima(),{de:'2026-12-02',ate:'2026-12-02'});
 assert.equal(d.querySelector('[data-mov-confira]'),null);
 // O redesenho de cada minuto não relê no mesmo dia; com o dia virado (00:30 de 03/12 em Brasília), relê
 // com o Hoje novo.
 const n=e.leituras().length;
 await t.refresh();await settle();
 assert.equal(e.leituras().length,n,'mesmo dia: não relê');
 f.agora='2026-12-03T03:30:00Z';
 await t.refresh();await settle();
 assert.deepEqual(e.ultima(),{de:'2026-12-03',ate:'2026-12-03'});
 // Últimos 30 dias em 05/01/2027 começa em 07/12/2026; o Atualizar refaz De e Até antes de ler.
 await e.change(d.querySelector('[data-mov-atalho="30"]'),true);
 f.agora='2027-01-05T12:00:00Z';
 d.querySelector('[data-mov-atualizar]').click();await settle();
 assert.deepEqual(e.ultima(),{de:'2026-12-07',ate:'2027-01-05'});
 // Data digitada não muda sozinha quando o dia vira.
 assert.equal(d.querySelector('[data-mov-menu-box=data]'),null,'o clique no Atualizar (fora do menu) fecha o menu');
 await e.menu('data');await e.data('de','2027-01-02');const m=e.leituras().length;
 f.agora='2027-01-06T12:00:00Z';await t.refresh();await settle();
 assert.equal(e.leituras().length,m);assert.deepEqual([t.estado().movDe,t.estado().movAte],['2027-01-02','2027-01-05']);
});

test('M-256 itens 6 e 7: Entrada e Saída abrem o quadro — abrir, trocar, fechar, Atualizar e o número que some',async()=>{
 const e=await setup(),{d,f}=e;await e.entrar();
 assert.equal(e.quadro(),null,'sem número clicado, a lista na tela toda');assert.equal(d.querySelector('.mov-split'),null);
 await e.abrir('a001.pi','Entrada');
 assert.deepEqual(e.quadros().map(c=>[c.path,c.params]),[['/api/estoque/movimentacao/entradas',{sku:'a001.pi',de:'2026-12-02',ate:'2026-12-02'}]]);
 assert.ok(d.querySelector('.mov-split.p2-split .mov-side.p2-side'),'o quadro à direita, no lugar do estoque da lista Produtos');
 assert.equal(d.querySelector('[data-mov-quadro-titulo]').textContent,'Entradas · 02/12/2026');
 assert.equal(d.querySelector('[data-mov-quadro-total]').textContent,'Total 7');
 assert.deepEqual([...e.quadro().querySelectorAll('thead tr:last-child th')].map(th=>th.textContent),['Data e hora','Quem inseriu','Qtd','Observação']);
 // Hora de Brasília; sem nome, "—" e "Ajuste automático".
 assert.deepEqual(e.quadroLinhas()[0],['02/12/2026 10:15','—','2','Ajuste automático']);
 assert.equal(e.quadroLinhas().length,6);
 assert.ok(e.quadroLinhas().every(l=>l[1]==='—'&&l[3]==='Ajuste automático'));
 // A linha aberta (fundo claro, sem a barra) e o número com o contorno.
 assert.ok(e.row('a001.pi').classList.contains('is-open'));assert.equal(d.querySelectorAll('table.mov-grid tr.is-open').length,1);
 assert.ok(e.cell('a001.pi','Entrada').classList.contains('is-open'));assert.ok(!e.cell('a001.pi','Saída').classList.contains('is-open'));
 assert.equal(e.cell('a001.pi','Entrada').querySelector('button').getAttribute('aria-expanded'),'true');
 // Outro número troca: a Saída do mesmo produto.
 await e.abrir('a001.pi','Saída');
 assert.equal(d.querySelector('[data-mov-quadro-titulo]').textContent,'Saídas · 02/12/2026');
 assert.deepEqual([...e.quadro().querySelectorAll('thead tr:last-child th')].map(th=>th.textContent),['Data e hora','Pedido','Quem lançou','Qtd']);
 const [venda,manual,ajuste]=e.quadroLinhas();
 assert.deepEqual(venda,['02/12/2026 12:00','V311900','—','1']);
 assert.deepEqual(manual,['02/12/2026 11:00','—','harry <i>potter</i>','2'],'sem pedido: "—" e o nome (texto, nunca HTML)');
 assert.deepEqual(ajuste,['02/12/2026 10:00','Ajuste automático','—','1'],'sem nome: "Ajuste automático" em Pedido');
 assert.equal(e.quadro().querySelector('i'),null);
 const pedido=e.quadro().querySelector('[data-open-order]');
 assert.equal(pedido.dataset.openOrder,'311900','o link do painel de hoje');assert.ok(pedido.querySelector('.v-badge'));
 assert.ok(e.cell('a001.pi','Saída').classList.contains('is-open'));assert.ok(!e.cell('a001.pi','Entrada').classList.contains('is-open'));
 // Outro produto troca.
 await e.abrir('a001.ci','Saída');
 assert.equal(d.querySelector('[data-mov-quadro-total]').textContent,'Total 11');
 assert.deepEqual(e.quadroLinhas().map(l=>l[1]),Array.from({length:11},(_,i)=>`V${311841-10*i}`),'a001.ci: V 311841 a V 311741');
 assert.ok(!e.row('a001.pi').classList.contains('is-open'));assert.ok(e.row('a001.ci').classList.contains('is-open'));
 // Clicar de novo fecha: a lista na tela toda.
 await e.abrir('a001.ci','Saída');
 assert.equal(e.quadro(),null);assert.equal(d.querySelector('.mov-split'),null);assert.equal(d.querySelector('tr.is-open,td.is-open'),null);
 // Vários dias: o título com o período.
 await e.menu('data');await e.change(d.querySelector('[data-mov-atalho="7"]'),true);await e.menu('data');
 await e.abrir('a001.pi','Saída');
 assert.equal(d.querySelector('[data-mov-quadro-titulo]').textContent,'Saídas · 26/11/2026 a 02/12/2026');
 assert.deepEqual(e.quadros().at(-1).params,{sku:'a001.pi',de:'2026-11-26',ate:'2026-12-02'});
 // Atualizar relê a lista e o quadro.
 const [l,q]=[e.leituras().length,e.quadros().length];
 d.querySelector('[data-mov-atualizar]').click();await settle();
 assert.equal(e.leituras().length,l+1);assert.equal(e.quadros().length,q+1);assert.ok(e.quadro(),'continua aberto');
 // O número sumiu na releitura (zerou): fecha.
 f.mudar=rows=>rows.map(r=>r.sku==='a001.pi'?{...r,saida:0}:r);
 d.querySelector('[data-mov-atualizar]').click();await settle();
 assert.equal(e.quadro(),null);assert.equal(e.text('a001.pi','Saída'),'—');
 f.mudar=null;d.querySelector('[data-mov-atualizar]').click();await settle();
 // A busca tira a linha da tela: fecha.
 await e.abrir('a001.pi','Entrada');assert.ok(e.quadro());
 const q2=d.querySelector('[data-mov-q]');q2.value='b001';q2.form.dispatchEvent(new e.w.Event('submit',{bubbles:true,cancelable:true}));await settle();
 assert.equal(e.quadro(),null);
 const q3=d.querySelector('[data-mov-q]');assert.equal(q3.value,'b001','a busca continua escrita depois do desenho');
 q3.value='';q3.form.dispatchEvent(new e.w.Event('submit',{bubbles:true,cancelable:true}));await settle();
 // Mudar a Data fecha.
 await e.abrir('a001.pi','Entrada');assert.ok(e.quadro());
 await e.menu('data');d.querySelector('[data-mov-data-limpar]').click();await settle();
 assert.equal(e.quadro(),null);
 // O Layout esconde a coluna do número aberto: o número some da tela e o quadro fecha (a outra coluna
 // escondida não fecha nada); o "Limpar" do Layout também fecha.
 await e.abrir('a001.pi','Entrada');assert.ok(e.quadro());
 await e.menu('layout');
 await e.change(d.querySelector('[data-mov-coluna=saida]'),false);
 assert.ok(e.quadro(),'escondeu a Saída: o quadro da Entrada continua');assert.ok(e.row('a001.pi').classList.contains('is-open'));
 await e.change(d.querySelector('[data-mov-coluna=entrada]'),false);
 assert.ok(!e.heads().includes('Entrada'));
 assert.equal(e.quadro(),null,'escondeu a Entrada: o quadro fecha');assert.equal(d.querySelector('.mov-split'),null);assert.equal(d.querySelector('tr.is-open,td.is-open'),null);
 d.querySelector('[data-mov-colunas-todas]').click();await settle();
 assert.equal(e.quadro(),null,'mostrar a coluna de novo não reabre');
 await e.abrir('a001.ci','Saída');assert.ok(e.quadro());
 await e.menu('layout');
 d.querySelector('[data-mov-colunas-limpar]').click();await settle();
 assert.deepEqual(e.heads(),['Descrição']);assert.equal(e.quadro(),null,'Limpar do Layout: o quadro fecha');assert.equal(d.querySelector('tr.is-open'),null);
 d.querySelector('[data-mov-colunas-todas]').click();await settle();
});

test('M-256 item 10: erro no lugar da lista e do quadro, com "Tentar de novo"',async()=>{
 const e=await setup(),{d,f}=e;f.listaStatus=503;await e.entrar();
 const erro=d.querySelector('[data-mov-erro]');
 assert.equal(erro.textContent,'Não foi possível ler a movimentação. Tentar de novo');assert.equal(erro.getAttribute('role'),'alert');
 assert.equal(d.querySelector('table.mov-grid'),null);assert.ok(d.querySelector('[data-mov-excel]').disabled);
 f.listaStatus=200;d.querySelector('[data-mov-retry]').click();await settle();
 assert.equal(d.querySelector('[data-mov-erro]'),null);assert.equal(e.count(),'125 produtos · 0 conferidos');
 f.quadroStatus=503;await e.abrir('a001.pi','Entrada');
 assert.equal(e.quadro().querySelector('[data-mov-quadro-erro]').textContent,'Não foi possível ler a movimentação. Tentar de novo');
 assert.equal(d.querySelector('[data-mov-quadro-titulo]').textContent,'Entradas · 02/12/2026');
 f.quadroStatus=200;e.quadro().querySelector('[data-mov-quadro-retry]').click();await settle();
 assert.equal(e.quadroLinhas().length,6);
 // A lista também chega num objeto ({produtos: […]}) e a tela entende.
 f.envelope=true;d.querySelector('[data-mov-atualizar]').click();await settle();
 assert.equal(e.count(),'125 produtos · 0 conferidos');
});

test('M-256 item 2: resposta atrasada é ignorada (a lista e o quadro)',async()=>{
 const e=await setup(),{d,f}=e;await e.entrar();
 f.hold=p=>p.startsWith('/api/estoque/movimentacao');
 await e.menu('data');
 await e.change(d.querySelector('[data-mov-atalho="7"]'),true);
 await e.change(d.querySelector('[data-mov-atalho="hoje"]'),true);
 assert.deepEqual(f.pending.map(p=>p.params.de),['2026-11-26','2026-12-02']);
 // A de Hoje chega primeiro; a de 7 dias, depois: vale a de Hoje (o a001.ci não vem conferido nela).
 f.pending[1].soltar();await settle();
 f.pending[0].soltar();await settle();
 assert.equal(e.cell('a001.ci','Conferido').querySelector('input').checked,false);
 assert.equal(e.cell('a001.ci','Conferido').querySelector('input').disabled,false,'um dia: dá para conferir');
 f.pending.length=0;
 await e.menu('data');
 await e.abrir('a001.pi','Entrada');await e.abrir('a001.ci','Saída');
 f.pending[1].soltar();await settle();f.pending[0].soltar();await settle();
 assert.equal(d.querySelector('[data-mov-quadro-titulo]').textContent,'Saídas · 02/12/2026');
 assert.equal(e.quadroLinhas().length,11,'o quadro de agora, não o de antes');
 // Quadro fechado antes da resposta: nada aparece.
 f.pending.length=0;await e.abrir('a001.pi','Entrada');await e.abrir('a001.pi','Entrada');
 f.pending[0].soltar();await settle();
 assert.equal(e.quadro(),null);
});

test('M-256 item 8: Conferido — num dia grava (trava ao enviar), vários dias só leitura, 403 e erro voltam e avisam',async()=>{
 const e=await setup(),{d,f}=e;await e.entrar();
 const caixa=()=>e.cell('a001.ci','Conferido').querySelector('input');
 assert.equal(caixa().type,'checkbox');assert.equal(caixa().getAttribute('aria-label'),'Conferido: a001.ci');
 f.hold=p=>p==='/api/estoque/check';
 await e.change(caixa(),true);
 assert.deepEqual(e.checks().map(c=>[c.method,c.params,c.credentials]),[['POST',{section:'estoque',reference_id:'a001.ci',reference_date:'2026-12-02',conferido:'true'},'same-origin']]);
 assert.equal(caixa().checked,true);assert.equal(caixa().disabled,true,'trava ao enviar');
 f.pending[0].soltar();await settle();f.hold=null;
 assert.equal(caixa().checked,true);assert.equal(caixa().disabled,false);
 assert.equal(e.count(),'125 produtos · 1 conferido');
 await e.change(caixa(),false);
 assert.equal(e.checks().at(-1).params.conferido,'false');assert.equal(e.count(),'125 produtos · 0 conferidos');
 // 403: volta e avisa.
 f.checkStatus=403;await e.change(caixa(),true);
 assert.equal(caixa().checked,false);assert.equal(e.notice(),'Sem permissão para conferir.');
 // Outro erro: volta e avisa com o texto de sempre.
 f.checkStatus=500;await e.change(caixa(),true);
 assert.equal(caixa().checked,false);assert.equal(e.notice(),'erro');
 f.checkStatus=200;
 // Vários dias: só leitura, com a dica; a marca vem do servidor.
 await e.menu('data');await e.change(d.querySelector('[data-mov-atalho="7"]'),true);
 assert.equal(caixa().disabled,true);assert.equal(caixa().checked,true,'conferido em algum dia do período');
 assert.equal(caixa().title,'Escolha um dia para conferir');assert.equal(caixa().parentElement.title,'Escolha um dia para conferir');
 const n=e.checks().length;await e.change(caixa(),false);
 assert.equal(e.checks().length,n,'nada é gravado');assert.equal(caixa().checked,true);
});

test('M-256 itens 3 e 9: filtros com as opções das linhas, busca, Layout (chave própria) e Excel da lista filtrada',async()=>{
 const e=await setup(),{d,w,t}=e;await e.entrar();
 const opcoes=()=>[...d.querySelectorAll('[data-mov-menu-box] .catalog-bar-options label')].map(l=>[l.textContent,l.querySelector('input').checked]);
 // M-388: o Tags lista só as tags de envio da resposta (aqui, nenhuma).
 await e.menu('tag');assert.equal(d.querySelector('[data-mov-menu-box=tag] .catalog-bar-options').textContent,'Nenhuma opção.');
 // M-627: a Categoria não está mais na barra; é o "Filtrar" da coluna Produto categoria, no Layout (o vazio é "(em branco)").
 assert.equal(d.querySelector('[data-mov-menu=categoria]'),null);comFiltros(e);
 assert.equal(await e.opcoes('categoria'),'Acessórios | Celular | Mala | (em branco)');
 assert.deepEqual([...e.box('categoria').querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 await e.marcar('categoria','Celular');
 assert.equal(e.count(),'5 produtos · 0 conferidos');assert.ok(e.box('categoria'),'o quadro continua aberto');assert.equal(e.cheios(),'data layout');
 e.box('categoria').querySelector('[data-mov-nenhuma]').click();await settle();
 assert.match(e.count(),/^0 produtos · 0 conferidos/);assert.match(d.querySelector('table.mov-grid tbody').textContent,/Nenhum produto corresponde à pesquisa\./);
 await e.limpo('categoria');assert.equal(e.cheios(),'data');
 // Estoque pelo Saldo.
 await e.menu('estoque');
 assert.deepEqual(opcoes().map(o=>o[0]),['Negativo','Positivo','Zerado']);
 for(const v of ['P','Z'])d.querySelector(`[data-mov-opcao=estoque][value=${v}]`).click();
 await settle();assert.deepEqual(e.skus(),['c900']);
 d.querySelector('[data-mov-todas=estoque]').click();await settle();
 await e.menu('situacao');assert.deepEqual(opcoes().map(o=>o[0]),['Ativo']);
 // Clique fora fecha o menu.
 d.body.click();assert.equal(d.querySelector('[data-mov-menu-box]'),null);
 // Busca por SKU ou nome, enquanto digita.
 const q=d.querySelector('[data-mov-q]');q.focus();q.value='fone';q.dispatchEvent(new w.Event('input',{bubbles:true}));
 await wait(300);await settle();
 assert.deepEqual(e.skus(),['a001.ci','a001.pi']);assert.equal(d.activeElement,d.querySelector('[data-mov-q]'),'o foco fica na busca');
 // Layout: "Marcar todas · Limpar · Ordem original" (M-468) e as 14 colunas, todas ligadas. M-387, M-388 e M-627: o "Filtrar" nas dez que têm filtro.
 await e.menu('layout');
 const lay=d.querySelector('[data-mov-menu-box=layout]');
 assert.deepEqual([...lay.querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar','Ordem original']);
 assert.deepEqual([...lay.querySelectorAll('[data-mov-coluna]')].map(i=>[i.parentElement.textContent,i.checked]),
  [['Produto modelo',true],['Cor',true],['Condição',true],['Código (SKU)',true],['Centro de custo',true],['Produto categoria',true],['Estoque',true],['Entrada',true],['Saída',true],['Saldo',true],['Reserva',true],['Pedidos enviados',true],['Pedidos conferidos',true],['Conferido',true],['Financeiro',true]]);
 assert.deepEqual([...lay.querySelectorAll('.p2-layout-link')].map(b=>`${b.textContent} ${b.closest('[data-mov-coluna-row]').dataset.movColunaRow}`),
  ['cor','condicao','centro_custo','categoria','estoque','entrada','saida','saldo','reserva','conferido'].map(k=>'Filtrar '+k));
 await e.change(d.querySelector('[data-mov-coluna=cor]'),false);
 assert.ok(!e.heads().includes('Cor'));assert.equal(d.querySelector('table.mov-grid').style.minWidth,'1426px');
 assert.deepEqual(JSON.parse(w.localStorage.getItem('erp.produtos2.movimentacao.colunas')),{produto_modelo:true,cor:false,condicao:true,code:true,centro_custo:true,categoria:true,estoque:true,entrada:true,saida:true,saldo:true,reserva:true,pedidos_enviados:true,pedidos_conferidos:true,conferido:true,financeiro:true});
 assert.equal(w.localStorage.getItem('erp.produtos2.colunas'),null,'a chave da lista Produtos não muda');
 d.querySelector('[data-mov-colunas-limpar]').click();await settle();assert.deepEqual(e.heads(),['Descrição']);
 d.querySelector('[data-mov-colunas-todas]').click();await settle();assert.equal(e.heads().length,16);
 await e.change(d.querySelector('[data-mov-coluna=produto_modelo]'),false);
 // Excel: a lista filtrada (a busca vale), nas colunas à vista. Sem as tags de envio e os pedidos na resposta: só o
 // Total, e as duas colunas vazias (nunca 0).
 d.querySelector('[data-mov-excel]').click();await settle();
 assert.deepEqual(plain(t.baixados),['movimentacao-2026-12-02.xlsx']);
 const [aba,cab,lin]=plain(t.planilhas[0]);
 assert.equal(aba,'Movimentação');
 assert.deepEqual(cab,['Descrição','Cor','Condição','Código','Centro de custo','Produto categoria','Total','Entrada','Saída','Saldo','Reserva','Pedidos enviados','Pedidos conferidos','Conferido','Financeiro']);
 assert.deepEqual(lin,[['Fone A001','Preto','','a001.ci','','Acessórios',422,0,11,423,1,null,null,'Não',''],['Fone A001','Preto','','a001.pi','','Acessórios',30,7,4,30,0,null,null,'Não','']]);
 assert.equal(e.notice(),'Planilha com 2 produtos baixada.');
});

test('M-256: o clique não vaza (nem para as outras abas, nem delas para cá); redesenho de cada minuto mantém foco, menu e quadro',async()=>{
 const e=await setup(),{d,f,t}=e;
 const barraProdutos=()=>[...d.querySelectorAll('#catalog-search > .catalog-bar-filter > button, #catalog-search > button')].map(b=>b.textContent.trim());
 const antes=barraProdutos();
 await e.entrar();
 const desde=f.calls.length;
 for(const k of ['estoque','tag','situacao','data','layout'])await e.menu(k);
 assert.equal(t.estado().movMenu,'layout');
 assert.deepEqual([t.estado().anuMenu,t.estado().catalogMenu,t.estado().productBarMenu],['','',''],'os menus das outras abas não abrem');
 await e.menu('layout');
 await e.abrir('a001.pi','Entrada');
 // Outra página: o número sai da tela e o quadro fecha.
 d.querySelector('[data-mov-pagina="1"]').click();await settle();assert.equal(e.quadro(),null);
 d.querySelector('[data-mov-pagina="-1"]').click();await settle();
 await e.abrir('a001.pi','Entrada');
 // Voltar à janela (foco) não lê as listas de Cadastros › Produtos nesta aba.
 const antesFoco=f.calls.length;
 e.w.dispatchEvent(new e.w.Event('focus'));await settle();
 assert.deepEqual(f.calls.slice(antesFoco).map(c=>c.path),[],'o foco na janela não chama nada nesta aba');
 assert.ok(e.quadro(),'e o quadro continua aberto');
 const outras=f.calls.slice(desde).map(c=>c.path).filter(p=>!p.startsWith('/api/estoque/movimentacao'));
 assert.deepEqual(outras,[],'só as rotas da Movimentação');
 // Redesenho de cada minuto (mesmo dia): não relê; o menu, o quadro e o foco ficam.
 await e.menu('situacao');
 const caixa=d.querySelector('[data-mov-opcao=situacao][value=Ativo]');caixa.focus();
 const lidas=e.leituras().length;
 await t.refresh();await settle();
 assert.equal(e.leituras().length,lidas);
 assert.ok(d.querySelector('[data-mov-menu-box=situacao]'),'o menu continua aberto');
 assert.ok(e.quadro(),'o quadro continua aberto');
 assert.equal(d.activeElement,d.querySelector('[data-mov-opcao=situacao][value=Ativo]'),'o foco continua na caixinha');
 assert.notEqual(d.activeElement,caixa,'(é a caixinha nova do desenho novo)');
 // Escape fecha o menu e devolve o foco ao botão.
 d.activeElement.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
 assert.equal(d.querySelector('[data-mov-menu-box]'),null);assert.equal(d.activeElement,d.querySelector('[data-mov-menu=situacao]'));
 // Na aba Produtos: a mesma barra e nada da Movimentação; voltar relê (ao entrar), sem quadro aberto.
 d.querySelector('[data-products-view=products]').click();await settle();
 assert.deepEqual(barraProdutos(),antes);assert.equal(d.getElementById('movimentacao-bar'),null);
 assert.equal(d.body.dataset.productsTab,'products');
 // Lá, o foco na janela continua relendo as listas de Cadastros › Produtos, como antes.
 const focoProdutos=f.calls.length;
 e.w.dispatchEvent(new e.w.Event('focus'));await settle();
 assert.ok(f.calls.slice(focoProdutos).some(c=>c.path==='/api/produto-cadastros/listas'),'na aba Produtos o foco relê as listas');
 const n=e.leituras().length;
 await e.entrar();
 assert.equal(e.leituras().length,n+1,'entrar de novo relê');assert.equal(e.quadro(),null);
 // A aba Anúncios não age na Movimentação: o Layout daqui abre o menu daqui.
 d.querySelector('[data-products-view=listings]').click();await settle();
 assert.ok(d.getElementById('anuncios-bar'));
 await e.entrar();await e.menu('layout');
 assert.equal(t.estado().anuMenu,'');assert.ok(d.querySelector('[data-mov-menu-box=layout]'));
});

// "Uma função só" com o Pedidos 2 (M-257, publicada antes): os atalhos da Data e a conta dos dias ficam num
// arquivo só das telas do ERP (fora os comentários), o app.js; a aba Movimentação usa os de lá
// (PERIODO_ATALHOS, hojeBrasilia, diasAntes, periodoDoAtalho e periodoCaixinhas). Com duas cópias, este teste
// e o do pedidos2.cjs não passam.
function movAtalhosDaData(arquivos){
 const semComentario=src=>src.replace(/\/\*[\s\S]*?\*\//g,'').replace(/^\s*\/\/.*$/gm,'');
 const onde=re=>Object.keys(arquivos).filter(n=>re.test(semComentario(arquivos[n])));
 return {diasAntes:onde(/\bfunction\s+diasAntes\s*\(|\bdiasAntes\s*=(?!=)/),atalhos:onde(/(['"`])Últimos 30 dias\1/)};
}
test('M-256: uma função só — os atalhos da Data e a conta dos dias num arquivo só das telas do ERP',()=>{
 const arquivos=Object.fromEntries(scripts.map(n=>[n,fs.readFileSync(path.join(assets,n),'utf8')]));
 const hoje=movAtalhosDaData(arquivos);
 assert.equal(hoje.diasAntes.length,1,`diasAntes definida em: ${hoje.diasAntes.join(', ')||'nenhum arquivo'}`);
 assert.deepEqual(hoje.atalhos,hoje.diasAntes,'os atalhos ficam no mesmo arquivo da conta dos dias');
 assert.deepEqual(hoje.diasAntes,['app.js'],'os do Pedidos 2 (M-257)');
 const mov=arquivos['product-movement.js'];
 for(const f of ['hojeBrasilia(','periodoDoAtalho(','periodoCaixinhas('])assert.ok(mov.includes(f),'a aba usa '+f);
 // Uma segunda cópia (como a que a aba tinha antes) não passa.
 const copia="const DATA_ATALHOS=[['hoje','Hoje',0],['7','Últimos 7 dias',6],['30','Últimos 30 dias',29]];\nfunction diasAntes(dia,n){return dia;}";
 const duas=movAtalhosDaData({...arquivos,'outra-tela.js':copia});
 assert.equal(duas.diasAntes.length,2);assert.equal(duas.atalhos.length,2);
});

// M-300 item 5 (02/12/2026): a aba relê sozinha. A rota leve do saldo (GET /api/erp-local/stock-changes,
// M-298; só com o state do ERP na tela) traz os SKUs que mudaram; com algum da lista, a aba relê a lista do
// período e o quadro aberto dele, até 1 vez a cada 15 s, e troca no lugar só Entrada, Saída, Saldo e
// Reserva — sem redesenhar (foco, quadro e a linha ficam). O SKU que não está na lista não relê nada.
test('M-300 item 5: veio SKU da lista pela rota leve — relê a lista e o quadro aberto dele (até 1 vez a cada 15 s) e troca no lugar só Entrada, Saída, Saldo e Reserva',async()=>{
 const e=await setup(),{d,f,w}=e;
 Object.defineProperty(d,'hidden',{value:false,configurable:true});
 for(const sku of ['a001.pi','a001.ci','c900'])f.state.products.push({sku,name:sku,kind:'simple',components:[],balances:[{depot:'geral',physical:'1',reserved:'0',available:'1'}]});
 let marca=1,mudou=[];
 f.mudancas=p=>p.desde===undefined?{marca,itens:[]}:{marca:++marca,itens:mudou.map(sku=>({sku,balances:[{depot:'geral',physical:'2',reserved:'0',available:'2'}],bling:null}))};
 await e.t.refresh();await settle();
 await e.entrar();
 await e.abrir('a001.pi','Entrada');
 assert.equal(e.quadroLinhas().length,6);
 const row=e.row('a001.pi'),busca=d.querySelector('[data-mov-q]');busca.value='a0';busca.focus();
 const leituras=e.leituras().length,quadros=e.quadros().length;
 // Um SKU que não está na lista: nada é relido.
 mudou=['dg088.ci'];await w.eval('stockChangesPoll()');await wait(5);await settle();
 assert.equal(e.leituras().length,leituras);
 // O a001.pi mudou (entrou 2, a conferência mudou também no servidor): a lista e o quadro relidos; só os 4 números trocam.
 const ENTRA={data_hora:'2026-12-02T23:00:00Z',quem:'harry potter',quantidade:2,observacao:'compra'};
 ENTRADAS['a001.pi'].unshift(ENTRA);
 f.mudar=rows=>rows.map(r=>r.sku==='a001.pi'?{...r,entrada:9,saldo:32,reserva:1,conferido:true}:r);
 mudou=['a001.pi'];await w.eval('stockChangesPoll()');await wait(5);await settle();
 try{
  assert.equal(e.leituras().length,leituras+1);assert.equal(e.quadros().length,quadros+1);
  assert.deepEqual(['Entrada','Saída','Saldo','Reserva'].map(h=>e.text('a001.pi',h)),['9','4','32','1']);
  assert.equal(e.row('a001.pi'),row,'a mesma linha');assert.equal(e.row('a001.pi').querySelector('[data-mov-conferir]').checked,false,'o Conferido não é trocado');
  assert.equal(d.activeElement,busca);assert.equal(busca.value,'a0');
  assert.equal(e.quadroLinhas().length,7);assert.equal(e.quadroLinhas()[0][1],'harry potter');
  assert.match(d.querySelector('[data-mov-quadro-total]').textContent,/Total 9/);
  // De novo em menos de 15 s: espera; passados os 15 s, uma releitura só.
  const orig=w.setTimeout;let adiada=0;w.setTimeout=(fn,ms,...a)=>{if(ms===15000){adiada=ms;ms=20;}return orig(fn,ms,...a);};
  f.mudar=rows=>rows.map(r=>r.sku==='a001.pi'?{...r,entrada:9,saldo:31,reserva:1}:r);
  await w.eval('stockChangesPoll()');await w.eval('stockChangesPoll()');await settle();
  assert.equal(e.leituras().length,leituras+1,'ainda não');assert.equal(adiada,15000);
  await wait(40);await settle();w.setTimeout=orig;
  assert.equal(e.leituras().length,leituras+2,'uma só');assert.equal(e.text('a001.pi','Saldo'),'31');
 }finally{ENTRADAS['a001.pi'].shift();}
});

// ─── M-383, M-384 e M-385 (03/12/2026): uma linha por produto, a tag clicada e o Conferido ────────────────
// A resposta de hoje (M-379): numero, tag_envio e condicao em cada código e as tags_envio no alto. O a001 é o do
// pedido: .cd 200, .ci 414, .pi 477, .ra 488 e .sp 195; conferidos .ci, .pi e .sp.
const TAGS=['.cd','.ci','.dv','.pi','.ra','.sp'];
function produtos(){
 const a001=(t,o)=>linha('a001'+t,{nome:`Fone A001 Preto ${t}`,descricao:t==='.cd'?'Fone A001':`Fone A001 ${t}`,categoria:'Acessórios',numero:'a001',tag:t,tag_envio:t,condicao:'Novo',...o});
 return [
  a001('.sp',{entrada:1,saida:18,saldo:196,reserva:1,conferido:true}),a001('.cd',{saldo:200}),a001('.ci',{saida:10,saldo:414,conferido:true,produto_modelo:'A001',cor:'Preto'}),
  a001('.pi',{saida:8,saldo:482,reserva:5,conferido:true,cor:'Azul'}),a001('.ra',{saida:5,saldo:488}),
  // Um código só: mala sem tag no código (aparece no .cd); saldo zero; fim fora do cadastro (só no Total).
  linha('a006',{categoria:'Mala',numero:'a006',tag:null,tag_envio:'.cd',saldo:738,reserva:3,saida:2}),
  linha('a020.cd',{numero:'a020',tag:'.cd',tag_envio:'.cd'}),
  linha('a030.us',{numero:'a030.us',tag:null,saldo:7}),
  // Um código da linha só no Total; duas Condições; um negativo.
  linha('a040',{nome:'Cabo sem tag',numero:'a040',tag:null,saldo:3,condicao:'Novo'}),linha('a040.sp',{nome:'Cabo',numero:'a040',tag_envio:'.sp',saldo:10,reserva:4,saida:6,condicao:'Salvado, Avulso',situacao:'Inativo'}),
  linha('zABS-01.sp',{numero:'zabs-01',tag_envio:'.sp',saldo:-2,conferido:true}),
  ...Array.from({length:120},(_,i)=>linha(`f${i}.ci`,{numero:`f${i}`,tag:'.ci',tag_envio:'.ci',saldo:1})),
 ];
}
// M-386: o fim do contador sem nenhum pedido no período.
const SEM=' · 0 pedidos enviados · 0 pedidos conferidos';
// A tela já na aba, com a resposta de hoje; `so`: só estas tags de envio (quem só vê algumas).
async function setupProdutos(prepara){
 const e=await setup(),{d,f}=e;f.tags=TAGS;f.mudar=produtos;prepara?.(e);await e.entrar();
 e.linha=n=>e.heads().map((h,i)=>[h,e.row(n).children[i].textContent]).filter(([h])=>!['Descrição','Centro de custo','Produto categoria','Pedidos enviados','Pedidos conferidos','Conferido','Financeiro'].includes(h)).map(([,v])=>v).join(' | ');
 e.pedidos=n=>['Pedidos enviados','Pedidos conferidos'].map(h=>e.text(n,h)).join(' | ');
 e.numeros=n=>['Código','Entrada','Saída','Saldo','Reserva'].map(h=>e.text(n,h)).join(' | ');
 e.clicar=async(n,head)=>{e.cell(n,head).querySelector('button').click();await settle();};
 e.clicadas=()=>[...d.querySelectorAll('td.is-clicada')].map(td=>td.title);
 e.caixa=n=>e.cell(n,'Conferido').querySelector('input');
 e.marca=n=>{const i=e.caixa(n);return i.indeterminate?'traço':i.checked?'tique':'vazia';};
 e.buscar=async v=>{const q=d.querySelector('[data-mov-q]');q.value=v;q.form.dispatchEvent(new e.w.Event('submit',{bubbles:true,cancelable:true}));await settle();};
 e.opcao=async(k,v)=>{if(!d.querySelector(`[data-mov-menu-box=${k}]`))await e.menu(k);d.querySelector(`[data-mov-opcao=${k}][value="${v}"]`).click();await settle();};
 e.todas=async k=>{if(!d.querySelector(`[data-mov-menu-box=${k}]`))await e.menu(k);d.querySelector(`[data-mov-todas=${k}]`).click();await settle();};
 e.atualizar=async()=>{d.querySelector('[data-mov-atualizar]').click();await settle();};
 return e;
}

test('M-383: uma linha por produto, com Condição, as tags de envio e o Total (dois andares no cabeçalho)',async()=>{
 const e=await setupProdutos(),{d}=e;
 assert.deepEqual(e.heads(),['Descrição','Produto modelo','Cor','Condição','Código','Centro de custo','Produto categoria',...TAGS,'Total','Entrada','Saída','Saldo','Reserva','Pedidos enviados','Pedidos conferidos','Conferido','Financeiro']);
 const [cima,baixo]=[...d.querySelectorAll('table.mov-grid thead tr')].map(tr=>[...tr.children]);
 assert.deepEqual(cima.map(th=>[th.textContent,th.rowSpan,th.colSpan]),[['Descrição',2,1],['Produto modelo',2,1],['Cor',2,1],['Condição',2,1],['Código',2,1],['Centro de custo',2,1],['Produto categoria',2,1],['Estoque',1,7],['Entrada',2,1],['Saída',2,1],['Saldo',2,1],['Reserva',2,1],['Pedidos enviados',2,1],['Pedidos conferidos',2,1],['Conferido',2,1],['Financeiro',2,1]]);
 assert.deepEqual(baixo.map(th=>th.textContent),[...TAGS,'Total']);
 assert.equal(d.querySelector('table.mov-grid').style.minWidth,`${240+118+88+88+104+2*110+6*50+64+4*68+4*80}px`);
 assert.equal(d.querySelectorAll('table.mov-grid col').length,e.heads().length);
 // A ordem de hoje, a linha no lugar do 1º código; a página e o contador contam produtos (131 códigos).
 assert.deepEqual(e.skus().slice(0,6),['a001','a006','a020','a030.us','a040','f0']);
 assert.equal(d.querySelector('.mov-pager span').textContent,'1–100 de 126');assert.equal(e.skus().length,100);
 assert.equal(e.count(),'126 produtos · 1 conferido'+SEM);
 // a001: Descrição do 1º código; Produto modelo e Cor do 1º que tem; o resto, a soma.
 assert.equal(e.text('a001','Descrição'),'Fone A001');
 assert.equal(e.linha('a001'),'A001 | Preto | Novo | a001 | 200 | 414 | — | 477 | 488 | 195 | 1.774 | 1 | 41 | 1.780 | 6');
 assert.equal(e.cell('a001','.sp').title,'a001.sp');assert.equal(e.cell('a001','.sp').querySelector('button').title,'a001.sp');
 assert.ok(e.cell('a001','Total').classList.contains('mov-total'));
 // Um código só; zero é "0" e sem código é "—"; o código fora das tags só no Total.
 assert.equal(e.linha('a006'),'— | — | — | a006 | 735 | — | — | — | — | — | 735 | — | 2 | 738 | 3');
 assert.equal(e.linha('a020'),'— | — | — | a020 | 0 | — | — | — | — | — | 0 | — | — | 0 | —');
 assert.equal(e.linha('a030.us'),'— | — | — | a030.us | — | — | — | — | — | — | 7 | — | — | 7 | —');
 // Um código com tag e outro só no Total; as Condições sem repetir, A–Z.
 assert.equal(e.linha('a040'),'— | — | Avulso, Novo, Salvado | a040 | — | — | — | — | — | 6 | 9 | — | 6 | 13 | 4');
 // "—" não tem clique; "0" tem.
 assert.equal(e.cell('a020','.ci').querySelector('button'),null);assert.ok(e.cell('a020','.cd').querySelector('button'));
 d.querySelector('[data-mov-pagina="1"]').click();await settle();
 assert.equal(e.skus().at(-1),'zabs-01');assert.equal(e.text('zabs-01','Código'),'zABS-01','as letras do código');
 assert.equal(d.querySelector('.mov-pager span').textContent,'101–126 de 126');
});

test('M-383: Layout guardado antes ganha Condição e Estoque à vista; esconder os dois; sem tags_envio, cada código na sua linha',async()=>{
 const CHAVE='erp.produtos2.movimentacao.colunas';
 const e=await setupProdutos(({w})=>w.localStorage.setItem(CHAVE,JSON.stringify({produto_modelo:false,cor:true,code:true,entrada:true,saida:true,saldo:true,reserva:false,conferido:true}))),{d,w}=e;
 assert.deepEqual(e.heads(),['Descrição','Cor','Condição','Código','Centro de custo','Produto categoria',...TAGS,'Total','Entrada','Saída','Saldo','Pedidos enviados','Pedidos conferidos','Conferido','Financeiro']);
 await e.clicar('a001','.sp');assert.deepEqual(e.clicadas(),['a001.sp']);
 await e.menu('layout');
 await e.change(d.querySelector('[data-mov-coluna=condicao]'),false);assert.ok(!e.heads().includes('Condição'));
 // Sem o Estoque, um andar só; a tag clicada volta ao total (e mostrar de novo não a devolve).
 await e.change(d.querySelector('[data-mov-coluna=estoque]'),false);
 assert.deepEqual(e.heads(),['Descrição','Cor','Código','Centro de custo','Produto categoria','Entrada','Saída','Saldo','Pedidos enviados','Pedidos conferidos','Conferido','Financeiro']);
 assert.equal(d.querySelectorAll('table.mov-grid thead tr').length,1);assert.equal(d.querySelector('table.mov-grid thead [rowspan]'),null);
 assert.equal(d.querySelector('table.mov-grid').style.minWidth,`${240+88+104+2*110+3*68+4*80}px`);
 assert.equal(e.text('a001','Código'),'a001');
 assert.deepEqual([JSON.parse(w.localStorage.getItem(CHAVE)).condicao,JSON.parse(w.localStorage.getItem(CHAVE)).estoque],[false,false]);
 await e.change(d.querySelector('[data-mov-coluna=estoque]'),true);
 assert.equal(e.text('a001','Código'),'a001');assert.deepEqual(e.clicadas(),[]);
 // Cadastros não lidos no servidor: tags_envio vazia — só o Total, cada código na sua linha.
 e.f.tags=[];e.f.mudar=()=>produtos().map(r=>({...r,numero:r.sku,tag_envio:null,condicao:null}));await e.atualizar();
 assert.deepEqual(e.heads().slice(2,7),['Código','Centro de custo','Produto categoria','Total','Entrada']);
 assert.deepEqual(e.skus().slice(0,6),['a001.cd','a001.ci','a001.pi','a001.ra','a001.sp','a006']);
 assert.equal(e.text('a001.sp','Total'),'195');assert.equal(e.count(),'131 produtos · 4 conferidos'+SEM);
 assert.ok(e.caixa('a001.cd').dataset.movConferir==='a001.cd'&&!e.caixa('a001.cd').disabled);
});

test('M-384: o clique na tag mostra só ela na linha; de novo nela, ou no Total, volta; "0", linha de um código e duas linhas',async()=>{
 const e=await setupProdutos(),{d}=e,TOTAL='a001 | 1 | 41 | 1.780 | 6';
 const saldos=()=>[...TAGS,'Total'].map(h=>e.text('a001',h)).join(' ');const antes=saldos();
 await e.clicar('a001','.sp');
 assert.equal(e.numeros('a001'),'a001.sp | 1 | 18 | 196 | 1');
 assert.deepEqual(e.clicadas(),['a001.sp']);assert.equal(e.cell('a001','.sp').querySelector('button').getAttribute('aria-pressed'),'true');
 assert.equal(saldos(),antes,'as tags e o Total não mudam');
 await e.clicar('a001','.ci');assert.equal(e.numeros('a001'),'a001.ci | — | 10 | 414 | —');assert.deepEqual(e.clicadas(),['a001.ci']);
 await e.clicar('a001','.ci');assert.equal(e.numeros('a001'),TOTAL,'de novo na mesma: o total');assert.deepEqual(e.clicadas(),[]);
 await e.clicar('a001','.pi');await e.clicar('a001','Total');assert.equal(e.numeros('a001'),TOTAL);
 // Cada linha tem a sua; o "0" também clica; a linha de um código mostra o código exato.
 await e.clicar('a001','.ra');await e.clicar('a020','.cd');await e.clicar('a040','.sp');
 assert.deepEqual(e.clicadas(),['a001.ra','a020.cd','a040.sp']);
 assert.equal(e.numeros('a020'),'a020.cd | — | — | 0 | —');assert.equal(e.numeros('a040'),'a040.sp | — | 6 | 10 | 4');
 await e.clicar('a040','Total');assert.deepEqual(e.clicadas(),['a001.ra','a020.cd']);
 assert.equal(e.leituras().length,1,'nada é lido de novo');assert.equal(e.f.calls.filter(c=>c.method==='POST'&&c.path.includes('estoque')).length,0);
});

test('M-384: a tag clicada fica em página, busca, filtro, redesenho de minuto, Data e Atualizar; some ao recarregar e se o código sai da lista',async()=>{
 const e=await setupProdutos(),{d,t,f}=e;
 const SP='a001.sp | 1 | 18 | 196 | 1',fica=m=>{assert.equal(e.numeros('a001'),SP,m);assert.deepEqual(e.clicadas(),['a001.sp'],m);};
 await e.clicar('a001','.sp');fica('clicou');
 d.querySelector('[data-mov-pagina="1"]').click();await settle();d.querySelector('[data-mov-pagina="-1"]').click();await settle();fica('página');
 await e.buscar('a001.ci');fica('busca: a linha vem inteira e continua na .sp');await e.buscar('f1');await e.buscar('');fica('saiu da busca e voltou');
 // O botão Estoque e o contador olham o total da linha.
 await e.opcao('estoque','Z');fica('filtro');await e.todas('estoque');
 // Um filtro que tira só o código clicado: a linha mostra o total do que ficou; sem o filtro, a tag volta.
 await e.clicar('a040','.sp');await e.opcao('situacao','Inativo');assert.equal(e.numeros('a040'),'a040 | — | — | 3 | —');assert.equal(e.text('a040','.sp'),'—');fica('a linha que não mudou');
 await e.todas('situacao');assert.deepEqual(e.clicadas(),['a001.sp','a040.sp']);await e.clicar('a040','Total');
 await t.refresh();await settle();fica('redesenho de cada minuto');
 await e.atualizar();fica('Atualizar');
 f.hold=p=>p==='/api/estoque/movimentacao';
 await e.menu('data');await e.change(d.querySelector('[data-mov-atalho="7"]'),true);assert.equal(d.querySelector('tr[data-mov-row]'),null,'lendo');
 f.hold=null;f.pending.pop().soltar();await settle();fica('Data');
 await e.change(d.querySelector('[data-mov-atalho="7"]'),false);fica('de volta a Hoje');
 d.querySelector('[data-products-view=products]').click();await settle();await e.entrar();fica('outra aba e volta, como a busca');
 // Nada vai para o navegador; a lista nova sem aquele código volta a linha ao total.
 assert.equal(JSON.stringify({...e.w.localStorage}).includes('a001'),false);
 f.mudar=()=>produtos().filter(r=>r.sku!=='a001.sp');await e.atualizar();
 assert.equal(e.numeros('a001'),'a001 | — | 23 | 1.584 | 5');
 f.mudar=produtos;await e.atualizar();assert.equal(e.numeros('a001'),'a001 | 1 | 41 | 1.780 | 6');
 await e.clicar('a001','.sp');
 const novo=await setupProdutos();assert.equal(novo.numeros('a001'),'a001 | 1 | 41 | 1.780 | 6','recarregou: tudo no total');
});

test('M-384: Entrada e Saída — o total de vários códigos não abre; a tag clicada abre o quadro do código dela; trocar a tag fecha',async()=>{
 const e=await setupProdutos(),{d}=e,DICA='Clique na tag para ver os lançamentos';
 for(const h of ['Entrada','Saída']){assert.equal(e.cell('a001',h).querySelector('button'),null);assert.equal(e.cell('a001',h).title,DICA);}
 assert.equal(e.cell('a040','Entrada').title,'','"—" sem dica');
 // Linha de um código: direto.
 await e.abrir('a006','Saída');assert.equal(e.quadros().at(-1).params.sku,'a006');assert.ok(e.row('a006').classList.contains('is-open'));
 await e.clicar('a001','.ci');assert.ok(e.quadro(),'a tag de outra linha não fecha o quadro');
 await e.abrir('a001','Saída');
 assert.deepEqual([e.quadros().at(-1).path,e.quadros().at(-1).params.sku],['/api/estoque/movimentacao/saidas','a001.ci']);
 assert.equal(e.quadroLinhas().length,11);assert.ok(e.cell('a001','Saída').classList.contains('is-open'));assert.ok(e.row('a001').classList.contains('is-open'));
 await e.clicar('a001','.sp');assert.equal(e.quadro(),null,'trocou a tag');assert.equal(d.querySelector('tr.is-open'),null);
 await e.abrir('a001','Entrada');assert.equal(e.quadros().at(-1).params.sku,'a001.sp');
 await e.clicar('a001','Total');assert.equal(e.quadro(),null,'voltou ao total');
 await e.clicar('a001','.sp');await e.abrir('a001','Saída');await e.clicar('a001','.sp');assert.equal(e.quadro(),null,'de novo na mesma tag');
 // O filtro que deixa um código só: a linha mostra ele, direto; sem o filtro, o número some e o quadro fecha.
 for(const v of ['.cd','.ci','.pi','.ra'])await e.opcao('tag',v);
 assert.equal(e.numeros('a001'),'a001 | 1 | 18 | 196 | 1','o Código continua sem a tag');
 await e.abrir('a001','Saída');assert.equal(e.quadros().at(-1).params.sku,'a001.sp');
 await e.todas('tag');assert.equal(e.quadro(),null);
});

// A rota leve do saldo avisa `skus`; a aba relê a lista e troca no lugar.
async function releitura(e){
 Object.defineProperty(e.d,'hidden',{value:false,configurable:true});
 e.f.state.products.push(...['a001.sp','a001.ci'].map(sku=>({sku,name:sku,kind:'simple',components:[],balances:[{depot:'geral',physical:'1',reserved:'0',available:'1'}]})));
 let marca=1,mudou=[];
 e.f.mudancas=p=>p.desde===undefined?{marca,itens:[]}:{marca:++marca,itens:mudou.map(sku=>({sku,balances:[{depot:'geral',physical:'2',reserved:'0',available:'2'}],bling:null}))};
 await e.t.refresh();await settle();
 return async skus=>{mudou=skus;e.t.relerJa();await e.w.eval('stockChangesPoll()');await wait(5);await settle();};
}
test('M-384 item 8: a releitura automática troca no lugar o total ou a tag clicada, a célula da tag e o Total — tag, quadro, página e marca em andamento ficam',async()=>{
 const e=await setupProdutos(),{d,f}=e,veio=await releitura(e);
 const muda=o=>{f.mudar=()=>produtos().map(r=>o[r.sku]?{...r,...o[r.sku]}:r);};
 // No total: a soma, a célula da tag e o Total.
 const tr=e.row('a001'),cd=e.cell('a001','.cd');
 muda({'a001.sp':{saida:20,saldo:194,reserva:2}});await veio(['a001.sp']);
 assert.equal(e.row('a001'),tr,'a mesma linha');assert.equal(e.cell('a001','.cd'),cd,'a célula que não mudou fica');
 assert.equal(e.numeros('a001'),'a001 | 1 | 43 | 1.778 | 7');assert.equal(e.text('a001','.sp'),'192');assert.equal(e.text('a001','Total'),'1.771');
 assert.equal(e.marca('a001'),'traço');
 // Com a .ci clicada, mudou a .sp: a linha continua na .ci; a .sp e o Total trocam.
 await e.clicar('a001','.ci');e.cell('a001','.sp').querySelector('button').focus();
 muda({'a001.sp':{saida:21,saldo:193,reserva:2}});await veio(['a001.sp']);
 assert.equal(e.numeros('a001'),'a001.ci | — | 10 | 414 | —');assert.equal(e.text('a001','.sp'),'191');assert.equal(e.text('a001','Total'),'1.770');
 assert.deepEqual(e.clicadas(),['a001.ci']);assert.equal(d.activeElement,e.cell('a001','.sp').querySelector('button'),'o foco fica no número');
 // Com o quadro da .ci aberto e a marca dela indo: só mudou a .sp — o quadro não relê; mudou a .ci — relê.
 await e.abrir('a001','Saída');f.hold=p=>p==='/api/estoque/check';
 await e.change(e.caixa('a001'),false);const quadros=e.quadros().length,caixa=e.caixa('a001');
 muda({'a001.sp':{saldo:190}});await veio(['a001.sp']);assert.equal(e.quadros().length,quadros);assert.ok(e.quadro());
 muda({'a001.sp':{saldo:190},'a001.ci':{saida:12,saldo:412}});await veio(['a001.ci']);assert.equal(e.quadros().length,quadros+1);assert.ok(e.quadro());
 assert.equal(e.numeros('a001'),'a001.ci | — | 12 | 412 | —');
 assert.equal(e.caixa('a001'),caixa);assert.deepEqual([caixa.checked,caixa.disabled],[false,true],'a marca em andamento fica');
 // O Atualizar no meio da marca também não a desfaz (a resposta da lista ainda não a tem).
 await e.atualizar();assert.deepEqual([e.caixa('a001').checked,e.caixa('a001').disabled],[false,true]);
 f.hold=null;f.pending.pop().soltar();await settle();
 assert.deepEqual([e.caixa('a001').checked,e.caixa('a001').disabled],[false,false]);assert.ok(e.quadro(),'o quadro continua aberto');
});

test('M-385: Conferido — traço, tique e vazia no total, travado; a tag clicada marca só o código dela; o contador olha o total',async()=>{
 const e=await setupProdutos(),{d,w,f}=e,DICA='Clique na tag para conferir';
 const posts=()=>e.checks().map(c=>[c.params.reference_id,c.params.reference_date,c.params.conferido]);
 // No total de vários códigos: sem código nenhum na caixinha, sem disabled (fica na cor do tema), com a dica.
 const total=e.caixa('a001');
 assert.equal(e.marca('a001'),'traço');assert.equal(total.disabled,false);assert.equal(total.getAttribute('aria-disabled'),'true');
 assert.deepEqual([total.title,total.parentElement.title],[DICA,DICA]);assert.equal(total.hasAttribute('data-mov-conferir'),false);
 assert.equal(total.getAttribute('aria-label'),'Conferido: a001');
 total.click();await settle();assert.equal(e.marca('a001'),'traço','o clique é ignorado');
 total.checked=true;total.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();
 assert.deepEqual(posts(),[],'o total nunca grava');
 // Nem com um evento que leve um código que a linha não está mostrando.
 d.querySelector('.mov-list').insertAdjacentHTML('beforeend','<input type="checkbox" data-mov-conferir="a001.cd" id="fora">');
 d.getElementById('fora').click();await settle();assert.deepEqual(posts(),[]);
 // Pela tag: .sp marcada e livre; .cd vazia e livre; marcar ali deixa o total com traço (falta a .ra).
 await e.clicar('a001','.sp');assert.equal(e.marca('a001'),'tique');assert.equal(e.caixa('a001').dataset.movConferir,'a001.sp');
 assert.deepEqual([e.caixa('a001').disabled,e.caixa('a001').hasAttribute('aria-disabled'),e.caixa('a001').title],[false,false,'']);
 await e.clicar('a001','.cd');assert.equal(e.marca('a001'),'vazia');e.caixa('a001').click();await settle();
 assert.deepEqual(posts(),[['a001.cd','2026-12-02','true']]);assert.equal(e.marca('a001'),'tique');
 assert.equal(e.count(),'126 produtos · 1 conferido'+SEM,'o contador olha o total, não a tag clicada');
 await e.clicar('a001','Total');assert.equal(e.marca('a001'),'traço');
 await e.clicar('a001','.ra');e.caixa('a001').click();await settle();assert.equal(e.count(),'126 produtos · 2 conferidos'+SEM);
 await e.clicar('a001','Total');assert.equal(e.marca('a001'),'tique');assert.equal(e.caixa('a001').getAttribute('aria-disabled'),'true');
 e.caixa('a001').click();await settle();assert.equal(e.marca('a001'),'tique');
 // Desmarcar pela tag; o POST que falha volta e avisa.
 await e.clicar('a001','.ra');e.caixa('a001').click();await settle();assert.deepEqual(posts().at(-1),['a001.ra','2026-12-02','false']);
 assert.equal(e.count(),'126 produtos · 1 conferido'+SEM);
 f.checkStatus=500;e.caixa('a001').click();await settle();assert.equal(e.marca('a001'),'vazia');assert.equal(e.notice(),'erro');f.checkStatus=200;
 // Um código só: direto. Um código só no Total: marcada a .sp, o traço fica (o outro se marca no Controle de Estoque).
 e.caixa('a006').click();await settle();assert.equal(posts().at(-1)[0],'a006');
 await e.clicar('a040','.sp');e.caixa('a040').click();await settle();await e.clicar('a040','Total');assert.equal(e.marca('a040'),'traço');
 e.f.mudar=()=>produtos().map(r=>({...r,conferido:false}));await e.atualizar();assert.equal(e.marca('a001'),'vazia');
 assert.equal(e.count(),'126 produtos · 0 conferidos'+SEM);
 // Vários dias: a dica de hoje, travada, com o traço; com a tag clicada também.
 e.f.mudar=produtos;await e.menu('data');await e.change(d.querySelector('[data-mov-atalho="7"]'),true);
 for(const tag of ['Total','.sp']){await e.clicar('a001',tag);assert.deepEqual([e.caixa('a001').disabled,e.caixa('a001').title,e.cell('a001','Conferido').title],[true,'Escolha um dia para conferir','Escolha um dia para conferir']);}
 await e.clicar('a001','Total');assert.equal(e.marca('a001'),'traço');
});

test('M-385: a marca feita enquanto a lista vem não some com a resposta; a recusada volta ao que era',async()=>{
 const e=await setupProdutos(),{f}=e;
 f.hold=p=>p==='/api/estoque/movimentacao';await e.atualizar();
 e.caixa('a006').click();await settle();assert.equal(e.marca('a006'),'tique');
 f.checkStatus=500;e.caixa('a020').click();await settle();assert.equal(e.marca('a020'),'vazia');f.checkStatus=200;
 // A resposta da lista saiu antes das marcas.
 f.hold=null;f.pending.pop().soltar();await settle();
 assert.equal(e.marca('a006'),'tique');assert.equal(e.marca('a020'),'vazia');
 // Recusada depois que a lista nova chegou: volta também nela.
 f.hold=p=>p==='/api/estoque/check';f.checkStatus=500;e.caixa('a006').click();await settle();await e.atualizar();assert.equal(e.marca('a006'),'vazia');
 f.hold=null;f.pending.pop().soltar();await settle();assert.equal(e.marca('a006'),'tique');
});

test('M-385: com a lista ainda vindo, a marca aceita fica quando o desmarcar dela é recusado (e o desmarcar aceito, quando o marcar é)',async()=>{
 const e=await setupProdutos(),{f}=e;
 f.hold=p=>p==='/api/estoque/movimentacao';await e.atualizar();
 // a006: marcada (aceita) e desmarcada (recusada). a001.sp, que a lista traz marcada: o contrário.
 await e.clicar('a001','.sp');
 for(const n of ['a006','a001']){
  const antes=e.marca(n),depois=antes==='vazia'?'tique':'vazia';
  e.caixa(n).click();await settle();assert.equal(e.marca(n),depois);
  f.checkStatus=500;e.caixa(n).click();await settle();assert.equal(e.marca(n),depois,'a recusada volta ao que era');f.checkStatus=200;
 }
 // A resposta da lista saiu antes das marcas: não as desfaz.
 f.hold=null;f.pending.pop().soltar();await settle();
 assert.deepEqual([e.marca('a006'),e.marca('a001')],['tique','vazia']);
 // A próxima leitura manda: vale o que o servidor disser.
 await e.atualizar();assert.deepEqual([e.marca('a006'),e.marca('a001')],['vazia','tique']);
});

test('M-385: busca em qualquer código da linha (ela vem inteira); Tags, Categoria e Situação por código; Estoque pelo Saldo da linha',async()=>{
 const e=comFiltros(await setupProdutos()),{d}=e;
 for(const q of ['a001.sp','A001','a001 preto .ra','fone a001 .pi']){await e.buscar(q);assert.deepEqual(e.skus(),['a001'],q);assert.equal(e.text('a001','Total'),'1.774',q);}
 await e.buscar('cabo sem tag');assert.deepEqual(e.skus(),['a040']);assert.equal(e.text('a040','Total'),'9');
 assert.equal(e.count(),'1 produto · 0 conferidos'+SEM);await e.buscar('');
 // M-388: as opções de Tags são as tags de envio. Sem a .cd e a .ra: a linha conta só as outras, sem as colunas delas.
 await e.menu('tag');assert.deepEqual([...d.querySelectorAll('[data-mov-opcao=tag]')].map(i=>i.parentElement.textContent),TAGS);
 await e.opcao('tag','.cd');await e.opcao('tag','.ra');
 assert.equal(e.linha('a001'),'A001 | Preto | Novo | a001 | 414 | — | 477 | 195 | 1.086 | 1 | 36 | 1.092 | 6');
 assert.equal(e.text('a001','Descrição'),'Fone A001 .ci','o 1º código que ficou');
 assert.equal(e.marca('a001'),'tique','todos os que ficaram');assert.equal(e.row('a020'),null,'sem nenhum, a linha sai');
 // A busca olha os códigos que a linha levou.
 await e.buscar('a001.cd');assert.deepEqual(e.skus(),[]);await e.buscar('');
 // Um código só: a caixinha é a dele, direto.
 await e.opcao('tag','.ci');await e.opcao('tag','.pi');
 assert.equal(e.caixa('a001').dataset.movConferir,'a001.sp');e.caixa('a001').click();await settle();
 assert.deepEqual([e.checks().at(-1).params.reference_id,e.checks().at(-1).params.conferido],['a001.sp','false']);
 await e.todas('tag');
 // Situação: do a040 fica só o ativo, que está só no Total.
 await e.opcao('situacao','Inativo');assert.equal(e.linha('a040'),'— | — | Novo | a040 | — | — | — | — | — | — | 3 | — | — | 3 | —');
 await e.todas('situacao');
 await e.marcar('categoria','Acessórios');assert.equal(e.row('a001'),null);await e.limpo('categoria');
 // Estoque: pelo Saldo da linha (o a020 zerado, o zABS-01 negativo).
 await e.opcao('estoque','P');assert.deepEqual(e.skus(),['a020','zabs-01']);
});

// ─── M-386 e M-387 (03/12/2026): Pedidos enviados e conferidos; os filtros do Layout ───────────────────────
// O a001 do pedido: 39 enviados (o 116 saiu por duas tags), 25 conferidos (.sp e .pi). O 116 também está no a006.
const numeros=(de,n)=>Array.from({length:n},(_,i)=>String(de+i));
const PEDIDOS={'a001.sp':[numeros(100,17),numeros(100,17)],'a001.ci':[numeros(200,10),[]],'a001.ra':[[...numeros(300,4),'116'],[]],'a001.pi':[numeros(400,8),numeros(400,8)],
 a006:[['116','900'],[]],'a040.sp':[['901'],['901']]};
const comPedidos=(o=PEDIDOS)=>produtos().map(r=>o[r.sku]?{...r,pedidos_enviados:o[r.sku][0],pedidos_conferidos:o[r.sku][1]}:r);

test('M-386: Pedidos enviados e conferidos — o total sem repetir, a tag clicada, um código, "—"; o contador sem repetir entre as linhas',async()=>{
 const e=await setupProdutos(({f})=>{f.mudar=()=>comPedidos();}),{d,f}=e,TUDO='126 produtos · 1 conferido · 41 pedidos enviados · 26 pedidos conferidos';
 assert.equal(e.pedidos('a001'),'39 | 25','o pedido que saiu por duas tags conta uma vez');
 assert.equal(e.pedidos('a006'),'2 | —');assert.equal(e.pedidos('a020'),'— | —');
 assert.equal(e.count(),TUDO,'o 116, que está no a001 e no a006, conta uma vez (somando as linhas daria 42)');
 for(const h of ['Pedidos enviados','Pedidos conferidos']){const td=e.cell('a001',h);assert.ok(td.classList.contains('p2-num'));assert.equal(td.querySelector('button,a'),null,'sem clique');}
 // A tag clicada: só o código dela; o contador continua no total da linha.
 for(const [tag,v] of [['.sp','17 | 17'],['.ci','10 | —'],['.ra','5 | —'],['.cd','— | —']]){await e.clicar('a001',tag);assert.equal(e.pedidos('a001'),v,tag);assert.equal(e.count(),TUDO);}
 await e.clicar('a001','Total');assert.equal(e.pedidos('a001'),'39 | 25');
 // O contador segue os filtros e a busca, em todas as páginas; no singular também.
 await e.buscar('a040');assert.equal(e.count(),'1 produto · 0 conferidos · 1 pedido enviado · 1 pedido conferido');await e.buscar('');
 await e.opcao('tag','.sp');assert.equal(e.pedidos('a001'),'23 | 8');assert.equal(e.count(),'123 produtos · 0 conferidos · 24 pedidos enviados · 8 pedidos conferidos');await e.todas('tag');
 d.querySelector('[data-mov-pagina="1"]').click();await settle();assert.equal(e.count(),TUDO);d.querySelector('[data-mov-pagina="-1"]').click();await settle();
 // Layout: as duas depois de Reserva; esconder não muda o contador (nem vai para o Excel).
 await e.menu('layout');await e.change(d.querySelector('[data-mov-coluna=pedidos_enviados]'),false);
 assert.deepEqual(e.heads().slice(-4),['Reserva','Pedidos conferidos','Conferido','Financeiro']);assert.equal(e.count(),TUDO);
 d.querySelector('[data-mov-excel]').click();await settle();assert.deepEqual(plain(e.t.planilhas.at(-1))[1].slice(-4),['Reserva','Pedidos conferidos','Conferido','Financeiro']);
 // Vários dias e um dia sem pedido nenhum.
 f.mudar=(rows,p)=>p.de===p.ate?produtos():comPedidos();
 await e.menu('data');await e.change(d.querySelector('[data-mov-atalho="7"]'),true);assert.equal(e.text('a001','Pedidos conferidos'),'25');assert.equal(e.count(),TUDO);
 await e.change(d.querySelector('[data-mov-atalho="7"]'),false);assert.equal(e.text('a001','Pedidos conferidos'),'—');assert.equal(e.count(),'126 produtos · 1 conferido'+SEM);
 // Resposta sem os dois campos: vazias, nunca "—"; o contador, sem eles.
 f.mudar=()=>produtos().map(({pedidos_enviados,pedidos_conferidos,...r})=>r);await e.atualizar();
 assert.equal(e.text('a001','Pedidos conferidos'),'');assert.equal(e.count(),'126 produtos · 1 conferido');
});

// A tela com o servidor que guarda as marcas dela (os enviados do código marcado viram conferidos) e a espera da
// releitura depois do Conferido encurtada; `releu` espera por ela.
async function setupMarcas(){
 const e=await setupProdutos(({w,f})=>{
  const orig=w.setTimeout;w.setTimeout=(fn,ms,...a)=>orig(fn,ms===1000?200:ms,...a);
  f.mudar=()=>{const m=new Map(f.calls.filter(c=>c.path==='/api/estoque/check').map(c=>[c.params.reference_id,c.params.conferido==='true']));
   return comPedidos().map(r=>m.has(r.sku)?{...r,conferido:m.get(r.sku),pedidos_conferidos:m.get(r.sku)?r.pedidos_enviados:[]}:r);};
 });
 e.releu=async()=>{await wait(260);await settle();};
 return e;
}
test('M-386 item 5: depois do último Conferido, uma releitura só, em silêncio — página, busca, filtros, menu, quadro e tag clicada ficam',async()=>{
 const e=await setupMarcas(),{d,f}=e;
 // Dois cliques seguidos, o 2º com o 1º ainda indo: a caixinha muda na hora e nada é relido até o último terminar.
 await e.opcao('situacao','Inativo');await e.clicar('a001','.ci');await e.abrir('a001','Saída');
 f.hold=p=>p==='/api/estoque/check';
 e.caixa('a006').click();e.caixa('a001').click();await settle();
 assert.deepEqual([e.marca('a006'),e.marca('a001')],['tique','vazia']);
 f.pending.shift().soltar();await e.releu();assert.equal(e.leituras().length,1,'ainda falta um');
 f.hold=null;f.pending.shift().soltar();await settle();
 await e.menu('layout');const linha=e.row('a006'),quadro=e.quadro(),menu=d.querySelector('[data-mov-menu-box]');
 await e.releu();assert.equal(e.leituras().length,2,'uma só');
 assert.deepEqual([e.pedidos('a006'),e.pedidos('a001')],['2 | 2','10 | —'],'o a006 pelo total, o a001 na .ci');
 assert.equal(e.count(),'126 produtos · 2 conferidos · 40 pedidos enviados · 26 pedidos conferidos','o 116 já estava na conta');
 assert.equal(e.row('a006'),linha,'sem redesenhar');assert.equal(e.quadro(),quadro);assert.ok(menu&&d.querySelector('[data-mov-menu-box]')===menu);
 assert.deepEqual(e.clicadas(),['a001.ci']);assert.equal(d.querySelector('[data-mov-menu=situacao]').textContent,'Situação (1)');
 // Um clique logo depois do outro (o 1º já gravado): também uma releitura só.
 e.caixa('a006').click();await settle();e.caixa('a001').click();await settle();await e.releu();
 assert.equal(e.leituras().length,3);assert.deepEqual([e.pedidos('a006'),e.pedidos('a001')],['2 | —','10 | 10']);
 // Na 2ª página com busca: ficam.
 await e.todas('situacao');await e.buscar('f');d.querySelector('[data-mov-pagina="1"]').click();await settle();const pagina=d.querySelector('.mov-pager span').textContent;
 e.caixa('f119').click();await settle();await e.releu();
 assert.equal(e.leituras().length,4);assert.equal(d.querySelector('.mov-pager span').textContent,pagina);assert.match(pagina,/^101–/);assert.equal(d.querySelector('[data-mov-q]').value,'f');
});
test('M-386 item 5: a releitura atrasada é ignorada; a lista que vinha no meio da marca relê depois; a que falha não muda nada',async()=>{
 const e=await setupMarcas(),{d,f}=e,lista=p=>p==='/api/estoque/movimentacao';
 // A releitura da 1ª marca chega depois da releitura da 2ª.
 f.hold=lista;e.caixa('a006').click();await settle();await e.releu();assert.equal(f.pending.length,1);
 e.caixa('a006').click();await settle();await e.releu();assert.equal(f.pending.length,2);
 f.pending[1].soltar();await settle();assert.equal(e.pedidos('a006'),'2 | —');
 f.pending[0].soltar();await settle();assert.equal(e.pedidos('a006'),'2 | —','a de antes não vale');
 // O Atualizar saiu antes da marca: a resposta dele vem sem ela; a releitura vem depois.
 f.pending.length=0;await e.atualizar();e.caixa('a006').click();await settle();await e.releu();
 assert.equal(f.pending.length,1,'com a lista ainda vindo, espera');
 f.hold=null;f.pending[0].soltar();await settle();assert.deepEqual([e.marca('a006'),e.pedidos('a006')],['tique','2 | —']);
 await e.releu();assert.equal(e.pedidos('a006'),'2 | 2');
 // Sem resposta: fica o que estava, sem aviso nem erro no lugar da lista.
 f.listaStatus=503;e.caixa('a006').click();await settle();await e.releu();
 assert.deepEqual([e.marca('a006'),e.pedidos('a006')],['vazia','2 | 2']);assert.equal(d.querySelector('[data-mov-erro]'),null);
 f.listaStatus=200;
 // Outro período antes da releitura: a lista dele é a que vale.
 e.caixa('a006').click();await e.menu('data');await e.change(d.querySelector('[data-mov-atalho="7"]'),true);await e.releu();
 assert.equal(e.ultima().de,'2026-11-26');assert.equal(e.caixa('a006').disabled,true);
});
test('M-386 item 5: a releitura do Conferido não deixa o quadro aberto com os lançamentos de antes (os códigos da automática vão com ela)',async()=>{
 const e=await setupMarcas(),{f}=e,lista=p=>p==='/api/estoque/movimentacao';
 // A rota leve avisa cada mudança uma vez só; sem `ja`, a automática espera os 15 s dela.
 const mudou=async ja=>{if(ja)e.t.relerJa();e.w.eval("movSaldoMudou(['a001.ci'])");await wait(5);await settle();};
 await e.clicar('a001','.ci');await e.abrir('a001','Saída');let quadros=e.quadros().length;
 // O a001.ci mudou e a automática ainda não respondeu quando sai a do Conferido do a006: nas duas ordens de chegada.
 for(const ordem of [[0,1],[1,0]]){
  f.hold=lista;await mudou(true);e.caixa('a006').click();await settle();await e.releu();assert.equal(f.pending.length,2);
  f.hold=null;for(const i of ordem){f.pending[i].soltar();await settle();}
  assert.equal(e.quadros().length,++quadros,`chegada ${ordem}: relido uma vez`);f.pending.length=0;
 }
 // O que já foi relido não é de novo.
 e.caixa('a006').click();await settle();await e.releu();assert.equal(e.quadros().length,quadros);
 // O a001.ci muda com o Atualizar ainda vindo, e o a006 é conferido.
 f.hold=lista;await e.atualizar();quadros=e.quadros().length;await mudou();
 e.caixa('a006').click();await settle();await e.releu();assert.equal(f.pending.length,1,'com a lista ainda vindo, espera');
 f.hold=null;f.pending.pop().soltar();await settle();await e.releu();assert.equal(e.quadros().length,quadros+1);
});
test('M-386 item 6: a releitura automática troca também os Pedidos enviados, os conferidos e o contador (o Conferido não)',async()=>{
 const e=await setupProdutos(({f})=>{f.mudar=()=>comPedidos();}),{f}=e,veio=await releitura(e);
 await e.clicar('a001','.ci');const tr=e.row('a001');
 f.mudar=()=>comPedidos({...PEDIDOS,'a001.ci':[numeros(200,11),['200']],'a001.sp':[numeros(100,18),[]]}).map(r=>r.sku==='a001.ci'?{...r,conferido:false}:r);await veio(['a001.ci']);
 assert.equal(e.row('a001'),tr);assert.equal(e.pedidos('a001'),'11 | 1','a tag clicada');assert.equal(e.marca('a001'),'tique');
 assert.equal(e.count(),'126 produtos · 1 conferido · 43 pedidos enviados · 10 pedidos conferidos');
 await e.clicar('a001','Total');assert.equal(e.pedidos('a001'),'41 | 9');
});

// Os "Filtrar" do Layout: abre (e o menu, se preciso) e lê o quadro de uma coluna.
function comFiltros(e){
 const {d}=e;
 e.link=k=>d.querySelector(`[data-mov-filtrar=${k}]`);e.box=k=>d.querySelector(`[data-mov-filtrar-box=${k}]`);
 e.filtrar=async k=>{if(!d.querySelector('[data-mov-menu-box=layout]'))await e.menu('layout');if(!e.box(k)){e.link(k).click();await settle();}return e.box(k);};
 e.opcoes=async k=>[...(await e.filtrar(k)).querySelectorAll('.p2-layout-values label')].map(l=>`${l.textContent}${l.querySelector('input').checked?'':' (não)'}`).join(' | ');
 e.marcar=async(k,...textos)=>{for(const t of textos){[...(await e.filtrar(k)).querySelectorAll('.p2-layout-values label')].find(l=>l.textContent===t).querySelector('input').click();await settle();}};
 e.so=async(k,...textos)=>{(await e.filtrar(k)).querySelector('[data-mov-nenhuma]').click();await settle();await e.marcar(k,...textos);};
 e.limpo=async k=>{(await e.filtrar(k)).querySelector('[data-mov-todas]').click();await settle();};
 e.cheios=()=>[...d.querySelectorAll('#movimentacao-bar .is-filtered')].map(b=>b.dataset.movMenu).join(' ');
 return e;
}
test('M-387: o "Filtrar" de Cor, Condição, Entrada, Saída, Saldo, Reserva e Conferido — quadro, opções, Limpar, Marcar todas e o filtro ligado',async()=>{
 const e=comFiltros(await setupProdutos()),{d}=e;
 await e.menu('layout');
 assert.deepEqual([...d.querySelectorAll('[data-mov-coluna]')].map(i=>i.parentElement.textContent),['Produto modelo','Cor','Condição','Código (SKU)','Centro de custo','Produto categoria','Estoque','Entrada','Saída','Saldo','Reserva','Pedidos enviados','Pedidos conferidos','Conferido','Financeiro']);
 assert.equal(d.querySelector('.p2-layout-filter'),null,'fechados ao abrir o menu');
 // Clicar abre embaixo da linha; de novo, fecha; vários abertos; sair do menu fecha todos.
 e.link('cor').click();await settle();assert.equal(e.box('cor').previousElementSibling.dataset.movColunaRow,'cor');
 e.link('cor').click();await settle();assert.equal(e.box('cor'),null);
 assert.equal(await e.opcoes('cor'),'Preto | (em branco)','o texto da célula: a Cor do 1º código que tem');
 assert.equal(await e.opcoes('condicao'),'Avulso, Novo, Salvado | Novo | (em branco)');
 for(const k of ['entrada','saida','saldo','reserva'])assert.equal(await e.opcoes(k),'Negativo | Positivo | Zerado',k);
 assert.equal(await e.opcoes('conferido'),'Não | Sim');assert.equal(d.querySelectorAll('.p2-layout-filter').length,7);
 assert.deepEqual([...e.box('cor').querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 await e.menu('layout');await e.menu('layout');assert.equal(d.querySelector('.p2-layout-filter'),null);
 // Uma opção, duas e "(em branco)"; Limpar deixa a lista vazia; Marcar todas volta.
 assert.equal(e.cheios(),'data');
 await e.so('condicao','Novo');assert.deepEqual(e.skus(),['a001']);
 assert.deepEqual([e.link('condicao').textContent,e.link('condicao').classList.contains('is-on'),e.link('cor').textContent],['Filtro ligado',true,'Filtrar']);assert.equal(e.cheios(),'data layout');
 await e.marcar('condicao','Avulso, Novo, Salvado');assert.deepEqual(e.skus(),['a001','a040']);
 await e.marcar('condicao','Novo','(em branco)');assert.equal(e.row('a001'),null);assert.match(e.count(),/^125 produtos/);
 await e.so('condicao');assert.deepEqual(e.skus(),[]);assert.match(e.count(),/^0 produtos/);assert.match(d.querySelector('table.mov-grid tbody').textContent,/Nenhum produto/);
 assert.equal(await e.opcoes('condicao'),'Avulso, Novo, Salvado (não) | Novo (não) | (em branco) (não)','as opções são as da lista inteira');
 await e.limpo('condicao');assert.match(e.count(),/^126 produtos/);assert.equal(e.cheios(),'data');assert.equal(e.link('condicao').textContent,'Filtrar');
 await e.so('cor','Preto');assert.deepEqual(e.skus(),['a001']);await e.limpo('cor');
 // Pelo sinal do número da linha ("—" é Zerado).
 await e.so('entrada','Positivo');assert.deepEqual(e.skus(),['a001']);await e.limpo('entrada');
 await e.so('saida','Positivo');assert.deepEqual(e.skus(),['a001','a006','a040']);await e.so('saida','Negativo');assert.deepEqual(e.skus(),[]);await e.limpo('saida');
 await e.so('reserva','Positivo');assert.deepEqual(e.skus(),['a001','a006','a040']);
 // Dois juntos; o Zerado da Reserva com o Saldo negativo.
 await e.so('reserva','Zerado');await e.so('saldo','Negativo');assert.deepEqual(e.skus(),['zabs-01']);await e.limpo('reserva');await e.limpo('saldo');
 // Conferido: Sim só com todos os códigos; o traço é Não.
 assert.equal(e.marca('a001'),'traço');await e.so('conferido','Sim');assert.deepEqual(e.skus(),['zabs-01']);
 await e.so('conferido','Não');assert.ok(e.row('a001'));assert.match(e.count(),/^125 produtos · 0 conferidos/);await e.limpo('conferido');
});
test('M-387: Saldo e o botão Estoque são o mesmo filtro; Situação também fica cheio (M-627: Categoria, pelo Layout); página 1; coluna escondida, tag clicada e recarregar',async()=>{
 const CHAVE='erp.produtos2.movimentacao.colunas',e=comFiltros(await setupProdutos()),{d,w}=e;
 // Pelo Layout, o botão Estoque muda junto; pelo botão, o Layout também.
 await e.marcar('saldo','Zerado');assert.equal(d.querySelector('[data-mov-menu=estoque]').textContent,'Estoque (2)');assert.equal(e.cheios(),'estoque data layout');
 await e.opcao('estoque','Z');assert.equal(e.cheios(),'data');await e.opcao('estoque','N');
 assert.equal(await e.opcoes('saldo'),'Negativo (não) | Positivo | Zerado');assert.equal(e.link('saldo').textContent,'Filtro ligado');await e.limpo('saldo');
 // Situação fica cheio (sem o Layout); M-388: o Tags, com o Layout; M-627: a Categoria, só o Layout.
 await e.marcar('categoria','Mala');assert.equal(e.cheios(),'data layout');await e.opcao('situacao','Inativo');assert.equal(e.cheios(),'situacao data layout');
 await e.todas('situacao');await e.limpo('categoria');assert.equal(e.cheios(),'data');await e.opcao('tag','.sp');assert.equal(e.cheios(),'tag data layout');await e.todas('tag');
 // Filtrar volta à página 1.
 d.querySelector('[data-mov-pagina="1"]').click();await settle();await e.marcar('reserva','Negativo');assert.match(d.querySelector('.mov-pager span').textContent,/^1–100/);await e.limpo('reserva');
 // A linha filtrada continua mostrando a tag clicada; o filtro olha o total dela (o a001.ci não tem Entrada).
 await e.clicar('a001','.ci');await e.so('entrada','Positivo');assert.deepEqual(e.skus(),['a001']);assert.deepEqual(e.clicadas(),['a001.ci']);assert.equal(e.text('a001','Entrada'),'—');
 // A coluna escondida não desliga o filtro dela; o Layout guarda só as colunas; o Excel segue o filtro.
 await e.change(d.querySelector('[data-mov-coluna=entrada]'),false);assert.deepEqual(e.skus(),['a001']);assert.equal(e.link('entrada').textContent,'Filtro ligado');
 d.querySelector('[data-mov-excel]').click();await settle();assert.equal(plain(e.t.planilhas.at(-1))[2].length,1);
 const salvo=w.localStorage.getItem(CHAVE);assert.deepEqual(Object.entries(JSON.parse(salvo)).filter(([,v])=>v!==true),[['entrada',false]]);
 assert.equal(Object.keys(w.localStorage).filter(k=>k.includes('movimentacao')).length,1);
 const novo=comFiltros(await setupProdutos(({w})=>w.localStorage.setItem(CHAVE,salvo)));
 assert.ok(!novo.heads().includes('Entrada'));assert.match(novo.count(),/^126 produtos/);assert.equal(novo.cheios(),'data','recarregou: sem filtro');
 // O filtro que reduz a linha muda o texto da célula: o texto novo também é uma opção.
 assert.equal(await novo.opcoes('condicao'),'Avulso, Novo, Salvado | Novo | (em branco)');
 await novo.opcao('situacao','Ativo');assert.equal(await novo.opcoes('condicao'),'Avulso, Novo, Salvado | Avulso, Salvado | Novo | (em branco)');
 await novo.so('condicao');assert.deepEqual(novo.skus(),[]);await novo.marcar('condicao','Avulso, Salvado');assert.deepEqual(novo.skus(),['a040']);
 // O Conferido marcado com "Não" no filtro sai da lista na hora; recusado, volta.
 await novo.todas('situacao');await novo.limpo('condicao');await novo.so('conferido','Não');
 novo.f.hold=p=>p==='/api/estoque/check';novo.f.checkStatus=500;novo.caixa('a006').click();await settle();assert.equal(novo.row('a006'),null);
 novo.f.hold=null;novo.f.pending.pop().soltar();await settle();assert.ok(novo.row('a006'));assert.equal(novo.marca('a006'),'vazia');
});
test('M-387: o redesenho não volta ao topo o menu Layout nem as caixinhas de um "Filtrar"; o foco fica na caixinha',async()=>{
 const e=comFiltros(await setupProdutos()),{d}=e;await e.filtrar('cor');await e.filtrar('conferido');
 const rola=()=>[d.querySelector('[data-mov-menu-box=layout]').scrollTop,e.box('cor').querySelector('.p2-layout-values').scrollTop];
 d.querySelector('[data-mov-menu-box=layout]').scrollTop=90;e.box('cor').querySelector('.p2-layout-values').scrollTop=30;
 const i=e.box('conferido').querySelector('input');i.focus();i.click();await settle();
 assert.notEqual(e.box('conferido').querySelector('input'),i);assert.equal(d.activeElement,e.box('conferido').querySelector('input'));assert.deepEqual(rola(),[90,30]);
 await e.t.refresh();await settle();assert.deepEqual(rola(),[90,30]);assert.equal(e.leituras().length,1);
 await e.menu('layout');await e.menu('layout');assert.equal(d.querySelector('[data-mov-menu-box=layout]').scrollTop,0,'aberto de novo: do alto');
});

// ─── M-388 e M-389 (03/12/2026): o filtro por tag de envio (Layout e botão Tags), as tags no Layout e o Excel ───────
test('M-388: filtro por tag — uma, duas, todas e nenhuma, pelo Layout e pelo botão Tags; tudo conta só as tags marcadas',async()=>{
 const e=comFiltros(await setupProdutos(({f})=>{f.mudar=()=>comPedidos();})),{d,w}=e,TUDO=e.count();
 const tags=()=>d.querySelector('[data-mov-menu=tag]').textContent,colunas=()=>e.heads().slice(7,e.heads().indexOf('Entrada')).join(' ');
 // Embaixo das tags, o quadro com uma caixinha por tag, todas marcadas.
 assert.equal(await e.opcoes('estoque'),TAGS.join(' | '));
 assert.equal(e.box('estoque').previousElementSibling.querySelector('[data-mov-coluna-tag]').dataset.movColunaTag,'.sp','depois da última tag');
 assert.deepEqual([e.link('estoque').textContent,tags(),e.cheios()],['Filtrar','Tags','data']);
 // Só a .sp, da 2ª página: volta à 1ª; um código na linha, com o Código sem a tag; o que só aparece no Total sai.
 d.querySelector('[data-mov-pagina="1"]').click();await settle();await e.so('estoque','.sp');
 assert.match(d.querySelector('.mov-pager span').textContent,/^1–3 de 3/);assert.deepEqual(e.skus(),['a001','a040','zabs-01']);
 assert.deepEqual([e.link('estoque').textContent,e.link('estoque').classList.contains('is-on'),tags(),e.cheios()],['Filtro ligado',true,'Tags (1)','tag data layout']);
 assert.equal(colunas(),'.sp Total');assert.equal(d.querySelector('table.mov-grid thead [data-column=estoque]').colSpan,2);
 assert.equal(d.querySelector('table.mov-grid').style.minWidth,`${240+118+88+88+104+2*110+50+64+4*68+4*80}px`);assert.equal(d.querySelectorAll('table.mov-grid col').length,e.heads().length);
 assert.equal(e.linha('a001'),'— | — | Novo | a001 | 195 | 195 | 1 | 18 | 196 | 1');assert.equal(e.pedidos('a001'),'17 | 17');
 assert.equal(e.linha('a040'),'— | — | Avulso, Salvado | a040 | 6 | 6 | — | 6 | 10 | 4','sem o código que só aparece no Total');
 assert.equal(e.count(),'3 produtos · 2 conferidos · 18 pedidos enviados · 18 pedidos conferidos');
 // Conferido e lançamentos, direto; o número da tag mostra o código exato.
 assert.equal(e.marca('a001'),'tique');assert.equal(e.caixa('a001').dataset.movConferir,'a001.sp');assert.equal(e.caixa('a001').hasAttribute('aria-disabled'),false);
 await e.abrir('a001','Saída');assert.equal(e.quadros().at(-1).params.sku,'a001.sp');await e.abrir('a001','Saída');
 await e.clicar('a001','.sp');assert.equal(e.text('a001','Código'),'a001.sp');
 // O botão Tags é o mesmo estado: mais a .ci; os outros filtros olham a linha reduzida.
 await e.opcao('tag','.ci');assert.equal(tags(),'Tags (2)');assert.equal(colunas(),'.ci .sp Total');assert.match(e.count(),/^123 produtos/);
 assert.equal(e.text('a001','Código'),'a001.sp','a tag clicada continua');await e.clicar('a001','Total');
 assert.equal(e.linha('a001'),'A001 | Preto | Novo | a001 | 414 | 195 | 609 | 1 | 28 | 610 | 1');assert.equal(e.pedidos('a001'),'27 | 17');
 assert.equal(await e.opcoes('estoque'),'.cd (não) | .ci | .dv (não) | .pi (não) | .ra (não) | .sp');
 await e.so('conferido','Sim');assert.deepEqual(e.skus(),['a001','zabs-01'],'a .ci e a .sp estão ticadas');await e.limpo('conferido');
 // A tag clicada que sai do filtro: a linha volta ao total das marcadas (e marcar de novo não a devolve).
 await e.clicar('a001','.ci');await e.marcar('estoque','.ci');assert.equal(e.numeros('a001'),'a001 | 1 | 18 | 196 | 1');assert.deepEqual(e.clicadas(),[]);
 await e.marcar('estoque','.ci');assert.equal(e.numeros('a001'),'a001 | 1 | 28 | 610 | 1');
 // Nenhuma: a lista vazia; todas: tudo de volta, com o que só aparece no Total.
 await e.so('estoque');assert.deepEqual([e.skus().length,tags(),colunas()],[0,'Tags (0)','Total']);assert.match(d.querySelector('table.mov-grid tbody').textContent,/Nenhum produto/);
 await e.todas('tag');assert.equal(e.count(),TUDO);assert.equal(e.cheios(),'data');assert.ok(e.row('a030.us'));assert.equal(e.linha('a001'),'A001 | Preto | Novo | a001 | 200 | 414 | — | 477 | 488 | 195 | 1.774 | 1 | 41 | 1.780 | 6');
 // Não é guardado; sem as tags na resposta, o filtro não vale.
 await e.so('estoque','.sp');assert.equal(Object.keys(w.localStorage).some(k=>k.includes('movimentacao')),false);
 e.f.tags=[];await e.atualizar();assert.match(e.count(),/^131 produtos/);
});
test('M-388: as tags no Layout — o saldo da lista inteira, a caixinha só da coluna, Estoque escondido, Marcar todas e Limpar, recarregar e tag nova',async()=>{
 const CHAVE='erp.produtos2.movimentacao.tags_escondidas',e=comFiltros(await setupProdutos()),{d,w}=e;
 const tags=(x=e)=>[...x.d.querySelectorAll('.p2-layout-tag')].map(l=>`${l.querySelector('label').textContent} ${l.querySelector('[data-mov-tag-saldo]').textContent}${l.querySelector('input').checked?'':' (não)'}`).join(' | ');
 const caixa=async(t,on)=>{await e.change(d.querySelector(`[data-mov-coluna-tag="${t}"]`),on);},SALDOS='.cd 935 | .ci 534 | .dv 0 | .pi 477 | .ra 488 | .sp 199';
 const total=()=>['Total','Entrada','Saída','Saldo','Reserva'].map(h=>e.text('a001',h)).join(' '),TOTAL='1.774 1 41 1.780 6';
 await e.menu('layout');assert.equal(tags(),SALDOS);assert.equal(d.querySelector('[data-mov-coluna-row=estoque]').nextElementSibling.className,'p2-layout-row p2-layout-tag');
 // Sem busca nem filtro.
 await e.buscar('a040');await e.so('estoque','.sp');assert.equal(tags(),SALDOS);await e.limpo('estoque');await e.buscar('');
 // Esconder a .sp: só a coluna dela (a linha que a mostrava volta ao total); não filtra nem liga filtro.
 await e.clicar('a001','.sp');await e.menu('layout');const i=d.querySelector('[data-mov-coluna-tag=".sp"]');i.focus();await caixa('.sp',false);
 assert.ok(!e.heads().includes('.sp'));assert.deepEqual([total(),e.text('a001','Código'),e.cheios()],[TOTAL,'a001','data']);assert.match(e.count(),/^126 produtos/);
 assert.equal(d.activeElement,d.querySelector('[data-mov-coluna-tag=".sp"]'));assert.deepEqual(JSON.parse(w.localStorage.getItem(CHAVE)),['.sp']);
 // Com o filtro ligado: escondida, ela continua filtrando; as outras só voltam com o filtro.
 await e.so('estoque','.sp','.ci');assert.deepEqual(e.heads().slice(7,9),['.ci','Total']);assert.equal(e.text('a001','Total'),'609');
 await caixa('.sp',true);assert.deepEqual(e.heads().slice(7,10),['.ci','.sp','Total']);await caixa('.ra',false);await caixa('.ra',true);assert.ok(!e.heads().includes('.ra'));
 // O Estoque escondido leva as tags e o Total; o filtro continua.
 await e.change(d.querySelector('[data-mov-coluna=estoque]'),false);assert.ok(!e.heads().some(h=>TAGS.includes(h)||h==='Total'));
 assert.equal(e.text('a001','Saldo'),'610');assert.equal(e.link('estoque').textContent,'Filtro ligado');assert.equal(tags(),SALDOS);await e.limpo('estoque');
 // "Marcar todas · Limpar" do alto valem também para elas.
 d.querySelector('[data-mov-colunas-limpar]').click();await settle();assert.equal(tags().match(/\(não\)/g).length,6);
 await e.change(d.querySelector('[data-mov-coluna=estoque]'),true);assert.deepEqual(e.heads(),['Descrição','Total']);
 d.querySelector('[data-mov-colunas-todas]').click();await settle();assert.equal(tags(),SALDOS);assert.equal(e.heads().length,22);
 // Recarregar: a escondida fica, e a tag nova nasce à vista.
 await caixa('.dv',false);const salvo=w.localStorage.getItem(CHAVE);
 const novo=await setupProdutos(({w,f})=>{w.localStorage.setItem(CHAVE,salvo);f.tags=[...TAGS,'.zz'];});assert.deepEqual(novo.heads().slice(7,14),['.cd','.ci','.pi','.ra','.sp','.zz','Total']);
 // O saldo acompanha a releitura automática, como as células.
 const veio=await releitura(novo);await novo.menu('layout');const menu=novo.d.querySelector('[data-mov-menu-box]');
 novo.f.mudar=()=>produtos().map(r=>r.sku==='a001.sp'?{...r,saldo:206}:r);await veio(['a001.sp']);
 assert.match(tags(novo),/\.dv 0 \(não\).*\.sp 209 \| \.zz 0$/);assert.equal(novo.d.querySelector('[data-mov-menu-box]'),menu,'sem redesenhar');
});
test('M-389: Excel — uma linha por produto, sempre o total dela, as tags como colunas e os números como número',async()=>{
 const e=comFiltros(await setupProdutos(({f})=>{f.mudar=()=>comPedidos();})),{d}=e;
 const excel=async()=>{d.querySelector('[data-mov-excel]').click();await settle();const [aba,cab,lin]=plain(e.t.planilhas.at(-1));assert.equal(aba,'Movimentação');return {cab,lin,de:n=>lin.find(l=>l[cab.indexOf('Código')]===n)};};
 // Com a tag clicada numa linha, sai o total; as colunas e as linhas da tela, na ordem dela, em todas as páginas.
 await e.clicar('a001','.sp');let x=await excel();
 assert.deepEqual(x.cab,e.heads());assert.equal(x.lin.length,126);assert.deepEqual(x.lin.slice(0,5).map(l=>l[4]),e.skus().slice(0,5));
 assert.deepEqual(x.de('a001'),['Fone A001','A001','Preto','Novo','a001','','Acessórios',200,414,0,477,488,195,1774,1,41,1780,6,39,25,'Não',''],'o traço é "Não"');
 assert.deepEqual(x.de('a040').slice(2),['','Avulso, Novo, Salvado','a040','','Celular',0,0,0,0,0,6,9,0,6,13,4,1,1,'Não','']);
 assert.deepEqual(x.de('zABS-01').slice(-6),[-2,0,0,0,'Sim',''],'o Código como na tela');
 assert.equal(e.notice(),'Planilha com 126 produtos baixada.');assert.equal(e.t.baixados.at(-1),'movimentacao-2026-12-02.xlsx');
 // Só a .sp no filtro: a coluna e os números dela.
 await e.so('estoque','.sp');x=await excel();assert.deepEqual(x.cab.slice(4,10),['Código','Centro de custo','Produto categoria','.sp','Total','Entrada']);assert.equal(x.lin.length,3);
 assert.deepEqual(x.de('a001').slice(4),['a001','','Acessórios',195,195,1,18,196,1,17,17,'Sim','']);await e.limpo('estoque');
 // Filtro do Layout, tag e coluna escondidas.
 await e.so('conferido','Sim');await e.change(d.querySelector('[data-mov-coluna-tag=".ci"]'),false);await e.change(d.querySelector('[data-mov-coluna=reserva]'),false);
 x=await excel();assert.deepEqual(x.lin.map(l=>l[4]),['zABS-01']);assert.deepEqual(x.cab,e.heads());assert.ok(!x.cab.includes('.ci')&&!x.cab.includes('Reserva'));
});

// ─── M-468 (04/12/2026): a ordem das colunas e das tags pelo Layout (a função comum do app.js, M-466) ───────────────
const ORDEM=['erp.produtos2.movimentacao.colunas_ordem','erp.produtos2.movimentacao.tags_ordem'],FABRICA=['produto_modelo','cor','condicao','code','centro_custo','categoria','estoque','entrada','saida','saldo','reserva','pedidos_enviados','pedidos_conferidos','conferido','financeiro'];
// O jsdom não tem tela: no menu Layout, cada linha ganha 24px, uma embaixo da outra.
function comOrdem(e){
 const {d,w}=e;
 w.HTMLElement.prototype.getBoundingClientRect=function(){
  const lista=this.closest('.p2-layout-menu')?.querySelector('.p2-layout-options'),r=(top,height)=>({top,height,bottom:top+height,left:0,right:0,width:0,x:0,y:top});
  if(!lista||this===lista||!lista.contains(this))return lista?r(this===lista?40:0,this===lista?24*lista.children.length:720):r(0,0);
  let linha=this;while(linha.parentElement!==lista)linha=linha.parentElement;
  return r(40+24*[...lista.children].indexOf(linha)+Number(/,\s*(-?[\d.]+)px\)/.exec(linha.style.transform)?.[1]||0),24);
 };
 const meio=el=>el.getBoundingClientRect().top+12,ponteiro=(tipo,alvo,y)=>alvo.dispatchEvent(new w.PointerEvent(tipo,{bubbles:true,cancelable:true,pointerId:1,buttons:tipo==='pointerup'?0:1,clientX:50,clientY:y}));
 e.alca=id=>d.querySelector(`[data-mov-ordem="${id}"],[data-mov-ordem-tag="${id}"]`);e.nome=id=>e.alca(id).nextElementSibling;
 // Aperta e leva até em cima da outra linha; e.solta() solta, e o navegador manda o clique em seguida.
 e.pega=(alvo,sobre,dy=0)=>{const y=meio(e.alca(sobre))+dy;ponteiro('pointerdown',alvo,meio(alvo));ponteiro('pointermove',alvo,y);};
 e.solta=async alvo=>{ponteiro('pointerup',d.body,0);(alvo||d.querySelector('[data-mov-coluna-row] label')).click();await settle();};
 e.leva=async(alvo,sobre)=>{e.pega(alvo,sobre);await e.solta();};
 e.esc=()=>d.body.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
 e.menuColunas=()=>[...d.querySelectorAll('[data-mov-coluna-row]')].map(l=>l.dataset.movColunaRow);
 e.menuTags=()=>[...d.querySelectorAll('[data-mov-coluna-tag]')].map(i=>i.dataset.movColunaTag);
 e.guardado=()=>ORDEM.map(k=>w.localStorage.getItem(k));
 e.naMao=()=>d.querySelectorAll('.ordem-levantada,.ordem-traco').length;
 return e;
}

test('M-468: Saldo solto depois do Código — menu, tabela, Excel e repintura juntos; sem reler; página, filtro, quadro, tag clicada e rolagens ficam; recarregar fica',async()=>{
 const e=comOrdem(comFiltros(await setupProdutos(({f})=>{f.mudar=()=>produtos().map(r=>r.numero==='zabs-01'?{...r,saida:3}:r);}))),{d,w}=e,rola=k=>d.querySelector(k);
 await e.menu('layout');
 const lay=d.querySelector('[data-mov-menu-box=layout]'),alto=lay.querySelector('.catalog-bar-menu-head');
 assert.equal(alto.textContent,'Marcar todas·Limpar·Ordem original');assert.ok([...alto.querySelectorAll('button')].every(b=>b.type==='button'));
 const linhas=[...lay.querySelectorAll('.p2-layout-row')];assert.equal(linhas.length,21);
 for(const l of linhas)assert.deepEqual([l.firstElementChild.className,l.firstElementChild.title,l.children[1].tagName],['ordem-alca','Arraste para mudar a ordem','LABEL']);
 assert.doesNotMatch(lay.outerHTML,/\sstyle=|Bling/);assert.deepEqual([e.menuColunas(),e.guardado()],[FABRICA,[null,null]],'abrir não grava');
 // A 2ª página, com um filtro, uma tag clicada e o quadro abertos.
 await e.marcar('saldo','Zerado');d.querySelector('[data-mov-pagina="1"]').click();await settle();
 await e.clicar('f110','.ci');await e.abrir('zabs-01','Saída');await e.filtrar('saldo');
 // M-1020: a rolagem para o lado só volta com a tabela mais larga que a moldura (como no navegador; o jsdom não mede).
 Object.defineProperty(w.HTMLElement.prototype,'scrollWidth',{configurable:true,get(){return this.matches?.('[data-mov-frame]')?2000:0;}});
 Object.defineProperty(w.HTMLElement.prototype,'clientWidth',{configurable:true,get(){return this.matches?.('[data-mov-frame]')?1000:0;}});
 const frame=rola('[data-mov-frame]');frame.scrollLeft=70;frame.dispatchEvent(new w.Event('scroll'));rola('[data-mov-rola=layout]').scrollTop=9;
 const fica=()=>[d.querySelector('.mov-pager span').textContent,e.skus(),e.count(),e.cheios(),e.clicadas(),e.quadro().dataset.movQuadro,e.quadros().length,e.leituras().length,e.box('saldo').textContent,rola('[data-mov-frame]').scrollLeft,rola('[data-mov-rola=layout]').scrollTop,w.localStorage.getItem('erp.produtos2.movimentacao.colunas')];
 const antes=fica(),largura=d.querySelector('table.mov-grid').style.minWidth,caixas=d.querySelectorAll('[data-mov-coluna]:checked').length;
 assert.match(antes[0],/^101–125 de 125/);
 await e.leva(e.alca('saldo'),'estoque');
 const ordem=['produto_modelo','cor','condicao','code','centro_custo','categoria','saldo','estoque','entrada','saida','reserva','pedidos_enviados','pedidos_conferidos','conferido','financeiro'];
 const HEADS=['Descrição','Produto modelo','Cor','Condição','Código','Centro de custo','Produto categoria','Saldo',...TAGS,'Total','Entrada','Saída','Reserva','Pedidos enviados','Pedidos conferidos','Conferido','Financeiro'];
 assert.deepEqual([e.menuColunas(),e.heads(),e.guardado()],[ordem,HEADS,[JSON.stringify(ordem),null]]);
 assert.deepEqual(fica(),antes);assert.equal(d.querySelectorAll('[data-mov-coluna]:checked').length,caixas,'o clique de soltar não desmarca');
 assert.equal(e.box('saldo').previousElementSibling.dataset.movColunaRow,'saldo','o "Filtrar" aberto vai com a linha');
 assert.deepEqual([...d.querySelectorAll('table.mov-grid col')].slice(4,10).map(c=>c.className),['mov-col-code','mov-col-centro_custo','mov-col-categoria','mov-col-saldo','mov-col-tag','mov-col-tag']);assert.equal(d.querySelector('table.mov-grid').style.minWidth,largura);
 await e.limpo('saldo');assert.deepEqual([e.text('a001','Saldo'),e.text('a001','.cd'),e.text('a001','Total')],['1.780','200','1.774']);
 d.querySelector('[data-mov-excel]').click();await settle();
 const [,cab,lin]=plain(e.t.planilhas.at(-1));assert.deepEqual(cab,HEADS);assert.deepEqual(lin[0].slice(4,10),['a001','','Acessórios',1780,200,414]);
 // A releitura automática repinta cada número na coluna dele.
 const veio=await releitura(e);e.f.mudar=()=>produtos().map(r=>r.sku==='a001.sp'?{...r,saldo:206}:r);await veio(['a001.sp']);
 assert.deepEqual([e.text('a001','Saldo'),e.text('a001','.sp'),e.text('a001','Total'),e.text('a001','Entrada')],['1.790','205','1.784','1']);
 // A caixinha desligada guarda o lugar, e nem ela nem o alto do menu mexem na ordem.
 await e.menu('layout');await e.change(d.querySelector('[data-mov-coluna=saldo]'),false);await e.change(d.querySelector('[data-mov-coluna=saldo]'),true);
 for(const b of ['limpar','todas']){d.querySelector(`[data-mov-colunas-${b}]`).click();await settle();}
 assert.deepEqual([e.heads(),e.guardado()],[HEADS,[JSON.stringify(ordem),null]]);
 const novo=await setupProdutos(({w})=>w.localStorage.setItem(ORDEM[0],JSON.stringify(ordem)));assert.deepEqual(novo.heads(),HEADS);
});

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
test('08/12: Movimentação — a coluna e a tag são arrastadas pelo próprio cabeçalho da tabela; a tag só troca com tag (Total e Descrição ficam); cada uma grava a sua chave',async()=>{
 const e=comOrdem(await setupProdutos()),{d,w}=e;await e.menu('layout');
 const leva=arrastaTh(w,d),ths=(n='')=>[...d.querySelectorAll(`thead th[data-mov-ordem${n}-th]`)],ids=(n='')=>ths(n).map(t=>t.getAttribute(`data-mov-ordem${n}-th`));
 const cols=ids(),tags=ids('-tag'),menu=e.menuColunas(),menuTags=e.menuTags();
 assert.ok(cols.length>2&&tags.length>1);assert.equal(d.querySelector('thead th.mov-desc').hasAttribute('data-ordem-th'),false);
 assert.equal(d.querySelector('thead th[data-mov-saldo="Total"]').hasAttribute('data-ordem-th'),false);
 await leva(ths()[2],ths()[0]);
 assert.deepEqual(ids(),[cols[2],cols[0],cols[1],...cols.slice(3)]);assert.deepEqual(e.guardado(),[JSON.stringify(antesDe(menu,cols[2],cols[0])),null]);
 assert.deepEqual(e.menuColunas(),antesDe(menu,cols[2],cols[0]));
 await leva(ths('-tag').at(-1),ths('-tag')[0]);
 assert.deepEqual(ids('-tag'),[tags.at(-1),...tags.slice(0,-1)]);assert.deepEqual(JSON.parse(e.guardado()[1]),antesDe(menuTags,tags.at(-1),tags[0]));
 assert.equal([...d.querySelectorAll('thead tr:nth-child(2) th')].at(-1).textContent,'Total');assert.equal(e.naMao(),0);
});

test('M-468: tag só troca com tag (Total no fim); o Estoque leva as tags e o "Filtrar"; as opções dos filtros ficam em A–Z; "Ordem original" apaga as duas chaves e mais nada',async()=>{
 const e=comOrdem(comFiltros(await setupProdutos())),{d,w}=e,TROCA=['.sp','.cd','.ci','.dv','.pi','.ra'];
 await e.menu('layout');await e.leva(e.alca('.sp'),'.cd');
 assert.deepEqual([e.menuTags(),e.heads().slice(7,14),e.guardado()],[TROCA,[...TROCA,'Total'],[null,JSON.stringify(TROCA)]]);
 assert.equal(e.linha('a001'),'A001 | Preto | Novo | a001 | 195 | 200 | 414 | — | 477 | 488 | 1.774 | 1 | 41 | 1.780 | 6');
 // Solta lá embaixo: só até a última tag.
 await e.leva(e.alca('.cd'),'conferido');assert.deepEqual([e.menuTags(),e.menuColunas()],[['.sp','.ci','.dv','.pi','.ra','.cd'],FABRICA]);await e.leva(e.alca('.cd'),'.ci');
 // Os filtros seguem em A–Z; a tag desmarcada neles sai da tabela e guarda o lugar.
 assert.equal(await e.opcoes('estoque'),TAGS.join(' | '));await e.marcar('estoque','.cd');assert.deepEqual(e.heads().slice(7,13),['.sp','.ci','.dv','.pi','.ra','Total']);await e.limpo('estoque');
 // Estoque para depois da Reserva, pelo nome.
 await e.leva(e.nome('estoque'),'reserva');
 assert.deepEqual(e.menuColunas(),[...FABRICA.filter(k=>k!=='estoque').slice(0,10),'estoque',...FABRICA.slice(11)]);assert.deepEqual(e.heads().slice(4,19),['Código','Centro de custo','Produto categoria','Entrada','Saída','Saldo','Reserva',...TROCA,'Total','Pedidos enviados']);
 const depois=[...d.querySelectorAll('.p2-layout-options>*')],i=depois.indexOf(d.querySelector('[data-mov-coluna-row=estoque]'));
 assert.deepEqual(depois.slice(i+1,i+7).map(l=>l.querySelector('label').textContent),TROCA);assert.equal(depois[i+7],e.box('estoque'));
 await e.menu('tag');assert.deepEqual([...d.querySelectorAll('[data-mov-menu-box=tag] label')].map(l=>l.textContent),TAGS);
 // "Ordem original": caixinhas e filtros ficam; o menu fica aberto, com o foco no botão.
 await e.so('saldo','Positivo');await e.change(d.querySelector('[data-mov-coluna=cor]'),false);await e.change(d.querySelector('[data-mov-coluna-tag=".ra"]'),false);
 const fica=()=>[e.count(),e.cheios(),e.leituras().length,...['colunas','tags_escondidas'].map(k=>w.localStorage.getItem('erp.produtos2.movimentacao.'+k))],antes=fica(),botao=()=>d.querySelector('[data-mov-ordem-original]');
 botao().focus();botao().click();await settle();
 assert.deepEqual([e.guardado(),e.menuColunas(),e.menuTags(),fica()],[[null,null],FABRICA,TAGS,antes]);assert.equal(d.activeElement,botao());
 assert.deepEqual(e.heads(),['Descrição','Produto modelo','Condição','Código','Centro de custo','Produto categoria','.cd','.ci','.dv','.pi','.sp','Total','Entrada','Saída','Saldo','Reserva','Pedidos enviados','Pedidos conferidos','Conferido','Financeiro']);
});

test('M-468: ordem guardada antes — coluna e tag novas entram no lugar de fábrica, as desconhecidas saem, chave estragada é a fábrica; ler não grava',async()=>{
 const abrir=async(colunas,tags)=>{const e=comOrdem(await setupProdutos(({w})=>{w.localStorage.setItem(ORDEM[0],colunas);w.localStorage.setItem(ORDEM[1],tags);}));await e.menu('layout');assert.deepEqual(e.guardado(),[colunas,tags]);return [e.menuColunas(),e.menuTags(),e.heads().slice(1,3)];};
 // Sem "reserva" (logo depois do Saldo) e sem a .dv (logo depois da .ci).
 assert.deepEqual(await abrir(JSON.stringify(['saldo','xx',...FABRICA.filter(k=>!['saldo','reserva'].includes(k)),'saldo']),'[".sp",".zz",".ci",".cd",".pi",".ra"]'),
  [['saldo','reserva',...FABRICA.filter(k=>!['saldo','reserva'].includes(k))],['.sp','.ci','.dv','.cd','.pi','.ra'],['Saldo','Reserva']]);
 assert.deepEqual(await abrir('{','{".sp":1}'),[FABRICA,TAGS,['Produto modelo','Cor']]);
});

test('M-468: o clique simples no nome marca como sempre; Esc só cancela o arrasto; a resposta da lista e a busca que chegam no meio esperam',async()=>{
 const e=comOrdem(await setupProdutos()),{d,w,f}=e,lay=()=>d.querySelector('[data-mov-menu-box=layout]');
 await e.menu('layout');
 e.pega(e.nome('cor'),'cor',3);assert.equal(e.naMao(),0,'3px ainda é clique');await e.solta(e.nome('cor'));assert.ok(!e.heads().includes('Cor'));e.nome('cor').click();await settle();assert.ok(e.heads().includes('Cor'));
 // A lista pedida de novo e a busca digitada ainda não chegaram quando a linha é levantada.
 f.hold=c=>c==='/api/estoque/movimentacao';f.mudar=()=>produtos().slice(0,5).concat(linha('a006',{numero:'a006',tag_envio:'.cd'}));await e.atualizar();await e.menu('layout');
 const q=d.querySelector('[data-mov-q]');q.value='a0';q.dispatchEvent(new w.Event('input',{bubbles:true}));
 const menu=lay(),tabela=d.querySelector('table.mov-grid');e.pega(e.nome('cor'),'conferido');assert.equal(e.naMao(),2);
 f.hold=null;f.pending.splice(0).forEach(p=>p.soltar());await wait(300);await settle();
 assert.deepEqual([lay()===menu,d.querySelector('table.mov-grid')===tabela,e.naMao()],[true,true,2],'o desenho espera');
 e.esc();assert.equal(e.naMao(),0);assert.ok(lay(),'o menu não fecha');await e.solta(e.nome('cor'));await wait(5);await settle();
 assert.deepEqual([e.menuColunas(),e.guardado(),e.heads().includes('Cor')],[FABRICA,[null,null],true]);
 assert.deepEqual([e.skus(),lay()!==menu],[['a001','a006'],true],'o que chegou no meio aparece depois');
 e.esc();assert.equal(lay(),null,'sem arrasto, o Esc fecha o menu');
});

test('M-468: quem só tem a aba Movimentação (M-258) também muda a ordem, e nada mais é pedido ao servidor',async()=>{
 const e=comOrdem(await setupPortao({...EU,stock_tags:['pi','ra']},{prepara:f=>{f.tags=['.pi','.ra'];f.mudar=()=>produtos().filter(r=>/\.(pi|ra)$/.test(r.sku));}})),{d}=e,pedidos=e.caminhos().length;
 d.querySelector('[data-mov-menu=layout]').click();await settle();
 await e.leva(e.alca('saldo'),'produto_modelo');await e.leva(e.alca('.ra'),'.pi');
 assert.deepEqual(e.heads().slice(0,11),['Descrição','Saldo','Produto modelo','Cor','Condição','Código','Centro de custo','Produto categoria','.ra','.pi','Total']);assert.equal(e.guardado()[1],'[".ra",".pi"]');
 d.querySelector('[data-mov-ordem-original]').click();await settle();assert.deepEqual([e.menuColunas(),e.menuTags(),e.guardado()],[FABRICA,['.pi','.ra'],[null,null]]);
 assert.equal(e.caminhos().length,pedidos);assert.equal(JSON.stringify(e.n.barrados()),'[]');
});

// ─── M-258: atrás do portão, o /me decide; quem não é administrador vê só a Movimentação das suas tags ───
const EU={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true}},stock_tags:['pi'],erp:false,erp_movimentacao:true};
// M-795 (11/12/2026): o Estoque abre no Gerente (a 1ª aba) para quem o vê. Eduardo 12/12/2026 ("Em estoque é pro pessoal
// ver só movimentação"): no nível restrito, só quem tem a caixinha "Estoque — aba Gerente" do grupo; EU (o pessoal do
// estoque de hoje) não a tem, então a fileira é só a Movimentação (com a Produtos, quem a tem) e a tela abre nela (o
// Gerente com a caixinha está em gerente-m718.cjs e conferencia.cjs). Os testes de cada aba começam nela: depois de abrir, o clique na aba de que o teste trata (`aba`; por
// padrão, a que abria até 11/12: Produtos de consulta, senão Movimentação, senão Anúncios). `aba:null` = a tela como
// abriu (os testes da entrada).
const abaAntiga=me=>me?.erp_produtos?'consulta':me?.erp_movimentacao||!me?.erp_anuncios?'movimentacao':'listings';
async function setupPortao(me,{hash='products',status,prepara,antes,aba}={}){
 const pagina=html.replace('<body>','<body data-erp-portao="1" class="embedded">');
 const dom=new JSDOM(pagina,{url:`http://127.0.0.1:8765/erp?embed=1#${hash}`,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake();f.me=me;if(status!==undefined)f.meStatus=status;prepara?.(f);
 w.Date=class extends w.Date{constructor(...a){if(a.length)super(...a);else super(Date.parse(f.agora));}static now(){return Date.parse(f.agora);}};
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 antes?.({w,f}); // antes de a tela abrir (o que já estava guardado neste navegador)
 w.eval(code+`
;window.__nivel={nivel:()=>erpNivel,barrados:()=>erpBarrados.slice(),colunas:t=>{const r=erpColunasDoGrupo(t);return {ocultas:[...r.ocultas],semLayout:r.semLayout};}};`);
 await settle(12);
 const e={dom,w,d,f,n:w.__nivel};
 e.caminhos=()=>f.calls.map(c=>c.path);
 e.abas=()=>[...d.querySelectorAll('#products-view-tabs [role=tab]')].map(b=>b.textContent);
 e.heads=()=>cabecas(d);
 e.row=sku=>d.querySelector(`table.mov-grid tr[data-mov-row="${sku}"]`);
 e.cell=(sku,head)=>e.row(sku).children[e.heads().indexOf(head)];
 e.count=()=>d.querySelector('[data-mov-count]').textContent;
 const qual=aba===undefined?abaAntiga(me):aba,botao=qual&&d.querySelector(`[data-so-aba="${qual}"]`);
 if(botao&&botao.getAttribute('aria-selected')!=='true'){botao.click();await settle(12);}
 return e;
}
// 11/12/2026 (dono: "a aba Conferência é só do administrador"): quem entra por tag não tem a Conferência (esteve ao
// lado da Movimentação de 07/12, M-634, a 11/12); a rota dela não está entre as permitidas (conferencia.cjs).
const PERMITIDAS=['/api/auth/me','/api/estoque/movimentacao','/api/estoque/movimentacao/entradas','/api/estoque/movimentacao/saidas','/api/estoque/check'];

test('M-258 itens 5 e 6: só a aba Movimentação, já aberta; só o /me e as rotas da aba; "Tags: .pi" travado; o pedido não abre',async()=>{
 const e=await setupPortao(EU),{d,f,w}=e;
 assert.equal(e.n.nivel(),'movimentacao');
 assert.deepEqual(e.abas(),['Movimentação']);
 assert.equal(d.getElementById('title').textContent,'Estoque');
 assert.ok(d.body.classList.contains('so-movimentacao')&&d.body.classList.contains('embedded'));
 assert.equal(e.count(),'125 produtos · 0 conferidos');
 assert.equal(e.caminhos()[0],'/api/auth/me','o /me antes de tudo');
 assert.ok(e.caminhos().every(c=>PERMITIDAS.includes(c)),JSON.stringify(e.caminhos()));
 assert.ok(!/Bling/.test(d.querySelector('header').textContent+d.getElementById('content').textContent),'nenhum texto cita o Bling');
 // Tags: uma tag só = rótulo cinza, sem seta, travado (sem menu).
 const tag=d.querySelector('[data-mov-tag-fixa]');
 assert.equal(tag.textContent,'Tags: .pi');assert.ok(tag.disabled);assert.equal(tag.querySelector('svg'),null,'sem seta');
 assert.equal(d.querySelector('[data-mov-menu=tag]'),null);
 // Saída do a001.pi: o número aparece, mas não abre a venda.
 e.cell('a001.pi','Saída').querySelector('button').click();await settle();
 const pedido=d.querySelector('[data-mov-quadro] .mov-pedido-texto');
 assert.equal(pedido.textContent,'V311900');assert.equal(pedido.tagName,'SPAN');
 assert.equal(d.querySelector('[data-mov-quadro] [data-open-order]'),null);
 // Menu, Voltar, Atualizar do ERP e atalhos de outras telas: nada abre, nada é pedido.
 const antes=f.calls.length;
 for(const sel of ['nav [data-page=orders]','[data-top-menu=vendas]','#refresh','#back','.sidebar [data-page=stock]'])d.querySelector(sel)?.click();
 w.postMessage({tipo:'erp-abrir-pedido',numero:'311900'},'http://127.0.0.1:8765');
 await settle(12);await wait(30);
 assert.deepEqual(e.abas(),['Movimentação']);assert.equal(f.calls.length,antes);
 assert.ok(!e.caminhos().some(c=>c.startsWith('/api/erp-local/')||c.startsWith('/api/flex/')||c.startsWith('/api/produto-')));
 // Nem tentou: nenhum pedido fora da aba ficou barrado no caminho (nivel.js).
 assert.equal(JSON.stringify(e.n.barrados()),'[]');
 // Conferido (com "editar"): grava pela rota do Controle de Estoque.
 const caixa=d.querySelector('[data-mov-conferir="a001.pi"]');assert.ok(!caixa.disabled);
 caixa.checked=true;caixa.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();
 assert.deepEqual(f.calls.filter(c=>c.path==='/api/estoque/check').map(c=>[c.method,c.params.reference_id,c.params.section]),[['POST','a001.pi','estoque']]);
});

test('M-258 item 5: endereço de outra tela (F5 em #orders/store/…) abre a Movimentação; duas tags = o menu das linhas',async()=>{
 const e=await setupPortao({...EU,stock_tags:['pi','CI','zz']},{hash:'orders/store/311900'}),{d}=e;
 await wait(30);await settle();
 assert.deepEqual(e.abas(),['Movimentação']);
 assert.ok(e.caminhos().every(c=>PERMITIDAS.includes(c)),JSON.stringify(e.caminhos()));
 assert.equal(d.querySelector('[data-mov-tag-fixa]'),null);
 assert.equal(d.querySelector('[data-mov-menu=tag]').textContent.trim(),'Tags');
 assert.match(d.defaultView.location.hash,/^#products$/);
});

// M-949: o /me manda a tag de ENVIO da pessoa; a tela usa as tags do código que ela abre (o espelho de
// app/services/sku_tags.py, conferido em tests/test_tags_de_envio_m949.py).
test('M-949: .cd abre cd, mala e eletro; .dv abre dv e us; as outras, só elas (rótulo travado, com ponto)',async()=>{
 const {w}=await setupPortao(EU),tags=stock_tags=>JSON.stringify(w.eval(`erpPessoaDe(${JSON.stringify({stock_tags})}).tags`));
 assert.equal(tags(['cd']),'["cd","mala","eletro"]');assert.equal(tags(['dv']),'["dv","us"]');
 assert.equal(tags(['pi',' RA ','pi',null]),'["pi","ra"]');assert.equal(tags(['xx']),'["xx"]','a tag nova do cadastro vale');
 assert.equal(tags(null),'[]');
 for(const t of ['cd','dv']){
  const e=await setupPortao({...EU,stock_tags:[t]});
  assert.equal(e.d.querySelector('[data-mov-tag-fixa]'),null,t);assert.equal(e.d.querySelector('[data-mov-menu=tag]').textContent.trim(),'Tags');
 }
 const e=await setupPortao({...EU,stock_tags:['sp']});
 assert.equal(e.d.querySelector('[data-mov-tag-fixa]').textContent,'Tags: .sp');
});

test('M-258 item 8: sem "editar", o Conferido mostra a marca e fica travado (nada é gravado)',async()=>{
 const e=await setupPortao({...EU,permissions:{controle_estoque:{view:true,edit:false}}}),{d,f,w}=e;
 const caixa=d.querySelector('[data-mov-conferir="a001.pi"]');
 assert.ok(caixa.disabled);assert.equal(caixa.getAttribute('title'),'Sem permissão para conferir');
 caixa.disabled=false;caixa.checked=true;caixa.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();
 assert.equal(f.calls.filter(c=>c.path==='/api/estoque/check').length,0);
 assert.ok(!d.querySelector('[data-mov-conferir="a001.pi"]').checked);
});

// M-383 a M-385: quem só vê uma tag recebe só os códigos dela (o servidor corta) e só a coluna dela: a linha, o Total e
// as somas são do código da pessoa. Sem "editar", a dica dela vem antes das outras duas.
test('M-383/384/385: usuário de uma tag — só a coluna, o Total e o Conferido do código dele; sem "editar", a dica de hoje vem primeiro',async()=>{
 const prepara=f=>{f.tags=['.pi'];f.mudar=()=>comPedidos().filter(r=>r.sku.endsWith('.pi'));};
 const e=await setupPortao(EU,{prepara}),{d,w,f}=e;
 assert.deepEqual(e.heads(),['Descrição','Produto modelo','Cor','Condição','Código','Centro de custo','Produto categoria','.pi','Total','Entrada','Saída','Saldo','Reserva','Pedidos enviados','Pedidos conferidos','Conferido','Financeiro']);
 const valores=()=>[...e.row('a001').children].slice(4,13).filter((td,i)=>i<1||i>2).map(td=>td.textContent).join(' | ');
 assert.equal(valores(),'a001 | 477 | 477 | — | 8 | 482 | 5');assert.equal(e.count(),'1 produto · 1 conferido · 8 pedidos enviados · 8 pedidos conferidos');
 assert.ok(!/\.(cd|ci|ra|sp)\b/.test(d.getElementById('content').innerHTML),'nada das outras tags');
 e.cell('a001','.pi').querySelector('button').click();await settle();assert.equal(valores(),'a001.pi | 477 | 477 | — | 8 | 482 | 5');
 e.cell('a001','Total').querySelector('button').click();await settle();assert.equal(valores(),'a001 | 477 | 477 | — | 8 | 482 | 5');
 e.cell('a001','Saída').querySelector('button').click();await settle();assert.equal(f.calls.at(-1).params.sku,'a001.pi');
 const caixa=()=>e.cell('a001','Conferido').querySelector('input');caixa().click();await settle();
 assert.deepEqual(f.calls.filter(c=>c.method==='POST').map(c=>[c.params.reference_id,c.params.conferido]),[['a001.pi','false']]);
 // M-386: a releitura depois do Conferido também vale para quem só tem esta aba.
 const lidas=()=>f.calls.filter(c=>c.path==='/api/estoque/movimentacao').length,antes=lidas();f.mudar=()=>comPedidos({'a001.pi':[numeros(400,8),[]]}).filter(r=>r.sku.endsWith('.pi'));
 await wait(1100);await settle();assert.equal(lidas(),antes+1);assert.deepEqual(['Pedidos enviados','Pedidos conferidos'].map(h=>e.cell('a001',h).textContent),['8','—']);
 assert.ok(e.caminhos().every(c=>PERMITIDAS.includes(c)),JSON.stringify(e.caminhos()));
 // Duas tags, sem "editar" e com vários dias: "Sem permissão para conferir", travada, com o traço.
 const s=await setupPortao({...EU,stock_tags:['pi','ra'],permissions:{controle_estoque:{view:true,edit:false}}},{prepara:f=>{f.tags=['.pi','.ra'];f.mudar=()=>produtos().filter(r=>/\.(pi|ra)$/.test(r.sku));}});
 const ver=()=>{const i=s.cell('a001','Conferido').querySelector('input');return [i.disabled,i.title,i.indeterminate];};
 assert.deepEqual(ver(),[true,'Sem permissão para conferir',true]);
 s.d.querySelector('[data-mov-menu=data]').click();await settle();const sete=s.d.querySelector('[data-mov-atalho="7"]');sete.checked=true;sete.dispatchEvent(new s.w.Event('change',{bubbles:true}));await settle();
 assert.deepEqual(ver(),[true,'Sem permissão para conferir',true]);
 assert.equal(s.cell('a001','Total').textContent,'965');
 // M-388: com uma tag, o botão Tags travado e o Estoque sem o "Filtrar" (a tag e o saldo dela ficam); com duas, com ele.
 for(const [x,tags] of [[e,['.pi']],[s,['.pi','.ra']]]){
  x.d.querySelector('[data-mov-menu=layout]').click();await settle();
  assert.deepEqual([...x.d.querySelectorAll('[data-mov-coluna-tag]')].map(i=>i.dataset.movColunaTag),tags);assert.equal(!!x.d.querySelector('[data-mov-filtrar=estoque]'),tags.length>1);assert.ok(x.d.querySelector('[data-mov-filtrar=saldo]'));
 }
 assert.ok(d.querySelector('[data-mov-tag-fixa]'));assert.equal(s.d.querySelector('[data-mov-menu=tag]').textContent,'Tags');
});

test('M-258 item 9: perdeu o acesso (403/401) — a lista e o quadro somem, com o aviso e sem "Tentar de novo"',async()=>{
 const e=await setupPortao(EU),{d,f}=e;
 e.cell('a001.pi','Entrada').querySelector('button').click();await settle();
 assert.ok(d.querySelector('[data-mov-quadro]'));
 f.listaStatus=403;d.querySelector('[data-mov-atualizar]').click();await settle();
 const aviso=d.querySelector('[data-mov-sem-acesso]');
 assert.equal(aviso.textContent,'Você não tem acesso à Movimentação.');assert.equal(aviso.getAttribute('role'),'alert');
 assert.equal(d.querySelector('table.mov-grid'),null);assert.equal(d.querySelector('[data-mov-quadro]'),null);
 assert.equal(d.querySelector('[data-mov-retry]'),null);
 // O quadro também: 401 numa leitura dele.
 const q=await setupPortao(EU);q.f.quadroStatus=401;q.cell('a001.pi','Entrada').querySelector('button').click();await settle();
 assert.equal(q.d.querySelector('[data-mov-sem-acesso]').textContent,'Você não tem acesso à Movimentação.');
 assert.equal(q.d.querySelector('table.mov-grid'),null);
});

test('M-258 item 6: sem resposta do /me nada abre ("Tentar de novo"); sem nível, o aviso; administrador liberado, o ERP de sempre',async()=>{
 const e=await setupPortao(null,{status:0}),{d,f}=e;
 const erro=d.querySelector('[data-erp-nivel-erro]');
 assert.equal(erro.textContent,'Não foi possível abrir a tela. Tentar de novo');
 assert.deepEqual(e.caminhos(),['/api/auth/me'],'nem o state, nem a lista');
 assert.equal(d.querySelector('[data-mov-tela]'),null);assert.equal(e.n.nivel(),null);
 f.meStatus=200;f.me=EU;d.querySelector('[data-erp-nivel-retry]').click();await settle(12);
 assert.equal(e.n.nivel(),'movimentacao');assert.deepEqual(e.abas(),['Movimentação']);assert.equal(d.querySelector('[data-erp-nivel-erro]'),null);
 // 500 no /me: o mesmo "Tentar de novo".
 const r5=await setupPortao(null,{status:500});
 assert.ok(r5.d.querySelector('[data-erp-nivel-retry]'));assert.deepEqual(r5.caminhos(),['/api/auth/me']);
 // Logado, mas sem nenhum dos dois níveis (ou deslogado: null): só o aviso, nada mais é pedido.
 for(const me of [{...EU,erp_movimentacao:false},null]){
  const s=await setupPortao(me);
  assert.equal(s.d.querySelector('[data-erp-nivel-erro]').textContent,'Você não tem acesso à Movimentação.');
  assert.equal(s.d.querySelector('[data-erp-nivel-retry]'),null);
  assert.deepEqual(s.caminhos(),['/api/auth/me']);assert.equal(s.n.nivel(),'nenhum');
 }
 // Administrador liberado (erp: true): o ERP inteiro, as quatro abas, com o state.
 const adm=await setupPortao({...EU,role:'admin',erp:true,erp_movimentacao:false});
 assert.equal(adm.n.nivel(),'completo');
 // O /me primeiro; depois o de sempre (a marca da rota leve do saldo, M-300, e o state).
 assert.equal(adm.caminhos()[0],'/api/auth/me');assert.ok(adm.caminhos().includes('/api/erp-local/state'));
 // M-718 (10/12/2026): e o Gerente depois da Conferência (o administrador sempre vê; dentro do DaVinci, atrás do portão).
 assert.deepEqual([...adm.d.querySelectorAll('#products-view-tabs [data-products-view]')].map(b=>b.textContent),['Gerente','Anúncios','Conferência','Movimentação','Produto x Anúncio','Produtos']);
 assert.match(adm.d.getElementById('title').textContent,/^Estoque/); // M-382: o mesmo título para todos
 assert.equal(adm.n.barrados().length,0);
});

// M-382 (03/12/2026): as medidas da Tabela de Preços só com o DaVinci em volta (o navigation.js põe aqui o data-tema
// dele; à mão, neste teste). A tela de quem só tem a Movimentação é .embedded também no /erp aberto sozinho.
test('M-382 item 8: só a Movimentação, com o /erp aberto sozinho, fica com os recuos de antes; dentro do DaVinci, as medidas novas',async()=>{
 const {d,w}=await setupPortao(EU),css=seletor=>w.getComputedStyle(d.querySelector(seletor));
 const st=d.createElement('style');st.textContent=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');d.head.append(st);
 const medidas=()=>[css('#title').lineHeight,css('#content').paddingLeft,css('#content').paddingRight,css('#products-view-tabs').marginBottom,css('.catalog-bar').marginBottom];
 d.body.classList.remove('embedded');w.eval('movSoAbrir()');await settle(); // sem a marca do ?embed=1, quem a põe é a própria aba
 // Eduardo 12/12: sem a caixinha do Gerente, a tela abre na Movimentação (a única aba); as medidas são as dela.
 assert.equal(d.querySelector('[role=tab][aria-selected=true]').textContent,'Movimentação');d.querySelector('[data-so-aba=movimentacao]').click();await settle();
 assert.ok(d.body.classList.contains('embedded'));assert.equal(d.documentElement.hasAttribute('data-tema'),false);
 assert.deepEqual(medidas(),['1.2','10px','14px','10px','10px']);
 d.documentElement.setAttribute('data-tema','azul');
 assert.deepEqual(medidas(),['27.5px','0px','0px','16px','13px']);
});

test('M-258 + M-304 item 8: quem só tem a Movimentação não abre o cadastro (#products/CÓDIGO, erp-abrir-produto, link)',async()=>{
 const e=await setupPortao(EU,{hash:'products/a001.pi'}),{d,w,f}=e;
 await wait(30);await settle(12);
 assert.deepEqual(e.abas(),['Movimentação']);assert.equal(d.getElementById('product-edit-form'),null);
 w.postMessage({tipo:'erp-abrir-produto',sku:'a001.pi'},'http://127.0.0.1:8765');await settle(12);await wait(30);
 // Um link "Abrir produto" que aparecesse na tela também não abre (nivel.js barra o clique).
 d.getElementById('content').insertAdjacentHTML('beforeend','<a href="#" data-open-product="a001.pi" id="m258-link">Abrir produto</a>');
 d.getElementById('m258-link').click();await settle(12);await wait(30);
 assert.deepEqual(e.abas(),['Movimentação']);assert.equal(d.getElementById('product-edit-form'),null);
 assert.ok(e.caminhos().every(c=>PERMITIDAS.includes(c)),JSON.stringify(e.caminhos()));
 assert.equal(JSON.stringify(e.n.barrados()),'[]','nem tentou ler o produto');
 assert.match(w.location.hash,/^#products$/);
});

const marcarPortao=async(e,sku,valor=true)=>{const c=e.d.querySelector(`[data-mov-conferir="${sku}"]`);c.checked=valor;c.dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle();};
// 12/12/2026 (Eduardo: "o pessoal dos armazéns não está conseguindo conferir"): o 403 tag_not_allowed é de UM código e não
// tira mais a lista (o teste dele vem logo depois deste).
test('M-258 item 9: o ✓ também mostra que o acesso acabou (401; 403 de suspenso, sem tag); sem "editar" (forbidden) só avisa',async()=>{
 const marcar=marcarPortao;
 for(const [status,codigo] of [[401,null],[403,'not_active'],[403,'no_stock_tag']]){
  const e=await setupPortao(EU);e.f.checkStatus=status;e.f.checkCodigo=codigo;
  e.cell('a001.pi','Entrada').querySelector('button').click();await settle();
  await marcar(e,'a001.pi');
  assert.equal(e.d.querySelector('[data-mov-sem-acesso]')?.textContent,'Você não tem acesso à Movimentação.',`${status} ${codigo}`);
  assert.equal(e.d.querySelector('table.mov-grid'),null);assert.equal(e.d.querySelector('[data-mov-quadro]'),null);
 }
 const e=await setupPortao(EU);e.f.checkStatus=403;e.f.checkCodigo='forbidden';
 await marcar(e,'a001.pi');
 assert.equal(e.d.querySelector('[data-mov-sem-acesso]'),null);assert.ok(e.d.querySelector('table.mov-grid'));
 assert.equal(e.d.getElementById('notice').textContent,'Sem permissão para conferir.');
 assert.ok(!e.d.querySelector('[data-mov-conferir="a001.pi"]').checked,'volta como estava');
});

test('12/12: um código recusado no Conferido (403 tag_not_allowed) não some com a lista — a caixinha volta, a linha avisa e as outras seguem',async()=>{
 const e=await setupPortao(EU),{d,f}=e,caixa=sku=>d.querySelector(`[data-mov-conferir="${sku}"]`),aviso=sku=>d.querySelector(`[data-mov-aviso="${sku}"]`);
 e.skus=()=>[...d.querySelectorAll('table.mov-grid tbody tr[data-mov-row]')].map(tr=>tr.dataset.movRow);
 e.notice=()=>d.getElementById('notice').textContent;
 const linhasAntes=e.skus();assert.equal(linhasAntes.length,100,'a 1ª página inteira');assert.equal(e.count(),'125 produtos · 0 conferidos');
 e.cell('a001.pi','Entrada').querySelector('button').click();await settle();
 assert.ok(d.querySelector('[data-mov-quadro]'),'o quadro aberto');
 // Só o a001.pi é recusado (como o a1002.pi do paris em 12/12); os outros gravam.
 f.checkPor=p=>p.reference_id==='a001.pi'?[403,'tag_not_allowed']:null;
 await marcarPortao(e,'a001.pi');
 assert.equal(d.querySelector('[data-mov-sem-acesso]'),null,'nada de "Você não tem acesso à Movimentação."');
 assert.ok(d.querySelector('table.mov-grid'),'a lista fica');assert.deepEqual(e.skus(),linhasAntes,'com todas as linhas');
 assert.ok(d.querySelector('[data-mov-quadro]'),'e o quadro aberto também');
 assert.equal(caixa('a001.pi').checked,false,'a caixinha volta como estava');assert.equal(caixa('a001.pi').disabled,false,'e pode ser clicada de novo');
 assert.equal(aviso('a001.pi').textContent,'Não gravou');
 assert.equal(aviso('a001.pi').title,'Este código não é das suas tags: não foi conferido.');
 assert.ok(e.cell('a001.pi','Conferido').contains(aviso('a001.pi')),'o aviso fica na célula do Conferido da linha');
 assert.equal(e.notice(),'Este código não é das suas tags: não foi conferido.');
 assert.equal(e.count(),'125 produtos · 0 conferidos');
 // O próximo código grava normalmente; o aviso do recusado fica.
 await marcarPortao(e,'c900');
 assert.equal(caixa('c900').checked,true);assert.equal(aviso('c900'),null);assert.equal(e.count(),'125 produtos · 1 conferido');
 assert.ok(aviso('a001.pi'),'o aviso do recusado continua');
 // Erro de outro tipo (500) também só avisa na linha.
 f.checkPor=p=>p.reference_id==='c900'?[500,null]:null;
 await marcarPortao(e,'c900',false);
 assert.equal(caixa('c900').checked,true,'volta a marcado');assert.equal(aviso('c900').title,'erro');
 assert.ok(d.querySelector('table.mov-grid'));assert.equal(d.querySelector('[data-mov-sem-acesso]'),null);
 // Aceito no clique seguinte: o aviso sai.
 f.checkPor=null;await marcarPortao(e,'a001.pi');
 assert.equal(caixa('a001.pi').checked,true);assert.equal(aviso('a001.pi'),null);assert.equal(e.count(),'125 produtos · 2 conferidos');
 // O Atualizar relê a lista e limpa os avisos.
 d.querySelector('[data-mov-atualizar]').click();await settle();
 assert.equal(d.querySelector('[data-mov-aviso]'),null);
 // A sessão que caiu (401) e o sem tag continuam tirando a lista (o teste de cima).
 f.checkPor=()=>[401,null];await marcarPortao(e,'b001.8');
 assert.equal(d.querySelector('[data-mov-sem-acesso]')?.textContent,'Você não tem acesso à Movimentação.');
});

test('M-258: o link do endereço (#products/CÓDIGO) só parte depois do nível — o "Tentar de novo" tardio ainda abre o produto',async()=>{
 const e=await setupPortao(null,{status:0,hash:'products/dg088.ci'}),{d,f,w}=e;
 assert.ok(d.querySelector('[data-erp-nivel-retry]'));
 // Sem o nível, o openProductBySku nem começou (antes, os 10 s dele corriam desde a abertura da página).
 w.eval(`window.__abriu=[];const __abrir=openProductBySku;openProductBySku=function(sku){window.__abriu.push(sku);return __abrir(sku);};`);
 await wait(20);await settle(12);
 assert.equal(w.__abriu.length,0);
 f.meStatus=200;f.me={...EU,role:'admin',erp:true,erp_movimentacao:false};
 d.querySelector('[data-erp-nivel-retry]').click();await settle(20);await wait(40);await settle(20);
 assert.equal(e.n.nivel(),'completo');
 assert.deepEqual([...w.__abriu],['dg088.ci']);
 assert.ok(d.getElementById('product-edit-form'),'o cadastro do produto do endereço abriu');
 // Na Movimentação, o mesmo endereço nunca chama o openProductBySku.
 const m=await setupPortao(null,{status:0,hash:'products/dg088.ci'});
 m.w.eval(`window.__abriu=[];const __abrir=openProductBySku;openProductBySku=function(sku){window.__abriu.push(sku);return __abrir(sku);};`);
 m.f.meStatus=200;m.f.me=EU;m.d.querySelector('[data-erp-nivel-retry]').click();await settle(20);await wait(40);
 assert.equal(m.n.nivel(),'movimentacao');assert.equal(m.w.__abriu.length,0);assert.deepEqual(m.abas(),['Movimentação']);
});

// ─── 05/12/2026: a aba Produtos só para consultar (permissão estoque_produtos) ───
const CONSULTA=[
 {sku:'a001.ci',kit:false,numero:'a001',tag_envio:'.ci',nome:'Fone A001 - Preto',descricao:'Fone A001',produto_modelo:'A001',cor:'Preto',condicao:'Novo',categoria:'Fones',disponivel:422,fotos:3,videos:1,linha:'11111111-1111-4111-8111-111111111111'},
 {sku:'a001.pi',kit:false,numero:'a001',tag_envio:'.pi',nome:'Fone A001 - Preto',descricao:'Fone A001',produto_modelo:'A001',cor:'Preto',condicao:null,categoria:'Fones',disponivel:5,fotos:0,videos:0,linha:null},
 {sku:'a001.ci+b002.ci',kit:true,numero:'a001+b002',tag_envio:'.ci',nome:'Kit <b>Fone</b>',descricao:null,produto_modelo:null,cor:null,condicao:null,categoria:null,disponivel:null,fotos:0,videos:0,linha:null},
 {sku:'b009.pi',kit:false,numero:'b009',tag_envio:'.pi',nome:'Mala B009',descricao:'Mala B009',produto_modelo:null,cor:null,condicao:null,categoria:'Mala',disponivel:0,fotos:0,videos:0,linha:null},
];
const comConsulta=(me,o={})=>setupPortao({...EU,erp_produtos:true,...me},{prepara:f=>{f.consulta=CONSULTA;f.consultaTags=['.ci','.pi'];o.prepara?.(f);},...o});
test('estoque_produtos: as abas Produtos (aberta) e Movimentação; uma linha por produto, o kit na dele, sem custo e sem nada para mudar',async()=>{
 const e=await comConsulta({}),{d,w,f}=e,linhas=()=>[...d.querySelectorAll('[data-cons-row]')].map(tr=>[...tr.children].map(td=>td.textContent).join(' | '));
 assert.deepEqual(e.abas(),['Movimentação','Produtos']);assert.equal(d.querySelector('[role=tab][aria-selected=true]').textContent,'Produtos');
 assert.deepEqual(e.heads(),['Descrição','Produto modelo','Cor','Condição','Código','.ci','.pi','Total','Fotos']);
 assert.deepEqual(linhas(),['Fone A001 | A001 | Preto | Novo | a001 | 422 | 5 | 427 | 3 fotos','Kit <b>Fone</b> | — | — | — | a001+b002 | — | — | — | —','Mala B009 | — | — | — | b009 | — | 0 | 0 | —']);
 assert.equal(d.querySelector('[data-cons-count]').textContent,'3 produtos');
 // Eduardo 12/12: sem a caixinha do Gerente, a tela abre na 1ª aba de A a Z (a Movimentação), que pede a dela; o
 // teste depois clica na Produtos. Nada do ERP.
 assert.deepEqual(e.caminhos(),['/api/auth/me','/api/estoque/movimentacao','/api/estoque/consulta'],'nada do ERP');
 assert.equal(d.querySelector('[data-cons-corpo] input'),null,'sem seleção');assert.ok(!/custo/i.test(d.getElementById('content').textContent));
 // A busca não redesenha o campo; os filtros olham a linha (Estoque) e cada código (Tags e Categoria).
 const q=d.querySelector('[data-cons-q]');q.value='preto FONE';q.dispatchEvent(new w.Event('input',{bubbles:true}));
 assert.equal(linhas().length,1);assert.equal(d.querySelector('[data-cons-q]'),q);q.value='';q.dispatchEvent(new w.Event('input',{bubbles:true}));
 const marca=(k,v)=>{const i=d.querySelector(`[data-cons-opcao="${k}"][value="${v}"]`);i.checked=!i.checked;i.dispatchEvent(new w.Event('change',{bubbles:true}));};
 d.querySelector('[data-cons-menu=tag]').click();marca('tag','.ci');
 assert.deepEqual([e.heads().slice(5),linhas().length,d.querySelector('[data-cons-menu=tag]').textContent],[['.pi','Total','Fotos'],2,'Tags (1)']);
 d.querySelector('[data-cons-todas=tag]').click();d.querySelector('[data-cons-menu=estoque]').click();marca('estoque','Z');assert.equal(linhas().length,1);
 d.querySelector('[data-cons-nenhuma=estoque]').click();assert.equal(d.querySelector('[data-cons-corpo] .empty').textContent,'Nenhum produto corresponde à pesquisa.');
 d.querySelector('[data-cons-todas=estoque]').click();assert.equal(linhas().length,3);
 // Com a caixinha aberta, o clique fora fecha e ainda vale; a busca segue a mesma, com o foco, também quando a lista chega.
 assert.ok(d.querySelector('[data-mov-menu-box=estoque]'));q.focus();q.click();
 assert.equal(d.querySelector('[data-mov-menu-box]'),null);assert.equal(d.activeElement,q);
 d.querySelector('[data-cons-menu=tag]').click();d.querySelector('[data-cons-atualizar]').click();q.focus();assert.equal(d.querySelector('[data-mov-menu-box]'),null);
 await settle();assert.equal(linhas().length,3);assert.equal(d.querySelector('[data-cons-q]'),q);assert.equal(d.activeElement,q);
 d.querySelector('[data-cons-menu=tag]').click();d.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
 assert.equal(d.querySelector('[data-mov-menu-box]'),null);assert.equal(d.activeElement,d.querySelector('[data-cons-menu=tag]'));
 // A Movimentação ao lado, e a volta (que lê de novo).
 d.querySelector('[data-so-aba=movimentacao]').click();await settle();assert.ok(d.querySelector('[data-mov-tela]'));assert.equal(d.body.dataset.productsTab,'movimentacao');
 d.querySelector('[data-so-aba=consulta]').click();await settle();assert.ok(d.querySelector('[data-cons-tela]'));assert.equal(f.calls.filter(c=>c.path==='/api/estoque/consulta').length,3);
 assert.equal(JSON.stringify(e.n.barrados()),'[]');
});
test('estoque_produtos: só essa permissão = só a aba Produtos; as fotos abrem na moldura; erro e falta de acesso avisam',async()=>{
 const e=await comConsulta({erp_movimentacao:false}),{d,w,f}=e;
 assert.deepEqual(e.abas(),['Produtos']);assert.ok(e.caminhos().every(c=>['/api/auth/me','/api/estoque/consulta'].includes(c)));
 const pedidos=[];Object.defineProperty(w,'parent',{configurable:true,value:{postMessage:(m,o)=>pedidos.push([plain(m),o])}});
 d.querySelector('[data-cons-fotos]').click();
 assert.deepEqual(pedidos,[[{tipo:'erp-abrir-midias',pricing_id:CONSULTA[0].linha,aba:'fotos'},'http://127.0.0.1:8765']]);
 f.consultaStatus=503;d.querySelector('[data-cons-atualizar]').click();await settle();
 assert.equal(d.querySelector('[data-cons-erro]').textContent,'Não foi possível ler os produtos. Tentar de novo');
 f.consultaStatus=0;d.querySelector('[data-cons-erro] [data-cons-atualizar]').click();await settle();assert.equal(d.querySelectorAll('[data-cons-row]').length,3);
 f.consultaStatus=403;d.querySelector('[data-cons-atualizar]').click();await settle();
 assert.equal(d.querySelector('[data-cons-erro]').textContent,'Você não tem acesso aos produtos do Estoque.');assert.equal(d.querySelector('table.cons-grid'),null);
});

// ─── M-627 (07/12/2026): sem o botão Categoria; Centro de custo e Produto categoria são colunas do Layout ───────────
// O Centro de custo de cada código (M-626): a001 Celular (categoria Acessórios), a006 Mala, a020 e a040 Eletro, os f*
// Celular; o a007 (só aqui) Insumos | Insumos; a030.us e zABS-01 sem centro. O a040.sp é Acessórios (o a040, Celular).
const CENTROS={a001:'Celular',a006:'Mala',a007:'Insumos',a020:'Eletro',a040:'Eletro'};
const comCentros=()=>[...produtos(),linha('a007',{nome:'Fita',numero:'a007',tag:null,tag_envio:'.cd',categoria:'Insumos',saldo:4})]
 .map(r=>({...r,centro_custo:CENTROS[r.numero]??(r.numero.startsWith('f')?'Celular':null),categoria:r.sku==='a040.sp'?'Acessórios':r.categoria}));

test('M-627: sem o botão Categoria; Centro de custo e Produto categoria logo depois do Código — tabela, Layout com o Filtrar, filtro por código e Excel',async()=>{
 const e=comFiltros(await setupProdutos(({f})=>{f.mudar=comCentros;})),{d}=e;
 const bar=d.getElementById('movimentacao-bar');
 assert.deepEqual([...bar.querySelectorAll(':scope > .catalog-bar-filter > button, :scope > button')].map(b=>b.textContent.trim()),['Estoque','Tags','Situação','Data','Layout','Excel','Atualizar']);
 assert.equal(d.querySelector('[data-mov-menu=categoria]'),null);
 // Na tabela, depois do Código; vazio é "—"; no centro (p2-num), 110px cada.
 assert.deepEqual(e.heads().slice(4,8),['Código','Centro de custo','Produto categoria','.cd']);
 const dois=n=>['Centro de custo','Produto categoria'].map(h=>e.text(n,h)).join(' | ');
 assert.deepEqual(['a001','a006','a007','a030.us','a040'].map(dois),['Celular | Acessórios','Mala | Mala','Insumos | Insumos','— | Celular','Eletro | Acessórios, Celular']);
 for(const h of ['Centro de custo','Produto categoria'])assert.ok(e.cell('a001',h).classList.contains('p2-num'),h);
 assert.deepEqual([...d.querySelectorAll('table.mov-grid col')].slice(4,7).map(c=>c.className),['mov-col-code','mov-col-centro_custo','mov-col-categoria']);
 // No Layout, logo depois de Código (SKU), no padrão das outras: alça, caixinha marcada e "Filtrar".
 await e.menu('layout');
 const linhas=[...d.querySelectorAll('[data-mov-coluna-row]')],i=linhas.findIndex(l=>l.dataset.movColunaRow==='code');
 assert.deepEqual(linhas.slice(i+1,i+3).map(l=>[l.querySelector('.ordem-alca').getAttribute('data-mov-ordem'),l.querySelector('label').textContent,l.querySelector('input').checked,l.querySelector('[data-mov-filtrar]').textContent]),
  [['centro_custo','Centro de custo',true,'Filtrar'],['categoria','Produto categoria',true,'Filtrar']]);
 // Centro de custo: os valores dos códigos, A–Z, e o vazio; só Eletro = só as linhas com Eletro, e o contador junto.
 assert.equal(await e.opcoes('centro_custo'),'Celular | Eletro | Insumos | Mala | (em branco)');
 assert.deepEqual([...e.box('centro_custo').querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 await e.so('centro_custo','Eletro');
 assert.deepEqual(e.skus(),['a020','a040']);assert.ok(e.skus().every(n=>e.text(n,'Centro de custo')==='Eletro'));
 assert.equal(e.count(),'2 produtos · 0 conferidos'+SEM);assert.deepEqual([e.link('centro_custo').textContent,e.cheios()],['Filtro ligado','data layout']);
 // Esconder a coluna não desliga o filtro dela.
 await e.change(d.querySelector('[data-mov-coluna=centro_custo]'),false);assert.ok(!e.heads().includes('Centro de custo'));
 assert.deepEqual([e.skus(),e.cheios()],[['a020','a040'],'data layout']);
 await e.change(d.querySelector('[data-mov-coluna=centro_custo]'),true);await e.limpo('centro_custo');assert.match(e.count(),/^127 produtos/);assert.equal(e.cheios(),'data');
 // Produto categoria (o filtro da Categoria de antes), por código: a linha leva só os códigos que passam.
 assert.equal(await e.opcoes('categoria'),'Acessórios | Celular | Insumos | Mala');
 await e.so('categoria','Acessórios');
 assert.deepEqual(e.skus(),['a001','a040']);assert.equal(e.count(),'2 produtos · 0 conferidos'+SEM);assert.equal(e.cheios(),'data layout');
 assert.deepEqual([dois('a040'),e.text('a040','Saldo'),e.text('a040','Total')],['Eletro | Acessórios','10','6'],'só o a040.sp');
 // Excel: as duas na posição da tabela, com os filtros; escondida, não vai.
 d.querySelector('[data-mov-excel]').click();await settle();
 let [,cab,lin]=plain(e.t.planilhas.at(-1));
 assert.deepEqual(cab.slice(4,7),['Código','Centro de custo','Produto categoria']);assert.deepEqual(lin.map(l=>l.slice(4,7)),[['a001','Celular','Acessórios'],['a040','Eletro','Acessórios']]);
 await e.limpo('categoria');await e.change(d.querySelector('[data-mov-coluna=centro_custo]'),false);
 d.querySelector('[data-mov-excel]').click();await settle();[,cab,lin]=plain(e.t.planilhas.at(-1));
 assert.deepEqual(cab.slice(4,6),['Código','Produto categoria']);assert.equal(lin.length,127);
});

test('M-627: as duas aparecem uma vez para quem já tinha colunas e ordem guardadas (logo depois do Código); depois vale a escolha; Ordem original',async()=>{
 const CHAVE='erp.produtos2.movimentacao.colunas',ANTES=FABRICA.filter(k=>!['centro_custo','categoria'].includes(k)),ORDEM_ANTES=JSON.stringify(['saldo',...ANTES.filter(k=>k!=='saldo')]);
 // O guardado antes da M-627: as 12 colunas de antes (a Reserva escondida) e o Saldo primeiro.
 const e=comOrdem(await setupProdutos(({w,f})=>{f.mudar=comCentros;w.localStorage.setItem(CHAVE,JSON.stringify(Object.fromEntries(ANTES.map(k=>[k,k!=='reserva']))));w.localStorage.setItem(ORDEM[0],ORDEM_ANTES);})),{d,w}=e;
 assert.deepEqual(e.heads().slice(0,8),['Descrição','Saldo','Produto modelo','Cor','Condição','Código','Centro de custo','Produto categoria']);assert.ok(!e.heads().includes('Reserva'));
 await e.menu('layout');
 assert.deepEqual(e.menuColunas(),['saldo','produto_modelo','cor','condicao','code','centro_custo','categoria',...ANTES.slice(4).filter(k=>k!=='saldo')]);
 assert.equal([...d.querySelectorAll('[data-mov-coluna]')].filter(i=>i.checked).length,14);
 assert.deepEqual([JSON.parse(w.localStorage.getItem(CHAVE)).centro_custo,e.guardado()[0]],[undefined,ORDEM_ANTES],'ler não grava');
 // Escondida, fica escondida ao recarregar (a Produto categoria, à vista).
 await e.change(d.querySelector('[data-mov-coluna=centro_custo]'),false);
 const salvo=JSON.parse(w.localStorage.getItem(CHAVE));assert.deepEqual([salvo.centro_custo,salvo.categoria,salvo.reserva],[false,true,false]);
 const novo=await setupProdutos(({w:outra,f})=>{f.mudar=comCentros;for(const k of [CHAVE,ORDEM[0]])outra.localStorage.setItem(k,w.localStorage.getItem(k));});
 assert.ok(!novo.heads().includes('Centro de custo'));assert.deepEqual(novo.heads().slice(5,7),['Código','Produto categoria']);
 // "Ordem original": logo depois do Código.
 d.querySelector('[data-mov-ordem-original]').click();await settle();
 assert.deepEqual(e.menuColunas(),FABRICA);assert.deepEqual(e.heads().slice(4,6),['Código','Produto categoria']);
});

// ─── M-628 (07/12/2026): a linha de Total, embaixo da tabela ───────────────────────────────────────────────────────
// A lista inteira com os pedidos da M-386 (126 produtos, 2 páginas): Entrada 1, Saída 49, Saldo 2.656, Reserva 13, 41
// pedidos enviados (somando a coluna daria 42: o 116 está no a001 e no a006) e 26 conferidos. O texto ocupa as 14 células
// antes da Entrada (Descrição, as 6 colunas de texto, as 6 tags e o Total do Estoque); o Conferido fica vazio.
const TOTAL_TUDO='Total dos 126 produtos (14) | 1 | 49 | 2.656 | 13 | 41 | 26 |  | ';
function comSoma(e){
 e.soma=()=>{const tr=e.d.querySelector('table.mov-grid>tfoot>tr');return tr?[...tr.children].map(td=>td.colSpan>1?`${td.textContent} (${td.colSpan})`:td.textContent).join(' | '):null;};
 e.celulas=()=>[...e.d.querySelector('table.mov-grid>tfoot>tr').children].reduce((n,td)=>n+td.colSpan,0);
 return e;
}
test('M-628: a linha de Total — a lista filtrada inteira, em todas as páginas; os pedidos sem repetir; busca, filtros e Data',async()=>{
 const e=comSoma(comFiltros(await setupProdutos(({f})=>{f.mudar=()=>comPedidos();}))),{d,f}=e;
 assert.equal(e.count(),'126 produtos · 1 conferido · 41 pedidos enviados · 26 pedidos conferidos');
 assert.equal(e.soma(),TOTAL_TUDO);assert.equal(e.celulas(),e.heads().length,'uma célula por coluna à vista');
 const tf=d.querySelector('table.mov-grid>tfoot');
 assert.equal(tf.previousElementSibling.tagName,'TBODY');assert.equal(tf.rows.length,1);
 assert.deepEqual([...tf.querySelectorAll('[data-mov-soma]')].map(td=>td.dataset.movSoma),['entrada','saida','saldo','reserva','pedidos_enviados','pedidos_conferidos']);
 assert.equal(tf.querySelector('[data-mov-soma-texto]').cellIndex,0);assert.equal(tf.querySelector('button,a,input'),null,'sem clique');
 // A 2ª página: a mesma linha (a lista inteira, não a página).
 d.querySelector('[data-mov-pagina="1"]').click();await settle();assert.match(d.querySelector('.mov-pager span').textContent,/^101–126/);assert.equal(e.soma(),TOTAL_TUDO);
 // Produto categoria = Mala: só a mala (no singular); a busca; nenhuma linha: "—" nas seis.
 await e.so('categoria','Mala');assert.equal(e.soma(),'Total de 1 produto (14) | — | 2 | 738 | 3 | 2 | — |  | ');assert.match(e.count(),/^1 produto ·/);
 await e.limpo('categoria');await e.buscar('a040');assert.equal(e.soma(),'Total de 1 produto (14) | — | 6 | 13 | 4 | 1 | 1 |  | ');
 await e.buscar('nada disso');assert.equal(e.soma(),'Total dos 0 produtos (14) | — | — | — | — | — | — |  | ');assert.match(d.querySelector('table.mov-grid tbody').textContent,/Nenhum produto/);
 await e.buscar('');assert.equal(e.soma(),TOTAL_TUDO);
 // Só a .sp: as contas e as células de uma tag (o texto ocupa 9); o pedido conta uma vez.
 await e.so('estoque','.sp');assert.equal(e.count(),'3 produtos · 2 conferidos · 18 pedidos enviados · 18 pedidos conferidos');
 assert.equal(e.soma(),'Total dos 3 produtos (9) | 1 | 24 | 204 | 5 | 18 | 18 |  | ');assert.equal(e.celulas(),e.heads().length);await e.limpo('estoque');
 // A tag clicada não muda o Total (sempre o total da linha).
 await e.clicar('a001','.ci');assert.equal(e.soma(),TOTAL_TUDO);await e.clicar('a001','Total');
 // Data: o Total do período novo.
 f.mudar=(rows,p)=>p.de===p.ate?comPedidos():comPedidos().map(r=>({...r,entrada:r.entrada+1}));
 await e.menu('data');await e.change(d.querySelector('[data-mov-atalho="7"]'),true);assert.equal(e.soma(),'Total dos 126 produtos (14) | 132 | 49 | 2.656 | 13 | 41 | 26 |  | ');
 await e.change(d.querySelector('[data-mov-atalho="7"]'),false);assert.equal(e.soma(),TOTAL_TUDO);
 // O Excel não muda: só os produtos.
 d.querySelector('[data-mov-excel]').click();await settle();const [,,lin]=plain(e.t.planilhas.at(-1));
 assert.equal(lin.length,126);assert.ok(!lin.some(l=>/^Total/.test(String(l[0]))));
 // Resposta sem os pedidos: as duas vazias, como as células.
 f.mudar=()=>produtos().map(({pedidos_enviados,pedidos_conferidos,...r})=>r);await e.atualizar();
 assert.equal(e.soma(),'Total dos 126 produtos (14) | 1 | 49 | 2.656 | 13 |  |  |  | ');
});

test('M-628: o Total segue o Layout (escondida não tem célula; sem as seis, sem linha; a ordem da pessoa) e a releitura automática, sem redesenhar',async()=>{
 const e=comSoma(await setupProdutos(({f})=>{f.mudar=()=>comPedidos();})),{d}=e,coluna=async(k,on)=>{await e.change(d.querySelector(`[data-mov-coluna=${k}]`),on);};
 await e.menu('layout');
 await coluna('entrada',false);assert.equal(e.soma(),'Total dos 126 produtos (14) | 49 | 2.656 | 13 | 41 | 26 |  | ');
 await coluna('estoque',false);assert.equal(e.soma(),'Total dos 126 produtos (7) | 49 | 2.656 | 13 | 41 | 26 |  | ');assert.equal(e.celulas(),e.heads().length);
 for(const k of ['saida','saldo','reserva','pedidos_enviados','pedidos_conferidos'])await coluna(k,false);
 assert.equal(e.soma(),null);assert.equal(d.querySelector('table.mov-grid>tfoot'),null,'sem as seis, sem linha de Total');
 await coluna('pedidos_conferidos',true);assert.equal(e.soma(),'Total dos 126 produtos (7) | 26 |  | ');
 d.querySelector('[data-mov-colunas-todas]').click();await settle();assert.equal(e.soma(),TOTAL_TUDO);
 // A ordem da pessoa: Saldo primeiro, o texto só na Descrição; as outras colunas, vazias, no lugar delas.
 const o=comSoma(await setupProdutos(({w,f})=>{f.mudar=()=>comPedidos();w.localStorage.setItem(ORDEM[0],JSON.stringify(['saldo',...FABRICA.filter(k=>k!=='saldo')]));}));
 assert.equal(o.soma(),['Total dos 126 produtos','2.656',...Array(13).fill(''),'1','49','13','41','26','',''].join(' | '));assert.equal(o.celulas(),o.heads().length);
 // A releitura automática troca a linha de Total junto com as células e o contador, sem redesenhar a tabela.
 const veio=await releitura(e),tabela=d.querySelector('table.mov-grid'),tr=e.row('a001');
 e.f.mudar=()=>comPedidos({...PEDIDOS,'a001.sp':[[...numeros(100,17),'950'],numeros(100,17)]}).map(r=>r.sku==='a001.sp'?{...r,saida:20,saldo:194}:r);await veio(['a001.sp']);
 assert.equal(e.soma(),'Total dos 126 produtos (14) | 1 | 51 | 2.654 | 13 | 42 | 26 |  | ');assert.equal(e.count(),'126 produtos · 1 conferido · 42 pedidos enviados · 26 pedidos conferidos');
 assert.equal(d.querySelector('table.mov-grid'),tabela,'sem redesenhar');assert.equal(e.row('a001'),tr);assert.equal(e.text('a001','Saída'),'43');
});

test('M-628: com a lista ainda vindo, sem linha de Total; a resposta de antes (sem tags e sem pedidos) também tem a dela',async()=>{
 const e=comSoma(await setup()),{d,f}=e;f.hold=p=>p==='/api/estoque/movimentacao';await e.entrar();
 assert.match(d.querySelector('table.mov-grid tbody').textContent,/Carregando/);assert.equal(e.soma(),null);
 f.hold=null;f.pending.pop().soltar();await settle();
 assert.equal(e.soma(),'Total dos 125 produtos (8) | 7 | 15 | 576 | 1 |  |  |  | ');assert.equal(e.celulas(),e.heads().length);
});

// ─── M-658 (08/12/2026): a Descrição inteira, numa linha só e sem "…" ───
// A célula ganha .desc-inteira (sem o corte; o nowrap fica) e a coluna tem os 240px de sempre ou a largura do
// maior texto de TODOS os produtos lidos (sem tela para medir, 6,5px por letra + 16 de recuo + 2 de folga),
// esteja ele na página aberta ou não; a tabela rola para o lado dentro da moldura.
const M658_LONGO='Uranyx A18 Pro Max - S5 Edition 16.128 + Fone UFB10 + Relogio',m658Px=t=>Math.ceil(t.length*6.5)+18;
const m658Css=e=>{const st=e.d.createElement('style');st.textContent=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');e.d.head.append(st);return el=>e.w.getComputedStyle(el);};
test('M-658: Movimentação — the Descrição shows whole in one line with no "…" and the column takes the longest text of all the products read, even one that is on another page',async()=>{
 const e=await setup(),{d,f}=e;
 f.mudar=rows=>[...rows,linha('zz658.sp',{nome:`${M658_LONGO} - Preto`,descricao:M658_LONGO})];
 await e.entrar();const css=m658Css(e),tabela=()=>d.querySelector('table.mov-grid');
 assert.equal(e.count(),'126 produtos · 0 conferidos');assert.equal(e.row('zz658.sp'),null,'o do texto comprido está na 2ª página');
 const desc=m658Px(M658_LONGO);assert.ok(desc>240);
 assert.equal(tabela().style.minWidth,`${desc+1274}px`,'o maior texto no lugar dos 240px; as outras colunas como estavam');
 const td=e.row('a001.ci').children[0];
 assert.equal(td.className,'mov-desc desc-inteira');
 assert.deepEqual([css(td).overflow,css(td).textOverflow,css(td).whiteSpace],['visible','clip','nowrap']);
 assert.deepEqual([css(td.nextElementSibling).overflow,css(td.nextElementSibling).textOverflow],['hidden','ellipsis'],'as outras colunas continuam cortando');
 assert.equal(css(td.parentElement).height,'34px');
 assert.equal(css(d.querySelector('[data-mov-frame]')).overflowX,'auto','a moldura rola para o lado');
 assert.equal(d.querySelector('table.mov-grid thead th.mov-desc').className,'mov-desc','o cabeçalho não muda');
});
test('M-658: Consulta (aba Produtos só de consulta) — the same: the Descrição whole and the column as wide as the longest text of all the products',async()=>{
 const base=await comConsulta({}),larguraBase=parseInt(base.d.querySelector('table.cons-grid').style.minWidth,10);
 const e=await comConsulta({},{prepara:f=>{f.consulta=[...CONSULTA,{...CONSULTA[3],sku:'b010.pi',numero:'b010',nome:`${M658_LONGO} - Preto`,descricao:M658_LONGO}];f.consultaTags=['.ci','.pi'];}}),{d}=e,css=m658Css(e);
 const desc=m658Px(M658_LONGO);
 assert.equal(parseInt(d.querySelector('table.cons-grid').style.minWidth,10),larguraBase-240+desc);
 const td=d.querySelector('[data-cons-row="b010.pi"]').children[0];
 assert.equal(td.textContent,M658_LONGO);assert.equal(td.className,'mov-desc desc-inteira');
 assert.deepEqual([css(td).overflow,css(td).textOverflow,css(td).whiteSpace],['visible','clip','nowrap']);
 assert.equal(css(td.parentElement).height,'34px');
 // A busca não muda a largura (todos os produtos lidos, não só os da busca).
 const q=d.querySelector('[data-cons-q]');q.value='b009';q.dispatchEvent(new e.w.Event('input',{bubbles:true}));
 assert.equal(d.querySelector('[data-cons-row="b010.pi"]'),null);
 assert.equal(parseInt(d.querySelector('table.cons-grid').style.minWidth,10),larguraBase-240+desc);
});

// ─── M-1020 (17/12/2026): títulos sem atropelo e Descrição sem corte, para todo usuário ───
// O jsdom não tem canvas: a régua de mentira mede cada letra com `px`, como o navegador com a letra que ele usa de verdade.
// Sem o CSS da tela, o recuo do <th> é o 1px de cada lado do próprio jsdom: a palavra + 2 + 4.
const m1020Regua=(w,px)=>{w.OffscreenCanvas=class{getContext(){return {font:'',measureText:t=>({width:t.length*px})};}};};
const m1020Cols=d=>Object.fromEntries([...d.querySelectorAll('table.mov-grid col')].filter(c=>c.style.width).map(c=>[c.className,c.style.width]));
const m1020Css=e=>{const st=e.d.createElement('style');st.textContent=['style.css','bling-layout.css','product-movement.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');e.d.head.append(st);return el=>e.w.getComputedStyle(el);};
test('M-1020: Movimentação — every title carries its whole name (title); with the normal letter nothing changes; with a bigger letter the column takes the longest word + 4px and the table grows by the same',async()=>{
 const normal=await setup();m1020Regua(normal.w,6);await normal.entrar();
 const ths=[...normal.d.querySelectorAll('table.mov-grid thead th')];
 assert.deepEqual(ths.map(th=>th.title),ths.map(th=>th.textContent),'a dica é o nome inteiro, em todos (o Total também)');
 assert.ok(ths.some(th=>th.title==='Total'));
 assert.deepEqual(m1020Cols(normal.d),{},'na letra normal, as larguras de fábrica');assert.equal(normal.d.querySelector('table.mov-grid').style.minWidth,'1514px');
 // 9px por letra: "conferidos" 96, "Conferido" 87 e "Financeiro" 96 passam dos 80, "Entrada" e "Reserva" 69 dos 68; o resto
 // (Condição 78, "categoria" 87, "enviados" 78…) cabe na de fábrica.
 const maior=await setup();m1020Regua(maior.w,9);await maior.entrar();
 const LARGAS={'mov-col-entrada':'69px','mov-col-reserva':'69px','mov-col-pedidos_conferidos':'96px','mov-col-conferido':'87px','mov-col-financeiro':'96px'};
 assert.deepEqual(m1020Cols(maior.d),LARGAS);
 assert.equal(maior.d.querySelector('table.mov-grid').style.minWidth,`${1514+1+1+16+7+16}px`);
 // O redesenho (a busca) mede de novo e chega no mesmo.
 const q=maior.d.querySelector('[data-mov-q]');q.value='a001';q.form.dispatchEvent(new maior.w.Event('submit',{bubbles:true,cancelable:true}));await settle();
 assert.deepEqual(m1020Cols(maior.d),LARGAS);assert.equal(maior.d.querySelector('table.mov-grid').style.minWidth,'1555px');
});
test('M-1020: the titles never spill into the next column (wrap, then break the word, then hide with "…"), with the theme or without; the Descrição stays whole with no "…" but hidden past its column; the phone does not enlarge the letter',async()=>{
 for(const tema of [null,'azul']){
  const e=await setup(),{d}=e;if(tema)d.documentElement.setAttribute('data-tema',tema);await e.entrar();const css=m1020Css(e);
  for(const th of d.querySelectorAll('table.mov-grid thead th'))
   assert.deepEqual([css(th).whiteSpace,css(th).overflow,css(th).textOverflow],['normal','hidden','ellipsis'],`${tema}: ${th.textContent}`);
  const td=e.row('a001.ci').children[0];
  assert.deepEqual([td.className,css(td).overflow,css(td).textOverflow,css(td).whiteSpace],['mov-desc desc-inteira','hidden','clip','nowrap'],`${tema}: a Descrição`);
 }
 const regra=fs.readFileSync(path.join(assets,'product-movement.css'),'utf8');
 assert.match(regra,/:root \.mov-grid\.p2-grid\.p2-list>thead>tr>th\{white-space:normal;overflow:hidden;overflow-wrap:anywhere;text-overflow:ellipsis\}/);
 assert.match(fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8'),/\nhtml\{-webkit-text-size-adjust:100%;text-size-adjust:100%\}/);
});
test('M-1020: the frame scroll comes back on a redraw only while the table is wider than the frame; it is forgotten when it fits and on entering the tab; the focus comes back without scrolling',async()=>{
 const e=await setup(),{d,w}=e;await e.entrar();
 let larga=true;const quadro=v=>({configurable:true,get(){return this.matches?.('[data-mov-frame]')?v():0;}});
 Object.defineProperty(w.HTMLElement.prototype,'scrollWidth',quadro(()=>larga?2000:1000));Object.defineProperty(w.HTMLElement.prototype,'clientWidth',quadro(()=>1000));
 const focos=[],foco=w.HTMLElement.prototype.focus;w.HTMLElement.prototype.focus=function(...a){focos.push([this.getAttribute('data-mov-q')!==null?'busca':this.tagName,...a]);return foco.apply(this,a);};
 const frame=()=>d.querySelector('[data-mov-frame]'),rolar=px=>{frame().scrollLeft=px;frame().dispatchEvent(new w.Event('scroll'));};
 const buscar=async v=>{const q=d.querySelector('[data-mov-q]');q.focus();q.value=v;q.form.dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));await settle();};
 rolar(300);const antes=frame();await buscar('a00');
 assert.notEqual(frame(),antes,'redesenhou');assert.equal(frame().scrollLeft,300,'a tabela larga: a rolagem volta');
 assert.equal(JSON.stringify(focos.filter(([q])=>q==='busca').at(-1)),'["busca",{"preventScroll":true}]','o foco volta sem rolar a moldura');
 larga=false;await buscar('a001');assert.equal(frame().scrollLeft,0,'a tabela cabe: no começo');
 larga=true;await buscar('a0');assert.equal(frame().scrollLeft,0,'esquecida: não volta quando a tabela alarga de novo');
 rolar(250);await buscar('a');assert.equal(frame().scrollLeft,250);
 d.querySelector('[data-products-view=products]').click();await settle();await e.entrar();
 assert.equal(frame().scrollLeft,0,'ao entrar na aba, a Descrição à vista');
});
test('M-1020: Consulta (aba Produtos de quem não é admin) — the min-width goes by CSSOM, never style="" in the HTML (the CSP blocks it); titles with title; the column grows with the letter',async()=>{
 const base=await comConsulta({}),{d,w}=base,tabela=()=>d.querySelector('table.cons-grid');
 assert.doesNotMatch(w.eval('consCorpo(consFiltradas())'),/\sstyle=/,'o HTML da tabela sem style=""');
 const larguraBase=parseInt(tabela().style.minWidth,10);assert.ok(larguraBase>240);
 const ths=[...d.querySelectorAll('table.cons-grid thead th')];assert.deepEqual(ths.map(th=>th.title),ths.map(th=>th.textContent));
 // A busca (consLista) redesenha e põe a largura de novo.
 const q=d.querySelector('[data-cons-q]');q.value='fone';q.dispatchEvent(new w.Event('input',{bubbles:true}));
 assert.equal(parseInt(tabela().style.minWidth,10),larguraBase);
 // 14px por letra: "Condição" 118 passa dos 88; "Produto" 104 e "Código" 90 cabem nos 118 e 104.
 const maior=await comConsulta({}),{d:d2,w:w2}=maior;
 m1020Regua(w2,14);w2.eval('consLista()');
 assert.deepEqual(m1020Cols(d2),{'mov-col-condicao':'118px'});assert.equal(parseInt(d2.querySelector('table.cons-grid').style.minWidth,10),larguraBase+30);
});

test('M-644/M-658: Movimentação search keeps model, maker and colour after shortening; width covers the unfiltered tab',async()=>{
 for(const shortened of [false,true]){
  const e=await setup(),rows=[
   {sku:'b096.20+a075+bp003+a076',nome:shortened?'Mala 20 Acessorios':'Mala ME1 Executivo 20 Acessorios',produto_modelo:'ME1 Executivo',cor:'Preto'},
   {sku:'b001.24',nome:shortened?'Mala tamanho 24':'Mala M2 Lisa tamanho 24 - Branca (DT - DTLG014 - DT16)',produto_modelo:'M2 Lisa',produto_modelo_fabricante:'DT - DTLG014 - DT16',cor:'Branco'},
   {sku:'b001.20',nome:shortened?'Mala tamanho 20':'Mala M2 Lisa tamanho 20',produto_modelo:'M2 Lisa'},
   {sku:'dg009+a004+a019',nome:shortened?'Uranyx S7 32.256 + Relógio + Tag':'Uranyx S7 32.256 - Cinza + Relógio + Tag',cor:'Cinza'},
  ];
  e.f.mudar=()=>rows.map(r=>({...linha(r.sku,r),produto_modelo_fabricante:r.produto_modelo_fabricante}));await e.entrar();
  const width=e.d.querySelector('table.mov-grid').style.minWidth;
  const search=async value=>{const q=e.d.querySelector('[data-mov-q]');q.value=value;q.form.dispatchEvent(new e.w.Event('submit',{bubbles:true,cancelable:true}));await settle();};
  for(const [q,wanted] of [['me1',[rows[0].sku]],['dtlg014',[rows[1].sku]],['m2 lisa',[rows[2].sku,rows[1].sku]],['cinza',[rows[3].sku]],['branco',[rows[1].sku]]]){await search(q);assert.deepEqual(e.skus().sort(),wanted.sort());assert.equal(e.d.querySelector('table.mov-grid').style.minWidth,width);}
  if(shortened){await search('branca');assert.deepEqual(e.skus(),[]);}
 }
});

// ─── M-639 (dono, 08/12/2026: "tem que ser igual"): a Descrição da Movimentação e da Consulta é a do cadastro ───
// O servidor manda em "descricao" o nome como está gravado (o mesmo da lista Produtos, M-647) e, só na
// Movimentação, o título limpo de antes em "titulo_limpo", para a busca achar tudo o que achava (item 4).
// Exemplos de produção de 11/12/2026: b096.20 gravado "Mala ME1 20" aparecia "Mala 20"; o z2839 aparecia sem a cor.
const M639=[
 {sku:'b096.20',nome:'Mala ME1 20',titulo_limpo:'Mala 20',produto_modelo:'ME1 Executivo',cor:'Champanhe',categoria:'Mala'},
 {sku:'b001.20',nome:'Mala Lisa M2 tamanho 20 - Branca (DT - DTLG014 - DT16)',titulo_limpo:'Mala tamanho 20',produto_modelo:'M2 Lisa',produto_modelo_fabricante:'DT - DTLG014 - DT16',cor:'Branco',categoria:'Mala'},
 {sku:'z2839',nome:'Uranyx F105 12.64 - Preto + cartão 64GB SALVADO',titulo_limpo:'Uranyx F105 12.64 + cartão 64GB SALVADO',cor:'Preto'},
];
const m639Linhas=(antigo=false)=>M639.map(r=>({...linha(r.sku,{...r,descricao:antigo?r.titulo_limpo:r.nome}),produto_modelo_fabricante:r.produto_modelo_fabricante??'',...(antigo?{}:{titulo_limpo:r.titulo_limpo})}));
test('M-639: Movimentação — a Descrição é a do cadastro (sem dica), a busca acha também pelo título de antes e o Excel leva a do cadastro',async()=>{
 const e=await setup(),{d,w,t}=e;e.f.mudar=()=>m639Linhas();await e.entrar();
 for(const r of M639){assert.equal(e.text(r.sku,'Descrição'),r.nome);assert.equal(e.cell(r.sku,'Descrição').getAttribute('title'),null,'igual ao nome: sem dica');}
 const buscar=async v=>{const q=d.querySelector('[data-mov-q]');q.value=v;q.form.dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));await settle();return e.skus().sort();};
 // Pelo título de antes (o texto que a tela mostrava): continua achando, mesmo sem estar no nome gravado.
 assert.deepEqual(await buscar('mala 20'),['b096.20']);
 assert.deepEqual(await buscar('mala tamanho 20'),['b001.20']);
 assert.deepEqual(await buscar('12.64 + cartão'),['z2839']);
 // Pelo nome gravado, pelo Produto modelo, pelo fabricante e pela Cor: como antes.
 assert.deepEqual(await buscar('mala me1 20'),['b096.20']);
 assert.deepEqual(await buscar('12.64 - preto + cartão'),['z2839']);
 assert.deepEqual(await buscar('dtlg014'),['b001.20']);
 assert.deepEqual(await buscar('champanhe'),['b096.20']);
 assert.deepEqual(await buscar('salvado'),['z2839']);
 // O Excel: a coluna Descrição com o texto do cadastro.
 await buscar('');d.querySelector('[data-mov-excel]').click();await settle();
 const [,cab,lin]=plain(t.planilhas.at(-1));assert.equal(cab[0],'Descrição');
 assert.deepEqual(lin.map(l=>l[0]).sort(),M639.map(r=>r.nome).sort());
});
test('M-639: Movimentação — a resposta de antes (sem titulo_limpo, Descrição limpa) continua mostrando e achando como antes',async()=>{
 const e=await setup(),{d,w}=e;e.f.mudar=()=>m639Linhas(true);await e.entrar();
 assert.equal(e.text('b096.20','Descrição'),'Mala 20');assert.equal(e.cell('b096.20','Descrição').getAttribute('title'),'Mala ME1 20');
 const buscar=async v=>{const q=d.querySelector('[data-mov-q]');q.value=v;q.form.dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));await settle();return e.skus().sort();};
 assert.deepEqual(await buscar('mala 20'),['b096.20']);assert.deepEqual(await buscar('mala me1 20'),['b096.20']);assert.deepEqual(await buscar('mala tamanho 20'),['b001.20']);
});
test('M-639: Consulta — a Descrição é a do cadastro (o kit b096.20+a075+bp003+a076 diz "Mala ME1 20 Acessorios"); a busca por palavras acha como antes',async()=>{
 const kit={sku:'b096.20.pi+a075.pi+bp003.pi+a076.pi',kit:true,numero:'b096.20+a075+bp003+a076',tag_envio:'.pi',nome:'Mala ME1 20 Acessorios',descricao:'Mala ME1 20 Acessorios',produto_modelo:'ME1 Executivo',cor:'Champanhe',condicao:'Novo',categoria:'Mala',disponivel:3,fotos:0,videos:0,linha:null};
 const cel={sku:'z2839.pi',kit:false,numero:'z2839',tag_envio:'.pi',nome:'Uranyx F105 12.64 - Preto + cartão 64GB SALVADO',descricao:'Uranyx F105 12.64 - Preto + cartão 64GB SALVADO',produto_modelo:null,cor:'Preto',condicao:'Salvado',categoria:'Celular',disponivel:1,fotos:0,videos:0,linha:null};
 const e=await comConsulta({},{prepara:f=>{f.consulta=[...CONSULTA,kit,cel];f.consultaTags=['.ci','.pi'];}}),{d,w}=e;
 const td=sku=>d.querySelector(`[data-cons-row="${sku}"]`)?.children[0];
 assert.equal(td(kit.sku).textContent,'Mala ME1 20 Acessorios');assert.equal(td(kit.sku).getAttribute('title'),'Mala ME1 20 Acessorios');
 assert.equal(td(cel.sku).textContent,'Uranyx F105 12.64 - Preto + cartão 64GB SALVADO');
 const buscar=v=>{const q=d.querySelector('[data-cons-q]');q.value=v;q.dispatchEvent(new w.Event('input',{bubbles:true}));return [...d.querySelectorAll('[data-cons-row]')].map(tr=>tr.dataset.consRow).sort();};
 assert.deepEqual(buscar('mala 20 acessorios'),[kit.sku]);assert.deepEqual(buscar('me1'),[kit.sku]);assert.deepEqual(buscar('f105 cartão'),[cel.sku]);
});

// ─── 09/12/2026 (Marco): as colunas das tabelas por grupo (Cadastros › Usuários grupos) ───────────────────────────
// O /me traz em `colunas` o que os grupos da pessoa fecham em cada tabela (apps/api/app/services/acesso_colunas.py).
function tabelasDoServidor(){
 const fonte=fs.readFileSync(path.resolve(__dirname,'../app/services/acesso_colunas.py'),'utf8'),tabelas={};
 for(const bloco of fonte.split(/^_[A-Z0-9_]+ = Tabela\(/m).slice(1)){
  const campo=nome=>new RegExp(`^    ${nome}="([^"]+)",$`,'m').exec(bloco)[1];
  tabelas[campo('chave')]={tela:campo('tela'),layout:!/^    layout=False,$/m.test(bloco),colunas:[...bloco.split(/^TABELAS/m)[0].matchAll(/^        Coluna\("([^"]+)", "([^"]+)"/gm)].map(m=>[m[1],m[2]])};
 }
 return tabelas;
}
test('09/12: quem tem o Estoque e o Pedidos de consulta (erp_pedidos) e veio pelo Estoque abre o Estoque de sempre, sem pedir nada do Pedidos; quem veio pelo endereço do Pedidos sem tê-lo, também',async()=>{
 const e=await setupPortao({...EU,erp_pedidos:true});
 assert.deepEqual(e.abas(),['Movimentação']);assert.equal(e.d.getElementById('title').textContent,'Estoque');
 assert.ok(e.caminhos().every(c=>PERMITIDAS.includes(c)),JSON.stringify(e.caminhos()));
 const semPedidos=await setupPortao(EU,{hash:'orders/store'});
 assert.deepEqual(semPedidos.abas(),['Movimentação']);assert.equal(semPedidos.d.getElementById('title').textContent,'Estoque');
 assert.ok(semPedidos.caminhos().every(c=>PERMITIDAS.includes(c)),JSON.stringify(semPedidos.caminhos()));
});
test('colunas por grupo: o registro do servidor tem as mesmas colunas (chave e nome do Layout) das duas tabelas do Estoque',()=>{
 const t=tabelasDoServidor(),fonte=nome=>fs.readFileSync(path.join(assets,nome),'utf8');
 const mov=fonte('product-movement.js'),lista=mov.slice(mov.indexOf('const movColunas=['),mov.indexOf('].map(([key,label,head,width])'));
 assert.deepEqual(t.estoque_movimentacao.colunas,[...lista.matchAll(/\['([a-z_]+)','([^']+)','[^']+',\d+\]/g)].map(m=>[m[1],m[2]]));
 assert.deepEqual([t.estoque_movimentacao.tela,t.estoque_movimentacao.layout],['controle_estoque',true]);
 const cons=/^const CONS_COLUNAS=(\[.*\]);$/m.exec(fonte('product-consulta.js'))[1];
 assert.deepEqual(t.estoque_produtos.colunas,[...[...cons.matchAll(/\['([a-z_]+)','([^']+)',\d+\]/g)].map(m=>[m[1],m[2]]),['estoque','Estoque'],['fotos','Fotos']]);
 assert.deepEqual([t.estoque_produtos.tela,t.estoque_produtos.layout],['estoque_produtos',false],'colunas paradas: sem Layout para tirar');
});
test('colunas por grupo, Movimentação: a coluna fechada some da lista e do Layout; "Marcar todas" não a traz; a escolha da pessoa não muda',async()=>{
 const todas=(await setupPortao(EU)).heads(),CHAVE='erp.produtos2.movimentacao.colunas';
 const fechadas={estoque_movimentacao:{ocultas:['code','saldo','reserva'],sem_layout:false}};
 const e=await setupPortao({...EU,colunas:fechadas}),{d,w}=e,sem=['Código','Saldo','Reserva'];
 assert.deepEqual(plain(e.n.colunas('estoque_movimentacao')),{ocultas:['code','saldo','reserva'],semLayout:false});
 assert.deepEqual(e.heads(),todas.filter(h=>!sem.includes(h)));
 d.querySelector('[data-mov-menu=layout]').click();await settle();
 const linhas=()=>[...d.querySelectorAll('[data-mov-coluna-row]')].map(r=>r.dataset.movColunaRow);
 assert.deepEqual(linhas(),['produto_modelo','cor','condicao','centro_custo','categoria','estoque','entrada','saida','pedidos_enviados','pedidos_conferidos','conferido','financeiro'],'o Layout só lista as liberadas');
 d.querySelector('[data-mov-colunas-limpar]').click();await settle();assert.deepEqual(e.heads(),['Descrição']);
 // O "Limpar" guarda só a escolha das liberadas: as do grupo ficam como estavam (à vista, se o grupo um dia abrir).
 const guardado=()=>JSON.parse(w.localStorage.getItem(CHAVE));
 assert.deepEqual([guardado().cor,guardado().code,guardado().saldo,guardado().reserva],[false,true,true,true]);
 d.querySelector('[data-mov-colunas-todas]').click();await settle();
 assert.deepEqual(e.heads(),todas.filter(h=>!sem.includes(h)),'"Marcar todas": só as liberadas');
 assert.ok(d.querySelector('table.mov-grid thead th[data-ordem-th]'),'com o Layout, o cabeçalho arrasta');
 // Tabela que o grupo não fecha: tudo como sempre.
 assert.deepEqual(plain(e.n.colunas('estoque_produtos')),{ocultas:[],semLayout:false});
});
test('colunas por grupo, Movimentação sem o Layout: sem o botão, as liberadas na ordem de fábrica, e o que a pessoa guardou neste navegador não conta',async()=>{
 const todas=(await setupPortao(EU)).heads();
 const antes=({w})=>{
  w.localStorage.setItem('erp.produtos2.movimentacao.colunas',JSON.stringify({cor:false,entrada:false}));
  w.localStorage.setItem('erp.produtos2.movimentacao.colunas_ordem',JSON.stringify(['conferido','saldo','cor']));
 };
 // Com o Layout: a escolha e a ordem guardadas valem.
 const com=await setupPortao(EU,{antes});
 assert.ok(!com.heads().includes('Cor')&&!com.heads().includes('Entrada'));assert.notDeepEqual(com.heads().filter(h=>todas.includes(h)),todas.filter(h=>com.heads().includes(h)));
 const e=await setupPortao({...EU,colunas:{estoque_movimentacao:{ocultas:['reserva'],sem_layout:true}}},{antes}),{d,w}=e;
 assert.equal(d.querySelector('[data-mov-menu=layout]'),null,'sem o botão Layout');
 assert.deepEqual(e.heads(),todas.filter(h=>h!=='Reserva'),'de fábrica, menos a fechada');
 assert.equal(d.querySelector('table.mov-grid thead th[data-ordem-th]'),null,'o cabeçalho não arrasta');
 assert.deepEqual(JSON.parse(w.localStorage.getItem('erp.produtos2.movimentacao.colunas')),{cor:false,entrada:false},'o guardado fica como estava');
 // Os outros botões da barra seguem (Data, Excel, Atualizar).
 assert.ok(d.querySelector('[data-mov-menu=data]'));
});
test('colunas por grupo, Estoque › Produtos (consulta): a coluna fechada some; sem o Estoque, um andar só no cabeçalho; administrador vê tudo',async()=>{
 const linhas=d=>[...d.querySelectorAll('[data-cons-row]')].map(tr=>[...tr.children].map(td=>td.textContent).join(' | '));
 const a=await comConsulta({colunas:{estoque_produtos:{ocultas:['cor','fotos'],sem_layout:false}}});
 assert.deepEqual(a.heads(),['Descrição','Produto modelo','Condição','Código','.ci','.pi','Total']);
 assert.deepEqual(linhas(a.d),['Fone A001 | A001 | Novo | a001 | 422 | 5 | 427','Kit <b>Fone</b> | — | — | a001+b002 | — | — | —','Mala B009 | — | — | b009 | — | 0 | 0']);
 assert.equal(a.d.querySelector('[data-cons-fotos]'),null);
 const b=await comConsulta({colunas:{estoque_produtos:{ocultas:['estoque','code'],sem_layout:false}}});
 assert.deepEqual(b.heads(),['Descrição','Produto modelo','Cor','Condição','Fotos']);
 assert.equal(b.d.querySelectorAll('table.cons-grid thead tr').length,1,'sem o Estoque: um andar só');assert.equal(a.d.querySelectorAll('table.cons-grid thead tr').length,2);
 assert.equal(b.d.querySelector('table.cons-grid thead th').getAttribute('rowspan'),null);
 assert.deepEqual(linhas(b.d),['Fone A001 | A001 | Preto | Novo | 3 fotos','Kit <b>Fone</b> | — | — | — | —','Mala B009 | — | — | — | —']);
 assert.equal(b.d.querySelectorAll('table.cons-grid colgroup col').length,5,'uma largura por coluna à vista');
 // A Movimentação ao lado não é desta tabela: fica inteira.
 b.d.querySelector('[data-so-aba=movimentacao]').click();await settle();assert.ok(b.heads().includes('Código'));
 // Administrador (o ERP inteiro): o que vier no /me não fecha nada.
 const adm=await setupPortao({...EU,role:'admin',erp:true,erp_movimentacao:false,colunas:{estoque_movimentacao:{ocultas:['saldo'],sem_layout:true}}});
 assert.equal(adm.n.nivel(),'completo');assert.deepEqual(plain(adm.n.colunas('estoque_movimentacao')),{ocultas:[],semLayout:false});
});


// ─── 14/12/2026 (M-872): a coluna "Financeiro", a última, depois de Conferido — o dia em que a Conferência gerou o
// pagamento dos pedidos conferidos do código no período (a lista traz `financeiro` e `financeiro_datas`). ───
test('M-872: Financeiro depois de Conferido — a data dd/mm (a inteira na dica), vários dias, "—" sem pagamento, vazia sem o campo; Layout, Excel e a releitura',async()=>{
 // a001.sp pago em dois dias; a001.ci num dia só; os outros códigos sem pagamento ([] e null); a006 sem o campo.
 const pagos={'a001.sp':['2026-12-05','2026-12-03'],'a001.ci':['2026-12-05']};
 const comFin=()=>comPedidos().map(r=>r.sku==='a006'?r:{...r,financeiro_datas:pagos[r.sku]||[],financeiro:(pagos[r.sku]||[]).slice().sort().at(-1)||null});
 const e=await setupProdutos(({f})=>{f.mudar=comFin;}),{d}=e;
 assert.equal(e.heads().at(-1),'Financeiro');assert.equal(e.heads().at(-2),'Conferido');
 const fin=n=>e.row(n).lastElementChild;
 // A linha do produto junta os dias dos códigos: o mais novo na célula, todos na dica (o mais antigo primeiro).
 assert.deepEqual([fin('a001').textContent,fin('a001').title],['05/12','Pagamento gerado em 03/12/2026 e 05/12/2026']);
 assert.ok(fin('a001').classList.contains('mov-financeiro'));
 assert.deepEqual([fin('a020').textContent,fin('a020').title],['—','']);
 assert.equal(fin('a006').textContent,'','resposta sem o campo: vazia');
 // A tag clicada mostra o dela.
 await e.clicar('a001','.ci');assert.deepEqual([fin('a001').textContent,fin('a001').title],['05/12','Pagamento gerado em 05/12/2026']);
 await e.clicar('a001','.pi');assert.equal(fin('a001').textContent,'—');await e.clicar('a001','Total');
 // Layout: a última linha, sem "Filtrar"; escondida, sai da tabela.
 await e.menu('layout');
 const linhas=[...d.querySelectorAll('[data-mov-coluna]')];assert.equal(linhas.at(-1).dataset.movColuna,'financeiro');
 assert.equal(d.querySelector('[data-mov-coluna-row=financeiro] .p2-layout-link'),null);
 // Excel: a data inteira (a mais nova) ou "—".
 d.querySelector('[data-mov-excel]').click();await settle();
 const [,cab,lin]=plain(e.t.planilhas.at(-1));
 assert.equal(cab.at(-1),'Financeiro');
 assert.deepEqual([lin.find(l=>l[0]==='Fone A001').at(-1),lin.find(l=>l[0]!=='Fone A001'&&l.at(-1)!=='').at(-1)],['05/12/2026','—']);
 if(!d.querySelector('[data-mov-coluna=financeiro]'))await e.menu('layout');
 await e.change(d.querySelector('[data-mov-coluna=financeiro]'),false);assert.equal(e.heads().at(-1),'Conferido');
 await e.change(d.querySelector('[data-mov-coluna=financeiro]'),true);
 // A releitura automática traz o pagamento novo sem redesenhar a tabela.
 const veio=await releitura(e),tabela=d.querySelector('table.mov-grid');
 pagos['a001.sp']=[...pagos['a001.sp'],'2026-12-07'];await veio(['a001.sp']);
 assert.deepEqual([fin('a001').textContent,fin('a001').title],['07/12','Pagamento gerado em 03/12/2026, 05/12/2026 e 07/12/2026']);
 assert.equal(d.querySelector('table.mov-grid'),tabela,'sem redesenhar');
});

// M-1018 (Prévia 178, 17/12/2026): as Saídas com o símbolo da plataforma + o número do pedido NA PLATAFORMA (canal e
// numero_loja da M-1017). O clique continua pelo nº do Bling; sem o número, ou sem plataforma, o "V" + nº de hoje.
const SAIDAS_PLATAFORMA=[
 {data_hora:'2026-12-02T17:19:00Z',quem:null,quantidade:1,observacao:null,pedido:'314893',canal:'temu',numero_loja:'PO-029-00323067044470795'},
 {data_hora:'2026-12-02T16:00:00Z',quem:null,quantidade:2,observacao:null,pedido:'314711',canal:'shopee',numero_loja:'2612162AWPSD54'},
 {data_hora:'2026-12-02T15:30:00Z',quem:null,quantidade:1,observacao:null,pedido:'314700',canal:'loja_nova',numero_loja:'LN-1'},
 {data_hora:'2026-12-02T15:00:00Z',quem:null,quantidade:1,observacao:null,pedido:'311900',canal:'ml',numero_loja:null},
 {data_hora:'2026-12-02T14:30:00Z',quem:null,quantidade:1,observacao:null,pedido:'311800',canal:null,numero_loja:'X-1'},
 {data_hora:'2026-12-02T14:00:00Z',quem:'harry potter',quantidade:2,observacao:'avaria',pedido:null,canal:null,numero_loja:null},
 {data_hora:'2026-12-02T13:00:00Z',quem:null,quantidade:1,observacao:'Ajuste automático',pedido:null},
];
const comPlataforma=f=>{f.saidas={'a001.pi':SAIDAS_PLATAFORMA};};
// O texto da célula sem a letra do desenho (o <text> do SVG da Temu e da Shopee, a inicial da bolinha).
const semMarca=el=>{const c=el.cloneNode(true);c.querySelectorAll('.store-mark,.pv-plataforma-inicial').forEach(x=>x.remove());return c.textContent;};
test('M-1018: Saídas com o símbolo da plataforma + o número nela; o clique pelo nº do Bling; o quadro das Saídas mais largo',async()=>{
 const e=await setup(),{d,f}=e;comPlataforma(f);await e.entrar();
 await e.abrir('a001.pi','Saída');
 assert.deepEqual([...e.quadro().querySelectorAll('td.mov-pedido')].map(semMarca),['PO-029-00323067044470795','2612162AWPSD54','LN-1','V311900','V311800','—','Ajuste automático']);
 const links=[...e.quadro().querySelectorAll('td.mov-pedido')].map(td=>td.querySelector('[data-open-order]'));
 // Temu e Shopee: o símbolo do storeMarks (o da coluna Plataforma da Pedidos); plataforma sem símbolo: a bolinha com a inicial.
 assert.equal(links[0].querySelector('.store-mark svg').getAttribute('aria-label'),'Temu');
 assert.equal(links[1].querySelector('.store-mark svg').getAttribute('aria-label'),'Shopee');
 assert.equal(links[2].querySelector('.pv-plataforma-inicial').textContent,'L');
 for(const b of links.slice(0,3))assert.equal(b.querySelector('.v-badge'),null,'sem o "V"');
 // O clique continua pelo nº do Bling; a dica e o nome acessível, pelo número na plataforma.
 assert.deepEqual(links.slice(0,5).map(b=>b.dataset.openOrder),['314893','314711','314700','311900','311800']);
 assert.equal(links[0].title,'Abrir o pedido PO-029-00323067044470795');assert.equal(links[0].getAttribute('aria-label'),'Pedido de venda PO-029-00323067044470795');
 // Sem número na plataforma (ou sem plataforma): o "V" + nº do Bling, como hoje.
 for(const b of links.slice(3,5)){assert.ok(b.querySelector('.v-badge'));assert.equal(b.querySelector('.store-mark,.pv-plataforma-inicial'),null);}
 assert.equal(links[3].title,'Abrir o pedido 311900');
 assert.deepEqual(links.slice(5),[null,null],'"—" e "Ajuste automático" como hoje');
 // O quadro das Saídas com até 490px (classe no p2-split); as Entradas, os 400px de sempre.
 assert.ok(d.querySelector('.p2-split.mov-split.mov-split-saidas'));
 // Abrir pelo símbolo: o mesmo pedido de antes (314893), na Pedidos.
 const antes=f.calls.length;links[0].click();await settle(12);
 assert.ok(f.calls.slice(antes).some(c=>c.path==='/api/erp-local/store-sales'&&c.params.q==='314893'),JSON.stringify(f.calls.slice(antes).map(c=>[c.path,c.params])));
});
test('M-1018: as Entradas e a resposta sem os campos novos ficam como hoje',async()=>{
 const e=await setup(),{d}=e;await e.entrar();
 await e.abrir('a001.pi','Entrada');
 assert.equal(d.querySelector('.mov-split-saidas'),null,'as Entradas não alargam');
 assert.ok(d.querySelector('.p2-split.mov-split'));
 await e.abrir('a001.pi','Saída');
 assert.deepEqual(e.quadroLinhas()[0],['02/12/2026 12:00','V311900','—','1'],'sem canal e numero_loja: o "V" de hoje');
 assert.ok(d.querySelector('.mov-split-saidas'));
});
test('M-1018 com a M-258: quem só tem a Movimentação vê o símbolo + o número, sem clique',async()=>{
 const e=await setupPortao(EU,{prepara:comPlataforma}),{d}=e;
 e.cell('a001.pi','Saída').querySelector('button').click();await settle();
 const textos=[...d.querySelectorAll('[data-mov-quadro] td.mov-pedido')].map(td=>td.querySelector('.mov-pedido-texto'));
 assert.deepEqual(textos.slice(0,5).map(semMarca),['PO-029-00323067044470795','2612162AWPSD54','LN-1','V311900','V311800']);
 assert.ok(textos[0].querySelector('.store-mark svg'));assert.equal(textos[0].querySelector('.v-badge'),null);
 assert.equal(textos[0].getAttribute('aria-label'),'Pedido de venda PO-029-00323067044470795');
 assert.ok(textos.slice(0,5).every(t=>t.tagName==='SPAN'));
 assert.equal(d.querySelector('[data-mov-quadro] [data-open-order]'),null,'não abre a venda');
});

// ─── 18/12/2026 (revisão do código só no ERP): o saldo que o servidor não sabe (null) nunca vira 0 na tela ──────────────
// O servidor manda saldo e reserva null para o código que só o ERP tem sem saldo conhecido. Antes a tela passava tudo por
// movNum (Number(null) = 0): Saldo 0, Estoque 0 e o 0 nas somas. Agora: "—" na célula (com a dica), a soma que o leva
// fica "—" (a da linha, a do Total e a da tag no Layout, como o Total da lista Produtos), no filtro ele fica com o Zerado
// (como nas listas Produtos) e no Excel a célula sai vazia, nunca 0.
test('18/12: saldo desconhecido (null) — "—" na linha, nas somas, no Total e no Layout; Zerado no filtro; vazio no Excel; a releitura troca',async()=>{
 const desconhecido=(sku,o)=>({...linha(sku,o),saldo:null,reserva:null});
 const extras=()=>[...produtos(),desconhecido('a001.dv',{nome:'Fone A001 Preto .dv',descricao:'Fone A001 .dv',categoria:'Acessórios',numero:'a001',tag:'.dv',tag_envio:'.dv',condicao:'Novo'}),
  desconhecido('dg099.pi',{nome:'Celular DG099 .pi',categoria:'Celular',numero:'dg099',tag:'.pi',tag_envio:'.pi',entrada:1})];
 const e=comSoma(comFiltros(await setupProdutos(({f})=>{f.mudar=extras;}))),{d}=e;
 // O código só com ele: Saldo, Reserva, a tag e o Total "—" (nunca 0); a dica diz por quê.
 assert.equal(e.numeros('dg099'),'dg099 | 1 | — | — | —');assert.equal(e.text('dg099','.pi'),'—');assert.equal(e.text('dg099','Total'),'—');
 assert.match(e.cell('dg099','Saldo').title,/desconhecido/);
 // Na linha de vários códigos: a soma que o leva fica "—"; as outras tags, as de sempre; a tag clicada mostra a dela.
 assert.equal(e.numeros('a001'),'a001 | 1 | 41 | — | —');assert.equal(e.text('a001','Total'),'—');
 assert.deepEqual(['.cd','.ci','.dv','.pi','.ra','.sp'].map(t=>e.text('a001',t)),['200','414','—','477','488','195']);
 await e.clicar('a001','.ci');assert.equal(e.numeros('a001'),'a001.ci | — | 10 | 414 | —');
 await e.clicar('a001','.dv');assert.equal(e.numeros('a001'),'a001.dv | — | — | — | —');await e.clicar('a001','Total');
 // O Total da lista: Saldo e Reserva "—" (com a dica); sem os desconhecidos na lista, os números de sempre.
 assert.equal(e.soma(),'Total dos 127 produtos (14) | 2 | 49 | — | — | — | — |  | ');
 assert.match(d.querySelector('[data-mov-soma=saldo]').title,/desconhecido/);
 await e.buscar('a006');assert.equal(e.soma(),'Total de 1 produto (14) | — | 2 | 738 | 3 | — | — |  | ');
 assert.equal(d.querySelector('[data-mov-soma=saldo]').title,'');await e.buscar('');
 // O saldo das tags no Layout: a que tem um desconhecido fica "—"; a tag sem código, 0, como antes.
 await e.menu('layout');
 assert.equal([...d.querySelectorAll('.p2-layout-tag')].map(l=>`${l.querySelector('label').textContent} ${l.querySelector('[data-mov-tag-saldo]').textContent}`).join(' | '),'.cd 935 | .ci 534 | .dv — | .pi — | .ra 488 | .sp 199');
 await e.menu('layout');
 // Filtro pelo sinal: o desconhecido fica com o Zerado (como nas listas Produtos), nunca com o Positivo.
 await e.so('saldo','Positivo');assert.ok(!e.skus().includes('dg099')&&!e.skus().includes('a001'));
 await e.so('saldo','Zerado');assert.deepEqual(e.skus().filter(s=>['a001','dg099','a020'].includes(s)),['a001','a020','dg099']);await e.limpo('saldo');
 // Excel: a célula do desconhecido vazia (null), nunca 0; a tag sem código continua 0.
 d.querySelector('[data-mov-excel]').click();await settle();
 const [,cab,lin]=plain(e.t.planilhas.at(-1)),de=n=>{const l=lin.find(l=>l[cab.indexOf('Código')]===n);return Object.fromEntries(['.cd','.ci','.dv','.pi','.ra','.sp','Total','Entrada','Saída','Saldo','Reserva'].map(h=>[h,l[cab.indexOf(h)]]));};
 assert.deepEqual(de('dg099'),{'.cd':0,'.ci':0,'.dv':0,'.pi':null,'.ra':0,'.sp':0,Total:null,Entrada:1,'Saída':0,Saldo:null,Reserva:null});
 assert.deepEqual(de('a001'),{'.cd':200,'.ci':414,'.dv':null,'.pi':477,'.ra':488,'.sp':195,Total:null,Entrada:1,'Saída':41,Saldo:null,Reserva:null});
 // A releitura automática: o ERP passou a saber o saldo do a001.dv; a linha e as somas trocam no lugar.
 const veio=await releitura(e),tabela=d.querySelector('table.mov-grid');
 e.f.mudar=()=>extras().map(r=>r.sku==='a001.dv'?{...r,saldo:7,reserva:0}:r);await veio(['a001.sp']);
 assert.equal(d.querySelector('table.mov-grid'),tabela,'sem redesenhar');
 assert.equal(e.numeros('a001'),'a001 | 1 | 41 | 1.787 | 6');assert.equal(e.text('a001','Total'),'1.781');assert.equal(e.text('a001','.dv'),'7');
 assert.equal(e.soma(),'Total dos 127 produtos (14) | 2 | 49 | — | — | — | — |  | ','o dg099 continua sem saldo');
});
