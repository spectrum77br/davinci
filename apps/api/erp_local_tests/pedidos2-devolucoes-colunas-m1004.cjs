// M-1004 (Prévia 179 parte B, aprovada pelo dono em 17/12/2026): Pedidos › Devolução ganha as colunas Plataforma, Equipe e
// Centro de custo e o botão Visualização (Expandida | Só o pedido principal), com as telas de verdade (os arquivos na ordem
// do index.html) num navegador de mentira (jsdom), no molde do pedidos2-devolucoes-m868.cjs. A lista vem do DaVinci
// (GET /api/pedidos-venda/devolucoes, dublê em pedidos2_dubles.cjs) com a `equipe` e o `centro_custo` de cada peça e já
// na cerca de centro da pessoa (o servidor: tests/test_devolucao_equipe_centro_m1003.py). Aqui: a ordem, o símbolo e a
// bolinha da plataforma, o "—"; o Layout e o Excel com as três; o botão Visualização, que volta à página 1 e é lembrado;
// o pedido principal (a peça de maior custo, a soma, os centros sem repetir, a data mais nova, o mesmo número em 2 pedidos),
// a caixinha do pedido e a do alto, o Excel de uma linha por pedido, as páginas de 50 pedidos, o copiar alinhado e as
// 4 mil peças agrupadas uma vez só. Tudo inventado.
const {test,afterEach}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {createRequire}=require('node:module');
const {randomUUID}=require('node:crypto');
const webRequire=createRequire(path.resolve(__dirname,'../../web/package.json'));
const {JSDOM}=webRequire('jsdom');
const assets=path.resolve(__dirname,'../app/erp_local/static');
const ler=name=>fs.readFileSync(path.join(assets,name),'utf8');
const html=ler('index.html');
const scripts=[...html.matchAll(/<script src="\/assets\/([^"]+)"/g)].map(m=>m[1]);
const codigo=scripts.map(ler).join('\n').replace("let pvSubaba=null;","let pvSubaba='pedidos';");
const realCss=['style.css','bling-layout.css'].map(ler).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=10)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake,DEVOLUCOES,devolvida,plain}=require('./pedidos2_dubles.cjs');
const ROTA='/api/pedidos-venda/devolucoes';
const VISAO='erp.pedidos2.devolucoes.visao';
const CABECA=['Pedido marketplace','Plataforma','Descrição','Código','Equipe','Centro de custo','Custo','Data','Financeiro'];
// A thatcher: usuária de grupo com a linha Devoluções; o Pedidos dela é o de consulta (sem o Financeiro).
const THATCHER={id:'u-th',name:'thatcher',role:'user',status:'active',permissions:{erp_pedidos:{view:true},devolucoes:{view:true,edit:true}},stock_tags:['dv'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,erp_devolucao:true,colunas:{}};
// O 313801 com dois centros (Mala e Celular, repetido) e uma peça de plataforma sem símbolo (a bolinha).
const LISTA=()=>[
 ...plain(DEVOLUCOES).map(i=>i.id==='d8011'?{...i,centro_custo:'Mala'}:i),
 devolvida('d950',{pedido_bling:'313950',bling_id:25000000950,pedido_marketplace:'LP000000950',plataforma:'Loja Própria',plataforma_codigo:'loja_propria',conta:'Loja Própria Teste',equipe:'Equipe 1 · Equipe 2',centro_custo:'Eletro',data_pedido:'2026-11-01',data_devolucao:'2026-11-10T10:00:00-03:00',descricao:'Liquidificador Falso',codigo:'uaf900',custo:0}),
 devolvida('d951',{pedido_bling:'313950',bling_id:25000000950,pedido_marketplace:'LP000000950',plataforma:'Loja Própria',plataforma_codigo:'loja_propria',conta:'Loja Própria Teste',equipe:'Equipe 1 · Equipe 2',centro_custo:'Eletro',data_pedido:'2026-11-01',data_devolucao:'2026-11-09T10:00:00-03:00',descricao:'Copo Falso',codigo:'uaf901',custo:null}),
 devolvida('d960',{pedido_bling:'313960',bling_id:25000000960,pedido_marketplace:'2000010000000960',plataforma:'ML',plataforma_codigo:'ml',conta:'ML Fiore',data_pedido:'2026-11-01',data_devolucao:'2026-11-08T10:00:00-03:00',descricao:'Sem custo A',codigo:'zz1'}),
 devolvida('d961',{pedido_bling:'313960',bling_id:25000000960,pedido_marketplace:'2000010000000960',plataforma:'ML',plataforma_codigo:'ml',conta:'ML Fiore',data_pedido:'2026-11-01',data_devolucao:'2026-11-07T10:00:00-03:00',descricao:'Sem custo B',codigo:'zz2'}),
];

async function setup(opts={}){
 const dom=new JSDOM(opts.me?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html,{url:'http://127.0.0.1:8765/erp?embed=1#orders/store',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const ok=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>plain(data)});
 const f=fake({devolucoes:LISTA(),...opts,rotas:async x=>{
  if(x.u.pathname==='/api/auth/me'&&opts.me)return ok(200,opts.me);
  if(x.u.pathname==='/api/pedidos-consulta/lista')return ok(200,{items:[],total:0,opcoes:{plataformas:[],contas:[],equipes:[],situacoes:[],categorias:[],tags:[]}});
  return opts.rotas?.(x);
 }});
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const blobs=[],downloads=[];w.URL.createObjectURL=b=>{blobs.push(b);return 'blob:x';};w.URL.revokeObjectURL=()=>{};
 w.HTMLAnchorElement.prototype.click=function(){downloads.push(this.download);};
 // O número do pedido "mede" 7px por letra (o jsdom não desenha): o --pv-num-l do copiar alinhado.
 const caixa=w.HTMLElement.prototype.getBoundingClientRect;
 w.HTMLElement.prototype.getBoundingClientRect=function(){return this.matches?.('.pv-num')?{width:7*this.textContent.length,height:16,top:0,left:0,right:0,bottom:0}:caixa.call(this);};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 for(const [k,v] of Object.entries(opts.guardado||{}))w.localStorage.setItem(k,v);
 w.eval(codigo+`;window.__pdo={agrupar:()=>{const vezes=[];const era=pdoAgrupar;pdoAgrupar=function(...a){vezes.push(a[0].length);return era.apply(this,a);};return ()=>[...vezes];},desenhar:()=>pdoDesenhar(),filtrar:()=>{pdoMudou();return pdoVistas().length;}};`);
 w.finLancarAbrir=()=>{};
 await settle(20);
 const e={dom,w,d,f,blobs,downloads,p:w.__pdo};
 e.entrar=async()=>{d.querySelector('[data-pv-subaba="devolucao"]').click();await settle();};
 e.headers=()=>[...d.querySelectorAll('table[data-pdo-grid] thead th:not(.pv-resto):not(.pv-pick)')].map(th=>th.textContent.trim());
 e.linhas=()=>[...d.querySelectorAll('tr[data-pdo-linha]')].map(tr=>tr.dataset.pdoLinha);
 e.row=id=>d.querySelector(`tr[data-pdo-linha="${id}"]`);
 e.cell=(id,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return [...e.row(id).querySelectorAll('td:not(.pv-pick):not(.pv-resto)')][i];};
 e.texto=(id,label)=>e.cell(id,label).textContent.trim();
 e.contagem=()=>d.querySelector('[data-pdo-contagem]').textContent.replace('×','').trim();
 e.pagina=()=>d.querySelector('.pv-pager span').textContent;
 e.menu=key=>{d.querySelector(`[data-pdo-menu="${key}"]`).click();return d.querySelector(`[data-pdo-menu-box="${key}"]`);};
 e.change=(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
 e.botao=key=>d.querySelector(`[data-pdo-menu="${key}"]`);
 e.visao=k=>{const box=d.querySelector('[data-pdo-menu-box="visao"]')||e.menu('visao');e.change(box.querySelector(`[data-pdo-visao="${k}"]`),true);d.body.click();};
 e.pick=id=>e.row(id).querySelector('.pv-pick input');
 e.css=el=>w.getComputedStyle(el);
 return e;
}
async function planilha(blob){
 const xml=/<sheetData>([\s\S]*?)<\/sheetData>/.exec(Buffer.from(await blob.arrayBuffer()).toString('utf8'))[1];
 return [...xml.matchAll(/<row r="(\d+)">([\s\S]*?)<\/row>/g)].map(([,,linha])=>{
  const out=[];
  for(const [,ref,attrs,corpo] of linha.matchAll(/<c r="([A-Z]+)\d+"([^>]*)>([\s\S]*?)<\/c>/g)){
   const col=[...ref].reduce((n,c)=>n*26+c.charCodeAt(0)-64,0)-1;
   out[col]=attrs.includes('inlineStr')?/<t[^>]*>([\s\S]*?)<\/t>/.exec(corpo)[1].replace(/&amp;/g,'&'):Number(/<v>([^<]*)<\/v>/.exec(corpo)[1]);
  }
  return Array.from(out);
 });
}
// Muitos pedidos de 2 peças cada (para as páginas e a lista grande).
const muitos=(pedidos,pecas=2)=>Array.from({length:pedidos*pecas},(_,n)=>{const p=Math.floor(n/pecas),dia=String(1+(p%28)).padStart(2,'0');return devolvida(`n${n}`,{pedido_bling:String(400000+p),bling_id:22000000000+p,pedido_marketplace:`2000${String(p).padStart(5,'0')}`,plataforma:p%3?'ML':'Shopee',plataforma_codigo:p%3?'ml':'shopee',conta:`Conta ${p%40}`,equipe:`Equipe ${1+p%3}`,centro_custo:n%2?'Mala':'Celular',descricao:`Produto ${n%300}`,codigo:`dg${n%300}`,custo:n%7,data_pedido:`2026-10-${dia}`,data_devolucao:`2026-11-${dia}T${String(n%24).padStart(2,'0')}:00:00-03:00`});});

test('M-1004 item 1: a ordem caixinha | Pedido marketplace | Plataforma | Descrição | Código | Equipe | Centro de custo | Custo | Data | Financeiro; o símbolo ou a bolinha da plataforma com a dica; vazio é "—"',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 assert.deepEqual(e.headers(),CABECA);
 const plat=id=>e.cell(id,'Plataforma');
 // ML, Shopee e TikTok: o símbolo da Pedidos (o mesmo pvPlataformaMarca), com a dica do nome.
 assert.ok(plat('d802').querySelector('.store-mark'),'símbolo do ML');assert.equal(plat('d802').title,'ML');assert.ok(plat('d802').classList.contains('pv-plataforma'));
 assert.ok(plat('d8031').querySelector('.store-mark'));assert.equal(plat('d8031').title,'Shopee');
 assert.ok(plat('d804').querySelector('.store-mark'));assert.equal(plat('d804').title,'TikTok');
 // Sem símbolo: a bolinha com a inicial.
 const bolinha=plat('d950').querySelector('.pv-plataforma-inicial');
 assert.equal(bolinha.textContent,'L');assert.equal(bolinha.getAttribute('aria-label'),'Loja Própria');assert.equal(plat('d950').title,'Loja Própria');
 // Sem plataforma, sem equipe, sem centro: "—".
 assert.deepEqual(['Plataforma','Equipe','Centro de custo'].map(c=>e.texto('d806',c)),['—','—','—']);assert.equal(plat('d806').title,'');
 assert.deepEqual(['Equipe','Centro de custo'].map(c=>e.texto('d802',c)),['Equipe 1','Celular']);
 assert.equal(e.texto('d950','Equipe'),'Equipe 1 · Equipe 2');assert.equal(e.cell('d950','Equipe').title,'Equipe 1 · Equipe 2');
 assert.equal(e.texto('d805','Equipe'),'—');assert.equal(e.texto('d805','Centro de custo'),'Eletro');
 // Larguras: Plataforma 84 centralizada, Equipe 120, Centro de custo 130.
 const col=k=>d.querySelector(`col[data-pdo-col="${k}"]`);
 assert.deepEqual(['plataforma','equipe','centro_custo'].map(k=>e.css(col(k)).width),['84px','120px','130px']);
 assert.equal(e.css(plat('d802')).textAlign,'center');assert.equal(e.css(d.querySelector('th[data-column="plataforma"]')).textAlign,'center');
 // Expandida: uma linha por peça, sem chip.
 assert.equal(e.linhas().length,18);assert.equal(d.querySelector('.pdo-mais'),null);
});

test('M-1004 item 1: o Layout esconde, mostra e guarda as três; a ordem guardada antes delas as recebe no lugar; o Excel leva as três (a Plataforma pelo nome)',async()=>{
 const e=await setup();await e.entrar();
 const box=e.menu('layout');
 assert.deepEqual([...box.querySelectorAll('.p2-layout-row')].map(r=>r.textContent.trim()),CABECA.slice(1));
 assert.deepEqual(['plataforma','equipe','centro_custo'].map(k=>box.querySelector(`[data-pdo-coluna="${k}"]`).checked),[true,true,true],'começam marcadas');
 e.change(box.querySelector('[data-pdo-coluna="equipe"]'),false);
 assert.deepEqual(e.headers(),CABECA.filter(c=>c!=='Equipe'));
 assert.equal(JSON.parse(e.w.localStorage.getItem('erp.pedidos2.devolucoes.colunas')).equipe,false);
 e.d.body.click();e.d.querySelector('[data-pdo-excel]').click();
 let linhas=await planilha(e.blobs[0]);
 assert.deepEqual(linhas[0],CABECA.filter(c=>c!=='Equipe'));
 assert.deepEqual(linhas[1].slice(0,5),['2000010000000802','ML','Uranyx F105 12.64 - Preto','dg010','Celular']);
 const g=await setup({guardado:{'erp.pedidos2.devolucoes.colunas':JSON.stringify({equipe:false,centro_custo:false}),'erp.pedidos2.devolucoes.colunas_ordem':JSON.stringify(['financeiro','custo','data','codigo','descricao'])}});await g.entrar();
 assert.deepEqual(g.headers(),['Pedido marketplace','Plataforma','Financeiro','Custo','Data','Código','Descrição'],'guardado: escondidas continuam escondidas; a Plataforma entra no começo');
 g.change(g.menu('layout').querySelector('[data-pdo-coluna="equipe"]'),true);g.change(g.d.querySelector('[data-pdo-coluna="centro_custo"]'),true);
 assert.deepEqual(g.headers(),['Pedido marketplace','Plataforma','Financeiro','Custo','Data','Código','Equipe','Centro de custo','Descrição'],'Equipe e Centro logo depois do Código, como na fábrica');
 g.d.body.click();g.d.querySelector('[data-pdo-excel]').click();
 linhas=await planilha(g.blobs[0]);
 const d950=linhas.find(l=>l[0]==='LP000000950');
 assert.deepEqual(d950,['LP000000950','Loja Própria',undefined,0,'10/11/2026 10:00','uaf900','Equipe 1 · Equipe 2','Eletro','Liquidificador Falso']);
});

test('M-1004 item 2: o botão Visualização entre Data e Layout, sem realce; o menu com o título e as duas bolinhas; trocar volta à página 1 e fica guardado (lembra ao recarregar; outro valor = Expandida)',async()=>{
 const e=await setup({devolucoes:muitos(120)}),d=e.d;await e.entrar();
 assert.deepEqual([...d.querySelectorAll('#pdo-bar .catalog-bar-button')].map(b=>b.textContent.trim()).slice(0,5),['Plataforma','Contas','Data','Visualização: Expandida','Layout']);
 assert.equal(e.botao('visao').classList.contains('is-filtered'),false);assert.equal(e.botao('visao').getAttribute('aria-haspopup'),'true');
 const box=e.menu('visao');
 assert.equal(box.querySelector('.catalog-bar-menu-title').textContent,'Visualização');
 assert.deepEqual([...box.querySelectorAll('[data-pdo-visao]')].map(r=>[r.type,r.name,r.checked,r.parentElement.textContent]),[['radio','pdo-visao',true,'Expandidauma linha por peça'],['radio','pdo-visao',false,'Só o pedido principaluma linha por pedido']]);
 assert.deepEqual([...box.querySelectorAll('.pdo-visao-dica')].map(s=>e.css(s).color),['rgb(107, 114, 128)','rgb(107, 114, 128)'],'a explicação em cinza');
 e.d.body.click();
 // Na página 3, trocar volta à 1.
 d.querySelector('[data-pdo-pagina="1"]').click();d.querySelector('[data-pdo-pagina="1"]').click();
 assert.equal(e.pagina(),'101–150 de 240');
 e.visao('pedido');
 assert.equal(e.botao('visao').textContent.trim(),'Visualização: Pedido principal');assert.equal(e.botao('visao').classList.contains('is-filtered'),false);
 assert.equal(e.pagina(),'1–50 de 120','páginas de 50 pedidos');assert.equal(e.linhas().length,50);
 assert.equal(e.contagem(),'120 pedidos · 240 peças · 0 selecionados','o contador é o mesmo');
 assert.equal(e.w.localStorage.getItem(VISAO),'pedido');
 d.querySelector('[data-pdo-pagina="1"]').click();assert.equal(e.pagina(),'51–100 de 120');
 // Lembra ao recarregar.
 const g=await setup({guardado:{[VISAO]:'pedido'}});await g.entrar();
 assert.equal(g.botao('visao').textContent.trim(),'Visualização: Pedido principal');assert.equal(g.linhas().length,9);
 g.visao('pecas');assert.equal(g.w.localStorage.getItem(VISAO),'pecas');assert.equal(g.linhas().length,18);
 const h=await setup({guardado:{[VISAO]:'qualquer'}});await h.entrar();
 assert.equal(h.botao('visao').textContent.trim(),'Visualização: Expandida');assert.equal(h.linhas().length,18);
});

test('M-1004 item 3: o pedido principal — a peça de maior custo com "+N peças" e "+N", a soma, os centros sem repetir, a data mais nova; no empate a 1ª; o mesmo número com outro bling_id é outro pedido',async()=>{
 const e=await setup({guardado:{[VISAO]:'pedido'}}),d=e.d;await e.entrar();
 assert.deepEqual(e.linhas(),['d802','d8031','d8011','d804','d805','d902','d806','d950','d960'],'na ordem da lista: o pedido onde está a devolução mais nova dele');
 assert.equal(e.contagem(),'9 pedidos · 18 peças · 0 selecionados');assert.equal(e.pagina(),'1–9 de 9');
 // 313801: 860 + 20 + 5 = 885; a principal é a de 860.
 assert.equal(e.cell('d8011','Descrição').querySelector('.pv-linha').textContent,'Uranyx S7 32.256');
 assert.equal(e.cell('d8011','Descrição').querySelector('.pdo-mais').textContent,'+2 peças');
 assert.equal(e.texto('d8011','Código'),'dg070+2');assert.equal(e.cell('d8011','Código').querySelector('.pdo-mais').textContent,'+2');
 assert.equal(e.cell('d8011','Código').title,'dg070, a001, a009','a dica com todos os códigos');
 assert.equal(e.texto('d8011','Custo'),'885,00');assert.equal(e.cell('d8011','Custo').title,'Soma do custo das 3 peças');
 assert.equal(e.texto('d8011','Centro de custo'),'Celular · Mala','sem repetir, A–Z');
 assert.deepEqual(['Plataforma','Equipe','Data'].map(c=>e.cell('d8011',c).title||e.texto('d8011',c)),['Shopee','Equipe 2','12/12/2026 19:16']);
 // 313803: 6 × 100, empate: a 1ª da lista; 600,00; "+5 peças".
 assert.equal(e.cell('d8031','Descrição').querySelector('.pv-linha').textContent,'Mala Lisa M2 tamanho 20 - Preto');
 assert.equal(e.cell('d8031','Descrição').querySelector('.pdo-mais').textContent,'+5 peças');
 assert.deepEqual(['Código','Custo','Centro de custo'].map(c=>e.texto('d8031',c)),['b030.18+5','600,00','Mala']);
 // 313802 em dois anos (bling_id diferentes): duas linhas, sem chip.
 assert.equal(e.row('d802').querySelector('.pdo-mais'),null);assert.equal(e.row('d902').querySelector('.pdo-mais'),null);
 assert.equal(e.texto('d902','Custo'),'470,00');
 // 313950: 0 e sem custo → a principal é a de 0 (sem custo é a menor), a soma é 0,00; "+1 peça"; a data é a mais nova.
 assert.equal(e.cell('d950','Descrição').querySelector('.pdo-mais').textContent,'+1 peça');
 assert.deepEqual(['Código','Custo','Data'].map(c=>e.texto('d950',c)),['uaf900+1','0,00','10/11/2026 10:00']);
 assert.equal(e.cell('d950','Custo').title,'Soma do custo de 1 das 2 peças (a outra está sem custo)');
 // 313960: nenhuma com custo → "—"; a principal é a 1ª.
 assert.equal(e.cell('d960','Descrição').querySelector('.pv-linha').textContent,'Sem custo A');assert.equal(e.texto('d960','Custo'),'—');
 assert.equal(e.texto('d960','Centro de custo'),'—','nenhum centro: "—"');
 // O chip nunca na célula do número.
 assert.equal(d.querySelector('td.pv-numero .pdo-mais'),null);
 // A data é a mais nova mesmo com a principal mais velha: a de maior custo do 313970 é a de ontem.
 const g=await setup({guardado:{[VISAO]:'pedido'},devolucoes:[
  devolvida('v1',{pedido_bling:'313970',bling_id:25000000970,pedido_marketplace:'X970',descricao:'Barata nova',codigo:'a1',custo:10,data_devolucao:'2026-12-15T09:00:00-03:00'}),
  devolvida('v2',{pedido_bling:'313970',bling_id:25000000970,pedido_marketplace:'X970',descricao:'Cara velha',codigo:'b2',custo:90,data_devolucao:'2026-12-14T08:00:00-03:00'}),
 ]});await g.entrar();
 assert.deepEqual(g.linhas(),['v2']);assert.deepEqual(['Custo','Data'].map(c=>g.texto('v2',c)),['100,00','15/12/2026 09:00']);
});

test('M-1004 item 3: a busca e os filtros agrupam só as peças que passaram; o Financeiro da principal marca o pedido',async()=>{
 const e=await setup({guardado:{[VISAO]:'pedido'}}),d=e.d;await e.entrar();
 const caixa=d.querySelector('[data-pdo-busca]');caixa.value='a001';caixa.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));await settle();
 assert.deepEqual(e.linhas(),['d8012']);assert.equal(e.row('d8012').querySelector('.pdo-mais'),null);assert.equal(e.texto('d8012','Custo'),'20,00');
 caixa.value='';caixa.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));await settle();
 // Financeiro: a caixinha da linha (a da principal) marca o pedido 313803.
 e.change(d.querySelector('[data-pdo-fin="d8031"]'),true);
 assert.equal(d.querySelector('[data-pdo-financeiro]').textContent,'Financeiro (1)');
 e.visao('pecas');assert.deepEqual(['d8031','d8036'].map(id=>d.querySelector(`[data-pdo-fin="${id}"]`).checked),[true,true]);
});

test('M-1004 item 3: no pedido principal, lançado o Financeiro, a data aparece na linha do pedido na hora (antes da leitura nova)',async()=>{
 const e=await setup({guardado:{[VISAO]:'pedido'}}),d=e.d;await e.entrar();
 let janela=null;e.w.finLancarAbrir=o=>{janela=o;};
 e.change(d.querySelector('[data-pdo-fin="d8031"]'),true);d.querySelector('[data-pdo-financeiro]').click();
 assert.ok(janela,'a janela do Financeiro abriu');
 e.f.hold(ROTA);
 janela.aoLancar({conta_id:'c1',lancado_em:'2026-12-14T15:00:00-03:00',total:12,linhas:1});
 assert.equal(e.texto('d8031','Financeiro'),'14/12');assert.equal(d.querySelector('[data-pdo-fin="d8031"]'),null);
 assert.equal(e.linhas().length,9,'a lista continua com os 9 pedidos');
 e.f.release(ROTA);await settle();
});

test('M-1004 item 3: a soma do custo do pedido fica em centavos (155,10 + 90,20 = 245,30 no Excel, sem resto)',async()=>{
 const e=await setup({guardado:{[VISAO]:'pedido'},devolucoes:[
  devolvida('s1',{pedido_bling:'313980',bling_id:25000000980,pedido_marketplace:'X980',descricao:'Mala A',codigo:'b1',custo:155.1,data_devolucao:'2026-12-15T09:00:00-03:00'}),
  devolvida('s2',{pedido_bling:'313980',bling_id:25000000980,pedido_marketplace:'X980',descricao:'Mala B',codigo:'b2',custo:90.2,data_devolucao:'2026-12-15T08:00:00-03:00'}),
 ]}),d=e.d;await e.entrar();
 assert.equal(e.texto('s1','Custo'),'245,30');
 d.querySelector('[data-pdo-excel]').click();
 const linhas=await planilha(e.blobs[0]);assert.equal(linhas[1][6],245.3);
});

test('M-1004 item 3: a caixinha do pedido marca e desmarca todas as peças dele; a do alto, as dos pedidos da página; o contador conta peças',async()=>{
 const e=await setup({guardado:{[VISAO]:'pedido'}}),d=e.d;await e.entrar();
 e.change(e.pick('d8011'),true);
 assert.equal(e.contagem(),'9 pedidos · 18 peças · 3 selecionados');assert.equal(e.pick('d8011').checked,true);
 assert.equal(e.pick('d8011').getAttribute('aria-label'),'Marcar para o Excel as peças do pedido 261202TESTE801');
 e.visao('pecas');assert.deepEqual(['d8011','d8012','d8013'].map(id=>e.pick(id).checked),[true,true,true]);
 // Uma peça desmarcada: o pedido não está todo marcado.
 e.change(e.pick('d8013'),false);e.visao('pedido');assert.equal(e.pick('d8011').checked,false);
 e.change(e.pick('d8011'),true);assert.equal(e.contagem().split(' · ')[2],'3 selecionados');
 e.change(e.pick('d8011'),false);assert.equal(e.contagem().split(' · ')[2],'0 selecionados');
 const todos=()=>d.querySelector('[data-pdo-pick-todos]');
 e.change(todos(),true);assert.equal(e.contagem().split(' · ')[2],'18 selecionados');assert.equal(todos().checked,true);
 assert.equal(todos().getAttribute('aria-label'),'Marcar para o Excel as peças dos pedidos desta página');
 e.change(todos(),false);assert.equal(e.contagem().split(' · ')[2],'0 selecionados');
});

test('M-1004 item 3: o Excel no pedido principal tem uma linha por pedido, como a tela (os marcados agrupados também); na Expandida, uma por peça',async()=>{
 const e=await setup({guardado:{[VISAO]:'pedido'}}),d=e.d;await e.entrar();
 d.querySelector('[data-pdo-excel]').click();
 let linhas=await planilha(e.blobs[0]);
 assert.deepEqual(linhas[0],CABECA);assert.equal(linhas.length,10,'9 pedidos');
 assert.deepEqual(linhas.find(l=>l[0]==='261202TESTE801'),['261202TESTE801','Shopee','Uranyx S7 32.256 +2 peças','dg070 +2','Equipe 2','Celular · Mala',885,'12/12/2026 19:16']);
 assert.deepEqual(linhas.find(l=>l[0]==='261124TESTE803').slice(2,7),['Mala Lisa M2 tamanho 20 - Preto +5 peças','b030.18 +5','Equipe 2','Mala',600]);
 assert.equal(linhas.filter(l=>l[0]==='2000010000000802'||l[0]==='2000010000000902').length,2);
 // Marcados: só as peças marcadas, agrupadas (o 313801 com 2 das 3 peças).
 e.visao('pecas');e.change(e.pick('d8011'),true);e.change(e.pick('d8012'),true);e.change(e.pick('d804'),true);e.visao('pedido');
 d.querySelector('[data-pdo-excel]').click();
 linhas=await planilha(e.blobs[1]);
 assert.deepEqual(linhas.slice(1).map(l=>[l[0],l[2],l[3],l[6]]),[['261202TESTE801','Uranyx S7 32.256 +1 peça','dg070 +1',880],['587000000000804','Uranyx Note 13','dg107',980]]);
 // Na Expandida, as peças de sempre.
 e.visao('pecas');d.querySelector('[data-pdo-picks-limpar]').click();d.querySelector('[data-pdo-excel]').click();
 linhas=await planilha(e.blobs[2]);assert.equal(linhas.length,19);
});

test('M-1004 item 4: o copiar fica um embaixo do outro nos dois modos (--pv-num-l pela maior número da página) e o chip nunca entra na célula do número',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 const grid=()=>d.querySelector('table[data-pdo-grid]');
 const maior=()=>Math.max(...[...grid().querySelectorAll('tbody .pv-num')].map(x=>7*x.textContent.length));
 assert.equal(grid().style.getPropertyValue('--pv-num-l'),`${maior()}px`);
 e.visao('pedido');
 assert.equal(grid().style.getPropertyValue('--pv-num-l'),`${maior()}px`);assert.equal(d.querySelector('td.pv-numero .pdo-mais'),null);
 assert.ok(e.row('d8011').querySelector('td.pv-numero [data-copy="261202TESTE801"]'));
});

test('M-1004: a thatcher (Pedidos de consulta, grupo com Devoluções) tem as três colunas e o pedido principal, sem o Financeiro; a tela não corta nada',async()=>{
 const e=await setup({me:THATCHER,administrador:false});await e.entrar();
 assert.deepEqual(e.headers(),CABECA.slice(0,-1));assert.equal(e.linhas().length,18);
 e.visao('pedido');assert.equal(e.linhas().length,9);assert.equal(e.texto('d8011','Centro de custo'),'Celular · Mala');
 assert.equal(e.d.querySelector('[data-pdo-fin]'),null);
});

test('M-1004: 4 mil peças — o pedido principal é montado uma vez por filtro, leitura ou troca, nunca a cada desenho',async()=>{
 const e=await setup({devolucoes:muitos(2000),guardado:{[VISAO]:'pedido'}}),d=e.d;
 const lidas=e.p.agrupar(),vezes=()=>plain(lidas()); // plain: o array vem da janela do jsdom
 await e.entrar();await settle(20);
 assert.equal(e.contagem(),'2.000 pedidos · 4.000 peças · 0 selecionados');assert.equal(e.pagina(),'1–50 de 2.000');assert.equal(e.linhas().length,50);
 // Uma vez com a lista vazia (o "Carregando…") e uma com a lista lida.
 assert.deepEqual(vezes(),[0,4000]);
 // Desenhar, trocar de página, abrir e fechar menus e marcar não agrupam de novo.
 e.p.desenhar();d.querySelector('[data-pdo-pagina="1"]').click();e.menu('layout');d.body.click();e.change(e.pick(e.linhas()[0]),true);
 assert.deepEqual(vezes(),[0,4000]);
 // Um filtro, sim (uma vez, só as peças que passaram).
 const box=e.menu('plataforma');e.change(box.querySelector('[value="Shopee"]'),true);d.body.click();
 assert.deepEqual(vezes(),[0,4000,1334]);
 const t0=performance.now();for(let n=0;n<20;n++)e.p.filtrar();const cada=(performance.now()-t0)/20;
 assert.ok(cada<60,`filtrar e agrupar 4 mil peças: ${cada.toFixed(1)} ms`);
});
