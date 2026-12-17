// M-724 (10/12/2026, Prévia 136): Pedidos › Gerente, a subaba depois de "Manutenção | Pedidos", com as telas de
// verdade do ERP (os arquivos na ordem do index.html) num navegador de mentira (jsdom), no molde do gerente-m718.cjs
// e do pedidos2-subabas-reembolso-m693.cjs. Nada sai daqui: o fetch dublê (pedidos2_dubles.cjs) responde o
// /api/auth/me, o state e as rotas da Pedidos, e guarda o que a tela pediu. O quadro do Gerente (a página
// /gerente?area=pedidos do DaVinci) não carrega no jsdom: o teste confere o endereço e que é SEMPRE o mesmo quadro.
//   cd apps/api/erp_local_tests && PATH=/opt/homebrew/bin:$PATH node --test gerente-m724.cjs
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
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=12)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake}=require('./pedidos2_dubles.cjs');
const ORIGEM='http://127.0.0.1:8765';
const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>JSON.parse(JSON.stringify(data))});
const VAZIA={items:[],total:0,offset:0,limit:50,situations:{},opcoes:{plataformas:[],contas:[],equipes:[]}};

// O administrador liberado (o ERP inteiro).
const ADMIN={id:'u-adm',name:'adm',role:'admin',status:'active',permissions:{},stock_tags:[],erp:true,erp_movimentacao:false};
// Quem só consulta a Pedidos (a permissão erp_pedidos, o nível restrito), sem nada da Vendas.
// M-1015 (17/12/2026): com a linha Manutenção dos grupos (pedidos_manutencao; o /me: erp_manutencao), como os grupos
// que tinham a Pedidos depois da migração 0687.
const SO_PEDIDOS={id:'u-ped',name:'so pedidos',role:'user',status:'active',permissions:{erp_pedidos:{view:true},pedidos_manutencao:{view:true}},stock_tags:['pi'],
 erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,erp_manutencao:true,colunas:{}};
// O pessoal do estoque (coordenadora, 10/12): Controle de Estoque "ver" e a tag pi, sem a permissão erp_pedidos, com
// a Pedidos travada (services/acesso_colunas.da_pessoa: as colunas de trabalho, sem Layout e, desde 11/12, as três
// situações do armazém). O /me como a API o monta desde a migração do estoque para a tela Pedidos
// (services/erp_acesso.ve_pedidos inclui ve_pedidos_estoque): erp_pedidos E erp_pedidos_estoque ligados.
const TRAVADA={ocultas:['cep','chamado','produtos_categoria','total','video_devolucao','video_envio'],sem_layout:true,situacoes:[6,21,15]};
const ESTOQUE_PI={id:'u-est',name:'estoque pi',role:'user',status:'active',permissions:{controle_estoque:{view:true}},stock_tags:['pi'],
 erp:false,erp_movimentacao:true,erp_produtos:false,erp_pedidos:true,erp_pedidos_estoque:true,colunas:{pedidos:TRAVADA}};
// O mesmo, com um grupo que lhe dá o erp_pedidos "ver" (a Manutenção é dele; o Gerente, ainda não). 11/12: o /me que
// a API monta para ele é o do Layout liberado (a caixinha "A pessoa usa o Layout nesta tabela" do grupo nasce marcada:
// erp_acesso.layout_liberado) — nada fechado, com o Layout, e `padrao` = as colunas de trabalho para começar...
const TRABALHO=['data','cliente','situacao','status','envio','previsao_entrega','conta','corte','numero','produtos','sku','qtd','tag_envio','imprimir','etiqueta','impressao','rastreamento'];
const ESTOQUE_PI_COM_GRUPO={...ESTOQUE_PI,id:'u-est2',name:'estoque pi + grupo',permissions:{controle_estoque:{view:true},erp_pedidos:{view:true},pedidos_manutencao:{view:true}},
 erp_manutencao:true,colunas:{pedidos:{ocultas:[],sem_layout:false,padrao:TRABALHO}}};
// ... e, com a caixinha do grupo desmarcada, o travado de sempre (só ganha a Manutenção).
const ESTOQUE_PI_COM_GRUPO_SEM_LAYOUT={...ESTOQUE_PI_COM_GRUPO,id:'u-est3',name:'estoque pi + grupo sem Layout',colunas:{pedidos:TRAVADA}};
// O operador do Estoque (a Movimentação), que não vê a Pedidos. Eduardo 12/12/2026: o Gerente do Estoque, no nível
// restrito, só com a caixinha "Estoque — aba Gerente" do grupo; OPERADOR_GERENTE é o mesmo, com ela marcada.
const OPERADOR={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true}},stock_tags:['pi'],
 erp:false,erp_movimentacao:true,erp_pedidos:false};
const OPERADOR_GERENTE={...OPERADOR,permissions:{...OPERADOR.permissions,estoque_gerente:{view:true,edit:false,delete:false}}};

// portao: atrás do portão do DaVinci (o /me decide o nível); sem ele, o ERP local aberto sozinho (completo).
// davinci: a janela em volta é a moldura do DaVinci (components/ErpTelas.vue), que manda as mensagens.
async function setup({me=ADMIN,portao=true,busca='?embed=1',hash='orders/store',davinci=false}={}){
 const pagina=portao?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html;
 const dom=new JSDOM(pagina,{url:`${ORIGEM}/erp${busca}#${hash}`,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const rotas=({u,f})=>u.pathname==='/api/auth/me'?resposta(200,f.me):u.pathname==='/api/pedidos-consulta/lista'?resposta(200,VAZIA):null;
 const f=fake({rotas});f.me=me;
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 let pai=null;
 if(davinci){pai=new JSDOM('<!doctype html><html><body></body></html>',{url:`${ORIGEM}/erp-pedidos`});doms.add(pai);Object.defineProperty(w,'parent',{value:pai.window,configurable:true});}
 w.eval(code+`
;window.__g={nivel:()=>erpNivel,barrados:()=>erpBarrados.slice(),render:()=>render(),subaba:()=>pvSubaba,pagina:()=>page,vista:()=>productsView,
 pessoa:()=>erpPessoa,gerenteVisivel:a=>gerenteVisivel(a),trocar:s=>pvTrocarSubaba(s),colunas:t=>erpColunasDoGrupo(t),passo:s=>{pvSubaba=s;},busca:()=>storeSalesQuery};`);
 await settle(20);
 const e={dom,w,d,f,g:w.__g,pai:pai?.window||null};
 e.subabas=()=>[...d.querySelectorAll('#pv-subabas [data-pv-subaba]')].map(b=>`${b.textContent}${b.classList.contains('active')?'*':''}`);
 e.aba=async id=>{d.querySelector(`[data-pv-subaba="${id}"]`).click();await settle();};
 // A lista da Pedidos (a do ERP inteiro e a de consulta).
 e.lists=()=>f.calls.filter(c=>c.path==='/api/erp-local/store-sales/lista'||c.path==='/api/pedidos-consulta/lista');
 e.moldura=()=>d.getElementById('gerente-moldura');
 e.quadro=(area='pedidos')=>d.querySelector(`#gerente-moldura iframe[data-gerente-quadro="${area}"]`);
 e.mensagem=async(data,{origin=ORIGEM,source=e.pai||w}={})=>{w.dispatchEvent(new w.MessageEvent('message',{data,origin,source}));await settle(20);};
 return e;
}

// M-748 (11/12/2026): quem abre o Pedidos inteiro vê também a Reembolsos, por último (pedidos2-reembolsos-m748.cjs).
test('M-724 item 1 + M-792: o administrador (o ERP inteiro, dentro do DaVinci) vê Gerente | Devolução | Logística | Manutenção | Pedidos | Reembolsos e a tela ABRE no Gerente, sem ler nada a mais',async()=>{
 const e=await setup(),{d,f,g}=e;
 assert.equal(g.nivel(),'completo');
 assert.deepEqual(e.subabas(),['Gerente*','Devolução','Logística','Manutenção','Pedidos','Reembolsos']);
 assert.equal(g.subaba(),'gerente');
 assert.equal(d.getElementById('pv-bar'),null,'no Gerente, nem a barra nem a lista');
 assert.ok(e.quadro(),'o quadro nasce com a entrada');assert.equal(e.moldura().hidden,false);
 assert.equal(f.calls.filter(c=>c.path==='/api/auth/me').length,1,'o /me do portão, só ele');
 // A Pedidos continua a lista de sempre, a um clique (no ERP inteiro, a lista já vem lida com o estado, app.js refresh,
 // como com a Manutenção aberta).
 await e.aba('pedidos');
 assert.ok(d.getElementById('pv-bar'));assert.ok(e.lists().length>=1);assert.equal(e.moldura().hidden,true);
});

test('M-724 + M-792: o ERP local aberto sozinho (sem o DaVinci em volta) não tem o Gerente: abre na 1ª subaba que a pessoa vê',async()=>{
 const e=await setup({portao:false,busca:''});
 assert.equal(e.g.nivel(),'completo');
 assert.deepEqual(e.subabas(),['Devolução','Logística*','Manutenção','Pedidos','Reembolsos']);
 // Nem pela mensagem.
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'resumo',area:'pedidos'});
 assert.equal(e.g.subaba(),'logistica');assert.equal(e.moldura(),null);
});

test('M-724 itens 1 e 2: a subaba Gerente esconde a barra e a lista e abre o quadro da Pedidos fora do #content; trocar e redesenhar não recarrega',async()=>{
 const e=await setup(),{d,f,g}=e;
 // M-792: a tela abre no Gerente; daqui, a pessoa vai à Pedidos e volta ao Gerente.
 await e.aba('pedidos');
 const antes=f.calls.length;
 await e.aba('gerente');
 assert.deepEqual(e.subabas(),['Gerente*','Devolução','Logística','Manutenção','Pedidos','Reembolsos']);
 assert.equal(g.subaba(),'gerente');
 // Com o Gerente aceso, a barra e a lista não aparecem: só as subabas e o lugar do quadro.
 assert.equal(d.getElementById('pv-bar'),null);assert.equal(d.querySelector('.pv-split'),null);assert.equal(d.querySelector('table.pv-grid'),null);
 const secao=d.querySelector('[data-pv-gerente]');assert.ok(secao);
 assert.deepEqual([...secao.children].map(el=>el.id||Object.keys(el.dataset).join(',')),['pv-subabas','gerenteLugar']);
 assert.equal(secao.querySelector('[data-gerente-lugar]').dataset.gerenteLugar,'pedidos');
 const content=d.getElementById('content'),moldura=e.moldura(),quadro=e.quadro();
 assert.ok(moldura&&quadro,'o quadro nasceu');
 assert.equal(moldura.previousElementSibling,content,'logo depois do #content, fora dele');
 assert.equal(moldura.hidden,false);assert.equal(quadro.hidden,false);
 assert.equal(quadro.getAttribute('src'),'/gerente?area=pedidos&aba=tarefas');
 assert.equal(quadro.title,'Gerente da Pedidos');
 assert.equal(d.body.dataset.gerente,'pedidos');
 assert.ok(parseInt(quadro.style.height,10)>=420,'a altura que sobra da janela (no mínimo 420px)');
 assert.deepEqual(f.calls.slice(antes).map(c=>c.path).filter(p=>!p.startsWith('/api/erp-local/store-sales')&&p!=='/api/pedidos-venda/reembolso'),[],'o ERP não pede nada para o Gerente: quem lê as tarefas é a página do DaVinci');
 // O redesenho (o de cada minuto e qualquer outro) refaz o #content, nunca o quadro.
 g.render();await settle();g.render();await settle();
 assert.equal(e.quadro(),quadro,'o mesmo quadro');assert.equal(quadro.getAttribute('src'),'/gerente?area=pedidos&aba=tarefas');
 assert.equal(e.moldura().hidden,false);
 // De volta à Pedidos: a barra e a lista voltam e o quadro só some (sem recarregar).
 await e.aba('pedidos');
 assert.ok(d.getElementById('pv-bar'));assert.ok(d.querySelector('.pv-split'));
 assert.equal(e.moldura().hidden,true);assert.equal(d.body.dataset.gerente,'');
 await e.aba('manutencao');
 assert.equal(e.moldura().hidden,true);
 await e.aba('gerente');
 assert.equal(e.moldura().hidden,false);assert.equal(e.quadro(),quadro);assert.equal(d.querySelectorAll('#gerente-moldura iframe').length,1);
 // Outra tela do ERP (o menu): some também.
 d.querySelector('nav [data-page=stock]').click();await settle();
 assert.equal(g.pagina(),'stock');assert.equal(e.moldura().hidden,true);
 assert.equal(g.barrados().length,0);
});

test('M-724 item 6 + M-823: no nível restrito, quem vê a Pedidos (a permissão erp_pedidos) NÃO vê o Gerente e abre na 1ª subaba que tem, sem outra rota',async()=>{
 // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (até 12/12, o Pedidos de consulta via o Gerente da Pedidos e a tela abria nele).
 const e=await setup({me:SO_PEDIDOS}),{d,f,g}=e;
 assert.equal(g.nivel(),'movimentacao');
 assert.deepEqual(e.subabas(),['Manutenção*','Pedidos']);
 assert.equal(g.subaba(),'manutencao');
 assert.equal(d.querySelector('[data-pv-gerente]'),null);
 assert.equal(e.quadro('pedidos'),null,'sem o Gerente, nenhum quadro');
 assert.equal(f.calls.filter(c=>c.path==='/api/auth/me').length,1);
 assert.equal(g.barrados().length,0,'nenhuma rota fora das da consulta');
 // Um passo antigo com o Gerente (que ele não tem mais): a de entrada dele.
 await e.aba('pedidos');g.passo('gerente');g.render();await settle();
 assert.equal(g.subaba(),'manutencao');assert.equal(e.quadro('pedidos'),null);
});

test('M-724 (sino): a mensagem erp-abrir-gerente com area=pedidos abre Pedidos › Gerente › Resumo; só do próprio site e da moldura',async()=>{
 const e=await setup({davinci:true}),{d,w,g}=e;
 // M-792: a tela abre no Gerente (Tarefas); daqui, a pessoa vai à Pedidos.
 assert.equal(e.quadro().getAttribute('src'),'/gerente?area=pedidos&aba=tarefas');
 await e.aba('pedidos');
 // De outro site, ou de quem não é a moldura: nada.
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'resumo',area:'pedidos'},{origin:'https://outro.exemplo'});
 assert.equal(g.subaba(),'pedidos');assert.equal(e.moldura().hidden,true);
 for(const source of [new JSDOM('').window,w]){
  await e.mensagem({tipo:'erp-abrir-gerente',aba:'resumo',area:'pedidos'},{source});
  assert.equal(g.subaba(),'pedidos');if(source!==w)source.close();
 }
 // Da moldura: a subaba Gerente, no Resumo.
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'resumo',area:'pedidos'});
 assert.equal(g.pagina(),'orders');assert.equal(g.subaba(),'gerente');
 assert.deepEqual(e.subabas(),['Gerente*','Devolução','Logística','Manutenção','Pedidos','Reembolsos']);
 const quadro=e.quadro();
 assert.equal(quadro.getAttribute('src'),'/gerente?area=pedidos&aba=resumo');
 // Da Pedidos, a mesma mensagem volta ao Gerente e o quadro (o mesmo) recarrega no Resumo.
 await e.aba('pedidos');
 quadro.setAttribute('src','/gerente?area=pedidos&aba=tarefas');
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'resumo',area:'pedidos'});
 assert.equal(e.quadro(),quadro);assert.equal(quadro.getAttribute('src'),'/gerente?area=pedidos&aba=resumo');assert.equal(e.moldura().hidden,false);
 // Sub-aba estranha = Tarefas.
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'<b>x</b>',area:'pedidos'});
 assert.equal(quadro.getAttribute('src'),'/gerente?area=pedidos&aba=tarefas');
 assert.match(w.location.hash,/^#orders/);
 // M-792: a entrada pelo menu do DaVinci (erp-entrou-pedidos) volta à subaba de entrada, o Gerente (o mesmo quadro).
 await e.aba('pedidos');assert.equal(e.moldura().hidden,true);
 await e.mensagem({tipo:'erp-entrou-pedidos'});
 assert.equal(g.subaba(),'gerente');assert.equal(e.moldura().hidden,false);assert.equal(e.quadro(),quadro);assert.equal(d.getElementById('pv-bar'),null);
});

test('M-724 (sino): quem não vê a Pedidos não abre pela mensagem; sem `area`, continua sendo o do Estoque',async()=>{
 // A mensagem de antes (sem área) é a do Estoque: o administrador.
 const a=await setup({me:ADMIN,hash:'products'});
 await a.mensagem({tipo:'erp-abrir-gerente',aba:'resumo'});
 assert.equal(a.g.vista(),'gerente');assert.equal(a.quadro('estoque').getAttribute('src'),'/gerente?area=estoque&aba=resumo');
 assert.equal(a.quadro('pedidos'),null);
 // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador: o estoque com a caixinha (até 12/12 abria o do Estoque pela mensagem
 // sem área) não abre nenhum dos dois.
 const o=await setup({me:OPERADOR_GERENTE,hash:'products'});
 await o.mensagem({tipo:'erp-abrir-gerente',aba:'resumo',area:'pedidos'});
 assert.notEqual(o.g.pagina(),'orders');assert.equal(o.quadro('pedidos'),null);
 await o.mensagem({tipo:'erp-abrir-gerente',aba:'resumo'});
 assert.equal(o.g.vista(),'movimentacao');assert.equal(o.quadro('estoque'),null);assert.equal(o.quadro('pedidos'),null);
 // Eduardo 12/12/2026: sem a caixinha do Gerente do Estoque, nenhuma das duas mensagens abre quadro nenhum.
 const sem=await setup({me:OPERADOR,hash:'products'});
 await sem.mensagem({tipo:'erp-abrir-gerente',aba:'resumo',area:'pedidos'});
 await sem.mensagem({tipo:'erp-abrir-gerente',aba:'resumo'});
 assert.equal(sem.g.vista(),'movimentacao');assert.equal(sem.quadro('estoque'),null);assert.equal(sem.quadro('pedidos'),null);
});

test('M-724 (sino): a primeira carga do quadro da Pedidos com ?gerente=resumo abre o Resumo e o ?gerente= sai do endereço',async()=>{
 // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador: só o administrador (até 12/12, também o Pedidos de consulta).
 const s=await setup({me:SO_PEDIDOS,busca:'?embed=1&gerente=resumo'});
 assert.equal(s.g.subaba(),'manutencao');assert.deepEqual(s.subabas(),['Manutenção*','Pedidos']);assert.equal(s.quadro('pedidos'),null);
 for(const me of [ADMIN]){
  const e=await setup({me,busca:'?embed=1&gerente=resumo'}),{w,g}=e;
  assert.equal(g.subaba(),'gerente',me.name);
  // M-748: a Reembolsos só no Pedidos inteiro (o Pedidos de consulta não tem).
  assert.deepEqual(e.subabas(),['Gerente*',...(me===ADMIN?['Devolução','Logística']:[]),'Manutenção','Pedidos',...(me===ADMIN?['Reembolsos']:[])],me.name);
  assert.equal(e.quadro().getAttribute('src'),'/gerente?area=pedidos&aba=resumo');
  // (o completo guarda só a página no endereço, navigation.js: #orders)
  assert.equal(w.location.search,'?embed=1');assert.match(w.location.hash,/^#orders/);
 }
});

test('M-724: no mesmo ERP, o Gerente do Estoque e o da Pedidos são dois quadros na mesma moldura; só o da tela aparece',async()=>{
 const e=await setup({hash:'products'}),{d}=e;
 [...d.querySelectorAll('#products-view-tabs [role=tab]')].find(b=>b.textContent==='Gerente').click();await settle();
 const estoque=e.quadro('estoque');assert.ok(estoque);assert.equal(estoque.hidden,false);
 assert.equal(d.body.dataset.gerente,'estoque');
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'tarefas',area:'pedidos'});
 const pedidos=e.quadro('pedidos');
 assert.ok(pedidos);assert.equal(pedidos.hidden,false);assert.equal(estoque.hidden,true,'o do Estoque só some');
 assert.equal(d.querySelectorAll('#gerente-moldura').length,1);assert.equal(d.querySelectorAll('#gerente-moldura iframe').length,2);
 assert.equal(e.w.getComputedStyle(estoque).display,'none');
 await e.mensagem({tipo:'erp-abrir-gerente',aba:'resumo'});
 assert.equal(e.quadro('estoque'),estoque);assert.equal(estoque.hidden,false);assert.equal(pedidos.hidden,true);
 assert.equal(estoque.getAttribute('src'),'/gerente?area=estoque&aba=resumo');
});

test('M-724 (revisão): Voltar do navegador ao Gerente com o painel de um pedido aberto — o quadro fica com o recuo do #content, não com os 494px do painel',async()=>{
 const e=await setup(),{d,w,g}=e;
 const padR=el=>w.getComputedStyle(el).paddingRight;
 await e.aba('gerente');
 const normal=e.moldura().style.paddingRight;
 assert.equal(normal,padR(d.getElementById('content')));
 await e.aba('pedidos');await settle(20);
 d.querySelector('[data-pv-resumo]').click();await settle(30);
 assert.ok(d.body.dataset.painelLateral,'o painel lateral abriu');
 assert.equal(padR(d.getElementById('content')),'494px','com o painel, o #content dá lugar a ele');
 w.history.back();await settle(40);
 assert.equal(g.subaba(),'gerente','o Voltar levou ao Gerente');
 assert.equal(d.body.dataset.painelLateral,undefined,'o painel fechou');
 assert.equal(e.moldura().style.paddingRight,normal,'o quadro com o recuo de sempre já no desenho do Voltar');
 assert.equal(e.moldura().style.paddingRight,padR(d.getElementById('content')));
});

test('M-724 × migração do estoque: o pessoal do estoque (Controle de Estoque "ver" + tag, sem erp_pedidos) trabalha na Pedidos, sem fileira: nem Manutenção, nem Gerente; nada abre o Gerente',async()=>{
 for(const busca of ['?embed=1','?embed=1&gerente=resumo']){
  const e=await setup({me:ESTOQUE_PI,busca}),{d,g}=e;
  assert.equal(g.nivel(),'movimentacao');
  assert.equal(g.pessoa().pedidos,true,'ele abre a tela Pedidos');
  assert.equal(g.pessoa().manutencao,false);assert.equal(g.pessoa().gerentePedidos,false);
  assert.equal(g.pagina(),'orders',busca);
  assert.ok(d.getElementById('pv-bar'),'a lista da Pedidos na tela');
  // A fileira é montada aba por aba: sem Manutenção e sem Gerente sobra só a Pedidos, e então nem a fileira.
  assert.deepEqual(e.subabas(),[],'sem fileira');assert.equal(d.getElementById('pv-subabas'),null);
  assert.equal(g.gerenteVisivel('pedidos'),false);
  assert.equal(g.subaba(),'pedidos','o ?gerente= do sino não abre');
  // Nem trocando à força, nem pela mensagem do sino.
  for(const sub of ['gerente','manutencao']){g.trocar(sub);await settle();assert.equal(g.subaba(),'pedidos',sub);}
  await e.mensagem({tipo:'erp-abrir-gerente',aba:'resumo',area:'pedidos'});
  assert.equal(g.subaba(),'pedidos');assert.equal(e.quadro('pedidos'),null);
  assert.equal(d.querySelector('[data-gerente-lugar="pedidos"]'),null);
  // A trava do estoque chega à tela (o /me `colunas`): as 6 ocultas, sem o Layout e as três situações do armazém.
  const c=g.colunas('pedidos');
  assert.deepEqual([...c.ocultas].sort(),['cep','chamado','produtos_categoria','total','video_devolucao','video_envio']);
  assert.equal(c.semLayout,true);assert.deepEqual(c.situacoes,[6,21,15]);
  assert.equal(d.querySelector('[data-pv-menu="layout"]'),null,'sem o botão Layout');
 }
});

test('M-724 × migração do estoque: com um grupo que dá o erp_pedidos "ver", o pessoal do estoque ganha a Manutenção, não o Gerente — com a caixinha do Layout do grupo marcada (liberado) ou desmarcada (travado)',async()=>{
 for(const [me,comLayout] of [[ESTOQUE_PI_COM_GRUPO,true],[ESTOQUE_PI_COM_GRUPO_SEM_LAYOUT,false]]){
  const e=await setup({me}),{d,g}=e;
  assert.equal(g.pessoa().manutencao,true,me.name);assert.equal(g.pessoa().gerentePedidos,false,me.name);
  // M-792: sem o Gerente, a tela abre na 1ª subaba que a pessoa vê (a Manutenção); a que ela não tem não abre.
  assert.deepEqual(e.subabas(),['Manutenção*','Pedidos'],me.name);
  g.trocar('gerente');await settle();assert.equal(g.subaba(),'manutencao',me.name);
  await e.aba('pedidos');assert.equal(g.subaba(),'pedidos',me.name);
  // O Layout é o que a caixinha do grupo diz (11/12): liberado = o botão e nada fechado; travado = sem o botão.
  const c=g.colunas('pedidos');
  assert.equal(c.semLayout,!comLayout,me.name);assert.equal(c.ocultas.size,comLayout?0:6,me.name);
  assert.deepEqual(c.situacoes,comLayout?null:[6,21,15],me.name);
  assert.equal(!!d.querySelector('[data-pv-menu="layout"]'),comLayout,me.name);
 }
});

test('M-724 × migração do estoque: sem o erp_pedidos_estoque no /me, a regra ainda pede o erp_pedidos "ver" dos grupos (a mesma do servidor)',async()=>{
 // O /me de um estoque sem a marca (um /me antigo ou incompleto): erp_pedidos=true só pelo Controle de Estoque.
 const {erp_pedidos_estoque,...semMarca}=ESTOQUE_PI;
 const e=await setup({me:semMarca}),{g}=e;
 assert.equal(g.pessoa().gerentePedidos,false);assert.equal(g.gerenteVisivel('pedidos'),false);
 assert.deepEqual(e.subabas(),[]);
 // Com o grupo e sem a marca, só quem não é do estoque tem o "ver" (o SO_PEDIDOS): até 12/12 o Gerente aparecia
 // para ele. M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — nem ele vê; o administrador, sim.
 const s=await setup({me:SO_PEDIDOS});assert.equal(s.g.pessoa().gerentePedidos,false);assert.equal(s.g.gerenteVisivel('pedidos'),false);
 const a=await setup({me:ADMIN});assert.equal(a.g.gerenteVisivel('pedidos'),true);
});

test('M-724 × migração do estoque: um passo antigo do Voltar (subaba Gerente ou Manutenção) que a pessoa não tem volta à Pedidos',async()=>{
 const e=await setup({me:ESTOQUE_PI}),{d,g}=e;
 for(const sub of ['gerente','manutencao']){
  g.passo(sub);assert.equal(g.subaba(),sub);g.render();await settle();
  assert.equal(g.subaba(),'pedidos',sub);assert.ok(d.getElementById('pv-bar'));
  assert.equal(d.querySelector('[data-pv-gerente],[data-pv-manutencao]'),null);
 }
});

// ─── M-792 (11/12/2026; a Devolução, M-868, 14/12/2026): a fileira Gerente | Devolução | Logística | Manutenção | Pedidos | Reembolsos, abrindo no Gerente ──────
// Regra do dono: "em toda tela com Gerente, o Gerente é a 1ª aba e é ela que abre ao entrar; as demais em ordem
// alfabética; quem não vê o Gerente abre na 1ª aba que pode ver".
const marcada=e=>e.d.querySelector('#pv-subabas .active')?.dataset.pvSubaba||e.g.subaba();
test('M-792: a entrada é o Gerente — na 1ª abertura (e no F5, com o endereço #orders), pelo menu do ERP (Vendas › Gestão e o da esquerda), na volta pelo menu do DaVinci e num passo guardado que a pessoa não tem',async()=>{
 for(const hash of ['orders/store','orders']){
  const e=await setup({hash});
  assert.equal(e.g.subaba(),'gerente',hash);assert.deepEqual(e.subabas(),['Gerente*','Devolução','Logística','Manutenção','Pedidos','Reembolsos'],hash);
 }
 const e=await setup({davinci:true}),{d,g}=e;
 await e.aba('manutencao');assert.equal(g.subaba(),'manutencao');
 d.querySelector('[data-menu-target="orders"]').click();await settle();
 assert.equal(g.subaba(),'gerente','Vendas › Gestão › Pedidos');assert.equal(e.moldura().hidden,false);
 await e.aba('pedidos');
 d.querySelector('nav [data-page=orders]').click();await settle();
 assert.equal(g.subaba(),'gerente','o menu da esquerda do ERP');
 // Outra tela do ERP e de volta pelo menu: o Gerente.
 await e.aba('reembolsos');d.querySelector('nav [data-page=stock]').click();await settle();
 d.querySelector('nav [data-page=orders]').click();await settle();
 assert.equal(g.subaba(),'gerente');
 // A moldura do DaVinci avisa a volta à tela: da Pedidos, o Gerente.
 await e.aba('pedidos');await e.mensagem({tipo:'erp-entrou-pedidos'});
 assert.equal(g.subaba(),'gerente');assert.deepEqual(e.subabas(),['Gerente*','Devolução','Logística','Manutenção','Pedidos','Reembolsos']);
 // Um passo guardado que não existe (um nome estranho): a de entrada. M-794: a Logística agora existe e vale.
 for(const sub of ['xyz']){await e.aba('pedidos');g.passo(sub);g.render();await settle();assert.equal(g.subaba(),'gerente',sub);}
 await e.aba('pedidos');g.passo('logistica');g.render();await settle();assert.equal(g.subaba(),'logistica');
 assert.equal(g.barrados().length,0);
});

test('M-792: quem não vê o Gerente (o pessoal do estoque) abre na 1ª subaba que vê — só a Pedidos, ou a Manutenção com o Pedidos dos grupos; a volta pelo menu do DaVinci também',async()=>{
 const so=await setup({me:ESTOQUE_PI,davinci:true});
 assert.equal(so.g.subaba(),'pedidos');assert.deepEqual(so.subabas(),[],'uma aba só: nem a fileira');assert.ok(so.d.getElementById('pv-bar'));
 await so.mensagem({tipo:'erp-entrou-pedidos'});assert.equal(so.g.subaba(),'pedidos');
 const g2=await setup({me:ESTOQUE_PI_COM_GRUPO,davinci:true});
 assert.equal(g2.g.subaba(),'manutencao');assert.deepEqual(g2.subabas(),['Manutenção*','Pedidos']);
 assert.ok(g2.d.querySelector('[data-pv-manutencao]'));assert.equal(g2.quadro('pedidos'),null,'sem o Gerente, nenhum quadro');
 await g2.aba('pedidos');await g2.mensagem({tipo:'erp-entrou-pedidos'});
 assert.equal(g2.g.subaba(),'manutencao');
 // Um passo antigo com o Gerente (que ele não tem): a de entrada dele.
 await g2.aba('pedidos');g2.g.passo('gerente');g2.g.render();await settle();
 assert.equal(g2.g.subaba(),'manutencao');assert.equal(g2.quadro('pedidos'),null);
 assert.equal(g2.g.barrados().length,0);
});

test('M-792: a busca por número continua abrindo direto a Pedidos — o "V 310306" do Estoque e o erp-abrir-pedido (a tela no Gerente) e o pedido no endereço na 1ª carga (sem nascer o quadro do Gerente)',async()=>{
 const e=await setup({davinci:true}),{d,w,g}=e;
 assert.equal(g.subaba(),'gerente');
 w.dispatchEvent(new w.MessageEvent('message',{data:{tipo:'erp-abrir-pedido',numero:'310854'},origin:ORIGEM}));
 await settle(20);await new Promise(r=>setTimeout(r,30));await settle(20);
 assert.deepEqual([g.subaba(),g.busca()],['pedidos','310854']);
 assert.equal(marcada(e),'pedidos');assert.equal(e.moldura().hidden,true);
 // O "V 310306" (a mesma função, openSaleByNumber), com a tela em outra subaba.
 await e.aba('manutencao');
 w.eval("openSaleByNumber('310306')");await settle(20);await new Promise(r=>setTimeout(r,30));await settle(20);
 assert.deepEqual([g.subaba(),g.busca()],['pedidos','310306']);
 // A 1ª carga com o pedido no endereço (o quadro da Pedidos nascendo pelo "V número"): direto na Pedidos.
 const p=await setup({hash:'orders/store/310854'});
 await new Promise(r=>setTimeout(r,30));await settle(20);
 assert.deepEqual([p.g.subaba(),p.g.busca()],['pedidos','310854']);assert.equal(p.quadro('pedidos'),null,'o quadro do Gerente nem nasce');
});
