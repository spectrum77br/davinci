// 11/12/2026 (Marco, para tirar a tela antiga Operação › Produtos: "deixa eles de venda ali, as 3 equipes, ver essa
// parte de anúncio toda pra vincular"): as abas Anúncios e Produto x Anúncio do Estoque para quem NÃO é
// administrador e tem a permissão `produtos` (o /me traz erp_anuncios: true). As telas de verdade do ERP (os arquivos
// na ordem do index.html) num navegador de mentira (jsdom), atrás do portão, no molde do conferencia.cjs. Nada sai
// daqui: o fetch dublê responde as rotas do DaVinci (/api/estoque-anuncios/*) e guarda o que a tela pediu.
//   NODE_PATH=…/apps/web/node_modules node erp_local_tests/anuncios_equipes.cjs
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
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const plain=v=>JSON.parse(JSON.stringify(v));

const JOB='0f1e2d3c-4b5a-4978-8695-a4b3c2d1e0f9',L1='11111111-2222-4333-8444-555555555555';
// Quem vende: a Movimentação das tags dela (como hoje) e, pela permissão `produtos`, as duas abas de anúncios. Com a
// caixinha "Estoque — aba Gerente" do grupo (Eduardo 12/12/2026: sem ela, o nível restrito não tem o Gerente; os testes
// daqui são das abas de anúncios, então a pessoa a tem, e o primeiro confere também quem não a tem).
const VENDEDOR={erp:false,erp_movimentacao:true,erp_produtos:false,erp_pedidos:false,erp_anuncios:true,stock_tags:['pi'],
 permissions:{produtos:{view:true,edit:true},controle_estoque:{view:true,edit:true},estoque_gerente:{view:true,edit:false,delete:false}}};
const CONTAS=[{integration_id:'i-sh-barbosa',conta:'barbosa',plataforma:'shopee',plataforma_nome:'Shopee',equipe:'2'}];
// O catálogo que a API do DaVinci entrega: o número dg088 em dois armazéns (9 + 5), um kit e um inativo.
const CATALOGO=[
 {sku:'dg088.ci',name:'Celular DG088 Preto',kind:'simple',category_name:'Celular',details:{status:'active'},balances:[{in_total:true,available:9,physical:10,reserved:1}]},
 {sku:'dg088.pi',name:'Celular DG088 Preto',kind:'simple',category_name:'Celular',details:{status:'active'},balances:[{in_total:true,available:5,physical:5,reserved:0}]},
 {sku:'dg088.ci+a001.ci',name:'Kit DG088 + A001',kind:'kit',category_name:'Celular Kit',details:{status:'active'},balances:[{in_total:true,available:3,physical:null,reserved:null}]},
 {sku:'velho.ci',name:'Velho',kind:'simple',category_name:'',details:{status:'inactive'},balances:[{in_total:true,available:0,physical:0,reserved:0}]},
];
function linha(o){
 const c=CONTAS[0],linked=!!o.produto_sku;
 return {chave_id:`${c.integration_id}|${c.plataforma}|${o.anuncio}|`,chave:{integration_id:c.integration_id,external_id:o.anuncio,variation_id:null},
  plataforma:c.plataforma,plataforma_nome:c.plataforma_nome,integration_id:c.integration_id,conta:c.conta,equipe:c.equipe,
  anuncio:o.anuncio,variacao:'',nome_anuncio:o.nome_anuncio,sku_anuncio:o.sku_anuncio,produto_id:o.produto_id??null,produto_sku:o.produto_sku??null,
  produto_nome:o.produto_nome??null,produto_situacao:linked?'A':null,estoque_anuncio:o.estoque_anuncio??null,estoque_fonte:linked?'enviado':'lido',
  last_sync_status:linked?'ok':null,last_sync_at:linked?'2026-12-11T12:00:00Z':null,estoque_produto:o.estoque_produto??null,
  situacao:linked?'Vinculado':'Sem vínculo',link_id:o.link_id??null,origem:linked?'automatico':null,antes_sku:null,sku_diferente:false,
  virtual_ligado:false,virtual:null,desfeito_a_mao:false,variacoes_nao_lidas:false,status_loja:'active',motivo:null,
  ...(o.produto_numero!==undefined?{produto_numero:o.produto_numero}:{})};
}
function fake(){
 const f={calls:[],me:VENDEDOR,catalogo:200,captured:'2026-12-11T12:00:00Z',
  rows:[
   linha({anuncio:'9001',nome_anuncio:'DG088 Celular',sku_anuncio:'dg088',produto_id:'p-dg088',produto_sku:'dg088.ci',produto_nome:'Nome velho da cópia',estoque_anuncio:14,estoque_produto:14,link_id:L1,produto_numero:'dg088'}),
   linha({anuncio:'9002',nome_anuncio:'Kit sem vínculo',sku_anuncio:'dg088+a001',estoque_anuncio:0,produto_numero:null}),
  ]};
 f.handle=async(url,options={})=>{
  const u=new URL(url,'http://127.0.0.1:8765'),method=String(options.method||'GET').toUpperCase(),params=Object.fromEntries(u.searchParams);
  const body=options.body?JSON.parse(options.body):null;
  f.calls.push({path:u.pathname,params,method,body,credentials:options.credentials});
  const reply=(status,data)=>({ok:status<400,status,json:async()=>plain(data)});
  const p=u.pathname;
  if(p==='/api/auth/me')return reply(200,f.me);
  if(p==='/api/produto-cadastros/listas')return reply(200,{categorias:['Celular','Celular Kit'],tags_envio:['.ci','.pi']});
  if(p==='/api/estoque/movimentacao')return reply(200,{data:[],periodo:{de:params.de,ate:params.ate},tags_envio:[]});
  if(p==='/api/estoque-anuncios/catalogo')return f.catalogo===200?reply(200,{products:CATALOGO}):reply(503,{detail:{code:'estoque_indisponivel'}});
  if(p==='/api/estoque-anuncios/lista')return reply(200,{rows:f.rows,total:f.rows.length,fora_da_lista:0,offset:0,limit:100,plataformas:[{id:'shopee',nome:'Shopee'}],contas:CONTAS,equipes:['2'],equipes_cadastro:f.equipes,contas_visiveis:CONTAS.map(c=>c.integration_id),copia:{captured_at:f.captured,aviso:null}});
  if(p==='/api/estoque-anuncios/produtos')return reply(200,{itens:[{id:'p-kit',sku:'dg088.ci+a001.ci',nome:'Kit DG088 + A001'}],mostrando:1,total:1,sugestao:null,busca_inicial:'dg088',motivo:null});
  // Como o ERP responde (listings.produto_anuncio): as colunas de plataforma (o cadastro Plataforma, A–Z) e o cadastro.
  if(p==='/api/estoque-anuncios/produto-anuncio')return reply(200,{plataformas:[['aliexpress','AliExpress'],['amazon','Amazon'],['carrefour','Carrefour'],['magalu','Magalu'],['ml','ML'],['netshoes','Netshoes'],['shein','Shein'],['shopee','Shopee'],['site','Site'],['temu','Temu'],['tiktok','TikTok']].map(([id,nome])=>({id,nome})),plataformas_cadastro:[{codigo:'ml',nome:'ML',ordem:1},{codigo:'shopee',nome:'Shopee',ordem:2}],rows:[{base:'dg088',nome:'Celular DG088 Preto',categoria:'Celular',lotes:['dg088.ci','dg088.pi'],estoque:14,contas:{'i-sh-barbosa':{numero:14,anuncios:1}}}],contas:CONTAS,copia:{captured_at:f.captured,aviso:null}});
  if(p==='/api/estoque-anuncios/releitura'&&method==='POST')return reply(202,{pedido_id:1,captured_at:f.captured});
  if(p==='/api/estoque-anuncios/copia')return reply(200,{snapshot:{captured_at:f.captured}});
  if(p==='/api/estoque-anuncios/venda')return reply(200,{estoque_produto:3,sem_registro_estoque:false,armazem_flex:null,estoque_flex:null,flex:null});
  // M-1113: o botão Flex (f.flexTags: o que GET /api/flex/tags responde; sem ele, 404 como para quem não vê o Flex).
  if(p==='/api/flex/tags'&&method==='GET')return f.flexTags?reply(200,f.flexTags):reply(404,{detail:'Not Found'});
  if(p==='/api/vinculos/manual'&&method==='POST')return reply(200,{acao:'criado',vinculo:{id:'22222222-2222-4333-8444-555555555555',product_id:body.product_id,integration_id:body.integration_id,external_id:body.external_id,variation_id:body.variation_id,stock:3,last_sync_status:'ok',last_sync_at:'2026-12-11T13:00:00Z',origem:'manual',produto_sku:'dg088.ci+a001.ci',produto_nome:'Kit DG088 + A001',produto_situacao:'A',situacao:'Vinculado',external_sku:'dg088+a001',estoque_virtual_ligado:false,estoque_virtual:null,updated_at:'2026-12-11T13:00:00Z'},situacao:'Vinculado',desfeito_a_mao:false,envio:{status:'ok',enviado:3},estoque_no_anuncio:3,aviso:null,avisos:[]});
  return reply(404,{});
 };
 return f;
}
// url (M-1114): o endereço em que o quadro nasce (o ?aba=anuncios do link antigo da Logística › Flex › Anúncios Flex).
async function setup(me,prepara,url='http://127.0.0.1:8765/erp?embed=1#products'){
 const pagina=html.replace('<body>','<body data-erp-portao="1" class="embedded">');
 const dom=new JSDOM(pagina,{url,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake();if(me)f.me=me;prepara?.(f);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(code+`
;window.__t={nivel:()=>erpNivel,barrados:()=>erpBarrados.slice(),vista:()=>productsView,linhas:()=>JSON.parse(JSON.stringify(anuRows())),nome:sku=>anuProdutoNome({produto_sku:sku}),
 pode:c=>erpRotaDeAnuncios(c),pedir:url=>fetch(url).then(()=>'saiu',()=>'barrado'),colunasPxa:()=>pxaTab.columns.map(c=>c.key)};`);
 await settle(14);
 const e={dom,w,d,f,t:w.__t};
 e.caminhos=()=>f.calls.map(c=>c.path);
 e.abas=()=>[...d.querySelectorAll('#products-view-tabs [role=tab]')].map(b=>b.textContent);
 e.ativa=()=>d.querySelector('#products-view-tabs .active')?.dataset.soAba;
 e.aba=async k=>{d.querySelector(`[data-so-aba="${k}"]`).click();await settle(14);};
 e.headers=()=>[...d.querySelectorAll('table.lst-grid thead th')].map(th=>th.textContent);
 e.row=anuncio=>d.querySelector(`tr[data-lst-row="i-sh-barbosa|shopee|${anuncio}|"]`);
 e.text=(anuncio,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return e.row(anuncio).children[i].textContent;};
 e.cell=(anuncio,label)=>e.row(anuncio).children[e.headers().indexOf(label)];
 e.change=(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
 return e;
}

test('quem vende: as abas Anúncios e Produto x Anúncio com as de hoje (M-795: Gerente na frente e o resto em A–Z); a tela abre no Gerente; nada pede o ERP',async()=>{
 const e=await setup();
 assert.equal(e.t.nivel(),'movimentacao');
 // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (até 12/12, com a caixinha do grupo, Gerente na frente e a
 // tela abria nele): no nível restrito, nunca o Gerente; abre na 1ª aba (A–Z, M-795).
 assert.deepEqual(e.abas(),['Anúncios','Movimentação','Produto x Anúncio']);
 assert.equal(e.ativa(),'listings');
 // (até 12/12 a tela abria no Gerente e nada dos anúncios era lido antes do clique; agora abre nos Anúncios: o
 // catálogo e a lista, uma vez cada)
 assert.deepEqual(e.caminhos().filter(c=>c.startsWith('/api/estoque-anuncios/')),['/api/estoque-anuncios/catalogo','/api/estoque-anuncios/lista']);
 // Sem a caixinha do Gerente no grupo, igual: a fileira sem ele e a tela na 1ª aba (A–Z, M-795).
 const semGerente=await setup({...VENDEDOR,permissions:{produtos:{view:true,edit:true},controle_estoque:{view:true,edit:true}}});
 assert.deepEqual(semGerente.abas(),['Anúncios','Movimentação','Produto x Anúncio']);assert.equal(semGerente.ativa(),'listings');
 assert.equal(semGerente.t.barrados().length,0);

 await e.aba('listings');
 assert.equal(e.ativa(),'listings');
 const pedidos=e.caminhos().filter(c=>c.startsWith('/api/estoque-anuncios/'));
 assert.deepEqual(pedidos,['/api/estoque-anuncios/catalogo','/api/estoque-anuncios/lista'],'o catálogo e depois a lista, uma vez cada');
 assert.ok(!e.caminhos().some(c=>c.startsWith('/api/erp-local/')),'nenhum pedido ao ERP');
 assert.equal(e.t.barrados().length,0,'nada barrado: a tela só pede o que é dela');
 // A lista pede por número, com as tags de Cadastros (como no completo).
 const lista=e.f.calls.find(c=>c.path==='/api/estoque-anuncios/lista').params;
 assert.equal(lista.por_numero,'1');assert.equal(lista.tags_envio,'.ci,.pi');
 // M-710: o Estoque produto é o Estoque de venda do servidor (a soma de todos os armazéns), como no completo.
 assert.equal(lista.estoque_de_venda,'1');

 assert.equal(e.text('9001','Situação'),'Vinculado');
 assert.equal(e.text('9002','Situação'),'Sem vínculo');
 // O Estoque produto é o que o servidor manda na lista (M-710: o Estoque de venda); o nome é o do catálogo.
 assert.equal(e.text('9001','Estoque produto'),'14');
 assert.equal(e.t.linhas()[0].estoque_produto,14);
 assert.equal(e.t.nome('dg088.ci'),'Celular DG088 Preto');
});

test('M-941: quem só vê as equipes dele vê o nome da equipe dele no filtro, e o pedido leva o número',async()=>{
 const e=await setup(null,f=>{f.equipes=[{id:'1',nome:'Londres'},{id:'2',nome:'Lisboa'}];}),{d}=e;await e.aba('listings');
 d.querySelector('[data-lst-menu=equipe]').click();
 const caixa=[...d.querySelectorAll('[data-lst-menu-box] label')].map(l=>l.textContent.trim());
 assert.deepEqual(caixa,['Lisboa'],'só a equipe dele, nunca as outras do cadastro');
 assert.equal(d.querySelector('[data-lst-menu-box] [data-lst-option]').value,'2');
 // Sem o cadastro na resposta, a reserva.
 const r=await setup();await r.aba('listings');r.d.querySelector('[data-lst-menu=equipe]').click();
 assert.deepEqual([...r.d.querySelectorAll('[data-lst-menu-box] label')].map(l=>l.textContent.trim()),['Equipe 2']);
});

test('quem vende vincula pela aba: o menu lê os produtos pelo DaVinci e grava na rota de sempre',async()=>{
 const e=await setup(),{d}=e;await e.aba('listings');
 e.cell('9002','Código do produto').querySelector('[data-lst-vincular]').click();await settle(14);
 const pop=()=>d.querySelector('[data-lst-pop=vincular]');
 assert.ok(pop(),'o menu Vincular abre');
 assert.ok(e.f.calls.some(c=>c.path==='/api/estoque-anuncios/produtos'&&c.params.chave_id==='i-sh-barbosa|shopee|9002|'));
 await wait(300);await settle(14);
 e.change(pop().querySelector('[data-lst-vinc-item="p-kit"]'),true);await settle(14);
 const post=e.f.calls.filter(c=>c.method==='POST'&&c.path==='/api/vinculos/manual');
 assert.equal(post.length,1);
 assert.deepEqual(post[0].body,{integration_id:'i-sh-barbosa',external_id:'9002',variation_id:null,product_id:'p-kit'});
 assert.equal(e.text('9002','Situação'),'Vinculado');
 // M-710: os números da linha que acabou de vincular vêm pelo DaVinci (a conta da equipe), nunca do ERP direto.
 assert.ok(e.f.calls.some(c=>c.path==='/api/estoque-anuncios/venda'&&c.params.integration_id==='i-sh-barbosa'&&c.params.produto_sku==='dg088.ci+a001.ci'));
 assert.equal(e.text('9002','Estoque produto'),'3');
 // Por número (as tags de Cadastros chegaram): a célula mostra o número do produto, como no completo.
 assert.equal(e.text('9002','Código do produto'),'dg088+a001 · manual');
 assert.equal(e.text('9002','Estoque anúncio'),'3');
 assert.ok(!e.caminhos().some(c=>c.startsWith('/api/erp-local/')));assert.equal(e.t.barrados().length,0);
});

test('Produto x Anúncio: lê pelo DaVinci e fica sem Cor, Categoria de venda e Condição (as regras do produto são do completo)',async()=>{
 const e=await setup(),{d}=e;const antes=e.caminhos().length;await e.aba('product_ads');
 assert.equal(e.ativa(),'product_ads');
 // M-823: a tela abre nos Anúncios (o catálogo já lido lá); o clique lê só a lista da Produto x Anúncio, uma vez. Até
 // 12/12 (abria no Gerente), o clique lia o catálogo e depois a lista.
 assert.deepEqual(e.caminhos().slice(antes).filter(c=>c.startsWith('/api/estoque-anuncios/')),['/api/estoque-anuncios/produto-anuncio']);
 assert.equal(e.caminhos().filter(c=>c==='/api/estoque-anuncios/catalogo').length,1,'o catálogo uma vez só');
 assert.ok(!e.caminhos().some(c=>c.startsWith('/api/erp-local/')||c.startsWith('/api/produto-regras/')));
 assert.equal(e.t.barrados().length,0);
 const colunas=[...e.t.colunasPxa()];
 for(const k of ['cor','categoria_venda','condicao'])assert.ok(!colunas.includes(k),'sem a coluna '+k);
 assert.ok(colunas.includes('sku')&&colunas.includes('categoria')&&colunas.includes('estoque')&&colunas.includes('plat_shopee'));
 const cab=[...d.querySelectorAll('table.pxa-grid thead th')].map(th=>th.textContent);
 assert.equal(cab[0],'Descrição','M-810');assert.ok(cab.includes('Shopee')&&!cab.includes('Cor'));
 assert.equal(d.querySelector('#produto-anuncio-bar [data-lst-menu=equipe]'),null,'M-810: sem o filtro Equipes nesta aba');
 assert.match(d.querySelector('table.pxa-grid tbody tr').textContent,/Celular DG088 Preto/);
 // A aba de cima continua de quem a tem: voltar à Movimentação fecha as de anúncios.
 await e.aba('movimentacao');assert.equal(e.ativa(),'movimentacao');assert.equal(d.querySelector('table.pxa-grid'),null);
});

test('as rotas liberadas são só as das duas abas; sem a permissão `produtos` nada disso aparece nem sai',async()=>{
 const e=await setup();
 for(const c of ['/api/estoque-anuncios/lista','/api/estoque-anuncios/produto-anuncio','/api/vinculos/manual','/api/vinculos/manual/desfazer','/api/anuncios/atualizar-contas','/api/anuncios/atualizar-contas/contas',`/api/jobs/${JOB}`,`/api/product-links/${L1}/estoque-virtual`,'/api/produto-cadastros/listas'])assert.ok(e.t.pode(c),c);
 for(const c of ['/api/erp-local/anuncios','/api/erp-local/state','/api/jobs','/api/jobs/sync-all','/api/jobs/auto-link','/api/products','/api/vinculos/desfazer-por-produtos',`/api/product-links/${L1}`,'/api/estoque-anuncios/lista/x'])assert.ok(!e.t.pode(c),c);
 assert.equal(await e.t.pedir('/api/erp-local/anuncios'),'barrado');

 const sem=await setup({...VENDEDOR,erp_anuncios:false,permissions:{controle_estoque:{view:true,edit:true},estoque_gerente:{view:true}}});
 // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (até 12/12, com a caixinha, Gerente · Movimentação).
 assert.deepEqual(sem.abas(),['Movimentação']);
 assert.equal(await sem.t.pedir('/api/estoque-anuncios/lista'),'barrado');
 assert.equal(await sem.t.pedir('/api/vinculos/manual'),'barrado');
 assert.ok(!sem.caminhos().some(c=>c.startsWith('/api/estoque-anuncios/')));
});

test('só com a permissão `produtos` (sem Movimentação nem Produtos de consulta): a tela abre direto nos Anúncios',async()=>{
 const e=await setup({erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:false,erp_anuncios:true,stock_tags:[],permissions:{produtos:{view:true,edit:true}}});
 assert.equal(e.t.nivel(),'movimentacao');
 assert.deepEqual(e.abas(),['Anúncios','Produto x Anúncio']);
 assert.equal(e.ativa(),'listings');
 assert.ok(!e.caminhos().includes('/api/estoque/movimentacao'),'não pede a Movimentação que ela não tem');
 assert.equal(e.text('9001','Estoque produto'),'14');
});

test('o Estoque não respondeu o catálogo: a lista abre mesmo assim e avisa; o Estoque produto é o da lista (M-710)',async()=>{
 const e=await setup(null,f=>{f.catalogo=503;}),{d}=e;await e.aba('listings');
 assert.match(d.getElementById('notice').textContent,/O Estoque não respondeu/);
 assert.equal(e.text('9001','Situação'),'Vinculado');
 assert.equal(e.text('9001','Estoque produto'),'14');
});

// M-813 (13/12/2026): excluir anúncio é de quem exclui produto na aba Produtos (o nível completo, administrador).
// Quem vende vê a coluna da caixinha e o fim da barra como todos, mas apagados, com a dica; sem o botão Lixeira; e
// a rota da lixeira não é das que o portão deixa passar.
test('M-813: quem vende vê as caixinhas e a lixeira apagadas, sem o botão Lixeira; a rota da lixeira fica barrada',async()=>{
 const e=await setup(),{d}=e;await e.aba('listings');
 assert.equal(e.t.nivel(),'movimentacao');
 const caixas=[...d.querySelectorAll('table.lst-grid tbody [data-lst-marca]')];
 assert.ok(caixas.length>0&&caixas.every(c=>c.disabled&&/administrador/.test(c.title)),'toda caixinha apagada, com a dica');
 const fim=d.querySelector('#anuncios-bar .catalog-bar-end');
 assert.equal(fim.querySelector('[data-lst-marca-todos]').disabled,true);
 assert.equal(fim.querySelector('[data-lst-excluir]').disabled,true);
 assert.match(fim.querySelector('[data-lst-excluir]').title,/administrador/);
 assert.equal(fim.querySelector('[data-lst-lixeira]'),null);
 assert.match(fim.querySelector('[data-lst-count]').textContent,/^\d+ anúncios? · 0 selecionados$/);
 for(const c of ['/api/anuncios-lixeira/excluir-varios','/api/anuncios-lixeira','/api/anuncios-lixeira/restaurar-varios'])assert.ok(!e.t.pode(c),c);
 assert.equal(await e.t.pedir('/api/anuncios-lixeira/excluir-varios'),'barrado');
 assert.ok(!e.caminhos().some(c=>c.startsWith('/api/anuncios-lixeira')),'nada da lixeira saiu');
});

// M-1113 (18/12/2026): o botão "Flex" da aba Anúncios para quem vê o Flex e entra na consulta (israel, marrocos, londres,
// churchill, cairo): a leitura das tags (GET /api/flex/tags) passa pelo nivel.js e o botão aparece pela resposta; a
// janela abre com os interruptores travados (pode_mudar falso). Ligar e desligar (PUT) não sai daqui: é do administrador.
test('M-1113: quem vê o Flex na consulta lê as tags, vê o botão depois do Atualizar e a janela com o interruptor travado; o PUT fica barrado; quem não vê o Flex não tem o botão',async()=>{
 const TAG='33333333-3333-4333-8333-333333333333';
 const tags={pode_mudar:false,tags:[{tag_id:TAG,tag:'.sp',ligado:true,desligada_em:null,desligada_por:null,contas_por_plataforma:[{plataforma:'Mercado Livre',contas:['atlas']}],contas:[{store_id:TAG,plataforma:'Mercado Livre',conta:'atlas',controla:true,porque:null}],ligados:2,desligados_com_saldo:0,nao_autorizados:0,nao_autorizados_plataformas:[],religados_30d:0,andamento:null}]};
 const e=await setup(null,f=>{f.flexTags=tags;}),{d}=e;await e.aba('listings');
 assert.equal(e.t.nivel(),'movimentacao');
 assert.equal(e.f.calls.filter(c=>c.path==='/api/flex/tags'&&c.method==='GET').length,1,'a leitura saiu');
 assert.equal(e.t.barrados().length,0);
 const b=d.querySelector('#anuncios-bar [data-anu-flex]');assert.ok(b,'o botão');assert.equal(b.textContent,'Flex');
 b.click();await settle(14);
 const ch=d.querySelector(`#anu-flex [data-anu-flex-tag="${TAG}"]`);assert.ok(ch);assert.equal(ch.disabled,true,'travado');
 assert.equal(await e.t.pedir('/api/flex/tags'),'saiu','só a leitura das tags');
 assert.equal(await e.t.pedir(`/api/flex/tags/${TAG}`),'barrado');
 const put=await e.w.eval(`fetch('/api/flex/tags/${TAG}',{method:'PUT',body:'{"ligado":false}'}).then(()=>'saiu',()=>'barrado')`);
 assert.equal(put,'barrado');
 assert.ok(!e.f.calls.some(c=>c.method==='PUT'),'nenhum PUT chegou ao DaVinci');
 assert.equal(await e.t.pedir('/api/flex/acesso'),'barrado','o /api/flex/acesso segue barrado na consulta');
 // Quem não vê o Flex: o DaVinci responde 404 e o botão não aparece.
 const sem=await setup();await sem.aba('listings');
 assert.equal(sem.d.querySelector('[data-anu-flex]'),null);
});

test('M-1114: o ?aba=anuncios (o link antigo da Logística › Flex › Anúncios Flex) abre os Anúncios de quem vê a aba; quem não a vê fica na Movimentação, sem pedir nada dos anúncios',async()=>{
 const COM_ABA='http://127.0.0.1:8765/erp?embed=1&aba=anuncios#products';
 const e=await setup(null,null,COM_ABA);
 assert.equal(e.ativa(),'listings');
 assert.equal(e.w.location.search,'?embed=1','o ?aba= saiu do endereço');
 const sem=await setup({...VENDEDOR,erp_anuncios:false,permissions:{controle_estoque:{view:true,edit:true}}},null,COM_ABA);
 assert.deepEqual(sem.abas(),['Movimentação']);
 assert.equal(sem.t.vista(),'movimentacao');
 assert.ok(!sem.caminhos().some(c=>c.startsWith('/api/estoque-anuncios/')),'nada dos anúncios');
 // A mensagem da moldura também não abre a aba para quem não a vê.
 sem.w.dispatchEvent(new sem.w.MessageEvent('message',{data:{tipo:'erp-abrir-anuncios'},origin:sem.w.location.origin,source:sem.w}));
 await settle(14);
 assert.equal(sem.t.vista(),'movimentacao');
 assert.ok(!sem.caminhos().some(c=>c.startsWith('/api/estoque-anuncios/')));
});
