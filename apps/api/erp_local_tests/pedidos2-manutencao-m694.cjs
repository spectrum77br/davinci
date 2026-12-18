// M-694 + M-703 (Prévia 130, Parte B, aprovada pelo dono em 09/12/2026, com a correção do mesmo dia; 10/12/2026):
// a subaba Manutenção da tela Pedidos do ERP, com as telas de verdade (os arquivos na ordem do index.html) num
// navegador de mentira (jsdom), como o pedidos2.cjs. A lista é a do DaVinci (GET /api/pedidos-venda/manutencao,
// dublê em pedidos2_dubles.cjs; a rota de verdade, o Código/Custo e a gravação: tests/test_pedido_manutencao.py).
// Aqui: a lista e a ordem; o Código sempre sem a tag de envio (linha simples e kit, sem dica de armazém) e o Custo
// (e sem o Estoque); o menu do Técnico com o nome fora do
// cadastro; o Serviço de vários com o valor e o máximo de cada um e o Valor = a soma, sem digitar (M-838); as
// larguras da M-703 e a rolagem para o lado (o que
// dá para medir no jsdom: a lista e a medida do maior nome são de mentira); o Excel; o Layout; o modo consulta.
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
// M-792 (11/12/2026): a porta da tela abre na subaba de ENTRADA (o Gerente; sem ele, a 1ª que a pessoa vê: aqui, o ERP
// aberto sozinho, a Manutenção). Os testes deste arquivo partem da subaba Pedidos, como se a pessoa tivesse clicado
// nela (a entrada tem os testes dela em pedidos2-subabas-reembolso-m693.cjs e gerente-m724.cjs).
const codeNaPedidos=code.replace("let pvSubaba=null;","let pvSubaba='pedidos';");
assert.notEqual(codeNaPedidos,code,'pedidos2.js: a subaba nasce null (ainda não decidida)');
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=10)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake,MANUTENCAO,plain}=require('./pedidos2_dubles.cjs');
const ROTA='/api/pedidos-venda/manutencao';
const MAIOR='Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14)';
// O maior nome medido como no navegador de 09/12 (≈ 366px de texto + 16 de recuo + 2 de folga = 384px de coluna).
const MAIOR_PX=366;
// M-1015 (17/12/2026): quem tem a linha Pedidos dos grupos também tem a Manutenção (pedidos_manutencao; o /me:
// erp_manutencao), como os grupos depois da migração 0687.
const EU_PEDIDOS={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true},erp_pedidos:{view:true},pedidos_manutencao:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,erp_manutencao:true,colunas:{}};

async function setup(opts={}){
 const address=opts.address||'http://127.0.0.1:8765/erp?embed=1#orders/store';
 const dom=new JSDOM(opts.portao?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html,{url:address,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake(opts);opts.prepara?.(f);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 // O Excel: a planilha (o Blob) e o nome do arquivo.
 const blobs=[],downloads=[];w.URL.createObjectURL=b=>{blobs.push(b);return 'blob:x';};w.URL.revokeObjectURL=()=>{};
 w.HTMLAnchorElement.prototype.click=function(){downloads.push(this.download);};
 // A largura de dentro da moldura da lista (`lista`) e a medida do maior nome (a caixa .desc-medida do descLargura).
 const tela={lista:0};
 Object.defineProperty(w.HTMLElement.prototype,'clientWidth',{configurable:true,get(){return this.matches?.('[data-pm-frame]')?tela.lista:0;}});
 const rect=w.HTMLElement.prototype.getBoundingClientRect;
 w.HTMLElement.prototype.getBoundingClientRect=function(){return this.classList?.contains('desc-medida')?{width:MAIOR_PX,height:16,top:0,left:0,right:MAIOR_PX,bottom:16}:rect.call(this);};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 for(const [k,v] of Object.entries(opts.guardado||{}))w.localStorage.setItem(k,v);
 w.eval(codeNaPedidos+';window.__pm={valorLido:t=>pmValorLido(t)};');
 await settle();
 const e={dom,w,d,f,tela,blobs,downloads};
 e.calls=(p,m)=>f.calls.filter(c=>c.path.startsWith(p)&&(!m||c.method===m));
 e.gravacoes=()=>e.calls(`${ROTA}/`,'PATCH').map(c=>[c.path.split('/').pop(),c.body]);
 e.entrar=async()=>{d.querySelector('[data-pv-subaba="manutencao"]').click();await settle();};
 e.headers=()=>[...d.querySelectorAll('table[data-pm-grid] thead th:not(.pv-resto):not(.pv-pick)')].map(th=>th.textContent.trim());
 e.linhas=()=>[...d.querySelectorAll('tr[data-pm-linha]')].map(tr=>tr.dataset.pmLinha);
 e.row=id=>d.querySelector(`tr[data-pm-linha="${id}"]`);
 e.cell=(id,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return [...e.row(id).querySelectorAll('td:not(.pv-pick):not(.pv-resto)')][i];};
 e.texto=(id,label)=>e.cell(id,label).textContent.trim();
 e.css=el=>w.getComputedStyle(el);
 e.notice=()=>d.getElementById('notice').textContent;
 e.contagem=()=>d.querySelector('[data-pm-contagem]').textContent.replace('×','').trim();
 e.menu=key=>{d.querySelector(`[data-pm-menu="${key}"]`).click();return d.querySelector(`[data-pm-menu-box="${key}"]`);};
 e.change=(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
 e.type=(el,value)=>{el.focus();el.value=value;el.dispatchEvent(new w.Event('input',{bubbles:true}));};
 e.key=(el,key)=>el.dispatchEvent(new w.KeyboardEvent('keydown',{key,bubbles:true}));
 e.abrir=(id,qual)=>{d.querySelector(`[data-pm-abrir="${qual}"][data-pm-id="${id}"]`).click();return d.querySelector('[data-pm-celula-menu]');};
 e.col=k=>d.querySelector(`col[data-pm-col="${k}"]`);
 e.largura=k=>e.col(k).style.width;
 e.tabela=()=>d.querySelector('table[data-pm-grid]');
 e.janela=async lista=>{tela.lista=lista;w.dispatchEvent(new w.Event('resize'));await settle(2);};
 return e;
}
// A planilha .xlsx (zip sem compressão): as linhas do sheet1.xml, texto como texto e número como número.
async function planilha(blob){
 const bytes=Buffer.from(await blob.arrayBuffer()).toString('utf8');
 const xml=/<sheetData>([\s\S]*?)<\/sheetData>/.exec(bytes)[1];
 return [...xml.matchAll(/<row r="(\d+)">([\s\S]*?)<\/row>/g)].map(([,,linha])=>{
  const out=[];
  for(const [,ref,attrs,corpo] of linha.matchAll(/<c r="([A-Z]+)\d+"([^>]*)>([\s\S]*?)<\/c>/g)){
   const col=[...ref].reduce((n,c)=>n*26+c.charCodeAt(0)-64,0)-1;
   out[col]=attrs.includes('inlineStr')?/<t[^>]*>([\s\S]*?)<\/t>/.exec(corpo)[1]:Number(/<v>([^<]*)<\/v>/.exec(corpo)[1]);
  }
  return Array.from(out);
 });
}

test('M-694: Manutenção lists one row per Manutenção entry from DaVinci (one reading), newest sale first (no date last), with Pedido marketplace + copy, Produto, Código, Custo, Técnico, Serviço, Valor and Finalizado ("—" when empty); 34px rows; the count and the pages of 50',async()=>{
 const e=await setup(),d=e.d;
 assert.equal(e.calls(ROTA).length,0,'a Pedidos não lê a Manutenção');
 await e.entrar();
 assert.deepEqual(e.calls(ROTA).map(c=>[c.method,c.path]),[['GET',ROTA]]);
 assert.deepEqual(e.headers(),['Pedido marketplace','Data','Descrição','Código','Custo','Técnico','Serviço','Valor','Finalizado']);
 assert.deepEqual(e.linhas(),['m1','m2','m3','m5','m4']);
 assert.equal(e.contagem(),'5 pedidos · 0 selecionados');
 assert.equal(d.querySelector('.pv-pager span').textContent,'1–5 de 5');
 // Pedido marketplace como o da Pedidos (mono, com o copiar), sem abrir o resumo. M-1048: sem a dica "No sistema" e com
 // o símbolo da plataforma antes do nº (a subaba não tem a coluna Plataforma), a .pv-num filha direta da .pv-pedido.
 const pedido=e.row('m1').querySelector('td.pv-numero');
 assert.equal(pedido.querySelector('.pv-num').textContent,'2000018509205724');
 assert.equal(pedido.querySelector('.pv-num').hasAttribute('title'),false);
 const caixa=pedido.querySelector('.pv-pedido');assert.ok(caixa.firstElementChild.classList.contains('store-mark'));assert.equal(caixa.firstElementChild.nextElementSibling,caixa.querySelector(':scope>.pv-num'));
 assert.ok(e.row('m2').querySelector('.pv-pedido>.store-mark'),'Shopee');assert.equal(e.row('m2').querySelector('.pv-num').textContent,'261028QWSD5BTF');
 assert.equal(e.row('m3').querySelector('.store-mark'),null,'sem plataforma_codigo, sem símbolo');
 assert.equal(pedido.querySelector('[data-copy]').dataset.copy,'2000018509205724');
 assert.equal(pedido.querySelector('[data-pv-resumo]'),null);
 assert.deepEqual(['Descrição','Código','Custo','Técnico','Serviço','Valor','Finalizado'].map(c=>e.texto('m1',c)),['Uranyx F105 12.64 - Preto','dg010','1.720,00','Ozarias','—','70,00','Finalizar']);
 // M-695: a peça ainda com o técnico mostra o botão Finalizar (pedidos2-manutencao-finalizar-m838.cjs); sem ele, "—".
 assert.ok(e.row('m1').querySelector('[data-pm-finalizar="m1"]'));
 assert.deepEqual(['Técnico','Valor','Finalizado'].map(c=>e.texto('m2',c)),['Bogota','—','09/12']);
 assert.equal(e.css(e.row('m1')).height,'34px');
 // Custo e Valor à direita, na .pv-col-total (96px) da Pedidos; o Código não usa a .pv-col-sku.
 assert.deepEqual([...d.querySelectorAll('col.pv-col-total')].map(c=>c.dataset.pmCol),['custo','valor']);
 assert.equal(e.css(e.col('custo')).width,'96px');assert.equal(e.css(e.col('codigo')).width,'120px');
 assert.equal(d.querySelector('table[data-pm-grid] col.pv-col-sku'),null);
 assert.ok(e.cell('m1','Valor').classList.contains('pv-right'));
 // Páginas de 50 ("1–50 de 60"); a caixinha do alto marca a página; o × limpa.
 const muitos=Array.from({length:60},(_,n)=>({...MANUTENCAO[0],id:`x${n}`,pedido_marketplace:`2600${String(n).padStart(4,'0')}`,data:`2026-11-${String(30-(n%30)).padStart(2,'0')}`}));
 const g=await setup({manutencao:muitos});await g.entrar();
 assert.equal(g.d.querySelector('.pv-pager span').textContent,'1–50 de 60');assert.equal(g.linhas().length,50);
 g.d.querySelector('[data-pm-pagina="1"]').click();await settle();
 assert.equal(g.d.querySelector('.pv-pager span').textContent,'51–60 de 60');assert.equal(g.linhas().length,10);
 g.change(g.d.querySelector('[data-pm-pick-todos]'),true);
 assert.equal(g.contagem(),'60 pedidos · 10 selecionados');
 g.d.querySelector('[data-pm-picks-limpar]').click();assert.equal(g.contagem(),'60 pedidos · 0 selecionados');
 // Sem lançamento com estes filtros.
 const v=await setup({manutencao:[]});await v.entrar();
 assert.equal(v.d.querySelector('tr.pv-vazio').textContent,'Nenhum pedido em Manutenção com estes filtros.');
});

test('M-694: Código always without the tag (dg010, dg023, the kit dg023+a004), with no hint and no armazém; Custo of the product ("Custo do produto no Estoque", 2 × 470,00), none active (the cost recorded in the Devolução); without the Estoque, Custo "—" with the reason and the code still without the tag',async()=>{
 const kit={...MANUTENCAO[0],id:'mk',pedido_marketplace:'261026KIT0001',codigo:'dg023+a004',custo:520,custo_dica:'Custo do produto no Estoque'};
 const e=await setup({manutencao:[...MANUTENCAO,kit]});await e.entrar();
 const dica=(id,c)=>e.cell(id,c).getAttribute('title');
 assert.deepEqual([e.texto('m1','Código'),dica('m1','Código'),e.texto('m1','Custo'),dica('m1','Custo')],['dg010',null,'1.720,00','Custo do produto no Estoque']);
 assert.deepEqual([e.texto('m2','Código'),dica('m2','Código'),e.texto('m2','Custo')],['dg023',null,'940,00']);
 assert.equal(dica('m2','Custo'),'Custo do produto no Estoque · 2 unidades de 470,00');
 assert.deepEqual([e.texto('m4','Código'),e.texto('m4','Custo'),dica('m4','Custo')],['dg1017','55,50','dg1017 não tem cadastro no Estoque: custo gravado na Devolução']);
 assert.deepEqual([e.texto('m3','Código'),e.texto('m3','Custo')],['b030.18','100,00']);
 assert.deepEqual([e.texto('mk','Código'),dica('mk','Código'),e.texto('mk','Custo')],['dg023+a004',null,'520,00']);
 // Nenhum código com a tag de envio (nem "armazém") em toda a tabela.
 const tabela=e.d.querySelector('table[data-pm-grid]');
 assert.ok(!/\b[a-z]+\d+\.(cd|ci|dv|pi|ra|sp)\b/i.test(tabela.textContent+[...tabela.querySelectorAll('[title]')].map(t=>t.getAttribute('title')).join(' ')),'sem tag na tabela');
 assert.ok(!/armazém/i.test([...tabela.querySelectorAll('.pm-custo[title]')].map(t=>t.getAttribute('title')).join(' ')));
 const sem=await setup({estoqueLido:false,manutencao:MANUTENCAO.map(i=>({...i,custo:null,custo_dica:'Não foi possível ler o Estoque agora.'}))});
 await sem.entrar();
 assert.equal(sem.d.querySelector('[data-pm-sem-estoque]').textContent,'Não foi possível ler o Estoque agora: o Custo fica "—" até o Atualizar.');
 assert.deepEqual([sem.texto('m2','Código'),sem.texto('m2','Custo'),sem.cell('m2','Custo').getAttribute('title')],['dg023','—','Não foi possível ler o Estoque agora.']);
});

test('M-694: the Técnico menu (256px, single choice) shows the name written in the entry marked on top with the note, then the empty registry text; closes on Esc (focus back), outside click and scroll; unchecking leaves "—"; with the registry, A–Z and choosing writes on the same entry',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 let menu=e.abrir('m2','tec');
 assert.equal(menu.getAttribute('aria-label'),'Técnico do pedido 261028QWSD5BTF');
 assert.equal(e.css(menu).width,'256px');assert.equal(e.css(menu).position,'fixed');
 const caixas=()=>[...d.querySelectorAll('[data-pm-celula-menu] [data-pm-escolha]')].map(c=>[c.value,c.checked]);
 assert.deepEqual(caixas(),[['Bogota',true]]);
 assert.equal(menu.querySelector('.pm-menu-nota').textContent,'"Bogota" está escrito na peça e ainda não está no cadastro de técnicos.');
 assert.equal(menu.querySelector('.pm-menu-vazio').textContent,'Nenhum técnico cadastrado ainda. A lista vem do cadastro de técnicos.');
 assert.equal(d.querySelector('[data-pm-abrir="tec"][data-pm-id="m2"]').getAttribute('aria-expanded'),'true');
 // Esc fecha e devolve o foco à célula; clicar fora e rolar também fecham.
 e.key(d.activeElement||d.body,'Escape');
 assert.equal(d.querySelector('[data-pm-celula-menu]'),null);
 assert.ok(d.activeElement.matches('[data-pm-abrir="tec"][data-pm-id="m2"]'));
 e.abrir('m2','tec');d.querySelector('h1').click();assert.equal(d.querySelector('[data-pm-celula-menu]'),null);
 e.abrir('m2','tec');Object.defineProperty(e.w,'scrollY',{value:120,configurable:true});d.dispatchEvent(new e.w.Event('scroll'));
 assert.equal(d.querySelector('[data-pm-celula-menu]'),null);
 // Desmarcar o marcado deixa "—", no mesmo lançamento (PATCH só com o técnico).
 e.abrir('m2','tec');e.change(d.querySelector('[data-pm-escolha][value="Bogota"]'),false);await settle();
 assert.deepEqual(e.gravacoes(),[['m2',{tecnico:null}]]);
 assert.equal(d.querySelector('[data-pm-celula-menu]'),null);assert.equal(e.texto('m2','Técnico'),'—');
 // Com o cadastro (P-683): os nomes A–Z, o de agora marcado; escolher grava e fecha.
 const c=await setup({tecnicos:['Ozarias','Ana']});await c.entrar();
 c.abrir('m1','tec');
 assert.deepEqual([...c.d.querySelectorAll('[data-pm-escolha]')].map(x=>[x.value,x.checked]),[['Ana',false],['Ozarias',true]]);
 assert.equal(c.d.querySelector('.pm-menu-nota'),null);assert.equal(c.d.querySelector('.pm-menu-vazio'),null);
 c.change(c.d.querySelector('[data-pm-escolha][value="Ana"]'),true);await settle();
 assert.deepEqual(c.gravacoes(),[['m1',{tecnico:'Ana'}]]);assert.equal(c.texto('m1','Técnico'),'Ana');
 // Recusa do DaVinci: o aviso, e a célula como estava.
 c.f.gravarResp=[422,{detail:{code:'tecnico_fora_do_cadastro',message:'"Ozarias" não está no cadastro de técnicos.'}}];
 c.abrir('m1','tec');c.change(c.d.querySelector('[data-pm-escolha][value="Ozarias"]'),true);await settle();
 assert.equal(c.notice(),'"Ozarias" não está no cadastro de técnicos.');assert.equal(c.texto('m1','Técnico'),'Ana');
});

test('M-838: Serviço is a multiple choice of ALL the registry services (no cost-center filter), A–Z, 320px; each checked one gets its value field and "máx." beside it; Gravar sends the whole list, the cell shows the names by comma and Valor the sum (hint with each service, value and max); above the max or invalid stays in the menu with the message (here or from DaVinci); Cancelar and Esc give up; the old name outside the registry stays marked with the note',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 assert.deepEqual(['m1','m2','m3','m4','m5'].map(id=>e.texto(id,'Serviço')),['—','—','—','—','—']);
 let menu=e.abrir('m1','serv');
 assert.equal(menu.getAttribute('aria-label'),'Serviços do pedido 2000018509205724');
 assert.equal(d.querySelectorAll('[data-pm-serv-marca]').length,0);
 assert.equal(d.querySelector('.pm-menu-vazio').textContent,'Nenhum serviço cadastrado ainda. A lista vem de Cadastros › Pedidos › Serviços.');
 const CAD=[{nome:'Troca de tela',valor_maximo:300},{nome:'Troca de rodinha',valor_maximo:50},{nome:'Limpeza',valor_maximo:40},{nome:'Troca de película',valor_maximo:20}];
 const c=await setup({servicos:CAD});await c.entrar();const cd=c.d;
 // O Eletro (m5) vê TODOS: sem o filtro por centro de custo.
 menu=c.abrir('m5','serv');
 assert.equal(c.css(menu).width,'320px');assert.equal(c.css(menu).position,'fixed');
 const marcas=()=>[...cd.querySelectorAll('[data-pm-serv-marca]')].map(x=>[x.dataset.pmServMarca,x.checked]);
 assert.deepEqual(marcas(),[['Limpeza',false],['Troca de película',false],['Troca de rodinha',false],['Troca de tela',false]]);
 assert.deepEqual([...cd.querySelectorAll('.pm-serv-max')].map(x=>x.textContent),['máx. 40,00','máx. 20,00','máx. 50,00','máx. 300,00']);
 assert.equal(cd.querySelectorAll('[data-pm-serv-valor]').length,0,'sem campo antes de marcar');
 cd.querySelector('h1').click();assert.equal(cd.querySelector('[data-pm-celula-menu]'),null);
 // m1: marcar abre o campo (24px, "0,00", com o foco); dois serviços; Gravar manda a lista inteira.
 c.abrir('m1','serv');
 c.change(cd.querySelector('[data-pm-serv-marca="Limpeza"]'),true);await settle(2);
 const campo=n=>cd.querySelector(`[data-pm-serv-valor="${n}"]`);
 assert.deepEqual([campo('Limpeza').value,campo('Limpeza').placeholder,c.css(campo('Limpeza')).height],['','0,00','24px']);
 assert.equal(cd.activeElement,campo('Limpeza'));
 c.type(campo('Limpeza'),'30');
 c.change(cd.querySelector('[data-pm-serv-marca="Troca de película"]'),true);await settle(2);
 assert.equal(campo('Limpeza').value,'30','o digitado fica ao redesenhar');
 c.type(campo('Troca de película'),'15,00');
 cd.querySelector('[data-pm-serv-gravar]').click();await settle();
 assert.deepEqual(c.gravacoes(),[['m1',{servicos:[{nome:'Limpeza',valor:30},{nome:'Troca de película',valor:15}]}]]);
 assert.equal(cd.querySelector('[data-pm-celula-menu]'),null);
 assert.ok(cd.activeElement.matches('[data-pm-abrir="serv"][data-pm-id="m1"]'),'o foco volta à célula');
 assert.equal(c.texto('m1','Serviço'),'Limpeza, Troca de película');
 assert.equal(c.texto('m1','Valor'),'45,00');
 assert.equal(c.cell('m1','Valor').getAttribute('title'),'Limpeza: R$ 30,00 · máx. R$ 40,00\nTroca de película: R$ 15,00 · máx. R$ 20,00');
 // Reabrir: os dois marcados com o valor gravado.
 c.abrir('m1','serv');
 assert.deepEqual(marcas().filter(([,on])=>on).map(([n])=>n),['Limpeza','Troca de película']);
 assert.deepEqual([campo('Limpeza').value,campo('Troca de película').value],['30,00','15,00']);
 // Acima do máximo e inválido: a frase no menu, nada vai ao DaVinci, o foco no campo.
 c.type(campo('Limpeza'),'41');cd.querySelector('[data-pm-serv-gravar]').click();await settle();
 assert.equal(cd.querySelector('[data-pm-serv-erro]').textContent,'Limpeza: máximo R$ 40,00');
 assert.equal(cd.activeElement,campo('Limpeza'));assert.equal(c.gravacoes().length,1);
 c.type(campo('Limpeza'),'abc');cd.querySelector('[data-pm-serv-gravar]').click();await settle();
 assert.equal(cd.querySelector('[data-pm-serv-erro]').textContent,'Limpeza: Digite só o número, por exemplo 150,00.');
 c.type(campo('Limpeza'),'0');cd.querySelector('[data-pm-serv-gravar]').click();await settle();
 assert.equal(cd.querySelector('[data-pm-serv-erro]').textContent,'Limpeza: Digite só o número, por exemplo 150,00.');
 assert.equal(c.gravacoes().length,1);
 // Enter no campo grava (como o botão).
 c.type(campo('Limpeza'),'35');c.key(campo('Limpeza'),'Enter');await settle();
 assert.deepEqual(c.gravacoes().at(-1),['m1',{servicos:[{nome:'Limpeza',valor:35},{nome:'Troca de película',valor:15}]}]);
 assert.equal(c.texto('m1','Valor'),'50,00');
 // A recusa do DaVinci fica no menu, com o que foi digitado.
 c.f.gravarResp=[422,{detail:{code:'acima_do_maximo',message:'Troca de película: máximo R$ 20,00'}}];
 c.abrir('m1','serv');c.type(campo('Troca de película'),'18');cd.querySelector('[data-pm-serv-gravar]').click();await settle();
 assert.ok(cd.querySelector('[data-pm-celula-menu]'),'o menu fica');
 assert.equal(cd.querySelector('[data-pm-serv-erro]').textContent,'Troca de película: máximo R$ 20,00');
 assert.equal(campo('Troca de película').value,'18');assert.equal(c.texto('m1','Valor'),'50,00');
 c.f.gravarResp=null;
 // Cancelar e Esc desistem (nada gravado); desmarcar tudo e gravar deixa "—".
 const antes=c.gravacoes().length;
 cd.querySelector('[data-pm-serv-cancelar]').click();await settle();
 assert.equal(cd.querySelector('[data-pm-celula-menu]'),null);assert.equal(c.gravacoes().length,antes);
 c.abrir('m1','serv');c.key(cd.activeElement||cd.body,'Escape');await settle();
 assert.equal(cd.querySelector('[data-pm-celula-menu]'),null);assert.equal(c.gravacoes().length,antes);
 c.abrir('m1','serv');
 c.change(cd.querySelector('[data-pm-serv-marca="Limpeza"]'),false);await settle(2);
 c.change(cd.querySelector('[data-pm-serv-marca="Troca de película"]'),false);await settle(2);
 cd.querySelector('[data-pm-serv-gravar]').click();await settle();
 assert.deepEqual(c.gravacoes().at(-1),['m1',{servicos:[]}]);
 assert.deepEqual([c.texto('m1','Serviço'),c.texto('m1','Valor')],['—','—']);
 // O nome escrito na peça que saiu do cadastro: marcado no alto, com a nota (fica com o valor dele).
 const v=await setup({servicos:CAD,prepara:f=>{Object.assign(f.manutencao[0],{servicos:[{nome:'Troca antiga',valor:80,maximo:null}],servico:'Troca antiga',valor:80});}});await v.entrar();
 v.abrir('m1','serv');
 assert.deepEqual([...v.d.querySelectorAll('.pm-menu-fora [data-pm-serv-marca]')].map(x=>[x.dataset.pmServMarca,x.checked]),[['Troca antiga',true]]);
 assert.equal(v.d.querySelector('.pm-menu-nota').textContent,'"Troca antiga" está escrito na peça e ainda não está no cadastro de serviços.');
 assert.equal(v.d.querySelector('[data-pm-serv-valor="Troca antiga"]').value,'80,00');
 assert.equal(v.cell('m1','Valor').getAttribute('title'),'Troca antiga: R$ 80,00');
});

test('M-838: Valor is the sum of the services and is NOT typed — no button nor field in the cell (the old value of an entry stays as it was); the value parser for the services keeps 150 · 150,5 · 1.250,50 · 150.5 and refuses "abc" and "12.34.5"',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 const lido=t=>plain(e.w.__pm.valorLido(t));
 assert.deepEqual(['150','150,5','1.250,50','150.5','1.234,56',' R$ 70,00 ',''].map(lido),[{valor:150},{valor:150.5},{valor:1250.5},{valor:150.5},{valor:1234.56},{valor:70},{vazio:true}]);
 assert.deepEqual(['abc','12.34.5','-5','1,2,3','150,555'].map(lido),[{erro:true},{erro:true},{erro:true},{erro:true},{erro:true}]);
 assert.equal(d.querySelector('[data-pm-valor],[data-pm-valor-campo]'),null);
 assert.equal(e.cell('m1','Valor').querySelector('button,input'),null);
 assert.deepEqual([e.texto('m1','Valor'),e.texto('m2','Valor')],['70,00','—']);
 assert.equal(e.cell('m1','Valor').getAttribute('title'),null,'sem serviço, sem dica');
 e.cell('m1','Valor').click();await settle();
 assert.equal(e.gravacoes().length,0);
});

test('M-838 (audit 13/12): the piece already finalized (servicos_travados from DaVinci) shows the Serviço names with no button, hint "Peça já finalizada…"; clicking writes nothing; Técnico still opens',async()=>{
 const e=await setup({prepara:f=>{Object.assign(f.manutencao[0],{servicos_travados:true,servico:'Limpeza',servicos:[{nome:'Limpeza',valor:30,maximo:40}],valor:30});}}),d=e.d;await e.entrar();
 const id=e.linhas()[0];
 assert.equal(e.cell(id,'Serviço').querySelector('button'),null);
 assert.equal(e.texto(id,'Serviço'),'Limpeza');
 assert.equal(e.cell(id,'Serviço').getAttribute('title'),'Limpeza\nPeça já finalizada: os serviços não mudam mais.');
 e.cell(id,'Serviço').click();await settle();
 assert.equal(d.querySelector('[data-pm-celula-menu]'),null);
 assert.equal(e.gravacoes().length,0);
 assert.ok(d.querySelector(`[data-pm-abrir="tec"][data-pm-id="${id}"]`),'o Técnico segue editável');
 assert.ok(d.querySelector(`[data-pm-abrir="serv"][data-pm-id="${e.linhas()[1]}"]`),'a outra linha segue editável');
});

test('Conferência no ar 14/12: Gravar the services with the chamado (parte C) in error — the services stay saved in the cell and the C phrase shows in red; without an error nothing extra',async()=>{
 const CAD=[{nome:'Limpeza',valor_maximo:40}];
 const FALHOU='O chamado da devolução não foi aberto/refeito agora (erro no sistema). As peças foram gravadas; abra o chamado pela aba Chamados.';
 const e=await setup({servicos:CAD,prepara:f=>{f.chamado={chamado_id:null,texto:FALHOU,valor:30,acao:'erro',enviado:false};}}),d=e.d;await e.entrar();
 e.abrir('m1','serv');
 e.change(d.querySelector('[data-pm-serv-marca="Limpeza"]'),true);await settle(2);
 e.type(d.querySelector('[data-pm-serv-valor="Limpeza"]'),'30');
 d.querySelector('[data-pm-serv-gravar]').click();await settle();
 assert.deepEqual(e.gravacoes(),[['m1',{servicos:[{nome:'Limpeza',valor:30}]}]]);
 assert.equal(e.texto('m1','Serviço'),'Limpeza');assert.equal(e.texto('m1','Valor'),'30,00');
 assert.equal(e.notice(),FALHOU);
 assert.ok(d.getElementById('notice').classList.contains('error'));
 // O chamado que abriu (sem erro): nenhum aviso a mais.
 const c=await setup({servicos:CAD,prepara:f=>{f.chamado={chamado_id:'7',texto:'Limpeza R$ 30,00 (dg010)',valor:30,acao:'aberto',enviado:false};}}),cd=c.d;await c.entrar();
 c.abrir('m1','serv');
 c.change(cd.querySelector('[data-pm-serv-marca="Limpeza"]'),true);await settle(2);
 c.type(cd.querySelector('[data-pm-serv-valor="Limpeza"]'),'30');
 cd.querySelector('[data-pm-serv-gravar]').click();await settle();
 assert.equal(c.texto('m1','Valor'),'30,00');
 assert.notEqual(c.notice(),'Limpeza R$ 30,00 (dg010)');
 assert.ok(!cd.getElementById('notice').classList.contains('error'));
});

test('M-862: the Data column right after Pedido marketplace shows when the piece ENTERED Manutenção (dd/mm/aaaa hh:mm, São Paulo time whatever the offset sent), "—" without it; the bar Data filter and the order keep the sale day; it hides on the Layout; Finalizado shows only dd/mm with the whole date in the hint',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 assert.deepEqual(e.headers().slice(0,3),['Pedido marketplace','Data','Descrição']);
 assert.deepEqual(['m1','m2','m3','m5','m4'].map(id=>e.texto(id,'Data')),['12/12/2026 19:16','07/12/2026 23:30','06/12/2026 09:05','02/12/2026 14:00','—']);
 assert.equal(e.css(e.cell('m1','Data')).whiteSpace,'nowrap');
 // A ordem e o filtro Data seguem pelo dia da venda (m1 entrou em 12/12, a venda é de 08/12).
 assert.deepEqual(e.linhas(),['m1','m2','m3','m5','m4']);
 e.menu('data');
 assert.equal(d.querySelector('[data-pm-menu="data"]').getAttribute('title'),'Dia da venda');
 e.change(Object.assign(d.querySelector('[data-pm-data="de"]'),{value:'2026-12-08'}));await settle();
 e.change(Object.assign(d.querySelector('[data-pm-data="ate"]'),{value:'2026-12-08'}));await settle();
 assert.deepEqual(e.linhas(),['m1']);
 d.querySelector('[data-pm-data-limpar]').click();await settle();
 // Finalizado: só dd/mm; a dica continua com a data inteira (a do DaVinci ou, sem ela, a própria data).
 assert.deepEqual(['m2','m5'].map(id=>[e.texto(id,'Finalizado'),e.cell(id,'Finalizado').getAttribute('title')]),[['09/12','Resolvido em 09/12/2026. dg023 voltou Novo ao armazém sp'],['03/12','Finalizado em 03/12/2026']]);
 // O Layout: a Data esconde e volta, sem "Filtrar".
 const lay=e.menu('layout');
 assert.equal(lay.querySelector('[data-pm-layout-linha]').dataset.pmLayoutLinha,'entrada');
 assert.equal(lay.querySelector('[data-pm-layout-filtro="entrada"]'),null);
 e.change(d.querySelector('[data-pm-coluna="entrada"]'),false);await settle();
 assert.ok(!e.headers().includes('Data'));
 assert.equal(JSON.parse(e.w.localStorage.getItem('erp.pedidos2.manutencao.colunas')).entrada,false);
});

test('M-703: Produto shows one product per row on one line (no wrap, no "…"), as wide as the longest name; Técnico/Serviço 104/112 below (776 + longest)/0,77 and 11%/12% from there (redone when the window crosses it); when it does not fit the table scrolls sideways',async()=>{
 const e=await setup(),d=e.d;e.tela.lista=1518;await e.entrar();
 const linha=e.cell('m3','Descrição');
 assert.ok(linha.classList.contains('desc-inteira'));
 assert.equal(linha.querySelectorAll('.pv-linha').length,1);assert.equal(linha.querySelector('.pv-linha').textContent,MAIOR);
 assert.deepEqual([e.css(linha.querySelector('.pv-linha')).whiteSpace,e.css(linha.querySelector('.pv-linha')).display,e.css(linha).overflow],['nowrap','block','visible']);
 // Lista com 1.518px (≥ (776 + 384) / 0,77 ≈ 1.507, com a Data de 128): Produto 393, Técnico 167, Serviço 182, sem rolar.
 assert.deepEqual(['produto','tecnico','servico'].map(e.largura),['393px','167px','182px']);
 assert.equal(e.css(e.col('entrada')).width,'128px');
 assert.equal(e.tabela().style.minWidth,'1518px');
 assert.ok(['m1','m2','m3','m4','m5'].every(id=>e.css(e.row(id)).height==='34px'));
 // 1.392px: Técnico 104 e Serviço 112; o Produto leva o resto (400), sem rolar.
 await e.janela(1392);
 assert.deepEqual(['produto','tecnico','servico'].map(e.largura),['400px','104px','112px']);
 assert.equal(e.tabela().style.minWidth,'1392px');
 // 1366 com o menu (lista 1.034px): a tabela fica com 1.376px e rola para o lado; o Produto não encolhe.
 await e.janela(1034);
 assert.deepEqual(['produto','tecnico','servico'].map(e.largura),['384px','104px','112px']);
 assert.equal(e.tabela().style.minWidth,'1376px');
 assert.match(e.css(d.querySelector('[data-pm-frame]')).overflowX,/auto|scroll/);
 // Volta a 1.518 ao mudar o tamanho da janela: refeitas.
 await e.janela(1518);
 assert.deepEqual(['produto','tecnico','servico'].map(e.largura),['393px','167px','182px']);
 // Técnico e Serviço: o nome inteiro em até 2 linhas na célula.
 const nome=e.cell('m1','Técnico');
 assert.equal(e.css(nome).whiteSpace,'normal');assert.equal(e.css(nome.querySelector('.pm-nome-texto')).webkitLineClamp||'2','2');
 // Coluna escondida no Layout sai da conta: sem o Custo, o Produto ganha os 96px.
 e.menu('layout');e.change(d.querySelector('[data-pm-coluna="custo"]'),false);await settle();
 assert.equal(e.col('custo'),null);assert.equal(e.largura('produto'),`${393+96}px`);
});

test('M-694: Excel brings the checked rows or, without, the filtered list (all pages), Pedido marketplace + the Layout columns in screen order; empty cells without "—"; Custo and Valor as numbers; consulta has no Excel',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 d.querySelector('[data-pm-excel]').click();await settle();
 assert.match(e.downloads[0],/^manutencao-\d{4}-\d{2}-\d{2}\.xlsx$/);
 const [cab,...linhas]=await planilha(e.blobs[0]);
 assert.deepEqual(cab,['Pedido marketplace','Data','Descrição','Código','Custo','Técnico','Serviço','Valor','Finalizado']);
 assert.deepEqual(linhas.map(l=>l[0]),['2000018509205724','261028QWSD5BTF','261119P0T83BCG','2000019000000001','261026K38S60YH']);
 assert.deepEqual(linhas[0],['2000018509205724','12/12/2026 19:16','Uranyx F105 12.64 - Preto','dg010',1720,'Ozarias',undefined,70]);
 assert.deepEqual(linhas[1],['261028QWSD5BTF','07/12/2026 23:30','Uranyx A17 Pro Max 12.128 - Vermelho','dg023',940,'Bogota',undefined,undefined,'09/12/2026']);
 assert.equal(linhas[4][1],undefined,'sem a entrada: célula vazia');
 assert.ok(!JSON.stringify(linhas).includes('—'));
 // Custo e Valor com o formato de dinheiro (o estilo 2, centralizado = 5), número de verdade.
 const xml=Buffer.from(await e.blobs[0].arrayBuffer()).toString('utf8');
 assert.match(xml,/<c r="E2" s="5"><v>1720<\/v><\/c>/);assert.match(xml,/<c r="H2" s="5"><v>70<\/v><\/c>/);
 // Marcados (de qualquer página) e o Layout: sem o Serviço, na ordem da tela.
 e.change(d.querySelector('[data-pm-pick="m5"]'),true);
 e.menu('layout');e.change(d.querySelector('[data-pm-coluna="servico"]'),false);await settle();
 d.querySelector('[data-pm-excel]').click();await settle();
 const [cab2,...so]=await planilha(e.blobs[1]);
 assert.deepEqual(cab2,['Pedido marketplace','Data','Descrição','Código','Custo','Técnico','Valor','Finalizado']);
 assert.deepEqual(so,[['2000019000000001','02/12/2026 14:00','Liquidificador Turbo 700W','uaf012',89.9,'Ozarias',25,'03/12/2026']]);
});

test('M-694: own Layout (own keys, the Pedidos ones untouched): hide a column, "Filtrar" Técnico/Serviço ("—" + names A–Z), Finalizado ("—" + dates ↓), Código (without the tag, no note) and Produto by search, lists by the other filters; Layout full with a filter or a hidden column; bar Plataforma/Contas "(1)" and Data',async()=>{
 const ordem=JSON.stringify(['valor','produto','codigo','custo','tecnico','servico','finalizado']);
 const e=await setup({guardado:{'erp.pedidos2.manutencao.colunas_ordem':ordem}}),d=e.d;await e.entrar();
 // A ordem guardada antes da M-862 não tem a Data: ela entra no lugar dela, logo depois do Pedido marketplace.
 assert.deepEqual(e.headers(),['Pedido marketplace','Data','Valor','Descrição','Código','Custo','Técnico','Serviço','Finalizado'],'a ordem guardada (M-466)');
 const lay=e.menu('layout');
 assert.deepEqual([...lay.querySelectorAll('[data-pm-layout-linha]')].map(r=>r.dataset.pmLayoutLinha),['entrada','valor','produto','codigo','custo','tecnico','servico','finalizado']);
 assert.equal(lay.querySelectorAll('.ordem-alca').length,8);assert.ok(lay.querySelector('[data-pm-ordem-original]'));
 assert.deepEqual([...lay.querySelectorAll('[data-pm-layout-filtro]')].map(b=>b.dataset.pmLayoutFiltro),['produto','codigo','tecnico','servico','finalizado']);
 const botao=()=>d.querySelector('[data-pm-menu="layout"]');
 assert.ok(!botao().classList.contains('is-filtered'));
 e.change(d.querySelector('[data-pm-coluna="custo"]'),false);await settle();
 assert.ok(!e.headers().includes('Custo'));assert.ok(botao().classList.contains('is-filtered'),'coluna escondida: Layout cheio');
 assert.equal(JSON.parse(e.w.localStorage.getItem('erp.pedidos2.manutencao.colunas')).custo,false);
 assert.equal(e.w.localStorage.getItem('erp.pedidos2.colunas'),null,'a chave da Pedidos fica como estava');
 e.change(d.querySelector('[data-pm-coluna="custo"]'),true);await settle();
 assert.ok(!botao().classList.contains('is-filtered'));
 // Técnico: "—" + os nomes A–Z, tudo marcado; desmarcar o "—" esconde quem não tem técnico.
 d.querySelector('[data-pm-layout-filtro="tecnico"]').click();await settle();
 const opcoes=k=>[...d.querySelectorAll(`[data-pm-lvalor="${k}"]`)].map(c=>[c.closest('label').textContent,c.checked]);
 assert.deepEqual(opcoes('tecnico'),[['—',true],['Bogota',true],['Ozarias',true]]);
 e.change(d.querySelector('[data-pm-lvalor="tecnico"][value=""]'),false);await settle();
 assert.deepEqual(e.linhas(),['m1','m2','m5']);assert.equal(e.contagem(),'3 pedidos · 0 selecionados');
 assert.equal(d.querySelector('[data-pm-layout-filtro="tecnico"]').textContent,'Filtro ligado');assert.ok(botao().classList.contains('is-filtered'));
 // Finalizado: "—" + as datas da mais nova à mais velha, pelos outros filtros (sem o m3/m4 do "—" do Técnico).
 d.querySelector('[data-pm-layout-filtro="finalizado"]').click();await settle();
 assert.deepEqual(opcoes('finalizado'),[['—',true],['09/12/2026',true],['03/12/2026',true]]);
 // Código: sempre sem a tag, sem nota de armazém; a busca é pelo código sem a tag.
 d.querySelector('[data-pm-layout-filtro="codigo"]').click();await settle();
 assert.deepEqual(opcoes('codigo').map(([t])=>t),['dg010','dg023','uaf012']);
 assert.equal(d.querySelector('[data-pm-lvalor="codigo"][value="dg023"]').closest('label').querySelector('small'),null);
 e.type(d.querySelector('[data-pm-busca="codigo"]'),'dg023');await settle();
 assert.deepEqual(opcoes('codigo').map(([t])=>t),['dg023']);
 assert.equal(d.activeElement,d.querySelector('[data-pm-busca="codigo"]'),'o foco fica na busca');
 // Serviço: "—" (e o cadastro, vazio hoje).
 d.querySelector('[data-pm-layout-filtro="servico"]').click();await settle();
 assert.deepEqual(opcoes('servico'),[['—',true]]);
 // Barra: Plataforma (1) e Contas A–Z, a lista pelos filtros todos; Data pelo dia da venda.
 const r=await setup();await r.entrar();
 const plat=r.menu('plataforma');
 assert.deepEqual([...plat.querySelectorAll('[data-pm-opcao]')].map(c=>c.value),['ML','Shopee','TikTok']);
 r.change(r.d.querySelector('[data-pm-opcao="plataforma"][value="Shopee"]'),true);await settle();
 assert.equal(r.d.querySelector('[data-pm-menu="plataforma"]').textContent.trim(),'Plataforma (1)');
 assert.ok(r.d.querySelector('[data-pm-menu="plataforma"]').classList.contains('is-filtered'));
 assert.deepEqual(r.linhas(),['m2','m3']);
 r.d.querySelector('[data-pm-nenhuma="plataforma"]').click();await settle();
 const contas=r.menu('conta');
 assert.deepEqual([...contas.querySelectorAll('[data-pm-opcao]')].map(c=>c.value),['ML Fiore','ML Marquezini','Shopee ATV','Shopee Inova','TikTok Vortan']);
 r.d.querySelector('h1').click();r.menu('data');
 r.change(Object.assign(r.d.querySelector('[data-pm-data="de"]'),{value:'2026-12-06'}));await settle();
 assert.deepEqual(r.linhas(),['m1','m2'],'pelo dia da venda; sem data fica fora');
});

test('M-694 consulta: with erp_pedidos the Manutenção list is read-only — no checkbox, no Excel, no menu, no field; Layout stays',async()=>{
 const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>JSON.parse(JSON.stringify(data))});
 const rotas=({u,f})=>u.pathname==='/api/auth/me'?resposta(200,f.me):u.pathname==='/api/pedidos-consulta/lista'?resposta(200,{items:[],total:0,offset:0,limit:50,situations:{},opcoes:{plataformas:[],contas:[],equipes:[]}}):null;
 const e=await setup({portao:true,rotas,podeEditar:false,prepara:f=>{f.me=EU_PEDIDOS;}}),d=e.d;
 await settle(12);await e.entrar();
 assert.ok(d.querySelector('[data-pv-manutencao].pv-consulta'));
 assert.deepEqual(e.headers(),['Pedido marketplace','Data','Descrição','Código','Custo','Técnico','Serviço','Valor','Finalizado']);
 assert.equal(d.querySelector('[data-pm-pick],[data-pm-pick-todos],[data-pm-excel],[data-pm-abrir],[data-pm-valor],[data-pm-finalizar]'),null);
 assert.ok(d.querySelector('[data-pm-menu="layout"]'));
 assert.equal(d.querySelector('[data-pm-bar] ~ .lst-erro')?.textContent||'',''); assert.equal(e.contagem(),'5 pedidos');
 assert.deepEqual([e.texto('m1','Técnico'),e.texto('m1','Valor'),e.texto('m1','Finalizado')],['Ozarias','70,00','—']);
 assert.equal(e.calls(ROTA).filter(c=>c.method!=='GET').length,0);
 // Nem por fora: na consulta, gravar no lançamento não sai da tela (nivel.js); o DaVinci recusa também (403).
 await assert.rejects(e.w.fetch(`${ROTA}/m1`,{method:'PATCH',body:'{}'}),/Fora do acesso desta tela/);
 assert.equal(e.calls(`${ROTA}/`).length,0);
});

test('16/12/2026: a peça que saiu do Estoque entra sem pedido — "Estoque" no lugar do número, com o defeito na dica e na janela Finalizar',async()=>{
 const molde=MANUTENCAO[0];
 const e=await setup({manutencao:[...MANUTENCAO,{...molde,id:'do-estoque',pedido_bling:null,pedido_marketplace:null,plataforma:null,conta:'Estoque',data:'2026-12-16T12:10:00-03:00',descricao:'Mala Media M1 18',produto:'Mala Media M1 18',codigo:'b007.18',finalizado:null,tentar_de_novo:false,pode_finalizar:true,do_estoque:true,defeito:'rodinha quebrada'}]});
 await e.entrar();
 assert.ok(e.linhas().includes('do-estoque'));
 const numero=e.row('do-estoque').querySelector('td.pv-numero');
 assert.equal(numero.textContent.trim(),'Estoque');
 assert.match(numero.innerHTML,/Saiu do estoque, sem pedido · rodinha quebrada/);
 assert.equal(numero.querySelector('button'),null,'sem número, sem copiar');
 const b=e.row('do-estoque').querySelector('[data-pm-finalizar]');assert.ok(b);
 b.click();await settle();
 assert.equal(e.d.querySelector('.pm-fin-pedido').textContent,'Do estoque · rodinha quebrada');
});

test('M-1048: sem o nº da plataforma, a linha mostra o nº que o pedido já tem (sem "No sistema"), com o símbolo, o copiar e o mesmo nº no Excel; a peça do Estoque segue "Estoque", sem símbolo',async()=>{
 const molde=MANUTENCAO[0];
 const e=await setup({manutencao:[...MANUTENCAO,{...molde,id:'so-bling',pedido_bling:'310504',pedido_marketplace:null,plataforma:'Shopee',plataforma_codigo:'shopee'},
  {...molde,id:'do-estoque',pedido_bling:null,pedido_marketplace:null,plataforma:null,plataforma_codigo:'ml',conta:'Estoque',do_estoque:true,defeito:'rodinha quebrada'}]});
 await e.entrar();
 const cel=e.row('so-bling').querySelector('td.pv-numero');
 assert.equal(cel.querySelector('.pv-num').textContent,'310504');assert.equal(cel.querySelector('.pv-num').hasAttribute('title'),false);
 assert.equal(cel.querySelector('[data-copy]').dataset.copy,'310504');
 assert.ok(cel.querySelector('.pv-pedido>.store-mark+.pv-num'),'o símbolo antes do nº');
 assert.doesNotMatch(cel.outerHTML,/No sistema|Bling/);
 const est=e.row('do-estoque').querySelector('td.pv-numero');
 assert.equal(est.querySelector('.pv-num').textContent,'Estoque');assert.equal(est.querySelector('.store-mark'),null);assert.equal(est.querySelector('[data-copy]'),null);
 e.change(e.d.querySelector('[data-pm-pick="so-bling"]'),true);e.change(e.d.querySelector('[data-pm-pick="do-estoque"]'),true);
 e.d.querySelector('[data-pm-excel]').click();await settle();
 const [,...linhas]=await planilha(e.blobs[0]);
 assert.deepEqual(linhas.map(l=>l[0]).sort(),['310504','Estoque']);
});
