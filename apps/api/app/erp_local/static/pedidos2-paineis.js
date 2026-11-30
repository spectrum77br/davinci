'use strict';
// M-178/M-179/M-180 (Pedidos 2, 29/11/2026): o painel de 480px à direita, de cima a baixo, um por vez:
// "Situações do pedido N" (clique na Situação) e "Pedido N", o resumo (clique no Pedido marketplace), com
// o "Alterar" dos produtos vendidos e o grupo ALTERAÇÕES. Desde 30/11/2026 o N é o número do pedido NA
// CONTA (é ele que nomeia o pedido; o número do sistema fica só no grupo VENDA). A lista segue à esquerda, sem fundo escuro:
// encolhe 480px (CSS, body[data-painel-lateral]) e não é redesenhada para abrir ou fechar o painel, então
// filtros, página, marcados e rolagem ficam. O painel mora fora do #content (o desenho da lista não o
// apaga); a linha aberta fica marcada também nos desenhos seguintes (pvRow, pedidos2.js).
// Fecha com "× Fechar", Esc (com menu da barra aberto, fecha antes o menu) ou novo clique no mesmo lugar;
// outro pedido troca o painel. Os dados vêm das rotas do DaVinci com o login da pessoa (credentials
// same-origin, como o Produtos 2) e do resumo do ERP. Só mostra: as gravações são o Salvar do Alterar, o
// Incluir e o Tirar (as três pelas rotas do DaVinci, com a chave de repetição da caixa aberta).
// Sem número do sistema: o resumo abre, mas sem frete, sem ALTERAÇÕES e sem "Alterar"; nenhuma rota do
// DaVinci é chamada por essa venda. Nenhum texto daqui cita o Bling.
// M-188/M-189/M-190 (30/11/2026): o estoque de cada produto após o código ("estoque N" / "sem estoque",
// lido ao vivo pela rota das ALTERAÇÕES), o "Alterar" só no produto sem estoque, o "Incluir" (no título
// de PRODUTOS) e a lixeira de cada produto vendido; as listas do "Trocar por" e do "Incluir" vêm da
// busca com saldo do DaVinci. Incluir e tirar só aparecem com `pode_incluir`/`pode_tirar` da rota (por
// enquanto só administrador).
let pvPainel=null,pvPainelSeq=0;
const PV_TROCAR_MAX=8;
// A busca com saldo espera a pessoa parar de digitar (ms).
const PV_BUSCA_ESPERA=250;
const pvDavinciGet=async url=>{
 const r=await fetch(url,{credentials:'same-origin',headers:{Accept:'application/json'}});
 const d=r.ok?await r.json().catch(()=>null):null;if(!d||typeof d!=='object')throw new Error(String(r.status));return d;
};
const pvNumeroDe=v=>String(v?.bling_number||'');
const pvMarketplace=v=>v.plataforma||channelNames[v.channel]||v.channel||'';

function pvPainelAbrir(tipo,chave){
 const venda=pvSaleOf(chave);if(!venda)return;
 if(pvPainel&&pvPainel.tipo===tipo&&pvPainel.chave===chave){pvPainelFechar({focus:true});return;}
 if(tipo==='situacoes'&&!pvNumeroDe(venda))return;
 pvMenuClose();
 const p={tipo,chave,venda,seq:++pvPainelSeq};
 if(tipo==='situacoes')p.estado='carregando';
 else{p.resumoEstado='carregando';p.freteEstado=pvNumeroDe(venda)?'carregando':'sem';p.alt=pvNumeroDe(venda)?{estado:'carregando'}:null;}
 pvPainel=p;pvPainelDesenhar({topo:true});pvMarcarLinha();
 document.getElementById('pv-painel-fechar')?.focus();
 if(tipo==='situacoes')pvLerSituacoes(p);else pvLerResumo(p);
}
function pvPainelFechar({focus=false}={}){
 const p=pvPainel;if(!p)return;
 pvPainel=null;
 pvFecharCaixas(p);
 document.getElementById('pv-painel')?.remove();
 delete document.body.dataset.painelLateral;
 pvMarcarLinha();
 if(focus)document.querySelector(`[data-pv-row="${pvSel(p.chave)}"] ${p.tipo==='situacoes'?'[data-pv-situacoes]':'[data-pv-resumo]'}`)?.focus();
}
// Esc (pedidos2.js, depois do menu da barra): a caixa aberta (Trocar por, Incluir ou a pergunta da
// lixeira) primeiro, depois o painel. Enviando, nada fecha.
function pvPainelEsc(){
 const p=pvPainel;if(!p)return;
 if(pvEnviando(p))return;
 if(p.trocar||p.incluir||p.tirar){pvFecharCaixas(p);pvPainelDesenhar();return;}
 pvPainelFechar({focus:true});
}
// A linha aberta (fundo azul-claro, barra azul à esquerda e Situação ou Número em negrito), sem redesenhar.
function pvMarcarLinha(){
 document.querySelectorAll('tr[data-pv-row].is-open').forEach(tr=>{tr.classList.remove('is-open');tr.removeAttribute('data-pv-open');});
 if(!pvPainel)return;
 const tr=document.querySelector(`tr[data-pv-row="${pvSel(pvPainel.chave)}"]`);
 if(tr){tr.classList.add('is-open');tr.dataset.pvOpen=pvPainel.tipo;}
}
// O painel é redesenhado inteiro a cada resposta; o foco (e o cursor) e a rolagem do corpo ficam.
function pvPainelDesenhar({topo=false}={}){
 const p=pvPainel;if(!p)return;
 let root=document.getElementById('pv-painel');
 const a=document.activeElement,inside=!!root&&root.contains(a),focusKey=inside?a.dataset?.pvFocus||'':'';let pos=null;
 if(focusKey)try{pos=[a.selectionStart,a.selectionEnd];}catch(_){}
 const scroll=root?.querySelector('.pv-painel-corpo')?.scrollTop||0;
 if(!root){root=document.createElement('aside');root.id='pv-painel';root.className='pv-painel';root.setAttribute('role','dialog');root.setAttribute('aria-modal','false');root.setAttribute('aria-labelledby','pv-painel-titulo');document.body.append(root);}
 root.dataset.tipo=p.tipo;
 document.body.dataset.painelLateral=p.tipo;
 root.innerHTML=pvPainelTopo(p)+`<div class="pv-painel-corpo">${p.tipo==='situacoes'?pvSituacoesHtml(p):pvResumoHtml(p)}</div>`;
 const corpo=root.querySelector('.pv-painel-corpo');if(corpo&&!topo)corpo.scrollTop=scroll;
 if(focusKey){const el=root.querySelector(`[data-pv-focus="${pvSel(focusKey)}"]`);if(el&&!el.disabled){el.focus();if(pos)try{el.setSelectionRange(pos[0],pos[1]);}catch(_){}}}
 else if(inside&&a?.id&&root.querySelector('#'+a.id))root.querySelector('#'+a.id).focus();
}
function pvPainelTopo(p){
 const v=p.venda,n=v.number||pvDash,title=p.tipo==='situacoes'?`Situações do pedido ${n}`:`Pedido ${n}`;
 const sub=[pvMarketplace(v),v.store].filter(Boolean).map(esc).join(' · ');
 return `<div class="pv-painel-topo"><div class="pv-painel-titulos"><h2 id="pv-painel-titulo">${esc(title)}</h2><p class="pv-painel-sub">${sub}</p></div><button type="button" class="pv-botao" id="pv-painel-fechar" data-pv-painel-fechar>× Fechar</button></div>`;
}
const pvNota=t=>`<p class="pv-painel-nota">${esc(t)}</p>`;
const pvDataHora=(d,h)=>`<span class="pv-duas"><span>${esc(d||pvDash)}</span><span>${esc(h||'')}</span></span>`;

// ─── Situações do pedido (M-178) ─────────────────────────────────────────────────────────────────
async function pvLerSituacoes(p){
 try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(pvNumeroDe(p.venda))}/situacoes`);if(!Array.isArray(d.trocas))throw new Error('formato');p.trocas=d.trocas;p.estado='ok';}
 catch(_){p.estado='erro';}
 if(pvPainel===p)pvPainelDesenhar();
}
function pvSituacoesHtml(p){
 if(p.estado==='carregando')return pvNota('Carregando…');
 if(p.estado==='erro')return pvNota('Não foi possível ler agora.');
 if(!p.trocas.length)return pvNota('Nenhuma troca de situação registrada.');
 const rows=p.trocas.map(t=>{
  const de=t.de?.nome?String(t.de.nome):'',para=String(t.para?.nome||pvDash),same=!!t.de&&t.para&&String(t.de.id)===String(t.para.id);
  const transicao=same?`<span class="pv-duas"><span${pvTip(para)}>${esc(para)}</span><span class="pv-cinza">só observação</span></span>`:`<span class="pv-duas"><span${pvTip(`${de||pvDash} →`)}>${esc(de||pvDash)} →</span><span${pvTip(para)}>${esc(para)}</span></span>`;
  const usuario=String(t.usuario||pvDash),obs=t.observacao?String(t.observacao):'';
  return `<tr><td>${pvDataHora(t.data,t.hora)}</td><td>${transicao}</td><td class="pv-uma"${pvTip(usuario)}>${esc(usuario)}</td><td class="pv-obs"${pvTip(obs)}>${obs?esc(obs):pvDash}</td></tr>`;
 }).join('');
 return `<div class="pv-moldura"><table class="pv-tabela pv-tabela-situacoes"><colgroup><col class="pv-c78"><col class="pv-c186"><col class="pv-c96"><col></colgroup><thead><tr><th>Data e hora</th><th>Transição</th><th>Usuário</th><th>Observação</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

// ─── Pedido N: o resumo (M-179) ──────────────────────────────────────────────────────────────────
async function pvLerResumo(p){
 const v=p.venda,n=pvNumeroDe(v);
 const resumo=(async()=>{
  try{const r=await fetch(`/api/erp-local/store-sales/resumo?channel=${encodeURIComponent(v.channel)}&store=${encodeURIComponent(v.store_id)}&number=${encodeURIComponent(v.number)}`,{headers:{Accept:'application/json'}});const d=await r.json().catch(()=>null);if(!r.ok||!d||typeof d!=='object')throw new Error('resumo');p.resumo=d;p.resumoEstado='ok';}
  catch(_){p.resumoEstado='erro';}
  if(pvPainel===p)pvPainelDesenhar();
 })();
 if(!n){await resumo;return;}
 const frete=(async()=>{
  try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(n)}/frete`);p.frete=d.frete_plataforma??null;p.freteEstado='ok';}catch(_){p.freteEstado='erro';}
  if(pvPainel===p)pvPainelDesenhar();
 })();
 const alt=(async()=>{
  try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(n)}/alteracoes`);p.alt=pvAltDe(d);}
  catch(_){p.alt={estado:'erro',alteracoes:[],pode_alterar:false};}
  if(pvPainel===p)pvPainelDesenhar();
 })();
 await Promise.all([resumo,frete,alt]);
}
// A resposta das ALTERAÇÕES (GET, ou a das rotas que gravam): a lista, quem pode o quê e o estoque.
const pvAltDe=d=>({estado:'ok',alteracoes:Array.isArray(d.alteracoes)?d.alteracoes:[],pode_alterar:d.pode_alterar===true,motivo:d.motivo||null,pode_incluir:d.pode_incluir===true,pode_tirar:d.pode_tirar===true,estoque:d.estoque&&typeof d.estoque==='object'?d.estoque:null});
const pvCampo=(rotulo,valor)=>`<div class="pv-campo"><span class="pv-rotulo">${esc(rotulo)}</span><span class="pv-valor">${valor}</span></div>`;
const pvTexto=t=>t===null||t===undefined||t===''?pvDash:esc(String(t));
// Os produtos do cadastro (Produtos 2): nome e composição de cada código.
const pvProduto=sku=>(state?.products||[]).find(x=>x.sku===sku)||(state?.products||[]).find(x=>String(x.sku).toLowerCase()===String(sku).toLowerCase())||null;
function pvComponentesDoCadastro(sku,qtdItem){
 const p=pvProduto(sku);if(!p)return [];
 const comps=typeof productStructureOf==='function'?productStructureOf(p).components||[]:p.components||[];
 const q=pvQtyNumber(qtdItem)||1;
 return comps.map(c=>({sku:String(c.sku),nome:pvProduto(c.sku)?.name||'',quantidade:qty(q*(Number(c.quantity)||0)),por_kit:String(c.quantity)}));
}
// Os produtos vendidos: os do resumo; até ele chegar (ou sem ele), os da lista. Por cima, TODAS as
// alterações gravadas, da mais antiga para a mais nova (o detalhe da venda na conta não muda):
// produto_trocado = o item com o SKU de antes passa ao de depois, com as composições do cadastro;
// produto_incluido = uma linha no fim (Qtd 1, 0,01); produto_removido = a linha sai e o valor dela passa
// para o produto que recebeu (`sku_recebe`).
const pvMesmo=(a,b)=>String(a??'').toLowerCase()===String(b??'').toLowerCase();
const pvNum=v=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?null:Number(v);
function pvProdutos(p){
 const base=Array.isArray(p.resumo?.produtos)?p.resumo.produtos:pvItems(p.venda).map(i=>({sku:i.sku,nome:i.nome,quantidade:i.quantidade,valor_total:null,kit:!!i.kit,componentes:Array.isArray(i.componentes)?i.componentes:[]}));
 const itens=base.map(i=>({...i,componentes:Array.isArray(i.componentes)?i.componentes.filter(c=>c&&typeof c==='object'):[]}));
 for(const a of (p.alt?.alteracoes||[]).slice().reverse()){
  if(a.tipo==='produto_trocado'){
   const it=itens.find(i=>pvMesmo(i.sku,a.sku_antes));if(!it||!a.sku_depois)continue;
   it.sku=String(a.sku_depois);it.nome=a.nome_depois||pvProduto(a.sku_depois)?.name||it.sku;
   it.componentes=pvComponentesDoCadastro(it.sku,it.quantidade);it.kit=it.componentes.length>0;
  }else if(a.tipo==='produto_incluido'){
   if(!a.sku_depois||itens.some(i=>pvMesmo(i.sku,a.sku_depois)))continue;
   const quantidade=String(a.quantidade??1),componentes=pvComponentesDoCadastro(a.sku_depois,quantidade);
   itens.push({sku:String(a.sku_depois),nome:a.nome_depois||pvProduto(a.sku_depois)?.name||String(a.sku_depois),quantidade,valor_total:pvNum(a.valor)??0.01,kit:componentes.length>0,componentes});
  }else if(a.tipo==='produto_removido'){
   const k=itens.findIndex(i=>pvMesmo(i.sku,a.sku_antes));if(k<0)continue;
   const [saiu]=itens.splice(k,1),recebe=itens.find(i=>pvMesmo(i.sku,a.sku_recebe));
   const valor=pvNum(saiu.valor_total)??pvNum(a.valor),antes=pvNum(recebe?.valor_total);
   if(recebe&&valor!==null&&antes!==null)recebe.valor_total=(Math.round((antes+valor)*100)/100).toFixed(2);
  }
 }
 return itens;
}
// TOTAIS: cada produto incluído soma o valor dele aos Produtos e ao Desconto; o total da venda não muda
// (tirar só passa o valor de uma linha para outra).
function pvTotais(p){
 const t={...(p.resumo?.totais||{})};
 const extra=(p.alt?.alteracoes||[]).filter(a=>a.tipo==='produto_incluido').reduce((s,a)=>s+(pvNum(a.valor)??0),0);
 if(!extra)return t;
 const somar=v=>(Math.round(((pvNum(v)??0)+extra)*100)/100).toFixed(2);
 if(pvNum(t.produtos)!==null)t.produtos=somar(t.produtos);
 if(pvNum(t.produtos)!==null)t.desconto=somar(t.desconto);
 return t;
}
const pvPodeAlterar=p=>!!pvNumeroDe(p.venda)&&!pvCopia(p.venda)&&p.alt?.estado==='ok'&&p.alt.pode_alterar===true;
const pvPodeIncluir=p=>pvPodeAlterar(p)&&p.alt.pode_incluir===true;
const pvPodeTirar=(p,itens)=>pvPodeAlterar(p)&&p.alt.pode_tirar===true&&itens.length>=2;
// O estoque do produto (M-190): {disponivel, falta} da rota; null = sem leitura (nada após o código).
function pvEstoqueDe(p,sku){
 const e=p.alt?.estoque;if(!e)return null;
 const k=Object.keys(e).find(x=>pvMesmo(x,sku)),v=k!==undefined?e[k]:null;
 return v&&typeof v.falta==='boolean'&&pvNum(v.disponivel)!==null?v:null;
}
const PV_LIXEIRA='<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/></svg>';
// Por que o "Alterar" não aparece agora (a frase vem da rota; 30/11/2026: a tela só escondia o botão).
const pvPorQueNaoAltera=p=>pvNumeroDe(p.venda)&&!pvCopia(p.venda)&&p.alt?.estado==='ok'&&p.alt.pode_alterar!==true&&p.alt.motivo?String(p.alt.motivo):'';
// Após o código (M-190), só onde o "Alterar" apareceria: "estoque N" (o disponível, negativo vira 0) ou
// "sem estoque · Alterar". Sem leitura do saldo: nada. A lixeira (M-189) numa coluna de 28px à direita,
// com 2 ou mais produtos.
const PV_DICA_COM_ESTOQUE='Estoque disponível: o produto não precisa ser trocado.';
const PV_DICA_SEM_ESTOQUE='Sem estoque disponível para este pedido: dá para trocar por um produto com estoque.';
function pvEstoqueHtml(p,i,idx){
 const e=pvPodeAlterar(p)?pvEstoqueDe(p,i.sku):null;if(!e)return '';
 const sep='<span class="pv-sep"> · </span>';
 if(e.falta)return `${sep}<span class="pv-estoque" data-pv-estoque title="${esc(PV_DICA_SEM_ESTOQUE)}">sem estoque</span>${sep}<button type="button" class="pv-alterar" data-pv-alterar="${idx}">Alterar</button>`;
 return `${sep}<span class="pv-estoque" data-pv-estoque title="${esc(PV_DICA_COM_ESTOQUE)}">estoque ${esc(qty(Math.max(0,Number(e.disponivel))))}</span>`;
}
function pvProdutosHtml(p){
 const itens=pvProdutos(p),lixeira=pvPodeTirar(p,itens),cols=lixeira?4:3,valor=v=>p.resumoEstado==='carregando'&&(v===null||v===undefined)?'…':pvMoney(v);
 const rows=itens.map((i,idx)=>{
  const tirar=lixeira?`<td class="pv-lixeira-celula"><button type="button" class="pv-lixeira" data-pv-tirar="${idx}" title="Tirar do pedido" aria-label="Tirar do pedido">${PV_LIXEIRA}</button></td>`:'';
  const own=`<tr class="pv-item"><td><span class="pv-item-nome"${pvTip(i.nome||i.sku)}>${esc(i.nome||i.sku||pvDash)}</span><span class="pv-item-sku"><span class="pv-mono">${esc(i.sku||pvDash)}</span>${pvEstoqueHtml(p,i,idx)}</span></td><td class="pv-right">${esc(i.quantidade||pvDash)}</td><td class="pv-right">${valor(i.valor_total)}</td>${tirar}</tr>`;
  const comps=(i.componentes||[]).map(c=>`<tr class="pv-comp"><td><span class="pv-item-nome"${pvTip(c.nome||c.sku)}>${esc(c.nome||c.sku||pvDash)}</span><span class="pv-item-sku"><span class="pv-mono">${esc(c.sku||pvDash)}</span></span></td><td class="pv-right">${esc(c.quantidade||pvDash)}</td><td class="pv-right">${pvDash}</td>${lixeira?'<td></td>':''}</tr>`).join('');
  return own+comps+(p.trocar&&p.trocar.indice===idx?pvTrocarHtml(p,cols):'')+(p.tirar&&p.tirar.indice===idx?pvTirarHtml(p,itens,cols):'');
 }).join('')||`<tr><td colspan="3" class="pv-cinza">${pvDash}</td></tr>`;
 const porque=pvPorQueNaoAltera(p),incluir=p.incluir&&pvPodeIncluir(p)?pvIncluirHtml(p,cols):'';
 return `<div class="pv-moldura"><table class="pv-tabela pv-tabela-produtos"><colgroup><col><col class="pv-c44"><col class="pv-c96">${lixeira?'<col class="pv-c28">':''}</colgroup><thead><tr><th>Produto</th><th class="pv-right">Qtd</th><th class="pv-right">Valor total</th>${lixeira?'<th aria-label="Tirar"></th>':''}</tr></thead><tbody>${rows}${incluir}</tbody></table></div>${porque?`<p class="pv-painel-nota" data-pv-sem-alterar>${esc(porque)}</p>`:''}`;
}
function pvResumoHtml(p){
 const v=p.venda,r=p.resumo,c=r?.cliente||{},n=pvNumeroDe(v);
 const lido=campo=>p.resumoEstado==='carregando'?'Carregando…':p.resumoEstado==='erro'?'Não foi possível ler agora.':pvTexto(c[campo]);
 const cep=p.resumoEstado==='ok'?(c.cep||''):(v.cep||'');
 const situacao=v.bling_situation!==null&&v.bling_situation!==undefined&&v.bling_situation!==''?String(pvNames()[String(v.bling_situation)]||v.bling_situation):'';
 const cliente=`<section class="pv-grupo"><h3 class="pv-grupo-titulo">Cliente</h3>${pvCampo('Nome',pvTexto(c.nome||v.buyer))}${pvCampo('Endereço',lido('endereco'))}${pvCampo('CEP',`<span class="pv-mono">${pvTexto(cep)}</span>`)}${pvCampo('Cidade',lido('cidade'))}</section>`;
 const venda=`<section class="pv-grupo"><h3 class="pv-grupo-titulo">Venda</h3>${pvCampo('Data',esc(pvDay(v)))}${pvCampo('Situação',pvTexto(situacao))}${pvCampo('Conta',`<span class="pv-conta">${storeMark(v.channel)}<span class="pv-conta-nome">${pvTexto(v.store)}</span></span>`)}${pvCampo('Marketplace',pvTexto(pvMarketplace(v)))}${pvCampo('Pedido marketplace',`<span class="pv-mono">${pvTexto(v.number)}</span>`)}${n?pvCampo('Número',esc(n)):''}</section>`;
 const t=pvTotais(p),carregando=p.resumoEstado==='carregando';
 const desconto=t.desconto!==null&&t.desconto!==undefined&&t.desconto!==''&&Number(t.desconto)!==0?pvCampo('Desconto',pvMoney(t.desconto)):'';
 const frete=!n?pvDash:p.freteEstado==='carregando'?'Carregando…':p.freteEstado==='erro'?'Não foi possível ler agora.':pvMoney(p.frete);
 const totais=`<section class="pv-grupo"><h3 class="pv-grupo-titulo">Totais</h3>${pvCampo('Produtos',carregando?'Carregando…':pvMoney(t.produtos))}${desconto}${pvCampo('Frete da plataforma',frete)}${pvCampo('Total da venda',`<strong>${pvMoney(t.total??v.total)}</strong>`)}</section>`;
 const titulo=pvPodeIncluir(p)?`<div class="pv-grupo-cabeca"><h3 class="pv-grupo-titulo">Produtos</h3><button type="button" class="pv-botao" data-pv-incluir ${p.incluir?.enviando?'disabled':''}>Incluir</button></div>`:'<h3 class="pv-grupo-titulo">Produtos</h3>';
 const produtos=`<section class="pv-grupo">${titulo}${pvProdutosHtml(p)}</section>`;
 return cliente+venda+produtos+totais+(n?pvAlteracoesHtml(p):'');
}
function pvAlteracoesHtml(p){
 const a=p.alt||{estado:'carregando'};
 let body;
 if(a.estado==='carregando')body=pvNota('Carregando…');
 else if(a.estado==='erro')body=pvNota('Não foi possível ler agora.');
 else if(!a.alteracoes.length)body=pvNota('Nenhuma alteração neste pedido.');
 else body=`<div class="pv-moldura"><table class="pv-tabela pv-tabela-alteracoes"><colgroup><col class="pv-c78"><col class="pv-c96"><col></colgroup><thead><tr><th>Data e hora</th><th>Usuário</th><th>Alteração</th></tr></thead><tbody>${a.alteracoes.map(x=>`<tr><td>${pvDataHora(x.data,x.hora)}</td><td class="pv-uma"${pvTip(x.usuario)}>${pvTexto(x.usuario)}</td><td class="pv-obs">${pvTexto(x.texto)}</td></tr>`).join('')}</tbody></table></div>`;
 return `<section class="pv-grupo"><h3 class="pv-grupo-titulo">Alterações</h3>${body}</section>`;
}

// ─── Alterar o produto (M-180/M-190, tela) ───────────────────────────────────────────────────────
// "Trocar por" (só no produto sem estoque): até 8 produtos ATIVOS com o texto no nome ou no código e
// estoque disponível para a quantidade do pedido, menos o atual, em A–Z, da busca com saldo do DaVinci
// (M-190; o "código · disponível N" ao lado); escolha única. Salvar chama a rota da troca (com a chave de
// repetição da caixa aberta) e só com a resposta a linha muda e a alteração entra no alto de ALTERAÇÕES.
// Uma caixa por vez (Trocar por, Incluir ou a pergunta da lixeira).
function pvFecharCaixas(p){
 for(const k of ['trocar','incluir','tirar']){if(p[k]){clearTimeout(p[k].timer);actionKeysDrop(p[k].escopo);p[k]=null;}}
}
const pvEnviando=p=>!!(p.trocar?.enviando||p.incluir?.enviando||p.tirar?.enviando);
function pvTrocarAbrir(idx){
 const p=pvPainel;if(!p||!pvPodeAlterar(p)||pvEnviando(p))return;
 const item=pvProdutos(p)[idx];if(!item||pvEstoqueDe(p,item.sku)?.falta!==true)return;
 if(p.trocar&&p.trocar.indice===idx){pvFecharCaixas(p);pvPainelDesenhar();return;}
 pvFecharCaixas(p);actionKeysPrune();
 p.trocar={indice:idx,sku_antes:String(item.sku),quantidade:pvQtyNumber(item.quantidade)||1,q:'',escolhido:'',enviando:false,escopo:actionUuid(),busca:{estado:'vazio',itens:[],total:0},seq:0};
 pvPainelDesenhar();
 document.querySelector('#pv-painel [data-pv-trocar-q]')?.focus();
}
function pvTrocarCancelar(){const p=pvPainel;if(!p?.trocar||p.trocar.enviando)return;pvFecharCaixas(p);pvPainelDesenhar();}
// A busca com saldo (M-190), a mesma do "Trocar por" e do "Incluir": espera a pessoa parar de digitar e
// só a última resposta vale.
function pvBuscar(p,caixa,{quantidade,sem}){
 clearTimeout(caixa.timer);
 const q=caixa.q.trim(),seq=++caixa.seq;
 if(!q){caixa.busca={estado:'vazio',itens:[],total:0};caixa.escolhido='';return;}
 caixa.busca={...caixa.busca,estado:'carregando'};
 caixa.timer=setTimeout(async()=>{
  const params=new URLSearchParams({q,quantidade:String(quantidade)});for(const x of sem)params.append('sem',String(x));
  let busca;
  try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(pvNumeroDe(p.venda))}/produtos-com-estoque?${params}`);busca={estado:'ok',itens:Array.isArray(d.itens)?d.itens.slice(0,PV_TROCAR_MAX):[],total:Number(d.total)||0};}
  catch(_){busca={estado:'erro',itens:[],total:0};}
  if(seq!==caixa.seq)return;
  caixa.busca=busca;
  if(caixa.escolhido&&!busca.itens.some(x=>String(x.sku)===caixa.escolhido))caixa.escolhido='';
  if(pvPainel===p&&(p.trocar===caixa||p.incluir===caixa))pvPainelDesenhar();
 },PV_BUSCA_ESPERA);
}
// A lista e a nota de baixo da caixa (as duas buscas).
function pvAchadosHtml(caixa,attr){
 const {estado,itens,total}=caixa.busca;
 const lista=itens.map(x=>`<label class="pv-trocar-item"><input type="checkbox" ${attr}="${esc(x.sku)}" data-pv-focus="${attr}-${esc(x.sku)}" ${caixa.escolhido===String(x.sku)?'checked':''} ${caixa.enviando?'disabled':''}><span class="pv-trocar-textos"><span class="pv-trocar-nome"${pvTip(x.nome)}>${esc(x.nome||x.sku)}</span><span class="pv-trocar-codigo">${esc(x.sku)} · disponível ${esc(qty(x.disponivel))}</span></span></label>`).join('');
 const nota=!caixa.q.trim()?'':estado==='carregando'?'Buscando…':estado==='erro'?'Não foi possível buscar agora.':!total?'Nada encontrado com estoque disponível.':total>itens.length?`Mostrando ${qty(itens.length)} de ${qty(total)}; continue digitando.`:'';
 return `${lista?`<div class="pv-trocar-lista">${lista}</div>`:''}${nota?`<p class="pv-trocar-nota">${esc(nota)}</p>`:''}`;
}
function pvTrocarHtml(p,cols=3){
 const t=p.trocar;
 return `<tr class="pv-trocar"><td colspan="${cols}"><div class="pv-trocar-caixa" data-idem-scope="${esc(t.escopo)}"><div class="pv-trocar-titulo">Trocar por</div><input class="pv-trocar-busca" data-pv-trocar-q data-pv-focus="trocar-q" value="${esc(t.q)}" maxlength="120" placeholder="Nome ou código do produto..." aria-label="Nome ou código do produto" autocomplete="off" ${t.enviando?'disabled':''}><p class="pv-trocar-aviso">Só aparecem produtos com estoque disponível.</p>${pvAchadosHtml(t,'data-pv-trocar-item')}<div class="pv-trocar-pe"><button type="button" class="pv-botao" data-pv-trocar-cancelar ${t.enviando?'disabled':''}>Cancelar</button><button type="button" class="pv-botao is-primario" data-pv-trocar-salvar ${t.escolhido&&!t.enviando?'':'disabled'}>${t.enviando?'Salvando…':'Salvar'}</button></div></div></td></tr>`;
}
// A resposta das rotas que gravam: a lista nova de ALTERAÇÕES, quem pode o quê e o estoque relido.
function pvDepoisDeGravar(p,r){
 const lista=Array.isArray(r.alteracoes)?r.alteracoes:r.alteracao?[r.alteracao,...(p.alt?.alteracoes||[])]:p.alt?.alteracoes||[];
 p.alt=pvAltDe({...r,alteracoes:lista,pode_alterar:typeof r.pode_alterar==='boolean'?r.pode_alterar:p.alt?.pode_alterar===true});
}
async function pvTrocarSalvar(){
 const p=pvPainel,t=p?.trocar;if(!t||!t.escolhido||t.enviando)return;
 const n=pvNumeroDe(p.venda);
 t.enviando=true;pvPainelDesenhar();
 try{
  const r=await davinciPost(`/api/pedidos-venda/${encodeURIComponent(n)}/trocar-produto`,{sku_antes:t.sku_antes,sku_depois:t.escolhido},{idempotent:true,scope:t.escopo});
  pvDepoisDeGravar(p,r);
  actionKeysDrop(t.escopo);p.trocar=null;
  if(pvPainel===p)pvPainelDesenhar();
  message(`Produto trocado no pedido ${p.venda.number||n}.`);
 }catch(e){
  t.enviando=false;
  if(pvPainel===p)pvPainelDesenhar();
  message(e?.message||'Não foi possível alterar agora. Tente de novo.',true);
 }
}

// ─── Incluir produto (M-188, tela) ───────────────────────────────────────────────────────────────
// No fim da tabela, no desenho do "Trocar por": produtos ativos com estoque ≥ 1, sem os do pedido.
function pvIncluirAbrir(){
 const p=pvPainel;if(!p||!pvPodeIncluir(p)||pvEnviando(p))return;
 if(p.incluir){pvFecharCaixas(p);pvPainelDesenhar();return;}
 pvFecharCaixas(p);actionKeysPrune();
 p.incluir={q:'',escolhido:'',enviando:false,escopo:actionUuid(),busca:{estado:'vazio',itens:[],total:0},seq:0};
 pvPainelDesenhar();
 document.querySelector('#pv-painel [data-pv-incluir-q]')?.focus();
}
function pvIncluirCancelar(){const p=pvPainel;if(!p?.incluir||p.incluir.enviando)return;pvFecharCaixas(p);pvPainelDesenhar();}
function pvIncluirHtml(p,cols=3){
 const t=p.incluir;
 return `<tr class="pv-trocar pv-incluir"><td colspan="${cols}"><div class="pv-trocar-caixa" data-idem-scope="${esc(t.escopo)}"><div class="pv-trocar-titulo">Incluir produto</div><input class="pv-trocar-busca" data-pv-incluir-q data-pv-focus="incluir-q" value="${esc(t.q)}" maxlength="120" placeholder="Nome ou código do produto..." aria-label="Nome ou código do produto" autocomplete="off" ${t.enviando?'disabled':''}><p class="pv-trocar-aviso">Entra com Qtd 1 e valor 0,01; o desconto do pedido sobe 0,01 e o total da venda não muda.</p>${pvAchadosHtml(t,'data-pv-incluir-item')}<div class="pv-trocar-pe"><button type="button" class="pv-botao" data-pv-incluir-cancelar ${t.enviando?'disabled':''}>Cancelar</button><button type="button" class="pv-botao is-primario" data-pv-incluir-salvar ${t.escolhido&&!t.enviando?'':'disabled'}>${t.enviando?'Incluindo…':'Incluir'}</button></div></div></td></tr>`;
}
async function pvIncluirSalvar(){
 const p=pvPainel,t=p?.incluir;if(!t||!t.escolhido||t.enviando)return;
 const n=pvNumeroDe(p.venda);
 t.enviando=true;pvPainelDesenhar();
 try{
  const r=await davinciPost(`/api/pedidos-venda/${encodeURIComponent(n)}/incluir-produto`,{sku:t.escolhido},{idempotent:true,scope:t.escopo});
  pvDepoisDeGravar(p,r);
  actionKeysDrop(t.escopo);p.incluir=null;
  if(pvPainel===p)pvPainelDesenhar();
  // O pedido mudou, mas o total ou as parcelas não ficaram como o pago: o aviso no lugar do "feito".
  message(r?.aviso||`Produto incluído no pedido ${p.venda.number||n}.`,!!r?.aviso);
 }catch(e){
  t.enviando=false;
  if(pvPainel===p)pvPainelDesenhar();
  message(e?.message||'Não foi possível alterar agora. Tente de novo.',true);
 }
}

// ─── Tirar o produto (M-189, tela) ───────────────────────────────────────────────────────────────
// A lixeira abre a pergunta logo abaixo do produto; o valor dele passa para o primeiro que fica na tabela.
function pvTirarAbrir(idx){
 const p=pvPainel;if(!p||pvEnviando(p))return;
 const itens=pvProdutos(p);if(!pvPodeTirar(p,itens)||!itens[idx])return;
 if(p.tirar&&p.tirar.indice===idx){pvFecharCaixas(p);pvPainelDesenhar();return;}
 pvFecharCaixas(p);actionKeysPrune();
 p.tirar={indice:idx,sku:String(itens[idx].sku),enviando:false,escopo:actionUuid()};
 pvPainelDesenhar();
 document.querySelector('#pv-painel [data-pv-tirar-confirmar]')?.focus();
}
function pvTirarCancelar(){const p=pvPainel;if(!p?.tirar||p.tirar.enviando)return;pvFecharCaixas(p);pvPainelDesenhar();}
const pvQueFica=(itens,idx)=>itens.find((_,k)=>k!==idx)||null;
function pvTirarHtml(p,itens,cols){
 const t=p.tirar,item=itens[t.indice],fica=pvQueFica(itens,t.indice);if(!item||!fica)return '';
 const total=pvMoney(pvTotais(p).total??p.venda.total);
 const texto=`${item.nome||item.sku} (${item.sku}) sai do pedido. O valor dele (${pvMoney(item.valor_total)}) passa para ${fica.nome||fica.sku}: o total da venda e a nota continuam ${total}.`;
 return `<tr class="pv-trocar pv-tirar"><td colspan="${cols}"><div class="pv-trocar-caixa" data-idem-scope="${esc(t.escopo)}"><div class="pv-trocar-titulo">Tirar este produto do pedido?</div><p class="pv-trocar-aviso">${esc(texto)}</p><div class="pv-trocar-pe"><button type="button" class="pv-botao" data-pv-tirar-cancelar ${t.enviando?'disabled':''}>Cancelar</button><button type="button" class="pv-botao is-primario" data-pv-tirar-confirmar data-pv-focus="tirar-confirmar" ${t.enviando?'disabled':''}>${t.enviando?'Tirando…':'Tirar'}</button></div></div></td></tr>`;
}
async function pvTirarSalvar(){
 const p=pvPainel,t=p?.tirar;if(!t||t.enviando)return;
 const itens=pvProdutos(p),item=itens[t.indice],fica=pvQueFica(itens,t.indice);if(!item||!fica)return;
 const n=pvNumeroDe(p.venda);
 t.enviando=true;pvPainelDesenhar();
 try{
  const r=await davinciPost(`/api/pedidos-venda/${encodeURIComponent(n)}/tirar-produto`,{sku:String(item.sku),sku_recebe:String(fica.sku)},{idempotent:true,scope:t.escopo});
  pvDepoisDeGravar(p,r);
  actionKeysDrop(t.escopo);p.tirar=null;
  if(pvPainel===p)pvPainelDesenhar();
  message(r?.aviso||`Produto tirado do pedido ${p.venda.number||n}.`,!!r?.aviso);
 }catch(e){
  t.enviando=false;
  if(pvPainel===p)pvPainelDesenhar();
  message(e?.message||'Não foi possível alterar agora. Tente de novo.',true);
 }
}

// ─── Eventos ─────────────────────────────────────────────────────────────────────────────────────
document.addEventListener('click',e=>{
 const resumo=e.target.closest('[data-pv-resumo]');
 if(resumo&&pvOnList()){pvPainelAbrir('resumo',resumo.dataset.pvResumo);return;}
 const situacoes=e.target.closest('[data-pv-situacoes]');
 if(situacoes&&pvOnList()){pvPainelAbrir('situacoes',situacoes.dataset.pvSituacoes);return;}
 if(!pvPainel||!e.target.closest('#pv-painel'))return;
 if(e.target.closest('[data-pv-painel-fechar]')){pvPainelFechar({focus:true});return;}
 const alterar=e.target.closest('[data-pv-alterar]');if(alterar){pvTrocarAbrir(Number(alterar.dataset.pvAlterar));return;}
 if(e.target.closest('[data-pv-trocar-cancelar]')){pvTrocarCancelar();return;}
 if(e.target.closest('[data-pv-trocar-salvar]')){pvTrocarSalvar();return;}
 if(e.target.closest('[data-pv-incluir]')){pvIncluirAbrir();return;}
 if(e.target.closest('[data-pv-incluir-cancelar]')){pvIncluirCancelar();return;}
 if(e.target.closest('[data-pv-incluir-salvar]')){pvIncluirSalvar();return;}
 const tirar=e.target.closest('[data-pv-tirar]');if(tirar){pvTirarAbrir(Number(tirar.dataset.pvTirar));return;}
 if(e.target.closest('[data-pv-tirar-cancelar]')){pvTirarCancelar();return;}
 if(e.target.closest('[data-pv-tirar-confirmar]')){pvTirarSalvar();}
});
document.addEventListener('change',e=>{
 const p=pvPainel;if(!p)return;
 const item=e.target.closest?.('#pv-painel [data-pv-trocar-item]');
 if(item&&p.trocar&&!p.trocar.enviando){p.trocar.escolhido=item.checked?item.dataset.pvTrocarItem:'';pvPainelDesenhar();return;}
 const novo=e.target.closest?.('#pv-painel [data-pv-incluir-item]');
 if(novo&&p.incluir&&!p.incluir.enviando){p.incluir.escolhido=novo.checked?novo.dataset.pvIncluirItem:'';pvPainelDesenhar();}
});
document.addEventListener('input',e=>{
 const p=pvPainel;if(!p)return;
 if(e.target.matches?.('#pv-painel [data-pv-trocar-q]')&&p.trocar){
  const t=p.trocar;t.q=e.target.value;
  pvBuscar(p,t,{quantidade:t.quantidade,sem:[t.sku_antes]});pvPainelDesenhar();return;
 }
 if(e.target.matches?.('#pv-painel [data-pv-incluir-q]')&&p.incluir){
  const t=p.incluir;t.q=e.target.value;
  pvBuscar(p,t,{quantidade:1,sem:pvProdutos(p).map(i=>i.sku)});pvPainelDesenhar();
 }
});
document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.matches?.('#pv-painel [data-pv-trocar-q], #pv-painel [data-pv-incluir-q]'))e.preventDefault();});
