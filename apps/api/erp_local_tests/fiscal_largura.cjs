// M-533 revisão (06/12/2026): a aba Fiscal da ficha MEDIDA num Chrome de verdade. O ui.cjs confere o CSS calculado no
// jsdom (overflow, "…", nowrap), que não mede nada: lá a caixa da Origem fiscal "cortava com …" e aqui, no Chrome, ela
// crescia até caber a frase inteira (862px numa célula de 430px a 1366px), saía da coluna e ficava por cima do NCM e
// da DUIMP padrão (o clique no NCM abria o menu da Origem).
// Como: a ficha é desenhada com as telas de verdade do ERP (os arquivos na ordem do index.html) num navegador de
// mentira (jsdom), com o fetch dublê do DaVinci (GET /api/produto-regras/{sku} com a origem, o NCM e a DUIMP padrão);
// o HTML resultante, sem os scripts e com o CSS de verdade (style.css, bling-layout.css, product-movement.css), vai
// para o Google Chrome sem janela (Playwright do apps/web, canal "chrome"), que mede de verdade. Nada sai daqui.
// Sem o Chrome ou o Playwright na máquina, os testes daqui ficam pulados (com o motivo).
const {test,after,afterEach}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {createRequire}=require('node:module');
const {randomUUID}=require('node:crypto');
const webRequire=createRequire(path.resolve(__dirname,'../../web/package.json'));
const {JSDOM}=webRequire('jsdom');
const assets=path.resolve(__dirname,'../app/erp_local/static');
const html=fs.readFileSync(path.join(assets,'index.html'),'utf8');
const code=[...html.matchAll(/<script src="\/assets\/([^"]+)"/g)].map(m=>fs.readFileSync(path.join(assets,m[1]),'utf8')).join('\n');
const estilos=[...html.matchAll(/<link rel="stylesheet" href="\/assets\/([^"]+)">/g)].map(m=>fs.readFileSync(path.join(assets,m[1]),'utf8'));
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=16)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};

// As 9 de Cadastros › Origem fiscal (M-532), como o servidor escreve.
const ORIGENS=[
 'Nacional, exceto as indicadas nos códigos 3, 4, 5 e 8',
 'Estrangeira - Importação direta, exceto a indicada no código 6',
 'Estrangeira - Adquirida no mercado interno, exceto a indicada no código 7',
 'Nacional, mercadoria ou bem com Conteúdo de Importação superior a 40% e inferior ou igual a 70%',
 'Nacional, cuja produção tenha sido feita em conformidade com os processos produtivos básicos de que tratam as legislações citadas nos Ajustes',
 'Nacional, mercadoria ou bem com Conteúdo de Importação inferior ou igual a 40%',
 'Estrangeira - Importação direta, sem similar nacional, constante em lista da CAMEX',
 'Estrangeira - Adquirida no mercado interno, sem similar nacional, constante em lista da CAMEX',
 'Nacional, mercadoria ou bem com Conteúdo de Importação superior a 70%',
];
const texto=c=>`${c} - ${ORIGENS[c]}`;
const DUIMP='produto importado duimp 26BR0001329175-1 e 26BR0001193241-5';

// A ficha do dg108.sp (o exemplo do pedido) na aba Fiscal com a origem `c`; `menu`: com o menu da Origem aberto.
async function fichaFiscal(c,{menu=false}={}){
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/erp#products',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const produto={sku:'dg108.sp',name:'Uranyx C17 16.128 - Azul',kind:'simple',position:1,components:[],price:'1',cost_price:'700.0000',balances:[{depot:'geral',in_total:true,physical:'1',reserved:'0',available:'1'}],details:{version:1,status:'active'},category:{id:'c1'}};
 const state={products:[produto],categories:[{id:'c1',name:'Celular',path:'Celular',status:'active'}],deposits:[{id:'geral',name:'Geral'}],orders:[],purchases:[],movements:[],events:[],accounts:[]};
 const regras={sku:'dg108.sp',sku_base:'dg108',pode_editar:true,ncm:'85171300',duimp_padrao:DUIMP,origem_fiscal:String(c),origem_fiscal_texto:texto(c)};
 w.fetch=async url=>{
  const u=String(url).split('?')[0],ok=b=>({ok:true,status:200,headers:{get:()=>''},json:async()=>structuredClone(b)});
  if(u==='/api/erp-local/state')return ok(state);
  if(u==='/api/origens-fiscais')return ok({origens:ORIGENS.map((t,i)=>({codigo:String(i),descricao:t,texto:texto(i)})),total:9,pode_editar:true});
  if(u==='/api/produto-regras/dg108.sp')return ok(regras);
  return {ok:false,status:503,json:async()=>({})};
 };
 w.eval(code+'\n;window.__erp=code=>eval(code);');await settle();
 w.__erp('productEditOpen("dg108.sp")');await settle();
 d.querySelector('[data-product-edit-tab=fiscal]').click();await settle();
 if(menu){d.querySelector('[data-p2-menu=origem_fiscal]').click();await settle();}
 const caixa=d.querySelector('[data-p2-menu=origem_fiscal]');
 assert.equal(caixa?.textContent,texto(c),'a ficha desenhou a origem');
 assert.equal(!!d.querySelector('[data-p2-menu-box=origem_fiscal]'),menu);
 // O HTML desenhado, sem os scripts e com o CSS de verdade no lugar dos <link>; sem a abertura (a animação do ERP
 // sozinho, que some 1,3 s depois de carregar: app.js, openingDone).
 const raiz=d.documentElement.cloneNode(true);
 for(const el of raiz.querySelectorAll('script,link[rel=stylesheet],#abertura'))el.remove();
 for(const css of estilos){const s=d.createElement('style');s.textContent=css;raiz.querySelector('head').append(s);}
 return '<!doctype html>'+raiz.outerHTML;
}

let navegador=null,motivo='';
const chrome=async()=>{
 if(navegador||motivo)return navegador;
 try{const {chromium}=webRequire('@playwright/test');navegador=await chromium.launch({channel:'chrome',headless:true});}
 catch(e){motivo=`sem o Google Chrome ou o Playwright nesta máquina: ${String(e.message||e).split('\n')[0]}`;}
 return navegador;
};
after(async()=>{await navegador?.close();});

// Mede no Chrome: `embutida` = a tela dentro do DaVinci (body.embedded, tema Amarelo), senão o ERP aberto sozinho.
async function medir(pagina,html,largura,embutida){
 await pagina.setViewportSize({width:largura,height:900});
 await pagina.setContent(html,{waitUntil:'load'});
 return pagina.evaluate(embutida=>{
  if(embutida){document.body.classList.add('embedded');document.body.dataset.screen='products';document.documentElement.setAttribute('data-tema','amarelo');}
  const q=s=>document.querySelector(s),r=el=>el.getBoundingClientRect();
  const cel=c=>q(`.product-group[data-grupo=fiscal]>.product-group-cells>[data-campo=${c}]`);
  const caixa=q('[data-p2-menu=origem_fiscal]'),span=caixa.querySelector('span');
  cel('origem_fiscal').scrollIntoView({block:'center'});
  // O que recebe o clique no meio (e a 1/4 e 3/4) da caixa do NCM e da DUIMP padrão.
  const quem=input=>{const b=r(input);return [.25,.5,.75].map(f=>{const el=document.elementFromPoint(b.left+b.width*f,b.top+b.height/2);return el?.closest('[data-campo]')?.dataset.campo||el?.tagName||null;});};
  const menu=q('[data-p2-menu-box=origem_fiscal]'),opcoes=menu?[...menu.querySelectorAll('[data-p2-menu-opcao]')]:[];
  const noMenu=opcoes.map(o=>{o.scrollIntoView({block:'nearest'});const b=r(o);return document.elementFromPoint(b.left+b.width/2,b.top+b.height/2)?.closest('[data-p2-menu-box]')?.dataset.p2MenuBox||null;});
  return {
   celula:r(cel('origem_fiscal')),caixa:r(caixa),ncm:r(cel('ncm')),duimp:r(cel('duimp_padrao')),
   cortado:span.scrollWidth>span.clientWidth,reticencias:getComputedStyle(span).textOverflow,
   cliqueNcm:quem(cel('ncm').querySelector('input')),cliqueDuimp:quem(cel('duimp_padrao').querySelector('input')),
   menu:menu?{largura:r(menu).width,noMenu}:null,
  };
 },embutida);
}

const LARGURAS=[[1920,true],[1366,true],[1100,true],[1099,true],[600,true],[1366,false],[1100,false]];

test('M-533 revisão: in a real Chrome the Origem fiscal box stays inside its column for the 9 origins, the long text ends in "…", and NCM and DUIMP padrão get their own clicks (embedded with the Amarelo theme and the ERP alone, 600 to 1920px)',async t=>{
 if(!await chrome())return t.skip(motivo);
 const pagina=await navegador.newPage();
 try{
  const longas=new Set();
  for(let c=0;c<9;c++){
   const h=await fichaFiscal(c);
   for(const [largura,embutida] of LARGURAS){
    const m=await medir(pagina,h,largura,embutida),onde=`origem ${c}, ${largura}px, ${embutida?'dentro do DaVinci':'ERP sozinho'}`;
    // A caixa não passa da célula dela (meio pixel de folga do arredondamento).
    assert.ok(m.caixa.right<=m.celula.right+.5&&m.caixa.left>=m.celula.left-.5,`${onde}: caixa ${Math.round(m.caixa.width)}px numa célula de ${Math.round(m.celula.width)}px`);
    // Na mesma linha (tela larga), nada por cima do NCM: a caixa termina antes dele.
    if(Math.abs(m.ncm.top-m.celula.top)<1)assert.ok(m.caixa.right<=m.ncm.left+.5,`${onde}: a caixa invade ${Math.round(m.caixa.right-m.ncm.left)}px do NCM`);
    assert.deepEqual(m.cliqueNcm,['ncm','ncm','ncm'],`${onde}: o clique no NCM é do NCM`);
    assert.deepEqual(m.cliqueDuimp,['duimp_padrao','duimp_padrao','duimp_padrao'],`${onde}: o clique na DUIMP padrão é dela`);
    assert.equal(m.reticencias,'ellipsis');
    if(m.cortado)longas.add(c);
   }
  }
  // O texto comprido corta mesmo (com o "…" do text-overflow): a origem 4 a 1366px dentro do DaVinci, por exemplo.
  assert.ok(longas.has(4),'a origem 4 não coube em nenhuma largura: o "…" não foi conferido');
  const m=await medir(pagina,await fichaFiscal(4),1366,true);
  assert.equal(m.cortado,true,'a origem 4 a 1366px termina em "…"');
  assert.ok(m.caixa.width<m.celula.width+.5);
 }finally{await pagina.close();}
});

test('M-533 revisão: in a real Chrome the Origem fiscal menu still opens 480px wide over the line, with each of the 9 origins clickable (the box fix does not clip the menu)',async t=>{
 if(!await chrome())return t.skip(motivo);
 const pagina=await navegador.newPage();
 try{
  const h=await fichaFiscal(4,{menu:true});
  for(const [largura,embutida] of [[1366,true],[1100,false]]){
   const m=await medir(pagina,h,largura,embutida);
   assert.equal(Math.round(m.menu.largura),480,`${largura}px`);
   assert.deepEqual(m.menu.noMenu,Array(9).fill('origem_fiscal'),`${largura}px: cada origem recebe o clique`);
  }
 }finally{await pagina.close();}
});
