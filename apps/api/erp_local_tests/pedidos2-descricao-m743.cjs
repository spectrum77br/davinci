// M-743 (10/12/2026, prévia aprovada pelo dono): em Pedidos › Pedidos a coluna "Produtos" passa a se chamar
// "Descrição" (cabeçalho, Layout e Excel; a chave segue 'produtos') e mostra a Descrição do produto no cadastro
// (Estoque › Produtos, o nome da linha da tabela de preços). Quem acha pelo número (o código sem o armazém do
// fim, só as tags de Cadastros: dg010 acha dg010.ci; o kit pelo kit) é o servidor, que manda `descricao` em cada
// item (test_pedidos_descricao_m743.py); a tela usa essa e só completa pelo código exato do cadastro carregado,
// nunca tirando o fim do código (.us não é armazém). Sem nada, o título do anúncio, como antes. A dica diz "Anúncio: <título> (código)" e, no kit, as peças. A busca acha também pela Descrição: é do
// servidor (test_store_sales_lista.py::test_m743_a_busca_acha_pela_descricao_do_cadastro); o Excel,
// test_store_sales_excel.py. As telas de verdade (index.html) num navegador de mentira (jsdom), como pedidos2.cjs.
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
// M-792 (11/12/2026): a porta da tela abre na subaba de ENTRADA (o Gerente; sem ele, a 1ª que a pessoa vê: aqui, o ERP
// aberto sozinho, a Manutenção). Os testes deste arquivo partem da subaba Pedidos, como se a pessoa tivesse clicado
// nela (a entrada tem os testes dela em pedidos2-subabas-reembolso-m693.cjs e gerente-m724.cjs).
const codeNaPedidos=code.replace("let pvSubaba=null;","let pvSubaba='pedidos';");
assert.notEqual(codeNaPedidos,code,'pedidos2.js: a subaba nasce null (ainda não decidida)');
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=8)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const {fake,VENDAS,plain}=require('./pedidos2_dubles.cjs');
const ORIGEM='http://127.0.0.1:8765';

const OUKITEL='Oukitel Wp60 Celular Robusto 5g 8gb+256gb, Tela 7,2 Hd+ 120hz';
const produto=(sku,name,o={})=>({sku,name,kind:o.components?'kit':'simple',components:o.components||[],balances:[{deposit_id:'geral',available:5}],details:{status:o.status||'active'}});
// O cadastro: o número em vários armazéns (o inativo não ganha do ativo), o kit e o simples do mesmo número,
// e um código excluído (não conta).
const CADASTRO=[
 produto('dg010.sp','Descrição velha do inativo',{status:'inactive'}),produto('dg010.ci','Uranyx WP60 5G 24.256'),
 produto('b051.24','Mala ABS 24'),
 produto('dg086.ci','Uranyx F112 Pro 5G 24.256'),produto('a001.ci','Uranyx Fone com fio'),
 produto('dg086.ci+a001.ci','Uranyx F112 Pro 5G 24.256 + Fone',{components:[{sku:'dg086.ci',quantity:'1'},{sku:'a001.ci',quantity:'1'}]}),
 produto('x999.ci','Excluído',{status:'deleted'}),
];
const item=(sku,nome,o={})=>({sku,nome,quantidade:o.quantidade||'1',categoria:'',tag:'',kit:!!o.componentes,componentes:o.componentes||[],...(o.descricao!==undefined?{descricao:o.descricao}:{})});
const venda=(n,itens)=>({...plain(VENDAS[0]),number:`MP${n}`,bling_number:String(n),skus:itens.map(i=>i.sku),bling_skus:itens.map(i=>i.sku),itens});
const VENDAS_M743=[
 venda(313759,[item('dg010',OUKITEL,{descricao:'Uranyx WP60 5G 24.256'})]),
 venda(313734,[item('dg086','Celular F112 Pro',{quantidade:'2',descricao:'Uranyx F112 Pro 5G 24.256'}),item('a001','Fone com fio P2',{descricao:'Uranyx Fone com fio'})]),
 venda(313800,[item('dg086+a001','Kit F112 + Fone',{descricao:'Uranyx F112 Pro 5G 24.256 + Fone',componentes:[{sku:'dg086.ci',nome:'Uranyx F112 Pro 5G 24.256',quantidade:'1',por_kit:'1',categoria:'',tag:'.ci'},{sku:'a001.ci',nome:'Uranyx Fone com fio',quantidade:'1',por_kit:'1',categoria:'',tag:'.ci'}]})]),
 venda(313801,[item('b051.24','Mala de Bordo ABS 24 Polegadas')]),
 venda(313802,[item('zz123','Produto sem cadastro XYZ')]),
 venda(313803,[item('x999','Título do anúncio do excluído')]),
 // A lista do servidor já traz a Descrição do registro do item (`descricao`): vale primeiro (quem só consulta não lê o cadastro).
 venda(313804,[item('zz777','Título do anúncio Z',{descricao:'Descrição do registro (servidor)'})]),
 // O usado (.us, fim fora da lista de Cadastros) sem descrição do servidor: a tela não tira o fim e não acha o
 // dg010.ci do cadastro (o novo); fica o título do anúncio.
 venda(313805,[item('dg010.us','Celular usado WP60 vitrine',{descricao:''})]),
];

async function setup(opts={}){
 const dom=new JSDOM(html,{url:`${ORIGEM}/erp?embed=1#orders/store`,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake(opts);
 f.vendas=plain(VENDAS_M743);f.total=VENDAS_M743.length;f.state.products=plain(opts.produtos||CADASTRO);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 // O cadastro relido (outro state), só para o 2º teste: os `let` das telas ficam dentro deste eval.
 w.eval(codeNaPedidos+';window.__m743={reler:fn=>{state={...state,products:fn(state.products)};}};');
 await settle();
 const e={dom,w,d,f};
 e.lists=()=>f.calls.filter(c=>c.path==='/api/erp-local/store-sales/lista');
 e.headers=()=>[...d.querySelectorAll('table.pv-grid thead th:not(.pv-resto)')].map(th=>th.textContent.trim());
 e.row=n=>[...d.querySelectorAll('tr[data-pv-row]')].find(tr=>tr.dataset.pvRow.endsWith('|MP'+n));
 e.cell=(n,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return e.row(n).children[i];};
 e.linhas=(n,label='Descrição')=>[...e.cell(n,label).querySelectorAll('.pv-linha')].map(l=>[l.textContent,l.title]);
 // Todas as colunas à vista (Layout › Marcar todas), como o pedidos2.cjs; o menu fica aberto para conferir.
 d.querySelector('[data-pv-menu="layout"]').click();await settle();d.querySelector('[data-pv-layout-all]').click();await settle();await settle();
 return e;
}

test('M-743: the column is "Descrição" (header and Layout; the key stays "produtos"); each item shows the Descrição the server found (by the record or the number) and, without it, the one of the exact code in the loaded registry, never cutting the end of the code (.us); the tip says "Anúncio: <title> (code)" and the kit parts',async()=>{
 const e=await setup(),d=e.d;
 assert.ok(e.headers().includes('Descrição'),'cabeçalho: '+e.headers().join(','));assert.ok(!e.headers().includes('Produtos'));
 assert.ok(e.headers().includes('Produtos categoria'),'as outras colunas ficam como estão');
 // dg010: a Descrição que o servidor achou pelo número (dg010.ci).
 assert.deepEqual(e.linhas(313759),[['Uranyx WP60 5G 24.256',`Anúncio: ${OUKITEL} (dg010)`]]);
 // Dois itens, um embaixo do outro, com o "2× " na frente.
 assert.deepEqual(e.linhas(313734),[['2× Uranyx F112 Pro 5G 24.256','Anúncio: 2× Celular F112 Pro (dg086)'],['Uranyx Fone com fio','Anúncio: Fone com fio P2 (a001)']]);
 // O kit: a Descrição do kit no cadastro; a dica com as peças, como antes.
 assert.deepEqual(e.linhas(313800),[['Uranyx F112 Pro 5G 24.256 + Fone','Anúncio: Kit F112 + Fone (dg086+a001) — Uranyx F112 Pro 5G 24.256 (dg086.ci) · Uranyx Fone com fio (a001.ci)']]);
 // Sem descrição do servidor, o código igual ao do cadastro carregado (mala sem armazém).
 assert.deepEqual(e.linhas(313801),[['Mala ABS 24','Anúncio: Mala de Bordo ABS 24 Polegadas (b051.24)']]);
 // Sem produto no cadastro (ou só excluído): o título do anúncio, como antes, nunca vazio.
 assert.deepEqual(e.linhas(313802),[['Produto sem cadastro XYZ','Anúncio: Produto sem cadastro XYZ (zz123)']]);
 assert.deepEqual(e.linhas(313803),[['Título do anúncio do excluído','Anúncio: Título do anúncio do excluído (x999)']]);
 assert.deepEqual(e.linhas(313804),[['Descrição do registro (servidor)','Anúncio: Título do anúncio Z (zz777)']]);
 assert.deepEqual(e.linhas(313805),[['Celular usado WP60 vitrine','Anúncio: Celular usado WP60 vitrine (dg010.us)']]);
 // O Código segue com a dica de antes (sem "Anúncio:").
 assert.equal(e.cell(313759,'Código').querySelector('.pv-linha').title,`${OUKITEL} (dg010)`);
 // A célula segue com o texto inteiro (desc-inteira), como a M-658.
 assert.ok(e.cell(313759,'Descrição').classList.contains('desc-inteira'));
 // Layout: "Descrição" na lista de colunas; a chave guardada continua 'produtos'.
 const box=d.querySelector('[data-pv-menu-box="layout"]')||(d.querySelector('[data-pv-menu="layout"]').click(),d.querySelector('[data-pv-menu-box="layout"]'));
 assert.match(box.textContent,/Descrição/);assert.doesNotMatch(box.textContent.replace(/Produtos (categoria|condições)/g,''),/Produtos/);
 assert.match(fs.readFileSync(path.join(assets,'pedidos2.js'),'utf8'),/\['produtos','Descrição',300,/);
 // Nenhum texto de tela cita o Bling.
 assert.doesNotMatch(e.cell(313759,'Descrição').outerHTML,/Bling/i);
});

test('M-743: the search box sends the words to the server as before (the server finds by the Descrição and by the title); a registry read later (another state) changes the text without reloading the list',async()=>{
 const e=await setup(),d=e.d,antes=e.lists().length;
 const caixa=d.querySelector('#pv-bar input[name="query"]');
 caixa.value='WP60 5G';caixa.dispatchEvent(new e.w.Event('input',{bubbles:true}));await wait(300);await settle();
 assert.equal(e.lists().length,antes+1);assert.equal(e.lists().at(-1).body.q,'WP60 5G');
 // Outro cadastro lido (o state novo): a Descrição muda na próxima pintura, pelo cadastro novo.
 const nova=ps=>ps.map(p=>p.sku==='b051.24'?{...p,name:'Mala ABS 24 (nova)'}:p);
 e.f.state.products=nova(e.f.state.products);e.w.__m743.reler(nova);
 const caixa2=d.querySelector('#pv-bar input[name="query"]');caixa2.value='';caixa2.dispatchEvent(new e.w.Event('input',{bubbles:true}));await wait(300);await settle();
 assert.equal(e.lists().length,antes+2,'a lista lida de novo');
 assert.equal(e.linhas(313801)[0][0],'Mala ABS 24 (nova)');
});
