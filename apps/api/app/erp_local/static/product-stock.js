'use strict';
// M-42 (Produtos 2, 25/11/2026): a tela Produtos dividida — a lista à esquerda (~55%) e, à direita,
// o estoque do produto cujo NÚMERO de Estoque foi clicado, sem trocar de tela. A moldura da direita
// começa na mesma linha da tabela da lista e usa as mesmas alturas (24px como o cabeçalho, 34px
// como as linhas), para cada linha continuar de um lado para o outro. Nada aqui cita o Bling: o
// "Espelho do Bling" dos lançamentos vira "Ajuste automático". A tela Estoque do menu não muda
// (ela usa selectedStockSku/stockHistory; aqui é sideStockSku/sideStockHistory). O produto aberto
// fica aberto quando o state se renova (a cada minuto no modo Consulta, ou no Atualizar).
// M-43 Incluir / M-44 Transferir: botões na linha do nome, que chamam rotas do DaVinci (fora de
// /api/erp-local, sem a trava do modo Consulta) com o cookie da pessoa.
// M-129 (28/11/2026): o quadro passou a ter 400px (nunca mais que os 45% de antes; a lista fica com o
// resto) e os cinco números, o nome em cima e o valor embaixo — só CSS (bling-layout.css): o que ele
// mostra, as alturas das linhas e os botões continuam os mesmos.
// M-254 (02/12/2026, pedido do dono: "Coloque 2 botões, entrada e saída"; "Tire o nome do produto"):
// no lugar do Incluir, Entrada e Saída (na cor do tema) e o Transferir, os três numa linha com a mesma
// largura. O nome saiu: a linha do produto na lista fica azul-clara (catalog.js, is-open no <tr>) e o
// código só aparece quando essa linha não está à vista (outra página, busca ou filtro) ou quando a peça
// foi aberta pelo kit. Os lançamentos manuais (entrada e saída, M-252/M-253) mostram quem lançou.
// M-255 (02/12/2026, pedido do dono: "Quando ela não estiver ativa, ele só mostra quando clicar no botão e
// se clicar no botão novamente, ela some"): a caixinha "Tabela de estoque" do Layout (product-list.js,
// p2SideTableOn). Ligada, tudo como antes: o quadro fica sempre e o 2º clique no mesmo número não fecha.
// Desligada: sem produto aberto não há quadro (a lista usa a largura toda, bling-layout.css); o número do
// Estoque abre; de novo no número do produto que o quadro mostra, fecha tudo; outro número troca. Também
// fecha quando não há mais onde clicar: mudou a página, a busca ou um filtro e a linha não ficou na página,
// ou a coluna Estoque saiu (sideStockSync). Atualizar, a releitura de cada minuto e lançar não fecham.
// M-300 (02/12/2026, pedido do dono: "Não aparece na tela a saída de 54 itens que fiz"; "essa é uma tabela
// dinâmica. Tem que ser muito ágil"): Saída, Entrada e Transferir com estado ok aparecem na hora (a linha
// provisória, no fim deste arquivo), os números acompanham sozinhos pela rota leve do ERP (GET
// /api/erp-local/stock-changes, M-298: troca no lugar só os números que mudaram, sem redesenhar nem ler o
// /state) e as janelas de Saída e Entrada mostram o disponível e o saldo ao vivo (GET
// /api/estoque/disponivel, M-299). Troca de propósito a frase "Saída lançada. O saldo atualiza em alguns
// minutos." da M-254 e faz o painel reler sozinho (M-256).
let sideStockSku='',sideStockHistory=null,sideStockBusy=false;
// O kit cujo "Abrir componente" abriu a peça mostrada ('' = aberta pelo número da lista).
let sideStockFromKit='';
// M-300: cada leitura dos lançamentos do painel tem número; a de um pedido mais velho que chega depois de
// uma mais nova não volta o velho.
let sideStockAsked=0,sideStockApplied=0;
// `inPlace` (M-300): a rota leve trouxe este produto — troca só o quadro da direita (a lista, o foco, a
// rolagem, os menus e as janelas ficam como estão).
const sideStockGet=sku=>fetch(`/api/erp-local/stock-movements?sku=${encodeURIComponent(sku)}&depot=`);
async function loadSideStock(inPlace=false){
 const sku=sideStockSku,product=sku&&state?.products?.find(p=>p.sku===sku);
 if(!product||product.kind==='kit')return;
 const asked=++sideStockAsked;
 const response=await sideStockGet(sku);
 const data=await response.json();
 // M-255: o quadro fechou (ou foi para outro produto) antes da resposta: ela não vale mais, nem a recusa.
 if(sku!==sideStockSku||asked<sideStockApplied)return;
 if(!response.ok)throw new Error(data.message||'Não foi possível ler os lançamentos.');
 sideStockApplied=asked;
 sideStockHistory={...data,sku};
 provReading(sku,sideStockHistory);
 if(page==='products'&&!editingProduct&&productsView==='products'){if(inPlace)sideStockPaint();else sideStockRender();}
}
// Os lançamentos lidos de um código: os do quadro da lista ou, no cadastro, os do resumo da aba Envio (M-369).
const sideHistOf=sku=>editingProduct?resumoHist(sku):sideStockHistory?.sku===sku?sideStockHistory:null;
function openSideStock(sku){
 if(sideStockSku!==sku){sideStockSku=sku;sideStockHistory=null;}
 sideStockListAt=sideStockListKey();
 sideStockRender();sideStockMostra();
 // Sem resposta (rede): o aviso só se este produto ainda está no quadro.
 loadSideStock().catch(error=>{if(sideStockSku===sku)message(error.message,true);});
}
function sideStockClose(){sideStockSku='';sideStockHistory=null;sideStockFromKit='';p2KitTagAberta='';}
// M-255: abrir, trocar e fechar redesenham a tela sem mexer na rolagem — a da página e a da lista para o
// lado (a moldura da lista nasce de novo e voltaria ao começo). Página, busca, filtros e caixas marcadas
// moram fora do desenho e não mudam.
function sideStockRender(){
 const frame=document.querySelector('.product-list .p2-list-frame'),left=frame?frame.scrollLeft:0,x=window.scrollX,y=window.scrollY;
 render();
 const again=document.querySelector('.product-list .p2-list-frame');if(again&&left)again.scrollLeft=left;
 if(window.scrollX!==x||window.scrollY!==y)window.scrollTo(x,y);
}
// M-363: o quadro aberto estreita a lista e as últimas tags podem sair da vista: a moldura rola só até a célula
// clicada caber inteira (o contorno e o lugar do 2º clique).
function sideStockMostra(){
 const frame=document.querySelector('.product-list .p2-list-frame'),cell=frame?.querySelector('td.is-open');if(!cell)return;
 const c=cell.getBoundingClientRect(),left=frame.getBoundingClientRect().left+frame.clientLeft,right=left+frame.clientWidth;
 if(c.right>right)frame.scrollLeft+=Math.ceil(c.right-right);else if(c.left<left)frame.scrollLeft-=Math.ceil(left-c.left);
}
// M-300: só o quadro da direita é refeito (a rota leve, a confirmação do lançamento). A lista não é
// redesenhada; o botão do quadro que tinha o foco o recebe de volta, e a rolagem do quadro fica.
const SIDE_FOCUS=['data-stock-include','data-stock-saida','data-stock-transfer','data-stock-manutencao','data-stock-side','data-open-order'];
function sideStockPaint(){
 if(page!=='products'||editingProduct||productsView!=='products')return;
 const aside=document.querySelector('.product-list .p2-split > .p2-side');if(!aside)return;
 const html=sideStockPanel(p2PaginaCodigos());
 if(!html){sideStockRender();return;}
 sideStockTroca(aside,html);
}
function sideStockTroca(aside,html){
 const box=document.createElement('div');box.innerHTML=html;const next=box.firstElementChild;if(!next)return;
 const frame=aside.querySelector('.p2-frame'),top=frame?frame.scrollTop:0,el=document.activeElement;
 const attr=el&&aside.contains(el)?SIDE_FOCUS.find(a=>el.hasAttribute(a)):null,focus=attr?`[${attr}="${String(el.getAttribute(attr)).replace(/["\\]/g,'\\$&')}"]`:'';
 aside.replaceWith(next);
 const again=next.querySelector('.p2-frame');if(again&&top)again.scrollTop=top;
 if(focus)next.querySelector(focus)?.focus();
}
// O que decide as linhas da página: a busca, a página e os filtros (os da barra e os do Layout).
const sideStockListKey=()=>JSON.stringify([catalogQuery,catalogOffset,Object.entries(catalogUnchecked).map(([k,off])=>[k,[...off].sort()]),p2LayoutVersion]);
let sideStockListAt='';
// Chamado no começo de cada desenho da lista Produtos (p2RulesEnsure). Desligada a Tabela de estoque e
// com produto aberto: sem a coluna Estoque, fecha; mudou a busca, a página ou um filtro desde a última
// conferência e a linha do produto não está na página, fecha. O Atualizar e a releitura não mudam nada
// disso, então não fecham, mesmo que a linha saia da página (ex.: o filtro Estoque depois de lançar).
function sideStockSync(){
 if(!sideStockSku||p2SideTableOn())return;
 // M-371: ou a coluna da tag dele (na peça aberta pelo kit, a do kit).
 if(!p2ColumnShown('stock')||p2TagSumiu(sideStockFromKit||sideStockSku)){sideStockClose();return;}
 const key=sideStockListKey();if(key===sideStockListAt)return;
 sideStockListAt=key;
 if(!p2PaginaDe(p2Linhas()).some(l=>l.todos.includes(sideStockSku)))sideStockClose(); // M-363: a linha do número dele
}
// A caixinha do Layout: ligar mantém o que está aberto (sem produto, o quadro vazio aparece); desligar
// fecha na hora.
function sideStockTableChanged(on){
 p2SideTableSet(on);
 if(!on)sideStockClose();
 sideStockRender();
}
const sideSum=(rows,key)=>!rows.length||rows.some(b=>b[key]===null||b[key]===undefined)?null:rows.reduce((n,b)=>n+Number(b[key]),0);
// Os números do antigo painel "Informações": entradas e saídas dos lançamentos; saldo físico de todos
// os depósitos; reservado e disponível do saldo copiado (sem ele, os do ERP).
function sideTotalsOf(product,h){
 const copy=h?.bling;
 return {entries:h?h.entries:null,exits:h?h.exits:null,physical:sideSum(product.balances||[],'physical'),
  reserved:copy?copy.reserved:sideSum((product.balances||[]).filter(b=>b.in_total!==false),'reserved'),
  available:copy?copy.available:productAvailable(product)};
}
// M-300: com lançamento provisório, os números do 1º clique ± as quantidades lançadas (o Reservado não muda).
function sideTotals(product){
 const g=provGroup(product.sku);
 if(!g)return sideTotalsOf(product,sideHistOf(product.sku));
 const t=sideTotalsOf(g.product,provHist(g,product.sku)),d=provDelta(product.sku),plus=(v,n)=>v===null||v===undefined?null:Number(v)+n;
 return {entries:plus(t.entries,d.in),exits:plus(t.exits,d.out),physical:plus(t.physical,d.net),reserved:t.reserved,available:plus(t.available,d.net)};
}
const sideReason=reason=>/bling/i.test(String(reason||''))?'Ajuste automático':String(reason||'');
// Lançamentos como o Bling lista (25/11/2026): só o que mexe no físico (a reserva fica no quadro
// Reservado), uma linha por pedido, com o número da venda (o "V" vermelho e 310306) que abre o pedido,
// na hora em que a venda saiu (a mesma do Bling; a cópia vê o saldo uns minutos depois). O que não
// achou pedido segue numa linha só, como "Ajuste automático".
// M-233 (02/12/2026): a transferência ligada ao lançamento (transferencias, ao lado de orders, M-232)
// vira uma linha com a observação dela ("cd --> sp"), como texto, sem "V" nem link, na hora em que o
// lado foi lançado. No mesmo lançamento: as transferências, depois as vendas e o resto, com a mesma
// soma. Sem transferencias na resposta, tudo como antes.
// M-254 (02/12/2026): a entrada ou saída manual ligada ao lançamento (manuais, M-253: tipo, numero,
// quantidade, observacao, quem, lancada_em) vira uma linha na hora em que foi lançada, em Entrada ou
// Saída pelo tipo, com "quem · observacao" (só o que houver) como texto. Ordem no mesmo lançamento:
// transferências, manuais, vendas e o resto, com a mesma soma. Sem manuais na resposta, como antes.
const manualNote=x=>[x.quem,x.observacao].map(v=>String(v??'').trim()).filter(Boolean).join(' · ');
// M-540 (06/12/2026, pedido do dono: "Cada nascer/sair grava linha … visível no Histórico do produto"): com a
// reserva pelos pedidos ligada no ERP, cada linha dela (`reserva` e `pedido`, só nas linhas da reserva pelos
// pedidos) entra aqui com Entrada e Saída "—": o Físico não muda. A Observação tem o "V" do pedido e o motivo
// com a quantidade, "Reserva pedido 312854 (+1)" ou "Reserva pedido 312854 saiu: Em aberto → Em andamento
// (−1)"; a da correção que zera o Reservado parado vem sem pedido. A reserva do Espelho do Bling (sem
// `reserva`) continua fora, como antes, e os totais Entradas e Saídas continuam só pelo Físico.
// M-1019 (Prévia 178, 17/12/2026): com o pedido na linha, o número sai do texto na hora de mostrar (o botão do pedido, ao lado,
// já o mostra, com o símbolo da plataforma): "Reserva pedido N" → "Reserva" e "Reserva pedido N saiu: …" → "Reserva saiu: …".
// Nada é regravado; a reserva solta, a que zera, a que desfaz e os outros textos ficam como estão.
function reserveMotivo(m){
 const texto=String(m.reason||'').trim(),n=String(m.pedido??'').trim(),inicio=`Reserva pedido ${n}`;
 if(!n)return texto;
 if(texto===inicio)return 'Reserva';
 return texto.startsWith(`${inicio} saiu:`)?`Reserva${texto.slice(inicio.length)}`:texto;
}
const reserveNote=m=>{const r=Number(m.reserva);return `${reserveMotivo(m)} (${r>0?'+':'−'}${qty(Math.abs(r))})`;};
function stockLines(items){
 const out=[];
 for(const m of items||[]){
  const delta=Number(m.physical_delta);
  if(!delta){if(Number(m.reserva))out.push({...m,physical_delta:'0',order:'',transfer:'',pedido:String(m.pedido??''),reservaLinha:true});continue;}
  let left=Math.abs(delta);
  for(const t of m.transferencias||[]){const q=Math.min(left,Number(t.quantidade)||0);if(q<=0)continue;out.push({...m,physical_delta:String(Math.sign(delta)*q),order:'',transfer:String(t.observacao||''),created_at:t.lancada_em||m.created_at});left-=q;}
  // O tipo diz a coluna; um manual do outro sentido não cabe neste lançamento (a soma ficaria outra).
  for(const x of m.manuais||[]){const sign=x.tipo==='entrada'?1:x.tipo==='saida'?-1:0,q=Math.min(left,Number(x.quantidade)||0);if(sign!==Math.sign(delta)||q<=0)continue;out.push({...m,physical_delta:String(sign*q),order:'',transfer:'',manual:manualNote(x),created_at:x.lancada_em||m.created_at});left-=q;}
  for(const o of m.orders||[]){const q=Math.min(left,Number(o.quantity)||0);if(q<=0)continue;out.push({...m,physical_delta:String(Math.sign(delta)*q),order:String(o.number),transfer:'',created_at:o.shipped_at||m.created_at});left-=q;}
  if(left>0)out.push({...m,physical_delta:String(Math.sign(delta)*left),order:'',transfer:''});
 }
 return out.sort((a,b)=>(Date.parse(b.created_at)||0)-(Date.parse(a.created_at)||0));
}
// M-1018 (Prévia 178, 17/12/2026): o símbolo da plataforma (o da coluna Plataforma da Pedidos: pvPlataformaMarca, pedidos2.js;
// sem símbolo próprio, a bolinha cinza com a inicial) + o número do pedido NA PLATAFORMA (info.numero_loja, o que o servidor
// manda). Sem o número, sem a Pedidos carregada ou sem plataforma conhecida: '' e quem chama fica com o "V" + nº do Bling.
function pedidoMarca(info){
 const numero=String(info?.numero_loja??'').trim();
 if(!numero||typeof pvPlataformaMarca!=='function')return '';
 const marca=pvPlataformaMarca({channel:info.canal,plataforma:info.plataforma});
 return marca?`${marca}${esc(numero)}`:'';
}
// O pedido que abre a venda. M-1018: com `info` (canal e numero_loja), o símbolo + o número na plataforma; o clique continua
// pelo nº do Bling (data-open-order, openSaleByNumber). Sem `info`, ou sem número na plataforma, como sempre: "V" + nº.
function orderLink(n,info){
 const marca=pedidoMarca(info);
 if(marca){const numero=String(info.numero_loja).trim();return `<button type="button" class="order-link" data-open-order="${esc(n)}" title="Abrir o pedido ${esc(numero)}" aria-label="Pedido de venda ${esc(numero)}">${marca}</button>`;}
 return `<button type="button" class="order-link" data-open-order="${esc(n)}" title="Abrir o pedido ${esc(n)}" aria-label="Pedido de venda ${esc(n)}"><span class="v-badge" aria-hidden="true">V</span>${esc(n)}</button>`;
}
// As vendas que seguram o Reservado agora, ao lado dele (cada uma abre o pedido). M-1019: `mapa` = o `pedidos` da resposta
// (nº do Bling → canal e número na plataforma): o símbolo + o número; fora dele, o "V" + nº.
function heldOrders(list,mapa){return (list||[]).map(o=>`<span class="held-item">${orderLink(o.number,mapa?.[o.number])}${Number(o.quantity)>1?`<small>×${qty(o.quantity)}</small>`:''}</span>`).join('');}
// Abre o pedido: dentro do DaVinci, em Pedidos 2 (o DaVinci troca de tela, components/ErpTelas.vue);
// no ERP aberto sozinho, na tela Pedidos › Lidos das contas.
async function openSaleByNumber(number){
 for(let i=0;i<100&&!state;i++)await new Promise(r=>setTimeout(r,100));
 if(erpNivel!=='completo')return; // M-258: quem só tem a Movimentação não abre venda
 // M-693: a busca pelo número é a da subaba Pedidos (M-792: pvSubabaPedidos, pedidos2.js; a porta da tela abre no Gerente).
 // M-1047 (17/12/2026, Prévia 185): a caixa Buscar mostra o nº NA PLATAFORMA da venda achada (o fetch segue pelo
 // nº de hoje, a chave); vazia enquanto lê; venda não achada ou balcão: o nº de hoje. Se algo falha depois, a caixa
 // nunca fica vazia: fica o nº já posto (o da plataforma, se a venda foi achada) ou o de hoje.
 page='orders';salesView='store';if(typeof pvSubabaPedidos==='function')pvSubabaPedidos();storeSalesQuery='';storeSalesOffset=0;storeSituation=null;storeSaleDetail=null;storeSales=null;render();
 try{
  const r=await fetch(`/api/erp-local/store-sales?q=${encodeURIComponent(number)}&offset=0&limit=50`),reply=await r.json();
  const sale=(reply.items||[]).find(s=>String(s.bling_number)===String(number));
  storeSalesQuery=String(sale?.number||number);
  if(sale){const d=await fetch(`/api/erp-local/store-sales/detail?channel=${encodeURIComponent(sale.channel)}&store=${encodeURIComponent(sale.store_id)}&number=${encodeURIComponent(sale.number)}`),detail=await d.json();if(d.ok)storeSaleDetail=detail;else storeSales=reply;}
  else storeSales=reply;
  render();window.scrollTo(0,0);
 }catch{if(!storeSalesQuery)storeSalesQuery=String(number);try{render();}catch(_){}message('Pedido indisponível.',true);}
}
document.addEventListener('click',e=>{
 const link=e.target.closest('[data-open-order]');if(!link)return;e.preventDefault();
 const number=link.dataset.openOrder;
 if(document.body.classList.contains('embedded')&&window.parent!==window){window.parent.postMessage({tipo:'erp-abrir-pedido',numero:number},location.origin);return;}
 openSaleByNumber(number);
});
// Pedidos 2 (DaVinci) pede para abrir um pedido nesta tela.
window.addEventListener('message',e=>{if(e.origin!==location.origin||e.data?.tipo!=='erp-abrir-pedido')return;openSaleByNumber(String(e.data.numero||''));});
// Destinos do Transferir: simples (sem componentes), ativos, mesma base e tag diferente. O servidor
// confere de novo (mesma_numeracao). Sem nenhum, o botão fica desligado ("Não há outro lote").
const transferReceives=p=>p.kind==='simple'&&!hasComposition(p)&&productStatusOf(p)==='active';
// M-463: a tag do lote é a do fim do código; sem ela, a do campo Tag de envio (z0218 é o lote .dv de z0218.sp), se
// outro código do número não ocupa a tag (com z0218.dv na lista, z0218 fica sem tag e pode ser juntado a ele).
function transferTagGravada(sku){
 const code=String(sku).trim().toLowerCase(),tag=numeroTagGravada(code),dono=tag&&produtosPorNumero().porCodigo.get(code)?.tags[tag]?.sku;
 return dono&&String(dono).trim().toLowerCase()===code?tag:'';
}
const transferTag=sku=>skuTag(sku)||transferTagGravada(sku);
function transferTargets(origin){
 const base=skuBase(origin.sku),tag=transferTag(origin.sku);
 return state.products.filter(p=>p.sku!==origin.sku&&transferReceives(p)&&skuBase(p.sku)===base&&transferTag(p.sku)!==tag).sort((a,b)=>a.sku.localeCompare(b.sku,'pt-BR'));
}
// M-233 (02/12/2026): a janela escolhe a TAG de destino. As tags da lista Tag de envio (Cadastros ›
// Produtos) em A–Z, menos a do produto, cada uma com o código que o servidor monta (codigo_com_tag: a
// numeração como está + a tag; a001.cd + .sp = a001.sp) e o produto da lista com esse código: o lote
// que pode receber (o mesmo de transferTargets), o que existe mas não pode (inativo, kit, excluído) ou
// nenhum. O servidor confere tudo de novo (M-232). Na tag do campo do código sem tag, vale ele (M-463).
// M-1024 (17/12/2026): na tag do geral da mala, do eletro e do z (numeroGeral: a do campo, senão a .cd), vale o
// código sem tag (no z2845.sp, a .cd é o z2845), que vai só como `destino` (nunca z2845.cd).
function transferTagOptions(origin){
 const code=String(origin.sku).trim(),geral=numeroGeral(produtosPorNumero().porCodigo.get(code.toLowerCase())),doGeral=!!geral&&geral.sku.toLowerCase()===code.toLowerCase();
 // M-742: a mala e o eletro sem tag no código moram no .cd (numeroLer, sem o campo): ele não é destino deles.
 const own=transferTag(origin.sku)||(doGeral?geral.tag:numeroLer(origin.sku,numeroCategoria(origin),numeroTags(),{}).tag),escrita=skuTag(origin.sku),stem=escrita?code.slice(0,-escrita.length):code,gravada=transferTagGravada(stem);
 const sameCode=sku=>state.products.filter(p=>String(p.sku).trim().toLowerCase()===sku.toLowerCase());
 return catalogListOf('tags_envio').filter(t=>String(t).trim().toLowerCase()!==own).map(tag=>{
  const fim=String(tag).trim().toLowerCase(),sku=stem+fim,same=sameCode(geral&&fim===geral.tag?geral.sku:fim===gravada?stem:sku);
  // M-742: o armazém que o número ainda não abriu é destino (o lançamento abre e recebe).
  return {tag,sku:same[0]?.sku||sku,target:same.find(transferReceives)||null,exists:same.length>0,abre:!same.length&&transferAbre(origin,fim)};
 });
}
// M-742 (10/12/2026): o Transferir abre o armazém de destino que o produto ainda não tem (numeroAbreArmazem: só o
// Simples ativo, com o Estoque fora da ponte do Bling). M-1024 (17/12/2026): também a mala, o eletro e o z, menos
// na tag do geral deles.
function transferAbre(origin,tag){
 const grupo=produtosPorNumero().porCodigo.get(String(origin.sku).trim().toLowerCase());
 return !!grupo&&!!numeroAbreArmazem(grupo,tag,{transferir:true});
}
// M-1024: a tag do lote para o par "cd --> sp": a do código (transferTag) ou, no código sem tag da mala, do eletro
// e do z, a tag do geral (numeroGeral).
function transferTagDe(sku){
 const tag=transferTag(sku);if(tag)return tag;
 const code=String(sku).trim().toLowerCase(),geral=numeroGeral(produtosPorNumero().porCodigo.get(code));
 return geral&&geral.sku.toLowerCase()===code?geral.tag:'';
}
// O par de tags sem o ponto (".cd" e ".sp" → "cd --> sp") e a observação que o servidor grava com ele
// (M-232): vazia = o par; já começa com o par = como veio; outro texto = "par · texto".
const transferTagName=t=>String(t||'').trim().toLowerCase().replace(/^\.+/,'');
const transferPar=(from,to)=>transferTagName(from)&&transferTagName(to)?`${transferTagName(from)} --> ${transferTagName(to)}`:'';
function transferNote(text,par){
 const t=String(text||'').trim();
 return !par?t:!t?par:t.toLowerCase().startsWith(par)?t:`${par} · ${t}`;
}
// M-254: Entrada (a janela do Incluir de antes) e Saída na cor do tema, depois o Transferir. No kit os
// três ficam desligados, cada um com a sua dica. M-1024: o Transferir liga com um lote que recebe ou um armazém que
// abre (a mala, o eletro e o z também).
function sideStockButtons(product){
 const kit=hasComposition(product),targets=kit?[]:transferTargets(product);
 // M-742: o Simples sem armazém no código (fora mala e eletro) não recebe Entrada no número: é no 0 do armazém.
 const semArmazem=!kit&&product.kind==='simple'&&estoqueProprio()&&!transferTag(product.sku)&&!numeroSemArmazem(product);
 const include=kit?'Kit não tem estoque próprio: inclua nas peças':semArmazem?'Escolha o armazém: lance no 0 dele.':'';
 const exit=kit?'Kit não tem estoque próprio: dê saída nas peças':'';
 const transfer=kit?'Kit não tem estoque próprio: transfira as peças':targets.length||transferTagOptions(product).some(o=>o.target||o.abre)?'':'Não há outro lote deste produto';
 // A dica fica também no invólucro: botão desligado não mostra o balão em todo navegador.
 const button=(cls,attr,label,tip)=>`<span class="p2-side-tip"${tip?` title="${esc(tip)}"`:''}><button type="button" class="p2-side-button${cls}" ${attr} ${tip?`disabled title="${esc(tip)}"`:''}>${label}</button></span>`;
 return `<span class="p2-side-actions">${button(' is-primary','data-stock-include','Entrada',include)}${button(' is-primary','data-stock-saida','Saída',exit)}${button('','data-stock-transfer','Transferir',transfer)}${estoqueProprio()?button('','data-stock-manutencao','Manutenção',kit?'Kit não tem estoque próprio: mande as peças':''):''}</span>`;
}
// `shown`: os códigos das linhas que a lista mostra agora (a página, depois da busca e dos filtros).
// Sem a lista (ou fora dela) não há linha azul-clara para dizer qual é o produto: o código aparece.
// M-369: `sku` e `fromKit` são os do quadro da lista; o resumo da aba Envio manda os dele.
// 12/12/2026: `kitTag` = a tag da célula do kit que abriu o quadro (a da lista; o resumo manda ''): o "Abrir
// componente" da peça sem tag no código abre a peça daquele armazém (numeroKitPeca, product-number.js); sem a tag da
// célula, a do código do kit. A peça que não está no cadastro fica sem botão (antes, o clique sumia com o quadro).
function sideStockPanel(shown,sku=sideStockSku,fromKit=sideStockFromKit,kitTag=p2KitTagAberta){
 const product=sku&&state.products.find(p=>p.sku===sku);
 // M-255: desligada a Tabela de estoque, sem produto não há quadro (nem o espaço dele).
 if(!product)return p2SideTableOn()?'<aside class="p2-side" aria-label="Estoque do produto"><div class="p2-frame p2-side-empty">Clique no estoque de um produto para ver os lançamentos</div></aside>':'';
 const code=fromKit||!(shown||[]).includes(product.sku)?`<span class="p2-side-code" title="${esc(product.sku)}">${esc(product.sku)}</span>`:'';
 const title=`<tr class="p2-row-head"><th colspan="6"><div class="p2-side-title">${code}${sideStockButtons(product)}</div></th></tr>`;
 // M-354: a 1ª célula diz de qual Tag de envio é o resumo (product-number.js), no kit também.
 const fact=(k,v)=>`<td class="p2-fact"><div class="p2-fact-box"><span title="${k}">${k}</span><strong>${v}</strong></div></td>`;
 const cols=`<colgroup>${'<col>'.repeat(6)}</colgroup>`,tag=fact('Tag de envio',esc(numeroTagDoProduto(product)));
 if(product.kind==='kit'){
  const t=kitTag||numeroLer(product.sku,numeroCategoria(product)).tag;
  const parts=(product.components||[]).map(c=>{
   const peca=numeroKitPeca(c.sku,t),ha=state.products.some(p=>p.sku===peca.sku),dica=peca.sku!==c.sku?` title="Abrir ${esc(peca.sku)}"`:'';
   const abre=texto=>`<button type="button" class="p2-link" data-stock-side="${esc(peca.sku)}"${dica}>${texto}</button>`;
   return `<tr><td>${ha?abre(esc(c.sku)):esc(c.sku)}</td><td class="p2-num">${qty(c.quantity)}</td><td class="p2-num">${ha?abre('Abrir componente'):`<span title="${esc(peca.esperado)} não está no cadastro">—</span>`}</td></tr>`;
  }).join('');
  return `<aside class="p2-side" aria-label="Estoque do produto"><div class="p2-frame"><table class="p2-grid p2-facts">${cols}<tbody>${title}<tr class="p2-row">${tag}<td colspan="5" class="p2-note">A movimentação ocorre nas peças da composição.</td></tr></tbody></table><table class="p2-grid p2-moves p2-parts"><colgroup><col><col class="p2-col-qty"><col class="p2-col-open"></colgroup><thead><tr><th>Componente</th><th class="p2-num">Por kit</th><th class="p2-num"></th></tr></thead><tbody>${parts||empty(3,'Kit sem componentes.')}</tbody></table></div></aside>`;
 }
 // M-300: com lançamento provisório, os lançamentos do 1º clique e, no topo, a linha de cada lançamento ok.
 const g=provGroup(product.sku),t=sideTotals(product),h=g?provHist(g,product.sku):sideHistOf(product.sku);
 // O número nunca é cortado: se o quadro ficar estreito, quem encurta (com reticências) é o rótulo.
 const facts=[['Entradas',t.entries],['Saídas',t.exits],['Saldo atual',t.physical],['Reservado',t.reserved],['Disponível',t.available]].map(([k,v])=>fact(k,h||!['Entradas','Saídas'].includes(k)?qty(v):'…')).join('');
 const held=h?.reserving?.length?`<tr class="p2-held-row"><td colspan="6" class="p2-held"><div class="held-list"><span class="p2-held-label">Reservado em</span>${heldOrders(h.reserving,h.pedidos)}</div></td></tr>`:'';
 // A Observação numa linha só: o texto inteiro fica na dica (a venda tem a dela, no botão).
 const lines=[...(g?provLines(product.sku):[]),...(h?stockLines(h.items):[])];
 // M-540: a linha da reserva pelos pedidos leva o "V" do pedido antes do motivo (com a quantidade). M-1019: com o pedido no
 // `pedidos` da resposta, o símbolo da plataforma + o número nela (orderLink); fora dele, o "V" + nº.
 const info=n=>h?.pedidos?.[n];
 const obs=(m,note)=>m.reservaLinha?`${m.pedido?`${orderLink(m.pedido,info(m.pedido))} `:''}${esc(note)}`:m.order?orderLink(m.order,info(m.order)):esc(note);
 const moves=lines.map(m=>{const delta=Number(m.physical_delta),note=m.reservaLinha?reserveNote(m):m.order?'':m.transfer||m.manual||sideReason(m.reason);return `<tr${m.provisorio?' data-provisorio':''}${m.reservaLinha?' data-reserva':''}><td>${esc(when(m.created_at).replace(',',''))}</td><td class="p2-num">${delta>0?qty(delta):'—'}</td><td class="p2-num">${delta<0?qty(-delta):'—'}</td><td class="p2-obs"${note?` title="${esc(note)}"`:''}>${obs(m,note)}</td></tr>`;}).join('')||empty(4,h?'Nenhum lançamento para este produto.':'Carregando os lançamentos…');
 return `<aside class="p2-side" aria-label="Estoque do produto"><div class="p2-frame"><table class="p2-grid p2-facts">${cols}<tbody>${title}<tr class="p2-row">${tag}${facts}</tr>${held}</tbody></table><table class="p2-grid p2-moves"><colgroup><col class="p2-col-date"><col class="p2-col-qty"><col class="p2-col-qty"><col></colgroup><thead><tr><th>Data</th><th class="p2-num">Entrada</th><th class="p2-num">Saída</th><th>Observação</th></tr></thead><tbody>${moves}</tbody></table></div></aside>`;
}

// Gravações no DaVinci (e o preço em massa no ERP): a Idempotency-Key vale para UM envio. Ela só é
// reaproveitada quando a pessoa repete o MESMO envio, na MESMA janela (ou menu) aberta, logo depois
// de ficar sem resposta (rede, 5xx): o servidor devolve o que já fez e nada é lançado duas vezes.
// Fechou a janela, abriu outra ou passaram 10 minutos: chave nova — um envio igual feito de
// propósito depois é outro lançamento. Com resposta (2xx ou recusa definitiva) a chave é
// descartada; "ainda rodando" (409 em_andamento) e "chave já usada com outros dados" a mantêm,
// para a repetição receber o resultado do primeiro envio (e não virar um envio novo).
const actionKeyStore='erp-davinci-pending',actionKeyTtl=10*60*1000;
const actionUncertain='Pode ter sido gravado: repita o MESMO envio para conferir (nada é lançado duas vezes).';
function actionKeys(){
 let keys={};try{keys=JSON.parse(sessionStorage.getItem(actionKeyStore)||'{}')||{};}catch(_){}
 const now=Date.now();
 // A validade só vale para a chave cuja janela/menu já não está aberto (F5, outra aba): enquanto a
 // janela está aberta e diz "repita o MESMO envio", a repetição sai com a mesma chave, sem prazo.
 const open=new Set([...document.querySelectorAll('[data-idem-scope]')].map(e=>e.dataset.idemScope));
 for(const [signature,entry] of Object.entries(keys)){const age=now-Number(entry?.at);if(typeof entry?.key!=='string'||!entry.scope||!open.has(entry.scope)&&!(age>=0&&age<actionKeyTtl))delete keys[signature];}
 return keys;
}
function actionKeysSave(keys){try{sessionStorage.setItem(actionKeyStore,JSON.stringify(keys));}catch(_){}}
// crypto.randomUUID só existe em página segura (https); fora dela (http de teste), o mesmo formato.
const actionUuid=()=>crypto.randomUUID?crypto.randomUUID():'10000000-1000-4000-8000-100000000000'.replace(/[018]/g,c=>(c^crypto.getRandomValues(new Uint8Array(1))[0]&15>>c/4).toString(16));
// `scope` = a janela/menu aberto (data-idem-scope). Sem ela, a chave nunca é reaproveitada.
function actionKey(signature,scope){
 if(!scope)return actionUuid();
 const keys=actionKeys(),old=keys[signature],entry=old&&old.scope===scope?old:{key:actionUuid(),at:Date.now(),scope};
 keys[signature]=entry;actionKeysSave(keys);return entry.key;
}
function actionKeyPending(signature,scope){const entry=scope&&actionKeys()[signature];return !!entry&&entry.scope===scope;}
function actionKeyDone(signature){const keys=actionKeys();delete keys[signature];actionKeysSave(keys);}
function actionKeysDrop(scope){if(!scope)return;const keys=actionKeys();for(const [s,e] of Object.entries(keys))if(e.scope===scope)delete keys[s];actionKeysSave(keys);}
// Ao abrir uma janela nova: some a chave de toda janela que já não está aberta.
function actionKeysPrune(){
 const alive=new Set([...document.querySelectorAll('[data-idem-scope]')].map(e=>e.dataset.idemScope)),keys=actionKeys();
 for(const [s,e] of Object.entries(keys))if(!alive.has(e.scope))delete keys[s];actionKeysSave(keys);
}
// A chave fica: 5xx/sem resposta, 408/429 (nada foi feito ainda), e 409 "ainda rodando" ou "chave
// já usada com outros dados" (a mensagem do servidor avisa; fechar a janela dá chave nova).
const actionKeyKeeps=(status,code)=>status>=500||status===408||status===429||status===409&&['em_andamento','idempotency_conflito','idempotency_conflict'].includes(code);
function actionError(text,uncertain){const error=new Error(text);error.uncertain=!!uncertain;return error;}
const davinciSignature=(url,body)=>JSON.stringify(['davinci',url,body]);
function davinciErrorText(data,status,idempotent){
 const d=data?.detail;
 if(typeof d==='string'&&d)return d;
 if(d&&typeof d.message==='string'&&d.message)return d.message;
 const lines=(d?.linhas||[]).flatMap(l=>l.erros||[]);if(lines.length)return lines.join(' ');
 if(typeof data?.message==='string'&&data.message)return data.message;
 if(Array.isArray(d))return 'Confira os campos: '+d.map(x=>x.msg).filter(Boolean).join('; ');
 if(status===403)return 'Só administrador pode fazer isso.';
 if(status>=500)return idempotent?actionUncertain:'O DaVinci não respondeu agora. Tente de novo.';
 return 'O DaVinci não aceitou agora. Tente de novo.';
}
// `keepKey` (Copiar produto, M-231 item 5): toda repetição do MESMO envio nesta janela leva a mesma
// chave, qualquer que seja a recusa (a cópia que parou continua de onde parou); só a resposta 2xx a
// descarta. Fechar a janela, ou mudar o produto ou a tag, dá chave nova.
// `meta` (M-300): recebe a hora da resposta (o cabeçalho Date), a Data da linha provisória sem lancada_em.
// 03/12/2026 — Estoque sem a ponte do Bling (pedido do dono: "qualquer alteração de tag, informação,
// qualquer no produto em Estoque fica só aqui e não se aplica ao Bling"; "nenhuma leitura"). Com
// state.consulta.stock_bridge === false (ERP_ESTOQUE_PONTE=0 no servidor, estoque_proprio.py), Entrada,
// Saída, Transferir e Trocar a tag gravam só no ERP: cada rota do DaVinci abaixo tem a
// sua gêmea no ERP, com a mesma resposta, então as janelas não mudam. A chave do envio continua a da
// rota de sempre (quem a calcula antes de enviar não precisa saber da troca); vai junto a lista de tags
// que a tela tem (o ERP não guarda a do DaVinci). Sem a marca (ou com a ponte ligada), tudo como antes.
// M-742 (10/12/2026): o Copiar produto saiu daqui. O Incluir › Novo produto NÃO entra: /api/produtos-incluir é
// sempre a rota do DaVinci, que confere os obrigatórios, grava o cadastro de lá e ela mesma chama o ERP (nunca o
// Bling).
const ESTOQUE_NO_ERP={'/api/estoque/entradas':'/api/erp-local/estoque/entradas','/api/estoque/saidas':'/api/erp-local/estoque/saidas','/api/estoque/transferencias':'/api/erp-local/estoque/transferencias','/api/estoque/transferencias/conferir':'/api/erp-local/estoque/transferencias/conferir','/api/produtos/trocar-tag':'/api/erp-local/estoque/trocar-tag','/api/produtos/trocar-tag/previa':'/api/erp-local/estoque/trocar-tag/previa'};
function estoqueProprio(){return state?.consulta?.stock_bridge===false;}
function estoqueNoErp(url){return estoqueProprio()?ESTOQUE_NO_ERP[url]||'':'';}
async function davinciPost(url,body,{idempotent=false,scope='',keepKey=false,meta=null}={}){
 const signature=davinciSignature(url,body),headers={'Content-Type':'application/json',Accept:'application/json'};
 if(idempotent)headers['Idempotency-Key']=actionKey(signature,scope);
 const own=estoqueNoErp(url);
 if(own)headers['X-ERP-Local']='1';
 let response;
 try{response=await fetch(own||url,{method:'POST',credentials:'same-origin',headers,body:JSON.stringify(own?{...body,tags:typeof catalogListOf==='function'?catalogListOf('tags_envio'):[]}:body)});}
 catch(_){throw actionError(idempotent?actionUncertain:'Sem resposta do DaVinci. Tente de novo.',idempotent);}
 if(meta)try{meta.date=response.headers?.get?.('Date')||'';}catch(_){meta.date='';}
 let data=null;try{data=await response.json();}catch(_){}
 if(idempotent&&(keepKey?response.ok:!actionKeyKeeps(response.status,data?.detail?.code??data?.code)))actionKeyDone(signature);
 if(!response.ok){const text=davinciErrorText(data,response.status,idempotent);throw actionError(text,text===actionUncertain);}
 return data||{};
}
function sideDialogError(form,text){const box=form.querySelector('.p2-dialog-error');box.textContent=text;box.hidden=false;}
// Enquanto envia: todos os botões desligados (Cancelar também), o ESC não fecha (o `cancel` da janela
// confere data-busy) e o botão diz o que está acontecendo.
function sideDialogBusy(form,on,label='Lançando…'){
 const dialog=form.closest('dialog');if(dialog)dialog.dataset.busy=on?'1':'';
 form.querySelectorAll('button').forEach(b=>{b.disabled=on;});
 const go=form.querySelector('.form-footer button:not([type=button])');if(!go)return;
 if(on){if(go.dataset.label===undefined)go.dataset.label=go.textContent;go.textContent=label;}
 else if(go.dataset.label!==undefined){go.textContent=go.dataset.label;delete go.dataset.label;}
}
// Depois de lançar: a mensagem do lançamento, e o state de novo (o refresh relê também os lançamentos
// do painel aberto). Se a releitura falhar, a mensagem continua a do lançamento — nunca vira erro.
async function afterStockWrite(text,error=false){
 resumoEsquecer();message(text,error);
 try{await refresh();}catch(_){message(`${text} A lista atualiza em seguida.`,error);}
}
// Recusa ou falta de resposta: na janela; se a janela sumiu durante o envio (o navegador fecha no
// 2º ESC mesmo assim), na faixa de aviso — e sem pedir para repetir, porque a janela nova terá outra chave.
function sideStockFailed(form,error){
 if(form.isConnected){sideDialogError(form,error.message);sideDialogBusy(form,false);return;}
 message(error.uncertain?'Pode ter sido gravado (a janela foi fechada durante o envio): confira os lançamentos antes de lançar de novo.':error.message,true);
 refresh().catch(()=>{});
}
// Quantidade inteira, maior que zero (e até `max`, quando houver).
function sideQuantity(form,max){
 const raw=String(new FormData(form).get('quantidade')||'').trim(),n=Number(raw);
 if(!/^\d+$/.test(raw)||n<1||n>100000)return [null,'Informe uma quantidade inteira maior que zero.'];
 if(max!==null&&max!==undefined&&n>Number(max))return [null,`A quantidade passa do disponível (${qty(max)}).`];
 return [n,''];
}

// M-43 — Incluir: entrada no Bling pela rota nova do DaVinci; o administrador não digita custo.
// M-254: a mesma janela, agora do botão Entrada: "Entrada de estoque", o código e o saldo atual (sem o
// nome) e "Lançar entrada".
// M-300: a linha "código · saldo atual" vem ao vivo (o fisico do GET /api/estoque/disponivel).
// M-742 (10/12/2026): o 0 do armazém não aberto abre esta janela para o código do armazém (dg200.ci), com o
// produto da linha {sku, kind:'simple', balances:[], abre:true}: "saldo atual 0" sem perguntar (o código ainda não
// existe lá) e, lançada, a lista é relida inteira (o armazém aberto passa a ter o código dele).
function openIncludeDialog(product){
 openProductDialog('p2-include-dialog','Entrada de estoque',`<form id="p2-include-form" class="p2-dialog-form" data-sku="${esc(product.sku)}"${product.abre?' data-abre="1"':''}><p class="p2-dialog-info">${esc(product.sku)} · saldo atual …</p><label>Quantidade<input name="quantidade" type="number" min="1" max="100000" step="1" inputmode="numeric" required></label><label>Observação<input name="observacao" maxlength="500" placeholder="ex.: entrada de mercadoria"></label><p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer"><button type="button" class="secondary" data-dialog-close>Cancelar</button><button>Lançar entrada</button></div></form>`);
 const form=document.getElementById('p2-include-form');form?.querySelector('[name=quantidade]')?.focus();
 provQuemPedir();if(form)dialogLive(form,'entrada');
}
// M-254 — Saída: a janela igual à da Entrada. Só o servidor confere o saldo ("Só há N disponíveis." vem
// dele): a tela não barra antes. M-300: o disponível vem ao vivo (o mesmo com que a Saída aceita ou recusa).
function openExitDialog(product){
 openProductDialog('p2-saida-dialog','Saída de estoque',`<form id="p2-saida-form" class="p2-dialog-form" data-sku="${esc(product.sku)}"><p class="p2-dialog-info">${esc(product.sku)} · disponível …</p><label>Quantidade<input name="quantidade" type="number" min="1" max="100000" step="1" inputmode="numeric" required></label><label>Observação<input name="observacao" maxlength="500" placeholder="ex.: perda, avaria, uso interno"></label><p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer"><button type="button" class="secondary" data-dialog-close>Cancelar</button><button>Lançar saída</button></div></form>`);
 const form=document.getElementById('p2-saida-form');form?.querySelector('[name=quantidade]')?.focus();
 provQuemPedir();if(form)dialogLive(form,'saida');
}
// 16/12/2026 (Eduardo): a peça do estoque que vai para o conserto. Sai do Estoque e entra em Pedidos › Manutenção sem
// pedido, num envio só (POST /api/pedidos-venda/manutencao/do-estoque). O disponível ao vivo é o da Saída.
function openManutencaoDialog(product){
 openProductDialog('p2-manutencao-dialog','Mandar para a manutenção',`<form id="p2-manutencao-form" class="p2-dialog-form" data-sku="${esc(product.sku)}"><p class="p2-dialog-info">${esc(product.sku)} · disponível …</p><label>Quantidade<input name="quantidade" type="number" min="1" max="100" step="1" inputmode="numeric" value="1" required></label><label>Defeito<input name="observacao" maxlength="300" placeholder="ex.: rodinha quebrada"></label><p>A peça sai do estoque e aparece em Pedidos › Manutenção. Quando voltar do conserto, finalize por lá.</p><p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer"><button type="button" class="secondary" data-dialog-close>Cancelar</button><button>Mandar</button></div></form>`);
 const form=document.getElementById('p2-manutencao-form');form?.querySelector('[name=observacao]')?.focus();
 if(form)dialogLive(form,'saida');
}
async function submitManutencao(form){
 if(sideStockBusy){sideStockWait(form);return;}
 const [quantidade,problem]=sideQuantity(form,null);if(problem){sideDialogError(form,problem);return;}
 const observacao=String(new FormData(form).get('observacao')||'').trim()||null,dialog=form.closest('dialog');
 sideStockBusy=true;sideDialogBusy(form,true,'Mandando…');
 try{
  const r=await davinciPost('/api/pedidos-venda/manutencao/do-estoque',{sku:form.dataset.sku,quantidade,observacao},{idempotent:true,scope:dialog?.dataset.idemScope});
  dialog?.remove();
  await afterStockWrite(r.texto||'A peça está em Pedidos › Manutenção.');
 }catch(error){sideStockFailed(form,error.uncertain?actionError(exitUncertain,true):error);if(!error.uncertain&&form.isConnected)dialogLive(form,'saida');}
 finally{sideStockBusy=false;}
}
// M-300 item 6: ao abrir (e depois de uma recusa), GET /api/estoque/disponivel?sku= — "disponível N" na
// Saída, "saldo atual N" (o fisico) na Entrada. Lendo: "…". Sem a rota, com erro ou passados 6 s: o número
// do painel. A resposta atrasada (ou de outra janela) não vale. Não toca no que foi digitado nem barra o envio.
const DIALOG_LIVE_MS=6000;
let dialogLiveSeq=0;
async function dialogLive(form,kind){
 const info=form.querySelector('.p2-dialog-info');if(!info)return;
 const sku=form.dataset.sku,seq=++dialogLiveSeq,label=kind==='saida'?'disponível':'saldo atual';
 if(form.dataset.abre){info.textContent=`${sku} · ${label} 0`;return;}
 info.textContent=`${sku} · ${label} …`;
 const data=await scGet(`${estoqueProprio()?'/api/erp-local/estoque/disponivel':'/api/estoque/disponivel'}?sku=${encodeURIComponent(sku)}`,DIALOG_LIVE_MS);
 if(seq!==dialogLiveSeq||!form.isConnected)return;
 const raw=data?.[kind==='saida'?'disponivel':'fisico'],n=raw===null||raw===undefined||raw===''||typeof raw==='boolean'?NaN:Number(raw);
 let shown=n;
 if(!Number.isFinite(n)){const p=state?.products?.find(x=>x.sku===sku),t=p?sideTotals(p):null;shown=kind==='saida'?t?.available:t?.physical;}
 info.textContent=`${sku} · ${label} ${qty(shown)}`;
}
// Um envio ainda rodando (a janela anterior foi fechada à força): a nova espera, e diz por quê.
const sideStockWait=form=>{sideDialogError(form,'Espere: o envio anterior ainda não terminou.');};
// M-300: Entrada e Saída com estado ok — a faixa do pedido ("Entrada lançada." / "Saída lançada."), sem
// reler o /state: a linha provisória mostra o lançamento na hora e a rota leve traz o resto. Os outros
// estados e as recusas como antes (recusa: a frase inteira na janela, e o disponível é lido de novo).
async function submitManual(form,tipo){
 if(sideStockBusy){sideStockWait(form);return;}
 const [quantidade,problem]=sideQuantity(form,null);if(problem){sideDialogError(form,problem);return;}
 const observacao=String(new FormData(form).get('observacao')||'').trim()||null,dialog=form.closest('dialog');
 const entrada=tipo==='entrada',url=entrada?'/api/estoque/entradas':'/api/estoque/saidas',body={sku:form.dataset.sku,quantidade,observacao},scope=dialog?.dataset.idemScope;
 sideStockBusy=true;sideDialogBusy(form,true,'Lançando…');
 const key=provClick(url,body,scope,tipo,{[body.sku]:entrada?quantidade:-quantidade}),meta={};
 try{
  const r=await davinciPost(url,body,{idempotent:true,scope,meta});
  dialog?.remove();
  if(r.estado==='ok'&&(form.dataset.abre||(r.abertos||[]).length)){provDropPaint(key);await afterStockWrite('Entrada lançada.');}
  else if(r.estado==='ok'){const quem=await provQuem();await stockLaunched(key,entrada?'Entrada lançada.':'Saída lançada.',{numero:r.numero,data:r.lancada_em||meta.date,nota:manualNote({quem,observacao})});}
  else{provDropPaint(key);await afterStockWrite(entrada?r.texto||'Entrada registrada. O DaVinci termina sozinho e avisa se precisar de alguém.':r.texto||exitTexts[r.estado]||exitTexts.pendente,entrada?r.estado==='falhou':['falhou','sem_confirmacao'].includes(r.estado));}
 }catch(error){
  provFailed(key,url,body,scope,form);
  sideStockFailed(form,!entrada&&error.uncertain?actionError(exitUncertain,true):error);
  if(!error.uncertain&&form.isConnected)dialogLive(form,tipo);
 }
 finally{provSending.delete(key);sideStockBusy=false;}
}
function submitInclude(form){return submitManual(form,'entrada');}
// M-254 — Saída: POST /api/estoque/saidas {sku, quantidade, observacao} com a Idempotency-Key da janela
// (como a Entrada). Com resposta, a janela fecha e a faixa diz o estado: ok, a frase da tela; os outros,
// o texto do servidor (falhou e sem_confirmacao como erro) — nada é reenviado. Recusa e falta de
// resposta ficam na janela; sem resposta, repetir o MESMO envio leva a mesma chave.
const exitUncertain='Não deu para confirmar. Tente de novo sem mudar nada: a saída não é lançada duas vezes.';
const exitTexts={pendente:'Saída registrada. O DaVinci termina sozinho e avisa se precisar de alguém.',enviando:'Saída registrada. O DaVinci termina sozinho e avisa se precisar de alguém.',falhou:'A saída não foi lançada.',sem_confirmacao:'Não deu para confirmar a saída. Confira o estoque antes de lançar de novo.'};
function submitExit(form){return submitManual(form,'saida');}

// M-44 — Transferir entre lotes do mesmo produto: a rota de transferência que já existe, com a regra
// nova (mesma numeração, tag diferente) conferida no servidor por `mesma_numeracao`.
// M-233 (02/12/2026): a janela pede a TAG de destino (a linha leva destino, o SKU como antes, e
// tag_destino). Ao abrir: "Escolha a tag", quantidade e observação vazias e o quadro escondido; nada é
// enviado antes do Transferir. Escolher a tag põe o par "cd --> sp" na observação vazia (trocar a tag
// troca só o par). O quadro "Vai ficar assim" mostra a observação que será gravada e o Saldo atual dos
// dois produtos antes → depois, só com tag e quantidade válida. As mensagens ficam na janela (sem o
// aviso do navegador: novalidate).
function transferTagOption(o){
 if(o.target)return `<option value="${esc(o.tag)}" data-destino="${esc(o.target.sku)}">${esc(o.tag)} (${esc(o.target.sku)} · saldo ${qty(stockShownAvailable(o.target))})</option>`;
 if(o.abre)return `<option value="${esc(o.tag)}" data-destino="${esc(o.sku)}" data-abre="1">${esc(o.tag)} (${esc(o.sku)} · saldo 0 · abre ao transferir)</option>`;
 return `<option value="${esc(o.tag)}" disabled>${esc(o.tag)} (${esc(o.sku)} não pode receber)</option>`;
}
function openTransferDialog(product){
 const t=sideTotals(product),tags=transferTagOptions(product);
 openProductDialog('p2-transfer-dialog','Transferir estoque',`<form id="p2-transfer-form" class="p2-dialog-form" novalidate data-sku="${esc(product.sku)}" data-available="${t.available??''}" data-par=""><div class="p2-dialog-fixed"><span>De</span><span class="p2-transfer-from"><strong>${esc(product.sku)}</strong> · disponível ${qty(t.available)}</span></div><label>Tag de destino<select name="tag_destino"><option value="">Escolha a tag</option>${tags.map(transferTagOption).join('')}</select></label><label>Quantidade<input name="quantidade" type="number" min="1" ${t.available>0?`max="${t.available}"`:''} step="1" inputmode="numeric" required></label><label>Observação<input name="observacao" maxlength="500" autocomplete="off"><small class="p2-transfer-note">A observação já vem preenchida com as duas tags; dá para acrescentar texto.</small></label><div class="p2-transfer-preview" data-transfer-preview hidden></div><p class="p2-dialog-info">Só administrador transfere.</p><p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer"><button type="button" class="secondary" data-dialog-close>Cancelar</button><button>Transferir</button></div></form>`);
 document.querySelector('#p2-transfer-form [name=tag_destino]')?.focus();
}
// A tag escolhida (só a que pode receber) e o SKU do lote dela.
function transferChosen(form){
 const select=form.querySelector('[name=tag_destino]'),option=select?.selectedOptions?.[0];
 return option&&select.value&&!option.disabled&&option.dataset.destino?{tag:select.value,destino:option.dataset.destino,abre:option.dataset.abre==='1'}:null;
}
const transferAvailable=form=>form.dataset.available===''?null:Number(form.dataset.available);
// Trocou a tag: a observação vazia vira o par; a que começa com o par da tag anterior troca só o par;
// outro texto fica como está (o servidor põe o par na frente). "Escolha a tag" não mexe em nada.
function transferTagChanged(form){
 const chosen=transferChosen(form),par=chosen&&transferPar(transferTagDe(form.dataset.sku),chosen.tag);if(!par)return;
 const field=form.querySelector('[name=observacao]'),text=field.value,rest=text.trimStart(),old=form.dataset.par||'';
 if(!text.trim())field.value=par;
 else if(old&&rest.toLowerCase().startsWith(old))field.value=par+rest.slice(old.length);
 form.dataset.par=par;
}
// M-300: o Saldo atual que a tela mostra (com a linha provisória, o do 1º clique ± o lançado).
const transferPhysical=sku=>stockShownPhysical(sku);
// O quadro "Vai ficar assim": muda enquanto a pessoa digita; sem tag ou sem quantidade válida, some.
function transferPreview(form){
 const box=form.querySelector('[data-transfer-preview]');if(!box)return;
 const chosen=transferChosen(form),[quantidade]=sideQuantity(form,transferAvailable(form));
 if(!chosen||!quantidade){box.hidden=true;box.innerHTML='';return;}
 const note=transferNote(form.querySelector('[name=observacao]').value,transferPar(transferTagDe(form.dataset.sku),chosen.tag));
 const row=(sku,what,before,sign)=>{
  const text=`${sku}: ${what} de ${qty(quantidade)}${note?` · ${note}`:''}`;
  return `<div class="p2-transfer-row"><span class="p2-transfer-what" title="${esc(text)}">${esc(sku)}: ${what} de <strong>${qty(quantidade)}</strong>${note?` · ${esc(note)}`:''}</span><span class="p2-transfer-balance">${qty(before)} → ${qty(before===null?null:before+sign*quantidade)}</span></div>`;
 };
 box.innerHTML=`<div class="p2-transfer-head"><strong>Vai ficar assim</strong><span>Saldo atual</span></div>${row(form.dataset.sku,'saída',transferPhysical(form.dataset.sku),-1)}${row(chosen.destino,'entrada',chosen.abre?0:transferPhysical(chosen.destino),1)}`;
 box.hidden=false;
}
// Com a ponte do Bling cortada o saldo muda na hora (é o do ERP): a frase não promete "alguns minutos".
function transferDone(){return estoqueProprio()?'Transferência lançada.':'Transferência lançada. Os saldos atualizam em alguns minutos.';}
async function submitTransfer(form){
 if(sideStockBusy){sideStockWait(form);return;}
 const chosen=transferChosen(form);if(!chosen){sideDialogError(form,'Escolha a tag de destino.');return;}
 const [quantidade,problem]=sideQuantity(form,transferAvailable(form));if(problem){sideDialogError(form,problem);return;}
 const f=new FormData(form),text=String(f.get('observacao')||'').trim(),par=transferPar(transferTagDe(form.dataset.sku),chosen.tag);
 // O limite do servidor (500 letras, já com o par na frente): a mesma recusa, sem ir até ele.
 if([...transferNote(text,par)].length>500){sideDialogError(form,'A observação pode ter até 500 letras.');return;}
 // M-463: o servidor só lê a tag do fim do código. Para o código sem tag vai só o destino (com a tag, ele procuraria
 // z0218.dv); e, se um dos dois não tem tag no código, a observação já sai com o par na frente.
 const tag_destino=skuTag(chosen.destino)?{tag_destino:chosen.tag}:{},observacao=(skuTag(form.dataset.sku)&&skuTag(chosen.destino)?text:transferNote(text,par))||null;
 const linhas=[{origem:form.dataset.sku,destino:chosen.destino,quantidade,...tag_destino}];
 const url='/api/estoque/transferencias',body={linhas,observacao,mesma_numeracao:true},dialog=form.closest('dialog'),scope=dialog?.dataset.idemScope;
 const signature=davinciSignature(url,body),repeat=actionKeyPending(signature,scope),meta={};
 sideStockBusy=true;sideDialogBusy(form,true,'Lançando…');
 // M-300: a base da linha provisória é a do 1º clique (antes da conferência). A chave do envio só nasce
 // depois da conferência (antes dela, a repetição seria confundida com a de um envio sem resposta).
 const skus={[form.dataset.sku]:-quantidade,[chosen.destino]:quantidade};
 let key=repeat?provClick(url,body,scope,'transfer',skus):provClick('','',scope,'transfer',skus);
 try{
  // Repetição depois de ficar sem resposta (a chave deste mesmo envio ainda está guardada): o 1º envio
  // pode já ter baixado a origem, e a conferência recusaria pelo saldo. Vai direto com a mesma chave:
  // o servidor devolve a transferência original (e, se ela não existir, confere o saldo sozinho).
  if(!repeat){
   const check=await davinciPost('/api/estoque/transferencias/conferir',{linhas,mesma_numeracao:true});
   const errors=(check.linhas||[]).flatMap(l=>l.erros||[]);
   if(errors.length){provDropPaint(key);sideStockFailed(form,actionError(errors.join(' '),false));return;}
   // A janela foi fechada durante a conferência: nada foi lançado, e não lança.
   if(!form.isConnected){provDropPaint(key);message('A janela foi fechada antes de lançar: nada foi transferido.',true);return;}
   if(key&&scope){const real=actionKey(signature,scope);provSending.delete(key);provRekey(key,real);key=real;provSending.add(key);}
  }
  const r=await davinciPost(url,body,{idempotent:true,scope,meta});
  dialog?.remove();
  // M-300 item 1: só com os dois lados lançados (saída da origem e entrada no destino) a linha aparece:
  // a origem diminui, o destino aumenta, a Observação é a da transferência ("cd --> sp", sem nome).
  const line=(r.linhas||[]).find(l=>String(l.origem||'').toLowerCase()===form.dataset.sku.toLowerCase())||(r.linhas||[])[0];
  // M-742: o destino que abriu agora ainda não está na lista: ela é relida inteira (afterStockWrite).
  if(!chosen.abre&&r.estado==='ok'&&line?.saida_status==='ok'&&line?.entrada_status==='ok')await stockLaunched(key,transferDone(),{numero:Number.isInteger(r.numero)?`T${r.numero}`:'',data:meta.date,nota:String(r.observacao??'').trim()||transferNote(text,par)});
  else if(['ok','andamento'].includes(r.estado)){provDropPaint(key);await afterStockWrite(transferDone());}
  else{provDropPaint(key);await afterStockWrite((r.linhas||[]).map(l=>l.texto).filter(Boolean).join(' ')||'Confira a transferência em Controle de Estoque.',true);}
 }catch(error){provFailed(key,url,body,scope,form);sideStockFailed(form,error);}
 finally{provSending.delete(key);sideStockBusy=false;}
}
document.addEventListener('click',e=>{
 const open=e.target.closest('[data-stock-side]');
 // M-254: o "Abrir componente" (e o código da peça) do kit, no próprio painel, guarda de que kit veio.
 // M-255: desligada a Tabela de estoque, o número da lista do produto que o quadro mostra fecha tudo (o
 // quadro, a linha azul-clara e o contorno); outro número troca (com a peça aberta pelo kit, o número do
 // kit volta a ele).
 if(open){
  const inSide=!!open.closest('.p2-side'),sku=open.dataset.stockSide;
  if(open.closest('#p2-resumo')){resumoMostrar(sku,resumo.sku);return;} // M-369: no próprio resumo, sem sair do cadastro
  // 12/12/2026: a célula do kit diz a tag dela (o mesmo código pode estar em mais de uma): outra tag do mesmo kit troca
  // o contorno, a mesma fecha. Dentro do quadro só há as peças do kit: a peça aberta por ele não leva a tag (o número
  // dela na lista fecha no 1º clique, M-255).
  const kitTag=inSide?'':open.closest('[data-kit-tag]')?.dataset.kitTag||'';
  if(!inSide&&sku===sideStockSku&&!p2SideTableOn()&&kitTag===p2KitTagAberta){sideStockClose();sideStockRender();return;}
  p2KitTagAberta=kitTag;sideStockFromKit=inSide?sideStockSku:'';openSideStock(sku);return;
 }
 // M-742: o 0 do armazém não aberto (lista e aba Envio do cadastro) abre a Entrada nele.
 const abrir=e.target.closest('[data-stock-abrir]');
 if(abrir){openIncludeDialog({sku:abrir.dataset.stockAbrir,kind:'simple',balances:[],abre:true});return;}
 const button=e.target.closest('[data-stock-include],[data-stock-saida],[data-stock-transfer],[data-stock-manutencao]');
 if(!button||button.disabled)return;
 const sku=button.closest('#p2-resumo')?resumo.sku:sideStockSku,product=sku&&state?.products?.find(p=>p.sku===sku);if(!product)return;
 if(button.matches('[data-stock-include]'))openIncludeDialog(product);
 else if(button.matches('[data-stock-saida]'))openExitDialog(product);
 else if(button.matches('[data-stock-manutencao]'))openManutencaoDialog(product);
 else openTransferDialog(product);
});
// M-233: a tag, a quantidade e a observação redesenham o quadro (nada é enviado).
document.addEventListener('change',e=>{
 const form=e.target.closest?.('#p2-transfer-form');if(!form)return;
 if(e.target.matches('[name=tag_destino]'))transferTagChanged(form);
 transferPreview(form);
});
document.addEventListener('input',e=>{const form=e.target.closest?.('#p2-transfer-form');if(form&&!e.target.matches('[name=tag_destino]'))transferPreview(form);});
document.addEventListener('submit',e=>{
 const id=e.target.getAttribute('id');
 if(id==='p2-include-form'){e.preventDefault();submitInclude(e.target);}
 if(id==='p2-saida-form'){e.preventDefault();submitExit(e.target);}
 if(id==='p2-manutencao-form'){e.preventDefault();submitManutencao(e.target);}
 if(id==='p2-transfer-form'){e.preventDefault();submitTransfer(e.target);}
});

// ═══ M-300 (02/12/2026): o lançamento na hora e os números que acompanham sozinhos ═══════════════════
//
// ─── A linha provisória ─────────────────────────────────────────────────────────────────────────────
// Saída, Entrada ou Transferir com estado ok: na hora, o Estoque da lista e, no painel do produto,
// Entradas ou Saídas, Saldo atual, Disponível e, no topo, a linha do lançamento como a definitiva (Data =
// lancada_em, sem ela o Date da resposta; Observação "quem · observação" — a da transferência, sem nome).
// Ela é só desta tela (lista, painel e janelas; nunca o Excel nem os filtros), uma por Idempotency-Key, e
// fica na sessão do navegador (o F5 não a perde). Desde o 1º clique de envio, os números e as linhas do
// produto ficam os daquele momento (± o lançado): o /state e a rota leve guardam o novo, mas não mexem no
// que se vê, até o /stock-movements?sku= (depois do ok e a cada 10 s) trazer o número da resposta ("S2" em
// manuais; "T7" em transferencias). Sem número: um lançamento por envio que a tela não tinha no clique, do
// mesmo sentido, quantidade ≥, criado desde 1 min antes da Data. Duas seguidas no mesmo produto: a base da
// 1ª, somadas, saem juntas (e nunca enquanto alguma ainda está indo ao servidor). Confirmado, lista e
// painel passam juntos para o que o ERP tem — depois de uma leitura de saldo (rota leve ou /state) pedida
// depois da resposta que confirmou, para nunca voltar o número velho. Sem confirmação, cada linha some 10
// min depois do 1º clique (o número dela fica na base até o grupo do produto sair: nunca 54 de novo).
// Outro estado, recusa ou janela fechada sem resposta: nada muda.
const PROV_STORE='erp.produtos2.provisorios',PROV_TTL=10*60*1000,PROV_EVERY=10000,PROV_SEM_NUMERO=60000;
// entries[chave] = {key, scope, tipo ('entrada'|'saida'|'transfer'), at (1º clique), estado ('enviando'|'ok'),
//   numero, data, nota, skus {sku: ± quantidade}, feito {sku: true}};
// groups[sku] = {at, product {sku, kind, balances} e hist (o painel) do 1º clique, ids (os lançamentos que a
//   tela tinha), folded (o que já saiu da vista e fica na base), release (a confirmação esperando o saldo)}.
let prov={entries:{},groups:{}};
const provReadAt={},provSending=new Set();
// A ordem em que as coisas acontecem nesta tela (pedidos e respostas): "pedida depois desta resposta" sem
// depender do relógio.
let stockOrdem=0;
const stockAgora=()=>++stockOrdem;
const provClone=v=>v===undefined?null:JSON.parse(JSON.stringify(v));
function provSave(){try{sessionStorage.setItem(PROV_STORE,JSON.stringify(prov));}catch(_){}}
function provFeito(e,sku){(e.feito||(e.feito={}))[sku]=true;}
const provHas=(e,sku)=>!!e&&!!e.skus&&Object.prototype.hasOwnProperty.call(e.skus,sku);
const provLive=sku=>Object.values(prov.entries).filter(e=>provHas(e,sku)&&!e.feito?.[sku]);
function provGroup(sku){const g=sku?prov.groups[sku]:null;return g&&provLive(sku).length?g:null;}
// Some da vista o que passou de 10 min (e o grupo que ficou sem lançamento); devolve os SKUs que mudaram.
function provClean(now=Date.now()){
 const changed=new Set();
 // Ainda indo, sem envio rodando e sem a janela dele (Cancelar, ESC, outra janela): sai.
 for(const [k,e] of Object.entries(prov.entries))if(e&&e.estado!=='ok'&&!provSending.has(k)&&e.scope&&typeof document!=='undefined'&&!document.querySelector(`[data-idem-scope="${String(e.scope).replace(/["\\]/g,'\\$&')}"]`))for(const s of Object.keys(e.skus||{}))provFeito(e,s);
 for(const [sku,g] of Object.entries(prov.groups)){
  const live=provLive(sku);
  if(!g||!live.length){delete prov.groups[sku];changed.add(sku);continue;}
  const old=live.filter(e=>!(now-Number(e.at)<PROV_TTL));if(!old.length)continue;
  changed.add(sku);
  if(old.length===live.length){for(const e of live)provFeito(e,sku);delete prov.groups[sku];continue;}
  for(const e of old){
   if(e.estado==='ok'){const q=Number(e.skus[sku])||0,f=g.folded||(g.folded={net:0,in:0,out:0});f.net+=q;if(q>0)f.in+=q;else f.out-=q;}
   provFeito(e,sku);
  }
 }
 for(const [k,e] of Object.entries(prov.entries))if(!e||!e.skus||Object.keys(e.skus).every(s=>e.feito?.[s]||!prov.groups[s]))delete prov.entries[k];
 return [...changed];
}
// F5: volta o que estava ok e ainda vale; o que ainda ia ao servidor perdeu a resposta e sai. A confirmação
// que esperava o saldo confere de novo.
(function provLoad(){
 try{const s=JSON.parse(sessionStorage.getItem(PROV_STORE)||'null');if(s&&typeof s==='object'&&s.entries&&typeof s.entries==='object'&&s.groups&&typeof s.groups==='object')prov={entries:s.entries,groups:s.groups};}catch(_){}
 for(const [k,e] of Object.entries(prov.entries))if(!e||e.estado!=='ok')delete prov.entries[k];
 for(const g of Object.values(prov.groups))if(g)g.release=null;
 provClean();provSave();
})();
// O que a tela soma à base do 1º clique: os lançamentos ok à vista e os que já saíram da vista.
function provDelta(sku){
 const f=prov.groups[sku]?.folded,d={net:Number(f?.net)||0,in:Number(f?.in)||0,out:Number(f?.out)||0};
 for(const e of provLive(sku))if(e.estado==='ok'){const q=Number(e.skus[sku])||0;d.net+=q;if(q>0)d.in+=q;else d.out-=q;}
 return d;
}
const provItemId=m=>m?.id!==undefined&&m?.id!==null?`#${m.id}`:JSON.stringify([m?.created_at,m?.physical_delta,m?.reserved_delta,m?.depot,m?.reason]);
// O 1º clique: o produto (do state) e o painel dele, como estão, de cada SKU que ainda não tem grupo.
function provBase(skus){
 const out={},now=Date.now();
 for(const sku of skus){
  if(provGroup(sku))continue;
  const p=state?.products?.find(x=>x.sku===sku);if(!p)continue;
  const h=sideHistOf(sku);
  out[sku]={at:now,product:{sku:p.sku,kind:p.kind,balances:provClone(p.balances||[])},hist:h?provClone(h):null,ids:h?(h.items||[]).map(provItemId):null,folded:{net:0,in:0,out:0},release:null};
 }
 return out;
}
function provStart(key,scope,tipo,skus,base){
 if(!key)return;
 if(!prov.entries[key]){
  for(const sku of Object.keys(skus)){const g=provGroup(sku);if(g)g.release=null;else if(base[sku])prov.groups[sku]=base[sku];}
  prov.entries[key]={key,scope:scope||'',tipo,at:Date.now(),estado:'enviando',numero:'',data:'',nota:'',skus,feito:{}};
 }
 provSave();
}
// A chave do envio (a mesma que o davinciPost vai usar) ou, antes da conferência do Transferir, uma de espera.
function provClick(url,body,scope,tipo,skus){
 if(!scope)return '';
 const key=url?actionKey(davinciSignature(url,body),scope):`tmp:${actionUuid()}`;
 provStart(key,scope,tipo,skus,provBase(Object.keys(skus)));provSending.add(key);return key;
}
function provRekey(from,to){
 const e=prov.entries[from];if(!e)return;delete prov.entries[from];
 if(!prov.entries[to]){e.key=to;prov.entries[to]=e;}
 provClean();provSave();
}
function provOk(key,{numero,data,nota}){
 const e=key?prov.entries[key]:null;if(!e||!Object.keys(e.skus).some(s=>prov.groups[s]&&!e.feito?.[s]))return false;
 const t=Date.parse(data||'');
 Object.assign(e,{estado:'ok',numero:String(numero??'').trim(),data:new Date(Number.isFinite(t)?t:Date.now()).toISOString(),nota:String(nota||'')});
 for(const s of Object.keys(e.skus))if(prov.groups[s])prov.groups[s].release=null;
 provSave();return true;
}
function provDrop(key){
 const e=key?prov.entries[key]:null;if(!e)return [];
 delete prov.entries[key];const skus=Object.keys(e.skus||{});provClean();provSave();return skus;
}
function provDropPaint(key){const skus=provDrop(key);if(skus.length)stockPaintSkus(skus);}
// Sem resposta: a linha só continua (indo) enquanto a mesma janela guarda a chave para repetir.
function provFailed(key,url,body,scope,form){
 if(!key)return;provSending.delete(key);
 if(!form.isConnected||String(key).startsWith('tmp:')||!actionKeyPending(davinciSignature(url,body),scope))provDropPaint(key);
}
// A janela fechou (Cancelar, ESC) sem resposta: o que ela ainda ia enviar sai.
document.addEventListener('close',e=>{
 const scope=e.target?.dataset?.idemScope;if(!scope)return;
 for(const [k,x] of Object.entries(prov.entries))if(x.scope===scope&&x.estado!=='ok'&&!provSending.has(k))provDropPaint(k);
},true);
// Quem lançou, pelo nome, como o ERP mostra depois de gravado (M-957; sem nome, "—", nunca o e-mail): pedido ao abrir a
// janela. O que o ERP grava continua a chave da pessoa.
let provQuemLido=null;
function provQuemPedir(){
 if(!provQuemLido)provQuemLido=(async()=>{
  try{const r=await fetch('/api/auth/me',{credentials:'same-origin',headers:{Accept:'application/json'}});const u=r.ok?await r.json():null;if(!u){provQuemLido=null;return '';}return String(u.name??'').trim()||'—';}
  catch(_){provQuemLido=null;return '';}
 })();
 return provQuemLido;
}
async function provQuem(){let timer;try{return await Promise.race([provQuemPedir(),new Promise(r=>{timer=setTimeout(()=>r(''),500);})]);}finally{clearTimeout(timer);}}
// O lançamento ok: a linha na hora (a faixa diz o estado), sem reler o /state, e a 1ª conferência já.
async function stockLaunched(key,text,info){
 if(!provOk(key,info)){await afterStockWrite(text);return;}
 message(text);
 const skus=Object.keys(prov.entries[key]?.skus||{});
 resumoEsquecer();
 if(editingProduct)stockPaintSkus(skus);else sideStockRender(); // M-369: no cadastro, só os números, no lugar
 for(const sku of skus)provRead(sku);
}
// A leitura dos lançamentos de um SKU traz o lançamento? (por número; sem ele, pela regra do pedido)
function provFound(e,sku,reading,g,used){
 const items=Array.isArray(reading?.items)?reading.items:[];
 if(e.numero)return items.some(m=>(e.tipo==='transfer'?m.transferencias:m.manuais)?.some?.(x=>String(x?.numero??'').trim()===e.numero));
 const q=Number(e.skus[sku])||0,since=(Date.parse(e.data)||Number(e.at))-PROV_SEM_NUMERO,had=new Set(g.ids||[]);
 for(const m of items){
  const id=provItemId(m),d=Number(m.physical_delta);
  if(used.has(id)||had.has(id)||Math.sign(d)!==Math.sign(q)||Math.abs(d)<Math.abs(q)||!((Date.parse(m.created_at)||0)>=since))continue;
  used.add(id);return true;
 }
 return false;
}
// Toda leitura do /stock-movements de um produto com linha provisória passa aqui. Confirmou todos os
// lançamentos dele (e nenhum ainda indo): espera uma leitura de saldo pedida depois desta resposta.
function provReading(sku,reading){
 const g=prov.groups[sku];if(!g||g.release)return;
 const live=provLive(sku);if(!live.length||live.some(e=>e.estado!=='ok'))return;
 const used=new Set();if(!live.every(e=>provFound(e,sku,reading,g,used)))return;
 g.release={ordem:stockAgora()};provSave();stockTickSoon();
}
const provWaitingState=()=>Object.values(prov.groups).some(g=>g?.release);
// Chegou uma leitura de saldo (a rota leve ou o /state) pedida na ordem `ordem`: o grupo confirmado antes
// do pedido dela sai, e a lista e o painel passam juntos para o que o ERP tem.
function provFresh(ordem,paint=true){
 const done=[];
 for(const [sku,g] of Object.entries(prov.groups)){
  if(!g?.release||!(g.release.ordem<ordem))continue;
  for(const e of provLive(sku))provFeito(e,sku);
  delete prov.groups[sku];done.push(sku);
 }
 if(!done.length)return;
 provClean();provSave();
 if(paint)stockPaintSkus(done);
}
// O painel do 1º clique; sem ele (o painel ainda não tinha lido), a leitura de agora sem o que entrou desde
// 1 min antes do clique (o lançamento aparece pela linha provisória) e sem o saldo copiado (os números
// ficam os do state do clique).
function provHist(g,sku){
 if(g.hist)return g.hist;
 const h=sideHistOf(sku);if(!h)return null;
 const cut=Number(g.at)-PROV_SEM_NUMERO,keep=[],gone=[];
 for(const m of h.items||[])((Date.parse(m.created_at)||0)>=cut?gone:keep).push(m);
 const pos=gone.reduce((n,m)=>n+Math.max(0,Number(m.physical_delta)||0),0),neg=gone.reduce((n,m)=>n+Math.max(0,-(Number(m.physical_delta)||0)),0);
 return {...h,items:keep,entries:String(Number(h.entries)-pos),exits:String(Number(h.exits)-neg),bling:null};
}
// As linhas provisórias do produto (as de estado ok ainda à vista), mais nova primeiro, no topo.
function provLines(sku){
 return provLive(sku).filter(e=>e.estado==='ok').map(e=>{const q=Number(e.skus[sku])||0;return {physical_delta:String(q),reserved_delta:'0',order:'',transfer:e.tipo==='transfer'?e.nota:'',manual:e.tipo==='transfer'?'':e.nota,reason:'',created_at:e.data,provisorio:e.key};})
  .sort((a,b)=>(Date.parse(b.created_at)||0)-(Date.parse(a.created_at)||0));
}
// O Estoque e o Saldo atual que a tela mostra (o Excel e os filtros usam os do state: productAvailable).
function stockShownAvailable(p){
 const g=p?provGroup(p.sku):null;if(!g)return productAvailable(p);
 const base=productAvailable(g.product);return base===null?null:base+provDelta(p.sku).net;
}
// M-366: os três números de um código como a tela mostra (o `saldoDe` de numeroSaldos).
function stockShownSaldo(p){
 const g=provGroup(p.sku),s=numeroSaldo(g?g.product:p),mais=v=>v===null?null:v+provDelta(p.sku).net;
 return g?{...s,estoque:mais(s.estoque),disponivel:mais(s.disponivel)}:s;
}
function stockShownPhysical(sku){
 const p=state?.products?.find(x=>x.sku===sku);if(!p)return null;
 const g=provGroup(sku),base=sideSum((g?g.product:p).balances||[],'physical');
 return g&&base!==null?base+provDelta(sku).net:base;
}
// A conferência: o /stock-movements do produto (o do painel aberto também troca o quadro no lugar).
function provRead(sku){
 provReadAt[sku]=Date.now();
 if(sku===resumo?.sku)resumoLer().catch(()=>{}); // M-369
 if(sku===sideStockSku)loadSideStock(true).catch(()=>{});
 if([resumo?.sku,sideStockSku].includes(sku))return;
 (async()=>{try{const r=await sideStockGet(sku);const d=await r.json();if(r.ok&&d)provReading(sku,{...d,sku});}catch(_){}})();
}
function provPoll(now){
 for(const [sku,g] of Object.entries(prov.groups)){
  if(!g||g.release)continue;
  const live=provLive(sku);if(!live.length||live.some(e=>e.estado!=='ok'))continue;
  if(now-(provReadAt[sku]||0)>=PROV_EVERY)provRead(sku);
 }
}
// Troca no lugar o Estoque da lista (e, com `panel`, o quadro da direita) destes SKUs, sem redesenhar.
function stockPaintSkus(skus,panel=true){
 if(!skus?.length||!state||page!=='products')return;
 if(editingProduct){envioPintar(skus);resumoMudou(panel);return;} // M-366: a aba Envio do cadastro
 if(productsView!=='products')return;
 const want=new Set(skus),by=new Map((state.products||[]).map(p=>[p.sku,p]));
 for(const b of document.querySelectorAll('.product-list .p2-split-list button.p2-stock[data-stock-side]')){
  if(b.closest('[data-kit-tag]'))continue; // o composto: abaixo, pelas peças
  const p=want.has(b.dataset.stockSide)?by.get(b.dataset.stockSide):null;if(!p)continue;
  const text=p2StockShown(p);if(b.textContent!==text)b.textContent=text;
 }
 // 12/12/2026, Eduardo: o número do composto em cada tag vem das peças daquele armazém (numeroKitSaldos): mudou
 // uma peça (ou o próprio kit), a célula do kit é refeita no lugar — o "—" vira número (e botão) e volta.
 const numeros=new Set(skus.map(s=>numeroDoCodigo(s))),kits=new Map();
 const kitDe=sku=>{
  if(kits.has(sku))return kits.get(sku);
  const p=by.get(sku),grupo=p&&p2Grupo(p),pecas=grupo?.kit&&numeroKitPecas(grupo);
  const tocou=!!grupo?.kit&&(grupo.codigos.some(c=>want.has(c.sku))||!!pecas&&pecas.some(x=>numeros.has(x.numero)));
  const k=tocou?{p,grupo,saldos:numeroKitSaldos(grupo,stockShownAvailable)}:null;kits.set(sku,k);return k;
 };
 for(const td of document.querySelectorAll('.product-list .p2-split-list td[data-kit-tag]')){
  const k=kitDe(td.dataset.kitDe);if(!k)continue;
  const html=p2KitConteudo(k.grupo,td.dataset.kitTag,k.saldos,k.p);if(td.innerHTML!==html)td.innerHTML=html;
  td.classList.toggle('is-open',p2KitAberta(td.querySelector('button')?.dataset.stockSide,td.dataset.kitTag));
 }
 // M-363: e o Total do número de cada um.
 for(const td of document.querySelectorAll('.product-list .p2-split-list [data-stock-total]')){
  const p=by.get(td.dataset.stockTotal),grupo=p&&p2Grupo(p);
  if(grupo?.kit){const k=kitDe(td.dataset.stockTotal);if(!k)continue;const text=p2KitTotal(k.saldos);if(td.textContent!==text)td.textContent=text;continue;}
  if(!grupo?.codigos.some(c=>want.has(c.sku)))continue;
  const text=p2StockTotal(grupo);if(td.textContent!==text)td.textContent=text;
 }
 // M-371: e o saldo das tags no Layout aberto.
 const tags=[...document.querySelectorAll('[data-layout-tag-saldo]')],soma=tags.length?p2TagSaldos():{};
 for(const s of tags){const text=qty(soma[s.dataset.layoutTagSaldo]);if(s.textContent!==text)s.textContent=text;}
 if(panel&&sideStockSku&&want.has(sideStockSku))sideStockPaint();
}

// ─── Os números que acompanham sozinhos (a rota leve do ERP, M-298) ────────────────────────────────
// Com a tela Estoque e a aba do navegador à vista (mesmo com campo em foco ou janela aberta): GET
// /api/erp-local/stock-changes?desde=<marca> a cada 5 s, uma por vez (até 10 s). Escondeu, para; voltou,
// na hora. A marca vem antes do /state (refresh do app.js, até 1 s). O que veio troca no lugar só o
// Estoque da lista e o "Estoque produto" da aba Anúncios (no painel, relê o /stock-movements; na
// Movimentação, a lista dela) e fica guardado no state — nada é redesenhado nem o /state é lido. A resposta
// pedida antes de um /state (ou de outra) e chegada depois não volta o velho nem muda a marca.
// recarregar:true: marca nova e um /state na regra de hoje (a do minuto: modo consulta, nada em foco,
// nenhuma janela), até 1 por minuto. 404 ou erro: sem aviso, a mesma marca, de novo em 60 s.
// O Estoque da aba Produto x Anúncio é a conta do ERP por linha e por conta de anúncio: com a aba à
// vista, ela relê a lista dela (até 1 vez a cada 15 s) e troca no lugar só esses números
// (produto-anuncio.js, pxaSaldoMudou).
const SC_EVERY=5000,SC_MAX=10000,SC_ERRO=60000,SC_ANTES=1000,SC_STATE=60000,SC_STATE_PRESO=30000;
let scMarca=null,scNext=0,scVoltaEm=0,scInFlight=0,scSeq=0,scEpoch=0,scStateBusy=0,scStateSince=0,scNeedState=false,scForcedAt=-Infinity,scWasVisible=false;
const scMarcaOk=v=>Number.isSafeInteger(v)&&v>=0;
// Uma leitura com prazo: passou dele, recusa ou resposta que não é JSON = null.
async function scGet(url,ms){
 let timer;
 const late=new Promise(r=>{timer=setTimeout(()=>r(null),ms);});
 const read=(async()=>{try{const r=await fetch(url,{credentials:'same-origin',headers:{Accept:'application/json'}});return r.ok?await r.json():null;}catch(_){return null;}})();
 try{return await Promise.race([read,late]);}finally{clearTimeout(timer);}
}
function scVisible(){
 if(!state||page!=='products'||document.hidden)return false;
 // Dentro do DaVinci, outra tela do menu esconde a moldura do Estoque (sem esconder a aba): ela fica sem tamanho.
 return !(document.body.classList.contains('embedded')&&window.innerWidth===0&&window.innerHeight===0);
}
// A regra do /state de cada minuto (app.js): modo consulta, aba à vista, nada rodando, cadastro sem mudança, campo
// sem foco, sem janela.
function stockStateRule(){
 if(!state?.consulta?.active||document.hidden||busy||p2Dirty())return false;
 const f=document.activeElement;if(f&&['INPUT','SELECT','TEXTAREA'].includes(f.tagName))return false;
 return !document.querySelector('[role=dialog],.occ-backdrop');
}
// Chamados pelo refresh() do app.js: a marca antes do /state (até 1 s) e, com o state na mão, ela vale. Só
// na tela Estoque (na 1ª leitura a página ainda é a do endereço, #products): a de Pedidos pede o state
// junto com a lista dela, sem esperar nada.
const stockNaTelaEstoque=()=>(state?page:decodeURIComponent(location.hash.slice(1)).split('/')[0]||page)==='products';
// Fora da tela Estoque a resposta é na hora (sem promessa): o /state sai no mesmo instante de antes.
function stockMarcaAntes(){
 scStateBusy++;scStateSince=Date.now();scEpoch++;
 if(!stockNaTelaEstoque())return {marca:null,pediu:false,ordem:stockAgora()};
 return scGet('/api/erp-local/stock-changes',SC_ANTES).then(data=>({marca:data&&scMarcaOk(data.marca)?data.marca:null,pediu:true,ordem:stockAgora()}));
}
function stockMarcaDepois(token,lido){
 scStateBusy=Math.max(0,scStateBusy-1);scEpoch++;
 if(!lido||!token)return;
 // O state é mais novo que qualquer marca de antes: com marca nova ou não, ele já tem tudo até ela.
 scNeedState=false;
 if(token.marca!==null){scMarca=token.marca;scNext=Date.now()+SC_EVERY;}
 else if(token.pediu)scVoltaEm=Date.now()+SC_ERRO;
 provFresh(token.ordem,false);
}
async function stockChangesPoll(){
 const seq=++scSeq,epoch=scEpoch,desde=scMarca,ordem=stockAgora();
 scInFlight=seq;scNext=Date.now()+SC_EVERY;
 const data=await scGet('/api/erp-local/stock-changes'+(desde===null?'':`?desde=${encodeURIComponent(desde)}`),SC_MAX);
 if(scInFlight===seq)scInFlight=0;
 if(seq!==scSeq||epoch!==scEpoch||!state)return;
 if(data&&data.recarregar===true&&desde!==null){scMarca=null;scNeedState=true;scNext=0;stockTickSoon();return;}
 if(!data||!scMarcaOk(data.marca)||!Array.isArray(data.itens)){scVoltaEm=Date.now()+SC_ERRO;return;}
 // Marca sem state (a 1ª falhou, ou recarregar): vale para as próximas; o state de depois dela vem na regra.
 if(desde===null){scMarca=data.marca;scNeedState=true;stockTickSoon();return;}
 if(data.marca<desde)return;
 scMarca=data.marca;
 stockChangesApply(data.itens);
 if(!scNeedState)provFresh(ordem);
 stockTickSoon();
}
function stockChangesApply(itens){
 const by=new Map((state?.products||[]).map(p=>[p.sku,p])),changed=[];
 for(const it of itens){
  const p=it&&typeof it.sku==='string'?by.get(it.sku):null;
  if(!p||!Array.isArray(it.balances))continue;
  p.balances=it.balances;changed.push(p);
 }
 if(!changed.length)return;
 const skus=changed.map(p=>p.sku);
 stockPaintSkus(skus,false);
 anuStockPaint(changed);
 if(sideStockSku&&skus.includes(sideStockSku))loadSideStock(true).catch(()=>{});
 if(typeof movSaldoMudou==='function')movSaldoMudou(skus);
 if(typeof pxaSaldoMudou==='function')pxaSaldoMudou(skus);
}
// Aba Anúncios: o "Estoque produto" é o número da lista de Produtos (productAvailable, o do state) do
// produto vinculado; troca no lugar só a célula, nas linhas lidas (a página). M-359 (03/12/2026): na lista por
// número, é a soma de todas as tags (anuNumberStock): muda quando muda qualquer código do número.
function anuStockPaint(products){
 if(typeof anuData==='undefined'||!Array.isArray(anuData?.rows))return;
 const by=new Map(products.map(p=>[String(p.sku).toLowerCase(),p])),numero=p=>p.kind==='service'?null:productAvailable(p),mudou=new Set();
 // O servidor casa o código sem olhar maiúscula; linha sem número (sem vínculo) fica como está.
 const troca=(campos,sku,chave)=>{const p=sku?by.get(String(sku).toLowerCase()):null;if(!p||campos.estoque_produto===null||campos.estoque_produto===undefined)return;const n=numero(p);if(anuNum(campos.estoque_produto)!==n){campos.estoque_produto=n;mudou.add(chave);}};
 const numeros=new Set(products.map(p=>numeroDoCodigo(p.sku)));
 for(const r of anuData.rows){
  if(r.produto_numero===undefined){troca(r,r.produto_sku,r.chave_id);continue;}
  if(numeros.has(anuWithOverlay(r).produto_numero))mudou.add(r.chave_id); // a soma se refaz a cada leitura da linha
 }
 // A linha mudada agora na tela (anuOverlay, M-163) tem o número dela por cima: troca também.
 for(const [chave,o] of anuOverlay)if(o?.campos&&Object.prototype.hasOwnProperty.call(o.campos,'estoque_produto'))troca(o.campos,o.campos.produto_sku??anuData.rows.find(r=>r.chave_id===chave)?.produto_sku,chave);
 if(!mudou.size||!anuOnTab())return;
 const table=document.querySelector('table.lst-grid:not(.pxa-grid)'),i=table?[...table.querySelectorAll('thead th')].findIndex(th=>th.dataset.column==='estoque_produto'):-1;if(i<0)return;
 for(const chave of mudou){
  const td=table.querySelector(`tr[data-lst-row="${anuSel(chave)}"]`)?.children[i],r=anuRowOf(chave);if(!td||!r)continue;
  const t=document.createElement('table');t.innerHTML=`<tbody><tr>${anuCell({key:'estoque_produto'},r)}</tr></tbody>`;const novo=t.querySelector('td');if(novo&&novo.outerHTML!==td.outerHTML)td.replaceWith(novo);
 }
}
function stockTick(){
 const now=Date.now(),visible=scVisible();
 const gone=provClean(now);if(gone.length){provSave();stockPaintSkus(gone);}
 if(!visible){scWasVisible=false;return;}
 if(!scWasVisible){scWasVisible=true;scNext=0;}
 provPoll(now);
 if(scInFlight||scStateBusy&&now-scStateSince<SC_STATE_PRESO)return;
 // recarregar, marca sem state, ou confirmação esperando saldo sem a rota leve: um /state na regra de hoje.
 if((scNeedState||scMarca===null&&provWaitingState())&&now-scForcedAt>=SC_STATE&&stockStateRule()){scForcedAt=now;refresh().catch(()=>{});return;}
 if(now<scNext||now<scVoltaEm)return;
 stockChangesPoll();
}
let scSoon=0;
function stockTickSoon(){if(!scSoon)scSoon=setTimeout(()=>{scSoon=0;stockTick();},0);}
setInterval(stockTick,1000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)stockTick();});
// A moldura do DaVinci voltou à vista (ganhou tamanho de novo).
window.addEventListener('resize',()=>stockTick());

// ═══ M-369 (03/12/2026): o resumo do estoque na aba Envio do cadastro ════════════════════════════════
// O mouse 0,25 s na linha de uma tag que o produto tem (data-envio-sku, o código exato dela) abre, à direita
// da tabela, o MESMO quadro da lista (sideStockPanel); ele fecha 0,22 s depois de o mouse sair dos dois (indo
// na direção dele, o tempo recomeça e outra linha no caminho não abre). Mora fora do formulário: nenhum
// redesenho o fecha nem ele redesenha o cadastro. Menu ou janela aberta, outra aba, produto ou tela: fecha.
// Lê só ao abrir: os lançamentos ficam guardados por código até um lançamento, o saldo do número mudar ou o
// cadastro fechar.
const RESUMO_ABRE=250,RESUMO_FECHA=220,RESUMO_VAO=16,RESUMO_LARGURA=400;
const RESUMO_BARRADO='dialog[open],[role=dialog],.occ-backdrop,.top-menu-popover:not([hidden])';
// {produto aberto, linha (o código da linha), sku (o mostrado: o da linha ou a peça do kit), box…}
let resumo=null,resumoLidos={},resumoDe='',resumoAbre=0,resumoFecha=0;
let resumoAlvo='',resumoXY='',resumoClica=false; // onde está o mouse: o código da linha, true = no resumo, '' = fora dos dois
const resumoMarca=sku=>{const p=state.products.find(p=>p.sku===sku),g=p&&p2Grupo(p);return g?JSON.stringify(numeroSaldos(g)):'';};
function resumoHist(sku){const h=resumoLidos[sku];return h&&(sku===resumo?.sku||h.marca===resumoMarca(sku))?h:null;}
function resumoEsquecer(){resumoLidos={};if(resumo)resumo.pedida=null;}
const resumoLinhas=()=>[...document.querySelectorAll('#product-edit-form tr[data-envio-sku]')];
function resumoAbrir(linha){
 clearTimeout(resumoAbre);if(resumo?.linha===linha)return;
 resumoFechar();
 const p=state.products.find(p=>p.sku===linha);if(!p||p.kind==='service')return; // o serviço não tem estoque, como na lista
 const aberto=resumo={produto:editingProduct,linha,vez:0,valeu:0,longe:0};
 if(!resumoLinhas().some(tr=>tr.dataset.envioSku===linha)||!resumoVale()){resumo=null;resumoAlvo='';return;}
 resumo.box=document.createElement('div');resumo.box.id='p2-resumo';document.body.append(resumo.box);
 resumoMostrar(linha);resumoLugar(true);
 const passo=()=>{if(resumo!==aberto)return;if(resumoVale()){resumoLugar();window.requestAnimationFrame?.(passo);}else resumoFechar();};
 window.requestAnimationFrame?.(passo);
}
// `kit`: o kit cujo "Abrir componente" abriu a peça (o código dela aparece, como na lista).
function resumoMostrar(sku,kit=''){
 if(!state.products.some(p=>p.sku===sku))return;
 const aberto=resumo,lido=resumoHist(sku);if(!lido)delete resumoLidos[sku];
 Object.assign(resumo,{sku,kit,pedida:resumoMarca(sku)});resumoPintar();
 if(!lido)resumoLer().catch(error=>{if(resumo===aberto&&aberto.sku===sku)message(error.message,true);});
}
async function resumoLer(){
 const aberto=resumo,{sku}=aberto,marca=aberto.pedida=resumoMarca(sku),vez=++aberto.vez;
 if(state.products.find(p=>p.sku===sku)?.kind==='kit')return;
 const response=await sideStockGet(sku),data=await response.json();
 // Fechou, trocou de código ou já chegou uma leitura mais nova: esta não vale mais.
 if(resumo!==aberto||aberto.sku!==sku||vez<aberto.valeu)return;
 if(!response.ok)throw new Error(data.message||'Não foi possível ler os lançamentos.');
 aberto.valeu=vez;resumoLidos[sku]={...data,sku,marca};provReading(sku,resumoLidos[sku]);resumoMudou();
}
function resumoPintar(){
 const html=sideStockPanel([resumo.linha],resumo.sku,resumo.kit,''),aside=resumo.box.firstElementChild; // '': a tag do kit (não a da lista)
 if(aside)sideStockTroca(aside,html);else resumo.box.innerHTML=html;
}
// O saldo mudou: relê o que está aberto; até a leitura chegar, fica o que se vê (`pintar` = já mostra, como o da lista).
function resumoMudou(pintar=true){
 if(!resumo)return;
 if(pintar)resumoPintar();
 if(resumo.pedida!==resumoMarca(resumo.sku))resumoLer().catch(()=>{});
}
function resumoFechar(){
 clearTimeout(resumoFecha);if(!resumo)return;
 resumo.box?.remove();resumo=null;for(const tr of resumoLinhas())tr.classList.remove('is-open');
}
// Com a tela se abrindo de novo ("Abrindo…") não há tabela: espera por ela.
const resumoVale=()=>page==='products'&&editingProduct===resumo.produto&&productEditTab==='shipping'&&!document.querySelector(RESUMO_BARRADO)
 &&(!document.getElementById('product-edit-form')||resumoLinhas().some(tr=>tr.dataset.envioSku===resumo.linha));
// À direita da tabela, com o topo no dela; sem espaço, embaixo: se nascer fora da vista, a tela anda até caberem os
// 240px dele (menos com o mouse na Prioridade: o clique erraria a célula). Acompanha a tabela quadro a quadro.
function resumoLugar(abriu=false){
 for(const tr of resumoLinhas())tr.classList.toggle('is-open',tr.dataset.envioSku===resumo.linha);
 const t=document.querySelector('#product-edit-form .p2-envio-moldura')?.getBoundingClientRect();if(!t)return;
 const cabe=t.right+RESUMO_VAO+RESUMO_LARGURA<=document.documentElement.clientWidth,top=cabe?t.top:t.bottom+RESUMO_VAO;
 const css=`left:${(cabe?t.right+RESUMO_VAO:t.left)+window.scrollX}px;top:${top+window.scrollY}px;width:${cabe?RESUMO_LARGURA:Math.min(RESUMO_LARGURA,t.width)}px;--p2-resumo-alto:${Math.max(240,window.innerHeight-top-12)}px`;
 if(css!==resumo.css)resumo.box.style.cssText=resumo.css=css;
 const falta=top+240+12-window.innerHeight;if(abriu&&!cabe&&!resumoClica&&falta>0)window.scrollBy({top:falta,behavior:'smooth'});
}
// Depois de cada desenho da tela (render, app.js).
function resumoDesenho(){
 const de=page==='products'?editingProduct:'';if(de!==resumoDe){resumoDe=de;resumoLidos={};}
 if(!resumo)return;
 if(resumoVale()){resumoLugar();resumoMudou();}else resumoFechar();
}
function resumoMouse(alvo){
 resumoAlvo=alvo;clearTimeout(resumoAbre);clearTimeout(resumoFecha);
 if(alvo===true||alvo===resumo?.linha)return;
 if(resumo)resumoFecha=setTimeout(resumoFechar,RESUMO_FECHA);
 if(alvo)resumoAbre=setTimeout(()=>resumoAbrir(alvo),RESUMO_ABRE);
}
const resumoLinhaDe=e=>e.target.closest?.('#product-edit-form tr[data-envio-sku]')?.dataset.envioSku||'';
// O ponteiro, e não o "mousemove": depois do toque o navegador inventa um, e o resumo piscaria por baixo da janela.
document.addEventListener('pointermove',e=>{
 if(e.pointerType==='touch')return;
 const xy=e.clientX+' '+e.clientY;if(xy===resumoXY)return;resumoXY=xy; // a tela andou sob o mouse parado: não conta
 const alvo=!!e.target.closest?.('#p2-resumo')||resumoLinhaDe(e);let perto=false;resumoClica=!!e.target.closest?.('[data-regras-abrir]');
 if(resumo){const r=resumo.box.getBoundingClientRect(),longe=Math.hypot(Math.max(r.left-e.clientX,0,e.clientX-r.right),Math.max(r.top-e.clientY,0,e.clientY-r.bottom));perto=longe<resumo.longe;resumo.longe=longe;}
 if(perto||alvo!==resumoAlvo)resumoMouse(alvo);
});
document.addEventListener('mouseout',e=>{if(!e.relatedTarget&&resumoAlvo)resumoMouse('');}); // saiu da janela
// Sem mouse: o toque na linha abre; fora, fecha (arrastar a tela não é toque).
document.addEventListener('pointerup',e=>{
 if(e.pointerType!=='touch'||e.target.closest?.('#p2-resumo'))return;
 const linha=e.target.closest?.('button')?'':resumoLinhaDe(e);if(linha)resumoAbrir(linha);else resumoFechar();
});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){clearTimeout(resumoAbre);resumoFechar();}});
// O pedido da venda abre em outra tela: o resumo não fica por cima quando a pessoa voltar.
document.addEventListener('click',e=>{if(e.target.closest?.('#p2-resumo [data-open-order]'))resumoFechar();});
