// M-463 (04/12/2026): a Tag de envio do código sem tag (z0218), com as telas de verdade do ERP (os arquivos na
// ordem do index.html) num navegador de mentira (jsdom): o menu da aba Envio e o Transferir entre z0218 e z0218.sp.
// O fetch dublê responde tudo e guarda o que a tela mandou; nada sai daqui.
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
const produto=(sku,saldo,extra={})=>({sku,name:`Produto ${sku}`,kind:'simple',position:1,components:[],price:'1',balances:[{depot:'geral',in_total:true,physical:String(saldo),reserved:'0',available:String(saldo)}],details:{version:1,status:'active'},category:{id:'c1'},...extra});

// `gravadas`: o campo de cada produto no DaVinci. `semCampo`: o DaVinci de antes, sem a chave tag_envio.
async function setup(produtos,{gravadas={},admin=true,semCampo=false,recusa='',tags=TAGS,copiar=[]}={}){
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/erp#products',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,calls=[];w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const state={products:produtos,categories:[{id:'c1',name:'Celular',path:'Celular',status:'active'},{id:'c2',name:'Mala',path:'Mala',status:'active'}],deposits:[{id:'geral',name:'Geral'}],orders:[],purchases:[],movements:[],events:[],accounts:[],consulta:{active:true,commands:['product.update'],writes:['/api/erp-local/estoque/'],stock_bridge:false}};
 w.fetch=async(url,{method='GET',body}={})=>{
  const u=String(url).split('?')[0],dados=body&&JSON.parse(body),ok=b=>({ok:true,status:200,headers:{get:()=>''},json:async()=>structuredClone(b)});calls.push([method,u,dados]);
  if(u==='/api/erp-local/state')return ok(state);
  if(u==='/api/produto-cadastros/listas')return ok({categorias:['Celular','Mala'],tags_envio:tags,...(semCampo?{}:{tags_produtos:gravadas})});
  if(u==='/api/erp-local/estoque/transferencias/conferir')return ok({linhas:dados.linhas.map(()=>({erros:[]}))});
  if(u==='/api/erp-local/estoque/copiar/previa')return ok({sku:dados.sku,prazo_min:0,tags:copiar});
  if(u==='/api/erp-local/estoque/transferencias')return ok({numero:1,estado:'ok',observacao:dados.observacao,linhas:dados.linhas.map(l=>({...l,saida_status:'ok',entrada_status:'ok'}))});
  const sku=u.match(/^\/api\/produto-regras\/([^/]+)$/)?.[1];
  if(sku&&sku!=='lista'){
   if(method==='PUT'){
    if(recusa)return {ok:false,status:400,json:async()=>({detail:{message:recusa}})};
    if(dados.tag_envio)gravadas[sku]=dados.tag_envio;else delete gravadas[sku];
   }
   return ok({sku,sku_base:sku,pode_editar:admin,...(semCampo?{}:{tag_envio:gravadas[sku]||null})});
  }
  return {ok:false,status:503,json:async()=>({})};
 };
 w.eval(code+'\n;window.__erp=code=>eval(code);');await settle();
 const e={w,d,calls,gravadas,erp:c=>w.__erp(c)};
 e.abrir=async sku=>{e.erp(`productEditOpen(${JSON.stringify(sku)})`);await settle();};
 e.caixa=()=>d.querySelector('#product-edit-form [data-p2-menu=tag_envio]');
 e.opcoes=()=>[...d.querySelectorAll('[data-p2-menu-box=tag_envio] input')];
 e.marcar=async tag=>{e.caixa().click();await settle();e.opcoes().find(i=>i.value===tag||i.dataset.p2MenuOpcao===tag).click();await settle();};
 e.linha=tag=>[...d.querySelector(`[data-envio-tag="${tag}"]`).cells].slice(0,4).map(c=>c.textContent).join(' ');
 e.puts=()=>calls.filter(([m])=>m==='PUT').map(([,u,b])=>[u,b]);
 return e;
}

test('M-463: the Tag de envio menu shows only on a simple code without tag, above the table; who is not an administrator reads it',async()=>{
 const produtos=()=>[produto('dg057.sp',1),produto('z0218',5),produto('z0218.sp',2),produto('b025.12',3,{category:{id:'c2'}}),produto('dg1+a1',1,{kind:'kit',components:[{sku:'z0218',quantity:'1'}]}),produto('srv',0,{kind:'service'})];
 let e=await setup(produtos(),{gravadas:{z0218:'.dv'}});
 await e.abrir('z0218');
 assert.deepEqual([e.caixa().textContent,e.caixa().disabled,e.caixa().closest('label').firstChild.textContent],['.dv',false,'Tag de envio']);
 assert.equal(e.caixa().compareDocumentPosition(e.d.querySelector('table.p2-envio')),4,'em cima da tabela');
 await e.abrir('b025.12');assert.deepEqual([e.caixa().textContent,e.caixa().className],['.cd','p2-menu-caixa is-herdado sem-seta'],'em branco, a padrão da mala em cinza');
 for(const sku of ['dg057.sp','z0218.sp','dg1+a1','srv']){await e.abrir(sku);assert.equal(e.caixa(),null,sku);}
 e=await setup(produtos(),{gravadas:{z0218:'.dv'},admin:false});
 await e.abrir('z0218');assert.deepEqual([e.caixa().textContent,e.caixa().disabled],['.dv',true]);
 e=await setup(produtos(),{semCampo:true});
 await e.abrir('z0218');assert.equal(e.caixa(),null,'o DaVinci de antes');
});

test('M-463: choosing a tag saves only tag_envio and reads the tags again; the balance moves to it; unmarking clears it; a refusal keeps what was',async()=>{
 const e=await setup([produto('z0218',5)]),listas=()=>e.calls.filter(([,u])=>u==='/api/produto-cadastros/listas').length;
 await e.abrir('z0218');
 assert.deepEqual([e.caixa().textContent,e.linha('.dv'),e.linha('')],['—','.dv — — —','Total 5 0 5']);
 e.caixa().click();await settle();assert.deepEqual(e.opcoes().map(i=>[i.dataset.p2MenuOpcao,i.checked]),TAGS.map(t=>[t,false]));e.caixa().click();await settle();
 const antes=listas();await e.marcar('.dv');
 assert.deepEqual(e.puts(),[['/api/produto-regras/z0218',{tag_envio:'.dv'}]]);
 assert.deepEqual([e.caixa().textContent,e.opcoes().length,e.d.getElementById('notice').textContent,listas()-antes],['.dv',0,'Tag de envio de z0218: .dv.',1]);
 assert.deepEqual([e.linha('.dv'),e.linha('')],['.dv 5 0 5','Total 5 0 5']);
 await e.marcar('.dv');assert.deepEqual(e.puts().at(-1)[1],{tag_envio:null});
 assert.deepEqual([e.caixa().textContent,e.linha('.dv'),e.d.getElementById('notice').textContent],['—','.dv — — —','z0218 ficou sem Tag de envio.']);
 const r=await setup([produto('z0218',5)],{gravadas:{z0218:'.dv'},recusa:'Escolha uma tag.'});
 await r.abrir('z0218');await r.marcar('.sp');
 assert.deepEqual([r.caixa().textContent,r.d.getElementById('notice').textContent],['.dv','Escolha uma tag.']);
});

test('M-463: Transferir between z0218 (.dv in the field) and z0218.sp — the tag is the field one; the code without tag goes only as destino, with the pair already in the note',async()=>{
 const e=await setup([produto('z0218',5),produto('z0218.sp',2)],{gravadas:{z0218:'.dv'}}),{d,w}=e;
 const transferir=async(sku,tag,texto)=>{
  e.erp(`openTransferDialog(state.products.find(p=>p.sku===${JSON.stringify(sku)}))`);
  const form=d.getElementById('p2-transfer-form'),campo=n=>form.querySelector(`[name=${n}]`),opcoes=[...campo('tag_destino').options].map(o=>o.textContent);
  campo('tag_destino').value=tag;campo('tag_destino').dispatchEvent(new w.Event('change',{bubbles:true}));
  const par=campo('observacao').value;if(texto)campo('observacao').value=texto;campo('quantidade').value='1';
  form.dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));await settle(24);
  const [,,{linhas,observacao}]=e.calls.filter(([,u])=>u==='/api/erp-local/estoque/transferencias').at(-1);
  return {opcoes:opcoes.filter(o=>/^\.(dv|sp)/.test(o)),par,linhas,observacao};
 };
 assert.equal(e.erp(`transferTargets(state.products[0]).map(p=>p.sku).join()`),'z0218.sp');
 assert.deepEqual(await transferir('z0218','.sp','troca'),{opcoes:['.sp (z0218.sp · saldo 2)'],par:'dv --> sp',linhas:[{origem:'z0218',destino:'z0218.sp',quantidade:1,tag_destino:'.sp'}],observacao:'dv --> sp · troca'});
 const volta=await transferir('z0218.sp','.dv');
 assert.match(volta.opcoes.join(),/^\.dv \(z0218 · saldo \d\)$/);
 assert.deepEqual([volta.par,volta.linhas,volta.observacao],['sp --> dv',[{origem:'z0218.sp',destino:'z0218',quantidade:1}],'sp --> dv']);
 // Com a tag escrita dos dois lados, como antes; e o código com a tag escrita ganha do campo.
 const b=await setup([produto('z1',5),produto('z1.dv',4),produto('z1.sp',2)],{gravadas:{z1:'.dv'}});
 assert.deepEqual(JSON.parse(b.erp(`JSON.stringify(transferTagOptions(state.products.find(p=>p.sku==='z1.sp')).filter(o=>o.target).map(o=>[o.tag,o.target.sku]))`)),[['.dv','z1.dv']]);
});

test('M-463: z0218 with z0218.dv in the list is no longer the .dv lot (it can be joined to it); an excluded z0218.dv changes nothing',async()=>{
 const excluido={details:{version:1,status:'deleted'}};
 const ler=async(dv,origem)=>{
  const e=await setup([produto('z0218',5),produto('z0218.dv',0,dv),produto('z0218.sp',2)],{gravadas:{z0218:'.dv'}});
  return JSON.parse(e.erp(`(()=>{const p=state.products.find(p=>p.sku===${JSON.stringify(origem)});return JSON.stringify([transferTargets(p).map(p=>p.sku),transferTagOptions(p).filter(o=>o.target).map(o=>[o.tag,o.target.sku])]);})()`));
 };
 assert.deepEqual(await ler({},'z0218'),[['z0218.dv','z0218.sp'],[['.dv','z0218.dv'],['.sp','z0218.sp']]]);
 assert.deepEqual(await ler(excluido,'z0218'),[['z0218.sp'],[['.sp','z0218.sp']]]);
 assert.deepEqual(await ler(excluido,'z0218.sp'),[['z0218'],[['.dv','z0218']]]);
});

test('M-463: Copiar produto does not offer the tag the number already has in the field',async()=>{
 const copiar=sku=>['.cd','.dv','.sp'].map(tag=>({tag,codigo:`z0218${tag}`,situacao:`z0218${tag}`===sku?'tag de hoje':'livre'}));
 for(const [sku,esperado] of [['z0218',['.cd','.dv · tag de hoje','.sp']],['z0218.sp',['.cd','.dv · já existe','.sp · tag de hoje']]]){
  const e=await setup([produto('z0218',5),produto('z0218.sp',2)],{gravadas:{z0218:'.dv'},copiar:copiar(sku)});
  e.erp('openCopyDialog()');e.erp(`p2CopyPick(p2Copy,${JSON.stringify(sku)})`);await settle();
  assert.deepEqual([...e.d.querySelectorAll('[data-copy-tags] label')].map(l=>l.textContent),esperado,sku);
 }
});

test('M-463: a tag written in capitals in Cadastros (.DV) filters the code without tag as the others',async()=>{
 const e=await setup([produto('z0218',5),produto('a1.sp',1),produto('b025.12',3,{category:{id:'c2'}})],{gravadas:{z0218:'.dv'},tags:['.CD','.DV','.sp']});
 const passam=off=>e.erp(`(()=>{catalogUnchecked.tag=new Set(${JSON.stringify(off)});return state.products.filter(p=>productFilterMatches(p)).map(p=>p.sku).join();})()`);
 assert.equal(passam(['.CD','.DV','__sem']),'a1.sp');
 assert.equal(passam(['.CD','.sp','__sem']),'z0218');
 assert.equal(passam(['.DV','.sp','__sem']),'b025.12');
});

test('M-463: the filter of Prioridade offers .dv when the Estoque has a code in it',async()=>{
 const e=await setup([produto('dg010.ci',5),produto('dg010.dv',1),produto('a1.cd',3)]);
 assert.equal(e.erp('p2PrioridadeOptions().map(([v])=>v).filter(v=>v.startsWith(".")).join()'),'.ci,.dv');
});
