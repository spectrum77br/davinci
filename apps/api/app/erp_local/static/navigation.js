// Back one step: every change of page, tab or opened record is a step in the browser history, so
// the browser's back (and the Voltar button) returns to where the person was, not to the start.
// Filters, searches and the minute refresh are not steps. The page name stays in the address
// (#pagina), so F5 reopens the same page.
// M-693 (10/12/2026): a subaba da tela Pedidos (Gerente | Logística | Manutenção | Pedidos | Reembolsos, pedidos2.js:
// pvSubaba) também é um passo, como salesView: o Voltar volta à subaba de antes. M-792 (11/12/2026): F5 e a porta da
// tela (menu) abrem na subaba de entrada (o Gerente, ou a 1ª que a pessoa vê); o pedido do endereço, na Pedidos.
const navigationSteps=[];
let navigationIndex=-1, navigationRestoring=false;
function navigationPlace(){
  return {page,productsView,editingProduct,productEditTab,salesView,storeSaleDetail,pvSubaba,editingSale,logisticsView,selectedShipment,
    integrationTab,selectedPolicy,selectedStockSku,contactEditing,depotEditing,categoryEditing,priceListEditing,paymentEditing,
    productionEditing,proposalEditing,sellerEditing,purchaseEditing,selectedReturn,inboundOpen,cashSelected,referenceKind};
}
function navigationRestore(p){
  ({page,productsView,editingProduct,productEditTab,salesView,storeSaleDetail,pvSubaba,editingSale,logisticsView,selectedShipment,
    integrationTab,selectedPolicy,selectedStockSku,contactEditing,depotEditing,categoryEditing,priceListEditing,paymentEditing,
    productionEditing,proposalEditing,sellerEditing,purchaseEditing,selectedReturn,inboundOpen,cashSelected,referenceKind}=p);
}
function navigationSame(a,b){return !!a&&!!b&&Object.keys(a).every(k=>a[k]===b[k]);}
function navigationButton(){const b=document.getElementById('back');if(b)b.disabled=navigationIndex<=0;}
function navigationRecord(){
  if(navigationRestoring||!state)return;
  const place=navigationPlace(),address='#'+encodeURIComponent(place.page);
  if(navigationIndex<0){
    navigationSteps.length=0;navigationSteps.push(place);navigationIndex=0;
    try{history.replaceState({erpStep:0},'',address);}catch{}
  }else if(!navigationSame(place,navigationSteps[navigationIndex])){
    navigationSteps.length=navigationIndex+1;navigationSteps.push(place);navigationIndex++;
    try{history.pushState({erpStep:navigationIndex},'',address);}catch{}
  }
  navigationButton();
}
const navigationBaseRender=render;
render=function(){navigationBaseRender();navigationRecord();};
// M-362 (03/12/2026): voltar com mudança não salva no cadastro do produto: o navegador já andou, então volta para
// onde estava, pergunta (productMayLeave) e, se a pessoa seguir, anda de novo. Outra aba do mesmo cadastro não pergunta.
let navigationHeld=false;
function navigationHold(step){
  const place=navigationSteps[step];
  if(navigationHeld){navigationHeld=false;if(step===navigationIndex)return true;}
  const fails=productAutoMark();productBlur();
  // M-372: com a janela "Regras de prioridade" mexida, outra aba do mesmo cadastro pergunta só por ela.
  const mesmo=place.page==='products'&&place.editingProduct===editingProduct;
  if(!(mesmo?regrasMudou():productUnsaved()))return false;
  navigationHeld=true;history.go(navigationIndex-step);
  (mesmo?regrasSair():productMayLeave(false,fails)).then(go=>{
    if(!go)return;
    if(step<navigationIndex&&navigationSteps[step]===place)history.go(step-navigationIndex);
    else{navigationRestore(place);render();}
  });
  return true;
}
window.addEventListener('popstate',e=>{
  const step=e.state&&e.state.erpStep;
  if(typeof step!=='number'||!navigationSteps[step]||navigationHold(step))return;
  navigationIndex=step;navigationRestoring=true;
  try{notice.hidden=true;navigationRestore(navigationSteps[step]);navigationBaseRender();}finally{navigationRestoring=false;}
  navigationButton();window.scrollTo(0,0);
  if(page==='orders'&&salesView==='store'&&!storeSaleDetail&&!storeSales)loadStoreSales();
});
// M-362: fora do DaVinci o Voltar entra no lugar do Fechar; o 2º clique do clique duplo nele não reabre o produto.
document.addEventListener('click',e=>{if(e.target.closest('#back')&&navigationIndex>0&&!(e.detail>1&&e.timeStamp-productCloseAt<1000))history.back();});
// F5 on a page reopens it: the first draw reads the page from the address.
// "#orders/store" opens a page on one of its views (DaVinci's "Pedidos 2" opens the sales read from the stores);
// "#orders/store/310306" also opens that order (a "V 310306" clicked in a stock entry).
// M-304: "#products/dg1021.pi" (o código codificado) abre o cadastro desse produto (o "Abrir produto" do
// DaVinci; product-details.js, openProductBySku). Endereço com "%" quebrado não derruba a tela: vale só a página.
// M-258: os dois só partem depois do nível (nivel.js, erpNivelDecidido) e só no completo: um "Tentar de novo" do /me
// mais de 10 s depois não perde o produto ou o pedido do endereço.
(function(){const cru=location.hash.slice(1).split('/');let partes;try{partes=cru.map(decodeURIComponent);}catch{partes=[cru[0]];}const [asked,view,number]=partes;if(asked&&titles[asked])page=asked;if(page==='orders'&&view==='store'){salesView='store';if(/^\d{1,20}$/.test(number||'')){pvSubaba='pedidos';erpNivelDecidido.then(n=>{if(n==='completo')setTimeout(()=>openSaleByNumber(number));});}}if(page==='products'&&view)erpNivelDecidido.then(n=>{if(n==='completo')setTimeout(()=>openProductBySku(view));});})();
// Tema do DaVinci (02/12/2026, pedido do dono: "o Pedidos tem que seguir a adaptação de tema"): dentro do
// DaVinci a tela usa a cor que a pessoa escolheu na engrenagem (M-235). O DaVinci põe a cor no
// <html data-tema="id"> dele; a tela, que é do mesmo site, lê de lá já na abertura e acompanha a troca,
// porque fica carregada enquanto a pessoa anda pelo menu. Só os seis nomes do DaVinci valem; fora dele,
// ou sem conseguir ler, fica o Azul de sempre. As cores estão no fim do bling-layout.css.
const TEMA_CORES=['amarelo','azul','azul-marinho','rosa','roxo','verde'];
function temaDoDaVinci(){try{const cor=window.parent.document.documentElement.getAttribute('data-tema')||'';return TEMA_CORES.includes(cor)?cor:'';}catch{return '';}}
function temaAplicar(){const cor=temaDoDaVinci(),raiz=document.documentElement;if(cor)raiz.setAttribute('data-tema',cor);else raiz.removeAttribute('data-tema');}
function temaAcompanhar(){if(window.parent===window)return;temaAplicar();try{new MutationObserver(temaAplicar).observe(window.parent.document.documentElement,{attributes:true,attributeFilter:['data-tema']});}catch{/* outro site em volta: fica o Azul */}}
// Inside DaVinci (?embed=1, or framed): only the screen itself, without the ERP's own menus and
// without the opening animation, which would replay on every click in DaVinci's menu.
// M-258: atrás do portão, o título da tela e o Pedidos 2 cedo esperam o nível (erpAbrirCompleto, pelo
// app.js); enquanto isso, a moldura fica sem cabeçalho (body.embedded sem data-screen).
const erpEmbutido=()=>new URLSearchParams(location.search).get('embed')==='1'||window.self!==window.top;
function erpTituloEmbutido(){if(!erpEmbutido())return;document.body.dataset.screen=page;const [title,sub]=titles[page]||[];if(title){document.getElementById('title').textContent=title;document.getElementById('subtitle').textContent=sub||'';}}
(function(){if(erpEmbutido()){document.body.classList.add('embedded');temaAcompanhar();document.getElementById('abertura')?.remove();if(erpNivel==='completo')erpTituloEmbutido();}})();
// 01/12/2026: Pedidos 2 draws right away and asks for its list together with the state (it was drawn
// and asked only after the state arrived, 1 to 3 s later): the bar and the table show at once and fill
// when the list comes (pvSemEstado, pedidos2.js); the state takes over when it arrives. Inside DaVinci
// the Pedidos screen is always that list (pvOwnTab), also when the address is only "#orders" (the
// page reloaded: the address was rewritten without "/store").
function erpPedidosCedo(){if(page==='orders'&&(salesView==='store'||document.body.classList.contains('embedded'))&&typeof pvRender==='function'){salesView='store';pvRender();}}
function erpAbrirCompleto(){erpTituloEmbutido();erpPedidosCedo();}
if(erpNivel==='completo')erpPedidosCedo();
