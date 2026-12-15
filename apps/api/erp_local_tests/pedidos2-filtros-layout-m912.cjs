// M-912 (15/12/2026, Prévia 163, parte E de 6, aprovada pelo dono) — Pedidos › Pedidos, menu Layout: o "Filtrar" do Total
// (R$) e o da Previsão de entrega. Com as telas de verdade do ERP (os arquivos na ordem do index.html) num navegador de
// mentira (jsdom), como o pedidos2.cjs. Nada sai daqui: o fetch dublê (pedidos2_dubles.cjs) responde a lista no formato
// do contrato da Prévia 163. A regra de quais pedidos passam em cada filtro é do servidor (M-908:
// test_store_sales_lista.py); aqui, o que a tela pede, o que ela mostra e quando ela lê.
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
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=12)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const {FORPAPER,VORTAN,fake}=require('./pedidos2_dubles.cjs');
const LISTA='/api/erp-local/store-sales/lista',EXCEL='/api/erp-local/store-sales/excel',CONSULTA_ROTA='/api/pedidos-consulta/lista';
const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>JSON.parse(JSON.stringify(data)),blob:async()=>new Blob(['%PDF'])});
// O Pedidos de consulta (erp_pedidos dos grupos, com o Controle de Estoque "ver" e a subaba Reembolsos).
const EU={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true},erp_pedidos:{view:true},reembolso:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,colunas:{}};

// `me`: atrás do portão do DaVinci, a pessoa (o Pedidos de consulta); sem ele, o administrador.
async function setup(opts={}){
 const consulta=!!opts.me;
 const dom=new JSDOM(consulta?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html,{url:'http://127.0.0.1:8765/erp?embed=1#orders/store',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const rotas=({u,body,f})=>{
  const outra=opts.rotas?.({u,body,f});if(outra)return outra;
  if(!consulta)return null;
  if(u.pathname==='/api/auth/me')return resposta(200,opts.me);
  if(u.pathname!==CONSULTA_ROTA)return null;
  return resposta(200,{items:f.vendas,total:f.total,offset:body.offset,limit:body.limit,contagens:f.contagens,situations:{6:'Em aberto'},
   opcoes:{plataformas:[{id:'ml',nome:'Mercado Livre'}],contas:[{channel:'ml',store_id:FORPAPER,nome:'forpaper',plataforma:'Mercado Livre',equipe:'2'},{channel:'shopee',store_id:VORTAN,nome:'vortan',plataforma:'Shopee',equipe:'1'}],equipes:['1','2'],situacoes:[{id:6,nome:'Em aberto'}],categorias:['Mala'],tags:['.pi']}});
 };
 const f=fake({...opts,rotas});f.total=147;opts.prepara?.(f);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const downloads=[];w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};w.HTMLAnchorElement.prototype.click=function(){downloads.push(this.download);};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 for(const p of opts.hold||[])f.hold(p);
 w.eval(codeNaPedidos);
 await settle();
 const e={w,d,f,downloads};
 e.calls=p=>f.calls.filter(c=>c.path===p);
 e.listas=()=>e.calls(consulta?CONSULTA_ROTA:LISTA);
 e.corpo=()=>{const {offset,limit,...b}=e.listas().at(-1).body;return b;};
 e.layout=()=>d.querySelector('[data-pv-menu-box="layout"]')||(d.querySelector('[data-pv-menu="layout"]').click(),d.querySelector('[data-pv-menu-box="layout"]'));
 e.link=k=>e.layout().querySelector(`[data-pv-layout-filter="${k}"]`);
 e.caixa=k=>d.querySelector(`[data-pv-layout-box="${k}"]`);
 e.abrir=async k=>{e.layout();if(!e.caixa(k))e.link(k).click();await settle();return e.caixa(k);};
 e.change=async(el,checked)=>{el.focus();if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();};
 e.marca=(k,v,on)=>e.change(e.caixa(k).querySelector(`[data-pv-lvalue="${k}"][value="${v}"]`),on);
 e.opcoes=k=>[...e.caixa(k).querySelectorAll('[data-pv-lvalue]')].map(i=>[i.value,i.closest('label').textContent,i.checked]);
 e.todas=async k=>{e.caixa(k).querySelector('[data-pv-lall]').click();await settle();};
 e.limpar=async k=>{e.caixa(k).querySelector('[data-pv-lnone]').click();await settle();};
 e.valor=()=>e.caixa('total').querySelector('[data-pv-total-valor]');
 // Digitar: o campo em foco, o texto e a espera da última tecla.
 e.digita=async texto=>{const i=e.valor();i.focus();i.value=texto;i.setSelectionRange(texto.length,texto.length);i.dispatchEvent(new w.Event('input',{bubbles:true}));await wait(290);await settle();};
 e.nota=()=>e.caixa('total').querySelector('[data-pv-total-nota]')?.textContent??'';
 e.op=v=>e.change(e.caixa('total').querySelector(`[data-pv-total-op="${v}"]`),true);
 e.data=async(k,v)=>{const i=e.caixa('previsao_entrega').querySelector(`[data-pv-previsao="${k}"]`);i.value=v;await e.change(i);assert.equal(d.activeElement.dataset.pvPrevisao,k,'o foco fica na data');};
 e.botao=()=>d.querySelector('[data-pv-menu="layout"]').classList.contains('is-filtered');
 e.excel=async()=>{d.querySelector('[data-pv-excel]').click();await settle(20);return e.calls(EXCEL).at(-1)?.body;};
 e.aviso=()=>d.getElementById('notice').textContent;
 return e;
}

test('M-912 Total: "Igual a", "Maior que" (the start) and "Menor que", and one value with a comma — "1.000,00" asks the list for {maior, 1000.00} and the note counts the orders; another comparison keeps the value; the Layout button and the link say it is on; Limpar empties it',async()=>{
 const e=await setup({quantos:b=>b.total?({maior:33,igual:1,menor:113})[b.total.op]:undefined}),{d}=e,antes=e.listas().length,corpo=e.corpo();
 const box=await e.abrir('total');
 assert.equal(box.getAttribute('aria-label'),'Filtrar Total (R$)');
 assert.deepEqual([...box.querySelectorAll('[data-pv-total-op]')].map(r=>[r.type,r.dataset.pvTotalOp,r.closest('label').textContent,r.checked]),[['radio','igual','Igual a',false],['radio','maior','Maior que',true],['radio','menor','Menor que',false]]);
 assert.deepEqual([e.valor().value,e.valor().placeholder,e.valor().closest('label').querySelector('span').textContent],['','1.000,00','R$']);
 assert.deepEqual([...box.querySelectorAll('button')].map(b=>b.textContent),['Limpar']);
 // Abrir o Filtrar e trocar a bolinha sem valor não leem a lista nem ligam nada.
 await e.op('igual');await e.op('maior');
 assert.equal(e.listas().length,antes);assert.equal(e.nota(),'');assert.equal(e.botao(),false);assert.equal(e.link('total').textContent,'Filtrar');
 await e.digita('1.000,00');
 assert.deepEqual(e.corpo(),{...corpo,total:{op:'maior',valor:'1000.00'}});assert.equal(e.listas().length,antes+1,'uma leitura');
 assert.equal(e.nota(),'33 pedidos com Total maior que R$ 1.000,00.');assert.match(d.querySelector('[data-pv-count]').textContent,/^33 pedidos/);
 assert.equal(e.botao(),true);assert.equal(e.link('total').textContent,'Filtro ligado');assert.ok(e.link('total').classList.contains('is-on'));
 // O foco e o cursor ficam no campo depois do desenho.
 assert.equal(d.activeElement,e.valor());assert.deepEqual([e.valor().value,e.valor().selectionStart],['1.000,00',8]);
 await e.op('igual');assert.deepEqual(e.corpo().total,{op:'igual',valor:'1000.00'});assert.equal(e.nota(),'1 pedido com Total igual a R$ 1.000,00.');
 assert.equal(d.activeElement.dataset.pvTotalOp,'igual','o foco fica na bolinha');
 await e.op('menor');assert.deepEqual(e.corpo().total,{op:'menor',valor:'1000.00'});assert.equal(e.nota(),'113 pedidos com Total menor que R$ 1.000,00.');
 await e.limpar('total');
 assert.deepEqual(e.corpo(),corpo,'a lista de antes');assert.equal(e.valor().value,'');assert.equal(e.nota(),'');assert.equal(e.botao(),false);assert.equal(e.link('total').textContent,'Filtrar');
 assert.equal(e.caixa('total').querySelector('[data-pv-total-op]:checked').dataset.pvTotalOp,'menor','a comparação fica');
});

test('M-912 Total: how the value is read — thousands with or without the dot, one or two cents, "R$" in front; what is not a value (or a negative one) filters nothing and the box says how to write it',async()=>{
 const e=await setup(),corpo=e.corpo();await e.abrir('total');
 for(const [texto,valor] of [['1000','1000.00'],['1.000','1000.00'],['1.234.567,8','1234567.80'],['R$ 12,50','12.50'],['1000.50','1000.50'],['0','0.00'],['007,1','7.10'],['1.000,','1000.00']]){
  await e.digita(texto);assert.deepEqual(e.corpo().total,{op:'maior',valor},texto);assert.equal(e.link('total').textContent,'Filtro ligado',texto);
 }
 assert.equal(e.nota(),'147 pedidos com Total maior que R$ 1.000,00.');
 for(const texto of ['abc','-5','1.00.0','12,345','1,2,3','10000000,00x']){
  await e.digita(texto);assert.deepEqual(e.corpo(),corpo,`${texto}: sem o filtro`);
  assert.equal(e.nota(),'Digite um valor como 1.000,00.',texto);assert.equal(e.link('total').textContent,'Filtrar',texto);assert.equal(e.botao(),false,texto);
  assert.equal(e.valor().value,texto,'o que a pessoa escreveu fica');
 }
 // De um texto que não se lê para outro, nada é pedido de novo, nem a página volta à 1ª.
 e.d.querySelector('[data-pv-page="1"]').click();await settle();const n=e.listas().length;assert.equal(e.listas().at(-1).body.offset,50);
 await e.abrir('total');await e.digita('xyz');assert.equal(e.listas().length,n);assert.equal(e.listas().at(-1).body.offset,50);
 await e.digita('10');assert.equal(e.listas().at(-1).body.offset,0,'filtro novo: a 1ª página');
});

test('M-912 Total: while the list of the new value does not come the note says "Carregando…", never the count of the list before; what is being typed survives a redraw in between; a list that fails leaves no count',async()=>{
 const e=await setup({quantos:b=>b.total?33:undefined});await e.abrir('total');
 e.f.hold(LISTA);const i=e.valor();i.focus();i.value='1.000,00';i.dispatchEvent(new e.w.Event('input',{bubbles:true}));
 // Um desenho no meio da digitação (antes dos 250 ms) não apaga o texto.
 e.w.eval('pvRender()');assert.equal(e.valor().value,'1.000,00');assert.equal(e.nota(),'Carregando…');
 await wait(290);await settle();assert.equal(e.nota(),'Carregando…');assert.deepEqual(e.corpo().total,{op:'maior',valor:'1000.00'});
 e.f.release(LISTA);await settle();assert.equal(e.nota(),'33 pedidos com Total maior que R$ 1.000,00.');
 const x=await setup({rotas:({u,body})=>u.pathname===LISTA&&body.total?resposta(503,{message:'Sem resposta.'}):null});await x.abrir('total');await x.digita('10');
 assert.equal(x.nota(),'');assert.match(x.d.querySelector('.lst-erro').textContent,/Sem resposta\./);
});

test('M-912 Previsão de entrega: five boxes with how many orders each has, De and Até; opening it asks nothing; Vencida, Depois and Sem off ask for hoje and amanha; all on = no filter; none on = none; De and Até go along; Limpar ticks everything and empties the dates',async()=>{
 const e=await setup(),{d}=e,corpo=e.corpo(),antes=e.listas().length,box=await e.abrir('previsao_entrega');
 assert.equal(e.listas().length,antes,'abrir não relê a lista');
 assert.deepEqual(e.opcoes('previsao_entrega'),[['vencida','Vencida (0)',true],['hoje','Hoje (2)',true],['amanha','Amanhã (2)',true],['depois','Depois de amanhã em diante (142)',true],['sem','Sem previsão (1)',true]]);
 assert.equal(box.querySelector('[value="vencida"]').closest('label').title,'Antes de hoje');
 assert.deepEqual([...box.querySelectorAll('button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 assert.deepEqual([...box.querySelectorAll('input[type=date]')].map(i=>[i.closest('label').querySelector('span').textContent,i.getAttribute('aria-label'),i.value]),[['De','Previsão de entrega de',''],['Até','Previsão de entrega até','']]);
 for(const v of ['vencida','depois','sem'])await e.marca('previsao_entrega',v,false);
 assert.deepEqual(e.corpo(),{...corpo,previsao:{grupos:['hoje','amanha'],de:null,ate:null}});
 assert.deepEqual(e.opcoes('previsao_entrega').map(o=>o[2]),[false,true,true,false,false]);
 assert.equal(e.botao(),true);assert.equal(e.link('previsao_entrega').textContent,'Filtro ligado');
 assert.equal(d.activeElement.value,'sem','o foco fica na última caixinha clicada');
 // As duas outras também desmarcadas: nenhum pedido (lista vazia), nunca a lista inteira.
 for(const v of ['hoje','amanha'])await e.marca('previsao_entrega',v,false);assert.deepEqual(e.corpo().previsao.grupos,[]);
 await e.todas('previsao_entrega');assert.deepEqual(e.corpo(),corpo,'tudo marcado = sem filtro');assert.equal(e.botao(),false);
 // Só as datas: todas as caixinhas valem (grupos null).
 await e.data('de','2026-12-16');assert.deepEqual(e.corpo().previsao,{grupos:null,de:'2026-12-16',ate:null});
 await e.data('ate','2026-12-20');assert.deepEqual(e.corpo().previsao,{grupos:null,de:'2026-12-16',ate:'2026-12-20'});
 assert.equal(e.link('previsao_entrega').textContent,'Filtro ligado');
 await e.marca('previsao_entrega','depois',false);assert.deepEqual(e.corpo().previsao,{grupos:['vencida','hoje','amanha','sem'],de:'2026-12-16',ate:'2026-12-20'});
 // Marcar todas não mexe nas datas; Limpar zera tudo.
 await e.todas('previsao_entrega');assert.deepEqual(e.corpo().previsao,{grupos:null,de:'2026-12-16',ate:'2026-12-20'});
 await e.marca('previsao_entrega','hoje',false);await e.limpar('previsao_entrega');
 assert.deepEqual(e.corpo(),corpo);assert.ok(e.opcoes('previsao_entrega').every(o=>o[2]));assert.deepEqual([...e.caixa('previsao_entrega').querySelectorAll('input[type=date]')].map(i=>i.value),['','']);
 assert.equal(e.botao(),false);assert.equal(e.link('previsao_entrega').textContent,'Filtrar');
});

test('M-912 Previsão de entrega: without the counts (the list not read yet, or the ERP of before) the box says "Carregando…" and the boxes keep only their names; they come with the list',async()=>{
 const e=await setup({contagens:null});await e.abrir('previsao_entrega');
 assert.equal(e.caixa('previsao_entrega').querySelector('.catalog-bar-note').textContent,'Carregando…');
 assert.deepEqual(e.opcoes('previsao_entrega').map(o=>o[1]),['Vencida','Hoje','Amanhã','Depois de amanhã em diante','Sem previsão']);
 e.f.contagens={previsao:{vencida:1234,hoje:0,amanha:0,depois:0,sem:0}};e.d.querySelector('[data-pv-refresh]').click();await settle(20);
 assert.equal(e.caixa('previsao_entrega')?.querySelector('.catalog-bar-note')??null,null);
 await e.abrir('previsao_entrega');assert.equal(e.opcoes('previsao_entrega')[0][1],'Vencida (1.234)');
});

test('M-912: the two together with the other filters go to the list and to the Excel with the same body; without them, the body is the one of before',async()=>{
 const e=await setup(),corpo=e.corpo();assert.deepEqual(corpo,{situacoes:[6]});
 const antes=await e.excel();assert.equal('total' in antes||'previsao' in antes,false);
 await e.abrir('total');await e.digita('1.000,00');await e.abrir('previsao_entrega');await e.marca('previsao_entrega','vencida',false);
 await e.abrir('plataforma');await e.marca('plataforma','ml',false);
 const b=e.corpo();assert.deepEqual([b.total,b.previsao],[{op:'maior',valor:'1000.00'},{grupos:['hoje','amanha','depois','sem'],de:null,ate:null}]);assert.ok(Array.isArray(b.plataformas)&&!b.plataformas.includes('ml'));
 const {colunas,...x}=await e.excel();assert.deepEqual(x,b,'os mesmos pedidos da lista');assert.ok(colunas.includes('total')&&colunas.includes('previsao_entrega'));
 assert.equal(e.downloads.at(-1),'pedidos.xlsx');
 // Recarregar a tela zera, como os outros filtros: nada fica guardado no navegador.
 assert.doesNotMatch(JSON.stringify({...e.w.localStorage}),/1\.000|1000/);
});

test('M-912: who only consults has no Filtrar in Total nor in Previsão de entrega, and nothing of them goes in the body',async()=>{
 const e=await setup({me:EU});
 const filtros=[...e.layout().querySelectorAll('[data-pv-layout-filter]')].map(b=>b.dataset.pvLayoutFilter);
 assert.deepEqual(filtros,['plataforma','produtos_categoria','tag_envio']);
 assert.ok(e.layout().querySelector('[data-pv-layout-row="total"]')&&e.layout().querySelector('[data-pv-layout-row="previsao_entrega"]'),'as colunas continuam');
 assert.equal('total' in e.corpo()||'previsao' in e.corpo(),false);
});
