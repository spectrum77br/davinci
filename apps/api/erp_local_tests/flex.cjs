// Produtos 2 › aba Flex (02/12/2026): as telas de verdade do ERP (os arquivos na ordem do index.html) num
// navegador de mentira (jsdom), com as rotas /api/flex/… do DaVinci em dublês (flex_dubles.cjs). Nada
// sai daqui: nenhuma plataforma, nenhum servidor.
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
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=10)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const {fake}=require('./pedidos2_dubles.cjs');
const {flexFake}=require('./flex_dubles.cjs');

// Abre o Produtos 2 dentro do DaVinci; `aba`: 'anuncios' já entra em Flex › Anúncios Flex.
async function setup(opts={}){
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/erp?embed=1#products',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,fx=flexFake(opts),f=fake({rotas:fx.rotas});
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(code);await settle();
 const e={dom,w,d,f,fx};
 e.calls=(p,method)=>f.calls.filter(c=>c.path===p&&(!method||c.method===method));
 e.lista=()=>e.calls('/api/flex/anuncios').map(c=>c.search.slice(1));
 e.ultima=()=>Object.fromEntries(new URLSearchParams(e.lista().at(-1)));
 e.abas=()=>[...d.querySelectorAll('#products-view-tabs button')].map(b=>b.textContent);
 e.notice=()=>d.getElementById('notice').textContent;
 e.css=el=>w.getComputedStyle(el);
 e.row=id=>[...d.querySelectorAll('tr[data-fx-row]')].find(tr=>tr.dataset.fxRow.endsWith('/'+id));
 e.cells=id=>[...e.row(id).children].slice(0,-1);
 e.change=(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
 e.type=(el,value)=>{el.focus();el.value=value;el.dispatchEvent(new w.Event('input',{bubbles:true}));};
 e.menu=key=>{if(!d.querySelector(`[data-fx-menu-box="${key}"]`))d.querySelector(`[data-fx-menu="${key}"]`).click();return d.querySelector(`[data-fx-menu-box="${key}"]`);};
 e.escolher=async(key,valor)=>{const box=e.menu(key),r=[...box.querySelectorAll('input')].find(i=>i.value===valor);r.checked=true;e.change(r);await settle();};
 e.dialogo=()=>d.getElementById('fx-confirma');
 e.confirmar=async(sim=true)=>{const dl=e.dialogo();assert.ok(dl,'a janela de confirmação abriu');dl.querySelector(sim?'[data-fx-sim]':'[data-fx-nao]').click();await settle();};
 if(opts.aba){d.querySelector('[data-products-view="flex"]').click();await settle();if(opts.aba==='anuncios'){d.querySelector('[data-flex-sub="anuncios"]').click();await settle();}}
 return e;
}

test('the Flex tab shows only to who sees Flex in DaVinci, between Anúncios and Produto x Anúncio; it opens on Pedidos Flex with Anúncios Flex beside it',async()=>{
 const sem=await setup({acesso:false});
 assert.deepEqual(sem.abas(),['Anúncios','Produto x Anúncio','Produtos']);
 assert.equal(sem.calls('/api/flex/acesso').length,1,'uma pergunta só, e sem aba não pergunta mais nada');assert.equal(sem.calls('/api/flex/config').length,0);
 const e=await setup(),d=e.d;
 assert.deepEqual(e.abas(),['Anúncios','Flex','Produto x Anúncio','Produtos']);
 assert.deepEqual(e.calls('/api/flex/acesso').map(c=>[c.method,c.credentials]),[['GET','same-origin']]);
 assert.equal(e.calls('/api/flex/anuncios').length,0,'nada do Flex é lido antes de abrir a aba');
 d.querySelector('[data-products-view="flex"]').click();await settle();
 assert.equal(d.body.dataset.productsTab,'flex');assert.ok(d.querySelector('[data-products-view="flex"]').classList.contains('active'));
 assert.deepEqual([...d.querySelectorAll('.fx-subtabs button')].map(b=>[b.textContent.replace(/\s+/g,' ').trim().replace(/ \d+$/,''),b.getAttribute('aria-selected')]),[['Pedidos Flex','true'],['Anúncios Flex','false']]);
 d.querySelector('[data-flex-sub="anuncios"]').click();await settle();
 assert.equal(d.querySelector('.flex-list').dataset.flexSubAtual,'anuncios');assert.ok(d.getElementById('fx-bar'));
 // Voltar à aba Produtos e à Flex: a vista escolhida fica, e a lista de produtos segue funcionando.
 d.querySelector('[data-products-view="products"]').click();await settle();assert.equal(d.getElementById('fx-bar'),null);
 d.querySelector('[data-products-view="flex"]').click();await settle();assert.ok(d.getElementById('fx-bar'));
});

test('Anúncios Flex draws every point of the Logística screen in the Produtos 2 pattern: bar, cards, list (what the system wants × what the platform shows, action and why), Onde agir hoje, Contas and Como o sistema decide',async()=>{
 const e=await setup({aba:'anuncios'}),d=e.d;
 // Leituras: a configuração, a lista (de fábrica só com peça no local, 100 por página) e a emergência em andamento.
 assert.equal(e.calls('/api/flex/config').length,1);assert.deepEqual(e.lista(),['limit=100&offset=0&pecas=com']);assert.equal(e.calls('/api/flex/emergencia/ultima').length,1);
 // Barra no padrão da tela: busca, os cinco menus, Sincronizar Flex, Atualizar (azul) e, à direita, os dois botões de lote e a contagem.
 const bar=d.getElementById('fx-bar');
 assert.equal(bar.querySelector('[data-fx-busca]').placeholder,'Buscar anúncio, título ou família...');
 assert.deepEqual([...bar.querySelectorAll('[data-fx-menu]')].map(b=>b.textContent.trim()),['Plataforma','Conta','Mostrar: com peça','Sistema quer','Ação']);
 assert.equal(bar.querySelector('[data-fx-limpar]'),null,'sem filtro trocado não há "limpar"');
 assert.equal(bar.querySelector('[data-fx-sincronizar]').textContent.trim(),'Sincronizar Flex');assert.ok(bar.querySelector('[data-fx-atualizar]').classList.contains('catalog-bar-primary'));
 assert.equal(bar.querySelector('[data-fx-ligar]').textContent,'Ligar selecionados (0)');assert.equal(bar.querySelector('[data-fx-ligar]').disabled,true);
 assert.equal(bar.querySelector('[data-fx-desligar]').textContent,'Desligar selecionados (0)');assert.equal(bar.querySelector('[data-fx-desligar]').disabled,true);
 assert.equal(bar.querySelector('[data-fx-count]').textContent,'9 de 24.327 anúncios');
 // Cartões: os cinco, com os números do resumo; "Com peça" marcado (é o filtro de fábrica).
 assert.deepEqual([...d.querySelectorAll('[data-fx-cartao]:not([data-fx-forcar])')].map(c=>[c.querySelector('.fx-cartao-nome').textContent,c.querySelector('.fx-cartao-n').textContent,c.classList.contains('is-on')]),
  [['Com peça em São Bernardo do Campo','339',true],['Dá para ter Flex (3+ peças)','145',false],['Esperando aprovação','2',false],['Ligados sem peça','1',false],['Conta não pronta','32',false]]);
 // Lista: as nove colunas e uma linha por anúncio com peça (o da Vita, com 1 peça, e o sem peça ficam: 1 ≥ 1; o de saldo 0 sai).
 assert.deepEqual([...d.querySelectorAll('table.fx-grid thead th:not(.pv-resto)')].map(th=>th.textContent.trim()),['','Conta','Anúncio','Família','Peças','Na plataforma','Sistema quer','Ação','Por quê']);
 assert.equal(d.querySelectorAll('tr[data-fx-row]').length,9);assert.equal(e.row('MLB8082121846'),undefined);
 assert.match(d.querySelector('.fx-subtitulo').textContent,/Anúncios Flex — só os que têm peça em São Bernardo do Campo/);
 const texto=id=>e.cells(id).map(td=>td.textContent.replace(/\s+/g,' ').trim());
 // 1. Ligado e certo: etiqueta "Ativado"; dá para marcar para desligar; link da Shopee com o id da loja.
 let c=texto('58223390289');
 assert.deepEqual([c[1],c[3],c[4],c[6],c[7]],['ATVShopee','a001','202','Pode ter Flex','Ativado']);assert.match(c[5],/^Flex ligadohá \d+ min$/);
 assert.equal(e.row('58223390289').querySelector('.fx-abrir').href,'https://shopee.com.br/product/1111/58223390289');assert.equal(e.row('58223390289').querySelector('.fx-abrir').target,'_blank');
 assert.equal(e.row('58223390289').querySelector('[data-fx-marcar]').disabled,false);
 // 2. Esperando aprovação: fundo âmbar, botão Aprovar (verde), link do Mercado Livre.
 assert.ok(e.row('MLB5577868417').classList.contains('is-aguardando'));
 const aprovar=e.row('MLB5577868417').querySelector('[data-fx-aprovar]');assert.equal(aprovar.textContent,'Aprovar');assert.equal(aprovar.classList.contains('is-tentar'),false);
 assert.equal(e.row('MLB5577868417').querySelector('.fx-abrir').href,'https://produto.mercadolivre.com.br/MLB-5577868417');
 // 3. Recusado por promoção: continua "Pode ter Flex", botão "Tentar novamente" (âmbar), sem repetir a recusa nem o erro cru.
 c=texto('58273765472');assert.equal(c[6],'Pode ter Flex');
 const tentar=e.row('58273765472').querySelector('[data-fx-aprovar]');assert.equal(tentar.textContent,'Tentar novamente');assert.ok(tentar.classList.contains('is-tentar'));
 assert.equal(e.row('58273765472').querySelectorAll('.fx-extra').length,0);
 // 4. Conta que sai de outra cidade: linha cinza, "Pode ter Flex" apagado, o motivo da conta na Ação, sem caixinha.
 assert.ok(e.row('MLB111222333').classList.contains('is-nao-pronta'));assert.ok(e.row('MLB111222333').querySelector('.fx-chip').classList.contains('is-apagado'));
 assert.equal(texto('MLB111222333')[7],'conta sai de Piracicaba');assert.equal(e.row('MLB111222333').querySelector('[data-fx-marcar]').disabled,true);
 // 5. Anúncio pausado: selo do status, "Não pode ter Flex", "Desativado".
 assert.equal(e.row('MLB222333444').querySelector('.fx-selo').textContent,'pausado');c=texto('MLB222333444');assert.deepEqual([c[6],c[7]],['Não pode ter Flex','Desativado']);
 // 6. A Shopee aceitou e ainda não mostra: sem botão, com a explicação (não é erro).
 c=texto('58299000111');assert.equal(c[7],'Shopee confirmando');assert.match(c[8],/A Shopee aceitou — esperando ela mostrar a mudança/);assert.equal(e.row('58299000111').querySelector('.fx-vermelho-texto'),null);
 // 7. Desligado à mão: espera aprovação e diz que só volta com Aprovar.
 assert.match(e.row('58300000222').querySelector('[data-fx-desligado-mao]').textContent,/^Desligado à mão há 1 dia — só volta com Aprovar$/);
 // 8. Falta o código de barras: o porquê em português, com o que o sistema não achou; nada de erro cru.
 c=texto('58311000333');assert.match(c[8],/A Shopee pede o código de barras \(GTIN\/EAN\).*O sistema não achou o código do modelo C68 Plus\.$/);assert.doesNotMatch(c[8],/Último erro/);
 assert.equal(e.row('58311000333').querySelector('[data-fx-aprovar]').textContent,'Tentar novamente');
 // 9. Conta da Shopee sem Entrega Direta: cinza, "Flex desligado" apagado e o que falta na conta.
 c=texto('58322000444');assert.deepEqual([c[5],c[6],c[7]],['Ainda não conferido','Flex desligado','conta sem Entrega Direta']);
 assert.match(d.querySelector('.fx-legenda').textContent,/^Cinza = conta que ainda não está pronta.*Desligar selecionados\.$/);assert.equal(d.querySelector('[data-fx-pagina]'),null,'uma página só: sem paginação');
 // À direita, as três caixas.
 assert.deepEqual([...d.querySelectorAll('.fx-lado .fx-caixa-titulo')].map(h=>h.textContent),['Onde agir hoje','Contas — 2 de 5 prontas','Como o sistema decide']);
 assert.deepEqual([...d.querySelectorAll('[data-fx-agir]')].map(a=>[a.dataset.fxAgir,a.querySelector('strong').textContent,!!a.querySelector('.fx-ver')]),
  [['aguardando','Esperando sua aprovação · 2',true],['desligar','Ligados sem peça · 1',true],['fora','1 conta(s) do ML saem de outra cidade',true],['shopee','1 conta(s) Shopee sem Entrega Direta',true],['sem_controle','6.756 anúncios com Flex saindo de Piracicaba',false]]);
 assert.match(d.querySelector('[data-fx-local]').textContent,/^Saída do Flex: São Bernardo do Campo · estoque \.sp alterar$/);
 assert.deepEqual([...d.querySelectorAll('[data-fx-grupo]')].map(g=>[g.dataset.fxGrupo,g.querySelector('.fx-grupo-nome').textContent,g.querySelector('strong').textContent]),
  [['prontas','Prontas','2'],['fora','Saída do Flex em outra cidade','1'],['sem_flex','Sem Flex no Mercado Livre','1'],['shopee','Contas da Shopee sem Entrega Direta','1']]);
 // Um grupo abre com o que fazer e as contas dele.
 d.querySelector('[data-fx-grupo-abrir="prontas"]').click();await settle();
 assert.deepEqual([...d.querySelectorAll('[data-fx-grupo="prontas"] .fx-grupo-conta')].map(x=>x.textContent),['ATVShopee · Entrega Direta ligada','atlasMercado Livre · saída em São Bernardo do Campo']);
 assert.match(d.querySelector('[data-fx-grupo="prontas"] .fx-grupo-conta:last-child').title,/120 anúncio\(s\) na conta, 2 fora do DaVinci/);
 // Chaves do Flex e as regras em tópicos.
 const chaves=[...d.querySelectorAll('[data-fx-ajustes] .fx-chave')].map(x=>x.textContent.replace(/\s+/g,' ').trim());
 assert.deepEqual(chaves,['Modo: Piloto','DaVinci liga/desliga na Shopee: SIM','Pedido Flex vai para o .sp: SIM','Kits entram: SIM','Aprovar sozinho: NÃO','Contas no Flex: 3 do ML (atlas, fiore, kfa) · 2 da Shopee']);
 assert.match(d.querySelector('[data-fx-ajustes]').textContent,/trocado por Eduardo Felipe há 1 dia/);assert.ok(d.querySelector('[data-fx-ajustes-alterar]'));
 const regras=[...d.querySelectorAll('[data-fx-regras] li')].map(li=>li.textContent);
 assert.equal(regras.length,8);assert.equal(regras[0],'Liga com 3 peças ou mais livres em São Bernardo do Campo (estoque .sp) — depois que você aprova.');
 assert.equal(regras[1],'Desliga sozinho quando fica com menos de 1 peça (acabou a peça).');assert.equal(regras[2],'Com 1 ou 2 peças: fica como está (não liga nem desliga).');
 assert.equal(regras[7],'Confere sozinho a cada 15 min (ou no Sincronizar Flex), até 40 anúncios por vez.');
 assert.match(d.querySelector('[data-fx-regra]').textContent,/A lista de contas é a escolhida nas Chaves do Flex\. 1 conta\(s\) da lista não existem mais no DaVinci\./);
 assert.doesNotMatch(d.querySelector('.flex-list').textContent,/undefined|NaN|\[object/);
});

test('Anúncios Flex filters as in Logística: single-choice menus go to the server, Conta lists only the chosen platform, "O sistema desliga" frees the pieces filter, cards are shortcuts of the menus, the search waits for the typing to stop, limpar and pages',async()=>{
 const e=await setup({aba:'anuncios'}),d=e.d,botoes=()=>[...d.querySelectorAll('#fx-bar [data-fx-menu]')].map(b=>b.textContent.trim());
 // Plataforma: o botão mostra a escolha; o menu Conta passa a ter só as contas dela.
 assert.deepEqual([...e.menu('plataforma').querySelectorAll('label')].map(l=>l.textContent),['Mercado Livre e Shopee','Mercado Livre','Shopee']);
 await e.escolher('plataforma','shopee');
 assert.deepEqual(e.ultima(),{limit:'100',offset:'0',plataforma:'shopee',pecas:'com'});assert.equal(botoes()[0],'Plataforma: Shopee');assert.equal(d.querySelector('[data-fx-menu-box]'),null,'escolher fecha o menu');
 assert.deepEqual([...e.menu('conta').querySelectorAll('label')].map(l=>l.textContent),['Todas','ATV · Shopee','Vita · Shopee']);
 await e.escolher('conta','c-atv');assert.equal(e.ultima().integration_id,'c-atv');assert.equal(botoes()[1],'Conta: ATV');
 // Trocar a plataforma solta a conta que é de outra.
 await e.escolher('plataforma','ml');assert.equal('integration_id' in e.ultima(),false);assert.equal(botoes()[1],'Conta');
 assert.ok(d.querySelector('[data-fx-limpar]'));d.querySelector('[data-fx-limpar]').click();await settle();
 assert.deepEqual(e.ultima(),{limit:'100',offset:'0',pecas:'com'});assert.deepEqual(botoes(),['Plataforma','Conta','Mostrar: com peça','Sistema quer','Ação']);
 // Mostrar, Sistema quer e Ação: as opções são os textos das colunas.
 assert.deepEqual([...e.menu('pecas').querySelectorAll('label')].map(l=>l.textContent),['Com peça em São Bernardo do Campo','Com peça para ter Flex','Todos os anúncios']);
 await e.escolher('pecas','');assert.equal('pecas' in e.ultima(),false);assert.equal(botoes()[2],'Mostrar: todos');assert.equal(d.querySelectorAll('tr[data-fx-row]').length,10);
 assert.match(d.querySelector('.fx-subtitulo').textContent,/todos os anúncios/);
 assert.deepEqual([...e.menu('quer').querySelectorAll('label')].map(l=>l.textContent),['Todos','Pode ter Flex','Flex desligado','Não pode ter Flex']);
 await e.escolher('quer','nao_pode');assert.equal(e.ultima().quer,'nao_pode');assert.equal(botoes()[3],'Sistema quer: Não pode ter Flex');
 assert.equal(d.querySelector('.fx-cartao.is-on'),null,'com "Sistema quer" nenhum cartão fica marcado');
 d.querySelector('[data-fx-limpar]').click();await settle();
 assert.deepEqual([...e.menu('acao').querySelectorAll('label')].map(l=>l.textContent),['Todas','Aprovar','Tentar novamente','Ativado','Desativado','O sistema desliga','Shopee confirmando','Conta não pronta','Ainda não conferido']);
 // "O sistema desliga" é o anúncio SEM peça: solta o filtro de peças (senão a lista viria sempre vazia).
 await e.escolher('acao','desliga');assert.deepEqual(e.ultima(),{limit:'100',offset:'0',acao:'desliga'});
 assert.deepEqual([...d.querySelectorAll('tr[data-fx-row]')].map(tr=>tr.dataset.fxRow),['c-atlas/MLB8082121846']);
 assert.equal(e.cells('MLB8082121846')[7].textContent,'o sistema desliga');assert.ok(e.cells('MLB8082121846')[5].querySelector('.fx-ambar-texto'),'na plataforma diferente do que a regra quer: em âmbar');
 assert.equal(d.querySelector('[data-fx-cartao="desligar"]').classList.contains('is-on'),true,'o cartão acompanha o menu');
 // Cartões: atalhos dos menus; clicar de novo volta ao de fábrica.
 d.querySelector('.fx-cartoes [data-fx-cartao="aguardando"]').click();await settle();
 assert.deepEqual(e.ultima(),{limit:'100',offset:'0',pecas:'com',acao:'aprovar'});assert.equal(botoes()[4],'Ação: Aprovar');assert.equal(d.querySelectorAll('tr[data-fx-row]').length,2);
 d.querySelector('.fx-cartoes [data-fx-cartao="aguardando"]').click();await settle();assert.deepEqual(e.ultima(),{limit:'100',offset:'0',pecas:'com'});
 d.querySelector('.fx-cartoes [data-fx-cartao="flex"]').click();await settle();assert.equal(e.ultima().pecas,'flex');assert.equal(botoes()[2],'Mostrar: peça para Flex');
 d.querySelector('.fx-cartoes [data-fx-cartao="nao_pronta"]').click();await settle();assert.deepEqual(e.ultima(),{limit:'100',offset:'0',pecas:'com',acao:'conta_nao_pronta'});
 d.querySelector('.fx-cartoes [data-fx-cartao="com"]').click();await settle();assert.deepEqual(e.ultima(),{limit:'100',offset:'0',pecas:'com'});
 // O "Ver" de Onde agir hoje liga o filtro (e não desliga se já estiver ligado); o das contas abre o grupo.
 d.querySelector('[data-fx-agir="desligar"] .fx-ver').click();await settle();assert.equal(e.ultima().acao,'desliga');
 const antes=e.lista().length;d.querySelector('[data-fx-agir="desligar"] .fx-ver').click();await settle();assert.equal(e.lista().length,antes);
 d.querySelector('[data-fx-agir="fora"] .fx-ver').click();await settle();
 assert.ok(d.querySelector('[data-fx-grupo="fora"]').classList.contains('is-destaque'));assert.deepEqual([...d.querySelectorAll('[data-fx-grupo="fora"] .fx-grupo-conta')].map(x=>x.textContent),['fioresai de Piracicaba']);
 d.querySelector('[data-fx-limpar]').click();await settle();
 // Busca: espera a pessoa parar de digitar; o foco e o texto ficam na caixa depois do redesenho.
 const n=e.lista().length;e.type(d.querySelector('[data-fx-busca]'),'hot');e.type(d.querySelector('[data-fx-busca]'),'uff001');
 await settle();assert.equal(e.lista().length,n,'ainda digitando: nada é pedido');
 await wait(420);await settle();
 assert.equal(e.lista().length,n+1);assert.equal(e.ultima().busca,'uff001');assert.equal(d.activeElement,d.querySelector('[data-fx-busca]'));assert.equal(d.querySelector('[data-fx-busca]').value,'uff001');
 // Lista vazia diz por quê, e oferece ver todos quando o que esconde é o filtro de peças.
 e.fx.resumo.com_peca=0;e.fx.anuncios=[];d.querySelector('[data-fx-limpar]').click();await settle();
 assert.match(d.querySelector('tr.fx-vazio').textContent,/Nenhum anúncio com peça em São Bernardo do Campo ainda — o sistema calcula as peças na próxima conferência \(até 15 min\)\. ver todos os anúncios/);
 d.querySelector('[data-fx-ver-todos]').click();await settle();assert.equal('pecas' in e.ultima(),false);
 // Mais de uma página: Anterior / Próxima pedem o trecho seguinte.
 e.fx.total=250;d.querySelector('[data-fx-atualizar]').click();await settle();
 assert.match(d.querySelector('.fx-pager').textContent,/página 1 de 3/);assert.equal(d.querySelector('[data-fx-pagina="-1"]').disabled,true);
 d.querySelector('[data-fx-pagina="1"]').click();await settle();assert.equal(e.ultima().offset,'100');assert.match(d.querySelector('.fx-pager').textContent,/página 2 de 3/);
});

test('Anúncios Flex acts through the same DaVinci routes, always after a confirmation window: Aprovar, Tentar novamente, Ligar and Desligar selecionados (one by one, with the summary), Sincronizar Flex',async()=>{
 const e=await setup({aba:'anuncios'}),d=e.d,posts=()=>e.f.calls.filter(c=>c.method==='POST'&&c.path.startsWith('/api/flex/')).map(c=>c.path);
 // Aprovar: a janela diz o anúncio, as peças e o que o sistema fará; Cancelar não chama nada.
 e.row('MLB5577868417').querySelector('[data-fx-aprovar]').click();await settle();
 const dl=e.dialogo();assert.equal(dl.querySelector('h2').textContent,'Ligar o Flex neste anúncio?');
 assert.deepEqual([...dl.querySelectorAll('p')].map(p=>p.textContent),['Anúncio MLB5577868417 (atlas).','Peças livres em São Bernardo do Campo (.sp): 202.','O sistema confere o anúncio e o saldo no Bling e liga em seguida. Se ele estiver no meio de uma conferência, a ligação entra na fila e sai em 1–2 minutos.']);
 assert.deepEqual([...dl.querySelectorAll('button')].map(b=>b.textContent),['Cancelar','Ligar o Flex']);
 await e.confirmar(false);assert.deepEqual(posts(),[]);assert.equal(e.dialogo(),null);
 e.row('MLB5577868417').querySelector('[data-fx-aprovar]').click();await settle();await e.confirmar();
 assert.deepEqual(posts(),['/api/flex/anuncios/c-atlas/MLB5577868417/aprovar']);assert.equal(e.f.calls.find(c=>c.method==='POST'&&c.path.endsWith('/aprovar')).credentials,'same-origin');
 assert.equal(e.notice(),'Flex ligado · Anúncio MLB5577868417.');assert.equal(e.cells('MLB5577868417')[7].textContent,'Ativado','a linha passa a mostrar o Flex ligado');
 // Tentar novamente: lembra o que a plataforma recusou; aprovado que não ligou avisa por quê.
 e.fx.aprovarResp=a=>[200,{aprovado:true,modo:'piloto',aplicado:false,na_fila:false,estado:{...a,aprovado_em:new Date().toISOString(),ultimo_erro:'ligar: o anúncio está em promoção (Oferta Relâmpago)'}}];
 e.row('58273765472').querySelector('[data-fx-aprovar]').click();await settle();
 assert.equal(e.dialogo().querySelector('h2').textContent,'Tentar ligar o Flex de novo?');assert.match(e.dialogo().textContent,/A plataforma recusou antes: o anúncio está em promoção \(Oferta Relâmpago\)/);
 await e.confirmar();assert.match(e.notice(),/^Aprovado, mas ainda não ligou · ligar: o anúncio está em promoção/);
 // Na fila (o motor estava no meio de uma conferência) e erro da rota em português.
 e.fx.aprovarResp=a=>[200,{aprovado:true,modo:'piloto',aplicado:false,na_fila:true,estado:a}];
 e.row('58300000222').querySelector('[data-fx-aprovar]').click();await settle();await e.confirmar();assert.match(e.notice(),/^Aprovado — na fila para ligar/);
 e.fx.aprovarResp=[409,{detail:{code:'conta_fora_da_origem',detalhe:'a conta sai de Piracicaba'}}];
 e.row('58300000222').querySelector('[data-fx-aprovar]').click();await settle();await e.confirmar();
 assert.match(e.notice(),/^Não foi possível aprovar · A saída do Flex desta conta não é na cidade do local de saída.*· a conta sai de Piracicaba$/);assert.ok(d.getElementById('notice').classList.contains('error'));
 e.fx.aprovarResp=null;
 // Marcar: a caixinha do topo marca só quem dá para ligar ou desligar; cada botão conta os seus.
 const topo=d.querySelector('[data-fx-marcar-todos]');e.change(topo,true);await settle();
 const marcados=[...d.querySelectorAll('[data-fx-marcar]:checked')].map(c=>c.dataset.fxMarcar.split('/')[1]);
 assert.deepEqual(marcados,['58223390289','MLB5577868417','58273765472','58300000222','58311000333']);
 assert.equal(d.querySelector('[data-fx-ligar]').textContent,'Ligar selecionados (3)');assert.equal(d.querySelector('[data-fx-desligar]').textContent,'Desligar selecionados (2)');
 assert.ok(e.row('58273765472').classList.contains('is-ligar'));assert.ok(e.row('58223390289').classList.contains('is-desligar'));
 // Ligar selecionados: um pedido por anúncio, em ordem; no fim o resumo e as caixinhas soltas.
 const antes=posts().length;d.querySelector('[data-fx-ligar]').click();await settle();
 assert.equal(e.dialogo().querySelector('h2').textContent,'Ligar o Flex em 3 anúncio(s)?');await e.confirmar();await settle(30);
 assert.deepEqual(posts().slice(antes),['/api/flex/anuncios/c-atv/58273765472/aprovar','/api/flex/anuncios/c-atv/58300000222/aprovar','/api/flex/anuncios/c-atv/58311000333/aprovar']);
 assert.equal(e.notice(),'Ligar selecionados: 3 · 3 ligado(s)');assert.equal(d.querySelector('[data-fx-ligar]').textContent,'Ligar selecionados (0)');
 // Os dois que estavam marcados para desligar continuam marcados; agora há mais Flex ligado para marcar.
 assert.equal(d.querySelector('[data-fx-desligar]').textContent,'Desligar selecionados (2)');
 d.querySelector('[data-fx-desligar]').click();await settle();
 assert.equal(e.dialogo().querySelector('h2').textContent,'Desligar o Flex em 2 anúncio(s)?');assert.match(e.dialogo().textContent,/Eles NÃO voltam a ligar sozinhos/);
 e.fx.desligarResp=a=>a.external_id==='MLB5577868417'?[409,{detail:{code:'conta_nao_pronta'}}]:[200,{modo:'piloto',resultado:'ocupado',desligado:false,estado:a}];
 await e.confirmar();await settle(30);
 assert.deepEqual(posts().slice(-2),['/api/flex/anuncios/c-atv/58223390289/desligar','/api/flex/anuncios/c-atlas/MLB5577868417/desligar']);
 assert.equal(e.notice(),'Desligar selecionados: 2 · 1 o sistema estava mexendo agora — tente de novo em 1 minuto · 1 não deu para desligar: A conta não está pronta (o sistema não mexe nela): desligue pelo painel da plataforma.');
 // Sincronizar Flex: pede a conferência; o servidor pode dizer que nada foi pedido.
 d.querySelector('[data-fx-sincronizar]').click();await settle();
 assert.equal(posts().at(-1),'/api/flex/sincronizar');assert.match(e.notice(),/^Conferência pedida · O sistema vai conferir os anúncios agora e aplicar o que a regra pede/);
 e.fx.sincronizarResp=[200,{enfileirado:false,modo:'piloto',motivo:'já há uma rodada pedida neste minuto'}];
 d.querySelector('[data-fx-sincronizar]').click();await settle();assert.equal(e.notice(),'Nada foi pedido · Já foi pedida uma conferência neste minuto — aguarde.');
});

test('Anúncios Flex: the exit place and the Chaves do Flex change on the screen with a confirmation that lists what changes; a change made by someone else meanwhile is refused and the screen reads again',async()=>{
 const e=await setup({aba:'anuncios'}),d=e.d;
 // Local de saída: o formulário nasce com o de agora, sugere as cidades vistas e os lotes.
 d.querySelector('[data-fx-local-alterar]').click();await settle();
 const form=d.querySelector('[data-fx-local-form]');assert.equal(form.querySelector('[data-fx-local-cidade]').value,'São Bernardo do Campo');
 assert.deepEqual([...form.querySelectorAll('datalist option')].map(o=>o.value),['São Bernardo do Campo','Piracicaba']);assert.deepEqual([...form.querySelectorAll('select option')].map(o=>o.textContent),['.sp','.pi','.ci']);
 // Sem mudar nada, Salvar só fecha.
 form.querySelector('[data-fx-local-salvar]').click();await settle();assert.equal(d.querySelector('[data-fx-local-form]'),null);assert.equal(e.calls('/api/flex/local').length,0);
 d.querySelector('[data-fx-local-alterar]').click();await settle();
 e.type(d.querySelector('[data-fx-local-cidade]'),'Piracicaba');const lote=d.querySelector('[data-fx-local-lote]');lote.value='pi';e.change(lote);
 e.fx.ligadosFora=12;d.querySelector('[data-fx-local-salvar]').click();await settle();
 assert.deepEqual([...e.dialogo().querySelectorAll('p')].map(p=>p.textContent).slice(0,2),['De: São Bernardo do Campo (estoque .sp)','Para: Piracicaba (estoque .pi)']);assert.match(e.dialogo().textContent,/1 conta\(s\) do Mercado Livre já saem dessa cidade\./);
 await e.confirmar();
 assert.deepEqual(e.calls('/api/flex/local').map(c=>[c.method,c.body]),[['PUT',{cidade:'Piracicaba',lote:'pi',cidade_antes:'São Bernardo do Campo',lote_antes:'sp'}]]);
 assert.match(e.notice(),/^Local de saída trocado · Piracicaba · estoque \.pi · 12 anúncio\(s\) continuam com Flex ligado/);
 assert.match(d.querySelector('[data-fx-local]').textContent,/^Saída do Flex: Piracicaba · estoque \.pi alterartrocado por harry potter agora há pouco$/);assert.equal(d.querySelector('[data-fx-local-form]'),null);
 assert.match(d.querySelector('.fx-cartao-nome').textContent,/Com peça em Piracicaba/);
 // Outra pessoa trocou nesse meio-tempo: recusa, fecha o formulário e relê.
 d.querySelector('[data-fx-local-alterar]').click();await settle();e.type(d.querySelector('[data-fx-local-cidade]'),'Campinas');
 e.fx.localResp=[409,{detail:{code:'local_mudou',detalhe:'o local foi trocado'}}];const cfg=e.calls('/api/flex/config').length;
 d.querySelector('[data-fx-local-salvar]').click();await settle();assert.match(e.dialogo().textContent,/nenhuma conta do Mercado Livre sai de "Campinas" hoje/);await e.confirmar();
 assert.match(e.notice(),/^Local de saída · Outra pessoa trocou o local agora há pouco/);assert.equal(d.querySelector('[data-fx-local-form]'),null);assert.equal(e.calls('/api/flex/config').length,cfg+1);
 // Chaves do Flex: o formulário com o modo, as quatro chaves e as contas por plataforma.
 d.querySelector('[data-fx-ajustes-alterar]').click();await settle();
 const af=d.querySelector('[data-fx-ajustes-form]');
 assert.deepEqual([...af.querySelectorAll('[data-fx-ajuste-modo] option')].map(o=>[o.value,o.selected]),[['desligado',false],['observar',false],['piloto',true],['ativo',false]]);
 assert.deepEqual([...af.querySelectorAll('[data-fx-ajuste]')].map(i=>[i.dataset.fxAjuste,i.checked]),[['shopee_escrita',true],['pedido_no_sp',true],['kits',true],['aprovar_sozinho',false]]);
 assert.deepEqual([...af.querySelectorAll('[data-fx-ajuste-conta]')].map(i=>[i.dataset.fxAjusteConta,i.checked]),[['c-atlas',true],['c-fiore',true],['c-kfa',true],['c-poofy',false],['c-atv',true],['c-vita',true]]);
 // Sem mudança, Salvar só fecha; com mudança, a janela lista cada uma e os avisos.
 af.querySelector('[data-fx-ajustes-salvar]').click();await settle();assert.equal(d.querySelector('[data-fx-ajustes-form]'),null);assert.equal(e.calls('/api/flex/ajustes').length,0);
 d.querySelector('[data-fx-ajustes-alterar]').click();await settle();
 e.change(d.querySelector('[data-fx-ajuste="aprovar_sozinho"]'),true);e.change(d.querySelector('[data-fx-ajuste-conta="c-poofy"]'),true);e.change(d.querySelector('[data-fx-ajuste-conta="c-kfa"]'),false);
 d.querySelector('[data-fx-ajustes-salvar]').click();await settle();
 const linhas=[...e.dialogo().querySelectorAll('p')].map(p=>p.textContent);
 assert.deepEqual(linhas.slice(0,3),['• Aprovar sozinho: NÃO → SIM','• Conta(s) que entram no Flex: Poofy (ML)','• Conta(s) que saem do Flex: kfa (ML)']);
 assert.ok(linhas.some(l=>/Tirar uma conta NÃO desliga o Flex/.test(l)));assert.ok(linhas.some(l=>/^Aprovar sozinho: o sistema passa a LIGAR o Flex/.test(l)));assert.equal(linhas.at(-1),'Vale na próxima conferência (até 15 min) ou ao clicar em Sincronizar Flex.');
 await e.confirmar();
 assert.deepEqual(e.calls('/api/flex/ajustes').map(c=>[c.method,c.body]),[['PUT',{modo:'piloto',shopee_escrita:true,pedido_no_sp:true,kits:true,aprovar_sozinho:true,modo_antes:'piloto',shopee_escrita_antes:true,pedido_no_sp_antes:true,kits_antes:true,aprovar_sozinho_antes:false,
  contas:['c-atlas','c-fiore','c-poofy','c-atv','c-vita'],contas_antes:['c-atlas','c-fiore','c-kfa','c-atv','c-vita']}]]);
 assert.match(e.notice(),/^Chaves do Flex trocadas · Aprovar sozinho: NÃO → SIM/);assert.match(d.querySelector('[data-fx-aprovar-sozinho]').textContent,/Aprovar sozinho: SIM/);
 // Recusa por troca de outra pessoa.
 d.querySelector('[data-fx-ajustes-alterar]').click();await settle();const modo=d.querySelector('[data-fx-ajuste-modo]');modo.value='observar';e.change(modo);
 e.fx.ajustesResp=[409,{detail:{code:'ajuste_mudou'}}];d.querySelector('[data-fx-ajustes-salvar]').click();await settle();
 assert.equal(e.dialogo().querySelector('p').textContent,'• Modo: Piloto → Só observando');await e.confirmar();
 assert.match(e.notice(),/^Chaves do Flex · Alguém trocou essas chaves agora há pouco/);assert.equal(d.querySelector('[data-fx-ajustes-form]'),null);
});

test('Anúncios Flex for who only sees, in "só observando" and during an emergency: nothing that changes is offered, the list still explains',async()=>{
 // Quem não edita a Logística: sem Sincronizar, sem botões de lote, sem Aprovar, sem "alterar"; caixinhas apagadas.
 const ve=await setup({aba:'anuncios',podeAgir:false}),d=ve.d;
 assert.equal(d.querySelector('[data-fx-sincronizar]'),null);assert.equal(d.querySelector('[data-fx-ligar]'),null);assert.equal(d.querySelector('[data-fx-desligar]'),null);assert.ok(d.querySelector('[data-fx-atualizar]'));
 assert.equal(d.querySelector('[data-fx-aprovar]'),null);assert.equal(d.querySelector('[data-fx-local-alterar]'),null);assert.equal(d.querySelector('[data-fx-ajustes-alterar]'),null);
 assert.ok([...d.querySelectorAll('[data-fx-marcar],[data-fx-marcar-todos]')].every(c=>c.disabled));
 assert.equal(ve.cells('MLB5577868417')[7].textContent,'esperando aprovação');
 // Só observando: aprovar registra sem mexer; desligar não é oferecido; o que deveria desligar diz isso.
 const e=await setup(),dd=e.d;
 Object.assign(e.fx.config,{modo:'observar',pode_escrever:false});
 dd.querySelector('[data-products-view="flex"]').click();await settle();dd.querySelector('[data-flex-sub="anuncios"]').click();await settle();
 assert.match(dd.querySelector('[data-fx-ajustes]').textContent,/Modo: Só observando/);assert.equal(dd.querySelector('[data-fx-desligar]').disabled,true);
 assert.match(dd.querySelector('[data-fx-desligar]').title,/só observando/);assert.equal(e.row('58223390289').querySelector('[data-fx-marcar]').disabled,true,'Flex ligado não é marcável sem escrita');
 assert.equal(dd.querySelector('[data-fx-regras] li:nth-child(2)').textContent,'Desliga sozinho quando fica com menos de 1 peça (acabou a peça) — no Piloto ou Ativo.');
 e.fx.aprovarResp=a=>[200,{aprovado:true,modo:'observar',aplicado:false,na_fila:false,estado:{...a,aguardando_aprovacao:false,aprovado_em:new Date().toISOString()}}];
 e.row('MLB5577868417').querySelector('[data-fx-aprovar]').click();await settle();
 assert.match(e.dialogo().textContent,/Modo "só observando": a aprovação fica registrada, mas nada muda na plataforma\./);await e.confirmar();
 assert.equal(e.notice(),'Aprovação registrada · Só observando: nada mudou na plataforma.');
 // Flex desligado no servidor: Sincronizar apagado e nada para aprovar.
 Object.assign(e.fx.config,{modo:'desligado'});dd.querySelector('[data-fx-atualizar]').click();await settle();
 assert.equal(dd.querySelector('[data-fx-sincronizar]').disabled,true);assert.match(dd.querySelector('[data-fx-sincronizar]').title,/está desligado/);assert.equal(dd.querySelector('[data-fx-aprovar]'),null);
 // Emergência pedida pela API em andamento: a faixa mostra o progresso (o botão "Desligar tudo" não existe na tela).
 const em=await setup();
 em.fx.emergencia={id:7,status:'rodando',modo:'piloto',escreve:true,erro:null,ja_em_andamento:false,resumo:{alvos:300,processados:120,desligados:118,falhas:2}};
 em.d.querySelector('[data-products-view="flex"]').click();await settle();em.d.querySelector('[data-flex-sub="anuncios"]').click();await settle();
 assert.equal(em.d.querySelector('.fx-emergencia').textContent,'Emergência em andamento. Desligando: 120 de 300 anúncio(s) · 118 desligados · 2 falhas');
 assert.doesNotMatch(em.d.querySelector('.flex-list').textContent,/Desligar tudo/);
 // A lista fora do ar: avisa com "Tentar de novo" e não derruba a tela.
 const fora=await setup();fora.fx.anunciosResp=[503,{}];
 fora.d.querySelector('[data-products-view="flex"]').click();await settle();fora.d.querySelector('[data-flex-sub="anuncios"]').click();await settle();
 assert.match(fora.d.querySelector('.lst-erro').textContent,/erro 503 Tentar de novo/);fora.fx.anunciosResp=null;
 fora.d.querySelector('.lst-erro [data-fx-atualizar]').click();await settle();assert.equal(fora.d.querySelector('.lst-erro'),null);assert.equal(fora.d.querySelectorAll('tr[data-fx-row]').length,9);
});
