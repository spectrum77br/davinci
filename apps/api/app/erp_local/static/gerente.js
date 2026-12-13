'use strict';
// M-718 (10/12/2026, Prévia 132): Estoque › Gerente (M-795, 11/12: a 1ª aba, e o Estoque abre nela, para quem a vê), com as sub-abas Tarefas e
// Resumo da Vendas › Gerente e a lista PRÓPRIA do Estoque (as tarefas guardam a área; as da Vendas não aparecem
// aqui, nem as daqui lá). A tela é a mesma da Vendas, do DaVinci: a página /gerente?area=estoque (sem menu, Nuxt,
// apps/web/pages/gerente.vue) num quadro da mesma origem. O ERP só põe a aba e o quadro; o que a lista lê e grava
// são as rotas de sempre do DaVinci (/api/pricing/tarefas e /api/pricing/resumo com ?area=estoque), que conferem
// o login e as permissões de novo.
//
// Quem vê a aba (decisão do Eduardo, 10/12/2026: "quem já vê a tela"; Eduardo 12/12/2026: "Em estoque é pro pessoal
// ver só movimentação ... É pra aparecer só movimentação em estoque pra eles"). Sem ler nada a mais: o ERP inteiro
// (nível completo) é só do administrador liberado (services/erp_acesso.liberado), que sempre vê, e só dentro do
// DaVinci (atrás do portão: o ERP local aberto sozinho não tem a página /gerente); no nível restrito, quem tem a
// Movimentação ou a Produtos E a caixinha "Estoque — aba Gerente" do cadastro de grupos (a permissão
// estoque_gerente, desligada de fábrica), pelo /me que o ERP já leu (nivel.js, erpPessoaDe). Sem a caixinha, a
// fileira fica sem o Gerente e a tela abre na 1ª aba que a pessoa tem (a Movimentação, para o pessoal do estoque).
// Incluir, editar e excluir continuam só do administrador (a tela da Vendas e as rotas).
// M-823 (Eduardo 12/12/2026): o Gerente INTEIRO (Tarefas, Resumo e Chamados) é SÓ do administrador, em todas as telas.
// No ERP, só o nível completo (o administrador liberado) vê o Gerente do Estoque e o da Pedidos; o nível restrito
// (Movimentação, Produtos e o Pedidos de consulta) não vê mais, com ou sem a caixinha (que saiu do cadastro de grupos).
// A sub-aba Chamados mora na página /gerente (components/GerenteArea.vue): ?aba=chamados.
//
// O quadro NÃO fica dentro do #content: o ERP redesenha o #content inteiro (a cada minuto, a cada clique) e um
// quadro redesenhado recarrega a página. Ele mora em #gerente-moldura, logo depois do #content, e só aparece com
// a aba Gerente na tela (gerenteAfterRender, chamado depois de cada desenho: app.js render e movSoRender). Ao
// trocar de aba ele só some, sem recarregar.
//
// O sino do Resumo do Estoque (/erp-produtos?gerente=resumo, apps/api/app/services/gerentes.py) chega pela
// moldura do DaVinci (components/ErpTelas.vue): a mensagem {tipo:'erp-abrir-gerente', aba} com o quadro já
// carregado, ou o ?gerente=resumo no endereço do ERP na primeira carga.
//
// M-724 (10/12/2026, Prévia 136): e Pedidos › Gerente (pedidos2.js; M-792, 11/12/2026: a 1ª subaba, e a tela abre nela),
// com a lista PRÓPRIA da Pedidos (/gerente?area=pedidos). Quem vê: quem vê a tela Pedidos — o ERP inteiro (o
// administrador liberado, dentro do DaVinci) ou, no nível restrito, o Pedidos de consulta (erpPessoa.pedidos, a
// permissão erp_pedidos). Um quadro por área, na mesma moldura (só o da tela aparece). O sino da Pedidos
// (/erp-pedidos?gerente=resumo) manda {tipo:'erp-abrir-gerente', aba, area:'pedidos'} ou o ?gerente=resumo no
// endereço do quadro da Pedidos (#orders/store).
const GERENTE_VIEW='gerente',GERENTE_AREA='estoque';
const GERENTE_TITULOS={estoque:'Gerente do Estoque',pedidos:'Gerente da Pedidos'};
const gerenteAreaDe=a=>a==='pedidos'?'pedidos':GERENTE_AREA;
// A sub-aba com que o quadro de cada área abre (o sino pede o Resumo).
const gerenteAbas={estoque:'tarefas',pedidos:'tarefas'};
let gerenteMoldura=null;
const gerenteQuadros={};

// A regra, sobre a resposta do /api/auth/me: o ERP inteiro (o administrador liberado, como antes) ou, Eduardo
// 12/12/2026, quem abre o Estoque no nível restrito (a Movimentação ou a Produtos) E tem a caixinha "Estoque — aba
// Gerente" do grupo (permissions.estoque_gerente "ver"). Até 12/12 bastava abrir o Estoque (M-718). A mesma regra
// de lib/gerentes.ts (veOGerenteDoEstoque) e de services/gerentes.ve_o_gerente_do_estoque (403 lá). As permissões
// da Vendas não abrem o Gerente do Estoque.
const GERENTE_CAIXINHA='estoque_gerente';
function gerentePodeDe(me){
 if(!me||typeof me!=='object')return false;
 if(me.erp===true)return true;
 return (me.erp_movimentacao===true||me.erp_produtos===true)&&me.permissions?.[GERENTE_CAIXINHA]?.view===true;
}
// M-724: e o da Pedidos (fora do completo): o Pedidos de consulta (`erp_pedidos` do /me) MENOS o pessoal do estoque
// (`erp_pedidos_estoque`: Controle de Estoque "ver" + tag), que desde 10/12 lê os pedidos nesta tela e nem por isso
// vê o Gerente (decisão do Eduardo; até lá, não vê). A mesma conta de services/gerentes.ve_os_pedidos (403 lá).
// Regra PRÓPRIA, separada de "abre a tela Pedidos" (erpPessoa.pedidos). Também o erp_pedidos "ver" dos grupos, que o
// servidor exige de quem não é do estoque (erp_acesso.ve_pedidos): sem o erp_pedidos_estoque no /me, fica fechado.
function gerentePedidosDe(me){
 if(!me||typeof me!=='object')return false;
 return me.erp_pedidos===true&&me.erp_pedidos_estoque!==true&&me.permissions?.erp_pedidos?.view===true;
}
// A aba (ou a subaba) aparece para esta pessoa? Estoque: o ERP inteiro ou, no nível restrito, a caixinha do grupo
// (gerentePodeDe, Eduardo 12/12); Pedidos (M-724): quem vê a tela Pedidos. No completo, só dentro do DaVinci (o ERP
// local aberto sozinho não tem a página /gerente).
function gerenteVisivel(area){
 // (a subaba da Pedidos mora no pedidos2.js)
 if(gerenteAreaDe(area)==='pedidos'&&typeof pvNaTela!=='function')return false;
 if(erpNivel==='completo')return erpAtrasDoPortao();
 // M-823: o nível restrito (quem não é administrador) não vê o Gerente (o servidor dá 403 admin_only).
 return false;
}
// A do Estoque (listings-tab.js, product-movement.js e as de antes da M-724).
function gerenteAbaVisivel(){return gerenteVisivel(GERENTE_AREA);}

// O endereço do quadro da área.
const gerenteSrc=(area=GERENTE_AREA)=>`/gerente?area=${gerenteAreaDe(area)}&aba=${gerenteAbas[gerenteAreaDe(area)]}`;
// O lugar do quadro no #content (products(), movSoRender e, M-724, storeSalesPage). Sem a permissão (só pelo
// sino ou por um passo antigo do Voltar), o aviso.
function gerentePage(area=GERENTE_AREA){
 if(!gerenteVisivel(area))return '<p class="lst-erro" role="alert" data-gerente-sem-acesso>Sem acesso ao Gerente.</p>';
 return `<div data-gerente-lugar="${gerenteAreaDe(area)}" hidden></div>`;
}
// A área do Gerente que está na tela agora (ou null).
function gerenteAreaNaTela(){
 if(typeof page==='undefined'||!document.querySelector('[data-gerente-lugar]'))return null;
 if(page==='products'&&!editingProduct&&productsView===GERENTE_VIEW&&gerenteVisivel('estoque'))return 'estoque';
 if(page==='orders'&&typeof pvNaTela==='function'&&pvNaTela()&&pvSubaba==='gerente'&&gerenteVisivel('pedidos'))return 'pedidos';
 return null;
}
const gerenteNaTela=()=>gerenteAreaNaTela()!==null;
const gerenteQuadroNaTela=()=>Object.values(gerenteQuadros).find(q=>!q.hidden)||null;
// Depois de cada desenho: mostra o quadro da área (criado na primeira vez) com a aba na tela; senão, só esconde.
function gerenteAfterRender(){
 const area=gerenteAreaNaTela();
 // M-724: o #content sem a sobra de baixo com o Gerente da Pedidos na tela (bling-layout.css).
 document.body.dataset.gerente=area||'';
 if(!area){if(gerenteMoldura)gerenteMoldura.hidden=true;return;}
 if(!gerenteMoldura){
  gerenteMoldura=document.createElement('div');gerenteMoldura.id='gerente-moldura';
  content.after(gerenteMoldura);
 }
 if(!gerenteQuadros[area]){
  const quadro=document.createElement('iframe');
  quadro.title=GERENTE_TITULOS[area];quadro.dataset.gerenteQuadro=area;
  quadro.src=gerenteSrc(area);
  gerenteMoldura.append(quadro);gerenteQuadros[area]=quadro;
 }
 // Só o quadro da área na tela; o da outra só some (sem recarregar).
 for(const [a,quadro] of Object.entries(gerenteQuadros))quadro.hidden=a!==area;
 // Os mesmos recuos do #content (mudam com a largura da janela e dentro ou fora do DaVinci). Na Pedidos, o
 // painel lateral de um pedido (que dá 494px à direita do #content) fecha ANTES de ler: o Voltar do navegador
 // volta ao Gerente com o painel ainda aberto e o pvAfterRender só o fecharia depois desta leitura.
 if(area==='pedidos'&&typeof pvPainelFechar==='function')pvPainelFechar();
 const cs=getComputedStyle(content);gerenteMoldura.style.paddingLeft=cs.paddingLeft;gerenteMoldura.style.paddingRight=cs.paddingRight;
 gerenteMoldura.hidden=false;
 gerenteAltura();
}
// O quadro ocupa a altura que sobra da janela (a lista rola por dentro).
function gerenteAltura(){
 const quadro=gerenteQuadroNaTela();
 if(!quadro||gerenteMoldura?.hidden)return;
 const topo=quadro.getBoundingClientRect().top+(window.scrollY||0);
 quadro.style.height=`${Math.max(420,Math.floor(window.innerHeight-topo-16))}px`;
}
window.addEventListener('resize',()=>gerenteAltura());

// Abre o Gerente da área (Estoque › Gerente ou, M-724, Pedidos › Gerente) na sub-aba pedida (o sino). Com o
// nível ainda lendo, espera por ele.
async function gerenteAbrir(aba,area=GERENTE_AREA){
 // M-823: + a sub-aba Chamados.
 aba=aba==='resumo'||aba==='chamados'?aba:'tarefas';area=gerenteAreaDe(area);
 if(erpNivel===null){erpNivelDecidido.then(n=>{if(n!=='nenhum')gerenteAbrir(aba,area);});return;}
 if(!gerenteVisivel(area))return;
 // Um cadastro de produto aberto com alteração: a mesma pergunta do "abrir produto" (product-details.js,
 // openProductBySku). "Continuar editando" fica no cadastro.
 if(area===GERENTE_AREA&&typeof editingProduct!=='undefined'&&editingProduct&&typeof productUnsaved==='function'){
  while(productSaving)await new Promise(r=>setTimeout(r,100));
  const fails=productAutoFails;productBlur();if(productUnsaved()&&!await productMayLeave(false,fails))return;
 }
 gerenteAbas[area]=aba;
 // O quadro já aberto recarrega na sub-aba pedida (a pessoa pode ter trocado lá dentro).
 if(gerenteQuadros[area])gerenteQuadros[area].src=gerenteSrc(area);
 if(area===GERENTE_AREA){page='products';productsView=GERENTE_VIEW;editingProduct=null;}
 else{
  // M-724: a tela Pedidos na subaba Gerente (pedidos2.js), sem o painel do pedido nem menu aberto.
  page='orders';salesView='store';storeSaleDetail=null;pvSubaba='gerente';pvMenu='';
  if(typeof pvPainelFechar==='function')pvPainelFechar();
 }
 // O ?gerente= sai do endereço (um F5 não abre de novo), sem perder o passo do Voltar do ERP (history.state).
 // Pela mensagem (sem ?gerente=), o endereço fica como está.
 try{
  const q=new URLSearchParams(location.search);
  if(q.has('gerente')){q.delete('gerente');const qs=q.toString();history.replaceState(history.state,'',`${location.pathname}${qs?'?'+qs:''}${area===GERENTE_AREA?'#products':'#orders/store'}`);}
 }catch(_){}
 // No completo, com o estado do ERP ainda lendo, o primeiro desenho (refresh) já abre aqui.
 if(erpNivel==='movimentacao'||typeof state!=='undefined'&&state)render();
}
window.addEventListener('message',e=>{
 if(e.origin!==location.origin||e.source!==window.parent||e.data?.tipo!=='erp-abrir-gerente')return;
 gerenteAbrir(e.data.aba,e.data.area);
});
// A primeira carga com ?gerente=resumo (a moldura ainda não tinha o quadro da tela). Depois de todos os
// arquivos (o page, o state e o render são do app.js, que roda depois deste). M-724: no quadro da Pedidos
// (#orders…), o Gerente da Pedidos.
document.addEventListener('DOMContentLoaded',()=>{
 const aba=new URLSearchParams(location.search).get('gerente');
 if(aba==='resumo'||aba==='tarefas'||aba==='chamados')gerenteAbrir(aba,location.hash.startsWith('#orders')?'pedidos':GERENTE_AREA);
},{once:true});
