// Pedidos 2 (M-176…M-180, 29/11/2026): a lista das contas, a barra, o Layout, o Excel e os painéis de
// 480px (Situações do pedido, Pedido N e o Alterar), com as telas de verdade do ERP (os arquivos na
// ordem do index.html) num navegador de mentira (jsdom). Nada sai daqui: o fetch dublê responde com os
// formatos do contrato (contrato_M172_M182.md §4.3, §5, §7.1–7.5; pedidos2_dubles.cjs) e guarda cada chamada.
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
// aberto sozinho, a Manutenção). Os testes deste arquivo são da LISTA: a tela já começa na subaba Pedidos, como se a
// pessoa tivesse clicado nela. `entrada: true` = a abertura de verdade (a entrada tem os testes dela em
// pedidos2-subabas-reembolso-m693.cjs e gerente-m724.cjs).
const codeNaPedidos=code.replace("let pvSubaba=null;","let pvSubaba='pedidos';");
assert.notEqual(codeNaPedidos,code,'pedidos2.js: a subaba nasce null (ainda não decidida)');
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=8)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const wait=ms=>new Promise(r=>setTimeout(r,ms));

const {VORTAN,FORPAPER,MARQUEZINI,ALTERACAO,NOITE,COPIA_LIDA,RESUMO,fake}=require('./pedidos2_dubles.cjs');

async function setup(opts={}){
 const address=opts.address||'http://127.0.0.1:8765/erp?embed=1#orders/store';
 // `portao`: atrás do portão do DaVinci (o /me decide o nível); `prepara`: o dublê antes de a tela abrir; `cauda`: código a mais no mesmo eval.
 const dom=new JSDOM(opts.portao?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html,{url:address,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake(opts);opts.prepara?.(f);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const downloads=[];w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};
 // O PDF das etiquetas baixa pelo endereço do servidor (16/12/2026), com o nome que o servidor dá.
 w.HTMLAnchorElement.prototype.click=function(){const m=/\/api\/estoque\/pedidos\/etiquetas\/baixar\/([\w-]+)$/.exec(this.href);downloads.push(m&&!this.target&&this.hasAttribute('download')?`${m[1]}.pdf`:this.download);};
 if(opts.css!==false){const st=d.createElement('style');st.textContent=realCss;d.head.append(st);}
 w.fetch=(url,options)=>f.handle(url,options);
 // `tema`: a tela dentro de um DaVinci de mentira (a janela em volta), com o <html data-tema="…"> da pessoa.
 let pai=null;if('tema' in opts){pai=new JSDOM('<!doctype html><html><body></body></html>',{url:'http://127.0.0.1:8765/erp-pedidos'});doms.add(pai);if(opts.tema)pai.window.document.documentElement.setAttribute('data-tema',opts.tema);Object.defineProperty(w,'parent',{value:pai.window,configurable:true});}
 // `hold`: caminhos cuja resposta fica presa desde a abertura (para ver a tela antes de chegarem).
 for(const p of opts.hold||[])f.hold(p);
 // `guardado`: o que o navegador da pessoa já tinha (as escolhas do Layout).
 for(const [k,v] of Object.entries(opts.guardado||{}))w.localStorage.setItem(k,v);
 w.eval((opts.entrada?code:codeNaPedidos)+(opts.cauda||''));
 await settle();
 const e={dom,w,d,f,downloads};
 e.pai=pai?pai.window.document.documentElement:null;e.tema=()=>d.documentElement.getAttribute('data-tema');e.cor=nome=>w.getComputedStyle(d.documentElement).getPropertyValue(nome).trim();
 e.lists=()=>f.calls.filter(c=>c.path==='/api/erp-local/store-sales/lista');
 e.last=()=>e.lists().at(-1).body;
 e.calls=p=>f.calls.filter(c=>c.path===p);
 e.headers=()=>[...d.querySelectorAll('table.pv-grid thead th:not(.pv-resto)')].map(th=>th.textContent.trim());
 e.row=n=>[...d.querySelectorAll('tr[data-pv-row]')].find(tr=>tr.dataset.pvRow.endsWith('|'+n));
 e.cell=(n,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return e.row(n).children[i];};
 e.bar=()=>[...d.querySelectorAll('#pv-bar > .catalog-bar-filter > button, #pv-bar > button')].map(b=>b.textContent.trim());
 e.menu=key=>{d.querySelector(`[data-pv-menu="${key}"]`).click();return d.querySelector(`[data-pv-menu-box="${key}"]`);};
 e.change=(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
 e.type=(el,value)=>{el.focus();el.value=value;el.dispatchEvent(new w.Event('input',{bubbles:true}));};
 e.key=(el,key)=>el.dispatchEvent(new w.KeyboardEvent('keydown',{key,bubbles:true}));
 e.option=(attr,key,value)=>d.querySelector(`[${attr}="${key}"][value="${value}"]`);
 e.columns=keys=>{if(!d.querySelector('[data-pv-menu-box="layout"]'))d.querySelector('[data-pv-menu="layout"]').click();for(const k of keys)e.change(d.querySelector(`[data-pv-column="${k}"]`),true);};
 e.filter=key=>{if(!d.querySelector('[data-pv-menu-box="layout"]'))d.querySelector('[data-pv-menu="layout"]').click();if(!d.querySelector(`[data-pv-layout-box="${key}"]`))d.querySelector(`[data-pv-layout-filter="${key}"]`).click();return d.querySelector(`[data-pv-layout-box="${key}"]`);};
 e.notice=()=>d.getElementById('notice').textContent;
 e.css=el=>w.getComputedStyle(el);
 e.panel=()=>d.getElementById('pv-painel');
 // M-888: as abas da ficha do pedido (Pedido | Produto | Cupom).
 e.aba=id=>d.querySelector(`#pv-painel [data-pv-aba="${id}"]`);e.abaPainel=id=>d.getElementById(`pv-aba-painel-${id}`);
 // M-818 (12/12/2026): o nome do cliente abre o resumo (o mesmo painel do número); a ficha "Pedido de venda" de tela cheia
 // (store-sales.js) deixou de abrir pela Pedidos, mas continua no código: os testes dela a abrem como o store-sales.js
 // espera, por um [data-store-sale] clicado (a venda da linha `n`; sem ela, a da 1ª linha).
 e.abrirFicha=n=>{const tr=n?e.row(n):d.querySelector('tr[data-pv-row]'),v=f.vendas.find(x=>tr.dataset.pvRow===`${x.channel}|${x.store_id}|${x.number}`);assert.ok(v,'a venda da linha');const b=d.createElement('button');b.type='button';b.dataset.storeSale=JSON.stringify({channel:v.channel,store:v.store_id,number:v.number});d.body.append(b);b.click();b.remove();};
 e.panelRows=()=>[...e.panel().querySelectorAll('tbody tr')].map(tr=>[...tr.children].map(td=>td.textContent.trim()));
 return e;
}

// A largura do Status como o jsdom a devolve (ele não resolve var(); o navegador dá 150 a 320px).
// M-696 (10/12/2026): 1408px = as outras colunas padrão com o Reembolso (eram 1312). M-785 (11/12/2026): 1492px com a Plataforma (84).
const PV_STATUS_LARGURA='clamp(150px,calc(100vw - var(--pv-outras,1492px) - 48px),320px)';
// M-1045 (Prévia 185): o título do painel leva o símbolo da plataforma; o svg da Shopee e da Temu tem letra ("S", "T"),
// que entra no textContent. O título sem o símbolo e o nº à parte (.pv-pedido-num).
const semSimbolo=h=>{const c=h.cloneNode(true);c.querySelectorAll('.store-mark,.pv-plataforma-inicial').forEach(x=>x.remove());return c.textContent;};
const tituloCom=(h,rotulo,numero)=>{assert.equal(semSimbolo(h),`${rotulo} ${numero}`);assert.equal(h.querySelector('.pv-pedido-num').textContent,numero);assert.ok(h.querySelector('.pv-pedido-marca .store-mark'),'o símbolo da plataforma no título');};
test('Vendas presenciais distintas abrem e exportam pelo número do Bling, sem preencher Pedido marketplace',async()=>{
 const store='205975478',numeros=['812311','812312'];
 const e=await setup({prepara(f){
  f.vendas=numeros.map(bling_number=>({...f.vendas[0],channel:'presencial',store_id:store,store:'Venda Presencial',plataforma:'Presencial',number:'',bling_number,source:'bling_copy',copia:true}));
  f.total=f.vendas.length;
 }});
 const {d}=e;
 const chave=n=>'presencial|'+store+'|'+n;
 for(const n of numeros){
  const row=e.row(n);
  assert.equal(row.dataset.pvRow,chave(n));
  // M-1045 (Prévia 185): o balcão mostra o nº que a venda já tem (antes "Ver resumo"), com o copiar, sem símbolo.
  assert.equal(e.cell(n,'Pedido marketplace').textContent,n);
  assert.equal(row.querySelector('[data-pv-situacoes],[data-pv-imprimir]'),null);
  assert.equal(row.querySelector('[data-copy]').dataset.copy,n);
  assert.equal(e.cell(n,'Pedido marketplace').querySelector('.store-mark,.pv-plataforma-inicial'),null);
  assert.equal(row.querySelector('[data-pv-pick]').getAttribute('aria-label'),'Marcar o pedido '+n);
  e.change(row.querySelector('[data-pv-pick]'),true);
 }
 d.querySelector('[data-pv-excel]').click();await settle();
 assert.deepEqual(e.calls('/api/erp-local/store-sales/excel').at(-1).body.marcados,numeros.map(number=>({channel:'presencial',store_id:store,number})));
 for(const n of numeros){
  e.row(n).querySelector('[data-pv-resumo]').click();await settle();
  assert.deepEqual(e.calls('/api/erp-local/store-sales/resumo').at(-1).params,{channel:'presencial',store,number:n});
  assert.equal(d.querySelector('#pv-painel-titulo').textContent,'Pedido '+n);
  assert.equal(d.querySelector('#pv-painel-titulo [data-copy]').dataset.copy,n);
  assert.equal(d.querySelector('#pv-painel-titulo .store-mark,#pv-painel-titulo .pv-plataforma-inicial'),null,'balcão: sem símbolo');
  const campos=Object.fromEntries([...d.querySelectorAll('#pv-painel .pv-campo')].map(el=>[el.querySelector('.pv-rotulo').textContent,el.querySelector('.pv-valor').textContent]));
  // M-787: a ficha no painel. M-1045: sem pedido na conta, o "Número do pedido" é o nº que a venda já tem (antes "—").
  assert.equal(campos['Número do pedido'],n);assert.equal(campos['Origem canal venda'],'Presencial');
  assert.equal(d.querySelector('[data-pv-alterar],[data-pv-incluir],[data-pv-tirar]'),null);
  d.querySelector('#pv-painel-fechar').click();
 }
});
test('M-176: Pedidos 2 opens on the new bar with Situação (1) and 197 pedidos; no strip, tabs, rail, subtitle or corner Atualizar; nothing says loja or Bling',async()=>{
 const e=await setup(),d=e.d;
 assert.equal(d.body.dataset.screen,'orders');assert.equal(d.body.dataset.ordersView,'store');
 assert.deepEqual(e.lists().map(c=>c.body),[{situacoes:[6],offset:0,limit:50}],'abre só em Em aberto, 50 por página');
 assert.equal(e.lists()[0].headers['X-ERP-Local'],'1');
 const search=d.querySelector('#pv-bar [name=query]');
 assert.equal(search.placeholder,'Buscar por número ou nome...');
 // M-1047 (Prévia 185): a plataforma primeiro, sem "no sistema"; a busca segue achando os dois números.
 assert.equal(search.title,'Número do pedido na plataforma (aceita também o número antigo), cliente, conta, código ou produto');
 // 03/12/2026: a Logística saiu da barra (foi para o Layout, coluna e "Filtrar").
 assert.deepEqual(e.bar(),['Plataforma','Contas','Equipes','Situação (1)','Corte','Etiqueta','Data','Layout','Excel','Atualizar']);
 assert.ok(d.querySelector('[data-pv-menu="situacao"]').classList.contains('is-filtered'));
 assert.ok(d.querySelector('[data-pv-refresh]').classList.contains('catalog-bar-primary'));
 assert.equal(d.querySelector('[data-pv-count]').textContent,'197 pedidos · 0 selecionados');
 // Saem: faixa, "…", frase, "Todas as lojas", Atualizar do canto, painel da direita, abas.
 // M-693 (10/12/2026): o título é "Pedidos" (era "Pedidos de venda").
 assert.equal(d.getElementById('title').textContent,'Pedidos');assert.equal(d.getElementById('subtitle').textContent,'');
 assert.equal(e.css(d.getElementById('environment')).display,'none');assert.equal(e.css(d.getElementById('refresh')).display,'none');
 assert.equal(e.css(d.getElementById('subtitle')).display,'none');assert.equal(e.css(d.getElementById('action-rail')).display,'none');
 assert.equal(d.getElementById('action-rail').innerHTML,'');assert.equal(d.getElementById('header-store'),null);
 assert.equal(d.querySelector('main .reference-tabs'),null);assert.equal(d.querySelector('#store-labels-print'),null);
 const h1=e.css(d.querySelector('header h1'));
 assert.deepEqual([h1.fontSize,h1.fontWeight,h1.lineHeight,h1.letterSpacing],['22px','600','27.5px','-0.55px']);
 // Colunas e larguras do pedido, caixinha e Pedido marketplace fixos (30/11/2026: o pedido é o da conta;
 // o Número do sistema virou coluna do Layout, desmarcada).
 // 01/12/2026: "Previsão de entrega" (o dia que a loja promete ao comprador) entra depois de Situação, já marcada.
 // 01/12/2026: "Status" (o status na plataforma, da Logística) entra entre Situação e a previsão, já marcada.
 // M-696 (10/12/2026): "Reembolso" (o Valor do conserto da Manutenção) logo depois do Total, já marcada.
 // M-785 e M-786 (11/12/2026): a Plataforma antes da Conta, e as colunas na ordem dos grupos do Layout (M-911: 6).
 assert.deepEqual(e.headers(),M786_VISTAS_TITULOS);
 assert.equal(d.querySelector('table.pv-grid th[data-column="previsao_entrega"]').title,'Previsão de entrega','o nome inteiro na dica');
 assert.equal(d.querySelector('table.pv-grid th[data-column="status"]').title,'Status na plataforma');
 // 30/11/2026: a soma das colunas é a largura MÍNIMA (abaixo dela a moldura rola); a tabela ocupa a moldura
 // inteira e a sobra vai toda para a coluna do resto (a última, vazia e sem largura): o cabeçalho e as
 // linhas vão até a borda da moldura e as larguras pedidas valem em qualquer tela.
 const tabela=d.querySelector('table.pv-grid');
 // M-696: +96px do Reembolso (a largura do Total).
 assert.equal(tabela.style.minWidth,`${34+214+88+210+84+170+196+96+150+96+104+104+96+104}px`);assert.equal(tabela.style.width,'100%');
 // O Status (9ª desde a Plataforma da M-785) usa a sobra das outras colunas à vista (--pv-outras): o jsdom não
 // resolve var() e devolve a regra; num navegador de verdade ela dá 150 a 320px (medido no E2E da Logística no
 // Layout, 03/12/2026).
 const larguras=[...tabela.querySelectorAll('col')].map(c=>e.css(c).width);
 assert.deepEqual(larguras.filter((_,i)=>i!==8),['34px','214px','88px','210px','84px','170px','196px','96px','96px','104px','104px','104px','96px','auto']);assert.equal(larguras[8],PV_STATUS_LARGURA);
 assert.equal(tabela.style.getPropertyValue('--pv-outras'),`${34+214+88+210+84+170+196+96+96+104+104+104+96}px`,'as outras colunas padrão: 1596px (M-836: com a Devolução)');
 assert.equal(tabela.querySelector('col:last-child').className,'pv-col-resto');
 const ultimas=[tabela.querySelector('thead tr'),...tabela.querySelectorAll('tbody tr')].map(tr=>tr.lastElementChild);
 assert.equal(ultimas.length,6);assert.ok(ultimas.every(c=>c.classList.contains('pv-resto')&&c.textContent===''&&c.getAttribute('aria-hidden')==='true'&&e.css(c).paddingLeft==='0px'));
 assert.ok([...tabela.querySelectorAll('tr')].every(tr=>tr.children.length===15),'uma célula por coluna');
 // 03/12/2026 (pedido do dono): com o painel fechado a lista vai até o fim da tela (como a de Estoque), sem
 // lugar guardado para o painel. Aberto o painel, o conteúdo recua 480px e a lista encolhe; fechado, volta.
 // M-693 (10/12/2026): a dica de antes da barra saiu; no lugar dela, as subabas Manutenção | Pedidos.
 const split=d.querySelector('.pv-list > .pv-split'),subabas=d.querySelector('.pv-list > #pv-subabas'),recuo=()=>e.css(d.getElementById('content')).paddingRight;
 assert.equal(e.css(split).gridTemplateColumns,'minmax(0,1fr)');assert.equal(split.children.length,1,'sem coluna guardada para o painel');assert.equal(d.querySelector('.pv-lado'),null);
 assert.ok(split.querySelector(':scope > .pv-split-list > [data-pv-frame]')&&split.querySelector(':scope > .pv-split-list > .pv-pager'));
 assert.equal(d.getElementById('pv-bar').closest('.pv-split'),null,'a barra fica fora do corte');
 assert.equal(d.querySelector('[data-pv-dica]'),null);assert.doesNotMatch(d.getElementById('content').textContent,/Clique no pedido/);
 assert.equal(subabas.nextElementSibling,d.getElementById('pv-bar'),'as subabas ficam antes da barra');
 const fechado=recuo();assert.notEqual(fechado,'494px');
 e.cell('2000019863142634','Situação').querySelector('[data-pv-situacoes]').click();await settle();
 assert.equal(recuo(),'494px','com o painel aberto a lista encolhe');assert.equal(e.css(d.querySelector('.pv-split')).gridTemplateColumns,'minmax(0,1fr)');assert.ok(d.querySelector('.pv-list > #pv-subabas'),'as subabas seguem no lugar');
 d.querySelector('[data-pv-painel-fechar]').click();assert.equal(recuo(),fechado,'fechado, a lista volta até o fim');
 assert.equal(e.css(d.querySelector('td.pv-pick')).position,'sticky');assert.equal(e.css(d.querySelector('td.pv-numero')).left,'34px');
 // A linha do exemplo do dono: 311299, Alex Douglas Oliveira Pinto, 3.095,00, Em aberto, [Shopee] vortan, 261130KQCTTCRB.
 assert.deepEqual([...e.row('261130KQCTTCRB').children].filter(td=>!td.classList.contains('pv-resto')).slice(1).map(td=>td.classList.contains('pv-plataforma')?td.title:(td.querySelector('.pv-conta-nome')||td).textContent.trim()),['261130KQCTTCRB','29/11/2026','Alex Douglas Oliveira Pinto','Shopee','vortan','Em aberto','3.095,00','Pronto p/ envio','05/12/2026','Correios','—','—','—']);
 // A loja que não diz o dia (TikTok, cópias, venda ainda sem leitura) mostra "—".
 assert.equal(e.cell('2000019863142634','Prev. entrega').textContent,'03/12/2026');assert.equal(e.cell('PO-029-1','Prev. entrega').textContent,'—');assert.equal(e.cell('2611SEMNUMERO','Prev. entrega').textContent,'—');
 assert.doesNotMatch(d.querySelector('.pv-grid').textContent,/311299/,'o número do sistema não aparece na lista');
 assert.equal(e.cell('261130KQCTTCRB','Pedido marketplace').querySelector('[data-pv-resumo]').title,'261130KQCTTCRB · Pronto para envio — clique para ver o resumo do pedido');
 // 30/11/2026: ao lado do número, o botão que copia (o clique no número abre o resumo); copiar não abre nada.
 const copiar=e.cell('261130KQCTTCRB','Pedido marketplace').querySelector('button.pv-copiar');
 assert.equal(copiar.dataset.copy,'261130KQCTTCRB');assert.equal(copiar.title,'Copiar o número do pedido');assert.ok(copiar.querySelector('svg'));
 copiar.click();await settle();assert.equal(e.notice(),'Copiado: 261130KQCTTCRB');assert.equal(e.panel(),null);
 assert.equal(e.cell('261130KQCTTCRB','Pedido marketplace').textContent,'261130KQCTTCRB');
 // M-818: o Cliente abre o mesmo resumo do número (não mais a ficha de tela cheia).
 const cliente=e.cell('261130KQCTTCRB','Cliente').querySelector('button.pv-link.pv-cliente');
 assert.equal(cliente.dataset.pvResumo,e.row('261130KQCTTCRB').dataset.pvRow);assert.equal(cliente.title,'Alex Douglas Oliveira Pinto — clique para ver o resumo do pedido');
 assert.equal(d.querySelector('[data-store-sale]'),null,'nada abre a ficha de tela cheia');
 assert.ok(e.cell('261130KQCTTCRB','Total (R$)').classList.contains('pv-right'));
 const sit=e.cell('261130KQCTTCRB','Situação');
 assert.equal(sit.querySelector('[data-pv-situacoes]').title,'Clique para ver as situações do pedido');
 assert.equal(sit.querySelector('.situation-clock,.situation-dot,.badge'),null,'só o nome, sem relógio, cor ou selo');
 assert.equal(e.cell('261130KQCTTCRB','Conta').title,'Shopee · vortan');
 // M-785: o símbolo saiu da Conta (só o nome) e foi para a coluna Plataforma (só o símbolo, com o nome na dica).
 assert.equal(e.cell('261130KQCTTCRB','Conta').querySelector('.store-mark'),null);assert.equal(e.cell('261130KQCTTCRB','Conta').textContent,'vortan');
 assert.ok(e.cell('261130KQCTTCRB','Plataforma').querySelector('.store-mark[title="Shopee"]'));assert.equal(e.cell('261130KQCTTCRB','Plataforma').title,'Shopee');
 assert.ok(e.cell('261130KQCTTCRB','Pedido marketplace').querySelector('[data-pv-resumo]').classList.contains('pv-mono'));
 // Cópia (M-818): o Cliente abre o resumo, como o número dela; sem número do sistema: o pedido abre o resumo do mesmo jeito e a Situação é "—" sem clique.
 assert.equal(e.cell('PO-029-1','Cliente').querySelector('button[data-pv-resumo]').dataset.pvResumo,e.cell('PO-029-1','Pedido marketplace').querySelector('[data-pv-resumo]').dataset.pvResumo);
 assert.equal(e.cell('2611SEMNUMERO','Pedido marketplace').textContent,'2611SEMNUMERO');assert.ok(e.cell('2611SEMNUMERO','Pedido marketplace').querySelector('[data-pv-resumo]'));
 assert.equal(e.cell('2611SEMNUMERO','Situação').textContent,'—');assert.equal(e.cell('2611SEMNUMERO','Situação').querySelector('button'),null);
 assert.equal(d.querySelector('.pv-pager span').textContent,'1–50 de 197');assert.ok(d.querySelector('[data-pv-page="-1"]').disabled);
 assert.doesNotMatch(d.querySelector('main').textContent,/\blojas?\b|Bling/i);
 // Nem as dicas: nas cópias o status é "Cópia do Bling" e a situação na conta vem vazia — só o número.
 const dicas=[...d.querySelectorAll('main [title]')].map(x=>x.title);
 assert.deepEqual(dicas.filter(t=>/\blojas?\b|Bling/i.test(t)),[]);
 assert.equal(e.cell('PO-029-1','Pedido marketplace').querySelector('[data-pv-resumo]').title,'PO-029-1 — clique para ver o resumo do pedido');
 e.f.vendas.push(JSON.parse(JSON.stringify(COPIA_LIDA)));d.querySelector('[data-pv-refresh]').click();await settle();
 assert.equal(e.cell('PO-211-123','Pedido marketplace').querySelector('[data-pv-resumo]').title,'PO-211-123 — clique para ver o resumo do pedido');
 assert.deepEqual([...d.querySelectorAll('main [title]')].map(x=>x.title).filter(t=>/\blojas?\b|Bling/i.test(t)),[]);
 // Busca sem nada achado.
 const box=d.querySelector('#pv-bar [name=query]');box.value='nada';d.getElementById('pv-bar').dispatchEvent(new e.w.Event('submit',{bubbles:true,cancelable:true}));await settle();
 assert.equal(d.querySelector('tr.pv-vazio').textContent,'Nenhum pedido com estes filtros.');assert.equal(d.querySelector('tr.pv-vazio td').colSpan,d.querySelectorAll('table.pv-grid col').length,'o aviso de lista vazia cobre a moldura inteira');assert.equal(d.querySelector('.pv-pager span').textContent,'0–0 de 0');
});

test('M-176: Data is the day of the sale in Brasília, as the server sends it (the Data filter and the Excel use the same) — a sale at 22:30 is not the next day',async()=>{
 const e=await setup(),d=e.d;
 e.f.vendas.push(JSON.parse(JSON.stringify(NOITE)));d.querySelector('[data-pv-refresh]').click();await settle();
 assert.equal(NOITE.created_at,'2026-11-29T01:30:00+00:00','01:30 de 29/11 em UTC = 22:30 de 28/11 aqui');
 assert.equal(e.cell('261129NOITE','Data').textContent,'28/11/2026');
 assert.equal(e.cell('261130KQCTTCRB','Data').textContent,'29/11/2026');
 // O resumo do pedido mostra o mesmo dia.
 e.cell('261129NOITE','Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle();
 const venda=[...e.panel().querySelectorAll('.pv-grupo')].find(g=>g.querySelector('h3').textContent==='Detalhes da venda');
 assert.match(venda.textContent,/Data da venda\s*28\/11\/2026/);
});

test('M-176: the bar filters send the contract body (nothing or all checked = no filter), Contas has a search and groups by marketplace, Data has De/Até/Limpar, search waits 250 ms, pages of 50 keep the filters',async()=>{
 const e=await setup(),d=e.d;
 let box=e.menu('plataforma');
 assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['ML','Shopee','Temu']);
 assert.deepEqual([...box.querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 e.change(e.option('data-pv-option','plataforma','shopee'),true);await settle();
 assert.deepEqual(e.last(),{plataformas:['shopee'],situacoes:[6],offset:0,limit:50});
 assert.equal(d.querySelector('[data-pv-menu="plataforma"]').textContent.trim(),'Plataforma (1)');assert.ok(d.querySelector('[data-pv-menu="plataforma"]').classList.contains('is-filtered'));
 d.querySelector('[data-pv-all="plataforma"]').click();await settle();
 assert.equal(e.last().plataformas,undefined,'todas marcadas = sem filtro');assert.equal(d.querySelector('[data-pv-menu="plataforma"]').textContent.trim(),'Plataforma');
 d.querySelector('[data-pv-none="plataforma"]').click();await settle();assert.equal(e.last().plataformas,undefined,'nada marcado = sem filtro');
 // Contas: busca e grupos por marketplace (A–Z), "Sem …" não existe aqui.
 box=e.menu('conta');
 assert.equal(d.activeElement,d.querySelector('[data-pv-contas-q]'));assert.equal(d.activeElement.placeholder,'Buscar conta...');
 assert.deepEqual([...box.querySelectorAll('.pv-menu-grupo')].map(g=>g.textContent),['ML','Shopee','Temu']);
 assert.deepEqual([...box.querySelectorAll('label:not(.lst-menu-search)')].map(l=>l.textContent),['forpaper','marquezini','atlas','vortan','Temu 205925390']);
 e.type(d.querySelector('[data-pv-contas-q]'),'vor');
 assert.deepEqual([...d.querySelectorAll('[data-pv-menu-box="conta"] .pv-menu-grupo')].map(g=>g.textContent),['Shopee']);
 assert.equal(d.activeElement,d.querySelector('[data-pv-contas-q]'),'o foco fica na busca');
 e.change(e.option('data-pv-option','conta',`shopee|${VORTAN}`),true);await settle();
 assert.deepEqual(e.last().contas,[{channel:'shopee',store_id:VORTAN}]);assert.equal(d.querySelector('[data-pv-menu="conta"]').textContent.trim(),'Contas (1)');
 // Equipes: o Nome do cadastro (M-940; a resposta sem ele: a reserva) e Sem equipe no fim.
 box=e.menu('equipe');assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['Equipe 1','Equipe 2','Equipe 3','Sem equipe']);
 e.change(e.option('data-pv-option','equipe','sem'),true);await settle();assert.deepEqual(e.last().equipes,['sem']);
 // Situação: A–Z e "Sem situação" por último; abre em Em aberto.
 box=e.menu('situacao');
 assert.deepEqual([...box.querySelectorAll('label')].map(l=>[l.textContent,l.querySelector('input').checked]),[['Em aberto',true],['Em andamento',false],['Em digitação',false],['Sem situação',false]]);
 e.change(e.option('data-pv-option','situacao','21'),true);await settle();
 assert.deepEqual(e.last().situacoes,[6,21]);assert.equal(d.querySelector('[data-pv-menu="situacao"]').textContent.trim(),'Situação (2)');
 d.querySelector('[data-pv-none="situacao"]').click();await settle();assert.equal(e.last().situacoes,undefined);assert.equal(d.querySelector('[data-pv-menu="situacao"]').textContent.trim(),'Situação');
 // Data: "Limpar" no alto; M-257 (02/12/2026): os atalhos Hoje, Últimos 7 dias e Últimos 30 dias, nada
 // marcado; o traço; De e Até (o resto dos atalhos no teste da M-257). 11/12/2026: entre o Limpar e os atalhos, o
 // dia que a Data filtra (Dia da compra, de fábrica, ou Dia do envio; os testes dele mais abaixo).
 box=e.menu('data');assert.deepEqual([...box.querySelectorAll('button,label')].map(x=>x.textContent.trim()),['Limpar','Dia da compra','Dia do envio','Hoje','Últimos 7 dias','Últimos 30 dias','De','Até']);
 assert.deepEqual([...box.querySelectorAll('[data-pv-data-atalho]')].map(c=>c.checked),[false,false,false]);
 assert.deepEqual([...box.querySelectorAll('.pv-data-linha span')].map(s=>s.textContent),['De','Até']);
 e.change(Object.assign(d.querySelector('[data-pv-data="de"]'),{value:'2026-10-31'}));await settle();
 e.change(Object.assign(d.querySelector('[data-pv-data="ate"]'),{value:'2026-11-29'}));await settle();
 assert.equal(e.last().data_de,'2026-10-31');assert.equal(e.last().data_ate,'2026-11-29');assert.ok(d.querySelector('[data-pv-menu="data"]').classList.contains('is-filtered'));
 d.querySelector('[data-pv-data-clear]').click();await settle();assert.equal(e.last().data_de,undefined);assert.equal(e.last().data_ate,undefined);
 // Clique fora e Esc fecham o menu.
 d.querySelector('main table').click();assert.equal(d.querySelector('[data-pv-menu-box]'),null);
 e.menu('equipe');e.key(d.body,'Escape');assert.equal(d.querySelector('[data-pv-menu-box]'),null);
 // Páginas de 50: a Próxima leva os mesmos filtros; filtro novo volta à 1ª.
 d.querySelector('[data-pv-page="1"]').click();await settle();
 assert.deepEqual(e.last(),{contas:[{channel:'shopee',store_id:VORTAN}],equipes:['sem'],offset:50,limit:50});assert.equal(d.querySelector('.pv-pager span').textContent,'51–100 de 197');
 // Busca enquanto digita (250 ms).
 const before=e.lists().length;e.type(d.querySelector('#pv-bar [name=query]'),'a001');await settle();
 assert.equal(e.lists().length,before,'espera a pessoa parar de digitar');
 await wait(280);await settle();
 assert.deepEqual(e.last(),{q:'a001',contas:[{channel:'shopee',store_id:VORTAN}],equipes:['sem'],offset:0,limit:50});
 assert.equal(d.activeElement,d.querySelector('#pv-bar [name=query]'));assert.equal(d.activeElement.value,'a001');
});

// ─── M-257 (02/12/2026): atalhos da Data ─────────────────────────────────────────────────────────
// O relógio da tela (a janela de mentira) num instante escolhido, andando com o tempo de verdade (o Atualizar
// continua lendo de novo). Devolve como acertar a hora depois (o dia virando).
function relogio(e,iso){
 const Real=e.w.Date;let base=Real.parse(iso),desde=Real.now();
 class Relogio extends Real{constructor(...a){if(a.length)super(...a);else super(Relogio.now());}static now(){return base+Real.now()-desde;}}
 e.w.Date=Relogio;
 return outro=>{base=Real.parse(outro);desde=Real.now();};
}
function dataTela(e){
 const d=e.d;
 return {
  botao:()=>d.querySelector('[data-pv-menu="data"]'),
  caixa:k=>d.querySelector(`[data-pv-data-atalho="${k}"]`),
  texto:t=>[...d.querySelectorAll('[data-pv-menu-box="data"] .pv-data-atalhos label')].find(l=>l.textContent===t),
  campos:()=>[d.querySelector('[data-pv-data="de"]').value,d.querySelector('[data-pv-data="ate"]').value],
  marcadas:()=>[...d.querySelectorAll('[data-pv-data-atalho]')].filter(c=>c.checked).map(c=>c.dataset.pvDataAtalho),
  aberto:()=>!!d.querySelector('[data-pv-menu-box="data"]'),
  abre:()=>{if(!d.querySelector('[data-pv-menu-box="data"]'))d.querySelector('[data-pv-menu="data"]').click();return d.querySelector('[data-pv-menu-box="data"]');},
  digita:(k,v)=>e.change(Object.assign(d.querySelector(`[data-pv-data="${k}"]`),{value:v})),
 };
}

test('M-257: Data has Limpar, Hoje / Últimos 7 dias / Últimos 30 dias, the line, De and Até; a shortcut fills De and Até (today in Brasília), swaps the other, lists at once with the menu open, one call per click; unchecking, typing and Limpar; only data_de/data_ate go to the list and the Excel',async()=>{
 const e=await setup(),d=e.d,t=dataTela(e);relogio(e,'2026-12-02T10:00:00-03:00');
 const sem={situacoes:[6],offset:0,limit:50};
 // Abre como hoje: nada marcado, De e Até vazios, Situação em Em aberto; o botão "Data", apagado, mesma dica.
 assert.deepEqual(e.lists().map(c=>c.body),[sem]);
 assert.equal(t.botao().textContent.trim(),'Data');assert.equal(t.botao().title,'Dia da venda');assert.equal(t.botao().classList.contains('is-filtered'),false);
 let box=t.abre();
 // A ordem: Limpar; o dia que a Data filtra (11/12/2026); as três caixinhas; o traço (o de cima de De e Até); De e Até.
 assert.deepEqual([...box.children].map(c=>c.className),['catalog-bar-menu-head','catalog-bar-options pv-data-por','catalog-bar-options pv-data-atalhos','pv-data']);
 assert.deepEqual([...box.querySelectorAll('button,label')].map(x=>x.textContent.trim()),['Limpar','Dia da compra','Dia do envio','Hoje','Últimos 7 dias','Últimos 30 dias','De','Até']);
 assert.deepEqual(t.marcadas(),[]);assert.deepEqual(t.campos(),['','']);
 assert.doesNotMatch(box.textContent,/Bling|\blojas?\b/i);
 // As caixinhas das outras da barra: 16px na cor do tema, texto 12px em linhas de 24px (4 + 16 + 4); o
 // texto faz parte da caixinha (label). O traço só embaixo delas. Sem cor nova.
 const atalhos=box.querySelector('.pv-data-atalhos'),label=t.texto('Hoje'),caixa=label.querySelector('input');
 assert.equal(caixa.type,'checkbox');assert.ok(caixa.closest('.lst-menu .catalog-bar-options'),'a regra das caixinhas da barra');
 assert.deepEqual([e.css(label).fontSize,e.css(label).lineHeight,e.css(label).paddingTop,e.css(label).paddingBottom,e.css(label).display],['12px','16px','4px','4px','flex']);
 assert.deepEqual([e.css(caixa).width,e.css(caixa).height],['16px','16px']);
 assert.ok(realCss.includes('.catalog-bar .lst-menu input[type=checkbox],.catalog-bar .lst-menu input[type=radio]{width:16px;height:16px;min-height:16px;margin:0;padding:0;flex:none;accent-color:var(--tema-caixa)}'));
 assert.ok(realCss.includes('.catalog-bar .pv-data-atalhos{border-top:0;padding:0 0 4px}'),'sem o traço de cima e sem cor');
 assert.equal(e.css(atalhos).paddingTop,'0px');assert.match(e.css(box.querySelector('.pv-data')).borderTop,/^1px solid/);
 // Hoje: os dois campos com 02/12/2026; lê na hora, com o menu aberto; um clique, uma leitura.
 let antes=e.lists().length;
 caixa.focus();e.change(caixa,true);await settle();
 assert.equal(e.lists().length,antes+1,'um clique, uma leitura');
 assert.deepEqual(e.last(),{...sem,data_de:'2026-12-02',data_ate:'2026-12-02'});
 assert.ok(t.aberto(),'o menu continua aberto');assert.deepEqual(t.marcadas(),['hoje']);assert.deepEqual(t.campos(),['2026-12-02','2026-12-02']);
 assert.equal(d.activeElement,t.caixa('hoje'),'o foco continua na caixinha');
 assert.ok(t.botao().classList.contains('is-filtered'));assert.equal(t.botao().textContent.trim(),'Data','sem número');
 // Últimos 7 dias, clicando no texto: troca a marcada e o que estava em De e Até.
 antes=e.lists().length;t.texto('Últimos 7 dias').click();await settle();
 assert.equal(e.lists().length,antes+1);assert.deepEqual(t.marcadas(),['7']);
 assert.deepEqual(t.campos(),['2026-11-26','2026-12-02']);assert.deepEqual(e.last(),{...sem,data_de:'2026-11-26',data_ate:'2026-12-02'});
 // Últimos 30 dias: 03/11/2026 a 02/12/2026.
 antes=e.lists().length;e.change(t.caixa('30'),true);await settle();
 assert.equal(e.lists().length,antes+1);assert.deepEqual(t.marcadas(),['30']);
 assert.deepEqual(t.campos(),['2026-11-03','2026-12-02']);assert.deepEqual(e.last(),{...sem,data_de:'2026-11-03',data_ate:'2026-12-02'});
 // Ao servidor vão só data_de e data_ate: na lista (acima) e no Excel.
 d.querySelector('[data-pv-excel]').click();await settle();
 const {colunas,...excel}=e.calls('/api/erp-local/store-sales/excel').at(-1).body;
 assert.ok(colunas.length);assert.deepEqual(excel,{situacoes:[6],data_de:'2026-11-03',data_ate:'2026-12-02'});
 // Redesenhar a tela não fecha o menu nem desmarca.
 t.abre();e.w.eval('render()');assert.ok(t.aberto());assert.deepEqual(t.marcadas(),['30']);assert.deepEqual(t.campos(),['2026-11-03','2026-12-02']);
 // Desmarcar esvazia De e Até, como o Limpar; o botão apaga.
 antes=e.lists().length;e.change(t.caixa('30'),false);await settle();
 assert.equal(e.lists().length,antes+1);assert.deepEqual(t.marcadas(),[]);assert.deepEqual(t.campos(),['','']);
 assert.deepEqual(e.last(),sem);assert.equal(t.botao().classList.contains('is-filtered'),false);
 // Mexer em De desmarca a caixinha e vale o digitado; Até fica como está.
 e.change(t.caixa('7'),true);await settle();
 antes=e.lists().length;t.digita('de','2026-11-20');await settle();
 assert.equal(e.lists().length,antes+1);assert.deepEqual(t.marcadas(),[]);assert.deepEqual(t.campos(),['2026-11-20','2026-12-02']);
 assert.deepEqual(e.last(),{...sem,data_de:'2026-11-20',data_ate:'2026-12-02'});
 // Em Até também; digitar à mão o período de um atalho não marca a caixinha.
 e.change(t.caixa('hoje'),true);await settle();
 t.digita('ate','2026-12-01');await settle();assert.deepEqual(t.marcadas(),[]);assert.deepEqual(t.campos(),['2026-12-02','2026-12-01']);
 assert.deepEqual(e.last(),{...sem,data_de:'2026-12-02',data_ate:'2026-12-01'},'De depois de Até: vai como está, como hoje');
 t.digita('de','2026-11-26');await settle();t.digita('ate','2026-12-02');await settle();
 assert.deepEqual(t.marcadas(),[]);assert.deepEqual(e.last(),{...sem,data_de:'2026-11-26',data_ate:'2026-12-02'});
 // Só Até preenchido: o botão fica ligado.
 t.digita('de','');await settle();assert.deepEqual(e.last(),{...sem,data_ate:'2026-12-02'});assert.ok(t.botao().classList.contains('is-filtered'));
 // Limpar desmarca e esvazia De e Até.
 e.change(t.caixa('7'),true);await settle();
 antes=e.lists().length;d.querySelector('[data-pv-data-clear]').click();await settle();
 assert.equal(e.lists().length,antes+1);assert.deepEqual(t.marcadas(),[]);assert.deepEqual(t.campos(),['','']);
 assert.deepEqual(e.last(),sem);assert.equal(t.botao().classList.contains('is-filtered'),false);
 // Nada fica guardado no navegador: recarregar zera tudo.
 const chaves=s=>Array.from({length:s.length},(_,i)=>s.key(i)).filter(k=>/data|atalho|periodo|dias/i.test(k));
 assert.deepEqual(chaves(e.w.localStorage),[]);assert.deepEqual(chaves(e.w.sessionStorage),[]);
 e.change(t.caixa('30'),true);await settle();
 const r=await setup(),rt=dataTela(r);
 assert.deepEqual(r.lists().map(c=>c.body),[sem]);rt.abre();
 assert.deepEqual(rt.marcadas(),[]);assert.deepEqual(rt.campos(),['','']);assert.equal(rt.botao().classList.contains('is-filtered'),false);
});

test('M-257: "Hoje" is the day in Brasília on any computer — a computer in UTC at 03/12/2026 01:30 (22:30 of 02/12 here) gets 02/12/2026 (localDay() stays as it is); on 05/01/2027 the last 30 days start on 07/12/2026',async()=>{
 const tz=process.env.TZ;process.env.TZ='UTC';
 try{
  const e=await setup(),t=dataTela(e),acerta=relogio(e,'2026-12-03T01:30:00Z');
  assert.equal(new e.w.Date().getTimezoneOffset(),0,'o computador está em UTC');
  // O localDay() de operations.js (o dia no fuso do computador, que fica como está) já virou.
  const localDay=fs.readFileSync(path.join(assets,'operations.js'),'utf8').match(/^const localDay=(.+);$/m)[1];
  assert.equal(e.w.eval(`(${localDay})()`),'2026-12-03','no fuso do computador o dia já virou');
  t.abre();e.change(t.caixa('hoje'),true);await settle();
  assert.deepEqual(t.campos(),['2026-12-02','2026-12-02']);assert.equal(e.last().data_de,'2026-12-02');assert.equal(e.last().data_ate,'2026-12-02');
  e.change(t.caixa('7'),true);await settle();assert.deepEqual(t.campos(),['2026-11-26','2026-12-02']);
  e.change(t.caixa('30'),true);await settle();assert.deepEqual(t.campos(),['2026-11-03','2026-12-02']);
  // A conta é pela data, sem hora, e passa o ano.
  acerta('2027-01-05T12:00:00-03:00');e.change(t.caixa('7'),true);await settle();assert.deepEqual(t.campos(),['2026-12-30','2027-01-05']);
  e.change(t.caixa('30'),true);await settle();
  assert.deepEqual(t.campos(),['2026-12-07','2027-01-05']);assert.deepEqual([e.last().data_de,e.last().data_ate],['2026-12-07','2027-01-05']);
  assert.equal(e.w.eval("diasAntes('2027-03-01',1)"),'2027-02-28');assert.equal(e.w.eval("diasAntes('2028-03-01',1)"),'2028-02-29');
 }finally{if(tz===undefined)delete process.env.TZ;else process.env.TZ=tz;}
});

test('M-257: with a shortcut on, every read of the list redoes De and Até first — the day turned: Atualizar, a filter, a page (back to page 1 if they changed); the Excel takes the De and Até on the screen; typed dates never change by themselves',async()=>{
 const e=await setup(),d=e.d,t=dataTela(e),acerta=relogio(e,'2026-12-02T23:58:00-03:00');
 t.abre();e.change(t.caixa('hoje'),true);await settle();
 assert.deepEqual(e.last(),{situacoes:[6],data_de:'2026-12-02',data_ate:'2026-12-02',offset:0,limit:50});
 // No mesmo dia a página fica (Próxima e Atualizar).
 d.querySelector('[data-pv-page="1"]').click();await settle();
 assert.deepEqual(e.last(),{situacoes:[6],data_de:'2026-12-02',data_ate:'2026-12-02',offset:50,limit:50});
 d.querySelector('[data-pv-refresh]').click();await settle();
 assert.deepEqual(e.last(),{situacoes:[6],data_de:'2026-12-02',data_ate:'2026-12-02',offset:50,limit:50});
 // Virou o dia. O Excel leva o De e Até da tela, sem ler a lista.
 acerta('2026-12-03T00:01:00-03:00');
 let antes=e.lists().length;
 d.querySelector('[data-pv-excel]').click();await settle();
 assert.equal(e.lists().length,antes);
 let {colunas,...excel}=e.calls('/api/erp-local/store-sales/excel').at(-1).body;
 assert.deepEqual(excel,{situacoes:[6],data_de:'2026-12-02',data_ate:'2026-12-02'});
 // Atualizar: De e Até de hoje, e a 1ª página (mudaram).
 d.querySelector('[data-pv-refresh]').click();await settle();
 assert.deepEqual(e.last(),{situacoes:[6],data_de:'2026-12-03',data_ate:'2026-12-03',offset:0,limit:50});
 assert.equal(d.querySelector('.pv-pager span').textContent,'1–50 de 197');
 t.abre();assert.deepEqual(t.marcadas(),['hoje']);assert.deepEqual(t.campos(),['2026-12-03','2026-12-03']);
 d.querySelector('[data-pv-excel]').click();await settle();
 ({colunas,...excel}=e.calls('/api/erp-local/store-sales/excel').at(-1).body);
 assert.deepEqual(excel,{situacoes:[6],data_de:'2026-12-03',data_ate:'2026-12-03'},'o Excel leva o dia novo da tela');
 // Página: a Próxima depois da virada lê o dia novo na 1ª página.
 d.querySelector('[data-pv-page="1"]').click();await settle();assert.equal(e.last().offset,50);
 acerta('2026-12-04T00:01:00-03:00');antes=e.lists().length;
 d.querySelector('[data-pv-page="1"]').click();await settle();
 assert.equal(e.lists().length,antes+1,'uma leitura só');
 assert.deepEqual(e.last(),{situacoes:[6],data_de:'2026-12-04',data_ate:'2026-12-04',offset:0,limit:50});
 assert.equal(d.querySelector('.pv-pager span').textContent,'1–50 de 197');
 // Outro filtro: lê o dia novo.
 acerta('2026-12-05T00:01:00-03:00');
 e.menu('situacao');e.change(e.option('data-pv-option','situacao','21'),true);await settle();
 assert.deepEqual(e.last(),{situacoes:[6,21],data_de:'2026-12-05',data_ate:'2026-12-05',offset:0,limit:50});
 // Últimos 7 dias também anda com o dia.
 t.abre();e.change(t.caixa('7'),true);await settle();assert.deepEqual(t.campos(),['2026-11-29','2026-12-05']);
 acerta('2026-12-06T08:00:00-03:00');d.querySelector('[data-pv-refresh]').click();await settle();
 assert.deepEqual([e.last().data_de,e.last().data_ate],['2026-11-30','2026-12-06']);
 // Data digitada não muda sozinha.
 t.abre();t.digita('ate','2026-12-06');await settle();assert.deepEqual(t.marcadas(),[]);
 acerta('2026-12-07T08:00:00-03:00');d.querySelector('[data-pv-refresh]').click();await settle();
 assert.deepEqual([e.last().data_de,e.last().data_ate],['2026-11-30','2026-12-06']);
 t.abre();assert.deepEqual(t.campos(),['2026-11-30','2026-12-06']);
});

test('M-257: the answer of the last click is the one that stays (a slower answer of an earlier click is dropped); a list error shows today\'s message and the shortcut stays checked',async()=>{
 let lento=null,falha=false;
 const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>data});
 const e=await setup({rotas:async({u,body})=>{
  if(u.pathname!=='/api/erp-local/store-sales/lista')return null;
  if(falha)return resposta(503,{});
  if(lento&&body.data_de==='2026-12-02'&&body.data_ate==='2026-12-02'){await lento.gate;return resposta(200,{items:[],total:0,offset:0,limit:50,situations:{},opcoes:{}});}
  return null;
 }});
 const d=e.d,t=dataTela(e);relogio(e,'2026-12-02T10:00:00-03:00');
 // Hoje (a resposta demora) e logo Últimos 7 dias: vale a do último clique.
 let abrir;lento={gate:new Promise(r=>{abrir=r;})};
 t.abre();e.change(t.caixa('hoje'),true);await settle();
 assert.equal(d.querySelector('section.pv-list').classList.contains('is-loading'),true);
 e.change(t.caixa('7'),true);await settle();
 assert.deepEqual(t.campos(),['2026-11-26','2026-12-02']);assert.equal(d.querySelector('[data-pv-count]').textContent,'197 pedidos · 0 selecionados');
 abrir();await settle();await settle();
 assert.deepEqual(t.marcadas(),['7']);assert.deepEqual(t.campos(),['2026-11-26','2026-12-02']);
 assert.equal(d.querySelector('[data-pv-count]').textContent,'197 pedidos · 0 selecionados','a resposta atrasada do Hoje não entra');
 assert.deepEqual(e.lists().slice(-2).map(c=>[c.body.data_de,c.body.data_ate]),[['2026-12-02','2026-12-02'],['2026-11-26','2026-12-02']]);
 // Lista com erro: a mensagem de hoje, e o atalho continua marcado.
 lento=null;falha=true;
 e.change(t.caixa('30'),true);await settle();
 assert.match(d.querySelector('.lst-erro').textContent,/^Não foi possível ler os pedidos agora\. Tentar de novo$/);
 assert.ok(t.aberto());assert.deepEqual(t.marcadas(),['30']);assert.deepEqual(t.campos(),['2026-11-03','2026-12-02']);assert.ok(t.botao().classList.contains('is-filtered'));
 falha=false;d.querySelector('[data-pv-retry]').click();await settle();
 assert.equal(d.querySelector('.lst-erro'),null);assert.deepEqual([e.last().data_de,e.last().data_ate],['2026-11-03','2026-12-02']);
 t.abre();assert.deepEqual(t.marcadas(),['30']);
});

// ─── 11/12/2026: a Data pelo DIA DO ENVIO ────────────────────────────────────────────────────────
// Eduardo comparou o Controle de Estoque › Pedidos (51 pedidos enviados em 10/12) com esta lista (18): a tela antiga
// filtra pelo dia em que o pedido saiu (bling_orders.em_andamento_data, no DaVinci) e esta, pelo dia da compra. O menu
// Data ganhou a escolha "Dia da compra | Dia do envio" (só na memória, como De e Até). O ERP não tem o dia do envio:
// quem lê a lista direto nele (o administrador) pede antes ao DaVinci os números dos pedidos enviados no período (POST
// /api/pedidos-venda/enviados) e manda `enviados` no lugar das datas; quem só consulta manda `data_por: "envio"` para a
// rota dele, que faz a troca no servidor.
const ENVIADOS_ROTA='/api/pedidos-venda/enviados',LISTA_ROTA='/api/erp-local/store-sales/lista',EXCEL_ROTA='/api/erp-local/store-sales/excel';
const ENVIADOS_ERRO='Não foi possível ler os pedidos enviados no período agora.',PERIODO_GRANDE='Dia do envio: escolha um período de até 180 dias.';
function envioTela(e){
 const d=e.d;
 return {
  dia:k=>d.querySelector(`[data-pv-data-por="${k}"]`),
  vale:()=>[...d.querySelectorAll('[data-pv-data-por]')].filter(c=>c.checked).map(c=>c.dataset.pvDataPor),
  enviados:()=>e.calls(ENVIADOS_ROTA),
  // O que foi pedido desde a chamada de número `desde`, na ordem (os números do período sempre antes da lista).
  ordem:desde=>e.f.calls.slice(desde).filter(c=>[ENVIADOS_ROTA,LISTA_ROTA,EXCEL_ROTA].includes(c.path)).map(c=>c.path),
  erro:()=>d.querySelector('.lst-erro')?.textContent??null,
 };
}
// Sessenta pedidos (mais de uma página) com o número do sistema de cada um.
function muitosPedidos(e){
 const molde=e.f.vendas[0],vendas=Array.from({length:60},(_,i)=>({...molde,number:`20000198631${String(i).padStart(5,'0')}`,bling_number:String(320000+i)}));
 e.f.vendas=vendas;e.f.enviados=vendas.map(v=>v.bling_number);
 return e.f.enviados;
}

test('11/12: the Data menu chooses the day it filters — Dia da compra (the button, the tip and the body of always) or Dia do envio: without De and Até nothing is read; with a period the screen first asks DaVinci for the orders shipped in it and sends `enviados` to the ERP in the place of the dates, on every reading (shortcut, typed date, page); back on the purchase the dates go as always; Limpar keeps the choice; nothing is kept in the browser',async()=>{
 const e=await setup({enviados:['311299','310854']}),d=e.d,t=dataTela(e),v=envioTela(e);relogio(e,'2026-12-11T10:00:00-03:00');
 const sem={situacoes:[6],offset:0,limit:50},doEnvio={...sem,enviados:['311299','310854']};
 // Abre no dia da compra: o botão, a dica e o corpo de sempre; nada é pedido ao DaVinci.
 assert.deepEqual(e.lists().map(c=>c.body),[sem]);assert.deepEqual(v.enviados(),[]);
 assert.equal(t.botao().textContent.trim(),'Data');assert.equal(t.botao().title,'Dia da venda');
 const box=t.abre(),dias=box.querySelector('.pv-data-por');
 assert.equal(dias.getAttribute('role'),'radiogroup');assert.equal(dias.getAttribute('aria-label'),'Dia que a Data filtra');
 assert.deepEqual([...dias.querySelectorAll('label')].map(l=>{const c=l.querySelector('input');return [l.textContent,l.title,c.type,c.name,c.dataset.pvDataPor,c.checked];}),
  [['Dia da compra','O dia em que a venda foi feita','radio','pv-data-por','compra',true],['Dia do envio','O dia em que o pedido saiu, como no Controle de Estoque','radio','pv-data-por','envio',false]]);
 assert.doesNotMatch(box.textContent,/Bling|\blojas?\b/i);
 // As bolinhas da barra (16px, texto de 12px), sem o traço de cima e com o traço embaixo, que as separa dos atalhos.
 assert.ok(v.dia('envio').closest('.lst-menu .catalog-bar-options'),'a regra das caixinhas da barra');
 assert.deepEqual([e.css(v.dia('envio')).width,e.css(v.dia('envio')).height,e.css(v.dia('envio').closest('label')).fontSize],['16px','16px','12px']);
 assert.ok(realCss.includes('.catalog-bar .pv-data-por{border-top:0;border-bottom:1px solid rgb(229,231,235);padding:0 0 4px;margin-bottom:4px}'));
 assert.equal(e.css(dias).paddingTop,'0px');assert.match(e.css(dias).borderBottom,/^1px solid/);
 // Dia do envio sem De nem Até: nada é lido (o corpo não mudou); o botão diz qual dia vale e continua apagado.
 let antes=e.f.calls.length;
 v.dia('envio').focus();e.change(v.dia('envio'),true);await settle();
 assert.equal(e.f.calls.length,antes,'sem período, nada a ler');
 assert.ok(t.aberto(),'o menu continua aberto');assert.deepEqual(v.vale(),['envio']);assert.equal(d.activeElement,v.dia('envio'),'o foco continua na bolinha');
 assert.equal(t.botao().textContent.trim(),'Data do envio');assert.equal(t.botao().title,'Dia do envio: o dia em que o pedido saiu');assert.equal(t.botao().classList.contains('is-filtered'),false);
 // Hoje: primeiro os números do período (DaVinci, com a sessão da pessoa), depois a lista com eles, SEM as datas.
 antes=e.f.calls.length;
 e.change(t.caixa('hoje'),true);await settle();
 assert.deepEqual(v.ordem(antes),[ENVIADOS_ROTA,LISTA_ROTA],'um clique: os números e a lista, nessa ordem, uma vez cada');
 assert.deepEqual(v.enviados().map(c=>[c.method,c.body,c.credentials,c.headers['X-ERP-Local']]),[['POST',{de:'2026-12-11',ate:'2026-12-11'},'same-origin',undefined]]);
 assert.deepEqual(e.last(),doEnvio);
 for(const k of ['data_de','data_ate','data_por'])assert.ok(!(k in e.last()),`${k} não vai ao ERP`);
 assert.deepEqual(t.marcadas(),['hoje']);assert.deepEqual(t.campos(),['2026-12-11','2026-12-11']);assert.deepEqual(v.vale(),['envio']);
 assert.equal(t.botao().textContent.trim(),'Data do envio');assert.ok(t.botao().classList.contains('is-filtered'));
 assert.equal(d.querySelector('[data-pv-count]').textContent,'2 pedidos · 0 selecionados');
 assert.deepEqual([...d.querySelectorAll('tr[data-pv-row]')].map(tr=>tr.dataset.pvRow.split('|').at(-1)),['2000016301250687','261130KQCTTCRB']);
 // Últimos 7 dias, Últimos 30 dias e as datas digitadas (só De = sem teto; só Até = o servidor conta a janela).
 for(const [faz,periodo] of [[()=>e.change(t.caixa('7'),true),{de:'2026-12-05',ate:'2026-12-11'}],[()=>e.change(t.caixa('30'),true),{de:'2026-11-12',ate:'2026-12-11'}],
  [()=>t.digita('ate',''),{de:'2026-11-12',ate:null}],[()=>t.digita('de','2026-12-10'),{de:'2026-12-10',ate:null}],[()=>t.digita('ate','2026-12-10'),{de:'2026-12-10',ate:'2026-12-10'}],[()=>t.digita('de',''),{de:null,ate:'2026-12-10'}]]){
  antes=e.f.calls.length;faz();await settle();
  assert.deepEqual(v.ordem(antes),[ENVIADOS_ROTA,LISTA_ROTA]);assert.deepEqual(v.enviados().at(-1).body,periodo);assert.deepEqual(e.last(),doEnvio);
 }
 // Com outro filtro junto: o período é lido de novo e os dois valem.
 e.change(t.caixa('hoje'),true);await settle();
 antes=e.f.calls.length;e.menu('situacao');e.change(e.option('data-pv-option','situacao','21'),true);await settle();
 assert.deepEqual(v.ordem(antes),[ENVIADOS_ROTA,LISTA_ROTA]);assert.deepEqual(e.last(),{...doEnvio,situacoes:[6,21]});
 e.change(e.option('data-pv-option','situacao','21'),false);await settle();
 // Mais de uma página: a Próxima lê os números de novo e leva os mesmos, no offset 50.
 const muitos=muitosPedidos(e);
 d.querySelector('[data-pv-refresh]').click();await settle(12);
 assert.equal(d.querySelector('.pv-pager span').textContent,'1–50 de 60');
 antes=e.f.calls.length;d.querySelector('[data-pv-page="1"]').click();await settle();
 assert.deepEqual(v.ordem(antes),[ENVIADOS_ROTA,LISTA_ROTA]);assert.deepEqual(v.enviados().at(-1).body,{de:'2026-12-11',ate:'2026-12-11'});
 assert.deepEqual(e.last(),{situacoes:[6],enviados:muitos,offset:50,limit:50});assert.equal(d.querySelector('.pv-pager span').textContent,'51–60 de 60');
 // De volta ao dia da compra: as datas vão como sempre e nada é pedido ao DaVinci; o botão volta a "Data", aceso.
 antes=e.f.calls.length;const lidos=v.enviados().length;
 t.abre();e.change(v.dia('compra'),true);await settle();
 assert.deepEqual(v.ordem(antes),[LISTA_ROTA]);assert.equal(v.enviados().length,lidos);
 assert.deepEqual(e.last(),{...sem,data_de:'2026-12-11',data_ate:'2026-12-11'});assert.deepEqual(v.vale(),['compra']);
 assert.equal(t.botao().textContent.trim(),'Data');assert.equal(t.botao().title,'Dia da venda');assert.ok(t.botao().classList.contains('is-filtered'));
 // Limpar esvazia o atalho, De e Até e NÃO muda o dia escolhido (o botão continua dizendo qual vale).
 e.change(v.dia('envio'),true);await settle();
 antes=e.f.calls.length;d.querySelector('[data-pv-data-clear]').click();await settle();
 assert.deepEqual(v.ordem(antes),[LISTA_ROTA],'sem período não há o que pedir ao DaVinci');assert.deepEqual(e.last(),sem);
 assert.deepEqual(t.marcadas(),[]);assert.deepEqual(t.campos(),['','']);assert.deepEqual(v.vale(),['envio']);
 assert.equal(t.botao().textContent.trim(),'Data do envio');assert.equal(t.botao().classList.contains('is-filtered'),false);
 // Redesenhar não fecha o menu nem muda a escolha.
 e.w.eval('render()');assert.ok(t.aberto());assert.deepEqual(v.vale(),['envio']);
 // Nada fica guardado no navegador: recarregar volta ao dia da compra.
 e.change(t.caixa('30'),true);await settle();
 const chaves=s=>Array.from({length:s.length},(_,i)=>s.key(i)).filter(k=>/data|atalho|periodo|dias|envi/i.test(k));
 assert.deepEqual(chaves(e.w.localStorage),[]);assert.deepEqual(chaves(e.w.sessionStorage),[]);
 const r=await setup({enviados:['311299']}),rt=dataTela(r),rv=envioTela(r);
 assert.deepEqual(r.lists().map(c=>c.body),[sem]);assert.deepEqual(rv.enviados(),[]);rt.abre();
 assert.deepEqual(rv.vale(),['compra']);assert.equal(rt.botao().textContent.trim(),'Data');assert.deepEqual(rt.campos(),['','']);
});

test('11/12: the Excel follows the day of the shipment — without marked orders it reads the shipped ones of the period and sends `enviados` (no dates) to the ERP, the same filter of the list; with marked orders the filters do not count and nothing is read; if the reading fails no sheet comes out (never the one of the purchase day)',async()=>{
 const e=await setup({enviados:['311299','310854']}),d=e.d,t=dataTela(e),v=envioTela(e);relogio(e,'2026-12-11T10:00:00-03:00');
 t.abre();e.change(v.dia('envio'),true);await settle();e.change(t.caixa('hoje'),true);await settle();
 let antes=e.f.calls.length;
 d.querySelector('[data-pv-excel]').click();await settle();
 assert.deepEqual(v.ordem(antes),[ENVIADOS_ROTA,EXCEL_ROTA],'os números do período antes da planilha; a lista não é lida de novo');
 assert.deepEqual(v.enviados().at(-1).body,{de:'2026-12-11',ate:'2026-12-11'});
 let {colunas,...excel}=e.calls(EXCEL_ROTA).at(-1).body;
 assert.ok(colunas.length);assert.deepEqual(excel,{situacoes:[6],enviados:['311299','310854']});
 assert.deepEqual(e.downloads,['pedidos.xlsx']);assert.equal(e.notice(),'Planilha com 2 pedidos baixada.');
 // Com pedidos marcados os filtros não contam: nada é lido e o corpo vai sem o dia, as datas e os números.
 e.change(e.row('261130KQCTTCRB').querySelector('[data-pv-pick]'),true);
 antes=e.f.calls.length;
 d.querySelector('[data-pv-excel]').click();await settle();
 assert.deepEqual(v.ordem(antes),[EXCEL_ROTA]);
 ({colunas,...excel}=e.calls(EXCEL_ROTA).at(-1).body);
 assert.deepEqual(excel,{situacoes:[6],marcados:[{channel:'shopee',store_id:VORTAN,number:'261130KQCTTCRB'}]});
 assert.equal(e.notice(),'Planilha com 1 pedido marcado baixada.');
 // A leitura dos enviados falhou: a planilha não é pedida e a tela diz por quê.
 d.querySelector('[data-pv-picks-clear]').click();
 e.f.enviadosErro=true;antes=e.f.calls.length;
 d.querySelector('[data-pv-excel]').click();await settle();
 assert.deepEqual(v.ordem(antes),[ENVIADOS_ROTA]);assert.equal(e.notice(),ENVIADOS_ERRO);assert.ok(d.getElementById('notice').classList.contains('error'));
 assert.deepEqual(e.downloads,['pedidos.xlsx','pedidos.xlsx']);
 // No dia da compra a planilha sai como sempre, sem pedir nada ao DaVinci.
 e.f.enviadosErro=false;t.abre();e.change(v.dia('compra'),true);await settle();
 antes=e.f.calls.length;d.querySelector('[data-pv-excel]').click();await settle();
 assert.deepEqual(v.ordem(antes),[EXCEL_ROTA]);
 ({colunas,...excel}=e.calls(EXCEL_ROTA).at(-1).body);
 assert.deepEqual(excel,{situacoes:[6],data_de:'2026-12-11',data_ate:'2026-12-11'});
});

test('11/12: when the reading of the shipped orders fails the list is NOT asked (it never falls back to the purchase day) — the reason with Tentar de novo, the choice and the shortcut stay; the refusal of the period shows the server\'s sentence; the answer of the last click is the one that stays',async()=>{
 let lento=null;
 const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>data});
 const e=await setup({enviados:['311299'],rotas:async({u,body})=>{
  // Os números de "Hoje" demoram (e trazem um pedido que os outros períodos não têm).
  if(u.pathname===ENVIADOS_ROTA&&lento&&body.de==='2026-12-11'){await lento.gate;return resposta(200,{de:body.de,ate:body.ate,numeros:['310854']});}
  return null;
 }});
 const d=e.d,t=dataTela(e),v=envioTela(e);relogio(e,'2026-12-11T10:00:00-03:00');
 const comOsNumeros={situacoes:[6],enviados:['311299'],offset:0,limit:50};
 t.abre();e.change(v.dia('envio'),true);await settle();
 // O DaVinci fora do ar: a lista não é pedida, nem com as datas (seria o dia da compra) nem sem filtro.
 e.f.enviadosErro=true;
 let antes=e.f.calls.length;
 e.change(t.caixa('hoje'),true);await settle();
 assert.deepEqual(v.ordem(antes),[ENVIADOS_ROTA]);
 assert.equal(v.erro(),`${ENVIADOS_ERRO} Tentar de novo`);
 assert.ok(t.aberto());assert.deepEqual(t.marcadas(),['hoje']);assert.deepEqual(v.vale(),['envio']);
 assert.equal(t.botao().textContent.trim(),'Data do envio');assert.ok(t.botao().classList.contains('is-filtered'));
 // Tentar de novo ainda fora: pede os números outra vez e continua sem pedir a lista.
 antes=e.f.calls.length;d.querySelector('[data-pv-retry]').click();await settle();
 assert.deepEqual(v.ordem(antes),[ENVIADOS_ROTA]);assert.equal(v.erro(),`${ENVIADOS_ERRO} Tentar de novo`);
 // De volta: lê tudo de novo, os números e a lista.
 e.f.enviadosErro=false;antes=e.f.calls.length;
 d.querySelector('[data-pv-retry]').click();await settle();
 assert.deepEqual(v.ordem(antes),[ENVIADOS_ROTA,LISTA_ROTA]);assert.equal(v.erro(),null);assert.deepEqual(e.last(),comOsNumeros);
 t.abre();assert.deepEqual(t.marcadas(),['hoje']);assert.deepEqual(v.vale(),['envio']);
 // Uma resposta que não é a lista de números (uma API sem a rota, um corpo estranho): o mesmo aviso, sem lista.
 for(const estranha of [[404,{detail:'Not Found'}],[200,{}],[200,{numeros:'311299'}],[403,{detail:{code:'erp_sem_acesso',message:'Sem acesso.'}}]]){
  e.f.enviadosResp=estranha;antes=e.f.calls.length;
  d.querySelector('[data-pv-refresh]').click();await settle(12);
  assert.deepEqual(v.ordem(antes),[ENVIADOS_ROTA],JSON.stringify(estranha));assert.equal(v.erro(),`${ENVIADOS_ERRO} Tentar de novo`);
 }
 // A recusa do período (mais de 92 dias): a frase do servidor, que diz o que fazer.
 e.f.enviadosResp=[422,{detail:{code:'filtro_invalido',message:PERIODO_GRANDE}}];antes=e.f.calls.length;
 t.abre();t.digita('de','2026-01-01');await settle();
 assert.deepEqual(v.ordem(antes),[ENVIADOS_ROTA]);assert.deepEqual(v.enviados().at(-1).body,{de:'2026-01-01',ate:'2026-12-11'});
 assert.equal(v.erro(),`${PERIODO_GRANDE} Tentar de novo`);
 // O Atualizar com o DaVinci de volta limpa o aviso.
 e.f.enviadosResp=null;t.digita('de','2026-12-01');await settle();
 assert.equal(v.erro(),null);assert.deepEqual(e.last(),comOsNumeros);
 // Vale o último clique: os números de "Hoje" chegam depois dos de "Últimos 7 dias" e não entram.
 let abrir;lento={gate:new Promise(r=>{abrir=r;})};
 e.change(t.caixa('hoje'),true);await settle();
 assert.equal(d.querySelector('section.pv-list').classList.contains('is-loading'),true);
 antes=e.lists().length;
 e.change(t.caixa('7'),true);await settle();
 assert.equal(e.lists().length,antes+1);assert.deepEqual(e.last(),comOsNumeros);assert.deepEqual(v.enviados().at(-1).body,{de:'2026-12-05',ate:'2026-12-11'});
 abrir();await settle();await settle();
 assert.equal(e.lists().length,antes+1,'os números atrasados do Hoje não pedem lista nenhuma');
 assert.ok(e.lists().every(c=>!(c.body.enviados||[]).includes('310854')));
 assert.deepEqual(t.marcadas(),['7']);assert.equal(d.querySelector('[data-pv-count]').textContent,'1 pedido · 0 selecionados');
 assert.equal(d.querySelector('section.pv-list').classList.contains('is-loading'),false);
});

test('11/12: with the shortcut Hoje on the day of the shipment, after midnight the Atualizar asks for the orders shipped on the new day and goes back to the first page (as M-257 does for the purchase day)',async()=>{
 const e=await setup(),d=e.d,t=dataTela(e),v=envioTela(e),acerta=relogio(e,'2026-12-10T23:58:00-03:00');
 const muitos=muitosPedidos(e);
 t.abre();e.change(v.dia('envio'),true);await settle();e.change(t.caixa('hoje'),true);await settle();
 assert.deepEqual(v.enviados().at(-1).body,{de:'2026-12-10',ate:'2026-12-10'});
 d.querySelector('[data-pv-page="1"]').click();await settle();
 assert.deepEqual(e.last(),{situacoes:[6],enviados:muitos,offset:50,limit:50});
 // No mesmo dia o Atualizar fica na página (e lê os números de novo: um pedido pode ter saído agora).
 let antes=e.f.calls.length;
 d.querySelector('[data-pv-refresh]').click();await settle(12);
 assert.deepEqual(v.ordem(antes),[ENVIADOS_ROTA,LISTA_ROTA]);assert.deepEqual(v.enviados().at(-1).body,{de:'2026-12-10',ate:'2026-12-10'});assert.equal(e.last().offset,50);
 // Virou o dia: os enviados do dia novo, na 1ª página.
 acerta('2026-12-11T00:01:00-03:00');antes=e.f.calls.length;
 d.querySelector('[data-pv-refresh]').click();await settle(12);
 assert.deepEqual(v.ordem(antes),[ENVIADOS_ROTA,LISTA_ROTA]);assert.deepEqual(v.enviados().at(-1).body,{de:'2026-12-11',ate:'2026-12-11'});
 assert.deepEqual(e.last(),{situacoes:[6],enviados:muitos,offset:0,limit:50});assert.equal(d.querySelector('.pv-pager span').textContent,'1–50 de 60');
 t.abre();assert.deepEqual(t.marcadas(),['hoje']);assert.deepEqual(t.campos(),['2026-12-11','2026-12-11']);assert.deepEqual(v.vale(),['envio']);
});

// M-257 (02/12/2026): "uma função só" com a aba Movimentação do Estoque (M-256): os atalhos da Data e a
// conta dos dias ficam num arquivo só das telas do ERP (fora os comentários). Quem publicar por último
// (M-256 ou M-257) apaga a sua cópia e usa a outra.
function atalhosDaData(arquivos){
 const semComentario=src=>src.replace(/\/\*[\s\S]*?\*\//g,'').replace(/^\s*\/\/.*$/gm,'');
 const onde=re=>Object.keys(arquivos).filter(n=>re.test(semComentario(arquivos[n])));
 return {diasAntes:onde(/\bfunction\s+diasAntes\s*\(|\bdiasAntes\s*=(?!=)/),atalhos:onde(/(['"`])Últimos 30 dias\1/)};
}
test('M-257: one function only — the Data shortcuts and the day count are defined in a single file of the ERP screens (whoever publishes second, M-256 or M-257, drops its copy)',()=>{
 const arquivos=Object.fromEntries(scripts.map(n=>[n,fs.readFileSync(path.join(assets,n),'utf8')]));
 const hoje=atalhosDaData(arquivos);
 assert.equal(hoje.diasAntes.length,1,`diasAntes definida em: ${hoje.diasAntes.join(', ')||'nenhum arquivo'}`);
 assert.deepEqual(hoje.atalhos,hoje.diasAntes,'os atalhos ficam no mesmo arquivo da conta dos dias');
 // Uma segunda cópia (como a do product-movement.js da M-256) não passa.
 const copia="const DATA_ATALHOS=[['hoje','Hoje',0],['7','Últimos 7 dias',6],['30','Últimos 30 dias',29]];\nfunction diasAntes(dia,n){return dia;}";
 const duas=atalhosDaData({...arquivos,'outra-tela.js':copia});
 assert.equal(duas.diasAntes.length,2);assert.equal(duas.atalhos.length,2);
});

test('M-177: Layout has the 30 columns in table order (M-911: Estoque left, Reembolso and Chamado in the last group, Problemas; M-469; the 10 of M-177, Logística, of 03/12, the 4 and Qtd of 08/12, Localização, of 09/12, and Nota, of 11/12 (M-808), off; Previsão de entrega and Status na plataforma, of 01/12, and Imprimir etiqueta, of 08/12, on), shows them in screen order with the asked widths, and one line per item',async()=>{
 const e=await setup({labels:true}),d=e.d;
 const box=e.menu('layout');
 assert.deepEqual([...box.querySelectorAll('[data-pv-layout-row]')].map(r=>[r.querySelector('label').textContent,r.querySelector('input').checked]),[
  ['Data',true],['Cliente',true],['CEP',false],['Plataforma',true],['Conta',true],['Situação',true],['Total (R$)',true],
  ['Descrição',false],['Código',false],['Quantidade',false],['Produtos categoria',false],['Categoria de venda',false],['Produtos condições',false],['Centro de custo',false],
  ['Status na plataforma',true],['Localização',false],['Previsão de entrega',true],['Monitorar',false],
  ['Envio',true],['Corte',false],['Imprimir etiqueta',true],['Etiqueta',false],['Tag de envio',false],['Vídeo envio',false],['Impressão',false],['Nota',false],
  ['Vídeo devolução',false],['Devolução',true],['Reembolso',true],['Chamado',false]]);
 // "Filtrar" nas novas menos CEP, na Logística (03/12/2026: o filtro dela saiu da barra) e na Plataforma (M-785); as de antes filtram pela barra.
 // M-817 (12/12/2026): a Etiqueta não tem mais "Filtrar": o filtro dela foi para a barra (Etiqueta ▾).
 // M-912 e M-913 (15/12/2026): o Total, a Previsão de entrega, o Status, os dois vídeos, a Devolução e o Reembolso
 // ganharam o "Filtrar" (pedidos2-filtros-layout-m912.cjs).
 assert.deepEqual([...box.querySelectorAll('[data-pv-layout-filter]')].map(b=>b.dataset.pvLayoutFilter).sort(),['categoria_venda','centro_custo','chamado','devolucao','logistica','plataforma','previsao_entrega','produtos','produtos_categoria','produtos_condicoes','reembolso','sku','status','tag_envio','total','video_devolucao','video_envio']);
 d.querySelector('[data-pv-layout-all]').click();await settle();await settle();
 assert.deepEqual(e.headers(),['','Pedido marketplace','Data','Cliente','CEP','Plataforma','Conta','Situação','Total (R$)','Descrição','Código','Qtd','Produtos categoria','Categoria de venda','Produtos condições','Centro de custo','Status','Localização','Prev. entrega','Monitorar','Envio','Corte','Imprimir','Etiqueta','Tag de envio','Vídeo envio','Impressão','Nota','Vídeo devolução','Devolução','Reembolso','Chamado']);
 // M-658 (08/12/2026): a coluna Produtos tem os 300px ou a largura do maior item da página (sem tela, 6,5px por letra + 18).
 const maiorItem=Math.max(...[...d.querySelectorAll('table.pv-grid td.desc-inteira>.pv-linha')].map(s=>s.textContent.length)),produtos=Math.max(300,Math.ceil(maiorItem*6.5)+18);
 assert.ok(produtos>300,'o maior item da página passa dos 300px');
 assert.deepEqual([...d.querySelectorAll('table.pv-grid col')].slice(4).map(c=>e.css(c).width),['90px','84px','170px','196px','96px',`${produtos}px`,'170px','64px','130px','150px','130px','130px',PV_STATUS_LARGURA,'220px','96px','96px','104px','96px','104px','156px','130px','96px','96px','112px','116px','104px','96px','104px','auto']);
 assert.equal(d.querySelector('table.pv-grid').style.minWidth,`${34+214+88+210+90+84+170+196+96+produtos+170+64+130+150+130+130+150+220+96+96+104+96+104+156+130+96+96+112+116+104+96+104}px`);assert.equal(d.querySelector('table.pv-grid').style.width,'100%');
 // M-786: a coluna Número (o número do sistema antigo) e a Rastreamento saíram da tela e do Layout.
 assert.equal(d.querySelector('[data-pv-column="numero"],[data-pv-column="rastreamento"],th[data-column="numero"],th[data-column="rastreamento"],[data-pv-rastreio]'),null);
 assert.equal(JSON.parse(e.w.localStorage.getItem('erp.pedidos2.colunas')).chamado,true,'a escolha fica neste navegador');
 // 310854: dois kits, um por linha, "2× " no de quantidade 2; kit numa linha com os de dentro na dica.
 const prod=e.cell('2000016301250687','Descrição');
 assert.deepEqual([...prod.querySelectorAll('.pv-linha')].map(l=>l.textContent),['Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Preto','2× Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa']);
 assert.match(prod.querySelectorAll('.pv-linha')[1].title,/Mala 16 Rosa \(b112\.16\)/);
 assert.deepEqual([...e.cell('2000016301250687','Código').querySelectorAll('.pv-linha')].map(l=>l.textContent),['b115.16.20.24','b112.16.20.24']);assert.ok(e.cell('2000016301250687','Código').classList.contains('pv-mono'));
 // Quantidade (08/12/2026; "Qtd" só no cabeçalho da lista): a de cada item, na linha do produto e do código dele; a dica é a do item.
 assert.deepEqual([...e.cell('2000016301250687','Qtd').querySelectorAll('.pv-linha')].map(l=>l.textContent),['1','2']);assert.match(e.cell('2000016301250687','Qtd').querySelectorAll('.pv-linha')[1].title,/Mala 16 Rosa \(b112\.16\)/);
 assert.deepEqual([...e.cell('261130KQCTTCRB','Qtd').querySelectorAll('.pv-linha')].map(l=>l.textContent).length,[...e.cell('261130KQCTTCRB','Código').querySelectorAll('.pv-linha')].length);
 // M-911 (15/12/2026): a coluna Estoque saiu da tabela e do Layout (Quantidade continua).
 assert.equal(d.querySelector('[data-pv-column="estoque"],th[data-column="estoque"],col.pv-col-estoque'),null);
 assert.deepEqual([...e.cell('2000016301250687','Categoria de venda').querySelectorAll('.pv-linha')].map(l=>l.textContent),['—','Viagem']);
 assert.deepEqual([...e.cell('2000016301250687','Produtos categoria').querySelectorAll('.pv-linha')].map(l=>l.textContent),['Mala Kit','Mala Kit']);
 assert.deepEqual([...e.cell('2000016301250687','Tag de envio').querySelectorAll('.pv-linha')].map(l=>l.textContent),['—','—']);
 // Centro de custo e condições vêm do DaVinci (o mesmo corpo do Produtos 2), item a item.
 const regras=e.calls('/api/produto-regras/lista');assert.equal(regras.length,1);assert.equal(regras[0].credentials,'same-origin');
 assert.ok(regras[0].body.produtos.some(p=>p.sku==='b112.16.20.24'));
 assert.deepEqual([...e.cell('2000016301250687','Centro de custo').querySelectorAll('.pv-linha')].map(l=>l.textContent),['Mala','Mala']);
 assert.deepEqual([...e.cell('2000016301250687','Produtos condições').querySelectorAll('.pv-linha')].map(l=>l.textContent),['—','Novo, Avulso']);
 assert.equal(e.cell('2000016301250687','CEP').textContent,'01310-100');assert.ok(e.cell('2000016301250687','CEP').classList.contains('pv-mono'));
 assert.equal(e.cell('261130KQCTTCRB','CEP').textContent,'—');
 // Etiqueta e Chamado.
 const disp=e.cell('2000019863142634','Etiqueta').querySelector('[data-pv-label]');assert.equal(disp.textContent,'Disponível');assert.equal(disp.title,'Clique para imprimir a etiqueta');
 assert.equal(e.cell('261130KQCTTCRB','Etiqueta').textContent,'Aguardando');assert.equal(e.cell('PO-029-1','Etiqueta').textContent,'—');
 assert.deepEqual(e.calls('/api/chamados/por-pedidos').map(c=>[c.body,c.credentials]),[[{numeros:null},'same-origin']]);
 assert.equal(e.cell('2000019863142634','Chamado').textContent,'Aberto');assert.equal(e.cell('2000019863142634','Chamado').title,'Chamado 2611070MEUH6DQQ · Devolução');
 assert.equal(e.cell('261130KQCTTCRB','Chamado').textContent,'—');
 // M-786: sem a Rastreamento, a tela não lê mais o rastreio na conta.
 assert.equal(e.calls('/api/erp-local/store-sales/tracking').length,0);
 d.querySelector('table.pv-grid').click();await settle();
 // O clique na lista fechou o Layout; Limpar desmarca todas as colunas (Pedido marketplace e a caixinha ficam).
 assert.equal(d.querySelector('[data-pv-menu-box]'),null);
 e.menu('layout');d.querySelector('[data-pv-layout-none]').click();await settle();assert.deepEqual(e.headers(),['','Pedido marketplace']);
});

// M-469 (04/12/2026): a ordem das colunas pelo Layout, com a função comum da M-466 (app.js; o arrasto em si está no
// ui.cjs). O jsdom não tem tela: o menu ganha aqui linhas de 24px, uma embaixo da outra.
const M469_ORDEM='erp.pedidos2.colunas_ordem',M469_COLUNAS='erp.pedidos2.colunas',M469_PRODUTOS='["cost","condicao"]';
// M-786 (11/12/2026): a ordem de fábrica é a dos grupos do Layout (M-911: 6, com Problemas por último); a
// coluna só muda de lugar dentro do grupo dela. M-785: a Plataforma antes da Conta. M-808: a Nota depois da Impressão.
const M786_GRUPOS={pedido:['data','cliente','cep','plataforma','conta','situacao','total'],estoque:['produtos','sku','qtd','produtos_categoria','categoria_venda','produtos_condicoes','centro_custo'],logistica:['status','localizacao','previsao_entrega','logistica'],envio:['envio','corte','imprimir','etiqueta','tag_envio','video_envio','impressao','nota'],devolucao:['video_devolucao','devolucao'],problemas:['reembolso','chamado']};
const m469Fabrica=Object.values(M786_GRUPOS).flat();
const M786_VISTAS=['data','cliente','plataforma','conta','situacao','total','status','previsao_entrega','envio','imprimir','devolucao','reembolso'];
const M786_VISTAS_TITULOS=['','Pedido marketplace','Data','Cliente','Plataforma','Conta','Situação','Total (R$)','Status','Prev. entrega','Envio','Imprimir','Devolução','Reembolso'];
const m469Antes=(chave,de)=>{const r=m469Fabrica.filter(k=>k!==chave);r.splice(r.indexOf(de),0,chave);return r;};
async function m469(opts={}){
 const e=await setup({...opts,guardado:{'erp.produtos2.colunas_ordem':M469_PRODUTOS,...opts.guardado}}),{w,d}=e;
 w.HTMLElement.prototype.getBoundingClientRect=function(){
  // Cada linha do menu (o título do grupo, a coluna, a caixa do "Filtrar") tem 24px, uma embaixo da outra; o grupo
  // vai do título dele até a última linha dele; o menu, do alto ao fim.
  const lista=this.closest('.p2-layout-menu')?.querySelector('.p2-layout-options'),linhas=lista?[...lista.querySelectorAll('.pv-layout-grupo>*')]:[];
  const caixa=(i,n,dy=0)=>{const top=24*i+dy,height=24*n;return {top,height,bottom:top+height,left:0,right:256,width:256,x:0,y:top};};
  if(this.matches('.pv-layout-grupo'))return caixa(linhas.indexOf(this.firstElementChild),this.children.length);
  let linha=this;while(linha&&!linha.parentElement?.matches?.('.pv-layout-grupo'))linha=linha.parentElement;
  return linha?caixa(linhas.indexOf(linha),1,Number(/,\s*(-?[\d.]+)px\)/.exec(linha.style.transform)?.[1]||0)):caixa(0,linhas.length);
 };
 e.layout=()=>d.querySelector('[data-pv-menu-box="layout"]')||e.menu('layout');
 e.linhas=()=>[...e.layout().querySelectorAll('[data-pv-layout-row]')].map(l=>l.dataset.pvLayoutRow);
 e.alca=k=>e.layout().querySelector(`[data-pv-ordem="${k}"]`);e.nome=k=>e.alca(k).nextElementSibling;
 e.ponteiro=(tipo,alvo,y)=>alvo.dispatchEvent(new w.PointerEvent(tipo,{bubbles:true,cancelable:true,pointerId:1,buttons:tipo==='pointerup'?0:1,clientX:50,clientY:y}));
 const meio=el=>el.getBoundingClientRect().top+12;
 e.pega=(alvo,sobre)=>{e.ponteiro('pointerdown',alvo,meio(alvo));e.ponteiro('pointermove',alvo,meio(e.alca(sobre)));};
 // Solta, e o navegador manda o clique em seguida (aqui, no nome da coluna Data).
 e.solta=async()=>{e.ponteiro('pointerup',d.body,0);e.nome('data').click();await wait(5);};
 e.leva=async(alvo,sobre)=>{e.pega(alvo,sobre);await e.solta();};
 e.guardado=()=>w.localStorage.getItem(M469_ORDEM);
 e.colunas=()=>[...d.querySelectorAll('table.pv-grid th[data-column]')].map(th=>th.dataset.column);
 e.excel=async()=>{d.querySelector('[data-pv-excel]').click();await settle();return e.calls('/api/erp-local/store-sales/excel').at(-1).body.colunas;};
 return e;
}

test('M-469: Conta dragged before Data — menu, titles, widths, cells and Excel follow at once; the box and Pedido marketplace stay first; no new reading; page, selection, filters and the open menu stay; the other keys are untouched',async()=>{
 const e=await m469({guardado:{[M469_COLUNAS]:'{"cliente":false,"total":false,"produtos":true}'}}),{d,w}=e;
 assert.deepEqual(e.linhas(),m469Fabrica);assert.equal(e.guardado(),null,'abrir não grava');
 assert.deepEqual(e.headers(),['','Pedido marketplace','Data','Plataforma','Conta','Situação','Descrição','Status','Prev. entrega','Envio','Imprimir','Devolução','Reembolso']);
 assert.deepEqual([...e.layout().querySelectorAll(':scope > .catalog-bar-menu-head button')].map(b=>[b.textContent,b.type]),[['Marcar todas','button'],['Limpar','button'],['Ordem original','button']]);
 assert.doesNotMatch(e.layout().outerHTML,/\s(style|on\w+)=/);
 d.querySelector('[data-pv-page="1"]').click();await settle();e.change(e.row('261130KQCTTCRB').querySelector('[data-pv-pick]'),true);
 e.layout().scrollTop=90;d.querySelector('[data-pv-frame]').scrollLeft=40;d.querySelector('[data-pv-frame]').dispatchEvent(new w.Event('scroll'));
 const largura=()=>Object.fromEntries([...d.querySelectorAll('table.pv-grid thead th')].map((th,i)=>[th.textContent,d.querySelectorAll('table.pv-grid col')[i].className]));
 const antes=largura(),fica=()=>[e.f.calls.length,d.querySelector('[data-pv-count]').textContent,d.querySelector('.pv-pager span').textContent,d.querySelectorAll('[data-pv-pick]:checked').length,d.querySelector('[data-pv-menu="situacao"]').textContent,w.localStorage.getItem(M469_COLUNAS),w.localStorage.getItem('erp.produtos2.colunas_ordem')],igual=fica();
 await e.leva(e.alca('conta'),'data');
 const ordem=['conta',...m469Fabrica.filter(k=>k!=='conta')];
 assert.deepEqual(e.headers(),['','Pedido marketplace','Conta','Data','Plataforma','Situação','Descrição','Status','Prev. entrega','Envio','Imprimir','Devolução','Reembolso']);
 assert.deepEqual(largura(),antes,'a largura vai com a coluna');assert.equal(d.querySelector('table.pv-grid col:last-child').className,'pv-col-resto');
 assert.equal(e.cell('261130KQCTTCRB','Conta').title,'Shopee · vortan');assert.equal(e.cell('261130KQCTTCRB','Data').textContent,'29/11/2026');
 assert.deepEqual([e.linhas(),JSON.parse(e.guardado())],[ordem,ordem]);
 assert.deepEqual(fica(),igual);assert.equal(e.layout().scrollTop,90,'a rolagem do menu');assert.equal(d.querySelector('[data-pv-frame]').scrollLeft,40);
 assert.ok(d.querySelector('[data-pv-column="data"]').checked,'o clique de soltar não desmarca');assert.ok(!d.querySelector('[data-pv-menu="layout"]').classList.contains('is-filtered'),'a ordem não acende o Layout');
 d.querySelector('[data-pv-picks-clear]').click();assert.deepEqual(await e.excel(),['pedido_marketplace','conta','data','plataforma','situacao','produtos','previsao_entrega','reembolso']);
 // A escondida guarda o lugar; recarregar mantém.
 e.nome('conta').click();assert.equal(e.colunas()[0],'data');e.nome('conta').click();assert.equal(e.colunas()[0],'conta');
 const outra=await m469({guardado:{...w.localStorage}});assert.deepEqual([outra.headers(),outra.linhas()],[e.headers(),ordem]);
});

test('M-469: by the name too; "Filtrar" and its box never drag and walk with the row; Esc, pointercancel and a redraw in the middle change nothing and keep the menu open',async()=>{
 const e=await m469(),{d,w}=e,naMao=()=>d.querySelectorAll('.ordem-levantada,.ordem-traco').length;
 const quadro=e.filter('sku');
 for(const alvo of [d.querySelector('[data-pv-column="sku"]'),d.querySelector('[data-pv-layout-filter="sku"]'),quadro.querySelector('label'),quadro.querySelector('[data-pv-skuq]')]){e.pega(alvo,'produtos');assert.equal(naMao(),0);e.ponteiro('pointerup',alvo,0);}
 const esc=()=>e.key(d.body,'Escape'),igual=texto=>assert.deepEqual([naMao(),e.linhas(),e.guardado()],[0,m469Fabrica,null],texto);
 e.pega(e.nome('sku'),'produtos');assert.equal(naMao(),2);const menu=e.layout();
 // Uma leitura que chega no meio do arrasto espera.
 w.eval('pvRender()');assert.equal(e.layout(),menu);assert.equal(naMao(),2);
 esc();assert.equal(e.layout(),menu,'o Esc não fecha o menu');await e.solta();igual('Esc');assert.notEqual(e.layout(),menu,'o desenho que esperou sai depois');
 e.pega(e.alca('sku'),'produtos');e.ponteiro('pointercancel',d.body,0);igual('pointercancel');
 const valores=()=>d.querySelector('[data-pv-layout-box="sku"] .p2-layout-values');e.type(d.querySelector('[data-pv-skuq]'),'mala');valores().scrollTop=30;
 await e.leva(e.nome('sku'),'produtos');assert.deepEqual(e.linhas(),m469Antes('sku','produtos'));
 assert.equal(d.querySelector('[data-pv-layout-row="sku"]').nextElementSibling,d.querySelector('[data-pv-layout-box="sku"]'),'o Filtrar aberto anda junto');
 assert.equal(valores().scrollTop,30,'com a rolagem dele');e.type(d.querySelector('[data-pv-skuq]'),'kit');assert.equal(valores().scrollTop,0,'a busca nova volta ao alto');
 esc();assert.equal(d.querySelector('[data-pv-menu-box]'),null,'sem arrasto, o Esc fecha o menu');
});

test('M-469: before the first state the redraw also waits for the drop, and the order is already the saved one',async()=>{
 const e=await m469({hold:['/api/erp-local/state'],guardado:{[M469_ORDEM]:JSON.stringify(m469Antes('total','data'))}}),{d,w}=e;
 assert.equal(e.colunas()[0],'total');
 const menu=e.layout();e.pega(e.alca('conta'),'total');w.eval('pvSemEstado()');assert.equal(e.layout(),menu);
 await e.solta();assert.equal(e.colunas()[0],'conta');assert.equal(d.querySelectorAll('tr[data-pv-row]').length,5);
});

// 08/12/2026 (Marco: "queria que fosse possível também arrastar a própria coluna pra organizar ela, então pego a de
// data e moveu"): a coluna muda de lugar também pelo cabeçalho dela na tabela (ordemTh, app.js), arrastado para os
// lados. Aqui cada título tem 100px de largura, um ao lado do outro, e a tabela vai de 10 a 610px de altura.
test('08/12: a column is also dragged by its own header — after 4px, with the mouse; the upright line shows the gap; dropping writes the same order of the Layout (hidden ones stay where they were), with no reading and no sorting; a plain click still sorts; Esc, touch and the fixed columns change nothing',async()=>{
 const e=await m469(),{d,w}=e,doMenu=w.HTMLElement.prototype.getBoundingClientRect;
 w.HTMLElement.prototype.getBoundingClientRect=function(){
  if(this.matches('thead th')){const i=[...this.parentElement.children].indexOf(this);return {left:100*i,right:100*i+100,width:100,top:10,bottom:34,height:24,x:100*i,y:10};}
  if(this.matches('table'))return {left:0,right:2000,width:2000,top:10,bottom:610,height:600,x:0,y:10};
  if(this.matches('[data-pv-frame]'))return {left:0,right:1200,width:1200,top:10,bottom:700,height:690,x:0,y:10};
  return doMenu.call(this);
 };
 const th=k=>d.querySelector(`table.pv-grid th[data-column="${k}"]`),bt=k=>th(k).querySelector('button[data-pv-ordenar]')||th(k),esq=k=>th(k).getBoundingClientRect().left;
 const pt=(tipo,alvo,x,extra={})=>alvo.dispatchEvent(new w.PointerEvent(tipo,{bubbles:true,cancelable:true,pointerId:1,buttons:tipo==='pointerup'?0:1,clientX:x,clientY:20,...extra}));
 const traco=()=>d.querySelector('.ordem-traco-th'),naMao=()=>d.querySelectorAll('.ordem-levantada,.ordem-traco').length;
 // Solta, e o navegador manda o clique em seguida no que estava apertado.
 const solta=async(k,x)=>{pt('pointerup',d.body,x);bt(k).click();await settle();};
 // M-786: à vista, na ordem dos grupos: Data 200, Cliente 300, Plataforma 400, Conta 500, Situação 600, Total 700, Status 800…
 const vistas=M786_VISTAS;
 // As que se movem levam a marca (e a mão do CSS); a caixinha, o Pedido marketplace e a sobra, não.
 assert.deepEqual(e.colunas(),vistas);assert.deepEqual([...d.querySelectorAll('table.pv-grid th[data-ordem-th]')].map(t=>t.getAttribute('data-pv-ordem-th')),vistas);
 assert.equal(d.querySelectorAll('table.pv-grid thead th').length,vistas.length+3);
 assert.match(realCss,/th\[data-ordem-th\]\{cursor:grab;[^}]*user-select:none\}/);assert.match(realCss,/\.ordem-traco\.ordem-traco-th\{position:fixed;[^}]*width:2px/);
 // O clique simples (aperta e solta no lugar) ordena como sempre.
 pt('pointerdown',bt('data'),250);pt('pointermove',bt('data'),252);assert.equal(naMao(),0,'menos de 4px não levanta');
 await solta('data',252);assert.equal(e.last().ordem,'data_asc');assert.equal(e.guardado(),null);
 bt('data').click();await settle();assert.equal('ordem' in e.last(),false);
 // A Data até a Situação: o título levantado, o traço em pé no vão (600px), do cabeçalho ao fim da tabela.
 const leituras=e.lists().length;
 pt('pointerdown',bt('data'),250);pt('pointermove',bt('data'),595);
 assert.ok(th('data').classList.contains('ordem-levantada'));assert.equal(naMao(),2);
 assert.deepEqual([traco().hidden,traco().style.left,traco().style.top,traco().style.height,traco().parentElement],[false,'600px','10px','600px',d.body]);
 assert.equal(e.guardado(),null,'só grava ao soltar');
 // No próprio lugar (o vão de antes ou o de depois dela) não há traço.
 pt('pointermove',bt('data'),215);assert.equal(traco().hidden,true);pt('pointermove',bt('data'),290);assert.equal(traco().hidden,true);
 pt('pointermove',bt('data'),595);await solta('data',595);
 assert.deepEqual(e.colunas(),['cliente','plataforma','conta','data','situacao','total','status','previsao_entrega','envio','imprimir','devolucao','reembolso']);assert.equal(naMao(),0);
 assert.deepEqual(JSON.parse(e.guardado()),m469Antes('data','situacao'));
 assert.equal(e.lists().length,leituras,'nenhuma leitura');assert.equal('ordem' in e.last(),false,'o clique de soltar não ordena');
 assert.equal(th('data').getAttribute('aria-sort'),'descending');
 // O menu Layout segue a mesma ordem (é a mesma chave).
 assert.deepEqual(e.linhas(),m469Antes('data','situacao'));d.querySelector('[data-pv-menu="layout"]').click();await settle();
 // M-786: no fim do grupo dela: o Cliente solto no vão entre o Total (do grupo Pedido) e o Status (da Logística)
 // entra depois do Total; as desmarcadas (CEP, Localização, Monitorar…) ficam onde estavam.
 pt('pointerdown',th('cliente'),250);pt('pointermove',th('cliente'),798);assert.equal(traco().style.left,'800px');await solta('cliente',798);
 const fim=m469Antes('data','situacao').filter(k=>k!=='cliente');fim.splice(fim.indexOf('total')+1,0,'cliente');
 assert.deepEqual(JSON.parse(e.guardado()),fim);assert.deepEqual(e.colunas(),['plataforma','conta','data','situacao','total','cliente','status','previsao_entrega','envio','imprimir','devolucao','reembolso']);
 assert.deepEqual(fim.slice(fim.indexOf('status'),fim.indexOf('status')+4),['status','localizacao','previsao_entrega','logistica']);
 // M-786: solta no meio de outro grupo (o Cliente depois do Reembolso, no fim da tabela; o Status antes da Data), nada muda.
 pt('pointerdown',th('cliente'),750);pt('pointermove',th('cliente'),1298);assert.equal(traco().style.left,'1300px');await solta('cliente',1298);
 pt('pointerdown',th('status'),850);pt('pointermove',th('status'),202);assert.equal(traco().style.left,'200px');await solta('status',202);
 assert.deepEqual(JSON.parse(e.guardado()),fim);assert.equal(e.colunas()[5],'cliente');assert.equal(naMao(),0);
 // O Excel sai na ordem nova.
 assert.deepEqual(await e.excel(),['pedido_marketplace','plataforma','conta','data','situacao','total','cliente','previsao_entrega','reembolso']);
 // Esc no meio cancela (e o clique de soltar não ordena); o toque não arrasta; soltar no mesmo lugar não grava.
 const antes=e.guardado();
 pt('pointerdown',bt('data'),350);pt('pointermove',bt('data'),800);assert.equal(naMao(),2);e.key(d.body,'Escape');assert.equal(naMao(),0);await solta('data',800);
 assert.equal(e.guardado(),antes);assert.equal('ordem' in e.last(),false);await wait(5);
 pt('pointerdown',th('total'),250,{pointerType:'touch'});pt('pointermove',th('total'),800,{pointerType:'touch'});assert.equal(naMao(),0);pt('pointerup',d.body,800,{pointerType:'touch'});
 pt('pointerdown',th('plataforma'),250);pt('pointermove',th('plataforma'),270);assert.equal(naMao(),2);pt('pointerup',d.body,270);await settle();assert.equal(e.guardado(),antes);assert.equal(naMao(),0);
 // A caixinha e o Pedido marketplace não se arrastam.
 const fixo=d.querySelector('table.pv-grid th.pv-numero');pt('pointerdown',fixo,150);pt('pointermove',fixo,800);assert.equal(naMao(),0);pt('pointerup',d.body,800);
 // "Ordem original" do menu desfaz também o que foi arrastado pelo cabeçalho.
 e.layout().querySelector('[data-pv-ordem-original]').click();await settle();assert.equal(e.guardado(),null);assert.deepEqual(e.colunas(),vistas);
});

test('M-469: reading the order (unknown and repeated out, a missing one after the one before it, broken = factory, nothing written); Marcar todas and Limpar keep it; "Ordem original" clears only its key',async()=>{
 // M-786: a ordem guardada antes dos grupos (o Chamado antes da Conta) é lida com cada coluna de volta ao grupo dela: o
 // Chamado passa à frente do Reembolso, dentro de Problemas (M-911).
 const chamadoAntes=[...m469Fabrica.filter(k=>!M786_GRUPOS.problemas.includes(k)),'chamado','reembolso'];
 for(const [texto,ordem] of [['{',m469Fabrica],['{"a":1}',m469Fabrica],['["chamado","pedido_marketplace","conta","chamado"]',chamadoAntes],[JSON.stringify(m469Antes('conta','data').filter(k=>k!=='chamado')),m469Antes('conta','data')]]){
  const e=await m469({guardado:{[M469_ORDEM]:texto}});assert.deepEqual(e.linhas(),ordem,texto);assert.equal(e.guardado(),texto,'ler não grava');
 }
 // M-786: puxado para outro grupo (até a Data), o Chamado para no alto do grupo dele: antes do Reembolso.
 const e=await m469(),{d,w}=e;await e.leva(e.alca('chamado'),'data');const ordem=e.guardado();assert.deepEqual(JSON.parse(ordem),m469Antes('chamado','reembolso'));
 for(const b of ['none','all']){e.layout().querySelector(`[data-pv-layout-${b}]`).click();assert.equal(e.guardado(),ordem);assert.equal(e.linhas().at(-2),'chamado');}
 await settle();e.nome('cep').click();const colunas=w.localStorage.getItem(M469_COLUNAS),leituras=e.f.calls.length,botao=e.layout().querySelector('[data-pv-ordem-original]');
 botao.focus();botao.click();
 assert.deepEqual([e.guardado(),e.linhas(),e.colunas()],[null,m469Fabrica,m469Fabrica.filter(k=>k!=='cep')]);
 assert.deepEqual([w.localStorage.getItem(M469_COLUNAS),w.localStorage.getItem('erp.produtos2.colunas_ordem'),e.f.calls.length],[colunas,M469_PRODUTOS,leituras]);
 assert.ok(d.activeElement.matches('[data-pv-ordem-original]'),'menu aberto, foco no botão');
 // Sem cópia da função da M-466: a tela só chama.
 assert.doesNotMatch(fs.readFileSync(path.join(assets,'pedidos2.js'),'utf8'),/Arraste para mudar|Ordem original|ordem-levantada|ordem-traco|pointerdown/);
});

test('M-177: "Filtrar" in the Layout sends each filter (categories, tags, label, tracking, cost center and conditions as SKUs, chamado as numbers, Produtos/SKU by search) and lights the Layout even with the column off',async()=>{
 const e=await setup(),d=e.d;
 const lay=()=>d.querySelector('[data-pv-menu="layout"]');
 let box=e.filter('produtos_categoria');
 assert.deepEqual([...box.querySelectorAll('.p2-layout-values label')].map(l=>l.textContent),['Acessórios','Celular','Celular Kit','Mala','Mala Kit','Sem categoria']);
 e.change(e.option('data-pv-lvalue','produtos_categoria','Celular'),false);await settle();
 assert.deepEqual(e.last().categorias,['Acessórios','Celular Kit','Mala','Mala Kit','sem']);
 assert.ok(lay().classList.contains('is-filtered'));assert.equal(d.querySelector('[data-pv-layout-filter="produtos_categoria"]').textContent,'Filtro ligado');
 assert.ok(!d.querySelector('[data-pv-column="produtos_categoria"]').checked,'vale com a coluna desmarcada');
 d.querySelector('[data-pv-lall="produtos_categoria"]').click();await settle();assert.equal(e.last().categorias,undefined,'todas marcadas = sem filtro');
 // 11/12/2026, Marco: só as tags de Cadastros › Tag de envio; "Sem tag" não é opção (a tag é posta aqui).
 box=e.filter('tag_envio');assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['.ci','.pi','.sp']);
 assert.equal(e.option('data-pv-lvalue','tag_envio','sem'),null);
 e.change(e.option('data-pv-lvalue','tag_envio','.ci'),false);await settle();assert.deepEqual(e.last().tags,['.pi','.sp']);
 // M-817: o filtro da Etiqueta saiu daqui para a barra, com a regra da barra (vale o que está MARCADO).
 assert.equal(d.querySelector('[data-pv-layout-filter="etiqueta"]'),null);
 box=e.menu('etiqueta');assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['Aguardando','Disponível']);
 e.change(e.option('data-pv-option','etiqueta','disponivel'),true);await settle();assert.deepEqual(e.last().etiqueta,['disponivel']);
 d.querySelector('[data-pv-menu="etiqueta"]').click();
 assert.equal(d.querySelector('[data-pv-layout-filter="rastreamento"]'),null,'M-786: sem a Rastreamento e sem o filtro dela');assert.equal('rastreio' in e.last(),false);
 // M-785: o "Filtrar" da Plataforma tem as mesmas opções do filtro Plataforma da barra, e os dois valem juntos.
 box=e.filter('plataforma');assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['ML','Shopee','Temu']);
 e.change(e.option('data-pv-lvalue','plataforma','temu'),false);await settle();assert.deepEqual(e.last().plataformas,['ml','shopee']);
 assert.equal(d.querySelector('[data-pv-layout-filter="plataforma"]').textContent,'Filtro ligado');
 e.menu('plataforma');for(const v of ['shopee','temu'])e.change(e.option('data-pv-option','plataforma',v),true);await settle();assert.deepEqual(e.last().plataformas,['shopee'],'o da barra (Shopee e Temu) e o do Layout (sem a Temu): só a Shopee');
 for(const v of ['shopee','temu'])e.change(e.option('data-pv-option','plataforma',v),false);await settle();assert.deepEqual(e.last().plataformas,['ml','shopee'],'sem o da barra, fica o do Layout');
 e.filter('plataforma');d.querySelector('[data-pv-lall="plataforma"]').click();await settle();assert.equal(e.last().plataformas,undefined,'todas marcadas = sem filtro');
 // Centro de custo: as opções vêm do DaVinci; o filtro vira a lista de SKUs do cadastro.
 box=e.filter('centro_custo');await settle();box=d.querySelector('[data-pv-layout-box="centro_custo"]');
 assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['Celular','Mala','Sem centro de custo']);
 e.change(e.option('data-pv-lvalue','centro_custo','Mala'),false);await settle();
 const semMala=e.last().listas_skus.centro_custo;
 assert.ok(semMala.includes('dg090.pi')&&semMala.includes('a001.pi')&&semMala.includes('b111.16'),'Celular e os sem centro');
 assert.ok(!semMala.includes('b051.24')&&!semMala.includes('b112.16.20.24'),'sem os de Mala (o herdado conta)');
 box=e.filter('categoria_venda');assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['Viagem','Sem categoria de venda']);
 e.change(e.option('data-pv-lvalue','categoria_venda','sem'),false);await settle();
 assert.deepEqual(e.last().listas_skus.categoria_venda,['b112.16.20.24']);
 box=e.filter('produtos_condicoes');assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['Avulso','Novo','Salvado','Sem condição']);
 d.querySelector('[data-pv-lnone="produtos_condicoes"]').click();await settle();
 e.change(e.option('data-pv-lvalue','produtos_condicoes','Salvado'),true);await settle();
 assert.deepEqual(e.last().listas_skus.condicoes,['dg090.pi+a001.pi']);
 // Chamado: com "Sem chamado", tira os dos estados desmarcados; sem ele, só os marcados.
 box=e.filter('chamado');await settle();
 assert.deepEqual([...d.querySelectorAll('[data-pv-layout-box="chamado"] label')].map(l=>l.textContent),['Aberto','Encerrado','Sem chamado']);
 e.change(e.option('data-pv-lvalue','chamado','aberto'),false);await settle();
 assert.deepEqual(e.last().chamado,{incluir:null,excluir:['311214','2000019863142634']});
 e.change(e.option('data-pv-lvalue','chamado','sem'),false);e.change(e.option('data-pv-lvalue','chamado','aberto'),true);await settle();
 assert.deepEqual(e.last().chamado.excluir,null);assert.deepEqual([...e.last().chamado.incluir].sort(),['2000019863142634','2611070MEUH6DQQ','306472','311214']);
 // Produtos: busca por nome ou código (também peças de kit); sem busca, só as marcadas; até 150.
 box=e.filter('produtos');
 const q=box.querySelector('[data-pv-skuq="produtos"]');assert.equal(q.placeholder,'Nome ou código do produto...');
 assert.match(box.textContent,/Digite para buscar\./);
 e.type(q,'carregador');
 assert.deepEqual([...d.querySelectorAll('[data-pv-layout-box="produtos"] .pv-sku-opcao')].map(l=>l.textContent),['Carregador A001a001.pi']);
 e.change(e.option('data-pv-skuopt','produtos','a001.pi'),true);await settle();
 assert.deepEqual(e.last().listas_skus.produtos,['a001.pi']);
 e.type(d.querySelector('[data-pv-skuq="produtos"]'),'');
 assert.deepEqual([...d.querySelectorAll('[data-pv-layout-box="produtos"] .pv-sku-opcao input')].map(i=>[i.value,i.checked]),[['a001.pi',true]]);
 box=e.filter('sku');assert.equal(box.querySelector('[data-pv-skuq="sku"]').placeholder,'Código ou nome do produto...');
 e.type(box.querySelector('[data-pv-skuq="sku"]'),'b2');
 assert.equal(d.querySelectorAll('[data-pv-layout-box="sku"] .pv-sku-opcao').length,11);
 d.querySelector('[data-pv-lall="sku"]').click();await settle();assert.equal(e.last().listas_skus.sku.length,11);
 // A barra conta junto: o corpo inteiro.
 const b=e.last();assert.deepEqual(Object.keys(b),['situacoes','tags','etiqueta','listas_skus','chamado','offset','limit']);
 assert.deepEqual(Object.keys(b.listas_skus),['produtos','sku','categoria_venda','centro_custo','condicoes']);
});

test('M-176: Excel takes the marked (or the filtered) with the Layout columns in screen order, and the cost center, conditions and chamado the screen read',async()=>{
 const e=await setup(),d=e.d;
 d.querySelector('[data-pv-excel]').click();await settle();
 let x=e.calls('/api/erp-local/store-sales/excel').at(-1);
 // M-696 (10/12/2026): o Reembolso vai junto, logo depois do Total; sem pedido com valor, sem `reembolsos` (células vazias).
 assert.deepEqual(x.body,{situacoes:[6],colunas:['pedido_marketplace','data','cliente','plataforma','conta','situacao','total','previsao_entrega','reembolso']});
 assert.equal(x.headers['X-ERP-Local'],'1');
 // M-693 (10/12/2026): a planilha se chama "pedidos.xlsx" (era pedidos-de-venda.xlsx).
 assert.deepEqual(e.downloads,['pedidos.xlsx']);assert.equal(e.notice(),'Planilha com 197 pedidos baixada.');
 // Marcados: só eles (a seleção vale entre páginas); colunas do DaVinci com os valores lidos.
 e.change(e.row('2000016301250687').querySelector('[data-pv-pick]'),true);
 e.change(e.row('261130KQCTTCRB').querySelector('[data-pv-pick]'),true);
 assert.equal(d.querySelector('[data-pv-count]').textContent.replace('×',''),'197 pedidos · 2 selecionados');
 e.columns(['chamado','centro_custo','produtos_condicoes','cep','categoria_venda']);await settle();
 d.querySelector('[data-pv-page="1"]').click();await settle();assert.equal(d.querySelectorAll('[data-pv-pick]:checked').length,2,'os marcados continuam (mesmas vendas na página do dublê)');
 d.querySelector('[data-pv-excel]').click();await settle();await settle();
 x=e.calls('/api/erp-local/store-sales/excel').at(-1).body;
 assert.deepEqual(x.marcados,[{channel:'ml',store_id:MARQUEZINI,number:'2000016301250687'},{channel:'shopee',store_id:VORTAN,number:'261130KQCTTCRB'}]);
 assert.deepEqual(x.colunas,['pedido_marketplace','data','cliente','cep','plataforma','conta','situacao','total','categoria_venda','produtos_condicoes','centro_custo','previsao_entrega','reembolso','chamado']);
 assert.equal(x.por_sku.categoria_venda['b112.16.20.24'],'Viagem');
 assert.equal(x.por_sku.centro_custo['b112.16.20.24'],'Mala');assert.equal(x.por_sku.condicoes['b112.16.20.24'],'Novo, Avulso');assert.equal(x.por_sku.condicoes['a001.pi'],undefined);
 assert.deepEqual(x.chamados,{'311214':'Aberto','306472':'Encerrado'});
 assert.equal(e.notice(),'Planilha com 2 pedidos marcados baixada.');
 // Recusa do ERP: o motivo.
 e.f.excelResp=[422,{code:'colunas',message:'Coluna desconhecida: x.'}];
 d.querySelector('[data-pv-excel]').click();await settle();assert.equal(e.notice(),'Coluna desconhecida: x.');assert.ok(d.getElementById('notice').classList.contains('error'));
 // × da contagem limpa a seleção.
 d.querySelector('[data-pv-picks-clear]').click();assert.equal(d.querySelector('[data-pv-count]').textContent,'197 pedidos · 0 selecionados');
 // A caixinha do cabeçalho marca a página.
 e.change(d.querySelector('[data-pv-pick-all]'),true);assert.equal(d.querySelectorAll('[data-pv-pick]:checked').length,5);
});

test('M-177: "Disponível" prints that sale\'s label; still missing, refused and the modo consulta say why',async()=>{
 let e=await setup({labels:true}),d=e.d;e.columns(['etiqueta']);
 e.cell('2000019863142634','Etiqueta').querySelector('[data-pv-label]').click();await settle();
 assert.deepEqual(e.calls('/api/erp-local/store-sales/labels').at(-1).body,{items:[{channel:'ml',store:FORPAPER,number:'2000019863142634'}]});
 assert.deepEqual(e.downloads,['etiqueta.pdf']);assert.equal(e.notice(),'Etiqueta baixada.');
 e.f.labelResp=[200,{},{'X-Labels-Missing':'1'}];e.cell('2000019863142634','Etiqueta').querySelector('[data-pv-label]').click();await settle();
 assert.equal(e.notice(),'Etiqueta ainda não disponível na conta.');assert.equal(e.downloads.length,1);
 e.f.labelResp=[409,{code:'label_shipment',message:'Venda sem envio do Mercado Livre.'}];e.cell('2000019863142634','Etiqueta').querySelector('[data-pv-label]').click();await settle();
 assert.equal(e.notice(),'Venda sem envio do Mercado Livre.');
 // O modo consulta como o servidor de verdade manda (a etiqueta fora dos posts de leitura): "Disponível"
 // sem clique e o motivo na dica, sem citar quem manda; nada é pedido.
 e=await setup();d=e.d;e.columns(['etiqueta']);
 const cell=e.cell('2000019863142634','Etiqueta');
 assert.equal(cell.textContent,'Disponível');assert.equal(cell.querySelector('[data-pv-label],button'),null);
 assert.equal(cell.title,'A etiqueta não pode ser impressa no modo consulta.');
 cell.click();await settle();assert.equal(e.calls('/api/erp-local/store-sales/labels').length,0);
 // O ERP aberto fora do modo consulta (banco local): o clique imprime.
 e=await setup({address:'http://127.0.0.1:8765/#orders',consulta:false});d=e.d;
 d.querySelector('nav [data-page=orders]').click();d.querySelector('[data-sales-view=store]').click();await settle();
 // M-792: o menu abre na subaba de entrada (o ERP sozinho não tem o Gerente: a 1ª que a pessoa vê); a lista é a Pedidos.
 d.querySelector('[data-pv-subaba=pedidos]').click();await settle();e.columns(['etiqueta']);
 e.cell('2000019863142634','Etiqueta').querySelector('[data-pv-label]').click();await settle();
 assert.equal(e.calls('/api/erp-local/store-sales/labels').length,1);assert.equal(e.notice(),'Etiqueta baixada.');
});

test('M-177/M-180: a sale kept from a copy (Bling\'s or UpSeller\'s, no source) is a copy too: no label to print, no Alterar; the Cliente opens the sale as always',async()=>{
 const e=await setup({labels:true}),d=e.d;
 e.f.vendas.push(JSON.parse(JSON.stringify(COPIA_LIDA)));d.querySelector('[data-pv-refresh]').click();await settle();
 e.columns(['etiqueta']);
 assert.equal(COPIA_LIDA.source,undefined);assert.equal(COPIA_LIDA.copia,true);
 const etiqueta=e.cell('PO-211-123','Etiqueta');
 assert.equal(etiqueta.textContent,'Disponível');assert.equal(etiqueta.querySelector('[data-pv-label]'),null,'nada a imprimir daqui');
 assert.equal(e.cell('PO-211-123','Cliente').querySelector('[data-pv-resumo]').dataset.pvResumo,e.row('PO-211-123').dataset.pvRow,'M-818: o Cliente abre o resumo, como o número');
 // A venda lida direto, ao lado, continua com a etiqueta.
 assert.ok(e.cell('2000019863142634','Etiqueta').querySelector('[data-pv-label]'));
 // O resumo: a rota diz que pode, mas é cópia — sem "Alterar".
 e.cell('PO-211-123','Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle();
 tituloCom(e.panel().querySelector('h2'),'Pedido','PO-211-123');
 assert.equal(e.panel().querySelectorAll('[data-pv-alterar]').length,0);
 assert.deepEqual(e.calls('/api/erp-local/store-sales/tracking'),[]);
});

test('M-178: the Situação opens "Situações do pedido N" at the right (480px), the list stays as it was; newest first; Esc closes the bar menu first; the same click closes, another order swaps',async()=>{
 const e=await setup(),d=e.d;
 // Filtro, marcado e página antes: o painel não pede a lista de novo nem a redesenha.
 e.menu('plataforma');e.change(e.option('data-pv-option','plataforma','ml'),true);await settle();
 d.querySelector('[data-pv-page="1"]').click();await settle();
 e.change(e.row('261130KQCTTCRB').querySelector('[data-pv-pick]'),true);
 const lists=e.lists().length,row=e.row('2000019863142634');
 e.f.hold('/api/pedidos-venda/311214/situacoes');
 e.cell('2000019863142634','Situação').querySelector('[data-pv-situacoes]').click();await settle(2);
 const p=e.panel();
 assert.equal(p.getAttribute('role'),'dialog');assert.equal(p.querySelector('h2').textContent,'Situações do pedido 2000019863142634');
 // M-1045: o símbolo do ML (imagem, sem letra) antes do nº, com o nome para o leitor.
 assert.equal(p.querySelector('h2 .pv-pedido-marca .store-mark svg').getAttribute('aria-label'),'ML');assert.equal(p.querySelector('h2 .pv-pedido-num').textContent,'2000019863142634');
 assert.equal(p.querySelector('.pv-painel-sub').textContent,'ML · forpaper');
 assert.equal(p.querySelector('[data-pv-painel-fechar]').textContent,'× Fechar');
 assert.equal(p.querySelector('.pv-painel-corpo').textContent,'Carregando…');
 e.f.release('/api/pedidos-venda/311214/situacoes');await settle();
 const call=e.calls('/api/pedidos-venda/311214/situacoes')[0];assert.equal(call.credentials,'same-origin');
 assert.deepEqual([...p.querySelectorAll('thead th')].map(th=>th.textContent),['Data e hora','Transição','Usuário','Observação']);
 assert.deepEqual(e.panelRows(),[['29/11/202609:13','Atendido →Em aberto','Robô da Margem','—'],['29/11/202609:13','Aguardando Cancelamento →Atendido','Robô da Margem','—'],['29/11/202608:45','Em aberto →Aguardando Cancelamento','Robô da Margem','—']]);
 assert.deepEqual([...p.querySelector('tbody tr td').querySelectorAll('.pv-duas>span')].map(s=>s.textContent),['29/11/2026','09:13']);
 assert.deepEqual([...p.querySelectorAll('col')].map(c=>e.css(c).width),['78px','186px','96px','auto'].map(v=>v==='auto'?e.css(p.querySelectorAll('col')[3]).width:v));
 // A lista à esquerda: a mesma linha (não redesenhada), marcada, com a Situação em negrito; nada pedido de novo.
 assert.equal(e.row('2000019863142634'),row);assert.ok(row.classList.contains('is-open'));assert.equal(row.dataset.pvOpen,'situacoes');
 assert.equal(e.lists().length,lists);assert.ok(e.row('261130KQCTTCRB').querySelector('[data-pv-pick]').checked);
 assert.equal(d.querySelector('.pv-pager span').textContent,'51–100 de 197');assert.equal(d.querySelector('[data-pv-menu="plataforma"]').textContent.trim(),'Plataforma (1)');
 assert.equal(d.body.dataset.painelLateral,'situacoes');
 assert.equal(e.css(p).position,'fixed');assert.equal(e.css(p).width,'480px');assert.equal(e.css(p).top,'0px');assert.equal(e.css(p).bottom,'0px');
 assert.equal(e.css(d.getElementById('content')).paddingRight,'494px','a lista encolhe 480px');
 assert.ok(realCss.includes('.pv-grid>tbody>tr.is-open>td{background:var(--tema-50)}'));assert.equal(e.cor('--tema-50'),'rgb(239,246,255)');assert.equal(e.css(row.querySelector('.pv-situacao')).fontWeight,'600');
 assert.equal(e.css(p.querySelector('h2')).fontSize,'16px');
 // Esc com um menu da barra aberto fecha só o menu; o segundo fecha o painel.
 e.menu('equipe');e.key(d.body,'Escape');assert.equal(d.querySelector('[data-pv-menu-box]'),null);assert.ok(e.panel());
 e.key(d.body,'Escape');assert.equal(e.panel(),null);assert.equal(d.body.dataset.painelLateral,undefined);assert.equal(d.querySelectorAll('tr.is-open').length,0);
 // Novo clique na mesma situação fecha; a de outro pedido troca o painel.
 const sitOf=n=>e.cell(n,'Situação').querySelector('[data-pv-situacoes]');
 sitOf('2000019863142634').click();await settle();assert.ok(e.panel());
 sitOf('2000019863142634').click();assert.equal(e.panel(),null);
 sitOf('2000019863142634').click();await settle();
 sitOf('2000016301250687').click();await settle();
 assert.equal(e.panel().querySelector('h2').textContent,'Situações do pedido 2000016301250687');
 // Origem = destino: o nome uma vez e "só observação"; a observação inteira.
 assert.deepEqual(e.panelRows(),[['27/11/202617:33','Em abertosó observação','PROFESSOR','vamos fazer um teste']]);
 assert.equal(d.querySelectorAll('tr.is-open').length,1);assert.ok(e.row('2000016301250687').classList.contains('is-open'));
 // "× Fechar".
 e.panel().querySelector('[data-pv-painel-fechar]').click();assert.equal(e.panel(),null);
 // Sem trocas e erro.
 sitOf('261130KQCTTCRB').click();await settle();assert.equal(e.panel().querySelector('.pv-painel-corpo').textContent,'Nenhuma troca de situação registrada.');
 e.f.situacoesResp=[503,{}];sitOf('2000019863142634').click();await settle();assert.equal(e.panel().querySelector('.pv-painel-corpo').textContent,'Não foi possível ler agora.');
 // Sair da tela fecha o painel.
 e.abrirFicha();await settle();assert.ok(d.querySelector('.sale-detail'),'a janela da venda');assert.equal(e.panel(),null);
 d.getElementById('store-sale-back').click();assert.ok(d.querySelector('#pv-bar'));assert.equal(d.querySelector('[data-pv-menu="plataforma"]').textContent.trim(),'Plataforma (1)','a volta mantém os filtros');
});

test('08/12: the sale window corrects the client and the delivery address by hand — "Alterar cliente e endereço" turns the eleven fields into boxes, Salvar sends them to the ERP only and the window comes back with who changed what; Cancelar, a redraw and a refusal lose nothing',async()=>{
 const COMPRADOR={buyer:{name:'Comprador Teste',document:'52998224725'},recipient:{name:'Quem Recebe',street:'Rua Um',number:'10',complement:'',district:'Monte Verde',city:'Monte Verde',state:'MG',postal_code:'37653000',phone:''},missing:['município sem código oficial']};
 const e=await setup(),d=e.d;e.f.comprador=COMPRADOR;
 const campos=()=>Object.fromEntries([...d.querySelectorAll('.sale-detail .detail-field')].map(c=>[c.querySelector('span').textContent,c.querySelector('input')?'['+c.querySelector('input').value+']':c.querySelector('strong').textContent]));
 const caixa=nome=>d.querySelector(`#store-sale-buyer-form input[name="${nome}"]`);
 e.abrirFicha();await settle();
 // Só leitura como sempre, com o botão novo ao lado do título e o aviso de onde a correção fica.
 assert.equal(d.querySelector('#store-sale-buyer-form'),null);assert.equal(d.querySelectorAll('.sale-detail input').length,0);
 assert.equal(campos().Cidade,'Monte Verde');assert.equal(campos()['O que falta na leitura'],'município sem código oficial');assert.ok(!('Corrigido à mão' in campos()));
 const alterar=d.getElementById('store-sale-edit');assert.equal(alterar.textContent,'Alterar cliente e endereço');assert.equal(alterar.className,'secondary');
 const aviso=d.querySelector('.sale-detail .source-line').textContent;
 assert.match(aviso,/fica guardada só no DaVinci/);assert.match(aviso,/a etiqueta e a nota que a loja ou o UpSeller emitem seguem com o dado da loja/);assert.doesNotMatch(aviso,/Somente consulta|feitas lá/);
 // Alterar: as 2 do cliente e as 9 do endereço viram caixas com o que estava; conta, situação, itens, totais e transporte seguem só leitura.
 alterar.click();await settle();
 const nomes=[...d.querySelectorAll('#store-sale-buyer-form input')].map(i=>i.name);
 assert.deepEqual(nomes,['buyer.name','buyer.document','recipient.name','recipient.postal_code','recipient.state','recipient.city','recipient.district','recipient.street','recipient.number','recipient.complement','recipient.phone']);
 assert.equal(d.activeElement,caixa('buyer.name'));assert.equal(d.getElementById('store-sale-edit'),null);
 assert.deepEqual([campos().Cliente,campos().Cidade,campos().Conta,campos()['Situação na conta'],campos()['Total da venda']],['[Comprador Teste]','[Monte Verde]','conta','paid','0,00']);
 assert.deepEqual([...d.querySelectorAll('#store-sale-buyer-form .form-footer button')].filter(b=>b.id==='store-sale-edit-cancel'||b.type==='submit').map(b=>[b.textContent,b.type,b.className]),[['Cancelar','button','secondary'],['Salvar','submit','']]);
 for(const i of d.querySelectorAll('#store-sale-buyer-form input'))assert.equal(i.maxLength,120);
 // A caixa no desenho da janela (sem cor fixa de tema: a borda do foco usa a cor do tema).
 assert.match(realCss,/\.detail-field input\{[^}]*border:1px solid #c5cfdc[^}]*\}/);assert.match(realCss,/\.detail-field input:focus\{[^}]*border-color:var\(--tema,/);
 // Cancelar não pede nada e volta ao que estava.
 e.type(caixa('recipient.city'),'Qualquer');d.getElementById('store-sale-edit-cancel').click();await settle();
 assert.equal(campos().Cidade,'Monte Verde');assert.equal(e.calls('/api/erp-local/store-sales/comprador').length,0);
 // O que a pessoa digitou sobrevive a um redesenho da tela (a leitura de minuto em minuto).
 d.getElementById('store-sale-edit').click();await settle();
 e.type(caixa('recipient.city'),'Camanducaia');e.type(caixa('buyer.name'),'Comprador Certo');
 e.w.eval('render()');await settle();
 assert.equal(caixa('recipient.city').value,'Camanducaia');assert.equal(caixa('buyer.name').value,'Comprador Certo');
 // Recusa do servidor: o motivo na tela, as caixas como estavam, nada perdido.
 e.f.compradorResp=[422,{code:'recipient_masked',message:'Cliente: tire os asteriscos. O dado escondido pela loja não serve.'}];
 d.getElementById('store-sale-buyer-form').dispatchEvent(new e.w.Event('submit',{bubbles:true,cancelable:true}));await settle();
 assert.equal(e.notice(),'Cliente: tire os asteriscos. O dado escondido pela loja não serve.');assert.equal(caixa('recipient.city').value,'Camanducaia');assert.equal(d.querySelector('#store-sale-buyer-form button[type=submit]').disabled,false);
 // Salvar: a venda e os onze campos, só para o ERP.
 e.f.compradorResp=null;const antes=e.lists().length;
 d.getElementById('store-sale-buyer-form').dispatchEvent(new e.w.Event('submit',{bubbles:true,cancelable:true}));await settle();
 const pedido=e.calls('/api/erp-local/store-sales/comprador').at(-1);
 assert.equal(pedido.method,'POST');assert.equal(pedido.headers['X-ERP-Local'],'1');
 assert.deepEqual(pedido.body,{channel:d.querySelector('.sale-detail')?'ml':'',store:pedido.body.store,number:pedido.body.number,buyer:{name:'Comprador Certo',document:'52998224725'},recipient:{name:'Quem Recebe',postal_code:'37653000',state:'MG',city:'Camanducaia',district:'Monte Verde',street:'Rua Um',number:'10',complement:'',phone:''}});
 assert.equal(pedido.body.number,d.querySelector('.sale-detail h2').textContent.replace('Pedido de venda - ',''));
 // A janela volta só leitura com o dado novo, o que falta e quem corrigiu o quê.
 assert.equal(d.querySelector('#store-sale-buyer-form'),null);assert.equal(e.notice(),'Guardado: Cliente, Cidade.');
 assert.deepEqual([campos().Cliente,campos().Cidade,campos()['O que falta na leitura']],['Comprador Certo','Camanducaia','Nada']);
 assert.match(campos()['Corrigido à mão'],/^Marco, 08\/12\/2026,? 14:05: Cliente, Cidade$/);
 // Salvar sem mudar nada: "Nada mudou." e a lista não é lida de novo por isso.
 d.getElementById('store-sale-edit').click();await settle();
 d.getElementById('store-sale-buyer-form').dispatchEvent(new e.w.Event('submit',{bubbles:true,cancelable:true}));await settle();
 assert.equal(e.notice(),'Nada mudou.');
 // Voltar: a lista é lida de novo uma vez (o nome do cliente pode ter mudado) e os filtros ficam.
 d.getElementById('store-sale-back').click();await settle();
 assert.ok(d.querySelector('#pv-bar'));assert.equal(e.lists().length,antes+1);
 // Outra venda aberta depois não herda o que se digitava.
 e.abrirFicha();await settle();d.getElementById('store-sale-edit').click();await settle();
 e.type(caixa('recipient.district'),'Rascunho');d.getElementById('store-sale-back').click();await settle();
 e.abrirFicha();await settle();assert.equal(d.querySelector('#store-sale-buyer-form'),null);assert.equal(campos().Bairro,'Monte Verde');
 // Quem só acompanha (state.me.read_only, a equipe enquanto o Bling cuida das contas) lê e não corrige:
 // sem o botão, e a linha de baixo diz quem corrige. O administrador e quem tem Expedição veem o botão.
 e.f.state.me={actor:'equipe@x.com',profile:'acompanhamento',admin:false,read_only:true,areas:['cadastros','vendas','estoque','expedicao','integracoes']};await e.w.eval('refresh()');await settle();
 assert.equal(d.getElementById('store-sale-edit'),null);assert.match(d.querySelector('.sale-detail .source-line').textContent,/^O cliente e o endereço de entrega são corrigidos aqui por um administrador\. A correção fica guardada só no DaVinci/);
 e.f.state.me={actor:'ze@x.com',profile:'expedicao',admin:false,areas:['expedicao','vendas']};await e.w.eval('refresh()');await settle();
 assert.ok(d.getElementById('store-sale-edit'));
});

test('M-1054: a ficha "Pedido de venda - N" sem o selo "lote do Bling" na coluna Código (o servidor segue mandando lot_from_bling)',async()=>{
 const e=await setup(),d=e.d;
 e.f.comprador={items:[{name:'Uranyx F105 12.64 - Preto',seller_sku:'dg017.sp',sku:'dg017.sp',linked:true,quantity:'1',unit_price:'100',total:'100',lot_from_bling:true}],item_count:1,quantity_sum:1};
 e.abrirFicha();await settle();
 const ficha=d.querySelector('.sale-detail');assert.ok(ficha,'a ficha abriu');
 const linha=[...ficha.querySelectorAll('tr')].find(tr=>/Uranyx F105/.test(tr.textContent));assert.ok(linha,'a linha do item');
 assert.ok([...linha.cells].some(td=>td.textContent==='dg017.sp'),'o código sozinho');
 assert.doesNotMatch(linha.textContent,/lote|Bling/i);assert.equal(ficha.querySelector('[title="Lote que está no Bling"]'),null);
 assert.doesNotMatch(ficha.textContent,/lote do Bling/);
});

test('30/11: Situações do pedido joins the occurrences the reader brought with the changes DaVinci recorded, each change once',async()=>{
 const e=await setup(),d=e.d;
 const oc=(id,data,hora,sid,nome,usuario='HEISENBERG',texto='Situação alterada via API v3')=>({id:String(id),data,hora,situacao:{id:String(sid),nome},usuario,texto});
 // Como o ERP devolve: a mais antiga primeiro. As três de 28/11 são de antes de o DaVinci gravar; as três
 // de 29/11 são as mesmas trocas que ele gravou; a das 15:02 foi feita fora dele (ele só viu às 15:40).
 e.f.ocorrencias['311214']=[oc(1,'28/11/2026','09:56',83955,'Aguardando Cancelamento'),oc(2,'28/11/2026','11:14',9,'Atendido'),oc(3,'28/11/2026','11:14',6,'Em aberto'),
  oc(4,'29/11/2026','08:45',83955,'Aguardando Cancelamento'),oc(5,'29/11/2026','09:13',9,'Atendido'),oc(6,'29/11/2026','09:13',6,'Em aberto'),
  oc(7,'29/11/2026','15:02',21,'Em digitação','CAIRO','Etiqueta impressa')];
 const fora={id:4,quando:'2026-11-29T15:40:10-03:00',data:'29/11/2026',hora:'15:40',de:{id:6,nome:'Em aberto'},para:{id:21,nome:'Em digitação'},usuario:'Fora do DaVinci',observacao:null,fora_da_tabela:false};
 e.f.situacoesResp=[200,{numero:'311214',trocas:[fora,...require('./pedidos2_dubles.cjs').TROCAS['311214']]}];
 e.cell('2000019863142634','Situação').querySelector('[data-pv-situacoes]').click();await settle();
 assert.deepEqual(e.calls('/api/erp-local/store-sales/ocorrencias')[0].params,{numero:'311214'});
 assert.deepEqual(e.panelRows(),[
  ['29/11/202615:02','Em aberto →Em digitação','CAIRO','Etiqueta impressa'],
  ['29/11/202609:13','Atendido →Em aberto','Robô da Margem','—'],
  ['29/11/202609:13','Aguardando Cancelamento →Atendido','Robô da Margem','—'],
  ['29/11/202608:45','Em aberto →Aguardando Cancelamento','Robô da Margem','—'],
  ['28/11/202611:14','Atendido →Em aberto','HEISENBERG','Situação alterada via API v3'],
  ['28/11/202611:14','Aguardando Cancelamento →Atendido','HEISENBERG','Situação alterada via API v3'],
  ['28/11/202609:56','— →Aguardando Cancelamento','HEISENBERG','Situação alterada via API v3']]);
 // Sem leitura das ocorrências (ou com ela fora do ar), fica o que o DaVinci gravou.
 e.key(d.body,'Escape');e.f.ocorrencias={};e.f.situacoesResp=null;
 e.cell('2000019863142634','Situação').querySelector('[data-pv-situacoes]').click();await settle();
 assert.equal(e.panelRows().length,3);
});

// M-787 (11/12/2026): o painel mostra a ficha inteira da venda (a leitura da janela "Pedido de venda"), na ordem
// aprovada; saíram as seções "Cliente" e "Venda" e a linha do número do sistema.
const M787_FICHA={buyer:{name:'Cliente Marquezini',document:'52998224725'},recipient:{name:'Maria Recebe',postal_code:'01310-100',state:'SP',city:'São Paulo',district:'Centro',street:'Rua X',number:'123',complement:'apto 4',phone:'11 4000-0000'},freight:'12.00',captured_at:'2026-11-27T15:00:00+00:00',missing:[]};
// M-888 (15/12/2026): em abas — na Pedido, até Dados adicionais; na Produto, os três últimos.
const M787_TITULOS=['Dados do cliente','Endereço de entrega','Transportador','Detalhes da venda','Dados adicionais','Itens do pedido de venda','Totais','Alterações'];
test('M-179 (M-787): the Pedido marketplace opens "Pedido N" (N = the order at the account) with the whole sale window in the order of the tabs (M-888) — Pedido: DADOS DO CLIENTE, ENDEREÇO DE ENTREGA, TRANSPORTADOR, DETALHES DA VENDA and DADOS ADICIONAIS; Produto: ITENS DO PEDIDO DE VENDA (each kit with its compositions under it), TOTAIS and ALTERAÇÕES; no Rastreio or Imprimir etiqueta button, no system number; one panel at a time',async()=>{
 const e=await setup(),d=e.d;e.f.comprador=M787_FICHA;
 e.cell('2000019863142634','Situação').querySelector('[data-pv-situacoes]').click();await settle();
 e.f.hold('/api/erp-local/store-sales/resumo');e.f.hold('/api/erp-local/store-sales/detail');
 e.cell('2000016301250687','Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle(3);
 const p=e.panel();
 assert.equal(p.querySelector('h2').textContent,'Pedido 2000016301250687','um painel por vez: o resumo troca o quadro de situações');
 assert.equal(p.querySelector('h2 .pv-copiar').dataset.copy,'2000016301250687');
 assert.equal(p.querySelector('.pv-painel-sub').textContent,'ML · marquezini');
 assert.ok(e.row('2000016301250687').classList.contains('is-open'));assert.equal(e.row('2000016301250687').dataset.pvOpen,'resumo');assert.ok(!e.row('2000019863142634').classList.contains('is-open'));
 const campo=r=>[...e.panel().querySelectorAll('.pv-campo')].find(c=>c.querySelector('.pv-rotulo').textContent===r)?.querySelector('.pv-valor').textContent;
 // As duas leituras a caminho: o nome da lista na hora; o resto da ficha e os totais, "Carregando…"; sem a ficha, sem o botão.
 assert.equal(campo('Cliente'),'Cliente Marquezini');for(const r of ['CPF/CNPJ','Situação na conta','Total dos itens','Frete','Desconto','Número loja virtual','Logística','Endereço','Cidade','CEP','Comprador guardado em'])assert.equal(campo(r),'Carregando…',r);
 assert.equal(e.panel().querySelector('[data-pv-comprador]'),null);
 e.f.release('/api/erp-local/store-sales/resumo');e.f.release('/api/erp-local/store-sales/detail');await settle();
 assert.deepEqual(e.calls('/api/erp-local/store-sales/detail')[0].params,{channel:'ml',store:MARQUEZINI,number:'2000016301250687'});
 assert.deepEqual(e.calls('/api/erp-local/store-sales/resumo')[0].params,{channel:'ml',store:MARQUEZINI,number:'2000016301250687'});
 assert.equal(e.calls('/api/pedidos-venda/310854/frete')[0].credentials,'same-origin');assert.equal(e.calls('/api/pedidos-venda/310854/alteracoes')[0].credentials,'same-origin');
 assert.deepEqual([...e.panel().querySelectorAll('.pv-grupo-titulo')].map(h=>h.textContent),M787_TITULOS);
 assert.equal(e.css(e.panel().querySelector('.pv-grupo-titulo')).textTransform,'uppercase');assert.equal(e.css(e.panel().querySelector('.pv-rotulo')).width,'128px');
 const pares=()=>[...e.panel().querySelectorAll('.pv-campo')].map(c=>[c.querySelector('.pv-rotulo').textContent,c.querySelector('.pv-valor').textContent]);
 assert.deepEqual(pares().filter(c=>c[0]!=='Comprador guardado em'),[
  ['Cliente','Cliente Marquezini'],['CPF/CNPJ','52998224725'],['Conta','marquezini'],['Situação na conta','paid'],
  ['Nome','Maria Recebe'],['CEP','01310-100'],['UF','SP'],['Cidade','São Paulo'],['Bairro','Centro'],['Endereço','Rua X'],['Número','123'],['Complemento','apto 4'],['Telefone','11 4000-0000'],
  ['Logística','Envio pelo vendedor'],['Serviço','Logística ML'],
  ['Número do pedido','2000016301250687'],['Data da venda','27/11/2026'],['Número loja virtual','2000016301250687'],['Origem canal venda','ML'],['Situação','Em aberto'],
  ['O que falta na leitura','Nada'],
  ['Nº de itens','2'],['Soma das quantidades','2'],['Total dos itens','1.318,61'],['Frete','12,00'],['Frete da plataforma','135,75'],['Desconto','3,00'],['Total da venda','1.315,61']]);
 assert.match(campo('Comprador guardado em'),/^27\/11\/2026,? 12:00$/);
 assert.ok([...e.panel().querySelectorAll('.pv-campo')].find(c=>c.textContent.startsWith('Total da venda')).querySelector('strong'));
 // M-785: a Conta só com o nome. M-787: o botão do alto; sem "Rastreio", sem "Imprimir etiqueta" e sem o número do sistema.
 assert.equal([...e.panel().querySelectorAll('.pv-campo')].find(c=>c.textContent.startsWith('Conta')).querySelector('.store-mark'),null);
 const alto=e.abaPainel('pedido').firstElementChild;assert.ok(alto.matches('.pv-painel-acoes'));assert.equal(alto.querySelector('[data-pv-comprador]').textContent,'Alterar cliente e endereço');
 assert.equal(e.panel().querySelector('[data-tracking],[data-detail-label],[data-pv-rastreio],[data-pv-imprimir]'),null);assert.doesNotMatch(e.panel().textContent,/Rastreio|Imprimir etiqueta|310854/);
 // PRODUTOS: kit, as composições logo abaixo (recuadas, valor "—"), o outro kit embaixo.
 const prods=[...e.panel().querySelectorAll('.pv-tabela-produtos tbody tr')].map(tr=>[tr.className,...[...tr.children].map(td=>td.textContent.trim())]);
 assert.deepEqual(prods.map(r=>r[0]),['pv-item','pv-comp','pv-comp','pv-comp','pv-item','pv-comp']);
 assert.match(prods[0][1],/^Kit Malas Onda P7 tamanho 16\.20\.24 Polegadas - Rosab112\.16\.20\.24/);assert.deepEqual(prods[0].slice(2),['1','639,73']);
 assert.deepEqual(prods[1].slice(1),['Mala 16 Rosab112.16','1','—']);assert.deepEqual(prods[4].slice(2),['1','678,88']);
 assert.deepEqual([...e.panel().querySelectorAll('.pv-tabela-produtos thead th')].map(th=>th.textContent),['Produto','Qtd','Valor total']);
 assert.equal(e.css(e.panel().querySelector('tr.pv-comp>td')).paddingLeft,'30px','22px de recuo além dos 8px');
 assert.equal(e.panel().querySelectorAll('.pv-tabela-alteracoes').length,0);assert.match(e.panel().textContent,/Nenhuma alteração neste pedido\./);
 assert.equal(e.css(e.row('2000016301250687').querySelector('.pv-num')).fontWeight,'600');
 // Novo clique no mesmo Número fecha; Esc fecha.
 e.cell('2000016301250687','Pedido marketplace').querySelector('[data-pv-resumo]').click();assert.equal(e.panel(),null);
 e.cell('2000016301250687','Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle();e.key(d.body,'Escape');assert.equal(e.panel(),null);
 // Sem número do sistema: abre, sem frete, sem ALTERAÇÕES e sem chamar o DaVinci; sem comprador, "—".
 const davinci=e.f.calls.filter(c=>c.path.startsWith('/api/pedidos-venda/')).length;
 e.f.comprador=null;
 e.cell('2611SEMNUMERO','Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle();
 tituloCom(e.panel().querySelector('h2'),'Pedido','2611SEMNUMERO');
 assert.equal(e.f.calls.filter(c=>c.path.startsWith('/api/pedidos-venda/')).length,davinci);
 assert.equal(campo('Frete da plataforma'),'—');assert.equal(campo('Endereço'),'—');assert.equal(campo('Cidade'),'—');assert.equal(campo('CEP'),'—');
 assert.deepEqual([...e.panel().querySelectorAll('.pv-grupo-titulo')].map(h=>h.textContent),M787_TITULOS.filter(t=>t!=='Alterações'));
 assert.equal(e.panel().querySelectorAll('[data-pv-alterar]').length,0);
 // Erro do resumo: os totais dele ficam "—"; o cliente, o total e os produtos vêm da lista.
 e.f.resumoResp=[503,{}];e.cell('261130KQCTTCRB','Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle();
 assert.equal(campo('Total dos itens'),'—');assert.equal(campo('Cliente'),'Alex Douglas Oliveira Pinto');assert.equal(campo('Total da venda'),'3.095,00');
 assert.match(e.panel().querySelector('.pv-tabela-produtos').textContent,/Kit DG090 \+ A001.*Celular DG090.*Carregador A001/);
 // M-787: a ficha não achou a venda (404): as partes dela mostram "—", sem o botão; o resto do painel aparece normal.
 e.f.resumoResp=null;e.f.comprador=M787_FICHA;e.f.detalheResp=[404,{message:'Venda não encontrada.'}];
 e.cell('2000016301250687','Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle();
 for(const r of ['CPF/CNPJ','Situação na conta','Frete','Número loja virtual','Logística','Nome','CEP','Cidade','Telefone','Comprador guardado em','O que falta na leitura'])assert.equal(campo(r),'—',r);
 assert.equal(e.panel().querySelector('[data-pv-comprador]'),null);assert.equal(d.querySelector('.lst-erro'),null);
 assert.deepEqual([...e.panel().querySelectorAll('.pv-grupo-titulo')].map(h=>h.textContent),M787_TITULOS);
 assert.deepEqual(['Cliente','Total dos itens','Frete da plataforma','Total da venda','Situação'].map(campo),['Cliente Marquezini','1.318,61','135,75','1.315,61','Em aberto']);
 assert.equal(e.panel().querySelectorAll('.pv-tabela-produtos tbody tr.pv-item').length,2);
});

// M-190: o estoque de cada produto do 310854 como a rota das ALTERAÇÕES o devolve (o Rosa sem estoque
// para o pedido; o Preto com 7).
const ESTOQUE_310854={'b112.16.20.24':{disponivel:-2,falta:true},'b115.16.20.24':{disponivel:7,falta:false}};
const PODE_TUDO={pode_incluir:true,pode_tirar:true,estoque:ESTOQUE_310854};
// A busca com saldo espera 250 ms a pessoa parar de digitar: aqui, na hora (só esse relógio).
const semEspera=e=>{const st=e.w.setTimeout;e.w.setTimeout=(fn,ms,...a)=>st.call(e.w,fn,ms===250?0:ms,...a);};
const linhasDosProdutos=e=>[...e.panel().querySelectorAll('.pv-tabela-produtos tbody tr')].map(tr=>[tr.className,...[...tr.children].map(td=>td.textContent.trim())]);
const campoDe=(e,r)=>[...e.panel().querySelectorAll('.pv-campo')].find(c=>c.querySelector('.pv-rotulo').textContent===r)?.querySelector('.pv-valor').textContent;

test('M-180/M-190: after each sold product\'s code, "estoque N" or "sem estoque" and, since 11/12/2026, "Alterar" on every product (Marco: "em qualquer etapa sem travas"); "Trocar por" lists the DaVinci search with stock; Salvar with the Idempotency-Key; the line and ALTERAÇÕES change and stay on reopening',async()=>{
 const e=await setup(),d=e.d;semEspera(e);
 e.f.altExtra['310854']={estoque:ESTOQUE_310854};
 const open=n=>e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]').click();
 open('2000016301250687');await settle();e.aba('produto').click();
 const skus=()=>[...e.panel().querySelectorAll('tr.pv-item .pv-item-sku')].map(x=>x.textContent);
 assert.deepEqual(skus(),['b112.16.20.24 · sem estoque · Alterar','b115.16.20.24 · estoque 7 · Alterar']);
 let links=[...e.panel().querySelectorAll('[data-pv-alterar]')];
 assert.equal(links.length,2,'em todo produto, com ou sem estoque (11/12/2026)');assert.ok(links[0].closest('tr').classList.contains('pv-item'));
 assert.equal(e.css(links[0]).color,'var(--tema-texto)');assert.equal(e.cor('--tema-texto'),'rgb(37,99,235)');assert.equal(e.css(links[0]).fontSize,'11px');
 const [semEstoque,comEstoque]=e.panel().querySelectorAll('[data-pv-estoque]');
 assert.equal(semEstoque.title,'Sem estoque disponível para este pedido: dá para trocar por um produto com estoque.');
 assert.equal(comEstoque.title,'Estoque disponível deste produto.');
 assert.equal(e.css(comEstoque).fontSize,'11px');assert.equal(e.css(comEstoque).color,'rgb(107, 114, 128)');assert.doesNotMatch(e.css(comEstoque).fontFamily,/mono/i,'a letra do sistema, não a do código');
 assert.equal(e.panel().querySelectorAll('tr.pv-comp [data-pv-estoque]').length,0,'nunca nas composições');
 links[0].click();
 const caixa=()=>e.panel().querySelector('.pv-trocar-caixa');
 assert.equal(caixa().querySelector('.pv-trocar-titulo').textContent,'Trocar por');
 const busca=()=>e.panel().querySelector('[data-pv-trocar-q]');
 assert.equal(d.activeElement,busca());assert.equal(busca().placeholder,'Nome ou código do produto...');
 const aviso=caixa().querySelector('.pv-trocar-aviso');
 assert.equal(aviso.textContent,'Só aparecem produtos com estoque disponível.');assert.equal(e.css(aviso).fontSize,'11px');assert.equal(e.css(aviso).color,'rgb(107, 114, 128)');
 assert.equal(aviso.previousElementSibling,busca(),'logo abaixo da busca');
 assert.equal(e.css(e.panel().querySelector('tr.pv-trocar>td')).backgroundColor,'rgb(249, 250, 251)');
 const salvar=()=>e.panel().querySelector('[data-pv-trocar-salvar]');assert.ok(salvar().disabled);
 // A lista vem da busca com saldo do DaVinci: a quantidade do item, sem o atual. "kit malas": 12 com
 // estoque, 8 em A–Z; o inativo não aparece.
 e.type(busca(),'kit malas');await settle();
 const buscas=()=>e.calls('/api/pedidos-venda/310854/produtos-com-estoque');
 assert.deepEqual(buscas().at(-1).params,{q:'kit malas',quantidade:'1',sem:'b112.16.20.24'});assert.equal(buscas().at(-1).credentials,'same-origin');
 const nomes=()=>[...e.panel().querySelectorAll('.pv-trocar-nome')].map(n=>n.textContent);
 assert.equal(nomes().length,8);assert.equal(e.panel().querySelector('.pv-trocar-nota').textContent,'Mostrando 8 de 12; continue digitando.');
 assert.ok(!nomes().some(n=>/Rosa|Inativo/.test(n)));assert.deepEqual(nomes(),[...nomes()].sort((a,b)=>a.localeCompare(b,'pt-BR')));
 assert.equal(d.activeElement,busca(),'o foco fica na busca');assert.equal(busca().value,'kit malas');
 e.type(busca(),'zzz');await settle();assert.equal(e.panel().querySelector('.pv-trocar-nota').textContent,'Nada encontrado com estoque disponível.');
 e.type(busca(),'b111.16.20');await settle();assert.deepEqual(nomes(),['Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Azul Claro']);
 assert.equal(e.panel().querySelector('.pv-trocar-codigo').textContent,'b111.16.20.24 · disponível 5');
 // Sem estoque, fora da lista; a resposta velha não apaga a nova (só a última busca vale).
 e.f.state.products.find(x=>x.sku==='b111.16.20.24').balances=[{deposit_id:'geral',available:0}];
 e.type(busca(),'b111.16.20');await settle();assert.deepEqual(nomes(),[]);
 e.f.state.products.find(x=>x.sku==='b111.16.20.24').balances=[{deposit_id:'geral',available:1200}];
 e.type(busca(),'b111.16.20');await settle();assert.equal(e.panel().querySelector('.pv-trocar-codigo').textContent,'b111.16.20.24 · disponível 1.200');
 e.f.buscaResp=[503,{}];e.type(busca(),'b111');await settle();assert.equal(e.panel().querySelector('.pv-trocar-nota').textContent,'Não foi possível buscar agora.');
 e.f.buscaResp=null;e.type(busca(),'b111.16.20');await settle();
 e.change(e.panel().querySelector('[data-pv-trocar-item="b111.16.20.24"]'),true);assert.ok(!salvar().disabled);
 e.change(e.panel().querySelector('[data-pv-trocar-item="b111.16.20.24"]'),false);assert.ok(salvar().disabled,'escolha única: desmarcar apaga o Salvar');
 e.change(e.panel().querySelector('[data-pv-trocar-item="b111.16.20.24"]'),true);
 // Recusa: aviso com o motivo, nada muda, a caixa fica.
 e.f.trocarResp=[409,{detail:{code:'ja_tem_estoque',message:'b112.16.20.24 já tem estoque para este pedido.'}}];
 salvar().click();await settle();
 assert.equal(e.notice(),'b112.16.20.24 já tem estoque para este pedido.');assert.ok(caixa());
 assert.match(e.panel().querySelector('.pv-tabela-produtos').textContent,/Rosa/);
 e.f.trocarResp=null;e.f.depois['310854']={estoque:{'b115.16.20.24':{disponivel:7,falta:false},'b111.16.20.24':{disponivel:4,falta:false}}};
 salvar().click();await settle();
 const posts=e.calls('/api/pedidos-venda/310854/trocar-produto');
 assert.deepEqual(posts.map(c=>c.body),[{sku_antes:'b112.16.20.24',sku_depois:'b111.16.20.24'},{sku_antes:'b112.16.20.24',sku_depois:'b111.16.20.24'}]);
 assert.ok(posts.every(c=>c.credentials==='same-origin'&&c.method==='POST'));
 assert.match(posts[1].headers['Idempotency-Key'],/^[0-9a-f-]{36}$/);
 // A linha: o produto novo com as composições do cadastro, a mesma Qtd e o mesmo valor e o estoque relido
 // no servidor, sem "Alterar"; ALTERAÇÕES no alto.
 assert.equal(caixa(),null);assert.equal(e.notice(),'Produto trocado no pedido ML 2000016301250687.');
 assert.deepEqual(linhasDosProdutos(e).slice(0,4),[
  ['pv-item','Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Azul Clarob111.16.20.24 · estoque 4 · Alterar','1','639,73'],
  ['pv-comp','Mala Onda 16 Azul Clarob111.16','1','—'],['pv-comp','Mala Onda 20 Azul Clarob111.20','1','—'],['pv-comp','Mala Onda 24 Azul Clarob111.24','1','—']]);
 assert.equal(e.panel().querySelectorAll('[data-pv-alterar]').length,2,'os dois com estoque e o "Alterar" continua (11/12/2026)');
 assert.deepEqual([...e.panel().querySelectorAll('.pv-tabela-alteracoes thead th')].map(t=>t.textContent),['Data e hora','Usuário','Alteração']);
 assert.deepEqual(e.panelRows().slice(-1),[['29/11/202617:42','harry potter',ALTERACAO.texto]]);
 assert.equal(e.css(e.panel().querySelector('.pv-tabela-alteracoes th')).backgroundColor,'rgb(243, 244, 246)');
 // Reabrir: o resumo da conta ainda tem o de antes; a tela sobrepõe pelas alterações gravadas.
 e.key(d.body,'Escape');assert.equal(e.panel(),null);open('2000016301250687');await settle();
 assert.equal(linhasDosProdutos(e)[0][1],'Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Azul Clarob111.16.20.24 · estoque 4 · Alterar');
 // Sem leitura do saldo: sem o estoque após o código; o "Alterar" fica (11/12/2026). Sem nota, sem aviso.
 e.f.altExtra['310854']={estoque:{'b111.16.20.24':{disponivel:null,falta:null},'b115.16.20.24':{disponivel:null,falta:null}}};
 e.key(d.body,'Escape');open('2000016301250687');await settle();
 assert.deepEqual(skus(),['b111.16.20.24 · Alterar','b115.16.20.24 · Alterar']);assert.equal(e.panel().querySelectorAll('[data-pv-alterar]').length,2);
 assert.equal(e.panel().querySelector('[data-pv-aviso-nota]'),null);
 // 11/12/2026: a nota não segura mais a alteração; a rota manda a frase e a tela só avisa, abaixo dos produtos.
 e.f.altExtra['310854']={estoque:ESTOQUE_310854,aviso_nota:'O pedido já tem nota: a nota emitida continua com o produto de antes.'};
 e.key(d.body,'Escape');open('2000016301250687');await settle();
 const avisoNota=e.panel().querySelector('[data-pv-aviso-nota]');
 assert.equal(avisoNota.textContent,'O pedido já tem nota: a nota emitida continua com o produto de antes.');assert.ok(avisoNota.classList.contains('pv-painel-nota'));
 assert.equal(avisoNota.previousElementSibling.className,'pv-moldura','logo abaixo da tabela dos produtos');
 assert.equal(e.panel().querySelectorAll('[data-pv-alterar]').length,2,'com nota, o "Alterar" continua');assert.equal(e.panel().querySelector('[data-pv-sem-alterar]'),null);
 // Sem permissão (a rota diz) e venda de cópia: sem estoque e sem "Alterar".
 e.f.altResp=[200,{numero:'311214',pode_alterar:false,motivo:'O pedido não está em aberto.',estoque:{'b051.24':{disponivel:0,falta:true}},alteracoes:[]}];
 open('2000019863142634');await settle();assert.equal(e.panel().querySelectorAll('[data-pv-alterar]').length,0);assert.deepEqual(skus(),['b051.24']);
 // 30/11/2026: a tela diz por que não dá para alterar agora (antes só escondia o botão).
 assert.equal(e.panel().querySelector('[data-pv-sem-alterar]').textContent,'O pedido não está em aberto.');
 e.f.altResp=null;open('PO-029-1');await settle();tituloCom(e.panel().querySelector('h2'),'Pedido','PO-029-1');assert.equal(e.panel().querySelectorAll('[data-pv-alterar]').length,0);assert.equal(e.panel().querySelector('[data-pv-sem-alterar]'),null,'cópia: nem botão nem motivo');
 // M-787: "Número loja virtual" é o rótulo da ficha aprovada pelo dono; fora ele, nada diz loja nem cita o Bling.
 assert.doesNotMatch(e.panel().textContent.replace('Número loja virtual',''),/\blojas?\b|Bling/i);
});

test('M-188: "Incluir" at the right of PRODUTOS (only with pode_incluir); the box at the end lists products with stock (1, without the order\'s); the new line with Qtd 1 and 0,01, Produtos and Desconto +0,01, the same total; ALTERAÇÕES; reopening keeps it',async()=>{
 const e=await setup(),d=e.d;semEspera(e);
 const open=n=>{e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]').click();e.aba('produto')?.click();};
 // Sem pode_incluir (hoje: quem não é administrador), nada de "Incluir".
 e.f.altExtra['310854']={estoque:ESTOQUE_310854,pode_incluir:false,pode_tirar:false};
 open('2000016301250687');await settle();assert.equal(e.panel().querySelector('[data-pv-incluir]'),null);
 e.key(d.body,'Escape');e.f.altExtra['310854']=PODE_TUDO;open('2000016301250687');await settle();e.aba('produto').click();
 const incluir=()=>e.panel().querySelector('[data-pv-incluir]');
 assert.equal(incluir().textContent,'Incluir');assert.ok(incluir().classList.contains('pv-botao'));
 const cabeca=incluir().closest('.pv-grupo-cabeca');assert.equal(cabeca.querySelector('.pv-grupo-titulo').textContent,'Itens do pedido de venda');
 assert.equal(e.css(cabeca).justifyContent,'space-between');assert.equal(incluir().previousElementSibling.textContent,'Itens do pedido de venda','à direita do título');
 // O pv-botao (28px, 12px/500, raio 8px; o peso o jsdom não resolve com o `font:inherit` antes dele).
 const b=e.css(incluir());assert.deepEqual([b.height,b.fontSize,b.borderRadius,b.backgroundColor],['28px','12px','8px','rgb(255, 255, 255)']);
 incluir().click();
 const caixa=()=>e.panel().querySelector('tr.pv-incluir .pv-trocar-caixa');
 assert.equal(e.panel().querySelector('.pv-tabela-produtos tbody').lastElementChild,caixa().closest('tr'),'no fim da tabela');
 assert.equal(caixa().querySelector('.pv-trocar-titulo').textContent,'Incluir produto');
 const busca=()=>e.panel().querySelector('[data-pv-incluir-q]');assert.equal(d.activeElement,busca());assert.equal(busca().placeholder,'Nome ou código do produto...');
 const aviso=caixa().querySelector('.pv-trocar-aviso');
 assert.equal(aviso.textContent,'Entra com Qtd 1 e valor 0,01; o total da venda não muda.');assert.equal(e.css(aviso).fontSize,'11px');
 const salvar=()=>e.panel().querySelector('[data-pv-incluir-salvar]');assert.equal(salvar().textContent,'Incluir');assert.ok(salvar().disabled);assert.ok(salvar().classList.contains('is-primario'));
 // A busca com saldo: 1 unidade, sem os produtos do pedido.
 e.type(busca(),'kit malas');await settle();
 const ultima=new URLSearchParams(e.calls('/api/pedidos-venda/310854/produtos-com-estoque').at(-1).search);
 assert.deepEqual([ultima.get('q'),ultima.get('quantidade'),ultima.getAll('sem')],['kit malas','1',['b112.16.20.24','b115.16.20.24']]);
 // 11/12/2026: a busca do Incluir pede o produto pelo número (o código sem o armazém); a do Alterar não.
 assert.equal(ultima.get('incluir'),'1');
 assert.equal(e.panel().querySelector('.pv-trocar-nota').textContent,'Mostrando 8 de 11; continue digitando.');
 e.type(busca(),'zzz');await settle();assert.equal(e.panel().querySelector('.pv-trocar-nota').textContent,'Nada encontrado com estoque disponível.');
 e.type(busca(),'carregador');await settle();
 assert.deepEqual([...e.panel().querySelectorAll('.pv-trocar-nome')].map(x=>x.textContent),['Carregador A001']);
 assert.equal(e.panel().querySelector('.pv-trocar-codigo').textContent,'a001.pi · disponível 5');
 e.change(e.panel().querySelector('[data-pv-incluir-item="a001.pi"]'),true);assert.ok(!salvar().disabled);
 // Recusa: o motivo, nada muda, a caixa fica.
 e.f.incluirResp=[409,{detail:{code:'sem_estoque',message:'Sem estoque disponível de a001.pi agora.'}}];
 salvar().click();await settle();assert.equal(e.notice(),'Sem estoque disponível de a001.pi agora.');assert.ok(caixa());assert.equal(linhasDosProdutos(e).filter(r=>r[0]==='pv-item').length,2);
 e.f.incluirResp=null;e.f.depois['310854']={estoque:{...ESTOQUE_310854,'a001.pi':{disponivel:4,falta:false}}};
 salvar().click();await settle();
 const posts=e.calls('/api/pedidos-venda/310854/incluir-produto');
 assert.deepEqual(posts.map(c=>c.body),[{sku:'a001.pi'},{sku:'a001.pi'}]);assert.match(posts[1].headers['Idempotency-Key'],/^[0-9a-f-]{36}$/);
 assert.equal(caixa(),null);assert.equal(e.notice(),'Produto incluído no pedido ML 2000016301250687.');
 // A linha nova no fim (Qtd 1, 0,01, com lixeira); TOTAIS: Produtos e Desconto +0,01, o mesmo total.
 const itens=linhasDosProdutos(e).filter(r=>r[0]==='pv-item');
 assert.deepEqual(itens.at(-1),['pv-item','Carregador A001a001.pi · estoque 4 · Alterar','1','0,01','']);
 assert.ok(e.panel().querySelector('.pv-tabela-produtos tbody').lastElementChild.querySelector('[data-pv-tirar]'),'a linha incluída também tem lixeira');
 assert.deepEqual(['Total dos itens','Desconto','Total da venda'].map(r=>campoDe(e,r)),['1.318,62','3,01','1.315,61']);
 assert.equal(e.panelRows().find(r=>r[2]&&r[2].startsWith('Produto incluído'))[2],'Produto incluído: Carregador A001 (a001.pi) · Qtd 1 · 0,01');
 // Reabrir: a mesma lista e os mesmos totais, pelas ALTERAÇÕES.
 e.key(d.body,'Escape');open('2000016301250687');await settle();
 assert.deepEqual(linhasDosProdutos(e).filter(r=>r[0]==='pv-item').at(-1),['pv-item','Carregador A001a001.pi · estoque 4 · Alterar','1','0,01','']);
 assert.deepEqual(['Total dos itens','Desconto','Total da venda'].map(r=>campoDe(e,r)),['1.318,62','3,01','1.315,61']);
 // Sem desconto antes: o Desconto aparece com 0,01.
 e.key(d.body,'Escape');e.f.resumoResp=[200,{...RESUMO['2000016301250687'],totais:{produtos:'1318.61',desconto:null,total:'1318.61'}}];open('2000016301250687');await settle();
 assert.deepEqual(['Total dos itens','Desconto','Total da venda'].map(r=>campoDe(e,r)),['1.318,62','0,01','1.318,61']);
 // Esc fecha só a caixa.
 incluir().click();assert.ok(caixa());e.key(busca(),'Escape');assert.equal(caixa(),null);assert.ok(e.panel());
 // Cópia: nada de "Incluir".
 e.f.altExtra['303455']=PODE_TUDO;open('PO-029-1');await settle();assert.equal(e.panel().querySelector('[data-pv-incluir]'),null);
 // M-787: "Número loja virtual" é o rótulo da ficha aprovada pelo dono; fora ele, nada diz loja nem cita o Bling.
 assert.doesNotMatch(e.panel().textContent.replace('Número loja virtual',''),/\blojas?\b|Bling/i);
});

test('M-189: a gray trash button (24px, 14px icon) in a 28px column on each sold product with 2 or more; the question under the product; Tirar sends sku and sku_recebe; the line leaves, the value goes to the one that stays, totals equal; one product left, no trash',async()=>{
 const e=await setup(),d=e.d;
 const open=n=>{e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]').click();e.aba('produto')?.click();};
 e.f.altExtra['310854']=PODE_TUDO;open('2000016301250687');await settle();
 const lixeiras=()=>[...e.panel().querySelectorAll('[data-pv-tirar]')];
 assert.equal(lixeiras().length,2,'uma por produto vendido');assert.ok(lixeiras().every(x=>x.closest('tr').classList.contains('pv-item')));
 assert.deepEqual([...e.panel().querySelectorAll('.pv-tabela-produtos thead th')].map(th=>th.textContent),['Produto','Qtd','Valor total','']);
 assert.equal(e.css(e.panel().querySelector('.pv-tabela-produtos col.pv-c28')).width,'28px');
 const l=lixeiras()[0],c=e.css(l);
 assert.equal(l.title,'Tirar do pedido');assert.equal(l.closest('td').previousElementSibling.textContent.trim(),'639,73','à direita do Valor total');
 assert.deepEqual([c.width,c.height,c.borderStyle==='none'||c.borderWidth==='0px',c.color],['24px','24px',true,'rgb(107, 114, 128)']);
 assert.deepEqual([l.querySelector('svg').getAttribute('width'),l.querySelector('svg').getAttribute('height')],['14','14']);
 assert.ok([...e.panel().querySelectorAll('tr.pv-comp')].every(tr=>tr.children.length===4&&tr.children[3].textContent===''),'as composições ocupam também a coluna nova (vazia; o "—" fica sob o Valor total)');
 // A pergunta logo abaixo do produto (depois das composições dele).
 l.click();
 const pergunta=()=>e.panel().querySelector('tr.pv-tirar');
 assert.equal(pergunta().previousElementSibling.className,'pv-comp');assert.equal(pergunta().querySelector('td').getAttribute('colspan'),'4');
 assert.equal(pergunta().querySelector('.pv-trocar-titulo').textContent,'Tirar este produto do pedido?');
 const t=e.css(pergunta().querySelector('.pv-trocar-titulo'));assert.deepEqual([t.fontSize,t.fontWeight],['11px','600']);
 assert.equal(pergunta().querySelector('.pv-trocar-aviso').textContent,'Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa (b112.16.20.24) sai do pedido. O valor dele (639,73) passa para Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Preto: o total da venda e a nota continuam 1.315,61.');
 assert.equal(e.css(pergunta().querySelector('.pv-trocar-aviso')).fontSize,'11px');
 assert.deepEqual([...pergunta().querySelectorAll('button')].map(x=>x.textContent),['Cancelar','Tirar']);
 assert.ok(pergunta().querySelector('[data-pv-tirar-confirmar]').classList.contains('is-primario'));
 pergunta().querySelector('[data-pv-tirar-cancelar]').click();assert.equal(pergunta(),null);
 // Recusa: o motivo, nada muda.
 lixeiras()[0].click();e.f.tirarResp=[409,{detail:{code:'nota_na_fila',message:'A nota deste pedido está na fila ou em emissão: o produto não pode ser alterado agora.'}}];
 pergunta().querySelector('[data-pv-tirar-confirmar]').click();await settle();
 assert.equal(e.notice(),'A nota deste pedido está na fila ou em emissão: o produto não pode ser alterado agora.');assert.ok(pergunta());
 e.f.tirarResp=null;e.f.depois['310854']={pode_tirar:false,estoque:{'b115.16.20.24':{disponivel:7,falta:false}}};
 pergunta().querySelector('[data-pv-tirar-confirmar]').click();await settle();
 const posts=e.calls('/api/pedidos-venda/310854/tirar-produto');
 assert.deepEqual(posts.map(x=>x.body),[{sku:'b112.16.20.24',sku_recebe:'b115.16.20.24'},{sku:'b112.16.20.24',sku_recebe:'b115.16.20.24'}]);
 assert.ok(posts.every(x=>/^[0-9a-f-]{36}$/.test(x.headers['Idempotency-Key'])));assert.equal(posts[1].credentials,'same-origin');
 assert.equal(e.notice(),'Produto tirado do pedido ML 2000016301250687.');
 // A linha sai (com as composições); o Preto fica com 678,88 + 639,73; os totais iguais; sem lixeira.
 assert.deepEqual(linhasDosProdutos(e),[['pv-item','Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Pretob115.16.20.24 · estoque 7 · Alterar','1','1.318,61'],['pv-comp','Mala 16b115.16','1','—']]);
 assert.deepEqual(['Total dos itens','Desconto','Total da venda'].map(r=>campoDe(e,r)),['1.318,61','3,00','1.315,61']);
 assert.equal(lixeiras().length,0);assert.deepEqual([...e.panel().querySelectorAll('.pv-tabela-produtos thead th')].map(th=>th.textContent),['Produto','Qtd','Valor total']);
 assert.equal(e.panelRows().find(r=>r[2]&&r[2].startsWith('Produto tirado'))[2],'Produto tirado: Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa (b112.16.20.24) · Qtd 1 · 639,73; o valor passou para b115.16.20.24');
 // Reabrir: o mesmo, pelas ALTERAÇÕES (todas, da mais antiga para a mais nova).
 e.key(d.body,'Escape');open('2000016301250687');await settle();
 assert.deepEqual(linhasDosProdutos(e)[0],['pv-item','Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Pretob115.16.20.24 · estoque 7 · Alterar','1','1.318,61']);
 // Sem pode_tirar (a rota diz): sem lixeira, mesmo com 2 produtos.
 e.f.alt['310854']=[];e.f.altExtra['310854']={...PODE_TUDO,pode_tirar:false};e.key(d.body,'Escape');open('2000016301250687');await settle();
 assert.equal(lixeiras().length,0);
});

test('11/12: the trash of a product that Incluir put through DaVinci says no value moves and the total stays',async()=>{
 const e=await setup();
 const open=n=>{e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]').click();e.aba('produto')?.click();};
 e.f.altExtra['310854']={...PODE_TUDO,incluidos:['B115.16.20.24']};open('2000016301250687');await settle();
 const lixeiras=()=>[...e.panel().querySelectorAll('[data-pv-tirar]')];
 lixeiras()[1].click();
 assert.equal(e.panel().querySelector('tr.pv-tirar .pv-trocar-aviso').textContent,'Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Preto (b115.16.20.24) sai do pedido. Ele foi incluído por aqui a 0,01: o total da venda continua 1.315,61.');
 // O produto vendido segue com a pergunta de sempre (o valor passa para o que fica).
 e.panel().querySelector('[data-pv-tirar-cancelar]').click();lixeiras()[0].click();
 assert.match(e.panel().querySelector('tr.pv-tirar .pv-trocar-aviso').textContent,/O valor dele \(639,73\) passa para /);
});

test('11/12: the value of a sold product that leaves goes to another SOLD product, not to the one Incluir put at 0,01',async()=>{
 const e=await setup();
 const open=n=>{e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]').click();e.aba('produto')?.click();};
 // O Rosa (o 1º da lista) é o incluído por aqui; o Fone entrou depois e é tratado como vendido: a lixeira dele manda o valor para o Preto.
 e.f.alt['310854']=[{id:9,tipo:'produto_incluido',sku_depois:'a777',nome_depois:'Fone',quantidade:1,valor:0.01,texto:'Produto incluído: Fone (a777)',quando:'2026-12-11T19:00:00-03:00',usuario_nome:'thorfinn'}];
 e.f.altExtra['310854']={...PODE_TUDO,incluidos:['B112.16.20.24']};open('2000016301250687');await settle();
 const lixeiras=()=>[...e.panel().querySelectorAll('[data-pv-tirar]')];
 assert.equal(lixeiras().length,3);lixeiras()[2].click();
 assert.match(e.panel().querySelector('tr.pv-tirar .pv-trocar-aviso').textContent,/^Fone \(a777\) sai do pedido\. O valor dele \(0,01\) passa para Kit Malas Onda P7 tamanho 16\.20\.24 Polegadas - Preto:/);
 e.panel().querySelector('[data-pv-tirar-confirmar]').click();await settle();
 assert.deepEqual(e.calls('/api/pedidos-venda/310854/tirar-produto').map(c=>c.body),[{sku:'a777',sku_recebe:'b115.16.20.24'}]);
});

test('14/12 (order 261211JGHN7BQP): the item included at 0,01 is taken out and then the SOLD product is swapped to that same code — the product stays on the list (a list that already carries the changes is not changed again) and the included item that left no longer adds to the totals',async()=>{
 const e=await setup();
 const open=n=>{e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]').click();e.aba('produto')?.click();};
 const codigos=()=>[...e.panel().querySelectorAll('tr.pv-item')].map(tr=>tr.querySelector('.pv-mono').textContent);
 const R=RESUMO['2000016301250687'],rosa=R.produtos.find(x=>x.sku==='b112.16.20.24'),preto=R.produtos.find(x=>x.sku==='b115.16.20.24');
 const totais={produtos:'639.73',desconto:null,total:'639.73'},PRETO='b115.16.20.24';
 const inc=(id,quando)=>({id,tipo:'produto_incluido',sku_depois:PRETO,nome_depois:'Preto',quantidade:1,valor:0.01,texto:'Produto incluído: Preto',quando,usuario_nome:'israel'});
 const tir=(id,quando)=>({id,tipo:'produto_removido',sku_antes:PRETO,nome_antes:'Preto',quantidade:1,valor:0.01,sku_recebe:null,texto:'Produto tirado: Preto',quando,usuario_nome:'israel'});
 const troca={id:40,tipo:'produto_trocado',sku_antes:'b112.16.20.24',sku_depois:PRETO,nome_depois:'Preto',quantidade:1,valor:2700,texto:'Produto trocado: Rosa → Preto',quando:'2026-12-12T10:24:02-03:00',usuario_nome:'israel'};
 // Da mais nova para a mais antiga, como a rota manda: incluir, tirar, incluir, tirar e, por fim, trocar o vendido.
 e.f.alt['310854']=[troca,tir(39,'2026-12-12T10:23:32-03:00'),inc(38,'2026-12-12T10:20:50-03:00'),tir(37,'2026-12-12T10:20:14-03:00'),inc(34,'2026-12-11T19:23:34-03:00')];
 e.f.altExtra['310854']=PODE_TUDO;
 // 1) O resumo já traz o pedido como ficou: só o Preto, o vendido de agora. Antes a lista ficava vazia.
 e.f.resumoResp=[200,{...R,produtos:[{...preto,quantidade:'1'}],totais}];open('2000016301250687');await settle();
 assert.deepEqual(codigos(),[PRETO]);
 assert.deepEqual(['Nº de itens','Soma das quantidades','Total dos itens'].map(r=>campoDe(e,r)),['1','1','639,73']);
 // 2) O resumo ainda com o pedido de antes da troca (a leitura atrasada): só a troca é aplicada por cima.
 e.key(e.d.body,'Escape');e.f.resumoResp=[200,{...R,produtos:[{...rosa,quantidade:'1'}],totais}];open('2000016301250687');await settle();
 assert.deepEqual(codigos(),[PRETO]);assert.equal(campoDe(e,'Nº de itens'),'1');
 // 3) Parado no 2º incluir (o Rosa vendido e o Preto a 0,01): sai o incluído e o Rosa vira o Preto.
 e.key(e.d.body,'Escape');e.f.resumoResp=[200,{...R,produtos:[{...rosa,quantidade:'1'},{...preto,quantidade:'1',valor_total:'0.01'}],totais}];open('2000016301250687');await settle();
 assert.deepEqual(codigos(),[PRETO]);assert.equal(campoDe(e,'Total dos itens'),'639,73');
 // 4) Só o incluir (sem tirar): o incluído soma 0,01 nos totais, como sempre.
 e.key(e.d.body,'Escape');e.f.alt['310854']=[inc(34,'2026-12-11T19:23:34-03:00')];e.f.resumoResp=[200,{...R,produtos:[{...rosa,quantidade:'1'}],totais}];open('2000016301250687');await settle();
 assert.deepEqual(codigos(),['b112.16.20.24',PRETO]);assert.equal(campoDe(e,'Total dos itens'),'639,74');
});

test('M-189/M-190 (revisão 30/11): the trash only with the account summary read; the box follows the PRODUCT clicked, not its position, when the summary arrives in another order; focus on Cancelar; one aria-label per product',async()=>{
 const e=await setup(),d=e.d;
 const open=n=>{e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]').click();e.aba('produto')?.click();};
 const lixeiras=()=>[...e.panel().querySelectorAll('[data-pv-tirar]')];
 const codigos=()=>[...e.panel().querySelectorAll('tr.pv-item,tr.pv-trocar')].map(tr=>tr.classList.contains('pv-trocar')?'[caixa]':tr.querySelector('.pv-mono').textContent);
 // Antes do resumo: a lista da tela (Preto, Rosa); sem lixeira (a pergunta não teria o valor).
 e.f.altExtra['310854']=PODE_TUDO;e.f.hold('/api/erp-local/store-sales/resumo');
 open('2000016301250687');await settle();e.aba('produto').click();
 assert.deepEqual(codigos(),['b115.16.20.24','b112.16.20.24']);assert.equal(lixeiras().length,0);
 // O "Alterar" do Rosa aberto antes do resumo: o resumo chega com o Rosa em 1º e a caixa fica sob o Rosa.
 e.panel().querySelectorAll('[data-pv-alterar]')[1].click();
 assert.deepEqual(codigos(),['b115.16.20.24','b112.16.20.24','[caixa]']);
 e.f.release('/api/erp-local/store-sales/resumo');await settle();
 assert.deepEqual(codigos(),['b112.16.20.24','[caixa]','b115.16.20.24']);
 assert.equal(e.panel().querySelector('tr.pv-trocar').previousElementSibling.textContent.trim().startsWith('Mala 24 Rosa'),true,'logo abaixo das composições do Rosa');
 // Com o resumo: uma lixeira por produto, cada uma com o código no rótulo; a dica é a mesma.
 assert.deepEqual(lixeiras().map(l=>[l.getAttribute('aria-label'),l.title]),[['Tirar b112.16.20.24 do pedido','Tirar do pedido'],['Tirar b115.16.20.24 do pedido','Tirar do pedido']]);
 // A lixeira do Preto: a pergunta sob o Preto, o foco no Cancelar (dois Enter não tiram), envia o Preto.
 lixeiras()[1].click();
 assert.equal(d.activeElement,e.panel().querySelector('[data-pv-tirar-cancelar]'));
 assert.deepEqual(codigos(),['b112.16.20.24','b115.16.20.24','[caixa]']);assert.ok(e.panel().querySelector('tr.pv-trocar').classList.contains('pv-tirar'),'só a pergunta (a caixa do Trocar por fechou)');
 assert.match(e.panel().querySelector('tr.pv-tirar .pv-trocar-aviso').textContent,/^Kit Malas Onda P7 tamanho 16\.20\.24 Polegadas - Preto \(b115\.16\.20\.24\) sai do pedido\. O valor dele \(678,88\) passa para Kit Malas Onda P7 tamanho 16\.20\.24 Polegadas - Rosa:/);
 e.panel().querySelector('[data-pv-tirar-confirmar]').click();await settle();
 assert.deepEqual(e.calls('/api/pedidos-venda/310854/tirar-produto').map(c=>c.body),[{sku:'b115.16.20.24',sku_recebe:'b112.16.20.24'}]);
 // O resumo da conta em erro: sem lixeira (sem o valor da linha), o resto como antes.
 e.f.alt['310854']=[];e.f.resumoResp=[503,{}];e.key(d.body,'Escape');open('2000016301250687');await settle();
 assert.equal(lixeiras().length,0);assert.equal(e.panel().querySelectorAll('[data-pv-alterar]').length,2,'um por produto (11/12/2026)');
});

test('Pedido fake (07/12): with the orders in the own ERP (pode_tirar_o_unico) the trash also shows on the ONLY product; the question says the order is left without product and the request goes without a receiver; without the flag, no trash on one product',async()=>{
 const e=await setup();
 const open=n=>{e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]').click();e.aba('produto')?.click();};
 const lixeiras=()=>[...e.panel().querySelectorAll('[data-pv-tirar]')];
 const preto=RESUMO['2000016301250687'].produtos.find(x=>x.sku==='b115.16.20.24');
 e.f.resumoResp=[200,{...RESUMO['2000016301250687'],produtos:[preto]}];
 // Sem a marca da rota (os pedidos ainda no sistema de antes): 1 produto, sem lixeira.
 e.f.altExtra['310854']={...PODE_TUDO,pode_tirar:false};open('2000016301250687');await settle();
 assert.equal(lixeiras().length,0);
 // Com a marca: a lixeira no único produto.
 e.f.altExtra['310854']={...PODE_TUDO,pode_tirar:false,pode_tirar_o_unico:true};e.key(e.d.body,'Escape');open('2000016301250687');await settle();
 assert.deepEqual(lixeiras().map(l=>l.getAttribute('aria-label')),['Tirar b115.16.20.24 do pedido']);
 lixeiras()[0].click();
 const aviso=e.panel().querySelector('tr.pv-tirar .pv-trocar-aviso').textContent;
 assert.match(aviso,/\(b115\.16\.20\.24\) sai do pedido e o pedido fica sem produto: nada fica reservado nem sai do estoque por ele\. O total da venda deixa de ser .+ e a nota não sai sozinha\.$/);
 assert.doesNotMatch(aviso,/passa para/);
 // 17/12/2026: a resposta diz que o pedido ficou sem produto (`sem_produto`) e o total que ficou no espelho (o frete).
 e.f.depois['310854']={pode_tirar_o_unico:false,sem_produto:true,total_sem_produto:12};
 e.panel().querySelector('[data-pv-tirar-confirmar]').click();await settle();
 assert.deepEqual(e.calls('/api/pedidos-venda/310854/tirar-produto').map(c=>c.body),[{sku:'b115.16.20.24',sku_recebe:''}]);
 // O pedido sem produto: nenhuma linha (só o "—"), nenhuma lixeira, os totais do espelho.
 assert.deepEqual(linhasDosProdutos(e),[['','—']]);assert.equal(lixeiras().length,0);
 assert.equal(e.panelRows().find(r=>r[2]&&r[2].startsWith('Produto tirado'))[2],'Produto tirado: Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Preto (b115.16.20.24) · Qtd 1 · 678,88; o pedido ficou sem produto');
 assert.deepEqual(['Nº de itens','Soma das quantidades','Total dos itens','Desconto','Total da venda'].map(r=>campoDe(e,r)),['0','0','0,00','0,00','12,00']);
 // Reaberto (o GET traz o mesmo): igual, mesmo com a lista da loja ainda com o produto.
 e.key(e.d.body,'Escape');open('2000016301250687');await settle();
 assert.deepEqual(linhasDosProdutos(e),[['','—']]);assert.equal(campoDe(e,'Total da venda'),'12,00');
 // Depois, o Incluir põe um produto a 0,01 no pedido vazio: a venda continua sem produto DELA (`sem_produto`) e os
 // totais são os do espelho (Produtos e Desconto 0,01, o total que ficou) — nunca os da venda na loja com o 0,01 por
 // cima (antes: 639,74 / 0,01 / 639,73, contra o 12,00 do Faturamento).
 semEspera(e);
 e.f.depois['310854']={pode_tirar_o_unico:true,sem_produto:true,total_sem_produto:12,produtos_sem_produto:0.01};
 e.panel().querySelector('[data-pv-incluir]').click();
 e.type(e.panel().querySelector('[data-pv-incluir-q]'),'carregador');await settle();
 e.change(e.panel().querySelector('[data-pv-incluir-item="a001.pi"]'),true);
 e.panel().querySelector('[data-pv-incluir-salvar]').click();await settle();
 assert.deepEqual(e.calls('/api/pedidos-venda/310854/incluir-produto').map(c=>c.body),[{sku:'a001.pi'}]);
 assert.equal(linhasDosProdutos(e).length,1);assert.match(linhasDosProdutos(e)[0].join(' '),/a001\.pi/);
 assert.deepEqual(['Nº de itens','Soma das quantidades','Total dos itens','Desconto','Total da venda'].map(r=>campoDe(e,r)),['1','1','0,01','0,01','12,00']);
 e.key(e.d.body,'Escape');open('2000016301250687');await settle();
 assert.deepEqual(['Total dos itens','Desconto','Total da venda'].map(r=>campoDe(e,r)),['0,01','0,01','12,00']);
 assert.deepEqual(lixeiras().map(l=>l.getAttribute('aria-label')),['Tirar a001.pi do pedido']);
 delete e.f.depois['310854'];
 // Com 2 produtos a marca não muda nada: a lixeira segue pela regra de sempre (pode_tirar).
 e.f.resumoResp=null;e.f.alt['310854']=[];e.f.altExtra['310854']={...PODE_TUDO,pode_tirar:false,pode_tirar_o_unico:true};e.key(e.d.body,'Escape');open('2000016301250687');await settle();
 assert.equal(lixeiras().length,0);
});

test('M-188/M-189: when the order changed but the total or the installments did not stay as paid, the route\'s aviso shows (as an error) instead of "done"; the line still changes',async()=>{
 const e=await setup(),d=e.d;semEspera(e);
 const open=n=>{e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]').click();e.aba('produto')?.click();};
 e.f.altExtra['310854']=PODE_TUDO;open('2000016301250687');await settle();
 e.f.aviso='Produto incluído, mas o total da venda mudou de 1.315,61 para 1.315,62. A nota não sai sozinha: confira o pedido antes de emitir a nota.';
 e.panel().querySelector('[data-pv-incluir]').click();
 e.type(e.panel().querySelector('[data-pv-incluir-q]'),'carregador');await settle();
 e.change(e.panel().querySelector('[data-pv-incluir-item="a001.pi"]'),true);
 e.panel().querySelector('[data-pv-incluir-salvar]').click();await settle();
 assert.equal(e.notice(),e.f.aviso);assert.ok(d.getElementById('notice').classList.contains('error'));
 assert.equal(e.panel().querySelector('tr.pv-incluir'),null);
 assert.equal(linhasDosProdutos(e).filter(r=>r[0]==='pv-item').at(-1)[1].startsWith('Carregador A001'),true);
 e.f.aviso='Produto tirado, mas as parcelas do pedido mudaram. A nota não sai sozinha: confira o pedido antes de emitir a nota.';
 e.panel().querySelector('[data-pv-tirar]').click();e.panel().querySelector('[data-pv-tirar-confirmar]').click();await settle();
 assert.equal(e.notice(),e.f.aviso);assert.ok(d.getElementById('notice').classList.contains('error'));
 // Sem aviso: o "feito" de sempre, sem a cor de erro.
 e.f.aviso=null;e.panel().querySelector('[data-pv-tirar]').click();e.panel().querySelector('[data-pv-tirar-confirmar]').click();await settle();
 assert.equal(e.notice(),'Produto tirado do pedido ML 2000016301250687.');assert.ok(!d.getElementById('notice').classList.contains('error'));
 assert.doesNotMatch(e.notice(),/Bling|\blojas?\b/i);
});

test('30/11: "Mudar situação" in Situações do pedido — only the destinations the route gives, a confirmation before anything is sent, the history and the list cell follow; refused or not allowed says why; the old route shows no box',async()=>{
 const e=await setup(),d=e.d,P=()=>e.panel();
 e.f.sit['311214']={situacao:{id:6,nome:'Em aberto'},destinos:[{id:12,nome:'Cancelado'},{id:15,nome:'Em andamento'},{id:21,nome:'Em digitação'}],pode_mudar:true,motivo:null};
 const open=n=>e.cell(n,'Situação').querySelector('[data-pv-situacoes]').click();
 open('2000019863142634');await settle();
 const caixa=()=>P().querySelector('.pv-mudar'),sel=()=>P().querySelector('[data-pv-mudar-para]'),obs=()=>P().querySelector('[data-pv-mudar-obs]'),botao=()=>P().querySelector('[data-pv-mudar-salvar]');
 assert.equal(caixa().querySelector('.pv-grupo-titulo').textContent,'Mudar situação');assert.match(caixa().textContent,/Situação atualEm aberto/);
 assert.equal(P().querySelector('.pv-painel-corpo').firstElementChild,caixa(),'acima do histórico');
 assert.deepEqual([...sel().options].map(o=>o.textContent),['Escolha a nova situação…','Cancelado','Em andamento','Em digitação']);
 assert.equal(obs().placeholder,'Observação (opcional)');assert.equal(obs().maxLength,500);assert.ok(botao().disabled);
 sel().value='15';e.change(sel());assert.ok(!botao().disabled);assert.equal(sel().value,'15');
 e.type(obs(),'cliente pediu');assert.equal(d.activeElement,obs());
 // Confirmação: nada sai antes do Confirmar; os campos travam; Cancelar e Esc voltam sem perder o escolhido.
 botao().click();
 assert.equal(P().querySelector('[data-pv-mudar-pergunta]').textContent,'Mudar de Em aberto para Em andamento?');
 assert.ok(sel().disabled&&obs().disabled);assert.equal(botao(),null);
 assert.equal(e.calls('/api/pedidos-venda/311214/situacao').length,0);
 P().querySelector('[data-pv-mudar-cancelar]').click();assert.equal(P().querySelector('[data-pv-mudar-pergunta]'),null);assert.equal(sel().value,'15');assert.equal(obs().value,'cliente pediu');
 botao().click();e.key(d.body,'Escape');assert.ok(P(),'Esc fecha a confirmação, não o painel');assert.equal(P().querySelector('[data-pv-mudar-pergunta]'),null);
 // Recusa: o motivo no aviso e o painel relê a situação.
 e.f.mudarResp=[409,{detail:{code:'situacao_mudou',message:'A situação do pedido mudou. Abra o pedido de novo.'}}];
 botao().click();P().querySelector('[data-pv-mudar-confirmar]').click();await settle();
 assert.equal(e.notice(),'A situação do pedido mudou. Abra o pedido de novo.');
 assert.equal(e.calls('/api/pedidos-venda/311214/situacoes').length,2,'releu');assert.equal(P().querySelector('[data-pv-mudar-pergunta]'),null);
 // Vai: de = a situação que a tela mostrava; a observação junto.
 e.f.mudarResp=null;const lidas=e.lists().length;
 botao().click();P().querySelector('[data-pv-mudar-confirmar]').click();await settle();
 const posts=e.calls('/api/pedidos-venda/311214/situacao');
 assert.deepEqual(posts.at(-1).body,{de:6,para:15,observacao:'cliente pediu'});assert.equal(posts.at(-1).method,'POST');assert.equal(posts.at(-1).credentials,'same-origin');
 assert.equal(e.notice(),'Situação do pedido ML 2000019863142634 mudada para Em andamento.');
 assert.deepEqual(e.panelRows()[0],['30/11/202610:15','Em aberto →Em andamento','harry potter','cliente pediu']);assert.equal(e.panelRows().length,4);
 // A caixa volta limpa, com a situação nova e os destinos dela; a lista acompanha sem ser relida.
 assert.match(caixa().textContent,/Situação atualEm andamento/);assert.equal(sel().value,'');assert.equal(obs().value,'');
 assert.deepEqual([...sel().options].map(o=>o.textContent),['Escolha a nova situação…','Entregue']);
 assert.equal(e.cell('2000019863142634','Situação').textContent.trim(),'Em andamento');assert.equal(e.lists().length,lidas);
 // Sem observação: null. Não pode (a rota diz por quê): só a frase. Rota de antes: sem a caixa.
 sel().value='83953';e.change(sel());botao().click();P().querySelector('[data-pv-mudar-confirmar]').click();await settle();
 assert.deepEqual(e.calls('/api/pedidos-venda/311214/situacao').at(-1).body,{de:15,para:83953,observacao:null});
 e.f.sit['310854']={situacao:{id:6,nome:'Em aberto'},destinos:[],pode_mudar:false,motivo:'A nota deste pedido está sendo emitida agora. Tente daqui a pouco.'};
 open('2000016301250687');await settle();
 assert.equal(P().querySelector('[data-pv-sem-mudar]').textContent,'A nota deste pedido está sendo emitida agora. Tente daqui a pouco.');assert.equal(sel(),null);assert.equal(botao(),null);
 open('261130KQCTTCRB');await settle();assert.equal(caixa(),null);
 assert.doesNotMatch(P().textContent,/\blojas?\b|Bling/i);
});

// M-304 (02/12/2026): pedido em aberto com produto sem DUIMP ou NCM não segue em frente. A rota marca o destino
// preso (bloqueado, motivo_bloqueio, produto_bloqueio); a tela mostra a frase e o "Abrir produto".
const M304_FRASE='Falta o NCM do produto dg1021.pi. Cadastre no Estoque para faturar e mudar a situação.';
const m304Preso=(id,nome)=>({id,nome,bloqueado:true,motivo_bloqueio:M304_FRASE,produto_bloqueio:'dg1021.pi'});
test('M-304: a held destination (the route marks it) — the list stays whole; chosen, "Mudar situação" goes off and the red phrase with "Abrir produto" comes on its own line under it; the click does not go; a free one goes as before',async()=>{
 const e=await setup({tema:null}),d=e.d,P=()=>e.panel();
 e.f.sit['311214']={situacao:{id:6,nome:'Em aberto'},destinos:[{id:12,nome:'Cancelado'},m304Preso(15,'Em andamento'),m304Preso(21,'Em digitação'),{id:83962,nome:'Aguardando Cancelamento',bloqueado:false,motivo_bloqueio:null,produto_bloqueio:null}],pode_mudar:true,motivo:null};
 const open=n=>e.cell(n,'Situação').querySelector('[data-pv-situacoes]').click();
 open('2000019863142634');await settle();
 const sel=()=>P().querySelector('[data-pv-mudar-para]'),botao=()=>P().querySelector('[data-pv-mudar-salvar]'),frase=()=>P().querySelector('[data-pv-mudar-bloqueio]'),link=()=>P().querySelector('[data-open-product]');
 // A lista é a de sempre (os presos continuam nela); nada escolhido: nada de frase.
 assert.deepEqual([...sel().options].map(o=>o.textContent),['Escolha a nova situação…','Cancelado','Em andamento','Em digitação','Aguardando Cancelamento']);
 assert.equal(frase(),null);assert.ok(botao().disabled);
 // Escolhido um preso: o botão desliga; a frase, em linha própria embaixo dele (fora do pé dos botões).
 sel().value='15';e.change(sel());
 assert.ok(botao().disabled,'"Mudar situação" desligado');assert.equal(sel().value,'15');
 assert.equal(frase().tagName,'P');assert.equal(frase().textContent,M304_FRASE+' Abrir produto');
 assert.equal(frase().closest('.pv-trocar-pe'),null);assert.equal(frase().closest('.pv-trocar-caixa'),null);
 assert.ok(frase().previousElementSibling.classList.contains('pv-trocar-caixa'));assert.ok(frase().previousElementSibling.contains(botao()),'logo embaixo do botão');
 assert.equal(frase().parentElement,P().querySelector('.pv-mudar'));
 const f=e.css(frase());assert.deepEqual([f.fontSize,f.lineHeight,f.color,f.marginTop,f.display],['12px','16px','rgb(185, 28, 28)','8px','block']);
 // "Abrir produto" no fim: botão de texto, na cor do tema, peso 500, sem sublinhado.
 assert.equal(link().textContent,'Abrir produto');assert.equal(link().tagName,'BUTTON');assert.equal(link().type,'button');
 assert.equal(link().dataset.openProduct,'dg1021.pi');assert.equal(frase().lastElementChild,link());
 const l=e.css(link());assert.deepEqual([l.fontSize,l.fontWeight,l.lineHeight,l.color,l.textDecoration,l.display],['12px','500','16px','var(--tema-texto)','none','inline']);
 // O clique (mesmo forçado) não leva à confirmação; nada é enviado.
 botao().disabled=false;botao().click();
 assert.equal(P().querySelector('[data-pv-mudar-pergunta]'),null);assert.equal(e.calls('/api/pedidos-venda/311214/situacao').length,0);
 // Outro preso: a mesma frase. Um livre (bloqueado:false conta como livre): a frase sai, o botão volta.
 sel().value='21';e.change(sel());assert.equal(frase().textContent,M304_FRASE+' Abrir produto');assert.ok(botao().disabled);
 sel().value='83962';e.change(sel());assert.equal(frase(),null);assert.ok(!botao().disabled);
 sel().value='12';e.change(sel());assert.equal(frase(),null);assert.ok(!botao().disabled);
 botao().click();assert.equal(P().querySelector('[data-pv-mudar-pergunta]').textContent,'Mudar de Em aberto para Cancelado?');
 P().querySelector('[data-pv-mudar-confirmar]').click();await settle();
 assert.deepEqual(e.calls('/api/pedidos-venda/311214/situacao').map(c=>c.body),[{de:6,para:12,observacao:null}]);
 assert.equal(e.notice(),'Situação do pedido ML 2000019863142634 mudada para Cancelado.');
 assert.doesNotMatch(P().textContent,/Bling/i);
});

test('M-304: the 409 falta_duimp_ncm (the rule changed after the panel was read) — the phrase in the notice, nothing marked as changed, the panel reads again and now shows the held destination',async()=>{
 const e=await setup({tema:null}),d=e.d,P=()=>e.panel();
 e.f.sit['311214']={situacao:{id:6,nome:'Em aberto'},destinos:[{id:12,nome:'Cancelado'},{id:15,nome:'Em andamento'}],pode_mudar:true,motivo:null};
 e.cell('2000019863142634','Situação').querySelector('[data-pv-situacoes]').click();await settle();
 const sel=()=>P().querySelector('[data-pv-mudar-para]'),botao=()=>P().querySelector('[data-pv-mudar-salvar]'),frase=()=>P().querySelector('[data-pv-mudar-bloqueio]');
 sel().value='15';e.change(sel());assert.equal(frase(),null);botao().click();
 // Entre a leitura e o Confirmar, o produto perdeu o NCM: o servidor recusa com a mesma frase.
 e.f.mudarResp=[409,{detail:{code:'falta_duimp_ncm',message:M304_FRASE}}];
 e.f.sit['311214']={...e.f.sit['311214'],destinos:[{id:12,nome:'Cancelado'},m304Preso(15,'Em andamento')]};
 P().querySelector('[data-pv-mudar-confirmar]').click();await settle();
 assert.equal(e.notice(),M304_FRASE);assert.ok(d.getElementById('notice').classList.contains('error'));
 assert.equal(e.calls('/api/pedidos-venda/311214/situacoes').length,2,'releu');
 assert.equal(e.cell('2000019863142634','Situação').textContent.trim(),'Em aberto','a lista não muda');
 assert.equal(P().querySelector('[data-pv-mudar-pergunta]'),null);
 assert.equal(sel().value,'15');assert.ok(botao().disabled);assert.equal(frase().textContent,M304_FRASE+' Abrir produto');
});

test('M-304: "Abrir produto" — inside DaVinci the click asks the frame (erp-abrir-produto with the code) and this screen stays; shown only to who opens the Estoque (admin, or the local ERP without the access door); no product code, no link',async()=>{
 const e=await setup({tema:null}),d=e.d,P=()=>e.panel();
 const pai=e.pai.ownerDocument.defaultView,recebidas=[];pai.addEventListener('message',ev=>recebidas.push(JSON.parse(JSON.stringify(ev.data))));
 e.f.sit['311214']={situacao:{id:6,nome:'Em aberto'},destinos:[m304Preso(15,'Em andamento'),{...m304Preso(21,'Em digitação'),produto_bloqueio:null}],pode_mudar:true,motivo:null};
 const open=n=>e.cell(n,'Situação').querySelector('[data-pv-situacoes]').click();
 const sel=()=>P().querySelector('[data-pv-mudar-para]'),frase=()=>P().querySelector('[data-pv-mudar-bloqueio]'),link=()=>P().querySelector('[data-open-product]');
 open('2000019863142634');await settle();sel().value='15';e.change(sel());
 link().click();await wait(5);
 assert.deepEqual(recebidas,[{tipo:'erp-abrir-produto',sku:'dg1021.pi'}]);
 assert.equal(d.body.dataset.screen,'orders','esta tela fica');assert.ok(P(),'o painel fica aberto');
 // Sem o código do produto: a frase sem o link.
 sel().value='21';e.change(sel());assert.equal(frase().textContent,M304_FRASE);assert.equal(link(),null);
 // Quem não é administrador (state.me.admin false) não vê o link; a frase fica. Administrador: o link.
 for(const [me,comLink] of [[{admin:false,areas:['vendas','estoque']},false],[{admin:true,areas:[]},true]]){
  const t=await setup({tema:null}),Q=()=>t.panel();
  t.f.state.me=me;await t.w.eval('refresh()');await settle();
  t.f.sit['311214']={situacao:{id:6,nome:'Em aberto'},destinos:[m304Preso(15,'Em andamento')],pode_mudar:true,motivo:null};
  t.cell('2000019863142634','Situação').querySelector('[data-pv-situacoes]').click();await settle();
  const s=Q().querySelector('[data-pv-mudar-para]');s.value='15';t.change(s);
  assert.equal(Q().querySelector('[data-pv-mudar-bloqueio]').textContent,comLink?M304_FRASE+' Abrir produto':M304_FRASE,JSON.stringify(me));
  assert.equal(!!Q().querySelector('[data-open-product]'),comLink);
 }
});

test('30/11: the summary shows the situation DaVinci has NOW (a robot may have moved the order after the list was read): VENDA and the list cell follow, the list is not read again; the old route changes nothing',async()=>{
 const e=await setup(),d=e.d,P=()=>e.panel();
 const open=n=>e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]').click();
 const venda=()=>[...P().querySelectorAll('.pv-grupo')].find(g=>g.querySelector('.pv-grupo-titulo').textContent==='Detalhes da venda').textContent;
 // A lista diz Em aberto; o robô já levou o pedido para Em digitação.
 assert.equal(e.cell('2000019863142634','Situação').textContent.trim(),'Em aberto');
 e.f.sit['311214']={situacao:{id:21,nome:'Em digitação'},destinos:[],pode_mudar:true,motivo:null};
 e.f.altResp=[200,{numero:'311214',pode_alterar:false,motivo:'O pedido está em Em digitação. Só dá para alterar o produto com o pedido em Em aberto, Aguardando Cancelamento ou Verificar Cancelamento.',alteracoes:[],acoes:['trocar','incluir','remover']}];
 const lidas=e.lists().length;
 open('2000019863142634');await settle();
 assert.match(venda(),/SituaçãoEm digitação/);assert.doesNotMatch(venda(),/Em aberto/);
 assert.equal(e.cell('2000019863142634','Situação').textContent.trim(),'Em digitação');assert.equal(e.lists().length,lidas,'a lista não é relida');
 assert.equal(e.calls('/api/pedidos-venda/311214/situacoes').length,1);assert.ok(e.calls('/api/pedidos-venda/311214/situacoes').every(c=>c.method==='GET'&&c.credentials==='same-origin'));
 assert.match(P().querySelector('[data-pv-sem-alterar]').textContent,/^O pedido está em Em digitação\./);
 // A mesma situação da lista: nada muda. Rota de antes (sem `situacao`): fica a da lista.
 e.f.altResp=null;open('2000016301250687');await settle();assert.match(venda(),/SituaçãoEm aberto/);
 e.f.situacoesResp=[503,{}];open('261130KQCTTCRB');await settle();assert.match(venda(),/SituaçãoEm aberto/);assert.match(P().textContent,/Itens do pedido de venda/,'o resumo abre mesmo sem essa leitura');
 // Venda sem número do sistema: nenhuma rota do DaVinci é chamada.
 const antes=e.f.calls.filter(c=>c.path.startsWith('/api/pedidos-venda/')).length;open('2611SEMNUMERO');await settle();
 assert.equal(e.f.calls.filter(c=>c.path.startsWith('/api/pedidos-venda/')).length,antes);
});

test('30/11: an order found only by its whole number, outside the marked filters, is announced above the list (one or many); nothing is said otherwise or with the old server',async()=>{
 const e=await setup(),d=e.d;
 const nota=()=>d.querySelector('[data-pv-fora]')?.textContent||'';
 const reler=async()=>{d.querySelector('[data-pv-refresh]').click();await settle();await settle();};
 assert.equal(nota(),'','o servidor de antes não manda a contagem');
 e.f.fora=0;await reler();assert.equal(nota(),'');
 e.f.fora=1;await reler();assert.equal(nota(),'1 pedido achado pelo número, fora dos filtros marcados.');
 const p=d.querySelector('[data-pv-fora]');
 assert.equal(p.parentElement,d.querySelector('.pv-list'));assert.equal(p.nextElementSibling,d.querySelector('.pv-split'),'entre a barra e a lista');
 assert.equal(e.css(p).color,'rgb(107, 114, 128)');assert.equal(e.css(p).fontSize,'12px');
 e.f.fora=3;await reler();assert.equal(nota(),'3 pedidos achados pelo número, fora dos filtros marcados.');
 assert.doesNotMatch(nota(),/\blojas?\b|Bling/i);
});

test('01/12: Status shows what Logística keeps of each order on the page (the account status where it has no case) and opens "Status do pedido N" with the timeline, the shipping, the Status-tab rule and the chamado, read only (09/12: the location left the panel and the tip for the Layout column Localização); without the route it is plain text; the Excel never takes it',async()=>{
 const e=await setup(),d=e.d;
 // Uma leitura em lote, só com os números da página, com o login da pessoa.
 const lote=()=>e.calls('/api/pedidos-venda/logistica');
 assert.deepEqual(lote().map(c=>[c.method,c.body,c.credentials]),[['POST',{numeros:['303455','310854','311214','311299']},'same-origin']]);
 assert.equal(e.css(d.querySelector('table.pv-grid col.pv-col-status')).width,PV_STATUS_LARGURA);
 // 03/12/2026: num navegador de verdade o Status usa a sobra da tela (150 a 320px); com o painel aberto desconta os 480px dele.
 // (Logística no Layout) A sobra é a das colunas à vista (--pv-outras, gravada pelo pvAfterRender; 1492px = as padrão,
 // com o Reembolso da M-696; eram 1312px).
 assert.match(realCss,/\.pv-grid \.pv-col-status\{width:150px;width:clamp\(150px,calc\(100vw - var\(--pv-outras,1492px\) - 48px\),320px\)\}body\[data-painel-lateral\] \.pv-grid \.pv-col-status\{width:150px;width:clamp\(150px,calc\(100vw - var\(--pv-outras,1492px\) - 528px\),320px\)\}/);
 const b=e.cell('2000016301250687','Status').querySelector('[data-pv-status]');
 assert.equal(b.textContent,'Pago | Enviado');assert.equal(b.title,'Pago | Enviado — clique para ver o status e o envio');
 assert.equal(e.cell('2000019863142634','Status').textContent,'Pago | Pronto para enviar | Etiqueta impressa');
 // Sem caso na Logística: o status que o ERP leu na conta; a cópia sem status nenhum fica "—", sem clique.
 assert.equal(e.cell('2611SEMNUMERO','Status').textContent,'Não pago');
 assert.equal(e.cell('PO-029-1','Status').textContent,'—');assert.equal(e.cell('PO-029-1','Status').querySelector('button'),null);
 // O clique abre o painel sem pedir a lista de novo; enquanto lê, "Carregando…".
 const lists=e.lists().length;
 e.f.hold('/api/pedidos-venda/310854/logistica');
 b.click();await settle(2);
 const p=e.panel();
 assert.equal(p.dataset.tipo,'status');assert.equal(p.querySelector('h2').textContent,'Status do pedido 2000016301250687');
 assert.equal(p.querySelector('.pv-painel-sub').textContent,'ML · marquezini');assert.equal(p.querySelector('.pv-painel-corpo').textContent,'Carregando…');
 e.f.release('/api/pedidos-venda/310854/logistica');await settle();
 assert.deepEqual(e.calls('/api/pedidos-venda/310854/logistica').map(c=>[c.method,c.credentials]),[['GET','same-origin']]);
 assert.equal(e.lists().length,lists,'a lista não é pedida de novo');
 const grupos=()=>[...e.panel().querySelectorAll('.pv-grupo-titulo')].map(h=>h.textContent);
 const campos=()=>Object.fromEntries([...e.panel().querySelectorAll('.pv-campo')].map(c=>[c.querySelector('.pv-rotulo').textContent,c.querySelector('.pv-valor').textContent.trim()]));
 assert.deepEqual(grupos(),['Status na plataforma','Envio','Situação','Chamado']);
 // A linha do tempo, do mais antigo para o mais novo; "~" na data aproximada, com a explicação embaixo.
 assert.deepEqual([...p.querySelectorAll('.pv-status-linha')].map(l=>[l.querySelector('.pv-status-quando').textContent,l.querySelector('.pv-status-oque').textContent]),
  [['27/11/2026 10:00','Pagamento: Pago'],['~28/11/2026 09:12','Envio: Enviado'],['—','Destino da devolução: endereço da conta']]);
 assert.match(p.querySelectorAll('.pv-status-quando')[1].title,/Data aproximada/);assert.equal(p.querySelectorAll('.pv-status-quando')[0].hasAttribute('title'),false);
 assert.deepEqual([...p.querySelectorAll('.pv-status-rodape')].map(x=>x.textContent),['~ data aproximada: a plataforma não informa a hora exata deste campo.','Correios · lido em 01/12/2026 09:31 · último movimento 30/11/2026 22:15']);
 const c=campos();
 assert.equal(c['Chave'],'Pago | Enviado');assert.equal(c['Lido em'],'01/12/2026 09:40');
 // Envio: o rastreio e o que a transportadora diz; a previsão é a da loja (a da lista).
 // 09/12/2026 (Marco): a localização saiu do painel; é a coluna Localização do Layout (mais abaixo).
 assert.equal(c['Rastreio'],'AE117561356BR');assert.equal(p.querySelector('[data-pv-localizacao]'),null);assert.equal('Localização' in c,false);assert.doesNotMatch(p.textContent,/Objeto em transferência/);
 assert.equal(c['Serviço de envio'],'SEDEX');assert.equal(c['Postagem'],'28/11/2026');assert.equal(c['Previsão da transportadora'],'03/12/2026');assert.equal(c['Previsão de entrega'],'—');
 assert.equal('Entregar até' in c,false);assert.equal('Entregue em' in c,false);assert.equal('Problema' in c,false);assert.equal('Devolução' in c,false);
 // Situação: a de agora (a da lista), a divergência e a regra da aba Status, com o selo "monitorar".
 assert.equal(c['Situação'],'Em aberto');assert.equal(c['Divergência'],'Plataforma diz enviado e a situação ainda é Em aberto');
 assert.equal(c['Regra da aba Status'],'Situação: Em andamento · Mensagem Threema monitorar');assert.equal(p.querySelector('.pv-etiqueta-azul').textContent,'monitorar');
 assert.equal(c['Protocolo'],'2611070MEUH6DQQ');assert.equal(c['Estado'],'Aberto');assert.equal(c['Origem'],'devolucao');
 // Só leitura: no painel, só o Fechar e os botões de copiar (o número, a chave, o rastreio e o protocolo).
 assert.deepEqual([...p.querySelectorAll('button')].map(x=>x.dataset.copy??x.textContent),['2000016301250687','× Fechar','Pago | Enviado','AE117561356BR','2611070MEUH6DQQ']);
 assert.doesNotMatch(p.textContent,/Bling/);
 // A linha aberta fica marcada, com o Status em negrito; Esc fecha e o foco volta ao Status.
 const row=e.row('2000016301250687');assert.ok(row.classList.contains('is-open'));assert.equal(row.dataset.pvOpen,'status');
 assert.equal(e.css(row.querySelector('.pv-status')).fontWeight,'600');assert.equal(d.body.dataset.painelLateral,'status');
 e.key(d.body,'Escape');assert.equal(e.panel(),null);assert.equal(d.activeElement,e.cell('2000016301250687','Status').querySelector('[data-pv-status]'));
 // Outro pedido: pacote voltando (grave, em vermelho), problema na entrega e nenhuma regra casada.
 e.cell('261130KQCTTCRB','Status').querySelector('[data-pv-status]').click();await settle();
 const c2=campos();
 assert.deepEqual(grupos(),['Status na plataforma','Envio','Situação']);
 assert.equal(c2['Status'],'Devolução solicitada','sem linha do tempo, o status inteiro');assert.equal('Chave' in c2,false,'e uma vez só: ele é a própria chave');
 assert.equal(e.panel().querySelector('.pv-campo [data-copy]').dataset.copy,'Devolução solicitada');
 assert.equal(c2['Devolução'],'BR2611RETURN1 — A caminho do vendedor (01/12/2026 08:00)');assert.equal(e.panel().querySelectorAll('.pv-grave').length,2,'a devolução grave e o problema');
 assert.equal(c2['Rastreio (ida)'],'BR2611309999X');assert.equal('Localização (ida)' in c2,false);
 assert.deepEqual([...e.panel().querySelectorAll('.pv-status-rodape')].map(x=>x.textContent),[]);
 assert.equal(c2['Entregue em'],'30/11/2026 15:02');assert.equal(c2['Problema'],'Destinatário ausente');assert.equal(c2['Previsão de entrega'],'05/12/2026');
 assert.equal(c2['Regra da aba Status'],'nenhuma — combinação nova; decidir na aba Status da Logística.');
 // Pedido sem caso (a cópia do Bling com número): diz que a Logística não o acompanha.
 e.f.logistica['303455']={status:'Recebido',localizacao:null};delete e.f.casos['303455'];
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.equal(lote().length,2,'o Atualizar relê o status da página');
 e.cell('PO-029-1','Status').querySelector('[data-pv-status]').click();await settle();
 assert.deepEqual(grupos(),['Status na plataforma','Envio','Situação']);
 assert.match(e.panel().textContent,/A Logística não acompanha este pedido/);
 // Venda ainda sem número do sistema: nenhuma rota do DaVinci é chamada; o painel mostra o que o ERP leu.
 const antes=e.f.calls.length;
 e.cell('2611SEMNUMERO','Status').querySelector('[data-pv-status]').click();await settle();
 assert.equal(e.f.calls.length,antes);assert.equal(e.panel().querySelector('.pv-campo .pv-valor').textContent,'Não pago');
 // A rota do painel fora do ar: avisa, sem derrubar a lista.
 e.f.casoResp=[503,{}];
 e.cell('2000019863142634','Status').querySelector('[data-pv-status]').click();await settle();
 assert.equal(e.panel().querySelector('.pv-painel-corpo').textContent,'Não foi possível ler agora.');
 // O Excel não leva a coluna (ela é só da tela).
 d.querySelector('[data-pv-painel-fechar]').click();
 d.querySelector('[data-pv-excel]').click();await settle();
 assert.equal(e.calls('/api/erp-local/store-sales/excel').at(-1).body.colunas.includes('status'),false);
});
test('09/12: Localização is a Layout column of its own (off at first, after Envio, with the tip that says where the text comes from): the same reading of Status, the whole text in the tip, "—" where there is none; it reads the DaVinci even with Status and Envio off; no "Filtrar"; the Excel never takes it',async()=>{
 const e=await setup(),d=e.d,lote=()=>e.calls('/api/pedidos-venda/logistica');
 assert.equal(e.headers().includes('Localização'),false,'começa desmarcada');
 // No Layout: a linha depois do Status (M-786: no grupo Logística), desmarcada, com a dica e sem "Filtrar".
 const caixa=e.menu('layout'),linhas=[...caixa.querySelectorAll('[data-pv-layout-row]')].map(r=>r.dataset.pvLayoutRow);
 assert.deepEqual(linhas.slice(linhas.indexOf('status'),linhas.indexOf('status')+4),['status','localizacao','previsao_entrega','logistica']);
 const linha=caixa.querySelector('[data-pv-layout-row="localizacao"]');
 assert.equal(linha.querySelector('label').textContent,'Localização');assert.equal(linha.querySelector('[data-pv-column]').checked,false);
 assert.equal(linha.querySelector('label').title,'Onde o envio está: o último movimento dos Correios ou, sem Correios, a situação do envio na plataforma (não o local físico)');
 assert.equal(linha.querySelector('[data-pv-layout-filter]'),null);
 // Marcada: a coluna entra depois do Status (M-786: no grupo Logística), com a largura pedida, sem ler nada de novo (é a leitura do Status).
 const antes=lote().length,listas=e.lists().length;
 e.columns(['localizacao']);await settle();
 const titulos=e.headers();assert.deepEqual(titulos.slice(titulos.indexOf('Status'),titulos.indexOf('Status')+3),['Status','Localização','Prev. entrega']);
 assert.equal(lote().length,antes);assert.equal(e.lists().length,listas);
 assert.match(realCss,/\.pv-grid \.pv-col-localizacao\{width:220px\}/);
 const longa='Objeto em transferência — de Unidade de Tratamento, CAJAMAR/SP para Unidade de Distribuição, SAO PAULO/SP';
 const cel=n=>e.cell(n,'Localização');
 assert.equal(cel('2000016301250687').textContent,longa);assert.equal(cel('2000016301250687').title,longa,'o texto inteiro na dica');
 assert.equal(cel('2000016301250687').querySelector('button'),null,'só texto: não abre painel');
 assert.equal(cel('2000019863142634').textContent,'Etiqueta impressa');
 // Caso sem localização, pedido sem caso e venda sem número: "—", sem dica.
 for(const n of ['261130KQCTTCRB','PO-029-1','2611SEMNUMERO']){assert.equal(cel(n).textContent,'—',n);assert.equal(cel(n).hasAttribute('title'),false,n);}
 // Desvinculada do Status: com Status e Envio desmarcados ela continua, e o Atualizar relê o DaVinci por ela.
 e.change(d.querySelector('[data-pv-column="status"]'),false);e.change(d.querySelector('[data-pv-column="envio"]'),false);await settle();
 assert.equal(e.headers().includes('Status'),false);assert.equal(e.headers().includes('Envio'),false);assert.equal(cel('2000019863142634').textContent,'Etiqueta impressa');
 e.f.logistica['311214']={status:'Pago | Enviado',localizacao:'Saiu para entrega — RECIFE/PE'};
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.equal(lote().length,antes+1,'a Localização sozinha também lê');assert.equal(cel('2000019863142634').textContent,'Saiu para entrega — RECIFE/PE');
 // Desmarcada com as outras duas: nada é lido.
 e.columns([]);e.change(d.querySelector('[data-pv-column="localizacao"]'),false);await settle();
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.equal(lote().length,antes+1);assert.equal(e.headers().includes('Localização'),false);
 // O Excel não leva a coluna (ela é só da tela), nem marcada.
 e.columns(['localizacao']);await settle();assert.equal(e.headers().includes('Localização'),true);
 d.querySelector('[data-pv-excel]').click();await settle();
 assert.equal(e.calls('/api/erp-local/store-sales/excel').at(-1).body.colunas.includes('localizacao'),false);
});
test('01/12: with an API that does not have the Status route yet, the column shows the account status as plain text (nothing to open) and the list works as before',async()=>{
 const e=await setup({logisticaErro:true}),d=e.d;
 assert.equal(e.calls('/api/pedidos-venda/logistica').length,1);
 assert.equal(e.cell('2000019863142634','Status').textContent,'Pronto para envio');assert.equal(d.querySelector('[data-pv-status]'),null);
 assert.equal(e.cell('PO-029-1','Status').textContent,'—');assert.equal(d.querySelector('.lst-erro'),null);assert.equal(e.notice(),'');
 // Com a coluna desmarcada no Layout, nada é lido.
 // (02/12: a coluna Envio vem da mesma leitura; as duas desmarcadas é que param de ler.)
 e.columns([]);e.change(d.querySelector('[data-pv-column="status"]'),false);e.change(d.querySelector('[data-pv-column="envio"]'),false);await settle();
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.equal(e.calls('/api/pedidos-venda/logistica').length,1);assert.equal(e.headers().includes('Status'),false);
});
test('03/12: the Logística filter left the bar for the Layout ("Filtrar" of the Logística column) with the same checkboxes, counts, note and rule: ticking lists those orders in any situation, with the column on or off (the other filters stay; Situação loses its mark and says why); touching Situação or Limpar turns it off; Atualizar reads the groups again; with the read down, it says so and Limpar still works',async()=>{
 const e=await setup(),d=e.d;
 const botao=k=>d.querySelector(`[data-pv-menu="${k}"]`),caixa=k=>e.option('data-pv-lvalue','logistica',k),lidas=()=>e.calls('/api/pedidos-venda/logistica/urgentes');
 const link=()=>d.querySelector('[data-pv-layout-filter="logistica"]'),layoutLigado=()=>botao('layout').classList.contains('is-filtered');
 const naTela=()=>[...d.querySelectorAll('tr[data-pv-row]')].map(tr=>tr.dataset.pvRow.split('|').pop());
 const abre=k=>{if(!d.querySelector(`[data-pv-menu-box="${k}"]`))botao(k).click();return d.querySelector(`[data-pv-menu-box="${k}"]`);};
 assert.deepEqual(lidas().map(c=>[c.method,c.credentials]),[['GET','same-origin']]);
 // A barra sem a Logística; nada de fileira acima da lista.
 assert.deepEqual(e.bar(),['Plataforma','Contas','Equipes','Situação (1)','Corte','Etiqueta','Data','Layout','Excel','Atualizar']);
 assert.equal(botao('logistica'),null);
 assert.equal(d.querySelector('[data-pv-urgentes]'),null);assert.equal(d.getElementById('pv-bar').nextElementSibling.classList.contains('pv-split'),true);
 // No Layout: a linha Monitorar (M-786: era "Logística"), desmarcada, com a explicação na dica e o "Filtrar".
 const linha=e.menu('layout').querySelector('[data-pv-layout-row="logistica"]');
 assert.equal(linha.querySelector('label').textContent,'Monitorar');assert.equal(linha.querySelector('[data-pv-column]').checked,false);
 assert.equal(linha.querySelector('label').title,'Pedidos que a Logística destaca: problemas, sem regra, divergência, Correios parados e monitorar');
 assert.equal(link().textContent,'Filtrar');assert.equal(link().classList.contains('is-on'),false);assert.equal(layoutLigado(),false);
 // O "Filtrar": Marcar todas · Limpar, uma caixinha por grupo com a contagem (a explicação na dica; o grave em vermelho) e a nota.
 const box=e.filter('logistica');
 assert.deepEqual([...box.querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 assert.deepEqual([...box.querySelectorAll('.p2-layout-values label')].map(l=>[l.textContent,l.querySelector('input').checked,l.classList.contains('pv-log-grave')]),
  [['Problemas sem chamado (1)',false,true],['Problemas (2)',false,false],['Sem regra (0)',false,false],['Divergência (1)',false,false],['Correios parados (1)',false,false],['Monitorar (1)',false,false]]);
 assert.match(box.querySelector('label').title,/ninguém está olhando/);assert.equal(e.css(box.querySelector('label.pv-log-grave')).color,'rgb(190, 18, 60)');
 assert.equal(e.css(box.querySelectorAll('.p2-layout-values label')[1]).color===e.css(box.querySelector('label.pv-log-grave')).color,false,'só o grave em vermelho');
 assert.equal(box.querySelector('.pv-log-nota').textContent,'Os marcados aparecem em qualquer situação.');assert.doesNotMatch(box.textContent,/Bling/);
 // Sem nada marcado, a lista é a de sempre (Situação = Em aberto) e não manda números.
 assert.deepEqual(e.last().situacoes,[6]);assert.equal('numeros' in e.last(),false);assert.equal(naTela().length,5);
 // Marcar: só os pedidos do grupo, em QUALQUER situação (sem o filtro Situação), da 1ª página; a caixa segue aberta.
 d.querySelector('[data-pv-page="1"]').click();await settle();assert.equal(e.last().offset,50);
 e.filter('logistica');e.change(caixa('problemas'),true);await settle();
 assert.deepEqual(e.last().numeros,['303455','310854']);assert.equal('situacoes' in e.last(),false);assert.equal(e.last().offset,0);
 assert.deepEqual(naTela(),['2000016301250687','PO-029-1']);
 assert.equal(link().textContent,'Filtro ligado');assert.ok(link().classList.contains('is-on'));assert.ok(layoutLigado(),'o Layout acende, como nos outros filtros dele');
 assert.ok(d.querySelector('[data-pv-layout-box="logistica"]'),'a caixa não fecha ao marcar');assert.equal(caixa('problemas').checked,true);
 assert.equal(e.headers().includes('Logística'),false,'o filtro vale com a coluna desmarcada');
 assert.equal(lidas().length,1,'marcar não lê os grupos de novo');
 // A Situação fica sem efeito: perde o destaque e a contagem, e diz por quê (no botão e no menu dela).
 assert.equal(botao('situacao').textContent.trim(),'Situação');assert.equal(botao('situacao').classList.contains('is-filtered'),false);assert.match(botao('situacao').title,/filtro Logística ligado \(no Layout\).*em qualquer situação/);
 // Duas marcadas: os pedidos dos dois grupos, sem repetir.
 e.change(caixa('correios_parado'),true);await settle();
 assert.deepEqual(e.last().numeros,['303455','310854']);
 e.change(caixa('divergencia'),true);await settle();
 assert.deepEqual(e.last().numeros,['303455','310854','311299']);assert.deepEqual(naTela(),['2000016301250687','261130KQCTTCRB','PO-029-1']);
 // Desmarcar um: sai.
 e.change(caixa('divergencia'),false);await settle();
 assert.deepEqual(e.last().numeros,['303455','310854']);
 e.change(caixa('divergencia'),true);await settle();
 // Os outros filtros da barra seguem valendo junto.
 e.menu('plataforma');e.change(e.option('data-pv-option','plataforma','ml'),true);await settle();
 assert.deepEqual([e.last().plataformas,e.last().numeros],[['ml'],['303455','310854','311299']]);
 e.change(e.option('data-pv-option','plataforma','ml'),false);await settle();
 // A coluna ligada não muda o filtro.
 e.columns(['logistica']);await settle();
 assert.deepEqual(e.last().numeros,['303455','310854','311299']);assert.ok(e.headers().includes('Monitorar'));
 // Limpar desmarca tudo e a Situação volta a valer; Marcar todas é filtro (os pedidos de todos os grupos).
 e.filter('logistica').querySelector('[data-pv-lnone="logistica"]').click();await settle();
 assert.equal('numeros' in e.last(),false);assert.deepEqual(e.last().situacoes,[6]);assert.equal(link().textContent,'Filtrar');assert.equal(layoutLigado(),false);
 assert.equal(botao('situacao').textContent.trim(),'Situação (1)');assert.equal(naTela().length,5);
 e.filter('logistica').querySelector('[data-pv-lall="logistica"]').click();await settle();
 assert.deepEqual(e.last().numeros,['303455','310854','311214','311299']);assert.equal(e.filter('logistica').querySelectorAll('input:checked').length,6);assert.equal(link().textContent,'Filtro ligado');
 // Mexer no filtro Situação desliga a Logística: a pessoa voltou a filtrar por situação.
 const sit=abre('situacao');assert.match(sit.querySelector('.pv-log-nota').textContent,/Mexer aqui desliga o filtro Logística/);
 e.change(e.option('data-pv-option','situacao','21'),true);await settle();
 assert.equal('numeros' in e.last(),false);assert.deepEqual([...e.last().situacoes].sort((a,b)=>a-b),[6,21]);assert.equal(botao('situacao').textContent.trim(),'Situação (2)');
 assert.equal(d.querySelector('[data-pv-menu-box="situacao"] .pv-log-nota'),null);
 assert.equal(e.filter('logistica').querySelectorAll('input:checked').length,0);assert.equal(link().textContent,'Filtrar');
 // O "Marcar todas"/"Limpar" da Situação também desliga.
 e.filter('logistica');e.change(caixa('problemas'),true);await settle();assert.equal(link().textContent,'Filtro ligado');
 abre('situacao').querySelector('[data-pv-none="situacao"]').click();await settle();
 assert.equal('numeros' in e.last(),false);assert.equal(e.filter('logistica').querySelectorAll('input:checked').length,0);
 abre('situacao').querySelector('[data-pv-none="situacao"]').click();await settle();
 abre('situacao');e.change(e.option('data-pv-option','situacao','6'),true);await settle();assert.deepEqual(e.last().situacoes,[6]);
 // O Atualizar relê os grupos; com caixinha marcada, a lista acompanha os números novos. O Excel leva os mesmos.
 e.filter('logistica');e.change(caixa('problemas'),true);await settle();
 e.f.urgentes.grupos[1]={...e.f.urgentes.grupos[1],pedidos:1,numeros:['310854']};
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.equal(lidas().length,2,'o Atualizar relê os grupos uma vez');assert.equal(e.filter('logistica').querySelectorAll('.p2-layout-values label')[1].textContent,'Problemas (1)');
 assert.deepEqual(e.last().numeros,['310854']);assert.deepEqual(naTela(),['2000016301250687']);
 d.querySelector('[data-pv-excel]').click();await settle();
 const x=e.calls('/api/erp-local/store-sales/excel').at(-1).body;assert.deepEqual(x.numeros,['310854']);assert.equal('situacoes' in x,false);assert.equal(x.colunas.includes('logistica'),false,'a coluna é só da tela');
 // O grupo marcado zerou: a lista diz que não há nenhum (não volta a mostrar tudo).
 e.f.urgentes.grupos[1]={...e.f.urgentes.grupos[1],pedidos:0,numeros:[]};
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.deepEqual(e.last().numeros,[]);assert.match(d.querySelector('tr.pv-vazio').textContent,/Nenhum pedido com estes filtros/);
 // A rota fora do ar com caixinha marcada: a lista não finge que está sem filtro; avisa, com "Tentar de novo".
 const listas=e.lists().length;
 e.f.urgentesErro=true;
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.match(d.querySelector('.lst-erro').textContent,/Não foi possível ler os pedidos da Logística agora\. Tentar de novo/);assert.equal(e.lists().length,listas);
 assert.equal(e.filter('logistica').querySelector('.p2-layout-values').textContent,'Não foi possível ler agora.');
 assert.equal(link().textContent,'Filtro ligado','o filtro marcado continua à vista');assert.ok(layoutLigado());
 e.f.urgentesErro=false;e.f.urgentes.grupos[1]={...e.f.urgentes.grupos[1],pedidos:1,numeros:['310854']};
 d.querySelector('[data-pv-retry]').click();await settle();await settle();
 assert.equal(d.querySelector('.lst-erro'),null);assert.deepEqual(e.last().numeros,['310854']);
 assert.equal(caixa('problemas'),null,'o clique fora fechou o Layout');assert.equal(e.filter('logistica').querySelector('[value="problemas"]').checked,true);assert.equal(link().textContent,'Filtro ligado');
 // Fora do ar de novo: o Marcar todas da caixa não mexe (não há grupos lidos: o filtro e o aviso seguem); o
 // Excel não sai vazio (avisa); o Limpar ainda desliga o filtro e a lista volta a ser a de sempre.
 e.f.urgentesErro=true;
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.match(d.querySelector('.lst-erro').textContent,/Logística/);
 const antes=e.lists().length;
 e.filter('logistica').querySelector('[data-pv-lall="logistica"]').click();await settle();await settle();
 assert.equal(link().textContent,'Filtro ligado');assert.ok(layoutLigado());assert.match(d.querySelector('.lst-erro').textContent,/Não foi possível ler os pedidos da Logística agora/);assert.equal(e.lists().length,antes,'a lista de sempre não volta');
 const planilhas=e.calls('/api/erp-local/store-sales/excel').length;
 d.querySelector('[data-pv-excel]').click();await settle();await settle();
 assert.equal(e.calls('/api/erp-local/store-sales/excel').length,planilhas,'sem a leitura, a planilha não sai vazia');assert.equal(e.notice(),'Não foi possível ler os pedidos da Logística agora.');
 // Com pedidos marcados a planilha sai mesmo sem a leitura: o ERP usa só os marcados e os filtros não contam.
 e.change(d.querySelector('tr[data-pv-row] [data-pv-pick]'),true);await settle();
 d.querySelector('[data-pv-excel]').click();await settle();await settle();
 assert.equal(e.calls('/api/erp-local/store-sales/excel').length,planilhas+1,'os marcados saem');assert.equal(e.calls('/api/erp-local/store-sales/excel').at(-1).body.marcados.length,1);
 d.querySelector('[data-pv-picks-clear]').click();await settle();
 e.filter('logistica').querySelector('[data-pv-lnone="logistica"]').click();await settle();await settle();
 assert.equal(d.querySelector('.lst-erro'),null);assert.equal('numeros' in e.last(),false);assert.deepEqual(e.last().situacoes,[6]);assert.equal(link().textContent,'Filtrar');assert.equal(layoutLigado(),false);
});
// M-786 (11/12/2026): a coluna passou a se chamar "Monitorar" e a célula diz só "Atenção" (em vermelho se algum grupo
// é grave); os grupos, com as explicações, ficam na dica.
test('03/12 (M-786): the Monitorar column (the old Logística; off by default, last of the Logística group, 96px) says only "Atenção" when the order is in any Logística group, red when one of them is grave, with the groups and their explanations in the tip; the order without the system number is found by the marketplace one; an order in none shows "—"; Atualizar follows the new groups; without the read it shows "—" and says why; the Excel never takes it',async()=>{
 const e=await setup(),d=e.d;
 assert.equal(e.headers().includes('Monitorar'),false,'começa desmarcada');assert.equal(e.headers().includes('Logística'),false);
 e.columns(['logistica']);await settle();
 assert.deepEqual(e.headers(),['','Pedido marketplace','Data','Cliente','Plataforma','Conta','Situação','Total (R$)','Status','Prev. entrega','Monitorar','Envio','Imprimir','Devolução','Reembolso']);
 assert.equal(e.css(d.querySelector('table.pv-grid col.pv-col-logistica')).width,'96px');
 assert.equal(d.querySelector('table.pv-grid').style.getPropertyValue('--pv-outras'),`${1596+96}px`,'com a Monitorar à vista o Status conta com ela');
 assert.equal(d.querySelector('table.pv-grid').style.minWidth,`${1746+96}px`);
 assert.equal(JSON.parse(e.w.localStorage.getItem('erp.pedidos2.colunas')).logistica,true,'a escolha fica neste navegador');
 assert.equal(e.calls('/api/pedidos-venda/logistica/urgentes').length,1,'a mesma leitura do filtro; ligar a coluna não lê de novo');
 const cel=n=>e.cell(n,'Monitorar'),grupos=n=>cel(n).dataset.pvMonitorar.split(' '),grave=n=>cel(n).querySelector('.pv-linha').classList.contains('pv-log-grave');
 // Em três grupos, um deles grave: "Atenção" em vermelho; a dica lista os três, um por linha, na ordem do filtro.
 assert.equal(cel('2000016301250687').textContent,'Atenção');assert.equal(grave('2000016301250687'),true);
 assert.equal(e.css(cel('2000016301250687').querySelector('.pv-linha')).color,'rgb(190, 18, 60)');
 assert.deepEqual(grupos('2000016301250687'),['problemas_sem_chamado','problemas','correios_parado']);
 assert.equal(cel('2000016301250687').title,'Problemas sem chamado: Situação "Problemas" e nenhum chamado aberto: ninguém está olhando.\nProblemas: Todos os pedidos na situação "Problemas".\nCorreios parados: Sem movimento nos Correios há mais de 3 dias e ainda sem entrega.');
 // Num grupo só, sem grave: "Atenção" na cor de sempre.
 for(const [n,g] of [['261130KQCTTCRB','divergencia'],['PO-029-1','problemas'],['2000019863142634','monitorar']]){assert.equal(cel(n).textContent,'Atenção');assert.deepEqual(grupos(n),[g]);assert.equal(grave(n),false);assert.notEqual(e.css(cel(n).querySelector('.pv-linha')).color,'rgb(190, 18, 60)');}
 assert.equal(cel('261130KQCTTCRB').title,'Divergência: A plataforma e o rastreio dizem coisas diferentes.');
 assert.equal(cel('2611SEMNUMERO').textContent,'—');assert.equal(cel('2611SEMNUMERO').title,'');
 // Mesmo com a coluna à vista, sem nada marcado no "Filtrar" a lista é a de sempre.
 assert.deepEqual(e.last().situacoes,[6]);assert.equal('numeros' in e.last(),false);
 // O Excel não leva a coluna (como Status e Envio).
 d.querySelector('[data-pv-excel]').click();await settle();
 assert.equal(e.calls('/api/erp-local/store-sales/excel').at(-1).body.colunas.includes('logistica'),false);
 // O Atualizar traz os grupos novos e a célula acompanha; o caso sem número do sistema vem pelo do marketplace.
 e.f.urgentes.grupos[3]={...e.f.urgentes.grupos[3],pedidos:0,numeros:[]};
 e.f.urgentes.grupos[2]={...e.f.urgentes.grupos[2],pedidos:1,numeros:['311299']};
 e.f.urgentes.grupos[5]={...e.f.urgentes.grupos[5],pedidos:2,numeros:['2611SEMNUMERO','311214']};
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.deepEqual(grupos('261130KQCTTCRB'),['sem_regra']);
 assert.deepEqual([cel('2611SEMNUMERO').textContent,grupos('2611SEMNUMERO')],['Atenção',['monitorar']]);
 // O mesmo pedido com dois casos (um pelo número do sistema, outro pelo do marketplace): a célula junta os
 // grupos dos dois, na ordem do filtro (a lista do ERP aceita os dois números).
 e.f.urgentes.grupos[0]={...e.f.urgentes.grupos[0],pedidos:2,numeros:['261130KQCTTCRB','310854']};
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.deepEqual([grupos('261130KQCTTCRB'),grave('261130KQCTTCRB')],[['problemas_sem_chamado','sem_regra'],true]);
 // Sem a leitura (fora do ar): "—" com o motivo na dica; sem filtro marcado, a lista não reclama.
 e.f.urgentesErro=true;d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.equal(e.cell('2000016301250687','Monitorar').textContent,'—');assert.equal(e.cell('2000016301250687','Monitorar').title,'Não foi possível ler a Logística agora.');
 assert.equal(d.querySelector('.lst-erro'),null);
 // A leitura volta: a célula também.
 e.f.urgentesErro=false;d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.deepEqual([cel('2000016301250687').textContent,grupos('2000016301250687')],['Atenção',['problemas_sem_chamado','problemas','correios_parado']]);
 // Desmarcar no Layout tira a coluna.
 e.columns([]);e.change(d.querySelector('[data-pv-column="logistica"]'),false);await settle();
 assert.equal(e.headers().includes('Logística'),false);assert.equal(JSON.parse(e.w.localStorage.getItem('erp.pedidos2.colunas')).logistica,false);
});
test('01/12 (03/12): with an API that does not have the Logística route yet the Layout "Filtrar" of Logística says it could not read (Marcar todas turns nothing on), the column shows "—" and the list works as before; while the read is on its way it says Carregando…',async()=>{
 const e=await setup({urgentes:false}),d=e.d;
 assert.equal(e.calls('/api/pedidos-venda/logistica/urgentes').length,1);
 assert.deepEqual(e.bar(),['Plataforma','Contas','Equipes','Situação (1)','Corte','Etiqueta','Data','Layout','Excel','Atualizar']);
 assert.equal(d.querySelector('[data-pv-menu="logistica"]'),null);assert.equal(d.querySelector('.lst-erro'),null);assert.equal(e.notice(),'');
 assert.deepEqual(e.last().situacoes,[6]);assert.equal(d.querySelectorAll('tr[data-pv-row]').length,5);
 const box=e.filter('logistica');
 assert.equal(box.querySelector('.p2-layout-values').textContent,'Não foi possível ler agora.');assert.equal(box.querySelectorAll('.p2-layout-values input').length,0);
 const listas=e.lists().length;
 box.querySelector('[data-pv-lall="logistica"]').click();await settle();
 assert.equal(e.lists().length,listas,'nada mudou na lista');assert.equal(d.querySelector('[data-pv-layout-filter="logistica"]').textContent,'Filtrar');assert.equal(d.querySelector('.lst-erro'),null);
 e.columns(['logistica']);await settle();
 assert.equal(e.cell('261130KQCTTCRB','Monitorar').textContent,'—');assert.equal(e.cell('261130KQCTTCRB','Monitorar').title,'Não foi possível ler a Logística agora.');
 // A leitura a caminho: "Carregando…"; quando chega, as caixinhas.
 const h=await setup({hold:['/api/pedidos-venda/logistica/urgentes']});
 assert.equal(h.filter('logistica').querySelector('.p2-layout-values').textContent,'Carregando…');
 h.f.release('/api/pedidos-venda/logistica/urgentes');await settle();await settle();
 assert.equal(h.filter('logistica').querySelectorAll('.p2-layout-values input').length,6);
});
test('01/12: Pedidos 2 draws at once and asks for its list together with the state, once; the table fills when the list comes, with or without the state yet, and the state takes over when it arrives',async()=>{
 // O estado demora: a barra e a tabela já estão na tela e a lista (pedida junto, com Em aberto) enche a tabela sem ele.
 const e=await setup({hold:['/api/erp-local/state']}),d=e.d;
 assert.deepEqual(e.f.calls.slice(0,2).map(c=>c.path),['/api/erp-local/state','/api/erp-local/store-sales/lista']);
 assert.deepEqual(e.lists().map(c=>c.body),[{situacoes:[6],offset:0,limit:50}]);
 assert.ok(d.body.classList.contains('embedded'));assert.equal(d.body.dataset.screen,'orders');assert.equal(d.body.dataset.ordersView,'store');
 // M-693/M-696 (10/12/2026): o título "Pedidos" e o Reembolso (96px) depois do Total.
 assert.equal(d.querySelector('header h1').textContent,'Pedidos');assert.ok(d.getElementById('pv-bar'));
 assert.equal(d.querySelectorAll('tr[data-pv-row]').length,5,'a lista aparece sem esperar o estado');
 assert.deepEqual(e.headers(),M786_VISTAS_TITULOS);
 assert.equal(d.querySelector('table.pv-grid').style.minWidth,'1746px');
 assert.equal(d.querySelector('table.pv-grid').style.getPropertyValue('--pv-outras'),'1596px','as outras colunas padrão, fora o Status');
 assert.equal(e.cell('261130KQCTTCRB','Situação').textContent,'Em aberto','os nomes das situações vêm com a lista');
 assert.equal(e.cell('2000016301250687','Status').textContent,'Pago | Enviado');assert.equal(e.calls('/api/pedidos-venda/logistica').length,1);
 assert.equal(e.notice(),'');
 // Dá para usar antes do estado: o filtro pede a lista de novo e o painel abre.
 e.menu('plataforma');e.change(e.option('data-pv-option','plataforma','ml'),true);await settle();
 assert.deepEqual(e.last().plataformas,['ml']);assert.equal(e.lists().length,2);
 e.change(e.option('data-pv-option','plataforma','ml'),false);await settle();assert.equal(e.lists().length,3);
 // O estado chega: o desenho de sempre assume com a mesma lista, sem pedir de novo nem reler o status.
 e.f.release('/api/erp-local/state');await settle();
 assert.equal(d.querySelectorAll('tr[data-pv-row]').length,5);assert.equal(e.lists().length,3,'a lista não é pedida de novo');
 assert.equal(e.calls('/api/pedidos-venda/logistica').length,1,'nem o status');
 assert.equal(e.calls('/api/pedidos-venda/logistica/urgentes').length,1);assert.equal(d.querySelector('[data-pv-menu="logistica"]'),null,'a Logística está no Layout, não na barra');
 assert.deepEqual([...e.filter('logistica').querySelectorAll('[data-pv-lvalue="logistica"]')].map(i=>i.value),e.f.urgentes.grupos.map(g=>g.chave),'os grupos lidos chegam à tela (no Layout)');
 d.querySelector('[data-pv-menu="layout"]').click();await settle();
 // O Atualizar seguinte relê a lista normalmente.
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.equal(e.lists().length,4);
 // A lista demora mais que tudo: a tabela abre dizendo "Carregando os pedidos…" e enche quando ela chega, uma vez só.
 const g=await setup({hold:['/api/erp-local/store-sales/lista','/api/erp-local/state']});
 assert.equal(g.lists().length,1);assert.ok(g.d.getElementById('pv-bar'));assert.match(g.d.querySelector('tr.pv-vazio').textContent,/Carregando os pedidos/);
 g.f.release('/api/erp-local/state');await settle();
 assert.match(g.d.querySelector('tr.pv-vazio').textContent,/Carregando os pedidos/);assert.equal(g.lists().length,1);
 g.f.release('/api/erp-local/store-sales/lista');await settle();
 assert.equal(g.d.querySelectorAll('tr[data-pv-row]').length,5);assert.equal(g.lists().length,1);
});
test('M-176: the ERP opened alone — in modo consulta the same list (its strip stays); outside it the Pedidos próprios tab stays for the local operation',async()=>{
 let e=await setup({address:'http://127.0.0.1:8765/erp#orders'}),d=e.d;
 assert.ok(!d.body.classList.contains('embedded'));assert.equal(d.body.dataset.ordersView,'store');
 assert.ok(d.querySelector('#pv-bar'));assert.equal(d.querySelector('main .reference-tabs'),null);
 assert.notEqual(e.css(d.getElementById('environment')).display,'none','a faixa do modo fica no ERP aberto sozinho');
 assert.equal(e.css(d.getElementById('action-rail')).display,'none');assert.notEqual(e.css(d.querySelector('.sidebar')).display,'none');
 e=await setup({address:'http://127.0.0.1:8765/#orders',consulta:false});d=e.d;
 d.querySelector('nav [data-page=orders]').click();
 assert.equal(d.body.dataset.ordersView,'own');assert.deepEqual([...d.querySelectorAll('[data-sales-view]')].map(b=>b.textContent),['Pedidos próprios','Lidos das contas']);
 assert.equal(e.lists().length,0,'os Pedidos próprios não pedem a lista das contas');
 d.querySelector('[data-sales-view=store]').click();await settle();
 // M-792: a porta da tela abre na subaba de entrada: sem o Gerente (o ERP sozinho), a 1ª que a pessoa vê, pulando a Devolução (M-794: a Logística; M-868: a entrada não muda).
 assert.deepEqual([...d.querySelectorAll('[data-pv-subaba]')].map(b=>`${b.textContent}${b.classList.contains('active')?'*':''}`),['Devolução','Logística*','Manutenção','Pedidos','Reembolsos']);
 assert.equal(e.lists().length,0);
 d.querySelector('[data-pv-subaba=pedidos]').click();await settle();
 assert.equal(d.body.dataset.ordersView,'store');assert.ok(d.querySelector('#pv-bar'));assert.equal(e.lists().length,1);
 assert.ok(d.querySelector('main .reference-tabs'),'fora do modo consulta as abas continuam em cima da lista');
});

test('M-177: with a filter that needs DaVinci on, Atualizar reads the list again (the same products do not ask the rules again); DaVinci down shows why with Tentar de novo',async()=>{
 const e=await setup(),d=e.d;
 e.filter('centro_custo');await settle();
 e.change(e.option('data-pv-lvalue','centro_custo','Mala'),false);await settle();
 const lists=e.lists().length,regras=e.calls('/api/produto-regras/lista').length;
 assert.ok(e.last().listas_skus.centro_custo.length>0);
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.equal(e.lists().length,lists+1,'o Atualizar relê a lista com o filtro');
 assert.equal(e.calls('/api/produto-regras/lista').length,regras,'mesmos produtos: as regras não são pedidas de novo');
 assert.deepEqual(e.last().listas_skus.centro_custo,e.lists()[lists-1].body.listas_skus.centro_custo);
 // Produtos mudaram e o DaVinci não responde: a lista avisa e não sai sem o filtro.
 e.f.regrasErro=true;e.f.state.products.push({sku:'novo.sku',name:'Novo',kind:'simple',components:[],balances:[],details:{status:'active'}});
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.equal(e.lists().length,lists+1,'sem as regras, não pede a lista sem o filtro');
 assert.match(d.querySelector('.lst-erro').textContent,/Não foi possível ler o centro de custo e as condições agora\. Tentar de novo/);
 e.f.regrasErro=false;d.querySelector('[data-pv-retry]').click();await settle();await settle();
 assert.equal(d.querySelector('.lst-erro'),null);assert.equal(e.lists().length,lists+2);
 // Chamado com o DaVinci fora: o filtro avisa e a lista também.
 e.f.chamadosErro=true;e.filter('chamado');await settle();await settle();
 assert.match(d.querySelector('[data-pv-layout-box="chamado"]').textContent,/Não foi possível ler agora\./);
 e.change(e.option('data-pv-lvalue','chamado','resolvido'),false);await settle();
 assert.match(d.querySelector('.lst-erro').textContent,/Não foi possível ler os chamados agora\./);
});

test('02/12: the "Envio" column says how each order ships: what the platform said, or the account registration (grey, said in the hint); Flex in bold; nothing known stays "—"; it comes in the same batch read of Status',async()=>{
 const e=await setup(),d=e.d,cel=n=>e.cell(n,'Envio');
 assert.equal(e.css(d.querySelector('table.pv-grid col.pv-col-envio')).width,'104px');
 assert.equal(e.headers()[e.headers().indexOf('Prev. entrega')+1],'Envio');
 // O que a plataforma disse: o modo e, na dica, o dado dela.
 assert.equal(cel('2000019863142634').textContent,'Flex');assert.ok(cel('2000019863142634').classList.contains('is-flex'));assert.equal(e.css(cel('2000019863142634')).fontWeight,'600');
 assert.equal(cel('2000019863142634').querySelector('button[data-pv-envio]').title,'Flex: a plataforma informa "self_service" — clique para ver o envio, o status e o chamado');
 assert.equal(cel('2000016301250687').textContent,'Agência');assert.equal(cel('2000016301250687').classList.contains('is-flex'),false);
 assert.equal(cel('261130KQCTTCRB').textContent,'Correios');assert.equal(cel('261130KQCTTCRB').querySelector('button').title,'Correios: a plataforma informa "90006 · Correios" — clique para ver o envio, o status e o chamado');
 // Do cadastro da conta (a plataforma não diz): em cinza, e a dica diz de onde veio.
 assert.equal(cel('PO-029-1').textContent,'Agência');assert.ok(cel('PO-029-1').classList.contains('is-cadastro'));assert.equal(e.css(cel('PO-029-1')).color,'rgb(100, 116, 139)');
 assert.equal(cel('PO-029-1').querySelector('button').title,'Agência: pelo cadastro da conta (a plataforma não informa o envio deste pedido) — clique para ver o envio, o status e o chamado');assert.equal(e.css(cel('PO-029-1').querySelector('button')).cursor,'pointer');
 // Sem número do sistema não há o que ler: "—", sem botão. 03/12/2026: onde há envio, a célula é o botão que abre o painel.
 assert.equal(cel('2611SEMNUMERO').textContent,'—');assert.equal(cel('2611SEMNUMERO').querySelector('button'),null);
 assert.equal(e.calls('/api/pedidos-venda/logistica').length,1,'uma leitura só para Status e Envio');
 // Só o Envio à vista (Status desmarcado): a leitura continua.
 const s=await setup({hold:['/api/pedidos-venda/logistica']});
 s.d.querySelector('[data-pv-menu="layout"]').click();s.change(s.d.querySelector('[data-pv-column="status"]'),false);
 s.f.release('/api/pedidos-venda/logistica');await settle();await settle();
 assert.equal(s.headers().includes('Status'),false);assert.equal(s.cell('2000019863142634','Envio').textContent,'Flex');
 // A API de antes (sem `envios` na resposta): a coluna fica "—" e o Status segue.
 const v=await setup({envios:false});
 assert.equal(v.cell('2000019863142634','Envio').textContent,'—');assert.equal(v.cell('2000016301250687','Status').textContent,'Pago | Enviado');
});

test('03/12: clicking the Envio cell opens the side panel like the other cells: the kind of shipment and where it came from, then the Logística case (status, tracking, chamado); who does not see Flex never reads the Flex cases',async()=>{
 const e=await setup(),d=e.d,botao=n=>e.cell(n,'Envio').querySelector('button[data-pv-envio]');
 assert.equal(d.getElementById('pv-painel'),null);
 botao('2000019863142634').click();await settle();
 const p=d.getElementById('pv-painel');assert.ok(p);assert.equal(p.dataset.tipo,'envio');assert.equal(d.body.dataset.painelLateral,'envio');
 assert.match(p.querySelector('#pv-painel-titulo').textContent,/^Envio do pedido 2000019863142634/);
 const tipo=p.querySelector('[data-pv-envio-tipo]');assert.equal(tipo.querySelector('h3').textContent,'Tipo de envio');assert.equal(tipo.querySelector('strong').textContent,'Flex');
 assert.equal(tipo.querySelector('.pv-status-rodape').textContent,'A plataforma informa "self_service".');
 assert.equal(p.querySelector('.pv-raio'),null,'sem acesso ao Flex não há Raio-X');assert.equal(e.calls('/api/logistica').length,0);
 assert.equal(e.calls('/api/pedidos-venda/311214/logistica').length,1,'o caso da Logística, o mesmo do painel de Status');
 assert.equal(e.row('2000019863142634').dataset.pvOpen,'envio');assert.equal(e.css(botao('2000019863142634')).fontWeight,'600');
 // Pelo cadastro da conta: o painel diz de onde veio.
 botao('PO-029-1').click();await settle();
 assert.match(semSimbolo(d.querySelector('#pv-painel-titulo')),/^Envio do pedido PO-029-1/);assert.equal(d.querySelector('#pv-painel-titulo .pv-pedido-num').textContent,'PO-029-1');assert.ok(d.querySelector('#pv-painel-titulo .store-mark'));assert.equal(d.querySelector('[data-pv-envio-tipo] strong').textContent,'Agência');
 assert.equal(d.querySelector('[data-pv-envio-tipo] .pv-status-rodape').textContent,'Pelo cadastro da conta: a plataforma não informa o envio deste pedido.');
 assert.equal(e.row('2000019863142634').dataset.pvOpen,undefined);
 // Esc fecha e o foco volta para a célula.
 d.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));await settle();
 assert.equal(d.getElementById('pv-painel'),null);assert.equal(d.body.dataset.painelLateral,undefined);assert.equal(d.activeElement,botao('PO-029-1'));
});

test('02/12: the "Envio" filter lists every mode the groups read brings (Flex · Agência · Envio próprio · Correios); a marked mode lists its orders together with Situação and the other filters; Agência is "all but the others"; with Logística too, only the orders that pass both; the read of before (only the Flex orders) keeps the single Flex option',async()=>{
 // Sem nada do Envio na leitura (a API de antes do filtro): sem o botão.
 const sem=await setup();assert.equal(sem.d.querySelector('[data-pv-menu="envio"]'),null);
 const e=await setup({flex:true}),d=e.d;
 const botao=k=>d.querySelector(`[data-pv-menu="${k}"]`),caixa=(k,v)=>e.option('data-pv-option',k,v);
 const naTela=()=>[...d.querySelectorAll('tr[data-pv-row]')].map(tr=>tr.dataset.pvRow.split('|').pop()).sort();
 const abre=k=>{if(!d.querySelector(`[data-pv-menu-box="${k}"]`))botao(k).click();return d.querySelector(`[data-pv-menu-box="${k}"]`);};
 const marca=async(v,on)=>{abre('envio');e.change(caixa('envio',v),on);await settle();};
 assert.deepEqual(e.bar(),['Plataforma','Contas','Equipes','Situação (1)','Envio','Corte','Etiqueta','Data','Layout','Excel','Atualizar']);
 assert.match(botao('envio').title,/Flex, Agência, Envio próprio ou Correios/);
 assert.equal(e.calls('/api/pedidos-venda/logistica/urgentes').length,1,'a mesma leitura do filtro Logística');
 const box=abre('envio');
 assert.deepEqual([...box.querySelectorAll('.catalog-bar-options label')].map(l=>[l.textContent,l.querySelector('input').checked]),[['Flex',false],['Agência',false],['Envio próprio',false],['Correios',false]]);
 assert.match(box.querySelector('label').title,/mandou pelo Flex/);assert.match(box.querySelectorAll('label')[1].title,/Os demais pedidos/);
 assert.equal(box.querySelector('.pv-log-nota').textContent,'Vale junto com a Situação e os outros filtros.');assert.doesNotMatch(box.textContent,/Bling/);
 // Flex: os pedidos Flex, e a Situação continua valendo (e marcada).
 await marca('flex',true);
 assert.deepEqual(e.last().numeros,['310854','311214']);assert.deepEqual(e.last().situacoes,[6]);assert.equal('numeros_fora' in e.last(),false);
 assert.deepEqual(naTela(),['2000016301250687','2000019863142634']);
 assert.equal(botao('envio').textContent.trim(),'Envio (1)');assert.ok(botao('envio').classList.contains('is-filtered'));
 assert.equal(botao('situacao').textContent.trim(),'Situação (1)');assert.ok(d.querySelector('[data-pv-menu-box="envio"]'),'o menu não fecha ao marcar');
 assert.equal(e.calls('/api/pedidos-venda/logistica/urgentes').length,1,'marcar não lê de novo');
 // Flex e Correios: os pedidos dos dois modos.
 await marca('correios',true);
 assert.deepEqual(e.last().numeros,['310854','311214','311299']);assert.equal(botao('envio').textContent.trim(),'Envio (2)');
 // Mexer na Situação não desmarca o Envio.
 abre('situacao');e.change(caixa('situacao','21'),true);await settle();
 assert.deepEqual(e.last().numeros,['310854','311214','311299']);assert.deepEqual([...e.last().situacoes].sort((a,b)=>a-b),[6,21]);
 // Só a Agência: todos MENOS os pedidos dos outros modos (a lista não recebe os números da Agência).
 await marca('flex',false);await marca('correios',false);await marca('agencia',true);
 assert.equal('numeros' in e.last(),false);assert.deepEqual(e.last().numeros_fora,['310854','311214','311299']);
 assert.deepEqual(naTela(),['2611SEMNUMERO','PO-029-1']);
 // Agência e Flex: ficam de fora só os dos modos desmarcados.
 await marca('flex',true);
 assert.deepEqual(e.last().numeros_fora,['311299']);assert.deepEqual(naTela(),['2000016301250687','2000019863142634','2611SEMNUMERO','PO-029-1']);
 // Tudo marcado: nada fica de fora, é a lista sem o filtro.
 abre('envio').querySelector('[data-pv-all="envio"]').click();await settle();
 assert.equal('numeros' in e.last(),false);assert.equal('numeros_fora' in e.last(),false);assert.equal(botao('envio').textContent.trim(),'Envio (4)');
 // Com a Logística marcada junto (e, como sempre com ela, em qualquer situação): os pedidos dela que passam no Envio.
 abre('envio').querySelector('[data-pv-none="envio"]').click();await settle();await marca('flex',true);
 e.filter('logistica');e.change(e.option('data-pv-lvalue','logistica','problemas'),true);await settle();
 assert.deepEqual(e.last().numeros,['310854']);assert.equal('situacoes' in e.last(),false);assert.deepEqual(naTela(),['2000016301250687']);
 await marca('flex',false);await marca('agencia',true);
 assert.deepEqual(e.last().numeros,['303455']);assert.equal('numeros_fora' in e.last(),false);assert.deepEqual(naTela(),['PO-029-1']);
 // Limpar o Envio: ficam os da Logística; limpar a Logística: a lista de sempre.
 abre('envio').querySelector('[data-pv-none="envio"]').click();await settle();
 assert.deepEqual(e.last().numeros,['303455','310854']);assert.equal(botao('envio').textContent.trim(),'Envio');
 e.filter('logistica').querySelector('[data-pv-lnone="logistica"]').click();await settle();
 assert.equal('numeros' in e.last(),false);
 // A pessoa deixou de ver o Flex: a opção some, a marca dela sai com o Atualizar, e os pedidos Flex vêm em
 // `fora`, para a Agência não os mostrar.
 await marca('flex',true);await marca('agencia',true);assert.deepEqual(e.last().numeros_fora,['311299']);
 e.f.urgentes.envio={opcoes:e.f.urgentes.envio.opcoes.filter(o=>o.chave!=='flex'),fora:['310854','311214']};delete e.f.urgentes.flex;
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.deepEqual(e.last().numeros_fora,['310854','311214','311299']);assert.equal(botao('envio').textContent.trim(),'Envio (1)');
 assert.deepEqual([...abre('envio').querySelectorAll('.catalog-bar-options label')].map(l=>l.textContent),['Agência','Envio próprio','Correios']);
 // A leitura de antes (só os pedidos Flex): uma opção só, e marcar manda os números dela.
 const v=await setup({flex:'antiga'});
 v.d.querySelector('[data-pv-menu="envio"]').click();
 assert.deepEqual([...v.d.querySelectorAll('[data-pv-menu-box="envio"] .catalog-bar-options label')].map(l=>l.textContent),['Flex']);
 v.change(v.option('data-pv-option','envio','flex'),true);await settle();
 assert.deepEqual(v.last().numeros,['310854','311214']);
 // Nada do Envio na leitura depois (a rota voltou sem ele): o filtro marcado sai e o botão some.
 delete v.f.urgentes.flex;v.d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.equal('numeros' in v.last(),false);assert.equal(v.d.querySelector('[data-pv-menu="envio"]'),null);
});

test('02/12 tema: dentro do DaVinci o Pedidos 2 usa a cor da pessoa (Atualizar, aba ligada, filtro ligado) e acompanha a troca na engrenagem; nome desconhecido, sem cor ou fora do DaVinci fica o Azul de sempre',async()=>{
 // Fora do DaVinci (a janela é a de cima): nada no <html> e os azuis de sempre.
 const s=await setup();
 assert.equal(s.tema(),null);assert.equal(s.cor('--tema'),'rgb(37,99,235)');assert.equal(s.cor('--tema-sobre'),'#fff');assert.equal(s.cor('--accent'),'#285be7');
 // Dentro do DaVinci com o Rosa da pessoa: a tela já abre com ele.
 const e=await setup({tema:'rosa'});
 assert.equal(e.tema(),'rosa');assert.equal(e.cor('--tema'),'rgb(219,39,119)');assert.equal(e.cor('--tema-texto'),'rgb(219,39,119)');assert.equal(e.cor('--accent'),'rgb(219,39,119)');
 assert.ok(e.d.querySelector('[data-pv-refresh]').classList.contains('catalog-bar-primary'),'o Atualizar é o botão cheio');
 // As três coisas que ficavam azuis na tela: o botão cheio, o fio da aba ligada e a borda do filtro ligado.
 assert.ok(realCss.includes('.catalog-bar .catalog-bar-primary{background:var(--tema);border-color:var(--tema);color:var(--tema-sobre)}'));
 assert.ok(realCss.includes('.fx-subtabs button.active{background:none;color:rgb(15,23,41);border-bottom-color:var(--tema)}'));
 assert.ok(realCss.includes('.catalog-bar .catalog-bar-button.is-filtered{border-color:var(--tema-400)}'));
 // A pessoa troca a cor na engrenagem com a tela carregada: muda na hora, sem recarregar.
 const antes=e.lists().length;
 e.pai.setAttribute('data-tema','verde');await settle();
 assert.equal(e.tema(),'verde');assert.equal(e.cor('--tema'),'rgb(33,115,70)');
 e.pai.setAttribute('data-tema','amarelo');await settle();
 assert.equal(e.tema(),'amarelo');assert.deepEqual([e.cor('--tema'),e.cor('--tema-sobre'),e.cor('--tema-texto')],['rgb(250,204,21)','rgb(15,23,41)','rgb(161,98,7)'],'no Amarelo a letra em cima é preta e a letra solta é mais escura');
 e.pai.setAttribute('data-tema','azul');await settle();
 assert.equal(e.tema(),'azul');assert.equal(e.cor('--tema'),'rgb(37,99,235)');assert.equal(e.cor('--accent'),'#285be7');
 // Um nome que não é do DaVinci, ou o atributo tirado: volta ao Azul (sem o atributo).
 e.pai.setAttribute('data-tema','laranja" onload="x');await settle();assert.equal(e.tema(),null);
 e.pai.setAttribute('data-tema','roxo');await settle();assert.equal(e.tema(),'roxo');
 e.pai.removeAttribute('data-tema');await settle();assert.equal(e.tema(),null);assert.equal(e.cor('--tema'),'rgb(37,99,235)');
 assert.equal(e.lists().length,antes,'trocar a cor não pede a lista de novo');
 // O DaVinci sem cor marcada (login, cookie de outro usuário): Azul.
 const v=await setup({tema:''});assert.equal(v.tema(),null);
});

// M-238 (02/12/2026, Prévia 68): o Pedidos 2 no padrão das listas do DaVinci, por cima do tema. O exemplo do
// pedido em Roxo: "Situação (1)" e Atualizar rgb(109,40,217) com letra branca; o cabeçalho e a linha com o
// mouse rgb(228,220,252). Sem linha vertical nem sombra, tudo no centro menos o "Pedido marketplace", uma
// moldura de 0,75px e a página branca. Fora do DaVinci (sem data-tema) tudo como antes. O mouse não existe no
// jsdom: a regra do mouse é conferida pelo seletor (sem o :hover), linha a linha. M-267 (02/12/2026): a mesma
// regra pega o .fx-grid (Anúncios Flex e Pedidos Flex) e deixa de fora a linha vazia do Flex (tr.fx-vazio).
const M238_MOUSE=':root[data-tema] :is(.p2-list,.lst-grid,.pxa-grid,.pv-grid,.fx-grid)>tbody>tr:not(.is-open,.pv-vazio,.fx-vazio):hover>td:not(.empty,.is-open){background-color:var(--tema-cabecalho)}';
test('M-238: em Roxo, "Situação (1)" cheio na cor, cabeçalho e linha com o mouse na cor do cabeçalho, sem linha vertical nem sombra, no centro menos o Pedido marketplace; fora do DaVinci como antes',async()=>{
 assert.ok(realCss.includes(M238_MOUSE));
 const mouse=M238_MOUSE.slice(0,M238_MOUSE.indexOf('{')).replace(':hover','');
 const e=await setup({tema:'roxo'}),d=e.d;
 assert.equal(e.tema(),'roxo');assert.deepEqual([e.cor('--tema'),e.cor('--tema-sobre'),e.cor('--tema-cabecalho'),e.cor('--tema-cabecalho-texto')],['rgb(109,40,217)','#fff','rgb(228,220,252)','rgb(15,23,41)']);
 // Filtro ligado cheio: fundo e borda na cor, letra (e a seta, currentColor) branca.
 const sit=d.querySelector('[data-pv-menu="situacao"]'),s=e.css(sit);
 assert.equal(sit.textContent.trim(),'Situação (1)');assert.ok(sit.classList.contains('is-filtered'));
 assert.deepEqual([s.backgroundColor,s.color],['var(--tema)','var(--tema-sobre)']);
 assert.equal(sit.querySelector('svg').getAttribute('stroke'),'currentColor');
 const livre=e.css(d.querySelector('[data-pv-menu="plataforma"]'));assert.equal(livre.backgroundColor,'rgb(255, 255, 255)','filtro desligado continua branco');
 assert.ok(d.querySelector('[data-pv-refresh]').classList.contains('catalog-bar-primary'),'o Atualizar na cor (regra do tema)');
 // Cabeçalho: a cor do cabeçalho, letra preta 11px/700, quebra entre palavras; a página e a moldura.
 const ths=[...d.querySelectorAll('table.pv-grid thead th')];
 for(const th of ths){const c=e.css(th);assert.deepEqual([c.backgroundColor,c.color,c.fontSize,c.fontWeight,c.whiteSpace,c.boxShadow||'none'],['var(--tema-cabecalho)','var(--tema-cabecalho-texto)','11px','700','normal','none'],th.textContent);}
 assert.deepEqual(ths.map(th=>e.css(th).textAlign),ths.map(th=>th.classList.contains('pv-numero')?'left':'center'));
 assert.equal(d.querySelector('th.pv-numero').textContent,'Pedido marketplace');
 const frame=e.css(d.querySelector('[data-pv-frame]'));assert.deepEqual([frame.borderTopWidth,frame.borderTopStyle,frame.borderTopColor,frame.borderRadius],['0.75px','solid','rgb(229, 231, 235)','4px']);
 assert.equal(e.css(d.body).backgroundColor,'rgb(255, 255, 255)');assert.equal(e.css(d.documentElement).backgroundColor,'rgb(255, 255, 255)');
 // Corpo: células brancas, sem linha vertical nem sombra (as fixas com fundo opaco), no centro (o Total
 // também), o Pedido marketplace à esquerda; o código na letra do sistema.
 const row=e.row('261130KQCTTCRB'),tds=[...row.children];
 for(const td of tds){const c=e.css(td);assert.equal(c.backgroundColor,'rgb(255, 255, 255)');assert.equal(c.borderLeftWidth,'0px');assert.equal(c.boxShadow||'none','none',td.className);assert.equal(c.textAlign,td.classList.contains('pv-numero')?'left':'center',td.className);}
 assert.equal(e.cell('261130KQCTTCRB','Total (R$)').textContent,'3.095,00');
 const sistema=e.css(d.querySelector('table.pv-grid')).fontFamily;assert.match(sistema,/^ui-sans-serif, system-ui/);
 assert.equal(e.css(row.querySelector('.pv-num')).fontFamily,sistema,'o número do pedido sai da letra de máquina');
 // A linha com o mouse: a linha inteira (a caixinha, o Pedido marketplace e a sobra da direita também).
 assert.ok(tds.every(td=>td.matches(mouse)),'a linha inteira');
 // Menos a linha aberta (fica no azul-claro do tema, com a barra) …
 e.cell('261130KQCTTCRB','Situação').querySelector('[data-pv-situacoes]').click();await settle();
 const aberta=e.row('261130KQCTTCRB');assert.ok(aberta.classList.contains('is-open'));
 assert.ok([...aberta.children].every(td=>!td.matches(mouse)),'a linha aberta não muda com o mouse');
 assert.equal(e.css(aberta.querySelector('td.pv-pick')).boxShadow,'inset 2px 0 0 var(--tema)');
 // … e a de "nenhum pedido".
 d.querySelector('[data-pv-painel-fechar]').click();
 const box=d.querySelector('#pv-bar [name=query]');box.value='nada';d.getElementById('pv-bar').dispatchEvent(new e.w.Event('submit',{bubbles:true,cancelable:true}));await settle();
 const linhaVazia=d.querySelector('table.pv-grid tbody tr');assert.ok(linhaVazia.classList.contains('pv-vazio'));assert.equal(linhaVazia.querySelector('td').matches(mouse),false);
 // Fora do DaVinci: o cinza-claro de antes no cabeçalho, a sombra da coluna fixa, o Total à direita, o filtro
 // ligado só na borda e a página no cinza de sempre.
 const fora=await setup(),f=fora.d;assert.equal(fora.tema(),null);
 const th=fora.css(f.querySelector('table.pv-grid thead th[data-column="data"]'));assert.deepEqual([th.backgroundColor,th.fontWeight,th.textAlign],['rgb(243, 244, 246)','600','left']);
 assert.notEqual(fora.css(f.querySelector('td.pv-numero')).boxShadow||'none','none');
 assert.equal(fora.css(fora.cell('261130KQCTTCRB','Total (R$)')).textAlign,'right');
 assert.equal(fora.css(f.querySelector('[data-pv-menu="situacao"]')).backgroundColor,'rgb(255, 255, 255)');
 assert.equal(fora.css(f.body).backgroundColor,'rgb(247, 249, 251)');
 assert.ok(f.querySelector('table.pv-grid tbody td').matches(mouse)===false,'sem o tema a linha não muda com o mouse');
});

// 08/12/2026 (pedido do Marco: "na aba de pedidos faremos igual essa parte no controle de estoque: adicionaremos as
// colunas de etiqueta, impressão, o horário de corte da plataforma que está ali em conta, e também coluna de vídeo
// envio e vídeo devolução"): o que o Controle de Estoque e a Devolução guardam do pedido, numa leitura do DaVinci
// para a página (POST /api/pedidos-venda/expedicao). Brasília é UTC-3 o ano todo: 10:35 UTC = 07:35 daqui.
const EXP_AGORA=new Date(),EXP_HOJE=new Intl.DateTimeFormat('pt-BR',{timeZone:'America/Sao_Paulo',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(EXP_AGORA);
const EXPEDICAO={
 // Mercado Livre, etiqueta Disponível: pronta e impressa hoje; o horário de corte já passou e o pedido não saiu.
 '311214':{etiqueta_em:EXP_AGORA.toISOString(),impressa_em:EXP_AGORA.toISOString(),corte:'2026-11-30T02:59:00+00:00',corte_agenda:null,a_enviar:true,
  video_envio:{link:'https://mega.nz/file/abc#chave',em:'2026-11-30T10:50:00+00:00',por:'Empacotador',origem:'controle_estoque'},video_devolucao:{link:'https://mega.nz/file/volta#chave'}},
 // Aguardando com a etiqueta já no sistema; o prazo veio da agenda da conta; um "link" que não é endereço.
 '310854':{etiqueta_em:'2026-11-30T10:35:00+00:00',impressa_em:'2026-11-30T10:41:00+00:00',corte:'2099-01-01T16:00:00+00:00',corte_agenda:{vendido_ate:'08:00',envie_ate:'13:00'},a_enviar:true,
  video_envio:{link:'javascript:alert(1)',em:null,por:null,origem:'controle_estoque'},video_devolucao:null},
 // A cópia que já saiu (situação 15): sem palavra na Etiqueta, o corte vencido não é atraso, o vídeo veio da Devolução.
 '303455':{etiqueta_em:'2026-11-09T12:00:00+00:00',impressa_em:null,corte:'2026-11-10T02:59:00+00:00',corte_agenda:null,a_enviar:false,
  video_envio:{link:'https://drive.google.com/file/d/x/view',em:null,por:null,origem:'devolucao'},video_devolucao:null},
};
const EXP_ROTA='/api/pedidos-venda/expedicao',EXP_NOVAS=['impressao','corte','video_envio','video_devolucao'];
test('08/12: Etiqueta gains the hour the label got ready beside its word (its click and filter stay), Imprimir etiqueta comes on with the button of the label kept in the system, and Horário de corte, Impressão, Vídeo envio and Vídeo devolução come in the Layout, off: one DaVinci read for the page; hours of Brasília (only the hour when today); an overdue cutoff of an order still to leave in red; the videos only open; nothing of it goes to the Excel',async()=>{
 const e=await setup({labels:true,expedicao:EXPEDICAO}),d=e.d,ML='2000019863142634',KIT='2000016301250687',SHOPEE='261130KQCTTCRB',COPIA='PO-029-1';
 // O "Imprimir etiqueta" vem ligado: uma leitura ao abrir, com os números do sistema da página.
 assert.deepEqual(e.calls(EXP_ROTA).map(c=>[c.method,c.body,c.credentials]),[['POST',{numeros:['303455','310854','311214','311299']},'same-origin']]);
 e.columns(['etiqueta','impressao','corte','video_envio','video_devolucao']);await settle();
 assert.equal(e.calls(EXP_ROTA).length,1,'ligar as outras não lê de novo');
 // Imprimir etiqueta: o botão em todo pedido com a etiqueta no sistema (também na que a conta ainda diz
 // Aguardando e na cópia que já saiu); sem ela, "—".
 assert.equal(d.querySelector('th[data-column="imprimir"]').title,'Imprimir etiqueta');
 for(const n of [ML,KIT,COPIA])assert.equal(e.cell(n,'Imprimir').querySelector('a.pv-imprimir[data-pv-imprimir]').textContent,'Imprimir',n);
 assert.equal(e.cell(SHOPEE,'Imprimir').textContent,'—');assert.equal(e.cell(SHOPEE,'Imprimir').querySelector('a'),null);assert.equal(e.cell('2611SEMNUMERO','Imprimir').textContent,'—');
 // Etiqueta: a palavra de sempre e a hora ao lado; sem palavra, a hora sozinha; sem etiqueta no sistema, só a palavra.
 const etq=e.cell(ML,'Etiqueta'),hora=etq.querySelector('[data-pv-etiqueta-hora]');
 assert.equal(etq.querySelector('[data-pv-label]').textContent,'Disponível');assert.equal(etq.textContent,`Disponível ${EXP_HOJE}`);assert.equal(etq.querySelector('[data-pv-imprimir]'),null,'o imprimir é só o botão da coluna dele');
 assert.match(hora.title,/^Etiqueta pronta desde \d{2}\/\d{2}\/\d{4} \d{2}:\d{2}$/);assert.ok(hora.classList.contains('pv-cinza'));
 assert.equal(e.cell(KIT,'Etiqueta').textContent,'Aguardando 30/11 07:35');assert.equal(e.cell(KIT,'Etiqueta').querySelector('[data-pv-etiqueta-hora]').title,'Etiqueta pronta desde 30/11/2026 07:35');
 assert.equal(e.cell(COPIA,'Etiqueta').textContent,'09/11 09:00');assert.equal(e.cell(SHOPEE,'Etiqueta').textContent,'Aguardando');assert.equal(e.cell('2611SEMNUMERO','Etiqueta').textContent,'—');
 // Impressão.
 assert.equal(e.cell(ML,'Impressão').textContent,EXP_HOJE);assert.match(e.cell(ML,'Impressão').title,/^Etiqueta impressa em \d{2}\/\d{2}\/\d{4} \d{2}:\d{2}$/);
 assert.equal(e.cell(KIT,'Impressão').textContent,'30/11 07:41');assert.equal(e.cell(KIT,'Impressão').title,'Etiqueta impressa em 30/11/2026 07:41');
 assert.equal(e.cell(COPIA,'Impressão').textContent,'—');assert.equal(e.cell(COPIA,'Impressão').title,'');assert.equal(e.cell(SHOPEE,'Impressão').textContent,'—');
 // Corte (M-817: o mesmo nome no cabeçalho e no Layout, era "Horário de corte"); sempre dia e hora.
 assert.equal(d.querySelector('th[data-column="corte"]').textContent.trim(),'Corte');
 const corte=e.cell(ML,'Corte');assert.equal(corte.textContent,'29/11 23:59');assert.ok(corte.hasAttribute('data-pv-corte-atrasado'));assert.ok(corte.querySelector('.pv-linha.pv-log-grave'));
 assert.equal(corte.title,'Despachar até 29/11/2026 23:59 (prazo da plataforma) · o horário passou e o pedido ainda não saiu');assert.equal(e.css(corte.querySelector('.pv-log-grave')).color,'rgb(190, 18, 60)');
 assert.equal(e.cell(KIT,'Corte').textContent,'01/01 13:00');assert.equal(e.cell(KIT,'Corte').title,'Agenda da conta no Mercado Livre: envie até 13:00 o que foi vendido até 08:00');assert.equal(e.cell(KIT,'Corte').querySelector('.pv-log-grave'),null);
 assert.equal(e.cell(COPIA,'Corte').textContent,'09/11 23:59');assert.equal(e.cell(COPIA,'Corte').querySelector('.pv-log-grave'),null,'o pedido já saiu: horário vencido não é atraso');assert.equal(e.cell(COPIA,'Corte').title,'Despachar até 09/11/2026 23:59 (prazo da plataforma)');
 assert.equal(e.cell(SHOPEE,'Corte').textContent,'—');
 // Vídeos: um link que só abre (noutra aba); o que não é endereço não vira link.
 const envio=e.cell(ML,'Vídeo envio').querySelector('a');
 assert.deepEqual([envio.textContent,envio.getAttribute('href'),envio.target,envio.rel,envio.className],['Abrir','https://mega.nz/file/abc#chave','_blank','noopener noreferrer','pv-selo']);
 assert.equal(envio.title,'Abrir o vídeo da embalagem (salvo no Controle de Estoque em 30/11/2026 07:50 por Empacotador)');assert.equal(e.css(envio).textDecorationLine||e.css(envio).textDecoration,'none');
 assert.equal(e.cell(KIT,'Vídeo envio').textContent,'—');assert.equal(e.cell(KIT,'Vídeo envio').querySelector('a'),null);
 assert.equal(e.cell(COPIA,'Vídeo envio').querySelector('a').title,'Abrir o vídeo da embalagem (guardado na Devolução)');
 const volta=e.cell(ML,'Vídeo devolução').querySelector('a');assert.deepEqual([volta.textContent,volta.getAttribute('href'),volta.target],['Abrir','https://mega.nz/file/volta#chave','_blank']);
 assert.equal(volta.title,'Abrir o vídeo da abertura do pacote que voltou (guardado na Devolução)');assert.equal(e.cell(KIT,'Vídeo devolução').textContent,'—');
 // Nenhum texto das colunas novas cita o Bling; só leitura (nenhuma rota do Controle de Estoque ou da Devolução é chamada).
 for(const n of [ML,KIT,COPIA])for(const col of ['Imprimir','Etiqueta','Impressão','Corte','Vídeo envio','Vídeo devolução'])assert.doesNotMatch(e.cell(n,col).outerHTML,/bling/i);
 assert.deepEqual(e.f.calls.filter(c=>/^\/api\/(estoque|devolutions)\//.test(c.path)),[]);
 // O Excel leva a Etiqueta de sempre; as quatro novas e o botão são só da tela.
 d.querySelector('[data-pv-excel]').click();await settle();
 const colunas=e.calls('/api/erp-local/store-sales/excel').at(-1).body.colunas;assert.ok(colunas.includes('etiqueta'));assert.deepEqual(colunas.filter(k=>['imprimir',...EXP_NOVAS].includes(k)),[]);
 // O Atualizar lê de novo (a impressão de agora aparece); o filtro da Etiqueta (M-817: agora na barra) segue com as duas opções.
 e.f.expedicao['311299']={etiqueta_em:null,impressa_em:'2026-11-30T11:00:00+00:00',corte:null,corte_agenda:null,a_enviar:true,video_envio:null,video_devolucao:null};
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.equal(e.calls(EXP_ROTA).length,2);assert.equal(e.cell(SHOPEE,'Impressão').textContent,'30/11 08:00');
 d.querySelector('[data-pv-menu-box="layout"]')&&d.querySelector('[data-pv-menu="layout"]').click();
 assert.deepEqual([...e.menu('etiqueta').querySelectorAll('[data-pv-option]')].map(i=>i.value),['aguardando','disponivel']);
});
test('08/12: with an API that does not have the route yet (or with it down) the new columns show "—" and say why, Etiqueta keeps its word, the list works; with the six columns off nothing is read',async()=>{
 const ligadas=JSON.stringify(Object.fromEntries(['etiqueta',...EXP_NOVAS].map(k=>[k,true])));
 const e=await setup({expedicaoErro:true,guardado:{'erp.pedidos2.colunas':ligadas}}),d=e.d;
 assert.equal(e.calls(EXP_ROTA).length,1);assert.equal(d.querySelector('.lst-erro'),null);assert.equal(e.notice(),'');
 assert.equal(e.cell('2000019863142634','Etiqueta').textContent,'Disponível');assert.equal(e.cell('261130KQCTTCRB','Etiqueta').textContent,'Aguardando');
 for(const col of ['Imprimir','Impressão','Corte','Vídeo envio','Vídeo devolução']){const td=e.cell('2000019863142634',col);assert.equal(td.textContent,'—',col);assert.equal(td.title,'Não foi possível ler este dado agora.',col);}
 assert.equal(d.querySelectorAll('tr[data-pv-row]').length,5,'a lista segue inteira');
 // As seis desligadas: o Atualizar não lê mais.
 e.columns([]);for(const k of ['imprimir','etiqueta',...EXP_NOVAS,'devolucao'])e.change(d.querySelector(`[data-pv-column="${k}"]`),false);await settle();
 d.querySelector('[data-pv-refresh]').click();await settle();await settle();
 assert.equal(e.calls(EXP_ROTA).length,1);
});

// 08/12/2026 (Marco: "tem que permitir eles de imprimirem aqui então, como é lá, porque agora aqui que teremos
// esse controle"): a etiqueta guardada no sistema imprime do Pedidos pelas rotas do Controle de Estoque
// (GET /api/estoque/pedidos/{numero}/etiqueta numa aba; POST /api/estoque/pedidos/etiquetas para os marcados).
// E, vendo o selo pequeno na Etiqueta: "queria um botão, só que no novo estilo visual, se adaptando à cor, pra
// ficar mais fácil de visualizar, mesmo outra coluna": a coluna "Imprimir etiqueta", ligada de fábrica, com o
// botão cheio na cor do tema.
const ETQ_ROTA='/api/estoque/pedidos/etiquetas',ETQ_LIGADAS=JSON.stringify({etiqueta:true,impressao:true});
// A janela de confirmação (a mesma do Flex, no lugar do confirm do navegador).
const etqJanela=e=>{e.dialogo=()=>e.d.getElementById('fx-confirma');e.confirmar=async(sim=true)=>{const dl=e.dialogo();assert.ok(dl,'a janela de confirmação abriu');dl.querySelector(sim?'[data-fx-sim]':'[data-fx-nao]').click();await settle();};return e;};
const etq=(extra={})=>({etiqueta_em:'2026-11-30T10:35:00+00:00',impressa_em:null,nf_caixa:false,compartilhado:false,corte:null,corte_agenda:null,a_enviar:true,video_envio:null,video_devolucao:null,...extra});
test('08/12: the button of Imprimir etiqueta, in the theme colour, opens the label kept in the system in a tab, by the Controle de Estoque route, in the modo consulta too; says when the last page goes inside the box; reads the Impressão again; an order that leaves from more than one warehouse asks first',async()=>{
 const e=etqJanela(await setup({expedicao:{'311214':etq({nf_caixa:true}),'310854':etq({compartilhado:true})},guardado:{'erp.pedidos2.colunas':ETQ_LIGADAS}})),d=e.d,ML='2000019863142634',KIT='2000016301250687';
 const abertas=[];e.w.open=(...a)=>{abertas.push(a);return null;};
 const clicar=n=>{const a=e.cell(n,'Imprimir').querySelector('a[data-pv-imprimir]'),ev=new e.w.MouseEvent('click',{bubbles:true,cancelable:true});a.dispatchEvent(ev);return ev.defaultPrevented;};
 assert.equal(e.headers()[e.headers().indexOf('Etiqueta')-1],'Imprimir','de fábrica, logo antes da Etiqueta');
 const link=e.cell(ML,'Imprimir').querySelector('a[data-pv-imprimir]');
 assert.deepEqual([link.textContent,link.getAttribute('href'),link.target,link.rel,link.className],['Imprimir','/api/estoque/pedidos/311214/etiqueta','_blank','noopener','pv-imprimir']);
 assert.equal(link.title,'Saem 3 páginas: etiqueta, NF de 1% (vai com a etiqueta) e NF de 100% — a última vai DENTRO DA CAIXA');
 // A impressora em todo botão; a caixinha só quando sai a nota que vai dentro da caixa.
 assert.equal(link.querySelectorAll('svg[aria-hidden="true"]').length,2);assert.ok(link.querySelector('svg[data-pv-nf-caixa]'));
 const doKit=e.cell(KIT,'Imprimir').querySelector('a');
 assert.equal(doKit.title,'Abrir a etiqueta pronta para impressão');assert.equal(doKit.querySelectorAll('svg').length,1);assert.equal(doKit.querySelector('[data-pv-nf-caixa]'),null);
 // Botão cheio na cor do tema da pessoa (nenhuma cor escrita à mão), da altura do selo.
 assert.equal(e.css(link).display,'inline-flex');assert.equal(e.css(link).height,'20px');assert.equal(e.css(d.querySelector('table.pv-grid col.pv-col-imprimir')).width,'104px');
 const regra=realCss.match(/\.pv-grid a\.pv-imprimir\{([^}]*)\}\n\.pv-grid a\.pv-imprimir:hover\{([^}]*)\}/);
 assert.match(regra[1],/border:\.75px solid var\(--tema\);border-radius:4px;background:var\(--tema\);color:var\(--tema-sobre\)/);
 assert.equal(regra[2],'background:var(--tema-forte);border-color:var(--tema-forte)');assert.doesNotMatch(regra[1]+regra[2],/rgb\(|#[0-9a-f]{3}/i);
 assert.doesNotMatch(e.cell(ML,'Imprimir').outerHTML,/bling/i);
 assert.equal(e.cell('261130KQCTTCRB','Imprimir').textContent,'—','sem etiqueta no sistema, sem botão');assert.equal(e.cell('261130KQCTTCRB','Etiqueta').textContent,'Aguardando');
 assert.equal(d.querySelectorAll('td:not(:has(a.pv-imprimir)) [data-pv-imprimir]').length,0,'o imprimir é só o botão da coluna dele');
 // O clique segue o link (abrir é imprimir: quem carimba a 1ª impressão é a rota); a Impressão é lida de novo.
 assert.equal(e.cell(ML,'Impressão').textContent,'—');
 e.f.expedicao['311214'].impressa_em='2026-11-30T11:00:00+00:00';
 assert.equal(clicar(ML),false,'o navegador abre o link');assert.deepEqual(abertas,[]);assert.equal(e.dialogo(),null);
 await wait(1600);await settle();
 assert.equal(e.calls(EXP_ROTA).length,2);assert.equal(e.cell(ML,'Impressão').textContent,'30/11 08:00');
 // Estoque compartilhado: a janela antes; Cancelar não abre nada; "Imprimir mesmo assim" abre a etiqueta.
 assert.equal(clicar(KIT),true,'o link espera a confirmação');
 assert.equal(e.dialogo().querySelector('h2').textContent,'Atenção: estoque compartilhado');
 assert.deepEqual([...e.dialogo().querySelectorAll('.fx-confirma p')].map(p=>p.textContent),['O pedido ML 2000016301250687 sai de mais de um armazém.','Parte dos itens da declaração está em outro armazém.','Fale com o responsável do outro estoque antes de despachar, para o pedido sair completo.']);
 assert.equal(e.dialogo().querySelector('[data-fx-sim]').textContent,'Imprimir mesmo assim');
 await e.confirmar(false);assert.deepEqual(abertas,[]);
 clicar(KIT);await e.confirmar(true);
 assert.deepEqual(abertas,[['http://127.0.0.1:8765/api/estoque/pedidos/310854/etiqueta','_blank','noopener']]);
 assert.deepEqual(e.f.calls.filter(c=>c.path.startsWith('/api/erp-local/store-sales/labels')),[],'nada é pedido à conta');
});
test('08/12: "Imprimir selecionadas" joins in one PDF the ready labels of the marked orders, in list order, by the Controle de Estoque route; warns before printing again and for shared stock; says what stayed out; "Etiquetas + relatório" asks for the report; refusals say why',async()=>{
 const e=etqJanela(await setup({expedicao:{'311214':etq(),'310854':etq({impressa_em:'2026-11-30T10:41:00+00:00',compartilhado:true})},guardado:{'erp.pedidos2.colunas':'{"imprimir":false,"devolucao":false}'},cauda:";window.__foraDaPagina=n=>{storeSales.items=storeSales.items.filter(v=>v.bling_number!==n);};"})),d=e.d,ML='2000019863142634',KIT='2000016301250687',SHOPEE='261130KQCTTCRB';
 const marcar=(...ns)=>{for(const n of ns)e.change(e.row(n).querySelector('[data-pv-pick]'),true);},botao=q=>d.querySelector(`[data-pv-etiquetas="${q}"]`);
 assert.equal(d.querySelector('[data-pv-etiquetas]'),null,'sem marcados, sem os botões');
 // Marcados fora da ordem da lista, um sem etiqueta e um sem número no sistema.
 marcar('2611SEMNUMERO',SHOPEE,KIT,ML);
 assert.deepEqual(e.bar().slice(-4),['Excel','Imprimir selecionadas (4)','Etiquetas + relatório','Atualizar']);
 assert.equal(botao('etiquetas').className,'catalog-bar-button');assert.equal(e.calls(EXP_ROTA).length,0,'com as colunas da leitura desligadas (o Imprimir etiqueta também) nada foi lido ainda');
 // Cancelar no aviso de reimpressão: nada sai e os marcados ficam.
 botao('etiquetas').click();await settle();
 assert.deepEqual(e.calls(EXP_ROTA).at(-1).body,{numeros:['311214','310854','311299']},'o que o sistema tem dos marcados, na ordem da lista');
 assert.deepEqual([...e.dialogo().querySelectorAll('.fx-confirma p')].map(p=>p.textContent),['1 etiqueta já foi impressa (ML 2000016301250687).']);
 assert.equal(botao('etiquetas').textContent,'Gerando…');assert.ok(botao('etiquetas').disabled&&botao('relatorio').disabled);
 await e.confirmar(false);
 assert.deepEqual(e.calls(ETQ_ROTA),[]);assert.equal(botao('etiquetas').textContent,'Imprimir selecionadas (4)');assert.equal(botao('etiquetas').disabled,false);
 // Confirmando os dois avisos: as prontas, na ordem da lista; o PDF baixa, os marcados somem, a tela diz o que ficou de fora.
 botao('etiquetas').click();await settle();await e.confirmar(true);
 assert.deepEqual([...e.dialogo().querySelectorAll('.fx-confirma p')].map(p=>p.textContent)[0],'O pedido ML 2000016301250687 sai de mais de um armazém.');
 await e.confirmar(true);await settle();
 assert.deepEqual(e.calls(ETQ_ROTA).map(c=>[c.method,c.body,c.credentials]),[['POST',{pedidos:['311214','310854'],incluir_relatorio:false,guardar:true},'same-origin']]);
 assert.deepEqual(e.downloads,['etiquetas_lote_2.pdf']);
 assert.equal(e.notice(),'2 etiquetas no PDF baixado. 2 marcados ficaram de fora, sem etiqueta pronta.');
 assert.equal(d.querySelector('[data-pv-count]').textContent,'197 pedidos · 0 selecionados');assert.equal(d.querySelector('[data-pv-etiquetas]'),null);
 // Etiquetas + relatório.
 marcar(ML);assert.equal(botao('etiquetas').textContent,'Imprimir selecionadas (1)');
 botao('relatorio').click();await settle();await settle();
 assert.deepEqual(e.calls(ETQ_ROTA).at(-1).body,{pedidos:['311214'],incluir_relatorio:true,guardar:true});assert.equal(e.downloads.at(-1),'etiquetas_relatorio_1.pdf');assert.equal(e.notice(),'1 etiqueta no PDF baixado.');
 // Só marcados sem etiqueta pronta: nem chama a impressão.
 const antes=e.calls(ETQ_ROTA).length;
 marcar(SHOPEE,'2611SEMNUMERO');botao('etiquetas').click();await settle();await settle();
 assert.equal(e.calls(ETQ_ROTA).length,antes);assert.match(e.notice(),/^Nenhum dos pedidos marcados tem etiqueta pronta ainda\./);assert.equal(d.querySelectorAll('[data-pv-pick]:checked').length,2,'os marcados ficam');
 d.querySelector('[data-pv-picks-clear]').click();
 // Recusas da rota: sem etiqueta (404), conta de outra equipe (403) e erro.
 marcar(ML);
 e.f.etiquetasResp=[404,{detail:'nf_etiqueta_nao_encontrada'}];botao('etiquetas').click();await settle();await settle();
 assert.match(e.notice(),/^Nenhum dos pedidos marcados tem etiqueta pronta ainda\./);
 e.f.etiquetasResp=[403,{detail:{code:'pedido_de_outra_equipe',pedidos:['311214']}}];botao('etiquetas').click();await settle();await settle();
 assert.equal(e.notice(),'Pedido de conta de outra equipe entre os marcados: ML 2000019863142634. Nada foi impresso.');
 e.f.etiquetasResp=[422,{detail:'nf_etiqueta_lote_invalido'}];botao('etiquetas').click();await settle();await settle();
 assert.equal(e.notice(),'Não foi possível gerar o PDF das etiquetas.');
 // Sem o endereço do DaVinci na resposta: não baixa nada e os marcados ficam.
 for(const baixar of [undefined,'https://outro.exemplo/x.pdf','blob:x']){e.f.etiquetasResp=[200,{baixar,total:1}];botao('etiquetas').click();await settle();await settle();assert.equal(e.notice(),'Não foi possível gerar o PDF das etiquetas.');}
 assert.equal(d.querySelectorAll('[data-pv-pick]:checked').length,1);assert.equal(e.downloads.length,2);
 // M-1046: o marcado de outra página (fora da lista à vista) sai pelo pvPicks; um nº desconhecido sai como veio.
 e.w.__foraDaPagina('311214');
 e.f.etiquetasResp=[403,{detail:{code:'pedido_de_outra_equipe',pedidos:['311214','999999']}}];botao('etiquetas').click();await settle();await settle();
 assert.equal(e.notice(),'Pedido de conta de outra equipe entre os marcados: ML 2000019863142634, 999999. Nada foi impresso.');
});

// 11/12/2026 (Eduardo: "quando o pedido estiver em aguardando cancelamento, não pode aparecer para imprimir etiqueta"):
// o pedido em Aguardando cancelamento (83955) ou Cancelado (12) não imprime, para ninguém. A leitura do DaVinci traz
// `nao_imprime` (a situação lida no espelho do Bling, a mesma das rotas de impressão); a situação da linha da lista
// também vale. As rotas recusam com 409 (o pedido pode ter mudado depois da tela carregar): a frase é a do servidor.
const AG_CANC={code:'pedido_aguardando_cancelamento',situacao:'83955',nome:'Aguardando cancelamento'};
test('11/12: an order in Aguardando cancelamento or Cancelado shows the short name in place of the Imprimir button, no link; "Imprimir selecionadas" leaves it out and says so, prints nothing when only those are marked; a 409 of the route shows the server sentence and reads the list again',async()=>{
 const e=etqJanela(await setup({expedicao:{'311214':etq({nao_imprime:AG_CANC}),'310854':etq(),'311299':etq()},prepara:f=>{f.vendas.find(v=>v.bling_number==='311299').bling_situation=12;}})),d=e.d,ML='2000019863142634',KIT='2000016301250687',SHOPEE='261130KQCTTCRB';
 const marcar=(...ns)=>{for(const n of ns)e.change(e.row(n).querySelector('[data-pv-pick]'),true);},botao=q=>d.querySelector(`[data-pv-etiquetas="${q}"]`);
 // A linha em Aguardando cancelamento (pelo DaVinci) e a Cancelado (pela situação da lista): o nome, sem link nem botão.
 for(const [n,nome] of [[ML,'Aguardando cancelamento'],[SHOPEE,'Cancelado']]){
  const td=e.cell(n,'Imprimir');
  assert.equal(td.textContent,nome,n);assert.equal(td.querySelector('a,button,[data-pv-imprimir]'),null,n);
  assert.ok(td.hasAttribute('data-pv-imprimir-cancelamento'),n);assert.equal(td.className,'pv-sem-impressao',n);
  assert.equal(td.title,'Pedido cancelado ou aguardando cancelamento: a etiqueta não pode ser impressa.',n);
  assert.equal(e.css(td).whiteSpace,'normal','o nome inteiro, em duas linhas se precisar');
 }
 assert.equal(e.cell(KIT,'Imprimir').querySelector('a.pv-imprimir').getAttribute('href'),'/api/estoque/pedidos/310854/etiqueta','os outros imprimem como antes');
 assert.equal(d.querySelectorAll('a[data-pv-imprimir="311214"],a[data-pv-imprimir="311299"]').length,0);
 // Os marcados: os dois ficam de fora (nem vão à rota) e a tela diz quais; o outro imprime.
 marcar(SHOPEE,ML,KIT);botao('etiquetas').click();await settle();await settle();
 assert.deepEqual(e.calls(ETQ_ROTA).map(c=>c.body),[{pedidos:['310854'],incluir_relatorio:false,guardar:true}]);
 assert.deepEqual(e.downloads,['etiquetas_lote_1.pdf']);
 assert.equal(e.notice(),'1 etiqueta no PDF baixado. Ficaram de fora ML 2000019863142634 (Aguardando cancelamento) e Shopee 261130KQCTTCRB (Cancelado), que não imprimem etiqueta.');
 // Só desses marcados: nada sai, os marcados ficam e a tela avisa.
 marcar(ML);botao('etiquetas').click();await settle();await settle();
 assert.equal(e.calls(ETQ_ROTA).length,1);assert.deepEqual(e.downloads,['etiquetas_lote_1.pdf']);
 assert.equal(e.notice(),'Nada foi impresso: ML 2000019863142634 (Aguardando cancelamento) não imprime etiqueta.');
 assert.equal(d.querySelectorAll('[data-pv-pick]:checked').length,1);
 marcar(SHOPEE);botao('relatorio').click();await settle();await settle();
 assert.equal(e.calls(ETQ_ROTA).length,1);
 assert.equal(e.notice(),'Nada foi impresso: ML 2000019863142634 (Aguardando cancelamento) e Shopee 261130KQCTTCRB (Cancelado) não imprimem etiqueta.');
 d.querySelector('[data-pv-picks-clear]').click();
 // O 310854 mudou para Aguardando cancelamento depois da leitura: a rota recusa o lote inteiro (409) e a frase é a dela;
 // nada baixa, os marcados ficam e a lista é lida de novo (o botão dá lugar à situação).
 const frase='Nada foi impresso. Pedido cancelado ou aguardando cancelamento não imprime etiqueta: 310854 (Aguardando cancelamento). Tire da seleção e imprima de novo.';
 e.f.etiquetasResp=[409,{detail:{code:'pedidos_nao_imprimem',message:frase,pedidos:['310854'],situacoes:[{pedido:'310854',...AG_CANC}]}}];
 marcar(KIT);const lidas=e.calls(EXP_ROTA).length;
 e.f.hold(ETQ_ROTA);botao('etiquetas').click();await settle();await settle();
 assert.equal(e.calls(EXP_ROTA).length,lidas+1,'leu os marcados: o 310854 ainda imprimia');assert.equal(e.calls(ETQ_ROTA).length,2);
 e.f.expedicao['310854'].nao_imprime=AG_CANC;e.f.release(ETQ_ROTA);await settle();await settle();
 // M-1046: com as situações ({pedido, nome}) a tela monta a frase com o nome da plataforma + o nº.
 assert.equal(e.notice(),'Nada foi impresso. Pedido cancelado ou aguardando cancelamento não imprime etiqueta: ML 2000016301250687 (Aguardando cancelamento). Tire da seleção e imprima de novo.');assert.deepEqual(e.downloads,['etiquetas_lote_1.pdf']);
 assert.equal(d.querySelectorAll('[data-pv-pick]:checked').length,1);
 await wait(20);await settle();
 assert.equal(e.calls(EXP_ROTA).length,lidas+2,'a lista é lida de novo');
 assert.equal(e.cell(KIT,'Imprimir').textContent,'Aguardando cancelamento');assert.equal(e.cell(KIT,'Imprimir').querySelector('a'),null);
 // M-1046: um 409 sem as situações mostra a frase do servidor como veio.
 e.f.expedicao['310854'].nao_imprime=undefined;await wait(20);await settle();
 e.f.etiquetasResp=[409,{detail:{code:'pedidos_nao_imprimem',message:frase,pedidos:['310854']}}];
 botao('etiquetas').click();await settle();await settle();
 assert.equal(e.notice(),frase);
});

// 08/12/2026 (Marco, ao lado da lista do Controle de Estoque, que começa no pedido mais antigo: "qual a ordem
// utilizada, como podemos chegar num comum"): a lista abre como sempre e o clique no cabeçalho pede outra ordem
// ao servidor (`ordem`), que ordena antes de cortar a página.
test('08/12: the list opens newest first; the click on the Data header asks the server for the oldest first, from the first page and keeping the marked ones, and the arrow and the tip say the order; the Excel and the labels of the marked ones follow the order; nothing of it is saved',async()=>{
 const e=etqJanela(await setup({expedicao:{'311214':etq(),'310854':etq()},guardado:{'erp.pedidos2.colunas':'{"numero":true}'}})),d=e.d,ML='2000019863142634',KIT='2000016301250687';
 const th=k=>d.querySelector(`th[data-column="${k}"]`),bt=k=>th(k).querySelector('button[data-pv-ordenar]'),linhas=()=>[...d.querySelectorAll('tr[data-pv-row]')].map(tr=>tr.dataset.pvRow.split('|').at(-1));
 const guardado=()=>JSON.stringify(Array.from({length:e.w.localStorage.length},(_,i)=>e.w.localStorage.key(i)).sort().map(k=>[k,e.w.localStorage.getItem(k)]));
 const antes=guardado(),fabrica=linhas();assert.equal(fabrica.length,5);
 // Só a Data ordena (e a Quantidade, quando à vista); M-786: a coluna Número saiu, mesmo guardada como marcada neste
 // navegador. De fábrica: Data, a compra mais recente primeiro (nada vai no pedido da lista).
 assert.deepEqual([...d.querySelectorAll('[data-pv-ordenar]')].map(b=>b.dataset.pvOrdenar),['data']);assert.equal(th('numero'),null);
 assert.deepEqual([bt('data').textContent,bt('data').type,th('data').getAttribute('aria-sort')],['Data','button','descending']);
 assert.equal(bt('data').title,'Na ordem: a compra mais recente primeiro. Clique para ver a compra mais antiga primeiro.');assert.equal(bt('data').querySelectorAll('svg[aria-hidden="true"]').length,1);
 assert.equal('ordem' in e.last(),false);assert.equal(e.css(bt('data')).display,'inline-flex');assert.ok(bt('data').classList.contains('pv-link'));
 // Na 2ª página, com um pedido marcado: o clique na Data pede a mais antiga primeiro, da 1ª página; o marcado fica.
 e.change(e.row(ML).querySelector('[data-pv-pick]'),true);d.querySelector('[data-pv-page="1"]').click();await settle();
 assert.equal(e.last().offset,50);
 bt('data').click();await settle();
 assert.deepEqual([e.last().ordem,e.last().offset],['data_asc',0]);assert.deepEqual(linhas(),[...fabrica].reverse());
 assert.equal(th('data').getAttribute('aria-sort'),'ascending');assert.equal(bt('data').title,'Na ordem: a compra mais antiga primeiro. Clique para ver a compra mais recente primeiro.');
 assert.equal(d.querySelectorAll('[data-pv-pick]:checked').length,1);assert.ok(e.row(ML).querySelector('[data-pv-pick]').checked);
 // O Excel e as etiquetas dos marcados saem na ordem da tela (a mais antiga primeiro).
 d.querySelector('[data-pv-excel]').click();await settle();assert.equal(e.calls('/api/erp-local/store-sales/excel').at(-1).body.ordem,'data_asc');
 e.change(e.row(KIT).querySelector('[data-pv-pick]'),true);
 d.querySelector('[data-pv-etiquetas="etiquetas"]').click();await settle();await settle();
 assert.deepEqual(e.calls(ETQ_ROTA).at(-1).body.pedidos,['310854','311214']);
 // Outro clique volta à de fábrica.
 bt('data').click();await settle();
 assert.equal('ordem' in e.last(),false);assert.equal(th('data').getAttribute('aria-sort'),'descending');assert.deepEqual(linhas(),fabrica);
 // A escolha não fica guardada e nenhum texto novo cita o Bling.
 assert.equal(guardado(),antes);assert.doesNotMatch(th('data').outerHTML,/bling/i);
 // Qtd (marcada no Layout): entra pela maior quantidade, o 2º clique inverte; a Data volta à de fábrica.
 e.columns(['qtd']);await settle();d.querySelector('[data-pv-menu="layout"]').click();await settle();
 assert.deepEqual([...d.querySelectorAll('[data-pv-ordenar]')].map(b=>b.dataset.pvOrdenar),['data','qtd']);
 assert.equal(bt('qtd').title,'Clique para ordenar: a maior quantidade primeiro.');
 bt('qtd').click();await settle();
 assert.equal(e.last().ordem,'qtd_desc');assert.equal(th('qtd').getAttribute('aria-sort'),'descending');assert.equal(bt('qtd').title,'Na ordem: a maior quantidade primeiro. Clique para ver a menor quantidade primeiro.');
 bt('qtd').click();await settle();
 assert.equal(e.last().ordem,'qtd_asc');assert.equal(th('qtd').getAttribute('aria-sort'),'ascending');
 d.querySelector('[data-pv-excel]').click();await settle();
 assert.equal(e.calls('/api/erp-local/store-sales/excel').at(-1).body.ordem,'qtd_asc');assert.ok(e.calls('/api/erp-local/store-sales/excel').at(-1).body.colunas.includes('qtd'));
 bt('data').click();await settle();assert.equal('ordem' in e.last(),false);
});

// M-658 (08/12/2026): na coluna Produtos cada item aparece inteiro, sem "…", um embaixo do outro como antes; a
// célula ganha .desc-inteira (só ela: Código e as outras de várias linhas continuam cortando) e a coluna tem os
// 300px de sempre ou a largura do maior item da página aberta, com o "N× " (conferida no teste da M-177).
test('M-658: Pedidos — every item of the Produtos column shows whole with no "…", one under the other; only that cell changes',async()=>{
 const e=await setup({labels:true}),d=e.d;
 e.menu('layout');d.querySelector('[data-pv-layout-all]').click();await settle();await settle();
 const prod=e.cell('2000016301250687','Descrição'),sku=e.cell('2000016301250687','Código');
 assert.equal(prod.className,'pv-multi desc-inteira');assert.ok(!sku.classList.contains('desc-inteira'));
 const itens=[...prod.querySelectorAll('.pv-linha')];assert.ok(itens.length>=2,'vários itens, um por linha');
 assert.deepEqual([e.css(prod).overflow,e.css(prod).textOverflow],['visible','clip']);
 for(const i of itens)assert.deepEqual([e.css(i).display,e.css(i).overflow,e.css(i).textOverflow,e.css(i).whiteSpace],['block','visible','clip','nowrap']);
 const outro=sku.querySelector('.pv-linha');
 assert.deepEqual([e.css(outro).overflow,e.css(outro).textOverflow],['hidden','ellipsis'],'o Código continua cortando');
 assert.equal(e.css(d.querySelector('[data-pv-frame]')).overflowX,'auto','a moldura rola para o lado');
 // A coluna: o maior item da página no lugar dos 300px.
 const maior=Math.max(...[...d.querySelectorAll('table.pv-grid td.desc-inteira>.pv-linha')].map(s=>s.textContent.length));
 assert.equal(d.querySelector('table.pv-grid col.pv-col-produtos').style.width,`${Math.max(300,Math.ceil(maior*6.5)+18)}px`);
});

// ─── 09/12/2026 (Marco): o Pedidos de consulta, para quem não é administrador (a permissão erp_pedidos dos grupos) ───
// "O pessoal de estoque será do grupo de estoque (...) ao invés de controle de estoque (...) pedidos também poderá
// ver, na aba de usuários escolhendo as tabelas que poderão ser vistas por ele." Atrás do portão, o /me decide: com
// erp_pedidos a tela abre só a lista, lida do DaVinci (POST /api/pedidos-consulta/lista, já na cerca da pessoa), com
// as colunas que os grupos dela deixam; nada de /api/erp-local, de painel, de Excel ou de etiqueta lida na conta.
const CONSULTA_ROTA='/api/pedidos-consulta/lista',LOTE_ROTA='/api/estoque/pedidos/etiquetas';
// 11/12/2026: o pedido para o painel das equipes de venda (sem o cliente e sem os totais, na cerca da pessoa).
const RESUMO_ROTA='/api/pedidos-consulta/resumo';
const EU_PEDIDOS={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true},erp_pedidos:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,colunas:{}};
// 17/12/2026: o catálogo do Filtrar de quem só consulta, como o servidor o manda: só os produtos do cadastro que
// aparecem nos pedidos da cerca (aqui, os .pi e o kit de malas b112 com as peças; nunca o a076 "Fone A076", que não está
// na cerca) e os valores das colunas que o grupo abre (services/pedidos_consulta.produtos_dos_filtros).
const CATALOGO_ROTA='/api/pedidos-consulta/produtos';
const CATALOGO_CONSULTA=[['a001.pi','Carregador A001'],['b112.16','Mala Onda 16 Rosa'],['b112.16.20.24','Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa'],['b112.20','Mala Onda 20 Rosa'],['b112.24','Mala Onda 24 Rosa'],['dg090.pi','Celular DG090'],['dg090.pi+a001.pi','Kit DG090 + A001']].map(([sku,name])=>({sku,name}));
const REGRAS_CONSULTA={'b112.16.20.24':{categoria_venda:'Viagem',condicao_nomes:['Avulso','Novo'],centro_custo:'Mala'},'dg090.pi+a001.pi':{categoria_venda:null,condicao_nomes:['Salvado'],centro_custo:'Celular'},
 'dg090.pi':{categoria_venda:null,condicao_nomes:[],centro_custo:'Celular'},'a001.pi':{categoria_venda:null,condicao_nomes:[],centro_custo:null}};
const CONSULTA_OPCOES={plataformas:[{id:'ml',nome:'ML'},{id:'shopee',nome:'Shopee'}],contas:[{channel:'ml',store_id:FORPAPER,nome:'forpaper',plataforma:'ML',equipe:'2'},{channel:'shopee',store_id:VORTAN,nome:'vortan',plataforma:'Shopee',equipe:'1'}],
 equipes:['1','2'],situacoes:[{id:6,nome:'Em aberto'},{id:21,nome:'Em digitação'}],categorias:['Mala','Celular'],tags:['.ci','.pi','.sp']};
async function setupConsulta(me=EU_PEDIDOS,opts={}){
 const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>JSON.parse(JSON.stringify(data)),blob:async()=>new Blob(['%PDF'])});
 const rotas=({u,body,f})=>{
  if(u.pathname==='/api/auth/me')return resposta(200,f.me);
  if(u.pathname===RESUMO_ROTA){
   if(f.resumoResp)return resposta(...f.resumoResp);
   const lido=RESUMO[u.searchParams.get('number')];
   if(!lido)return resposta(404,{detail:{code:'pedido_nao_encontrado',message:'Pedido não encontrado.'}});
   const {cliente,totais,...resto}=lido;return resposta(200,resto);
  }
  // M-835: a coluna Chamado de quem consulta (POST /api/pedidos-venda/chamados), quando o teste dá a resposta.
  if(u.pathname==='/api/pedidos-venda/chamados'&&f.chamadosConsulta)return resposta(200,{pedidos:f.chamadosConsulta(body)});
  // 17/12/2026: o catálogo do Filtrar (GET /api/pedidos-consulta/produtos): `catalogoResp` = outra resposta ([status, corpo]).
  if(u.pathname===CATALOGO_ROTA){
   if(f.catalogoResp)return resposta(...f.catalogoResp);
   return resposta(200,{produtos:f.catalogo??CATALOGO_CONSULTA,regras:f.catalogoRegras===undefined?REGRAS_CONSULTA:f.catalogoRegras});
  }
  if(u.pathname!==CONSULTA_ROTA)return null;
  if(f.consultaResp)return resposta(...f.consultaResp);
  const vazia=body.q==='nada';
  // 16/12/2026: as regras do produto só com `regras` no corpo (services/pedidos_consulta.regras_da_pagina).
  // 17/12/2026: e as `contagens` (a da Previsão de entrega), que a lista do ERP manda sempre (M-908).
  return resposta(200,{items:vazia?[]:f.vendas,total:vazia?0:f.total,offset:body.offset,limit:body.limit,situations:{6:'Em aberto',15:'Em andamento',21:'Em digitação'},opcoes:f.opcoes,plataformas_cadastro:f.plataformas,equipes_cadastro:f.equipes,...(f.contagens?{contagens:f.contagens}:{}),...(body.regras===true&&f.regras!==undefined?{regras:f.regras}:{})});
 };
 const e=await setup({portao:true,rotas,address:'http://127.0.0.1:8765/erp?embed=1#orders/store',...opts,
  prepara:f=>{f.me=me;f.opcoes=CONSULTA_OPCOES;opts.prepara?.(f);},
  cauda:';window.__nivel={nivel:()=>erpNivel,barrados:()=>erpBarrados.slice(),colunas:()=>pvColumns.filter(c=>PV_CONSULTA.has(c.key)).map(c=>[c.key,c.label]),filtra:()=>[...PV_CONSULTA_FILTRA]};'});
 await settle(12);
 const cru=e.w.__nivel,daqui=v=>JSON.parse(JSON.stringify(v));
 e.n={nivel:()=>cru.nivel(),barrados:()=>daqui(cru.barrados()),colunas:()=>daqui(cru.colunas()),filtra:()=>daqui(cru.filtra())};
 e.consultas=()=>e.calls(CONSULTA_ROTA);
 e.ultima=()=>e.consultas().at(-1).body;
 e.caminhos=()=>[...new Set(e.f.calls.map(c=>c.path))];
 e.linhas=()=>[...e.d.querySelectorAll('[data-pv-layout-row]')].map(r=>r.dataset.pvLayoutRow);
 return e;
}
// As colunas da tabela "pedidos" no registro do servidor (apps/api/app/services/acesso_colunas.py).
function pedidosDoServidor(){
 const fonte=fs.readFileSync(path.resolve(__dirname,'../app/services/acesso_colunas.py'),'utf8');
 const bloco=fonte.split(/^_PEDIDOS = Tabela\(/m)[1].split(/^TABELAS/m)[0];
 return {tela:/^    tela="([^"]+)",$/m.exec(bloco)[1],colunas:[...bloco.matchAll(/^        Coluna\("([^"]+)", "([^"]+)"/gm)].map(m=>[m[1],m[2]])};
}
// M-817 (12/12/2026): o filtro Corte da barra (pedidos2-corte.js) lê GET /api/pedidos-venda/cortes só quando a pessoa
// abre o menu ou com o filtro ligado (a ampulheta e o caminhão de 11/12, que liam sempre, saíram).
const CORTE_ROTA='/api/pedidos-venda/cortes';
const SO_PEDIDOS=[CONSULTA_ROTA,EXP_ROTA,LOTE_ROTA,CORTE_ROTA,'/api/auth/me'];
const CLICAVEIS='[data-store-sale],[data-pv-resumo],[data-pv-situacoes],[data-pv-status],[data-pv-envio],[data-pv-label],[data-pv-rastreio],[data-pv-excel],[data-pv-dica]';

test('M-1045: o balcão no modo consulta mostra o nº que a venda já tem, com o copiar (antes "—" sem copiar)',async()=>{
 const e=await setupConsulta(EU_PEDIDOS,{prepara(f){
  f.vendas=[{...f.vendas[0],channel:'presencial',store_id:'205975478',store:'Venda Presencial',plataforma:'Presencial',number:'',bling_number:'812311',source:'bling_copy',copia:true}];
  f.total=1;
 }});
 const celula=e.cell('812311','Pedido marketplace');
 assert.equal(celula.textContent,'812311');
 assert.equal(celula.querySelector('[data-copy]').dataset.copy,'812311');
 assert.equal(celula.querySelector('.store-mark,.pv-plataforma-inicial'),null);
});
test('09/12 consulta: with erp_pedidos the screen opens only the list, read from DaVinci inside the person\'s fence — no ERP route, no panel, no Excel, no label read at the account; the columns are the ones of the server registry; filters, Atualizar and the kept label (button and marked ones) work',async()=>{
 const e=await setupConsulta(EU_PEDIDOS,{expedicao:EXPEDICAO}),d=e.d,ML='2000019863142634',KIT='2000016301250687';
 assert.equal(e.n.nivel(),'movimentacao');
 assert.equal(d.body.dataset.screen,'orders');assert.equal(d.body.dataset.ordersView,'store');
 assert.ok(d.body.classList.contains('so-movimentacao')&&d.body.classList.contains('embedded'));
 assert.equal(d.getElementById('title').textContent,'Pedidos');assert.equal(e.w.location.hash,'#orders/store');
 assert.ok(d.querySelector('section.pv-consulta[data-pv-consulta]'));
 // Só o /me, a lista do DaVinci e o que ele guarda dos pedidos da página (10/12: com o Controle de Estoque
 // "ver", também o Status/Envio da Logística; 17/12/2026: de quem lê os pedidos, com a coluna aberta no grupo,
 // deps.erp.require_pedidos_ler).
 assert.deepEqual(e.caminhos(),['/api/auth/me',CONSULTA_ROTA,EXP_ROTA,'/api/pedidos-venda/logistica']);
 assert.deepEqual(e.consultas().map(c=>[c.method,c.body,c.credentials]),[['POST',{situacoes:[6],offset:0,limit:50},'same-origin']]);
 assert.equal(e.consultas()[0].headers['X-ERP-Local'],undefined);
 assert.deepEqual(e.calls(EXP_ROTA).map(c=>c.body),[{numeros:['303455','310854','311214','311299']}]);
 // A barra: sem Excel; a contagem de sempre. 17/12/2026: com o Envio (a coluna Envio aberta no grupo; os modos só são lidos
 // quando o menu abre: o teste do Envio de quem consulta, abaixo).
 assert.deepEqual(e.bar(),['Plataforma','Contas','Equipes','Situação (1)','Envio','Corte','Etiqueta','Data','Layout','Atualizar']);
 assert.equal(d.querySelector('[data-pv-count]').textContent,'197 pedidos · 0 selecionados');
 assert.deepEqual(e.headers(),['','Pedido marketplace','Data','Cliente','Plataforma','Conta','Situação','Total (R$)','Status','Prev. entrega','Envio','Imprimir','Devolução']);
 // O Layout: as colunas do registro do servidor, na ordem, com o mesmo nome; "Filtrar" nas que o grupo deixa abertas.
 const registro=pedidosDoServidor();
 // 16/12/2026: + Localização, Monitorar e Nota (27) e, depois, Categoria de venda, Produtos condições e Centro de custo (30).
 assert.equal(registro.tela,'erp_pedidos');assert.equal(registro.colunas.length,30);
 assert.deepEqual(e.n.colunas(),registro.colunas);
 // 14/12/2026: a Reembolso é do registro, mas a tela só a mostra a quem tem a subaba Reembolsos (aqui, não).
 // 16/12/2026: a Nota idem, só a quem tem Notas fiscais "ver" (aqui, não).
 const semReembolso=registro.colunas.filter(c=>c[0]!=='reembolso'&&c[0]!=='nota');assert.equal(semReembolso.length,28);
 d.querySelector('[data-pv-menu="layout"]').click();
 assert.deepEqual(e.linhas(),semReembolso.map(c=>c[0]));
 assert.deepEqual([...d.querySelectorAll('[data-pv-layout-row] label')].map(l=>l.textContent),semReembolso.map(c=>c[1]));
 // 16/12/2026: + o Monitorar (os grupos vêm do DaVinci, na cerca da pessoa). 17/12/2026 ("se marcar que e para ver e para
 // ver"): + o Total, a Previsão de entrega e o Status na plataforma (pedidos2-filtros-layout-m912.cjs), + Vídeo envio, Vídeo
 // devolução, Devolução e Chamado, na ordem do Layout (o Reembolso também, mas a coluna só aparece a quem tem a subaba
 // Reembolsos: aqui, não) e, depois, Descrição, Código, Categoria de venda, Produtos condições e Centro de custo (o catálogo
 // dos pedidos da cerca; nada é lido sem o Filtrar aberto). Com as duas frentes juntas: toda coluna que filtra.
 assert.deepEqual([...d.querySelectorAll('[data-pv-layout-filter]')].map(b=>b.dataset.pvLayoutFilter),['plataforma','total','produtos','sku','produtos_categoria','categoria_venda','produtos_condicoes','centro_custo','status','previsao_entrega','logistica','tag_envio','video_envio','video_devolucao','devolucao','chamado']);
 assert.deepEqual(e.n.filtra().sort(),['categoria_venda','centro_custo','chamado','devolucao','logistica','plataforma','previsao_entrega','produtos','produtos_categoria','produtos_condicoes','reembolso','sku','status','tag_envio','total','video_devolucao','video_envio']);
 assert.equal(e.calls(CATALOGO_ROTA).length,0,'o catálogo só com o Filtrar aberto');
 e.columns(['etiqueta']);await settle();
 // Número, cliente e situação são só texto; a etiqueta da conta não baixa; nada de "Ler na conta".
 const numero=e.row(ML).querySelector('.pv-numero .pv-num');
 assert.equal(numero.tagName,'SPAN');assert.equal(numero.textContent,ML);assert.equal(numero.title,`${ML} · Pronto para envio`);
 assert.equal(e.row(ML).querySelector('[data-copy]').dataset.copy,ML);
 assert.equal(e.cell(ML,'Cliente').textContent,'Cliente Forpaper');assert.equal(e.cell(ML,'Cliente').querySelector('button'),null);
 assert.equal(e.cell(ML,'Situação').textContent,'Em aberto');assert.equal(e.cell(ML,'Situação').querySelector('button'),null);
 assert.match(e.cell(ML,'Etiqueta').textContent,/^Disponível /);assert.equal(e.cell(ML,'Etiqueta').querySelector('button'),null);
 // M-785: quem só consulta vê a Plataforma (o símbolo, o nome na dica) e a Conta (só o nome) do mesmo jeito.
 assert.equal(e.cell(ML,'Plataforma').title,'ML');assert.ok(e.cell(ML,'Plataforma').querySelector('.store-mark'));assert.equal(e.cell(ML,'Conta').querySelector('.store-mark'),null);
 assert.equal(d.querySelector(CLICAVEIS),null);
 // A etiqueta guardada no sistema: o botão de sempre, pela rota do Controle de Estoque.
 assert.equal(e.cell(ML,'Imprimir').querySelector('a.pv-imprimir').getAttribute('href'),'/api/estoque/pedidos/311214/etiqueta');
 // Filtros: a Situação e o "Filtrar" da Tag de envio mandam o corpo de sempre para a rota do DaVinci.
 e.menu('situacao');d.querySelector('[data-pv-none="situacao"]').click();await settle();
 assert.deepEqual(e.ultima(),{offset:0,limit:50});
 e.change(e.filter('tag_envio').querySelector('input[value=".ci"]'),false);await settle();
 assert.deepEqual(e.ultima(),{tags:['.pi','.sp'],offset:0,limit:50});
 d.querySelector('[data-pv-lall="tag_envio"]').click();await settle();
 // Atualizar: só a lista e o que o DaVinci guarda, de novo; nunca o estado do ERP.
 const antes=[e.consultas().length,e.calls(EXP_ROTA).length];
 d.querySelector('[data-pv-refresh]').click();await settle();
 assert.deepEqual([e.consultas().length,e.calls(EXP_ROTA).length],[antes[0]+1,antes[1]+1]);
 // As marcadas num PDF só, pela rota do Controle de Estoque.
 e.change(e.row(ML).querySelector('[data-pv-pick]'),true);
 assert.equal(d.querySelector('[data-pv-count]').textContent.replace('×',''),'197 pedidos · 1 selecionado');
 d.querySelector('[data-pv-etiquetas="etiquetas"]').click();await settle();
 for(let i=0;i<4&&!e.calls(LOTE_ROTA).length;i++){d.querySelector('[data-fx-sim]')?.click();await settle();}
 assert.deepEqual(e.calls(LOTE_ROTA).map(c=>c.body),[{pedidos:['311214'],incluir_relatorio:false,guardar:true}]);
 // Do começo ao fim: nada do ERP foi pedido, nada foi barrado.
 // 10/12: o pessoal do estoque também lê o Status/Envio e o Chamado da página (pedido_logistica.py).
 assert.ok(e.caminhos().every(c=>[...SO_PEDIDOS,'/api/pedidos-venda/logistica','/api/pedidos-venda/chamados'].includes(c)),JSON.stringify(e.caminhos()));
 assert.deepEqual(e.n.barrados(),[]);
});

test('M-835 consulta: the Chamado column also asks for the order that only has the marketplace number (the per-piece return claim is by it) and shows Aberto/Encerrado for it; the order with the system number goes as before',async()=>{
 const SO_LOJA='2612041TSXF7J8';
 const e=await setupConsulta({...EU_PEDIDOS,colunas:{pedidos:{ocultas:['status','envio'],sem_layout:false}}},{prepara:f=>{
  // O 1º pedido da página sem o nº do sistema (o pedido só no DaVinci, com o nº do marketplace).
  f.vendas=f.vendas.map((s,i)=>i===0?{...s,bling_number:null,number:SO_LOJA}:s);
  f.chamadosConsulta=body=>Object.fromEntries(body.pedidos.filter(p=>p.marketplace===SO_LOJA).map(p=>[SO_LOJA,{estado:'aberto',chamado:null,origem:'devolucao',origem_nome:'Devolução',pedido_bling:null,pedido_marketplace:SO_LOJA}]));
 }}),d=e.d;
 e.columns(['chamado']);await settle();
 const corpos=e.calls('/api/pedidos-venda/chamados').map(c=>c.body);
 assert.ok(corpos.length>=1,'a coluna Chamado lê os chamados da página');
 const pares=corpos.at(-1).pedidos;
 assert.deepEqual(pares.filter(p=>p.marketplace===SO_LOJA),[{numero:null,marketplace:SO_LOJA}]);
 assert.ok(pares.some(p=>p.numero&&/^\d+$/.test(p.numero)),'os pedidos com o nº do sistema seguem indo');
 assert.equal(e.cell(SO_LOJA,'Chamado').textContent,'Aberto');
 assert.equal(e.cell(SO_LOJA,'Chamado').title,'Chamado sem número · Devolução');
});

test('09/12 consulta: the columns the person\'s groups close leave the table and the Layout ("Marcar todas" does not bring them, what was saved in this browser does not either); a group that takes the Layout away shows every open column in factory order, with no Layout button and no header to drag',async()=>{
 const guardado={'erp.pedidos2.colunas':JSON.stringify({cliente:true,total:true,data:false}),'erp.pedidos2.colunas_ordem':JSON.stringify(['conta','data'])};
 const e=await setupConsulta({...EU_PEDIDOS,colunas:{pedidos:{ocultas:['cliente','total','cep'],sem_layout:false}}},{guardado}),d=e.d;
 // O que a pessoa guardou vale para o que está aberto: a Conta na frente (as que vinham depois dela seguem com ela,
 // M-469), a Data desligada, sem Cliente nem Total.
 // 10/12: com o Controle de Estoque "ver" (o pessoal do estoque), Status, Envio e Chamado são colunas dele.
 // M-786: a ordem guardada antes dos grupos vale dentro de cada grupo (no Pedido: a Conta na frente).
 assert.deepEqual(e.headers(),['','Pedido marketplace','Conta','Situação','Plataforma','Status','Prev. entrega','Envio','Imprimir','Devolução']);
 d.querySelector('[data-pv-menu="layout"]').click();
 // 16/12/2026: + Localização e Monitorar (a Nota só com Notas fiscais "ver") e as três do cadastro do DaVinci.
 assert.equal(e.linhas().length,25);
 for(const k of ['status','envio','chamado','localizacao','logistica','categoria_venda','produtos_condicoes','centro_custo'])assert.ok(e.linhas().includes(k),k);
 for(const k of ['cliente','total','cep','nota'])assert.ok(!e.linhas().includes(k),k);
 d.querySelector('[data-pv-layout-all]').click();await settle();
 assert.equal(e.headers().length,27);
 for(const h of ['Cliente','Total (R$)','CEP','Nota','Número','Rastreamento'])assert.ok(!e.headers().includes(h),h);
 for(const h of ['Status','Envio','Chamado','Localização'])assert.ok(e.headers().includes(h),h);
 assert.ok(d.querySelector('th[data-column="logistica"]'),'16/12/2026: o Monitorar');
 assert.ok(d.querySelector('th[data-column="data"]').hasAttribute('data-ordem-th'),'com Layout, o cabeçalho arrasta');
 // Sem Layout: todas as abertas, na ordem de fábrica; o que estava guardado neste navegador não muda nada.
 const s=await setupConsulta({...EU_PEDIDOS,colunas:{pedidos:{ocultas:['cliente','total','cep'],sem_layout:true}}},{guardado});
 assert.deepEqual(s.headers(),['','Pedido marketplace','Data','Plataforma','Conta','Situação','Descrição','Código','Qtd','Produtos categoria','Categoria de venda','Produtos condições','Centro de custo','Status','Localização','Prev. entrega','Monitorar','Envio','Corte','Imprimir','Etiqueta','Tag de envio','Vídeo envio','Impressão','Vídeo devolução','Devolução','Chamado']);
 assert.equal(s.ultima().regras,true,'16/12/2026: as três do cadastro à vista, a lista vem com as regras');
 // 17/12/2026: sem o Layout, o Filtros (os Filtrar das colunas abertas; pedidos2-filtros-layout-m912.cjs) e o Envio da barra.
 assert.deepEqual(s.bar(),['Plataforma','Contas','Equipes','Situação (1)','Envio','Corte','Etiqueta','Data','Filtros','Atualizar']);
 assert.equal(s.d.querySelector('[data-pv-menu="layout"]'),null);
 assert.equal(s.d.querySelector('th[data-ordem-th]'),null);
 assert.equal(s.w.localStorage.getItem('erp.pedidos2.colunas'),guardado['erp.pedidos2.colunas'],'a escolha guardada fica como estava');
 // Uma tabela que o grupo não fechou (ou outra tabela fechada) não muda o Pedidos.
 const t=await setupConsulta({...EU_PEDIDOS,colunas:{estoque_movimentacao:{ocultas:['code'],sem_layout:true}}});
 assert.deepEqual(t.headers(),['','Pedido marketplace','Data','Cliente','Plataforma','Conta','Situação','Total (R$)','Status','Prev. entrega','Envio','Imprimir','Devolução']);
 assert.ok(t.d.querySelector('[data-pv-menu="layout"]'));
});

test('09/12 consulta: without Controle de Estoque "ver" there is nothing to print — no box to mark, no Imprimir column, no label read; with one team only the Equipes filter leaves; an error of the route says why and "Tentar de novo" reads again',async()=>{
 const semImprimir={...EU_PEDIDOS,permissions:{erp_pedidos:{view:true}}};
 const e=await setupConsulta(semImprimir,{prepara:f=>{f.opcoes={...CONSULTA_OPCOES,equipes:['1']};}}),d=e.d;
 // 17/12/2026 (Eduardo: "se marcar que e para ver e para ver", "não pode ter uma trava"): Status, Localização e Envio não
 // dependem mais do Controle de Estoque: o grupo dele não fecha, então Status e Envio vêm como na lista de fábrica.
 assert.deepEqual(e.headers(),['Pedido marketplace','Data','Cliente','Plataforma','Conta','Situação','Total (R$)','Status','Prev. entrega','Envio','Devolução']);
 assert.ok(d.querySelector('section.pv-consulta.pv-sem-pick'));
 assert.equal(d.querySelector('[data-pv-pick],[data-pv-pick-all],col.pv-col-pick,[data-pv-imprimir],[data-pv-etiquetas]'),null);
 assert.equal(d.querySelector('[data-pv-count]').textContent,'197 pedidos');
 // M-836: a Devolução (ligada por padrão) lê a data da devolução salva pela mesma rota da expedição; nada da etiqueta.
 assert.deepEqual(e.caminhos(),['/api/auth/me',CONSULTA_ROTA,'/api/pedidos-venda/expedicao','/api/pedidos-venda/logistica'],'sem coluna que peça a leitura da etiqueta (o Corte só é lido com o menu aberto)');
 assert.deepEqual(e.bar(),['Plataforma','Contas','Situação (1)','Envio','Corte','Etiqueta','Data','Layout','Atualizar']);
 d.querySelector('[data-pv-menu="layout"]').click();
 // 16/12/2026: + Monitorar. 17/12/2026 ("não pode ter uma trava"): + Status, Localização, Envio e Chamado, que deixaram de
 // pedir o Controle de Estoque "ver": a caixinha do grupo decide (só o Imprimir segue dele).
 assert.ok(!e.linhas().includes('imprimir'));
 for(const k of ['status','localizacao','envio','chamado'])assert.ok(e.linhas().includes(k),k);
 assert.equal(e.linhas().length,27);
 // O número encosta na borda (não há a caixinha de 34px antes dele).
 assert.equal(e.css(d.querySelector('td.pv-numero')).left,'0px');
 // Erros da rota: o motivo e o "Tentar de novo".
 const erro=async resp=>{const x=await setupConsulta(EU_PEDIDOS,{prepara:f=>{f.consultaResp=resp;}});return x;};
 const semTag=await erro([403,{detail:{code:'no_stock_tag'}}]);
 assert.equal(semTag.d.querySelector('.lst-erro').firstChild.textContent.trim(),'Você não tem tag de estoque: peça a um administrador.');
 assert.equal((await erro([403,{detail:{code:'erp_sem_acesso'}}])).d.querySelector('.lst-erro').firstChild.textContent.trim(),'Você não tem acesso aos pedidos.');
 assert.equal((await erro([401,{detail:'Not authenticated'}])).d.querySelector('.lst-erro').firstChild.textContent.trim(),'Sua sessão terminou. Entre de novo no DaVinci.');
 assert.equal((await erro([422,{detail:{code:'filtro_invalido',message:'Filtro inválido: situacoes.'}}])).d.querySelector('.lst-erro').firstChild.textContent.trim(),'Filtro inválido: situacoes.');
 const fora=await erro([503,{detail:{code:'pedidos_indisponiveis',message:'Não foi possível ler os pedidos agora.'}}]);
 assert.equal(fora.d.querySelector('.lst-erro').firstChild.textContent.trim(),'Não foi possível ler os pedidos agora.');
 assert.equal(fora.d.querySelectorAll('tr[data-pv-row]').length,0);
 fora.f.consultaResp=null;fora.d.querySelector('[data-pv-retry]').click();await settle();
 assert.equal(fora.d.querySelector('.lst-erro'),null);assert.equal(fora.d.querySelectorAll('tr[data-pv-row]').length,5);
});

test('10/12 consulta: the stock staff (Controle de Estoque "ver", no erp_pedidos) work in Pedidos without the Manutenção sub-tab — cost and value stay with the groups\' Pedidos',async()=>{
 // `colunas` = o que o /me manda para ele (services/acesso_colunas.da_pessoa, a trava do estoque de 10/12):
 // o Corte entra; Chamado, os vídeos, Total, CEP e Produtos categoria ficam fora; sem Layout. M-785 e M-786 (11/12): entra a
 // Plataforma e saem o Número e o Rastreamento, que a tela não tem mais.
 // 16/12/2026: a trava também fecha Localização, Monitorar e Nota e as três do cadastro do DaVinci (não são colunas de
 // trabalho do estoque).
 const trava={pedidos:{ocultas:['cep','chamado','produtos_categoria','total','video_devolucao','video_envio','devolucao','localizacao','logistica','nota','categoria_venda','produtos_condicoes','centro_custo'],sem_layout:true}};
 const so={...EU_PEDIDOS,permissions:{controle_estoque:{view:true,edit:true}},colunas:trava};
 const e=await setupConsulta(so),d=e.d;
 assert.equal(e.n.nivel(),'movimentacao');
 assert.ok(d.querySelector('section.pv-consulta[data-pv-consulta]'));
 assert.equal(d.querySelector('[data-pv-subaba]'),null,'sem a subaba Manutenção');
 assert.equal(d.getElementById('pv-subabas'),null);
 assert.ok(!e.caminhos().includes('/api/pedidos-venda/manutencao'));
 assert.deepEqual(e.headers(),['','Pedido marketplace','Data','Cliente','Plataforma','Conta','Situação','Descrição','Código','Qtd','Status','Prev. entrega','Envio','Corte','Imprimir','Etiqueta','Tag de envio','Impressão']);
 assert.equal(d.querySelector('[data-pv-menu="layout"]'),null,'sem o botão Layout');assert.ok(!e.bar().includes('Layout'));
 assert.ok(!e.caminhos().includes('/api/pedidos-venda/chamados'),'sem a coluna Chamado, nada de ler chamados');
 // Com o Pedidos dos grupos (erp_pedidos "ver"), as subabas continuam. O /me de verdade dele (Controle "ver" + tag)
 // traz erp_pedidos_estoque (erp_acesso.ve_pedidos_estoque): sem o Gerente da Pedidos (M-724, até o Eduardo decidir).
 // M-1015 (17/12/2026): a Manutenção pela linha dela (pedidos_manutencao; o /me: erp_manutencao), que a migração 0687
 // deu a quem tinha a Pedidos.
 const g=await setupConsulta({...EU_PEDIDOS,permissions:{...EU_PEDIDOS.permissions,pedidos_manutencao:{view:true}},erp_manutencao:true,erp_pedidos_estoque:true});
 assert.deepEqual([...g.d.querySelectorAll('[data-pv-subaba]')].map(b=>b.dataset.pvSubaba),['manutencao','pedidos']);
});

// 17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo", "se marcar que e para ver e para ver", "não pode
// ter uma trava"): a trava do estoque tira o Layout (arrumar as colunas), não o Filtrar das colunas de trabalho abertas.
// Com as duas frentes juntas, também a Descrição e o Código (o catálogo dos pedidos da cerca, lido com a caixa aberta).
test('17/12 consulta: the locked stock staff (no Layout) get the "Filtros" button with the Filtrar of their open work columns — Plataforma, Descrição, Código, Status na plataforma, Previsão de entrega and Tag de envio, never Total (the lock closes it) — no box to show a column and no handle; Previsão filters through DaVinci\'s route and lights the button; Código reads the catalog of the fence once, through the Filtros menu; the Envio of the bar too',async()=>{
 const trava={pedidos:{ocultas:['cep','chamado','produtos_categoria','total','video_devolucao','video_envio','devolucao','localizacao','logistica','nota','categoria_venda','produtos_condicoes','centro_custo'],sem_layout:true}};
 const so={...EU_PEDIDOS,permissions:{controle_estoque:{view:true,edit:true}},colunas:trava};
 const e=await setupConsulta(so),d=e.d;
 assert.equal(d.querySelector('[data-pv-menu="layout"]'),null,'sem o botão Layout');
 assert.deepEqual(e.bar(),['Plataforma','Contas','Equipes','Situação (1)','Envio','Corte','Etiqueta','Data','Filtros','Atualizar']);
 const box=e.menu('filtros');
 assert.deepEqual(e.linhas(),['plataforma','produtos','sku','status','previsao_entrega','tag_envio']);
 assert.equal(box.querySelector('input,.ordem-alca,.ordem-original,[data-pv-column],[data-pv-grupo]'),null);
 assert.equal(d.querySelector('[data-pv-layout-row="total"]'),null,'o Total a trava fecha');
 d.querySelector('[data-pv-layout-filter="previsao_entrega"]').click();await settle();
 assert.deepEqual([...d.querySelectorAll('[data-pv-layout-box="previsao_entrega"] [data-pv-lvalue]')].map(i=>[i.value,i.checked]),[['vencida',true],['hoje',true],['amanha',true],['depois',true],['sem',true]]);
 e.change(d.querySelector('[data-pv-layout-box="previsao_entrega"] [data-pv-lvalue][value="sem"]'),false);await settle();
 assert.deepEqual(e.ultima().previsao,{grupos:['vencida','hoje','amanha','depois'],de:null,ate:null});
 assert.ok(d.querySelector('[data-pv-menu="filtros"]').classList.contains('is-filtered'));
 assert.equal(d.querySelector('[data-pv-layout-filter="previsao_entrega"]').textContent,'Filtro ligado');
 // A Plataforma também, e as duas juntas na mesma leitura da rota do DaVinci.
 d.querySelector('[data-pv-layout-filter="plataforma"]').click();await settle();
 e.change(d.querySelector('[data-pv-layout-box="plataforma"] [data-pv-lvalue][value="ml"]'),false);await settle();
 assert.deepEqual([e.ultima().plataformas,e.ultima().previsao.grupos],[['shopee'],['vencida','hoje','amanha','depois']]);
 // O Código pelo Filtros: o catálogo dos pedidos da cerca (GET /api/pedidos-consulta/produtos) só com a caixa aberta, uma
 // leitura; as marcadas vão em `listas_skus` junto com os outros filtros ligados.
 assert.equal(e.calls(CATALOGO_ROTA).length,0,'o catálogo só com o Filtrar aberto');
 d.querySelector('[data-pv-layout-filter="sku"]').click();await settle();
 assert.equal(e.calls(CATALOGO_ROTA).length,1);
 e.type(d.querySelector('[data-pv-skuq="sku"]'),'dg090');
 assert.deepEqual([...d.querySelectorAll('[data-pv-layout-box="sku"] .pv-sku-opcao')].map(l=>l.textContent),['dg090.piCelular DG090','dg090.pi+a001.piKit DG090 + A001']);
 d.querySelector('[data-pv-lall="sku"]').click();await settle();
 assert.deepEqual(e.ultima().listas_skus,{sku:['dg090.pi','dg090.pi+a001.pi']});
 assert.deepEqual([e.ultima().plataformas,e.ultima().previsao.grupos],[['shopee'],['vencida','hoje','amanha','depois']]);
 assert.equal(d.querySelector('[data-pv-layout-filter="sku"]').textContent,'Filtro ligado');
 assert.equal(e.calls(CATALOGO_ROTA).length,1);
 assert.ok(e.caminhos().every(c=>[...SO_PEDIDOS,'/api/pedidos-venda/logistica',CATALOGO_ROTA].includes(c)),JSON.stringify(e.caminhos()));
 assert.deepEqual(e.n.barrados(),[]);
});

// 17/12/2026 (Eduardo, com o churchill de todas as colunas marcadas: "isso tem que se basear na configuração de grupo /
// porque eu marquei todos e mesmo assim nao apareceu", "se marcar que e para ver e para ver", "não pode ter uma trava"): o
// filtro Envio da barra também para quem só consulta, com a coluna Envio aberta no grupo (com ou sem o Controle de
// Estoque). Os modos vêm do DaVinci já na cerca da pessoa (pedido_logistica._para_a_consulta, test_pedidos_estoque_migracao).
const URGENTES_ROTA='/api/pedidos-venda/logistica/urgentes';
test('17/12 consulta: the Envio filter of the bar for who only consults (the Envio column open in the group, with or without Controle de Estoque) — read only when the menu opens, "Carregando…" meanwhile; a marked mode goes in the body of the DaVinci route with Situação kept; Agência is "all but the others"; with Monitorar only the orders of both; a read that fails says so; a group that closes Envio has no button and reads nothing',async()=>{
 const e=await setupConsulta(EU_PEDIDOS,{flex:true,hold:[URGENTES_ROTA],prepara:f=>{delete f.urgentes.flex;}}),d=e.d;
 const botao=()=>d.querySelector('[data-pv-menu="envio"]'),caixa=v=>e.option('data-pv-option','envio',v);
 const abre=()=>{if(!d.querySelector('[data-pv-menu-box="envio"]'))botao().click();return d.querySelector('[data-pv-menu-box="envio"]');};
 const marca=async(v,on)=>{abre();e.change(caixa(v),on);await settle();};
 const opcoes=box=>[...box.querySelectorAll('.catalog-bar-options label')].map(l=>[l.textContent,l.querySelector('input').checked]);
 assert.deepEqual(e.bar(),['Plataforma','Contas','Equipes','Situação (1)','Envio','Corte','Etiqueta','Data','Layout','Atualizar']);
 assert.match(botao().title,/Flex, Agência, Envio próprio ou Correios/);
 assert.equal(e.calls(URGENTES_ROTA).length,0,'com o menu fechado, nada é lido');
 // Abrir lê uma vez; até a resposta chegar, "Carregando…".
 abre();await settle();
 assert.equal(e.calls(URGENTES_ROTA).length,1);
 assert.equal(d.querySelector('[data-pv-menu-box="envio"] .catalog-bar-options').textContent,'Carregando…');
 e.f.release(URGENTES_ROTA);await settle();
 const box=d.querySelector('[data-pv-menu-box="envio"]');
 assert.deepEqual(opcoes(box),[['Flex',false],['Agência',false],['Envio próprio',false],['Correios',false]]);
 assert.equal(box.querySelector('.pv-log-nota').textContent,'Vale junto com a Situação e os outros filtros.');
 // Um modo marcado: os números dele na rota do DaVinci, com a Situação de sempre.
 await marca('flex',true);
 assert.deepEqual(e.ultima(),{numeros:['310854','311214'],situacoes:[6],offset:0,limit:50});
 assert.equal(botao().textContent.trim(),'Envio (1)');assert.ok(botao().classList.contains('is-filtered'));
 // Só a Agência: todos menos os pedidos dos outros modos.
 await marca('flex',false);await marca('agencia',true);
 assert.deepEqual(e.ultima(),{numeros_fora:['310854','311214','311299'],situacoes:[6],offset:0,limit:50});
 // Com o Monitorar marcado junto (em qualquer situação, como sempre com ele): só os pedidos dele que passam no Envio.
 await marca('agencia',false);await marca('flex',true);
 e.change(e.filter('logistica').querySelector('[data-pv-lvalue="logistica"][value="problemas"]'),true);await settle();
 assert.deepEqual(e.ultima(),{numeros:['310854'],offset:0,limit:50});
 assert.equal(e.calls(URGENTES_ROTA).length,1,'a mesma leitura serve ao Envio e ao Monitorar');
 assert.ok(!e.calls(URGENTES_ROTA).some(c=>c.params?.status==='1'),'quem consulta nunca pede o status de todos');
 assert.deepEqual(e.n.barrados(),[]);
 // A leitura que falha: o menu diz que não deu (e não fica em "Carregando…").
 const falha=await setupConsulta(EU_PEDIDOS,{flex:true,prepara:f=>{f.urgentesErro=true;}});
 falha.d.querySelector('[data-pv-menu="envio"]').click();await settle();
 assert.equal(falha.d.querySelector('[data-pv-menu-box="envio"] .catalog-bar-options').textContent,'Não foi possível ler agora.');
 // Sem o Controle de Estoque: o mesmo botão (só a coluna do grupo decide).
 const semEstoque=await setupConsulta({...EU_PEDIDOS,permissions:{erp_pedidos:{view:true}}},{flex:true});
 assert.ok(semEstoque.bar().includes('Envio'));
 // O grupo que fecha a coluna Envio: sem o botão e sem leitura, nem com o Atualizar.
 const fechada=await setupConsulta({...EU_PEDIDOS,colunas:{pedidos:{ocultas:['envio'],sem_layout:false}}},{flex:true});
 assert.equal(fechada.d.querySelector('[data-pv-menu="envio"]'),null);
 fechada.d.querySelector('[data-pv-refresh]').click();await settle();
 assert.equal(fechada.calls(URGENTES_ROTA).length,0);
});

test('11/12 consulta: the stock staff with the Layout released (israel, marrocos, londres) start on the same work columns, but have the Layout button with every consulta column to add; what they save in this browser wins',async()=>{
 // `colunas` = o que o /me manda (acesso_colunas.da_pessoa com erp_acesso.layout_liberado): nada fechado, Layout, `padrao`.
 const padrao=['data','cliente','plataforma','conta','situacao','produtos','sku','qtd','status','previsao_entrega','envio','corte','imprimir','etiqueta','tag_envio','impressao'];
 const livre={...EU_PEDIDOS,permissions:{controle_estoque:{view:true,edit:true}},colunas:{pedidos:{ocultas:[],sem_layout:false,padrao}}};
 const e=await setupConsulta(livre),d=e.d;
 assert.deepEqual(e.headers(),['','Pedido marketplace','Data','Cliente','Plataforma','Conta','Situação','Descrição','Código','Qtd','Status','Prev. entrega','Envio','Corte','Imprimir','Etiqueta','Tag de envio','Impressão']);
 assert.ok(d.querySelector('[data-pv-menu="layout"]'),'com o botão Layout');assert.ok(e.bar().includes('Layout'));
 d.querySelector('[data-pv-menu="layout"]').click();
 for(const k of ['total','cep','produtos_categoria','chamado','video_envio','video_devolucao'])assert.ok(e.linhas().includes(k),k);
 d.querySelector('[data-pv-layout-all]').click();await settle();
 for(const h of ['Total (R$)','CEP','Produtos categoria','Chamado'])assert.ok(e.headers().includes(h),h);
 assert.ok(d.querySelector('th[data-column="data"]').hasAttribute('data-ordem-th'),'com Layout, o cabeçalho arrasta');
 // A escolha guardada neste navegador vale sobre o padrão.
 const guardado={'erp.pedidos2.colunas':JSON.stringify({cliente:false,total:true})};
 const g=await setupConsulta(livre,{guardado});
 assert.ok(!g.headers().includes('Cliente'));assert.ok(g.headers().includes('Total (R$)'));assert.ok(g.headers().includes('Impressão'));
 // Sem `padrao` (quem consulta pelos grupos), as de fábrica, como antes.
 const t=await setupConsulta({...EU_PEDIDOS,colunas:{pedidos:{ocultas:[],sem_layout:false}}});
 assert.deepEqual(t.headers(),['','Pedido marketplace','Data','Cliente','Plataforma','Conta','Situação','Total (R$)','Status','Prev. entrega','Envio','Imprimir','Devolução']);
});

test('11/12 consulta: the warehouse staff (the server fences the list on Em aberto, Em digitação and Em andamento and says so in the /me) open with the three at once, without the factory filter on Em aberto, and the locked tab always asks for its own situations (it never trusts the fence alone); the Situação button still narrows to one; everybody else opens on Em aberto as always',async()=>{
 // `colunas` = o que o /me manda (acesso_colunas.da_pessoa: a trava do estoque com `situacoes`).
 const trava={pedidos:{ocultas:['cep','chamado','produtos_categoria','total','video_devolucao','video_envio','devolucao','categoria_venda','produtos_condicoes','centro_custo'],sem_layout:true,situacoes:[6,21,15]}};
 const opcoes={...CONSULTA_OPCOES,situacoes:[{id:6,nome:'Em aberto'},{id:15,nome:'Em andamento'},{id:21,nome:'Em digitação'}]};
 const e=await setupConsulta({...EU_PEDIDOS,colunas:trava},{prepara:f=>{f.opcoes=opcoes;}}),d=e.d;
 // A primeira leitura já sai sem o filtro de fábrica (só Em aberto): as três de uma vez. A aba travada MANDA as três
 // (revisão do 4a8c00ad): quem é liberado no cadastro com a aba aberta deixa de ser cercado pelo servidor na hora, e a
 // aba (que só relê o /me no F5) enchia de pedidos de todas as situações na releitura de cada minuto.
 const tres={situacoes:[6,21,15],offset:0,limit:50};
 assert.deepEqual(e.consultas().map(c=>c.body),[tres]);
 assert.ok(!('cerca' in e.ultima()),'a cerca é do servidor, a tela não manda');
 const botao=()=>d.querySelector('[data-pv-menu="situacao"]');
 assert.equal(botao().textContent.trim(),'Situação','sem contagem: nada marcado');
 // O menu são as três, na ordem do trabalho e sem "Sem situação" (a venda sem pedido fica fora da cerca dele), e ele
 // fica com uma só se quiser.
 e.menu('situacao');
 const caixas=doc=>[...doc.querySelectorAll('[data-pv-option="situacao"]')].map(c=>[c.value,c.closest('label').textContent.trim(),c.checked]);
 assert.deepEqual(caixas(d),[['6','Em aberto',false],['21','Em digitação',false],['15','Em andamento',false]]);
 e.change(e.option('data-pv-option','situacao','21'),true);await settle();
 assert.deepEqual(e.ultima(),{situacoes:[21],offset:0,limit:50});
 assert.equal(botao().textContent.trim(),'Situação (1)');
 // Desmarcando, volta às três; reler (o minuto, o Atualizar) não põe o Em aberto de volta nem tira as três do corpo.
 e.change(e.option('data-pv-option','situacao','21'),false);await settle();
 assert.deepEqual(e.ultima(),tres);
 d.querySelector('[data-pv-refresh]').click();await settle();
 assert.deepEqual(e.ultima(),tres);
 // Duas marcadas: só elas. As três marcadas: as três (nunca "sem filtro"), e o botão sem contagem, como nada marcado.
 if(!d.querySelector('[data-pv-menu-box="situacao"]'))e.menu('situacao');
 e.change(e.option('data-pv-option','situacao','15'),true);await settle();
 e.change(e.option('data-pv-option','situacao','6'),true);await settle();
 assert.deepEqual(e.ultima(),{situacoes:[15,6],offset:0,limit:50});
 assert.equal(botao().textContent.trim(),'Situação (2)');
 e.change(e.option('data-pv-option','situacao','21'),true);await settle();
 assert.deepEqual(e.ultima(),tres);
 assert.equal(botao().textContent.trim(),'Situação');
 // "Limpar" do menu: nada marcado, as três. E a busca pelo número também as leva (a aba velha de quem foi liberado
 // não acha o Atendido nem o Cancelado).
 d.querySelector('[data-pv-none="situacao"]').click();await settle();
 assert.deepEqual(e.ultima(),tres);
 e.type(d.querySelector('#pv-bar [name=query]'),'310854');await wait(280);await settle();
 assert.deepEqual(e.ultima(),{q:'310854',...tres});
 // Quem tem o Layout liberado (sem `situacoes` no /me) e quem só consulta: Em aberto de fábrica, como sempre.
 const padrao=['data','cliente','plataforma','conta','situacao','produtos','sku','qtd','status','previsao_entrega','envio','corte','imprimir','etiqueta','tag_envio','impressao'];
 const livre=await setupConsulta({...EU_PEDIDOS,colunas:{pedidos:{ocultas:[],sem_layout:false,padrao}}});
 assert.deepEqual(livre.consultas().map(c=>c.body),[{situacoes:[6],offset:0,limit:50}]);
 const consulta=await setupConsulta(EU_PEDIDOS);
 assert.deepEqual(consulta.consultas().map(c=>c.body),[{situacoes:[6],offset:0,limit:50}]);
 // Com a lista vazia (armazém sem pedido agora) o ERP não manda opções e manda o nome de todas as situações do Bling:
 // o menu dele continua nas três, não vira o de todas.
 const semPedido=await setupConsulta({...EU_PEDIDOS,colunas:trava},{prepara:f=>{f.consultaResp=[200,{items:[],total:0,offset:0,limit:50,
  situations:{6:'Em aberto',9:'Atendido',12:'Cancelado',15:'Em andamento',21:'Em digitação',83953:'Entregue'},opcoes:{...CONSULTA_OPCOES,situacoes:[]}}];}});
 semPedido.menu('situacao');
 assert.deepEqual(caixas(semPedido.d),[['6','Em aberto',false],['21','Em digitação',false],['15','Em andamento',false]]);
 // Quem não é travado continua com o menu de sempre (o que os pedidos trazem, A–Z, e "Sem situação").
 livre.menu('situacao');
 assert.deepEqual(caixas(livre.d).map(c=>c[0]),['6','21','sem']);
 // Uma lista vazia de situações não é trava (nada a abrir de uma vez): Em aberto, como sempre.
 const vazia=await setupConsulta({...EU_PEDIDOS,colunas:{pedidos:{ocultas:[],sem_layout:true,situacoes:[]}}});
 // 16/12/2026: sem Layout, todas as abertas à vista — também as três do cadastro do DaVinci (`regras`).
 assert.deepEqual(vazia.consultas().map(c=>c.body),[{situacoes:[6],offset:0,limit:50,regras:true}]);
});

test('11/12 consulta: who only consults has the same choice in the Data menu — the screen sends `data_por: "envio"` with De and Até to DaVinci\'s own route (the server swaps the period for the shipped orders, inside the person\'s fence) and never asks for the numbers; the Atualizar, the reading of every minute and the page keep it; the refusal of the period shows the server\'s sentence; the warehouse staff with the Layout locked have it too',async()=>{
 const e=await setupConsulta(EU_PEDIDOS),d=e.d,t=dataTela(e),v=envioTela(e);relogio(e,'2026-12-11T10:00:00-03:00');
 const sem={situacoes:[6],offset:0,limit:50},hoje={...sem,data_de:'2026-12-11',data_ate:'2026-12-11',data_por:'envio'};
 assert.deepEqual(e.consultas().map(c=>c.body),[sem]);
 t.abre();
 assert.deepEqual([...d.querySelectorAll('[data-pv-menu-box="data"] .pv-data-por label')].map(l=>l.textContent),['Dia da compra','Dia do envio']);
 assert.deepEqual(v.vale(),['compra']);assert.equal(t.botao().textContent.trim(),'Data');
 // Dia do envio sem De nem Até: nada a ler.
 e.change(v.dia('envio'),true);await settle();
 assert.equal(e.consultas().length,1);assert.equal(t.botao().textContent.trim(),'Data do envio');assert.equal(t.botao().classList.contains('is-filtered'),false);
 // Hoje: um pedido só, à rota do DaVinci, com o dia que vale e as datas; os números nunca passam pelo navegador.
 e.change(t.caixa('hoje'),true);await settle();
 assert.equal(e.consultas().length,2);assert.deepEqual(e.ultima(),hoje);
 assert.ok(!('enviados' in e.ultima())&&!('cerca' in e.ultima()),'os números e a cerca são do servidor');
 assert.ok(t.botao().classList.contains('is-filtered'));
 // O Atualizar e a releitura de cada minuto mantêm o dia do envio.
 d.querySelector('[data-pv-refresh]').click();await settle();
 assert.equal(e.consultas().length,3);assert.deepEqual(e.ultima(),hoje);
 e.w.eval('pvConsultaReler()');await settle();
 assert.equal(e.consultas().length,4);assert.deepEqual(e.ultima(),hoje);
 // A Próxima também; outro filtro junto volta à 1ª página.
 d.querySelector('[data-pv-page="1"]').click();await settle();assert.deepEqual(e.ultima(),{...hoje,offset:50});
 e.menu('situacao');e.change(e.option('data-pv-option','situacao','21'),true);await settle();
 assert.deepEqual(e.ultima(),{...hoje,situacoes:[6,21]});
 e.change(e.option('data-pv-option','situacao','21'),false);await settle();
 // A recusa do período (mais de 92 dias): a frase do servidor, com Tentar de novo.
 e.f.consultaResp=[422,{detail:{code:'filtro_invalido',message:PERIODO_GRANDE}}];
 t.abre();t.digita('de','2026-01-01');await settle();
 assert.deepEqual(e.ultima(),{...sem,data_de:'2026-01-01',data_ate:'2026-12-11',data_por:'envio'});
 assert.equal(v.erro(),`${PERIODO_GRANDE} Tentar de novo`);
 e.f.consultaResp=null;
 // De volta ao dia da compra: o corpo de sempre, sem `data_por`.
 t.abre();e.change(v.dia('compra'),true);await settle();
 assert.deepEqual(e.ultima(),{...sem,data_de:'2026-01-01',data_ate:'2026-12-11'});assert.equal(v.erro(),null);
 assert.equal(t.botao().textContent.trim(),'Data');
 // Limpar no dia do envio: sem datas, o corpo de fábrica (e a escolha fica).
 e.change(v.dia('envio'),true);await settle();
 d.querySelector('[data-pv-data-clear]').click();await settle();
 assert.deepEqual(e.ultima(),sem);assert.deepEqual(v.vale(),['envio']);
 // Do começo ao fim: a rota dos números (só de quem lê direto no ERP) nunca foi chamada e nada foi barrado.
 assert.deepEqual(v.enviados(),[]);
 assert.ok(e.caminhos().every(c=>[...SO_PEDIDOS,'/api/pedidos-venda/logistica','/api/pedidos-venda/chamados'].includes(c)),JSON.stringify(e.caminhos()));
 assert.deepEqual(e.n.barrados(),[]);
 assert.ok(!fs.readFileSync(path.join(assets,'nivel.js'),'utf8').includes(ENVIADOS_ROTA),'a rota dos números não é de quem só consulta');
 // O pessoal de armazém (o Layout travado, as três situações de uma vez): a mesma escolha, junto com a Situação.
 const trava={pedidos:{ocultas:['cep','chamado','produtos_categoria','total','video_devolucao','video_envio','devolucao','categoria_venda','produtos_condicoes','centro_custo'],sem_layout:true,situacoes:[6,21,15]}};
 const opcoes={...CONSULTA_OPCOES,situacoes:[{id:6,nome:'Em aberto'},{id:15,nome:'Em andamento'},{id:21,nome:'Em digitação'}]};
 const a=await setupConsulta({...EU_PEDIDOS,permissions:{controle_estoque:{view:true,edit:true}},colunas:trava},{prepara:f=>{f.opcoes=opcoes;}}),at=dataTela(a),av=envioTela(a);
 relogio(a,'2026-12-11T10:00:00-03:00');
 assert.equal(a.d.querySelector('[data-pv-menu="layout"]'),null,'sem o botão Layout');
 assert.deepEqual(a.consultas().map(c=>c.body),[{situacoes:[6,21,15],offset:0,limit:50}]); // a aba travada pede sempre as situações dela (11/12)
 at.abre();
 assert.deepEqual([...a.d.querySelectorAll('[data-pv-data-por]')].map(c=>[c.dataset.pvDataPor,c.checked]),[['compra',true],['envio',false]]);
 a.change(av.dia('envio'),true);await settle();a.change(at.caixa('hoje'),true);await settle();
 const doArmazem={situacoes:[6,21,15],data_de:'2026-12-11',data_ate:'2026-12-11',data_por:'envio',offset:0,limit:50};
 assert.deepEqual(a.ultima(),doArmazem);assert.equal(at.botao().textContent.trim(),'Data do envio');
 // "Em andamento + Dia do envio de hoje": o que a tela antiga chamava de enviados do dia.
 a.menu('situacao');a.change(a.option('data-pv-option','situacao','15'),true);await settle();
 assert.deepEqual(a.ultima(),{...doArmazem,situacoes:[15]});
 a.d.querySelector('[data-pv-refresh]').click();await settle();
 assert.deepEqual(a.ultima(),{...doArmazem,situacoes:[15]});
 assert.deepEqual(av.enviados(),[]);assert.deepEqual(a.n.barrados(),[]);
});

// ─── 11/12/2026 (Marco: "só admin e as equipes podem alterar, fazer essas coisas que botamos tudo em Produtos ... as
// 3 de vendas"): as três equipes de venda abrem o painel do pedido para o Alterar, o Incluir e o Tirar produto ───────
const EU_VENDAS={...EU_PEDIDOS,id:'u-israel',name:'israel',sales_teams:[102],erp_pedido_produtos:true};
test('11/12 consulta: the three sales teams open the order panel from the number — only Venda, Produtos and Alterações, read from DaVinci inside the fence (no client, no totals, nothing of the ERP) — and use Alterar, Incluir and the trash; who is not of a sales team keeps the number as text',async()=>{
 const KIT='2000016301250687',ML='2000019863142634';
 const e=await setupConsulta(EU_VENDAS,{prepara:f=>{f.altExtra['310854']=PODE_TUDO;}}),d=e.d;semEspera(e);
 assert.equal(e.n.nivel(),'movimentacao');
 // O número do pedido que já está no sistema vira o botão do painel (M-818: o cliente segue o número, o teste dele
 // fica no fim do arquivo). 14/12/2026: a Situação também abre o painel dela (o teste logo abaixo).
 const numero=e.row(KIT).querySelector('.pv-numero [data-pv-resumo]');
 assert.equal(numero.tagName,'BUTTON');assert.equal(numero.textContent,KIT);assert.match(numero.title,/ — clique para ver o resumo do pedido$/);
 assert.equal(e.row(KIT).querySelector('[data-copy]').dataset.copy,KIT);
 assert.equal(d.querySelector('[data-store-sale],[data-pv-status],[data-pv-envio],[data-pv-excel]'),null);
 // A cópia (sem pedido para alterar) continua só texto.
 const copias=[...d.querySelectorAll('tr[data-pv-row]')].filter(tr=>!tr.querySelector('[data-pv-resumo]'));
 for(const tr of copias)assert.equal(tr.querySelector('.pv-numero .pv-num').tagName,'SPAN');
 numero.click();await settle();
 // O painel: a venda, os produtos e as alterações. Nada do cliente, dos totais, do frete ou da situação lida à parte.
 assert.equal(e.panel().querySelector('h2').textContent.trim(),`Pedido ${KIT}`);
 assert.deepEqual([...e.panel().querySelectorAll('.pv-grupo-titulo')].map(h=>h.textContent),['Venda','Produtos','Alterações']);
 // M-888: em duas abas (a Venda na Pedido; os produtos e as alterações na Produto); sem a Cupom (a consulta não vê o total).
 assert.deepEqual([...e.panel().querySelectorAll('[role=tab]')].map(b=>b.textContent),['Pedido','Produto']);assert.equal(e.abaPainel('cupom'),null);
 assert.deepEqual(['pedido','produto'].map(id=>[...e.abaPainel(id).querySelectorAll('.pv-grupo-titulo')].map(h=>h.textContent)),[['Venda'],['Produtos','Alterações']]);
 assert.deepEqual(['pedido','produto'].map(id=>e.abaPainel(id).hidden),[false,true]);e.aba('produto').click();assert.deepEqual(['pedido','produto'].map(id=>e.abaPainel(id).hidden),[true,false]);
 e.w.eval("pvAbaTrocar('cupom')");assert.equal(e.aba('produto').getAttribute('aria-selected'),'true','nem por outro caminho');
 assert.equal(campoDe(e,'Número'),undefined,'M-787: sem o número do sistema');assert.doesNotMatch(e.panel().textContent,/310854/);assert.equal(campoDe(e,'Pedido marketplace'),KIT);
 assert.equal(campoDe(e,'Nome'),undefined);assert.equal(campoDe(e,'Endereço'),undefined);assert.equal(campoDe(e,'Total da venda'),undefined);assert.equal(campoDe(e,'Frete da plataforma'),undefined);
 assert.doesNotMatch(e.panel().textContent,/Cliente Marquezini|Rua X|01310/);
 assert.deepEqual(e.calls(RESUMO_ROTA).map(c=>[c.method,c.params,c.credentials]),[['GET',{channel:'ml',store:MARQUEZINI,number:KIT},'same-origin']]);
 assert.equal(e.calls('/api/pedidos-venda/310854/alteracoes').length,1);
 assert.deepEqual(e.caminhos().filter(c=>c.startsWith('/api/erp-local/')||/\/(frete|situacoes|cupom)$/.test(c)),[]);
 assert.deepEqual(e.n.barrados(),[]);
 // Os produtos com o valor de cada linha, o estoque, o "Alterar" em todos, o "Incluir" e a lixeira.
 assert.deepEqual(linhasDosProdutos(e).filter(r=>r[0]==='pv-item'),[
  ['pv-item','Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosab112.16.20.24 · sem estoque · Alterar','1','639,73',''],
  ['pv-item','Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Pretob115.16.20.24 · estoque 7 · Alterar','1','678,88','']]);
 assert.ok(e.panel().querySelector('[data-pv-incluir]'));assert.equal(e.panel().querySelectorAll('[data-pv-tirar]').length,2);
 // Alterar: a busca com saldo e a troca pelas rotas de sempre do DaVinci, com a sessão da pessoa.
 e.panel().querySelector('[data-pv-alterar]').click();
 e.type(e.panel().querySelector('[data-pv-trocar-q]'),'b111.16.20');await settle();
 assert.deepEqual(e.calls('/api/pedidos-venda/310854/produtos-com-estoque').at(-1).params,{q:'b111.16.20',quantidade:'1',sem:'b112.16.20.24'});
 e.change(e.panel().querySelector('[data-pv-trocar-item="b111.16.20.24"]'),true);
 e.panel().querySelector('[data-pv-trocar-salvar]').click();await settle();
 const posts=e.calls('/api/pedidos-venda/310854/trocar-produto');
 assert.deepEqual(posts.map(c=>[c.method,c.body,c.credentials]),[['POST',{sku_antes:'b112.16.20.24',sku_depois:'b111.16.20.24'},'same-origin']]);
 assert.match(posts[0].headers['Idempotency-Key'],/^[0-9a-f-]{36}$/);
 assert.equal(e.notice(),`Produto trocado no pedido ML ${KIT}.`);
 assert.match(linhasDosProdutos(e)[0][1],/^Kit Malas Onda P7 tamanho 16\.20\.24 Polegadas - Azul Clarob111\.16\.20\.24/);
 assert.deepEqual(e.panelRows().slice(-1),[['29/11/202617:42','harry potter',ALTERACAO.texto]]);
 assert.deepEqual(e.n.barrados(),[]);
 // Fora da cerca (ou o pedido sumiu): a rota responde 404 e o painel diz que não leu; nada de botão para alterar.
 e.key(d.body,'Escape');assert.equal(e.panel(),null);
 e.f.resumoResp=[404,{detail:{code:'pedido_nao_encontrado',message:'Pedido não encontrado.'}}];e.f.altResp=[404,{detail:{code:'pedido_nao_encontrado',message:'Pedido não encontrado.'}}];
 e.row(KIT).querySelector('[data-pv-resumo]').click();await settle();
 assert.equal(e.panel().querySelectorAll('[data-pv-alterar],[data-pv-incluir],[data-pv-tirar]').length,0);
 assert.match(e.panel().textContent,/Não foi possível ler agora\./);
 // Quem só consulta e não é de equipe de venda (o pessoal do estoque): o número continua texto e o portão da tela
 // não deixa passar as rotas do painel.
 const estoque=await setupConsulta(EU_PEDIDOS);
 assert.equal(estoque.d.querySelector('[data-pv-resumo],[data-pv-situacoes]'),null);assert.equal(estoque.row(KIT).querySelector('.pv-numero .pv-num').tagName,'SPAN');
 await assert.rejects(estoque.w.fetch('/api/pedidos-venda/310854/alteracoes'),/Fora do acesso desta tela/);
 await assert.rejects(estoque.w.fetch(`${RESUMO_ROTA}?channel=ml&store=x&number=${KIT}`),/Fora do acesso desta tela/);
 assert.deepEqual(estoque.n.barrados(),['/api/pedidos-venda/310854/alteracoes',RESUMO_ROTA]);
 // A equipe de venda só passa as rotas do painel dela: o frete e o ERP continuam fora.
 await assert.rejects(e.w.fetch('/api/pedidos-venda/310854/frete'),/Fora do acesso desta tela/);
 await assert.rejects(e.w.fetch(`/api/erp-local/store-sales/resumo?number=${KIT}`),/Fora do acesso desta tela/);
});

// ─── 14/12/2026 (Marco: "tem que deixar as equipes mudar a situação" / "as 3 equipes vão poder fazer isso") ───────────
test('14/12 consulta: the three sales teams open "Situações do pedido" from the Situação cell and use Mudar situação by the DaVinci routes (nothing of the ERP); who is not of a sales team keeps the text and the routes stay shut',async()=>{
 const KIT='2000016301250687';
 const NO_CANCELAMENTO={situacao:{id:83955,nome:'Aguardando Cancelamento'},destinos:[{id:9,nome:'Atendido'},{id:12,nome:'Cancelado'},{id:6,nome:'Em aberto'}],pode_mudar:true,motivo:null,pela_janela:false,pecas:[]};
 const e=await setupConsulta(EU_VENDAS,{prepara:f=>{f.sit['310854']=NO_CANCELAMENTO;}}),d=e.d,P=()=>e.panel();semEspera(e);
 // A Situação do pedido que já tem número no sistema vira o botão do painel; a da cópia continua texto.
 const botao=e.row(KIT).querySelector('[data-pv-situacoes]');
 assert.equal(botao.tagName,'BUTTON');assert.equal(botao.title,'Clique para ver as situações do pedido');
 for(const tr of [...d.querySelectorAll('tr[data-pv-row]')].filter(tr=>!tr.querySelector('[data-pv-resumo]')))assert.equal(tr.querySelector('[data-pv-situacoes]'),null);
 botao.click();await settle();
 assert.equal(P().querySelector('h2').textContent.trim(),`Situações do pedido ${KIT}`);
 assert.deepEqual(e.calls('/api/pedidos-venda/310854/situacoes').map(c=>[c.method,c.credentials]),[['GET','same-origin']]);
 const sel=()=>P().querySelector('[data-pv-mudar-para]'),salvar=()=>P().querySelector('[data-pv-mudar-salvar]');
 assert.match(P().querySelector('.pv-mudar').textContent,/Situação atualAguardando Cancelamento/);
 assert.deepEqual([...sel().options].map(o=>o.textContent),['Escolha a nova situação…','Atendido','Cancelado','Em aberto']);
 // Em aberto: a pergunta e o POST de sempre (quem dá os dois passos é o DaVinci); a lista acompanha.
 sel().value='6';e.change(sel());e.type(P().querySelector('[data-pv-mudar-obs]'),'cliente confirmou');salvar().click();
 assert.equal(P().querySelector('[data-pv-mudar-pergunta]').textContent,'Mudar de Aguardando Cancelamento para Em aberto?');
 P().querySelector('[data-pv-mudar-confirmar]').click();await settle();
 assert.deepEqual(e.calls('/api/pedidos-venda/310854/situacao').map(c=>[c.method,c.body,c.credentials]),[['POST',{de:83955,para:6,observacao:'cliente confirmou'},'same-origin']]);
 assert.equal(e.notice(),`Situação do pedido ML ${KIT} mudada para Em aberto.`);
 assert.equal(e.row(KIT).querySelector('[data-pv-situacoes]').textContent,'Em aberto');
 // O destino preso (a devolução, que é do administrador; ou a M-304): a frase, o botão desligado e nada de "Abrir produto".
 e.f.sit['310854']={...NO_CANCELAMENTO,situacao:{id:6,nome:'Em aberto'},destinos:[{id:15,nome:'Em andamento',bloqueado:true,motivo_bloqueio:'A devolução deste pedido (peças, estoque e chamado) é feita pelo administrador.',produto_bloqueio:'b112.16.20.24'}]};
 e.key(d.body,'Escape');e.row(KIT).querySelector('[data-pv-situacoes]').click();await settle();
 sel().value='15';e.change(sel());
 assert.ok(salvar().disabled);assert.equal(P().querySelector('[data-pv-mudar-bloqueio]').textContent,'A devolução deste pedido (peças, estoque e chamado) é feita pelo administrador.');
 assert.equal(P().querySelector('[data-open-product]'),null);
 // Nada do ERP saiu do navegador (as ocorrências do leitor são de quem abre o Pedidos inteiro): só ficou barrado.
 assert.deepEqual(e.caminhos().filter(c=>c.startsWith('/api/erp-local/')),[]);
 assert.deepEqual([...new Set(e.n.barrados())],['/api/erp-local/store-sales/ocorrencias']);
 // O pessoal do estoque (consulta, sem equipe de venda): a Situação é texto e as duas rotas não passam.
 const estoque=await setupConsulta(EU_PEDIDOS);
 assert.equal(estoque.d.querySelector('[data-pv-situacoes]'),null);
 await assert.rejects(estoque.w.fetch('/api/pedidos-venda/310854/situacoes'),/Fora do acesso desta tela/);
 await assert.rejects(estoque.w.fetch('/api/pedidos-venda/310854/situacao',{method:'POST'}),/Fora do acesso desta tela/);
});

// ─── 14/12/2026 (Marco: "a parte de reembolso tem que ser incluída pra eles também") ────────────────────────────────
test('14/12 consulta: with the Reembolsos subtab (Pedidos + Reembolso of the groups) the list gets the Reembolso column — the signed sum read from DaVinci, the cell opens "Reembolsos do pedido"; without the permission no column and the route stays shut',async()=>{
 const KIT='2000016301250687';
 const EU_REEMBOLSO={...EU_VENDAS,permissions:{...EU_VENDAS.permissions,reembolso:{view:true,edit:true}}};
 const e=await setupConsulta(EU_REEMBOLSO,{prepara:f=>{f.reembolso={'310854':{valor:-70,n:1,pedido_bling:'310854',pedido_marketplace:KIT}};}}),d=e.d;semEspera(e);
 assert.ok([...d.querySelectorAll('thead th')].some(th=>th.dataset.column==='reembolso'),'a coluna vem marcada, como no Pedidos inteiro');
 const soma=e.calls('/api/pedidos-venda/reembolso');
 assert.equal(soma.length,1);assert.equal(soma[0].method,'POST');assert.ok(soma[0].body.numeros.includes('310854'));
 const celula=e.row(KIT).querySelector('[data-pv-reembolso-abrir]');
 assert.equal(celula.tagName,'BUTTON');assert.equal(celula.dataset.pvReembolsoAbrir,KIT);assert.equal(celula.textContent,'-70,00');
 // M-1050: o aria-label com o nome da plataforma que a venda traz ("ML" no dublê) + o nº; a chave acima não muda.
 assert.equal(celula.getAttribute('aria-label'),'Reembolsos do pedido ML 2000016301250687');
 assert.deepEqual(e.n.barrados(),[]);
 // Sem o Reembolso dos grupos: nem a coluna (no Layout também não) nem a rota.
 const sem=await setupConsulta(EU_VENDAS);
 assert.equal(sem.d.querySelector('th[data-column="reembolso"],[data-pv-reembolso-abrir]'),null);
 sem.d.querySelector('[data-pv-menu="layout"]').click();
 assert.ok(!sem.linhas().includes('reembolso'));
 assert.equal(sem.calls('/api/pedidos-venda/reembolso').length,0);
 await assert.rejects(sem.w.fetch('/api/pedidos-venda/reembolso',{method:'POST'}),/Fora do acesso desta tela/);
});

test('09/12 consulta: which screen opens — Pedidos for who came by it (#orders) or has no Estoque; the ERP menus, the back button and the quick search do nothing; without erp_pedidos nothing of it is asked',async()=>{
 // Com o Estoque e o Pedidos, vindo pelo Pedidos: a lista (e nada da Movimentação é pedido).
 const dois=await setupConsulta({...EU_PEDIDOS,erp_movimentacao:true});
 assert.equal(dois.d.getElementById('title').textContent,'Pedidos');
 assert.deepEqual(dois.caminhos(),['/api/auth/me',CONSULTA_ROTA,EXP_ROTA,'/api/pedidos-venda/logistica']);
 // Só com o Pedidos, vindo por outro endereço: a lista, e o endereço passa a ser o dela.
 const so=await setupConsulta(EU_PEDIDOS,{address:'http://127.0.0.1:8765/erp?embed=1#products'});
 assert.equal(so.d.getElementById('title').textContent,'Pedidos');assert.equal(so.w.location.hash,'#orders/store');
 assert.equal(so.d.querySelectorAll('tr[data-pv-row]').length,5);
 // Menu, Voltar, Atualizar do canto e busca rápida do ERP: nada abre, nada é pedido.
 const antes=so.f.calls.length;
 for(const sel of ['nav [data-page="products"]','#back','#refresh','[data-top-menu]'])so.d.querySelector(sel)?.click();
 await settle();
 assert.equal(so.d.getElementById('title').textContent,'Pedidos');assert.equal(so.f.calls.length,antes);
 // Uma rota do ERP pedida por engano nem sai do navegador.
 await assert.rejects(so.w.fetch('/api/erp-local/state'),/Fora do acesso desta tela/);
 await assert.rejects(so.w.fetch('/api/erp-local/store-sales/lista',{method:'POST',body:'{}'}),/Fora do acesso desta tela/);
 assert.deepEqual(so.n.barrados(),['/api/erp-local/state','/api/erp-local/store-sales/lista']);
 // Sem o erp_pedidos (e sem o resto): nada abre e a rota não é pedida.
 const nada=await setupConsulta({...EU_PEDIDOS,erp_pedidos:false});
 assert.equal(nada.n.nivel(),'nenhum');assert.deepEqual(nada.caminhos(),['/api/auth/me']);
 assert.equal(nada.d.querySelector('table.pv-grid'),null);
});

// ─── M-785, M-786 e M-787 (11/12/2026, prévias aprovadas pelo dono com fotos) ──────────────────────────────────────
test('M-785: Plataforma is a column of its own right before Conta — only the mark, centred, with the name in the tip; a platform with no mark shows a grey circle with its initial; with no platform, "—"; Conta shows only the account name; the Excel takes both; the copy buttons line up one under the other',async()=>{
 const e=await setup({prepara(f){
  f.vendas=[...f.vendas,{...f.vendas[0],number:'KABUM-1',channel:'kabum',store_id:'9001',store:'kabum oficial',plataforma:'KaBuM!',bling_number:'311901'},{...f.vendas[0],number:'SEM-PLAT-1',channel:'',store_id:'9002',store:'avulsa',plataforma:'',bling_number:'311902'}];
 }}),d=e.d;
 const titulos=e.headers();assert.equal(titulos[titulos.indexOf('Conta')-1],'Plataforma');
 assert.equal(e.css(d.querySelector('table.pv-grid col.pv-col-plataforma')).width,'84px');
 // O símbolo de sempre, só ele, com o nome na dica.
 const shopee=e.cell('261130KQCTTCRB','Plataforma');
 assert.ok(shopee.classList.contains('pv-plataforma'));assert.equal(shopee.title,'Shopee');assert.ok(shopee.querySelector('.store-mark[title="Shopee"]'));assert.equal(shopee.querySelector('.pv-conta-nome'),null);
 assert.equal(e.css(shopee).textAlign,'center');assert.equal(e.css(d.querySelector('th[data-column="plataforma"]')).textAlign,'center');
 // Plataforma sem símbolo: a bolinha cinza com a inicial. Sem plataforma: "—".
 const kabum=e.cell('KABUM-1','Plataforma'),bolinha=kabum.querySelector('.pv-plataforma-inicial');
 assert.equal(kabum.title,'KaBuM!');assert.equal(bolinha.textContent,'K');assert.equal(bolinha.getAttribute('aria-label'),'KaBuM!');assert.equal(kabum.querySelector('.store-mark'),null);
 assert.deepEqual([e.css(bolinha).borderRadius,e.css(bolinha).backgroundColor,e.css(bolinha).width],['50%','rgb(229, 231, 235)','18px']);
 assert.equal(e.cell('SEM-PLAT-1','Plataforma').textContent,'—');assert.equal(e.cell('SEM-PLAT-1','Plataforma').title,'');
 // A Conta: só o nome; a dica segue "Plataforma · Conta".
 const conta=e.cell('261130KQCTTCRB','Conta');assert.equal(conta.textContent,'vortan');assert.equal(conta.title,'Shopee · vortan');assert.equal(conta.querySelector('.store-mark,svg'),null);
 assert.equal(e.cell('KABUM-1','Conta').title,'KaBuM! · kabum oficial');
 // Esconder a Plataforma no Layout não mexe na Conta; o Excel leva as duas à vista, a Plataforma antes.
 d.querySelector('[data-pv-excel]').click();await settle();
 const colunas=e.calls('/api/erp-local/store-sales/excel').at(-1).body.colunas;assert.equal(colunas[colunas.indexOf('conta')-1],'plataforma');
 e.menu('layout');e.change(d.querySelector('[data-pv-column="plataforma"]'),false);await settle();
 assert.ok(!e.headers().includes('Plataforma'));assert.ok(e.headers().includes('Conta'));assert.equal(e.cell('261130KQCTTCRB','Conta').textContent,'vortan');
 // O botão de copiar alinhado: o número de cada linha com a largura do maior da página (aqui, 7px por letra).
 assert.match(realCss,/\.pv-pedido>\.pv-num\{flex:0 1 var\(--pv-num-l,auto\);min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap\}/);
 const real=e.w.HTMLElement.prototype.getBoundingClientRect;
 e.w.HTMLElement.prototype.getBoundingClientRect=function(){if(this.matches('.pv-pedido>.pv-num')){const width=7*this.textContent.length;return {width,height:16,top:0,left:0,right:width,bottom:16,x:0,y:0};}return real.call(this);};
 d.querySelector('[data-pv-refresh]').click();await settle();
 const maior=Math.max(...[...d.querySelectorAll('tbody .pv-pedido>.pv-num')].map(n=>n.textContent.length));
 assert.equal(d.querySelector('table.pv-grid').style.getPropertyValue('--pv-num-l'),`${7*maior}px`);
 for(const tr of d.querySelectorAll('tr[data-pv-row]')){const num=tr.querySelector('.pv-pedido>.pv-num'),copiar=tr.querySelector('.pv-pedido>.pv-copiar');if(copiar)assert.equal(num.nextElementSibling,copiar,'o botão logo depois do número');}
});

test('M-786: the Layout shows the columns in 6 groups (Pedido, Estoque, Logística, Envio, Devolução, Problemas: M-911) — a title row with a box that ticks or clears the whole group and is ticked only when all of it is, the columns indented under it and a thin line between groups; a column is dragged only inside its group; the saved order of before is read back with every column in its group',async()=>{
 const antiga=['conta','reembolso','data','chamado','cliente','total','situacao','status','envio','localizacao','logistica','previsao_entrega','corte','numero','produtos','sku','rastreamento'];
 const e=await m469({guardado:{[M469_ORDEM]:JSON.stringify(antiga)}}),{d,w}=e;
 // A ordem guardada antes dos grupos (com o Número e o Rastreamento, que saíram): cada coluna no grupo dela, na ordem
 // que a pessoa tinha lá dentro; as que faltavam entram depois da vizinha de fábrica; ler não grava.
 const lidas=e.linhas();assert.equal(e.guardado(),JSON.stringify(antiga));
 assert.deepEqual(lidas.slice(0,7),['conta','data','cliente','cep','plataforma','total','situacao']);
 // M-911: a ordem guardada antes do grupo Problemas (Reembolso e Chamado no meio das outras) volta sozinha a ele.
 assert.deepEqual(lidas.slice(-4),['video_devolucao','devolucao','reembolso','chamado']);
 assert.deepEqual(lidas.filter(k=>M786_GRUPOS.logistica.includes(k)),['status','localizacao','logistica','previsao_entrega']);
 assert.equal(lidas.length,30);assert.ok(!lidas.includes('numero')&&!lidas.includes('rastreamento'));
 for(const [id,chaves] of Object.entries(M786_GRUPOS))assert.deepEqual([...lidas].filter(k=>chaves.includes(k)).sort(),[...chaves].sort(),id);
 // Os 6 grupos, na ordem fixa: o título com a caixinha, as colunas recuadas embaixo, o traço fino entre eles.
 const grupos=()=>[...e.layout().querySelectorAll('.pv-layout-grupo')];
 assert.deepEqual(grupos().map(g=>[g.dataset.pvLayoutGrupo,g.querySelector('.pv-layout-titulo label').textContent,g.querySelectorAll('[data-pv-layout-row]').length]),[['pedido','Pedido',7],['estoque','Estoque',7],['logistica','Logística',4],['envio','Envio',8],['devolucao','Devolução',2],['problemas','Problemas',2]]);
 assert.ok(grupos().every(g=>g.firstElementChild.matches('.p2-layout-row.pv-layout-titulo')&&!g.firstElementChild.querySelector('.ordem-alca,[data-pv-layout-filter]')));
 assert.ok([...e.layout().querySelectorAll('[data-pv-layout-row]>label')].every(l=>l.classList.contains('p2-layout-sub')),'as colunas recuadas');
 assert.match(realCss,/\.pv-layout-grupo\+\.pv-layout-grupo\{margin-top:4px;border-top:1px solid rgb\(229,231,235\);padding-top:4px\}/);
 assert.equal(e.css(grupos()[1]).borderTopWidth,'1px');assert.equal(e.css(grupos()[0]).borderTopWidth,'0px');
 // A caixinha do grupo: marcada só com todas as colunas dele marcadas; o clique marca ou desmarca o grupo inteiro.
 const caixa=id=>e.layout().querySelector(`[data-pv-grupo="${id}"]`),marcadas=id=>M786_GRUPOS[id].filter(k=>d.querySelector(`[data-pv-column="${k}"]`).checked);
 assert.deepEqual(['pedido','estoque','logistica','envio','devolucao','problemas'].map(id=>caixa(id).checked),[false,false,false,false,false,false]);
 e.change(caixa('logistica'),true);await settle();
 assert.equal(caixa('logistica').checked,true);assert.deepEqual(marcadas('logistica'),M786_GRUPOS.logistica);
 const titulos=e.headers(),i=titulos.indexOf('Status');assert.deepEqual(titulos.slice(i,i+4),['Status','Localização','Monitorar','Prev. entrega'],'as do grupo lado a lado, na ordem da pessoa');
 e.change(d.querySelector('[data-pv-column="localizacao"]'),false);await settle();assert.equal(caixa('logistica').checked,false,'faltando uma, a do grupo desmarca');
 e.change(caixa('logistica'),true);await settle();e.change(caixa('logistica'),false);await settle();
 assert.deepEqual(marcadas('logistica'),[]);assert.ok(!e.headers().includes('Status'));assert.deepEqual(marcadas('pedido').length>0,true,'os outros grupos não mudam');
 assert.equal(JSON.parse(w.localStorage.getItem(M469_COLUNAS)).status,false,'a escolha fica neste navegador');assert.equal(e.guardado(),JSON.stringify(antiga),'marcar não mexe na ordem');
 // Arrastar: só dentro do grupo. A Situação até o alto do Pedido; puxada para dentro do Estoque, para no fim do Pedido.
 await e.leva(e.alca('situacao'),'conta');
 assert.deepEqual(e.linhas().slice(0,7),['situacao','conta','data','cliente','cep','plataforma','total']);assert.deepEqual(e.linhas().slice(7),lidas.slice(7),'os outros grupos como estavam');
 await e.leva(e.alca('situacao'),'qtd');
 assert.deepEqual(e.linhas().slice(0,7),['conta','data','cliente','cep','plataforma','total','situacao']);assert.deepEqual(e.linhas().slice(7),lidas.slice(7));
 const guardada=JSON.parse(e.guardado());assert.equal(guardada.length,30);assert.deepEqual(guardada,e.linhas());
 // "Ordem original": a de fábrica, grupo a grupo.
 e.layout().querySelector('[data-pv-ordem-original]').click();await settle();assert.equal(e.guardado(),null);assert.deepEqual(e.linhas(),m469Fabrica);
});

test('M-911: the group Problemas (Reembolso, on by default, and Chamado) closes the Layout, after Devolução (Vídeo devolução and Devolução); its box ticks both; the column Estoque is gone from the table, the Layout and the Excel, even for who had it saved',async()=>{
 const e=await m469({guardado:{[M469_COLUNAS]:'{"estoque":true,"qtd":true,"chamado":false}',[M469_ORDEM]:JSON.stringify(['estoque','qtd','sku','produtos','chamado','reembolso','devolucao'])}}),{d,w}=e;
 // Quem tinha a Estoque marcada (e na ordem dela): a chave é ignorada, a Quantidade continua.
 assert.ok(e.colunas().includes('qtd'));assert.ok(!e.colunas().includes('estoque'));assert.ok(!e.headers().includes('Estoque'));
 assert.ok(!e.linhas().includes('estoque'));assert.equal(e.layout().querySelector('[data-pv-column="estoque"]'),null);
 const grupo=id=>[...e.layout().querySelectorAll(`[data-pv-layout-grupo="${id}"] [data-pv-layout-row]`)].map(l=>[l.querySelector('label').textContent,l.querySelector('input').checked]);
 assert.deepEqual([...e.layout().querySelectorAll('[data-pv-grupo]')].map(c=>c.closest('label').textContent),['Pedido','Estoque','Logística','Envio','Devolução','Problemas']);
 assert.deepEqual(grupo('devolucao'),[['Vídeo devolução',false],['Devolução',true]]);
 // A ordem que a pessoa tinha lá dentro (o Chamado antes do Reembolso) vai junto para o grupo novo.
 assert.deepEqual(grupo('problemas'),[['Chamado',false],['Reembolso',true]]);
 assert.deepEqual(grupo('estoque').map(c=>c[0]),['Quantidade','Produtos categoria','Categoria de venda','Produtos condições','Centro de custo','Código','Descrição']);
 assert.equal(e.layout().querySelector('[data-pv-grupo="problemas"]').closest('label').title,'Marcar ou desmarcar todas as colunas de Problemas');
 // O Chamado segue com o Filtrar; o Reembolso, com a dica.
 assert.ok(e.layout().querySelector('[data-pv-layout-filter="chamado"]'));assert.ok(e.layout().querySelector('[data-pv-layout-row="reembolso"]>label').title);
 e.change(e.layout().querySelector('[data-pv-grupo="problemas"]'),true);await settle();
 assert.deepEqual(e.headers().slice(-3),['Devolução','Chamado','Reembolso']);assert.equal(e.layout().querySelector('[data-pv-grupo="problemas"]').checked,true);
 const salvo=JSON.parse(w.localStorage.getItem(M469_COLUNAS));assert.equal('estoque' in salvo,false);assert.deepEqual([salvo.chamado,salvo.reembolso,salvo.qtd],[true,true,true]);
 const excel=await e.excel();assert.ok(excel.includes('qtd')&&!excel.includes('estoque'));assert.deepEqual(excel.slice(-2),['chamado','reembolso']);
 // O Layout inteiro marcado também não a traz de volta.
 e.layout().querySelector('[data-pv-layout-all]').click();await settle();await settle();assert.ok(!e.headers().includes('Estoque'));
});

test('M-787: "Alterar cliente e endereço" at the top of the panel opens the eleven fields with what the sale window has; typing survives a redraw; a refusal loses nothing; Salvar sends them to the ERP only, the panel shows the new data and reads again, and the list is read again; Cancelar and Esc close the box first; who only follows has no button; clicking the same number again closes the panel',async()=>{
 const e=await setup(),d=e.d,KIT='2000016301250687';e.f.comprador=JSON.parse(JSON.stringify(M787_FICHA));
 const abrir=()=>e.cell(KIT,'Pedido marketplace').querySelector('[data-pv-resumo]').click();
 const botao=()=>e.panel().querySelector('[data-pv-comprador]'),campo=n=>e.panel().querySelector(`[data-pv-comprador-campo="${n}"]`),caixa=()=>e.panel().querySelector('[data-pv-comprador-caixa]');
 abrir();await settle();
 assert.equal(botao().title,'Corrigir o cliente e o endereço de entrega desta venda. Fica guardado só aqui.');assert.equal(caixa(),null);
 botao().click();await settle();
 assert.equal(botao(),null);assert.equal(e.abaPainel('pedido').firstElementChild,caixa(),'no alto da aba Pedido');
 assert.deepEqual([...caixa().querySelectorAll('[data-pv-comprador-campo]')].map(i=>[i.closest('label').querySelector('.pv-rotulo').textContent,i.dataset.pvCompradorCampo,i.value]),[
  ['Cliente','buyer.name','Cliente Marquezini'],['CPF/CNPJ','buyer.document','52998224725'],['Nome','recipient.name','Maria Recebe'],['CEP','recipient.postal_code','01310-100'],['UF','recipient.state','SP'],['Cidade','recipient.city','São Paulo'],
  ['Bairro','recipient.district','Centro'],['Endereço','recipient.street','Rua X'],['Número','recipient.number','123'],['Complemento','recipient.complement','apto 4'],['Telefone','recipient.phone','11 4000-0000']]);
 assert.equal(d.activeElement,campo('buyer.name'));for(const i of caixa().querySelectorAll('input'))assert.equal(i.maxLength,120);
 assert.deepEqual([...caixa().querySelectorAll('.pv-trocar-pe button')].map(b=>[b.textContent,b.type,b.classList.contains('is-primario')]),[['Cancelar','button',false],['Salvar','button',true]]);
 assert.doesNotMatch(caixa().textContent,/\blojas?\b|Bling/i);
 // O que a pessoa digita não some num redesenho do painel (uma leitura que chega), e o foco fica no campo.
 campo('recipient.city').focus();e.type(campo('recipient.city'),'Camanducaia');e.w.eval('pvPainelDesenhar()');
 assert.equal(campo('recipient.city').value,'Camanducaia');assert.equal(d.activeElement,campo('recipient.city'));
 // Esc e Cancelar fecham só a caixa (o painel fica) e nada é gravado.
 e.key(d.body,'Escape');assert.ok(e.panel());assert.equal(caixa(),null);assert.equal(e.calls('/api/erp-local/store-sales/comprador').length,0);
 botao().click();await settle();assert.equal(campo('recipient.city').value,'São Paulo','abre de novo com o que a ficha tem');
 e.type(campo('recipient.city'),'Outra');e.panel().querySelector('[data-pv-comprador-cancelar]').click();await settle();assert.equal(caixa(),null);assert.equal(e.calls('/api/erp-local/store-sales/comprador').length,0);
 // A recusa do servidor diz o motivo e não apaga o que foi digitado.
 botao().click();await settle();e.type(campo('buyer.name'),'Cliente Corrigido');e.type(campo('recipient.city'),'Camanducaia');
 e.f.compradorResp=[422,{code:'recipient_masked',message:'Cliente: tire os asteriscos.'}];
 e.panel().querySelector('[data-pv-comprador-salvar]').click();await settle();
 assert.equal(e.notice(),'Cliente: tire os asteriscos.');assert.equal(campo('recipient.city').value,'Camanducaia');assert.equal(e.panel().querySelector('[data-pv-comprador-salvar]').disabled,false);
 // Salvar: só a leitura do comprador que o ERP guarda; o painel mostra a ficha nova, relê o resto, e a lista é relida.
 e.f.compradorResp=null;const listas=e.lists().length,resumos=e.calls('/api/erp-local/store-sales/resumo').length,fichas=e.calls('/api/erp-local/store-sales/detail').length;
 e.panel().querySelector('[data-pv-comprador-salvar]').click();await settle();await settle();
 const post=e.calls('/api/erp-local/store-sales/comprador').at(-1);
 assert.deepEqual(post.body,{channel:'ml',store:MARQUEZINI,number:KIT,buyer:{name:'Cliente Corrigido',document:'52998224725'},recipient:{...M787_FICHA.recipient,city:'Camanducaia'}});
 assert.equal(post.headers['X-ERP-Local'],'1');assert.equal(e.notice(),'Guardado: Cliente, Cidade.');
 assert.equal(caixa(),null);assert.ok(botao());assert.equal(campoDe(e,'Cliente'),'Cliente Corrigido');assert.equal(campoDe(e,'Cidade'),'Camanducaia');assert.match(campoDe(e,'Corrigido à mão'),/^Marco, .*: Cliente, Cidade$/);
 assert.equal(e.lists().length,listas+1,'a lista é relida');assert.equal(e.calls('/api/erp-local/store-sales/resumo').length,resumos+1,'o painel relê');assert.equal(e.calls('/api/erp-local/store-sales/detail').length,fichas+1);
 // Salvar sem mudar nada: "Nada mudou.", sem reler a lista.
 botao().click();await settle();e.key(campo('recipient.phone'),'Enter');await settle();
 assert.equal(e.notice(),'Nada mudou.');assert.equal(e.lists().length,listas+1);assert.equal(caixa(),null);
 // Clicar de novo no número do mesmo pedido fecha o painel; outro pedido troca o conteúdo.
 abrir();assert.equal(e.panel(),null);abrir();await settle();assert.equal(e.panel().querySelector('h2').textContent,`Pedido ${KIT}`);
 e.cell('261130KQCTTCRB','Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle();tituloCom(e.panel().querySelector('h2'),'Pedido','261130KQCTTCRB');
 // Quem só acompanha (state.me.read_only) lê a ficha e não tem o botão.
 e.f.state.me={actor:'equipe@x.com',profile:'acompanhamento',admin:false,read_only:true,areas:['vendas']};await e.w.eval('refresh()');await settle();
 abrir();await settle();assert.equal(e.panel().querySelector('h2').textContent,`Pedido ${KIT}`);assert.equal(botao(),null);assert.equal(campoDe(e,'Cliente'),'Cliente Corrigido');
});

// Prévia 144 (M-758/M-773, 11/12/2026): renomear a plataforma em Cadastros › Contas › Plataforma (M-756) muda o nome na
// Pedidos sem código novo. O servidor manda o Nome em cada pedido e nas opções (store_sales_filtros); a tela lê o mesmo
// cadastro (state.plataformas_cadastro, ou o que vem com a lista no modo consulta) para a dica do símbolo e o Serviço do
// painel. O valor dos filtros continua o código.
const {PLATAFORMAS:P144_BASE,OPCOES:P144_OPCOES}=require('./pedidos2_dubles.cjs');
const P144=P144_BASE.map(p=>p.codigo==='ml'?{...p,nome:'Meli'}:p);
const p144Prepara=f=>{
 f.plataformas=P144;f.state.plataformas_cadastro=P144;
 for(const v of f.vendas)if(v.channel==='ml')v.plataforma='Meli';
 f.opcoes={...P144_OPCOES,plataformas:P144_OPCOES.plataformas.map(p=>p.id==='ml'?{...p,nome:'Meli'}:p),contas:P144_OPCOES.contas.map(c=>c.channel==='ml'?{...c,plataforma:'Meli'}:c)};
};
const p144Campo=(e,r)=>[...e.panel().querySelectorAll('.pv-campo')].find(c=>c.querySelector('.pv-rotulo').textContent===r)?.querySelector('.pv-valor').textContent;
test('M-758/M-773: renamed in the cadastro, the Plataforma cell and its tip, the filter text, the account groups, the panel subtitle, Origem canal venda and Serviço follow it; the filter value stays the code',async()=>{
 const e=await setup({prepara:p144Prepara}),d=e.d,ML='2000019863142634',KIT='2000016301250687';
 const plat=e.cell(ML,'Plataforma');
 assert.equal(plat.title,'Meli');assert.equal(plat.querySelector('.store-mark').title,'Meli');assert.equal(plat.querySelector('svg').getAttribute('aria-label'),'Meli');
 assert.equal(plat.dataset.pvPlataforma,'ml','a chave continua o código');
 let box=e.menu('plataforma');
 assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['Meli','Shopee','Temu']);
 e.change(e.option('data-pv-option','plataforma','ml'),true);await settle();
 assert.deepEqual(e.last(),{plataformas:['ml'],situacoes:[6],offset:0,limit:50});
 box=e.menu('conta');
 assert.deepEqual([...box.querySelectorAll('.pv-menu-grupo')].map(g=>g.textContent),['Meli','Shopee','Temu']);
 e.menu('plataforma');d.querySelector('[data-pv-none="plataforma"]').click();await settle();
 e.f.resumoResp=[200,{...RESUMO[KIT],plataforma:'Meli'}];
 e.cell(KIT,'Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle();
 assert.equal(e.panel().querySelector('.pv-painel-sub').textContent,'Meli · marquezini');
 assert.equal(p144Campo(e,'Origem canal venda'),'Meli');assert.equal(p144Campo(e,'Serviço'),'Logística Meli');
 assert.doesNotMatch(e.panel().textContent,/Mercado Livre/);
});
// Prévia 165 (M-940, 15/12/2026): o filtro Equipes mostra o Nome do cadastro Equipe (Cadastros › Venda › Equipe), que vem
// com a lista (equipes_cadastro); o valor que vai ao ERP continua o número.
const M940=[{id:'1',nome:'Londres'},{id:'2',nome:'Equipe 2'},{id:'3',nome:'Equipe 10'},{id:'4',nome:'África'}];
const m940Nomes=box=>[...box.querySelectorAll('label')].map(l=>l.textContent);
test('M-940: the Equipes filter shows the names of the cadastro in A–Z (no accents, Equipe 2 before Equipe 10) with Sem equipe last, and sends the number; renamed there, the next list shows the new name',async()=>{
 const e=await setup({prepara:f=>{f.equipes=M940;f.opcoes={...P144_OPCOES,equipes:['1','2','3','4','9']};}}),d=e.d;
 let box=e.menu('equipe');
 assert.deepEqual(m940Nomes(box),['—','África','Equipe 2','Equipe 10','Londres','Sem equipe'],'fora do cadastro: traço, nunca o número');
 assert.deepEqual([...box.querySelectorAll('[data-pv-option]')].map(x=>x.value),['9','4','2','3','1','sem']);
 e.change(e.option('data-pv-option','equipe','1'),true);await settle();
 assert.deepEqual(e.last(),{equipes:['1'],situacoes:[6],offset:0,limit:50});
 assert.equal(d.querySelector('[data-pv-menu="equipe"]').textContent.trim(),'Equipes (1)');
 // A marca é do número: renomear não a perde.
 e.f.equipes=M940.map(x=>x.id==='1'?{...x,nome:'<i>Norte</i>'}:x);
 d.querySelector('[data-pv-refresh]').click();await settle();
 box=d.querySelector('[data-pv-menu-box="equipe"]')||e.menu('equipe');
 assert.deepEqual(m940Nomes(box),['—','<i>Norte</i>','África','Equipe 2','Equipe 10','Sem equipe']);
 assert.equal(box.querySelector('i'),null);assert.equal(e.option('data-pv-option','equipe','1').checked,true);
 assert.deepEqual(e.last().equipes,['1']);
});
test('M-940 consulta: one team only keeps the Equipes filter hidden (the rule of before); two show their names, never the other teams of the cadastro',async()=>{
 const uma=await setupConsulta(EU_PEDIDOS,{prepara:f=>{f.equipes=M940;f.opcoes={...CONSULTA_OPCOES,equipes:['2']};}});
 assert.equal(uma.d.querySelector('[data-pv-menu="equipe"]'),null);
 const duas=await setupConsulta(EU_PEDIDOS,{prepara:f=>{f.equipes=M940;}});
 assert.deepEqual(m940Nomes(duas.menu('equipe')),['Equipe 2','Londres','Sem equipe']);
 duas.change(duas.option('data-pv-option','equipe','2'),true);await settle();assert.deepEqual(duas.ultima().equipes,['2']);
});
test('M-773: Site (in the cadastro) shows its Nome and "Logística Site"; a channel outside the cadastro shows the code and an empty Serviço, as before; Presencial stays fixed',async()=>{
 const e=await setup({prepara(f){
  const base=f.vendas.find(v=>v.number==='261130KQCTTCRB');
  f.vendas=[{...base,number:'SITE-1',channel:'site',store_id:'loja-site',store:'loja site',plataforma:'Site',bling_number:'900001'},
   {...base,number:'NOVA-1',channel:'xyz',store_id:'loja-xyz',store:'loja nova',plataforma:'xyz',bling_number:'900002'}];f.total=2;
 }});
 assert.equal(e.cell('SITE-1','Plataforma').title,'Site');assert.equal(e.cell('NOVA-1','Plataforma').title,'xyz');
 for(const [n,origem,servico] of [['SITE-1','Site','Logística Site'],['NOVA-1','xyz','—']]){
  e.f.resumoResp=[200,{number:n,channel:n==='SITE-1'?'site':'xyz',store:n==='SITE-1'?'loja site':'loja nova',plataforma:origem,cliente:{nome:'',endereco:'',cep:'',cidade:''},produtos:null,totais:null}];
  e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle();
  assert.equal(p144Campo(e,'Origem canal venda'),origem,n);assert.equal(p144Campo(e,'Serviço'),servico,n);
  e.d.querySelector('#pv-painel-fechar').click();
 }
});
test('M-773 consulta: whoever opens only the Pedidos (no ERP state) gets the cadastro with the list — the symbol tip and the Marketplace follow the renamed Nome',async()=>{
 const e=await setupConsulta(EU_PEDIDOS,{prepara(f){
  f.plataformas=P144;for(const v of f.vendas)if(v.channel==='ml')v.plataforma='Meli';
  f.opcoes={...CONSULTA_OPCOES,plataformas:CONSULTA_OPCOES.plataformas.map(p=>p.id==='ml'?{...p,nome:'Meli'}:p),contas:CONSULTA_OPCOES.contas.map(c=>c.channel==='ml'?{...c,plataforma:'Meli'}:c)};
 }}),ML='2000019863142634';
 assert.equal(e.n.nivel(),'movimentacao');
 const plat=e.cell(ML,'Plataforma');
 assert.equal(plat.title,'Meli');assert.equal(plat.querySelector('.store-mark').title,'Meli','o cadastro que veio com a lista, não a reserva');
 assert.deepEqual([...e.menu('plataforma').querySelectorAll('label')].map(l=>l.textContent),['Meli','Shopee']);
});

// ─── M-818 (12/12/2026, Eduardo): "quando clique no cliente, ele abra o mesmo resumo. E ao clicar novamente, ele tira o
// resumo." O nome do cliente abre o MESMO painel do número (data-pv-resumo); a ficha de tela cheia não abre mais daqui.
test('M-818: the client name opens the same summary as the number; a 2nd click closes it; another client switches; the number closes what the client opened and the other way round; focus stays on the clicked button; nothing opens the full-screen sale',async()=>{
 const e=await setup({cauda:';window.__painel=()=>pvPainel;'}),d=e.d,SHOPEE='261130KQCTTCRB',ML='2000019863142634',KIT='2000016301250687';
 const cliente=n=>e.cell(n,'Cliente').querySelector('button.pv-cliente[data-pv-resumo]');
 const numero=n=>e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]');
 const titulo=()=>{const h=e.panel()?.querySelector('h2');return h?semSimbolo(h).trim():null;};
 // A aparência de sempre (pv-link pv-cliente) e a dica nova.
 assert.equal(cliente(SHOPEE).className,'pv-link pv-cliente');assert.equal(cliente(SHOPEE).textContent,'Alex Douglas Oliveira Pinto');
 assert.equal(cliente(ML).title,'Cliente Forpaper — clique para ver o resumo do pedido');
 assert.equal(e.cell('PO-029-1','Cliente').querySelector('button').title,'Clique para ver o resumo do pedido','sem o nome do cliente');
 // 1º clique abre o resumo do pedido; a linha fica marcada como aberta; o 2º fecha e o foco fica no nome.
 cliente(SHOPEE).focus();cliente(SHOPEE).click();await settle();
 assert.equal(titulo(),`Pedido ${SHOPEE}`);assert.equal(e.panel().querySelector('#pv-painel-titulo .pv-pedido-num').textContent,SHOPEE);assert.ok(e.panel().querySelector('#pv-painel-titulo .store-mark'));assert.ok(e.row(SHOPEE).classList.contains('is-open'));assert.equal(d.querySelectorAll('tr.is-open').length,1);
 cliente(SHOPEE).click();await settle();
 assert.equal(e.panel(),null);assert.equal(e.row(SHOPEE).classList.contains('is-open'),false);assert.equal(d.activeElement,cliente(SHOPEE));
 // Aberto por um cliente, outro cliente troca o resumo; o número dele fecha (o foco fica no número).
 cliente(SHOPEE).click();await settle();cliente(ML).click();await settle();
 assert.equal(titulo(),`Pedido ${ML}`);assert.ok(e.row(ML).classList.contains('is-open'));assert.equal(e.row(SHOPEE).classList.contains('is-open'),false);
 numero(ML).click();await settle();
 assert.equal(e.panel(),null);assert.equal(d.activeElement,numero(ML));
 // Aberto pelo número, o cliente do mesmo pedido fecha (o foco fica no cliente).
 numero(KIT).click();await settle();assert.equal(titulo(),`Pedido ${KIT}`);
 cliente(KIT).click();await settle();
 assert.equal(e.panel(),null);assert.equal(d.activeElement,cliente(KIT));
 // Esc fecha e devolve o foco a quem abriu (o nome).
 cliente(KIT).click();await settle();e.key(d.body,'Escape');await settle();
 assert.equal(e.panel(),null);assert.equal(d.activeElement,cliente(KIT));
 // Enviando (aqui, o Trocar por): o 2º clique não fecha, como o Esc; terminado, fecha.
 cliente(KIT).click();await settle();assert.equal(titulo(),`Pedido ${KIT}`);
 e.w.__painel().trocar={enviando:true};cliente(KIT).click();await settle();assert.equal(titulo(),`Pedido ${KIT}`,'enviando, não fecha');
 e.w.__painel().trocar=null;cliente(KIT).click();await settle();assert.equal(e.panel(),null);
 // Nenhum clique da subaba Pedidos abre a ficha de tela cheia.
 assert.equal(d.querySelector('.sale-detail,[data-store-sale]'),null);
 assert.ok(d.querySelector('#pv-bar'),'a lista continua na tela');
});

test('M-818 consulta: the client name follows the number — text for who only reads, the products panel for the three sales teams (copies stay text)',async()=>{
 const a=await setupConsulta(EU_PEDIDOS);
 for(const tr of a.d.querySelectorAll('tr[data-pv-row]')){
  const i=a.headers().indexOf('Cliente');assert.ok(i>=0);
  assert.equal(tr.children[i].querySelector('button'),null,'quem só consulta: o nome é só texto, como o número');
 }
 const KIT='2000016301250687';
 const v=await setupConsulta(EU_VENDAS,{prepara:f=>{f.altExtra['310854']=PODE_TUDO;}});semEspera(v);
 const i=v.headers().indexOf('Cliente');
 if(i>=0){
  const nome=v.row(KIT).children[i].querySelector('button.pv-cliente[data-pv-resumo]');
  assert.ok(nome,'a equipe de venda abre pelo nome também');assert.match(nome.title,/ — clique para ver o resumo do pedido$/);
  nome.click();await settle();assert.equal(v.panel().querySelector('h2').textContent.trim(),`Pedido ${KIT}`);
  nome.click();await settle();assert.equal(v.panel(),null);assert.equal(v.d.activeElement,nome);
  // A cópia (sem pedido para alterar): número e nome só texto.
  for(const tr of v.d.querySelectorAll('tr[data-pv-row]'))if(!tr.querySelector('.pv-numero [data-pv-resumo]'))assert.equal(tr.children[i].querySelector('button'),null);
 }else assert.fail('a coluna Cliente devia estar à vista para a equipe de venda');
});

// ─── M-888 (15/12/2026): a ficha do pedido em três abas (Pedido | Produto | Cupom) ──────────────────
const M888_KIT='2000016301250687',M888_SHOPEE='261130KQCTTCRB';
const M888_OFERTA={plataforma:'shopee',pago:false,centro:'celular',total:2182.95,piso:1601,ate:2200,nome:'Uranyx Fone bluetooth',codigo:'a003',pedido_criado:'2026-12-14T17:32:00-03:00',mensagem:{enviada_em:'2026-12-14T23:50:00+00:00',texto:'Olá!\nSeu pedido ganha <b>1 Fone</b> de presente.'},aguardando_pagamento:true,situacao:null,sem_oferta:false};
const m888Abrir=async(e,n)=>{e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle();};
const m888Selecionada=e=>[...e.panel().querySelectorAll('[role=tab]')].filter(b=>b.getAttribute('aria-selected')==='true').map(b=>b.dataset.pvAba);
const m888Aberta=e=>['pedido','produto','cupom'].filter(id=>!e.abaPainel(id).hidden);
const m888Titulos=(e,id)=>[...e.abaPainel(id).querySelectorAll('.pv-grupo-titulo')].map(h=>h.textContent);
const m888Campos=e=>[...e.abaPainel('cupom').querySelectorAll('.pv-campo')].map(c=>[c.querySelector('.pv-rotulo').textContent,c.querySelector('.pv-valor').textContent]);

test('M-888: the order panel in three tabs between the title and the body (Pedido, Produto, Cupom); opens on Pedido; only the chosen one is shown; the groups of each one; the title and the × Fechar as before; a reading that arrives keeps the tab; another order goes back to Pedido; the other panels have no tabs',async()=>{
 const e=await setup();e.f.comprador=M787_FICHA;await m888Abrir(e,M888_KIT);
 const topo=e.panel().querySelector('.pv-painel-topo'),abas=e.panel().querySelector('.pv-abas'),corpo=e.panel().querySelector('.pv-painel-corpo');
 assert.equal(topo.nextElementSibling,abas);assert.equal(abas.nextElementSibling,corpo);assert.equal(abas.getAttribute('role'),'tablist');
 assert.deepEqual([...abas.children].map(b=>[b.tagName,b.type,b.getAttribute('role'),b.textContent,b.dataset.pvAba]),[['BUTTON','button','tab','Pedido','pedido'],['BUTTON','button','tab','Produto','produto'],['BUTTON','button','tab','Cupom','cupom']]);
 assert.equal(topo.querySelector('h2').textContent,`Pedido ${M888_KIT}`);assert.equal(topo.querySelector('#pv-painel-fechar').textContent.trim(),'× Fechar');
 assert.deepEqual([...corpo.children].map(x=>[x.getAttribute('role'),x.className]),Array(3).fill(['tabpanel','pv-aba-painel']));
 assert.deepEqual(m888Selecionada(e),['pedido']);assert.deepEqual(m888Aberta(e),['pedido']);
 assert.equal(e.css(e.abaPainel('produto')).display,'none');assert.notEqual(e.css(e.abaPainel('pedido')).display,'none');
 assert.deepEqual(m888Titulos(e,'pedido'),['Dados do cliente','Endereço de entrega','Transportador','Detalhes da venda','Dados adicionais']);
 assert.deepEqual(m888Titulos(e,'produto'),['Itens do pedido de venda','Totais','Alterações']);
 assert.doesNotMatch(e.panel().textContent,/margem/i,'sem a margem');assert.equal(e.abaPainel('cupom').textContent,'','vazia até ser aberta');
 // O desenho: sem a linha cinza, a escolhida na cor do tema.
 const cor=b=>{const c=e.css(b);return [c.fontSize,c.lineHeight,c.borderBottomColor];};
 assert.equal(e.css(abas).gap,'24px');assert.equal(e.css(abas).padding,'0px 16px 12px');assert.equal(e.css(abas).borderBottomWidth||'0px','0px');
 assert.deepEqual(cor(e.aba('pedido')),['13px','20px','var(--tema)']);assert.deepEqual(cor(e.aba('produto')).slice(0,2),['13px','20px']);assert.notEqual(e.css(e.aba('produto')).borderBottomColor,'var(--tema)');
 // O clique troca, o foco fica na aba e o corpo volta ao alto.
 corpo.scrollTop=300;e.aba('produto').focus();e.aba('produto').click();
 assert.deepEqual(m888Selecionada(e),['produto']);assert.deepEqual(m888Aberta(e),['produto']);assert.equal(e.d.activeElement,e.aba('produto'));assert.equal(e.panel().querySelector('.pv-painel-corpo').scrollTop,0);
 const outra='/api/erp-local/store-sales/resumo';
 // Outro pedido: Pedido de novo, e a leitura dele que chega com a Produto aberta não muda a aba; o mesmo, fechado e aberto, também volta.
 e.f.hold(outra);await m888Abrir(e,M888_SHOPEE);assert.deepEqual(m888Aberta(e),['pedido']);
 e.aba('produto').click();assert.match(e.abaPainel('produto').textContent,/Carregando…/);e.f.release(outra);await settle();assert.deepEqual(m888Aberta(e),['produto']);assert.doesNotMatch(e.abaPainel('produto').textContent,/Carregando…/);e.aba('pedido').click();
 e.aba('produto').click();e.key(e.d.body,'Escape');assert.equal(e.panel(),null,'sem caixa aberta o Esc fecha o painel');await m888Abrir(e,M888_SHOPEE);assert.deepEqual(m888Aberta(e),['pedido']);
 // Os outros painéis não têm abas.
 e.cell(M888_KIT,'Situação').querySelector('[data-pv-situacoes]').click();await settle();assert.equal(e.panel().querySelector('[role=tab],.pv-aba-painel'),null);
});

test('M-888: changing the tab closes the open box (Trocar por, Incluir, the trash, Alterar cliente); clicking the open tab touches nothing; while sending, the tab does not change',async()=>{
 const e=await setup();semEspera(e);e.f.comprador=JSON.parse(JSON.stringify(M787_FICHA));e.f.altExtra['310854']=PODE_TUDO;await m888Abrir(e,M888_KIT);
 const caixas=()=>e.panel().querySelectorAll('.pv-trocar-caixa,[data-pv-comprador-caixa]').length;
 // Alterar cliente e endereço.
 e.panel().querySelector('[data-pv-comprador]').click();assert.equal(caixas(),1);
 const cidade=()=>e.panel().querySelector('[data-pv-comprador-campo="recipient.city"]');e.type(cidade(),'Outra');
 e.aba('pedido').click();assert.equal(cidade().value,'Outra','a aba já aberta não mexe na caixa');
 e.aba('produto').click();assert.equal(caixas(),0);e.aba('pedido').click();assert.equal(caixas(),0);assert.ok(e.panel().querySelector('[data-pv-comprador]'));
 e.panel().querySelector('[data-pv-comprador]').click();assert.equal(cidade().value,'São Paulo','o que não foi salvo não volta');e.aba('produto').click();
 // As três caixas do produto.
 for(const abrir of ['[data-pv-alterar]','[data-pv-incluir]','[data-pv-tirar]']){
  e.panel().querySelector(abrir).click();assert.equal(caixas(),1,abrir);e.aba('cupom').click();assert.equal(caixas(),0,abrir);e.aba('produto').click();assert.equal(caixas(),0,abrir);
 }
 assert.equal(e.f.calls.filter(c=>c.method==='POST'&&/\/api\/pedidos-venda\/310854\//.test(c.path)).length,0,'nada foi gravado');
 // Tirando: a aba espera a resposta.
 e.f.hold('/api/pedidos-venda/310854/tirar-produto');e.panel().querySelector('[data-pv-tirar]').click();e.panel().querySelector('[data-pv-tirar-confirmar]').click();await settle();
 e.aba('pedido').click();assert.deepEqual(m888Aberta(e),['produto']);assert.equal(caixas(),1);
 e.f.release('/api/pedidos-venda/310854/tirar-produto');await settle();e.aba('pedido').click();assert.deepEqual(m888Aberta(e),['pedido']);
 // Salvando o cliente: também.
 e.f.hold('/api/erp-local/store-sales/comprador');e.panel().querySelector('[data-pv-comprador]').click();e.type(cidade(),'Santos');e.panel().querySelector('[data-pv-comprador-salvar]').click();await settle();
 e.aba('produto').click();assert.deepEqual(m888Aberta(e),['pedido']);assert.equal(caixas(),1);
 e.f.release('/api/erp-local/store-sales/comprador');await settle();assert.equal(caixas(),0);e.aba('produto').click();assert.deepEqual(m888Aberta(e),['produto']);
});

test('M-888 › Cupom: read only when the tab opens, once, with the account of the sale; Shopee with the offer: the gift, the offer with the message as plain text and the gift in the order',async()=>{
 const e=await setup(),rota='/api/pedidos-venda/311299/cupom';e.f.cupom['311299']=M888_OFERTA;
 await m888Abrir(e,M888_SHOPEE);e.aba('produto').click();await settle();assert.equal(e.calls(rota).length,0,'só ao abrir a aba');
 e.f.hold(rota);e.aba('cupom').click();assert.equal(e.abaPainel('cupom').textContent,'Carregando…');
 e.f.release(rota);await settle();
 assert.deepEqual(e.calls(rota).map(c=>[c.method,c.params,c.credentials]),[['GET',{loja:VORTAN},'same-origin']]);
 assert.deepEqual(m888Titulos(e,'cupom'),['Brinde do cupom','Oferta','Brinde no pedido']);
 assert.deepEqual(m888Campos(e),[['Centro de custo','Celular'],['Total da venda','2.182,95'],['Faixa','R$ 1.601 a 2.200'],['Brinde','Uranyx Fone bluetooth'],['Código','a003'],
  ['Pedido criado','14/12/2026, 17:32'],['Mensagem enviada','14/12/2026, 20:50'],['Aguardando pagamento','Sim'],['Situação','—']]);
 const quadro=e.abaPainel('cupom').querySelector('.pv-cupom-texto');assert.equal(quadro.textContent,M888_OFERTA.mensagem.texto);assert.equal(quadro.querySelector('b'),null,'o texto entra como texto');
 assert.equal(e.css(quadro).backgroundColor,'rgb(243, 244, 246)');assert.equal(e.css(quadro).whiteSpace,'pre-wrap');
 assert.equal(e.abaPainel('cupom').querySelector('.pv-painel-nota').textContent,'Se o cliente pagar depois da mensagem, o Uranyx Fone bluetooth entra sozinho no pedido (R$ 0,01) e aparece também em Produto e em Alterações.');
 assert.equal(e.abaPainel('cupom').querySelector('button'),null,'Adicionar e Dispensar só na Caixa');assert.doesNotMatch(e.abaPainel('cupom').textContent,/Bling/i);
 // Ir e voltar não lê de novo; outro pedido, sim.
 e.aba('pedido').click();e.aba('cupom').click();await settle();assert.equal(e.calls(rota).length,1);assert.equal(m888Campos(e).length,9);
});

test('M-888 › Cupom: the ranges, no gift, the situations and the empty ones; a platform that does not tell the unpaid order; error (and reading again); nothing to show; a sale with no system number is not read; an answer of another order is dropped',async()=>{
 const e=await setup(),campo=r=>m888Campos(e).find(x=>x[0]===r)?.[1];
 const com=async(dados,n=M888_SHOPEE,id='311299')=>{e.key(e.d.body,'Escape');e.f.cupom[id]=dados;await m888Abrir(e,n);e.aba('cupom').click();await settle();};
 const vazio={plataforma:'shopee',pago:true,centro:null,total:null,piso:null,ate:null,nome:null,codigo:null,pedido_criado:null,mensagem:null,aguardando_pagamento:false,situacao:null,sem_oferta:false};
 for(const [piso,ate,texto] of [[1601,2200,'R$ 1.601 a 2.200'],[2201,null,'R$ 2.201 em diante'],[null,299,'abaixo de R$ 300'],[null,649,'abaixo de R$ 650'],[null,null,'—']]){await com({...vazio,piso,ate});assert.equal(campo('Faixa'),texto);}
 assert.deepEqual(m888Campos(e),[['Centro de custo','—'],['Total da venda','—'],['Faixa','—'],['Brinde','Sem brinde'],['Pedido criado','—'],['Mensagem enviada','—'],['Aguardando pagamento','Não'],['Situação','—']]);
 assert.equal(e.abaPainel('cupom').querySelector('.pv-cupom-texto,.pv-painel-nota'),null,'sem mensagem, sem quadro e sem a frase');
 for(const [situacao,texto] of [['adicionado','Adicionado'],['dispensado','Dispensado'],['expirado','Expirado'],['incerto','Incerto']]){await com({...M888_OFERTA,situacao});assert.equal(campo('Situação'),texto);}
 await com({...M888_OFERTA,nome:null,codigo:null});assert.equal(campo('Brinde'),'Sem brinde');assert.ok(e.abaPainel('cupom').querySelector('.pv-cupom-texto'));assert.equal(e.abaPainel('cupom').querySelector('.pv-painel-nota'),null,'sem brinde, a frase não promete nenhum');
 for(const [centro,texto] of [['mala','Mala'],['eletro','Eletro']]){await com({...M888_OFERTA,centro});assert.equal(campo('Centro de custo'),texto);}
 // Quem não avisa o pedido não pago: a frase com o nome da plataforma, sem o "Brinde no pedido".
 await com({...vazio,plataforma:'ml',centro:'mala',total:292,ate:299,sem_oferta:true},M888_KIT,'310854');
 assert.deepEqual(m888Titulos(e,'cupom'),['Brinde do cupom','Oferta']);
 assert.deepEqual(m888Campos(e),[['Centro de custo','Mala'],['Total da venda','292,00'],['Faixa','abaixo de R$ 300'],['Brinde','Sem brinde'],['Mensagem','—']]);
 assert.equal(e.abaPainel('cupom').querySelector('.pv-painel-nota').textContent,'O Mercado Livre não avisa pedido aguardando pagamento: este pedido já chegou pago.');
 // A venda que entra no sistema antes de a loja receber (AliExpress, Shein): não diz que chegou paga.
 await com({...vazio,plataforma:'ml',pago:false,sem_oferta:true},M888_KIT,'310854');assert.equal(e.abaPainel('cupom').querySelector('.pv-painel-nota').textContent,'O Mercado Livre não avisa pedido aguardando pagamento.');
 const a=await setup({prepara:f=>{f.vendas=f.vendas.map(v=>v.number===M888_SHOPEE?{...v,channel:'amazon',plataforma:'Amazon'}:v);f.cupom['311299']={...vazio,plataforma:'amazon',sem_oferta:true};}});
 await m888Abrir(a,M888_SHOPEE);a.aba('cupom').click();await settle();assert.equal(a.abaPainel('cupom').querySelector('.pv-painel-nota').textContent,'A Amazon não avisa pedido aguardando pagamento: este pedido já chegou pago.');
 // Sem nada para mostrar: "—".
 await com(null);assert.equal(e.abaPainel('cupom').textContent,'—');
 // Erro: a frase; ao abrir a aba de novo, lê outra vez.
 const rota='/api/pedidos-venda/311299/cupom';e.f.cupomResp=[503,{}];await com(M888_OFERTA);assert.equal(e.abaPainel('cupom').textContent,'Não foi possível ler agora.');
 const antes=e.calls(rota).length;e.f.cupomResp=null;e.aba('pedido').click();e.aba('cupom').click();await settle();assert.equal(e.calls(rota).length,antes+1);assert.equal(campo('Código'),'a003');
 // Sem o número do sistema: "—", sem chamar.
 const lidas=()=>e.f.calls.filter(c=>c.path.endsWith('/cupom')).length,ate=lidas();await m888Abrir(e,'2611SEMNUMERO');e.aba('cupom').click();await settle();
 assert.equal(e.abaPainel('cupom').textContent,'—');assert.equal(lidas(),ate);
 // A resposta que chega depois de outro pedido aberto não muda a tela dele.
 e.f.hold(rota);await m888Abrir(e,M888_SHOPEE);e.aba('cupom').click();await m888Abrir(e,M888_KIT);const html=e.panel().innerHTML,corpo=e.panel().querySelector('.pv-painel-corpo');e.f.release(rota);await settle();assert.equal(e.panel().innerHTML,html);assert.equal(e.panel().querySelector('.pv-painel-corpo'),corpo,'nem redesenha');
});

test('16/12 consulta (Eduardo: "precisa ter todos corretamente"): Categoria de venda, Produtos condições e Centro de custo — the values come with the list (`regras`, asked only with one of the three on screen), the same text as the whole screen, never the ERP rules route; the Filtrar shows (17/12) but nothing is read for the cells; a column the group closes leaves; an answer without them shows "—"',async()=>{
 const KIT='2000016301250687';
 const regras={'b112.16.20.24':{categoria_venda:'Viagem',condicao_nomes:['Avulso','Novo'],centro_custo:'Mala'}};
 const e=await setupConsulta(EU_PEDIDOS,{prepara:f=>{f.regras=regras;}}),d=e.d;
 assert.ok(e.consultas().every(c=>!('regras' in c.body)),'sem as colunas à vista, nada de pedir as regras');
 d.querySelector('[data-pv-menu="layout"]').click();
 for(const k of ['categoria_venda','produtos_condicoes','centro_custo'])assert.ok(e.linhas().includes(k),k);
 // 17/12/2026 ("se marcar que e para ver e para ver"): o Filtrar delas aparece (o teste dele vem abaixo); as células não o leem.
 for(const k of ['categoria_venda','produtos_condicoes','centro_custo'])assert.ok(d.querySelector(`[data-pv-layout-filter="${k}"]`),k);
 const antes=e.consultas().length;
 e.columns(['categoria_venda','produtos_condicoes','centro_custo']);await settle();
 assert.equal(e.consultas().length,antes+1,'ligar a coluna lê a lista de novo, uma vez, com as regras');
 assert.equal(e.ultima().regras,true);
 const linhas=label=>[...e.cell(KIT,label).querySelectorAll('.pv-linha')].map(l=>l.textContent);
 // b115.16.20.24 fora do cadastro do DaVinci: "—", como na tela inteira.
 assert.deepEqual(linhas('Categoria de venda'),['—','Viagem']);
 assert.deepEqual(linhas('Produtos condições'),['—','Avulso, Novo']);
 assert.deepEqual(linhas('Centro de custo'),['—','Mala']);
 assert.ok(!e.caminhos().includes('/api/produto-regras/lista'),'nunca a rota do cadastro inteiro do ERP');
 assert.equal(e.calls(CATALOGO_ROTA).length,0,'as células vêm com a lista: o catálogo do Filtrar não é lido');
 // O Atualizar pede de novo com as regras; a conta que falhou no servidor (`regras: null`) deixa "—".
 e.f.regras=null;d.querySelector('[data-pv-refresh]').click();await settle();
 assert.equal(e.ultima().regras,true);
 assert.deepEqual(linhas('Centro de custo'),['—','—']);assert.deepEqual(linhas('Produtos condições'),['—','—']);
 // Desligar as três volta ao corpo sem elas.
 e.columns([]);for(const k of ['categoria_venda','produtos_condicoes','centro_custo'])e.change(d.querySelector(`[data-pv-column="${k}"]`),false);await settle();
 assert.ok(!('regras' in e.ultima()));
 // O grupo que fecha o Centro de custo: a coluna sai do Layout; as outras duas ficam.
 const g=await setupConsulta({...EU_PEDIDOS,colunas:{pedidos:{ocultas:['centro_custo'],sem_layout:false}}});
 g.d.querySelector('[data-pv-menu="layout"]').click();
 assert.ok(!g.linhas().includes('centro_custo'));assert.ok(g.linhas().includes('categoria_venda')&&g.linhas().includes('produtos_condicoes'));
});

// 17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo / porque eu marquei todos e mesmo assim nao
// apareceu", "se marcar que e para ver e para ver", "não pode ter uma trava"): quem só consulta ganha o Filtrar da
// Descrição, do Código, da Categoria de venda, das Produtos condições e do Centro de custo. A busca e as opções saem do
// catálogo dos produtos que aparecem nos pedidos da cerca (GET /api/pedidos-consulta/produtos, lido uma vez com o Filtrar
// aberto), e o corpo é o mesmo da tela inteira (listas_skus); nada do ERP, nada barrado, a lista nunca fica esperando.
test('17/12 consulta: the Filtrar of Descrição, Código, Categoria de venda, Produtos condições and Centro de custo search and count over the catalog of the fence (one GET), send the same listas_skus as the whole screen, never read the ERP and never get stuck',async()=>{
 const e=await setupConsulta(EU_PEDIDOS),d=e.d;
 const textos=k=>[...d.querySelectorAll(`[data-pv-layout-box="${k}"] label`)].map(l=>l.textContent);
 const skus=k=>[...d.querySelectorAll(`[data-pv-layout-box="${k}"] .pv-sku-opcao`)].map(l=>l.textContent);
 const nota=k=>d.querySelector(`[data-pv-layout-box="${k}"] .catalog-bar-note`)?.textContent||'';
 const preso=()=>d.querySelector('section.pv-consulta').classList.contains('is-loading');
 // Centro de custo: as opções do catálogo; desmarcar Mala manda os códigos do catálogo sem Mala (o "sem" também vai).
 e.filter('centro_custo');await settle();
 assert.equal(e.calls(CATALOGO_ROTA).length,1);assert.deepEqual(e.calls(CATALOGO_ROTA).map(c=>[c.method,c.credentials]),[['GET','same-origin']]);
 assert.deepEqual(textos('centro_custo'),['Celular','Mala','Sem centro de custo']);
 e.change(e.option('data-pv-lvalue','centro_custo','Mala'),false);await settle();
 assert.deepEqual(e.ultima().listas_skus,{centro_custo:['a001.pi','b112.16','b112.20','b112.24','dg090.pi','dg090.pi+a001.pi']});
 assert.ok(!preso(),'a lista não fica esperando');assert.equal(d.querySelector('[data-pv-layout-filter="centro_custo"]').textContent,'Filtro ligado');
 d.querySelector('[data-pv-lall="centro_custo"]').click();await settle();assert.equal('listas_skus' in e.ultima(),false);
 // Categoria de venda: só o kit de malas tem; desmarcar "Sem" deixa só ele.
 e.filter('categoria_venda');await settle();
 assert.deepEqual(textos('categoria_venda'),['Viagem','Sem categoria de venda']);
 e.change(e.option('data-pv-lvalue','categoria_venda','sem'),false);await settle();
 assert.deepEqual(e.ultima().listas_skus,{categoria_venda:['b112.16.20.24']});
 d.querySelector('[data-pv-lall="categoria_venda"]').click();await settle();
 // Produtos condições: Limpar e marcar uma.
 e.filter('produtos_condicoes');await settle();
 assert.deepEqual(textos('produtos_condicoes'),['Avulso','Novo','Salvado','Sem condição']);
 d.querySelector('[data-pv-lnone="produtos_condicoes"]').click();await settle();
 e.change(e.option('data-pv-lvalue','produtos_condicoes','Salvado'),true);await settle();
 assert.deepEqual(e.ultima().listas_skus,{condicoes:['dg090.pi+a001.pi']});
 d.querySelector('[data-pv-lall="produtos_condicoes"]').click();await settle();
 // Descrição: busca por nome ou código no catálogo da cerca; o Fone A076 (fora da cerca) não aparece.
 const q=e.filter('produtos').querySelector('[data-pv-skuq="produtos"]');
 e.type(q,'carregador');assert.deepEqual(skus('produtos'),['Carregador A001a001.pi']);
 e.change(e.option('data-pv-skuopt','produtos','a001.pi'),true);await settle();
 assert.deepEqual(e.ultima().listas_skus,{produtos:['a001.pi']});
 e.type(d.querySelector('[data-pv-skuq="produtos"]'),'fone');assert.deepEqual(skus('produtos'),[]);assert.equal(nota('produtos'),'Nada encontrado.');
 e.type(d.querySelector('[data-pv-skuq="produtos"]'),'');assert.deepEqual(skus('produtos'),['Carregador A001a001.pi'],'sem busca, as marcadas com o nome');
 d.querySelector('[data-pv-lnone="produtos"]').click();await settle();assert.equal('listas_skus' in e.ultima(),false);
 // Código: na ordem do código; Marcar todas.
 e.type(e.filter('sku').querySelector('[data-pv-skuq="sku"]'),'dg090');
 assert.deepEqual(skus('sku'),['dg090.piCelular DG090','dg090.pi+a001.piKit DG090 + A001']);
 d.querySelector('[data-pv-lall="sku"]').click();await settle();
 assert.deepEqual(e.ultima().listas_skus,{sku:['dg090.pi','dg090.pi+a001.pi']});
 // Uma leitura só do catálogo para os cinco; nada da rota do cadastro inteiro nem do ERP; nada barrado.
 assert.equal(e.calls(CATALOGO_ROTA).length,1);
 assert.ok(e.caminhos().every(c=>!c.startsWith('/api/erp-local/')&&c!=='/api/produto-regras/lista'),JSON.stringify(e.caminhos()));
 assert.deepEqual(e.n.barrados(),[]);
 // O Atualizar com um filtro ligado lê o catálogo de novo (pedidos novos, produtos novos).
 d.querySelector('[data-pv-lnone="sku"]').click();await settle();
 e.filter('centro_custo');e.change(e.option('data-pv-lvalue','centro_custo','Celular'),false);await settle();
 d.querySelector('[data-pv-refresh]').click();await settle();
 assert.equal(e.calls(CATALOGO_ROTA).length,2);assert.deepEqual(e.ultima().listas_skus.centro_custo,['a001.pi','b112.16','b112.16.20.24','b112.20','b112.24']);
});

test('17/12 consulta: the catalog of the Filtrar out of the air — the boxes say so (never "Carregando…" forever), a rule filter on shows the error with Tentar de novo, which reads it again; the rules that failed on the server leave Descrição and Código working; a column the group closes has no Filtrar and the Descrição box neither shows nor searches the closed code',async()=>{
 const e=await setupConsulta(EU_PEDIDOS,{prepara:f=>{f.catalogoResp=[503,{detail:{code:'pedidos_indisponiveis'}}];}}),d=e.d;
 const nota=k=>d.querySelector(`[data-pv-layout-box="${k}"] .catalog-bar-note`)?.textContent||'';
 e.filter('centro_custo');await settle();
 assert.equal(nota('centro_custo'),'Não foi possível ler agora.');
 e.type(e.filter('produtos').querySelector('[data-pv-skuq="produtos"]'),'carregador');assert.equal(nota('produtos'),'Não foi possível ler agora.');
 // O filtro ligado sem o catálogo: a lista avisa (não fica em "Carregando…") e o Tentar de novo relê.
 d.querySelector('[data-pv-lnone="centro_custo"]').click();await settle();
 const erro=d.querySelector('.lst-erro');assert.ok(erro,'o aviso com o Tentar de novo');assert.match(erro.textContent,/Não foi possível ler o centro de custo e as condições agora\./);
 const antes=e.consultas().length;e.f.catalogoResp=null;
 d.querySelector('[data-pv-retry]').click();await settle();
 assert.equal(e.calls(CATALOGO_ROTA).length,2);assert.equal(d.querySelector('.lst-erro'),null);
 assert.equal(e.consultas().length,antes+1);assert.deepEqual(e.ultima().listas_skus,{centro_custo:['b112.16.20.24','dg090.pi','dg090.pi+a001.pi']},'o Limpar sem o catálogo desmarcou só o "Sem" (como na tela inteira sem a leitura)');
 assert.deepEqual(e.n.barrados(),[]);
 // A conta das regras que falhou no servidor (`regras: null`): as três avisam; a Descrição e o Código funcionam.
 const r=await setupConsulta(EU_PEDIDOS,{prepara:f=>{f.catalogoRegras=null;}});
 r.filter('categoria_venda');await settle();
 assert.equal(r.d.querySelector('[data-pv-layout-box="categoria_venda"] .catalog-bar-note')?.textContent,'Não foi possível ler agora.');
 r.type(r.filter('sku').querySelector('[data-pv-skuq="sku"]'),'a001');
 assert.deepEqual([...r.d.querySelectorAll('[data-pv-layout-box="sku"] .pv-sku-opcao')].map(l=>l.textContent),['a001.piCarregador A001','dg090.pi+a001.piKit DG090 + A001']);
 assert.equal(r.calls(CATALOGO_ROTA).length,1);
 // O grupo fecha o Código: sem o Filtrar dele; na Descrição, só o nome (a busca pelo código não acha).
 const g=await setupConsulta({...EU_PEDIDOS,colunas:{pedidos:{ocultas:['sku'],sem_layout:false}}}),gd=g.d;
 gd.querySelector('[data-pv-menu="layout"]').click();
 assert.equal(gd.querySelector('[data-pv-layout-filter="sku"]'),null);
 const gq=g.filter('produtos').querySelector('[data-pv-skuq="produtos"]');g.type(gq,'carregador');await settle();
 assert.deepEqual([...gd.querySelectorAll('[data-pv-layout-box="produtos"] .pv-sku-opcao')].map(l=>l.textContent),['Carregador A001']);
 assert.equal(gd.querySelector('[data-pv-layout-box="produtos"] .pv-sku-opcao .pv-mono'),null);
 g.type(gd.querySelector('[data-pv-skuq="produtos"]'),'a001.pi');assert.equal(gd.querySelectorAll('[data-pv-layout-box="produtos"] .pv-sku-opcao').length,0);
 // As cinco fechadas: nenhum Filtrar delas, nada lido.
 const t=await setupConsulta({...EU_PEDIDOS,colunas:{pedidos:{ocultas:['produtos','sku','categoria_venda','produtos_condicoes','centro_custo'],sem_layout:false}}});
 t.d.querySelector('[data-pv-menu="layout"]').click();
 for(const k of ['produtos','sku','categoria_venda','produtos_condicoes','centro_custo'])assert.equal(t.d.querySelector(`[data-pv-layout-filter="${k}"]`),null,k);
 assert.equal(t.calls(CATALOGO_ROTA).length,0);
});
