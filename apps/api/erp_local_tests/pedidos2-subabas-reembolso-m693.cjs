// M-693 + M-696 (Prévia 130, Partes A e D, aprovadas pelo dono em 09/12/2026; 10/12/2026): a tela Pedidos do ERP
// com as telas de verdade (os arquivos na ordem do index.html) num navegador de mentira (jsdom), como o
// pedidos2.cjs. M-693: o título "Pedidos" (era "Pedidos de venda"), sem a frase de baixo dele e, no lugar dela, as
// subabas Manutenção | Pedidos (a Pedidos é a lista de sempre; a Manutenção, desde a M-694, a lista dela, que tem
// o teste próprio: pedidos2-manutencao-m694.cjs), e o menu
// que abre sempre na Pedidos. M-696: a coluna Reembolso logo depois do Total, com o Valor do conserto digitado na
// Manutenção (devolutions.custo_manutencao, POST /api/pedidos-venda/reembolso do DaVinci), no Layout e no Excel.
// O número na planilha (e a célula vazia sem valor) é do ERP: test_store_sales_excel.py; a rota, test_pedido_reembolso.py.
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
// sem o portão do DaVinci, a Manutenção). Os testes da lista partem da subaba Pedidos, como se a pessoa tivesse clicado
// nela; `entrada: true` = a abertura de verdade (com o Gerente: gerente-m724.cjs).
const codeNaPedidos=code.replace("let pvSubaba=null;","let pvSubaba='pedidos';");
assert.notEqual(codeNaPedidos,code,'pedidos2.js: a subaba nasce null (ainda não decidida)');
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=8)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const {fake}=require('./pedidos2_dubles.cjs');
const ORIGEM='http://127.0.0.1:8765';
// M-751 (11/12/2026): a coluna passou a ser a soma com sinal dos reembolsos do pedido (pedidos2-reembolsos-m748.cjs).
const DICA='Soma dos reembolsos do pedido (subaba Reembolsos)';

async function setup(opts={}){
 const address=opts.address||`${ORIGEM}/erp?embed=1#orders/store`;
 const dom=new JSDOM(html,{url:address,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake(opts);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const downloads=[];w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};
 w.HTMLAnchorElement.prototype.click=function(){downloads.push(this.download);};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 // `davinci`: a tela dentro do DaVinci (a janela em volta é a moldura de components/ErpTelas.vue).
 let pai=null;
 if(opts.davinci){pai=new JSDOM('<!doctype html><html><body></body></html>',{url:`${ORIGEM}/erp-pedidos`});doms.add(pai);Object.defineProperty(w,'parent',{value:pai.window,configurable:true});}
 // A subaba e a busca guardadas (os `let` das telas ficam dentro deste eval): só para conferir, sem mexer.
 w.eval((opts.entrada?code:codeNaPedidos)+';window.__pv={subaba:()=>pvSubaba,busca:()=>storeSalesQuery};');
 await settle();
 const e={dom,w,d,f,downloads,pai:pai?.window||null};
 e.calls=p=>f.calls.filter(c=>c.path===p);
 e.lists=()=>e.calls('/api/erp-local/store-sales/lista');
 e.reembolsos=()=>e.calls('/api/pedidos-venda/reembolso');
 e.headers=()=>[...d.querySelectorAll('table.pv-grid thead th:not(.pv-resto)')].map(th=>th.textContent.trim());
 e.row=n=>[...d.querySelectorAll('tr[data-pv-row]')].find(tr=>tr.dataset.pvRow.endsWith('|'+n));
 e.cell=(n,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return e.row(n).children[i];};
 e.css=el=>w.getComputedStyle(el);
 e.notice=()=>d.getElementById('notice').textContent;
 e.subabas=()=>[...d.querySelectorAll('#pv-subabas [data-pv-subaba]')].map(b=>[b.textContent,b.classList.contains('active'),b.getAttribute('aria-selected')]);
 e.ligada=()=>d.querySelector('#pv-subabas .active')?.textContent;
 e.aba=id=>{d.querySelector(`[data-pv-subaba="${id}"]`).click();};
 e.layout=()=>d.querySelector('[data-pv-menu-box="layout"]')||(d.querySelector('[data-pv-menu="layout"]').click(),d.querySelector('[data-pv-menu-box="layout"]'));
 // A mensagem como o navegador a entrega: com a origem e a janela que mandou.
 e.mensagem=(data,source=e.pai,origin=ORIGEM)=>{const ev=new w.Event('message');Object.defineProperties(ev,{data:{value:data},source:{value:source},origin:{value:origin}});w.dispatchEvent(ev);};
 return e;
}
// O Valor do conserto de dois pedidos da página: 310854 (pelo número do sistema) e 2611SEMNUMERO (sem número do
// sistema: casa pelo do marketplace, como o Chamado). O 311299 (261130KQCTTCRB) não tem lançamento: "—".
const REEMBOLSO={
 '310854':{valor:70,pedido_bling:'310854',pedido_marketplace:'2000016301250687'},
 '2611SEMNUMERO':{valor:1234.56,pedido_bling:null,pedido_marketplace:'2611SEMNUMERO'},
};

test('M-693 + M-792: the title is "Pedidos" (menu too), the phrase under it is gone, and in its place the subtabs (the fixed order Gerente | Logística | Manutenção | Pedidos | Reembolsos, each for who has it; here Manutenção | Pedidos | Reembolsos, Pedidos on) sit before the bar, drawn like the Estoque tabs in the theme color; header, subtabs, bar and list start at the same 10px',async()=>{
 const e=await setup(),d=e.d;
 assert.equal(d.querySelector('header h1').textContent,'Pedidos');assert.equal(d.getElementById('subtitle').textContent,'');
 assert.equal(d.querySelector('[data-menu-target="orders"]').textContent,'Pedidos','Vendas › Gestão › Pedidos');
 assert.doesNotMatch(d.body.textContent,/Pedidos de venda/);
 assert.equal(d.querySelector('[data-pv-dica],.pv-dica'),null);assert.doesNotMatch(d.getElementById('content').textContent,/Clique no pedido/);
 // As subabas: só os nomes, na ordem fixa (M-792: Gerente | Envios Melhor Envio | Logística | Manutenção | Pedidos | Reembolsos; o ERP sem o
 // portão não tem o Gerente; a Logística, M-794, aparece no Pedidos inteiro), a Pedidos ligada; logo antes da barra, no
 // topo da lista.
 assert.deepEqual(e.subabas(),[['Envios Melhor Envio',false,'false'],['Logística',false,'false'],['Manutenção',false,'false'],['Pedidos',true,'true'],['Reembolsos',false,'false']]);
 const fila=d.getElementById('pv-subabas');
 assert.equal(fila.getAttribute('role'),'tablist');assert.equal(d.querySelector('.pv-list').firstElementChild,fila);assert.equal(fila.nextElementSibling,d.getElementById('pv-bar'));
 assert.ok(d.querySelector('table.pv-grid'),'a Pedidos é a lista de sempre');
 // O desenho das abas do Estoque (#products-view-tabs): 14px/400, 34px, 6px 12px, raio 8px, borda fina cinza, 8px entre elas, 16px até a barra.
 const b=fila.querySelector('[data-pv-subaba="manutencao"]'),cb=e.css(b);
 assert.deepEqual([cb.height,cb.fontSize,cb.fontWeight,cb.paddingTop,cb.paddingRight,cb.paddingBottom,cb.paddingLeft,cb.borderRadius,cb.borderTopWidth,cb.borderTopStyle,cb.borderTopColor],
  ['34px','14px','400','6px','12px','6px','12px','8px','1px','solid','rgb(229, 231, 235)']);
 assert.equal(e.css(fila).marginBottom,'16px');assert.match(realCss,/\.pv-subabas\{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 16px\}/);
 // A ligada na cor do tema (e a letra do tema: preta no Amarelo), também com o mouse em cima; nenhuma cor escrita.
 const ligada=/\.pv-subabas button\.active,\.pv-subabas button\.active:hover\{([^}]*)\}/.exec(realCss)[1];
 assert.match(ligada,/background:var\(--tema\);border-color:var\(--tema\);color:var\(--tema-sobre\)/);assert.doesNotMatch(ligada,/#|rgb/);
 // O cabeçalho com 10px à esquerda, como o #content (subabas, barra e lista).
 assert.equal(e.css(d.querySelector('.workspace header')).paddingLeft,'10px');assert.equal(e.css(d.getElementById('content')).paddingLeft,'10px');
});

test('M-693 + M-792: Manutenção shows its own list (M-694: its bar and its one DaVinci reading; the Pedidos list, bar and readings stay with Pedidos); back by the subtab; the browser back returns to the subtab before; the menu entries open on the entry subtab (Vendas › Gestão, the DaVinci frame on re-entry) and the "V 310306" of stock goes straight to Pedidos',async()=>{
 const e=await setup({davinci:true}),d=e.d,listas=e.lists().length,leituras=e.f.calls.length;
 e.aba('manutencao');await settle();
 assert.deepEqual(e.subabas(),[['Envios Melhor Envio',false,'false'],['Logística',false,'false'],['Manutenção',true,'true'],['Pedidos',false,'false'],['Reembolsos',false,'false']]);
 // M-694 (10/12/2026): no lugar do aviso, a lista da Manutenção, com a barra dela logo depois das subabas; nada
 // da lista da Pedidos (nem a barra, nem as linhas).
 assert.equal(d.querySelector('[data-pv-manutencao-espera]'),null);assert.ok(d.querySelector('table[data-pm-grid]'));
 assert.equal(d.querySelector('tr[data-pv-row]'),null);assert.equal(d.getElementById('pv-bar'),null);
 assert.equal(d.querySelector('[data-pv-manutencao]').firstElementChild,d.getElementById('pv-subabas'));
 assert.equal(d.getElementById('pv-subabas').nextElementSibling,d.getElementById('pm-bar'));
 assert.equal(d.querySelector('header h1').textContent,'Pedidos');assert.equal(e.css(d.querySelector('.workspace header')).paddingLeft,'10px');
 // M-694: trocar de subaba lê só a lista da Manutenção (no DaVinci); nada da Pedidos.
 assert.deepEqual(e.f.calls.slice(leituras).map(c=>[c.method,c.path]),[['GET','/api/pedidos-venda/manutencao']]);
 // De volta pela subaba: a lista como estava, sem pedir de novo.
 e.aba('pedidos');await settle();
 assert.equal(e.ligada(),'Pedidos');assert.equal(d.querySelectorAll('tr[data-pv-row]').length,5);assert.equal(e.lists().length,listas);
 // O Voltar do navegador volta à subaba de antes.
 e.aba('manutencao');await settle();e.aba('pedidos');await settle();
 const volta=new Promise(r=>e.w.addEventListener('popstate',()=>setTimeout(r,0),{once:true}));e.w.history.back();await volta;await settle();
 assert.equal(e.ligada(),'Manutenção','o passo de antes');
 // M-792: Vendas › Gestão › Pedidos: a subaba de ENTRADA (o Gerente; sem ele, a 1ª que a pessoa vê: aqui, sem o
 // portão do DaVinci, a Logística, M-794; a Envios Melhor Envio, 13/12/2026, nunca é a de entrada). Da Pedidos, volta para ela.
 d.querySelector('[data-menu-target="orders"]').click();await settle();
 assert.equal(e.ligada(),'Logística');assert.ok(d.querySelector('table[data-pl-grid]'));
 // O DaVinci guarda o quadro carregado; ao entrar de novo em Pedidos pelo menu dele, a moldura avisa: a de entrada.
 e.aba('pedidos');await settle();
 e.mensagem({tipo:'erp-entrou-pedidos'},{postMessage(){}});e.mensagem({tipo:'erp-entrou-pedidos'},e.pai,'https://outro.test');e.mensagem({tipo:'outra-coisa'});await settle();
 assert.equal(e.ligada(),'Pedidos','só a mensagem do próprio site, vinda da moldura');
 e.mensagem({tipo:'erp-entrou-pedidos'});await settle();
 assert.equal(e.ligada(),'Logística');assert.ok(d.querySelector('table[data-pl-grid]'));
 // Já na de entrada, a mensagem não redesenha nada.
 const antes=e.f.calls.length;e.mensagem({tipo:'erp-entrou-pedidos'});await settle();
 assert.equal(e.ligada(),'Logística');assert.equal(e.f.calls.length,antes);
 // O "V 310306" do estoque (e o pedido aberto pelo DaVinci): DIRETO na subaba Pedidos (pvSubabaPedidos), com a busca.
 e.mensagem({tipo:'erp-abrir-pedido',numero:'310854'});await settle(12);await wait(20);
 assert.deepEqual([e.w.__pv.subaba(),e.w.__pv.busca()],['pedidos','310854']);
 assert.equal(e.ligada(),'Pedidos');
});

test('M-693 + M-792: the ERP opened alone keeps its tabs, and its left menu opens Pedidos on the entry subtab (no Gerente outside DaVinci: the first one the person sees)',async()=>{
 const e=await setup({address:`${ORIGEM}/#orders`,consulta:false,entrada:true}),d=e.d;
 assert.equal(e.w.__pv.subaba(),null,'antes do 1º desenho da Pedidos, ainda não decidida');
 d.querySelector('nav [data-page=orders]').click();d.querySelector('[data-sales-view=store]').click();await settle();
 assert.equal(e.ligada(),'Logística');assert.equal(d.getElementById('pv-subabas').nextElementSibling,d.getElementById('pl-bar'));
 e.aba('pedidos');await settle();assert.equal(e.ligada(),'Pedidos');assert.equal(d.getElementById('pv-subabas').nextElementSibling,d.getElementById('pv-bar'));
 d.querySelector('nav [data-page=orders]').click();await settle();
 assert.equal(e.ligada(),'Logística');assert.ok(d.querySelector('table[data-pl-grid]'));
});

test('M-696 (M-786: Reembolso opens the Devolução group, after the Envio columns): Reembolso (96px, right-aligned like Total, on by default) with the repair value read from DaVinci for the orders of the page — 70,00 by the system number, 1.234,56 by the marketplace one, "—" without; the tip says where it comes from; Atualizar brings the new value; without the route, "—" and why',async()=>{
 const e=await setup({reembolso:REEMBOLSO}),d=e.d;
 // M-786: o Layout em grupos — o Reembolso abre o grupo Devolução, o último; o Total fica no grupo Pedido.
 // M-836: a coluna Devolução (o Iniciar) fecha o grupo, depois do Reembolso (Chamado e Vídeo vêm desligados).
 const h=e.headers();assert.deepEqual(h.slice(-2),['Reembolso','Devolução']);assert.ok(h.indexOf('Total (R$)')<h.indexOf('Status'));
 const th=d.querySelector('table.pv-grid th[data-column="reembolso"]');
 assert.ok(th.classList.contains('pv-right'));assert.equal(th.title,DICA);
 assert.equal(e.css(d.querySelector('table.pv-grid col.pv-col-reembolso')).width,'96px');
 // Uma leitura para a página: o número do sistema e o do marketplace de cada pedido.
 assert.deepEqual(e.reembolsos().map(c=>[c.method,c.credentials]),[['POST','same-origin']]);
 const numeros=e.reembolsos()[0].body.numeros;
 assert.ok(['310854','2000016301250687','2611SEMNUMERO','311299','261130KQCTTCRB'].every(n=>numeros.includes(n)));
 const kit=e.cell('2000016301250687','Reembolso');
 // M-751: a célula inteira é um texto clicável (pv-link) com a dica; o valor, positivo, em verde.
 const botao=kit.querySelector('button.pv-link[data-pv-reembolso-abrir]');
 assert.deepEqual([kit.textContent,kit.className,botao.title,botao.dataset.pvReembolsoAbrir,botao.querySelector('.pr-valor').className],['70,00','pv-right pv-reembolso-celula',DICA,'2000016301250687','pr-valor is-pos']);
 assert.equal(e.cell('2611SEMNUMERO','Reembolso').textContent,'1.234,56','sem número do sistema, pelo do marketplace');
 const sem=e.cell('261130KQCTTCRB','Reembolso');assert.deepEqual([sem.textContent,sem.className,sem.querySelector('button.pv-link').title],['—','pv-right pv-reembolso-celula',DICA]);
 assert.equal(e.cell('2000016301250687','Total (R$)').textContent,'1.315,61','o Total não muda: o Reembolso não entra em conta nenhuma');
 // O valor é lido sempre da Manutenção: mudou lá, o Atualizar traz o novo. Redesenhar sem nova leitura não relê.
 d.querySelector('[data-pv-menu="layout"]').click();await settle();d.querySelector('[data-pv-menu="layout"]').click();await settle();
 assert.equal(e.reembolsos().length,1,'redesenhar não lê de novo');
 e.f.reembolso['310854'].valor=95.5;d.querySelector('[data-pv-refresh]').click();await settle(12);
 assert.equal(e.cell('2000016301250687','Reembolso').textContent,'95,50');assert.equal(e.reembolsos().length,2);
 // Sem a rota (a API antiga ou fora do ar): "—" e o motivo na dica.
 const x=await setup({reembolsoErro:true});
 const c=x.cell('2000016301250687','Reembolso');assert.deepEqual([c.textContent,c.querySelector('button.pv-link').title],['—','Não foi possível ler o Reembolso agora.']);
});

test('M-696: the Excel takes Reembolso in its place of the screen (M-786: the Devolução group, the last), as numbers of every order with a value (the ERP writes the number, an empty cell without one); with the column off, none of it; without the reading, it says why',async()=>{
 const e=await setup({reembolso:REEMBOLSO}),d=e.d;
 d.querySelector('[data-pv-excel]').click();await settle(12);
 const x=e.calls('/api/erp-local/store-sales/excel').at(-1).body;
 assert.deepEqual(x.colunas,['pedido_marketplace','data','cliente','plataforma','conta','situacao','total','previsao_entrega','reembolso']);
 assert.deepEqual(x.reembolsos,{'310854':70,'2000016301250687':70,'2611SEMNUMERO':1234.56},'número, nunca "70,00" nem "—"');
 assert.deepEqual(e.reembolsos().at(-1).body,{numeros:null},'a planilha passa da página: todos os pedidos com valor');
 assert.deepEqual(e.downloads,['pedidos.xlsx']);
 // Ninguém com valor: sem `reembolsos` (o ERP deixa as células vazias).
 e.f.reembolso={};d.querySelector('[data-pv-excel]').click();await settle(12);
 const vazio=e.calls('/api/erp-local/store-sales/excel').at(-1).body;assert.ok(vazio.colunas.includes('reembolso'));assert.equal('reembolsos' in vazio,false);
 // Sem a leitura: a planilha não sai com o Reembolso em branco; diz o motivo.
 e.f.reembolsoErro=true;const planilhas=e.calls('/api/erp-local/store-sales/excel').length;
 d.querySelector('[data-pv-excel]').click();await settle(12);
 assert.equal(e.calls('/api/erp-local/store-sales/excel').length,planilhas);assert.equal(e.notice(),'Não foi possível ler o Reembolso agora.');
 // Desligada no Layout: nem a coluna nem a leitura.
 e.f.reembolsoErro=false;e.layout();const caixa=d.querySelector('[data-pv-column="reembolso"]');caixa.checked=false;caixa.dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle();
 const lidas=e.reembolsos().length;d.querySelector('[data-pv-excel]').click();await settle(12);
 const sem=e.calls('/api/erp-local/store-sales/excel').at(-1).body;
 assert.equal(sem.colunas.includes('reembolso'),false);assert.equal('reembolsos' in sem,false);assert.equal(e.reembolsos().length,lidas);
});

test('M-696: Layout has Reembolso (M-786: the first of the Devolução group), on by default, with the tip; turning it off hides the column and keeps the choice in this browser; turning it on reads again for the page',async()=>{
 const e=await setup({reembolso:REEMBOLSO}),d=e.d;
 const linhas=[...e.layout().querySelectorAll('[data-pv-layout-row]')].map(r=>[r.dataset.pvLayoutRow,r.querySelector('input').checked]);
 const grupo=[...d.querySelectorAll('[data-pv-layout-grupo="devolucao"] [data-pv-layout-row]')].map(r=>r.dataset.pvLayoutRow);
 assert.deepEqual(grupo,['reembolso','chamado','video_devolucao','devolucao']);assert.deepEqual(linhas.find(([k])=>k==='reembolso'),['reembolso',true]);
 const linha=d.querySelector('[data-pv-layout-row="reembolso"]');
 assert.equal(linha.querySelector('label').textContent,'Reembolso');assert.equal(linha.querySelector('label').title,DICA);
 assert.ok(linha.querySelector('[data-pv-ordem="reembolso"]'),'arrasta como as outras');assert.equal(linha.querySelector('[data-pv-layout-filter]'),null,'sem Filtrar');
 const caixa=linha.querySelector('[data-pv-column="reembolso"]');caixa.checked=false;caixa.dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle();
 assert.equal(e.headers().includes('Reembolso'),false);assert.equal(JSON.parse(e.w.localStorage.getItem('erp.pedidos2.colunas')).reembolso,false);
 assert.equal(d.querySelector('table.pv-grid').style.getPropertyValue('--pv-outras'),`${34+214+88+210+84+170+196+96+96+104+104+104}px`,'sem ela, as outras sem os 96px (M-836: +104 da Devolução)');
 const lidas=e.reembolsos().length;
 const outra=d.querySelector('[data-pv-column="reembolso"]');outra.checked=true;outra.dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle();
 assert.equal(e.cell('2000016301250687','Reembolso').textContent,'70,00');assert.equal(e.reembolsos().length,lidas,'a mesma leitura da página');
});
