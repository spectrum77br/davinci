// 17/12/2026 (Eduardo: a thatcher "tem que achar pelo nome", "e a devolução também"): a caixa de busca da subaba
// Pedidos › Devolução, com as telas de verdade (os arquivos na ordem do index.html) num navegador de mentira (jsdom), no
// molde do pedidos2-devolucoes-m868.cjs. A lista vem do DaVinci (GET /api/pedidos-venda/devolucoes, dublê em
// pedidos2_dubles.cjs) já na cerca da pessoa e, desde hoje, com o `cliente` de cada peça (o nome do cliente do pedido),
// que é SÓ para a busca: não é coluna e não vai no Excel. O servidor: tests/test_pedidos_devolucao_busca_nome.py.
// Aqui: a caixa à esquerda da barra; o nome com acento, em maiúsculas e por pedaço; o número do marketplace e o do sistema;
// o código e a descrição; os 250 ms; o Enter; a página volta para a 1; a busca ignora os filtros da barra (que ficam
// ligados) com a nota cinza quando veio peça de fora; apagar devolve os filtros; o Excel e as marcas seguem a lista à vista;
// e o grupo (a thatcher), que busca só dentro do que o DaVinci mandou. Tudo inventado (nomes, números, contas).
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
const dormir=ms=>new Promise(r=>setTimeout(r,ms));
const {fake,devolvida,plain}=require('./pedidos2_dubles.cjs');
const ROTA='/api/pedidos-venda/devolucoes';
const FORA='Busca em todas as devoluções, fora dos filtros.';

// O pedido 314001 tem duas peças (o celular e a capa); o 314002 é da Shopee; o 314003 do TikTok; o 314004 sem nome do
// cliente. Mais 60 peças de lote (o 3150NN), para haver página 2.
const PEDIDO=(numero,o)=>({pedido_bling:numero,bling_id:26000000000+Number(numero),...o});
const P1=PEDIDO('314001',{pedido_marketplace:'2000011111114001',plataforma:'ML',conta:'ML Conta Teste',cliente:'Édna Conceição Fictícia',data_pedido:'2026-12-10',data_devolucao:'2026-12-16T10:00:00-03:00'});
const P2=PEDIDO('314002',{pedido_marketplace:'251217ABCDEF02',plataforma:'Shopee',conta:'Shopee Conta Teste',cliente:'JOÃO  BRANDÃO\u00a0TESTE',data_pedido:'2026-12-08',data_devolucao:'2026-12-15T09:00:00-03:00'});
const P3=PEDIDO('314003',{pedido_marketplace:'587000000000777',plataforma:'TikTok',conta:'TikTok Conta Teste',cliente:'Marta Edmundo de Mentira',data_pedido:'2026-11-20',data_devolucao:'2026-12-01T08:00:00-03:00'});
const P4=PEDIDO('314004',{pedido_marketplace:'2000011111114004',plataforma:'ML',conta:'ML Conta Teste',cliente:null,data_pedido:'2026-12-02',data_devolucao:'2026-12-14T08:00:00-03:00'});
const LOTE=Array.from({length:60},(_,n)=>devolvida(`lote${n}`,{...PEDIDO(String(315000+n),{pedido_marketplace:`2000099999${String(n).padStart(6,'0')}`,plataforma:'ML',conta:'ML Lote Teste',cliente:`Cliente Lote Teste ${n}`,data_pedido:'2026-11-01',data_devolucao:`2026-11-${String(10+(n%15)).padStart(2,'0')}T12:00:00-03:00`}),descricao:'Carregador Lote Falso',codigo:'a050',custo:10}));
const ITENS=[
 devolvida('b1',{...P1,descricao:'Celular Falso X1 8.256 - Preto',codigo:'dg901',custo:800}),
 devolvida('b2',{...P1,descricao:'Capa Falsa X1',codigo:'a901',custo:5}),
 devolvida('b3',{...P2,descricao:'Mala Falsa P - Azul',codigo:'b030.18',custo:80}),
 devolvida('b4',{...P3,descricao:'Fone Falso Bluetooth',codigo:'f100',custo:30}),
 devolvida('b5',{...P4,descricao:'Carregador Falso Turbo',codigo:'a001',custo:20}),
 ...LOTE,
];
// A thatcher: usuária de grupo com a linha Devoluções; o Pedidos dela é o de consulta. A cerca de verdade (a equipe) é do
// servidor (tests/test_pedidos_devolucao_busca_nome.py); aqui, que a tela busca só no que veio, sem ler mais nada.
const THATCHER={id:'u-th',name:'thatcher',role:'user',status:'active',permissions:{erp_pedidos:{view:true},devolucoes:{view:true,edit:true}},stock_tags:['dv'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,erp_devolucao:true,colunas:{}};

async function setup(opts={}){
 const dom=new JSDOM(opts.me?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html,{url:'http://127.0.0.1:8765/erp?embed=1#orders/store',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const ok=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>plain(data)});
 const f=fake({devolucoes:ITENS,...opts,rotas:async x=>{
  if(x.u.pathname==='/api/auth/me'&&opts.me)return ok(200,opts.me);
  if(x.u.pathname==='/api/pedidos-consulta/lista')return ok(200,{items:[],total:0,opcoes:{plataformas:[],contas:[],equipes:[],situacoes:[],categorias:[],tags:[]}});
  if(x.u.pathname==='/api/financeiro/parceiros'||x.u.pathname==='/api/financeiro/agentes/fornecedor'||x.u.pathname==='/api/financeiro/agentes')return ok(200,x.f.fornecedores); // M-1104: a lista dos parceiros
  return opts.rotas?.(x);
 }});
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 if(!w.HTMLDialogElement.prototype.showModal){w.HTMLDialogElement.prototype.showModal=function(){this.open=true;};w.HTMLDialogElement.prototype.close=function(){this.open=false;this.dispatchEvent(new w.Event('close'));};}
 const blobs=[],downloads=[];w.URL.createObjectURL=b=>{blobs.push(b);return 'blob:x';};w.URL.revokeObjectURL=()=>{};
 w.HTMLAnchorElement.prototype.click=function(){downloads.push(this.download);};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(codigo);
 w.finLancarAbrir=()=>{};
 await settle(20);
 const e={dom,w,d,f,blobs,downloads};
 e.calls=(p,m)=>f.calls.filter(c=>c.path===p&&(!m||c.method===m));
 e.entrar=async()=>{d.querySelector('[data-pv-subaba="devolucao"]').click();await settle();};
 e.caixa=()=>d.querySelector('[data-pdo-busca]');
 e.linhas=()=>[...d.querySelectorAll('tr[data-pdo-linha]')].map(tr=>tr.dataset.pdoLinha);
 e.contagem=()=>d.querySelector('[data-pdo-contagem]').textContent.replace('×','').trim();
 e.pagina=()=>d.querySelector('.pv-pager span').textContent;
 e.nota=()=>d.querySelector('[data-pdo-fora]')?.textContent??null;
 e.vazio=()=>d.querySelector('tr.pv-vazio')?.textContent??null;
 // Digita como a pessoa: o `input` a cada tecla; a busca vale 250 ms depois.
 e.digitar=(texto,el=e.caixa())=>{el.focus();el.value=texto;el.dispatchEvent(new w.Event('input',{bubbles:true}));};
 e.buscar=async texto=>{e.digitar(texto);await dormir(300);await settle(2);};
 e.enter=el=>el.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));
 e.change=(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
 e.menu=key=>{d.querySelector(`[data-pdo-menu="${key}"]`).click();return d.querySelector(`[data-pdo-menu-box="${key}"]`);};
 e.filtrar=(key,valor)=>{const box=e.menu(key);e.change(box.querySelector(`[data-pdo-opcao="${key}"][value="${valor}"]`),true);d.body.click();};
 e.botao=key=>d.querySelector(`[data-pdo-menu="${key}"]`);
 return e;
}
async function planilha(blob){
 const xml=/<sheetData>([\s\S]*?)<\/sheetData>/.exec(Buffer.from(await blob.arrayBuffer()).toString('utf8'))[1];
 return [...xml.matchAll(/<row r="(\d+)">([\s\S]*?)<\/row>/g)].map(([,,linha])=>{
  const out=[];
  for(const [,ref,attrs,corpo] of linha.matchAll(/<c r="([A-Z]+)\d+"([^>]*)>([\s\S]*?)<\/c>/g)){
   const col=[...ref].reduce((n,c)=>n*26+c.charCodeAt(0)-64,0)-1;
   out[col]=attrs.includes('inlineStr')?/<t[^>]*>([\s\S]*?)<\/t>/.exec(corpo)[1]:Number(/<v>([^<]*)<\/v>/.exec(corpo)[1]);
  }
  return Array.from(out);
 });
}

test('a caixa de busca fica à esquerda da barra, no molde da Pedidos, e o nome do cliente nunca aparece na tela',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 const barra=d.querySelector('#pdo-bar');
 assert.ok(barra.firstElementChild.matches('label.catalog-bar-search'),'a caixa é a 1ª da barra');
 const caixa=e.caixa();
 assert.equal(caixa.placeholder,'Buscar por número ou nome...');
 assert.equal(caixa.getAttribute('aria-label'),'Buscar por número ou nome');
 // M-1047 (Prévia 185): a dica com a plataforma primeiro, sem "no sistema" (a busca segue achando os dois números).
 assert.equal(caixa.title,'Número do pedido na plataforma (aceita também o número antigo), cliente, código ou produto');
 assert.equal(caixa.getAttribute('maxlength'),'300');assert.equal(caixa.value,'');
 // Os botões de antes continuam, na mesma ordem, depois dela.
 assert.deepEqual([...barra.querySelectorAll('.catalog-bar-button')].map(b=>b.textContent.trim()),['Plataforma','Contas','Data','Visualização: Expandida','Layout','Excel','Atualizar','Financeiro']);
 // A pv-bar põe a caixa na mesma largura da Pedidos (o CSS de verdade).
 const css=e.w.getComputedStyle(caixa.closest('label'));assert.equal(css.maxWidth,'384px');assert.equal(css.minWidth,'200px');
 // Sem coluna nova e sem o nome em parte nenhuma da tela (nem dica).
 assert.deepEqual([...d.querySelectorAll('table[data-pdo-grid] thead th:not(.pv-resto):not(.pv-pick)')].map(th=>th.textContent.trim()),['Pedido marketplace','Plataforma','Descrição','Código','Equipe','Centro de custo','Custo','Data','Financeiro']);
 const tudo=d.querySelector('[data-pv-devolucoes]').outerHTML;
 for(const nome of ['Édna','Conceição','BRANDÃO','Edmundo','Cliente Lote'])assert.ok(!tudo.includes(nome),'o nome não aparece: '+nome);
 assert.equal(e.contagem(),'64 pedidos · 65 peças · 0 selecionados');assert.equal(e.pagina(),'1–50 de 65');
});

test('acha pelo nome do cliente sem acento, em maiúsculas e por pedaço; pelo número do marketplace e do sistema; pelo código e pela descrição',async()=>{
 const e=await setup();await e.entrar();
 const casos=[
  ['edna conceicao',['b1','b2']],       // sem acento acha o nome com acento (as duas peças do pedido)
  ['ÉDNA',['b1','b2']],                 // maiúscula com acento
  ['conceição',['b1','b2']],            // o pedaço do meio, com acento
  ['edn',['b1','b2']],                  // o começo do nome
  ['joao',['b3']],['brandão teste',['b3']],['Brandao',['b3']],
  ['joão brandão teste',['b3']],        // o nome veio com dois espaços e um espaço especial: um espaço só acha
  ['joão   brandão',['b3']],            // e espaços a mais no que foi digitado também
  ['edmundo',['b4']],                   // o sobrenome
  ['ed',['b1','b2','b4']],              // pedaço curto: os dois que têm "ed" no nome (e nada da descrição)
  ['  marta  ',['b4']],                 // espaço em volta não conta
  ['251217abcdef02',['b3']],            // o nº do marketplace, em minúsculas
  ['251217ABC',['b3']],                 // pedaço do nº do marketplace
  ['2000011111114004',['b5']],          // o do pedido sem nome do cliente
  ['314003',['b4']],                    // o nº do sistema (o do marketplace dele não o contém)
  ['314001',['b1','b2']],
  ['b030.18',['b3']],['A901',['b2']],   // o código
  ['mala falsa',['b3']],['fone falso',['b4']],  // a descrição
  ['ninguem com este nome',[]],
 ];
 for(const [texto,esperado] of casos){
  await e.buscar(texto);
  assert.deepEqual(e.linhas(),esperado,`busca "${texto}"`);
 }
 assert.equal(e.vazio(),'Nenhuma devolução com esta busca.');
 assert.equal(e.contagem(),'0 pedidos · 0 peças · 0 selecionados');
 // A busca não pergunta nada ao DaVinci: procura na lista que já veio.
 assert.equal(e.calls(ROTA).length,1);
 // Apagar o texto: a lista inteira de novo.
 await e.buscar('');
 assert.equal(e.linhas().length,50);assert.equal(e.pagina(),'1–50 de 65');assert.equal(e.vazio(),null);
});

test('250 ms depois da última tecla (antes disso a lista não muda); o Enter vale na hora; o cursor fica na caixa; um desenho no meio não apaga o que foi digitado',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 e.digitar('jo');await dormir(100);
 assert.equal(e.linhas().length,50,'100 ms depois: ainda a lista inteira');
 e.digitar('joa');await dormir(150);
 assert.equal(e.linhas().length,50,'a nova tecla recomeça a espera');
 await dormir(150);await settle(2);
 assert.deepEqual(e.linhas(),['b3']);
 assert.equal(d.activeElement,e.caixa(),'o cursor continua na caixa');assert.equal(e.caixa().value,'joa');
 // Enter: na hora, sem esperar.
 e.digitar('edmundo');e.enter(e.caixa());await settle(2);
 assert.deepEqual(e.linhas(),['b4']);
 // Digitou e, antes dos 250 ms, a barra foi desenhada de novo (abrir o Layout): o texto continua na caixa e vale depois.
 e.digitar('mala');e.menu('layout');
 assert.equal(e.caixa().value,'mala');
 await dormir(300);await settle(2);
 assert.deepEqual(e.linhas(),['b3']);
 // Digitou e, antes dos 250 ms, a lista relida chegou (o Atualizar redesenha a tela inteira duas vezes): o texto, o cursor
 // e a posição dele continuam na caixa, e a busca vale depois.
 d.body.click();e.digitar('fone fal');e.caixa().setSelectionRange(4,4);
 d.querySelector('[data-pdo-atualizar]').click();await settle(20);
 assert.equal(e.calls(ROTA).length,2,'a lista foi relida');
 assert.equal(d.activeElement,e.caixa(),'o cursor continua na caixa');assert.equal(e.caixa().value,'fone fal');
 assert.equal(e.caixa().selectionStart,4,'no mesmo lugar do texto');
 await dormir(300);await settle(2);
 assert.deepEqual(e.linhas(),['b4']);
});

test('a página volta para a 1; a contagem, as marcas do Excel e o Excel seguem a lista à vista, sem o nome do cliente',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 d.querySelector('[data-pdo-pagina="1"]').click();await settle();
 assert.equal(e.pagina(),'51–65 de 65');
 await e.buscar('lote teste');
 assert.equal(e.pagina(),'1–50 de 60','a busca volta para a página 1');
 await e.buscar('cliente lote teste 5');  // 5, 50 a 59
 assert.equal(e.pagina(),'1–11 de 11');assert.equal(e.contagem(),'11 pedidos · 11 peças · 0 selecionados');
 // A caixinha do alto marca as peças da lista à vista.
 e.change(d.querySelector('[data-pdo-pick-todos]'),true);
 assert.equal(e.contagem(),'11 pedidos · 11 peças · 11 selecionados');
 d.querySelector('[data-pdo-picks-limpar]').click();await settle();
 // Sem marcadas, o Excel leva a lista da busca: só o pedido 314001, nas colunas do Layout, sem o nome do cliente.
 await e.buscar('édna');
 d.querySelector('[data-pdo-excel]').click();await settle();
 assert.equal(e.blobs.length,1);
 const linhas=await planilha(e.blobs[0]);
 assert.deepEqual(linhas,[
  ['Pedido marketplace','Plataforma','Descrição','Código','Equipe','Centro de custo','Custo','Data','Financeiro'],
  ['2000011111114001','ML','Celular Falso X1 8.256 - Preto','dg901',undefined,undefined,800,'16/12/2026 10:00'],
  ['2000011111114001','ML','Capa Falsa X1','a901',undefined,undefined,5,'16/12/2026 10:00'],
 ]);
 assert.ok(!JSON.stringify(linhas).includes('Conceição'),'o nome do cliente não vai no Excel');
 // Nada achado: o Excel diz que é a busca.
 await e.buscar('ninguem');
 d.querySelector('[data-pdo-excel]').click();await settle();
 assert.equal(e.blobs.length,1,'nada baixado');
 assert.match(d.body.textContent,/Nada para baixar: nenhuma devolução com esta busca\./);
});

test('regra do dono: o que ela digitou aparece — a busca ignora Plataforma, Contas e Data, os botões ficam ligados e a nota cinza avisa; apagar o texto devolve os filtros',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 e.filtrar('plataforma','ML');
 assert.equal(e.botao('plataforma').textContent.trim(),'Plataforma (1)');
 assert.equal(e.contagem(),'62 pedidos · 63 peças · 0 selecionados','só o ML');assert.equal(e.nota(),null);
 // O pedido da Shopee aparece com a busca, fora do filtro de Plataforma: a nota cinza.
 await e.buscar('joão');
 assert.deepEqual(e.linhas(),['b3']);assert.equal(e.nota(),FORA);
 assert.ok(e.botao('plataforma').classList.contains('is-filtered'),'o botão continua ligado');assert.equal(e.botao('plataforma').textContent.trim(),'Plataforma (1)');
 const nota=d.querySelector('[data-pdo-fora]');
 assert.ok(nota.classList.contains('pv-fora-do-filtro'));assert.equal(e.w.getComputedStyle(nota).color,'rgb(107, 114, 128)');
 assert.ok(nota.nextElementSibling.matches('.pv-split'),'a nota fica logo acima da lista, como na Pedidos');
 // Achou só o que passa nos filtros: sem nota.
 await e.buscar('edna');
 assert.deepEqual(e.linhas(),['b1','b2']);assert.equal(e.nota(),null);
 // Com a Conta e a Data também: a busca ainda acha tudo o que casa, e a nota volta.
 e.filtrar('conta','ML Conta Teste');
 e.menu('data');
 const de=d.querySelector('[data-pdo-data="de"]');de.value='2026-12-16';e.change(de);
 const ate=d.querySelector('[data-pdo-data="ate"]');ate.value='2026-12-16';e.change(ate);d.body.click();
 await e.buscar('ed');
 assert.deepEqual(e.linhas(),['b1','b2','b4'],'o 314003 (TikTok, de 01/12) entra pela busca');
 assert.equal(e.nota(),FORA);
 assert.ok(['plataforma','conta','data'].every(k=>e.botao(k).classList.contains('is-filtered')));
 // Mudar um filtro com a busca no meio: a busca continua valendo.
 e.filtrar('plataforma','TikTok');
 assert.deepEqual(e.linhas(),['b1','b2','b4']);
 // Apagou o texto: os filtros voltam (ML ou TikTok, a conta ML Conta Teste, só 16/12) e a nota sai.
 await e.buscar('');
 assert.deepEqual(e.linhas(),['b1','b2']);assert.equal(e.nota(),null);
 assert.equal(e.caixa().value,'');
});

test('a thatcher (grupo com a linha Devoluções): a mesma caixa, que busca só dentro da lista que o DaVinci mandou na cerca dela',async()=>{
 // A cerca é do servidor: aqui ele manda só os pedidos 314001 e 314002 (as lojas da equipe dela).
 const daCerca=ITENS.filter(i=>['b1','b2','b3'].includes(i.id));
 const e=await setup({me:THATCHER,devolucoes:daCerca,administrador:false});
 await e.entrar();
 assert.ok(e.caixa(),'a caixa existe para ela');
 assert.equal(e.caixa().placeholder,'Buscar por número ou nome...');
 assert.equal(e.contagem(),'2 pedidos · 3 peças · 0 selecionados');
 assert.equal(e.d.querySelector('[data-pdo-financeiro]'),null,'sem o Financeiro');
 await e.buscar('brandao');
 assert.deepEqual(e.linhas(),['b3']);
 // O pedido de fora da cerca dela não aparece pela busca (nem o nome, nem o número).
 await e.buscar('edmundo');assert.deepEqual(e.linhas(),[]);assert.equal(e.vazio(),'Nenhuma devolução com esta busca.');
 await e.buscar('314003');assert.deepEqual(e.linhas(),[]);
 // Filtro + busca, como o administrador.
 await e.buscar('');e.filtrar('plataforma','Shopee');assert.deepEqual(e.linhas(),['b3']);
 await e.buscar('édna');assert.deepEqual(e.linhas(),['b1','b2']);assert.equal(e.nota(),FORA);
 assert.equal(e.calls(ROTA).length,1,'a busca não lê de novo');
});

test('a busca continua depois do Atualizar e da volta à subaba, e a lista relida é buscada de novo',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 await e.buscar('joao');assert.deepEqual(e.linhas(),['b3']);
 // O DaVinci passou a mandar outra peça do mesmo cliente.
 e.f.devolucoes.push(devolvida('b6',{...P2,descricao:'Mala Falsa M - Azul',codigo:'b030.24',custo:120,data_devolucao:'2026-12-17T08:00:00-03:00'}));
 d.querySelector('[data-pdo-atualizar]').click();await settle(20);
 assert.deepEqual(e.linhas(),['b6','b3']);assert.equal(e.caixa().value,'joao');
 d.querySelector('[data-pv-subaba="pedidos"]').click();await settle();await e.entrar();
 assert.equal(e.caixa().value,'joao');assert.deepEqual(e.linhas(),['b6','b3']);
});
