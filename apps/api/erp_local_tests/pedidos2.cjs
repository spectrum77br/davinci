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
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=8)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const wait=ms=>new Promise(r=>setTimeout(r,ms));

const {VORTAN,FORPAPER,MARQUEZINI,ALTERACAO,NOITE,COPIA_LIDA,fake}=require('./pedidos2_dubles.cjs');

async function setup(opts={}){
 const address=opts.address||'http://127.0.0.1:8765/erp?embed=1#orders/store';
 const dom=new JSDOM(html,{url:address,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake(opts);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const downloads=[];w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};
 w.HTMLAnchorElement.prototype.click=function(){downloads.push(this.download);};
 if(opts.css!==false){const st=d.createElement('style');st.textContent=realCss;d.head.append(st);}
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(code);
 await settle();
 const e={dom,w,d,f,downloads};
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
 e.panelRows=()=>[...e.panel().querySelectorAll('tbody tr')].map(tr=>[...tr.children].map(td=>td.textContent.trim()));
 return e;
}

test('M-176: Pedidos 2 opens on the new bar with Situação (1) and 197 pedidos; no strip, tabs, rail, subtitle or corner Atualizar; nothing says loja or Bling',async()=>{
 const e=await setup(),d=e.d;
 assert.equal(d.body.dataset.screen,'orders');assert.equal(d.body.dataset.ordersView,'store');
 assert.deepEqual(e.lists().map(c=>c.body),[{situacoes:[6],offset:0,limit:50}],'abre só em Em aberto, 50 por página');
 assert.equal(e.lists()[0].headers['X-ERP-Local'],'1');
 const search=d.querySelector('#pv-bar [name=query]');
 assert.equal(search.placeholder,'Buscar por número ou nome...');
 assert.equal(search.title,'Número do pedido no sistema ou no marketplace, cliente, conta, SKU ou produto');
 assert.deepEqual(e.bar(),['Plataforma','Contas','Equipes','Situação (1)','Data','Layout','Excel','Atualizar']);
 assert.ok(d.querySelector('[data-pv-menu="situacao"]').classList.contains('is-filtered'));
 assert.ok(d.querySelector('[data-pv-refresh]').classList.contains('catalog-bar-primary'));
 assert.equal(d.querySelector('[data-pv-count]').textContent,'197 pedidos · 0 selecionados');
 // Saem: faixa, "…", frase, "Todas as lojas", Atualizar do canto, painel da direita, abas.
 assert.equal(d.getElementById('title').textContent,'Pedidos de venda');assert.equal(d.getElementById('subtitle').textContent,'');
 assert.equal(e.css(d.getElementById('environment')).display,'none');assert.equal(e.css(d.getElementById('refresh')).display,'none');
 assert.equal(e.css(d.getElementById('subtitle')).display,'none');assert.equal(e.css(d.getElementById('action-rail')).display,'none');
 assert.equal(d.getElementById('action-rail').innerHTML,'');assert.equal(d.getElementById('header-store'),null);
 assert.equal(d.querySelector('main .reference-tabs'),null);assert.equal(d.querySelector('#store-labels-print'),null);
 const h1=e.css(d.querySelector('header h1'));
 assert.deepEqual([h1.fontSize,h1.fontWeight,h1.lineHeight,h1.letterSpacing],['22px','600','27.5px','-0.55px']);
 // Colunas e larguras do pedido, caixinha e Pedido marketplace fixos (30/11/2026: o pedido é o da conta;
 // o Número do sistema virou coluna do Layout, desmarcada).
 assert.deepEqual(e.headers(),['','Pedido marketplace','Data','Cliente','Total (R$)','Situação','Conta']);
 // 30/11/2026: a soma das colunas é a largura MÍNIMA (abaixo dela a moldura rola); a tabela ocupa a moldura
 // inteira e a sobra vai toda para a coluna do resto (a última, vazia e sem largura): o cabeçalho e as
 // linhas vão até a borda da moldura e as larguras pedidas valem em qualquer tela.
 const tabela=d.querySelector('table.pv-grid');
 assert.equal(tabela.style.minWidth,`${34+214+88+210+96+196+170}px`);assert.equal(tabela.style.width,'100%');
 assert.deepEqual([...tabela.querySelectorAll('col')].map(c=>e.css(c).width),['34px','214px','88px','210px','96px','196px','170px','auto']);
 assert.equal(tabela.querySelector('col:last-child').className,'pv-col-resto');
 const ultimas=[tabela.querySelector('thead tr'),...tabela.querySelectorAll('tbody tr')].map(tr=>tr.lastElementChild);
 assert.equal(ultimas.length,6);assert.ok(ultimas.every(c=>c.classList.contains('pv-resto')&&c.textContent===''&&c.getAttribute('aria-hidden')==='true'&&e.css(c).paddingLeft==='0px'));
 assert.ok([...tabela.querySelectorAll('tr')].every(tr=>tr.children.length===8),'uma célula por coluna');
 // 30/11/2026: a lista fica no corte do painel também com ele fechado (como a de Produtos): 480px à direita
 // com a dica; a barra segue por cima, de ponta a ponta. Aberto o painel, a coluna da dica some (o conteúdo
 // recua os mesmos 480px) e a lista não muda de largura.
 const split=d.querySelector('.pv-list > .pv-split'),lado=split.querySelector(':scope > .pv-lado');
 assert.equal(e.css(split).gridTemplateColumns,'minmax(0,1fr) 480px');assert.ok(split.querySelector(':scope > .pv-split-list > [data-pv-frame]')&&split.querySelector(':scope > .pv-split-list > .pv-pager'));
 assert.equal(d.getElementById('pv-bar').closest('.pv-split'),null,'a barra fica fora do corte');
 assert.equal(lado.textContent,'Clique no pedido ou na situação para ver os detalhes');assert.ok(lado.firstElementChild.classList.contains('p2-side-empty'));assert.equal(e.css(lado).display,'block');
 e.cell('2000019863142634','Situação').querySelector('[data-pv-situacoes]').click();await settle();
 assert.equal(e.css(d.querySelector('.pv-lado')).display,'none','com o painel aberto, a dica some');assert.equal(e.css(d.querySelector('.pv-split')).gridTemplateColumns,'minmax(0,1fr)');assert.equal(e.css(d.getElementById('content')).paddingRight,'494px');
 d.querySelector('[data-pv-painel-fechar]').click();assert.equal(e.css(d.querySelector('.pv-lado')).display,'block');
 assert.equal(e.css(d.querySelector('td.pv-pick')).position,'sticky');assert.equal(e.css(d.querySelector('td.pv-numero')).left,'34px');
 // A linha do exemplo do dono: 311299, Alex Douglas Oliveira Pinto, 3.095,00, Em aberto, [Shopee] vortan, 261130KQCTTCRB.
 assert.deepEqual([...e.row('261130KQCTTCRB').children].filter(td=>!td.classList.contains('pv-resto')).slice(1).map(td=>(td.querySelector('.pv-conta-nome')||td).textContent.trim()),['261130KQCTTCRB','29/11/2026','Alex Douglas Oliveira Pinto','3.095,00','Em aberto','vortan']);
 assert.doesNotMatch(d.querySelector('.pv-grid').textContent,/311299/,'o número do sistema não aparece na lista');
 assert.equal(e.cell('261130KQCTTCRB','Pedido marketplace').querySelector('[data-pv-resumo]').title,'261130KQCTTCRB · Pronto para envio — clique para ver o resumo do pedido');
 // 30/11/2026: ao lado do número, o botão que copia (o clique no número abre o resumo); copiar não abre nada.
 const copiar=e.cell('261130KQCTTCRB','Pedido marketplace').querySelector('button.pv-copiar');
 assert.equal(copiar.dataset.copy,'261130KQCTTCRB');assert.equal(copiar.title,'Copiar o número do pedido');assert.ok(copiar.querySelector('svg'));
 copiar.click();await settle();assert.equal(e.notice(),'Copiado: 261130KQCTTCRB');assert.equal(e.panel(),null);
 assert.equal(e.cell('261130KQCTTCRB','Pedido marketplace').textContent,'261130KQCTTCRB');
 assert.ok(e.cell('261130KQCTTCRB','Cliente').querySelector('[data-store-sale]'),'Cliente abre a venda, como hoje');
 assert.ok(e.cell('261130KQCTTCRB','Total (R$)').classList.contains('pv-right'));
 const sit=e.cell('261130KQCTTCRB','Situação');
 assert.equal(sit.querySelector('[data-pv-situacoes]').title,'Clique para ver as situações do pedido');
 assert.equal(sit.querySelector('.situation-clock,.situation-dot,.badge'),null,'só o nome, sem relógio, cor ou selo');
 assert.equal(e.cell('261130KQCTTCRB','Conta').title,'Shopee · vortan');assert.ok(e.cell('261130KQCTTCRB','Conta').querySelector('.store-mark[title="Shopee"]'));
 assert.ok(e.cell('261130KQCTTCRB','Pedido marketplace').querySelector('[data-pv-resumo]').classList.contains('pv-mono'));
 // Cópia: o Cliente não abre a venda; sem número do sistema: o pedido abre o resumo do mesmo jeito e a Situação é "—" sem clique.
 assert.equal(e.cell('PO-029-1','Cliente').querySelector('button'),null);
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
 const venda=[...e.panel().querySelectorAll('.pv-grupo')].find(g=>g.querySelector('h3').textContent==='Venda');
 assert.match(venda.textContent,/Data\s*28\/11\/2026/);
});

test('M-176: the bar filters send the contract body (nothing or all checked = no filter), Contas has a search and groups by marketplace, Data has De/Até/Limpar, search waits 250 ms, pages of 50 keep the filters',async()=>{
 const e=await setup(),d=e.d;
 let box=e.menu('plataforma');
 assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['Mercado Livre','Shopee','Temu']);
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
 assert.deepEqual([...box.querySelectorAll('.pv-menu-grupo')].map(g=>g.textContent),['Mercado Livre','Shopee','Temu']);
 assert.deepEqual([...box.querySelectorAll('label:not(.lst-menu-search)')].map(l=>l.textContent),['forpaper','marquezini','atlas','vortan','Temu 205925390']);
 e.type(d.querySelector('[data-pv-contas-q]'),'vor');
 assert.deepEqual([...d.querySelectorAll('[data-pv-menu-box="conta"] .pv-menu-grupo')].map(g=>g.textContent),['Shopee']);
 assert.equal(d.activeElement,d.querySelector('[data-pv-contas-q]'),'o foco fica na busca');
 e.change(e.option('data-pv-option','conta',`shopee|${VORTAN}`),true);await settle();
 assert.deepEqual(e.last().contas,[{channel:'shopee',store_id:VORTAN}]);assert.equal(d.querySelector('[data-pv-menu="conta"]').textContent.trim(),'Contas (1)');
 // Equipes 1, 2, 3, Sem equipe.
 box=e.menu('equipe');assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['1','2','3','Sem equipe']);
 e.change(e.option('data-pv-option','equipe','sem'),true);await settle();assert.deepEqual(e.last().equipes,['sem']);
 // Situação: A–Z e "Sem situação" por último; abre em Em aberto.
 box=e.menu('situacao');
 assert.deepEqual([...box.querySelectorAll('label')].map(l=>[l.textContent,l.querySelector('input').checked]),[['Em aberto',true],['Em andamento',false],['Em digitação',false],['Sem situação',false]]);
 e.change(e.option('data-pv-option','situacao','21'),true);await settle();
 assert.deepEqual(e.last().situacoes,[6,21]);assert.equal(d.querySelector('[data-pv-menu="situacao"]').textContent.trim(),'Situação (2)');
 d.querySelector('[data-pv-none="situacao"]').click();await settle();assert.equal(e.last().situacoes,undefined);assert.equal(d.querySelector('[data-pv-menu="situacao"]').textContent.trim(),'Situação');
 // Data: De e Até, "Limpar" no alto.
 box=e.menu('data');assert.deepEqual([...box.querySelectorAll('.pv-data-linha span')].map(s=>s.textContent),['De','Até']);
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

test('M-177: Layout has the 16 columns A–Z (the 10 new ones off), shows them in screen order with the asked widths, and one line per item',async()=>{
 const e=await setup({labels:true}),d=e.d;
 const box=e.menu('layout');
 assert.deepEqual([...box.querySelectorAll('[data-pv-layout-row]')].map(r=>[r.querySelector('label').textContent,r.querySelector('input').checked]),[
  ['Centro de custo',false],['CEP',false],['Chamado',false],['Cliente',true],['Conta',true],['Data',true],['Etiqueta',false],['Número',false],['Produtos',false],
  ['Produtos categoria',false],['Produtos condições',false],['Rastreamento',false],['Situação',true],['SKU',false],['Tag de envio',false],['Total (R$)',true]]);
 // "Filtrar" nas novas menos CEP; as seis de antes filtram pela barra.
 assert.deepEqual([...box.querySelectorAll('[data-pv-layout-filter]')].map(b=>b.dataset.pvLayoutFilter).sort(),['centro_custo','chamado','etiqueta','produtos','produtos_categoria','produtos_condicoes','rastreamento','sku','tag_envio']);
 d.querySelector('[data-pv-layout-all]').click();await settle();await settle();
 assert.deepEqual(e.headers(),['','Pedido marketplace','Data','Cliente','Total (R$)','Situação','Conta','Número','Produtos','SKU','Produtos categoria','Produtos condições','Centro de custo','Tag de envio','CEP','Etiqueta','Rastreamento','Chamado']);
 assert.deepEqual([...d.querySelectorAll('table.pv-grid col')].slice(7).map(c=>e.css(c).width),['78px','300px','170px','130px','130px','130px','130px','90px','156px','170px','104px','auto']);
 assert.equal(d.querySelector('table.pv-grid').style.minWidth,`${34+214+88+210+96+196+170+78+300+170+130*4+90+156+170+104}px`);assert.equal(d.querySelector('table.pv-grid').style.width,'100%');
 assert.equal(e.cell('261130KQCTTCRB','Número').textContent,'311299','marcado no Layout, o número do sistema aparece');
 assert.equal(JSON.parse(e.w.localStorage.getItem('erp.pedidos2.colunas')).chamado,true,'a escolha fica neste navegador');
 // 310854: dois kits, um por linha, "2× " no de quantidade 2; kit numa linha com os de dentro na dica.
 const prod=e.cell('2000016301250687','Produtos');
 assert.deepEqual([...prod.querySelectorAll('.pv-linha')].map(l=>l.textContent),['Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Preto','2× Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa']);
 assert.match(prod.querySelectorAll('.pv-linha')[1].title,/Mala 16 Rosa \(b112\.16\)/);
 assert.deepEqual([...e.cell('2000016301250687','SKU').querySelectorAll('.pv-linha')].map(l=>l.textContent),['b115.16.20.24','b112.16.20.24']);assert.ok(e.cell('2000016301250687','SKU').classList.contains('pv-mono'));
 assert.deepEqual([...e.cell('2000016301250687','Produtos categoria').querySelectorAll('.pv-linha')].map(l=>l.textContent),['Mala Kit','Mala Kit']);
 assert.deepEqual([...e.cell('2000016301250687','Tag de envio').querySelectorAll('.pv-linha')].map(l=>l.textContent),['—','—']);
 // Centro de custo e condições vêm do DaVinci (o mesmo corpo do Produtos 2), item a item.
 const regras=e.calls('/api/produto-regras/lista');assert.equal(regras.length,1);assert.equal(regras[0].credentials,'same-origin');
 assert.ok(regras[0].body.produtos.some(p=>p.sku==='b112.16.20.24'));
 assert.deepEqual([...e.cell('2000016301250687','Centro de custo').querySelectorAll('.pv-linha')].map(l=>l.textContent),['Mala','Mala']);
 assert.deepEqual([...e.cell('2000016301250687','Produtos condições').querySelectorAll('.pv-linha')].map(l=>l.textContent),['—','Novo, Avulso']);
 assert.equal(e.cell('2000016301250687','CEP').textContent,'01310-100');assert.ok(e.cell('2000016301250687','CEP').classList.contains('pv-mono'));
 assert.equal(e.cell('261130KQCTTCRB','CEP').textContent,'—');
 // Etiqueta, Rastreamento e Chamado.
 const disp=e.cell('2000019863142634','Etiqueta').querySelector('[data-pv-label]');assert.equal(disp.textContent,'Disponível');assert.equal(disp.title,'Clique para imprimir a etiqueta');
 assert.equal(e.cell('261130KQCTTCRB','Etiqueta').textContent,'Aguardando');assert.equal(e.cell('PO-029-1','Etiqueta').textContent,'—');
 assert.equal(e.cell('2000016301250687','Rastreamento').textContent,'AE117561356BR');
 assert.equal(e.cell('261130KQCTTCRB','Rastreamento').querySelector('[data-pv-rastreio]').textContent,'Ler na conta');
 assert.equal(e.cell('PO-029-1','Rastreamento').textContent,'—');assert.equal(e.cell('2611SEMNUMERO','Rastreamento').textContent,'—');
 assert.deepEqual(e.calls('/api/chamados/por-pedidos').map(c=>[c.body,c.credentials]),[[{numeros:null},'same-origin']]);
 assert.equal(e.cell('2000019863142634','Chamado').textContent,'Aberto');assert.equal(e.cell('2000019863142634','Chamado').title,'Chamado 2611070MEUH6DQQ · Devolução');
 assert.equal(e.cell('261130KQCTTCRB','Chamado').textContent,'—');
 // "Ler na conta" lê o rastreio e o põe na célula.
 e.cell('261130KQCTTCRB','Rastreamento').querySelector('[data-pv-rastreio]').click();await settle();
 assert.deepEqual(e.calls('/api/erp-local/store-sales/tracking').at(-1).body,{channel:'shopee',store:VORTAN,number:'261130KQCTTCRB'});
 assert.equal(e.cell('261130KQCTTCRB','Rastreamento').textContent,'BR123');assert.match(e.notice(),/Rastreio: BR123 · Postado/);
 // O clique na lista fechou o Layout; Limpar desmarca todas as colunas (Pedido marketplace e a caixinha ficam).
 assert.equal(d.querySelector('[data-pv-menu-box]'),null);
 e.menu('layout');d.querySelector('[data-pv-layout-none]').click();await settle();assert.deepEqual(e.headers(),['','Pedido marketplace']);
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
 box=e.filter('tag_envio');assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['.ci','.pi','.sp','Sem tag']);
 e.change(e.option('data-pv-lvalue','tag_envio','sem'),false);await settle();assert.deepEqual(e.last().tags,['.ci','.pi','.sp']);
 box=e.filter('etiqueta');assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['Aguardando','Disponível']);
 e.change(e.option('data-pv-lvalue','etiqueta','aguardando'),false);await settle();assert.deepEqual(e.last().etiqueta,['disponivel']);
 box=e.filter('rastreamento');assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['Com código','Sem código']);
 e.change(e.option('data-pv-lvalue','rastreamento','sem'),false);await settle();assert.deepEqual(e.last().rastreio,['com']);
 // Centro de custo: as opções vêm do DaVinci; o filtro vira a lista de SKUs do cadastro.
 box=e.filter('centro_custo');await settle();box=d.querySelector('[data-pv-layout-box="centro_custo"]');
 assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['Celular','Mala','Sem centro de custo']);
 e.change(e.option('data-pv-lvalue','centro_custo','Mala'),false);await settle();
 const semMala=e.last().listas_skus.centro_custo;
 assert.ok(semMala.includes('dg090.pi')&&semMala.includes('a001.pi')&&semMala.includes('b111.16'),'Celular e os sem centro');
 assert.ok(!semMala.includes('b051.24')&&!semMala.includes('b112.16.20.24'),'sem os de Mala (o herdado conta)');
 box=e.filter('produtos_condicoes');assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['Avulso','Novo','Salvado','Sem condição']);
 d.querySelector('[data-pv-lnone="produtos_condicoes"]').click();await settle();
 e.change(e.option('data-pv-lvalue','produtos_condicoes','Salvado'),true);await settle();
 assert.deepEqual(e.last().listas_skus.condicoes,['dg090.pi+a001.pi']);
 // Chamado: com "Sem chamado", tira os dos estados desmarcados; sem ele, só os marcados.
 box=e.filter('chamado');await settle();
 assert.deepEqual([...d.querySelectorAll('[data-pv-layout-box="chamado"] label')].map(l=>l.textContent),['Aberto','Resolvido','Sem chamado']);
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
 const b=e.last();assert.deepEqual(Object.keys(b),['situacoes','tags','etiqueta','rastreio','listas_skus','chamado','offset','limit']);
 assert.deepEqual(Object.keys(b.listas_skus),['produtos','sku','centro_custo','condicoes']);
});

test('M-176: Excel takes the marked (or the filtered) with the Layout columns in screen order, and the cost center, conditions and chamado the screen read',async()=>{
 const e=await setup(),d=e.d;
 d.querySelector('[data-pv-excel]').click();await settle();
 let x=e.calls('/api/erp-local/store-sales/excel').at(-1);
 assert.deepEqual(x.body,{situacoes:[6],colunas:['pedido_marketplace','data','cliente','total','situacao','conta']});
 assert.equal(x.headers['X-ERP-Local'],'1');
 assert.deepEqual(e.downloads,['pedidos-de-venda.xlsx']);assert.equal(e.notice(),'Planilha com 197 pedidos baixada.');
 // Marcados: só eles (a seleção vale entre páginas); colunas do DaVinci com os valores lidos.
 e.change(e.row('2000016301250687').querySelector('[data-pv-pick]'),true);
 e.change(e.row('261130KQCTTCRB').querySelector('[data-pv-pick]'),true);
 assert.equal(d.querySelector('[data-pv-count]').textContent.replace('×',''),'197 pedidos · 2 selecionados');
 e.columns(['chamado','centro_custo','produtos_condicoes','cep']);await settle();
 d.querySelector('[data-pv-page="1"]').click();await settle();assert.equal(d.querySelectorAll('[data-pv-pick]:checked').length,2,'os marcados continuam (mesmas vendas na página do dublê)');
 d.querySelector('[data-pv-excel]').click();await settle();await settle();
 x=e.calls('/api/erp-local/store-sales/excel').at(-1).body;
 assert.deepEqual(x.marcados,[{channel:'ml',store_id:MARQUEZINI,number:'2000016301250687'},{channel:'shopee',store_id:VORTAN,number:'261130KQCTTCRB'}]);
 assert.deepEqual(x.colunas,['pedido_marketplace','data','cliente','total','situacao','conta','produtos_condicoes','centro_custo','cep','chamado']);
 assert.equal(x.por_sku.centro_custo['b112.16.20.24'],'Mala');assert.equal(x.por_sku.condicoes['b112.16.20.24'],'Novo, Avulso');assert.equal(x.por_sku.condicoes['a001.pi'],undefined);
 assert.deepEqual(x.chamados,{'311214':'Aberto','306472':'Resolvido'});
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
 d.querySelector('nav [data-page=orders]').click();d.querySelector('[data-sales-view=store]').click();await settle();e.columns(['etiqueta']);
 e.cell('2000019863142634','Etiqueta').querySelector('[data-pv-label]').click();await settle();
 assert.equal(e.calls('/api/erp-local/store-sales/labels').length,1);assert.equal(e.notice(),'Etiqueta baixada.');
});

test('M-177/M-180: a sale kept from a copy (Bling\'s or UpSeller\'s, no source) is a copy too: Rastreamento "—", no label to print, no Alterar; the Cliente opens the sale as always',async()=>{
 const e=await setup({labels:true}),d=e.d;
 e.f.vendas.push(JSON.parse(JSON.stringify(COPIA_LIDA)));d.querySelector('[data-pv-refresh]').click();await settle();
 e.columns(['etiqueta','rastreamento']);
 assert.equal(COPIA_LIDA.source,undefined);assert.equal(COPIA_LIDA.copia,true);
 const rastreio=e.cell('PO-211-123','Rastreamento');
 assert.equal(rastreio.textContent,'—');assert.equal(rastreio.querySelector('[data-pv-rastreio]'),null,'sem "Ler na conta": o ERP não lê a Temu');
 const etiqueta=e.cell('PO-211-123','Etiqueta');
 assert.equal(etiqueta.textContent,'Disponível');assert.equal(etiqueta.querySelector('[data-pv-label]'),null,'nada a imprimir daqui');
 assert.ok(e.cell('PO-211-123','Cliente').querySelector('[data-store-sale]'),'o Cliente abre a venda, como hoje');
 // A venda lida direto, ao lado, continua com o selo e a etiqueta.
 assert.ok(e.cell('261130KQCTTCRB','Rastreamento').querySelector('[data-pv-rastreio]'));
 assert.ok(e.cell('2000019863142634','Etiqueta').querySelector('[data-pv-label]'));
 // O resumo: a rota diz que pode, mas é cópia — sem "Alterar".
 e.cell('PO-211-123','Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle();
 assert.equal(e.panel().querySelector('h2').textContent,'Pedido PO-211-123');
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
 assert.equal(p.querySelector('.pv-painel-sub').textContent,'Mercado Livre · forpaper');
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
 assert.equal(e.css(row.querySelector('td')).backgroundColor,'rgb(239, 246, 255)');assert.equal(e.css(row.querySelector('.pv-situacao')).fontWeight,'600');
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
 d.querySelector('[data-store-sale]').click();await settle();assert.ok(d.querySelector('.sale-detail'),'a janela da venda, como hoje');assert.equal(e.panel(),null);
 d.getElementById('store-sale-back').click();assert.ok(d.querySelector('#pv-bar'));assert.equal(d.querySelector('[data-pv-menu="plataforma"]').textContent.trim(),'Plataforma (1)','a volta mantém os filtros');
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

test('M-179: the Pedido marketplace opens "Pedido N" (N = the order at the account) with CLIENTE, VENDA, PRODUTOS (each kit with its compositions under it) and TOTAIS with the platform freight; one panel at a time',async()=>{
 const e=await setup(),d=e.d;
 e.cell('2000019863142634','Situação').querySelector('[data-pv-situacoes]').click();await settle();
 e.f.hold('/api/erp-local/store-sales/resumo');
 e.cell('2000016301250687','Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle(3);
 const p=e.panel();
 assert.equal(p.querySelector('h2').textContent,'Pedido 2000016301250687','um painel por vez: o resumo troca o quadro de situações');
 assert.equal(p.querySelector('h2 .pv-copiar').dataset.copy,'2000016301250687');
 assert.equal(p.querySelector('.pv-painel-sub').textContent,'Mercado Livre · marquezini');
 assert.ok(e.row('2000016301250687').classList.contains('is-open'));assert.equal(e.row('2000016301250687').dataset.pvOpen,'resumo');assert.ok(!e.row('2000019863142634').classList.contains('is-open'));
 const campo=r=>[...e.panel().querySelectorAll('.pv-campo')].find(c=>c.querySelector('.pv-rotulo').textContent===r)?.querySelector('.pv-valor').textContent;
 assert.equal(campo('Endereço'),'Carregando…');assert.equal(campo('Cidade'),'Carregando…');assert.equal(campo('Nome'),'Cliente Marquezini');assert.equal(campo('CEP'),'01310-100');
 e.f.release('/api/erp-local/store-sales/resumo');await settle();
 assert.deepEqual(e.calls('/api/erp-local/store-sales/resumo')[0].params,{channel:'ml',store:MARQUEZINI,number:'2000016301250687'});
 assert.equal(e.calls('/api/pedidos-venda/310854/frete')[0].credentials,'same-origin');assert.equal(e.calls('/api/pedidos-venda/310854/alteracoes')[0].credentials,'same-origin');
 assert.deepEqual([...e.panel().querySelectorAll('.pv-grupo-titulo')].map(h=>h.textContent),['Cliente','Venda','Produtos','Totais','Alterações']);
 assert.equal(e.css(e.panel().querySelector('.pv-grupo-titulo')).textTransform,'uppercase');assert.equal(e.css(e.panel().querySelector('.pv-rotulo')).width,'128px');
 assert.deepEqual([...e.panel().querySelectorAll('.pv-campo')].map(c=>[c.querySelector('.pv-rotulo').textContent,c.querySelector('.pv-valor').textContent]),[
  ['Nome','Cliente Marquezini'],['Endereço','Rua X, 123 · apto 4 · Centro'],['CEP','01310-100'],['Cidade','São Paulo / SP'],
  ['Data','27/11/2026'],['Situação','Em aberto'],['Conta','marquezini'],['Marketplace','Mercado Livre'],['Pedido marketplace','2000016301250687'],['Número','310854'],
  ['Produtos','1.318,61'],['Desconto','3,00'],['Frete da plataforma','135,75'],['Total da venda','1.315,61']]);
 assert.ok([...e.panel().querySelectorAll('.pv-campo')].find(c=>c.textContent.startsWith('Total da venda')).querySelector('strong'));
 assert.ok([...e.panel().querySelectorAll('.pv-campo')].find(c=>c.textContent.startsWith('Conta')).querySelector('.store-mark'));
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
 e.cell('2611SEMNUMERO','Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle();
 assert.equal(e.panel().querySelector('h2').textContent,'Pedido 2611SEMNUMERO');
 assert.equal(e.f.calls.filter(c=>c.path.startsWith('/api/pedidos-venda/')).length,davinci);
 assert.equal(campo('Frete da plataforma'),'—');assert.equal(campo('Endereço'),'—');assert.equal(campo('Cidade'),'—');assert.equal(campo('CEP'),'—');
 assert.deepEqual([...e.panel().querySelectorAll('.pv-grupo-titulo')].map(h=>h.textContent),['Cliente','Venda','Produtos','Totais']);
 assert.equal(e.panel().querySelectorAll('[data-pv-alterar]').length,0);
 // Erro do resumo: Endereço e Cidade avisam; o resto vem da lista.
 e.f.resumoResp=[503,{}];e.cell('261130KQCTTCRB','Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle();
 assert.equal(campo('Endereço'),'Não foi possível ler agora.');assert.equal(campo('Cidade'),'Não foi possível ler agora.');assert.equal(campo('Nome'),'Alex Douglas Oliveira Pinto');assert.equal(campo('Total da venda'),'3.095,00');
 assert.match(e.panel().querySelector('.pv-tabela-produtos').textContent,/Kit DG090 \+ A001.*Celular DG090.*Carregador A001/);
});

test('M-180: " · Alterar" on each sold product (never on compositions or copies) when the route allows; up to 8 active products; Salvar with the Idempotency-Key; the line and ALTERAÇÕES change and stay on reopening',async()=>{
 const e=await setup(),d=e.d;
 const open=n=>e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]').click();
 open('2000016301250687');await settle();
 let links=[...e.panel().querySelectorAll('[data-pv-alterar]')];
 assert.equal(links.length,2,'um por produto vendido');assert.ok(links.every(l=>l.closest('tr').classList.contains('pv-item')));
 assert.equal(links[0].closest('.pv-item-sku').textContent,'b112.16.20.24 · Alterar');
 assert.equal(e.css(links[0]).color,'rgb(36, 99, 235)');assert.equal(e.css(links[0]).fontSize,'11px');
 links[0].click();
 const caixa=()=>e.panel().querySelector('.pv-trocar-caixa');
 assert.equal(caixa().querySelector('.pv-trocar-titulo').textContent,'Trocar por');
 const busca=()=>e.panel().querySelector('[data-pv-trocar-q]');
 assert.equal(d.activeElement,busca());assert.equal(busca().placeholder,'Nome ou código do produto...');
 assert.equal(e.css(e.panel().querySelector('tr.pv-trocar>td')).backgroundColor,'rgb(249, 250, 251)');
 const salvar=()=>e.panel().querySelector('[data-pv-trocar-salvar]');assert.ok(salvar().disabled);
 // "kit malas": 12 ativos menos o atual = 11, mostra 8 em A–Z; o inativo não aparece.
 e.type(busca(),'kit malas');
 const nomes=()=>[...e.panel().querySelectorAll('.pv-trocar-nome')].map(n=>n.textContent);
 assert.equal(nomes().length,8);assert.equal(e.panel().querySelector('.pv-trocar-nota').textContent,'Mostrando 8 de 12; continue digitando.');
 assert.ok(!nomes().some(n=>/Rosa|Inativo/.test(n)));assert.deepEqual(nomes(),[...nomes()].sort((a,b)=>a.localeCompare(b,'pt-BR')));
 assert.equal(d.activeElement,busca(),'o foco fica na busca');assert.equal(busca().value,'kit malas');
 e.type(busca(),'zzz');assert.equal(e.panel().querySelector('.pv-trocar-nota').textContent,'Nada encontrado.');
 // A busca acha também as peças (produtos ativos do cadastro); pelo código, só o kit.
 e.type(busca(),'azul claro');assert.deepEqual(nomes(),['Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Azul Claro','Mala Onda 16 Azul Claro','Mala Onda 20 Azul Claro','Mala Onda 24 Azul Claro']);
 e.type(busca(),'b111.16.20');assert.deepEqual(nomes(),['Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Azul Claro']);
 assert.equal(e.panel().querySelector('.pv-trocar-codigo').textContent,'b111.16.20.24 · Disponível 5');
 // 30/11/2026: só entra produto com estoque disponível para a quantidade do pedido (o kit pelo menor dos
 // de dentro, como na lista de Produtos); sem estoque ou sem número conhecido fica de fora, e a nota diz.
 const nota=()=>e.panel().querySelector('.pv-trocar-nota')?.textContent||'';
 // (O Atualizar da barra relê os produtos; o painel e a caixa aberta ficam.)
 const estoque=async v=>{e.f.state.products.find(p=>p.sku==='b111.16.20.24').balances=v;d.querySelector('[data-pv-refresh]').click();await settle();await settle();};
 await estoque([{deposit_id:'geral',available:0}]);assert.ok(caixa(),'a caixa continua aberta');e.type(busca(),'b111.16.20');
 assert.deepEqual(nomes(),[]);assert.equal(nota(),'Nada encontrado com estoque disponível. 1 sem estoque disponível ficou de fora.');
 await estoque([]);e.type(busca(),'b111.16.20');assert.deepEqual(nomes(),[],'sem número conhecido: fora');
 await estoque([{deposit_id:'geral',available:5}]);e.type(busca(),'b111.16.20');assert.deepEqual(nomes(),['Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Azul Claro']);assert.equal(nota(),'');
 e.change(e.panel().querySelector('[data-pv-trocar-item="b111.16.20.24"]'),true);assert.ok(!salvar().disabled);
 e.change(e.panel().querySelector('[data-pv-trocar-item="b111.16.20.24"]'),false);assert.ok(salvar().disabled,'escolha única: desmarcar apaga o Salvar');
 e.change(e.panel().querySelector('[data-pv-trocar-item="b111.16.20.24"]'),true);
 // Recusa: aviso com o motivo, nada muda, a caixa fica.
 e.f.trocarResp=[409,{detail:{code:'tem_nota',message:'Este pedido já tem nota: não dá para trocar o produto.'}}];
 salvar().click();await settle();
 assert.equal(e.notice(),'Este pedido já tem nota: não dá para trocar o produto.');assert.ok(caixa());
 assert.match(e.panel().querySelector('.pv-tabela-produtos').textContent,/Rosa/);
 e.f.trocarResp=null;salvar().click();await settle();
 const posts=e.calls('/api/pedidos-venda/310854/trocar-produto');
 assert.deepEqual(posts.map(c=>c.body),[{sku_antes:'b112.16.20.24',sku_depois:'b111.16.20.24'},{sku_antes:'b112.16.20.24',sku_depois:'b111.16.20.24'}]);
 assert.ok(posts.every(c=>c.credentials==='same-origin'&&c.method==='POST'));
 assert.match(posts[1].headers['Idempotency-Key'],/^[0-9a-f-]{36}$/);
 // A linha: o produto novo com as composições do cadastro, a mesma Qtd e o mesmo valor; ALTERAÇÕES no alto.
 assert.equal(caixa(),null);assert.equal(e.notice(),'Produto trocado no pedido 2000016301250687.');
 const linhas=()=>[...e.panel().querySelectorAll('.pv-tabela-produtos tbody tr')].map(tr=>[tr.className,...[...tr.children].map(td=>td.textContent.trim())]);
 assert.deepEqual(linhas().slice(0,4),[
  ['pv-item','Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Azul Clarob111.16.20.24 · Alterar','1','639,73'],
  ['pv-comp','Mala Onda 16 Azul Clarob111.16','1','—'],['pv-comp','Mala Onda 20 Azul Clarob111.20','1','—'],['pv-comp','Mala Onda 24 Azul Clarob111.24','1','—']]);
 assert.deepEqual([...e.panel().querySelectorAll('.pv-tabela-alteracoes thead th')].map(t=>t.textContent),['Data e hora','Usuário','Alteração']);
 assert.deepEqual(e.panelRows().slice(-1),[['29/11/202617:42','harry potter',ALTERACAO.texto]]);
 assert.equal(e.css(e.panel().querySelector('.pv-tabela-alteracoes th')).backgroundColor,'rgb(243, 244, 246)');
 // Reabrir: o resumo da conta ainda tem o de antes; a tela sobrepõe pelas alterações gravadas.
 e.key(d.body,'Escape');assert.equal(e.panel(),null);open('2000016301250687');await settle();
 assert.equal(linhas()[0][1],'Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Azul Clarob111.16.20.24 · Alterar');
 // Esc na caixa "Trocar por" fecha só a caixa.
 e.panel().querySelector('[data-pv-alterar]').click();assert.ok(caixa());e.key(busca(),'Escape');assert.equal(caixa(),null);assert.ok(e.panel());
 // Sem permissão (a rota diz) e venda de cópia: sem "Alterar".
 e.f.altResp=[200,{numero:'311214',pode_alterar:false,motivo:'O pedido não está em aberto.',alteracoes:[]}];
 open('2000019863142634');await settle();assert.equal(e.panel().querySelectorAll('[data-pv-alterar]').length,0);
 // 30/11/2026: a tela diz por que não dá para alterar agora (antes só escondia o botão).
 assert.equal(e.panel().querySelector('[data-pv-sem-alterar]').textContent,'O pedido não está em aberto.');
 e.f.altResp=null;open('PO-029-1');await settle();assert.equal(e.panel().querySelector('h2').textContent,'Pedido PO-029-1');assert.equal(e.panel().querySelectorAll('[data-pv-alterar]').length,0);assert.equal(e.panel().querySelector('[data-pv-sem-alterar]'),null,'cópia: nem botão nem motivo');
 assert.doesNotMatch(e.panel().textContent,/\blojas?\b|Bling/i);
});

test('30/11: "+ Incluir produto" and the trash on each sold product, only when the route says it can (acoes): Qtd 1–99, only products not in the order and with stock for the quantity, Idempotency-Key; the list and ALTERAÇÕES change and stay; never the last product',async()=>{
 const e=await setup(),d=e.d,P=()=>e.panel();e.f.acoes=['trocar','incluir','remover'];
 const open=n=>e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]').click();
 open('2000016301250687');await settle();
 assert.equal(P().querySelector('.pv-grupo-topo').textContent,'Produtos+ Incluir produto');
 assert.equal(P().querySelectorAll('[data-pv-tirar]').length,2,'uma lixeira por produto vendido');
 assert.ok([...P().querySelectorAll('[data-pv-tirar]')].every(b=>b.closest('tr').classList.contains('pv-item')&&b.querySelector('svg')));
 assert.equal(P().querySelector('[data-pv-tirar]').getAttribute('aria-label'),'Tirar b112.16.20.24 do pedido');
 // Incluir: a caixa fica no fim dos produtos, com a Qtd ao lado da busca.
 P().querySelector('[data-pv-incluir]').click();
 const caixa=()=>P().querySelector('.pv-trocar-caixa'),busca=()=>P().querySelector('[data-pv-trocar-q]'),qtd=()=>P().querySelector('[data-pv-incluir-qtd]'),salvar=()=>P().querySelector('[data-pv-trocar-salvar]');
 const nota=()=>P().querySelector('.pv-trocar-nota')?.textContent||'',nomes=()=>[...P().querySelectorAll('.pv-trocar-nome')].map(n=>n.textContent);
 assert.equal(caixa().querySelector('.pv-trocar-titulo').textContent,'Incluir produto');
 assert.ok(P().querySelector('.pv-tabela-produtos tbody').lastElementChild.classList.contains('pv-trocar'));
 assert.equal(d.activeElement,busca());assert.equal(qtd().value,'1');assert.ok(salvar().disabled);
 assert.equal(nota(),'Entra a R$ 0,01 por unidade e o total do pedido não muda.');
 assert.equal(e.css(qtd()).width,'44px');
 // Os dois produtos que já estão no pedido ficam de fora (13 kits ativos menos 2).
 e.type(busca(),'kit malas');assert.equal(nomes().length,8);assert.equal(nota(),'Mostrando 8 de 11; continue digitando.');assert.ok(!nomes().some(n=>/Rosa|Preto|Inativo/.test(n)));
 e.type(busca(),'bordo');assert.deepEqual(nomes(),['Mala Bordo 24']);assert.equal(P().querySelector('.pv-trocar-codigo').textContent,'b051.24 · Disponível 5');
 // A quantidade manda no estoque: 6 não tem (5 disponíveis); vazia ou zero não busca nem salva.
 e.type(qtd(),'6');assert.deepEqual(nomes(),[]);assert.equal(nota(),'Nada encontrado com estoque disponível. 1 sem estoque disponível ficou de fora.');assert.equal(d.activeElement,qtd(),'o foco fica na Qtd');
 e.type(qtd(),'');assert.equal(nota(),'Informe uma quantidade de 1 a 99.');assert.deepEqual(nomes(),[]);
 e.type(qtd(),'0');assert.equal(nota(),'Informe uma quantidade de 1 a 99.');
 e.type(qtd(),'2x');assert.equal(qtd().value,'2','só dígitos');assert.deepEqual(nomes(),['Mala Bordo 24']);
 e.change(P().querySelector('[data-pv-trocar-item="b051.24"]'),true);assert.ok(!salvar().disabled);
 // Escolhido e a quantidade passa do estoque: o escolhido sai.
 e.type(qtd(),'9');assert.ok(salvar().disabled);e.type(qtd(),'2');e.change(P().querySelector('[data-pv-trocar-item="b051.24"]'),true);
 // Recusa: aviso com o motivo, nada muda, a caixa fica.
 e.f.incluirResp=[409,{detail:{code:'sem_estoque',message:'O produto escolhido não tem estoque disponível para esta quantidade.'}}];
 salvar().click();await settle();
 assert.equal(e.notice(),'O produto escolhido não tem estoque disponível para esta quantidade.');assert.ok(caixa());
 e.f.incluirResp=null;salvar().click();await settle();
 const inclui=e.calls('/api/pedidos-venda/310854/incluir-produto');
 assert.deepEqual(inclui.map(c=>c.body),[{sku:'b051.24',quantidade:2},{sku:'b051.24',quantidade:2}]);
 assert.ok(inclui.every(c=>c.credentials==='same-origin'&&c.method==='POST'&&/^[0-9a-f-]{36}$/.test(c.headers['Idempotency-Key'])));
 assert.equal(caixa(),null);assert.equal(e.notice(),'Produto incluído no pedido 2000016301250687.');
 const itens=()=>[...P().querySelectorAll('.pv-tabela-produtos tbody tr.pv-item')].map(tr=>[...tr.children].map(td=>td.textContent.trim()));
 assert.deepEqual(itens().map(i=>i[0].replace(/ · Alterar ·$/,'')),['Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosab112.16.20.24','Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Pretob115.16.20.24','Mala Bordo 24b051.24']);
 assert.deepEqual(itens()[2].slice(1),['2','0,02'],'entra a R$ 0,01 por unidade');
 assert.deepEqual(e.panelRows().at(-1),['30/11/202610:20','harry potter','Produto incluído: Mala Bordo 24 (b051.24) × 2']);
 // Já no pedido: não aparece mais na busca do Incluir.
 P().querySelector('[data-pv-incluir]').click();e.type(busca(),'bordo');assert.deepEqual(nomes(),[]);
 // A lixeira fecha a caixa do Incluir e pede a confirmação na linha do produto; Esc fecha só a caixa.
 P().querySelector('[data-pv-tirar="0"]').click();
 assert.equal(P().querySelectorAll('.pv-trocar-caixa').length,1,'uma caixa por vez');assert.equal(caixa().querySelector('.pv-trocar-titulo').textContent,'Tirar este produto do pedido?');
 assert.equal(nota(),'O total do pedido cai o valor dele e as parcelas ficam como estão: confira antes da nota.');
 const tirar=()=>P().querySelector('[data-pv-tirar-salvar]');assert.equal(d.activeElement,tirar());assert.equal(tirar().textContent,'Tirar');
 // A confirmação fica logo abaixo do produto e das composições dele (a Rosa tem 3).
 assert.ok(P().querySelectorAll('.pv-tabela-produtos tbody tr')[4].classList.contains('pv-trocar'));
 e.key(tirar(),'Escape');assert.equal(caixa(),null);assert.ok(P());
 P().querySelector('[data-pv-tirar="0"]').click();P().querySelector('[data-pv-tirar-cancelar]').click();assert.equal(caixa(),null);
 assert.equal(e.calls('/api/pedidos-venda/310854/remover-produto').length,0,'nada sai sem o Tirar');
 // Tirar com aviso das parcelas: o aviso é a mensagem (em vermelho), e o produto sai da lista.
 e.f.aviso='Atenção: as parcelas somam 1315.61 e o total do pedido ficou em 675.88. Confira as parcelas antes da nota.';
 P().querySelector('[data-pv-tirar="0"]').click();tirar().click();await settle();
 const tira=e.calls('/api/pedidos-venda/310854/remover-produto');
 assert.deepEqual(tira.map(c=>c.body),[{sku:'b112.16.20.24'}]);assert.match(tira[0].headers['Idempotency-Key'],/^[0-9a-f-]{36}$/);
 assert.equal(e.notice(),e.f.aviso);assert.ok(d.getElementById('notice').classList.contains('error'));
 assert.deepEqual(itens().map(i=>i[0].replace(/ · Alterar ·$/,'')),['Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Pretob115.16.20.24','Mala Bordo 24b051.24']);
 assert.deepEqual(e.panelRows().at(-2),['30/11/202610:25','harry potter','Produto retirado: Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa (b112.16.20.24)']);
 // Recusa do tirar: a caixa fica.
 e.f.aviso=null;e.f.removerResp=[409,{detail:{code:'tem_nota',message:'O pedido já tem nota: o produto não pode mais ser alterado.'}}];
 P().querySelector('[data-pv-tirar="1"]').click();tirar().click();await settle();
 assert.equal(e.notice(),'O pedido já tem nota: o produto não pode mais ser alterado.');assert.ok(caixa());assert.equal(itens().length,2);
 e.f.removerResp=null;tirar().click();await settle();assert.equal(e.notice(),'Produto retirado do pedido 2000016301250687.');
 // Sobrou um produto: sem lixeira (o pedido não fica sem produto); o Alterar e o Incluir seguem.
 assert.equal(itens().length,1);assert.equal(P().querySelectorAll('[data-pv-tirar]').length,0);assert.equal(P().querySelectorAll('[data-pv-alterar]').length,1);assert.ok(P().querySelector('[data-pv-incluir]'));
 // Reabrir: o resumo da conta ainda tem os de antes; a tela sobrepõe pelas alterações gravadas.
 e.key(d.body,'Escape');assert.equal(P(),null);open('2000016301250687');await settle();
 assert.deepEqual(itens().map(i=>i[0]),['Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Pretob115.16.20.24 · Alterar']);
 // Venda de cópia: nem Incluir nem lixeira. Rota de antes (sem `acoes`): só o Alterar.
 open('PO-029-1');await settle();assert.equal(P().querySelector('[data-pv-incluir]'),null);assert.equal(P().querySelectorAll('[data-pv-tirar]').length,0);
 assert.doesNotMatch(P().textContent,/\blojas?\b|Bling/i);
 const v=await setup();v.cell('2000016301250687','Pedido marketplace').querySelector('[data-pv-resumo]').click();await settle();
 assert.equal(v.panel().querySelector('[data-pv-incluir]'),null);assert.equal(v.panel().querySelectorAll('[data-pv-tirar]').length,0);assert.equal(v.panel().querySelectorAll('[data-pv-alterar]').length,2);
 assert.equal(v.panel().querySelector('.pv-grupo-topo').textContent,'Produtos');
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
 assert.equal(e.notice(),'Situação do pedido 2000019863142634 mudada para Em andamento.');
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

test('30/11: the summary shows the situation DaVinci has NOW (a robot may have moved the order after the list was read): VENDA and the list cell follow, the list is not read again; the old route changes nothing',async()=>{
 const e=await setup(),d=e.d,P=()=>e.panel();
 const open=n=>e.cell(n,'Pedido marketplace').querySelector('[data-pv-resumo]').click();
 const venda=()=>[...P().querySelectorAll('.pv-grupo')].find(g=>g.querySelector('.pv-grupo-titulo').textContent==='Venda').textContent;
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
 e.f.situacoesResp=[503,{}];open('261130KQCTTCRB');await settle();assert.match(venda(),/SituaçãoEm aberto/);assert.match(P().textContent,/Produtos/,'o resumo abre mesmo sem essa leitura');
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
