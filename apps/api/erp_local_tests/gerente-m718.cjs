// M-718 (10/12/2026, Prévia 132): Estoque › Gerente, com as telas de verdade do ERP (os arquivos na ordem do
// index.html) num navegador de mentira (jsdom), no molde do movimentacao.cjs. Nada sai daqui: o fetch dublê
// responde o /api/auth/me, o state e as rotas do Estoque, e guarda o que a tela pediu. O quadro do Gerente (a
// página /gerente do DaVinci) não carrega no jsdom: o teste confere o endereço e que é SEMPRE o mesmo quadro.
//   NODE_PATH=…/apps/web/node_modules node erp_local_tests/gerente-m718.cjs
process.env.TZ='UTC';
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
const plain=v=>JSON.parse(JSON.stringify(v));
const ORIGEM='http://127.0.0.1:8765';

function fake(){
 const f={calls:[],me:null,
  state:{products:[{sku:'dg088.ci',name:'Celular DG088',kind:'simple',components:[],balances:[{depot:'geral',physical:'9',reserved:'0',available:'9'}]}],deposits:[{id:'geral',name:'Geral'}],orders:[],purchases:[],movements:[],events:[],accounts:[]}};
 f.handle=async(url,options={})=>{
  const u=new URL(url,ORIGEM);
  f.calls.push(u.pathname);
  const reply=(status,data)=>({ok:status<400,status,json:async()=>plain(data)});
  if(u.pathname==='/api/auth/me')return reply(200,f.me);
  if(u.pathname==='/api/erp-local/state')return reply(200,f.state);
  if(u.pathname==='/api/estoque/movimentacao')return reply(200,{data:[],periodo:{},tags_envio:[]});
  if(u.pathname==='/api/estoque/consulta')return reply(200,{data:[],tags_envio:[]});
  if(u.pathname==='/api/estoque/conferencia')return reply(200,{data:[]});
  return reply(404,{});
 };
 return f;
}
// portao: atrás do portão do DaVinci (o /me decide o nível); sem ele, o ERP local aberto sozinho (completo).
async function setup({me=null,portao=true,busca='?embed=1',hash='products'}={}){
 const pagina=portao?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html;
 const dom=new JSDOM(pagina,{url:`${ORIGEM}/erp${busca}#${hash}`,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake();f.me=me;
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(code+`
;window.__g={nivel:()=>erpNivel,barrados:()=>erpBarrados.slice(),render:()=>render(),vista:()=>productsView,pagina:()=>page,editing:()=>editingProduct,unsaved:()=>productUnsaved()};`);
 await settle(14);
 const e={dom,w,d,f,g:w.__g};
 e.abas=()=>[...d.querySelectorAll('#products-view-tabs [role=tab]')].map(b=>b.textContent);
 e.aba=nome=>[...d.querySelectorAll('#products-view-tabs [role=tab]')].find(b=>b.textContent===nome);
 e.clicar=async nome=>{e.aba(nome).click();await settle();};
 e.moldura=()=>d.getElementById('gerente-moldura');
 e.quadro=()=>d.querySelector('#gerente-moldura iframe[data-gerente-quadro]');
 e.quadroEstoque=()=>d.querySelector('#gerente-moldura iframe[data-gerente-quadro="estoque"]');
 e.mensagem=async(data,{origin=ORIGEM,source=w}={})=>{w.dispatchEvent(new w.MessageEvent('message',{data,origin,source}));await settle();};
 return e;
}
const ADMIN={id:'u-adm',name:'adm',role:'admin',status:'active',permissions:{},stock_tags:[],erp:true,erp_movimentacao:false};
// O operador da tag .pi (só a Movimentação), sem nada da Vendas.
const OPERADOR={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true}},stock_tags:['pi'],erp:false,erp_movimentacao:true};
const comPermissoes=(extra)=>({...OPERADOR,permissions:{...OPERADOR.permissions,...extra}});
// Quem não abre o Estoque no nível restrito (só o Pedidos de consulta), mesmo vendo a Vendas.
const SO_PEDIDOS={...OPERADOR,id:'u-ped',name:'so pedidos',erp_movimentacao:false,erp_pedidos:true,
 permissions:{erp_pedidos:{view:true},tabela_precos:{view:true},tabela_precos_tarefas:{view:true}}};

test('M-718 itens 1 e 5 + M-795: o administrador (o ERP inteiro, dentro do DaVinci) vê "Gerente" como 1ª aba e o Estoque abre nele, sem ler nada a mais',async()=>{
 const e=await setup({me:ADMIN}),{d,f,g}=e;
 assert.equal(g.nivel(),'completo');
 assert.deepEqual([...d.querySelectorAll('#products-view-tabs [data-products-view]')].map(b=>b.textContent),['Gerente','Anúncios','Conferência','Movimentação','Produto x Anúncio','Produtos']);
 assert.equal(f.calls.filter(c=>c==='/api/auth/me').length,1,'o /me do portão, só ele');
 // M-795 (11/12/2026): o Estoque abre no Gerente (até 11/12, em Produtos, e o quadro só nascia no clique).
 assert.equal(d.querySelector('#products-view-tabs .active').textContent,'Gerente');assert.equal(g.vista(),'gerente');
 assert.ok(e.moldura()&&e.moldura().hidden===false,'o quadro nasce com a tela');
});

test('M-718: o ERP local aberto sozinho (sem o DaVinci em volta) não tem o Gerente',async()=>{
 const e=await setup({portao:false,busca:''}),{d,g}=e;
 assert.equal(g.nivel(),'completo');
 d.querySelector('nav [data-page=products]').click();await settle();
 assert.deepEqual([...d.querySelectorAll('#products-view-tabs [data-products-view]')].map(b=>b.textContent),['Anúncios','Conferência','Movimentação','Produto x Anúncio','Produtos']);
});

test('M-718 itens 1 e 2: a aba abre o quadro do Gerente do Estoque fora do #content; trocar de aba e redesenhar não recarrega o quadro',async()=>{
 const e=await setup({me:ADMIN}),{d,w,f,g}=e;
 const antes=f.calls.length;
 await e.clicar('Gerente');
 assert.equal(d.querySelector('#products-view-tabs .active').textContent,'Gerente');
 assert.equal(d.body.dataset.productsTab,'gerente');
 const content=d.getElementById('content');
 // O #content fica só com as abas e o lugar do quadro.
 assert.deepEqual([...content.children].map(el=>el.id||Object.keys(el.dataset).join(',')),['products-view-tabs','gerenteLugar']);
 const moldura=e.moldura(),quadro=e.quadro();
 assert.ok(moldura&&quadro,'o quadro nasceu');
 assert.equal(moldura.previousElementSibling,content,'logo depois do #content, fora dele');
 assert.equal(moldura.hidden,false);
 assert.equal(quadro.getAttribute('src'),'/gerente?area=estoque&aba=tarefas');
 assert.equal(quadro.title,'Gerente do Estoque');
 assert.ok(parseInt(quadro.style.height,10)>=420,'a altura que sobra da janela (no mínimo 420px)');
 assert.deepEqual(f.calls.slice(antes),[],'o ERP não pede nada: quem lê as tarefas é a página do DaVinci');
 // O redesenho de cada minuto (e qualquer outro) refaz o #content, nunca o quadro.
 g.render();await settle();g.render();await settle();
 assert.equal(e.quadro(),quadro,'o mesmo quadro');assert.equal(quadro.getAttribute('src'),'/gerente?area=estoque&aba=tarefas');
 assert.equal(e.moldura().hidden,false);
 // Outra aba: o quadro só some (sem recarregar); de volta, o mesmo.
 await e.clicar('Produtos');
 assert.equal(e.moldura().hidden,true);assert.equal(d.body.dataset.productsTab,'products');
 await e.clicar('Conferência');
 assert.equal(e.moldura().hidden,true);
 await e.clicar('Gerente');
 assert.equal(e.moldura().hidden,false);assert.equal(e.quadro(),quadro);assert.equal(d.querySelectorAll('#gerente-moldura').length,1);
 // Outra tela do ERP (o menu): some também.
 d.querySelector('nav [data-page=stock]').click();await settle();
 assert.equal(g.pagina(),'stock');assert.equal(e.moldura().hidden,true);
 assert.equal(w.__g.barrados().length,0);
});

test('M-718: no nível restrito, a aba é de quem abre o Estoque ("quem já vê a tela"), sem outro /me',async()=>{
 // A Movimentação: Gerente logo depois dela (sem nenhuma permissão da Vendas). 11/12/2026: sem a Conferência, que é
 // só do administrador.
 let e=await setup({me:OPERADOR});
 assert.equal(e.g.nivel(),'movimentacao');assert.deepEqual(e.abas(),['Gerente','Movimentação']);
 // Só a Produtos de consulta: Produtos e Gerente.
 e=await setup({me:{...OPERADOR,erp_movimentacao:false,erp_produtos:true}});
 assert.deepEqual(e.abas(),['Gerente','Produtos']);
 // Quem não abre o Estoque (só o Pedidos de consulta) não vê, mesmo com as permissões da Vendas.
 e=await setup({me:SO_PEDIDOS});
 assert.ok(!e.abas().includes('Gerente'));
 // As duas abas do Estoque: Produtos, Movimentação e Gerente.
 e=await setup({me:{...OPERADOR,erp_produtos:true}});
 assert.deepEqual(e.abas(),['Gerente','Movimentação','Produtos']);
 // Entrar: o quadro, e nenhuma rota fora das da Movimentação (o /me só o do portão).
 const {d,f}=e;
 await e.clicar('Gerente');
 assert.equal(d.querySelector('#products-view-tabs [aria-selected=true]').textContent,'Gerente');
 assert.equal(d.body.dataset.productsTab,'gerente');
 assert.equal(e.quadro().getAttribute('src'),'/gerente?area=estoque&aba=tarefas');assert.equal(e.moldura().hidden,false);
 assert.equal(f.calls.filter(c=>c==='/api/auth/me').length,1);
 assert.equal(e.g.barrados().length,0);
 const quadro=e.quadro();
 await e.clicar('Movimentação');
 assert.equal(e.moldura().hidden,true);assert.ok(d.querySelector('[data-mov-tela]'));
 await e.clicar('Gerente');
 assert.equal(e.quadro(),quadro);assert.equal(e.moldura().hidden,false);
 // 11/12/2026: o Gerente não depende da rota da Conferência (que agora é só do administrador): nunca a pediu.
 assert.ok(!f.calls.includes('/api/estoque/conferencia'),JSON.stringify(f.calls));assert.equal(e.g.barrados().length,0);
});

test('M-718 (sino): a mensagem erp-abrir-gerente abre Estoque › Gerente › Resumo; só do próprio site e da moldura',async()=>{
 const e=await setup({me:ADMIN}),{d,w,g}=e;
 // M-795: o Estoque abre no Gerente; o teste parte da aba Produtos.
 assert.equal(g.vista(),'gerente');await e.clicar('Produtos');
 assert.equal(g.vista(),'products');
 // De outro site, ou de quem não é a moldura: nada.
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'resumo'},{origin:'https://outro.exemplo'});
 assert.equal(g.vista(),'products');assert.equal(e.moldura().hidden,true);
 const estranho=new JSDOM('').window;
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'resumo'},{source:estranho});
 assert.equal(g.vista(),'products');estranho.close();
 // Da moldura: abre no Resumo.
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'resumo'});
 assert.equal(g.vista(),'gerente');assert.equal(d.querySelector('#products-view-tabs .active').textContent,'Gerente');
 const quadro=e.quadro();
 assert.equal(quadro.getAttribute('src'),'/gerente?area=estoque&aba=resumo');
 // De outra aba, a mesma mensagem volta ao Gerente e o quadro (o mesmo) recarrega no Resumo.
 await e.clicar('Produtos');
 quadro.setAttribute('src','/gerente?area=estoque&aba=tarefas');
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'resumo'});
 assert.equal(e.quadro(),quadro);assert.equal(quadro.getAttribute('src'),'/gerente?area=estoque&aba=resumo');assert.equal(e.moldura().hidden,false);
 // Sub-aba estranha = Tarefas.
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'<b>x</b>'});
 assert.equal(quadro.getAttribute('src'),'/gerente?area=estoque&aba=tarefas');
 assert.match(w.location.hash,/^#products$/);
});

test('M-718 (sino): quem não vê o Gerente não abre pela mensagem',async()=>{
 const e=await setup({me:SO_PEDIDOS}),{g}=e;
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'resumo'});
 // M-792 (11/12/2026): ele abre a tela Pedidos, que entra no Gerente DA PEDIDOS (o quadro dela); o do Estoque, nunca.
 assert.notEqual(g.vista(),'gerente');assert.equal(e.quadroEstoque(),null);assert.ok(!e.abas().includes('Gerente'));
});

test('M-718 (sino): a primeira carga com ?gerente=resumo abre o Resumo e o ?gerente= sai do endereço',async()=>{
 for(const me of [ADMIN,OPERADOR]){
  const e=await setup({me,busca:'?embed=1&gerente=resumo'}),{d,w,g}=e;
  assert.equal(g.vista(),'gerente',me.role);
  assert.equal(d.querySelector('#products-view-tabs [aria-selected=true]').textContent,'Gerente');
  assert.equal(e.quadro().getAttribute('src'),'/gerente?area=estoque&aba=resumo');
  assert.equal(w.location.search,'?embed=1');assert.equal(w.location.hash,'#products');
 }
 // Sem a permissão: o Estoque de sempre.
 const s=await setup({me:SO_PEDIDOS,busca:'?embed=1&gerente=resumo'});
 assert.notEqual(s.g.vista(),'gerente');assert.equal(s.quadroEstoque(),null);
});

test('M-718 (sino, revisão): o Voltar do ERP continua valendo depois da mensagem (o passo não some)',async()=>{
 const e=await setup({me:ADMIN}),{w,g}=e;
 await e.clicar('Movimentação');
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'resumo'});
 assert.equal(g.vista(),'gerente');
 // O Gerente é um passo do ERP como os outros (não apaga o state): o Voltar volta à Movimentação.
 assert.ok(w.history.state?.erpStep,'o passo do ERP continua no histórico');
 w.history.back();await settle(20);await new Promise(r=>setTimeout(r,50));await settle(20);
 assert.equal(g.vista(),'movimentacao');
});

test('M-718 (sino, revisão): com o cadastro do produto alterado, pergunta antes de abrir o Gerente',async()=>{
 const e=await setup({me:ADMIN}),{d,w,g}=e;
 await e.mensagem({tipo:'erp-abrir-produto',sku:'dg088.ci'});await settle(30);
 const form=d.getElementById('product-edit-form');assert.ok(form,'o cadastro abriu');
 const campo=form.querySelector('input[name="name"],input[type=text]:not([readonly])');assert.ok(campo);
 campo.value=campo.value+' MEXIDO';campo.dispatchEvent(new w.Event('input',{bubbles:true}));
 assert.equal(g.unsaved(),true);
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'resumo'});await settle(20);
 // A pergunta de sempre; até a resposta, o cadastro continua aberto.
 const sair=d.querySelector('[data-p2-sair="nao"]');assert.ok(sair,'"Salvar as alterações?"');
 assert.equal(g.editing(),'dg088.ci');assert.notEqual(g.vista(),'gerente');
 // "Cancelar": fica no cadastro.
 d.querySelector('[data-p2-sair=""]').click();await settle(20);
 assert.equal(g.editing(),'dg088.ci');assert.notEqual(g.vista(),'gerente');
 // "Não salvar": vai ao Gerente.
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'resumo'});await settle(20);
 d.querySelector('[data-p2-sair="nao"]').click();await settle(30);
 assert.equal(g.vista(),'gerente');assert.equal(g.editing(),null);
});

// M-795 (11/12/2026, regra do dono para toda tela com Gerente): o Gerente é a 1ª aba e é nele que o Estoque abre (1ª
// carga e F5); as demais em A–Z; quem não vê o Gerente abre na 1ª que vê. O link direto (#products/CÓDIGO) continua
// abrindo o cadastro. Dentro do Gerente, Tarefas | Resumo não muda (o quadro abre em Tarefas).
test('M-795: Estoque — Gerente first and the screen opens on it (also on F5); the others A–Z; a product link still opens the product; restricted too',async()=>{
 for(let vez=1;vez<=2;vez++){
  const e=await setup({me:ADMIN}),{d,g}=e;
  assert.deepEqual(e.abas(),['Gerente','Anúncios','Conferência','Movimentação','Produto x Anúncio','Produtos'],'vez '+vez);
  assert.equal(g.vista(),'gerente','vez '+vez);assert.equal(d.querySelector('#products-view-tabs .active').textContent,'Gerente');
  assert.equal(e.quadro().getAttribute('src'),'/gerente?area=estoque&aba=tarefas','Tarefas | Resumo como antes');
 }
 // O link direto: o produto do endereço, não o Gerente.
 const link=await setup({me:ADMIN,hash:'products/a001'});await settle(14);
 assert.equal(link.g.vista(),'products');assert.equal(link.g.pagina(),'products');
 // Outra tela no endereço: a entrada não mexe nela; a 1ª entrada no Estoque pelo menu abre no Gerente; depois, a aba
 // em que a pessoa estava continua quando ela volta.
 const outra=await setup({me:ADMIN,hash:'orders'}),od=outra.d;
 assert.equal(outra.g.pagina(),'orders');
 od.querySelector('nav [data-page=products]').click();await settle();
 assert.equal(outra.g.pagina(),'products');assert.equal(outra.g.vista(),'gerente');
 await outra.clicar('Movimentação');od.querySelector('nav [data-page=orders]').click();await settle();
 od.querySelector('nav [data-page=products]').click();await settle();assert.equal(outra.g.vista(),'movimentacao');
 // O ERP local aberto sozinho (fora do DaVinci) não tem o Gerente: a regra não vale e fica como era (Produtos).
 const sozinho=await setup({portao:false,busca:''});
 assert.deepEqual(sozinho.abas(),['Anúncios','Conferência','Movimentação','Produto x Anúncio','Produtos']);assert.equal(sozinho.g.vista(),'products');
 // Restrito (por tag), com Produtos de consulta e Movimentação: abre no Gerente, e a lista da Produtos só é lida no clique.
 const tres=await setup({me:{...OPERADOR,erp_produtos:true,permissions:{...OPERADOR.permissions,estoque_produtos:{view:true}}}});
 assert.equal(tres.g.nivel(),'movimentacao');
 assert.deepEqual(tres.abas(),['Gerente','Movimentação','Produtos']);assert.equal(tres.g.vista(),'gerente');
 const consultas=()=>tres.f.calls.filter(c=>c==='/api/estoque/consulta'||c?.path==='/api/estoque/consulta').length;
 assert.equal(consultas(),0,'nada da Produtos antes do clique');
 await tres.clicar('Produtos');assert.equal(tres.g.vista(),'consulta');assert.equal(consultas(),1,'uma leitura, no clique');
 await tres.clicar('Movimentação');assert.equal(tres.g.vista(),'movimentacao');
});
