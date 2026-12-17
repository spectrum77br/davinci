// M-1024 (17/12/2026): o Transferir ligado para a mala, o eletro e o código z, com a tag do geral (.cd, ou a do
// campo Tag de envio) apontando para o código sem tag — com as telas de verdade do ERP (os arquivos na ordem do
// index.html) num navegador de mentira (jsdom). O fetch dublê responde tudo e guarda o que a tela mandou.
// Exemplo aprovado pelo dono: z2845 (mala salvado, 4 no .cd) → botão Transferir ligado; janela com .ci .dv .pi .ra
// .sp "(z2845.xx · saldo 0 · abre ao transferir)"; .sp com 4: "z2845: saída de 4 · cd --> sp 4 → 0" e "z2845.sp:
// entrada de 4 · cd --> sp 0 → 4"; na lista, .cd 0, .sp 4, Total 4.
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
const TAGS=['.cd','.ci','.dv','.pi','.ra','.sp'];
const MALA={id:'c2'},CELULAR={id:'c1'};
const produto=(sku,saldo,category=MALA,extra={})=>({sku,name:`Produto ${sku}`,kind:'simple',position:1,components:[],price:'1',balances:[{depot:'geral',in_total:true,physical:String(saldo),reserved:'0',available:String(saldo)}],details:{version:1,status:'active'},category,...extra});

async function setup(produtos,{gravadas={},ponte=false}={}){
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/erp#products',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,calls=[];w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const state={products:produtos,categories:[{id:'c1',name:'Celular',path:'Celular',status:'active'},{id:'c2',name:'Mala',path:'Mala',status:'active'}],deposits:[{id:'geral',name:'Geral'}],orders:[],purchases:[],movements:[],events:[],accounts:[],consulta:{active:true,commands:['product.update'],writes:['/api/erp-local/estoque/'],stock_bridge:ponte}};
 w.fetch=async(url,{method='GET',body}={})=>{
  const u=String(url).split('?')[0],dados=body&&JSON.parse(body),ok=b=>({ok:true,status:200,headers:{get:()=>''},json:async()=>structuredClone(b)});calls.push([method,u,dados]);
  if(u==='/api/erp-local/state')return ok(state);
  if(u==='/api/produto-cadastros/listas')return ok({categorias:['Celular','Mala'],tags_envio:TAGS,tags_produtos:gravadas});
  if(u==='/api/erp-local/estoque/transferencias/conferir')return ok({linhas:dados.linhas.map(()=>({erros:[]}))});
  if(u==='/api/erp-local/estoque/transferencias')return ok({numero:1,estado:'ok',observacao:dados.observacao,linhas:dados.linhas.map(l=>({...l,saida_status:'ok',entrada_status:'ok'}))});
  return {ok:false,status:503,json:async()=>({})};
 };
 w.eval(code+'\n;window.__erp=code=>eval(code);');await settle();
 const e={w,d,calls,erp:c=>w.__erp(c)};
 const achar=sku=>`state.products.find(p=>p.sku===${JSON.stringify(sku)})`;
 e.botao=sku=>{const box=d.createElement('div');box.innerHTML=e.erp(`sideStockButtons(${achar(sku)})`);const b=box.querySelector('[data-stock-transfer]');return {ligado:!b.disabled,dica:b.title};};
 e.janela=sku=>{
  e.erp(`openTransferDialog(${achar(sku)})`);
  const form=d.getElementById('p2-transfer-form');
  return {form,opcoes:[...form.querySelector('[name=tag_destino]').options].slice(1).map(o=>[o.textContent,o.disabled?null:o.dataset.destino])};
 };
 e.escolher=(form,tag,quantidade)=>{
  const campo=n=>form.querySelector(`[name=${n}]`);
  campo('tag_destino').value=tag;campo('tag_destino').dispatchEvent(new w.Event('change',{bubbles:true}));
  campo('quantidade').value=String(quantidade);campo('quantidade').dispatchEvent(new w.Event('input',{bubbles:true}));
  e.erp('transferPreview(document.getElementById("p2-transfer-form"))');
  return [...form.querySelectorAll('.p2-transfer-row')].map(r=>[...r.children].map(c=>c.textContent.replace(/\s+/g,' ').trim()).join(' '));
 };
 e.enviar=async form=>{
  form.dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));await settle(24);
  const [,,corpo]=e.calls.filter(([,u])=>u==='/api/erp-local/estoque/transferencias').at(-1);
  return {linhas:corpo.linhas,observacao:corpo.observacao};
 };
 e.saldos=sku=>JSON.parse(e.erp(`JSON.stringify(numeroSaldos(produtosPorNumero().porCodigo.get(${JSON.stringify(sku)})))`));
 return e;
}

test('M-1024: z2845 (mala, só no .cd) liga o Transferir e abre os outros armazéns, nunca o .cd',async()=>{
 const e=await setup([produto('z2845',4)]);
 assert.deepEqual(e.botao('z2845'),{ligado:true,dica:''});
 const {form,opcoes}=e.janela('z2845');
 assert.deepEqual(opcoes,['.ci','.dv','.pi','.ra','.sp'].map(t=>[`${t} (z2845${t} · saldo 0 · abre ao transferir)`,`z2845${t}`]));
 assert.deepEqual(e.escolher(form,'.sp',4),['z2845: saída de 4 · cd --> sp 4 → 0','z2845.sp: entrada de 4 · cd --> sp 0 → 4']);
 assert.equal(form.querySelector('[name=observacao]').value,'cd --> sp');
 assert.deepEqual(await e.enviar(form),{linhas:[{origem:'z2845',destino:'z2845.sp',quantidade:4,tag_destino:'.sp'}],observacao:'cd --> sp'});
 // A Entrada não muda: a mala segue sem a opção de abrir armazém pela Entrada.
 assert.equal(e.erp(`numeroAbreArmazem(produtosPorNumero().porCodigo.get('z2845'),'.sp')`),'');
});

test('M-1024: depois do Transferir, a .cd do z2845.sp é o z2845 (só o destino) e a lista soma os dois',async()=>{
 const e=await setup([produto('z2845',0),produto('z2845.sp',4)]);
 // Do geral, o .sp que já existe recebe e o .cd (a própria tag) não aparece.
 const geral=e.janela('z2845').opcoes;
 assert.deepEqual(geral.find(([t])=>t.startsWith('.sp')),['.sp (z2845.sp · saldo 4)','z2845.sp']);
 assert.ok(!geral.some(([t])=>t.startsWith('.cd')));
 const s=e.saldos('z2845');
 assert.deepEqual([s.tags['.cd'].estoque,s.tags['.sp'].estoque,s.total.estoque],[0,4,4]);
 assert.deepEqual(e.botao('z2845.sp'),{ligado:true,dica:''});
 const {form,opcoes}=e.janela('z2845.sp');
 assert.deepEqual(opcoes.find(([t])=>t.startsWith('.cd')),['.cd (z2845 · saldo 0)','z2845']);
 assert.ok(!opcoes.some(([t,destino])=>/z2845\.cd/.test(t)||destino==='z2845.cd'),'nunca z2845.cd');
 assert.ok(!opcoes.some(([t])=>t.startsWith('.sp')),'a própria tag não é destino');
 assert.deepEqual(e.escolher(form,'.cd',4),['z2845.sp: saída de 4 · sp --> cd 4 → 0','z2845: entrada de 4 · sp --> cd 0 → 4']);
 assert.deepEqual(await e.enviar(form),{linhas:[{origem:'z2845.sp',destino:'z2845',quantidade:4}],observacao:'sp --> cd'});
});

test('M-1024: o z com a tag do campo (.dv) tem o geral nela; o z sem campo, na .cd',async()=>{
 const e=await setup([produto('z0218',5,CELULAR),produto('z0218.sp',1,CELULAR),produto('z2900',3,CELULAR)],{gravadas:{z0218:'.dv'}});
 assert.deepEqual(JSON.parse(e.erp(`JSON.stringify(['z0218','z2900'].map(s=>numeroGeral(produtosPorNumero().porCodigo.get(s))))`)),[{sku:'z0218',tag:'.dv'},{sku:'z2900',tag:'.cd'}]);
 const z0218=e.janela('z0218').opcoes;
 assert.deepEqual(z0218.find(([t])=>t.startsWith('.cd')),['.cd (z0218.cd · saldo 0 · abre ao transferir)','z0218.cd']);
 assert.ok(!z0218.some(([t])=>t.startsWith('.dv')));
 const volta=e.janela('z0218.sp');
 assert.deepEqual(volta.opcoes.find(([t])=>t.startsWith('.dv')),['.dv (z0218 · saldo 5)','z0218']);
 e.escolher(volta.form,'.dv',1);
 assert.deepEqual(await e.enviar(volta.form),{linhas:[{origem:'z0218.sp',destino:'z0218',quantidade:1}],observacao:'sp --> dv'});
 const z2900=e.janela('z2900');
 assert.ok(!z2900.opcoes.some(([t])=>t.startsWith('.cd')),'o geral do z2900 é a .cd');
 e.escolher(z2900.form,'.sp',2);
 assert.deepEqual(await e.enviar(z2900.form),{linhas:[{origem:'z2900',destino:'z2900.sp',quantidade:2,tag_destino:'.sp'}],observacao:'cd --> sp'});
});

test('M-1024: o celular segue como era e, com a ponte do Bling, nada abre',async()=>{
 const e=await setup([produto('dg1.sp',3,CELULAR),produto('dg1.ra',1,CELULAR)]);
 const {opcoes}=e.janela('dg1.sp');
 assert.deepEqual(opcoes.find(([t])=>t.startsWith('.ci')),['.ci (dg1.ci · saldo 0 · abre ao transferir)','dg1.ci']);
 assert.deepEqual(opcoes.find(([t])=>t.startsWith('.ra')),['.ra (dg1.ra · saldo 1)','dg1.ra']);
 assert.equal(e.erp(`numeroGeral(produtosPorNumero().porCodigo.get('dg1.sp'))`),null);
 const ponte=await setup([produto('z2845',4)],{ponte:true});
 assert.deepEqual(ponte.botao('z2845'),{ligado:false,dica:'Não há outro lote deste produto'});
});
