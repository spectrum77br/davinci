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
// same-origin, como o Produtos 2) e do resumo do ERP. Só mostra: a única gravação é o Salvar do Alterar.
// Sem número do sistema: o resumo abre, mas sem frete, sem ALTERAÇÕES e sem "Alterar"; nenhuma rota do
// DaVinci é chamada por essa venda. Nenhum texto daqui cita o Bling.
let pvPainel=null,pvPainelSeq=0;
const PV_TROCAR_MAX=8;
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
 if(p.trocar)actionKeysDrop(p.trocar.escopo);
 document.getElementById('pv-painel')?.remove();
 delete document.body.dataset.painelLateral;
 pvMarcarLinha();
 if(focus)document.querySelector(`[data-pv-row="${pvSel(p.chave)}"] ${p.tipo==='situacoes'?'[data-pv-situacoes]':'[data-pv-resumo]'}`)?.focus();
}
// Esc (pedidos2.js, depois do menu da barra): a caixa "Trocar por" primeiro, depois o painel.
function pvPainelEsc(){
 if(!pvPainel)return;
 if(pvPainel.trocar&&!pvPainel.trocar.enviando){pvTrocarCancelar();return;}
 if(pvPainel.trocar?.enviando)return;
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
 return `<div class="pv-painel-topo"><div class="pv-painel-titulos"><h2 id="pv-painel-titulo">${esc(title)}${v.number?`<button type="button" class="pv-copiar" data-copy="${esc(v.number)}" title="Copiar o número do pedido" aria-label="Copiar o número do pedido ${esc(v.number)}">${icon('copy')}</button>`:''}</h2><p class="pv-painel-sub">${sub}</p></div><button type="button" class="pv-botao" id="pv-painel-fechar" data-pv-painel-fechar>× Fechar</button></div>`;
}
const pvNota=t=>`<p class="pv-painel-nota">${esc(t)}</p>`;
const pvDataHora=(d,h)=>`<span class="pv-duas"><span>${esc(d||pvDash)}</span><span>${esc(h||'')}</span></span>`;

// ─── Situações do pedido (M-178) ─────────────────────────────────────────────────────────────────
// 30/11/2026: junto das trocas que o DaVinci gravou (desde 29/11/2026) entram as ocorrências do pedido que
// o leitor trouxe (as de antes e as feitas fora do DaVinci), sem repetir a mesma troca: a que o DaVinci
// fez fica com quem fez nele; a que ele só viu na releitura ("Fora do DaVinci") fica com a hora e o
// usuário da ocorrência; as outras entram como vieram, saindo da situação da ocorrência anterior.
const PV_FORA='Fora do DaVinci';
const pvMinuto=(data,hora)=>{const d=/^(\d{2})\/(\d{2})\/(\d{4})$/.exec(String(data||'')),h=/^(\d{2}):(\d{2})/.exec(String(hora||''));return d&&h?Date.UTC(+d[3],+d[2]-1,+d[1],+h[1],+h[2])/60000:null;};
function pvJuntarSituacoes(trocas,ocorrencias){
 const oc=(ocorrencias||[]).map(o=>({...o,min:pvMinuto(o.data,o.hora)})).filter(o=>o.min!==null&&o.situacao&&o.situacao.id!==undefined);
 oc.forEach((o,i)=>{o.de=i?oc[i-1].situacao:null;o.seq=i;});
 const livres=new Set(oc),linhas=[],total=(trocas||[]).length;
 (trocas||[]).forEach((t,i)=>{
  const min=pvMinuto(t.data,t.hora),para=String(t.para?.id??''),fora=String(t.usuario||'')===PV_FORA;
  let par=null;
  if(min!==null){
   const perto=[...livres].filter(o=>String(o.situacao.id)===para&&(fora?o.min<=min+2&&min-o.min<=1440:Math.abs(o.min-min)<=2));
   perto.sort((a,b)=>Math.abs(a.min-min)-Math.abs(b.min-min)||b.seq-a.seq);par=perto[0]||null;
  }
  if(par)livres.delete(par);
  if(par&&fora)linhas.push({min:par.min,seq:par.seq,data:par.data,hora:par.hora,de:t.de||par.de,para:t.para,usuario:par.usuario||t.usuario,observacao:par.texto||t.observacao||null});
  else linhas.push({...t,min:min??0,seq:par?par.seq:1e6+total-i});
 });
 for(const o of livres)linhas.push({min:o.min,seq:o.seq,data:o.data,hora:o.hora,de:o.de,para:o.situacao,usuario:o.usuario,observacao:o.texto||null});
 return linhas.sort((a,b)=>b.min-a.min||b.seq-a.seq);
}
async function pvLerSituacoes(p){
 const n=pvNumeroDe(p.venda);
 const ocorrencias=(async()=>{
  try{const r=await fetch(`/api/erp-local/store-sales/ocorrencias?numero=${encodeURIComponent(n)}`,{headers:{Accept:'application/json'}});const d=r.ok?await r.json().catch(()=>null):null;return Array.isArray(d?.ocorrencias)?d.ocorrencias:[];}
  catch(_){return [];}
 })();
 try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(n)}/situacoes`);if(!Array.isArray(d.trocas))throw new Error('formato');p.trocas=pvJuntarSituacoes(d.trocas,await ocorrencias);p.estado='ok';}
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
  try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(n)}/alteracoes`);p.alt={estado:'ok',alteracoes:Array.isArray(d.alteracoes)?d.alteracoes:[],pode_alterar:d.pode_alterar===true,motivo:d.motivo||null};}
  catch(_){p.alt={estado:'erro',alteracoes:[],pode_alterar:false};}
  if(pvPainel===p)pvPainelDesenhar();
 })();
 await Promise.all([resumo,frete,alt]);
}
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
// Os produtos vendidos: os do resumo; até ele chegar (ou sem ele), os da lista. Por cima, cada troca
// gravada (produto_trocado), da mais antiga para a mais nova: o item com o SKU de antes passa ao de
// depois, com as composições do cadastro (o detalhe da venda na conta não muda).
function pvProdutos(p){
 const base=Array.isArray(p.resumo?.produtos)?p.resumo.produtos:pvItems(p.venda).map(i=>({sku:i.sku,nome:i.nome,quantidade:i.quantidade,valor_total:null,kit:!!i.kit,componentes:Array.isArray(i.componentes)?i.componentes:[]}));
 const itens=base.map(i=>({...i,componentes:Array.isArray(i.componentes)?i.componentes.filter(c=>c&&typeof c==='object'):[]}));
 const trocas=(p.alt?.alteracoes||[]).filter(a=>a.tipo==='produto_trocado').slice().reverse();
 for(const a of trocas){
  const it=itens.find(i=>String(i.sku).toLowerCase()===String(a.sku_antes||'').toLowerCase());if(!it||!a.sku_depois)continue;
  it.sku=String(a.sku_depois);it.nome=a.nome_depois||pvProduto(a.sku_depois)?.name||it.sku;
  it.componentes=pvComponentesDoCadastro(it.sku,it.quantidade);it.kit=it.componentes.length>0;
 }
 return itens;
}
const pvPodeAlterar=p=>!!pvNumeroDe(p.venda)&&!pvCopia(p.venda)&&p.alt?.estado==='ok'&&p.alt.pode_alterar===true;
// Por que o "Alterar" não aparece agora (a frase vem da rota; 30/11/2026: a tela só escondia o botão).
const pvPorQueNaoAltera=p=>pvNumeroDe(p.venda)&&!pvCopia(p.venda)&&p.alt?.estado==='ok'&&p.alt.pode_alterar!==true&&p.alt.motivo?String(p.alt.motivo):'';
function pvProdutosHtml(p){
 const itens=pvProdutos(p),pode=pvPodeAlterar(p),valor=v=>p.resumoEstado==='carregando'&&(v===null||v===undefined)?'…':pvMoney(v);
 const rows=itens.map((i,idx)=>{
  const alterar=pode?`<span class="pv-sep"> · </span><button type="button" class="pv-alterar" data-pv-alterar="${idx}">Alterar</button>`:'';
  const own=`<tr class="pv-item"><td><span class="pv-item-nome"${pvTip(i.nome||i.sku)}>${esc(i.nome||i.sku||pvDash)}</span><span class="pv-item-sku"><span class="pv-mono">${esc(i.sku||pvDash)}</span>${alterar}</span></td><td class="pv-right">${esc(i.quantidade||pvDash)}</td><td class="pv-right">${valor(i.valor_total)}</td></tr>`;
  const comps=(i.componentes||[]).map(c=>`<tr class="pv-comp"><td><span class="pv-item-nome"${pvTip(c.nome||c.sku)}>${esc(c.nome||c.sku||pvDash)}</span><span class="pv-item-sku"><span class="pv-mono">${esc(c.sku||pvDash)}</span></span></td><td class="pv-right">${esc(c.quantidade||pvDash)}</td><td class="pv-right">${pvDash}</td></tr>`).join('');
  return own+comps+(p.trocar&&p.trocar.indice===idx?pvTrocarHtml(p):'');
 }).join('')||`<tr><td colspan="3" class="pv-cinza">${pvDash}</td></tr>`;
 const porque=pvPorQueNaoAltera(p);
 return `<div class="pv-moldura"><table class="pv-tabela pv-tabela-produtos"><colgroup><col><col class="pv-c44"><col class="pv-c96"></colgroup><thead><tr><th>Produto</th><th class="pv-right">Qtd</th><th class="pv-right">Valor total</th></tr></thead><tbody>${rows}</tbody></table></div>${porque?`<p class="pv-painel-nota" data-pv-sem-alterar>${esc(porque)}</p>`:''}`;
}
function pvResumoHtml(p){
 const v=p.venda,r=p.resumo,c=r?.cliente||{},n=pvNumeroDe(v);
 const lido=campo=>p.resumoEstado==='carregando'?'Carregando…':p.resumoEstado==='erro'?'Não foi possível ler agora.':pvTexto(c[campo]);
 const cep=p.resumoEstado==='ok'?(c.cep||''):(v.cep||'');
 const situacao=v.bling_situation!==null&&v.bling_situation!==undefined&&v.bling_situation!==''?String(pvNames()[String(v.bling_situation)]||v.bling_situation):'';
 const cliente=`<section class="pv-grupo"><h3 class="pv-grupo-titulo">Cliente</h3>${pvCampo('Nome',pvTexto(c.nome||v.buyer))}${pvCampo('Endereço',lido('endereco'))}${pvCampo('CEP',`<span class="pv-mono">${pvTexto(cep)}</span>`)}${pvCampo('Cidade',lido('cidade'))}</section>`;
 const venda=`<section class="pv-grupo"><h3 class="pv-grupo-titulo">Venda</h3>${pvCampo('Data',esc(pvDay(v)))}${pvCampo('Situação',pvTexto(situacao))}${pvCampo('Conta',`<span class="pv-conta">${storeMark(v.channel)}<span class="pv-conta-nome">${pvTexto(v.store)}</span></span>`)}${pvCampo('Marketplace',pvTexto(pvMarketplace(v)))}${pvCampo('Pedido marketplace',`<span class="pv-mono">${pvTexto(v.number)}</span>`)}${n?pvCampo('Número',esc(n)):''}</section>`;
 const t=r?.totais||{},carregando=p.resumoEstado==='carregando';
 const desconto=t.desconto!==null&&t.desconto!==undefined&&t.desconto!==''&&Number(t.desconto)!==0?pvCampo('Desconto',pvMoney(t.desconto)):'';
 const frete=!n?pvDash:p.freteEstado==='carregando'?'Carregando…':p.freteEstado==='erro'?'Não foi possível ler agora.':pvMoney(p.frete);
 const totais=`<section class="pv-grupo"><h3 class="pv-grupo-titulo">Totais</h3>${pvCampo('Produtos',carregando?'Carregando…':pvMoney(t.produtos))}${desconto}${pvCampo('Frete da plataforma',frete)}${pvCampo('Total da venda',`<strong>${pvMoney(t.total??v.total)}</strong>`)}</section>`;
 const produtos=`<section class="pv-grupo"><h3 class="pv-grupo-titulo">Produtos</h3>${pvProdutosHtml(p)}</section>`;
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

// ─── Alterar o produto (M-180, tela) ─────────────────────────────────────────────────────────────
// "Trocar por": até 8 produtos ATIVOS do cadastro com o texto no nome ou no código, menos o atual, em
// A–Z; escolha única. Desde 30/11/2026 só entram os que têm estoque disponível para a quantidade do
// pedido (o Disponível da lista de Produtos; sem número conhecido fica de fora), e o disponível aparece
// ao lado do código. Salvar chama a rota da troca (com a chave de repetição da caixa aberta) e só com a
// resposta a linha muda e a alteração entra no alto de ALTERAÇÕES.
function pvTrocarAbrir(idx){
 const p=pvPainel;if(!p||!pvPodeAlterar(p))return;
 const item=pvProdutos(p)[idx];if(!item)return;
 if(p.trocar){if(p.trocar.enviando)return;actionKeysDrop(p.trocar.escopo);if(p.trocar.indice===idx){p.trocar=null;pvPainelDesenhar();return;}}
 actionKeysPrune();
 p.trocar={indice:idx,sku_antes:String(item.sku),quantidade:pvQtyNumber(item.quantidade)||1,q:'',escolhido:'',enviando:false,escopo:actionUuid()};
 pvPainelDesenhar();
 document.querySelector('#pv-painel [data-pv-trocar-q]')?.focus();
}
function pvTrocarCancelar(){const p=pvPainel;if(!p?.trocar||p.trocar.enviando)return;actionKeysDrop(p.trocar.escopo);p.trocar=null;pvPainelDesenhar();}
const pvDisponivel=x=>x.kind==='service'?null:productAvailable(x);
function pvTrocarAchados(p){
 const t=p.trocar,q=pvNorm(t.q.trim());if(!q)return {itens:[],total:0,semEstoque:0};
 const atual=t.sku_antes.toLowerCase();
 const todos=(state?.products||[]).filter(x=>productStatusOf(x)==='active'&&String(x.sku).toLowerCase()!==atual&&(pvNorm(x.name).includes(q)||pvNorm(x.sku).includes(q)));
 const hits=todos.filter(x=>{const d=pvDisponivel(x);return d!==null&&d>=t.quantidade;});
 hits.sort((a,b)=>pvAZ(a.name||a.sku,b.name||b.sku)||pvAZ(a.sku,b.sku));
 return {itens:hits.slice(0,PV_TROCAR_MAX),total:hits.length,semEstoque:todos.length-hits.length};
}
function pvTrocarHtml(p){
 const t=p.trocar,{itens,total,semEstoque}=pvTrocarAchados(p);
 const lista=itens.map(x=>`<label class="pv-trocar-item"><input type="checkbox" data-pv-trocar-item="${esc(x.sku)}" data-pv-focus="trocar-item-${esc(x.sku)}" ${t.escolhido===String(x.sku)?'checked':''} ${t.enviando?'disabled':''}><span class="pv-trocar-textos"><span class="pv-trocar-nome"${pvTip(x.name)}>${esc(x.name||x.sku)}</span><span class="pv-trocar-codigo">${esc(x.sku)} · Disponível ${qty(pvDisponivel(x))}</span></span></label>`).join('');
 const fora=semEstoque?` ${qty(semEstoque)} sem estoque disponível ${semEstoque===1?'ficou':'ficaram'} de fora.`:'';
 const nota=!t.q.trim()?'':!total?(semEstoque?`Nada encontrado com estoque disponível.${fora}`:'Nada encontrado.'):total>itens.length?`Mostrando ${qty(itens.length)} de ${qty(total)}; continue digitando.${fora}`:fora.trim();
 return `<tr class="pv-trocar"><td colspan="3"><div class="pv-trocar-caixa" data-idem-scope="${esc(t.escopo)}"><div class="pv-trocar-titulo">Trocar por</div><input class="pv-trocar-busca" data-pv-trocar-q data-pv-focus="trocar-q" value="${esc(t.q)}" maxlength="120" placeholder="Nome ou código do produto..." aria-label="Nome ou código do produto" autocomplete="off" ${t.enviando?'disabled':''}>${lista?`<div class="pv-trocar-lista">${lista}</div>`:''}${nota?`<p class="pv-trocar-nota">${esc(nota)}</p>`:''}<div class="pv-trocar-pe"><button type="button" class="pv-botao" data-pv-trocar-cancelar ${t.enviando?'disabled':''}>Cancelar</button><button type="button" class="pv-botao is-primario" data-pv-trocar-salvar ${t.escolhido&&!t.enviando?'':'disabled'}>${t.enviando?'Salvando…':'Salvar'}</button></div></div></td></tr>`;
}
async function pvTrocarSalvar(){
 const p=pvPainel,t=p?.trocar;if(!t||!t.escolhido||t.enviando)return;
 const n=pvNumeroDe(p.venda);
 t.enviando=true;pvPainelDesenhar();
 try{
  const r=await davinciPost(`/api/pedidos-venda/${encodeURIComponent(n)}/trocar-produto`,{sku_antes:t.sku_antes,sku_depois:t.escolhido},{idempotent:true,scope:t.escopo});
  const lista=Array.isArray(r.alteracoes)?r.alteracoes:r.alteracao?[r.alteracao,...(p.alt?.alteracoes||[])]:p.alt?.alteracoes||[];
  p.alt={estado:'ok',alteracoes:lista,pode_alterar:typeof r.pode_alterar==='boolean'?r.pode_alterar:p.alt?.pode_alterar===true,motivo:r.motivo||null};
  actionKeysDrop(t.escopo);p.trocar=null;
  if(pvPainel===p)pvPainelDesenhar();
  message(`Produto trocado no pedido ${p.venda.number||n}.`);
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
 if(e.target.closest('[data-pv-trocar-salvar]')){pvTrocarSalvar();}
});
document.addEventListener('change',e=>{
 const item=e.target.closest?.('#pv-painel [data-pv-trocar-item]');if(!item||!pvPainel?.trocar||pvPainel.trocar.enviando)return;
 pvPainel.trocar.escolhido=item.checked?item.dataset.pvTrocarItem:'';
 pvPainelDesenhar();
});
document.addEventListener('input',e=>{
 if(!e.target.matches?.('#pv-painel [data-pv-trocar-q]')||!pvPainel?.trocar)return;
 const t=pvPainel.trocar;t.q=e.target.value;
 // O escolhido sai se a busca nova não o mostra mais.
 if(t.escolhido&&!pvTrocarAchados(pvPainel).itens.some(x=>String(x.sku)===t.escolhido))t.escolhido='';
 pvPainelDesenhar();
});
document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.matches?.('#pv-painel [data-pv-trocar-q]'))e.preventDefault();});
