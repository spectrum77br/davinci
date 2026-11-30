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
// same-origin, como o Produtos 2) e do resumo do ERP. Gravam, sempre por uma rota do DaVinci e com o clique
// da pessoa: o Salvar do Alterar e, desde 30/11/2026, o Incluir produto, a lixeira do produto e o Mudar situação.
// Sem número do sistema: o resumo abre, mas sem frete, sem ALTERAÇÕES e sem "Alterar"; nenhuma rota do
// DaVinci é chamada por essa venda. Nenhum texto daqui cita o Bling.
let pvPainel=null,pvPainelSeq=0;
const PV_TROCAR_MAX=8,PV_INCLUIR_QTD_MAX=99,PV_MUDAR_OBS_MAX=500;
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
 if(p.tirar)actionKeysDrop(p.tirar.escopo);
 document.getElementById('pv-painel')?.remove();
 delete document.body.dataset.painelLateral;
 pvMarcarLinha();
 if(focus)document.querySelector(`[data-pv-row="${pvSel(p.chave)}"] ${p.tipo==='situacoes'?'[data-pv-situacoes]':'[data-pv-resumo]'}`)?.focus();
}
// Esc (pedidos2.js, depois do menu da barra): a caixa "Trocar por" primeiro, depois o painel.
function pvPainelEsc(){
 if(!pvPainel)return;
 if(pvPainel.trocar?.enviando||pvPainel.tirar?.enviando||pvPainel.mudar?.enviando)return;
 if(pvPainel.trocar){pvTrocarCancelar();return;}
 if(pvPainel.tirar){pvTirarCancelar();return;}
 if(pvPainel.mudar?.confirmando){pvPainel.mudar.confirmando=false;pvPainelDesenhar();return;}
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
 try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(n)}/situacoes`);if(!Array.isArray(d.trocas))throw new Error('formato');p.ocorrencias=await ocorrencias;p.trocas=pvJuntarSituacoes(d.trocas,p.ocorrencias);p.sit=pvSitDe(d);pvSituacaoDeAgora(p,d.situacao);p.estado='ok';}
 catch(_){p.estado='erro';}
 if(pvPainel===p)pvPainelDesenhar();
}
// 30/11/2026: a situação também MUDA por aqui. A rota diz a situação de agora, para onde o pedido pode ir
// (a tabela de transições) e, se não pode, o motivo; sem essas chaves (rota antiga) a caixa não aparece.
// Escolher o destino, "Mudar situação" e confirmar: só então sai o pedido de mudança, com a situação que a
// tela mostrava (se já for outra, a rota recusa e o painel relê).
// A situação que o DaVinci tem AGORA vale mais que a da lista (lida antes: um robô pode ter mudado o pedido
// nesse meio-tempo). A venda aberta e a célula da Situação dela acompanham, sem reler a lista.
function pvSituacaoDeAgora(p,s){
 if(!s||s.id===undefined||s.id===null||String(p.venda.bling_situation??'')===String(s.id))return;
 p.venda.bling_situation=s.id;
 if(storeSales)storeSales.situations={...(storeSales.situations||{}),[String(s.id)]:s.nome||String(s.id)};
 const celula=document.querySelector(`tr[data-pv-row="${pvSel(p.chave)}"] [data-pv-situacoes]`);if(celula)celula.textContent=s.nome||String(s.id);
}
const pvSitDe=d=>typeof d?.pode_mudar==='boolean'?{situacao:d.situacao&&d.situacao.id!==undefined?d.situacao:null,destinos:Array.isArray(d.destinos)?d.destinos.filter(x=>x&&x.id!==undefined):[],pode_mudar:d.pode_mudar,motivo:d.motivo||null}:null;
function pvMudarHtml(p){
 const s=p.sit;if(!s)return '';
 const atual=pvCampo('Situação atual',pvTexto(s.situacao?.nome));
 if(!s.pode_mudar||!s.destinos.length||!s.situacao)return `<section class="pv-grupo pv-mudar"><h3 class="pv-grupo-titulo">Mudar situação</h3>${atual}${s.motivo?`<p class="pv-painel-nota" data-pv-sem-mudar>${esc(s.motivo)}</p>`:''}</section>`;
 const m=p.mudar||(p.mudar={para:'',obs:'',confirmando:false,enviando:false}),off=m.enviando||m.confirmando?'disabled':'';
 const destino=s.destinos.find(x=>String(x.id)===m.para);
 const opcoes=s.destinos.map(x=>`<option value="${esc(x.id)}" ${String(x.id)===m.para?'selected':''}>${esc(x.nome||x.id)}</option>`).join('');
 const pe=m.confirmando&&destino?`<p class="pv-trocar-nota" data-pv-mudar-pergunta>Mudar de ${esc(s.situacao.nome||pvDash)} para ${esc(destino.nome||destino.id)}?</p><div class="pv-trocar-pe"><button type="button" class="pv-botao" data-pv-mudar-cancelar ${m.enviando?'disabled':''}>Cancelar</button><button type="button" class="pv-botao is-primario" data-pv-mudar-confirmar ${m.enviando?'disabled':''}>${m.enviando?'Mudando…':'Confirmar'}</button></div>`
  :`<div class="pv-trocar-pe"><button type="button" class="pv-botao is-primario" data-pv-mudar-salvar ${destino?'':'disabled'}>Mudar situação</button></div>`;
 return `<section class="pv-grupo pv-mudar"><h3 class="pv-grupo-titulo">Mudar situação</h3>${atual}<div class="pv-trocar-caixa"><select class="pv-trocar-busca" data-pv-mudar-para data-pv-focus="mudar-para" aria-label="Nova situação" ${off}><option value="">Escolha a nova situação…</option>${opcoes}</select><input class="pv-trocar-busca" data-pv-mudar-obs data-pv-focus="mudar-obs" value="${esc(m.obs)}" maxlength="${PV_MUDAR_OBS_MAX}" placeholder="Observação (opcional)" aria-label="Observação" autocomplete="off" ${off}>${pe}</div></section>`;
}
async function pvMudarConfirmar(){
 const p=pvPainel,m=p?.mudar,s=p?.sit;if(!m||!s?.situacao||!m.confirmando||m.enviando)return;
 const destino=s.destinos.find(x=>String(x.id)===m.para);if(!destino)return;
 const n=pvNumeroDe(p.venda);
 m.enviando=true;pvPainelDesenhar();
 try{
  const r=await davinciPost(`/api/pedidos-venda/${encodeURIComponent(n)}/situacao`,{de:Number(s.situacao.id),para:Number(destino.id),observacao:m.obs.trim()||null});
  if(Array.isArray(r.trocas))p.trocas=pvJuntarSituacoes(r.trocas,p.ocorrencias||[]);
  p.sit=pvSitDe(r)||p.sit;p.mudar=null;
  // A lista acompanha sem ser relida: a venda aberta e a célula da Situação dela.
  const nova=r.situacao&&r.situacao.id!==undefined?r.situacao:destino;
  pvSituacaoDeAgora(p,nova);
  if(pvPainel===p)pvPainelDesenhar();
  message(`Situação do pedido ${p.venda.number||n} mudada para ${nova.nome||nova.id}.`);
 }catch(e){
  m.enviando=false;m.confirmando=false;
  if(pvPainel===p){pvPainelDesenhar();pvLerSituacoes(p);}
  message(e?.message||'Não foi possível mudar a situação agora. Tente de novo.',true);
 }
}
function pvSituacoesHtml(p){
 if(p.estado==='carregando')return pvNota('Carregando…');
 if(p.estado==='erro')return pvNota('Não foi possível ler agora.');
 const mudar=pvMudarHtml(p);
 if(!p.trocas.length)return mudar+pvNota('Nenhuma troca de situação registrada.');
 const rows=p.trocas.map(t=>{
  const de=t.de?.nome?String(t.de.nome):'',para=String(t.para?.nome||pvDash),same=!!t.de&&t.para&&String(t.de.id)===String(t.para.id);
  const transicao=same?`<span class="pv-duas"><span${pvTip(para)}>${esc(para)}</span><span class="pv-cinza">só observação</span></span>`:`<span class="pv-duas"><span${pvTip(`${de||pvDash} →`)}>${esc(de||pvDash)} →</span><span${pvTip(para)}>${esc(para)}</span></span>`;
  const usuario=String(t.usuario||pvDash),obs=t.observacao?String(t.observacao):'';
  return `<tr><td>${pvDataHora(t.data,t.hora)}</td><td>${transicao}</td><td class="pv-uma"${pvTip(usuario)}>${esc(usuario)}</td><td class="pv-obs"${pvTip(obs)}>${obs?esc(obs):pvDash}</td></tr>`;
 }).join('');
 return `${mudar}<div class="pv-moldura"><table class="pv-tabela pv-tabela-situacoes"><colgroup><col class="pv-c78"><col class="pv-c186"><col class="pv-c96"><col></colgroup><thead><tr><th>Data e hora</th><th>Transição</th><th>Usuário</th><th>Observação</th></tr></thead><tbody>${rows}</tbody></table></div>`;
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
  try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(n)}/alteracoes`);p.alt={estado:'ok',alteracoes:Array.isArray(d.alteracoes)?d.alteracoes:[],pode_alterar:d.pode_alterar===true,motivo:d.motivo||null,acoes:Array.isArray(d.acoes)?d.acoes:[]};}
  catch(_){p.alt={estado:'erro',alteracoes:[],pode_alterar:false};}
  if(pvPainel===p)pvPainelDesenhar();
 })();
 // 30/11/2026: a situação de agora, para o resumo não dizer "Em aberto" de um pedido que o robô já levou
 // adiante (a frase de por que não dá para alterar já vinha certa; a Situação do grupo VENDA, não).
 const sit=(async()=>{
  try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(n)}/situacoes`);pvSituacaoDeAgora(p,d.situacao);}catch(_){return;}
  if(pvPainel===p)pvPainelDesenhar();
 })();
 await Promise.all([resumo,frete,alt,sit]);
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
// Os produtos vendidos: os do resumo; até ele chegar (ou sem ele), os da lista. Por cima, cada alteração
// gravada, da mais antiga para a mais nova (o detalhe da venda na conta não muda): na troca
// (produto_trocado) o item com o SKU de antes passa ao de depois, com as composições do cadastro; o
// incluído (produto_incluido) entra no fim, a R$ 0,01 por unidade; o retirado (produto_removido) sai.
function pvProdutos(p){
 const base=Array.isArray(p.resumo?.produtos)?p.resumo.produtos:pvItems(p.venda).map(i=>({sku:i.sku,nome:i.nome,quantidade:i.quantidade,valor_total:null,kit:!!i.kit,componentes:Array.isArray(i.componentes)?i.componentes:[]}));
 const itens=base.map(i=>({...i,componentes:Array.isArray(i.componentes)?i.componentes.filter(c=>c&&typeof c==='object'):[]}));
 const igual=(a,b)=>String(a||'').toLowerCase()===String(b||'').toLowerCase();
 for(const a of (p.alt?.alteracoes||[]).slice().reverse()){
  if(a.tipo==='produto_trocado'){
   const it=itens.find(i=>igual(i.sku,a.sku_antes));if(!it||!a.sku_depois)continue;
   it.sku=String(a.sku_depois);it.nome=a.nome_depois||pvProduto(a.sku_depois)?.name||it.sku;
   it.componentes=pvComponentesDoCadastro(it.sku,it.quantidade);it.kit=it.componentes.length>0;
  }else if(a.tipo==='produto_incluido'&&a.sku_depois){
   if(itens.some(i=>igual(i.sku,a.sku_depois)))continue;
   const q=Number(a.quantidade)>0?Number(a.quantidade):1,sku=String(a.sku_depois),componentes=pvComponentesDoCadastro(sku,q);
   itens.push({sku,nome:a.nome_depois||pvProduto(sku)?.name||sku,quantidade:qty(q),valor_total:Math.round(q)/100,kit:componentes.length>0,componentes});
  }else if(a.tipo==='produto_removido'&&a.sku_antes){
   const k=itens.findIndex(i=>igual(i.sku,a.sku_antes));if(k>=0)itens.splice(k,1);
  }
 }
 return itens;
}
const pvPodeAlterar=p=>!!pvNumeroDe(p.venda)&&!pvCopia(p.venda)&&p.alt?.estado==='ok'&&p.alt.pode_alterar===true;
// Incluir e tirar: só quando a rota diz que sabe fazer (`acoes`; a versão de antes só troca).
const pvPodeAcao=(p,acao)=>pvPodeAlterar(p)&&(p.alt.acoes||[]).includes(acao);
// Por que o "Alterar" não aparece agora (a frase vem da rota; 30/11/2026: a tela só escondia o botão).
const pvPorQueNaoAltera=p=>pvNumeroDe(p.venda)&&!pvCopia(p.venda)&&p.alt?.estado==='ok'&&p.alt.pode_alterar!==true&&p.alt.motivo?String(p.alt.motivo):'';
function pvProdutosHtml(p){
 const itens=pvProdutos(p),pode=pvPodeAlterar(p),tira=pvPodeAcao(p,'remover')&&itens.length>1,valor=v=>p.resumoEstado==='carregando'&&(v===null||v===undefined)?'…':pvMoney(v);
 const rows=itens.map((i,idx)=>{
  const alterar=(pode?`<span class="pv-sep"> · </span><button type="button" class="pv-alterar" data-pv-alterar="${idx}">Alterar</button>`:'')+(tira?`<span class="pv-sep"> · </span><button type="button" class="pv-alterar pv-tirar" data-pv-tirar="${idx}" title="Tirar do pedido" aria-label="Tirar ${esc(i.sku||'')} do pedido">${icon('trash')}</button>`:'');
  const own=`<tr class="pv-item"><td><span class="pv-item-nome"${pvTip(i.nome||i.sku)}>${esc(i.nome||i.sku||pvDash)}</span><span class="pv-item-sku"><span class="pv-mono">${esc(i.sku||pvDash)}</span>${alterar}</span></td><td class="pv-right">${esc(i.quantidade||pvDash)}</td><td class="pv-right">${valor(i.valor_total)}</td></tr>`;
  const comps=(i.componentes||[]).map(c=>`<tr class="pv-comp"><td><span class="pv-item-nome"${pvTip(c.nome||c.sku)}>${esc(c.nome||c.sku||pvDash)}</span><span class="pv-item-sku"><span class="pv-mono">${esc(c.sku||pvDash)}</span></span></td><td class="pv-right">${esc(c.quantidade||pvDash)}</td><td class="pv-right">${pvDash}</td></tr>`).join('');
  return own+comps+(p.trocar&&p.trocar.modo!=='incluir'&&p.trocar.indice===idx?pvTrocarHtml(p):'')+(p.tirar&&p.tirar.indice===idx?pvTirarHtml(p):'');
 }).join('')||`<tr><td colspan="3" class="pv-cinza">${pvDash}</td></tr>`;
 const incluir=p.trocar?.modo==='incluir'?pvTrocarHtml(p):'';
 const porque=pvPorQueNaoAltera(p);
 return `<div class="pv-moldura"><table class="pv-tabela pv-tabela-produtos"><colgroup><col><col class="pv-c44"><col class="pv-c96"></colgroup><thead><tr><th>Produto</th><th class="pv-right">Qtd</th><th class="pv-right">Valor total</th></tr></thead><tbody>${rows}${incluir}</tbody></table></div>${porque?`<p class="pv-painel-nota" data-pv-sem-alterar>${esc(porque)}</p>`:''}`;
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
 const incluir=pvPodeAcao(p,'incluir')?`<button type="button" class="pv-alterar" data-pv-incluir>+ Incluir produto</button>`:'';
 const produtos=`<section class="pv-grupo"><div class="pv-grupo-topo"><h3 class="pv-grupo-titulo">Produtos</h3>${incluir}</div>${pvProdutosHtml(p)}</section>`;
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
// 30/11/2026: a mesma caixa serve o "Incluir produto" (modo 'incluir'): com a Qtd (1 a 99) ao lado da
// busca, só produtos que ainda não estão no pedido e com estoque para a quantidade; entra a R$ 0,01 por
// unidade e o total do pedido não muda. A lixeira de cada produto pede a confirmação na linha dele; some
// quando só resta um produto. Uma caixa aberta por vez.
const pvCaixaOcupada=p=>!!(p.trocar?.enviando||p.tirar?.enviando);
function pvCaixasFechar(p){
 if(p.trocar){actionKeysDrop(p.trocar.escopo);p.trocar=null;}
 if(p.tirar){actionKeysDrop(p.tirar.escopo);p.tirar=null;}
}
function pvTrocarAbrir(idx){
 const p=pvPainel;if(!p||!pvPodeAlterar(p)||pvCaixaOcupada(p))return;
 const item=pvProdutos(p)[idx];if(!item)return;
 const mesma=p.trocar&&p.trocar.modo!=='incluir'&&p.trocar.indice===idx;
 pvCaixasFechar(p);
 if(mesma){pvPainelDesenhar();return;}
 actionKeysPrune();
 p.trocar={modo:'trocar',indice:idx,sku_antes:String(item.sku),quantidade:pvQtyNumber(item.quantidade)||1,q:'',escolhido:'',enviando:false,escopo:actionUuid()};
 pvPainelDesenhar();
 document.querySelector('#pv-painel [data-pv-trocar-q]')?.focus();
}
function pvIncluirAbrir(){
 const p=pvPainel;if(!p||!pvPodeAcao(p,'incluir')||pvCaixaOcupada(p))return;
 const mesma=p.trocar?.modo==='incluir';
 pvCaixasFechar(p);
 if(mesma){pvPainelDesenhar();return;}
 actionKeysPrune();
 p.trocar={modo:'incluir',indice:-1,sku_antes:'',quantidade:1,qtd:'1',q:'',escolhido:'',enviando:false,escopo:actionUuid()};
 pvPainelDesenhar();
 document.querySelector('#pv-painel [data-pv-trocar-q]')?.focus();
}
function pvTirarAbrir(idx){
 const p=pvPainel;if(!p||!pvPodeAcao(p,'remover')||pvCaixaOcupada(p))return;
 const itens=pvProdutos(p),item=itens[idx];if(!item||itens.length<2)return;
 const mesma=p.tirar&&p.tirar.indice===idx;
 pvCaixasFechar(p);
 if(mesma){pvPainelDesenhar();return;}
 actionKeysPrune();
 p.tirar={indice:idx,sku:String(item.sku),enviando:false,escopo:actionUuid()};
 pvPainelDesenhar();
 document.querySelector('#pv-painel [data-pv-tirar-salvar]')?.focus();
}
function pvTirarCancelar(){const p=pvPainel;if(!p?.tirar||p.tirar.enviando)return;actionKeysDrop(p.tirar.escopo);p.tirar=null;pvPainelDesenhar();}
function pvTirarHtml(p){
 const t=p.tirar;
 return `<tr class="pv-trocar"><td colspan="3"><div class="pv-trocar-caixa" data-idem-scope="${esc(t.escopo)}"><div class="pv-trocar-titulo">Tirar este produto do pedido?</div><p class="pv-trocar-nota">O total do pedido cai o valor dele e as parcelas ficam como estão: confira antes da nota.</p><div class="pv-trocar-pe"><button type="button" class="pv-botao" data-pv-tirar-cancelar ${t.enviando?'disabled':''}>Cancelar</button><button type="button" class="pv-botao is-primario" data-pv-tirar-salvar data-pv-focus="tirar-salvar" ${t.enviando?'disabled':''}>${t.enviando?'Tirando…':'Tirar'}</button></div></div></td></tr>`;
}
// A resposta de uma alteração (trocar, incluir, tirar): a lista nova e o que ainda pode.
function pvAlteracaoFeita(p,r){
 const lista=Array.isArray(r.alteracoes)?r.alteracoes:r.alteracao?[r.alteracao,...(p.alt?.alteracoes||[])]:p.alt?.alteracoes||[];
 p.alt={estado:'ok',alteracoes:lista,pode_alterar:typeof r.pode_alterar==='boolean'?r.pode_alterar:p.alt?.pode_alterar===true,motivo:r.motivo||null,acoes:p.alt?.acoes||[]};
}
async function pvTirarSalvar(){
 const p=pvPainel,t=p?.tirar;if(!t||t.enviando)return;
 const n=pvNumeroDe(p.venda);
 t.enviando=true;pvPainelDesenhar();
 try{
  const r=await davinciPost(`/api/pedidos-venda/${encodeURIComponent(n)}/remover-produto`,{sku:t.sku},{idempotent:true,scope:t.escopo});
  pvAlteracaoFeita(p,r);actionKeysDrop(t.escopo);p.tirar=null;
  if(pvPainel===p)pvPainelDesenhar();
  message(r.aviso||`Produto retirado do pedido ${p.venda.number||n}.`,!!r.aviso);
 }catch(e){
  t.enviando=false;
  if(pvPainel===p)pvPainelDesenhar();
  message(e?.message||'Não foi possível alterar agora. Tente de novo.',true);
 }
}
function pvTrocarCancelar(){const p=pvPainel;if(!p?.trocar||p.trocar.enviando)return;actionKeysDrop(p.trocar.escopo);p.trocar=null;pvPainelDesenhar();}
const pvDisponivel=x=>x.kind==='service'?null:productAvailable(x);
// A Qtd do Incluir: inteiro de 1 a 99, ou null (não busca nem salva).
const pvIncluirQtd=t=>{const n=Number(String(t.qtd??'').trim());return Number.isInteger(n)&&n>=1&&n<=PV_INCLUIR_QTD_MAX?n:null;};
function pvTrocarAchados(p){
 const t=p.trocar,q=pvNorm(t.q.trim());if(!q)return {itens:[],total:0,semEstoque:0};
 const incluir=t.modo==='incluir',quantidade=incluir?pvIncluirQtd(t):t.quantidade;if(!quantidade)return {itens:[],total:0,semEstoque:0};
 // Na troca sai só o produto atual; no incluir, todos os que já estão no pedido.
 const fora=new Set(incluir?pvProdutos(p).map(i=>String(i.sku).toLowerCase()):[t.sku_antes.toLowerCase()]);
 const todos=(state?.products||[]).filter(x=>productStatusOf(x)==='active'&&!fora.has(String(x.sku).toLowerCase())&&(pvNorm(x.name).includes(q)||pvNorm(x.sku).includes(q)));
 const hits=todos.filter(x=>{const d=pvDisponivel(x);return d!==null&&d>=quantidade;});
 hits.sort((a,b)=>pvAZ(a.name||a.sku,b.name||b.sku)||pvAZ(a.sku,b.sku));
 return {itens:hits.slice(0,PV_TROCAR_MAX),total:hits.length,semEstoque:todos.length-hits.length};
}
function pvTrocarHtml(p){
 const t=p.trocar,incluir=t.modo==='incluir',qtdOk=!incluir||pvIncluirQtd(t)!==null,{itens,total,semEstoque}=pvTrocarAchados(p);
 const lista=itens.map(x=>`<label class="pv-trocar-item"><input type="checkbox" data-pv-trocar-item="${esc(x.sku)}" data-pv-focus="trocar-item-${esc(x.sku)}" ${t.escolhido===String(x.sku)?'checked':''} ${t.enviando?'disabled':''}><span class="pv-trocar-textos"><span class="pv-trocar-nome"${pvTip(x.name)}>${esc(x.name||x.sku)}</span><span class="pv-trocar-codigo">${esc(x.sku)} · Disponível ${qty(pvDisponivel(x))}</span></span></label>`).join('');
 const fora=semEstoque?` ${qty(semEstoque)} sem estoque disponível ${semEstoque===1?'ficou':'ficaram'} de fora.`:'';
 const nota=!qtdOk?`Informe uma quantidade de 1 a ${PV_INCLUIR_QTD_MAX}.`:!t.q.trim()?(incluir?'Entra a R$ 0,01 por unidade e o total do pedido não muda.':''):!total?(semEstoque?`Nada encontrado com estoque disponível.${fora}`:'Nada encontrado.'):total>itens.length?`Mostrando ${qty(itens.length)} de ${qty(total)}; continue digitando.${fora}`:fora.trim();
 return `<tr class="pv-trocar"><td colspan="3"><div class="pv-trocar-caixa" data-idem-scope="${esc(t.escopo)}"><div class="pv-trocar-titulo">${incluir?'Incluir produto':'Trocar por'}</div><div class="pv-trocar-linha"><input class="pv-trocar-busca" data-pv-trocar-q data-pv-focus="trocar-q" value="${esc(t.q)}" maxlength="120" placeholder="Nome ou código do produto..." aria-label="Nome ou código do produto" autocomplete="off" ${t.enviando?'disabled':''}>${incluir?`<label class="pv-incluir-qtd"><span>Qtd</span><input class="pv-trocar-busca" data-pv-incluir-qtd data-pv-focus="incluir-qtd" inputmode="numeric" value="${esc(t.qtd)}" maxlength="2" aria-label="Quantidade" autocomplete="off" ${t.enviando?'disabled':''}></label>`:''}</div>${lista?`<div class="pv-trocar-lista">${lista}</div>`:''}${nota?`<p class="pv-trocar-nota">${esc(nota)}</p>`:''}<div class="pv-trocar-pe"><button type="button" class="pv-botao" data-pv-trocar-cancelar ${t.enviando?'disabled':''}>Cancelar</button><button type="button" class="pv-botao is-primario" data-pv-trocar-salvar ${t.escolhido&&qtdOk&&!t.enviando?'':'disabled'}>${t.enviando?'Salvando…':'Salvar'}</button></div></div></td></tr>`;
}
async function pvTrocarSalvar(){
 const p=pvPainel,t=p?.trocar;if(!t||!t.escolhido||t.enviando)return;
 const n=pvNumeroDe(p.venda),incluir=t.modo==='incluir',quantidade=incluir?pvIncluirQtd(t):null;
 if(incluir&&!quantidade)return;
 t.enviando=true;pvPainelDesenhar();
 try{
  const r=incluir
   ?await davinciPost(`/api/pedidos-venda/${encodeURIComponent(n)}/incluir-produto`,{sku:t.escolhido,quantidade},{idempotent:true,scope:t.escopo})
   :await davinciPost(`/api/pedidos-venda/${encodeURIComponent(n)}/trocar-produto`,{sku_antes:t.sku_antes,sku_depois:t.escolhido},{idempotent:true,scope:t.escopo});
  pvAlteracaoFeita(p,r);
  actionKeysDrop(t.escopo);p.trocar=null;
  if(pvPainel===p)pvPainelDesenhar();
  message(incluir?(r.aviso||`Produto incluído no pedido ${p.venda.number||n}.`):`Produto trocado no pedido ${p.venda.number||n}.`,incluir&&!!r.aviso);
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
 if(e.target.closest('[data-pv-incluir]')){pvIncluirAbrir();return;}
 const tirar=e.target.closest('[data-pv-tirar]');if(tirar){pvTirarAbrir(Number(tirar.dataset.pvTirar));return;}
 if(e.target.closest('[data-pv-tirar-cancelar]')){pvTirarCancelar();return;}
 if(e.target.closest('[data-pv-tirar-salvar]')){pvTirarSalvar();return;}
 if(e.target.closest('[data-pv-trocar-cancelar]')){pvTrocarCancelar();return;}
 if(e.target.closest('[data-pv-trocar-salvar]')){pvTrocarSalvar();return;}
 const m=pvPainel.mudar;
 if(m&&e.target.closest('[data-pv-mudar-salvar]')){if(m.para&&!m.enviando){m.confirmando=true;pvPainelDesenhar();document.querySelector('#pv-painel [data-pv-mudar-cancelar]')?.focus();}return;}
 if(m&&e.target.closest('[data-pv-mudar-cancelar]')){if(!m.enviando){m.confirmando=false;pvPainelDesenhar();}return;}
 if(e.target.closest('[data-pv-mudar-confirmar]')){pvMudarConfirmar();}
});
document.addEventListener('change',e=>{
 const para=e.target.closest?.('#pv-painel [data-pv-mudar-para]');
 if(para){const m=pvPainel?.mudar;if(m&&!m.enviando&&!m.confirmando){m.para=para.value;pvPainelDesenhar();}return;}
 const item=e.target.closest?.('#pv-painel [data-pv-trocar-item]');if(!item||!pvPainel?.trocar||pvPainel.trocar.enviando)return;
 pvPainel.trocar.escolhido=item.checked?item.dataset.pvTrocarItem:'';
 pvPainelDesenhar();
});
document.addEventListener('input',e=>{
 if(e.target.matches?.('#pv-painel [data-pv-mudar-obs]')){if(pvPainel?.mudar)pvPainel.mudar.obs=e.target.value;return;}
 const qtd=e.target.matches?.('#pv-painel [data-pv-incluir-qtd]');
 if(!qtd&&!e.target.matches?.('#pv-painel [data-pv-trocar-q]'))return;
 if(!pvPainel?.trocar)return;
 const t=pvPainel.trocar;if(qtd)t.qtd=e.target.value.replace(/\D/g,'').slice(0,2);else t.q=e.target.value;
 // O escolhido sai se a busca nova não o mostra mais.
 if(t.escolhido&&!pvTrocarAchados(pvPainel).itens.some(x=>String(x.sku)===t.escolhido))t.escolhido='';
 pvPainelDesenhar();
});
document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.matches?.('#pv-painel [data-pv-trocar-q],#pv-painel [data-pv-incluir-qtd],#pv-painel [data-pv-mudar-obs]'))e.preventDefault();});
