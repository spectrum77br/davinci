// M-970 (16/12/2026, aprovada pelo dono) — Pedidos › Pedidos: a coluna Conta, a dica "Plataforma · conta", o filtro
// Contas e o Excel mostram o nome da conta no Cadastros › Contas (`conta`, que o servidor acha), não mais o da integração
// ou da loja (`store`). Com as telas de verdade do ERP (os arquivos na ordem do index.html) num navegador de mentira
// (jsdom), como o pedidos2.cjs. Nada sai daqui: o fetch dublê (pedidos2_dubles.cjs) responde a lista. Qual é a conta de
// cada pedido, e as duas lojas que viram uma opção, são do servidor (test_pedidos_conta_m970.py).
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
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=12)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {VENDAS,fake}=require('./pedidos2_dubles.cjs');
const LISTA='/api/erp-local/store-sales/lista',EXCEL='/api/erp-local/store-sales/excel',CONSULTA='/api/pedidos-consulta/lista';
const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>JSON.parse(JSON.stringify(data)),blob:async()=>new Blob(['x'])});
const EU={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{erp_pedidos:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,colunas:{}};

const ATLAS='8355795c-10b9-4efa-a75f-c63c4a5c8f30',FIORE='f38bb655-b927-42ab-b109-b80e0e9d6616',FIOREE='206368117',TEMU='206288707',SEM='205018889';
const venda=(number,channel,store_id,store,plataforma,conta)=>({...JSON.parse(JSON.stringify(VENDAS[0])),number,channel,store_id,store,plataforma,bling_number:'',...(conta===undefined?{}:{conta})});
const LINHAS=[
 venda('PO-1','temu',TEMU,'Temu Eron','Temu','eron'),
 venda('S-ATLAS','shopee',ATLAS,'Atlas','Shopee','jlas'),
 venda('2001','ml',FIORE,'fiore','ML','fiore'),
 venda('2002','ml',FIOREE,'ML Fioree','ML','fiore'),
 venda('S-KFA','shopee',SEM,'Shopee KFA.','Shopee','Shopee KFA.'),
];
const opcao=(channel,store_id,nome,plataforma,lojas)=>({channel,store_id,nome,plataforma,equipe:'1',...(lojas?{lojas}:{})});
const comContas=contas=>({plataformas:[{id:'ml',nome:'ML'},{id:'shopee',nome:'Shopee'},{id:'temu',nome:'Temu'}],contas,equipes:['1'],situacoes:[{id:6,nome:'Em aberto'}],categorias:[],tags:[]});
// Fora de ordem de propósito: a tela também põe em A–Z dentro de cada plataforma.
const JUNTAS=comContas([opcao('temu',TEMU,'eron','Temu',[TEMU]),opcao('shopee',SEM,'Shopee KFA.','Shopee',[SEM]),opcao('shopee',ATLAS,'jlas','Shopee',[ATLAS]),opcao('ml',FIOREE,'fiore','ML',[FIOREE,FIORE]),opcao('ml','i-atlas','atlas','ML',['i-atlas'])]);
// O servidor de antes: uma opção por loja, com o nome da loja e sem `lojas`.
const SOLTAS=comContas([opcao('ml',FIORE,'fiore','ML'),opcao('ml',FIOREE,'ML Fioree','ML'),opcao('shopee',ATLAS,'Atlas','Shopee'),opcao('shopee',SEM,'Shopee KFA.','Shopee'),opcao('temu',TEMU,'Temu Eron','Temu')]);

async function setup({consulta=false,vendas=LINHAS,opcoes=JUNTAS}={}){
 const dom=new JSDOM(consulta?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html,{url:'http://127.0.0.1:8765/erp?embed=1#orders/store',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const rotas=({u,body,f})=>{
  if(!consulta)return null;
  if(u.pathname==='/api/auth/me')return resposta(200,EU);
  return u.pathname===CONSULTA?resposta(200,{items:f.vendas,total:f.vendas.length,offset:body.offset,limit:body.limit,situations:{6:'Em aberto'},opcoes:f.opcoes}):null;
 };
 const f=fake({rotas});f.vendas=JSON.parse(JSON.stringify(vendas));f.total=f.vendas.length;f.opcoes=opcoes;
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};w.HTMLAnchorElement.prototype.click=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(codeNaPedidos);await settle();
 const e={w,d,f};
 e.calls=p=>f.calls.filter(c=>c.path===p);
 e.pedido=()=>e.calls(consulta?CONSULTA:LISTA).at(-1).body;
 e.celula=n=>{
  const tr=[...d.querySelectorAll('tr[data-pv-row]')].find(x=>x.dataset.pvRow.endsWith('|'+n));
  const i=[...d.querySelectorAll('table.pv-grid thead th:not(.pv-resto)')].findIndex(th=>th.textContent.trim()==='Conta');
  assert.ok(tr&&i>=0,`a linha ${n} e a coluna Conta`);return tr.children[i];
 };
 e.coluna=()=>f.vendas.map(v=>[v.number,e.celula(v.number).textContent,e.celula(v.number).title]);
 e.botao=()=>d.querySelector('[data-pv-menu="conta"]');
 e.menu=()=>{if(!d.querySelector('[data-pv-menu-box="conta"]'))e.botao().click();return d.querySelector('[data-pv-menu-box="conta"]');};
 // O menu como se lê: o nome da plataforma e, dentro dela, as contas.
 e.lido=()=>[...e.menu().querySelectorAll('.pv-menu-grupo, label:not(.lst-menu-search)')].map(x=>x.matches('label')?x.textContent:`[${x.textContent}]`);
 e.marcadas=()=>[...e.menu().querySelectorAll('[data-pv-option="conta"]:checked')].map(i=>i.closest('label').textContent);
 e.marca=async(nome,on=true)=>{const i=[...e.menu().querySelectorAll('[data-pv-option="conta"]')].find(x=>x.closest('label').textContent===nome);assert.ok(i,'a opção '+nome);i.checked=on;i.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();};
 e.atualizar=async()=>{d.querySelector('[data-pv-refresh]').click();await settle(20);};
 e.busca=q=>{const i=e.menu().querySelector('[data-pv-contas-q]');i.value=q;i.dispatchEvent(new w.Event('input',{bubbles:true}));};
 e.excel=async()=>{d.querySelector('[data-pv-excel]').click();await settle(20);return e.calls(EXCEL).at(-1).body;};
 return e;
}

test('M-970: a coluna Conta e a dica mostram o nome do Cadastros › Contas; sem conta que case, o nome de hoje',async()=>{
 const e=await setup();
 assert.deepEqual(e.coluna(),[
  ['PO-1','eron','Temu · eron'],
  ['S-ATLAS','jlas','Shopee · jlas'],
  ['2001','fiore','ML · fiore'],
  ['2002','fiore','ML · fiore'],
  ['S-KFA','Shopee KFA.','Shopee · Shopee KFA.'],
 ]);
 assert.doesNotMatch(e.d.querySelector('table.pv-grid').innerHTML,/Temu Eron|Atlas|Fioree/,'o nome antigo não fica nem na dica');
});

test('M-970: a lista de um servidor de antes (sem `conta`) mostra o nome de sempre; sem nome nenhum, "—"',async()=>{
 const vendas=[venda('PO-1','temu',TEMU,'Temu Eron','Temu'),venda('X','ml','x','','ML')];
 const e=await setup({vendas,opcoes:SOLTAS});
 assert.deepEqual(e.coluna(),[['PO-1','Temu Eron','Temu · Temu Eron'],['X','—','ML · ']]);
 assert.deepEqual(e.lido(),['[ML]','fiore','ML Fioree','[Shopee]','Atlas','Shopee KFA.','[Temu]','Temu Eron']);
});

test('M-970: o nome da conta entra na tela como texto, nunca como código',async()=>{
 const e=await setup({vendas:[venda('1','ml','i1','x','ML','<img src=x onerror=1>"')]});
 assert.equal(e.celula('1').textContent,'<img src=x onerror=1>"');assert.equal(e.celula('1').querySelector('img'),null);assert.equal(e.celula('1').title,'ML · <img src=x onerror=1>"');
});

test('M-970: o filtro Contas tem os nomes do Cadastros em A–Z dentro de cada plataforma, uma opção por conta, e a busca do menu acha pelo nome novo',async()=>{
 const e=await setup();
 assert.deepEqual(e.lido(),['[ML]','atlas','fiore','[Shopee]','jlas','Shopee KFA.','[Temu]','eron']);
 e.busca('jla');assert.deepEqual(e.lido(),['[Shopee]','jlas']);
 e.busca('');await e.marca('fiore');
 assert.deepEqual(e.pedido().contas,[{channel:'ml',store_id:FIOREE}],'uma loja da conta: o servidor traz as duas');
 assert.equal(e.botao().textContent.trim(),'Contas (1)');assert.deepEqual(e.marcadas(),['fiore']);
 await e.marca('jlas');assert.deepEqual(e.pedido().contas,[{channel:'ml',store_id:FIOREE},{channel:'shopee',store_id:ATLAS}]);
 // Todas marcadas = sem filtro, como antes.
 e.menu().querySelector('[data-pv-all="conta"]').click();await settle();
 assert.equal(e.pedido().contas,undefined);assert.equal(e.botao().textContent.trim(),'Contas');
});

test('M-970: a conta marcada antes da junção ("ML Fioree") passa a ser a opção "fiore": continua marcada e filtrando, e o Limpar a tira',async()=>{
 const e=await setup({opcoes:SOLTAS});
 await e.marca('fiore');await e.marca('ML Fioree');await e.marca('Atlas');
 assert.equal(e.botao().textContent.trim(),'Contas (3)');
 // As opções novas chegam (o Atualizar e a leitura de cada minuto); a opção da conta é a da outra loja.
 e.f.opcoes=comContas([opcao('ml',FIORE,'fiore','ML',[FIORE,FIOREE]),opcao('ml','i-atlas','atlas','ML',['i-atlas']),...JUNTAS.contas.slice(0,3)]);
 await e.atualizar();
 assert.deepEqual(e.marcadas(),['fiore','jlas']);assert.equal(e.botao().textContent.trim(),'Contas (2)');
 assert.ok(e.botao().classList.contains('is-filtered'));
 await e.atualizar();
 assert.deepEqual(e.pedido().contas,[{channel:'ml',store_id:FIORE},{channel:'shopee',store_id:ATLAS}]);
 // A primeira loja da conta muda (a lista da pessoa mudou): a marca acompanha.
 e.f.opcoes=JUNTAS;await e.atualizar();
 assert.deepEqual(e.marcadas(),['fiore','jlas']);
 e.menu().querySelector('[data-pv-none="conta"]').click();await settle();
 assert.equal(e.pedido().contas,undefined);assert.deepEqual(e.marcadas(),[]);assert.equal(e.botao().textContent.trim(),'Contas');
});

test('M-970: o Excel pede a coluna Conta com o mesmo filtro; os marcados seguem pela loja do pedido',async()=>{
 const e=await setup();
 await e.marca('fiore');
 let corpo=await e.excel();
 assert.deepEqual(corpo.contas,[{channel:'ml',store_id:FIOREE}]);assert.ok(corpo.colunas.includes('conta'));
 const caixa=[...e.d.querySelectorAll('tr[data-pv-row]')].find(x=>x.dataset.pvRow===`ml|${FIORE}|2001`).querySelector('input[type=checkbox]');
 caixa.checked=true;caixa.dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle();
 corpo=await e.excel();
 assert.deepEqual(corpo.marcados,[{channel:'ml',store_id:FIORE,number:'2001'}]);
});

test('M-970: quem só consulta (os grupos) vê os mesmos nomes na coluna e no filtro',async()=>{
 const e=await setup({consulta:true});
 assert.equal(e.calls(LISTA).length,0,'lê pela rota da consulta');
 assert.deepEqual(e.coluna().map(c=>c[1]),['eron','jlas','fiore','fiore','Shopee KFA.']);
 assert.deepEqual(e.lido(),['[ML]','atlas','fiore','[Shopee]','jlas','Shopee KFA.','[Temu]','eron']);
 await e.marca('eron');assert.deepEqual(e.pedido().contas,[{channel:'temu',store_id:TEMU}]);
});
