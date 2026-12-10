'use strict';
let state, page = 'inicio', busy = false;
const content = document.getElementById('content');
const notice = document.getElementById('notice');
const titles = {
  pos: ['Frente de caixa', 'Venda presencial local, pagamentos e estoque.'],
  cash_register: ['Controle de caixa', 'Abertura, movimentos físicos e conferência por forma de pagamento.'],
  proposals: ['Propostas comerciais', 'Propostas, versões e condições para revisão da venda.'],
  reference: ['Conferência da origem', 'Cópia de leitura para comparar com o núcleo próprio durante a transição.'],
  inicio: ['Comece aqui', 'Vídeo e passo a passo para quem vai fazer a troca do Bling para o ERP.'],
  overview: ['Visão geral', 'Conferência com o Bling, sombra da API, resultado de custo e cadastro a completar.'],
  returns: ['Logística reversa e devoluções', 'Recebimento físico, inspeção e reembolso em etapas separadas.'],
  companies: ['Multiempresa', 'Empresas emissoras e qual emite por conta.'],
  guides: ['GNRE e DARE-SP', 'DIFAL por estado, a partir das notas.'],
  inbound: ['Notas fiscais de entrada', 'XML do fornecedor, vínculo dos itens, compra, estoque e contas.'],
  access: ['Usuários e perfis', 'Quem entra no ERP e o que cada perfil pode fazer.'],
  deposits: ['Depósitos de estoque', 'Depósitos, saldo geral e disponibilidade da operação.'],
  sellers: ['Vendedores', 'Cadastro e regras de comissão da operação própria.'],
  commissions: ['Comissões', 'Liberação conforme contas e recebimentos registrados.'],
  price_lists: ['Listas de preços', 'Condições e preços próprios por aplicação e vigência.'],
  categories: ['Categorias de produtos', 'Categorias, hierarquia e vínculos por conta.'],
  production: ['Ordens de produção', 'Planejamento, insumos e entregas de produtos físicos.'],
  inventory: ['Conferências de estoque', 'Contagem física e geração de balanço por depósito.'],
  payment_methods: ['Formas de pagamento', 'Condições, taxas e prazos próprios.'],
  contacts: ['Clientes e Fornecedores', 'Cadastros próprios para vendas, compras e documentos.'],
  // M-382 (03/12/2026): o título da tela é "Estoque", nas quatro abas (a aba Produtos continua "Produtos").
  products: ['Estoque', 'Produtos simples e kits com as mesmas peças do Bling, com os dados da tela Vendas, vínculos e anúncios.'],
  stock: ['Estoque', 'Saldo físico, reservado e disponível por produto, igual ao do Bling até a troca.'],
  // M-176 (29/11/2026): sem frase embaixo do título. M-693 (10/12/2026): "Pedidos" (era "Pedidos de venda").
  orders: ['Pedidos', ''],
  logistics: ['Logística', 'Separação, conferência, volumes, documentos, remessas e retornos na base própria.'],
  release: ['Preparação para produção', 'Consistência da base própria e etapas para liberar a operação.'],
  purchases: ['Pedidos de compra', 'Cadastre a compra e teste estoque e contas em etapas separadas.'],
  accounts: ['Financeiro', 'Contas a pagar do Bling em consulta, contas com rateio e lote, balanço gerencial e lotes de estoque.'],
  costs: ['Custos e recebimentos', 'Custo médio e valor de estoque, com histórico de recebimento.'],
  fiscal: ['Notas Fiscais de Saída', 'Arquivo XML próprio e o mesmo gerador de DANFE do Comunicador.'],
  history: ['Histórico da operação', 'Movimentos e operações confirmados no banco local.'],
  connections: ['Conexões', 'Preparação da troca de responsabilidade: o núcleo próprio ainda não envia comandos aos canais.'],
  channels: ['Eventos e contas', 'Receber, conferir e preparar os efeitos no nosso estoque. Envios às contas desligados.'],
  integrations: ['Minhas instalações', 'Contas e regras de cada integração, com vínculo por identificador e pendências de autorização.'],
  parity: ['Equivalência com o Bling', 'Comportamentos observados pelo REA, testes próprios e lacunas de cada módulo.'],
};
const statusNames = {draft:'Em digitação',reserved:'Em aberto',shipped:'Atendido',cancelled:'Cancelado',returned:'Devolvido',partial_return:'Devolvido parcialmente',open:'Em aberto',partial:'Parcial',received:'Concluído',paid:'Baixado'};
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const qty = v => v == null ? '—' : new Intl.NumberFormat('pt-BR',{maximumFractionDigits:6}).format(Number(v));
const brl = v => new Intl.NumberFormat('pt-BR',{style:'currency',currency:'BRL'}).format(Number(v));
const when = v => new Intl.DateTimeFormat('pt-BR',{dateStyle:'short',timeStyle:'short',timeZone:'America/Sao_Paulo'}).format(new Date(v));
// 02/12/2026 (M-257): os atalhos de período do filtro Data, "Hoje", "Últimos 7 dias" e "Últimos 30 dias"
// (contando hoje). "Hoje" é o dia de Brasília em qualquer computador (não o localDay() de operations.js,
// que segue o fuso do computador) e os dias são contados pela data, sem hora. Em 02/12/2026:
// periodoDoAtalho('7') = {de:'2026-11-26',ate:'2026-12-02'}. Uma função só para as telas: usam o Pedidos 2
// e a aba Movimentação do Estoque (M-256, product-movement.js, que apagou a cópia dela); o teste "uma
// função só" do pedidos2.cjs e o do movimentacao.cjs não deixam passar outra cópia. Daqui, só chamar
// dentro de funções: product-movement.js carrega antes do app.js.
const PERIODO_ATALHOS = [['hoje','Hoje',0],['7','Últimos 7 dias',6],['30','Últimos 30 dias',29]];
function hojeBrasilia() {
  const p=Object.fromEntries(new Intl.DateTimeFormat('en-US',{timeZone:'America/Sao_Paulo',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date()).map(x=>[x.type,x.value]));
  return `${p.year}-${p.month}-${p.day}`;
}
function diasAntes(dia,n) {const [a,m,d]=String(dia).split('-').map(Number);return new Date(Date.UTC(a,m-1,d-n)).toISOString().slice(0,10);}
function periodoDoAtalho(chave) {const atalho=PERIODO_ATALHOS.find(a=>a[0]===chave);if(!atalho)return null;const ate=hojeBrasilia();return {de:diasAntes(ate,atalho[2]),ate};}
// As caixinhas, uma por linha, para ir dentro de um .catalog-bar-options (a regra das outras caixinhas da
// barra), com o atributo de cada tela (o clique não cai no filtro de outro menu) e no máximo uma marcada.
const periodoCaixinhas = (attr,marcado) => PERIODO_ATALHOS.map(([chave,texto])=>`<label><input type="checkbox" ${attr}="${chave}" ${marcado===chave?'checked':''}>${esc(texto)}</label>`).join('');
// M-466 (04/12/2026): a ordem das colunas pelo menu Layout. Uma função só para as telas do ERP (o teste "uma função
// só" do ui.cjs não deixa passar cópia); elas carregam antes do app.js: só chamar dentro de funções. Cada tela tem um
// objeto com:
//   attr      o atributo dela: a alça da coluna leva attr="<chave>"; a da tag, attr-tag="<tag>"; o botão, attr-original
//   colunas   [chave no navegador, () => a lista de fábrica], só com as que se movem (as paradas ficam fora)
//   tags      o mesmo, para as tags de dentro do Estoque (opcional; só trocam entre si)
//   desenhar  o redesenho da caixinha de coluna, sem reler dados nem voltar à 1ª página
// ordemLista(tela) é a lista na ordem da pessoa: menu, tabela e Excel leem dela; as tags, ordemLista(tela,'tags').
const ordemId=item=>item.key??item,ordemAttr=(tela,nivel)=>tela.attr+(nivel==='tags'?'-tag':'');
const ordemLidas={},ordemTelas={};
// A que falta no guardado entra logo depois da que vem antes dela na fábrica; estragado = fábrica. Ler não grava.
function ordemLista(tela,nivel='colunas'){
  const [chave,fabrica]=tela[nivel],itens=fabrica();
  if(!(chave in ordemLidas)){ordemLidas[chave]=null;try{ordemLidas[chave]=JSON.parse(localStorage.getItem(chave));}catch(_){}}
  if(!Array.isArray(ordemLidas[chave]))return itens;
  const por=new Map(itens.map(item=>[ordemId(item),item])),ids=[...new Set(ordemLidas[chave])].filter(id=>por.has(id));
  itens.forEach((item,i)=>{const id=ordemId(item);if(!ids.includes(id))ids.splice(i?ids.indexOf(ordemId(itens[i-1]))+1:0,0,id);});
  return ids.map(id=>por.get(id));
}
// ids=null volta à ordem de fábrica.
function ordemGuardar(tela,nivel,ids){
  const [chave]=tela[nivel];ordemLidas[chave]=ids;
  try{if(ids)localStorage.setItem(chave,JSON.stringify(ids));else localStorage.removeItem(chave);}catch(_){}
}
// A alça vai na linha do menu (.p2-layout-row), logo antes do <label>; o botão, no fim do alto ("Marcar todas · Limpar").
function ordemAlca(tela,id,nivel='colunas'){
  ordemTelas[tela.attr]=tela;
  return `<i class="ordem-alca" ${ordemAttr(tela,nivel)}="${esc(id)}" title="Arraste para mudar a ordem"></i>`;
}
const ordemOriginal=tela=>`<span aria-hidden="true">·</span><button type="button" class="ordem-original" ${tela.attr}-original>Ordem original</button>`;
// 08/12/2026 (Marco: "queria que fosse possível também arrastar a própria coluna pra organizar ela, então pego a de
// data e moveu"): a coluna também muda de lugar pelo cabeçalho dela na tabela, arrastado para os lados. ordemTh(tela,id)
// vai dentro do <th> de cada coluna que se move (as paradas ficam sem); o das tags, ordemTh(tela,tag,'tags'). É a mesma
// ordem do menu Layout (ordemGuardar): o menu, a tabela e o Excel seguem. Só com o mouse (no toque o dedo rola a
// tabela) e depois de 4px: o clique no cabeçalho (ordenar) segue como era.
function ordemTh(tela,id,nivel='colunas'){
  ordemTelas[tela.attr]=tela;
  return ` data-ordem-th ${ordemAttr(tela,nivel)}-th="${esc(id)}"`;
}
// O arrasto: pela alça, na hora; pelo nome, depois de 4px (no toque, só pela alça: no nome, o dedo rola o menu).
// Do aperto até soltar, o redesenho da tela espera (render): o menu nasce de novo a cada um. Desenho que não passa pelo
// render: "if(ordemEspera())return;" no começo.
let ordemArrasto=null,ordemPendente=false,ordemSemClique=false;
const ordemEspera=()=>ordemPendente=!!ordemArrasto;
function ordemDesenhar(tela){tela.desenhar();if(ordemPendente)render();}
function ordemLevantar(){
  const a=ordemArrasto;
  a.lista=a.linha.parentElement;a.menu=a.linha.closest('.p2-layout-menu');
  a.alcas=[...a.lista.querySelectorAll(`[${a.attr}]`)];a.de=a.em=a.alcas.indexOf(a.alca);a.dy=0;
  a.traco=document.createElement('div');a.traco.className='ordem-traco';a.menu.append(a.traco);
  a.linha.classList.add('ordem-levantada');a.alca.setPointerCapture?.(a.ponteiro);
  document.activeElement?.blur(); // o redesenho devolveria o foco, e o menu rolaria até ele
  ordemSemClique=true;a.relogio=setInterval(ordemRolar,16);
}
// A linha segue o ponteiro sem sair da lista; o traço fica no vão mais perto da borda dela, do lado para onde vai (6px
// para fora: não risca o nome). O vão é sempre o alto de uma linha, nunca entre a coluna e o "Filtrar" ou as tags dela,
// ou o fim da lista.
function ordemMover(){
  const a=ordemArrasto;if(!a.linha.isConnected){ordemFim(false);return;}
  const lista=a.lista.getBoundingClientRect(),linha=a.linha.getBoundingClientRect(),inicio=linha.top-a.dy;
  const alto=Math.max(lista.top,Math.min(lista.bottom-linha.height,a.y-a.pegada));
  a.dy=alto-inicio;a.linha.style.transform=`translate(6px,${a.dy}px)`;
  const vaos=a.alcas.map(x=>x===a.alca?inicio:x.parentElement.getBoundingClientRect().top),borda=a.dy>0?alto+linha.height+6:alto-6;
  vaos.push(a.nivel==='tags'?vaos.at(-1)+linha.height:lista.bottom);
  a.em=vaos.reduce((perto,y,i)=>Math.abs(y-borda)<Math.abs(vaos[perto]-borda)?i:perto,0);
  a.traco.hidden=a.em===a.de||a.em===a.de+1;
  a.traco.style.top=`${vaos[a.em]-a.menu.getBoundingClientRect().top-a.menu.clientTop+a.menu.scrollTop}px`;
}
function ordemRolar(){
  // Só para o lado em que o ponteiro foi: a linha apertada parada na borda não rola o menu.
  const a=ordemArrasto,menu=a.menu.getBoundingClientRect(),foi=a.y-a.y0;
  if(foi<-4&&a.y<Math.max(menu.top,0)+24)a.menu.scrollTop-=6;else if(foi>4&&a.y>Math.min(menu.bottom,innerHeight)-24)a.menu.scrollTop+=6;
  ordemMover();
}
// O cabeçalho levantado: as colunas à vista da mesma linha do cabeçalho são os lugares; o traço em pé (preso à janela:
// a tabela rola por baixo dele) fica no vão mais perto do ponteiro e vai do cabeçalho até o fim da tabela à vista.
function ordemThLevantar(){
  const a=ordemArrasto;
  a.alcas=[...a.linha.parentElement.querySelectorAll(`th[${a.attr}]`)];a.de=a.em=a.alcas.indexOf(a.linha);
  for(let el=a.linha.parentElement;el&&!a.rola;el=el.parentElement)if(/auto|scroll/.test(getComputedStyle(el).overflowX))a.rola=el;
  a.traco=document.createElement('div');a.traco.className='ordem-traco ordem-traco-th';a.traco.hidden=true;document.body.append(a.traco);
  a.linha.classList.add('ordem-levantada');try{a.linha.setPointerCapture?.(a.ponteiro);}catch(_){} // ponteiro que já se foi
  ordemSemClique=true;a.relogio=setInterval(ordemThRolar,16);
}
function ordemThMover(){
  const a=ordemArrasto;if(!a.linha.isConnected){ordemFim(false);return;}
  const caixas=a.alcas.map(x=>x.getBoundingClientRect()),vaos=[...caixas.map(c=>c.left),caixas.at(-1).right];
  a.em=vaos.reduce((perto,x,i)=>Math.abs(x-a.x1)<Math.abs(vaos[perto]-a.x1)?i:perto,0);
  a.traco.hidden=a.em===a.de||a.em===a.de+1;
  const alto=Math.min(...caixas.map(c=>c.top)),tabela=a.linha.closest('table').getBoundingClientRect(),quadro=a.rola?.getBoundingClientRect();
  Object.assign(a.traco.style,{left:`${vaos[a.em]}px`,top:`${alto}px`,height:`${Math.max(0,Math.min(tabela.bottom,quadro?.bottom??innerHeight,innerHeight)-alto)}px`});
}
function ordemThRolar(){
  // Com o ponteiro na borda da tabela, ela rola para o lado em que ele foi.
  const a=ordemArrasto,r=a.rola,foi=a.x1-a.x;
  if(r){const c=r.getBoundingClientRect();if(foi<-4&&a.x1<c.left+24)r.scrollLeft-=8;else if(foi>4&&a.x1>c.right-24)r.scrollLeft+=8;}
  ordemThMover();
}
function ordemFim(solta){
  const a=ordemArrasto;ordemArrasto=null;
  if(a.traco){
    clearInterval(a.relogio);a.traco.remove();a.linha.classList.remove('ordem-levantada');a.linha.style.transform='';
    if(solta&&a.linha.isConnected&&!a.traco.hidden){
      let ids=a.alcas.map(x=>x.getAttribute(a.attr));const [id]=ids.splice(a.de,1);
      if(a.th){
        // Na tabela só as marcadas aparecem: a coluna entra antes da que ficou à direita dela (no fim: depois da última
        // à vista) e as desmarcadas ficam onde estavam.
        const depois=ids[a.em-(a.em>a.de)],ultima=ids.at(-1);
        ids=ordemLista(a.tela,a.nivel).map(ordemId).filter(x=>String(x)!==id);
        const dela=ids.find(x=>String(x)===(depois??ultima));
        ids.splice(ids.indexOf(dela)+(depois===undefined),0,ordemLista(a.tela,a.nivel).map(ordemId).find(x=>String(x)===id));
      }else ids.splice(a.em-(a.em>a.de),0,id);
      ordemGuardar(a.tela,a.nivel,ids);ordemDesenhar(a.tela);return;
    }
  }
  // O desenho que esperou sai depois do clique (o clique simples no nome ainda marca a caixinha).
  if(ordemPendente)setTimeout(()=>{if(ordemPendente)ordemDesenhar(a.tela);},0);
}
document.addEventListener('pointerdown',e=>{
  if(ordemArrasto)ordemFim(false);
  ordemSemClique=false;
  // O cabeçalho da coluna (ordemTh): só guarda o aperto; o arrasto começa depois de 4px (pointermove).
  const th=e.target.closest?.('th[data-ordem-th]');
  if(th){
    if(!e.button&&e.pointerType!=='touch'&&!e.target.closest('input,select,textarea'))for(const tela of Object.values(ordemTelas))for(const nivel of ['colunas','tags']){
      const attr=`${ordemAttr(tela,nivel)}-th`;
      if(th.hasAttribute(attr))ordemArrasto={tela,nivel,attr,th:true,linha:th,ponteiro:e.pointerId,x:e.clientX,y:e.clientY,x1:e.clientX};
    }
    return;
  }
  const naAlca=e.target.closest?.('.ordem-alca'),alca=naAlca||e.target.closest?.('label')?.previousElementSibling;
  if(!alca?.matches('.ordem-alca')||e.button||!naAlca&&(e.pointerType==='touch'||e.target.matches('input')))return;
  for(const tela of Object.values(ordemTelas))for(const nivel of ['colunas','tags']){
    const attr=ordemAttr(tela,nivel),linha=alca.parentElement;
    if(alca.hasAttribute(attr))ordemArrasto={tela,nivel,attr,alca,linha,ponteiro:e.pointerId,x:e.clientX,y:e.clientY,y0:e.clientY,pegada:e.clientY-linha.getBoundingClientRect().top};
  }
  if(naAlca&&ordemArrasto){e.preventDefault();ordemLevantar();ordemMover();}
});
document.addEventListener('pointermove',e=>{
  const a=ordemArrasto;if(!a||e.pointerId!==a.ponteiro)return;
  if(!e.buttons)ordemSemClique=false; // soltou onde a tela não viu
  if(!e.buttons||!a.linha.isConnected){ordemFim(false);return;}
  if(!a.traco&&Math.hypot(e.clientX-a.x,e.clientY-a.y)<4)return;
  if(a.th){a.x1=e.clientX;if(!a.traco)ordemThLevantar();ordemThMover();return;}
  a.y=e.clientY;if(!a.traco)ordemLevantar();ordemMover();
});
document.addEventListener('pointerup',e=>{
  if(e.pointerId===ordemArrasto?.ponteiro)ordemFim(true);
  if(ordemSemClique)setTimeout(()=>{ordemSemClique=false;},0);
});
document.addEventListener('pointercancel',e=>{if(e.pointerId===ordemArrasto?.ponteiro)ordemFim(false);ordemSemClique=false;});
// O clique de soltar não marca a caixinha nem fecha o menu, e o Esc no meio só cancela o arrasto: na captura da janela,
// antes dos ouvintes de cada tela.
addEventListener('click',e=>{if(ordemSemClique){ordemSemClique=false;e.preventDefault();e.stopImmediatePropagation();}},true);
addEventListener('keydown',e=>{if(e.key==='Escape'&&ordemArrasto?.traco){e.preventDefault();e.stopImmediatePropagation();ordemFim(false);}},true);
document.addEventListener('click',e=>{
  const tela=Object.values(ordemTelas).find(t=>e.target.closest?.(`[${t.attr}-original]`));if(!tela)return;
  for(const nivel of ['colunas','tags'])if(tela[nivel])ordemGuardar(tela,nivel,null);
  tela.desenhar(`[${tela.attr}-original]`);
});
const badge = status => `<span class="badge ${['reserved','received','paid'].includes(status)?'good':['open','partial'].includes(status)?'warn':'dim'}">${esc(statusNames[status]||status)}</span>`;
const empty = (columns, message) => `<tr><td colspan="${columns}" class="empty">${esc(message)}</td></tr>`;
const options = (items, selected) => items.map(i=>`<option value="${esc(i.id||i.sku)}" ${(i.id||i.sku)===selected?'selected':''}>${esc(i.name)}${i.sku?' · '+esc(i.sku):''}</option>`).join('');
const depotField = (name='depot',label='Depósito',selected=null,sale=false) => {const chosen=selected||state.deposits.find(d=>d.is_default)?.id||'geral';return `<label>${label}<select name="${name}">${options(state.deposits.filter(d=>d.status!=='inactive'&&(!sale||d.purpose!=='quarantine')||d.id===selected),chosen)}</select></label>`;};
const panel = (title, sub, body) => `<section class="panel"><div class="panel-head"><div><h2>${title}</h2>${sub?`<p>${sub}</p>`:''}</div></div>${body}</section>`;
const button = (label, kind, id, extra='') => `<button type="button" class="action ${kind.includes('cancel')||kind.includes('reverse')?'danger':''}" data-command="${kind}" data-id="${esc(id)}" ${extra}>${label}</button>`;
const rowsHtml = rows => rows.map(r=>`<tr>${r.map(c=>`<td>${c}</td>`).join('')}</tr>`).join('');
const table = (head, body) => `<div class="table-wrap"><table><thead><tr>${head.map(h=>`<th>${h}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>`;

function stockTable(preview=false) {
  const rows = (preview?catalogMatches().slice(0,15):catalogSlice()).flatMap(p=>p.balances.map(b=>`<tr><td><strong>${esc(p.name)}</strong><small>${esc(p.sku)}</small></td><td><span class="badge ${p.kind==='kit'?'good':''}">${p.kind==='kit'?'Kit · calculado':'Produto físico'}</span></td><td>${esc(state.deposits.find(d=>d.id===b.depot)?.name)}</td><td class="num">${qty(b.physical)}</td><td class="num">${qty(b.reserved)}</td><td class="num positive"><strong>${qty(b.sellable===false?0:b.available)}</strong>${b.sellable===false?'<small>Fora da venda</small>':''}</td></tr>`)).join('');
  return (preview?'':catalogControls())+table(['Produto','Tipo','Depósito','Físico / capacidade','Reservado','Disponível'], rows || empty(6,'Cadastre um produto para começar.'));
}

function itemLine(components=false, simpleOnly=false, initial=null) {
  const products=state.products.filter(p=>(!simpleOnly||p.kind==='simple')&&(components||simpleOnly||p.details?.status!=='inactive'||p.sku===initial?.sku) && (components||simpleOnly||!p.origin||p.origin.sellable||p.details?.version>0&&p.details.status==='active'||p.sku===initial?.sku));
  // M-490: venda não sugere preço do produto (ele não tem mais preço próprio; o custo não entra no lugar).
  // A linha de venda abre vazia: o '' fecha o caminho do R$ 10,00 de demonstração, que fica só para a linha de custo.
  const openingPrice=initial?.unit_price??(simpleOnly?products[0]?.cost_price:'');
  const price=components?'':`<label>Preço unitário (R$)<input name="unit_price" type="number" min="0" step="0.0001" value="${esc(openingPrice??(products[0]?.origin?'':'10.00'))}" required></label>`;
  return `<div class="item-line ${components?'components':''}" data-price-kind="${simpleOnly?'cost':'sale'}"><label>${components?'Componente':'Produto'}<select name="sku">${options(products,initial?.sku)}</select></label><label>Quantidade<input name="quantity" type="number" min="0.001" step="0.001" value="${esc(initial?.quantity||1)}" required></label>${price}<button type="button" class="remove" data-remove-item aria-label="Remover item">×</button></div>`;
}

function itemsForm(components=false, simpleOnly=false, initialItems=null, allowEmpty=false) {
  return `<div class="line-items" data-items>${initialItems?.length?initialItems.map(i=>itemLine(components,simpleOnly,i)).join(''):allowEmpty?'':itemLine(components,simpleOnly)}</div><button type="button" class="add-item" data-add-item data-components="${components}" data-simple="${simpleOnly}">+ Adicionar ${components?'componente':'item'}</button>`;
}

function ordersTable(interactive=true) {
  return table(['Pedido / conta','Itens','Total','Situação','Ações locais'], state.orders.map(o=>{
    let actions = '';
    const shipment=(state.logistics?.shipments||[]).find(s=>s.id===o.id);
    if(interactive && o.status==='reserved') actions = (shipment?`<button class="action" data-open-shipment="${esc(o.id)}">Abrir logística</button>`:`<button class="action" data-prepare-shipment="${esc(o.id)}">Preparar logística</button>`)+button('Cancelar','order.cancel',o.id);
    if(interactive && o.status==='shipped') actions = shipment?`<button class="action" data-open-shipment="${esc(o.id)}">Abrir logística</button>`:`<select class="inline-select" aria-label="Depósito da devolução" id="return-${esc(o.id)}">${options(state.deposits,'retornos')}</select>`+button('Devolver novo','order.return',o.id);
    return `<tr><td><strong>${esc(o.data.external_id)}</strong><small>${esc(o.data.channel)} · ${esc(o.data.store)}</small></td><td>${o.data.items.map(i=>`${qty(i.quantity)} × ${esc(i.sku)}`).join('<br>')}</td><td>${brl(o.data.total)}</td><td>${badge(o.status)}</td><td class="action-group">${actions||'—'}</td></tr>`;
  }).join('') || empty(5,'Os pedidos de teste aparecerão aqui.'));
}

function importSummary(){
  const imported=state.catalog_import;
  if(!imported)return '';
  return panel('Nosso núcleo, com carga inicial real','As ações abaixo são calculadas e gravadas no banco próprio. A referência de conferência não as sobrescreve.',`<div class="source-line">${imported.active_products} produtos ativos, ${imported.kits} kits e ${imported.products-imported.active_products} componente adicional. ${imported.known_stock} produtos físicos com saldo de abertura conhecido.<br>Carga inicial: ${when(imported.loaded_at)}. ${imported.unknown_stock} saldos e ${imported.issues.length} pendências de catálogo exigem conferência. Valores ausentes aparecem como —, nunca como zero.<br>Os pedidos anteriores ficam na referência: as reservas de abertura não são lançadas novamente. Pedidos novos criados aqui usam o nosso motor local.</div>`);
}
function overview() {
  const physical = state.products.filter(p=>p.kind==='simple');
  const free = physical.reduce((s,p)=>s+p.balances.reduce((v,b)=>v+(b.available===null?0:Number(b.available)),0),0);
  const stats = [[physical.length,'Produtos físicos','Estoque próprio'],[state.products.length-physical.length,'Kits','Capacidade calculada'],[qty(free),'Peças com saldo conhecido','Saldos ausentes aparecem como —'],[state.orders.filter(o=>o.status==='reserved').length,'Pedidos reservados','Aguardando despacho local']];
  const panels=wouldPanel()+coveragePanel()+shadowPanel()+costPanel()+priceTableGapsPanel()+importSummary();
  // In consulta the local-demo steps and tables (own orders, the local scenario) mean nothing.
  if(window.erpConsulta?.active)return panels+`<div class="stats">${stats.slice(0,3).map(([n,label,sub])=>`<div class="stat"><span>${label}</span><strong>${n}</strong><small>${sub}</small></div>`).join('')}</div>`;
  return panels+`<div class="stats">${stats.map(([n,label,sub])=>`<div class="stat"><span>${label}</span><strong>${n}</strong><small>${sub}</small></div>`).join('')}</div><div class="steps">${[
    ['01 / CADASTRAR','Produtos e kits','Crie o catálogo e a composição de cada kit.','products'],
    ['02 / RECEBER','Compras e estoque','Receba peças e gere contas separadamente.','purchases'],
    ['03 / RESERVAR','Pedidos','Teste a disputa pelas mesmas peças.','orders'],
    ['04 / CONFERIR','Histórico','Veja os efeitos de cada operação.','history'],
  ].map(([n,title,sub,target])=>`<button class="step" data-page="${target}"><span>${n}</span><h3>${title}</h3><p>${sub}</p></button>`).join('')}</div>${panel('Saldos do cenário local','Kits compartilham os componentes; sua capacidade não deve ser somada ao estoque físico.',stockTable(true))}${panel('Pedidos recentes','Reserva, despacho, cancelamento e devolução de produto novo.',ordersTable(false))}`;
}

const guideSections=[
  ['O que é este ERP','O ERP próprio do DaVinci, feito para substituir o Bling. Hoje ele roda ao lado do Bling: lê os pedidos das contas a cada minuto, copia do Bling o estoque, as situações, os nomes, os custos, a composição dos kits e as contas a pagar, e compara tudo com ele. O Bling continua mandando nas contas até a troca; nada daqui é enviado às contas, ao Bling ou à SEFAZ.',[]],
  ['Modo consulta: como está agora','Abre pelo item DaVinci ERP do menu, só para quem foi liberado. A faixa verde no topo diz que o Bling manda: estoque, pedidos, situações e o lote de cada item vêm do Bling, e a tela se atualiza sozinha a cada minuto (a hora aparece na faixa; o botão Atualizar busca na hora). Qualquer gravação responde "faça no Bling". Venda nova das contas aparece em poucos minutos.',[['orders','Abrir Pedidos']]],
  ['Pedidos (tarefa 12)','Em Pedidos, Lidos das contas mostra as vendas como a conta mandou, com o número e a situação que têm no Bling e os itens com o lote do Bling. Filtre pela situação: as mesmas do Bling (Em aberto, Em andamento, Atendido, Cancelado e as personalizadas). Clique no número para copiar e no nome do cliente para abrir; Rastreio mostra o envio. Pedidos próprios (número 900.001 em diante) só nascem depois da troca. Celular tem o quadro IMEI: um ou dois por aparelho.',[['orders','Abrir Pedidos']]],
  ['Produtos e anúncios (tarefas 8 e 11)','Produtos tem o cadastro igual ao do Bling (simples ou com composição); nome e custo seguem o Bling até a troca. Kit tem as mesmas peças do kit no Bling. Abra um produto para ver o que vem da tela Vendas (departamento, EAN, certificado, garantia, fotos), as medidas da embalagem e os Vínculos (anúncios daquele produto). A Visão geral lista os produtos que faltam na tela Vendas do DaVinci (sem linha ou sem departamento): complete lá. No topo, Anúncios lista os anúncios das contas com a situação de cada um; "Produto excluído no Bling" quer dizer que o anúncio ainda aponta para um SKU excluído lá. Atualizar, Vincular, Sincronizar e Organizar passam a valer depois da troca.',[['products','Abrir Produtos']]],
  ['Estoque e depósitos (tarefa 11)','Estoque mostra saldo físico, reservado e disponível por depósito, o mesmo do Bling (copiado a cada minuto). Depois da troca, o pedido reserva quando entra, baixa no envio e devolve no cancelamento, e o kit baixa nas peças. Depósitos podem ser de venda ou de quarentena (avaria). Peça avulsa da devolução vira um código próprio, como hoje (z0001.sp "… AVULSO"). A prioridade de lote (.sp, .ci, .pi…) é a do produto, escolhida no Estoque do DaVinci; aqui ela aparece no Estoque, no quadro "Prioridade de lote, vinda do DaVinci".',[['stock','Abrir Estoque']]],
  ['Devoluções (tarefa 1/6)','As devoluções continuam no painel de Devolução do DaVinci, antes e depois da troca, com o reembolso pela regra do DaVinci. A peça que volta entra no lote dela ou vira um código próprio "… AVULSO" (ou "AVULSO SALVADO"); depois da troca o DaVinci faz isso no ERP em vez do Bling. Por isso o ERP não tem tela de devolução para a equipe.',[]],
  ['Objetos de postagem','Em Logística, Objetos de postagem mostra os mesmos objetos do Bling (número do pedido, cliente, serviço, etiqueta e situação), por logística e pelos últimos 30 dias, lidos do próprio Bling e atualizados a cada poucos minutos. As etiquetas continuam saindo pelo DaVinci e pelo UpSeller. Depois da troca a tela passa a mostrar os objetos do ERP, com o rastreio que ele lê das contas; o quadro ao lado já diz quantos rastreios lidos das contas batem com os do Bling.',[['logistics','Abrir Objetos de postagem']]],
  ['Financeiro (tarefa 13)','Contas a pagar do Bling mostra as contas em aberto do Bling (fornecedor, vencimento, saldo, pagamentos e repetição), copiadas só para leitura: pague e altere no Bling até a troca. Conta nova pede categoria e rateio entre Celular, Eletro e Mala (soma 100%), que são as categorias de receita; conta de Estoque pede o número do lote. O Balanço gerencial soma a despesa pela data de pagamento, por centro de custo, e o que está em aberto como previsão. Lotes de estoque mostra pago e diferença. A Visão geral mostra o resultado de cada mudança de custo e oferece a planilha para a Importação.',[['accounts','Abrir Financeiro']]],
  ['Conferência com o Bling','Na Visão geral, Conferência com o Bling mostra, conta a conta, as vendas que o Bling tem e se o ERP leu cada uma, e a Sombra da API compatível compara, de hora em hora, as respostas do Bling e do ERP campo a campo. É o alarme da troca: nas contas que o ERP lê, não deve faltar nada.',[['overview','Abrir a Visão geral']]],
  ['O que ainda não acontece','Notas e etiquetas não saem deste Bling: são do UpSeller e das contas dos faturadores, pelo NF Faturador do DaVinci, e continuam assim depois da troca. Até a troca ficam desligados mandar estoque e preço aos anúncios e mudar pedidos daqui. Na troca, o DaVinci passa a falar com o ERP no lugar do Bling, conta a conta, com volta segura; as contas da Amazon esperam a Amazon liberar o comprador.',[]],
];
function inicioPage(){
  const video=`<figure class="guide-video"><video controls preload="metadata" src="${erpAsset('como-usar.mp4')}" poster="${erpAsset('como-usar.jpg')}"><track kind="captions" src="${erpAsset('como-usar.vtt')}" srclang="pt-BR" label="Português" default></video><figcaption>Vídeo: como usar o ERP na transição (legendas em português).</figcaption></figure>`;
  const steps=guideSections.map(([title,text,links],i)=>`<section class="guide-step"><h3><span>${String(i+1).padStart(2,'0')}</span>${esc(title)}</h3><p>${esc(text)}</p>${links.length?`<div class="guide-links">${links.map(([target,label])=>`<button type="button" class="secondary" data-page="${target}">${esc(label)}</button>`).join('')}</div>`:''}</section>`).join('');
  return panel('Comece aqui','Para quem vai fazer a transição do Bling: assista ao vídeo e siga o passo a passo. Cada parte tem um atalho para a tela.',video+`<div class="guide-steps">${steps}</div>`);
}

function products() {
  if(editingProduct&&state.products.some(p=>p.sku===editingProduct))return productDetailsForm();
  if(productsView==='listings')return productViewTabs()+listingsPage();
  if(productsView==='product_ads')return productViewTabs()+productAdsPage();
  if(productsView==='flex'&&typeof flexPage==='function')return productViewTabs()+flexPage();
  // M-256: a aba Movimentação (product-movement.js), só com as rotas do DaVinci.
  if(productsView==='movimentacao'&&typeof movimentacaoPage==='function')return productViewTabs()+movimentacaoPage();
  // 07/12/2026 (M-634): a aba Conferência (product-conferencia.js), também só com a rota do DaVinci.
  if(productsView==='conferencia'&&typeof conferenciaPage==='function')return productViewTabs()+conferenciaPage();
  return productViewTabs()+ownProductsPage()+panel('Novo produto','Os cadastros e alterações pertencem ao nosso banco; nenhuma gravação é enviada ao Bling.',`<form id="product-form"><div class="forms"><label>SKU<input name="product_sku" required maxlength="100" placeholder="ex.: teste.aparelho"></label><label>Descrição<input name="name" required maxlength="120" placeholder="Descrição do produto"></label><label>Unidade<input name="unit" maxlength="6" placeholder="UN"></label><label>GTIN / EAN<input name="gtin" maxlength="40"></label><label>GTIN tributário<input name="gtin_tax" maxlength="40"></label><label>Tipo<select name="kind" id="product-kind"><option value="simple">Produto físico</option><option value="service">Serviço · sem estoque</option><option value="kit">Kit virtual</option></select></label><label>Custo inicial (R$)<input name="cost_price" type="number" min="0" step="0.0001" value="0"></label></div><div id="components-block" hidden>${itemsForm(true)}</div><div class="form-footer"><span>O saldo inicial é lançado em Estoque.</span><button>Cadastrar localmente</button></div></form>`)+productDetailsForm();
}

function stock() {
  // Consulta: Bling's Lançamentos de estoque as it is (pick a product, see entries and exits).
  if(window.erpConsulta?.active)return ownStockPage()+stockPriorityReadOnly();
  return ownStockPage()+stockPriorityPanel()+panel('Novo lançamento','O balanço informa o saldo físico final; entrada e saída informam a quantidade movimentada.',`<form id="stock-form"><div class="forms"><label>Produto físico<select name="sku">${options(state.products.filter(p=>p.kind==='simple'))}</select></label>${depotField()}<label>Tipo<select name="type" id="stock-type"><option value="E">Entrada</option><option value="S">Saída</option><option value="B">Balanço</option><option value="T">Transferência</option></select></label><label>Quantidade / saldo final<input name="quantity" type="number" min="0" max="9999999" step="0.001" required value="1"></label><div id="destination-block" hidden>${depotField('destination','Depósito de destino','retornos')}</div><label>Preço de compra<input name="purchase_price" type="number" min="0" step="0.01" placeholder="opcional"></label><label>Preço de custo<input name="unit_cost" type="number" min="0" step="0.01" placeholder="opcional"></label><label>Observação<input name="reason" required maxlength="300" placeholder="ex.: conferência de teste"></label></div><div class="form-footer"><span>Peças reservadas ficam protegidas.</span><button>Registrar localmente</button></div></form>`)+panel('Novo depósito','',`<form id="depot-form"><div class="forms"><label>Código<input name="id" required maxlength="120"></label><label>Nome<input name="name" required maxlength="120"></label></div><div class="form-footer"><button>Cadastrar depósito</button></div></form>`);
}

// M-176 (29/11/2026): no modo consulta e dentro do DaVinci (Pedidos 2) a tela é só a lista das contas
// (pedidos2.js); as abas Pedidos próprios | Lidos das contas ficam no ERP aberto sozinho fora do modo
// consulta (banco local e homologação), onde a operação própria é testada.
function orders() { if(!pvOwnTab())salesView='store'; return salesView==='store'?storeSalesPage():salesPage().replace('<section class="sales-list">','<section class="sales-list">'+salesTabs())+salesForm(); }

function purchases() { return procurementPage(); }

function accounts() { return financePage(); }

// Not named `history`: a global function with that name would hide window.history (the back button).
function historyPage() {
  return panel('Movimentos de peças','Últimos 500 movimentos. Variações de físico e reserva são registradas separadamente.',table(['Quando','Produto / depósito','Físico Δ','Reserva Δ','Motivo'],state.movements.map(m=>`<tr><td>${when(m.created_at)}</td><td><strong>${esc(m.sku)}</strong><small>${esc(m.depot)}</small></td><td class="num ${Number(m.physical_delta)<0?'negative':'positive'}">${qty(m.physical_delta)}</td><td class="num">${qty(m.reserved_delta)}</td><td>${esc(m.reason)}</td></tr>`).join('')||empty(5,'Sem movimentos.')))+panel('Operações confirmadas','Últimas 100 operações. O identificador impede uma segunda aplicação da mesma solicitação.',table(['Quando','Operação','Operador','Identificador'],state.events.map(e=>`<tr><td>${when(e.created_at)}</td><td>${esc(e.kind)}</td><td>${esc(e.actor)}</td><td class="small-code">${esc(e.operation_key)}</td></tr>`).join('')||empty(4,'Sem operações.')));
}

function connections() {
  return `<div class="connection-grid">${panel('Núcleo local','<span class="badge good">Disponível</span>','<p>Produtos, kits, depósitos, lançamentos, reservas, pedidos, compras, contas e histórico podem ser testados aqui. Os registros persistem neste computador.</p>')}${panel('Bling','<span class="badge dim">Referência de leitura separada</span>','<p>A cópia de conferência vem do espelho real do Davinci. Ela não sobrescreve o nosso estoque. As credenciais permanecem no servidor; confira a abrangência em Conferência da origem.</p>')}${panel('Contas e etiquetas','<span class="badge dim">Próxima etapa</span>','<p>Autorizações por canal, anúncios, pedidos reais, publicação de estoque, Upseller e logística precisam de conectores e validação próprios antes da ativação.</p>')}${panel('Fiscal','<span class="badge dim">Próxima etapa</span>','<p>Emissão, autorização, rejeição, cancelamento e documentos fiscais serão tratados em ambiente apropriado. Nenhum botão daqui emite nota fiscal.</p>')}</div>`;
}

const flowNames={processed:'Aplicado localmente',received:'Recebido',ignored:'Ignorado com registro',deferred:'Aguardando pedido',review:'Conferir',preview:'Prévia · não enviada',blocked:'Bloqueada',superseded:'Substituída'};
const flowReasons={cancellation_policy_review:'Cancelamento da conta exige conferência; reserva preservada',cancellation_review_pending:'Cancelamento anterior aguarda conferência',store_policy_review:'Conferir identidade e regra de importação da conta',source_stock_disabled:'Publicação de estoque desativada na origem',store_policy_pending:'Conferir política da conta e autoridade de estoque',opening_reservation_review:'Conferir reserva de abertura',insufficient_stock:'Saldo insuficiente',order_not_received:'Aguarda confirmação do pedido',invalid_transition:'Conferir situação atual',terminal_order:'Pedido já encerrado',stale_event:'Evento anterior ao já aplicado',catalog_review:'Conferir cadastro',stock_review:'Conferir saldo',missing_structure:'Composição pendente',listing_identity_review:'Vínculo do anúncio não é único',status_mapping_review:'Situação sem mapeamento confirmado',dispatch_reconciliation:'Conferir despacho ou estoque de fulfillment',currency_review:'Conferir moeda',outside_requested_window:'Retornado fora da janela solicitada · não aplicado'};
const flowBadge=s=>`<span class="badge ${s==='processed'?'good':['review','blocked','deferred'].includes(s)?'warn':'dim'}">${esc(flowNames[s]||s)}</span>`;
const flowReason=s=>esc(flowReasons[s]||s||'—');
function channels(){
  const f=state.channels||{routes:0,stores:0,bindings:[],inbox:[],intents:[],inbox_counts:{},provider_reads:[]};
  const now=new Date(Date.now()-new Date().getTimezoneOffset()*60000).toISOString().slice(0,19);
  const stores=`<option value="loja-simulacao" data-channel="ml">Loja de simulação</option>`+(f.bindings||[]).map(s=>`<option value="${esc(s.id)}" data-channel="${esc(s.channel)}">${esc(s.name)} · ${esc(s.channel)}</option>`).join('');
  const reads=(f.provider_reads||[]).map(r=>`<tr><td>${when(r.captured_at)}</td><td>Mercado Livre<small>${esc(f.bindings.find(s=>s.id===r.integration_id)?.name||r.integration_id)}</small></td><td>${r.orders_observed} retornados / ${r.total_eligible??'—'} informados pela busca</td><td>${r.failures.length?'<span class="badge warn">Leitura parcial ou indisponível</span>':'<span class="badge good">Leitura direta confirmada</span>'}<small>${r.calls.length} chamadas GET · sem renovação de token</small></td><td>${r.results.map(i=>`${esc(i.order_id)} · ${flowBadge(i.status)}<small>${flowReason(i.code)}</small>`).join('')||'Sem pedidos na janela'}</td></tr>`).join('');
  return `<div class="stats"><div class="stat"><span>Vínculos preparados</span><strong>${qty(f.routes)}</strong><small>Metadados para conferência</small></div><div class="stat"><span>Contas com vínculos</span><strong>${qty(f.stores)}</strong><small>Não comprova autorização atual</small></div><div class="stat"><span>Eventos aplicados</span><strong>${f.inbox_counts?.processed||0}</strong><small>Somente no banco próprio</small></div><div class="stat"><span>Envio às contas</span><strong class="status-word">Desligado</strong><small>Prévias sem transmissão</small></div></div>`+
  panel('Preparação dos anúncios','Os vínculos são copiados da referência por identificador de produto, conta, anúncio e variação. Cada movimento próprio pode gerar uma nova prévia de disponível para o produto e seus kits.',`<div class="form-footer"><span>Políticas por conta, depósito e troca de autoridade ainda precisam de validação.</span><button type="button" data-flow-action="prepare-routes">Preparar vínculos locais</button></div>`)+
  panel('Leituras diretas dos canais','Consulta pontual ao canal, sem passar pelo Bling. Ainda não é recebimento contínuo ou webhook ativo.',table(['Quando','Canal / conta','Cobertura','Resultado','Pedidos observados'],reads||empty(5,'Nenhuma consulta direta registrada nesta base.')))+
  panel('Simular chegada de evento','Use este formulário para testar a recepção local. A confirmação reserva peças; o cancelamento libera a reserva; o despacho baixa o físico. Pedidos anteriores à abertura ficam para conciliação.',`<form id="channel-event-form"><div class="forms"><label>Conta<select name="store" id="event-store">${stores}</select></label><label>Canal<input name="channel" value="ml" required maxlength="120"></label><label>Número do pedido<input name="external_id" value="FLUXO-${state.orders.length+1}" required maxlength="120"></label><label>Identificador do evento<input name="event_id" value="evt-${crypto.randomUUID()}" required maxlength="120"></label><label>Situação<select name="event_type"><option value="order.confirmed">Pagamento confirmado · reservar</option><option value="order.cancelled">Cancelado · liberar</option><option value="order.shipped">Despachado · baixar físico</option></select></label>${depotField()}<label>Pedido criado em<input name="order_created_at" type="datetime-local" step="1" value="${now}" required></label><label>Evento ocorrido em<input name="occurred_at" type="datetime-local" step="1" value="${now}" required></label></div>${itemsForm()}<div class="form-footer"><span>Repetir o mesmo evento mantém um único efeito. Itens são usados na confirmação.</span><button>Receber evento de teste</button></div></form>`)+
  panel('Entrada durável de eventos','Últimos 100 eventos, com origem, tentativas e motivo. Retomar pendências não duplica operações já confirmadas.',`<div class="form-footer"><span>Despacho sem pedido aguarda; cancelamento após despacho exige conferência.</span><button type="button" class="secondary" data-flow-action="recover">Retomar pendências locais</button></div>`+table(['Recebido em','Pedido / conta','Evento / origem','Situação','Tentativas / motivo'],f.inbox.map(i=>`<tr><td>${when(i.received_at)}</td><td><strong>${esc(i.external_id)}</strong><small>${esc(i.channel)} · ${esc(f.bindings.find(s=>s.id===i.store)?.name||i.store)}</small></td><td>${esc(i.payload.event_type)}<small>${i.source==='provider_read'?'Consulta direta ao canal':'Simulação local'} · ${esc(i.event_id)}</small></td><td>${flowBadge(i.status)}</td><td>${i.attempts}<small>${flowReason(i.outcome?.code)}</small></td></tr>`).join('')||empty(5,'Os eventos recebidos aparecerão aqui.')))+
  panel('Prévias de estoque por anúncio','Últimas 100 prévias. Mudanças nas peças recalculam os kits dependentes e substituem a prévia anterior. Quantidades são inteiras nesta etapa; a política de cada conta ainda será homologada.',table(['Quando / operação','Conta / anúncio','Produto','Disponível previsto','Situação / motivo'],f.intents.map(i=>`<tr><td>${when(i.created_at)}<small>${esc(i.operation_key)}</small></td><td><strong>${esc(i.store_name)}</strong><small>${esc(i.channel)} · ${esc(i.external_id)}${i.variation_id?' / '+esc(i.variation_id):''}</small></td><td>${esc(i.sku)}</td><td class="num">${qty(i.quantity)}</td><td>${flowBadge(i.status)}<small>${flowReason(i.reason)}</small></td></tr>`).join('')||empty(5,'Após preparar os vínculos, um movimento local gera prévias para os anúncios afetados.')));
}

function parity(){
  const p=state.parity;
  if(!p)return panel('Referência REA','', '<p>Carregando os contratos funcionais.</p>');
  const labels={tested_local:'Testado localmente',partial:'Parcial',mapped:'Mapeado',not_used:'Não usado no Bling'};
  return panel('Critério de equivalência','A implementação acompanha o comportamento observado. As regras internas não reveladas pelo levantamento permanecem como pendências explícitas.',`<div class="source-line">${esc(p.scope)}<br>Levantamento de ${esc(p.basis_date)} · revisão do REA <span class="small-code">${esc(p.rea_commit.slice(0,12))}</span></div>`)+
  panel('Acompanhamento por módulo','Testado localmente indica o recorte descrito, sem declarar substituição completa do módulo em produção.','<div class="parity-table">'+table(['Módulo / situação','Comportamento observado','O que ainda falta'],p.contracts.map(c=>`<tr><td><strong>${esc(c.module)}</strong><small><span class="badge ${c.status==='tested_local'?'good':c.status==='partial'?'warn':'dim'}">${labels[c.status]}</span></small></td><td>${esc(c.behavior)}<small>${c.assets.map(a=>esc(a.path.split('/').pop())+' · '+esc(a.sha256.slice(0,12))).join('<br>')}</small></td><td>${esc(c.remaining)}</td></tr>`).join(''))+'</div>')+
  panel('Rastreabilidade','Os arquivos analisados, seus resumos e testes estão preservados no repositório.',`<p class="small-code">${p.evidence_ids.map(esc).join('<br>')}</p>`);
}

async function flowAction(action,payload={}){
  if(busy)return;
  busy=true;content.classList.add('busy');
  try{
    const response=await fetch('/api/erp-local/channels/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-ERP-Local':'1'},body:JSON.stringify(payload)});
    const result=await response.json();
    if(!response.ok)throw new Error(result.message||'Não foi possível registrar a ação local.');
    await refresh();
    message(action==='events'?`${flowNames[result.status]||result.status}. ${result.outcome?.code?flowReasons[result.outcome.code]||result.outcome.code:'Registro preservado no banco próprio.'}`:'Preparação local concluída. Nenhuma atualização enviada às contas.');
  }catch(e){message(e.message,true);}finally{busy=false;content.classList.remove('busy');}
}

function render() {
  if(ordemEspera())return; // M-466: com uma linha do Layout na mão, o desenho espera soltar
  // M-258: só as abas da pessoa (product-movement.js, movSoRender), nada do state.
  if(erpNivel==='movimentacao'){movSoRender();return;}
  const [title,sub]=titles[page];
  const homologSince=state.homolog?new Date(state.homolog.started_at).toLocaleString('pt-BR',{dateStyle:'short',timeStyle:'short'}):'';
  const consulta=!!state.consulta?.active;
  document.body.classList.toggle('consulta',consulta);
  document.getElementById('environment').classList.toggle('consulta',consulta);
  document.getElementById('environment').classList.toggle('homolog',!consulta&&!!state.homolog);
  for(const [id,text] of [['foot-title',consulta?'Consulta':state.homolog?'Homologação':'Banco local separado'],['foot-note',consulta?(state.consulta.stock_bridge===false?'O Bling manda nos pedidos até a troca; o estoque e o cadastro de produtos já se alteram aqui':state.consulta.commands?.includes('product.update')?'O Bling manda em estoque e pedidos até a troca; o cadastro de produtos já se altera aqui':'O Bling manda até a troca; aqui só se consulta'):state.homolog?'Pedidos reais a cada minuto; nada sai daqui':'Testes sem movimentar as contas']]){const el=document.getElementById(id);if(el)el.textContent=text;}
  document.getElementById('environment').textContent=consulta?(state.consulta.stock_bridge===false?'CONSULTA · O Bling manda nos pedidos até a troca · O estoque e o cadastro de produtos já se alteram aqui':state.consulta.commands?.includes('product.update')?'CONSULTA · O Bling manda em estoque e pedidos até a troca · O cadastro de produtos já se altera aqui':'CONSULTA · O Bling manda em estoque, pedidos e cadastro até a troca · Aqui só se consulta: alterações são feitas no Bling')+(stateAt?' · Atualizado às '+stateAt.toLocaleTimeString('pt-BR',{hour:'2-digit',minute:'2-digit'}):''):state.homolog?`HOMOLOGAÇÃO · Cópia da base real desde ${homologSince} · Pedidos das contas chegam a cada minuto · Nada sai para contas, Bling ou SEFAZ`:page==='reference'?'REFERÊNCIA REAL · Somente leitura · Bling segue operando':state.catalog_import?'NÚCLEO PRÓPRIO · Carga inicial real · Operações locais sem envio às contas':'SIMULAÇÃO LOCAL · Dados fictícios · Nenhuma conta conectada';
  document.getElementById('title').textContent=title;
  document.getElementById('subtitle').textContent=sub;
  document.querySelectorAll('nav [data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===page));
  // M-362: o que está digitado no cadastro do produto e ainda não foi salvo passa por qualquer redesenho.
  productDraftTake();
  content.innerHTML=({inicio:inicioPage,overview,access:accessPage,inbound:inboundPage,guides:guidesPage,companies:companiesPage,products,contacts:contactsPage,cash_register:cashRegisterPage,pos:posPage,proposals:proposalsPage,returns:returnsPage,deposits:depositsPage,sellers:sellersPage,commissions:commissionsPage,price_lists:priceListsPage,categories:categoriesPage,production:productionPage,payment_methods:paymentMethodsPage,inventory:inventoryPage,stock,orders,purchases,accounts,history:historyPage,connections,reference,channels,parity,costs:costsPage,fiscal:fiscalPage,logistics:logisticsPage,release:releasePage,integrations:integrationsWithIngest}[page])();
  applyBlingLayout();
  productDraftPut();
  resumoDesenho(); // M-369: o resumo do estoque aberto na aba Envio
  regrasDesenho(); // M-372: a janela "Regras de prioridade"
  if(page==='accounts')applyPayablesFilter();
  // M-115: a largura mínima da lista (as colunas à vista do Layout) e o menu aberto dentro da janela.
  // M-162: e, nas abas Anúncios / Produto x Anúncio, a largura da tabela e os menus (listings-tab.js).
  if(page==='products'){p2ListSize();fitBarMenu();anunciosAfterRender();}
  // M-256: a aba Movimentação acerta largura, menu e foco (e sabe quando a pessoa entra nela).
  if(typeof movAfterRender==='function')movAfterRender();
  // 07/12/2026 (M-634): e a aba Conferência (menu, foco e a marca de quando a pessoa entra nela).
  if(typeof confAfterRender==='function')confAfterRender();
  // M-176…M-179: a largura da lista do Pedidos 2 e o menu aberto; fora dela, o painel de 480px fecha.
  if(page==='orders')pvAfterRender();else pvPainelFechar();
}

function message(value,error=false) {
  notice.textContent=value; notice.hidden=false;notice.classList.toggle('error',error);notice.classList.remove('is-cinza');
}

let stateAt=null;
async function refresh() {
  // M-300: na tela Estoque, a marca da rota leve do saldo (product-stock.js) vem antes do state, até 1 s:
  // o que mudar depois dela chega sozinho, sem ler o state de novo. Nas outras, nada muda (sem espera).
  // M-363: na 1ª leitura dela, as tags de envio vêm junto (product-list.js; até 3 s).
  const tags=p2TagsAntes();
  let marca=stockMarcaAntes();if(typeof marca?.then==='function')marca=await marca;
  let lido;
  try{
    const response=await fetch('/api/erp-local/state');
    if(!response.ok) throw new Error('Não foi possível ler o banco local.');
    lido=await response.json();if(tags)await tags;
  }finally{stockMarcaDepois(marca,lido);}
  state=lido;stateAt=new Date();window.erpConsulta=state.consulta||null;applyAccessMenus();if(page==='stock'&&selectedStockSku)stockHistory=null;render();updateReferenceAge();
  if(page==='stock'&&selectedStockSku)await loadStockHistory();
  // Produtos 2 (M-42): o produto aberto à direita continua aberto e relê os lançamentos.
  if(page==='products'&&sideStockSku&&!editingProduct)await loadSideStock().catch(()=>{});
  // The store sales list is fetched apart: refreshed too, the old one stays until the new arrives.
  if(page==='orders'&&salesView==='store'&&!storeSaleDetail)loadStoreSales();
}

// O envio de um comando: a mesma chave até vir uma resposta, para repetir sem gravar duas vezes (command e, desde a
// M-362, o Fechar do cadastro do produto). Resposta que não é JSON vira erro, com o status dela.
async function commandSend(kind,payload,signal) {
  const signature=JSON.stringify([kind,payload]);
  let pending={};
  try {pending=JSON.parse(sessionStorage.getItem('erp-local-pending')||'{}');}catch{}
  const operation_key=pending[signature]||crypto.randomUUID();
  pending[signature]=operation_key;
  sessionStorage.setItem('erp-local-pending',JSON.stringify(pending));
  const response=await fetch('/api/erp-local/commands',{method:'POST',headers:{'Content-Type':'application/json','X-ERP-Local':'1'},body:JSON.stringify({operation_key,kind,payload}),signal});
  let result;
  try {result=await response.json();}catch(error){throw Object.assign(error,{status:response.status});}
  if(response.ok||response.status<500){delete pending[signature];sessionStorage.setItem('erp-local-pending',JSON.stringify(pending));}
  // 02/12/2026: o produto inteiro que o cadastro guarda por um minuto (fullProducts) fica velho
  // depois de qualquer comando respondido. Sem largar a cópia, o estado relido repunha o produto
  // com a versão antiga e o salvamento seguinte, dentro do minuto, era recusado ("O produto
  // mudou. Atualize antes de salvar."): visto em produção no primeiro dia do cadastro liberado.
  if(typeof fullProducts!=='undefined')for(const sku of Object.keys(fullProducts))delete fullProducts[sku];
  return {response,result};
}

async function command(kind,payload) {
  if(busy)return;
  busy=true;content.classList.add('busy');
  try {
    const {response,result}=await commandSend(kind,payload);
    // Recusado porque o produto mudou (outra pessoa salvou no meio): a tela relê na hora, para o
    // cadastro aberto mostrar o produto de agora e o próximo salvamento valer.
    if(!response.ok&&result.code==='product_conflict')await refresh().catch(()=>{});
    if(!response.ok)throw new Error(result.message||'Confira os campos da operação.');
    await refresh(); message(result.replayed?'Operação já confirmada; nenhum efeito foi duplicado.':'Operação confirmada no banco local.');return result;
  } catch(error) {message(error.message||'Falha local. Repita a mesma ação para conferir seu resultado.',true);}
  finally{busy=false;content.classList.remove('busy');}
}

function formItems(form) {
  return [...form.querySelectorAll('[data-items] > .item-line')].map(row=>({sku:row.querySelector('[name=sku]').value,quantity:row.querySelector('[name=quantity]').value,unit_price:row.querySelector('[name=unit_price]')?.value||'0'}));
}

document.addEventListener('click',event=>{
  const flow=event.target.closest('[data-flow-action]');
  if(flow){flowAction(flow.dataset.flowAction);return;}
  const nav=event.target.closest('[data-page]');
  // M-693: entrar no Pedidos pelo menu da esquerda abre sempre na subaba Pedidos.
  if(nav){page=nav.dataset.page;if(page==='orders'&&typeof pvSubabaDoMenu==='function')pvSubabaDoMenu();notice.hidden=true;render();if(page==='reference')loadReference().catch(e=>message(e.message,true));return;}
  const refKind=event.target.closest('[data-reference-kind]');
  if(refKind){referenceKind=refKind.dataset.referenceKind;referenceOffset=0;loadReference().catch(e=>message(e.message,true));return;}
  const refOffset=event.target.closest('[data-reference-offset]');
  if(refOffset){referenceOffset=Number(refOffset.dataset.referenceOffset);loadReference().catch(e=>message(e.message,true));return;}
  const catOffset=event.target.closest('[data-catalog-offset]');
  if(catOffset){catalogOffset=Number(catOffset.dataset.catalogOffset);render();return;}
  if(event.target.closest('#reference-refresh')){refreshReference();return;}
  const add=event.target.closest('[data-add-item]');
  if(add){add.parentElement.querySelector('[data-items]').insertAdjacentHTML('beforeend',itemLine(add.dataset.components==='true',add.dataset.simple==='true'));updateSaleTotal();updateProposalTotal();return;}
  const remove=event.target.closest('[data-remove-item]');
  if(remove){const row=remove.closest('.item-line');if(row.parentElement.children.length>1||row.closest('#proposal-form')||row.closest('[data-product-section=structure]'))row.remove();updateSaleTotal();updateProposalTotal();return;}
  const action=event.target.closest('[data-command]');
  if(action){const payload={id:action.dataset.id};if(action.dataset.command==='order.situation')payload.status=action.dataset.targetStatus;if(action.dataset.command==='order.return')payload.destination=document.getElementById('return-'+action.dataset.id).value;command(action.dataset.command,payload);}
});
document.addEventListener('change',event=>{
  if(event.target.id==='event-store')document.querySelector('#channel-event-form [name=channel]').value=event.target.selectedOptions[0].dataset.channel;
  if(event.target.matches('select[name=sku]')){const row=event.target.closest('.item-line');const price=row?.querySelector('input[name=unit_price]');const product=state.products.find(p=>p.sku===event.target.value);if(price)price.value=(row.dataset.priceKind==='cost'?product?.cost_price:'')??(product?.origin?'':'10.00');}
  if(event.target.matches('select[name=sku]')){updateSaleTotal();updateProposalTotal();}
  if(event.target.id==='product-kind')document.getElementById('components-block').hidden=event.target.value!=='kit';
  if(event.target.id==='stock-type')document.getElementById('destination-block').hidden=event.target.value!=='T';
});
document.addEventListener('submit',event=>{
  event.preventDefault();
  const form=event.target, payload=Object.fromEntries(new FormData(form));
  if(form.getAttribute('id')==='catalog-search'){catalogQuery=payload.query;catalogOffset=0;render();return;}
  if(form.getAttribute('id')==='reference-search'){referenceQuery=payload.query;referenceOffset=0;loadReference().catch(e=>message(e.message,true));return;}
  if(form.getAttribute('id')==='channel-event-form'){
    const eventPayload=Object.fromEntries(['channel','store','event_id','external_id','event_type','depot'].map(k=>[k,payload[k]]));
    flowAction('events',{...eventPayload,order_created_at:new Date(payload.order_created_at).toISOString(),occurred_at:new Date(payload.occurred_at).toISOString(),items:payload.event_type==='order.confirmed'?formItems(form):[]});return;
  }
  if(form.getAttribute('id')==='product-form'){
    command('product.create',{sku:payload.product_sku,name:payload.name,kind:payload.kind,cost_price:payload.cost_price,unit:payload.unit,gtin:payload.gtin,gtin_tax:payload.gtin_tax,components:payload.kind==='kit'?formItems(form).map(({sku,quantity})=>({sku,quantity})):[]});
  }else if(form.getAttribute('id')==='stock-form'){for(const k of ['unit_cost','purchase_price'])if(payload.type==='T'||payload[k]==='')delete payload[k];command(payload.type==='T'?'stock.transfer':'stock.post',payload);}
  else if(form.getAttribute('id')==='depot-form')command('depot.create',payload);
  else if(form.getAttribute('id')==='order-form')submitSaleForm(form);
  else if(form.getAttribute('id')==='purchase-form')submitPurchaseForm(form);
});
document.getElementById('refresh').addEventListener('click',()=>refresh().then(()=>page==='reference'?loadReference():null).catch(e=>message(e.message,true)));
let referenceKind='products', referenceQuery='', referenceOffset=0, referenceData=null;
let catalogQuery='', catalogOffset=0;
// Título limpo (30/11/2026): a busca acha também pela Cor e pela Condição do produto (p2SearchExtra,
// product-list.js); o nome inteiro (o do Bling) continua valendo. Sem busca, nada é lido a mais.
// M-488 (05/12/2026): sem as etiquetas do Bling (details.tags saiu do cadastro); código, nome e GTIN ficam.
const catalogMatches=()=>{const query=catalogQuery.toLowerCase();return sortCatalog(state.products.filter(p=>(!query||(p.sku+' '+p.name+' '+(p.details?.gtin||'')+' '+p2SearchExtra(p)).toLowerCase().includes(query))&&productFilterMatches(p)));};
const catalogSlice=()=>catalogMatches().slice(catalogOffset,catalogOffset+100);
function catalogControls(){
  const count=catalogMatches().length;
  return `<form id="catalog-search" class="reference-controls"><input name="query" aria-label="Pesquisar catálogo local" value="${esc(catalogQuery)}" placeholder="Pesquisar por SKU ou nome"><button class="secondary">Pesquisar</button></form><div class="reference-pager"><span>${Math.min(catalogOffset+1,count)}–${Math.min(catalogOffset+100,count)} de ${count} produtos na base própria</span><div><button class="action" data-catalog-offset="${Math.max(0,catalogOffset-100)}" ${catalogOffset===0?'disabled':''}>Anterior</button><button class="action" data-catalog-offset="${catalogOffset+100}" ${catalogOffset+100>=count?'disabled':''}>Próxima</button></div></div>`;
}
const referenceLabels={products:'Produtos',components:'Composições',orders:'Pedidos recentes',links:'Anúncios',integrations:'Autorizações cadastradas',stores:'Contas'};
function referenceTable(){
  if(!referenceData)return '<p class="muted">Carregando a cópia local da origem…</p>';
  const rows=referenceData.items;
  let heads,body;
  if(referenceKind==='products'){
    heads=['SKU / produto','Situação / formato','Físico na origem','Disponível na origem','Atualização do espelho'];
    body=rows.map(p=>`<tr><td><strong>${esc(p.sku)}</strong><small>${esc(p.name)}</small></td><td>${esc(p.situacao||'—')} · ${esc(p.formato||'—')}</td><td class="num">${qty(p.saldo_fisico)}</td><td class="num">${qty(p.saldo_virtual_total)}</td><td>${p.updated_at?when(p.updated_at):'—'}</td></tr>`).join('');
  }else if(referenceKind==='components'){
    heads=['Produto composto no Bling','Componente no Bling','Quantidade','Composição capturada em'];
    body=rows.map(p=>`<tr><td>${esc(p.kit_bling_product_id)}</td><td>${esc(p.component_bling_product_id)}</td><td>${qty(p.quantity)}</td><td>${p.synced_at?when(p.synced_at):'—'}</td></tr>`).join('');
  }else if(referenceKind==='orders'){
    heads=['Pedido / número no marketplace','Conta / situação registrada','Itens','Total','Atualização do espelho'];
    body=rows.map(p=>`<tr><td><strong>${esc(p.number)}</strong><small>${esc(p.store_number)}</small></td><td>${esc(p.store||'—')}<small>${esc(p.situation||'—')}${p.conflicting_situations?' · conferir situações':''}</small></td><td>${p.items.map(i=>`${qty(i.quantity)} × ${esc(i.sku||i.product_id||'sem SKU')}`).join('<br>')}</td><td>${p.total===null?'—':brl(p.total)}</td><td>${p.updated_at?when(p.updated_at):'—'}</td></tr>`).join('');
  }else if(referenceKind==='links'){
    heads=['Canal / anúncio','SKU externo','Título','Saldo / preço registrados','Última sincronização'];
    body=rows.map(p=>`<tr><td><strong>${esc(p.platform)}</strong><small>${esc(p.external_id)}</small></td><td>${esc(p.external_sku||'—')}</td><td>${esc(p.listing_title||'—')}</td><td>${qty(p.stock)} · ${p.price===null?'—':brl(p.price)}</td><td>${p.last_sync_at?when(p.last_sync_at):'—'}</td></tr>`).join('');
  }else if(referenceKind==='integrations'){
    heads=['Canal / nome','Estado cadastrado','Credencial no servidor','Último teste registrado','Arquivo'];
    body=rows.map(p=>`<tr><td><strong>${esc(p.platform)}</strong><small>${esc(p.name)}</small></td><td>${esc(p.status)}</td><td>${p.credentials_present?'Presente · não copiada':'Ausente'}</td><td>${p.last_test_at?`${p.last_test_ok?'OK':'Falhou'} · ${when(p.last_test_at)}`:'Sem teste registrado'}</td><td>${p.archived_at?'Arquivada':'Não arquivada'}</td></tr>`).join('');
  }else{
    heads=['Conta','Canal','Estado cadastrado','Loja no Bling','Atualização'];
    body=rows.map(p=>`<tr><td><strong>${esc(p.name)}</strong></td><td>${esc(p.marketplace)}</td><td>${esc(p.status)}</td><td>${esc(p.bling_store_id||'—')}</td><td>${p.updated_at?when(p.updated_at):'—'}</td></tr>`).join('');
  }
  return table(heads,body||empty(heads.length,'Nenhum registro corresponde à pesquisa.'))+`<div class="reference-pager"><span>${Math.min(referenceOffset+1,referenceData.total)}–${Math.min(referenceOffset+50,referenceData.total)} de ${referenceData.total}</span><div><button class="action" data-reference-offset="${Math.max(0,referenceOffset-50)}" ${referenceOffset===0?'disabled':''}>Anterior</button><button class="action" data-reference-offset="${referenceOffset+50}" ${referenceOffset+50>=referenceData.total?'disabled':''}>Próxima</button></div></div>`;
}
function reference(){
  const info=state.reference||{}, snap=info.snapshot;
  if(!snap)return panel('Referência ainda não carregada','', '<p class="muted">O núcleo próprio pode ser testado sem conexão. A carga inicial real requer a configuração de leitura.</p>');
  return panel('Origem para conferência','A referência é atualizada separadamente; ela não sobrescreve os saldos calculados pelo nosso ERP.',`<div class="source-line">Captura da origem: <strong>${when(snap.captured_at)}</strong> · ${snap.active_products} produtos ativos, ${snap.counts.products} incluindo histórico.<br>Pedidos dos últimos ${snap.coverage.orders_window_days} dias: ${snap.counts.orders} de ${snap.coverage.orders_eligible}. Vínculos: ${snap.counts.links} de ${snap.coverage.links_total}.<br>Atualização de conferência a cada 5 minutos enquanto este processo estiver aberto. Isso não comprova recebimento instantâneo de eventos do Bling.</div>${info.last_attempt&&!info.last_attempt.ok?'<p class="origin-note">A última atualização falhou. A cópia anterior continua disponível.</p>':''}<div class="form-footer"><button id="reference-refresh" ${!info.configured?'disabled':''}>Atualizar referência de leitura</button></div><div class="reference-tabs">${Object.entries(referenceLabels).map(([kind,label])=>`<button data-reference-kind="${kind}" class="${kind===referenceKind?'active':''}">${label} · ${snap.counts[kind]}</button>`).join('')}</div><form id="reference-search" class="reference-controls"><input name="query" aria-label="Pesquisar referência" value="${esc(referenceQuery)}" placeholder="Pesquisar na cópia da origem"><button class="secondary">Pesquisar</button></form>${referenceTable()}`);
}
async function loadReference(){
  referenceData=null;
  if(page==='reference')render();
  const response=await fetch('/api/erp-local/reference/'+referenceKind+'?'+new URLSearchParams({q:referenceQuery,offset:referenceOffset,limit:50}));
  if(!response.ok)throw new Error('Não foi possível ler a referência local.');
  referenceData=await response.json();
  if(page==='reference')render();
}
async function refreshReference(){
  const button=document.getElementById('reference-refresh');
  if(button)button.disabled=true;
  message('Atualizando apenas a referência de leitura. O saldo próprio permanece preservado.');
  try{
    const response=await fetch('/api/erp-local/reference-refresh',{method:'POST',headers:{'Content-Type':'application/json','X-ERP-Local':'1'},body:'{}'});
    const result=await response.json();
    if(!response.ok)throw new Error(result.message||'A origem não respondeu.');
    await refresh();await loadReference();message('Referência atualizada. Nenhum saldo do núcleo próprio foi sobrescrito.');
  }catch(e){message(e.message,true);if(button)button.disabled=false;}
}

// The opening plays while the state loads; it leaves once the screen has content (or the error is
// on screen), never before the mark is drawn.
const openingSince=performance.now();
function openingDone(){const el=document.getElementById('abertura');if(!el)return;setTimeout(()=>el.classList.add('pronta'),Math.max(0,1300-(performance.now()-openingSince)));}
// M-258 (nivel.js): atrás do portão, o /me decide o nível antes de desenhar. Fora dele, como sempre.
async function erpAbrir(){
  if(erpNivel==='completo'){refresh().catch(e=>message(e.message,true)).finally(openingDone);return;}
  document.querySelector('[data-erp-nivel-erro]')?.remove();
  let me,ok=false;
  try{const r=await fetch('/api/auth/me',{credentials:'same-origin',headers:{Accept:'application/json'}});if(r.ok){me=await r.json();ok=true;}}catch(_){ok=false;}
  if(!ok){erpNivelAviso('Não foi possível abrir a tela.',true);openingDone();return;}
  document.body.classList.remove('erp-nivel-lendo');
  if(me?.erp===true){
    // navigation.js (o último script) pode ainda não ter rodado: quando rodar, ele mesmo faz isto (erpNivel já é 'completo').
    erpNivel='completo';erpNivelAvisar('completo');if(typeof erpAbrirCompleto==='function')erpAbrirCompleto();
    refresh().catch(e=>message(e.message,true)).finally(openingDone);return;
  }
  if(me?.erp_movimentacao===true||me?.erp_produtos===true||me?.erp_pedidos===true){erpNivel='movimentacao';erpPessoa=erpPessoaDe(me);erpNivelAvisar('movimentacao');movSoAbrir();openingDone();return;}
  erpNivel='nenhum';erpNivelAvisar('nenhum');document.body.classList.add('so-movimentacao');erpNivelAviso(MOV_SEM_ACESSO,false);openingDone();
}
// Sem resposta do /me (com "Tentar de novo") ou sem acesso: no lugar da tela, nada mais.
function erpNivelAviso(texto,deNovo){
  content.innerHTML=`<p class="lst-erro" role="alert" data-erp-nivel-erro>${esc(texto)}${deNovo?' <button type="button" class="lst-link" data-erp-nivel-retry>Tentar de novo</button>':''}</p>`;
}
document.addEventListener('click',e=>{if(e.target?.closest?.('[data-erp-nivel-retry]')&&erpNivel===null)erpAbrir();});
erpAbrir();
// In consulta the ERP follows Bling every minute, so the page follows too: once a minute, while
// the tab is visible and nobody is typing or has a window open over the page. M-362: nor while the
// product being edited has changes not saved yet.
setInterval(()=>{
  if(!state?.consulta?.active||document.hidden||busy||p2Dirty())return;
  const focused=document.activeElement;
  if(focused&&['INPUT','SELECT','TEXTAREA'].includes(focused.tagName))return;
  if(document.querySelector('[role=dialog],.occ-backdrop'))return;
  refresh().catch(()=>{});
},60000);

function updateReferenceAge(){
  const element=document.getElementById('reference-age');
  if(element)element.textContent=state?.reference?.snapshot?'Conferência: '+when(state.reference.snapshot.captured_at):'';
}
setInterval(async()=>{
  if(!state?.reference?.configured)return;
  try{
    const response=await fetch('/api/erp-local/reference');
    if(!response.ok)return;
    const info=await response.json();
    const changed=info.snapshot?.captured_at!==state.reference.snapshot?.captured_at;
    state.reference=info;updateReferenceAge();
    if(changed&&page==='reference')await loadReference();
  }catch{}
},30000);
