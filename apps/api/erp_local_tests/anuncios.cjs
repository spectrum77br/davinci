// M-162/M-163 (Produtos 2, 29/11/2026): a aba Anúncios refeita e o vínculo manual / estoque virtual na
// linha, com as telas de verdade do ERP (os arquivos na ordem do index.html) num navegador de mentira
// (jsdom). Nada sai daqui: o fetch dublê responde no formato do contrato da leva
// (relatorios/mudancas_29nov/contrato_M161_M164.md §3, §5, §6 e §7) e guarda o que a tela pediu.
//   node erp_local_tests/anuncios.cjs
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
const settle=async(n=6)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const wait=ms=>new Promise(r=>setTimeout(r,ms));
async function until(cond,what,ms=3000){const t=Date.now();while(!cond()){if(Date.now()-t>ms)throw new Error('esperou demais: '+what);await wait(5);}}

// As contas e as 10 plataformas (A–Z pelo nome); a kfa não vem em /contas (outra equipe).
const PLATS=[['aliexpress','AliExpress'],['amazon','Amazon'],['carrefour','Carrefour'],['magalu','Magalu'],['ml','Mercado Livre'],['netshoes','Netshoes'],['shein','Shein'],['shopee','Shopee'],['temu','Temu'],['tiktok','TikTok']];
const CONTAS=[
 {integration_id:'i-am-kfa',conta:'kfa',plataforma:'amazon',plataforma_nome:'Amazon',equipe:null},
 {integration_id:'i-mg-vr',conta:'VR',plataforma:'magalu',plataforma_nome:'Magalu',equipe:'3'},
 {integration_id:'i-ml-atlas',conta:'atlas',plataforma:'ml',plataforma_nome:'Mercado Livre',equipe:'1'},
 {integration_id:'i-sh-atlas',conta:'Atlas',plataforma:'shopee',plataforma_nome:'Shopee',equipe:'1'},
 {integration_id:'i-sh-barbosa',conta:'barbosa',plataforma:'shopee',plataforma_nome:'Shopee',equipe:'2'},
];
function linha(id,o){
 const c=CONTAS.find(x=>x.integration_id===id),external=o.external_id??o.anuncio,variation=o.chave_var!==undefined?o.chave_var:(o.variacao||null);
 const linked=!!o.produto_sku&&o.situacao!=='Sem vínculo';
 return {chave_id:`${id}|${c.plataforma}|${external}|${variation??''}`,chave:{integration_id:id,external_id:external,variation_id:variation},
  plataforma:c.plataforma,plataforma_nome:c.plataforma_nome,integration_id:id,conta:c.conta,equipe:c.equipe,
  anuncio:o.anuncio,variacao:o.variacao||'',nome_anuncio:o.nome_anuncio||'',sku_anuncio:o.sku_anuncio||'',
  produto_id:o.produto_id??null,produto_sku:o.produto_sku??null,produto_nome:o.produto_nome??null,produto_situacao:o.produto_situacao??(o.produto_sku?'A':null),
  estoque_anuncio:o.estoque_anuncio??null,estoque_fonte:o.estoque_fonte||(o.link_id?'enviado':'lido'),last_sync_status:o.last_sync_status??null,last_sync_at:o.last_sync_at??null,
  estoque_produto:o.estoque_produto??null,situacao:o.situacao||(linked?'Vinculado':'Sem vínculo'),link_id:o.link_id??null,origem:o.origem??(o.link_id?'automatico':null),antes_sku:o.antes_sku??null,
  sku_diferente:!!o.sku_diferente,virtual_ligado:!!o.virtual_ligado,virtual:o.virtual??null,desfeito_a_mao:!!o.desfeito_a_mao,variacoes_nao_lidas:!!o.variacoes_nao_lidas,status_loja:'active'};
}
// Os exemplos do pedido (Magalu VR, Shopee barbosa, ML atlas, Amazon kfa) e um de cada marca.
function baseRows(filler=0){
 const rows=[
  linha('i-ml-atlas',{anuncio:'MLB5556040565',nome_anuncio:'Kit DG088 com A001',sku_anuncio:'dg088.ci+a001.ci',produto_id:'p-kit',produto_sku:'dg088.ci+a001.ci',produto_nome:'Kit DG088 + A001',estoque_anuncio:1216,last_sync_status:'skipped',last_sync_at:'2026-11-29T10:30:00Z',estoque_produto:472,link_id:'L1'}),
  linha('i-sh-barbosa',{anuncio:'22499563693',variacao:'219623382064',nome_anuncio:'DG088 Celular',sku_anuncio:'dg088.ci',produto_id:'p-dg088',produto_sku:'dg088.ci',produto_nome:'Celular DG088',estoque_anuncio:1222,last_sync_status:'ok',last_sync_at:'2026-11-29T12:45:00Z',estoque_produto:1182,link_id:'L2'}),
  linha('i-mg-vr',{anuncio:'dg088-ci-a001-ci',nome_anuncio:'Kit Magalu',sku_anuncio:'dg088.ci.a001.ci'}),
  linha('i-am-kfa',{anuncio:'B0FW5VDY42',external_id:'a015',chave_var:'B0FW5VDY42',nome_anuncio:'Fone A015',sku_anuncio:'a015',produto_id:'p-a015',produto_sku:'a015',produto_nome:'Fone A015',estoque_anuncio:1641,last_sync_status:'ok',last_sync_at:'2026-11-29T12:00:00Z',estoque_produto:1641,link_id:'L4',origem:'manual'}),
  linha('i-sh-atlas',{anuncio:'111',variacao:'222',nome_anuncio:'Capa X1',sku_anuncio:'x1.sp',produto_id:'p-x1',produto_sku:'x1.ci',produto_nome:'Capa X1',estoque_anuncio:1,last_sync_status:'retryable',last_sync_at:'2026-11-29T11:00:00Z',estoque_produto:-2,link_id:'L5',sku_diferente:true,virtual_ligado:true,virtual:1}),
  linha('i-sh-atlas',{anuncio:'333',nome_anuncio:'Película sem variações lidas',sku_anuncio:'pel.sp',variacoes_nao_lidas:true,estoque_anuncio:4}),
  linha('i-ml-atlas',{anuncio:'MLB777',nome_anuncio:'Antigo excluído',sku_anuncio:'old.sku',antes_sku:'old.sku',produto_id:'p-old',produto_sku:'old.sku',produto_nome:'Velho',produto_situacao:'E',situacao:'Sem vínculo',estoque_anuncio:0,last_sync_status:'requires_review',last_sync_at:'2026-11-29T09:00:00Z',link_id:'L7'}),
 ];
 for(let i=0;i<filler;i++)rows.push(linha('i-ml-atlas',{anuncio:`MLB9${String(i).padStart(3,'0')}`,nome_anuncio:`Z filler ${String(i).padStart(3,'0')}`,sku_anuncio:`f${i}`}));
 return rows;
}
// O catálogo ativo do menu Vincular: o kit da sugestão, o celular e 120 outros "dg…".
const CATALOGO=[{id:'p-kit',sku:'dg088.ci+a001.ci',nome:'Kit DG088 + A001'},{id:'p-dg088',sku:'dg088.ci',nome:'Celular DG088'},
 ...Array.from({length:120},(_,i)=>({id:`p-${i}`,sku:`dg${String(200+i)}.ci`,nome:`Celular ${200+i}`}))];
const plain=v=>JSON.parse(JSON.stringify(v));
function fake({filler=0}={}){
 const f={calls:[],rows:baseRows(filler),captured:'2026-11-29T10:00:00Z',aviso:null,jobs:[],refs:[],virt:{},onPoll:null,
  contasResp:{contas:CONTAS.filter(c=>c.integration_id!=='i-am-kfa').map(c=>({...c,rotulo:`${c.conta} · ${c.plataforma_nome}`,leitor:'vincular',tem_leitor:true})),total:4,com_leitor:4,pode_atualizar:true,em_andamento:null},
  atualizarResp:null,vincularResp:null};
 f.key=anuncio=>f.rows.find(r=>r.anuncio===anuncio).chave_id;
 f.state={products:[
  {sku:'dg088.ci+a001.ci',name:'Kit DG088 + A001',kind:'simple',components:[],balances:[{depot:'geral',physical:'512',reserved:'0',available:'512'}]},
  {sku:'dg088.ci',name:'Celular DG088',kind:'simple',components:[],balances:[{depot:'geral',physical:'1182',reserved:'0',available:'1182'}]},
  {sku:'a015',name:'Fone A015',kind:'simple',components:[],balances:[{depot:'geral',physical:'9',reserved:'0',available:'9'}]},
 ],deposits:[{id:'geral',name:'Geral'}],orders:[],purchases:[],movements:[],events:[],accounts:[]};
 f.list=p=>{
  const lista=k=>p.has(k)?p.get(k).split(','):null,low=v=>String(v??'').toLowerCase(),faixa=n=>n===null||n===undefined?'zerado':n<0?'negativo':n>0?'positivo':'zerado';
  let rows=f.rows.slice();const q=low(p.get('q'));
  if(q)rows=rows.filter(r=>[r.sku_anuncio,r.produto_sku,r.nome_anuncio,r.produto_nome,r.anuncio,r.variacao].some(v=>low(v).includes(q)));
  const pl=lista('plataforma'),co=lista('conta')?.map(low),eq=lista('equipe'),si=lista('situacao'),ea=lista('estoque_anuncio'),vi=lista('virtual'),ep=lista('estoque_produto');
  if(pl)rows=rows.filter(r=>pl.includes(r.plataforma));
  if(co)rows=rows.filter(r=>co.includes(low(r.conta)));
  if(eq)rows=rows.filter(r=>eq.includes(r.equipe));
  if(si)rows=rows.filter(r=>si.includes(r.situacao==='Vinculado'?'vinculado':'sem_vinculo'));
  if(ea)rows=rows.filter(r=>ea.includes(faixa(r.estoque_anuncio)));
  if(vi)rows=rows.filter(r=>vi.includes(r.virtual_ligado?'com':'sem'));
  if(ep)rows=rows.filter(r=>ep.includes(faixa(r.estoque_produto)));
  const cmp=(a,b)=>String(a).localeCompare(String(b),'pt-BR');
  rows.sort((a,b)=>cmp(a.plataforma_nome,b.plataforma_nome)||cmp(a.conta,b.conta)||cmp(a.nome_anuncio,b.nome_anuncio)||cmp(a.anuncio,b.anuncio)||cmp(a.variacao,b.variacao)||cmp(a.chave_id,b.chave_id));
  const todas=p.get('todas')==='1',offset=Number(p.get('offset')||0),limit=Number(p.get('limit')||100);
  const vis=CONTAS.filter(c=>(!pl||pl.includes(c.plataforma))&&(!co||co.includes(low(c.conta)))&&(!eq||eq.includes(c.equipe)));
  const nomes=[...new Map([...CONTAS].reverse().map(c=>[low(c.conta),c.conta])).values()].sort(cmp);
  return plain({rows:todas?rows:rows.slice(offset,offset+limit),total:rows.length,offset:todas?0:offset,limit,
   plataformas:PLATS.map(([id,nome])=>({id,nome,contas:CONTAS.filter(c=>c.plataforma===id).length})),
   contas:nomes.map(nome=>({nome,integration_ids:CONTAS.filter(c=>low(c.conta)===low(nome)).map(c=>c.integration_id),plataformas:CONTAS.filter(c=>low(c.conta)===low(nome)).map(c=>c.plataforma)})),
   equipes:['1','2','3'],contas_visiveis:vis,copia:{captured_at:f.captured,links_total:7,links_copiados:7,variacoes_total:0,variacoes_copiadas:0,aviso:f.aviso}});
 };
 f.produtos=p=>{
  const row=f.rows.find(r=>r.chave_id===p.get('chave_id'));
  const sugestao=row?.sku_anuncio==='dg088.ci.a001.ci'?CATALOGO[0]:null;
  const busca=sugestao?sugestao.sku:row?.situacao==='Vinculado'?row.produto_sku:String(row?.sku_anuncio||'').split(/[.\-+ ]/)[0];
  const q=String(p.get('q')||'').toLowerCase(),hits=CATALOGO.filter(i=>!q||i.sku.toLowerCase().includes(q)||i.nome.toLowerCase().includes(q)).sort((a,b)=>a.sku.localeCompare(b.sku));
  return plain({itens:hits.slice(0,50),mostrando:Math.min(50,hits.length),total:hits.length,sugestao,busca_inicial:busca});
 };
 f.handle=async(url,options={})=>{
  const u=new URL(url,'http://127.0.0.1:8765'),method=String(options.method||'GET').toUpperCase(),body=options.body?JSON.parse(options.body):null;
  f.calls.push({path:u.pathname,params:Object.fromEntries(u.searchParams),method,body,headers:options.headers||{},credentials:options.credentials});
  const reply=(status,data)=>({ok:status<400,status,json:async()=>plain(data)});
  if(u.pathname==='/api/erp-local/state')return reply(200,f.state);
  if(/^\/api\/(produto-regras|produto-cadastros|produto-midias)\//.test(u.pathname))return reply(503,{});
  if(u.pathname==='/api/erp-local/anuncios')return reply(200,f.list(u.searchParams));
  if(u.pathname==='/api/erp-local/anuncios/produtos')return reply(200,f.produtos(u.searchParams));
  if(u.pathname==='/api/erp-local/anuncios/releitura'&&method==='POST')return reply(202,{pedido_id:1,pedido_em:'2026-11-29T13:00:30Z',captured_at:f.captured});
  if(u.pathname==='/api/erp-local/reference'){f.onPoll?.('reference');return reply(200,{configured:true,snapshot:{captured_at:f.refs.length>1?f.refs.shift():f.refs[0]||f.captured}});}
  if(u.pathname==='/api/anuncios/atualizar-contas/contas')return reply(200,f.contasResp);
  if(u.pathname==='/api/anuncios/atualizar-contas'&&method==='POST')return f.atualizarResp?reply(...f.atualizarResp):reply(201,{job_id:'J1',contas:body.integration_ids.length,com_leitor:body.integration_ids.length,ignoradas:0});
  if(u.pathname==='/api/jobs/J1'){f.onPoll?.('job');return reply(200,f.jobs.length>1?f.jobs.shift():f.jobs[0]);}
  if(u.pathname==='/api/vinculos/manual'&&method==='POST'){
   if(f.vincularResp)return reply(...f.vincularResp);
   const item=CATALOGO.find(i=>i.id===body.product_id);
   return reply(200,{acao:'criado',vinculo:{id:'L9',product_id:item.id,integration_id:body.integration_id,external_id:body.external_id,variation_id:body.variation_id,stock:512,last_sync_status:'ok',last_sync_at:'2026-11-29T13:00:00Z',origem:'manual',produto_sku:item.sku,produto_nome:item.nome,produto_situacao:'A',situacao:'Vinculado',external_sku:item.sku,estoque_virtual_ligado:false,estoque_virtual:null,updated_at:'2026-11-29T13:00:00Z'},envio:{status:'ok',enviado:512},aviso:'A Magalu ainda não publicou este anúncio (BLOCKED): o estoque vai assim mesmo.',avisos:[]});
  }
  if(u.pathname==='/api/vinculos/manual/desfazer'&&method==='POST')return reply(200,{acao:'desfeito_a_mao',vinculo:null,situacao:'Sem vínculo',desfeito_a_mao:true,envio:null,estoque_no_anuncio:1222,aviso:null,avisos:['O Flex para de mandar esta variação.']});
  const virtual=u.pathname.match(/^\/api\/product-links\/([^/]+)\/estoque-virtual$/);
  if(virtual){
   const id=virtual[1],v=f.virt[id]||{ligado:false,numero:null};
   if(method==='GET')return reply(200,{vinculo:{id},ligado:v.ligado,numero:v.numero,sem_virtual:1222,com_virtual:v.ligado?Math.min(1222,v.numero):1222,envio:null,aviso:null,avisos:[]});
   if(typeof body.numero!=='number'&&body.numero!==null)return reply(422,{detail:{code:'estoque_virtual_invalido',message:'é um número inteiro de peças'}});
   f.virt[id]={ligado:body.ligado,numero:body.numero??v.numero};
   const com=body.ligado?Math.min(1222,body.numero):1222;
   return reply(200,{vinculo:{id,stock:com,last_sync_status:'ok',last_sync_at:'2026-11-29T13:05:00Z',estoque_virtual_ligado:body.ligado,estoque_virtual:f.virt[id].numero,estoque_virtual_em:'2026-11-29T13:05:00Z'},ligado:body.ligado,numero:f.virt[id].numero,sem_virtual:1222,com_virtual:com,envio:{status:'ok',enviado:com},aviso:null,avisos:[]});
  }
  return reply(404,{});
 };
 return f;
}
async function setup(opts={}){
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake(opts);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 // Um eval só: o const/let do alto dos arquivos não é visto de um segundo eval. A ponte (só do teste)
 // encurta os prazos do Atualizar e manda reler a lista.
 w.eval(code+'\n;window.__anuTeste={tempos:atualizarTempos,reler(){anuKey=null;anuRender();}};');
 await settle();
 d.querySelector('nav [data-page=products]').click();
 const e={dom,w,d,f};
 e.listings=async()=>{d.querySelector('[data-products-view=listings]').click();await settle();};
 e.headers=()=>[...d.querySelectorAll('table.lst-grid thead th')].map(th=>th.textContent);
 e.row=anuncio=>d.querySelector(`tr[data-lst-row="${f.key(anuncio)}"]`);
 e.cell=(anuncio,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return e.row(anuncio).children[i];};
 e.text=(anuncio,label)=>e.cell(anuncio,label).textContent;
 e.anuncios=()=>[...d.querySelectorAll('table.lst-grid tbody tr[data-lst-row]')].map(tr=>f.rows.find(r=>r.chave_id===tr.dataset.lstRow).anuncio);
 e.lists=()=>f.calls.filter(c=>c.path==='/api/erp-local/anuncios');
 e.last=()=>e.lists().at(-1).params;
 e.posts=path=>f.calls.filter(c=>c.method==='POST'&&c.path===path);
 // Digitar = o campo com o foco, o texto e o evento input (como o navegador).
 e.type=(el,value)=>{el.focus();el.value=value;el.dispatchEvent(new w.Event('input',{bubbles:true}));};
 e.key=(el,key)=>el.dispatchEvent(new w.KeyboardEvent('keydown',{key,bubbles:true}));
 e.change=(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
 e.option=(key,value)=>d.querySelector(`[data-lst-option="${key}"][value="${value}"]`);
 e.notice=()=>d.getElementById('notice').textContent;
 e.menuLabels=()=>[...d.querySelectorAll('[data-lst-menu-box] .catalog-bar-options label')].map(l=>l.textContent);
 return e;
}

test('M-162: tabs in A–Z open on Produtos; Produto x Anúncio has its own tab; the Anúncios bar; the Produtos tab stays the same',async()=>{
 const e=await setup(),d=e.d;
 assert.deepEqual([...d.querySelectorAll('#products-view-tabs [data-products-view]')].map(t=>t.textContent),['Anúncios','Produto x Anúncio','Produtos']);
 assert.equal(d.querySelector('#products-view-tabs .active').dataset.productsView,'products');
 const productBar=()=>[...d.querySelectorAll('#catalog-search > .catalog-bar-filter > button, #catalog-search > button, #catalog-search > .catalog-bar-end > *')].map(b=>b.getAttribute('aria-label')||b.textContent.trim());
 const before=productBar();
 assert.deepEqual(before,['Estoque','Tags','Categoria','Situação','Layout','Excel','Atualizar','Configuração','Selecionar todos','Excluir selecionados','3 produtos · 0 selecionados']);
 assert.equal(e.lists().length,0,'a aba Produtos não pede os anúncios');
 // O "Atualizar" da barra de Produtos continua relendo o state.
 const reads=e.f.calls.filter(c=>c.path==='/api/erp-local/state').length;
 d.querySelector('[data-products-refresh]').click();await settle();
 assert.equal(e.f.calls.filter(c=>c.path==='/api/erp-local/state').length,reads+1);
 d.querySelector('[data-products-view=product_ads]').click();
 assert.ok(d.getElementById('produto-anuncio-bar'),'a aba Produto x Anúncio (M-164, produto_anuncio.cjs) com a barra dela');
 assert.equal(d.body.dataset.productsTab,'product_ads');
 await e.listings();
 assert.equal(d.body.dataset.productsTab,'listings');
 const bar=d.getElementById('anuncios-bar');
 assert.ok(bar.classList.contains('catalog-bar'));
 assert.equal(bar.querySelector('[name=query]').getAttribute('placeholder'),'Buscar por SKU ou nome...');
 assert.deepEqual([...bar.querySelectorAll(':scope > .catalog-bar-filter > button, :scope > button')].map(b=>b.textContent.trim()),['Plataforma','Contas','Equipes','Layout','Excel','Atualizar']);
 assert.ok(bar.querySelector('[data-atualizar-menu]').classList.contains('catalog-bar-primary'),'Atualizar azul');
 assert.equal(bar.querySelectorAll('[data-atualizar-menu] svg').length,2,'Atualizar com a seta');
 assert.equal(bar.querySelector('[data-lst-count]').textContent,'7 anúncios');
 // Saíram título e frase, Situação, Pesquisar, Ver ocultos, Vincular, Sincronizar e Organizar.
 for(const gone of ['#listings-filter','[data-listings-refresh]','[data-listings-link]','[data-listings-organize]','[data-homolog-sync]','#content .panel h2'])assert.equal(d.querySelector(gone),null,gone);
 // De volta a Produtos: a mesma barra de antes.
 d.querySelector('[data-products-view=products]').click();
 assert.deepEqual(productBar(),before);
});

test('M-162: Plataforma (only with an account), Contas (one name, with search) and Equipes filter on the server; menus A–Z with Marcar todas · Limpar',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 assert.deepEqual(e.last(),{offset:'0',limit:'100'});
 d.querySelector('[data-lst-menu=plataforma]').click();
 const box=d.querySelector('[data-lst-menu-box=plataforma]');
 assert.equal(box.getAttribute('role'),'group');
 assert.deepEqual([...box.querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 assert.deepEqual(e.menuLabels(),['Amazon','Magalu','Mercado Livre','Shopee'],'só plataformas com conta, A–Z');
 e.change(e.option('plataforma','amazon'),false);await settle();
 assert.equal(e.last().plataforma,'magalu,ml,shopee');
 assert.equal(d.querySelector('[data-lst-menu=plataforma]').textContent,'Plataforma (3)');
 assert.ok(!e.anuncios().includes('B0FW5VDY42'));
 assert.equal(d.activeElement,e.option('plataforma','amazon'),'o foco fica na caixa');
 // Nada marcado = nenhum anúncio, sem perguntar ao ERP.
 const asked=e.lists().length;
 d.querySelector('[data-lst-none=plataforma]').click();await settle();
 assert.equal(e.lists().length,asked);assert.equal(d.querySelector('[data-lst-count]').textContent,'0 anúncios');
 assert.match(d.querySelector('table.lst-grid tbody').textContent,/Nenhum anúncio nesta seleção/);
 d.querySelector('[data-lst-all=plataforma]').click();await settle();
 assert.equal(e.last().plataforma,undefined);
 // Clique fora fecha.
 d.body.click();assert.equal(d.querySelector('[data-lst-menu-box]'),null);
 // Contas: um nome por conta, A–Z, com a busca do menu; Limpar vale para as encontradas.
 d.querySelector('[data-lst-menu=conta]').click();
 assert.deepEqual(e.menuLabels(),['atlas','barbosa','kfa','VR']);
 const search=d.querySelector('[data-lst-contas-q]');
 assert.equal(search.getAttribute('placeholder'),'Buscar conta…');assert.equal(d.activeElement,search);
 e.type(search,'b');
 assert.deepEqual(e.menuLabels(),['barbosa']);assert.equal(d.activeElement.getAttribute('data-lst-contas-q'),'');
 d.querySelector('[data-lst-none=conta]').click();await settle();
 assert.equal(e.last().conta,'atlas,kfa,VR');
 assert.ok(!e.anuncios().includes('22499563693'));
 // Esc fecha e o foco volta ao botão.
 e.key(d.activeElement||d.body,'Escape');
 assert.equal(d.querySelector('[data-lst-menu-box]'),null);assert.equal(d.activeElement,d.querySelector('[data-lst-menu=conta]'));
 d.querySelector('[data-lst-menu=conta]').click();d.querySelector('[data-lst-all=conta]').click();await settle();
 assert.equal(e.last().conta,undefined);
 // Equipes "1", "2", "3".
 d.querySelector('[data-lst-menu=equipe]').click();
 assert.deepEqual(e.menuLabels(),['1','2','3']);
 e.change(e.option('equipe','1'),false);await settle();
 assert.equal(e.last().equipe,'2,3');
 assert.equal(d.querySelector('[data-lst-menu=equipe]').textContent,'Equipes (2)');
 // A busca: SKUs, nomes, anúncio e variação, enquanto digita.
 e.type(d.querySelector('#anuncios-bar [name=query]'),'dg088');
 await wait(300);await settle();
 assert.equal(e.last().q,'dg088');assert.equal(e.last().offset,'0');
 assert.equal(d.activeElement,d.querySelector('#anuncios-bar [name=query]'),'o foco continua na busca');
});

test('M-162: Layout with the 12 columns (9 open), remembered in this browser, and Filtrar on six of them',async()=>{
 const e=await setup(),d=e.d,w=e.w;await e.listings();
 assert.deepEqual(e.headers(),['Plataforma','Conta','Anúncio','Anúncio variação','SKU do anúncio','SKU do produto','Estoque anúncio','Estoque produto','Situação']);
 assert.equal(d.querySelector('table.lst-grid').style.minWidth,'1220px');
 d.querySelector('[data-lst-menu=layout]').click();
 const rows=[...d.querySelectorAll('[data-lst-layout-row]')];
 assert.deepEqual(rows.map(r=>r.querySelector('label').textContent),['Plataforma','Conta','Equipe','Anúncio','Anúncio variação','Nome do anúncio','Nome do produto','SKU do anúncio','SKU do produto','Estoque anúncio','Estoque produto','Situação']);
 assert.equal(rows.filter(r=>r.querySelector('input').checked).length,9);
 assert.deepEqual(rows.filter(r=>r.querySelector('[data-lst-layout-filter]')).map(r=>r.dataset.lstLayoutRow),['plataforma','conta','equipe','estoque_anuncio','estoque_produto','situacao']);
 assert.deepEqual([...d.querySelectorAll('[data-lst-menu-box=layout] > .catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 e.change(d.querySelector('[data-lst-column=equipe]'),true);
 assert.deepEqual(e.headers().slice(0,3),['Plataforma','Conta','Equipe']);
 assert.equal(d.querySelector('table.lst-grid').style.minWidth,'1292px');
 assert.equal(JSON.parse(w.localStorage.getItem('erp.produtos2.anuncios.colunas')).equipe,true);
 assert.ok(d.querySelector('[data-lst-menu-box=layout]'),'o menu continua aberto');
 // Estoque anúncio: Negativo / Positivo / Zerado e, à parte, Com / Sem virtual.
 d.querySelector('[data-lst-layout-filter=estoque_anuncio]').click();
 const box=d.querySelector('[data-lst-layout-box=estoque_anuncio]');
 assert.deepEqual([...box.querySelectorAll('[data-lst-layout-group]')].map(g=>[...g.querySelectorAll('label')].map(l=>l.textContent)),[['Negativo','Positivo','Zerado'],['Com virtual','Sem virtual']]);
 e.change(e.option('virtual','sem'),false);await settle();
 assert.equal(e.last().virtual,'com');
 assert.deepEqual(e.anuncios(),['111']);
 assert.ok(d.querySelector('[data-lst-menu=layout]').classList.contains('is-filtered'),'Layout acende');
 assert.equal(d.querySelector('[data-lst-layout-filter=estoque_anuncio]').textContent,'Filtro ligado');
 d.querySelector('[data-lst-all=virtual]').click();await settle();
 assert.ok(!d.querySelector('[data-lst-menu=layout]').classList.contains('is-filtered'));
 // Estoque produto e Situação.
 d.querySelector('[data-lst-layout-filter=estoque_produto]').click();
 assert.deepEqual([...d.querySelectorAll('[data-lst-layout-box=estoque_produto] label')].map(l=>l.textContent),['Negativo','Positivo','Zerado']);
 e.change(e.option('estoque_produto','positivo'),false);e.change(e.option('estoque_produto','zerado'),false);await settle();
 assert.equal(e.last().estoque_produto,'negativo');
 d.querySelector('[data-lst-all=estoque_produto]').click();await settle();
 d.querySelector('[data-lst-layout-filter=situacao]').click();
 assert.deepEqual([...d.querySelectorAll('[data-lst-layout-box=situacao] label')].map(l=>l.textContent),['Sem vínculo','Vinculado']);
 e.change(e.option('situacao','vinculado'),false);await settle();
 assert.equal(e.last().situacao,'sem_vinculo');
 assert.ok(e.anuncios().every(a=>['dg088-ci-a001-ci','333','MLB777'].includes(a)));
 // Plataforma no Layout = o botão da barra (o mesmo filtro).
 d.querySelector('[data-lst-layout-filter=plataforma]').click();
 e.change(e.option('plataforma','shopee'),false);await settle();
 assert.equal(d.querySelector('[data-lst-menu=plataforma]').textContent,'Plataforma (3)');
 // Limpar as colunas.
 d.querySelector('[data-lst-layout-none]').click();
 assert.match(d.querySelector('table.lst-grid tbody').textContent,/Marque ao menos uma coluna no Layout/);
 d.querySelector('[data-lst-layout-all]').click();
 assert.equal(e.headers().length,12);
 // As larguras do pedido no CSS.
 const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8');
 for(const rule of ['.lst-grid .lst-col-plataforma,.lst-grid .lst-col-conta{width:110px}','.lst-grid .lst-col-equipe{width:72px}','.lst-grid .lst-col-anuncio,.lst-grid .lst-col-variacao{width:140px}','.lst-grid .lst-col-nome_anuncio,.lst-grid .lst-col-nome_produto{width:240px}','.lst-grid .lst-col-sku_anuncio,.lst-grid .lst-col-sku_produto{width:200px}','.lst-grid .lst-col-estoque_anuncio,.lst-grid .lst-col-estoque_produto{width:110px}','.lst-grid .lst-col-situacao{width:100px}','.lst-grid>thead>tr>th{background:rgb(243,244,246);text-align:center}'])assert.ok(css.includes(rule),rule);
 // Lembrado neste navegador: outra tela com o mesmo armazenamento abre com a Equipe.
 const saved=w.localStorage.getItem('erp.produtos2.anuncios.colunas');
 const again=await setup();again.w.localStorage.setItem('erp.produtos2.anuncios.colunas',saved);
 await again.listings();
 assert.equal(again.headers().length,12);
});

test('M-162: cells — Situação as plain text, codes in mono, "—" when empty, the Estoque anúncio tip by last_sync_status and the marks',async()=>{
 const e=await setup(),d=e.d;e.f.aviso='A cópia tem mais de 2 horas: os números podem estar atrasados.';await e.listings();
 assert.match(d.querySelector('.lst-aviso').textContent,/mais de 2 horas/);
 // ML atlas: "1.216 · sem envio" (o dono aprovou o último enviado).
 assert.equal(e.text('MLB5556040565','Estoque anúncio'),'1.216 · sem envio');
 assert.equal(e.cell('MLB5556040565','Estoque anúncio').title,'Envio pulado em 29/11 07:30: o anúncio está em revisão, pausado ou inativo na conta.');
 assert.equal(e.text('MLB5556040565','Estoque produto'),'472');
 assert.equal(e.text('MLB5556040565','Situação'),'Vinculado');
 // Shopee barbosa: o enviado, com a dica.
 assert.equal(e.text('22499563693','Estoque anúncio'),'1.222');
 assert.equal(e.cell('22499563693','Estoque anúncio').title,'Enviado em 29/11 09:45.');
 assert.equal(e.text('22499563693','Anúncio variação'),'219623382064');
 // Magalu VR sem vínculo: "Vincular", estoque lido da loja ("—"), Situação "Sem vínculo".
 assert.equal(e.text('dg088-ci-a001-ci','Anúncio variação'),'—');
 const vincular=e.cell('dg088-ci-a001-ci','SKU do produto').querySelector('button');
 assert.equal(vincular.textContent,'Vincular');assert.ok(vincular.classList.contains('lst-link'));
 assert.equal(e.text('dg088-ci-a001-ci','Estoque anúncio'),'—');
 assert.equal(e.cell('dg088-ci-a001-ci','Estoque anúncio').title,'Estoque lido da conta.');
 assert.equal(e.cell('dg088-ci-a001-ci','Estoque anúncio').querySelector('button'),null,'sem vínculo: sem o menu do virtual');
 assert.equal(e.text('dg088-ci-a001-ci','Estoque produto'),'—');
 assert.equal(e.text('dg088-ci-a001-ci','Situação'),'Sem vínculo');
 // Amazon kfa: anúncio = ASIN, variação vazia, SKU do anúncio = seller-SKU; manual.
 assert.equal(e.text('B0FW5VDY42','Anúncio'),'B0FW5VDY42');assert.equal(e.text('B0FW5VDY42','Anúncio variação'),'—');
 assert.equal(e.text('B0FW5VDY42','SKU do anúncio'),'a015');assert.equal(e.text('B0FW5VDY42','SKU do produto'),'a015 · manual');
 // Shopee Atlas: SKU diferente, virtual, erro.
 assert.equal(e.text('111','SKU do produto'),'x1.ci · SKU diferente');
 assert.equal(e.text('111','Estoque anúncio'),'1 · virtual');
 assert.equal(e.cell('111','Estoque anúncio').title,'Envio com erro em 29/11 08:00; vai tentar de novo.');
 assert.equal(e.text('111','Estoque produto'),'-2');
 assert.equal(e.cell('111','SKU do produto').querySelector('.lst-mark').textContent,' · SKU diferente');
 // Shopee com variações não lidas: a marca no lugar do Vincular.
 assert.equal(e.text('333','SKU do produto'),'variações não lidas');assert.equal(e.cell('333','SKU do produto').querySelector('button'),null);
 // Produto excluído = "Sem vínculo", com o Vincular; a dica do envio esperando revisão.
 assert.equal(e.text('MLB777','Situação'),'Sem vínculo');assert.equal(e.text('MLB777','SKU do produto'),'Vincular');
 assert.equal(e.cell('MLB777','Estoque anúncio').title,'Envio esperando revisão em 29/11 06:00.');
 // Letra de máquina nos códigos; nomes à esquerda; Situação sem cor.
 for(const label of ['Anúncio','Anúncio variação','SKU do anúncio'])assert.ok(e.cell('22499563693',label).classList.contains('lst-code'),label);
 assert.ok(e.cell('22499563693','SKU do produto').classList.contains('lst-code'));
 assert.equal(d.querySelectorAll('table.lst-grid .badge').length,0);
 // Nome do produto só no "Vinculado"; nome longo com a dica.
 d.querySelector('[data-lst-menu=layout]').click();
 e.change(d.querySelector('[data-lst-column=nome_produto]'),true);e.change(d.querySelector('[data-lst-column=nome_anuncio]'),true);
 assert.equal(e.text('MLB777','Nome do produto'),'—');assert.equal(e.text('22499563693','Nome do produto'),'Celular DG088');
 assert.ok(e.cell('333','Nome do anúncio').classList.contains('lst-name'));
 assert.equal(e.cell('333','Nome do anúncio').title,'Película sem variações lidas');
});

test('M-162: order from the server and 100 per page with Anterior / Próxima',async()=>{
 const e=await setup({filler:150}),d=e.d;await e.listings();
 assert.deepEqual(e.anuncios().slice(0,4),['B0FW5VDY42','dg088-ci-a001-ci','MLB777','MLB5556040565'],'Plataforma, Conta, Nome do anúncio');
 assert.equal(d.querySelector('.lst-pager span').textContent,'1–100 de 157');
 assert.ok(d.querySelector('[data-lst-page="-1"]').disabled);
 assert.equal(d.querySelector('[data-lst-count]').textContent,'157 anúncios');
 d.querySelector('[data-lst-page="1"]').click();await settle();
 assert.equal(e.last().offset,'100');
 assert.equal(d.querySelector('.lst-pager span').textContent,'101–157 de 157');
 assert.ok(d.querySelector('[data-lst-page="1"]').disabled);
 assert.deepEqual(e.anuncios().slice(-3),['111','333','22499563693'],'Shopee no fim: Atlas, depois barbosa');
 d.querySelector('[data-lst-page="-1"]').click();await settle();
 assert.equal(e.last().offset,'0');
 // Filtro novo volta à primeira página.
 d.querySelector('[data-lst-page="1"]').click();await settle();
 d.querySelector('[data-lst-menu=equipe]').click();e.change(e.option('equipe','3'),false);await settle();
 assert.equal(e.last().offset,'0');
});

test('M-162: Excel downloads the whole filtered list (todas=1) in the Layout columns',async()=>{
 const e=await setup({filler:150}),d=e.d,w=e.w;await e.listings();
 w.eval('xlsxDownload=(name,bytes)=>{window.__planilha={name,bytes};}');
 d.querySelector('[data-lst-menu=plataforma]').click();e.change(e.option('plataforma','amazon'),false);await settle();
 d.querySelector('[data-lst-menu=layout]').click();
 e.change(d.querySelector('[data-lst-column=plataforma]'),false);e.change(d.querySelector('[data-lst-column=equipe]'),true);
 d.querySelector('[data-lst-excel]').click();await settle(10);
 const call=e.lists().at(-1);
 assert.deepEqual(call.params,{plataforma:'magalu,ml,shopee',todas:'1'});
 const sheet=w.__planilha;assert.match(sheet.name,/^anuncios-\d{4}-\d{2}-\d{2}\.xlsx$/);
 const xml=Buffer.from(sheet.bytes).toString('utf8'),data=xml.slice(xml.lastIndexOf('<sheetData>'),xml.lastIndexOf('</sheetData>'));
 const rows=[...data.matchAll(/<row r="\d+">(.*?)<\/row>/g)].map(m=>[...m[1].matchAll(/<t xml:space="preserve">(.*?)<\/t>|<v>(.*?)<\/v>/g)].map(x=>x[1]??Number(x[2])));
 assert.deepEqual(rows[0],['Conta','Equipe','Anúncio','Anúncio variação','SKU do anúncio','SKU do produto','Estoque anúncio','Estoque produto','Situação']);
 assert.equal(rows.length,1+156,'a lista inteira, não só a página');
 assert.deepEqual(rows.find(r=>r.includes('MLB5556040565')),['atlas','1','MLB5556040565','dg088.ci+a001.ci','dg088.ci+a001.ci',1216,472,'Vinculado']);
 assert.match(e.notice(),/Planilha com 156 anúncios baixada/);
});

test('M-162: Atualizar geral — the visible accounts the person can mark, follows the job, waits for the copy and rereads the list',async()=>{
 const e=await setup(),d=e.d,w=e.w;await e.listings();
 Object.assign(w.__anuTeste.tempos,{tarefa:10,copia:10});
 e.f.jobs=[{id:'J1',status:'running',total:4,processed:1,result:{em_leitura:[{integration_id:'i-ml-atlas',conta:'atlas',plataforma:'ml'}],anuncios_lidos:10,fase:'lendo'}},
  {id:'J1',status:'running',total:4,processed:3,result:{em_leitura:[{integration_id:'i-mg-vr',conta:'VR',plataforma:'magalu'}],anuncios_lidos:250,fase:'lendo'}},
  {id:'J1',status:'succeeded',total:4,processed:4,finished_at:'2026-11-29T13:00:00Z',result:{contas:4,feitas:4,vinculos_criados:2,vinculos_movidos:1,aviso:null}}];
 e.f.refs=['2026-11-29T12:00:00Z','2026-11-29T12:00:00Z','2026-11-29T13:01:00Z'];
 const seen=[];e.f.onPoll=kind=>seen.push([kind,d.querySelector('[data-atualizar-faixa]').hidden,d.querySelector('[data-atualizar-faixa]').textContent]);
 d.querySelector('[data-atualizar-menu]').click();
 const menu=()=>d.querySelector('[data-atualizar-box]');
 assert.match(menu().textContent,/O que atualizar/);assert.match(menu().textContent,/Carregando as contas…/);
 await settle();
 const contas=e.f.calls.find(c=>c.path==='/api/anuncios/atualizar-contas/contas');assert.equal(contas.credentials,'same-origin');
 assert.deepEqual([...menu().querySelectorAll('.catalog-bar-note')].map(p=>p.textContent),['Ler os anúncios das contas e vincular pelo SKU.','Pode levar alguns minutos por conta; roda uma leitura por vez.']);
 const modes=[...menu().querySelectorAll('[data-atualizar-modo]')];
 assert.deepEqual(modes.map(r=>r.parentElement.textContent),['Geral · todas as visíveis (4 contas)','Por conta · 0 marcadas'],'a kfa é visível, mas não vem em /contas');
 assert.ok(modes[0].checked,'Geral já marcada');
 const go=menu().querySelector('[data-atualizar-go]');assert.equal(go.disabled,false);
 go.click();await settle();
 const post=e.posts('/api/anuncios/atualizar-contas');
 assert.equal(post.length,1);
 assert.deepEqual(post[0].body,{integration_ids:['i-ml-atlas','i-sh-atlas','i-sh-barbosa','i-mg-vr'],modo:'geral'});
 assert.equal(post[0].credentials,'same-origin');
 assert.equal(menu(),null,'o menu fecha');
 assert.match(e.notice(),/Atualizar começou: 4 contas\. A lista relê sozinha no fim\./);
 assert.equal(d.querySelector('[data-atualizar-rotulo]').textContent,'Atualizando…');
 await until(()=>/Atualizar terminou/.test(e.notice()),'o fim da atualização');
 assert.equal(e.notice(),'Atualizar terminou: 4 de 4 contas · 2 vínculos criados · 1 movido. A lista já mostra a leitura nova.');
 // A faixa mostrou a barra e as contas lendo agora, e depois "Lendo a cópia do DaVinci…".
 assert.ok(seen.some(([kind,hidden,text])=>kind==='job'&&!hidden&&text==='Atualizando 1 de 4 contas · lendo atlas · Mercado Livre · 10 anúncios lidos'),JSON.stringify(seen));
 assert.ok(seen.some(([kind,hidden,text])=>kind==='reference'&&!hidden&&text==='Lendo a cópia do DaVinci…'),JSON.stringify(seen));
 assert.ok(e.f.calls.filter(c=>c.path==='/api/jobs/J1').length>=3);
 const releitura=e.posts('/api/erp-local/anuncios/releitura');
 assert.equal(releitura.length,1);assert.equal(releitura[0].headers['X-ERP-Local'],'1');
 assert.ok(e.f.calls.filter(c=>c.path==='/api/erp-local/reference').length>=3,'esperou a cópia passar da hora do fim');
 const lastRef=e.f.calls.map(c=>c.path).lastIndexOf('/api/erp-local/reference'),lastList=e.f.calls.map(c=>c.path).lastIndexOf('/api/erp-local/anuncios');
 assert.ok(lastList>lastRef,'relê a lista depois da cópia nova');
 assert.ok(d.querySelector('[data-atualizar-faixa]').hidden);assert.equal(d.querySelector('[data-atualizar-rotulo]').textContent,'Atualizar');
 assert.equal(w.sessionStorage.getItem('erp.produtos2.atualizar'),null);
 // A aba não grava nada no ERP: o único POST ao ERP é o pedido de releitura (que só lê o DaVinci).
 assert.deepEqual([...new Set(e.f.calls.filter(c=>c.method==='POST'&&c.path.startsWith('/api/erp-local/')).map(c=>c.path))],['/api/erp-local/anuncios/releitura']);
});

test('M-162: Atualizar por conta — only the marked accounts; 409 shows the DaVinci message; busy or no permission keeps it off',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 d.querySelector('[data-lst-menu=plataforma]').click();
 for(const p of ['amazon','magalu','ml'])e.change(e.option('plataforma',p),false);
 await settle();
 d.querySelector('[data-atualizar-menu]').click();await settle();
 const menu=()=>d.querySelector('[data-atualizar-box]');
 assert.equal(d.querySelector('[data-lst-menu-box]'),null,'um menu aberto por vez');
 assert.match(menu().textContent,/Geral · todas as visíveis \(2 contas\)/);
 e.change(menu().querySelector('[data-atualizar-modo][value=por_conta]'),true);
 assert.deepEqual([...menu().querySelectorAll('[data-atualizar-conta]')].map(i=>[i.parentElement.textContent,i.checked]),[['Atlas · Shopee',false],['barbosa · Shopee',false]],'conta · plataforma, A–Z, nenhuma marcada');
 assert.ok(menu().querySelector('[data-atualizar-go]').disabled);
 e.change(menu().querySelector('[data-atualizar-conta="i-sh-barbosa"]'),true);
 assert.match(menu().textContent,/Por conta · 1 marcada/);
 assert.equal(menu().querySelector('[data-atualizar-go]').disabled,false);
 e.f.atualizarResp=[409,{detail:{code:'sync_already_running',message:'Já tem o Vincular rodando, de harry, desde 14:02. Tente quando terminar.'}}];
 menu().querySelector('[data-atualizar-go]').click();await settle();
 assert.deepEqual(e.posts('/api/anuncios/atualizar-contas')[0].body,{integration_ids:['i-sh-barbosa'],modo:'por_conta'});
 assert.ok(menu(),'o menu continua aberto');
 assert.match(menu().querySelector('.lst-erro').textContent,/Já tem o Vincular rodando, de harry, desde 14:02\. Tente quando terminar\./);
 assert.equal(e.f.calls.filter(c=>c.path.startsWith('/api/jobs/')).length,0);
 // Esc fecha e o foco volta ao botão.
 e.key(d.body,'Escape');assert.equal(menu(),null);assert.equal(d.activeElement,d.querySelector('[data-atualizar-menu]'));
 // Outra rodada em andamento ou sem a permissão de editar: o botão fica cinza, com o motivo.
 e.f.contasResp={...e.f.contasResp,em_andamento:{job_id:'X',message:'Já tem o Atualizar por conta rodando, de ana, desde 13:10. Tente quando terminar.'}};
 d.querySelector('[data-atualizar-menu]').click();await settle();
 assert.ok(menu().querySelector('[data-atualizar-go]').disabled);assert.match(menu().textContent,/de ana, desde 13:10/);
 d.body.click();assert.equal(menu(),null,'clique fora fecha');
 e.f.contasResp={...e.f.contasResp,em_andamento:null,pode_atualizar:false};
 d.querySelector('[data-atualizar-menu]').click();await settle();
 assert.ok(menu().querySelector('[data-atualizar-go]').disabled);assert.match(menu().textContent,/falta a permissão de editar Produtos/);
});

test('M-163: Vincular with the suggestion — the menu texts, the search already filled, and the row turns "Vinculado · manual" until a newer copy',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 const cell=e.cell('dg088-ci-a001-ci','SKU do produto');
 cell.querySelector('[data-lst-vincular]').click();
 const pop=()=>d.querySelector('[data-lst-pop=vincular]');
 assert.equal(pop().getAttribute('role'),'dialog');
 assert.ok(!d.querySelector('.lst-frame').contains(pop()),'fora da moldura (não é cortado)');
 assert.equal(pop().querySelector('.lst-pop-title').textContent,'Vincular a um produto');
 assert.equal(pop().querySelector('[data-lst-vinc-anuncio]').textContent,'Anúncio dg088-ci-a001-ci · SKU no anúncio: dg088.ci.a001.ci');
 assert.ok(e.cell('dg088-ci-a001-ci','SKU do produto').classList.contains('is-open'));
 await settle(10);
 assert.equal(pop().querySelector('[data-lst-vinc-sugestao]').textContent,'Sugestão: dg088.ci+a001.ci tem o mesmo SKU do anúncio, só muda a pontuação.');
 const search=pop().querySelector('[data-lst-vinc-q]');
 assert.equal(search.getAttribute('placeholder'),'Buscar por SKU ou nome...');
 assert.equal(search.value,'dg088.ci+a001.ci');assert.equal(d.activeElement,search);assert.equal(search.selectionStart,search.value.length,'cursor no fim');
 const asked=e.f.calls.filter(c=>c.path==='/api/erp-local/anuncios/produtos');
 assert.deepEqual(asked.map(c=>c.params),[{chave_id:e.f.key('dg088-ci-a001-ci')},{chave_id:e.f.key('dg088-ci-a001-ci'),q:'dg088.ci+a001.ci'}]);
 const items=()=>[...pop().querySelectorAll('.lst-pop-item')].map(l=>[l.querySelector('.lst-pop-sku').textContent,l.querySelector('.lst-pop-nome').textContent,l.querySelector('input').checked]);
 assert.deepEqual(items(),[['dg088.ci+a001.ci','Kit DG088 + A001',false]]);
 assert.equal(pop().querySelector('[data-lst-vinc-foot]').textContent,'Só aparecem produtos ativos.');
 // Digitar busca outros (no menu, sem gravar nada).
 e.type(search,'dg');await wait(300);await settle();
 assert.equal(pop().querySelector('[data-lst-vinc-foot]').textContent,'Mostrando 50 de 122 produtos ativos. Digite para achar outro.');
 assert.equal(pop().querySelectorAll('.lst-pop-item').length,50);
 e.type(search,'zzz');await wait(300);await settle();
 assert.equal(pop().querySelector('[data-lst-vinc-foot]').textContent,'Nenhum produto com essa busca.');
 e.type(search,'dg088.ci+');await wait(300);await settle();
 e.change(pop().querySelector('[data-lst-vinc-item="p-kit"]'),true);
 assert.equal(pop(),null,'marcar fecha o menu');
 await settle(10);
 const post=e.posts('/api/vinculos/manual');
 assert.equal(post.length,1);
 assert.deepEqual(post[0].body,{integration_id:'i-mg-vr',external_id:'dg088-ci-a001-ci',variation_id:null,product_id:'p-kit'});
 assert.equal(post[0].credentials,'same-origin');
 assert.equal(e.text('dg088-ci-a001-ci','Situação'),'Vinculado');
 assert.equal(e.text('dg088-ci-a001-ci','SKU do produto'),'dg088.ci+a001.ci · manual');
 assert.equal(e.text('dg088-ci-a001-ci','Estoque anúncio'),'512');
 assert.equal(e.text('dg088-ci-a001-ci','Estoque produto'),'512','o número da lista de Produtos');
 assert.match(e.notice(),/^Vinculado a dg088\.ci\+a001\.ci \(manual\)\. A Magalu ainda não publicou/);
 assert.equal(d.activeElement,e.cell('dg088-ci-a001-ci','SKU do produto').querySelector('[data-lst-vincular]'),'o foco volta à célula');
 // A mesma cópia relida: a linha continua como a rota respondeu.
 e.w.__anuTeste.reler();await settle();
 assert.equal(e.text('dg088-ci-a001-ci','SKU do produto'),'dg088.ci+a001.ci · manual');
 // Cópia mais nova que a gravação: vale a cópia (aqui o dublê ainda diz "Sem vínculo").
 e.f.captured='2099-01-01T00:00:00Z';e.w.__anuTeste.reler();await settle();
 assert.equal(e.text('dg088-ci-a001-ci','Situação'),'Sem vínculo');
 // "Antes: <SKU> (produto excluído)." e a busca pelo SKU do anúncio até o primeiro ponto.
 e.cell('MLB777','SKU do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 assert.match(pop().textContent,/Antes: old\.sku \(produto excluído\)\./);
 assert.equal(pop().querySelector('[data-lst-vinc-sugestao]'),null);
 assert.equal(pop().querySelector('[data-lst-vinc-q]').value,'old');
 // Recusa da rota: o motivo aparece e a linha não muda.
 e.f.vincularResp=[409,{detail:{code:'produto_nao_ativo',message:'dg088 está inativo (I): só produto ativo pode ser vinculado.'}}];
 e.type(pop().querySelector('[data-lst-vinc-q]'),'dg088.ci');await wait(300);await settle();
 e.change(pop().querySelector('[data-lst-vinc-item="p-dg088"]'),true);await settle(10);
 assert.match(e.notice(),/só produto ativo pode ser vinculado/);assert.ok(d.getElementById('notice').classList.contains('error'));
 assert.equal(e.text('MLB777','Situação'),'Sem vínculo');
});

test('M-163: unchecking the product undoes the link and warns "Para voltar, marque o produto de novo."',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 const button=e.cell('22499563693','SKU do produto').querySelector('[data-lst-vincular]');
 assert.equal(button.textContent,'dg088.ci');
 button.click();await settle(10);
 const pop=()=>d.querySelector('[data-lst-pop=vincular]');
 assert.equal(pop().querySelector('[data-lst-vinc-anuncio]').textContent,'Anúncio 22499563693 · variação 219623382064 · SKU no anúncio: dg088.ci');
 assert.equal(pop().querySelector('[data-lst-vinc-q]').value,'dg088.ci','no Vinculado, a busca no SKU atual');
 const current=pop().querySelector('[data-lst-vinc-item="p-dg088"]');assert.ok(current.checked);
 // Fora da busca, o produto do vínculo continua no alto, marcado.
 e.type(pop().querySelector('[data-lst-vinc-q]'),'dg201');await wait(300);await settle();
 assert.deepEqual([...pop().querySelectorAll('[data-lst-vinc-item]')].map(i=>[i.dataset.lstVincItem,i.checked]),[['p-dg088',true],['p-1',false]]);
 e.change(pop().querySelector('[data-lst-vinc-item="p-dg088"]'),false);
 assert.equal(pop(),null,'desmarcar fecha o menu');
 await settle(10);
 const post=e.posts('/api/vinculos/manual/desfazer');
 assert.equal(post.length,1);
 assert.deepEqual(post[0].body,{integration_id:'i-sh-barbosa',external_id:'22499563693',variation_id:'219623382064'});
 assert.equal(e.notice(),'Vínculo desfeito. Para voltar, marque o produto de novo. O Flex para de mandar esta variação.');
 assert.equal(e.text('22499563693','Situação'),'Sem vínculo');
 assert.equal(e.text('22499563693','SKU do produto'),'Vincular');
 assert.equal(e.text('22499563693','Estoque anúncio'),'1.222','o anúncio fica com o último número enviado');
 assert.equal(d.activeElement,e.cell('22499563693','SKU do produto').querySelector('[data-lst-vincular]'));
 e.cell('22499563693','SKU do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 assert.match(pop().textContent,/Para voltar, marque o produto de novo\./);
});

test('M-163: estoque virtual — "1.000" goes as 1000, saved on Enter or when the menu closes, never on each key',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 const pop=()=>d.querySelector('[data-lst-pop=virtual]'),posts=()=>e.posts('/api/product-links/L2/estoque-virtual');
 const open=async()=>{e.cell('22499563693','Estoque anúncio').querySelector('[data-lst-virtual]').click();await settle(10);};
 await open();
 assert.equal(pop().getAttribute('role'),'dialog');
 const read=e.f.calls.filter(c=>c.path==='/api/product-links/L2/estoque-virtual'&&c.method==='GET');
 assert.equal(read.length,1);assert.equal(read[0].credentials,'same-origin');
 const on=()=>pop().querySelector('[data-lst-virtual-on]'),number=()=>pop().querySelector('[data-lst-virtual-n]'),notes=()=>[...pop().querySelectorAll('.lst-pop-note')].map(p=>p.textContent);
 assert.equal(on().parentElement.textContent,'Estoque virtual');assert.equal(number().parentElement.querySelector('span').textContent,'Número');
 assert.ok(number().disabled,'travado até marcar a caixinha');
 assert.deepEqual(notes(),['O anúncio recebe o menor entre o que receberia e este número.','Hoje o anúncio recebe 1.222.','O número sem o virtual foi lido agora no DaVinci.']);
 e.change(on(),true);
 assert.equal(number().disabled,false);assert.equal(d.activeElement,number());
 for(const typed of ['1','1.','1.0','1.00','1.000'])e.type(number(),typed);
 await settle();
 assert.equal(posts().length,0,'nada é gravado enquanto digita');
 assert.equal(notes()[1],'Sem o virtual o anúncio recebe 1.222; com ele, recebe 1.000.');
 e.key(number(),'Enter');await settle(10);
 assert.equal(posts().length,1);assert.deepEqual(posts()[0].body,{ligado:true,numero:1000});
 assert.equal(pop(),null);
 assert.equal(e.text('22499563693','Estoque anúncio'),'1.000 · virtual');
 assert.equal(e.notice(),'Estoque virtual ligado em 1.000: sem o virtual o anúncio recebe 1.222; com ele, recebe 1.000.');
 assert.equal(d.activeElement,e.cell('22499563693','Estoque anúncio').querySelector('[data-lst-virtual]'),'o foco volta à célula');
 // Reaberto: o que está gravado; "1,5" não vale (e não é enviado).
 await open();
 assert.ok(on().checked);assert.equal(number().value,'1000');
 assert.equal(notes()[1],'Sem o virtual o anúncio recebe 1.222; com ele, recebe 1.000.');
 e.type(number(),'1,5');e.key(number(),'Enter');await settle();
 assert.equal(posts().length,1);assert.ok(pop(),'continua aberto');
 assert.equal(pop().querySelector('[data-lst-virtual-erro]').textContent,'O número é inteiro, de peças: 1,5 não vale.');
 // Fechar clicando fora grava.
 e.type(number(),'7');d.body.click();await settle(10);
 assert.equal(posts().length,2);assert.deepEqual(posts()[1].body,{ligado:true,numero:7});
 assert.equal(e.text('22499563693','Estoque anúncio'),'7 · virtual');
 // Sem mudança, Esc fecha sem gravar e o foco volta à célula.
 await open();e.key(number(),'Escape');await settle();
 assert.equal(pop(),null);assert.equal(posts().length,2);
 assert.equal(d.activeElement,e.cell('22499563693','Estoque anúncio').querySelector('[data-lst-virtual]'));
 // Desmarcar e fechar com Esc: desliga (o último número fica guardado no DaVinci).
 await open();e.change(on(),false);assert.ok(number().disabled);assert.equal(notes()[1],'Hoje o anúncio recebe 1.222.');
 e.key(on(),'Escape');await settle(10);
 assert.deepEqual(posts()[2].body,{ligado:false,numero:null});
 assert.equal(e.text('22499563693','Estoque anúncio'),'1.222');
 // Rolar a lista fecha o menu.
 await open();await wait(170);
 d.querySelector('[data-lst-frame]').dispatchEvent(new e.w.Event('scroll'));
 assert.equal(pop(),null);assert.equal(posts().length,3);
});

test('M-163: row menus close on an outside click, with Esc (focus back to the cell) and when the list scrolls',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 const open=async()=>{e.cell('dg088-ci-a001-ci','SKU do produto').querySelector('[data-lst-vincular]').click();await settle(10);},pop=()=>d.querySelector('[data-lst-pop]');
 await open();assert.ok(pop());
 d.querySelector('.lst-pager').click();assert.equal(pop(),null,'clique fora');
 await open();e.key(pop().querySelector('[data-lst-vinc-q]'),'Escape');
 assert.equal(pop(),null);assert.equal(d.activeElement,e.cell('dg088-ci-a001-ci','SKU do produto').querySelector('[data-lst-vincular]'),'Esc: o foco volta à célula');
 await open();await wait(170);
 pop().querySelector('.lst-pop-list').dispatchEvent(new e.w.Event('scroll'));assert.ok(pop(),'rolar dentro do menu não fecha');
 d.dispatchEvent(new e.w.Event('scroll'));assert.equal(pop(),null,'rolar a página fecha');
 // O mesmo botão abre e fecha; abrir outro fecha o anterior.
 await open();e.cell('dg088-ci-a001-ci','SKU do produto').querySelector('[data-lst-vincular]').click();assert.equal(pop(),null);
 await open();e.cell('MLB777','SKU do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 assert.equal(d.querySelectorAll('[data-lst-pop]').length,1);assert.match(pop().textContent,/Anúncio MLB777/);
 assert.equal(e.posts('/api/vinculos/manual').length+e.posts('/api/vinculos/manual/desfazer').length,0,'abrir e fechar não grava');
});

// Revisão da leva (29/11): o nome do anúncio inteiro, colado da coluna, na busca da barra e do menu
// Vincular (o maior do DaVinci tem 189 letras). As duas caixas vão até 300, o mesmo que o ERP aceita.
test('M-162/M-163: the search takes a whole listing name (up to 300 letters, as the ERP) in the bar and in the Vincular menu',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 const name=('Kit 3 Malas De Viagem Bordo P M G Rígida Polipropileno Com Rodinhas 360 Cadeado '.repeat(3)).slice(0,189).trim();
 const bar=()=>d.querySelector('#anuncios-bar [name=query]');
 assert.equal(bar().getAttribute('maxlength'),'300');
 e.type(bar(),name);await wait(300);await settle();
 assert.equal(e.last().q,name,'o nome inteiro vai ao ERP');
 assert.equal(d.querySelector('.lst-erro'),null);
 e.type(bar(),'x'.repeat(400));await wait(300);await settle();
 assert.equal(e.last().q.length,300,'nunca mais do que o ERP aceita');
 e.type(bar(),'');await wait(300);await settle();
 e.cell('dg088-ci-a001-ci','SKU do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 const search=d.querySelector('[data-lst-pop=vincular] [data-lst-vinc-q]');
 assert.equal(search.getAttribute('maxlength'),'300');
 e.type(search,'y'.repeat(400));await wait(300);await settle();
 assert.equal(e.f.calls.filter(c=>c.path==='/api/erp-local/anuncios/produtos').at(-1).params.q.length,300);
});

// Revisão da leva (29/11): a resposta da lista chega enquanto a pessoa ainda digita (a espera de 250 ms
// da busca) e redesenha a aba: a caixa fica com o que foi digitado, não com a busca já enviada.
test('M-162: typing in the bar search never loses letters when the list answer redraws the tab',async()=>{
 const e=await setup(),d=e.d,w=e.w;await e.listings();
 const handle=e.f.handle;let hold=false,release=null;
 w.fetch=async(url,o)=>{const r=await handle(url,o);if(hold&&String(url).startsWith('/api/erp-local/anuncios?'))await new Promise(res=>{release=res;});return r;};
 const box=()=>d.querySelector('#anuncios-bar [name=query]');
 const type=v=>{const b=box();b.focus();b.value=v;b.setSelectionRange(v.length,v.length);b.dispatchEvent(new w.Event('input',{bubbles:true}));};
 hold=true;type('dg08');await wait(300);await settle();
 assert.equal(e.last().q,'dg08','a busca "dg08" saiu; a resposta ainda não chegou');
 type('dg088');hold=false;release();await settle();
 assert.equal(box().value,'dg088','a caixa continua com o que foi digitado');
 assert.equal(d.activeElement,box());assert.equal(box().selectionStart,5,'o cursor no fim');
 type('dg088x');await wait(300);await settle();
 assert.deepEqual(e.lists().map(c=>c.params.q).filter(Boolean),['dg08','dg088x']);
 assert.equal(box().value,'dg088x');
});

// Revisão da leva (29/11): as larguras do pedido (M-162 item 5) valem em qualquer tela. A tabela tem a
// largura exata das colunas à vista; sem isso o width:100% do .p2-grid espalhava a sobra por elas.
test('M-162: the table is exactly as wide as the visible columns, so the px of the request hold on a wide screen',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 const table=()=>d.querySelector('table.lst-grid');
 assert.equal(table().style.width,'1220px','as 9 que abrem: 110+110+140+140+200+200+110+110+100');
 assert.equal(table().style.minWidth,'1220px');
 d.querySelector('[data-lst-menu=layout]').click();
 e.change(d.querySelector('[data-lst-column=equipe]'),true);
 assert.equal(table().style.width,'1292px','mais a Equipe (72)');
 e.change(d.querySelector('[data-lst-column=nome_anuncio]'),true);e.change(d.querySelector('[data-lst-column=nome_produto]'),true);
 assert.equal(table().style.width,'1772px','as 12 colunas');
 // Nenhuma coluna: a tabela da frase "Marque ao menos uma coluna no Layout." ocupa a moldura.
 d.querySelector('[data-lst-layout-none]').click();await settle();
 assert.equal(table().style.width,'');
 assert.match(table().textContent,/Marque ao menos uma coluna no Layout\./);
});

// Revisão da leva (29/11): cada gravação envia o estoque na hora; quando o envio não sai (EnvioOut com
// status que não é "ok"), a mensagem diz isso, com o detalhe do DaVinci, e não só "Vinculado a …".
test('M-163: Vincular and Desfazer say when the stock was not sent to the store (the envio of the route)',async()=>{
 const e=await setup(),d=e.d,w=e.w;await e.listings();
 const notice=d.getElementById('notice'),pop=()=>d.querySelector('[data-lst-pop=vincular]');
 const vinculo={id:'L9',product_id:'p-kit',integration_id:'i-mg-vr',external_id:'dg088-ci-a001-ci',variation_id:null,stock:0,last_sync_status:'fatal',last_sync_at:'2026-11-29T13:00:00Z',origem:'manual',produto_sku:'dg088.ci+a001.ci',produto_nome:'Kit DG088 + A001',produto_situacao:'A',situacao:'Vinculado',external_sku:'dg088.ci+a001.ci',updated_at:'2026-11-29T13:00:00Z'};
 const vincular=async envio=>{
  e.f.vincularResp=[200,{acao:'criado',vinculo,envio,aviso:null,avisos:[]}];
  e.cell('dg088-ci-a001-ci','SKU do produto').querySelector('[data-lst-vincular]').click();await settle(10);
  const item=pop().querySelector('[data-lst-vinc-item="p-kit"]');
  e.change(item,!item.checked);await settle(10);
 };
 // "falhou": o vínculo ficou gravado, o envio deu exceção → erro, com o detalhe.
 await vincular({job_id:'J9',status:'falhou',error_code:'envio_falhou',detalhe:'O vínculo foi gravado, mas o envio do estoque falhou: timeout',enviado:null});
 assert.equal(e.posts('/api/vinculos/manual').length,1);
 assert.equal(e.notice(),'Vinculado a dg088.ci+a001.ci (manual). O vínculo foi gravado, mas o envio do estoque falhou: timeout.');
 assert.ok(notice.classList.contains('error'));
 assert.equal(e.text('dg088-ci-a001-ci','Situação'),'Vinculado','a linha muda: o vínculo está gravado');
 // Pulado: aviso comum, com o motivo do DaVinci (a cópia nova traz a linha de volta a "Sem vínculo").
 e.f.captured='2099-01-01T00:00:00Z';e.w.__anuTeste.reler();await settle();
 assert.equal(e.text('dg088-ci-a001-ci','SKU do produto'),'Vincular');
 await vincular({job_id:'J10',status:'skipped',error_code:'vacation_mode',detalhe:'modo férias ativo — push de estoque pausado',enviado:null});
 assert.equal(e.notice(),'Vinculado a dg088.ci+a001.ci (manual). O estoque não foi enviado à conta agora: o envio foi pulado (modo férias ativo — push de estoque pausado).');
 assert.ok(!notice.classList.contains('error'));
 // Enviado: a mensagem de sempre.
 e.f.captured='2099-01-02T00:00:00Z';e.w.__anuTeste.reler();await settle();
 await vincular({job_id:'J11',status:'ok',enviado:512});
 assert.equal(e.notice(),'Vinculado a dg088.ci+a001.ci (manual).');assert.ok(!notice.classList.contains('error'));
 // Desfazer que volta ao produto excluído envia 0: o envio com erro aparece como erro.
 const handle=e.f.handle;
 w.fetch=async(url,o)=>String(url)==='/api/vinculos/manual/desfazer'
  ?{ok:true,status:200,json:async()=>({acao:'voltou_ao_excluido',vinculo:{...vinculo,id:'L2',product_id:'p-old',produto_sku:'old.sku',produto_nome:'Velho',produto_situacao:'E',situacao:'Sem vínculo',origem:'automatico',stock:1222,last_sync_status:'retryable'},situacao:'Sem vínculo',desfeito_a_mao:false,envio:{job_id:'J12',status:'retryable',error_code:'timeout',detalhe:'A Shopee não respondeu.',enviado:0},estoque_no_anuncio:1222,aviso:null,avisos:[]})}
  :handle(url,o);
 e.cell('22499563693','SKU do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 e.change(pop().querySelector('[data-lst-vinc-item="p-dg088"]'),false);await settle(10);
 assert.equal(e.notice(),'Vínculo desfeito: o anúncio voltou a old.sku (produto excluído) e recebe 0. O estoque não foi enviado à conta agora: o envio deu erro e vai ser tentado de novo (A Shopee não respondeu).');
 assert.ok(notice.classList.contains('error'));
 assert.equal(e.text('22499563693','Situação'),'Sem vínculo');
});
