'use strict';
// M-718 (10/12/2026, Prévia 132): Estoque › Gerente, a aba depois de "Conferência", com as sub-abas Tarefas e
// Resumo da Vendas › Gerente e a lista PRÓPRIA do Estoque (as tarefas guardam a área; as da Vendas não aparecem
// aqui, nem as daqui lá). A tela é a mesma da Vendas, do DaVinci: a página /gerente?area=estoque (sem menu, Nuxt,
// apps/web/pages/gerente.vue) num quadro da mesma origem. O ERP só põe a aba e o quadro; o que a lista lê e grava
// são as rotas de sempre do DaVinci (/api/pricing/tarefas e /api/pricing/resumo com ?area=estoque), que conferem
// o login e as permissões de novo.
//
// Quem vê a aba (decisão do Eduardo, 10/12/2026: "quem já vê a tela"): quem abre o Estoque. Sem ler nada a mais:
// o ERP inteiro (nível completo) é só do administrador liberado (services/erp_acesso.liberado), que sempre vê, e
// só dentro do DaVinci (atrás do portão: o ERP local aberto sozinho não tem a página /gerente); no nível
// restrito, quem tem a Movimentação ou a Produtos, pelo /me que o ERP já leu (nivel.js, erpPessoaDe). Incluir,
// editar e excluir continuam só do administrador (a tela da Vendas e as rotas).
//
// O quadro NÃO fica dentro do #content: o ERP redesenha o #content inteiro (a cada minuto, a cada clique) e um
// quadro redesenhado recarrega a página. Ele mora em #gerente-moldura, logo depois do #content, e só aparece com
// a aba Gerente na tela (gerenteAfterRender, chamado depois de cada desenho: app.js render e movSoRender). Ao
// trocar de aba ele só some, sem recarregar.
//
// O sino do Resumo do Estoque (/erp-produtos?gerente=resumo, apps/api/app/services/gerentes.py) chega pela
// moldura do DaVinci (components/ErpTelas.vue): a mensagem {tipo:'erp-abrir-gerente', aba} com o quadro já
// carregado, ou o ?gerente=resumo no endereço do ERP na primeira carga.
const GERENTE_VIEW='gerente',GERENTE_AREA='estoque';
// A sub-aba com que o quadro abre (o sino pede o Resumo).
let gerenteAba='tarefas';
let gerenteMoldura=null,gerenteQuadro=null;

// A regra (decisão do Eduardo, 10/12/2026: "quem já vê a tela"), sobre a resposta do /api/auth/me: quem abre
// o Estoque — o ERP inteiro, a Movimentação ou a Produtos. O espelho de lib/gerentes.ts (veOEstoque) e de
// services/gerentes.ve_o_estoque. As permissões da Vendas não abrem o Gerente do Estoque.
function gerentePodeDe(me){
 if(!me||typeof me!=='object')return false;
 return me.erp===true||me.erp_movimentacao===true||me.erp_produtos===true;
}
// A aba aparece para esta pessoa?
function gerenteAbaVisivel(){
 if(erpNivel==='completo')return erpAtrasDoPortao();
 if(erpNivel==='movimentacao')return erpPessoa?.gerente===true;
 return false;
}

// O endereço do quadro.
const gerenteSrc=()=>`/gerente?area=${GERENTE_AREA}&aba=${gerenteAba}`;
// O lugar do quadro no #content (products() e movSoRender). Sem a permissão (só pelo sino), o aviso.
function gerentePage(){
 if(!gerenteAbaVisivel())return '<p class="lst-erro" role="alert" data-gerente-sem-acesso>Sem acesso ao Gerente.</p>';
 return '<div data-gerente-lugar hidden></div>';
}
const gerenteNaTela=()=>typeof page!=='undefined'&&page==='products'&&!editingProduct&&productsView===GERENTE_VIEW&&gerenteAbaVisivel()&&!!document.querySelector('[data-gerente-lugar]');
// Depois de cada desenho: mostra o quadro (criado na primeira vez) com a aba na tela; senão, só esconde.
function gerenteAfterRender(){
 if(!gerenteNaTela()){if(gerenteMoldura)gerenteMoldura.hidden=true;return;}
 if(!gerenteMoldura){
  gerenteMoldura=document.createElement('div');gerenteMoldura.id='gerente-moldura';
  gerenteQuadro=document.createElement('iframe');
  gerenteQuadro.title='Gerente do Estoque';gerenteQuadro.dataset.gerenteQuadro='';
  gerenteQuadro.src=gerenteSrc();
  gerenteMoldura.append(gerenteQuadro);
  content.after(gerenteMoldura);
 }
 // Os mesmos recuos do #content (mudam com a largura da janela e dentro ou fora do DaVinci).
 const cs=getComputedStyle(content);gerenteMoldura.style.paddingLeft=cs.paddingLeft;gerenteMoldura.style.paddingRight=cs.paddingRight;
 gerenteMoldura.hidden=false;
 gerenteAltura();
}
// O quadro ocupa a altura que sobra da janela (a lista rola por dentro).
function gerenteAltura(){
 if(!gerenteQuadro||gerenteMoldura?.hidden)return;
 const topo=gerenteQuadro.getBoundingClientRect().top+(window.scrollY||0);
 gerenteQuadro.style.height=`${Math.max(420,Math.floor(window.innerHeight-topo-16))}px`;
}
window.addEventListener('resize',()=>gerenteAltura());

// Abre Estoque › Gerente na sub-aba pedida (o sino). Com o nível ainda lendo, espera por ele.
async function gerenteAbrir(aba){
 aba=aba==='resumo'?'resumo':'tarefas';
 if(erpNivel===null){erpNivelDecidido.then(n=>{if(n!=='nenhum')gerenteAbrir(aba);});return;}
 if(!gerenteAbaVisivel())return;
 // Um cadastro de produto aberto com alteração: a mesma pergunta do "abrir produto" (product-details.js,
 // openProductBySku). "Continuar editando" fica no cadastro.
 if(typeof editingProduct!=='undefined'&&editingProduct&&typeof productUnsaved==='function'){
  while(productSaving)await new Promise(r=>setTimeout(r,100));
  const fails=productAutoFails;productBlur();if(productUnsaved()&&!await productMayLeave(false,fails))return;
 }
 gerenteAba=aba;
 // O quadro já aberto recarrega na sub-aba pedida (a pessoa pode ter trocado lá dentro).
 if(gerenteQuadro)gerenteQuadro.src=gerenteSrc();
 page='products';productsView=GERENTE_VIEW;editingProduct=null;
 // O ?gerente= sai do endereço (um F5 não abre de novo), sem perder o passo do Voltar do ERP (history.state).
 // Pela mensagem (sem ?gerente=), o endereço fica como está.
 try{
  const q=new URLSearchParams(location.search);
  if(q.has('gerente')){q.delete('gerente');const qs=q.toString();history.replaceState(history.state,'',`${location.pathname}${qs?'?'+qs:''}#products`);}
 }catch(_){}
 // No completo, com o estado do ERP ainda lendo, o primeiro desenho (refresh) já abre aqui.
 if(erpNivel==='movimentacao'||typeof state!=='undefined'&&state)render();
}
window.addEventListener('message',e=>{
 if(e.origin!==location.origin||e.source!==window.parent||e.data?.tipo!=='erp-abrir-gerente')return;
 gerenteAbrir(e.data.aba);
});
// A primeira carga com ?gerente=resumo (a moldura ainda não tinha o quadro do Estoque). Depois de todos os
// arquivos (o page, o state e o render são do app.js, que roda depois deste).
document.addEventListener('DOMContentLoaded',()=>{
 const aba=new URLSearchParams(location.search).get('gerente');
 if(aba==='resumo'||aba==='tarefas')gerenteAbrir(aba);
},{once:true});
