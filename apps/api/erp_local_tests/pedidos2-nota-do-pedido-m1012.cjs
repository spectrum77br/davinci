// M-1012 (17/12/2026, Prévia 177) — Pedidos › Pedidos: a ficha do pedido (aba Pedido) mostra a nota do pedido no DaVinci,
// lida em GET /api/pedidos-venda/{n}/nota com a conta da venda (`loja`), num grupo "Nota do pedido" depois de
// "Dados adicionais". Só aparece com linha: vazia, erro ou sem acesso não mostram nada (a ficha fica como hoje).
// Com as telas de verdade do ERP (os arquivos na ordem do index.html) num navegador de mentira (jsdom), como o
// pedidos2.cjs. Nada sai daqui: o fetch dublê (pedidos2_dubles.cjs) responde. Quem grava e lê a nota é do servidor
// (tests/test_pedido_nota.py e tests/test_pedido_alteracoes.py).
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
const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8');
// M-792: a porta da tela abre na subaba de entrada; os testes daqui são da lista: começam na subaba Pedidos.
const codeNaPedidos=code.replace("let pvSubaba=null;","let pvSubaba='pedidos';");
if(codeNaPedidos===code)throw new Error('pedidos2.js: a subaba nasce null (ainda não decidida)');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=12)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {VENDAS,fake}=require('./pedidos2_dubles.cjs');

const KIT='2000016301250687',BLING='310854',NOTA=`/api/pedidos-venda/${BLING}/nota`;
const ANTES=['Dados do cliente','Endereço de entrega','Transportador','Detalhes da venda','Dados adicionais'];

async function setup(prepara){
 const dom=new JSDOM(html.replace('</head>',`<style>${css}</style></head>`),{url:'http://127.0.0.1:8765/erp?embed=1#orders/store',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const f=fake({});prepara?.(f);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};w.HTMLAnchorElement.prototype.click=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(codeNaPedidos);await settle();
 const e={w,d,f};
 e.calls=p=>f.calls.filter(c=>c.path===p);
 e.panel=()=>d.getElementById('pv-painel');
 e.abaPainel=id=>d.getElementById(`pv-aba-painel-${id}`);
 e.titulos=()=>[...e.abaPainel('pedido').querySelectorAll('.pv-grupo-titulo')].map(h=>h.textContent);
 e.grupo=()=>e.abaPainel('pedido').querySelector('[data-pv-nota-pedido]');
 e.abrir=async(n=KIT)=>{
  const tr=[...d.querySelectorAll('tr[data-pv-row]')].find(x=>x.dataset.pvRow.endsWith('|'+n));
  assert.ok(tr,'a linha '+n);tr.querySelector('.pv-numero [data-pv-resumo]').click();await settle(20);
 };
 return e;
}

test('M-1012: com linhas, o grupo "Nota do pedido" vem depois de Dados adicionais, a mais nova em cima, uma por linha; lida uma vez, com a conta da venda',async()=>{
 const linhas=['17/12 - Trocado o b115 pelo b112 a pedido do cliente','16/12 - Margem DaVinci: brinde <b>fone</b>'];
 const e=await setup(f=>{f.nota[BLING]=linhas;});
 await e.abrir();
 assert.deepEqual(e.titulos(),[...ANTES,'Nota do pedido']);
 const g=e.grupo();assert.equal(g,e.abaPainel('pedido').lastElementChild,'o último grupo da aba Pedido');
 const p=g.querySelector('.pv-nota-pedido');
 assert.equal(p.textContent,linhas.join('\n'),'o texto como veio (o < vira texto, não HTML)');
 assert.equal(p.querySelector('b'),null);
 assert.equal(e.w.getComputedStyle(p).whiteSpace,'pre-line','uma linha por linha');
 assert.doesNotMatch(g.textContent,/bling/i);
 // Lida uma vez, ao abrir, com a conta da venda (a mesma do Cupom).
 const lidas=e.calls(NOTA);assert.equal(lidas.length,1);
 assert.deepEqual(lidas[0].params,{loja:VENDAS.find(v=>v.number===KIT).store_id});assert.equal(lidas[0].method,'GET');
 // As outras abas não ganham nada.
 assert.equal(e.abaPainel('produto').querySelector('[data-pv-nota-pedido]'),null);
 // Fechar e abrir de novo lê de novo (outra ficha).
 e.panel().querySelector('#pv-painel-fechar').click();await settle();assert.equal(e.panel(),null);
 await e.abrir();assert.equal(e.calls(NOTA).length,2);assert.deepEqual(e.titulos(),[...ANTES,'Nota do pedido']);
});

test('M-1012: sem linha (vazia ou só espaços), a ficha fica como hoje',async()=>{
 for(const linhas of [[],['','   '],null,'texto solto']){
  const e=await setup(f=>{f.nota[BLING]=linhas;});
  await e.abrir();
  assert.deepEqual(e.titulos(),ANTES,JSON.stringify(linhas));assert.equal(e.grupo(),null);
  assert.equal(e.calls(NOTA).length,1);
 }
});

test('M-1012: erro ou sem acesso (403, 404, 500, resposta torta) não mostram nada nem aviso; o resto da ficha abre como hoje',async()=>{
 for(const resp of [[403,{detail:'Sem acesso.'}],[404,{detail:{code:'pedido_nao_encontrado'}}],[500,{}],[200,{numero:BLING}],[200,'x']]){
  const e=await setup(f=>{f.notaResp=resp;});
  await e.abrir();
  assert.deepEqual(e.titulos(),ANTES,JSON.stringify(resp));assert.equal(e.grupo(),null);
  assert.doesNotMatch(e.abaPainel('pedido').textContent,/nota do pedido/i);
  assert.equal(e.d.getElementById('notice').textContent.trim(),'',JSON.stringify(resp));
 }
});

test('M-1012: a nota que chega depois das outras leituras aparece sem trocar a aba aberta',async()=>{
 const e=await setup(f=>{f.nota[BLING]=['17/12 - Cliente pediu a nota de novo'];f.hold(NOTA);});
 await e.abrir();
 assert.deepEqual(e.titulos(),ANTES,'ainda sem a nota');
 e.panel().querySelector('[data-pv-aba="produto"]').click();
 e.f.release(NOTA);await settle(20);
 assert.equal(e.abaPainel('pedido').hidden,true,'a aba Produto continua aberta');
 assert.deepEqual(e.titulos(),[...ANTES,'Nota do pedido']);
});

test('M-1012: a venda sem número do pedido não lê a nota',async()=>{
 const e=await setup(f=>{for(const v of f.vendas)if(v.number===KIT)v.bling_number='';});
 await e.abrir();
 assert.equal(e.f.calls.filter(c=>/\/nota$/.test(c.path)).length,0);
 assert.equal(e.grupo(),null);
});
