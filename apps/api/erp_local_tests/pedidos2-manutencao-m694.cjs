// M-694 + M-703 (Prévia 130, Parte B, aprovada pelo dono em 09/12/2026, com a correção do mesmo dia; 10/12/2026):
// a subaba Manutenção da tela Pedidos do ERP, com as telas de verdade (os arquivos na ordem do index.html) num
// navegador de mentira (jsdom), como o pedidos2.cjs. A lista é a do DaVinci (GET /api/pedidos-venda/manutencao,
// dublê em pedidos2_dubles.cjs; a rota de verdade, o Código/Custo e a gravação: tests/test_pedido_manutencao.py).
// Aqui: a lista e a ordem; o Código sempre sem a tag de envio (linha simples e kit, sem dica de armazém) e o Custo
// (e sem o Estoque); o menu do Técnico com o nome fora do
// cadastro; o Serviço vazio; o Valor aceito, recusado e o Esc; as larguras da M-703 e a rolagem para o lado (o que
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
const EU_PEDIDOS={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true},erp_pedidos:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,colunas:{}};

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
 assert.deepEqual(e.headers(),['Pedido marketplace','Descrição','Código','Custo','Técnico','Serviço','Valor','Finalizado']);
 assert.deepEqual(e.linhas(),['m1','m2','m3','m5','m4']);
 assert.equal(e.contagem(),'5 pedidos · 0 selecionados');
 assert.equal(d.querySelector('.pv-pager span').textContent,'1–5 de 5');
 // Pedido marketplace como o da Pedidos (mono, com o copiar), sem abrir o resumo; a dica diz o número do sistema.
 const pedido=e.row('m1').querySelector('td.pv-numero');
 assert.equal(pedido.querySelector('.pv-num').textContent,'2000018509205724');
 assert.equal(pedido.querySelector('.pv-num').getAttribute('title'),'No sistema: 313500');
 assert.equal(pedido.querySelector('[data-copy]').dataset.copy,'2000018509205724');
 assert.equal(pedido.querySelector('[data-pv-resumo]'),null);
 assert.deepEqual(['Descrição','Código','Custo','Técnico','Serviço','Valor','Finalizado'].map(c=>e.texto('m1',c)),['Uranyx F105 12.64 - Preto','dg010','1.720,00','Ozarias','—','70,00','Finalizar']);
 // M-695: a peça ainda com o técnico mostra o botão Finalizar (pedidos2-manutencao-finalizar-m695.cjs); sem ele, "—".
 assert.ok(e.row('m1').querySelector('[data-pm-finalizar="m1"]'));
 assert.deepEqual(['Técnico','Valor','Finalizado'].map(c=>e.texto('m2',c)),['Bogota','—','09/12/2026']);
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
 assert.equal(menu.querySelector('.pm-menu-nota').textContent,'"Bogota" está escrito no lançamento da Devolução e ainda não está no cadastro de técnicos.');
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

test('M-694: Serviço shows "—" and the menu the empty-registry text; with the registry, only the services of the piece cost center (Eletro without any: "Nenhum serviço de Eletro cadastrado ainda.")',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 assert.deepEqual(['m1','m2','m3','m4','m5'].map(id=>e.texto(id,'Serviço')),['—','—','—','—','—']);
 e.abrir('m1','serv');
 assert.deepEqual([...d.querySelectorAll('[data-pm-escolha]')].length,0);
 assert.equal(d.querySelector('.pm-menu-vazio').textContent,'Nenhum serviço cadastrado ainda. A lista vem do cadastro de serviços.');
 const c=await setup({servicos:[{nome:'Troca de tela',centro:'Celular'},{nome:'Troca de rodinha',centro:'Mala'},{nome:'Limpeza',centro:null}]});await c.entrar();
 c.abrir('m3','serv');
 assert.deepEqual([...c.d.querySelectorAll('[data-pm-escolha]')].map(x=>x.value),['Limpeza','Troca de rodinha']);
 c.d.querySelector('h1').click();c.abrir('m5','serv');
 assert.deepEqual([...c.d.querySelectorAll('[data-pm-escolha]')].map(x=>x.value),['Limpeza']);
 const s=await setup({servicos:[{nome:'Troca de tela',centro:'Celular'}]});await s.entrar();
 s.abrir('m5','serv');
 assert.equal(s.d.querySelector('.pm-menu-vazio').textContent,'Nenhum serviço de Eletro cadastrado ainda.');
 s.d.querySelector('h1').click();s.abrir('m1','serv');s.change(s.d.querySelector('[data-pm-escolha][value="Troca de tela"]'),true);await settle();
 assert.deepEqual(s.gravacoes(),[['m1',{servico:'Troca de tela'}]]);assert.equal(s.texto('m1','Serviço'),'Troca de tela');
});

test('M-694: Valor opens a 24px field ("0,00" placeholder); Enter or leaving writes (150 · 150,5 · 1.250,50 · 150.5), empty clears; "abc" and "12.34.5" are refused (Enter: stays open with the message; leaving: "Valor não gravado…" and back); Esc gives up',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 const lido=t=>plain(e.w.__pm.valorLido(t));
 assert.deepEqual(['150','150,5','1.250,50','150.5','1.234,56',' R$ 70,00 ',''].map(lido),[{valor:150},{valor:150.5},{valor:1250.5},{valor:150.5},{valor:1234.56},{valor:70},{vazio:true}]);
 assert.deepEqual(['abc','12.34.5','-5','1,2,3','150,555'].map(lido),[{erro:true},{erro:true},{erro:true},{erro:true},{erro:true}]);
 const campo=()=>d.querySelector('[data-pm-valor-campo]');
 // m2 sem valor: o campo vazio, com o "0,00" apagado, 24px, com o foco.
 d.querySelector('[data-pm-valor="m2"]').click();await settle(2);
 assert.deepEqual([campo().value,campo().placeholder,e.css(campo()).height],['','0,00','24px']);
 assert.equal(d.activeElement,campo());
 e.type(campo(),'1.250,50');e.key(campo(),'Enter');await settle();
 assert.deepEqual(e.gravacoes(),[['m2',{valor:1250.5}]]);assert.equal(campo(),null);assert.equal(e.texto('m2','Valor'),'1.250,50');
 // Recusado com Enter: fica aberto, com o aviso; nada vai ao DaVinci. Esc desiste.
 d.querySelector('[data-pm-valor="m1"]').click();await settle(2);
 assert.equal(campo().value,'70,00');
 e.type(campo(),'abc');e.key(campo(),'Enter');await settle();
 assert.ok(campo(),'fica aberto');assert.equal(campo().getAttribute('aria-invalid'),'true');assert.equal(campo().value,'abc');
 assert.equal(e.notice(),'Digite só o número, por exemplo 150,00.');
 e.key(campo(),'Escape');await settle();
 assert.equal(campo(),null);assert.equal(e.texto('m1','Valor'),'70,00');assert.equal(e.gravacoes().length,1);
 // Recusado ao sair: volta ao que era, com o aviso.
 d.querySelector('[data-pm-valor="m1"]').click();await settle(2);
 e.type(campo(),'12.34.5');campo().dispatchEvent(new e.w.FocusEvent('focusout',{bubbles:true}));await settle();
 assert.equal(campo(),null);assert.equal(e.texto('m1','Valor'),'70,00');
 assert.equal(e.notice(),'Valor não gravado: digite só o número, por exemplo 150,00.');assert.equal(e.gravacoes().length,1);
 // Sair com um valor bom grava; o mesmo valor não grava de novo; vazio apaga.
 d.querySelector('[data-pm-valor="m1"]').click();await settle(2);
 e.type(campo(),'150,5');campo().dispatchEvent(new e.w.FocusEvent('focusout',{bubbles:true}));await settle();
 assert.deepEqual(e.gravacoes().at(-1),['m1',{valor:150.5}]);assert.equal(e.texto('m1','Valor'),'150,50');
 d.querySelector('[data-pm-valor="m1"]').click();await settle(2);e.key(campo(),'Enter');await settle();
 assert.equal(e.gravacoes().length,2,'o mesmo valor não grava');
 d.querySelector('[data-pm-valor="m1"]').click();await settle(2);e.type(campo(),'');e.key(campo(),'Enter');await settle();
 assert.deepEqual(e.gravacoes().at(-1),['m1',{valor:null}]);assert.equal(e.texto('m1','Valor'),'—');
});

test('M-703: Produto shows one product per row on one line (no wrap, no "…"), as wide as the longest name; Técnico/Serviço 104/112 below (648 + longest)/0,77 and 11%/12% from there (redone when the window crosses it); when it does not fit the table scrolls sideways',async()=>{
 const e=await setup(),d=e.d;e.tela.lista=1390;await e.entrar();
 const linha=e.cell('m3','Descrição');
 assert.ok(linha.classList.contains('desc-inteira'));
 assert.equal(linha.querySelectorAll('.pv-linha').length,1);assert.equal(linha.querySelector('.pv-linha').textContent,MAIOR);
 assert.deepEqual([e.css(linha.querySelector('.pv-linha')).whiteSpace,e.css(linha.querySelector('.pv-linha')).display,e.css(linha).overflow],['nowrap','block','visible']);
 // Lista com 1.390px (≥ (648 + 384) / 0,77 ≈ 1.340): Produto 422, Técnico 153, Serviço 167, sem rolar.
 assert.deepEqual(['produto','tecnico','servico'].map(e.largura),['422px','153px','167px']);
 assert.equal(e.tabela().style.minWidth,'1390px');
 assert.ok(['m1','m2','m3','m4','m5'].every(id=>e.css(e.row(id)).height==='34px'));
 // 1.264px: Técnico 104 e Serviço 112; o Produto leva o resto (400), sem rolar.
 await e.janela(1264);
 assert.deepEqual(['produto','tecnico','servico'].map(e.largura),['400px','104px','112px']);
 assert.equal(e.tabela().style.minWidth,'1264px');
 // 1366 com o menu (lista 1.034px): a tabela fica com 1.248px e rola para o lado; o Produto não encolhe.
 await e.janela(1034);
 assert.deepEqual(['produto','tecnico','servico'].map(e.largura),['384px','104px','112px']);
 assert.equal(e.tabela().style.minWidth,'1248px');
 assert.match(e.css(d.querySelector('[data-pm-frame]')).overflowX,/auto|scroll/);
 // Volta a 1.390 ao mudar o tamanho da janela: refeitas.
 await e.janela(1390);
 assert.deepEqual(['produto','tecnico','servico'].map(e.largura),['422px','153px','167px']);
 // Técnico e Serviço: o nome inteiro em até 2 linhas na célula.
 const nome=e.cell('m1','Técnico');
 assert.equal(e.css(nome).whiteSpace,'normal');assert.equal(e.css(nome.querySelector('.pm-nome-texto')).webkitLineClamp||'2','2');
 // Coluna escondida no Layout sai da conta: sem o Custo, o Produto ganha os 96px.
 e.menu('layout');e.change(d.querySelector('[data-pm-coluna="custo"]'),false);await settle();
 assert.equal(e.col('custo'),null);assert.equal(e.largura('produto'),`${422+96}px`);
});

test('M-694: Excel brings the checked rows or, without, the filtered list (all pages), Pedido marketplace + the Layout columns in screen order; empty cells without "—"; Custo and Valor as numbers; consulta has no Excel',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 d.querySelector('[data-pm-excel]').click();await settle();
 assert.match(e.downloads[0],/^manutencao-\d{4}-\d{2}-\d{2}\.xlsx$/);
 const [cab,...linhas]=await planilha(e.blobs[0]);
 assert.deepEqual(cab,['Pedido marketplace','Descrição','Código','Custo','Técnico','Serviço','Valor','Finalizado']);
 assert.deepEqual(linhas.map(l=>l[0]),['2000018509205724','261028QWSD5BTF','261119P0T83BCG','2000019000000001','261026K38S60YH']);
 assert.deepEqual(linhas[0],['2000018509205724','Uranyx F105 12.64 - Preto','dg010',1720,'Ozarias',undefined,70]);
 assert.deepEqual(linhas[1],['261028QWSD5BTF','Uranyx A17 Pro Max 12.128 - Vermelho','dg023',940,'Bogota',undefined,undefined,'09/12/2026']);
 assert.ok(!JSON.stringify(linhas).includes('—'));
 // Custo e Valor com o formato de dinheiro (o estilo 2, centralizado = 5), número de verdade.
 const xml=Buffer.from(await e.blobs[0].arrayBuffer()).toString('utf8');
 assert.match(xml,/<c r="D2" s="5"><v>1720<\/v><\/c>/);assert.match(xml,/<c r="G2" s="5"><v>70<\/v><\/c>/);
 // Marcados (de qualquer página) e o Layout: sem o Serviço, na ordem da tela.
 e.change(d.querySelector('[data-pm-pick="m5"]'),true);
 e.menu('layout');e.change(d.querySelector('[data-pm-coluna="servico"]'),false);await settle();
 d.querySelector('[data-pm-excel]').click();await settle();
 const [cab2,...so]=await planilha(e.blobs[1]);
 assert.deepEqual(cab2,['Pedido marketplace','Descrição','Código','Custo','Técnico','Valor','Finalizado']);
 assert.deepEqual(so,[['2000019000000001','Liquidificador Turbo 700W','uaf012',89.9,'Ozarias',25,'03/12/2026']]);
});

test('M-694: own Layout (own keys, the Pedidos ones untouched): hide a column, "Filtrar" Técnico/Serviço ("—" + names A–Z), Finalizado ("—" + dates ↓), Código (without the tag, no note) and Produto by search, lists by the other filters; Layout full with a filter or a hidden column; bar Plataforma/Contas "(1)" and Data',async()=>{
 const ordem=JSON.stringify(['valor','produto','codigo','custo','tecnico','servico','finalizado']);
 const e=await setup({guardado:{'erp.pedidos2.manutencao.colunas_ordem':ordem}}),d=e.d;await e.entrar();
 assert.deepEqual(e.headers(),['Pedido marketplace','Valor','Descrição','Código','Custo','Técnico','Serviço','Finalizado'],'a ordem guardada (M-466)');
 const lay=e.menu('layout');
 assert.deepEqual([...lay.querySelectorAll('[data-pm-layout-linha]')].map(r=>r.dataset.pmLayoutLinha),['valor','produto','codigo','custo','tecnico','servico','finalizado']);
 assert.equal(lay.querySelectorAll('.ordem-alca').length,7);assert.ok(lay.querySelector('[data-pm-ordem-original]'));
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
 assert.deepEqual([...plat.querySelectorAll('[data-pm-opcao]')].map(c=>c.value),['Mercado Livre','Shopee','TikTok']);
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
 assert.deepEqual(e.headers(),['Pedido marketplace','Descrição','Código','Custo','Técnico','Serviço','Valor','Finalizado']);
 assert.equal(d.querySelector('[data-pm-pick],[data-pm-pick-todos],[data-pm-excel],[data-pm-abrir],[data-pm-valor],[data-pm-finalizar]'),null);
 assert.ok(d.querySelector('[data-pm-menu="layout"]'));
 assert.equal(d.querySelector('[data-pm-bar] ~ .lst-erro')?.textContent||'',''); assert.equal(e.contagem(),'5 pedidos');
 assert.deepEqual([e.texto('m1','Técnico'),e.texto('m1','Valor'),e.texto('m1','Finalizado')],['Ozarias','70,00','—']);
 assert.equal(e.calls(ROTA).filter(c=>c.method!=='GET').length,0);
 // Nem por fora: na consulta, gravar no lançamento não sai da tela (nivel.js); o DaVinci recusa também (403).
 await assert.rejects(e.w.fetch(`${ROTA}/m1`,{method:'PATCH',body:'{}'}),/Fora do acesso desta tela/);
 assert.equal(e.calls(`${ROTA}/`).length,0);
});
