// Cadastros › Usuários › Histórico do DaVinci (M-967, 16/12/2026): de qual aba do ERP saiu cada pedido feito ao
// DaVinci. O caminho ("Estoque › Movimentação") vai no cabeçalho X-DaVinci-Local e o servidor do DaVinci grava como
// o Local do registro; as telas do site mandam o delas (apps/web/lib/localDaTela.ts). Só atrás do portão (/erp) e só
// para as rotas do DaVinci: as do próprio ERP (/api/erp-local/*) e endereço de fora nunca levam o cabeçalho.
// Carrega logo depois do nivel.js: a cerca dele continua decidindo o que sai.
const LOCAL_ESTOQUE={gerente:'Gerente',listings:'Anúncios',product_ads:'Produto x Anúncio',products:'Produtos',consulta:'Produtos',movimentacao:'Movimentação',conferencia:'Conferência'};
const LOCAL_PEDIDOS={gerente:'Gerente',devolucao:'Devolução',logistica:'Logística',manutencao:'Manutenção',reembolsos:'Reembolsos'};
// null = tela sem nome no DaVinci (as outras do ERP): o servidor fica com a regra dele.
function localDaTela(){
 if(page==='products'){
  // Com a página de um produto aberta, o pedido é dela, seja qual for a aba de trás.
  const aba=typeof editingProduct!=='undefined'&&editingProduct?'Produtos':LOCAL_ESTOQUE[productsView];
  return aba?`Estoque › ${aba}`:'Estoque';
 }
 if(page==='orders'){const aba=salesView==='store'?LOCAL_PEDIDOS[pvSubaba]:'';return aba?`Pedidos › ${aba}`:'Pedidos';}
 return null;
}
// Todos os nomes que podem sair daqui (o teste do site confere com a lista do servidor).
const LOCAIS_DO_ERP=['Estoque',...new Set(Object.values(LOCAL_ESTOQUE).map(a=>`Estoque › ${a}`)),'Pedidos',...Object.values(LOCAL_PEDIDOS).map(a=>`Pedidos › ${a}`)];
(function(){
 if(!erpAtrasDoPortao())return;
 const real=window.fetch.bind(window);
 const doDaVinci=url=>{const u=new URL(String(url?.url??url),location.href);return u.origin===location.origin&&u.pathname.startsWith('/api/')&&!u.pathname.startsWith('/api/erp-local/');};
 window.fetch=function(url,options){
  try{
   const local=doDaVinci(url)?localDaTela():null;
   if(local){
    // O cabeçalho entra sem trocar o formato dos que a tela mandou: objeto comum continua objeto comum.
    const deles=options?.headers||url?.headers||{},valor=encodeURIComponent(local);
    if(typeof deles.get!=='function'&&!Array.isArray(deles))return real(url,{...options,headers:{...deles,'X-DaVinci-Local':valor}});
    const headers=new Headers(deles);headers.set('X-DaVinci-Local',valor);
    return real(url,{...options,headers});
   }
  }catch(_){/* o Histórico nunca atrapalha o pedido */}
  return real(url,options);
 };
})();
