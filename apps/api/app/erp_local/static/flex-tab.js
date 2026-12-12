'use strict';
// O Flex do ERP (02/12/2026): o acesso (GET /api/flex/acesso) e as peças que as vistas do Flex usam. A vista
// Pedidos Flex mora no Pedidos (flex-pedidos.js e flex-pedidos-acoes.js, pela vista "Flex" do pedidos2.js, e o
// Raio-X no painel "Envio" do pedidos2-paineis.js) e chama as rotas do DaVinci com o login da pessoa
// (/api/flex/…, credentials same-origin). Nada aqui chama o Mercado Livre nem a Shopee.
//
// M-710 (10/12/2026): a sub-aba Anúncios Flex saiu inteira, com a linha de vistas "Todos os anúncios | Anúncios
// Flex" (pedido do dono: "Exclua a subaba Anúncios Flex, pois todas as informações ficarão em Anúncios"). O
// Flex de cada anúncio está agora nas colunas Estoque Flex e Flex da aba Anúncios (listings-tab.js), só para
// quem vê o Flex (flexAcesso.ok). As rotas /api/flex/… continuam no servidor.

// ─── Acesso ──────────────────────────────────────────────────────────────────────────────────────
let flexAcesso={state:'',ok:false,cidade:'',lote:'',podeAgir:false,promise:null};
// 02/12/2026: a vista "Pedidos Flex" mora no Pedidos (pedidos2.js: pvNoFlex). 03/12/2026: o Raio-X do Flex
// também abre no painel "Envio" do Pedidos (pedidos2-paineis.js). Com ele aberto as ações do Flex valem (os
// mesmos cliques, pelas mesmas rotas) e o redesenho é só o do painel.
const flexNoPainel=()=>typeof pvFlexNoPainel==='function'&&pvFlexNoPainel();
const flexNosPedidos=()=>typeof pvNoFlex==='function'&&pvNoFlex()||flexNoPainel();
const flexSubDe=()=>flexNosPedidos()?'pedidos':'';
const flexOnTab=()=>flexNosPedidos();
function flexAcessoEnsure(){
 if(flexAcesso.promise)return flexAcesso.promise;
 flexAcesso.state='loading';
 flexAcesso.promise=fetch('/api/flex/acesso',{credentials:'same-origin',headers:{Accept:'application/json'}})
  .then(r=>r.ok?r.json():Promise.reject(new Error(String(r.status))))
  .then(d=>{flexAcesso={...flexAcesso,state:'ok',ok:d?.ok===true,cidade:String(d?.cidade||''),lote:String(d?.lote||''),podeAgir:d?.pode_agir===true};})
  .catch(()=>{flexAcesso={...flexAcesso,state:'sem',ok:false};})
  .finally(()=>{if(page==='products'&&!editingProduct&&state)render();else if(flexAcesso.ok&&typeof pvVistaChegou==='function')pvVistaChegou();});
 return flexAcesso.promise;
}
async function fxApi(url,{method='GET',body}={}){
 const r=await fetch(url,{method,credentials:'same-origin',headers:{Accept:'application/json',...(body!==undefined?{'Content-Type':'application/json'}:{})},body:body!==undefined?JSON.stringify(body):undefined});
 let d=null;try{d=await r.json();}catch(_){}
 if(!r.ok){const e=new Error(String(r.status));e.status=r.status;e.detail=d&&typeof d==='object'?d.detail:null;throw e;}
 return d;
}
const fxCodigo=e=>e?.detail&&typeof e.detail==='object'&&!Array.isArray(e.detail)?e.detail.code||null:null;
const fxDetalhe=e=>e?.detail&&typeof e.detail==='object'&&!Array.isArray(e.detail)?e.detail.detalhe||null:null;
const fxErroTexto=(e,mapa={})=>{const c=Array.isArray(e?.detail)?'formulario':fxCodigo(e);return (c&&mapa[c])||fxDetalhe(e)||c||(e?.status?`erro ${e.status}`:'Sem resposta do DaVinci. Tente de novo.');};
// Um aviso: o título e as linhas numa frase só (o aviso da tela é de uma linha).
const fxAviso=(titulo,linhas=[],erro=false)=>message([titulo,...[].concat(linhas).filter(Boolean)].join(' · '),erro);
// A janela de confirmação (no lugar do confirm do navegador): resolve true só no botão de confirmar.
function fxConfirmar(titulo,linhas,ok='Confirmar'){
 return new Promise(resolve=>{
  const d=openProductDialog('fx-confirma',esc(titulo),`<div class="fx-confirma">${[].concat(linhas).filter(Boolean).map(l=>`<p>${esc(l)}</p>`).join('')}<div class="form-footer"><button type="button" class="secondary" data-fx-nao>Cancelar</button><button type="button" data-fx-sim>${esc(ok)}</button></div></div>`);
  let done=false;const fim=v=>{if(done)return;done=true;if(d.isConnected){if(typeof d.close==='function'&&d.open)d.close();else d.remove();}resolve(v);};
  d.querySelector('[data-fx-sim]').addEventListener('click',()=>fim(true));
  d.querySelector('[data-fx-nao]').addEventListener('click',()=>fim(false));
  d.addEventListener('close',()=>fim(false));
  d.querySelector('[data-fx-nao]').focus();
 });
}
const fxData=iso=>{if(!iso)return null;const d=new Date(iso);return Number.isNaN(d.getTime())?null:d;};
const fxDataHora=iso=>{const d=fxData(iso);return d?d.toLocaleString('pt-BR',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'}):'';};
const fxCurto=iso=>{const d=fxData(iso);return d?d.toLocaleString('pt-BR',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}):'';};
function fxDesde(iso){
 const d=fxData(iso);if(!d)return '';
 const seg=Math.floor((Date.now()-d.getTime())/1000);
 if(seg<60)return 'agora há pouco';if(seg<3600)return `há ${Math.floor(seg/60)} min`;if(seg<86400)return `há ${Math.floor(seg/3600)} h`;
 const dias=Math.floor(seg/86400);return dias===1?'há 1 dia':`há ${dias} dias`;
}
const fxPlataforma=p=>p==='ml'?'Mercado Livre':p==='shopee'?'Shopee':p||'—';
// O local de saída dos textos do Pedidos Flex: o que GET /api/flex/acesso respondeu.
const fxCidade=()=>flexAcesso.cidade||'São Bernardo do Campo';
const fxLoteLocal=()=>flexAcesso.lote||'sp';
const fxPodeAgir=()=>flexAcesso.podeAgir===true;

// ─── Desenho (as peças que o Pedidos Flex usa) ───────────────────────────────────────────────────
let fxMenu='';
const fxTip=t=>t?` title="${esc(t)}"`:'';
const fxChip=(texto,cor,{title='',apagado=false}={})=>`<span class="fx-chip fx-${cor}${apagado?' is-apagado':''}"${fxTip(title)}>${esc(texto)}</span>`;
// Um menu de escolha única da barra (as opções em botões de rádio; a marcada aparece no botão).
function fxMenuUnico(key,label,opcoes,valor,{sempre=false,title=''}={}){
 const open=fxMenu===key,atual=opcoes.find(([v])=>v===valor),on=sempre?valor!==opcoes[0][0]:!!valor;
 const texto=on||sempre?`${label}: ${atual?atual[2]||atual[1]:valor}`:label;
 const menu=open?`<div class="catalog-bar-menu lst-menu fx-menu" data-fx-menu-box="${key}" role="radiogroup" aria-label="${esc(label)}"><div class="catalog-bar-options">${opcoes.map(([v,t])=>`<label><input type="radio" name="fx-${key}" data-fx-opcao="${key}" value="${esc(v)}" ${v===valor?'checked':''}>${esc(t)}</label>`).join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-fx-menu-wrap><button type="button" class="catalog-bar-button${on?' is-filtered':''}" data-fx-menu="${key}" data-fx-focus="menu-${key}" aria-haspopup="true" aria-expanded="${open}"${fxTip(title)}>${esc(texto)}${catalogBarIcons.down}</button>${menu}</div>`;
}
const fxCaixa=(titulo,corpo,attr='')=>`<section class="p2-frame fx-caixa" ${attr}><h3 class="fx-caixa-titulo">${titulo}</h3>${corpo}</section>`;
// Redesenha mantendo o foco (e o cursor) na busca e nos campos dos formulários, e a rolagem.
function fxRender(){
 if(!state)return;
 if(flexNoPainel()){pvPainelDesenhar();return;}
 const a=document.activeElement,key=a?.dataset?.fxFocus||'';let pos=null;
 if(key)try{pos=[a.selectionStart,a.selectionEnd];}catch(_){}
 const y=window.scrollY,frame=document.querySelector('[data-fx-frame],[data-fp-frame]'),left=frame?frame.scrollLeft:0;
 render();
 if(window.scrollY!==y)try{window.scrollTo(0,y);}catch(_){}
 const novo=document.querySelector('[data-fx-frame],[data-fp-frame]');if(novo&&left)novo.scrollLeft=left;
 if(!key)return;
 const el=document.querySelector(`[data-fx-focus="${key}"]`);
 if(el&&!el.disabled){el.focus();if(pos&&pos[0]!==null)try{el.setSelectionRange(pos[0],pos[1]);}catch(_){}}
}
document.addEventListener('submit',e=>{if(e.target.matches?.('[data-fp-bar]'))e.preventDefault();});
