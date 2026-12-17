// M-912 e M-913 (15/12/2026, Prévia 163, partes E e F de 6, aprovadas pelo dono) — Pedidos › Pedidos, menu Layout: o
// "Filtrar" do Total (R$) e o da Previsão de entrega (M-912); o do Status na plataforma, do Vídeo envio, do Vídeo
// devolução, da Devolução e do Reembolso (M-913). Com as telas de verdade do ERP (os arquivos na ordem do index.html) num navegador de
// mentira (jsdom), como o pedidos2.cjs. Nada sai daqui: o fetch dublê (pedidos2_dubles.cjs) responde a lista no formato
// do contrato da Prévia 163. A regra de quais pedidos passam em cada filtro é do servidor (M-908 e M-909:
// test_store_sales_lista.py; os números, M-910: test_pedido_expedicao.py e test_pedido_logistica.py); aqui, o que a tela pede, o que ela mostra e quando ela lê.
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
const LISTA='/api/erp-local/store-sales/lista',EXCEL='/api/erp-local/store-sales/excel',URGENTES='/api/pedidos-venda/logistica/urgentes',NUMEROS='/api/pedidos-venda/expedicao/numeros',REEMBOLSO='/api/pedidos-venda/reembolso',CONSULTA_ROTA='/api/pedidos-consulta/lista';
const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>JSON.parse(JSON.stringify(data)),blob:async()=>new Blob(['%PDF'])});
// A lista de quem só consulta conta como o servidor (services/pedidos_consulta + o ERP): a previsão sempre; o Sim / Não só
// das colunas que vieram no corpo e que o servidor não tirou (`f.tira`: as colunas que os grupos da pessoa fecham); o
// Status na plataforma só com o `status_plataforma` no corpo (store_sales_filtros._counts).
function contagensDaConsulta(f,body){
 if(!f.contagens)return undefined;
 const out={previsao:f.contagens.previsao},pedidas=Object.keys(body.sim_nao||{}).filter(k=>!(f.tira||[]).includes(k));
 if(pedidas.length)out.sim_nao=Object.fromEntries(pedidas.map(k=>[k,f.contagens.sim_nao?.[k]||{sim:0,nao:f.total}]));
 if(body.status_plataforma&&f.contagens.status&&!(f.tira||[]).includes('status'))out.status=f.contagens.status;
 return out;
}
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
  // 17/12/2026: como a lista do ERP do dublê, o total da lista com aquele corpo (`quantos`) e o achado só pelo número.
  return resposta(200,{items:f.vendas,total:f.quantos?.(body)??f.total,...(f.fora===undefined?{}:{fora_do_filtro:f.fora}),offset:body.offset,limit:body.limit,contagens:contagensDaConsulta(f,body),situations:{6:'Em aberto'},
   opcoes:{plataformas:[{id:'ml',nome:'Mercado Livre'}],contas:[{channel:'ml',store_id:FORPAPER,nome:'forpaper',plataforma:'Mercado Livre',equipe:'2'},{channel:'shopee',store_id:VORTAN,nome:'vortan',plataforma:'Shopee',equipe:'1'}],equipes:['1','2'],situacoes:[{id:6,nome:'Em aberto'}],categorias:['Mala'],tags:['.pi']}});
 };
 const f=fake({...opts,rotas});f.total=147;opts.prepara?.(f);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const downloads=[];w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};w.HTMLAnchorElement.prototype.click=function(){downloads.push(this.download);};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 for(const p of opts.hold||[])f.hold(p);
 // 17/12/2026: o que a cerca do nivel.js barrou no navegador (nunca chega ao dublê: `f.calls` não o vê).
 w.eval(codeNaPedidos+';window.__barrados=()=>erpBarrados.slice();');
 await settle();
 const e={w,d,f,downloads};
 e.barrados=()=>JSON.parse(JSON.stringify(w.__barrados()));
 e.calls=p=>f.calls.filter(c=>c.path===p);
 e.listas=()=>e.calls(consulta?CONSULTA_ROTA:LISTA);
 e.corpo=()=>{const {offset,limit,...b}=e.listas().at(-1).body;return b;};
 // O menu dos Filtrar: o Layout ou, sem ele (17/12/2026: o grupo tirou o Layout), o Filtros.
 const MENU='[data-pv-menu="layout"],[data-pv-menu="filtros"]',CAIXA='[data-pv-menu-box="layout"],[data-pv-menu-box="filtros"]';
 e.layout=()=>d.querySelector(CAIXA)||(d.querySelector(MENU).click(),d.querySelector(CAIXA));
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
 e.botao=()=>d.querySelector(MENU).classList.contains('is-filtered');
 e.excel=async()=>{d.querySelector('[data-pv-excel]').click();await settle(20);return e.calls(EXCEL).at(-1)?.body;};
 e.aviso=()=>d.getElementById('notice').textContent;
 e.nomes=k=>e.opcoes(k).map(o=>o[1]);
 e.notaDe=k=>e.caixa(k).querySelector('.p2-layout-values .catalog-bar-note')?.textContent??'';
 // As leituras da lista inteira: o Reembolso de todos (numeros null; a da página leva os números) e o urgentes com o status.
 e.todos=()=>e.calls(REEMBOLSO).filter(c=>c.body.numeros===null);
 e.comStatus=()=>e.calls(URGENTES).filter(c=>c.params.status==='1');
 e.atualizar=async()=>{d.querySelector('[data-pv-refresh]').click();await settle(20);};
 e.erro=()=>d.querySelector('.lst-erro')?.textContent??'';
 e.esmaecida=()=>d.querySelector('section.pv-list').classList.contains('is-loading');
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

test('M-912 Total: the note leaves out the order found only by its number — that one is outside the filters',async()=>{
 const e=await setup({prepara:f=>{f.fora=1;},quantos:b=>b.total?1:undefined});await e.abrir('total');await e.digita('5.000,00');
 assert.equal(e.nota(),'0 pedidos com Total maior que R$ 5.000,00.');
 assert.match(e.d.body.textContent,/1 pedido achado pelo número, fora dos filtros marcados/);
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

// 17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo / porque eu marquei todos e mesmo assim nao
// apareceu", "se marcar que e para ver e para ver", "não pode ter uma trava"): quem só consulta filtra o Total e a
// Previsão de entrega como o administrador, pela rota do DaVinci (que filtra na cerca da pessoa e tira o filtro da
// coluna que o grupo fecha: test_pedidos_consulta.py); a coluna que o grupo fecha não tem linha nem Filtrar.
// 17/12/2026 (a mesma regra): + o Status na plataforma (os casos são postos pelo servidor: o teste dele, abaixo).
// Os "Filtrar" de quem só consulta, na ordem do Layout (16/12/2026: + o Monitorar; 17/12/2026: + Vídeo envio, Vídeo devolução,
// Devolução, Reembolso e Chamado e, depois, Descrição, Código, Categoria de venda, Produtos condições e Centro de custo;
// e o Total, a Previsão de entrega e o Status na plataforma): com as duas frentes juntas, toda coluna que filtra.
const FILTRA_NA_CONSULTA=['plataforma','total','produtos','sku','produtos_categoria','categoria_venda','produtos_condicoes','centro_custo','status','previsao_entrega','logistica','tag_envio','video_envio','video_devolucao','devolucao','reembolso','chamado'];
test('17/12 consulta: who only consults filters Total and Previsão de entrega like the admin — the same body goes to the DaVinci route (never the ERP one), the note counts the filtered list, Limpar gives back the list of before; a column the group closes has no row and sends nothing',async()=>{
 const e=await setup({me:EU,quantos:b=>b.total?33:undefined}),{d}=e,corpo=e.corpo();
 const filtros=[...e.layout().querySelectorAll('[data-pv-layout-filter]')].map(b=>b.dataset.pvLayoutFilter);
 assert.deepEqual(filtros,FILTRA_NA_CONSULTA);
 await e.abrir('total');await e.digita('1.000,00');
 assert.deepEqual(e.corpo(),{...corpo,total:{op:'maior',valor:'1000.00'}});
 assert.equal(e.nota(),'33 pedidos com Total maior que R$ 1.000,00.');assert.match(d.querySelector('[data-pv-count]').textContent,/^33 pedidos/);
 assert.equal(e.link('total').textContent,'Filtro ligado');assert.equal(e.botao(),true);
 await e.op('menor');assert.deepEqual(e.corpo().total,{op:'menor',valor:'1000.00'});
 await e.limpar('total');assert.deepEqual(e.corpo(),corpo,'a lista de antes');assert.equal(e.link('total').textContent,'Filtrar');assert.equal(e.botao(),false);
 const n=e.listas().length;await e.abrir('previsao_entrega');assert.equal(e.listas().length,n,'abrir não relê a lista');
 assert.deepEqual(e.nomes('previsao_entrega'),['Vencida (0)','Hoje (2)','Amanhã (2)','Depois de amanhã em diante (142)','Sem previsão (1)']);
 for(const v of ['vencida','depois','sem'])await e.marca('previsao_entrega',v,false);
 assert.deepEqual(e.corpo(),{...corpo,previsao:{grupos:['hoje','amanha'],de:null,ate:null}});
 await e.data('de','2026-12-16');assert.deepEqual(e.corpo().previsao,{grupos:['hoje','amanha'],de:'2026-12-16',ate:null});
 assert.equal(e.link('previsao_entrega').textContent,'Filtro ligado');
 await e.limpar('previsao_entrega');assert.deepEqual(e.corpo(),corpo);assert.equal(e.botao(),false);
 assert.equal(e.calls(LISTA).length+e.calls(EXCEL).length,0,'nada da rota do ERP');
 // A coluna que o grupo fecha: sem a linha e sem o Filtrar; nada dela vai no corpo.
 const x=await setup({me:{...EU,colunas:{pedidos:{ocultas:['total','previsao_entrega'],sem_layout:false}}}});
 assert.deepEqual([...x.layout().querySelectorAll('[data-pv-layout-filter]')].map(b=>b.dataset.pvLayoutFilter),FILTRA_NA_CONSULTA.filter(k=>k!=='total'&&k!=='previsao_entrega'));
 assert.equal(x.layout().querySelector('[data-pv-layout-row="total"],[data-pv-layout-row="previsao_entrega"]'),null);
 assert.equal('total' in x.corpo()||'previsao' in x.corpo(),false);
});

// 17/12/2026 (mesma regra do dono): o grupo que tira o Layout ("A pessoa usa o Layout nesta tabela" desmarcada) tira o
// arrumar das colunas, não o Filtrar das que ficam abertas — no lugar do Layout, o botão Filtros.
test('17/12 consulta without the Layout: the "Filtros" button lists only the open columns that filter, in their groups, with no box to show a column, no handle and no "Marcar todas"; Total and Previsão filter through it like through the Layout; Esc closes it',async()=>{
 const me={...EU,colunas:{pedidos:{ocultas:['cliente','produtos_categoria'],sem_layout:true}}};
 const e=await setup({me,quantos:b=>b.total?7:undefined}),{d}=e,corpo=e.corpo();
 assert.equal(d.querySelector('[data-pv-menu="layout"]'),null,'sem o botão Layout');
 const botao=d.querySelector('[data-pv-menu="filtros"]');assert.equal(botao.textContent.trim(),'Filtros');assert.equal(botao.getAttribute('aria-expanded'),'false');
 const box=e.layout();assert.equal(box.dataset.pvMenuBox,'filtros');assert.equal(box.getAttribute('aria-label'),'Filtros');
 assert.equal(d.querySelector('[data-pv-menu="filtros"]').getAttribute('aria-expanded'),'true');
 const linhas=[...box.querySelectorAll('[data-pv-layout-row]')].map(r=>r.dataset.pvLayoutRow);
 assert.deepEqual(linhas,FILTRA_NA_CONSULTA.filter(k=>k!=='produtos_categoria'),'só as abertas que filtram, na ordem de fábrica');
 assert.deepEqual([...box.querySelectorAll('[data-pv-layout-filter]')].map(b=>b.dataset.pvLayoutFilter),linhas);
 assert.deepEqual([...box.querySelectorAll('[data-pv-layout-grupo]')].map(g=>[g.dataset.pvLayoutGrupo,g.querySelector('.pv-layout-titulo').textContent]),[['pedido','Pedido'],['estoque','Estoque'],['logistica','Logística'],['envio','Envio'],['devolucao','Devolução'],['problemas','Problemas']]);
 assert.equal(box.querySelector('input,.ordem-alca,.ordem-original,[data-pv-layout-all],[data-pv-layout-none]'),null,'nada de mostrar, esconder ou arrumar colunas');
 assert.equal(box.querySelector('[data-pv-layout-row="total"]').textContent,'Total (R$)Filtrar');
 // O Total e a Previsão como pelo Layout.
 await e.abrir('total');await e.digita('250');
 assert.deepEqual(e.corpo(),{...corpo,total:{op:'maior',valor:'250.00'}});assert.equal(e.nota(),'7 pedidos com Total maior que R$ 250,00.');
 assert.equal(e.botao(),true,'o Filtros diz que há filtro ligado');assert.equal(e.link('total').textContent,'Filtro ligado');
 assert.equal(d.activeElement,e.valor(),'o foco fica no campo');
 await e.abrir('previsao_entrega');await e.marca('previsao_entrega','sem',false);
 assert.deepEqual(e.corpo().previsao,{grupos:['vencida','hoje','amanha','depois'],de:null,ate:null});assert.deepEqual(e.corpo().total,{op:'maior',valor:'250.00'});
 assert.equal(e.calls(LISTA).length,0);
 // Esc fecha; abrir de novo começa com as caixas fechadas, e os filtros continuam ligados.
 d.querySelector('[data-pv-menu-box="filtros"] input').dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));await settle();
 assert.equal(d.querySelector('[data-pv-menu-box]'),null);assert.equal(d.activeElement,d.querySelector('[data-pv-menu="filtros"]'));
 assert.equal(e.layout().querySelector('[data-pv-layout-box]'),null);assert.equal(e.link('previsao_entrega').textContent,'Filtro ligado');
 // Nenhuma coluna aberta filtra: nem o botão.
 const nada=await setup({me:{...EU,colunas:{pedidos:{ocultas:FILTRA_NA_CONSULTA,sem_layout:true}}}});
 assert.equal(nada.d.querySelector('[data-pv-menu="filtros"],[data-pv-menu="layout"]'),null);
});

test('M-912 Previsão de entrega: De and Até typed on the keyboard — the browser tells each digit (the year goes by 0002, 0020, 0202): nothing is read and the field is not redrawn until the date is whole and the typing stops; a half date is dropped on leaving; picked in the calendar it is at once',async()=>{
 const e=await setup(),{d,w}=e;await e.abrir('previsao_entrega');
 const campo=k=>e.caixa('previsao_entrega').querySelector(`[data-pv-previsao="${k}"]`);
 const tecla=(c,k,v)=>{c.dispatchEvent(new w.KeyboardEvent('keydown',{key:k,bubbles:true}));if(v!==undefined){c.value=v;c.dispatchEvent(new w.Event('change',{bubbles:true}));}};
 const n=e.listas().length,ate=campo('ate');ate.focus();
 for(const k of '2012')tecla(ate,k);
 for(const [k,v] of [['2','0002-12-20'],['0','0020-12-20'],['2','0202-12-20']])tecla(ate,k,v);
 await wait(800);assert.equal(e.listas().length,n,'ano pela metade: nada é lido, nem com a pausa');assert.equal(campo('ate'),ate,'o campo é o mesmo');
 tecla(ate,'6','2026-12-20');await settle();assert.equal(e.listas().length,n,'espera a pausa');assert.equal(campo('ate'),ate);
 await wait(800);await settle();assert.equal(e.listas().length,n+1);assert.deepEqual(e.corpo().previsao,{grupos:null,de:null,ate:'2026-12-20'});
 // O Enter vale na hora.
 let c=campo('de');c.focus();tecla(c,'6','2026-12-15');tecla(c,'Enter');await settle();assert.deepEqual(e.corpo().previsao,{grupos:null,de:'2026-12-15',ate:'2026-12-20'});
 // Do De para o Até sem pausa: os dois valem, numa leitura.
 const m=e.listas().length;c=campo('de');c.focus();tecla(c,'4','2026-12-14');const a2=campo('ate');a2.focus();tecla(a2,'1','2026-12-21');await wait(800);await settle();
 assert.deepEqual(e.corpo().previsao,{grupos:null,de:'2026-12-14',ate:'2026-12-21'});assert.equal(e.listas().length,m+1);
 // Pela metade e saiu: volta a data de antes, sem ler.
 c=campo('de');c.focus();tecla(c,'2','0002-12-14');c.blur();await wait(300);assert.equal(campo('de').value,'2026-12-14');assert.equal(e.listas().length,m+1);
 // Digitou e clicou em Limpar antes da espera: fica limpo.
 c=campo('de');c.focus();tecla(c,'1','2026-12-11');await e.limpar('previsao_entrega');await wait(800);await settle();assert.equal(e.corpo().previsao,undefined);assert.equal(campo('de').value,'');
 // Digitou e clicou numa caixinha: valem as duas coisas.
 c=campo('de');c.focus();tecla(c,'1','2026-12-11');const cx=e.caixa('previsao_entrega').querySelector('[data-pv-lvalue][value="sem"]');cx.click();await settle();await wait(300);
 const b=e.corpo().previsao;assert.equal(b.de,'2026-12-11');assert.equal(b.grupos.includes('sem'),false);
});

// ─── M-913 ───────────────────────────────────────────────────────────────────────────────────────
// Um pedido com a soma 0,00 (entrou 50, saiu 50) e um só com o número do marketplace: os dois têm reembolso.
const REEMBOLSOS={'310854':{pedido_bling:'310854',pedido_marketplace:'2000016301250687',valor:-50,n:1},'311214':{pedido_bling:'311214',pedido_marketplace:null,valor:0,n:2},'2611SEMNUMERO':{pedido_bling:null,pedido_marketplace:'2611SEMNUMERO',valor:12.5,n:1}};
const COM_REEMBOLSO=['2000016301250687','2611SEMNUMERO','310854','311214'];
const ordenado=b=>b.sim_nao?{...b,sim_nao:Object.fromEntries(Object.entries(b.sim_nao).map(([k,v])=>[k,{...v,numeros:[...v.numeros].sort()}]))}:b;
const CONTAGENS={previsao:{vencida:0,hoje:2,amanha:2,depois:142,sem:1},sim_nao:{reembolso:{sim:5,nao:142},video_envio:{sim:0,nao:147},video_devolucao:{sim:0,nao:147},devolucao:{sim:0,nao:147}}};

test('M-913 Reembolso: opening the box reads every refund once and asks the list to count (quer null), filtering nothing; only Sim = the orders with a refund, also the one whose sum is zero and the one that only has the marketplace number; only Não, none, both and Limpar',async()=>{
 const e=await setup({reembolso:REEMBOLSOS,contagens:CONTAGENS}),corpo=e.corpo(),antes=e.listas().length;
 assert.equal(e.todos().length,0,'sem a caixa nem o filtro, nada é lido');assert.equal('sim_nao' in corpo,false);
 const box=await e.abrir('reembolso');await settle();
 assert.equal(box.getAttribute('aria-label'),'Filtrar Reembolso');assert.equal(e.todos().length,1);
 assert.deepEqual(ordenado(e.corpo()),{...corpo,sim_nao:{reembolso:{numeros:COM_REEMBOLSO,quer:null}}});assert.equal(e.listas().length,antes+1);
 assert.deepEqual(e.opcoes('reembolso'),[['sim','Sim (5)',true],['nao','Não (142)',true]]);assert.equal(e.notaDe('reembolso'),'');
 assert.equal(e.botao(),false);assert.equal(e.link('reembolso').textContent,'Filtrar');
 const quer=()=>e.corpo().sim_nao?.reembolso?.quer;
 await e.marca('reembolso','nao',false);assert.equal(quer(),'sim');assert.deepEqual([...e.corpo().sim_nao.reembolso.numeros].sort(),COM_REEMBOLSO);
 assert.equal(e.botao(),true);assert.equal(e.link('reembolso').textContent,'Filtro ligado');
 await e.marca('reembolso','sim',false);assert.equal(quer(),'nenhum','nenhuma marcada: nenhum pedido, nunca a lista inteira');
 await e.marca('reembolso','nao',true);assert.equal(quer(),'nao');
 await e.todas('reembolso');assert.equal(quer(),null);assert.equal(e.botao(),false);
 await e.limpar('reembolso');assert.equal(quer(),'nenhum');assert.deepEqual(e.opcoes('reembolso').map(o=>o[2]),[false,false]);
 await e.todas('reembolso');assert.equal(e.todos().length,1,'uma leitura só por leitura do state');
 await e.marca('reembolso','nao',false);await e.atualizar();assert.equal(e.todos().length,2,'ligado, o Atualizar lê de novo');
 await e.abrir('reembolso');await e.todas('reembolso');await e.atualizar();assert.equal(e.todos().length,2,'desligado e com o menu fechado, não');assert.deepEqual(e.corpo(),corpo);
 assert.equal(e.calls(NUMEROS).length,0);assert.equal(e.comStatus().length,0);
});

test('M-913 Vídeo envio, Vídeo devolução and Devolução: one reading serves the three; each filter goes with its own numbers; with the boxes shut, only what is on stays in the body',async()=>{
 const e=await setup({numerosTodos:{video_envio:['310854','311299'],video_devolucao:['311214'],devolucao:[]}}),corpo=e.corpo();
 for(const k of ['video_envio','video_devolucao','devolucao'])await e.abrir(k);
 assert.equal(e.calls(NUMEROS).length,1);assert.equal(e.calls(NUMEROS)[0].method,'POST');assert.equal(e.todos().length,0);
 assert.deepEqual(e.corpo(),{...corpo,sim_nao:{video_envio:{numeros:['310854','311299'],quer:null},video_devolucao:{numeros:['311214'],quer:null},devolucao:{numeros:[],quer:null}}});
 assert.deepEqual([e.nomes('video_envio'),e.nomes('video_devolucao'),e.nomes('devolucao')],[['Sim (2)','Não (145)'],['Sim (1)','Não (146)'],['Sim (0)','Não (147)']]);
 await e.marca('video_envio','nao',false);await e.marca('devolucao','sim',false);
 assert.deepEqual(Object.entries(e.corpo().sim_nao).map(([k,v])=>[k,v.quer]),[['video_envio','sim'],['video_devolucao',null],['devolucao','nao']]);
 // Fechar a caixa do que só contava não pede a lista de novo quando nenhuma outra conta: os pedidos são os mesmos.
 const n=e.listas().length;e.link('video_envio').click();e.link('devolucao').click();await settle();assert.equal(e.listas().length,n,'as ligadas continuam no corpo com a caixa fechada');
 e.link('video_devolucao').click();await settle();assert.equal(e.listas().length,n,'a lista da tela já é a deste pedido');
 await e.atualizar();assert.deepEqual(Object.entries(e.corpo().sim_nao).map(([k,v])=>[k,v.quer]),[['video_envio','sim'],['devolucao','nao']]);
});

test('M-913 Status na plataforma: one box for each text the list counted, A–Z, "Sem status" last; it asks the Logística for the status only with the box open or the filter on; unticked texts go in `fora`; a text with no order any more stays in the menu',async()=>{
 const e=await setup(),corpo=e.corpo();
 assert.equal(e.calls(URGENTES).length,1);assert.equal(e.calls(URGENTES)[0].search,'','sem o filtro, a leitura de antes');
 await e.atualizar();assert.equal(e.comStatus().length,0);
 await e.abrir('status');
 assert.equal(e.calls(URGENTES).length,3);assert.equal(e.comStatus().length,1,'aberto no meio do state: lido de novo, com o status');
 assert.deepEqual(e.corpo(),{...corpo,status_plataforma:{casos:e.f.statusTodos,fora:[]}});
 assert.deepEqual(e.opcoes('status'),[['Pago | Pendente | Programado','Pago | Pendente | Programado (144)',true],['Pago | Pronto p/ envio | Aguardando NF','Pago | Pronto p/ envio | Aguardando NF (1)',true],['Processado','Processado (1)',true],['sem','Sem status (1)',true]]);
 assert.equal(e.botao(),false);
 await e.marca('status','Pago | Pendente | Programado',false);
 assert.deepEqual(e.corpo().status_plataforma.fora,['Pago | Pendente | Programado']);assert.equal(e.botao(),true);assert.equal(e.link('status').textContent,'Filtro ligado');
 await e.marca('status','sem',false);assert.deepEqual(e.corpo().status_plataforma.fora,['Pago | Pendente | Programado','sem']);
 assert.equal(e.comStatus().length,1,'marcar não lê de novo');
 // A lista mudou (outra Situação) e o texto desmarcado não tem mais pedido: continua no menu, com (0), para marcar de novo.
 e.f.contagens={...e.f.contagens,status:{Enviado:9,sem:1}};await e.atualizar();await e.abrir('status');
 assert.equal(e.comStatus().length,2,'com o filtro ligado, o Atualizar também pede o status');
 assert.deepEqual(e.opcoes('status').map(o=>o.slice(1)),[['Enviado (9)',true],['Pago | Pendente | Programado (0)',false],['Sem status (1)',false]]);
 await e.limpar('status');assert.deepEqual(e.corpo().status_plataforma.fora,['Enviado','Pago | Pendente | Programado','sem']);
 await e.todas('status');assert.deepEqual(e.corpo().status_plataforma.fora,[]);assert.equal(e.botao(),false);
 // Fechada e desligada: a próxima leitura volta a ser a de antes.
 e.link('status').click();await settle();await e.atualizar();assert.equal(e.calls(URGENTES).at(-1).search,'');assert.deepEqual(e.corpo(),corpo);
});

test('M-913 Status: on, it stays on without the count (the ERP of before answers no `contagens`)',async()=>{
 const e=await setup();await e.abrir('status');await e.marca('status','Processado',false);
 e.f.contagens=null;await e.atualizar();
 assert.deepEqual(e.corpo().status_plataforma.fora,['Processado']);assert.equal(e.link('status').textContent,'Filtro ligado');assert.equal(e.botao(),true);
 await e.abrir('status');assert.deepEqual(e.opcoes('status'),[['Processado','Processado',false]]);assert.equal(e.notaDe('status'),'Carregando…');
});

test('M-913: with a filter on the list waits for its reading (never asks with the old numbers), dims meanwhile and, when it fails, says which one with "Tentar de novo"; the box alone never holds the list',async()=>{
 for(const [k,rota,opcao,erro,falha] of [['video_envio',NUMEROS,'nao','Não foi possível ler os vídeos e devoluções agora.',f=>{f.numerosErro=true;}],['reembolso',REEMBOLSO,'nao','Não foi possível ler os reembolsos agora.',f=>{f.reembolsoErro=true;}],['status',URGENTES,'Processado','Não foi possível ler o status agora.',f=>{f.urgentesErro=true;}]]){
  const e=await setup({reembolso:REEMBOLSOS});await e.abrir(k);await e.marca(k,opcao,false);
  const n=e.listas().length;
  e.f.hold(rota);await e.atualizar();
  assert.equal(e.listas().length,n,`${k}: a lista espera`);assert.equal(e.esmaecida(),true,k);
  e.f.release(rota);await settle(20);assert.equal(e.listas().length,n+1,k);assert.equal(e.esmaecida(),false,k);assert.equal(e.erro(),'',k);
  falha(e.f);await e.atualizar();
  assert.equal(e.erro(),`${erro} Tentar de novo`,k);assert.equal(e.listas().length,n+1,`${k}: sem os números, a lista não é pedida`);
  await e.abrir(k);assert.equal(e.notaDe(k),'Não foi possível ler agora.',k);
  Object.assign(e.f,{numerosErro:false,reembolsoErro:false,urgentesErro:false});e.d.querySelector('[data-pv-retry]').click();await settle(20);
  assert.equal(e.erro(),'',k);assert.equal(e.listas().length,n+2,k);
  // Só a caixa aberta, nada desmarcado: a leitura que falha não segura a lista; a caixa diz que não deu.
  await e.abrir(k);await e.todas(k);falha(e.f);await e.atualizar();
  assert.equal(e.erro(),'',k);await e.abrir(k);assert.equal(e.notaDe(k),'Não foi possível ler agora.',k);
  const b=e.corpo();assert.equal(b.sim_nao?.[k].quer??null,null,k);assert.equal(b.status_plataforma?.fora.length??0,0,k);
 }
});

test('M-913 Status: a DaVinci that does not know the status yet (the API of before) says it could not be read, and the Logística filter goes on working',async()=>{
 const e=await setup({statusTodos:null});await e.abrir('status');assert.equal(e.notaDe('status'),'Não foi possível ler agora.');assert.equal(e.erro(),'');
 assert.equal('status_plataforma' in e.corpo(),false);
 await e.abrir('logistica');assert.ok(e.caixa('logistica').querySelectorAll('[data-pv-lvalue]').length>1);
});

test('M-913: the Excel of the filtered list waits for the readings and takes the same body, without what only counts; a reading that fails says so and no spreadsheet comes; with marked orders it does not wait',async()=>{
 const e=await setup({reembolso:REEMBOLSOS,numerosTodos:{video_envio:['310854'],video_devolucao:[],devolucao:[]}}),{d}=e;
 await e.abrir('video_envio');await e.marca('video_envio','nao',false);await e.abrir('status');await e.marca('status','Processado',false);await e.abrir('reembolso');
 const b=await e.excel();
 assert.deepEqual(b.sim_nao,{video_envio:{numeros:['310854'],quer:'sim'}},'o Reembolso só contava: fica de fora');assert.deepEqual(b.status_plataforma,{casos:e.f.statusTodos,fora:['Processado']});
 assert.equal(b.colunas.includes('status')||b.colunas.includes('video_envio')||b.colunas.includes('devolucao'),false,'só da tela, como antes');assert.ok(b.colunas.includes('reembolso'));
 assert.equal(e.downloads.at(-1),'pedidos.xlsx');
 // A leitura ainda no caminho: a planilha espera e sai com os números dela.
 const n=e.calls(EXCEL).length;e.f.numerosTodos.video_envio=['310854','311299'];e.f.hold(NUMEROS);e.f.hold(URGENTES);await e.atualizar();
 d.querySelector('[data-pv-excel]').click();await settle(20);assert.equal(e.calls(EXCEL).length,n,'espera');
 e.f.release(NUMEROS);await settle(20);assert.equal(e.calls(EXCEL).length,n,'espera também o status');
 e.f.release(URGENTES);await settle(30);assert.equal(e.calls(EXCEL).length,n+1);assert.deepEqual(e.calls(EXCEL).at(-1).body.sim_nao.video_envio.numeros,['310854','311299']);
 // A leitura falhou: nenhuma planilha, e o motivo.
 e.f.numerosErro=true;await e.atualizar();d.querySelector('[data-pv-excel]').click();await settle(20);
 assert.equal(e.calls(EXCEL).length,n+1);assert.equal(e.aviso(),'Não foi possível ler os vídeos e devoluções agora.');
 e.f.numerosErro=false;e.f.urgentesErro=true;await e.atualizar();d.querySelector('[data-pv-excel]').click();await settle(20);
 assert.equal(e.calls(EXCEL).length,n+1);assert.equal(e.aviso(),'Não foi possível ler o status agora.');
 // Com pedidos marcados a planilha é só deles: nada trava.
 await e.change(d.querySelector('[data-pv-pick]'),true);d.querySelector('[data-pv-excel]').click();await settle(20);
 assert.equal(e.calls(EXCEL).length,n+2);assert.equal(e.calls(EXCEL).at(-1).body.marcados.length,1);
});

test('M-913: a refund put in or taken out in the window of the order refreshes the numbers of the filter that is on',async()=>{
 const e=await setup({reembolso:REEMBOLSOS});await e.abrir('reembolso');await e.marca('reembolso','nao',false);
 let reler;e.w.prPedidoAbrirDeMentira=(n,f)=>{reler=f;};e.w.eval('prPedidoAbrir=(n,f)=>window.prPedidoAbrirDeMentira(n,f)');
 e.d.querySelector('[data-pv-reembolso-abrir]').click();await settle();const n=e.todos().length;
 e.f.reembolso['311299']={pedido_bling:'311299',pedido_marketplace:null,valor:10,n:1};reler();await settle(20);
 assert.equal(e.todos().length,n+1);assert.ok(e.corpo().sim_nao.reembolso.numeros.includes('311299'));
});

test('M-913: what is saved with the box shut and the filter off also counts — the next time the box opens the numbers are read again (refund, also from the Reembolsos subtab, and the return window)',async()=>{
 const e=await setup({reembolso:REEMBOLSOS,numerosTodos:{video_envio:[],video_devolucao:[],devolucao:[]}}),{w}=e;
 await e.abrir('reembolso');await e.abrir('devolucao');for(const k of ['reembolso','devolucao'])e.link(k).click();await settle();
 const r=e.todos().length,x=e.calls(NUMEROS).length;
 let reler;w.prPedidoAbrirDeMentira=(n,f)=>{reler=f;};w.eval('prPedidoAbrir=(n,f)=>window.prPedidoAbrirDeMentira(n,f)');
 e.d.querySelector('[data-pv-reembolso-abrir]').click();await settle();
 e.f.reembolso['311299']={pedido_bling:'311299',pedido_marketplace:null,valor:-50,n:1};reler();await settle(20);assert.equal(e.todos().length,r,'sem o filtro em uso, não lê à toa');
 await e.abrir('reembolso');await settle(20);assert.equal(e.todos().length,r+1);assert.ok(e.corpo().sim_nao.reembolso.numeros.includes('311299'));
 // A janela da devolução, com a caixa aberta: lê na hora.
 await e.abrir('devolucao');await settle();const y=e.calls(NUMEROS).length;e.f.numerosTodos.devolucao=['310854'];
 w.eval("pdvNaLinha({modo:'devolucao',numero:'310854',venda:{}},{devolucao_em:'2026-12-15T12:00:00Z'})");await settle(20);
 assert.equal(e.calls(NUMEROS).length,y+1);assert.deepEqual(e.corpo().sim_nao.devolucao.numeros,['310854']);assert.ok(y>=x);
});

// 17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo / porque eu marquei todos e mesmo assim nao
// apareceu", "se marcar que e para ver e para ver", "não pode ter uma trava"): quem só consulta ganha o Filtrar das cinco
// colunas. A tela manda só a escolha; os números da lista inteira são do servidor (services/pedidos_consulta, com os
// testes em test_pedidos_consulta.py), que os manda ao ERP sem eles chegarem ao navegador.
const SIM_NAO_CONSULTA=['video_envio','video_devolucao','devolucao','reembolso'];
test('17/12 consulta: the Filtrar of Vídeo envio, Vídeo devolução, Devolução and Reembolso — each box asks the list to count with only the choice ({quer}, never numbers), one list read per change; ticking narrows; no whole-list reading, nothing barred, the list never stuck',async()=>{
 const e=await setup({me:EU,reembolso:REEMBOLSOS,contagens:CONTAGENS});
 assert.deepEqual([...e.layout().querySelectorAll('[data-pv-layout-filter]')].map(b=>b.dataset.pvLayoutFilter),FILTRA_NA_CONSULTA);
 const corpo=e.corpo();assert.equal('sim_nao' in corpo,false);
 let n=e.listas().length;
 for(const k of SIM_NAO_CONSULTA){
  await e.abrir(k);await settle();
  assert.equal(e.listas().length,++n,`${k}: uma leitura da lista`);assert.deepEqual(e.corpo().sim_nao[k],{quer:null},k);
  assert.equal(e.notaDe(k),'',`${k}: sem "Carregando…"`);assert.equal(e.link(k).textContent,'Filtrar',k);
 }
 assert.deepEqual(e.corpo(),{...corpo,sim_nao:{video_envio:{quer:null},video_devolucao:{quer:null},devolucao:{quer:null},reembolso:{quer:null}}});
 assert.deepEqual(SIM_NAO_CONSULTA.map(e.nomes),[['Sim (0)','Não (147)'],['Sim (0)','Não (147)'],['Sim (0)','Não (147)'],['Sim (5)','Não (142)']]);
 await e.marca('reembolso','nao',false);
 assert.equal(e.listas().length,++n);assert.deepEqual(e.corpo().sim_nao.reembolso,{quer:'sim'});
 assert.equal(e.link('reembolso').textContent,'Filtro ligado');assert.equal(e.botao(),true);
 await e.marca('video_envio','sim',false);assert.equal(e.listas().length,++n);assert.deepEqual(e.corpo().sim_nao.video_envio,{quer:'nao'});
 await e.limpar('devolucao');assert.equal(e.listas().length,++n);assert.deepEqual(e.corpo().sim_nao.devolucao,{quer:'nenhum'});
 assert.ok(e.listas().every(c=>Object.values(c.body.sim_nao||{}).every(v=>!('numeros' in v))),'nenhum número sai do navegador');
 // Nada da lista inteira foi lido nem barrado (a /reembolso com numeros null chegaria ao dublê: a pessoa pode lê-la).
 assert.equal(e.calls(NUMEROS).length+e.todos().length+e.comStatus().length,0);assert.deepEqual(e.barrados(),[]);
 assert.equal(e.erro(),'');assert.equal(e.esmaecida(),false);
 // Com as caixas fechadas, só as ligadas seguem no corpo; o Atualizar lê a lista de novo, com elas.
 for(const k of SIM_NAO_CONSULTA)if(e.caixa(k))e.link(k).click();await settle();
 await e.atualizar();assert.equal(e.listas().length,n+1);
 assert.deepEqual(e.corpo().sim_nao,{video_envio:{quer:'nao'},devolucao:{quer:'nenhum'},reembolso:{quer:'sim'}});
 assert.deepEqual(e.barrados(),[]);
});

test('17/12 consulta: the Filtrar of Chamado sends only the ticked options ({marcados}); the server reads the claims — nothing of the whole list is read or barred, the box never says "Carregando…" and the list is read once per change',async()=>{
 const e=await setup({me:EU});const corpo=e.corpo();let n=e.listas().length;
 const box=await e.abrir('chamado');assert.equal(box.getAttribute('aria-label'),'Filtrar Chamado');
 assert.deepEqual(e.opcoes('chamado'),[['aberto','Aberto',true],['resolvido','Encerrado',true],['sem','Sem chamado',true]]);
 assert.equal(e.notaDe('chamado'),'');assert.equal(e.listas().length,n,'abrir a caixa não filtra nada');
 await e.marca('chamado','resolvido',false);assert.equal(e.listas().length,++n);assert.deepEqual(e.corpo().chamado,{marcados:['aberto','sem']});
 await e.marca('chamado','sem',false);assert.equal(e.listas().length,++n);assert.deepEqual(e.corpo(),{...corpo,chamado:{marcados:['aberto']}});
 assert.equal(e.link('chamado').textContent,'Filtro ligado');assert.equal(e.notaDe('chamado'),'');
 await e.limpar('chamado');assert.deepEqual(e.corpo().chamado,{marcados:[]});
 await e.todas('chamado');assert.deepEqual(e.corpo(),corpo,'as três marcadas: sem filtro');
 assert.equal(e.calls('/api/chamados/por-pedidos').length,0);assert.deepEqual(e.barrados(),[]);assert.equal(e.erro(),'');assert.equal(e.esmaecida(),false);
 // A coluna à vista lê só os chamados da página (a rota da cerca); a leitura dela que falha não vira nota no Filtrar,
 // que não depende dela.
 await e.change(e.layout().querySelector('[data-pv-column="chamado"]'),true);await settle(20);
 assert.ok(e.calls('/api/pedidos-venda/chamados').every(c=>Array.isArray(c.body.pedidos)&&c.body.pedidos.length<=50));
 assert.ok(e.calls('/api/pedidos-venda/chamados').length>=1);
 await e.abrir('chamado');await e.marca('chamado','aberto',false);assert.deepEqual(e.corpo().chamado,{marcados:['resolvido','sem']});
 assert.equal(e.notaDe('chamado'),'');assert.equal(e.erro(),'');assert.deepEqual(e.barrados(),[]);
});

test('17/12 consulta: a refund put in or taken out in the window reads the list again when the filter is on (the server reads the numbers), and only then; a list that comes without the count (the server took the column out) does not stay in "Carregando…"',async()=>{
 const e=await setup({me:EU,reembolso:REEMBOLSOS,contagens:CONTAGENS}),{w}=e;
 let reler;w.prPedidoAbrirDeMentira=(nn,f)=>{reler=f;};w.eval('prPedidoAbrir=(n,f)=>window.prPedidoAbrirDeMentira(n,f)');
 e.d.querySelector('[data-pv-reembolso-abrir]').click();await settle();
 let n=e.listas().length;reler();await settle(20);assert.equal(e.listas().length,n,'sem o filtro em uso, a lista não é lida à toa');
 await e.abrir('reembolso');await e.marca('reembolso','nao',false);e.link('reembolso').click();await settle();
 n=e.listas().length;reler();await settle(20);
 assert.equal(e.listas().length,n+1,'o mesmo corpo, lido de novo');assert.deepEqual(e.corpo().sim_nao,{reembolso:{quer:'sim'}});
 assert.equal(e.todos().length,0);assert.deepEqual(e.barrados(),[]);
 // O servidor tirou a coluna (o grupo a fechou com a aba aberta): sem contagem, a caixa não fica esperando.
 e.f.tira=['video_envio'];await e.abrir('video_envio');await settle();
 assert.deepEqual(e.nomes('video_envio'),['Sim','Não']);assert.equal(e.notaDe('video_envio'),'');
});

// 17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo / porque eu marquei todos e mesmo assim nao
// apareceu", "se marcar que e para ver e para ver", "não pode ter uma trava"): o Filtrar do Status na plataforma também para
// quem só consulta, com a coluna aberta no grupo (com ou sem o Controle de Estoque). A tela não lê os casos da Logística
// (são todos os pedidos, fora da cerca dela): manda `casos` vazio e só os textos desmarcados; o servidor do DaVinci põe os
// casos e o ERP conta e filtra na cerca dela (test_pedidos_consulta.py). As opções são as da contagem da lista.
const CONTAGENS_COM_STATUS={previsao:{vencida:0,hoje:2,amanha:2,depois:142,sem:1},status:{Enviado:3,'Pago | Pendente | Programado':2,sem:1}};
test('17/12 consulta: the Status na plataforma Filtrar for who only consults — never reads the Logística cases (no urgentes call), sends empty `casos` and the unticked texts to the DaVinci route, the options and counts come from the list; the list never waits; a group that closes Status has no row and sends nothing',async()=>{
 const e=await setup({me:EU,contagens:CONTAGENS_COM_STATUS}),corpo=e.corpo();
 assert.equal('status_plataforma' in corpo,false,'com a caixa fechada e nada desmarcado, nada vai');
 const n=e.listas().length;
 await e.abrir('status');
 assert.equal(e.calls(URGENTES).length,0,'nenhuma leitura dos casos');
 assert.equal(e.listas().length,n+1,'abrir pede a contagem à lista');
 assert.deepEqual(e.corpo(),{...corpo,status_plataforma:{casos:{},fora:[]}});
 assert.deepEqual(e.opcoes('status'),[['Enviado','Enviado (3)',true],['Pago | Pendente | Programado','Pago | Pendente | Programado (2)',true],['sem','Sem status (1)',true]]);
 assert.equal(e.notaDe('status'),'');assert.equal(e.botao(),false);
 await e.marca('status','Enviado',false);
 assert.deepEqual(e.corpo().status_plataforma,{casos:{},fora:['Enviado']});
 assert.equal(e.link('status').textContent,'Filtro ligado');assert.equal(e.botao(),true);
 // O Atualizar com o filtro ligado: a lista vem de novo na hora, sem esperar leitura nenhuma.
 const m=e.listas().length;await e.atualizar();
 assert.equal(e.listas().length,m+1);assert.equal(e.esmaecida(),false);assert.equal(e.erro(),'');
 assert.deepEqual(e.corpo().status_plataforma,{casos:{},fora:['Enviado']});
 assert.equal(e.calls(URGENTES).length+e.comStatus().length,0);
 await e.abrir('status');await e.todas('status');assert.deepEqual(e.corpo().status_plataforma,{casos:{},fora:[]});assert.equal(e.botao(),false);
 // Fechada a caixa e nada desmarcado: a lista de antes.
 e.link('status').click();await settle();await e.atualizar();assert.deepEqual(e.corpo(),corpo);
 // Sem a contagem ainda (a lista não chegou ou não a trouxe): "Carregando…", nunca "Não foi possível ler agora.".
 const sem=await setup({me:EU});await sem.abrir('status');assert.equal(sem.notaDe('status'),'Carregando…');
 // Sem o Controle de Estoque: o mesmo Filtrar (só a coluna do grupo decide).
 const semEstoque=await setup({me:{...EU,permissions:{erp_pedidos:{view:true}}},contagens:CONTAGENS_COM_STATUS});
 assert.ok(semEstoque.link('status'));
 // O grupo que fecha o Status: sem a linha, sem o Filtrar e nada dele no corpo.
 const fechada=await setup({me:{...EU,colunas:{pedidos:{ocultas:['status'],sem_layout:false}}},contagens:CONTAGENS_COM_STATUS});
 assert.equal(fechada.layout().querySelector('[data-pv-layout-row="status"]'),null);
 assert.equal('status_plataforma' in fechada.corpo(),false);
});

// 16/12/2026 (Eduardo, na tela do Churchill: "fica nessa", o Filtrar do Monitorar parado em "Carregando…"): o ramo da
// consulta não lia o Monitorar (nem a Localização e a Nota que ela ganhou de manhã). Quem só consulta com o Layout
// liberado começa nas colunas de trabalho (`padrao`, sem o Monitorar).
const COLUNAS_DE_TRABALHO=['data','cliente','plataforma','conta','situacao','produtos','sku','qtd','status','previsao_entrega','envio','corte','imprimir','etiqueta','tag_envio','impressao'];
const DA_LOGISTICA={...EU,name:'logistica',permissions:{controle_estoque:{view:true,edit:true},erp_pedidos:{view:true},logistica:{view:true}},stock_tags:['cd','pi'],colunas:{pedidos:{ocultas:[],sem_layout:false,padrao:COLUNAS_DE_TRABALHO}}};
test('16/12 consulta: the Monitorar Filtrar reads the groups even with the column hidden; a marked group filters the list; the column and Localização read too',async()=>{
 const e=await setup({me:DA_LOGISTICA}),{d}=e,coluna=k=>e.layout().querySelector(`[data-pv-column="${k}"]`);
 assert.equal(coluna('logistica').checked,false,'o Monitorar começa fora (colunas de trabalho)');
 assert.equal(e.calls(URGENTES).length,0,'sem a coluna e sem o Filtrar aberto, não lê');
 await e.abrir('logistica');await settle(20);
 assert.deepEqual(e.nomes('logistica'),['Problemas sem chamado (1)','Problemas (2)','Sem regra (0)','Divergência (1)','Correios parados (1)','Monitorar (1)']);
 assert.equal(e.notaDe('logistica'),'','sem "Carregando…"');
 assert.equal(e.calls(URGENTES).length,1);
 const antes=e.listas().length;
 await e.marca('logistica','problemas_sem_chamado',true);await settle(20);
 assert.equal(e.listas().length,antes+1,'a lista é lida de novo');
 assert.deepEqual(e.corpo().numeros,['310854'],'com os pedidos do grupo marcado');
 await e.limpar('logistica');await settle(20);
 await e.change(coluna('logistica'),true);await settle(20);
 assert.ok([...d.querySelectorAll('th')].some(th=>th.textContent.trim()==='Monitorar'),'a coluna aparece');assert.equal(e.calls(URGENTES).length,1,'a coluna usa a mesma leitura');
 await e.change(coluna('localizacao'),true);await settle(20);
 assert.ok(e.calls('/api/pedidos-venda/logistica').length>=1,'a Localização lê o DaVinci');
});
