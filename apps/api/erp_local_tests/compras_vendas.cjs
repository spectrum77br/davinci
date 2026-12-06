// M-518/M-525/M-530 (06/12/2026): os interruptores Compras e Vendas e a Garantia digitada da ficha do Produtos 2,
// com as telas de verdade do ERP (os arquivos na ordem do index.html) num navegador de mentira (jsdom). O fetch
// dublê faz o papel do DaVinci (GET/PUT /api/produto-regras/{sku}, pelo número sem a tag) e guarda o que a tela
// mandou; nada sai daqui.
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
const code=[...html.matchAll(/<script src="\/assets\/([^"]+)"/g)].map(m=>fs.readFileSync(path.join(assets,m[1]),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=16)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const KIT='Só para produto Simples. Ligado: o produto aparece na tela Compras.';
const produto=(sku,extra={})=>({sku,name:`Produto ${sku}`,kind:'simple',position:1,components:[],price:'1',balances:[{depot:'geral',in_total:true,physical:'1',reserved:'0',available:'1'}],details:{version:1,status:'active'},category:{id:'c1'},...extra});
const base=sku=>sku.split('+').map(p=>p.replace(/\.(cd|ci|dv|pi|ra|sp)$/,'')).join('+');
const PRODUTOS=()=>[produto('b113.20.ci'),produto('b113.20.sp'),produto('b113.16.20.24.ci',{kind:'kit',components:[{sku:'b113.20.ci',quantity:'1'}]}),produto('dg019.ra+a020.ra',{kind:'kit',components:[{sku:'b113.20.ci',quantity:'1'}]})];

// `banco`: o que o DaVinci guarda por número ({compras, vendas, garantia_meses}); sem registro = os padrões (M-530).
// `kits`: os números que o DaVinci diz que são kit. `carga`: a carga inicial de Vendas gravada (garantia do produto).
// `semCampo`: o DaVinci de antes, sem as chaves.
async function setup({banco={},kits=['b113.16.20.24','dg019+a020'],admin=true,carga=false,recusa='',semCampo=false}={}){
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/erp#products',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,calls=[];w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const state={products:PRODUTOS(),categories:[{id:'c1',name:'Mala',path:'Mala',status:'active'}],deposits:[{id:'geral',name:'Geral'}],orders:[],purchases:[],movements:[],events:[],accounts:[],consulta:{active:true,commands:['product.update'],writes:['/api/erp-local/estoque/'],stock_bridge:false}};
 const resposta=sku=>{
  const b=base(sku),r={compras:false,vendas:true,garantia_meses:null,...banco[b]};
  return {sku,sku_base:b,pode_editar:admin,...(semCampo?{}:{compras:r.compras,vendas:r.vendas,compras_kit:kits.includes(b),garantia_meses:carga?r.garantia_meses:12,garantia_do_produto:carga,garantia_origem:carga?'produto':'linha'})};
 };
 w.fetch=async(url,{method='GET',body}={})=>{
  const u=String(url).split('?')[0],dados=body&&JSON.parse(body),ok=b=>({ok:true,status:200,headers:{get:()=>''},json:async()=>structuredClone(b)});calls.push([method,u,dados]);
  if(u==='/api/erp-local/state')return ok(state);
  if(u==='/api/produto-cadastros/listas')return ok({categorias:['Mala'],tags_envio:['.cd','.ci','.dv','.pi','.ra','.sp']});
  const sku=u.match(/^\/api\/produto-regras\/([^/]+)$/)?.[1];
  if(sku&&sku!=='lista'){
   const s=decodeURIComponent(sku);
   if(method==='PUT'){
    if(recusa)return {ok:false,status:400,json:async()=>({detail:{code:'compras_so_simples',message:recusa}})};
    banco[base(s)]={...banco[base(s)],...dados};
   }
   return ok(resposta(s));
  }
  return {ok:false,status:503,json:async()=>({})};
 };
 w.eval(code+'\n;window.__erp=code=>eval(code);');await settle();
 const e={w,d,calls,banco,erp:c=>w.__erp(c)};
 e.abrir=async sku=>{e.erp(`productEditOpen(${JSON.stringify(sku)})`);await settle();};
 e.celula=campo=>d.querySelector(`#product-edit-form [data-campo=${campo}]`);
 e.chave=campo=>e.celula(campo)?.querySelector('[data-p2-interruptor]');
 e.ver=campo=>{const c=e.celula(campo),i=e.chave(campo);return [c.querySelector('label').firstChild.textContent,i.checked,i.disabled,c.querySelector('[data-p2-interruptor-texto]').textContent];};
 e.clicar=async campo=>{e.chave(campo).click();await settle();};
 e.garantia=()=>e.celula('garantia').querySelector('input');
 e.digitar=async texto=>{const i=e.garantia();i.value=texto;i.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();};
 e.puts=()=>calls.filter(([m])=>m==='PUT').map(([,u,b])=>[u,b]);
 e.aviso=()=>[d.getElementById('notice').textContent,d.getElementById('notice').classList.contains('error')];
 return e;
}

test('M-518/M-525: Compras and Vendas right after Situação in DESCRIÇÃO, the same switch with Sim/Não; a product without a record is Compras Não and Vendas Sim (M-530)',async()=>{
 const e=await setup();
 await e.abrir('b113.20.ci');
 const campos=[...e.d.querySelectorAll('.product-group[data-grupo=descricao]>.product-group-cells>[data-campo]')].map(c=>c.dataset.campo);
 assert.deepEqual(campos.slice(-3),['situacao','compras','vendas']);
 assert.deepEqual([e.ver('compras'),e.ver('vendas')],[['Compras',false,false,'Não'],['Vendas',true,false,'Sim']]);
 assert.ok(e.celula('compras').querySelector('label').matches('label.product-switch.p2-regra'));
 assert.equal(e.chave('compras').name,'','fora do Salvar produto');
 assert.match(e.chave('compras').title,/^Ligado: o produto aparece na tela Compras\. Vale para o código b113\.20 em todas as tags\.$/);
 assert.match(e.chave('vendas').title,/^Ligado: o produto aparece na tela Vendas\./);
});

test('M-518: switching Compras on b113.20.ci saves only that key at once, b113.20.sp reads the same number; switching off sends false',async()=>{
 const e=await setup();
 await e.abrir('b113.20.ci');await e.clicar('compras');
 assert.deepEqual(e.puts(),[['/api/produto-regras/b113.20.ci',{compras:true}]]);
 assert.deepEqual([e.ver('compras'),e.aviso()],[['Compras',true,false,'Sim'],['Compras de b113.20: Sim.',false]]);
 await e.abrir('b113.20.sp');assert.deepEqual(e.ver('compras'),['Compras',true,false,'Sim'],'o mesmo número');
 await e.clicar('compras');assert.deepEqual(e.puts().at(-1),['/api/produto-regras/b113.20.sp',{compras:false}]);
 await e.clicar('vendas');assert.deepEqual(e.puts().at(-1),['/api/produto-regras/b113.20.sp',{vendas:false}]);
 assert.deepEqual([e.ver('vendas'),e.aviso()[0]],[['Vendas',false,false,'Não'],'Vendas de b113.20: Não.']);
 assert.deepEqual(e.banco['b113.20'],{compras:false,vendas:false});
 // O cadastro não fica "sujo" (fechar não pergunta nada nem manda o product.update).
 assert.deepEqual([e.erp('JSON.stringify(productChanges())'),e.erp('productUnsaved()')],['[]',false]);
});

test('M-518: on a kit (Composto or with "+") Compras is greyed in Não with the hint and does not click; Vendas switches',async()=>{
 const e=await setup();
 for(const sku of ['b113.16.20.24.ci','dg019.ra+a020.ra']){
  await e.abrir(sku);
  assert.deepEqual(e.ver('compras'),['Compras',false,true,'Não'],sku);
  assert.ok(e.celula('compras').querySelector('label').classList.contains('is-apagado'));
  assert.equal(e.celula('compras').querySelector('label').title,KIT);
  await e.clicar('compras');assert.equal(e.chave('compras').checked,false);
  await e.clicar('vendas');
 }
 assert.deepEqual(e.puts().map(([u,b])=>[decodeURIComponent(u),b]),[['/api/produto-regras/b113.16.20.24.ci',{vendas:false}],['/api/produto-regras/dg019.ra+a020.ra',{vendas:false}]]);
 // O DaVinci dizendo que é kit (compras_kit) também apaga, mesmo com o ERP achando Simples.
 const k=await setup({kits:['b113.20']});await k.abrir('b113.20.ci');
 assert.deepEqual(k.ver('compras'),['Compras',false,true,'Não']);
});

test('M-518: who is not an administrator sees both locked with the hint; a refusal of the DaVinci puts the switch back and shows the sentence',async()=>{
 const e=await setup({admin:false,banco:{'b113.20':{compras:true}}});
 await e.abrir('b113.20.ci');
 assert.deepEqual([e.ver('compras'),e.ver('vendas')],[['Compras',true,true,'Sim'],['Vendas',true,true,'Sim']]);
 assert.match(e.chave('vendas').title,/\nSó o administrador altera\.$/);
 const r=await setup({recusa:'Compras só vale para produto Simples.'});
 await r.abrir('b113.20.ci');await r.clicar('compras');
 assert.deepEqual([r.ver('compras'),r.aviso()],[['Compras',false,false,'Não'],['Compras só vale para produto Simples.',true]]);
 // O DaVinci de antes (sem as chaves): travados e sem texto.
 const v=await setup({semCampo:true});await v.abrir('b113.20.ci');
 assert.deepEqual(v.ver('vendas'),['Vendas',false,true,'']);
});

test('M-525: Garantia (meses) is typed on the product only after the initial Vendas load — 0 to 120, blank erases, an invalid one sends nothing; before it, the line one, read only',async()=>{
 const antes=await setup();await antes.abrir('b113.20.ci');
 // Antes da carga, a M-187 (a da linha, só leitura; aqui sem linha: vazia).
 assert.deepEqual([antes.garantia().disabled,antes.garantia().hasAttribute('data-p2-garantia')],[true,false]);
 const e=await setup({carga:true,banco:{'b113.20':{garantia_meses:3}}});
 await e.abrir('b113.20.ci');
 assert.deepEqual([e.garantia().value,e.garantia().disabled],['3',false]);
 assert.match(e.garantia().title,/^Digitada no produto, de 0 a 120 \(0 = sem garantia\)\. Vale para o código b113\.20 em todas as tags\./);
 await e.digitar('12');
 assert.deepEqual(e.puts(),[['/api/produto-regras/b113.20.ci',{garantia_meses:12}]]);
 assert.deepEqual([e.garantia().value,e.aviso()],['12',['Garantia de b113.20: 12 meses.',false]]);
 await e.digitar('12');assert.equal(e.puts().length,1,'sem mudança, nada vai');
 for(const ruim of ['121','-1','1,5','doze']){
  await e.digitar(ruim);
  assert.deepEqual([e.puts().length,e.garantia().value,e.aviso()],[1,'12',['Garantia (meses): um número inteiro de 0 a 120. Nada foi gravado.',true]],ruim);
 }
 await e.digitar('');
 assert.deepEqual([e.puts().at(-1)[1],e.aviso()[0]],[{garantia_meses:null},'Garantia de b113.20 apagada.']);
 const v=await setup({carga:true,admin:false});await v.abrir('b113.20.ci');
 assert.equal(v.garantia().disabled,true);
});
