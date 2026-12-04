// M-354 (03/12/2026): a função única que junta os códigos pelo número (static/product-number.js), com as
// telas de verdade do ERP (os arquivos na ordem do index.html) num navegador de mentira (jsdom). Nada sai
// daqui e nada é gravado. Os casos do número são os mesmos do servidor (numero_casos.json, test_numero.py).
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
const settle=async(n=10)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const TAGS=['.sp','.cd','.ra','.ci','.pi','.dv'];
const CATEGORIAS=[['c1','Celular'],['c2','Celular Kit'],['c3','Mala'],['c4','Mala Kit'],['c5','Eletro'],['c6','Acessórios']].map(([id,name])=>({id,name,path:name,status:'active'}));
let lugar=0;
// Um produto do state: saldo = [físico, reservado] (null = desconhecido); do 1º para o último, a ordem da lista.
const produto=(sku,saldo,extra={})=>{const [f,r]=saldo||[];return {sku,name:`Produto ${sku}`,kind:'simple',position:10000-lugar++,components:[],balances:[{depot:'geral',in_total:true,physical:saldo?String(f):null,reserved:saldo?String(r||0):null,available:saldo?String(f-(r||0)):null}],details:{status:'active'},category:{id:'c1'},...extra};};
const kit=(sku,quantos,extra={})=>produto(sku,null,{kind:'kit',components:[{sku:'x',quantity:'1'}],category:{id:'c2'},balances:[{depot:'geral',in_total:true,physical:quantos===null?null:String(quantos+5),reserved:null,available:quantos===null?null:String(quantos)}],...extra});
// tags: o que Cadastros › Tag de envio responde (null = sem resposta). A lista é lida ao abrir Produtos.
async function setup(produtos,{tags=TAGS,listas=null,antes=null}={}){
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/erp#products',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,calls=[];w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const e={w,d:w.document,calls,tags,state:{products:produtos,categories:CATEGORIAS,deposits:[{id:'geral',name:'Geral'}],orders:[],purchases:[],movements:[],events:[],accounts:[]}};
 w.fetch=async(url,options={})=>{
  const u=String(url);calls.push([options.method||'GET',u]);
  if(u==='/api/produto-cadastros/listas'&&listas)await listas;
  if(u==='/api/produto-cadastros/listas')return e.tags?{ok:true,status:200,json:async()=>({categorias:['Mala'],tags_envio:e.tags})}:{ok:false,status:503,json:async()=>({})};
  if(u==='/api/erp-local/state')return {ok:true,status:200,json:async()=>structuredClone(e.state)};
  return {ok:false,status:503,json:async()=>({})};
 };
 if(antes)antes(e);
 w.eval(code+'\n;window.__erp=code=>eval(code);');await settle();
 e.erp=c=>w.__erp(c);
 e.refresh=async()=>{await e.erp('refresh()');await settle();};
 // O grupo do código, só com textos: {numero, kit, codigos, tags: {tag: código}, saldos}.
 e.grupo=sku=>{const r=e.erp(`(()=>{const g=produtosPorNumero().porCodigo.get(${JSON.stringify(sku)});if(!g)return null;const s=numeroSaldos(g),t=x=>[x.estoque,x.reservado,x.disponivel];return JSON.stringify({numero:g.numero,kit:g.kit,codigos:g.codigos.map(c=>c.sku),tags:Object.fromEntries(Object.entries(g.tags).map(([k,c])=>[k,c.sku])),saldos:Object.fromEntries(Object.entries(s.tags).map(([k,x])=>[k,t(x)])),total:t(s.total)});})()`);return r&&JSON.parse(r);};
 e.resumo=sku=>e.erp(`numeroTagDoProduto(state.products.find(p=>p.sku===${JSON.stringify(sku)}))`);
 return e;
}

test('M-354: the number is the code without the tag of each piece — the same cases of the server (numero_casos.json)',async()=>{
 const e=await setup([]);
 for(const {tags,casos} of JSON.parse(fs.readFileSync(path.join(__dirname,'numero_casos.json'),'utf8')))
  for(const [codigo,esperado] of casos)assert.equal(e.erp(`numeroDoCodigo(${JSON.stringify(codigo)},numeroTags(${JSON.stringify(tags)}))`),esperado,`${codigo} com ${JSON.stringify(tags)}`);
});

// M-463 (04/12/2026): a tag de um código, com o campo Tag de envio do cadastro (`gravadas`): os casos do servidor.
test('M-463: the tag of a code — the end of the code, then the Tag de envio field, then .cd for luggage and eletro (tag_envio_casos.json)',async()=>{
 const e=await setup([]),{tags,casos}=JSON.parse(fs.readFileSync(path.join(__dirname,'tag_envio_casos.json'),'utf8'));
 for(const {codigo,categoria,gravadas,tag,escrita} of casos)
  assert.deepEqual(JSON.parse(e.erp(`JSON.stringify((c=>[c.tag,c.escrita])(numeroLer(...${JSON.stringify([codigo,categoria,tags,gravadas])})))`)),[tag||'',escrita],`${codigo} com ${JSON.stringify(gravadas)}`);
});
test('M-463: a code without tag counts in the tag of its field — the column, the summary and the sum; the code with the tag written and the number stay as they are',async()=>{
 const e=await setup([produto('z0218',[5,1]),produto('z0218.sp',[2,0]),produto('z2827.us',[1,0]),produto('z1',[3,0]),produto('z1.dv',[4,0])]);
 assert.deepEqual([e.grupo('z0218').tags,e.resumo('z0218')],[{'.sp':'z0218.sp'},'—'],'sem o campo, só no Total');
 e.erp(`catalogLists={...catalogLists,tags_produtos:{'z0218':'.dv','z2827.us':'.dv','z1':'.dv'}}`);
 assert.deepEqual([e.grupo('z0218').tags,e.grupo('z0218').saldos,e.grupo('z0218').total],[{'.dv':'z0218','.sp':'z0218.sp'},{'.dv':[5,1,4],'.sp':[2,0,2]},[7,1,6]]);
 assert.deepEqual([e.grupo('z2827.us').numero,e.grupo('z2827.us').tags],['z2827.us',{'.dv':'z2827.us'}]);
 assert.deepEqual([e.grupo('z1').tags,e.grupo('z1').total],[{'.dv':'z1.dv'},[7,0,7]],'com outro código na tag, fica o que a traz escrita');
 assert.deepEqual(['z0218','z0218.sp','z2827.us'].map(e.resumo),['.dv','.sp','.dv']);
});

test('M-354: one group per number with the code, Estoque, Reservado and Disponível of each tag and of the Total, in the order of the list',async()=>{
 const e=await setup([
  produto('dg054.ci',[118,0]),produto('b025.12',[84,0],{category:{id:'c3'}}),produto('DG054.SP',[160,8]),
  produto('dg054.ra',[0,0],{details:{status:'inactive'}}),produto('dg054.pi',[999,0],{details:{status:'deleted'}}),
  produto('z2827.us',[1,0]),produto('z2825',[1,0]),
  kit('dg054.ci+a003.ci+a004.ci',89),kit('dg054.sp+a003.sp+a004.sp',103),
 ]);
 assert.deepEqual(e.grupo('dg054.ci'),{numero:'dg054',kit:false,codigos:['dg054.ci','DG054.SP','dg054.ra'],tags:{'.ci':'dg054.ci','.sp':'DG054.SP','.ra':'dg054.ra'},
  saldos:{'.ci':[118,0,118],'.sp':[160,8,152],'.ra':[0,0,0]},total:[278,8,270]},'o inativo conta; o excluído, não');
 assert.equal(e.grupo('dg054.pi'),null,'o excluído não tem grupo');
 assert.equal(e.grupo('dg054.sp').numero,'dg054','achado sem diferenciar maiúscula');
 // Kit: Estoque = Disponível, Reservado 0, e nunca com o simples.
 assert.deepEqual(e.grupo('dg054.ci+a003.ci+a004.ci'),{numero:'dg054+a003+a004',kit:true,codigos:['dg054.ci+a003.ci+a004.ci','dg054.sp+a003.sp+a004.sp'],
  tags:{'.ci':'dg054.ci+a003.ci+a004.ci','.sp':'dg054.sp+a003.sp+a004.sp'},saldos:{'.ci':[89,0,89],'.sp':[103,0,103]},total:[192,0,192]});
 // Mala sem tag no código: no .cd. Celular avulso e fim fora do cadastro: só no Total.
 assert.deepEqual([e.grupo('b025.12').tags,e.grupo('b025.12').total],[{'.cd':'b025.12'},[84,0,84]]);
 assert.deepEqual([e.grupo('z2827.us').tags,e.grupo('z2827.us').total],[{},[1,0,1]]);
 assert.deepEqual([e.grupo('z2825').tags,e.grupo('z2825').total],[{},[1,0,1]]);
 assert.deepEqual(JSON.parse(e.erp('JSON.stringify([produtosPorNumero().tags,produtosPorNumero().grupos.map(g=>g.numero)])')),
  [['.cd','.ci','.dv','.pi','.ra','.sp'],['dg054','b025.12','z2827.us','z2825','dg054+a003+a004']],'as tags A–Z; os números na ordem da lista');
 assert.deepEqual(e.calls.filter(([m])=>m!=='GET').filter(([,u])=>u!=='/api/produto-regras/lista'),[],'nada gravado');
});

test('M-354: mixed kits, kits without "+", luggage, eletro and the ends outside Cadastros — what goes to a tag and what only counts in the Total',async()=>{
 const mala={category:{id:'c3'}},eletro={category:{id:'c5'}};
 const e=await setup([
  kit('dg1.ci+a1.sp',5),kit('dg1.ci+a1',6),kit('dg1.sp+a1.sp',7),
  kit('b027.12.24',8,{category:{id:'c4'}}),kit('b030.12+b030.24',9,{category:{id:'c4'}}),kit('b031.us+b031.24',1,{category:{id:'c4'}}),kit('b032.us+b033.us',1,{category:{id:'c4'}}),
  produto('z2817.mala',[3,0],mala),produto('b026.12.sp',[4,0],mala),produto('b040.us',[2,0],mala),produto('uaf001m1',[10,1],eletro),produto('a900',[1,0],{category:{id:'c6'}}),produto('a901',[1,0],{category:null}),
 ]);
 assert.deepEqual([e.grupo('dg1.sp+a1.sp').tags,e.grupo('dg1.sp+a1.sp').total],[{'.sp':'dg1.sp+a1.sp'},[18,0,18]],'o kit misto só na soma do número');
 assert.deepEqual(['dg1.ci+a1.sp','dg1.ci+a1','dg1.sp+a1.sp'].map(e.resumo),['—','—','.sp']);
 assert.deepEqual([e.grupo('b027.12.24').kit,e.grupo('b027.12.24').tags],[true,{'.cd':'b027.12.24'}],'kit sem "+"');
 assert.deepEqual([e.resumo('b030.12+b030.24'),e.resumo('b031.us+b031.24'),e.resumo('b032.us+b033.us')],['.cd','—','.us']);
 assert.deepEqual(['z2817.mala','b026.12.sp','b040.us','uaf001m1','a900','a901'].map(e.resumo),['.cd','.sp','.us','.cd','—','—']);
 assert.deepEqual(['z2817.mala','b026.12.sp','b040.us','uaf001m1','a900','a901'].map(sku=>Object.keys(e.grupo(sku).tags)),[['.cd'],['.sp'],[],['.cd'],[],[]]);
});

// A contagem da entrega (números, kits mistos e fins fora do cadastro): a mesma expressão, só de leitura, roda
// na tela Estoque › Produtos já aberta. Sem a lista de tags ela diz `tags: []`, e a contagem não vale.
const CONTAGEM=`(()=>{const {tags,grupos}=produtosPorNumero(),c=grupos.flatMap(g=>g.codigos),fins={};for(const x of c)if(x.fim)fins[x.fim]=(fins[x.fim]||0)+1;return JSON.stringify({tags,codigos:c.length,numeros:grupos.length,kitsMistos:c.filter(x=>x.misto).length,fins});})()`;
test('M-354: the count of the delivery — numbers, mixed kits and the ends outside Cadastros',async()=>{
 const e=await setup([produto('dg054.ci',[1,0]),produto('dg054.sp',[1,0]),produto('dg054.pi',[1,0],{details:{status:'deleted'}}),produto('z2827.us',[1,0]),produto('z2828.us',[1,0]),produto('b025.12',[1,0],{category:{id:'c3'}}),kit('dg1.ci+a1.sp',5),kit('dg1.sp+a1',6),kit('dg1.sp+a1.sp',7)]);
 assert.deepEqual(JSON.parse(e.erp(CONTAGEM)),{tags:['.cd','.ci','.dv','.pi','.ra','.sp'],codigos:8,numeros:5,kitsMistos:2,fins:{'.us':2}});
});

test('M-354: a kit never adds up with the simple product of the same number; a product with pieces and its own stock keeps its own reserve',async()=>{
 const e=await setup([produto('k1.ci',[10,2]),kit('k1.sp',4),produto('k2.ci',[10,2],{structure:{components:[{sku:'k1.ci',quantity:'1'}]}}),produto('k2.sp',[5,0])]);
 assert.deepEqual([e.grupo('k1.ci').total,e.grupo('k1.sp').total],[[10,2,8],[4,0,4]]);
 assert.deepEqual([e.grupo('k1.ci').kit,e.grupo('k1.sp').kit],[false,true]);
 assert.deepEqual([e.grupo('k2.ci').kit,e.grupo('k2.ci').total,e.grupo('k2.sp').total],[true,[10,2,8],[5,0,5]]);
});

test('M-354: two codes on the same tag — the one with the tag written, then the active, then the first; the other only counts in the Total',async()=>{
 const mala={category:{id:'c3'}};
 const e=await setup([
  produto('b1',[1,0],mala),produto('b1.cd',[2,0],{...mala,details:{status:'inactive'}}),
  produto('b2.sp',[4,0],{details:{status:'inactive'}}),produto('B2.SP',[8,0]),
  produto('b3.sp',[16,0]),produto('b3.SP',[32,0]),
 ]);
 assert.deepEqual([e.grupo('b1').tags,e.grupo('b1').saldos,e.grupo('b1').total],[{'.cd':'b1.cd'},{'.cd':[2,0,2]},[3,0,3]],'a escrita ganha, mesmo inativa');
 assert.equal(e.resumo('b1'),'.cd','o resumo diz a tag do código mesmo quando ele fica só no Total');
 assert.deepEqual([e.grupo('b2.sp').tags,e.grupo('b2.sp').total],[{'.sp':'B2.SP'},[12,0,12]],'o ativo');
 assert.deepEqual([e.grupo('b3.sp').tags,e.grupo('b3.sp').total],[{'.sp':'b3.sp'},[48,0,48]],'o 1º da lista');
});

test('M-354: unknown balance and service are "—"; one unknown leaves the sum "—", the service stays out of it, and a deposit out of the total does not count',async()=>{
 const servico={kind:'service',balances:[]},fora={depot:'b',in_total:false,physical:'50',reserved:'0',available:'50'};
 const e=await setup([produto('x1.ci',null),produto('x1.sp',[3,1]),produto('x2.ci',[5,0]),produto('x2.sp',null,servico),produto('x3',null,servico),kit('x4.ci+a.ci',null)]);
 e.state.products[1].balances.push(fora);await e.refresh();
 assert.deepEqual([e.grupo('x1.ci').saldos,e.grupo('x1.ci').total],[{'.ci':[null,null,null],'.sp':[3,1,2]},[null,null,null]]);
 assert.deepEqual([e.grupo('x2.ci').saldos,e.grupo('x2.ci').total],[{'.ci':[5,0,5],'.sp':[null,null,null]},[5,0,5]]);
 assert.deepEqual([e.grupo('x3').total,e.grupo('x4.ci+a.ci').total],[[null,null,null],[null,null,null]]);
});

test('M-354: only the tags Cadastros answered — a new one enters by itself, and without an answer there is none',async()=>{
 const e=await setup([produto('dg1.sp',[1,0]),produto('dg1.novo',[2,0]),produto('b1',[3,0],{category:{id:'c3'}})],{tags:null});
 // Sem resposta: nenhuma tag (nem as iniciais da tela): cada código é o próprio número.
 assert.deepEqual([e.erp('numeroTags().length'),e.grupo('dg1.sp').numero,e.grupo('dg1.sp').tags,e.grupo('b1').tags],[0,'dg1.sp',{},{}]);
 assert.deepEqual([e.resumo('dg1.sp'),e.resumo('b1')],['.sp','—']);
 e.tags=['.sp','.cd'];await e.refresh();
 assert.deepEqual([e.grupo('dg1.sp').numero,e.grupo('dg1.sp').codigos,e.grupo('dg1.novo').numero,e.grupo('b1').tags],['dg1',['dg1.sp'],'dg1.novo',{'.cd':'b1'}]);
 e.tags=['.sp','.Novo '];await e.refresh();
 assert.deepEqual([e.grupo('dg1.sp').tags,e.grupo('dg1.sp').total,e.grupo('b1').tags],[{'.sp':'dg1.sp','.novo':'dg1.novo'},[3,0,3],{}],'a nova entra; sem o .cd no cadastro, a mala fica só no Total');
});

test('M-354: one pass only, redone when the products, the categories or the tags change; the live balance and the reread product count without it',async()=>{
 const e=await setup([produto('dg1.sp',[1,0]),produto('dg1.ci',[2,0]),produto('b1',[3,0])]);
 const mesmo=()=>e.erp('(()=>{const g=produtosPorNumero(),igual=g===window.__antes;window.__antes=g;return igual;})()');
 mesmo();assert.equal(mesmo(),true,'guardada');
 e.erp(`stockChangesApply([{sku:'dg1.sp',balances:[{depot:'geral',in_total:true,physical:'9',reserved:'4',available:'5'}]}])`);
 assert.deepEqual([e.grupo('dg1.ci').saldos['.sp'],e.grupo('dg1.ci').total],[[9,4,5],[11,4,7]],'o saldo que mudou ao vivo');
 // O cadastro troca o produto leve do state pelo inteiro (ensureFullProduct), no mesmo lugar.
 e.erp(`state.products[0]={...state.products[0],light:false,balances:[{depot:'geral',in_total:true,physical:'7',reserved:'0',available:'7'}]}`);
 assert.deepEqual(e.grupo('dg1.ci').total,[9,0,9],'o produto relido');
 assert.equal(mesmo(),true,'sem agrupar de novo');
 // Outro jeito de ler o saldo (o lançamento recente da lista entra por aqui).
 assert.equal(e.erp(`numeroSaldos(produtosPorNumero().porCodigo.get('dg1.ci'),p=>({...numeroSaldo(p),disponivel:100})).total.disponivel`),200);
 e.state.categories=[{id:'c1',name:'Mala Kit',path:'Mala Kit',status:'active'}];await e.refresh();
 assert.equal(mesmo(),false,'categorias');assert.deepEqual(e.grupo('b1').tags,{'.cd':'b1'});
 e.tags=['.ci'];await e.refresh();assert.equal(mesmo(),false);assert.equal(e.grupo('dg1.sp').numero,'dg1.sp');
});

test('M-354: thousands of codes in one fast pass',async()=>{
 const muitos=[];for(let n=0;n<700;n++)for(const t of ['.ci','.sp','.pi',''])muitos.push(produto(`dg${n}${t}${t?`+a${n}${t}`:''}`,[n,1],t?{kind:'kit'}:{}));
 const e=await setup(muitos);
 const ms=e.erp('(()=>{const t=performance.now();numeroAgrupar(state.products);return performance.now()-t;})()');
 assert.equal(e.erp('produtosPorNumero().grupos.length'),1400);
 assert.ok(ms<500,`${ms} ms`);
 // Só com o que recebe: produtos, tags e categoria de cada um.
 assert.equal(e.erp(`Object.keys(numeroAgrupar([{sku:'b1',position:1,kind:'simple'}],['.cd'],()=>'Mala').grupos[0].tags).join()`),'.cd');
});

// M-363 (03/12/2026): a lista Produtos nasce com uma linha por número, então o 1º desenho espera as tags — até
// 3 s, com o carregando de hoje. `listas` segura a resposta; o relógio dos 3 s é disparado pelo teste.
const atrasada=()=>{let solta;const listas=new Promise(r=>{solta=r;});const relogios=[];
 return {listas,solta,relogios,antes:e=>{const real=e.w.setTimeout.bind(e.w);e.w.setTimeout=(f,ms,...a)=>{if(ms===3000){relogios.push(f);return 0;}return real(f,ms,...a);};}};};
const linhasDe=e=>[...e.d.querySelectorAll('.product-list [data-product-select]')].map(i=>i.dataset.productSelect);
const DOIS=()=>[produto('dg054.ci',[118,0]),produto('dg054.sp',[152,0]),produto('b025.12',[84,0],{category:{id:'c3'}})];
test('M-363: the first drawing waits for the tags — nothing by code appears before them, and they are asked once',async()=>{
 const t=atrasada(),e=await setup(DOIS(),t);
 assert.equal(e.d.querySelector('.product-list'),null,'ainda o carregando');assert.equal(t.relogios.length,1);
 t.solta();await settle();
 assert.deepEqual(linhasDe(e),['dg054.ci','b025.12']);
 assert.deepEqual([...e.d.querySelectorAll('.product-list tbody tr:first-child .p2-saldo')].map(x=>x.textContent),['—','118','—','—','—','152','270']);
 assert.equal(e.calls.filter(([,u])=>u==='/api/produto-cadastros/listas').length,1);
 // Um F5 por dentro (refresh) não espera de novo: as tags já estão na mão.
 await e.refresh();assert.equal(t.relogios.length,1);
});
test('M-363: after 3 s without the tags, each code on its own row with the Estoque button of today; when they arrive the list groups by itself and nothing marked changes',async()=>{
 const t=atrasada(),e=await setup(DOIS(),t);
 t.relogios[0]();await settle();
 assert.deepEqual(linhasDe(e),['dg054.ci','dg054.sp','b025.12']);
 const saldos=()=>[...e.d.querySelectorAll('.product-list [data-stock-side]')].map(b=>[b.dataset.stockSide,b.textContent]);
 assert.deepEqual(saldos(),[['dg054.ci','118'],['dg054.sp','152'],['b025.12','84']]);
 assert.equal(e.d.querySelector('.product-list .p2-total'),null);assert.equal(e.d.querySelectorAll('.product-list thead tr').length,1);
 e.d.querySelector('[data-product-select="dg054.sp"]').click();await settle();
 t.solta();await settle();
 assert.deepEqual(linhasDe(e),['dg054.ci','b025.12']);assert.equal(e.erp('[...productSelection].join()'),'dg054.sp');
 const caixa=e.d.querySelector('[data-product-select="dg054.ci"]');assert.deepEqual([caixa.checked,caixa.indeterminate],[false,true]);
 assert.equal(e.calls.filter(([,u])=>u==='/api/produto-cadastros/listas').length,1);
});
test('M-363: the tags refused — the list by code at once (no 3 s wait), and the next reading asks again',async()=>{
 const t=atrasada(),e=await setup(DOIS(),{tags:null,antes:t.antes});
 assert.deepEqual(linhasDe(e),['dg054.ci','dg054.sp','b025.12']);
 const n=e.calls.filter(([,u])=>u==='/api/produto-cadastros/listas').length;e.tags=TAGS;
 await e.refresh();await settle();
 assert.ok(e.calls.filter(([,u])=>u==='/api/produto-cadastros/listas').length>n);assert.deepEqual(linhasDe(e),['dg054.ci','b025.12']);
});
