// O Flex do ERP (02/12/2026): as telas de verdade do ERP (os arquivos na ordem do index.html) num navegador de mentira
// (jsdom), com as rotas /api/flex/… do DaVinci em dublês (flex_dubles.cjs). Nada sai daqui: nenhuma plataforma,
// nenhum servidor. M-710 (10/12/2026): a vista Anúncios Flex (e a linha "Todos os anúncios | Anúncios Flex" da aba
// Anúncios) saiu inteira, com os testes dela; o Flex de cada anúncio está nas colunas Estoque Flex e Flex da aba
// Anúncios (anuncios.cjs). Ficam aqui a vista Pedidos Flex do Pedidos e o Raio-X.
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
const code=[...html.matchAll(/<script src="\/assets\/([^"]+)"/g)].map(m=>fs.readFileSync(path.join(assets,m[1]),'utf8')).join('\n');
// M-792 (11/12/2026): a tela Pedidos abre na subaba de ENTRADA (o Gerente; sem ele, a 1ª que a pessoa vê: aqui, o ERP
// sem o portão do DaVinci, a Manutenção). Os testes deste arquivo são da lista da Pedidos: ela já começa na subaba
// Pedidos, como se a pessoa tivesse clicado nela.
const codeNaPedidos=code.replace("let pvSubaba=null;","let pvSubaba='pedidos';");
if(codeNaPedidos===code)throw new Error('pedidos2.js: a subaba nasce null (ainda não decidida)');
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=10)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const wait=ms=>new Promise(r=>setTimeout(r,ms));
// M-1051 (17/12/2026): o texto sem o símbolo da loja (o SVG da Shopee soma um "S" ao textContent; o do ML é imagem).
const semMarca=el=>{const c=el.cloneNode(true);for(const m of c.querySelectorAll('.store-mark'))m.remove();return c.textContent;};
const {fake}=require('./pedidos2_dubles.cjs');
const {flexFake}=require('./flex_dubles.cjs');

// Abre o ERP dentro do DaVinci. `aba:'anuncios'`: Produtos › Anúncios (M-710: sem a vista Anúncios Flex). `aba:'pedidos'`:
// Pedidos 2 › Pedidos Flex (02/12/2026: a vista saiu de Anúncios). `tela:'pedidos'`: abre o Pedidos 2 e não clica em nada.
async function setup(opts={}){
 const nosPedidos=opts.aba==='pedidos'||opts.tela==='pedidos';
 const dom=new JSDOM(html,{url:`http://127.0.0.1:8765/erp?embed=1#${nosPedidos?'orders/store':'products'}`,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,fx=flexFake(opts),f=fake({rotas:fx.rotas});
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 // M-267 (02/12/2026) `tema`: a tela dentro de um DaVinci de mentira (a janela em volta), com o <html data-tema="…">
 // da pessoa, que o navigation.js repete aqui (como no pedidos2.cjs). Sem `tema`, o /erp aberto sozinho.
 let pai=null;if('tema' in opts){pai=new JSDOM('<!doctype html><html><body></body></html>',{url:'http://127.0.0.1:8765/erp-flex'});doms.add(pai);if(opts.tema)pai.window.document.documentElement.setAttribute('data-tema',opts.tema);Object.defineProperty(w,'parent',{value:pai.window,configurable:true});}
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 // `visivel`: a tela à vista (é quando a leitura sozinha da transportadora roda); as esperas vão a zero.
 if(opts.visivel)Object.defineProperty(d,'visibilityState',{value:'visible',configurable:true});
 w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};
 // (No mesmo eval: em modo estrito as variáveis das telas só existem dentro dele.)
 w.eval(codeNaPedidos+'\n;fpTkEspaco=0;fpTkPausa=0;fpMotorEspera=0;window.__vista=v=>pvTrocarVista(v);');await settle();
 const e={dom,w,d,f,fx};
 e.pai=pai?pai.window.document.documentElement:null;e.tema=()=>d.documentElement.getAttribute('data-tema');e.cor=nome=>w.getComputedStyle(d.documentElement).getPropertyValue(nome).trim();
 e.calls=(p,method)=>f.calls.filter(c=>c.path===p&&(!method||c.method===method));
 e.abas=()=>[...d.querySelectorAll('#products-view-tabs button')].map(b=>b.textContent);
 e.notice=()=>d.getElementById('notice').textContent;
 e.css=el=>w.getComputedStyle(el);
 e.change=(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
 e.type=(el,value)=>{el.focus();el.value=value;el.dispatchEvent(new w.Event('input',{bubbles:true}));};
 e.dialogo=()=>d.getElementById('fx-confirma');
 e.confirmar=async(sim=true)=>{const dl=e.dialogo();assert.ok(dl,'a janela de confirmação abriu');dl.querySelector(sim?'[data-fx-sim]':'[data-fx-nao]').click();await settle();};
 // 03/12/2026: a aba "Pedidos Flex" saiu da tela; a vista segue no código e os testes a abrem por dentro.
 e.pedidosFlex=async(n)=>{w.__vista('flex');await settle(n);};e.todosPedidos=async()=>{w.__vista('todos');await settle();};
 if(opts.aba==='pedidos')await e.pedidosFlex();
 else if(opts.aba){d.querySelector('[data-products-view="listings"]').click();await settle();}
 return e;
}

// M-710 (10/12/2026): a aba Anúncios abre direto na tabela, com ou sem acesso ao Flex: sem a linha "Todos os anúncios |
// Anúncios Flex", sem a vista Anúncios Flex e sem ler nada dela (a lista, o resumo, a config, a releitura de 60 s).
test('M-710: no row of views and no Anúncios Flex view in the Anúncios tab, with or without access to the Flex; the access is still read once; nothing of the old view is read',async()=>{
 for(const acesso of [false,true]){
  const e=await setup({acesso}),d=e.d;
  assert.deepEqual(e.abas(),['Anúncios','Conferência','Movimentação','Produto x Anúncio','Produtos'],'o Flex não tem aba na navegação de cima (M-795: em A–Z)');
  d.querySelector('[data-products-view="listings"]').click();await settle();
  assert.equal(d.body.dataset.productsTab,'listings');assert.ok(d.querySelector('[data-products-view="listings"]').classList.contains('active'));
  for(const resto of ['.fx-subtabs','[data-flex-sub]','.flex-list','#fx-bar','.fx-cartao','[data-fx-cartao]','[data-fx-row]','table.fx-grid','[data-fx-marcar-todos]','[data-fx-local]'])assert.equal(d.querySelector(resto),null,`${acesso}: ${resto}`);
  assert.equal(d.querySelector('.anuncios-list').firstElementChild,d.getElementById('anuncios-bar'),'a tabela abre direto: a barra no topo');
  assert.doesNotMatch(d.getElementById('content').textContent,/Todos os anúncios|Anúncios Flex|Sistema quer|Aprovar|Sincronizar Flex|Onde agir hoje|Chaves do Flex/);
  assert.deepEqual(e.calls('/api/flex/acesso').map(c=>[c.method,c.credentials]),[['GET','same-origin']],'uma pergunta só');
  for(const rota of ['/api/flex/anuncios','/api/flex/config','/api/flex/regras','/api/logistica'])assert.equal(e.calls(rota).length,0,`${acesso}: ${rota}`);
  await wait(50);assert.equal(e.calls('/api/flex/anuncios').length,0,'nada relê sozinho');
 }
 // As funções da vista saíram do código (flex-tab.js e listings-tab.js).
 assert.doesNotMatch(code,/function (flexSubTabs|flexPage|flexAnunciosPage|fxAprovar|fxSincronizar|fxLigarSelecionados|fxDesligarSelecionados|fxCartoes)\b|data-fx-(aprovar|cartao|row|sincronizar|ligar|desligar|marcar-todos|local|regras|onde-agir)\b|data-flex-sub="/);
});

test('03/12: a aba "Pedidos Flex" saiu do Pedidos: ninguém vê a linha de vistas, com ou sem acesso ao Flex, e o acesso continua lido; a vista segue guardada no código (sem entrada na tela) e, aberta por dentro, deixa a lista parada e volta como estava',async()=>{
 const sem=await setup({acesso:false,tela:'pedidos'});
 assert.equal(sem.d.querySelector('.pv-vistas'),null);assert.ok(sem.d.querySelector('.pv-list'));
 assert.equal(sem.calls('/api/flex/acesso').length,1);assert.equal(sem.calls('/api/logistica').length,0);
 const e=await setup({tela:'pedidos'}),d=e.d,listas=()=>e.calls('/api/erp-local/store-sales/lista').length;
 assert.equal(d.querySelector('.pv-vistas'),null,'a linha de vistas saiu da tela');assert.equal(d.querySelector('[data-pv-vista]'),null);
 assert.doesNotMatch(d.getElementById('content').textContent,/Pedidos Flex|Todos os pedidos/);
 // M-693 (10/12/2026): a dica saiu; no topo, acima da barra, ficam as subabas Manutenção | Pedidos.
 assert.equal(d.querySelector('[data-pv-dica]'),null);assert.equal(d.querySelector('.pv-list').firstElementChild,d.getElementById('pv-subabas'),'as subabas ficam no topo, acima da barra');
 assert.ok(d.getElementById('pv-bar'));assert.ok(d.querySelector('table.pv-grid'));
 assert.equal(e.calls('/api/flex/acesso').length,1,'o acesso segue lido: libera o grupo Flex do filtro Situação e o Raio-X do painel');
 assert.equal(e.calls('/api/logistica').length,0,'nada do Flex é lido antes de precisar');assert.equal(e.calls('/api/flex/pedidos').length,0);
 // A vista guardada: o painel do lado aberto fecha ao trocar, a lista fica parada.
 d.querySelector('[data-pv-status]').click();await settle();assert.ok(d.getElementById('pv-painel'));assert.ok(d.body.dataset.painelLateral);
 const antes=listas();
 await e.pedidosFlex();
 assert.equal(d.body.dataset.ordersView,'store');assert.equal(d.querySelector('.flex-list').dataset.flexSubAtual,'pedidos');assert.equal(d.querySelector('.pv-vistas'),null);
 assert.equal(d.getElementById('pv-bar'),null);assert.equal(d.querySelector('table.pv-grid'),null);assert.ok(d.querySelector('[data-fp-frame]'));
 assert.equal(d.getElementById('pv-painel'),null);assert.equal(d.body.dataset.painelLateral,undefined);
 assert.deepEqual(e.calls('/api/logistica').map(c=>c.search),['?envio=flex']);
 d.querySelector('[data-fp-cartao]').click();await settle();assert.ok(d.querySelector('[data-fp-frame]'));assert.equal(listas(),antes);
 // De volta à lista como estava, sem pedir de novo.
 await e.todosPedidos();
 assert.ok(d.getElementById('pv-bar'));assert.ok(d.querySelector('table.pv-grid'));assert.equal(d.querySelector('[data-fp-frame]'),null);assert.equal(listas(),antes);
 assert.equal(e.calls('/api/logistica').length,1);
});






test('Pedidos Flex reads Logística\'s Flex cases and draws them in the Produtos 2 pattern: bar, the "sem peça" warning, cards, situation labels, the twelve columns, Onde agir hoje, the Raio-X of the clicked order and the "sem peça" board',async()=>{
 const e=await setup({aba:'pedidos'}),d=e.d,linha=id=>d.querySelector(`tr[data-fp-row="${id}"]`),cel=id=>[...linha(id).children].slice(0,-1).map(td=>td.textContent.replace(/\s+/g,' ').trim());
 // Leituras: a lista da Logística só com envio=flex, os pedidos sem peça e o resumo dos anúncios (a contagem da outra vista).
 assert.deepEqual(e.calls('/api/logistica').map(c=>[c.method,c.search,c.credentials]),[['GET','?envio=flex','same-origin']]);
 assert.deepEqual(e.calls('/api/flex/pedidos').map(c=>c.search),['?so_alerta=true&abertos=true']);assert.deepEqual(e.calls('/api/flex/anuncios'),[],'M-1114: sem a contagem do Aprovar');
 assert.deepEqual([...d.querySelectorAll('.fx-subtabs button')].map(b=>b.textContent.replace(/\s+/g,' ').trim()),[],'03/12: sem linha de abas');
 // Barra: busca, quatro menus e a Data, Atualizar e a contagem (de fábrica: só os a acompanhar).
 const bar=d.getElementById('fp-bar');
 assert.equal(bar.querySelector('[data-fp-busca]').placeholder,'Buscar pedido, produto, SKU, conta, rastreio...');
 assert.deepEqual([...bar.querySelectorAll('[data-fp-menu]')].map(b=>b.textContent.trim()),['Plataforma','Conta','Mostrar: a acompanhar','Situação','Data']);
 assert.equal(bar.querySelector('[data-fp-count]').textContent,'5 de 6 pedidos');assert.ok(bar.querySelector('[data-fp-motor]').classList.contains('catalog-bar-primary'));assert.match(bar.querySelector('[data-fp-motor]').title,/a tela também se atualiza sozinha a cada 30 s/);assert.match(code,/FP_RELER_MS=30000/);
 assert.equal(d.querySelector('[data-fp-ir-sem-peca]').textContent,'2 pedido(s) Flex sem peça em São Bernardo do Campo');
 // Cartões e etiquetas da situação.
 assert.deepEqual([...d.querySelectorAll('.fx-cartoes [data-fp-cartao]')].map(c=>[c.querySelector('.fx-cartao-nome').textContent,c.querySelector('.fx-cartao-n').textContent,c.classList.contains('is-on')]),
  [['A acompanhar','5',true],['Sem regra (decidir)','1',false],['Monitorar','3',false],['Problemas','1',false],['Com chamado','1',false]]);
 assert.deepEqual([...d.querySelectorAll('[data-fp-situacao]')].map(b=>b.textContent.trim()),['2 Em andamento','1 Em digitação','1 Aguardando Devolução','1 Problemas']);
 // Lista: as doze colunas; o entregue e resolvido (308001) fica escondido em "A acompanhar"; o Problemas sem chamado aparece.
 assert.deepEqual([...d.querySelectorAll('table.fp-grid thead th:not(.pv-resto)')].map(th=>th.textContent),['Data','Pedido','Conta','Cliente','SKU','Produto','Status','Situação','Transportadora','Chamado','Regra']);
 // M-1052: uma coluna "Pedido" só = o símbolo da loja + o nº na plataforma (com copiar); a dica diz que é o da plataforma.
 assert.equal(d.querySelector('table.fp-grid thead th:nth-child(2)').title,'Número do pedido na plataforma');assert.equal(d.querySelectorAll('table.fp-grid col').length,12);
 assert.deepEqual([...d.querySelectorAll('tr[data-fp-row]')].map(tr=>tr.dataset.fpRow),['l-1','l-2','l-3','l-4','l-6']);
 let c=cel('l-1');
 assert.deepEqual([c[1],c[2],c[3],c[4],c[5],c[7]],['2000019919593776','fioresem peça em São Bernardo do Campo','Cliente Um','dg017.sp','Uranyx F109S 24.256 - Preto','Em digitação']);
 assert.equal(linha('l-1').children[1].title,'Mercado Livre 2000019919593776');assert.ok(linha('l-1').querySelector('.fp-plataforma-numero .store-mark:not(.generic) image'),'o símbolo do ML na coluna Pedido');assert.doesNotMatch(linha('l-1').textContent,/311698/);
 assert.equal(semMarca(linha('l-3').children[1]).trim(),'261129H3YNSY25');assert.equal(linha('l-3').querySelector('.fp-plataforma-numero .store-mark').title,'Shopee');
 assert.match(c[6],/^Pago \| Pronto p\/ envio \| Etiqueta impressadesde ~\d\d\/\d\d \d\d:\d\d · há 13 min$/);assert.equal(c[8],'ainda não está na transportadoraQLKHD123456');assert.equal(c[10],'sem regra Flex');
 assert.ok(linha('l-1').classList.contains('is-atencao'),'sem regra: a linha em vermelho');assert.match(linha('l-1').querySelector('.fp-sem-peca').title,/Sem peça no \.sp/);
 assert.deepEqual([...linha('l-1').querySelectorAll('[data-copy]')].map(b=>b.dataset.copy),['2000019919593776','Pago | Pronto p/ envio | Etiqueta impressa','QLKHD123456']);
 c=cel('l-3');assert.equal(c[5],'Uranyx WP53S 16.128 - Preto ×2');assert.equal(c[9],'AbertoNão entregou');assert.equal(c[10],'monitorar');
 assert.match(c[8],/^EM ROTA DE ENTREGAEM ROTA DE ENTREGA · .*2 tentativa\(s\)CEP do pedido diferente do da entrega \(pedido 02730-000 · entrega 02731-010\)BR261129XPTO$/);
 assert.match(linha('l-3').querySelector('[data-fp-cep]').title,/A NF automática do DaVinci segura este pedido/);assert.match(linha('l-3').querySelector('[data-fp-tracken]').title,/^Remessa R-2 · EM ROTA DE ENTREGA\n.* · COLETADO\n.*\(2ª tentativa\)/);
 assert.match(cel('l-4')[8],/DEVOLVIDO.*Devolução: Objeto não localizado no fluxo postal$/);assert.equal(cel('l-6')[9],'sem chamado abertoNão entregou');assert.equal(cel('l-6')[7],'Problemas');
 assert.doesNotMatch(d.querySelector('.flex-list').textContent,/Bling|undefined|NaN/);
 // Onde agir hoje: o grave primeiro; "Abrir" leva ao Raio-X, "Ver" filtra.
 // M-1052: o item de um pedido leva o símbolo + o nº da plataforma no <strong>; a dica e a lista do grupo, o nome + nº.
 assert.deepEqual([...d.querySelectorAll('[data-fp-agir]')].map(a=>[a.dataset.fpAgir,semMarca(a.querySelector('strong')),a.querySelector('.fx-ver').textContent]),
  [['problemas_sem_chamado','Problemas sem chamado · 1','Ver'],['grave-l-4','261116DM18QFVX · Objeto não localizado no fluxo postal','Abrir'],['flex-l-1','2000019919593776 · Flex sem peça em São Bernardo do Campo','Abrir'],['sem_regra','Sem regra · 1','Ver'],['divergencia','Divergência · 1','Ver'],['monitorar','Monitorar · 3','Ver']]);
 assert.ok(d.querySelector('[data-fp-agir="problemas_sem_chamado"]').classList.contains('is-grave'));
 const grave=d.querySelector('[data-fp-agir="grave-l-4"] strong');assert.equal(grave.title,'Shopee 261116DM18QFVX · Objeto não localizado no fluxo postal');assert.equal(grave.querySelector('.store-mark').title,'Shopee');
 assert.equal(d.querySelector('[data-fp-agir="flex-l-1"] strong').title,'Mercado Livre 2000019919593776 · Flex sem peça em São Bernardo do Campo');assert.ok(d.querySelector('[data-fp-agir="flex-l-1"] strong .store-mark image'));
 assert.equal(d.querySelector('[data-fp-agir="problemas_sem_chamado"] .fx-agir-texto span').textContent,'ninguém olhando · Mercado Livre 2000019900000002');
 // Raio-X: de fábrica a dica; o clique na linha abre (e marca a linha); clicar de novo ou Esc fecha.
 assert.match(d.querySelector('[data-fp-raio]').textContent,/^Raio-XClique num pedido para ver o Raio-X/);
 linha('l-3').children[4].click();await settle();
 const raio=d.querySelector('[data-fp-raio]'),titulo=raio.querySelector('.fx-caixa-titulo');assert.match(semMarca(titulo),/^Raio-X · 261129H3YNSY25×$/);assert.equal(titulo.querySelector('.store-mark').title,'Shopee');assert.doesNotMatch(titulo.textContent,/311099/);assert.ok(linha('l-3').classList.contains('is-open'));
 assert.deepEqual([...raio.querySelectorAll('.fp-secao h4')].map(h=>h.textContent),['Produtos','Status na plataforma','Envio','Situação','Transportadora do Flex (TRACKen)','Chamado']);
 assert.match(raio.querySelector('.fp-raio-topo').textContent,/^barbosa · Shopee · \d\d\/\d\d\/\d{4}Pedido na plataforma: 261129H3YNSY25Cliente: Cliente Três$/);
 assert.match(raio.textContent,/Chave: Aguardando confirmação/);assert.match(raio.textContent,/Regra da aba Status: Situação: Problemas · Mensagem no pedido · Mensagem Threema monitorar/);assert.match(raio.textContent,/Protocolo: CH-77Estado: Aberto/);
 const tk=raio.querySelector('[data-fp-raio-tracken]').textContent;assert.match(tk,/EM ROTA DE ENTREGA · remessa R-2Previsão: \d\d\/\d\d\/\d{4}Observação da entrega: cliente ausente2 tentativa\(s\) sem entrega/);
 assert.deepEqual([...raio.querySelectorAll('.fp-historico li')].map(li=>li.textContent.replace(/^.*? · /,'')),['EM ROTA DE ENTREGA (2ª tentativa)','COLETADO'],'o histórico do mais novo para o mais antigo');
 assert.equal(e.f.calls.filter(x=>x.method!=='GET'&&/^\/api\/(flex|logistica)/.test(x.path)).length,0,'abrir o Raio-X não chama nada');
 e.dom.window.document.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));await settle();assert.equal(d.querySelector('tr.is-open'),null);
 d.querySelector('[data-fp-agir="grave-l-4"] .fx-ver').click();await settle();assert.match(d.querySelector('[data-fp-raio] .fx-caixa-titulo').textContent,/261116DM18QFVX/);assert.match(d.querySelector('[data-fp-raio]').textContent,/Devolução: BR261116VOLTA — Objeto não localizado no fluxo postal/);
 // Quadro "sem peça" embaixo da lista: o que falta em cada um; o número leva o pedido para a busca.
 const quadro=d.querySelector('[data-fp-sem-peca-quadro]');assert.equal(quadro.querySelector('.fx-caixa-titulo').textContent,'Pedidos Flex sem peça em São Bernardo do Campo · 2');
 assert.deepEqual([...quadro.querySelectorAll('thead th')].map(th=>th.textContent),['Pedido','Conta','SKU','Despachar até','O que falta','Ação']);
 const s1=[...quadro.querySelectorAll('tbody tr')[0].children].map(td=>td.textContent.replace(/\s+/g,' ').trim()),s2=[...quadro.querySelectorAll('tbody tr')[1].children].map(td=>td.textContent.replace(/\s+/g,' ').trim());
 assert.equal(s1[0],'2000019919593776visto há 30 min');assert.match(s1[3],/prazo vencido$/);assert.equal(s1[4],'Sem peça no .sp: dg017 tem 0 livres.');assert.equal(s1[5],'—');
 assert.ok(quadro.querySelector('tbody tr:first-child .store-mark image'),'o símbolo do ML');assert.equal(quadro.querySelector('tbody tr:nth-child(2) .store-mark').title,'Shopee');assert.match(s2[0],/^S261128ABCDEFvisto /);
 assert.doesNotMatch(quadro.textContent,/311698|311000|9001|9002/,'nem o nº de hoje (com o da plataforma) nem o bling_id');
 assert.equal(s2[4],'Já saiu sem passar pelo .sp — acerte o estoque (transferência para o .sp).');assert.equal(s2[5],'Estoque acertado');
});

test('03/12: no Pedidos, clicar no Envio "Flex" abre no painel do lado o Raio-X do caso (status, envio, chamado) com as ações de quem pode agir; os casos do Flex só são lidos nessa hora; quem só vê não age; os outros envios mostram o caso da Logística',async()=>{
 const e=await setup({tela:'pedidos'}),d=e.d,envio=nome=>[...d.querySelectorAll('button[data-pv-envio]')].find(b=>b.textContent===nome);
 e.fx.casos[1].pedido_bling='311214';e.fx.casos[1].rastreio='AB123456789BR';
 // As subabas ficam numa linha antes da barra (a aba Pedidos Flex saiu) e a lista vai até o fim (sem a coluna do lado).
 // M-693 (10/12/2026): no lugar da dica ("Clique no pedido, na situação…"), que saiu, as subabas Manutenção | Pedidos.
 const subabas=d.getElementById('pv-subabas');assert.equal(d.querySelector('[data-pv-dica]'),null);assert.equal(subabas.querySelector('.active').textContent,'Pedidos');
 assert.equal(d.querySelector('.pv-vistas'),null);assert.equal(d.querySelector('.pv-list').firstElementChild,subabas);assert.equal(subabas.nextElementSibling,d.getElementById('pv-bar'));assert.equal(d.querySelector('.pv-lado'),null);
 assert.equal(e.calls('/api/logistica').length,0);
 envio('Flex').click();await settle();
 const p=()=>d.getElementById('pv-painel'),raio=()=>p().querySelector('[data-pv-raio]');
 assert.equal(p().dataset.tipo,'envio');assert.match(p().querySelector('#pv-painel-titulo').textContent,/^Envio do pedido 2000019863142634/);
 assert.equal(e.calls('/api/logistica').length,1,'os casos do Flex são lidos ao abrir o painel de um pedido Flex');
 assert.equal(p().querySelector('[data-pv-envio-tipo] strong').textContent,'Flex');
 assert.equal(raio().dataset.pvRaio,'l-2');assert.ok(raio().classList.contains('fx-lado'));assert.ok(raio().querySelector('.fp-raio'));
 const secoes=()=>[...raio().querySelectorAll('.fp-secao h4')].map(h=>h.textContent.trim());
 for(const t of ['Envio','Chamado'])assert.ok(secoes().some(x=>x.startsWith(t)),'seção '+t+': '+secoes().join(' | '));
 assert.match(raio().textContent,/Cliente Dois/);assert.match(raio().textContent,/Devolução solicitada/);
 assert.equal(raio().querySelector('[data-fp-editar]').textContent,'Editar caso');
 // A lista continua a de todos os pedidos, atrás do painel.
 assert.ok(d.querySelector('table.pv-grid'));assert.equal(d.getElementById('fx-bar'),null);assert.ok(d.querySelector('.pv-list'));
 // As ações do Raio-X valem aqui: "Atualizar localização" (Correios) vai ao DaVinci e o painel redesenha no lugar.
 const loc=raio().querySelector('[data-fp-localizacao]');assert.equal(loc.textContent,'Atualizar localização');loc.click();await settle();
 assert.deepEqual(mudancas(e),[['POST','/api/logistica/l-2/atualizar-rastreio']]);assert.match(e.notice(),/^Localização atualizada/);
 assert.equal(raio().dataset.pvRaio,'l-2');assert.equal(p().dataset.tipo,'envio');
 // "Editar caso" abre a janela por cima; o Esc não fecha o painel por baixo dela.
 raio().querySelector('[data-fp-editar]').click();await settle();assert.ok(d.getElementById('fp-editar'));
 d.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));await settle();assert.ok(p(),'o painel continua aberto');
 d.getElementById('fp-editar')?.querySelector('[data-fp-janela-fechar]').click();await settle();assert.equal(d.getElementById('fp-editar'),null);assert.ok(raio());
 // Outro envio (Agência): o tipo e o caso da Logística, sem Raio-X.
 envio('Agência').click();await settle();
 assert.equal(p().querySelector('[data-pv-envio-tipo] strong').textContent,'Agência');assert.equal(raio(),null);
 // Fechado o painel, os botões do Flex deixam de valer e nada do Flex fica na tela.
 p().querySelector('[data-pv-painel-fechar]').click();await settle();assert.equal(p(),null);assert.equal(d.querySelector('[data-fp-editar]'),null);
 // Flex sem caso na Logística do Flex: fica o tipo e o caso da Logística.
 const semCaso=await setup({tela:'pedidos'});
 [...semCaso.d.querySelectorAll('button[data-pv-envio]')].find(b=>b.textContent==='Flex').click();await settle();
 assert.equal(semCaso.calls('/api/logistica').length,1);assert.equal(semCaso.d.querySelector('#pv-painel [data-pv-raio]'),null);assert.equal(semCaso.d.querySelector('#pv-painel [data-pv-envio-tipo] strong').textContent,'Flex');
 // Quem só vê: o mesmo Raio-X, sem botão de agir.
 const so=await setup({tela:'pedidos',podeAgir:false});so.fx.casos[1].pedido_bling='311214';so.fx.casos[1].rastreio='AB123456789BR';
 [...so.d.querySelectorAll('button[data-pv-envio]')].find(b=>b.textContent==='Flex').click();await settle();
 const rs=so.d.querySelector('#pv-painel [data-pv-raio]');assert.equal(rs.dataset.pvRaio,'l-2');assert.equal(rs.querySelector('[data-fp-localizacao]'),null);assert.equal(rs.querySelector('[data-fp-editar]').textContent,'Ver caso');
 assert.deepEqual(mudancas(so),[]);
 // Quem não vê o Flex: nada do Flex é lido.
 const sem=await setup({acesso:false,tela:'pedidos'});
 [...sem.d.querySelectorAll('button[data-pv-envio]')].find(b=>b.textContent==='Flex').click();await settle();
 assert.equal(sem.calls('/api/logistica').length,0);assert.equal(sem.d.querySelector('#pv-painel [data-pv-raio]'),null);assert.ok(sem.d.querySelector('#pv-painel [data-pv-envio-tipo]'));
});

test('03/12: os grupos do Flex (os cartões de Pedidos Flex) ficam dentro do filtro Situação do Pedidos, sob o título "Flex": lidos ao abrir o menu, marcados listam os pedidos deles em qualquer situação; mexer numa situação comum desmarca; quem não vê o Flex não vê o título',async()=>{
 const sem=await setup({acesso:false,tela:'pedidos'});sem.d.querySelector('[data-pv-menu="situacao"]').click();await settle();
 assert.ok(sem.d.querySelector('[data-pv-menu-box="situacao"]'));assert.equal(sem.d.querySelector('[data-pv-flex-titulo]'),null);assert.equal(sem.calls('/api/logistica').length,0);
 const e=await setup({tela:'pedidos'}),d=e.d,listas=()=>e.calls('/api/erp-local/store-sales/lista'),ultima=()=>listas().at(-1).body;
 e.fx.casos[1].pedido_bling='311214';
 const botao=()=>d.querySelector('[data-pv-menu="situacao"]'),box=()=>d.querySelector('[data-pv-menu-box="situacao"]'),abre=()=>{if(!box())botao().click();return box();};
 const caixa=k=>abre().querySelector(`[data-pv-option="flex_grupo"][value="${k}"]`),naTela=()=>[...d.querySelectorAll('tr[data-pv-row]')].map(tr=>tr.dataset.pvRow.split('|').at(-1));
 assert.equal(e.calls('/api/logistica').length,0);const situacoes=ultima().situacoes;assert.ok(Array.isArray(situacoes));
 abre();await settle();
 assert.equal(e.calls('/api/logistica').length,1,'os casos do Flex são lidos quando o menu Situação abre');
 const titulo=box().querySelector('[data-pv-flex-titulo]');assert.equal(titulo.textContent,'Flex');assert.ok(titulo.classList.contains('pv-menu-grupo'));
 assert.ok(titulo.previousElementSibling.querySelector('[data-pv-option="situacao"]'),'o título vem depois das situações');
 assert.deepEqual([...box().querySelectorAll('[data-pv-option="flex_grupo"]')].map(i=>[i.value,i.parentElement.textContent.trim(),i.checked]),
  [['acompanhar','A acompanhar (5)',false],['sem_regra','Sem regra (decidir) (1)',false],['monitorar','Monitorar (3)',false],['problemas','Problemas (1)',false],['chamado','Com chamado (1)',false]]);
 assert.equal(box().querySelector('.pv-flex-nota').textContent,'Os grupos do Flex marcados aparecem em qualquer situação.');
 // Marcar "Monitorar": a lista pede só os pedidos do grupo, sem a situação; o botão diz que é do Flex.
 e.change(caixa('monitorar'),true);await settle();
 assert.deepEqual(ultima().numeros,['309220','311099','311214']);assert.equal('situacoes' in ultima(),false);assert.equal(botao().textContent.trim(),'Situação (Flex 1)');assert.ok(botao().classList.contains('is-filtered'));
 assert.deepEqual(naTela(),['2000019863142634']);
 // Dois grupos somam, sem repetir.
 e.change(caixa('problemas'),true);await settle();assert.deepEqual(ultima().numeros,['307500','309220','311099','311214']);assert.equal(botao().textContent.trim(),'Situação (Flex 2)');
 // Mexer numa situação comum desmarca os grupos do Flex: a pessoa voltou a filtrar por situação.
 const comum=abre().querySelector('[data-pv-option="situacao"]:not(:checked)')||abre().querySelector('[data-pv-option="situacao"]');
 e.change(comum,!comum.checked);await settle();
 assert.equal('numeros' in ultima(),false);assert.ok(Array.isArray(ultima().situacoes));assert.doesNotMatch(botao().textContent,/Flex/);
 assert.deepEqual([...abre().querySelectorAll('[data-pv-option="flex_grupo"]')].map(i=>i.checked),[false,false,false,false,false]);
 // "Limpar" também desmarca os grupos.
 e.change(caixa('chamado'),true);await settle();assert.equal(botao().textContent.trim(),'Situação (Flex 1)');
 abre().querySelector('[data-pv-none="situacao"]').click();await settle();assert.equal('numeros' in ultima(),false);assert.doesNotMatch(botao().textContent,/Flex/);
 // A leitura dos casos falhou: o menu diz, sem caixinhas.
 const ruim=await setup({tela:'pedidos'});ruim.fx.casosResp=[503,{}];
 ruim.d.querySelector('[data-pv-menu="situacao"]').click();await settle();
 assert.equal(ruim.d.querySelector('[data-pv-flex-titulo]').textContent,'Flex');assert.equal(ruim.d.querySelectorAll('[data-pv-option="flex_grupo"]').length,0);
 assert.equal(ruim.d.querySelector('[data-pv-flex-espera]').textContent,'Não foi possível ler os pedidos Flex agora.');
});

test('Pedidos Flex filters on the screen as Logística does (Mostrar, Plataforma, Conta, Situação, Data, busca, cards and labels) and acts only through DaVinci: Atualizar status of one order and Estoque acertado, with confirmation',async()=>{
 const e=await setup({aba:'pedidos'}),d=e.d,ids=()=>[...d.querySelectorAll('tr[data-fp-row]')].map(tr=>tr.dataset.fpRow),conta=()=>d.querySelector('[data-fp-count]').textContent;
 const escolher=async(key,valor)=>{if(!d.querySelector(`[data-fp-menu-box="${key}"]`))d.querySelector(`[data-fp-menu="${key}"]`).click();const r=[...d.querySelectorAll(`[data-fp-menu-box="${key}"] input`)].find(i=>i.value===valor);r.checked=true;e.change(r);await settle();};
 const leituras=e.calls('/api/logistica').length;
 // Mostrar: Tudo traz também o que já chegou ao fim; o primeiro cartão muda de nome.
 await escolher('mostrar','tudo');assert.deepEqual(ids(),['l-1','l-2','l-3','l-4','l-5','l-6']);assert.equal(conta(),'6 de 6 pedidos');
 assert.equal(d.querySelector('[data-fp-cartao="all"] .fx-cartao-nome').textContent,'Pedidos');assert.match(d.querySelector('.fx-subtitulo').textContent,/todos os pedidos/);
 await escolher('plataforma','ml');assert.deepEqual(ids(),['l-1','l-5','l-6']);
 assert.deepEqual([...(d.querySelector('[data-fp-menu="conta"]').click(),d.querySelectorAll('[data-fp-menu-box="conta"] label'))].map(l=>l.textContent),['Todas','atlas','barbosa','fiore','mega']);
 await escolher('conta','atlas');assert.deepEqual(ids(),['l-5','l-6']);
 await escolher('situacao','Problemas');assert.deepEqual(ids(),['l-6']);assert.equal(d.querySelector('[data-fp-menu="situacao"]').textContent.trim(),'Situação: Problemas');
 assert.equal(e.calls('/api/logistica').length,leituras,'os filtros são na tela: nada é lido de novo');
 d.querySelector('[data-fp-limpar]').click();await settle();assert.equal(conta(),'5 de 6 pedidos');
 // Cartões e etiquetas filtram; clicar de novo solta; o "Ver" de Onde agir hoje liga o cartão.
 d.querySelector('.fx-cartoes [data-fp-cartao="monitorar"]').click();await settle();assert.deepEqual(ids(),['l-2','l-3','l-4']);
 assert.deepEqual([...d.querySelectorAll('[data-fp-situacao]')].map(b=>b.textContent.trim()),['2 Em andamento','1 Aguardando Devolução'],'as etiquetas contam dentro do cartão');
 d.querySelector('[data-fp-situacao="Aguardando Devolução"]').click();await settle();assert.deepEqual(ids(),['l-4']);
 d.querySelector('[data-fp-situacao="Aguardando Devolução"]').click();await settle();d.querySelector('.fx-cartoes [data-fp-cartao="monitorar"]').click();await settle();assert.equal(ids().length,5);
 d.querySelector('[data-fp-agir="problemas_sem_chamado"] .fx-ver').click();await settle();assert.deepEqual(ids(),['l-6']);
 d.querySelector('[data-fp-limpar]').click();await settle();
 // Data (De/Até, pelo dia do pedido) e busca (pedido, produto, SKU, conta, rastreio, cliente).
 d.querySelector('[data-fp-menu="data"]').click();await settle();const de=d.querySelector('[data-fp-data="de"]');de.value=new Date(Date.now()-2*86400000).toISOString().slice(0,10);e.change(de);await settle();
 assert.deepEqual(ids(),['l-1','l-2']);d.querySelector('[data-fp-data-limpar]').click();await settle();assert.equal(ids().length,5);
 e.type(d.querySelector('[data-fp-busca]'),'wp53s');await wait(300);await settle();assert.deepEqual(ids(),['l-3']);assert.equal(d.activeElement,d.querySelector('[data-fp-busca]'));
 e.type(d.querySelector('[data-fp-busca]'),'BR261116VOLTA');await wait(300);await settle();assert.deepEqual(ids(),['l-4']);
 // O número do quadro "sem peça" leva o pedido para a busca (em Tudo, para achar mesmo o já resolvido).
 d.querySelector('[data-fp-buscar="2000019919593776"]').click();await settle();assert.deepEqual(ids(),['l-1']);assert.equal(d.querySelector('[data-fp-busca]').value,'2000019919593776');assert.equal(d.querySelector('[data-fp-menu="mostrar"]').textContent.trim(),'Mostrar: tudo');
 d.querySelector('[data-fp-limpar]').click();await settle();
 // Atualizar status de UM pedido: a rota da Logística da plataforma dele; a linha troca e o que a transportadora disse fica.
 e.fx.novoStatus='Pago | Enviado';
 d.querySelector('tr[data-fp-row="l-1"] [data-fp-atualizar-status]').click();await settle();
 const mexeu=()=>e.f.calls.filter(c=>c.method==='POST'&&/^\/api\/(flex|logistica)/.test(c.path));
 assert.deepEqual(mexeu().map(c=>[c.path,c.credentials]),[['/api/logistica/l-1/atualizar-meli','same-origin']]);
 assert.equal(e.notice(),'Status atualizado · Pago | Pronto p/ envio | Etiqueta impressa → Pago | Enviado');assert.match(d.querySelector('tr[data-fp-row="l-1"] .fp-status-texto').textContent,/^Pago \| Enviado/);
 assert.match(d.querySelector('tr[data-fp-row="l-1"] [data-fp-tracken]').textContent,/ainda não está na transportadora/);assert.equal(d.querySelector('[data-fp-raio] [data-fp-raio-fechar]'),null,'o botão da linha não abre o Raio-X');
 d.querySelector('tr[data-fp-row="l-2"]').children[0].click();await settle();
 d.querySelector('[data-fp-raio] [data-fp-atualizar-status]').click();await settle();
 assert.equal(mexeu().at(-1).path,'/api/logistica/l-2/atualizar-shopee');assert.match(e.notice(),/^Status (atualizado|conferido)/);
 e.fx.atualizarResp=[502,{detail:{code:'sem_acesso'}}];d.querySelector('[data-fp-raio] [data-fp-atualizar-status]').click();await settle();
 assert.equal(e.notice(),'Não foi possível atualizar o status · Não deu para acessar a conta na plataforma (reconecte em Integrações).');
 // Estoque acertado: pede confirmação; Cancelar não chama; confirmar marca e relê os avisos.
 const posts=()=>e.f.calls.filter(c=>c.method==='POST'&&c.path.startsWith('/api/flex/')).map(c=>c.path);
 d.querySelector('[data-fp-acertado="9002"]').click();await settle();
 assert.equal(e.dialogo().querySelector('h2').textContent,'Pedido Shopee 261128ABCDEF: o estoque já foi acertado?');await e.confirmar(false);assert.deepEqual(posts(),[]);
 d.querySelector('[data-fp-acertado="9002"]').click();await settle();await e.confirmar();await settle();
 assert.deepEqual(posts(),['/api/flex/pedidos/9002/acertado']);assert.equal(e.notice(),'Estoque acertado · Pedido Shopee 261128ABCDEF.');
 assert.equal(d.querySelector('[data-fp-sem-peca-quadro] .fx-caixa-titulo').textContent,'Pedidos Flex sem peça em São Bernardo do Campo · 1');assert.equal(d.querySelector('[data-fp-ir-sem-peca]').textContent,'1 pedido(s) Flex sem peça em São Bernardo do Campo');
 // Quem só vê: sem atualizar status e sem "Estoque acertado"; a leitura é a mesma.
 const ve=await setup({aba:'pedidos',podeAgir:false});
 assert.equal(ve.d.querySelector('[data-fp-atualizar-status]'),null);assert.equal(ve.d.querySelector('[data-fp-acertado]'),null);assert.equal(ve.d.querySelectorAll('tr[data-fp-row]').length,5);
 assert.deepEqual([...ve.d.querySelectorAll('[data-fp-sem-peca-quadro] thead th')].map(th=>th.textContent).at(-1),'O que falta');
 // A lista fora do ar: avisa com "Tentar de novo", sem ficar pedindo sozinha.
 const fora=await setup({tela:'pedidos'});fora.fx.casosResp=[503,{}];await fora.pedidosFlex();
 assert.match(fora.d.querySelector('.lst-erro').textContent,/erro 503 Tentar de novo/);assert.equal(fora.calls('/api/logistica').length,1);
 fora.fx.casosResp=null;fora.d.querySelector('.lst-erro [data-fp-atualizar]').click();await settle();assert.equal(fora.d.querySelector('.lst-erro'),null);assert.equal(fora.d.querySelectorAll('tr[data-fp-row]').length,5);
});

// ─── As ações dos Pedidos Flex (flex-pedidos-acoes.js) ───────────────────────────────────────────
const mudancas=e=>e.f.calls.filter(x=>x.method!=='GET'&&/^\/api\/(flex|logistica)/.test(x.path)).map(x=>[x.method,x.path+x.search]);
const janela=(e,id)=>e.d.getElementById(id);
const escrever=(e,el,v)=>{el.value=v;el.dispatchEvent(new e.w.Event('input',{bubbles:true}));};

test('Pedidos Flex · "Não conseguiu entregar": the row and the Raio-X offer it only for a Flex order of ML or Shopee not delivered yet; the window shows the two texts to check, validates the client message and sends through the DaVinci route; nothing goes out before the click',async()=>{
 const e=await setup({aba:'pedidos'}),d=e.d,linha=id=>d.querySelector(`tr[data-fp-row="${id}"]`);
 // Na linha: com tentativa sem entrega o botão vem em destaque; quem só vê não tem o botão.
 assert.deepEqual([...d.querySelectorAll('tr[data-fp-row] [data-fp-nao-entregue]')].map(b=>[b.dataset.fpNaoEntregue,b.textContent,b.classList.contains('is-alerta')]),[['l-1','Não entregou',false],['l-2','Não entregou',false],['l-3','Não entregou',true],['l-4','Não entregou',false],['l-6','Não entregou',false]]);
 const so=await setup({aba:'pedidos',podeAgir:false});assert.equal(so.d.querySelector('[data-fp-nao-entregue]'),null);
 // O clique no botão não abre o Raio-X; pede a prévia e mostra a janela.
 linha('l-3').querySelector('[data-fp-nao-entregue]').click();await settle();
 assert.equal(d.querySelector('tr.is-open'),null);assert.deepEqual(e.calls('/api/logistica/l-3/flex-nao-entregue').map(c=>c.method),['GET']);
 let j=janela(e,'fp-nao-entregue');assert.equal(semMarca(j.querySelector('h2')),'Não conseguiu entregar · 261129H3YNSY25');assert.equal(j.getAttribute('aria-label'),'Não conseguiu entregar · Shopee 261129H3YNSY25','o nome da janela em texto');assert.equal(j.querySelector('h2 .store-mark').title,'Shopee');
 assert.match(j.querySelector('.fp-janela-topo').textContent,/^barbosa · Shopee · cliente Cliente TrêsTransportadora: cliente ausente · .* · 2 tentativas$/);
 assert.match(j.textContent,/Chamado na conta \(Shopee\)O chamado entra na aba Chamados e vai com uma instrução para a IA de Chamado abrir na Shopee pelo Assistente do Vendedor\./);
 const chamado=j.querySelector('[data-fp-ne-chamado]'),cliente=j.querySelector('[data-fp-ne-cliente]'),mandar=j.querySelector('[data-fp-ne-mandar]'),enviar=j.querySelector('[data-fp-ne-enviar]');
 assert.equal(chamado.value,'Pedido 261129H3YNSY25: a transportadora não conseguiu entregar.');assert.match(cliente.value,/^Olá! A transportadora tentou entregar/);
 assert.equal(enviar.textContent,'Abrir chamado e mandar mensagem');assert.equal(enviar.disabled,false);assert.match(j.textContent,/Mandar mensagem ao cliente \(chat da Shopee\)/);
 // Sem a mensagem ao cliente não envia; desmarcando, vira só "Abrir chamado"; sem o texto do chamado também não envia.
 escrever(e,cliente,'   ');assert.equal(enviar.disabled,true);assert.equal(j.querySelector('[data-fp-ne-cliente-erro]').textContent,'Escreva a mensagem ao cliente (ou desmarque o envio).');
 e.change(mandar,false);assert.equal(enviar.textContent,'Abrir chamado');assert.equal(enviar.disabled,false);assert.equal(j.querySelector('[data-fp-ne-bloco]').hidden,true);
 escrever(e,chamado,'');assert.equal(enviar.disabled,true);escrever(e,chamado,'Texto conferido do chamado.');
 e.change(mandar,true);escrever(e,cliente,'Mensagem conferida.');
 assert.equal(mudancas(e).length,0,'até aqui nada foi enviado');
 // Recusa do servidor ("acabou de avisar"): a janela fica aberta com o motivo.
 e.fx.neResp=[409,{detail:{code:'acabou_de_avisar',em:new Date().toISOString()}}];enviar.click();await settle();
 assert.match(j.querySelector('[data-fp-ne-erro]').textContent,/^Este pedido acabou de ser avisado \(.*\)\. Confira na aba Chamados antes de mandar de novo — espere uns minutos\.$/);assert.ok(janela(e,'fp-nao-entregue'));
 e.fx.neResp=null;enviar.click();await settle();
 assert.deepEqual(e.calls('/api/logistica/l-3/flex-nao-entregue','POST').at(-1).body,{texto_chamado:'Texto conferido do chamado.',texto_cliente:'Mensagem conferida.',mandar_mensagem:true});
 assert.equal(janela(e,'fp-nao-entregue'),null);assert.equal(e.notice(),'Chamado aberto na aba Chamados · Mensagem enviada ao cliente pelo chat da Shopee.');
 // A linha que a rota devolve entra na lista sem perder o que só a lista traz (a transportadora).
 assert.match(linha('l-3').querySelector('[data-fp-tracken]').textContent,/EM ROTA DE ENTREGA/);
 // Mercado Livre pelo Raio-X: o limite de letras, só Latin-1 (travessão e aspas curvas viram os simples) e "a mensagem não saiu".
 linha('l-1').children[4].click();await settle();
 const raio=d.querySelector('[data-fp-raio-tracken]');assert.match(raio.textContent,/Automático: quando a transportadora registra tentativa sem entrega, o sistema já abre o chamado e avisa o cliente/);
 e.fx.nePreview['l-1']={chamado_acao:'instrucao',avisos:[{em:new Date().toISOString(),texto:'Chamado aberto e cliente avisado.'}]};
 raio.querySelector('[data-fp-nao-entregue]').click();await settle();j=janela(e,'fp-nao-entregue');
 assert.match(j.querySelector('.fp-janela-topo').textContent,/A transportadora ainda não mostra tentativa sem entrega — confira o motivo e a hora no texto\.$/);
 assert.match(j.querySelector('[data-fp-ne-avisos]').textContent,/^Já avisado antes:.* · Chamado aberto e cliente avisado\.$/);
 assert.match(j.textContent,/Este pedido já tem o chamado deste botão: o texto abaixo vai como instrução para a IA de Chamado levar à Mercado Livre/);assert.match(j.textContent,/O Mercado Livre pode não deixar a conta puxar a conversa/);
 const c2=j.querySelector('[data-fp-ne-cliente]'),b2=j.querySelector('[data-fp-ne-enviar]'),def=()=>j.querySelector('[data-fp-ne-cliente-erro]').textContent;
 escrever(e,c2,'x'.repeat(351));assert.equal(def(),'No Mercado Livre a mensagem tem no máximo 350 letras.');assert.equal(j.querySelector('[data-fp-ne-conta]').textContent,'351/350');assert.equal(b2.disabled,true);
 escrever(e,c2,'Oi 😀');assert.equal(def(),'O Mercado Livre não aceita emoji e alguns símbolos.');
 escrever(e,c2,'Oi — “tudo bem”…');assert.equal(def(),'');assert.equal(b2.disabled,false);
 e.fx.neResp=[200,{linha:{...e.fx.casos[0],tracken:null},chamado_id:'t-2',chamado_acao:'instrucao',mensagem_status:'falhou',mensagem_erro:'o Mercado Livre recusou'}];b2.click();await settle();
 assert.equal(e.notice(),'Chamado do pedido atualizado · a mensagem ao cliente NÃO saiu · o Mercado Livre recusou — mande à mão.');assert.ok(d.getElementById('notice').classList.contains('error'));
});

test('Pedidos Flex · the carrier (TRACKen) is asked by the browser, one order at a time, and each answer is saved through DaVinci: the button, the Raio-X, the blocked carrier, another screen reading, and the reading on its own when the view opens',async()=>{
 const A1={logistica_id:'l-1',pedido:'2000019919593776',rastreio:'QLKHD123456',cep:'02730-000',cep_entrega:'02731010'},A2={logistica_id:'l-2',pedido:'261130NSKXS0YW',rastreio:null,cep:'13400-123',cep_entrega:null};
 const e=await setup({aba:'pedidos'}),d=e.d,site=()=>e.f.calls.filter(c=>c.path==='/tracken/api/getconsulta/rastreio');
 assert.equal(e.calls('/api/logistica/tracken/alvos').length,0,'com a tela fora da vista nada é consultado sozinho');
 const botao=()=>d.querySelector('[data-fp-tracken-todos]');assert.equal(botao().textContent,'Atualizar Tracken');
 // O botão: todos os Flex (tudo=true), com o código da leitura. l-1 só é achado na 3ª busca (CEP da entrega primeiro; nota → rastreio → pedido).
 e.fx.alvos=[A1,A2];e.fx.tracken=b=>b.pedidonf==='2000019919593776'?[200,{success:true,list:[{status:'EM ROTA',remessa:'R-77'}]}]:[200,{success:false,error:'Nenhum registro encontrado.'}];
 botao().click();await settle(60);
 const alvos=e.calls('/api/logistica/tracken/alvos')[0];assert.equal(alvos.params.tudo,'true');assert.match(alvos.params.leitura,/^[0-9a-f-]{36}$/);
 assert.deepEqual(site().map(c=>[c.method,c.credentials,c.headers['Content-Type']]).slice(0,1),[['POST','omit','text/plain;charset=UTF-8']]);
 assert.deepEqual(site().map(c=>c.body),[
  {cpfcnpj:'',notafiscal:'2000019919593776',pedidonf:'',codpedido:'',cepdest:'02731010'},{cpfcnpj:'',notafiscal:'',pedidonf:'QLKHD123456',codpedido:'',cepdest:'02731010'},{cpfcnpj:'',notafiscal:'',pedidonf:'2000019919593776',codpedido:'',cepdest:'02731010'},
  {cpfcnpj:'',notafiscal:'261130NSKXS0YW',pedidonf:'',codpedido:'',cepdest:'13400-123'},{cpfcnpj:'',notafiscal:'',pedidonf:'261130NSKXS0YW',codpedido:'',cepdest:'13400-123'}]);
 const gravados=e.calls('/api/logistica/tracken/resultado','POST').map(c=>c.body);
 assert.deepEqual(gravados,[{itens:[{logistica_id:'l-1',lista:[{status:'EM ROTA',remessa:'R-77'}]}],leitura:alvos.params.leitura},{itens:[{logistica_id:'l-2',lista:[]}],leitura:alvos.params.leitura}]);
 assert.deepEqual(e.calls('/api/logistica/tracken/fim','POST').map(c=>c.body),[{leitura:alvos.params.leitura}]);
 assert.equal(e.notice(),'Tracken: 2 pedido(s) Flex conferido(s) · 1 na transportadora · 1 ainda não está(ão) lá');assert.equal(e.calls('/api/logistica','GET').length,2,'a lista é relida depois');
 assert.match(d.querySelector('tr[data-fp-row="l-1"] [data-fp-tracken]').textContent,/^EM ROTA/);assert.equal(botao().textContent,'Atualizar Tracken');assert.equal(botao().disabled,false);
 // A transportadora bloqueia (429): espera, tenta o MESMO pedido mais uma vez e para; o que faltou fica para a próxima.
 e.f.calls.length=0;e.fx.tracken=[429,{}];botao().click();await settle(60);
 assert.equal(site().length,2);assert.deepEqual(e.calls('/api/logistica/tracken/resultado','POST').map(c=>c.body.itens[0]),[{logistica_id:'l-1',erro:'o Tracken não respondeu (bloqueio por excesso de consultas ou sem internet)'}]);
 assert.equal(e.notice(),'Tracken: 0 de 2 pedido(s) Flex conferido(s) · 0 na transportadora · o Tracken parou de responder (bloqueio por excesso de consultas ou sem internet) — 2 ficaram para a próxima leitura');
 assert.equal(e.calls('/api/logistica/tracken/fim','POST').length,1);
 // Sem CEP nenhum: nem consulta o site; grava o motivo. Resposta estranha do site: grava o que ele disse.
 e.f.calls.length=0;e.fx.alvos=[{...A2,cep:null},A1];e.fx.tracken=[500,{}];botao().click();await settle(60);
 assert.deepEqual(e.calls('/api/logistica/tracken/resultado','POST').map(c=>c.body.itens[0]),[{logistica_id:'l-2',erro:'sem o CEP do cliente (nem no pedido nem na loja)'},{logistica_id:'l-1',erro:'o Tracken respondeu 500'}]);
 assert.equal(e.notice(),'Tracken: 2 pedido(s) Flex conferido(s) · 0 na transportadora · 2 com erro');
 // O sistema abriu chamado e avisou o cliente sozinho: a tela diz.
 e.fx.alvos=[A1];e.fx.avisados=1;e.fx.tracken=[200,{success:true,list:[{status:'TENTATIVA SEM ENTREGA'}]}];botao().click();await settle(60);
 assert.equal(e.notice(),'Flex: 1 pedido(s) com tentativa sem entrega · Chamado aberto e mensagem ao cliente enviada sozinho — veja o resultado na aba Chamados.');e.fx.avisados=0;
 // Outra tela está lendo: só o aviso, nada é consultado.
 e.f.calls.length=0;e.fx.alvosResp=[409,{detail:{code:'tracken_outra_tela'}}];botao().click();await settle(30);
 assert.equal(site().length,0);assert.match(e.notice(),/^Tracken · Outra tela já está consultando a transportadora agora/);e.fx.alvosResp=null;
 // O "Atualizar" do Raio-X: só aquele pedido, sem a vez do sistema (sem código de leitura).
 e.f.calls.length=0;e.fx.alvos=[A1,A2];d.querySelector('tr[data-fp-row="l-2"]').children[4].click();await settle();
 d.querySelector('[data-fp-raio-tracken] [data-fp-tracken-um]').click();await settle(60);
 assert.deepEqual(e.calls('/api/logistica/tracken/alvos').map(c=>c.params),[{ids:'l-2'}]);assert.deepEqual(e.calls('/api/logistica/tracken/resultado','POST').map(c=>c.body.leitura),[null]);
 assert.equal(e.calls('/api/logistica/tracken/fim').length,0);assert.match(e.notice(),/^Tracken: 1 pedido\(s\) Flex conferido\(s\)/);
 // Com a tela à vista, abrir a vista já lê sozinho (sem aviso, só os não lidos há pouco); uma falha não repete em seguida.
 const v=await setup({visivel:true,alvosResp:null,tela:'pedidos'});v.fx.alvos=[A2];v.fx.tracken=[200,{success:true,list:[{status:'COLETADO'}]}];
 await v.pedidosFlex(60);
 const auto=v.calls('/api/logistica/tracken/alvos');assert.equal(auto.length,1);assert.equal(auto[0].params.tudo,undefined);assert.ok(auto[0].params.leitura);
 assert.equal(v.calls('/api/logistica/tracken/resultado','POST').length,1);assert.equal(v.notice(),'','a leitura sozinha não avisa');
 await v.todosPedidos();await v.pedidosFlex(30);
 assert.equal(v.calls('/api/logistica/tracken/alvos').length,1,'voltar à vista antes dos 30 min não lê de novo');
 // M-710: a vista Anúncios Flex saiu; na aba Anúncios a leitura sozinha não roda.
 const an=await setup({aba:'anuncios'});an.fx.alvos=[A2];Object.defineProperty(an.d,'visibilityState',{value:'visible',configurable:true});await settle(60);
 assert.equal(an.calls('/api/logistica/tracken/alvos').length,0);
 const f=await setup({visivel:true,tela:'pedidos'});f.fx.alvosResp=[500,{}];await f.pedidosFlex(40);
 await f.todosPedidos();await f.pedidosFlex(30);
 assert.equal(f.calls('/api/logistica/tracken/alvos').length,1,'a rota fora do ar não é pedida de novo a cada desenho');
});

test('Pedidos Flex · the rule of the Status tab is applied from the Raio-X, always after a confirmation: situation (already there, out of the flow, undone by a person), message on the order, Threema and the ML claim; who only sees gets none of it',async()=>{
 const e=await setup({aba:'pedidos'}),d=e.d,abrir=async id=>{d.querySelector(`tr[data-fp-row="${id}"]`).children[4].click();await settle();return d.querySelector('[data-fp-raio]');};
 let raio=await abrir('l-3');
 assert.deepEqual([...raio.querySelectorAll('[data-fp-regra-botoes] button')].map(b=>b.textContent),['Aplicar situação','Mensagem no pedido','Avisar no Threema']);
 // Situação: a prévia diz de onde para onde; cancelar não muda; confirmar muda e a linha passa a mostrar.
 raio.querySelector('[data-fp-aplicar-situacao]').click();await settle();
 assert.deepEqual(mudancas(e),[['POST','/api/logistica/l-3/alterar-status-bling/preview']]);
 assert.equal(e.dialogo().querySelector('h2').textContent,'Pedido Shopee 261129H3YNSY25: mudar a situação?');assert.match(e.dialogo().textContent,/Vai mudar a situação do pedido:Em andamento {2}→ {2}Problemas/);
 await e.confirmar(false);assert.equal(mudancas(e).length,1);
 d.querySelector('[data-fp-aplicar-situacao]').click();await settle();await e.confirmar();
 assert.deepEqual(mudancas(e).at(-1),['POST','/api/logistica/l-3/alterar-status-bling']);assert.equal(e.notice(),'Situação alterada · Shopee 261129H3YNSY25 → Problemas');
 assert.equal(d.querySelector('tr[data-fp-row="l-3"] .fp-situacao').textContent,'Problemas');
 // Já está no alvo: só avisa. Fora do fluxo: só avisa. Alguém desfez: pergunta e força.
 d.querySelector('[data-fp-aplicar-situacao]').click();await settle();assert.equal(e.dialogo(),null);assert.equal(e.notice(),'Nada a fazer · Pedido já está em "Problemas".');
 e.fx.situacaoPrev['l-3']={ja_no_alvo:false,aplicavel:false,situacao_atual_nome:'Atendido'};d.querySelector('[data-fp-aplicar-situacao]').click();await settle();
 assert.equal(e.notice(),'Fora do fluxo · A regra é "Em andamento → Problemas", mas o pedido está em "Atendido". Nada a fazer.');assert.equal(d.querySelector('tr[data-fp-row="l-3"] .fp-situacao').textContent,'Atendido');
 e.fx.situacaoPrev['l-3']={ja_no_alvo:false,override_humano:true,situacao_atual_nome:'Em andamento'};d.querySelector('[data-fp-aplicar-situacao]').click();await settle();
 assert.match(e.dialogo().textContent,/O robô já tinha mudado este pedido para "Problemas" e depois alguém voltou para "Em andamento"\./);await e.confirmar();
 assert.deepEqual(mudancas(e).at(-1),['POST','/api/logistica/l-3/alterar-status-bling?forcar=true']);
 // Recusa do servidor: o motivo por extenso.
 e.fx.situacaoPrev['l-3']={ja_no_alvo:false,aplicavel:true,situacao_atual_nome:'Em andamento'};e.fx.situacaoResp=[409,{detail:{code:'logistica_status_atual_divergente'}}];
 d.querySelector('[data-fp-aplicar-situacao]').click();await settle();await e.confirmar();
 assert.equal(e.notice(),'Não foi possível alterar · O pedido não está no "Status Atual" que a regra exige — a mudança não foi aplicada para não regredir.');
 // Mensagem no pedido: a prévia do que vai ser anotado, depois a gravação.
 e.f.calls.length=0;d.querySelector('[data-fp-aplicar-mensagem]').click();await settle();
 assert.match(e.dialogo().textContent,/Vai anexar nas Observações do pedido \(linha nova no topo, nada é sobrescrito\):\[02\/12\] Flex: tentativa sem entrega — chamado aberto\.\nobservação antiga/);
 await e.confirmar();assert.deepEqual(mudancas(e),[['POST','/api/logistica/l-3/mensagem-bling/preview'],['POST','/api/logistica/l-3/mensagem-bling']]);assert.equal(e.dialogo(),null);assert.equal(e.notice(),'Mensagem anotada no pedido · Shopee 261129H3YNSY25');
 // Threema: confirma antes; depois diz a quantos foi (ou quem falhou).
 e.f.calls.length=0;d.querySelector('[data-fp-threema]').click();await settle();assert.equal(mudancas(e).length,0);
 assert.match(e.dialogo().textContent,/Enviar aviso Threema do pedido 261129H3YNSY25 \(conta barbosa · Shopee\)\?Vai para quem recebe a regra em Cadastros › Threema\./);
 await e.confirmar();assert.deepEqual(mudancas(e),[['POST','/api/logistica/l-3/enviar-threema']]);assert.equal(e.notice(),'Mensagem Threema enviada · 2 destinatário(s)');
 e.fx.threemaResp=[200,{sent:['Eduardo'],failed:['Jesse']}];d.querySelector('[data-fp-threema]').click();await settle();await e.confirmar();assert.equal(e.notice(),'Enviado a 1, falhou 1 · Jesse');
 // Chamado: o que a aba Chamados diz, o link para ela; no ML com a regra "Abrir chamado", o envio (irreversível) pede confirmação.
 raio=d.querySelector('[data-fp-raio]');assert.equal(raio.querySelector('[data-fp-chamado-aba]').textContent,'CH-77 (aba Chamados)');
 assert.equal(raio.querySelector('[data-fp-ver-chamados]').getAttribute('href'),'/chamados?search=261129H3YNSY25');assert.equal(raio.querySelector('[data-fp-ver-chamados]').target,'_blank');assert.equal(raio.querySelector('[data-fp-chamado-ml]'),null);
 d.querySelector('[data-fp-menu="mostrar"]').click();await settle();await (async()=>{const r=[...d.querySelectorAll('[data-fp-menu-box="mostrar"] input')].find(i=>i.value==='tudo');r.checked=true;e.change(r);await settle();})();
 raio=await abrir('l-6');
 assert.match(raio.querySelector('[data-fp-chamado-auto]').textContent,/^Pedido sem reclamação aberta pelo comprador — só dá para abrir chamado no painel do Mercado Livre\. \(robô tentou .*\)$/);
 e.f.calls.length=0;raio.querySelector('[data-fp-chamado-ml]').click();await settle();assert.match(e.dialogo().textContent,/abre a mediação do Mercado Livre nesta reclamação \(o ML entra como mediador — ação irreversível\)/);
 await e.confirmar(false);assert.equal(mudancas(e).length,0);
 d.querySelector('[data-fp-chamado-ml]').click();await settle();await e.confirmar();assert.deepEqual(mudancas(e),[['POST','/api/logistica/l-6/enviar-chamado']]);
 assert.equal(e.notice(),'Chamado enviado ao Mercado Livre · 2000019900000002');assert.match(d.querySelector('[data-fp-raio]').textContent,/Protocolo: ML-5001/);
 // A observação do caso aparece no Raio-X.
 raio=await abrir('l-2');assert.deepEqual([...raio.querySelectorAll('.fp-secao h4')].map(h=>h.textContent).at(-1),'Observação');assert.match(raio.textContent,/Cliente pediu para entregar à tarde\./);
 // Quem só vê: nenhum botão que grava (a transportadora e o Excel continuam).
 const so=await setup({aba:'pedidos',podeAgir:false});so.d.querySelector('tr[data-fp-row="l-3"]').children[4].click();await settle();
 for(const sel of ['[data-fp-regra-botoes]','[data-fp-nao-entregue]','[data-fp-chamado-ml]','[data-fp-localizacao]','[data-fp-motor]'])assert.equal(so.d.querySelector(sel),null,sel);
 // …e abre o caso só para LER ("Ver caso"): campos travados, sem Salvar nem Remover, nada é gravado.
 assert.equal(so.d.querySelector('[data-fp-editar]').textContent,'Ver caso');so.d.querySelector('[data-fp-editar]').click();await settle(20);
 const ver=so.d.getElementById('fp-editar');assert.equal(semMarca(ver.querySelector('h2')),'Ver caso · 261129H3YNSY25');assert.equal(ver.getAttribute('aria-label'),'Ver caso · Shopee 261129H3YNSY25');assert.ok(ver.querySelector('h2 .store-mark'));assert.ok([...ver.querySelectorAll('input,select,textarea')].every(x=>x.disabled));
 assert.equal(ver.querySelector('[data-fp-ed-salvar]'),null);assert.equal(ver.querySelector('[data-fp-ed-remover]'),null);assert.deepEqual([...ver.querySelectorAll('.form-footer button')].map(b=>b.textContent),['Fechar']);
 ver.querySelector('[data-fp-janela-fechar]').click();assert.equal(so.d.getElementById('fp-editar'),null);assert.equal(mudancas(so).filter(m=>!/sugestao/.test(m[1])).length,0);
 // Rastreio dos Correios (raro no Flex): "Atualizar localização" no Envio do Raio-X, pelo 17track; sem código dos Correios o botão não existe.
 assert.equal(d.querySelector('[data-fp-localizacao]'),null);
 const co=await setup({tela:'pedidos'});co.fx.casos[1].rastreio='AB123456789BR';await co.pedidosFlex();
 co.d.querySelector('tr[data-fp-row="l-2"]').children[4].click();await settle();const loc=co.d.querySelector('[data-fp-raio] [data-fp-localizacao]');
 assert.equal(loc.textContent,'Atualizar localização');assert.equal(loc.title,'Consultar os Correios agora pelo 17track (pode gastar 1 crédito)');loc.click();await settle();
 assert.deepEqual(mudancas(co),[['POST','/api/logistica/l-2/atualizar-rastreio']]);assert.equal(co.notice(),'Localização atualizada · Objeto em trânsito — CAJAMAR/SP');
 co.fx.rastreioResp=[200,{resultado:'sem_quota',detalhe:null,linha:co.fx.casos[1]}];co.d.querySelector('[data-fp-localizacao]').click();await settle();assert.match(co.notice(),/^Correios sem saldo no 17track · /);
 assert.ok(so.d.querySelector('[data-fp-raio-tracken] [data-fp-tracken-um]'));assert.ok(so.d.querySelector('[data-fp-tracken-todos]'));assert.ok(so.d.querySelector('[data-fp-excel]'));assert.ok(so.d.querySelector('#fp-bar [data-fp-atualizar]'));
});

test('Pedidos Flex · "Atualizar" runs Logística\'s engine after a confirmation and follows the job; Excel sends the rows on the screen with Logística\'s columns; "Editar caso" changes or removes the case through DaVinci',async()=>{
 const e=await setup({aba:'pedidos'}),d=e.d;
 // Atualizar: confirma (diz que é o painel todo e que aplica a situação); cancelar não chama nada.
 d.querySelector('[data-fp-motor]').click();await settle();
 assert.match(e.dialogo().textContent,/Vai reler na plataforma o status dos pedidos pendentes do painel da Logística \(todas as abas, não só o Flex\) e aplicar a mudança de situação dos que já têm regra definida\./);
 await e.confirmar(false);assert.equal(mudancas(e).length,0);
 e.fx.motorStatus=[{status:'queued'},{status:'complete',resumo:{enrich_updated:2,shopee_enrich_updated:1,status_aplicados:1,cleanup:4}}];
 d.querySelector('[data-fp-motor]').click();await settle();await e.confirmar();await wait(60);await settle(30);
 assert.deepEqual(mudancas(e),[['POST','/api/logistica/recarregar']]);assert.equal(e.calls('/api/logistica/recarregar/job-1').length,2,'acompanha o trabalho até terminar');
 assert.equal(e.notice(),'Atualizado · 3 pedidos com o status na plataforma atualizado · 1 mudanças de situação aplicadas · 4 pedidos finalizados removidos da lista');
 assert.equal(d.querySelector('[data-fp-motor]').textContent,'Atualizar');assert.equal(d.querySelector('[data-fp-motor]').disabled,false);
 e.fx.motorStatus=[{status:'failed'}];d.querySelector('[data-fp-motor]').click();await settle();await e.confirmar();await wait(40);await settle(20);assert.match(e.notice(),/^A atualização falhou no servidor/);
 e.fx.motorResp=[403,{detail:{code:'sem_permissao'}}];d.querySelector('[data-fp-motor]').click();await settle();await e.confirmar();await settle(20);assert.equal(e.notice(),'Não foi possível atualizar · sem_permissao');e.fx.motorResp=null;
 // Excel: as linhas que estão aparecendo (com os filtros), as colunas e o nome de arquivo da Logística.
 e.f.calls.length=0;let baixado=null;const clique=e.w.HTMLAnchorElement.prototype.click;e.w.HTMLAnchorElement.prototype.click=function(){baixado=this.download;};
 assert.match(d.querySelector('[data-fp-excel]').title,/^Baixa em Excel os 5 pedidos que estão aparecendo/);
 d.querySelector('[data-fp-cartao="monitorar"]').click();await settle();d.querySelector('[data-fp-excel]').click();await settle(20);e.w.HTMLAnchorElement.prototype.click=clique;
 const x=e.calls('/api/logistica/export.xlsx','POST')[0].body;assert.equal(x.aba,'Flex');
 assert.deepEqual(x.colunas.map(c=>c.titulo),['Data','Pedido Marketplace','Plataforma','Produto','SKU','Conta','Cliente','Status Plataforma','Status desde','Rastreio','Devolução (volta)','Divergência','Situação','Chamado']);
 assert.deepEqual(x.colunas.map(c=>c.tipo),['data',...Array(13).fill('texto')]);assert.deepEqual(x.linhas.map(l=>l[1]),['261130NSKXS0YW','261129H3YNSY25','261116DM18QFVX']);
 const l3=x.linhas[1];assert.equal(l3[2],'Shopee · Flex');assert.equal(l3[3],'Uranyx WP53S 16.128 - Preto ×2');assert.equal(l3[4],'dg105.sp');assert.equal(l3[6],'Cliente Três');assert.equal(l3[7],'Aguardando confirmação');assert.match(l3[8],/^\d\d\/\d\d\/\d{4},? \d\d:\d\d/);assert.equal(l3[12],'Em andamento');assert.equal(l3[13],'CH-77 (aba Chamados)');
 assert.match(x.linhas[2][10],/^BR261116VOLTA — Objeto não localizado no fluxo postal \(/);assert.equal(x.linhas[0][11],'A plataforma diz devolução e a transportadora ainda não coletou');assert.ok(x.linhas.every(l=>l.length===14));
 assert.match(baixado,/^logistica_flex_\d{4}-\d\d-\d\d\.xlsx$/);
 e.fx.excelResp=[500,{}];d.querySelector('[data-fp-excel]').click();await settle(20);assert.equal(e.notice(),'Não foi possível gerar o Excel · erro 500');e.fx.excelResp=null;
 d.querySelector('[data-fp-cartao="monitorar"]').click();await settle();
 // Editar caso (do Raio-X): os campos do caso, o status na plataforma campo a campo, os candidatos de situação.
 d.querySelector('tr[data-fp-row="l-3"]').children[4].click();await settle();e.f.calls.length=0;
 d.querySelector('[data-fp-raio] [data-fp-editar]').click();await settle(20);
 let j=janela(e,'fp-editar');assert.equal(semMarca(j.querySelector('h2')),'Editar caso · 261129H3YNSY25');assert.equal(j.querySelector('h2 .store-mark').title,'Shopee');
 assert.deepEqual(e.f.calls.filter(c=>/opcoes|sugestao/.test(c.path)).map(c=>[c.method,c.path,c.body]),[['GET','/api/logistica/opcoes',null],['POST','/api/logistica/sugestao',{meli_status:{order_status:'Aguardando confirmação'}}]]);
 const campo=k=>j.querySelector(`[data-fp-ed="${k}"]`);
 assert.equal(campo('pedido_bling'),null,'M-1051: sai o campo Pedido');assert.equal(campo('pedido_marketplace').closest('label').querySelector('span').textContent,'Pedido na plataforma');
 assert.deepEqual(['pedido_marketplace','plataforma','conta','rastreio','chamado','status_bling'].map(k=>campo(k).value),['261129H3YNSY25','Shopee','barbosa','BR261129XPTO','','Em andamento']);
 assert.deepEqual([...j.querySelectorAll('[data-fp-ed-status]')].map(s=>[s.dataset.fpEdStatus,s.value]),[['status',''],['ship_status',''],['order_status','Aguardando confirmação']]);
 assert.deepEqual([...j.querySelectorAll('[data-fp-ed-candidato]')].map(b=>b.textContent),['Em andamento (40)']);
 // Mudar o status pede a sugestão de novo; o candidato clicado vira a situação.
 const envio=j.querySelector('[data-fp-ed-status="ship_status"]');envio.value='Não entregue';e.change(envio);await wait(300);await settle();
 assert.deepEqual([...j.querySelectorAll('[data-fp-ed-candidato]')].map(b=>b.textContent),['Problemas (12)','Em andamento (3)']);
 j.querySelector('[data-fp-ed-candidato="Problemas"]').click();assert.equal(campo('status_bling').value,'Problemas');assert.ok(j.querySelector('[data-fp-ed-candidato="Problemas"]').classList.contains('is-on'));
 campo('chamado').value=' CH-900 ';campo('observacao').value='Combinado com o cliente.';campo('rastreio').value='';
 // Recusa: a janela fica com o erro. Depois grava só o que o formulário tem (vazio vira nulo) e relê a lista.
 e.fx.salvarResp=[422,{detail:{code:'data_invalida'}}];j.querySelector('[data-fp-ed-salvar]').click();await settle();assert.equal(j.querySelector('[data-fp-ed-erro]').textContent,'data_invalida');assert.ok(janela(e,'fp-editar'));
 e.fx.salvarResp=null;j.querySelector('[data-fp-ed-salvar]').click();await settle(20);
 const salvo=e.calls('/api/logistica/l-3','PATCH').at(-1).body;
 assert.deepEqual(salvo,{data:e.fx.casos[2].data,pedido_marketplace:'261129H3YNSY25',plataforma:'Shopee',conta:'barbosa',meli_status:{ship_status:'Não entregue',order_status:'Aguardando confirmação'},rastreio:null,localizacao:null,status_bling:'Problemas',chamado:'CH-900',observacao:'Combinado com o cliente.'});
 assert.equal(janela(e,'fp-editar'),null);assert.equal(e.notice(),'Caso salvo · Shopee 261129H3YNSY25');assert.equal(e.fx.casos[2].pedido_bling,'311099','o caso mantém o nº gravado');assert.match(d.querySelector('[data-fp-raio]').textContent,/Protocolo: CH-900/);assert.match(d.querySelector('[data-fp-raio]').textContent,/Combinado com o cliente\./);
 // Remover: confirma antes; o caso sai da lista e o Raio-X fecha.
 d.querySelector('[data-fp-raio] [data-fp-editar]').click();await settle(20);j=janela(e,'fp-editar');
 j.querySelector('[data-fp-ed-remover]').click();await settle();assert.match(e.dialogo().textContent,/Remover este caso\?O pedido Shopee 261129H3YNSY25 sai do painel da Logística e desta lista\./);await e.confirmar(false);assert.equal(e.calls('/api/logistica/l-3','DELETE').length,0);
 j.querySelector('[data-fp-ed-remover]').click();await settle();await e.confirmar();await settle(20);
 assert.equal(e.calls('/api/logistica/l-3','DELETE').length,1);assert.equal(janela(e,'fp-editar'),null);assert.equal(d.querySelector('tr[data-fp-row="l-3"]'),null);assert.match(d.querySelector('[data-fp-raio]').textContent,/^Raio-XClique num pedido/);
 // O caso com pacote de volta mostra a devolução (só leitura) e chama o rastreio de "ida".
 d.querySelector('tr[data-fp-row="l-4"]').children[4].click();await settle();d.querySelector('[data-fp-raio] [data-fp-editar]').click();await settle(20);j=janela(e,'fp-editar');
 assert.match(j.querySelector('[data-fp-ed-volta]').textContent,/^Devolução \(pacote de volta\)Objeto não localizado no fluxo postalCódigo da volta: BR261116VOLTA · último evento em .*Ocorrência grave/);assert.match(j.textContent,/Rastreio \(ida\)/);
});


// M-1051 (17/12/2026, Prévia 185): o Raio-X e as janelas falam o nº do pedido NA PLATAFORMA (símbolo + nº; em texto,
// o nome + nº). A plataforma 'ml' sai com o símbolo e "Mercado Livre"; o caso sem nº da plataforma sai com o nº de hoje,
// sem símbolo e sem "Bling"; o Editar caso não tem mais o campo Pedido e o PATCH não leva a chave (o caso mantém o nº).
test('M-1051: Raio-X and windows show the platform number (mark + number; in text, name + number); "ml" gets the mark and "Mercado Livre"; without the platform number the order number is shown with no mark and no "Bling"; Editar caso sends no pedido_bling key and the case keeps it',async()=>{
 const e=await setup({tela:'pedidos'}),d=e.d;
 e.fx.casos[0].plataforma='ml';e.fx.casos[2].pedido_marketplace=null;
 await e.pedidosFlex();
 const abrir=async id=>{d.querySelector(`tr[data-fp-row="${id}"]`).children[4].click();await settle();return d.querySelector('[data-fp-raio]');};
 // 'ml': o símbolo do Mercado Livre (imagem) e o nº da plataforma; em texto, "Mercado Livre 2000…".
 let raio=await abrir('l-1'),titulo=raio.querySelector('.fx-caixa-titulo');
 assert.equal(semMarca(titulo),'Raio-X · 2000019919593776×');assert.ok(titulo.querySelector('.store-mark:not(.generic) image'),'o símbolo do ML, não o carrinho');
 raio.querySelector('[data-fp-editar]').click();await settle(20);
 let j=d.getElementById('fp-editar');assert.equal(semMarca(j.querySelector('h2')),'Editar caso · 2000019919593776');assert.equal(j.getAttribute('aria-label'),'Editar caso · Mercado Livre 2000019919593776');
 j.querySelector('[data-fp-ed-salvar]').click();await settle(20);
 assert.equal(e.notice(),'Caso salvo · Mercado Livre 2000019919593776');
 assert.equal(Object.hasOwn(e.calls('/api/logistica/l-1','PATCH').at(-1).body,'pedido_bling'),false,'o PATCH não leva a chave pedido_bling');
 assert.equal(e.fx.casos[0].pedido_bling,'311698','o caso mantém o nº gravado');
 // Sem o nº da plataforma: o nº de hoje, sem símbolo e sem "Bling"; sem o link da aba Chamados (ela busca pelo nº da plataforma).
 raio=await abrir('l-3');titulo=raio.querySelector('.fx-caixa-titulo');
 assert.equal(titulo.textContent,'Raio-X · 311099×');assert.equal(titulo.querySelector('.store-mark'),null);
 assert.equal(raio.querySelector('[data-fp-ver-chamados]'),null);assert.doesNotMatch(raio.textContent,/Bling/);
 raio.querySelector('[data-fp-aplicar-situacao]').click();await settle();
 assert.equal(e.dialogo().querySelector('h2').textContent,'Pedido 311099: mudar a situação?');await e.confirmar(false);
 d.querySelector('[data-fp-raio] [data-fp-editar]').click();await settle(20);j=d.getElementById('fp-editar');
 assert.equal(j.querySelector('h2').textContent,'Editar caso · 311099');assert.equal(j.querySelector('[data-fp-ed="pedido_bling"]'),null);assert.doesNotMatch(j.textContent,/Bling/);
 j.querySelector('[data-fp-ed-salvar]').click();await settle(20);
 const corpo=e.calls('/api/logistica/l-3','PATCH').at(-1).body;
 assert.equal(Object.hasOwn(corpo,'pedido_bling'),false);assert.equal(corpo.pedido_marketplace,null);
 assert.equal(e.notice(),'Caso salvo · 311099');assert.equal(e.fx.casos[2].pedido_bling,'311099');
});

// M-267 (02/12/2026, ajuste da M-238; pedido do dono: "cabeçalho e linha na mesma cor" e "mesmo tamanho e
// formato de letras em todas as tabelas"): dentro do DaVinci o Anúncios Flex e o Pedidos Flex (e o aviso de
// pedidos sem peça) têm o cabeçalho inteiro na cor do cabeçalho do tema, letra preta 11px/700, e a linha com o
// mouse inteira nessa cor, como as 4 listas da M-238 (as duas regras de lá ganharam o .fx-grid). Nas 6 cores,
// sempre pela variável. Ficam como estão: a linha aberta no Raio-X, a linha vazia, a letra das células, as
// barras de 3px; e o /erp aberto sozinho (cinza-claro 600; no Pedidos Flex, o mouse rgb(249,250,251)). O mouse
// não existe no jsdom: a regra é conferida pelo seletor (sem o :hover), linha a linha.
const M267_CORES={amarelo:'rgb(254,249,195)',azul:'rgb(229,231,235)','azul-marinho':'rgb(207,226,250)',rosa:'rgb(252,216,234)',roxo:'rgb(228,220,252)',verde:'rgb(214,236,222)'};
const M267_CABECALHO=':root[data-tema] :is(.p2-list,.lst-grid,.pxa-grid,.pv-grid,.fx-grid)>thead>tr>th{background-color:var(--tema-cabecalho);color:var(--tema-cabecalho-texto);font-size:11px;font-weight:700;line-height:14px;text-transform:none;letter-spacing:0;white-space:normal;word-break:normal;overflow-wrap:normal}';
const M267_MOUSE=':root[data-tema] :is(.p2-list,.lst-grid,.pxa-grid,.pv-grid,.fx-grid)>tbody>tr:not(.is-open,.pv-vazio,.fx-vazio):hover>td:not(.empty,.is-open){background-color:var(--tema-cabecalho)}';
const m267Mouse=M267_MOUSE.slice(0,M267_MOUSE.indexOf('{')).replace(':hover','');
// O que não pode mudar na célula (dentro × fora do DaVinci): a letra, o alinhamento, a barra de 3px e os traços.
const m267Celula=(e,el)=>{const c=e.css(el);return [c.color,c.fontSize,c.fontWeight,c.lineHeight,c.textAlign,c.whiteSpace,c.boxShadow||'none',c.borderTopWidth,c.borderLeftWidth,c.paddingLeft].join(' | ');};
// O cabeçalho em cada uma das 6 cores (a troca na engrenagem do DaVinci chega pelo <html data-tema> de fora).
async function m267Cabecalho(e,seletor){
 const ths=()=>[...e.d.querySelectorAll(seletor)];assert.ok(ths().length>=6,seletor);
 for(const [cor,rgb] of Object.entries(M267_CORES)){
  e.pai.setAttribute('data-tema',cor);await settle();
  assert.equal(e.tema(),cor);assert.equal(e.cor('--tema-cabecalho'),rgb,cor);assert.equal(e.cor('--tema-cabecalho-texto'),'rgb(15,23,41)',cor);
  for(const th of ths()){const c=e.css(th);assert.deepEqual([c.backgroundColor,c.color,c.fontSize,c.fontWeight,c.whiteSpace],['var(--tema-cabecalho)','var(--tema-cabecalho-texto)','11px','700','normal'],`${cor} · ${seletor} · ${th.textContent}`);}
 }
}


test('M-267: inside DaVinci the Pedidos Flex header and the whole hovered row take the theme header colour in the 6 colours, and the "sem peça" warning table too; the row open in the Raio-X and the empty row stay; the /erp alone keeps its own grey hover',async()=>{
 assert.ok(realCss.includes('.fp-grid>tbody>tr[data-fp-row]:hover>td{background:rgb(249,250,251)}'),'a regra do Flex fica para o /erp sozinho');
 const fora=await setup({aba:'pedidos'}),e=await setup({aba:'pedidos',tema:'amarelo'}),d=e.d,linha=(x,id)=>x.d.querySelector(`tr[data-fp-row="${id}"]`);
 assert.equal(fora.tema(),null);assert.equal(e.tema(),'amarelo');
 // Fora do DaVinci: o cinza-claro 600 de antes e, com o mouse, só a regra do Flex (rgb(249,250,251)).
 for(const th of fora.d.querySelectorAll('table.fx-grid thead th'))assert.deepEqual([fora.css(th).backgroundColor,fora.css(th).fontWeight],['rgb(243, 244, 246)','600'],th.textContent);
 assert.ok([...fora.d.querySelectorAll('table.fx-grid tbody td')].every(td=>!td.matches(m267Mouse)),'sem o tema a linha não muda com o mouse');
 assert.ok([...linha(fora,'l-1').children].every(td=>td.matches('.fp-grid>tbody>tr[data-fp-row]>td')));
 // Cabeçalho da lista (Data, Pedido, Conta… e a sobra; M-1052: o Pedido já é o nº na plataforma) e o do aviso de pedidos sem peça, nas 6 cores.
 assert.deepEqual([...d.querySelectorAll('table.fp-grid thead th')].map(th=>th.textContent).slice(0,3),['Data','Pedido','Conta']);
 await m267Cabecalho(e,'table.fp-grid thead th');
 await m267Cabecalho(e,'table.fp-sem-peca-grid thead th');
 e.pai.setAttribute('data-tema','amarelo');await settle();
 // A linha com o mouse: a do 311698 (01/12) inteira, as outras também, e as do aviso sem peça; sem o mouse,
 // brancas. A barra vermelha da sem regra (is-atencao), a letra e o alinhamento ficam.
 assert.equal(linha(e,'l-1').children[1].textContent,'2000019919593776','M-1052: a coluna Pedido é o nº na plataforma');
 for(const id of ['l-1','l-2','l-3','l-4','l-6']){
  const tds=[...linha(e,id).children];assert.equal(tds.length,12);assert.ok(tds.every(td=>td.matches(m267Mouse)),id);assert.ok(tds.every(td=>e.css(td).backgroundColor==='rgb(255, 255, 255)'),id);
  assert.deepEqual(tds.map(td=>m267Celula(e,td)),[...linha(fora,id).children].map(td=>m267Celula(fora,td)),id);
 }
 assert.match(e.css(linha(e,'l-1').children[0]).boxShadow,/^inset 3px 0 0 rgb\(225, ?29, ?72\)$/);
 const semPeca=[...d.querySelectorAll('table.fp-sem-peca-grid tbody tr')];assert.equal(semPeca.length,2);
 for(const tr of semPeca)assert.ok([...tr.children].every(td=>td.matches(m267Mouse)),tr.dataset.fpSemPeca);
 // A linha aberta no Raio-X fica como hoje: sem o mouse o fundo --tema-50, com o mouse o rgb(249,250,251)
 // da regra do Flex, e a barra de 3px nos dois casos.
 linha(e,'l-3').children[4].click();await settle();
 const aberta=linha(e,'l-3');assert.ok(aberta.classList.contains('is-open'));
 assert.ok([...aberta.children].every(td=>!td.matches(m267Mouse)),'a linha aberta não muda com o mouse');
 // (o jsdom não abre o atalho background com var(): a regra do Flex é conferida pelo seletor)
 assert.ok(realCss.includes('.fp-grid>tbody>tr.is-open>td{background:var(--tema-50)}'));assert.ok([...aberta.children].every(td=>td.matches('.fp-grid>tbody>tr.is-open>td')));assert.equal(e.css(aberta.children[0]).boxShadow,'inset 3px 0 0 var(--tema)');
 // 02/12/2026 (M-267, revisão): com o mouse vale a regra do Flex, que pesa (0,3,3) e vence a do is-open (0,2,3).
 // O jsdom não simula o :hover, então confere o seletor sem o :hover e a ordem do peso.
 assert.ok([...aberta.children].every(td=>td.matches('.fp-grid>tbody>tr[data-fp-row]>td')),'com o mouse, a linha aberta pega o rgb(249,250,251) do Flex');
 assert.ok([...linha(e,'l-1').children].every(td=>td.matches(m267Mouse)),'as outras continuam');
 e.dom.window.document.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));await settle();
 assert.ok([...linha(e,'l-3').children].every(td=>td.matches(m267Mouse)),'fechada, volta a mudar com o mouse');
 // A linha vazia ("Nenhum pedido com esses filtros.") fica como está.
 e.type(d.querySelector('[data-fp-busca]'),'zzz-nada');await wait(300);await settle();
 const vazia=d.querySelector('table.fp-grid tbody tr');assert.ok(vazia.classList.contains('fx-vazio'));assert.equal(vazia.textContent,'Nenhum pedido com esses filtros.');
 assert.equal(vazia.querySelector('td').matches(m267Mouse),false);
});

// M-710: a parte da vista Anúncios Flex (cartões, grupos de contas, o "alterar" do local de saída) saiu com ela.
test('M-373: com a tag por conta valendo, os textos do Flex dizem a cidade e a tag do pedido; sem ela, os de sempre',async()=>{
 const tags={'c-atlas':['cd','Araçariguama'],'c-fiore':['sp','São Bernardo do Campo'],'c-atv':['cd','Araçariguama']};
 const antes=st=>{Object.assign(st.config,{cidade:'Araçariguama e São Bernardo do Campo',lote:'cd e .sp'});for(const c of st.config.contas)if(tags[c.id])[c.tag,c.cidade]=tags[c.id];
  st.config.contas.find(c=>c.id==='c-atlas').flex_origem_cidade='Piracicaba';st.config.contas.find(c=>c.id==='c-atlas').flex_origem_ok=false;st.pedidosSemPeca[0].cidade='Araçariguama';};
 const p=await setup({aba:'pedidos',antes});
 assert.match(p.d.querySelector('tr[data-fp-row="l-1"]').textContent,/sem peça em Araçariguama/);
 const base=await setup({aba:'pedidos'});assert.match(base.d.querySelector('tr[data-fp-row="l-1"]').textContent,/sem peça em São Bernardo do Campo/);
});
