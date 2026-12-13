// M-164 (Produtos 2, 29/11/2026): a aba "Produto x Anúncio", com as telas de verdade do ERP (os
// arquivos na ordem do index.html) num navegador de mentira (jsdom). Nada sai daqui: o fetch dublê
// responde no formato do contrato da leva (relatorios/mudancas_29nov/contrato_M161_M164.md §4 e §5 e o
// listings.produto_anuncio do ERP) e guarda o que a tela pediu.
//   node erp_local_tests/produto_anuncio.cjs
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
const settle=async(n=8)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const wait=ms=>new Promise(r=>setTimeout(r,ms));
async function until(cond,what,ms=3000){const t=Date.now();while(!cond()){if(Date.now()-t>ms)throw new Error('esperou demais: '+what);await wait(5);}}
const plain=v=>JSON.parse(JSON.stringify(v));

// As 10 plataformas (A–Z) e as contas não arquivadas (contas, no formato do ERP). Sem conta: AliExpress,
// Carrefour, Netshoes, Shein e Temu. A mega não tem equipe. "atlas" (ML) e "Atlas" (Shopee) são um nome só.
// M-774/M-775 (Prévia 144): o cadastro Plataforma (M-756) como o ERP o entrega (state.plataformas_cadastro, na ordem
// do cadastro) e as 11 plataformas A–Z pelo Nome (as colunas da Produto x Anúncio e o filtro da Anúncios): ML, não
// "ML"; a Site entra.
const CADASTRO=[['ml','ML'],['shopee','Shopee'],['amazon','Amazon'],['aliexpress','AliExpress'],['temu','Temu'],['tiktok','TikTok'],['shein','Shein'],['magalu','Magalu'],['carrefour','Carrefour'],['netshoes','Netshoes'],['site','Site']].map(([codigo,nome],i)=>({codigo,nome,ordem:i+1,simbolo:''}));
const PLATS=CADASTRO.map(p=>[p.codigo,p.nome]).sort((a,b)=>a[1].localeCompare(b[1],'pt-BR'));
const CONTAS=[
 {integration_id:'am-kia',conta:'kia',plataforma:'amazon',equipe:'1'},
 {integration_id:'am-nexus',conta:'nexus',plataforma:'amazon',equipe:'1'},
 {integration_id:'am-vr',conta:'VR',plataforma:'amazon',equipe:'3'},
 {integration_id:'mg-vr',conta:'VR',plataforma:'magalu',equipe:'3'},
 {integration_id:'ml-atlas',conta:'atlas',plataforma:'ml',equipe:'1'},
 {integration_id:'ml-fiore',conta:'fiore',plataforma:'ml',equipe:'2'},
 {integration_id:'sh-atlas',conta:'Atlas',plataforma:'shopee',equipe:'1'},
 {integration_id:'sh-atv',conta:'ATV',plataforma:'shopee',equipe:'2'},
 {integration_id:'sh-barbosa',conta:'barbosa',plataforma:'shopee',equipe:'2'},
 {integration_id:'sh-mega',conta:'mega',plataforma:'shopee',equipe:null},
 {integration_id:'sh-vortan',conta:'vortan',plataforma:'shopee',equipe:'3'},
 {integration_id:'tt-mini',conta:'Mini',plataforma:'tiktok',equipe:'2'},
];
const conta=(numero,anuncios=1,todos_virtual=false)=>({numero,anuncios,todos_virtual});
// Os exemplos do pedido: dg088+a001 com 512 nas contas Amazon kia/nexus/VR, ML atlas/fiore e Shopee
// ATV/mega/vortan; dg088 com a TikTok Mini limitada pelo virtual (1); um produto sem conta, com
// estoque negativo; um sem categoria, com estoque desconhecido ("—") e a Magalu sem número.
function baseRows(filler=0){
 const rows=[
  {base:'dg088',nome:'Celular DG088',lotes:['dg088.ci','dg088.sp'],categoria:'Celular',estoque:1221,contas:{'sh-barbosa':conta(1221),'tt-mini':conta(1,1,true)}},
  {base:'dg088+a001',nome:'Celular DG088 + Fone A001',lotes:['dg088.ci+a001.ci','dg088.sp+a001.sp'],categoria:'Celular Kit',estoque:512,
   contas:{'am-kia':conta(512),'am-nexus':conta(512),'am-vr':conta(512),'ml-atlas':conta(512,2),'ml-fiore':conta(512),'sh-atv':conta(512),'sh-mega':conta(512),'sh-vortan':conta(512)}},
  {base:'a015',nome:'Fone A015',lotes:['a015'],categoria:'Acessórios',estoque:-3,contas:{}},
  {base:'x1',nome:'Película X1',lotes:['x1.ci'],categoria:'',estoque:null,contas:{'mg-vr':conta(null)}},
 ];
 for(let i=0;i<filler;i++)rows.push({base:`z${String(i).padStart(3,'0')}`,nome:`Z produto ${String(i).padStart(3,'0')}`,lotes:[`z${String(i).padStart(3,'0')}.ci`],categoria:'Insumos',estoque:0,contas:{}});
 return rows;
}
// O catálogo do ERP (state): o membro do nome é o ATIVO de menor SKU — no dg088 o dg088.ci está
// inativo, então Cor, Categoria de venda e Condição vêm do dg088.sp.
function stateProducts(filler=0){
 const p=(sku,status='active')=>({sku,name:sku,kind:'simple',components:[],details:{status},balances:[{depot:'geral',physical:'1',reserved:'0',available:'1'}]});
 return [p('dg088.ci','inactive'),p('dg088.sp'),p('dg088.ci+a001.ci'),p('dg088.sp+a001.sp'),p('a015'),p('x1.ci'),...Array.from({length:filler},(_,i)=>p(`z${String(i).padStart(3,'0')}.ci`))];
}
// POST /api/produto-regras/lista (o DaVinci): a mesma resposta que a lista de Produtos lê.
const REGRAS={
 'dg088.ci':{cor:'Vermelho',categoria_venda:'Não usar',condicao_nomes:['Não usar']},
 'dg088.sp':{cor:'Azul',categoria_venda:'Celular',condicao_nomes:['Salvado','Avulso']},
 'dg088.ci+a001.ci':{cor:'Preto',categoria_venda:'Kit Celular',categoria_venda_ativa:false,condicao_nomes:[]},
 'a015':{cor:null,categoria_venda:null,condicao_nomes:['Avulso']},
};
function fake({filler=0,regrasDepois=false}={}){
 const f={calls:[],rows:baseRows(filler),captured:'2026-11-29T10:00:00Z',aviso:null,fail:0,jobs:[],refs:[],regras:REGRAS,regrasSolta:null,
  contasResp:{contas:CONTAS.map(c=>({...c,plataforma_nome:Object.fromEntries(PLATS)[c.plataforma],rotulo:`${c.conta} · ${Object.fromEntries(PLATS)[c.plataforma]}`,leitor:'vincular',tem_leitor:true})),total:CONTAS.length,com_leitor:CONTAS.length,pode_atualizar:true,em_andamento:null}};
 f.state={products:stateProducts(filler),deposits:[{id:'geral',name:'Geral'}],orders:[],purchases:[],movements:[],events:[],accounts:[],plataformas_cadastro:CADASTRO};
 const regrasPronto=regrasDepois?new Promise(r=>{f.regrasSolta=r;}):Promise.resolve();
 f.pxa=()=>plain({plataformas:PLATS.map(([id,nome])=>({id,nome})),contas:CONTAS,rows:f.rows,
  copia:{captured_at:f.captured,links_total:9,links_copiados:9,variacoes_total:0,variacoes_copiadas:0,aviso:f.aviso}});
 f.handle=async(url,options={})=>{
  const u=new URL(url,'http://127.0.0.1:8765'),method=String(options.method||'GET').toUpperCase(),body=options.body?JSON.parse(options.body):null;
  f.calls.push({path:u.pathname,params:Object.fromEntries(u.searchParams),method,body,headers:options.headers||{},credentials:options.credentials});
  const reply=(status,data)=>({ok:status<400,status,json:async()=>plain(data)});
  if(u.pathname==='/api/erp-local/state')return reply(200,f.state);
  if(u.pathname==='/api/produto-regras/lista'&&method==='POST'){
   await regrasPronto;
   return reply(200,{produtos:Object.fromEntries(body.produtos.filter(p=>f.regras[p.sku]).map(p=>[p.sku,f.regras[p.sku]]))});
  }
  if(/^\/api\/(produto-cadastros|produto-midias)\//.test(u.pathname))return reply(503,{});
  if(u.pathname==='/api/erp-local/produto-anuncio'){if(f.fail>0){f.fail--;return reply(500,{message:'O ERP não respondeu.'});}return reply(200,f.pxa());}
  if(u.pathname==='/api/erp-local/anuncios')return reply(200,{rows:[],total:0,offset:0,limit:100,plataformas:PLATS.map(([id,nome])=>({id,nome,contas:CONTAS.filter(c=>c.plataforma===id).length})),contas:[],equipes:['1','2','3'],contas_visiveis:[],copia:{captured_at:f.captured,aviso:null}});
  if(u.pathname==='/api/erp-local/anuncios/releitura'&&method==='POST')return reply(202,{pedido_id:1,pedido_em:'2026-11-29T13:00:30Z',captured_at:f.captured});
  if(u.pathname==='/api/erp-local/reference')return reply(200,{configured:true,snapshot:{captured_at:f.refs.length>1?f.refs.shift():f.refs[0]||f.captured}});
  if(u.pathname==='/api/anuncios/atualizar-contas/contas')return reply(200,f.contasResp);
  if(u.pathname==='/api/anuncios/atualizar-contas'&&method==='POST')return reply(201,{job_id:'J1',contas:body.integration_ids.length,com_leitor:body.integration_ids.length,ignoradas:0});
  if(u.pathname==='/api/jobs/J1')return reply(200,f.jobs.length>1?f.jobs.shift():f.jobs[0]);
  return reply(404,{});
 };
 return f;
}
async function setup(opts={}){
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake(opts);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 // `prepara`: o dublê antes de a tela abrir; `guardado`: o que o navegador da pessoa já tinha.
 opts.prepara?.(f);opts.janela?.(w);for(const [k,v] of Object.entries(opts.guardado||{}))w.localStorage.setItem(k,v);
 // Um eval só (o const/let do alto dos arquivos não é visto de um segundo eval). A ponte (só do teste)
 // encurta os prazos do Atualizar.
 w.eval(code+'\n;window.__pxaTeste={tempos:atualizarTempos};');
 await settle();
 d.querySelector('nav [data-page=products]').click();
 const e={dom,w,d,f};
 e.open=async()=>{d.querySelector('[data-products-view=product_ads]').click();await settle();};
 e.bar=()=>d.getElementById('produto-anuncio-bar');
 // M-810: o cabeçalho tem duas linhas. headers() = os títulos da 1ª (Descrição, as colunas fixas e as plataformas);
 // contas(plataforma) = os nomes da 2ª linha embaixo dela; cell/text acham a coluna do corpo somando os colspan.
 const top=()=>[...d.querySelectorAll('table.pxa-grid thead tr:first-child th')],span=th=>Number(th.getAttribute('colspan'))||1;
 e.headers=()=>top().map(th=>th.textContent);
 e.row=base=>d.querySelector(`table.pxa-grid tr[data-pxa-row="${base}"]`);
 e.bases=()=>[...d.querySelectorAll('table.pxa-grid tbody tr[data-pxa-row]')].map(tr=>tr.dataset.pxaRow);
 e.place=label=>{const ths=top(),i=ths.findIndex(th=>th.textContent===label);assert.ok(i>=0,'coluna à vista: '+label);return [ths.slice(0,i).reduce((n,th)=>n+span(th),0),span(ths[i])];};
 e.cell=(base,label)=>e.row(base).children[e.place(label)[0]];
 e.text=(base,label)=>e.cell(base,label).textContent;
 e.contas=label=>{
  const groups=top().filter(th=>th.classList.contains('pxa-grupo')),i=groups.findIndex(th=>th.textContent===label);assert.ok(i>=0,'plataforma à vista: '+label);
  const from=groups.slice(0,i).reduce((n,th)=>n+span(th),0);
  return [...d.querySelectorAll('table.pxa-grid thead tr.pxa-contas th')].slice(from,from+span(groups[i])).map(th=>th.textContent);
 };
 // Cada conta à vista de uma plataforma (a ordem da 2ª linha) e o que a linha mostra embaixo dela: [conta, número].
 e.lines=(base,label)=>{const [from]=e.place(label);return e.contas(label).map((nome,k)=>[nome,e.row(base).children[from+k].textContent]);};
 e.count=()=>e.bar().querySelector('[data-lst-count]').textContent;
 e.reads=()=>e.f.calls.filter(c=>c.path==='/api/erp-local/produto-anuncio');
 e.change=(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
 e.type=(el,value)=>{el.focus();el.value=value;el.dispatchEvent(new w.Event('input',{bubbles:true}));};
 e.option=(key,value)=>d.querySelector(`[data-lst-option="${key}"][value="${value}"]`);
 e.menu=key=>{d.querySelector(`[data-lst-menu="${key}"]`).click();};
 e.menuLabels=()=>[...d.querySelectorAll('[data-lst-menu-box] .catalog-bar-options label')].map(l=>l.textContent);
 e.notice=()=>d.getElementById('notice').textContent;
 // Só um filtro marcado: "Limpar" e marcar as opções dadas.
 e.only=async(key,values,{scope='bar'}={})=>{
  d.querySelector(`[data-lst-none="${key}"]${scope==='bar'?'[data-lst-scope=bar]':':not([data-lst-scope])'}`).click();
  for(const v of values)e.change(e.option(key,v),true);
  await settle();
 };
 e.layoutFilter=col=>{d.querySelector(`[data-lst-layout-filter="${col}"]`).click();};
 return e;
}
const PLAT_NAMES=PLATS.map(([,nome])=>nome);

test('M-164: the tab sits between Anúncios and Produtos, reads every row once and has the Anúncios bar',async()=>{
 const e=await setup(),d=e.d;
 assert.deepEqual([...d.querySelectorAll('#products-view-tabs [data-products-view]')].map(t=>t.textContent),['Anúncios','Conferência','Movimentação','Produto x Anúncio','Produtos']);
 assert.equal(e.reads().length,0,'a aba Produtos não pede o Produto x Anúncio');
 await e.open();
 assert.equal(d.querySelector('#products-view-tabs .active').dataset.productsView,'product_ads');
 assert.equal(d.body.dataset.productsTab,'product_ads');
 assert.equal(e.reads().length,1);assert.deepEqual(e.reads()[0].params,{},'todas as linhas de uma vez: a tela filtra e pagina');
 const bar=e.bar();
 assert.ok(bar.classList.contains('catalog-bar'));
 assert.equal(bar.querySelector('[name=query]').getAttribute('placeholder'),'Buscar por SKU ou descrição...');
 assert.deepEqual([...bar.querySelectorAll(':scope > .catalog-bar-filter > button, :scope > button')].map(b=>b.textContent.trim()),['Plataforma','Contas','Layout','Excel','Atualizar'],'M-810: sem o Equipes');
 assert.equal(bar.querySelector('[data-lst-menu=equipe]'),null);
 assert.ok(bar.querySelector('[data-atualizar-menu="produto_anuncio"]').classList.contains('catalog-bar-primary'),'o mesmo Atualizar azul');
 assert.equal(bar.querySelectorAll('[data-atualizar-menu] svg').length,2,'Atualizar com a seta');
 assert.equal(e.count(),'4 produtos');
 assert.ok(d.querySelector('[data-atualizar-faixa="produto_anuncio"]').hidden,'a faixa do Atualizar existe e está escondida');
 // Cor, Categoria de venda e Condição: a mesma leitura da lista de Produtos, com o cookie da pessoa.
 const regras=e.f.calls.filter(c=>c.path==='/api/produto-regras/lista');
 assert.ok(regras.length>=1);assert.equal(regras[0].credentials,'same-origin');
 assert.ok(regras[0].body.produtos.some(p=>p.sku==='dg088.sp'));
 // A aba só lê: nenhum POST ao ERP; nada cita o Bling.
 assert.equal(e.f.calls.filter(c=>c.method==='POST'&&c.path.startsWith('/api/erp-local/')).length,0);
 const section=d.querySelector('.produto-anuncio-list');
 assert.doesNotMatch(section.textContent+[...section.querySelectorAll('[title]')].map(el=>el.title).join(' '),/bling/i);
});

// M-810: as contas à vista de cada plataforma (A–Z, como o pxaByPlatform) e as larguras da tela: Descrição 260 (o
// mínimo), as fixas, Estoque 80, cada conta 72 e 16px antes de cada plataforma (a do "—" também).
const CONTAS_DE={amazon:['kia','nexus','VR'],magalu:['VR'],ml:['atlas','fiore'],shopee:['Atlas','ATV','barbosa','mega','vortan'],tiktok:['Mini']};
const SPANS=PLATS.map(([id])=>Math.max(1,(CONTAS_DE[id]||[]).length));
const FIXAS_PX=100+160+140+140+100+80,PLATS_PX=SPANS.reduce((n,k)=>n+16+72*k,0);
test('M-810: columns and widths — Descrição fixed and outside the Layout, the platforms A–Z each over one column per account, Estoque 80, account 72, 16px before each platform',async()=>{
 const e=await setup(),d=e.d;await e.open();
 assert.deepEqual(e.headers(),['Descrição','Cor','Código do anúncio','Categoria','Categoria de venda','Condição','Estoque',...PLAT_NAMES]);
 // 1ª linha: a Descrição e as fixas ocupam as duas linhas; cada plataforma cobre as contas dela.
 const ths=[...d.querySelectorAll('table.pxa-grid thead tr:first-child th')];
 assert.deepEqual(ths.slice(0,7).map(th=>th.getAttribute('rowspan')),Array(7).fill('2'));
 assert.deepEqual(ths.slice(7).map(th=>[th.textContent,Number(th.getAttribute('colspan')),th.getAttribute('rowspan')]),PLAT_NAMES.map((n,i)=>[n,SPANS[i],null]));
 // 2ª linha: o nome de cada conta (A–Z sem diferenciar maiúscula); plataforma sem conta, "—".
 assert.deepEqual(e.contas('Amazon'),['kia','nexus','VR']);
 assert.deepEqual(e.contas('Shopee'),['Atlas','ATV','barbosa','mega','vortan']);
 assert.deepEqual(e.contas('ML'),['atlas','fiore']);
 for(const p of ['AliExpress','Carrefour','Netshoes','Shein','Site','Temu'])assert.deepEqual(e.contas(p),['—'],p);
 assert.equal(d.querySelectorAll('table.pxa-grid thead tr').length,2);
 assert.equal(d.querySelectorAll('table.pxa-grid thead tr.pxa-contas th').length,SPANS.reduce((n,k)=>n+k,0));
 assert.equal(d.querySelector('table.pxa-grid thead tr.pxa-contas th[data-pxa-conta="am-kia"]').title,'kia · Amazon');
 const cols=[...d.querySelectorAll('table.pxa-grid colgroup col')].map(c=>c.className);
 assert.deepEqual(cols,['pxa-col-nome','pxa-col-cor','pxa-col-sku','pxa-col-categoria','pxa-col-categoria_venda','pxa-col-condicao','pxa-col-estoque',
  ...SPANS.flatMap(k=>['pxa-col-conta pxa-col-ini',...Array(k-1).fill('pxa-col-conta')])]);
 const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8');
 for(const rule of ['.pxa-grid .pxa-col-nome{width:260px}','.pxa-grid .pxa-col-cor,.pxa-grid .pxa-col-condicao{width:100px}','.pxa-grid .pxa-col-sku{width:160px}',
  '.pxa-grid .pxa-col-categoria,.pxa-grid .pxa-col-categoria_venda{width:140px}','.pxa-grid .pxa-col-estoque{width:80px}','.pxa-grid .pxa-col-conta{width:72px}','.pxa-grid .pxa-col-conta.pxa-col-ini{width:88px}',
  '.pxa-grid>thead>tr>th.pxa-nome,.pxa-grid>tbody>tr>td.pxa-nome{position:sticky;left:0;'])assert.ok(css.includes(rule),rule);
 assert.equal(css.includes('pxa-col-plat'),false,'a coluna de 140px por plataforma saiu');
 // A largura mínima da tabela = Descrição (260) + as fixas + 16 + 72 por conta em cada plataforma.
 assert.equal(d.querySelector('table.pxa-grid').style.minWidth,`${260+FIXAS_PX+PLATS_PX}px`);
 assert.ok(d.querySelector('table.pxa-grid').classList.contains('lst-grid'),'a grade da aba Anúncios (células 12px; o cabeçalho cinza-claro, e dentro do DaVinci na cor do tema: M-238)');
 const nome=e.cell('dg088','Descrição');
 assert.ok(nome.classList.contains('pxa-nome')&&nome.classList.contains('lst-name'));
 assert.equal(nome.textContent,'Celular DG088');assert.equal(nome.title,'Celular DG088');
 // A–Z pela Descrição (como o ERP manda).
 assert.deepEqual(e.bases(),['dg088','dg088+a001','a015','x1']);
 d.querySelector('[data-lst-menu=layout]').click();
 const layout=[...d.querySelectorAll('[data-lst-menu-box=layout] [data-lst-column]')];
 assert.deepEqual(layout.map(i=>i.parentElement.textContent),['Cor','Código do anúncio','Categoria','Categoria de venda','Condição','Estoque',...PLAT_NAMES],'a Descrição fica fora do Layout');
 assert.ok(layout.every(i=>i.checked),'todas marcadas');
});

test('M-164: cells — base SKU in mono with the lots tip, Cor/Categoria de venda/Condição from the active member, Estoque, "—" when empty',async()=>{
 const e=await setup(),d=e.d;await e.open();
 const sku=e.cell('dg088+a001','Código do anúncio');
 assert.equal(sku.textContent,'dg088+a001');assert.ok(sku.classList.contains('lst-code'));
 assert.equal(sku.title,'Lotes: dg088.ci+a001.ci, dg088.sp+a001.sp');
 // dg088.ci está inativo: vale o dg088.sp (o membro ativo de menor SKU, o do nome).
 assert.equal(e.text('dg088','Cor'),'Azul');
 assert.equal(e.text('dg088','Categoria de venda'),'Celular');
 assert.equal(e.text('dg088','Condição'),'Salvado, Avulso');
 assert.equal(e.text('dg088','Categoria'),'Celular');
 assert.equal(e.text('dg088','Estoque'),'1.221');
 assert.equal(e.text('dg088+a001','Categoria de venda'),'Kit Celular (inativa)','o mesmo texto da lista de Produtos');
 assert.equal(e.text('dg088+a001','Condição'),'—');
 // Sem cor nem categoria de venda no DaVinci; sem resposta (x1.ci); estoque negativo e desconhecido.
 assert.equal(e.text('a015','Cor'),'—');assert.equal(e.text('a015','Categoria de venda'),'—');assert.equal(e.text('a015','Estoque'),'-3');
 assert.equal(e.text('x1','Cor'),'—');assert.equal(e.text('x1','Categoria'),'—');assert.equal(e.text('x1','Estoque'),'—');
});

test('M-810: one row per product — under each account its number (never a sum; the virtual cap), "—" without a linked listing, the tip of today',async()=>{
 const e=await setup(),d=e.d;await e.open();
 assert.deepEqual(e.lines('dg088+a001','Amazon'),[['kia','512'],['nexus','512'],['VR','512']]);
 assert.deepEqual(e.lines('dg088+a001','ML'),[['atlas','512'],['fiore','512']],'2 anúncios na atlas: o Estoque da linha, não a soma');
 assert.deepEqual(e.lines('dg088+a001','Shopee'),[['Atlas','—'],['ATV','512'],['barbosa','—'],['mega','512'],['vortan','512']]);
 assert.deepEqual(e.lines('dg088+a001','TikTok'),[['Mini','—']]);
 for(const p of ['AliExpress','Carrefour','Netshoes','Shein','Site','Temu'])assert.equal(e.text('dg088+a001',p),'—',p);
 const [ml]=e.place('ML'),atlas=e.row('dg088+a001').children[ml];
 assert.equal(atlas.title,'atlas · ML: 2 anúncios vinculados.');
 assert.equal(atlas.dataset.pxaConta,'ml-atlas');assert.ok(atlas.classList.contains('pxa-n')&&atlas.classList.contains('pxa-ini'),'a 1ª conta da plataforma tem o recuo');
 assert.equal(e.row('dg088+a001').children[ml+1].classList.contains('pxa-ini'),false);
 // Todos os anúncios da conta com virtual: o número do ERP (o maior virtual, até o Estoque), com a dica.
 assert.deepEqual(e.lines('dg088','TikTok'),[['Mini','1']]);
 assert.equal(e.cell('dg088','TikTok').title,'Mini · TikTok: 1 anúncio vinculado; com estoque virtual (vale o número dele, até o Estoque).');
 assert.deepEqual(e.lines('dg088','Shopee'),[['Atlas','—'],['ATV','—'],['barbosa','1.221'],['mega','—'],['vortan','—']]);
 const [sh]=e.place('Shopee');
 assert.equal(e.row('dg088').children[sh].title,'','sem anúncio vinculado: "—" sem dica');
 // Estoque desconhecido: a conta com anúncio vinculado mostra "—", com a dica.
 assert.deepEqual(e.lines('x1','Magalu'),[['VR','—']]);assert.equal(e.cell('x1','Magalu').title,'VR · Magalu: 1 anúncio vinculado.');
 assert.ok([...e.row('a015').querySelectorAll('td.pxa-n')].every(td=>td.textContent==='—'&&!td.title));
 // Uma linha por produto: nada de bloco por conta dentro da célula; todas as linhas com as mesmas células.
 assert.equal(d.querySelectorAll('table.pxa-grid .pxa-conta,table.pxa-grid .pxa-plat').length,0);
 const cells=1+6+SPANS.reduce((n,k)=>n+k,0);
 assert.deepEqual(['dg088','dg088+a001','a015','x1'].map(b=>e.row(b).children.length),Array(4).fill(cells));
 const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8');
 assert.ok(css.includes('.p2-grid>tbody>tr{height:34px}'),'a altura padrão das tabelas');
 assert.ok(css.includes('.pxa-grid>tbody>tr>td.pxa-n{font-size:12px;font-variant-numeric:tabular-nums}'));
 assert.equal(css.includes('.pxa-conta{'),false,'o bloco por conta saiu');
});

test('M-164: Plataforma (the 10) hides the column and narrows rows and cells; only platforms without account just hide the column',async()=>{
 const e=await setup(),d=e.d;await e.open();
 e.menu('plataforma');
 assert.deepEqual(e.menuLabels(),PLAT_NAMES,'as 11 do cadastro, A–Z, mesmo sem conta');
 assert.deepEqual([...d.querySelectorAll('[data-lst-menu-box=plataforma] .catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 // Só plataformas sem conta: some a coluna, as linhas ficam (nenhuma conta saiu).
 for(const p of ['aliexpress','netshoes','shein'])e.change(e.option('plataforma',p),false);
 await settle();
 assert.equal(e.headers().includes('AliExpress'),false);assert.equal(e.headers().includes('Shein'),false);
 assert.equal(e.count(),'4 produtos');
 assert.equal(d.querySelector('[data-lst-menu=plataforma]').textContent.trim(),'Plataforma (8)');
 // Sem a Amazon: a coluna some e fica só quem tem anúncio vinculado nas contas que sobraram.
 e.change(e.option('plataforma','amazon'),false);await settle();
 assert.equal(e.headers().includes('Amazon'),false);
 assert.deepEqual(e.bases(),['dg088','dg088+a001','x1'],'a015 não tem anúncio vinculado');
 // Só a TikTok: só o dg088, e as outras colunas de plataforma saem.
 await e.only('plataforma',['tiktok']);
 assert.deepEqual(e.bases(),['dg088']);
 assert.deepEqual(e.headers().slice(7),['TikTok']);
 assert.equal(e.count(),'1 produto');
 // Nada marcado: nenhuma linha.
 d.querySelector('[data-lst-none=plataforma][data-lst-scope=bar]').click();await settle();
 assert.equal(e.count(),'0 produtos');
 assert.match(d.querySelector('table.pxa-grid tbody').textContent,/Nenhum produto nesta seleção\./);
 d.querySelector('[data-lst-all=plataforma][data-lst-scope=bar]').click();await settle();
 assert.equal(e.count(),'4 produtos');assert.equal(e.headers().length,18);
 assert.equal(e.reads().length,1,'os filtros não pedem de novo ao ERP');
});

test('M-164/M-810: Contas (one name, A–Z, with search) leaves only the columns of the marked accounts and "—" in the other platforms; no Equipes',async()=>{
 const e=await setup(),d=e.d;await e.open();
 e.menu('conta');
 assert.deepEqual(e.menuLabels(),['Atlas','ATV','barbosa','fiore','kia','mega','Mini','nexus','vortan','VR'],'um nome por conta (atlas do ML e Atlas da Shopee juntas)');
 e.type(d.querySelector('[data-lst-contas-q]'),'v');await settle();
 assert.deepEqual(e.menuLabels(),['ATV','vortan','VR']);
 assert.equal(d.activeElement,d.querySelector('[data-lst-contas-q]'),'o foco fica na busca do menu');
 e.type(d.querySelector('[data-lst-contas-q]'),'');await settle();
 await e.only('conta',['vortan','VR']);
 assert.deepEqual(e.bases(),['dg088+a001','x1']);
 assert.deepEqual(e.lines('dg088+a001','Shopee'),[['vortan','512']],'só a coluna das contas marcadas');
 assert.deepEqual(e.lines('dg088+a001','Amazon'),[['VR','512']]);
 assert.deepEqual(e.contas('ML'),['—']);assert.equal(e.text('dg088+a001','ML'),'—');
 assert.deepEqual(e.lines('x1','Magalu'),[['VR','—']]);
 assert.equal(d.querySelector('[data-lst-menu=conta]').textContent.trim(),'Contas (2)');
 // O teste do pedido (com a "kfa" de lá; aqui a Atlas, que está no ML e na Shopee): ficam só as colunas Atlas e
 // uma coluna "—" em cada uma das outras plataformas; cada produto numa linha só.
 await e.only('conta',['Atlas']);
 assert.deepEqual(e.bases(),['dg088+a001']);
 assert.deepEqual(e.lines('dg088+a001','ML'),[['atlas','512']]);
 assert.deepEqual(e.lines('dg088+a001','Shopee'),[['Atlas','—']]);
 for(const p of PLAT_NAMES.filter(n=>!['ML','Shopee'].includes(n)))assert.deepEqual(e.contas(p),['—'],p);
 assert.equal(d.querySelectorAll('table.pxa-grid thead tr.pxa-contas th').length,PLAT_NAMES.length);
 assert.equal(d.querySelector('table.pxa-grid').style.minWidth,`${260+FIXAS_PX+PLAT_NAMES.length*(16+72)}px`);
 d.querySelector('[data-lst-all=conta][data-lst-scope=bar]').click();await settle();
 // M-810: sem o filtro Equipes nesta aba (botão e menu); a conta sem equipe (mega) é uma conta como as outras.
 assert.equal(d.querySelector('[data-lst-menu=equipe]'),null);
 assert.deepEqual(e.contas('Shopee'),['Atlas','ATV','barbosa','mega','vortan']);
 assert.equal(e.count(),'4 produtos');
});

test('M-164: Layout — columns remembered in this browser, Filtrar on Cor, Categoria, Categoria de venda, Condição, Estoque and on platforms with account',async()=>{
 const e=await setup(),d=e.d,w=e.w;await e.open();
 d.querySelector('[data-lst-menu=layout]').click();
 const filtrar=[...d.querySelectorAll('[data-lst-menu-box=layout] [data-lst-layout-filter]')].map(b=>b.dataset.lstLayoutFilter);
 assert.deepEqual(filtrar,['cor','categoria','categoria_venda','condicao','estoque','plat_amazon','plat_magalu','plat_ml','plat_shopee','plat_tiktok'],'sem "Filtrar" em AliExpress, Carrefour, Netshoes, Shein e Temu');
 // Coluna desmarcada some e fica guardada; o Nome continua.
 e.change(d.querySelector('[data-lst-column=cor]'),false);await settle();
 assert.equal(e.headers().includes('Cor'),false);assert.equal(e.headers()[0],'Descrição');
 assert.equal(JSON.parse(w.localStorage.getItem('erp.produtos2.produto_anuncio.colunas')).cor,false);
 assert.equal(w.localStorage.getItem('erp.produtos2.anuncios.colunas'),null,'a escolha da aba Anúncios é outra');
 d.querySelector('[data-lst-layout-none]').click();await settle();
 assert.deepEqual(e.headers(),['Descrição']);
 assert.equal(d.querySelectorAll('table.pxa-grid thead tr').length,1,'sem plataforma à vista, o cabeçalho tem uma linha só');
 assert.equal(d.querySelector('table.pxa-grid thead th').getAttribute('rowspan'),null);
 assert.equal(d.querySelector('table.pxa-grid').style.minWidth,'260px');
 d.querySelector('[data-lst-layout-all]').click();await settle();
 assert.equal(e.headers().length,18);
 // Cor: os textos da lista inteira, A–Z, e "(em branco)".
 e.layoutFilter('cor');
 const values=key=>[...d.querySelectorAll(`[data-lst-layout-group="${key}"] [data-lst-option]`)].map(i=>i.parentElement.textContent);
 assert.deepEqual(values('cor'),['Azul','Preto','(em branco)']);
 e.change(e.option('cor',''),false);await settle();
 assert.deepEqual(e.bases(),['dg088','dg088+a001']);
 assert.ok(d.querySelector('[data-lst-menu=layout]').classList.contains('is-filtered'),'o Layout acende');
 assert.equal(d.querySelector('[data-lst-layout-filter=cor]').textContent,'Filtro ligado');
 d.querySelector('[data-lst-all=cor]').click();await settle();
 // Categoria (a do ERP) e Categoria de venda.
 e.layoutFilter('categoria');assert.deepEqual(values('categoria'),['Acessórios','Celular','Celular Kit','(em branco)']);
 e.layoutFilter('categoria_venda');assert.deepEqual(values('categoria_venda'),['Celular','Kit Celular (inativa)','(em branco)']);
 await e.only('categoria_venda',['Celular'],{scope:'layout'});
 assert.deepEqual(e.bases(),['dg088']);
 d.querySelector('[data-lst-all=categoria_venda]').click();await settle();
 // Condição: uma caixa por condição; passa quem tem uma das marcadas.
 e.layoutFilter('condicao');assert.deepEqual(values('condicao'),['Avulso','Salvado','(em branco)']);
 await e.only('condicao',['Avulso'],{scope:'layout'});
 assert.deepEqual(e.bases(),['dg088','a015']);
 d.querySelector('[data-lst-all=condicao]').click();await settle();
 // Estoque: "—" é Zerado.
 e.layoutFilter('estoque');assert.deepEqual(values('estoque'),['Negativo','Positivo','Zerado']);
 await e.only('estoque',['zerado'],{scope:'layout'});
 assert.deepEqual(e.bases(),['x1']);
 await e.only('estoque',['negativo','positivo'],{scope:'layout'});
 assert.deepEqual(e.bases(),['dg088','dg088+a001','a015']);
 d.querySelector('[data-lst-all=estoque]').click();await settle();
 // Plataformas com conta: Com / Sem anúncio vinculado.
 e.layoutFilter('plat_amazon');assert.deepEqual(values('vinc_amazon'),['Com anúncio vinculado','Sem anúncio vinculado']);
 await e.only('vinc_amazon',['sem'],{scope:'layout'});
 assert.deepEqual(e.bases(),['dg088','a015','x1']);
 await e.only('vinc_amazon',['com'],{scope:'layout'});
 assert.deepEqual(e.bases(),['dg088+a001']);
 // Com Contas ligado, "Com anúncio vinculado" é o que a célula mostra (só as contas à vista).
 e.menu('conta');await e.only('conta',['vortan']);
 assert.deepEqual(e.bases(),[]);
 assert.equal(e.count(),'0 produtos');
});

test('M-164: search by SKU (base or lot) or name, accents ignored; 100 per page with Anterior / Próxima',async()=>{
 const e=await setup({filler:150}),d=e.d,w=e.w;await e.open();
 assert.equal(e.count(),'154 produtos');
 const pager=()=>d.querySelector('.produto-anuncio-list .lst-pager');
 assert.equal(pager().querySelector('span').textContent,'1–100 de 154');
 assert.equal(e.bases().length,100);
 const [prev,next]=pager().querySelectorAll('[data-lst-page]');
 assert.equal(prev.textContent,'Anterior');assert.equal(next.textContent,'Próxima');assert.ok(prev.disabled);assert.equal(next.disabled,false);
 next.click();await settle();
 assert.equal(pager().querySelector('span').textContent,'101–154 de 154');
 assert.equal(e.bases()[0],'z096');assert.ok(pager().querySelectorAll('[data-lst-page]')[1].disabled);
 // Um filtro volta à 1ª página.
 e.menu('conta');e.change(e.option('conta','kia'),false);await settle();
 assert.equal(pager().querySelector('span').textContent,'1–3 de 3');
 e.change(e.option('conta','kia'),true);await settle();
 // A busca: o lote, a base e o nome (sem acento); o foco fica na busca.
 const search=e.bar().querySelector('[name=query]');
 e.type(search,'dg088.sp');await wait(300);await settle();
 assert.deepEqual(e.bases(),['dg088','dg088+a001']);assert.equal(d.activeElement,e.bar().querySelector('[name=query]'));
 e.type(e.bar().querySelector('[name=query]'),'PELICULA');await wait(300);await settle();
 assert.deepEqual(e.bases(),['x1']);
 e.type(e.bar().querySelector('[name=query]'),'dg088+a001');
 e.bar().dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));await settle();
 assert.deepEqual(e.bases(),['dg088+a001']);assert.equal(e.count(),'1 produto');
 assert.equal(e.reads().length,1,'a busca não pede de novo ao ERP');
});

test('M-164: Excel — one row per product (the whole filtered list) and one column per visible account, with the number',async()=>{
 const e=await setup({filler:150}),d=e.d,w=e.w;await e.open();
 w.eval('xlsxDownload=(name,bytes)=>{window.__planilha={name,bytes};}');
 const sheet=()=>{const s=w.__planilha,xml=Buffer.from(s.bytes).toString('utf8'),data=xml.slice(xml.lastIndexOf('<sheetData>'),xml.lastIndexOf('</sheetData>'));
  return {name:s.name,rows:[...data.matchAll(/<row r="\d+">(.*?)<\/row>/g)].map(m=>[...m[1].matchAll(/<c r="([A-Z]+)\d+"[^>]*>(?:<is><t xml:space="preserve">(.*?)<\/t><\/is>|<v>(.*?)<\/v>)<\/c>/g)].reduce((o,x)=>(o[x[1]]=x[2]??Number(x[3]),o),{}))};};
 // Layout sem a Cor e sem a coluna TikTok: a lista inteira (as 154, não só a página), sem a Mini.
 d.querySelector('[data-lst-menu=layout]').click();
 e.change(d.querySelector('[data-lst-column=cor]'),false);e.change(d.querySelector('[data-lst-column=plat_tiktok]'),false);await settle();
 d.querySelector('[data-lst-excel]').click();await settle();
 let s=sheet();
 assert.match(s.name,/^produto-x-anuncio-\d{4}-\d{2}-\d{2}\.xlsx$/);
 let header=Object.values(s.rows[0]);
 assert.deepEqual(header,['Descrição','Código do anúncio','Categoria','Categoria de venda','Condição','Estoque',
  'kia · Amazon','nexus · Amazon','VR · Amazon','VR · Magalu','atlas · ML','fiore · ML','Atlas · Shopee','ATV · Shopee','barbosa · Shopee','mega · Shopee','vortan · Shopee']);
 assert.equal(s.rows.length,1+154);
 const col=label=>String.fromCharCode(65+header.indexOf(label));
 let byName=Object.fromEntries(s.rows.slice(1).map(r=>[r.A,r]));
 const kit=byName['Celular DG088 + Fone A001'];
 assert.equal(kit[col('Código do anúncio')],'dg088+a001');assert.equal(kit[col('Estoque')],512);assert.equal(kit[col('Categoria de venda')],'Kit Celular (inativa)');
 assert.equal(kit[col('kia · Amazon')],512);assert.equal(kit[col('atlas · ML')],512);assert.equal(kit[col('vortan · Shopee')],512);
 assert.equal(kit[col('barbosa · Shopee')],undefined,'sem anúncio vinculado: vazio');
 assert.equal(byName['Celular DG088'][col('barbosa · Shopee')],1221);
 assert.equal(byName['Fone A015'][col('Estoque')],-3);assert.equal(byName['Película X1'][col('VR · Magalu')],undefined,'estoque desconhecido: vazio');
 assert.deepEqual(s.rows.slice(1,5).map(r=>r.A),['Celular DG088','Celular DG088 + Fone A001','Fone A015','Película X1'],'A–Z por Nome');
 assert.match(e.notice(),/Planilha com 154 produtos baixada\./);
 // Com Contas só fiore, ATV, barbosa e Mini: só os produtos com anúncio vinculado nelas, e só as colunas delas.
 e.menu('conta');await e.only('conta',['fiore','ATV','barbosa','Mini']);
 d.querySelector('[data-lst-excel]').click();await settle();
 s=sheet();header=Object.values(s.rows[0]);
 assert.deepEqual(header.slice(6),['fiore · ML','ATV · Shopee','barbosa · Shopee']);
 assert.deepEqual(s.rows.slice(1).map(r=>r.A),['Celular DG088','Celular DG088 + Fone A001']);
 // Filtro que deixa a lista vazia: avisa e não baixa.
 w.__planilha=null;e.menu('conta');d.querySelector('[data-lst-none=conta][data-lst-scope=bar]').click();await settle();
 d.querySelector('[data-lst-excel]').click();await settle();
 assert.equal(w.__planilha,null);assert.match(e.notice(),/Nenhum produto nesta seleção\./);
});

test('M-164: Atualizar — the same menu with this tab\'s visible accounts; at the end the tab reads the list again',async()=>{
 const e=await setup(),d=e.d,w=e.w;await e.open();
 Object.assign(w.__pxaTeste.tempos,{tarefa:10,copia:10});
 e.menu('conta');await e.only('conta',['vortan','VR']);
 d.querySelector('[data-atualizar-menu="produto_anuncio"]').click();await settle();
 const menu=()=>d.querySelector('[data-atualizar-box="produto_anuncio"]');
 assert.match(menu().textContent,/O que atualizar/);
 assert.deepEqual([...menu().querySelectorAll('[data-atualizar-modo]')].map(r=>r.parentElement.textContent),['Geral · todas as visíveis (3 contas)','Por conta · 0 marcadas']);
 e.change(menu().querySelector('[data-atualizar-modo][value=por_conta]'),true);await settle();
 assert.deepEqual([...menu().querySelectorAll('[data-atualizar-conta]')].map(i=>i.parentElement.textContent),['vortan · Shopee','VR · Amazon','VR · Magalu'],'"conta · plataforma", A–Z');
 e.change(menu().querySelector('[data-atualizar-modo][value=geral]'),true);await settle();
 e.f.jobs=[{id:'J1',status:'running',total:3,processed:1,result:{em_leitura:[],fase:'lendo'}},{id:'J1',status:'succeeded',total:3,processed:3,finished_at:'2026-11-29T13:00:00Z',result:{contas:3,feitas:3,vinculos_criados:1,vinculos_movidos:0}}];
 e.f.refs=['2026-11-29T12:00:00Z','2026-11-29T13:01:00Z'];
 const before=e.reads().length;
 menu().querySelector('[data-atualizar-go]').click();await settle();
 const post=e.f.calls.filter(c=>c.method==='POST'&&c.path==='/api/anuncios/atualizar-contas');
 assert.deepEqual(post.map(c=>c.body),[{integration_ids:['sh-vortan','am-vr','mg-vr'],modo:'geral'}]);
 assert.equal(post[0].credentials,'same-origin');
 await until(()=>/Atualizar terminou/.test(e.notice()),'o fim da atualização');
 await settle();
 assert.ok(e.reads().length>before,'relê a lista no fim');
 assert.deepEqual([...new Set(e.f.calls.filter(c=>c.method==='POST'&&c.path.startsWith('/api/erp-local/')).map(c=>c.path))],['/api/erp-local/anuncios/releitura']);
});

test('M-164: the DaVinci columns arriving later redraw the tab; the copy warning; an error shows Tentar de novo',async()=>{
 const e=await setup({regrasDepois:true}),d=e.d;
 e.f.aviso='A cópia do DaVinci é de 29/11 07:00; a lista pode estar atrasada.';e.f.fail=1;
 await e.open();
 assert.match(d.querySelector('.produto-anuncio-list .lst-erro').textContent,/O ERP não respondeu\./);
 assert.match(d.querySelector('table.pxa-grid tbody').textContent,/Nenhum produto nesta seleção\./);
 d.querySelector('[data-lst-retry]').click();await settle();
 assert.equal(d.querySelector('.produto-anuncio-list .lst-erro'),null);
 assert.equal(d.querySelector('.produto-anuncio-list .lst-aviso').textContent,'A cópia do DaVinci é de 29/11 07:00; a lista pode estar atrasada.');
 assert.equal(e.text('dg088','Cor'),'—','as colunas do DaVinci ainda não chegaram');
 e.f.regrasSolta();await settle();
 assert.equal(e.text('dg088','Cor'),'Azul');
});

test('M-164: the Anúncios and Produtos tabs keep their own filters, bar and requests',async()=>{
 const e=await setup(),d=e.d;await e.open();
 e.menu('plataforma');e.change(e.option('plataforma','amazon'),false);await settle();
 d.querySelector('[data-lst-menu=layout]').click();e.change(d.querySelector('[data-lst-column=cor]'),false);await settle();
 // Anúncios: a barra dela, sem o filtro desta aba, e a lista pedida sem plataforma.
 d.querySelector('[data-products-view=listings]').click();await settle();
 assert.equal(d.getElementById('produto-anuncio-bar'),null);
 assert.equal(d.querySelector('#anuncios-bar [data-lst-menu=plataforma]').textContent.trim(),'Plataforma');
 // M-710 (11/12/2026): a aba Anúncios pede sempre o Estoque de venda (estoque_de_venda=1).
 assert.deepEqual(e.f.calls.filter(c=>c.path==='/api/erp-local/anuncios').at(-1).params,{offset:'0',limit:'100',estoque_de_venda:'1'});
 // M-813 (13/12/2026): a 1ª coluna da aba Anúncios é a das caixinhas (th.lst-check, sem título), como no anuncios.cjs.
 assert.deepEqual([...d.querySelectorAll('table.lst-grid thead th:not(.lst-check)')].map(th=>th.textContent),['Plataforma','Conta','Anúncio','Anúncio variação','Código do anúncio','Código do produto','Estoque anúncio','Estoque produto','Situação']);
 // Produtos: a barra de sempre.
 d.querySelector('[data-products-view=products]').click();await settle();
 const productBar=[...d.querySelectorAll('#catalog-search > .catalog-bar-filter > button, #catalog-search > button, #catalog-search > .catalog-bar-end > *')].map(b=>b.getAttribute('aria-label')||b.textContent.trim());
 assert.deepEqual(productBar.slice(0,8),['Estoque','Tags','Situação','Layout','Excel','Atualizar','Configuração','Incluir'],'M-629: sem o botão Categoria');
 assert.ok(d.querySelector('.product-list table.p2-list'));
 // De volta: o filtro e o Layout desta aba continuam.
 await e.open();
 assert.equal(d.querySelector('#produto-anuncio-bar [data-lst-menu=plataforma]').textContent.trim(),'Plataforma (10)');
 assert.equal(e.headers().includes('Cor'),false);assert.equal(e.headers().includes('Amazon'),false);
});

test('M-164: the frame keeps its sideways scroll across redraws (filters, Layout), each tab its own',async()=>{
 const e=await setup(),d=e.d,w=e.w;await e.open();
 const frame=()=>d.querySelector('.produto-anuncio-list [data-lst-frame]');
 frame().scrollLeft=700;frame().dispatchEvent(new w.Event('scroll'));
 e.menu('plataforma');e.change(e.option('plataforma','shein'),false);await settle();
 assert.equal(frame().scrollLeft,700,'o redesenho do filtro não volta a moldura para a esquerda');
 d.querySelector('[data-lst-menu=layout]').click();e.change(d.querySelector('[data-lst-column=cor]'),false);await settle();
 assert.equal(frame().scrollLeft,700);
 d.querySelector('[data-products-view=listings]').click();await settle();
 assert.equal(d.querySelector('.anuncios-list [data-lst-frame]').scrollLeft,0,'a aba Anúncios tem a dela');
 await e.open();
 assert.equal(frame().scrollLeft,700);
});

// Revisão da leva (29/11): a lista do ERP e as colunas do DaVinci (Cor, Categoria de venda, Condição)
// chegam enquanto a pessoa digita na busca e redesenham a aba: a caixa fica com o que foi digitado.
test('M-164: typing in the bar search never loses letters when the list or the DaVinci columns redraw the tab',async()=>{
 const e=await setup({regrasDepois:true}),d=e.d,w=e.w;
 const handle=e.f.handle;let release=null;
 w.fetch=async(url,o)=>{const r=await handle(url,o);if(String(url)==='/api/erp-local/produto-anuncio'&&!release)await new Promise(res=>{release=res;});return r;};
 await e.open();
 const box=()=>d.querySelector('#produto-anuncio-bar [name=query]');
 const type=v=>{const b=box();b.focus();b.value=v;b.setSelectionRange(v.length,v.length);b.dispatchEvent(new w.Event('input',{bubbles:true}));};
 type('dg0');release();await settle();
 assert.ok(e.bases().length>0,'a lista chegou');
 assert.equal(box().value,'dg0','a lista chegou e a caixa continua com o que foi digitado');
 assert.equal(d.activeElement,box());
 type('dg08');e.f.regrasSolta();await settle();
 assert.equal(e.text('dg088','Cor'),'Azul','as colunas do DaVinci chegaram');
 assert.equal(box().value,'dg08');assert.equal(d.activeElement,box());assert.equal(box().selectionStart,4);
 await wait(300);await settle();
 assert.equal(box().value,'dg08');
 assert.deepEqual(e.bases(),['dg088','dg088+a001']);
 assert.equal(e.count(),'2 produtos');
});

// Revisão da leva (29/11): as larguras do pedido (M-164 item 3) valem em qualquer tela, também quando o
// Layout tira colunas: a tabela tem a largura exata do Nome mais as colunas à vista.
test('M-164: the table is exactly as wide as Nome plus the visible columns, so the px of the request hold on a wide screen',async()=>{
 const e=await setup(),d=e.d;await e.open();
 const table=()=>d.querySelector('table.pxa-grid');
 assert.equal(table().style.width,`${260+FIXAS_PX+PLATS_PX}px`);
 d.querySelector('[data-lst-menu=layout]').click();
 d.querySelector('[data-lst-layout-none]').click();await settle();
 e.change(d.querySelector('[data-lst-column=estoque]'),true);await settle();
 assert.deepEqual(e.headers(),['Descrição','Estoque']);
 assert.equal(table().style.width,'340px','Descrição 260 + Estoque 80, sem espalhar a sobra da moldura');
});

// Título limpo (30/11/2026): o Descrição do produto sem a cor e sem SALVADO quando a Cor e a Condição
// que a própria linha mostra (as do membro ativo de menor SKU) já guardam isso; o AVULSO sai sempre (M-462). O nome inteiro (o do
// Bling) fica na dica, na busca e no Excel.
test('M-647: Produto x Anúncio displays the saved description in the cell, tip, search and Excel',async()=>{
 const e=await setup(),d=e.d,w=e.w;
 const nomes={
  // dg088.sp: Cor Azul, Condição Salvado e Avulso.
  dg088:'Uranyx F105 12.64 - Azul + cartão 64GB AVULSO SALVADO AVULSO SALVADO',
  // dg088.ci+a001.ci: Cor Preto (outra cor) e nenhuma condição: sai só o AVULSO.
  'dg088+a001':'Uranyx A17 Pro Max 12.128 - Vermelho + Relogio AVULSO',
  // a015: sem Cor: sai só o AVULSO.
  a015:'Fone Uranyx UFB10 - Branco AVULSO',
  // x1.ci: o DaVinci não respondeu por ele: sai só o AVULSO.
  x1:'Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14) AVULSO SALVADO',
 };
 for(const r of e.f.rows)r.nome=nomes[r.base];
 await e.open();
 const nome=base=>e.row(base).children[0];
 assert.equal(nome('dg088').textContent,nomes['dg088']);
 assert.equal(e.text('dg088','Cor'),'Azul');assert.equal(e.text('dg088','Condição'),'Salvado, Avulso','a cor e a condição estão nas colunas da linha');
 assert.equal(nome('dg088+a001').textContent,nomes['dg088+a001'],'Cor Preto no campo e Vermelho no título: fica; o AVULSO sai sem condição marcada');
 assert.equal(e.text('dg088+a001','Cor'),'Preto');assert.equal(e.text('dg088+a001','Condição'),'—');
 assert.equal(nome('a015').textContent,nomes['a015'],'sem Cor no campo a cor fica; o AVULSO sai');
 assert.equal(nome('x1').textContent,nomes['x1'],'sem resposta do DaVinci: o nome só sem o AVULSO');
 // A dica é sempre o nome inteiro, e a célula continua a do Nome (fixa, à esquerda).
 for(const base of Object.keys(nomes)){assert.equal(nome(base).title,nomes[base],base);assert.equal(nome(base).className,'lst-name pxa-nome desc-inteira','M-658: mais a classe do texto inteiro');}
 // A busca continua pelo nome inteiro: "azul" e "salvado" não estão mais na tela do dg088, e acham.
 e.type(e.bar().querySelector('[name=query]'),'12.64 - azul');await wait(300);await settle();
 assert.deepEqual(e.bases(),['dg088']);
 e.type(e.bar().querySelector('[name=query]'),'salvado');await wait(300);await settle();
 assert.deepEqual(e.bases().sort(),['dg088','x1']);
 e.type(e.bar().querySelector('[name=query]'),'');await wait(300);await settle();
 assert.equal(e.count(),'4 produtos');
 // O Excel desta aba leva o nome inteiro (a Cor e a Condição só vão nele se estiverem no Layout).
 w.eval('xlsxDownload=(name,bytes)=>{window.__planilha={name,bytes};}');
 d.querySelector('[data-lst-excel]').click();await settle();
 const xml=Buffer.from(w.__planilha.bytes).toString('utf8'),data=xml.slice(xml.lastIndexOf('<sheetData>'),xml.lastIndexOf('</sheetData>'));
 const coluna=[...data.matchAll(/<c r="A\d+"[^>]*><is><t xml:space="preserve">(.*?)<\/t><\/is><\/c>/g)].map(m=>m[1]);
 assert.deepEqual(coluna.slice(1).sort(),Object.values(nomes).sort());
});

// Revisão de 30/11, achado 2: nesta aba não há selo — a cor e SALVADO só saem do nome com a
// coluna Cor / Condição À VISTA no Layout (o que a linha mostra). Com a coluna desligada, o que ela
// mostraria fica no nome; antes, a linha ficava sem Azul e sem Salvado em lugar nenhum. O AVULSO sai sempre (M-462).
test('M-647: Produto x Anúncio never rewrites saved descriptions when Cor and Condição change visibility',async()=>{
 const e=await setup(),d=e.d;
 const inteiro='Uranyx F105 12.64 - Azul + cartão 64GB AVULSO SALVADO AVULSO SALVADO',fone='Fone Uranyx UFB10 - Branco AVULSO';
 const semAvulso=inteiro,foneLimpo=fone;
 for(const r of e.f.rows)if(r.base==='dg088')r.nome=inteiro;else if(r.base==='a015')r.nome=fone;
 await e.open();
 const nome=base=>e.row(base).children[0].textContent;
 const coluna=async(key,on)=>{e.change(d.querySelector(`[data-lst-column=${key}]`),on);await settle();};
 assert.equal(nome('dg088'),inteiro,'as duas colunas à vista: o título limpo');
 assert.equal(nome('a015'),fone);
 d.querySelector('[data-lst-menu=layout]').click();
 // As duas desligadas: o nome inteiro, só sem o AVULSO.
 await coluna('cor',false);await coluna('condicao',false);
 assert.deepEqual(e.headers().filter(h=>h==='Cor'||h==='Condição'),[]);
 assert.equal(nome('dg088'),semAvulso);assert.equal(nome('a015'),foneLimpo);
 assert.deepEqual([...e.row('dg088').children].slice(0,5).map(td=>td.textContent),[semAvulso,'dg088','Celular','Celular','1.221']);
 // Só a Condição à vista: SALVADO sai (a coluna diz), a cor fica.
 await coluna('condicao',true);
 assert.equal(nome('dg088'),inteiro);assert.equal(e.text('dg088','Condição'),'Salvado, Avulso');
 assert.equal(nome('a015'),fone);
 // Só a Cor à vista: a cor sai (a coluna diz), SALVADO fica.
 await coluna('condicao',false);await coluna('cor',true);
 assert.equal(nome('dg088'),inteiro);assert.equal(e.text('dg088','Cor'),'Azul');
 assert.equal(nome('a015'),foneLimpo,'sem Cor no campo: a cor fica');
 // As duas de volta: o título limpo. A dica é sempre o nome inteiro.
 await coluna('condicao',true);
 assert.equal(nome('dg088'),inteiro);assert.equal(e.row('dg088').children[0].title,inteiro);
 // "Limpar" do Layout (nenhuma coluna): o nome inteiro, só sem o AVULSO; "Marcar todas": limpo de novo.
 d.querySelector('[data-lst-layout-none]').click();await settle();
 assert.deepEqual(e.headers(),['Descrição']);
 assert.equal(nome('dg088'),semAvulso);assert.equal(nome('a015'),foneLimpo);assert.equal(e.row('dg088').children[0].title,inteiro);
 d.querySelector('[data-lst-layout-all]').click();await settle();
 assert.equal(nome('dg088'),inteiro);assert.equal(nome('a015'),fone);
});

// M-238 (02/12/2026, Prévia 68): dentro do DaVinci (o <html data-tema> que o navigation.js repete; aqui, à
// mão) a grade do Produto x Anúncio fica no padrão das listas: cabeçalho na cor do cabeçalho, sem linha
// vertical e sem a sombra do "Descrição do produto" fixo (que fica com fundo opaco: branco no corpo, a cor do
// cabeçalho em cima); larguras e alinhamento de antes (esta não estica até a moldura: só o Anúncios). O /erp
// aberto sozinho fica como antes.
test('M-238/M-810: inside DaVinci the grid has the theme header 11px bold (centred, Descrição on the left), no vertical line, the fixed Descrição opaque; the platforms have 16px before them instead of a line',async()=>{
 const e=await setup(),d=e.d,w=e.w;await e.open();
 const st=d.createElement('style');st.textContent=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');d.head.append(st);
 const css=el=>w.getComputedStyle(el),table=d.querySelector('table.pxa-grid'),px=table.style.minWidth;
 const nome=e.cell('dg088','Descrição'),cor=e.cell('dg088','Cor'),thNome=d.querySelector('table.pxa-grid thead th.pxa-nome');
 const [sh]=e.place('Shopee'),primeira=e.row('dg088').children[sh],segunda=e.row('dg088').children[sh+1];
 // Fora do DaVinci: a sombra da coluna fixa e a linha vertical de antes nas colunas fixas; nas contas, nenhuma.
 assert.notEqual(css(nome).boxShadow||'none','none');assert.equal(css(e.cell('dg088','Código do anúncio')).borderLeftWidth,'1px');
 for(const td of e.row('dg088').querySelectorAll('td.pxa-n'))assert.equal(css(td).borderLeftWidth,'0px');
 for(const th of d.querySelectorAll('table.pxa-grid thead .pxa-grupo,table.pxa-grid thead .pxa-conta-th'))assert.equal(css(th).borderLeftWidth,'0px',th.textContent);
 // 16px antes de cada plataforma (o recuo de 20 = 16 + os 4 de cada conta); as outras contas, 4.
 assert.deepEqual([css(primeira).paddingLeft,css(segunda).paddingLeft,css(segunda).paddingRight],['20px','4px','4px']);
 assert.equal(css(d.querySelector('table.pxa-grid thead th.pxa-grupo')).paddingLeft,'20px');
 d.documentElement.setAttribute('data-tema','roxo');
 assert.equal(css(d.documentElement).getPropertyValue('--tema-cabecalho').trim(),'rgb(228,220,252)');
 assert.deepEqual([css(nome).position,css(nome).left,css(nome).boxShadow||'none'],['sticky','0px','none']);
 assert.deepEqual([css(thNome).position,css(thNome).left,css(thNome).top,css(thNome).boxShadow||'none'],['sticky','0px','0px','none']);
 assert.equal(css(nome).backgroundColor,'rgb(255, 255, 255)');assert.equal(css(thNome).backgroundColor,'var(--tema-cabecalho)');
 for(const td of e.row('dg088').children)assert.equal(css(td).borderLeftWidth,'0px');
 for(const th of d.querySelectorAll('table.pxa-grid thead th')){const c=css(th);assert.deepEqual([c.backgroundColor,c.fontSize,c.fontWeight,c.borderLeftWidth],['var(--tema-cabecalho)','11px','700','0px'],th.textContent);}
 // Centrado, a Descrição à esquerda; os números 12px centrados (no formato 1.221).
 assert.equal(css(thNome).textAlign,'left');
 for(const th of d.querySelectorAll('table.pxa-grid thead th:not(.pxa-nome)'))assert.equal(css(th).textAlign,'center',th.textContent);
 assert.deepEqual([css(primeira).textAlign,css(primeira).fontSize],['center','12px']);
 const barbosa=[...e.row('dg088').querySelectorAll('td.pxa-n')].find(td=>td.dataset.pxaConta==='sh-barbosa');
 assert.equal(barbosa.textContent,'1.221');
 // Larguras e alinhamento de antes: a soma das colunas (não estica até a moldura), o nome à esquerda.
 assert.equal(css(table).minWidth,px);assert.equal(css(nome).textAlign,'left');assert.equal(css(cor).textAlign,'center');
});

// M-810: as duas linhas do cabeçalho grudam no alto ao rolar (a moldura rola por dentro, com a altura que sobra da
// janela) e a Descrição continua presa à esquerda; cada desenho volta a moldura para onde ela estava; outra página
// volta ao alto.
test('M-810: the two header rows stick to the top while the frame scrolls inside; the frame keeps its scroll across redraws and a new page goes back to the top',async()=>{
 const e=await setup({filler:150}),d=e.d,w=e.w;await e.open();
 const st=d.createElement('style');st.textContent=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');d.head.append(st);
 const css=el=>w.getComputedStyle(el),frame=()=>d.querySelector('.produto-anuncio-list [data-lst-frame]');
 for(const th of d.querySelectorAll('table.pxa-grid thead tr:first-child th'))assert.deepEqual([css(th).position,css(th).top],['sticky','0px'],th.textContent);
 for(const th of d.querySelectorAll('table.pxa-grid thead tr.pxa-contas th'))assert.deepEqual([css(th).position,css(th).top],['sticky','var(--pxa-cab1,24px)'],th.textContent);
 assert.equal(d.querySelector('table.pxa-grid').style.getPropertyValue('--pxa-cab1'),'24px','a altura medida da 1ª linha (sem tela: 24)');
 assert.deepEqual([css(d.querySelector('table.pxa-grid thead th.pxa-nome')).zIndex,css(d.querySelector('table.pxa-grid thead th.pxa-grupo')).zIndex,css(e.row('dg088').children[0]).zIndex],['3','2','1'],'o canto por cima de tudo');
 // A moldura rola por dentro (para o lado e para baixo), com a altura que sobra da janela menos o que fica embaixo
 // dela, medido: a margem de 10px da paginação (sem tela, a altura dela mede 0) e os 24px do fim da tela (o main).
 // A página não rola junto.
 w.dispatchEvent(new w.Event('resize'));
 assert.equal(css(frame()).overflow,'auto');assert.equal(frame().style.maxHeight,`${w.innerHeight-34}px`,'a paginação e o fim da tela');
 d.querySelector('main').style.paddingBottom='40px';w.dispatchEvent(new w.Event('resize'));
 assert.equal(frame().style.maxHeight,`${w.innerHeight-50}px`,'medido, não um número fixo');
 w.innerHeight=200;w.anunciosAfterRender();assert.equal(frame().style.maxHeight,'320px','nunca menos de 320px');
 w.innerHeight=900;w.dispatchEvent(new w.Event('resize'));assert.equal(frame().style.maxHeight,'850px','acompanha a janela');
 // Rolou para baixo: o desenho de cada minuto (o Layout aqui) volta a moldura para o mesmo lugar; e para o lado também.
 frame().scrollTop=500;frame().scrollLeft=300;frame().dispatchEvent(new w.Event('scroll'));
 d.querySelector('[data-lst-menu=layout]').click();e.change(d.querySelector('[data-lst-column=cor]'),false);await settle();
 assert.deepEqual([frame().scrollTop,frame().scrollLeft],[500,300]);
 // Outra página: volta ao alto.
 d.querySelector('.produto-anuncio-list .lst-pager [data-lst-page="1"]').click();await settle();
 assert.equal(frame().scrollTop,0);assert.equal(e.bases()[0],'z096');
 frame().scrollTop=250;frame().dispatchEvent(new w.Event('scroll'));
 // Outra busca também volta ao alto.
 e.type(e.bar().querySelector('[name=query]'),'z1');await wait(300);await settle();
 assert.equal(frame().scrollTop,0);
});

// M-810 (revisão de 13/12): a página muda de tamanho sem a aba ser redesenhada (o aviso do Excel ou a faixa do Atualizar
// aparece acima do quadro): a altura é medida de novo. A moldura escondida dentro do DaVinci mede 0: fica a de antes.
test('M-810: the frame height is measured again when the page changes size without a redraw, and kept while the frame is hidden',async()=>{
 const vistos=[];
 const e=await setup({filler:150,janela:w=>{w.ResizeObserver=class{constructor(cb){this.cb=cb;this.els=[];vistos.push(this);}observe(el){this.els.push(el);}};w.requestAnimationFrame=cb=>setTimeout(cb,0);}});
 const {d,w}=e;await e.open();
 const frame=()=>d.querySelector('.produto-anuncio-list [data-lst-frame]');
 assert.equal(vistos.length,1,'um vigia só, criado no primeiro desenho');assert.deepEqual(vistos[0].els.map(el=>el.id),['notice','content'],'olha o aviso e o conteúdo');
 await e.open();assert.equal(vistos.length,1,'redesenhar não cria outro');
 assert.equal(frame().style.maxHeight,`${w.innerHeight}px`);
 d.querySelector('main').style.paddingBottom='40px';vistos[0].cb([]);vistos[0].cb([]);await wait(10);
 assert.equal(frame().style.maxHeight,`${w.innerHeight-40}px`,'medido de novo');
 w.innerHeight=0;w.dispatchEvent(new w.Event('resize'));vistos[0].cb([]);await wait(10);
 assert.equal(frame().style.maxHeight,'728px','escondida: fica a altura de antes, não os 320 do mínimo');
 w.innerHeight=900;vistos[0].cb([]);await wait(10);
 assert.equal(frame().style.maxHeight,'860px','apareceu de novo: mede');
});

// M-467 (04/12/2026): a ordem das colunas pelo Layout (a função comum do app.js; o arrasto está testado no ui.cjs e no
// anuncios.cjs). Aqui, as linhas do menu têm 24px, uma embaixo da outra.
const ORDEM='erp.produtos2.produto_anuncio.colunas_ordem';
const FABRICA=['cor','sku','categoria','categoria_venda','condicao','estoque',...PLATS.map(([id])=>`plat_${id}`)];
async function ordemPagina(guardado=null){
 const e=await setup(),{w,d}=e;if(guardado!==null)w.localStorage.setItem(ORDEM,guardado);
 w.HTMLElement.prototype.getBoundingClientRect=function(){
  const lista=this.closest('.p2-layout-menu')?.querySelector('.p2-layout-options'),r=(top,height)=>({top,height,bottom:top+height,left:0,right:256,width:256});
  if(!lista||this===lista||!lista.contains(this))return lista?r(0,24*lista.children.length):r(0,0);
  let linha=this;while(linha.parentElement!==lista)linha=linha.parentElement;
  return r(24*[...lista.children].indexOf(linha)+Number(/,\s*(-?[\d.]+)px\)/.exec(linha.style.transform)?.[1]||0),24);
 };
 await e.open();e.menu('layout');
 e.ordem=()=>[...d.querySelectorAll('[data-lst-layout-row]')].map(l=>l.dataset.lstLayoutRow);
 e.leva=async(k,sobre)=>{
  const alca=x=>d.querySelector(`[data-lst-ordem="${x}"]`),meio=x=>alca(x).getBoundingClientRect().top+12,y=meio(sobre);
  const ponteiro=(tipo,alvo,y)=>alvo.dispatchEvent(new w.PointerEvent(tipo,{bubbles:true,cancelable:true,pointerId:1,buttons:tipo==='pointerup'?0:1,clientX:50,clientY:y}));
  ponteiro('pointerdown',alca(k),meio(k));ponteiro('pointermove',alca(k),y);ponteiro('pointerup',d.body,y);d.querySelector('[data-lst-column=cor]').closest('label').click();await wait(5);
 };
 return e;
}

// 08/12/2026 (Marco: "queria que fosse possível também arrastar a própria coluna"): a coluna arrastada pelo próprio
// cabeçalho na tabela (ordemTh, app.js; as regras do arrasto estão no pedidos2.cjs). Aqui cada título tem 100px, um
// ao lado do outro; leva(de,ate) solta o título `de` na borda esquerda do `ate` (entra antes dele).
function arrastaTh(w,d){
 const antes=w.HTMLElement.prototype.getBoundingClientRect,espera=ms=>new Promise(r=>setTimeout(r,ms));
 w.HTMLElement.prototype.getBoundingClientRect=function(){
  if(this.matches('thead th')){const i=[...this.parentElement.children].indexOf(this);return {left:100*i,right:100*i+100,width:100,top:10,bottom:34,height:24,x:100*i,y:10};}
  return this.matches('table')?{left:0,right:3000,width:3000,top:10,bottom:610,height:600,x:0,y:10}:antes.call(this);
 };
 const pt=(tipo,alvo,x)=>alvo.dispatchEvent(new w.PointerEvent(tipo,{bubbles:true,cancelable:true,pointerId:1,buttons:tipo==='pointerup'?0:1,clientX:x,clientY:20}));
 return async(de,ate)=>{const x=ate.getBoundingClientRect().left+2;pt('pointerdown',de,de.getBoundingClientRect().left+50);pt('pointermove',de,x);pt('pointerup',d.body,x);de.click();await espera(5);};
}
const antesDe=(lista,id,alvo)=>{const r=lista.filter(k=>k!==id);r.splice(r.indexOf(alvo),0,id);return r;};
test('08/12: Produto × Anúncio — a column is dragged by its own header; Descrição do produto stays first and does not move; only the key of this screen is written',async()=>{
 const e=await ordemPagina(),{d,w}=e,leva=arrastaTh(w,d);
 const ths=()=>[...d.querySelectorAll('table.pxa-grid thead th[data-lst-ordem-th]')],cols=()=>ths().map(t=>t.getAttribute('data-lst-ordem-th'));
 const antes=cols(),menu=e.ordem(),nome=()=>d.querySelector('table.pxa-grid thead th[data-column=nome]');
 assert.ok(antes.length>2);assert.equal(nome().hasAttribute('data-ordem-th'),false);assert.equal(nome(),d.querySelector('table.pxa-grid thead th'));
 await leva(ths()[2],ths()[0]);
 assert.deepEqual(cols(),[antes[2],antes[0],antes[1],...antes.slice(3)]);assert.equal(nome(),d.querySelector('table.pxa-grid thead th'));
 assert.deepEqual(JSON.parse(w.localStorage.getItem(ORDEM)),antesDe(menu,antes[2],antes[0]));assert.deepEqual(e.ordem(),antesDe(menu,antes[2],antes[0]));
 assert.equal(w.localStorage.getItem('erp.produtos2.anuncios.colunas_ordem'),null);
 // O Descrição do produto apertado e levado não levanta nada.
 await leva(nome(),ths()[3]);assert.deepEqual(JSON.parse(w.localStorage.getItem(ORDEM)),antesDe(menu,antes[2],antes[0]));
});

test('M-467: Shopee after Cor, Descrição do produto always first; off and on in Plataforma it comes back there; the Excel has its accounts in the same place, with the widths; the live stock finds the cells',async()=>{
 const e=await ordemPagina(),{d,w}=e;
 assert.equal(d.querySelectorAll('[data-lst-layout-row]>.ordem-alca:first-child+label').length,17,'o Descrição do produto fica fora');
 const leituras=e.f.calls.length;await e.leva('plat_shopee','sku');
 const titulos=['Descrição','Cor','Shopee','Código do anúncio','Categoria','Categoria de venda','Condição','Estoque',...PLAT_NAMES.filter(n=>n!=='Shopee')];
 assert.deepEqual(e.headers(),titulos);assert.equal(e.f.calls.length,leituras);
 const shopee=[['Atlas','—'],['ATV','—'],['barbosa','1.221'],['mega','—'],['vortan','—']];
 assert.deepEqual(e.lines('dg088','Shopee'),shopee,'as contas da Shopee vão junto, embaixo dela');
 assert.deepEqual(JSON.parse(w.localStorage.getItem(ORDEM)),['cor','plat_shopee',...FABRICA.filter(k=>!['cor','plat_shopee'].includes(k))]);
 assert.equal(w.localStorage.getItem('erp.produtos2.anuncios.colunas_ordem'),null);assert.ok(d.querySelector('[data-lst-column=cor]').checked);
 assert.ok(!d.querySelector('[data-lst-menu=layout]').classList.contains('is-filtered'),'a ordem não acende o Layout');
 // O botão Plataforma tira e devolve a coluna no lugar dela.
 e.menu('plataforma');e.change(e.option('plataforma','shopee'),false);await settle();assert.deepEqual(e.headers(),titulos.filter(n=>n!=='Shopee'));
 e.change(e.option('plataforma','shopee'),true);await settle();assert.deepEqual(e.headers(),titulos);
 // O Excel: as contas da Shopee (A–Z) depois da Cor.
 w.eval('xlsxWorkbook=(...a)=>a;xlsxDownload=(nome,a)=>{window.__planilha=a;}');d.querySelector('[data-lst-excel]').click();
 const [,cabeca,linhas,{widths}]=w.__planilha;
 assert.deepEqual([...cabeca],['Descrição','Cor','Atlas · Shopee','ATV · Shopee','barbosa · Shopee','mega · Shopee','vortan · Shopee','Código do anúncio','Categoria','Categoria de venda','Condição','Estoque','kia · Amazon','nexus · Amazon','VR · Amazon','VR · Magalu','atlas · ML','fiore · ML','Mini · TikTok']);
 assert.deepEqual([...linhas[0]],['Celular DG088','Azul',null,null,1221,null,null,'dg088','Celular','Celular','Salvado, Avulso',1221,null,null,null,null,null,null,1]);
 assert.deepEqual([...widths],[37,14,20,20,20,20,20,23,20,20,14,11,20,20,20,20,20,20,20],'o Estoque com os 80px da tela');
 // O saldo ao vivo troca a célula certa (pela conta, não pela posição do cabeçalho).
 Object.assign(e.f.rows[0],{estoque:1200,contas:{...e.f.rows[0].contas,'sh-barbosa':conta(1200)}});w.pxaSaldoMudou(['dg088.sp']);await wait(20);
 assert.deepEqual([e.text('dg088','Estoque'),e.lines('dg088','Shopee')],['1.200',shopee.map(([n,v])=>[n,n==='barbosa'?'1.200':v])]);
 assert.deepEqual(e.lines('dg088','TikTok'),[['Mini','1']]);
});

// M-775 (Prévia 144): a plataforma que o cadastro trouxe (a Site, que não estava na ordem guardada antes de 11/12) entra
// logo depois da que vem antes dela em A–Z (a Shopee, que a pessoa levou para o começo).
test('M-467: a platform missing from the saved order comes after the one before it; "Ordem original" goes back to the factory order and clears only the key of this tab',async()=>{
 const e=await ordemPagina(JSON.stringify(['plat_shopee','cor','xx',...FABRICA.filter(k=>!['cor','plat_shopee','plat_site'].includes(k))])),{d,w}=e;
 assert.deepEqual(e.ordem().slice(0,3),['plat_shopee','plat_site','cor']);assert.deepEqual(e.headers().slice(0,4),['Descrição','Shopee','Site','Cor']);
 w.localStorage.setItem('erp.produtos2.anuncios.colunas_ordem','["situacao"]');e.change(d.querySelector('[data-lst-column=sku]'),false);
 d.querySelector('[data-lst-ordem-original]').click();
 assert.deepEqual([e.ordem(),w.localStorage.getItem(ORDEM),w.localStorage.getItem('erp.produtos2.anuncios.colunas_ordem')],[FABRICA,null,'["situacao"]']);
 assert.deepEqual(e.headers(),['Descrição','Cor','Categoria','Categoria de venda','Condição','Estoque',...PLAT_NAMES]);
});

// M-658 (08/12/2026): o Nome do produto inteiro, numa linha só e sem "…": a célula ganha .desc-inteira e a
// coluna fixa tem os 260px de sempre ou a largura do maior nome de todos os produtos da aba (sem tela para
// medir, 6,5px por letra + 16 de recuo + 2 de folga), esteja ele na página aberta ou não.
test('M-658: Produto x Anúncio — the Nome do produto shows whole in one line with no "…"; the fixed column takes the longest name of the tab and the other columns keep their widths',async()=>{
 const longo='Uranyx A18 Pro Max - S5 Edition 16.128 + Fone UFB10 + Relogio',desc=Math.ceil(longo.length*6.5)+18;
 const e=await setup({filler:120}),d=e.d,w=e.w;
 e.f.rows.push({base:'zz658',nome:longo,lotes:['zz658.ci'],categoria:'Celular',estoque:1,contas:{}});
 await e.open();
 const st=d.createElement('style');st.textContent=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');d.head.append(st);
 const css=el=>w.getComputedStyle(el),table=()=>d.querySelector('table.pxa-grid');
 assert.equal(e.row('zz658'),null,'o do nome comprido está na 2ª página');assert.ok(desc>260);
 assert.equal(table().querySelector('col.pxa-col-nome').style.width,`${desc}px`,'a coluna do nome com o maior texto');
 const outras=parseInt(table().style.minWidth,10)-desc;
 assert.equal(table().style.width,table().style.minWidth);
 const td=e.row('dg088').children[0];
 assert.equal(td.className,'lst-name pxa-nome desc-inteira');
 assert.deepEqual([css(td).overflow,css(td).textOverflow,css(td).whiteSpace,css(td).position],['visible','clip','nowrap','sticky']);
 assert.deepEqual([css(td.nextElementSibling).overflow,css(td.nextElementSibling).textOverflow],['hidden','ellipsis'],'as outras colunas continuam cortando');
 assert.equal(d.querySelector('table.pxa-grid thead th.pxa-nome').className,'lst-name pxa-nome','o cabeçalho não muda');
 assert.equal(css(d.querySelector('[data-lst-frame]')).overflowX,'auto','a moldura rola para o lado');
 // Sem o nome comprido, os 260px de sempre e as mesmas outras colunas.
 const curto=await setup();await curto.open();const t=curto.d.querySelector('table.pxa-grid');
 assert.equal(t.querySelector('col.pxa-col-nome').style.width,'260px');assert.equal(parseInt(t.style.minWidth,10),260+outras);
});

test('M-658: a product description wider than a narrow frame scrolls so the remaining columns stay reachable',async()=>{
 const e=await setup();await e.open();const t=e.d.querySelector('table.pxa-grid'),frame=t.parentElement;
 Object.defineProperty(frame,'clientWidth',{configurable:true,value:200});e.w.anunciosAfterRender();
 assert.equal(t.classList.contains('pxa-description-scrolls'),true);
 Object.defineProperty(frame,'clientWidth',{configurable:true,value:1600});e.w.anunciosAfterRender();
 assert.equal(t.classList.contains('pxa-description-scrolls'),false);
});

// M-775 (Prévia 144, 11/12/2026): as colunas de plataforma saem do cadastro Plataforma (M-756), não de uma lista fixa.
// A escolha guardada de uma coluna que ainda não existe (plataforma nova) não se perde quando a pessoa mexe em outra;
// quando a plataforma entra, a coluna dela respeita o que estava guardado. Renomear no cadastro muda o cabeçalho.
test('M-775: a platform column follows the cadastro — the hidden choice saved for a platform that does not exist yet survives other choices and holds when it arrives; a rename changes the header and the Plataforma filter',async()=>{
 const KEY='erp.produtos2.produto_anuncio.colunas';
 const e=await setup({guardado:{[KEY]:JSON.stringify({plat_novaplat:false})}}),{d,w}=e;
 await e.open();
 assert.ok(!e.headers().includes('Nova Plat'));
 e.menu('layout');e.change(d.querySelector('[data-lst-column=cor]'),false);await settle();
 const guardado=JSON.parse(w.localStorage.getItem(KEY));
 assert.equal(guardado.cor,false);assert.equal(guardado.plat_novaplat,false,'a escolha da coluna que ainda não existe fica');assert.equal(guardado.plat_ml,true);
 // A plataforma entra no cadastro (a lista do ERP traz a coluna dela) e a ML é renomeada.
 const cadastro=[...CADASTRO.map(p=>p.codigo==='ml'?{...p,nome:'Meli'}:p),{codigo:'novaplat',nome:'Nova Plat',ordem:12,simbolo:''}];
 const n=await setup({guardado:{[KEY]:JSON.stringify(guardado)},prepara(f){
  f.state.plataformas_cadastro=cadastro;
  const antes=f.pxa;f.pxa=()=>{const r=antes();r.plataformas=cadastro.map(p=>({id:p.codigo,nome:p.nome}));return r;};
 }});
 await n.open();
 const cab=n.headers();
 assert.ok(cab.includes('Meli'));assert.ok(!cab.includes('ML'));assert.ok(!cab.includes('Nova Plat'),'escondida, como estava guardado');assert.ok(!cab.includes('Cor'));
 n.menu('layout');
 const linha=n.d.querySelector('[data-lst-column=plat_novaplat]');
 assert.ok(linha,'a coluna nova está no Layout');assert.equal(linha.checked,false);assert.equal(linha.closest('label').textContent.trim(),'Nova Plat');
 n.change(linha,true);await settle();
 assert.ok(n.headers().includes('Nova Plat'));assert.equal(JSON.parse(n.w.localStorage.getItem(KEY)).plat_novaplat,true);
 n.menu('plataforma');
 assert.deepEqual([...n.menuLabels()].filter(t=>/Meli|Nova Plat|^ML$/.test(t)),['Meli','Nova Plat']);
});

// M-810: o cabeçalho em grupo. Só o grupo da plataforma (1ª linha) arrasta, e as contas dela vão junto (cabeçalho e
// corpo); os nomes das contas (2ª linha) não levantam nada; a ordem guardada é a mesma de antes (plat_<código>).
test('M-810: only the platform group drags by its header and its accounts go with it; the account names of the 2nd row move nothing',async()=>{
 const e=await ordemPagina(),{d,w}=e,leva=arrastaTh(w,d);
 const grupo=label=>[...d.querySelectorAll('table.pxa-grid thead tr:first-child th')].find(th=>th.textContent===label);
 const contaTh=id=>d.querySelector(`table.pxa-grid thead tr.pxa-contas th[data-pxa-conta="${id}"]`);
 assert.ok(grupo('Shopee').hasAttribute('data-ordem-th'));assert.equal(grupo('Shopee').getAttribute('data-lst-ordem-th'),'plat_shopee');
 assert.equal(d.querySelectorAll('table.pxa-grid thead tr.pxa-contas th[data-ordem-th]').length,0,'as contas não têm alça');
 await leva(contaTh('sh-atv'),grupo('Cor'));
 assert.equal(w.localStorage.getItem(ORDEM),null,'a conta arrastada não muda nada');
 assert.deepEqual(e.headers().slice(0,2),['Descrição','Cor']);
 await leva(grupo('Shopee'),grupo('Cor'));
 assert.deepEqual(e.headers().slice(0,3),['Descrição','Shopee','Cor']);
 assert.deepEqual(JSON.parse(w.localStorage.getItem(ORDEM)).slice(0,2),['plat_shopee','cor']);
 assert.deepEqual(e.contas('Shopee'),['Atlas','ATV','barbosa','mega','vortan']);
 assert.deepEqual(e.lines('dg088+a001','Shopee'),[['Atlas','—'],['ATV','512'],['barbosa','—'],['mega','512'],['vortan','512']]);
 assert.equal(e.text('dg088+a001','Cor'),'Preto');assert.equal(e.text('dg088+a001','Estoque'),'512');
 const cols=[...d.querySelectorAll('table.pxa-grid colgroup col')].map(c=>c.className);
 assert.deepEqual(cols.slice(0,7),['pxa-col-nome','pxa-col-conta pxa-col-ini','pxa-col-conta','pxa-col-conta','pxa-col-conta','pxa-col-conta','pxa-col-cor']);
 // O grupo levado para o fim (depois da TikTok).
 await leva(grupo('Amazon'),grupo('TikTok'));
 assert.deepEqual(e.headers().slice(-2),['Amazon','TikTok']);
 assert.deepEqual(e.lines('dg088+a001','Amazon'),[['kia','512'],['nexus','512'],['VR','512']]);
});

// M-300 item 4 refeito na M-810: o número ao vivo acha a célula pela conta (data-pxa-conta) e o Estoque pelo
// data-column, não pela posição do cabeçalho; com Contas estreitado e as plataformas em outra ordem; o resto fica.
test('M-810/M-300: the live stock finds each account cell by itself, with Contas narrowed and the platforms in another order; nothing else is redrawn',async()=>{
 const e=await setup({guardado:{[ORDEM]:JSON.stringify(['plat_tiktok','cor','plat_shopee',...FABRICA.filter(k=>!['plat_tiktok','cor','plat_shopee'].includes(k))])}}),{d,w}=e;await e.open();
 e.menu('conta');await e.only('conta',['barbosa','fiore','Mini','kia']);
 assert.deepEqual(e.headers().slice(0,4),['Descrição','TikTok','Cor','Shopee']);
 assert.deepEqual([e.lines('dg088','Shopee'),e.lines('dg088','TikTok')],[[['barbosa','1.221']],[['Mini','1']]]);
 const desc=e.row('dg088').children[0],cor=e.cell('dg088','Cor'),cab=d.querySelector('table.pxa-grid thead').outerHTML;desc.__marca=1;cor.__marca=1;
 const k=e.f.rows.find(r=>r.base==='dg088+a001'),g=e.f.rows.find(r=>r.base==='dg088');
 Object.assign(g,{estoque:1200,contas:{...g.contas,'sh-barbosa':conta(1200),'tt-mini':conta(0,1,true)}});
 Object.assign(k,{estoque:500,contas:{...k.contas,'am-kia':conta(500),'ml-fiore':conta(500),'am-nexus':conta(500)}});
 w.pxaSaldoMudou(['dg088.sp','dg088.ci+a001.ci']);await wait(20);
 assert.deepEqual([e.text('dg088','Estoque'),e.lines('dg088','Shopee'),e.lines('dg088','TikTok')],['1.200',[['barbosa','1.200']],[['Mini','0']]]);
 assert.deepEqual([e.text('dg088+a001','Estoque'),e.lines('dg088+a001','Amazon'),e.lines('dg088+a001','ML')],['500',[['kia','500']],[['fiore','500']]]);
 assert.ok(e.cell('dg088','Shopee').classList.contains('pxa-ini'),'a célula nova mantém o recuo da 1ª conta');
 assert.equal(e.cell('dg088','TikTok').title,'Mini · TikTok: 1 anúncio vinculado; com estoque virtual (vale o número dele, até o Estoque).');
 assert.equal(e.row('dg088').children[0].__marca,1,'a Descrição não foi redesenhada');assert.equal(e.cell('dg088','Cor').__marca,1);
 assert.equal(e.reads().length,2,'uma releitura só');
 assert.equal(d.querySelector('table.pxa-grid thead').outerHTML,cab,'o cabeçalho não muda');
});

// M-809 na tela: os nomes das contas são os que o ERP manda (os do Cadastros › Contas): embaixo da plataforma, na dica,
// no filtro Contas e no Excel. Aqui a Carrefour com "poofy" e "VR" (antes "Carrefour Poofy"/"Carrefour VR").
test('M-809: the account names are the ones the ERP sends — under the platform, in the tip, in Contas and in the Excel',async()=>{
 const e=await setup({prepara(f){
  const antes=f.pxa;f.pxa=()=>{const r=antes();r.contas.push({integration_id:'cf-poofy',conta:'poofy',plataforma:'carrefour',equipe:'1'},{integration_id:'cf-vr',conta:'VR',plataforma:'carrefour',equipe:'3'});r.rows[1].contas['cf-poofy']=conta(512);return r;};
 }}),{d,w}=e;await e.open();
 assert.deepEqual(e.contas('Carrefour'),['poofy','VR']);
 assert.deepEqual(e.lines('dg088+a001','Carrefour'),[['poofy','512'],['VR','—']]);
 assert.equal(e.cell('dg088+a001','Carrefour').title,'poofy · Carrefour: 1 anúncio vinculado.');
 e.menu('conta');
 assert.deepEqual(e.menuLabels(),['Atlas','ATV','barbosa','fiore','kia','mega','Mini','nexus','poofy','vortan','VR']);
 await e.only('conta',['poofy']);
 assert.deepEqual(e.bases(),['dg088+a001']);
 w.eval('xlsxWorkbook=(...a)=>a;xlsxDownload=(nome,a)=>{window.__planilha=a;}');d.querySelector('[data-lst-excel]').click();
 assert.deepEqual([...w.__planilha[1]].slice(-1),['poofy · Carrefour']);
});
