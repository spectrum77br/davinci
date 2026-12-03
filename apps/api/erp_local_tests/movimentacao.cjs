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

// 22:30 de 02/12 em Brasília = 01:30 de 03/12 em UTC (o computador).
const AGORA='2026-12-03T01:30:00Z';
function linha(sku,o={}){
 return {sku,nome:o.nome??`Produto ${sku}`,descricao:o.descricao??o.nome??`Produto ${sku}`,produto_modelo:o.produto_modelo??null,cor:o.cor??null,
  categoria:o.categoria===undefined?'Celular':o.categoria,situacao:o.situacao??'Ativo',tag:o.tag===undefined?'.sp':o.tag,
  entrada:o.entrada??0,saida:o.saida??0,saldo:o.saldo??0,reserva:o.reserva??0,conferido:!!o.conferido,conferido_por:o.conferido?'harry potter':null,conferido_em:o.conferido?'2026-12-02T12:00:00-03:00':null};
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
   r=f.listaStatus===200?reply(200,f.envelope?{produtos:rows}:rows):reply(f.listaStatus,{detail:{code:'erp_fora',message:'Não foi possível ler a movimentação.'}});
  }else if(u.pathname==='/api/estoque/movimentacao/entradas')r=f.quadroStatus===200?reply(200,ENTRADAS[params.sku]||[]):reply(f.quadroStatus,{});
  else if(u.pathname==='/api/estoque/movimentacao/saidas')r=f.quadroStatus===200?reply(200,SAIDAS[params.sku]||[]):reply(f.quadroStatus,{});
  else if(u.pathname==='/api/estoque/check'&&method==='POST')r=f.checkStatus===200?reply(200,{ok:true}):reply(f.checkStatus,{detail:f.checkStatus===403?{code:f.checkCodigo||'forbidden'}:f.checkStatus===401?{code:'unauthenticated'}:'erro'});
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
;window.__movTeste={planilhas:[],baixados:[],refresh:()=>refresh(),estado:()=>({anuMenu,catalogMenu,productBarMenu,movMenu,movAtalho,movDe,movAte})};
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
 e.heads=()=>[...d.querySelectorAll('table.mov-grid thead th')].map(th=>th.textContent);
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
 assert.deepEqual([...d.querySelectorAll('#products-view-tabs [data-products-view]')].map(b=>b.textContent),['Anúncios','Produto x Anúncio','Produtos','Movimentação']);
 const antes=f.calls.length;
 await e.entrar();
 assert.equal(d.querySelector('#products-view-tabs .active').dataset.productsView,'movimentacao');
 assert.equal(d.body.dataset.productsTab,'movimentacao','a moldura escolhe a ajuda da aba por esta marca');
 // Abre em Hoje, pelo dia de Brasília (o computador está em 03/12, UTC): uma leitura, com o cookie.
 assert.deepEqual(e.leituras().map(c=>c.params),[{de:'2026-12-02',ate:'2026-12-02'}]);
 assert.equal(e.leituras()[0].credentials,'same-origin');
 assert.deepEqual(f.calls.slice(antes).map(c=>c.path).filter(p=>!p.startsWith('/api/flex/')),['/api/estoque/movimentacao'],'sem state, /api/erp-local nem /api/produto-*');
 // A barra: só a busca, os 4 filtros, Data, Layout, Excel e Atualizar; à direita, a contagem.
 const bar=d.getElementById('movimentacao-bar');
 assert.ok(bar.classList.contains('catalog-bar'));
 assert.equal(bar.querySelector('[name=query]').getAttribute('placeholder'),'Buscar por SKU ou nome...');
 assert.deepEqual([...bar.querySelectorAll(':scope > .catalog-bar-filter > button, :scope > button')].map(b=>b.textContent.trim()),['Estoque','Tags','Categoria','Situação','Data','Layout','Excel','Atualizar']);
 assert.ok(d.querySelector('[data-mov-menu=data]').classList.contains('is-filtered'),'Data: filtro sempre ligado');
 assert.ok(d.querySelector('[data-mov-atualizar]').classList.contains('catalog-bar-primary'));
 assert.equal(d.querySelectorAll('[data-mov-excel] svg').length,1,'Excel sem a seta');
 assert.equal(e.count(),'125 produtos · 0 conferidos');
 // A tabela: Descrição à esquerda e as 8 do centro; por Código, com o número na ordem.
 assert.deepEqual(e.heads(),['Descrição','Produto modelo','Cor','Código','Entrada','Saída','Saldo','Reserva','Conferido']);
 assert.deepEqual(e.skus().slice(0,6),['a001.ci','a001.pi','b001.8','b001.12','c900','f0']);
 assert.equal(e.skus()[15],'f10','f10 depois de f9');
 assert.equal(d.querySelector('table.mov-grid').style.minWidth,'1080px','220 da Descrição + 860 das colunas');
 assert.ok(d.querySelector('table.mov-grid').classList.contains('p2-list'),'o visual da lista Produtos');
 // Vazio e zero "—", menos o Saldo; a Descrição sem clique e com o nome inteiro na dica.
 assert.deepEqual([...e.row('b001.12').children].map(td=>td.textContent),['Mala B001 12','—','—','b001.12','—','—','0','—','']);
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
 await e.menu('tag');
 assert.deepEqual(opcoes(),[['.ci',true],['.pi',true],['.sp',true],['Sem tag',true]]);
 assert.deepEqual([...d.querySelectorAll('[data-mov-menu-box=tag] .catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 d.querySelector('[data-mov-menu-box=tag] .catalog-bar-options label:nth-child(3) input').click();await settle();
 assert.equal(d.querySelector('[data-mov-menu=tag]').textContent,'Tags (3)');
 assert.equal(e.count(),'5 produtos · 0 conferidos');assert.ok(d.querySelector('[data-mov-menu-box=tag]'),'o menu continua aberto');
 d.querySelector('[data-mov-nenhuma=tag]').click();await settle();
 assert.equal(e.count(),'0 produtos · 0 conferidos');assert.match(d.querySelector('table.mov-grid tbody').textContent,/Nenhum produto corresponde à pesquisa\./);
 d.querySelector('[data-mov-todas=tag]').click();await settle();
 // Estoque pelo Saldo.
 await e.menu('estoque');
 assert.deepEqual(opcoes().map(o=>o[0]),['Negativo','Positivo','Zerado']);
 for(const v of ['P','Z'])d.querySelector(`[data-mov-opcao=estoque][value=${v}]`).click();
 await settle();assert.deepEqual(e.skus(),['c900']);
 d.querySelector('[data-mov-todas=estoque]').click();await settle();
 await e.menu('categoria');assert.deepEqual(opcoes().map(o=>o[0]),['Acessórios','Celular','Mala','Sem categoria']);
 await e.menu('situacao');assert.deepEqual(opcoes().map(o=>o[0]),['Ativo']);
 // Clique fora fecha o menu.
 d.body.click();assert.equal(d.querySelector('[data-mov-menu-box]'),null);
 // Busca por SKU ou nome, enquanto digita.
 const q=d.querySelector('[data-mov-q]');q.focus();q.value='fone';q.dispatchEvent(new w.Event('input',{bubbles:true}));
 await wait(300);await settle();
 assert.deepEqual(e.skus(),['a001.ci','a001.pi']);assert.equal(d.activeElement,d.querySelector('[data-mov-q]'),'o foco fica na busca');
 // Layout: "Marcar todas · Limpar" e as 8 colunas, todas ligadas, sem "Filtrar".
 await e.menu('layout');
 const lay=d.querySelector('[data-mov-menu-box=layout]');
 assert.deepEqual([...lay.querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 assert.deepEqual([...lay.querySelectorAll('[data-mov-coluna]')].map(i=>[i.parentElement.textContent,i.checked]),
  [['Produto modelo',true],['Cor',true],['Código (SKU)',true],['Entrada',true],['Saída',true],['Saldo',true],['Reserva',true],['Conferido',true]]);
 assert.equal(lay.querySelector('.p2-layout-link'),null,'sem "Filtrar"');
 await e.change(d.querySelector('[data-mov-coluna=cor]'),false);
 assert.ok(!e.heads().includes('Cor'));assert.equal(d.querySelector('table.mov-grid').style.minWidth,'970px');
 assert.deepEqual(JSON.parse(w.localStorage.getItem('erp.produtos2.movimentacao.colunas')),{produto_modelo:true,cor:false,code:true,entrada:true,saida:true,saldo:true,reserva:true,conferido:true});
 assert.equal(w.localStorage.getItem('erp.produtos2.colunas'),null,'a chave da lista Produtos não muda');
 d.querySelector('[data-mov-colunas-limpar]').click();await settle();assert.deepEqual(e.heads(),['Descrição']);
 d.querySelector('[data-mov-colunas-todas]').click();await settle();assert.equal(e.heads().length,9);
 await e.change(d.querySelector('[data-mov-coluna=produto_modelo]'),false);
 // Excel: a lista filtrada (a busca vale), nas colunas à vista.
 d.querySelector('[data-mov-excel]').click();await settle();
 assert.deepEqual(plain(t.baixados),['movimentacao-2026-12-02.xlsx']);
 const [aba,cab,lin]=plain(t.planilhas[0]);
 assert.equal(aba,'Movimentação');
 assert.deepEqual(cab,['Descrição','Cor','Código','Entrada','Saída','Saldo','Reserva','Conferido']);
 assert.deepEqual(lin,[['Fone A001','Preto','a001.ci',0,11,423,1,'Não'],['Fone A001','Preto','a001.pi',7,4,30,0,'Não']]);
 assert.equal(e.notice(),'Planilha com 2 produtos baixada.');
});

test('M-256: o clique não vaza (nem para as outras abas, nem delas para cá); redesenho de cada minuto mantém foco, menu e quadro',async()=>{
 const e=await setup(),{d,f,t}=e;
 const barraProdutos=()=>[...d.querySelectorAll('#catalog-search > .catalog-bar-filter > button, #catalog-search > button')].map(b=>b.textContent.trim());
 const antes=barraProdutos();
 await e.entrar();
 const desde=f.calls.length;
 for(const k of ['estoque','tag','categoria','situacao','data','layout'])await e.menu(k);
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
 await e.menu('tag');
 const caixa=d.querySelector('[data-mov-opcao=tag][value=".pi"]');caixa.focus();
 const lidas=e.leituras().length;
 await t.refresh();await settle();
 assert.equal(e.leituras().length,lidas);
 assert.ok(d.querySelector('[data-mov-menu-box=tag]'),'o menu continua aberto');
 assert.ok(e.quadro(),'o quadro continua aberto');
 assert.equal(d.activeElement,d.querySelector('[data-mov-opcao=tag][value=".pi"]'),'o foco continua na caixinha');
 assert.notEqual(d.activeElement,caixa,'(é a caixinha nova do desenho novo)');
 // Escape fecha o menu e devolve o foco ao botão.
 d.activeElement.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
 assert.equal(d.querySelector('[data-mov-menu-box]'),null);assert.equal(d.activeElement,d.querySelector('[data-mov-menu=tag]'));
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

// ─── M-258: atrás do portão, o /me decide; quem não é administrador vê só a Movimentação das suas tags ───
const EU={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true}},stock_tags:['pi'],erp:false,erp_movimentacao:true};
async function setupPortao(me,{hash='products',status}={}){
 const pagina=html.replace('<body>','<body data-erp-portao="1" class="embedded">');
 const dom=new JSDOM(pagina,{url:`http://127.0.0.1:8765/erp?embed=1#${hash}`,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake();f.me=me;if(status!==undefined)f.meStatus=status;
 w.Date=class extends w.Date{constructor(...a){if(a.length)super(...a);else super(Date.parse(f.agora));}static now(){return Date.parse(f.agora);}};
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(code+`
;window.__nivel={nivel:()=>erpNivel,barrados:()=>erpBarrados.slice()};`);
 await settle(12);
 const e={dom,w,d,f,n:w.__nivel};
 e.caminhos=()=>f.calls.map(c=>c.path);
 e.abas=()=>[...d.querySelectorAll('#products-view-tabs [role=tab]')].map(b=>b.textContent);
 e.heads=()=>[...d.querySelectorAll('table.mov-grid thead th')].map(th=>th.textContent);
 e.row=sku=>d.querySelector(`table.mov-grid tr[data-mov-row="${sku}"]`);
 e.cell=(sku,head)=>e.row(sku).children[e.heads().indexOf(head)];
 e.count=()=>d.querySelector('[data-mov-count]').textContent;
 return e;
}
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
 // "mala" sozinha: pelo nome.
 const m=await setupPortao({...EU,stock_tags:['mala']});
 assert.equal(m.d.querySelector('[data-mov-tag-fixa]').textContent,'Tags: mala');
});

test('M-258 item 8: sem "editar", o Conferido mostra a marca e fica travado (nada é gravado)',async()=>{
 const e=await setupPortao({...EU,permissions:{controle_estoque:{view:true,edit:false}}}),{d,f,w}=e;
 const caixa=d.querySelector('[data-mov-conferir="a001.pi"]');
 assert.ok(caixa.disabled);assert.equal(caixa.getAttribute('title'),'Sem permissão para conferir');
 caixa.disabled=false;caixa.checked=true;caixa.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();
 assert.equal(f.calls.filter(c=>c.path==='/api/estoque/check').length,0);
 assert.ok(!d.querySelector('[data-mov-conferir="a001.pi"]').checked);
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
 assert.deepEqual([...adm.d.querySelectorAll('#products-view-tabs [data-products-view]')].map(b=>b.textContent),['Anúncios','Produto x Anúncio','Produtos','Movimentação']);
 assert.match(adm.d.getElementById('title').textContent,/^Produtos/);
 assert.equal(adm.n.barrados().length,0);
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

test('M-258 item 9: o ✓ também mostra que o acesso acabou (401; 403 de suspenso, sem tag, tag de fora); sem "editar" (forbidden) só avisa',async()=>{
 const marcar=async(e,sku)=>{const c=e.d.querySelector(`[data-mov-conferir="${sku}"]`);c.checked=true;c.dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle();};
 for(const [status,codigo] of [[401,null],[403,'not_active'],[403,'no_stock_tag'],[403,'tag_not_allowed']]){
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
