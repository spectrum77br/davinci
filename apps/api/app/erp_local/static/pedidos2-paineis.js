'use strict';
// M-178/M-179/M-180 (Pedidos 2, 29/11/2026): o painel de 480px à direita, de cima a baixo, um por vez:
// "Situações do pedido N" (clique na Situação), "Status do pedido N" (clique no Status, 01/12/2026: o que
// a Logística guarda do pedido, só leitura), "Envio do pedido N" (clique no Envio, 03/12/2026: no pedido
// Flex, o Raio-X com as ações) e "Pedido N", o resumo (clique no Pedido marketplace), com
// o "Alterar" dos produtos vendidos e o grupo ALTERAÇÕES. Desde 30/11/2026 o N é o número do pedido NA
// CONTA (é ele que nomeia o pedido; o número do sistema fica só no grupo VENDA). A lista segue à esquerda, sem fundo escuro:
// encolhe 480px (CSS, body[data-painel-lateral]) e não é redesenhada para abrir ou fechar o painel, então
// filtros, página, marcados e rolagem ficam. O painel mora fora do #content (o desenho da lista não o
// apaga); a linha aberta fica marcada também nos desenhos seguintes (pvRow, pedidos2.js).
// Fecha com "× Fechar", Esc (com menu da barra aberto, fecha antes o menu) ou novo clique no mesmo lugar;
// outro pedido troca o painel. Os dados vêm das rotas do DaVinci com o login da pessoa (credentials
// same-origin, como o Produtos 2) e do resumo do ERP. Gravam, sempre por uma rota do DaVinci e com o clique
// da pessoa: o Salvar do Alterar, o Incluir e o Tirar (com a chave de repetição da caixa aberta) e, desde
// 30/11/2026, o Mudar situação (no painel Situações).
// Sem número do sistema: o resumo abre, mas sem frete, sem ALTERAÇÕES e sem "Alterar"; nenhuma rota do
// DaVinci é chamada por essa venda. Nenhum texto daqui cita o Bling.
// M-188/M-189/M-190 (30/11/2026): o estoque de cada produto após o código ("estoque N" / "sem estoque",
// lido ao vivo pela rota das ALTERAÇÕES), o "Alterar" em todo produto e em qualquer etapa do pedido (11/12/2026,
// o Marco: "em qualquer etapa sem travas"; até ali só no produto sem estoque, com o pedido em Em aberto,
// Aguardando ou Verificar Cancelamento e sem nota), o "Incluir" (no título
// de PRODUTOS) e a lixeira de cada produto vendido; as listas do "Trocar por" e do "Incluir" vêm da
// busca com saldo do DaVinci. Incluir e tirar só aparecem com `pode_incluir`/`pode_tirar` da rota (por
// enquanto só administrador).
let pvPainel=null,pvPainelSeq=0;
const PV_TROCAR_MAX=8,PV_MUDAR_OBS_MAX=500;
// A busca com saldo espera a pessoa parar de digitar (ms).
const PV_BUSCA_ESPERA=250;
const pvDavinciGet=async url=>{
 const r=await fetch(url,{credentials:'same-origin',headers:{Accept:'application/json'}});
 const d=r.ok?await r.json().catch(()=>null):null;if(!d||typeof d!=='object')throw new Error(String(r.status));return d;
};
const pvNumeroDe=v=>String(v?.bling_number||'');
// M-773: o Nome do cadastro Plataforma: o do servidor (store_sales_resumo) e, sem ele, o da tela (chrome.js).
const pvMarketplace=v=>v.plataforma||nomePlataforma(v.channel)||'';

// `origem` (M-818): o botão clicado (o número ou o nome do cliente abrem o mesmo resumo). Fechando pelo clique, o foco
// fica nele; fechando pelo Esc ou pelo X, volta para o botão que abriu.
function pvPainelAbrir(tipo,chave,origem=null){
 const venda=pvSaleOf(chave);if(!venda)return;
 if(pvPainel&&pvPainel.tipo===tipo&&pvPainel.chave===chave){
  // Enviando (Trocar, Incluir, Tirar, Mudar situação, Editar), o 2º clique não fecha, como o Esc (pvPainelEsc).
  if(pvEnviando(pvPainel)||pvPainel.mudar?.enviando||pvPainel.editar?.enviando)return;
  pvPainelFechar({focus:origem||true});return;
 }
 if(tipo==='situacoes'&&!pvNumeroDe(venda))return;
 // 14/12/2026: na consulta, o painel do Envio é só o do envio próprio, para quem tem o Melhor Envio (pmeServe).
 const envio=tipo==='envio'?pvEnvioOf(venda):null,me=!!envio&&typeof pmeServe==='function'&&pmeServe(venda,envio);
 if(tipo==='envio'&&(!envio||pvConsulta()&&!me))return;
 pvMenuClose();
 if(typeof pmeFechou==='function')pmeFechou(pvPainel);
 const p={tipo,chave,venda,seq:++pvPainelSeq,doCliente:!!origem?.classList?.contains('pv-cliente'),origem};
 // O envio é guardado como estava no clique: a lista pode ser relida com o painel aberto.
 if(tipo==='envio'){p.envio=envio;p.flex=envio.modo==='flex';p.me=me?pmeNovo(pvNumeroDe(venda),venda):null;}
 if(tipo==='situacoes'||tipo==='status'||tipo==='envio')p.estado='carregando';
 else{p.aba='pedido';p.resumoEstado='carregando';p.freteEstado=pvNumeroDe(venda)?'carregando':'sem';p.alt=pvNumeroDe(venda)?{estado:'carregando'}:null;p.detalheEstado=pvConsulta()?'sem':'carregando';p.nota=null;}
 pvPainel=p;pvPainelDesenhar({topo:true});pvMarcarLinha();
 document.getElementById('pv-painel-fechar')?.focus();
 if(tipo==='situacoes')pvLerSituacoes(p);else if(tipo==='status')pvLerStatus(p);else if(tipo==='envio')pvLerEnvio(p);else pvLerResumo(p);
}
function pvPainelFechar({focus=false}={}){
 const p=pvPainel;if(!p)return;
 if(typeof pmeFechou==='function')pmeFechou(p);
 pvPainel=null;
 pvFecharCaixas(p);
 document.getElementById('pv-painel')?.remove();
 delete document.body.dataset.painelLateral;
 pvMarcarLinha();
 if(!focus)return;
 // O botão clicado (ou o que abriu), se continua na tela; senão o da linha (a lista pode ter sido redesenhada).
 const alvo=[focus,p.origem].find(el=>el&&el.nodeType===1&&el.isConnected);
 (alvo||document.querySelector(`[data-pv-row="${pvSel(p.chave)}"] ${p.tipo==='situacoes'?'[data-pv-situacoes]':p.tipo==='status'?'[data-pv-status]':p.tipo==='envio'?'[data-pv-envio]':p.doCliente?'[data-pv-resumo].pv-cliente':'[data-pv-resumo]:not(.pv-cliente)'}`))?.focus();
}
// Esc (pedidos2.js, depois do menu da barra): a caixa aberta (Trocar por, Incluir ou a pergunta da
// lixeira) primeiro, depois a pergunta do Mudar situação, depois o painel. Enviando, nada fecha.
function pvPainelEsc(){
 const p=pvPainel;if(!p)return;
 // Uma janela do Flex aberta por cima (confirmação, "Não conseguiu entregar", Editar caso) fecha antes.
 // M-1098 (18/12/2026): e a "Abrir chamado no Melhor Envio" (pedidos2-chamado-me.js). Com o foco fora dela (o × de um
 // anexo redesenha a janela; enviando, os botões desligam) o Esc chega aqui: fecha só a janela (o cancel do <dialog>;
 // enviando, o busy segura) e nunca o painel de trás.
 if(document.querySelector('#fx-confirma,#fp-nao-entregue,#fp-editar,#pcm-janela'))return;
 if(pvEnviando(p)||p.mudar?.enviando||p.editar?.enviando)return;
 if(p.editar){p.editar=null;pvPainelDesenhar();return;}
 if(p.trocar||p.incluir||p.tirar){pvFecharCaixas(p);pvPainelDesenhar();return;}
 if(p.mudar?.confirmando){p.mudar.confirmando=false;pvPainelDesenhar();return;}
 // 14/12/2026: com algo digitado no envio e não salvo, pergunta antes (pedidos2-melhor-envio.js).
 if(p.me){pmeSair(()=>pvPainelFechar({focus:true}));return;}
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
 root.innerHTML=pvPainelTopo(p)+(p.tipo==='resumo'?pvAbasHtml(p):'')+`<div class="pv-painel-corpo">${p.tipo==='situacoes'?pvSituacoesHtml(p):p.tipo==='status'?pvStatusHtml(p):p.tipo==='envio'?pvEnvioHtml(p):pvResumoHtml(p)}</div>${p.me?pmePe(p.me):''}`;
 const corpo=root.querySelector('.pv-painel-corpo');if(corpo&&!topo)corpo.scrollTop=scroll;
 if(focusKey){const el=root.querySelector(`[data-pv-focus="${pvSel(focusKey)}"]`);if(el&&!el.disabled){el.focus();if(pos)try{el.setSelectionRange(pos[0],pos[1]);}catch(_){}}}
 else if(inside&&a?.id&&root.querySelector('#'+a.id))root.querySelector('#'+a.id).focus();
}
// M-1045 (17/12/2026, Prévia 185): o título leva o símbolo da plataforma + o nº NA PLATAFORMA ("Pedido [S]
// 2612162AWPSD54"; o svg tem aria-label com o nome); balcão ou sem nº da plataforma: o nº que a venda tem, sem
// símbolo ("Pedido 313800"). O copiar leva o mesmo nº. O símbolo, o nº e o copiar ficam juntos (.pv-painel-num): num
// título que não cabe numa linha descem juntos, e o copiar nunca fica sozinho na 2ª linha.
function pvPainelTopo(p){
 const v=p.venda,numero=pvNumeroVisivel(v),rotulo=p.tipo==='situacoes'?'Situações do pedido':p.tipo==='status'?'Status do pedido':p.tipo==='envio'?'Envio do pedido':'Pedido';
 const sub=[pvMarketplace(v),v.store].filter(Boolean).map(esc).join(' · ');
 return `<div class="pv-painel-topo"><div class="pv-painel-titulos"><h2 id="pv-painel-titulo">${esc(rotulo)} <span class="pv-painel-num">${pvPedidoHtml(v)}${numero?`<button type="button" class="pv-copiar" data-copy="${esc(numero)}" title="Copiar o número do pedido" aria-label="Copiar o número do pedido ${esc(numero)}">${icon('copy')}</button>`:''}</span></h2><p class="pv-painel-sub">${sub}</p></div><button type="button" class="pv-botao" id="pv-painel-fechar" data-pv-painel-fechar>× Fechar</button></div>`;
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
 try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(n)}/situacoes`);if(!Array.isArray(d.trocas))throw new Error('formato');p.ocorrencias=await ocorrencias;p.trocas=pvJuntarSituacoes(d.trocas,p.ocorrencias);p.sit=pvSitDe(d);p.pecas=pvPecasDe(d);pvSituacaoDeAgora(p,d.situacao);p.estado='ok';}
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
const pvSitDe=d=>typeof d?.pode_mudar==='boolean'?{situacao:d.situacao&&d.situacao.id!==undefined?d.situacao:null,destinos:Array.isArray(d.destinos)?d.destinos.filter(x=>x&&x.id!==undefined):[],pode_mudar:d.pode_mudar,motivo:d.motivo||null,pela_janela:d.pela_janela!==false}:null;
// M-304 (02/12/2026): o pedido em aberto com produto sem DUIMP ou sem NCM não segue em frente. A rota marca o
// destino preso (bloqueado: true, motivo_bloqueio = a frase, produto_bloqueio = o 1º código); a lista continua
// inteira. Escolhido um preso: "Mudar situação" desligado e, em linha própria embaixo dele, a frase em vermelho e
// "Abrir produto" (só para quem abre o Estoque: product-details.js leva ao cadastro). A confirmação e o clique
// também conferem; a recusa do servidor (409, a mesma frase) vira o aviso de sempre e o painel relê. Sem os
// campos (rota de antes, ou as chaves desligadas): como antes.
const pvPreso=d=>!!d&&d.bloqueado===true&&typeof d.motivo_bloqueio==='string'&&d.motivo_bloqueio.trim()!=='';
// Quem abre o Estoque: dentro do DaVinci, o administrador com o ERP (o mesmo portão do Pedidos 2 e do Estoque);
// sem a porta de acesso (ERP local), todos.
// 14/12/2026: na consulta (as equipes de venda, que agora abrem este painel) o Estoque não abre: só a frase.
const pvAbreEstoque=()=>!(typeof pvConsulta==='function'&&pvConsulta())&&(!state?.me||state.me.admin===true);
function pvBloqueioHtml(destino){
 const sku=String(destino.produto_bloqueio??'').trim();
 const link=sku&&pvAbreEstoque()?` <button type="button" class="pv-abrir-produto" data-open-product="${esc(sku)}">Abrir produto</button>`:'';
 return `<p class="pv-mudar-bloqueio" data-pv-mudar-bloqueio>${esc(destino.motivo_bloqueio.trim())}${link}</p>`;
}
// M-837 (Devolução → Pedidos, parte E de 8, prévia aprovada pelo dono em 13/12/2026): as peças do pedido (o GET manda
// `pecas`: [{codigo, nome, situacao {id, nome}, detalhe, destinos}], só quando a parte B gravou peças). Em cima, a seção
// "Situação das peças" (a do pedido é a pior delas); no Mudar situação, o seletor "Peça" entre os destinos e a
// Observação: "Peça: todas" (o pedido, como antes) ou uma peça (a Situação atual e os destinos passam a ser os dela; o
// servidor manda os destinos das transições ATIVAS, sem Entregue, e os da peça em Manutenção travados com o motivo).
// O destino que pede dado (Resolvido → Armazém; Manutenção → Serviços e fábrica; Perdimento → fábrica) abre a janela
// "Devolução do pedido N" (pedidos2-devolucao.js) só com a peça e o "O que fazer" já escolhido; com "Peça: todas", a
// saída de devolução abre a janela com todas as peças (menos as em Manutenção). Nada disso grava direto. O pedido em
// Aguardando Devolução ainda SEM peças: as 5 saídas abrem a janela inteira (a rota Salvar da parte B). Os outros: como antes.
const pvPecasDe=d=>(Array.isArray(d?.pecas)?d.pecas:[]).filter(x=>x&&typeof x.codigo==='string'&&x.codigo);
const PV_PEDE_JANELA=new Set([84677,83956,545902]);
const pvDestinosDaPeca=pc=>(Array.isArray(pc?.destinos)?pc.destinos:[]).filter(x=>x&&x.id!==undefined&&Number(x.id)!==83953);
// A peça no POST: o id da linha gravada (a parte B aceita também a chave); o código só por último.
const pvPecaRef=pc=>String(pc?.id??pc?.chave??pc?.codigo??'');
function pvPecasHtml(p){
 const pecas=p.pecas||[];if(!pecas.length)return '';
 const rows=pecas.map(x=>`<tr data-pv-peca="${esc(x.codigo)}"><td class="pv-uma"${pvTip(x.nome)}>${esc(x.nome||pvDash)}</td><td class="pv-mono">${esc(x.codigo)}</td><td class="pv-uma"${pvTip(x.situacao?.nome)}>${esc(x.situacao?.nome||pvDash)}</td><td class="pv-obs"${pvTip(x.detalhe)}>${x.detalhe?esc(x.detalhe):pvDash}</td></tr>`).join('');
 return `<section class="pv-grupo pv-pecas" data-pv-pecas><h3 class="pv-grupo-titulo">Situação das peças</h3><p class="pv-painel-nota" data-pv-pecas-pior>Situação do pedido: ${esc(p.sit?.situacao?.nome||pvDash)} · a pior das peças</p><div class="pv-moldura"><table class="pv-tabela pv-tabela-pecas"><colgroup><col class="pv-pc-peca"><col class="pv-pc-cod"><col class="pv-pc-sit"><col></colgroup><thead><tr><th>Peça</th><th>Código</th><th>Situação</th><th>Detalhe</th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
}
// A peça escolhida no seletor (null = "Peça: todas").
const pvPecaEscolhida=p=>{const m=p?.mudar;return m&&m.peca!==''&&m.peca!==undefined?(p.pecas||[])[Number(m.peca)]||null:null;};
// A situação de agora e os destinos do que está escolhido: a peça ou o pedido.
const pvMudarAlvo=p=>{const pc=pvPecaEscolhida(p);return pc?{situacao:pc.situacao&&pc.situacao.id!==undefined?pc.situacao:null,destinos:pvDestinosDaPeca(pc),peca:pc}:{situacao:p.sit?.situacao||null,destinos:p.sit?.destinos||[],peca:null};};
function pvMudarHtml(p){
 const s=p.sit;if(!s)return '';
 const pecas=p.pecas||[];
 const semMudar=pvCampo('Situação atual',pvTexto(s.situacao?.nome));
 if(!s.pode_mudar||!s.situacao||!s.destinos.length&&!pecas.length)return `<section class="pv-grupo pv-mudar"><h3 class="pv-grupo-titulo">Mudar situação</h3>${semMudar}${s.motivo?`<p class="pv-painel-nota" data-pv-sem-mudar>${esc(s.motivo)}</p>`:''}</section>`;
 const m=p.mudar||(p.mudar={para:'',obs:'',peca:'',confirmando:false,enviando:false});
 if(m.peca===undefined||m.peca!==''&&!pvPecaEscolhida(p))m.peca='';
 const alvo=pvMudarAlvo(p),atual=pvCampo('Situação atual',pvTexto(alvo.situacao?.nome));
 const destino=alvo.destinos.find(x=>String(x.id)===m.para),preso=pvPreso(destino);
 if(preso&&m.confirmando&&!m.enviando)m.confirmando=false;
 const off=m.enviando||m.confirmando?'disabled':'';
 const opcoes=alvo.destinos.map(x=>`<option value="${esc(x.id)}" ${String(x.id)===m.para?'selected':''}>${esc(x.nome||x.id)}</option>`).join('');
 const seletor=pecas.length?`<select class="pv-trocar-busca" data-pv-mudar-peca data-pv-focus="mudar-peca" aria-label="Peça" ${off}><option value="">Peça: todas</option>${pecas.map((x,i)=>`<option value="${i}" ${String(i)===m.peca?'selected':''}>${esc(`${x.codigo} · ${x.nome||''}`.replace(/ · $/,''))}</option>`).join('')}</select>`:'';
 const pe=m.confirmando&&destino?`<p class="pv-trocar-nota" data-pv-mudar-pergunta>Mudar ${alvo.peca?`a peça ${esc(alvo.peca.codigo)} `:''}de ${esc(alvo.situacao?.nome||pvDash)} para ${esc(destino.nome||destino.id)}?</p><div class="pv-trocar-pe"><button type="button" class="pv-botao" data-pv-mudar-cancelar ${m.enviando?'disabled':''}>Cancelar</button><button type="button" class="pv-botao is-primario" data-pv-mudar-confirmar ${m.enviando?'disabled':''}>${m.enviando?'Mudando…':'Confirmar'}</button></div>`
  :`<div class="pv-trocar-pe"><button type="button" class="pv-botao is-primario" data-pv-mudar-salvar ${destino&&!preso?'':'disabled'}>Mudar situação</button></div>`;
 return `<section class="pv-grupo pv-mudar"><h3 class="pv-grupo-titulo">Mudar situação</h3>${atual}<div class="pv-trocar-caixa"><select class="pv-trocar-busca" data-pv-mudar-para data-pv-focus="mudar-para" aria-label="Nova situação" ${off}><option value="">Escolha a nova situação…</option>${opcoes}</select>${seletor}<input class="pv-trocar-busca" data-pv-mudar-obs data-pv-focus="mudar-obs" value="${esc(m.obs)}" maxlength="${PV_MUDAR_OBS_MAX}" placeholder="Observação (opcional)" aria-label="Observação" autocomplete="off" ${off}>${pe}</div>${!alvo.destinos.length?`<p class="pv-painel-nota" data-pv-peca-sem-destino>${esc(alvo.peca?(alvo.peca.motivo||'Esta peça não tem para onde ir agora.'):'Sem destino a partir desta situação.')}</p>`:''}${preso?pvBloqueioHtml(destino):''}</section>`;
}
// O destino escolhido, se dá para mudar para ele agora (escolhido e não preso).
const pvMudarDestinoLivre=p=>{const m=p?.mudar;if(!p?.sit||!m)return null;const destino=pvMudarAlvo(p).destinos.find(x=>String(x.id)===m.para);return destino&&!pvPreso(destino)?destino:null;};
// O que a troca escolhida pede: a janela da devolução (com a peça, as peças ou o pedido inteiro) ou o POST direto.
function pvMudarJanela(p,destino){
 const para=Number(destino.id),pecas=p.pecas||[],pc=pvPecaEscolhida(p),sit=Number(p.sit?.situacao?.id);
 if(pc)return PV_PEDE_JANELA.has(para)?{modo:'peca',uma:true,pecas:[pvPecaRef(pc)],para,de:Number(pc.situacao?.id),outras:pecas.filter(x=>x!==pc).map(x=>Number(x.situacao?.id))}:null;
 // "Peça: todas": as peças fora de Manutenção (só saem pelo Finalizar) que ainda não estão no destino.
 if(pecas.length&&PDV_SAIDAS.has(para)){const livre=x=>![84677,para].includes(Number(x.situacao?.id)),livres=pecas.filter(livre);return {modo:'peca',pecas:livres.map(pvPecaRef),para,de:sit,outras:pecas.filter(x=>!livre(x)).map(x=>Number(x.situacao?.id))};}
 // Aguardando Devolução sem peças: pela janela, quando ela serve (o servidor diz `pela_janela`;
 // falso = pedido da tela Devolução antiga ou sem peça vendida, e fica a pergunta de sempre).
 if(!pecas.length&&sit===83957&&PDV_SAIDAS.has(para)&&p.sit?.pela_janela!==false)return {modo:'devolucao',preset:para};
 return null;
}
// A resposta do POST (direto ou pela janela) no painel e na lista.
function pvMudarAplicar(p,r,destino){
 if(Array.isArray(r.trocas))p.trocas=pvJuntarSituacoes(r.trocas,p.ocorrencias||[]);
 p.sit=pvSitDe(r)||p.sit;if(Array.isArray(r.pecas))p.pecas=pvPecasDe(r);p.mudar=null;
 const nova=r.situacao&&r.situacao.id!==undefined?r.situacao:destino;
 pvSituacaoDeAgora(p,nova);
 if(pvPainel===p)pvPainelDesenhar();
 return nova;
}
// "Mudar situação" com um destino que pede a janela: abre a janela (ela é a confirmação); senão, a pergunta de sempre.
function pvMudarPedir(p){
 const m=p.mudar,destino=pvMudarDestinoLivre(p);if(!m||!destino||m.enviando)return;
 const j=typeof pdvAbrir==='function'?pvMudarJanela(p,destino):null;
 if(!j){m.confirmando=true;pvPainelDesenhar();document.querySelector('#pv-painel [data-pv-mudar-cancelar]')?.focus();return;}
 if(j.modo==='peca'&&!j.pecas.length){message(`Nenhuma peça para mudar: as peças estão em Manutenção (finalize em Pedidos › Manutenção) ou já em ${destino.nome||destino.id}.`,true);return;}
 pdvAbrir(p.venda,{...j,observacao:m.obs,origem:document.querySelector('#pv-painel [data-pv-mudar-salvar]'),depois:j.modo==='peca'?r=>{if(pvPainel===p)pvMudarAplicar(p,r,destino);}:null});
}
async function pvMudarConfirmar(){
 const p=pvPainel,m=p?.mudar,s=p?.sit;if(!m||!s?.situacao||!m.confirmando||m.enviando)return;
 const destino=pvMudarDestinoLivre(p);if(!destino){m.confirmando=false;pvPainelDesenhar();return;}
 const n=pvNumeroDe(p.venda);
 m.enviando=true;pvPainelDesenhar();
 try{
  // M-837: com uma peça escolhida, `de` é a situação dela e o POST leva `peca` (o id da peça gravada).
  const alvo=pvMudarAlvo(p),corpo={de:Number((alvo.situacao||s.situacao).id),para:Number(destino.id),observacao:m.obs.trim()||null};
  if(alvo.peca)corpo.peca=pvPecaRef(alvo.peca);
  const r=await davinciPost(`/api/pedidos-venda/${encodeURIComponent(n)}/situacao`,corpo);
  // A lista acompanha sem ser relida: a venda aberta e a célula da Situação dela.
  const nova=pvMudarAplicar(p,r,destino);
  message(alvo.peca?`Peça ${alvo.peca.codigo} do pedido ${pvPedidoTexto(p.venda)||n} mudada para ${destino.nome||destino.id}.`:`Situação do pedido ${pvPedidoTexto(p.venda)||n} mudada para ${nova.nome||nova.id}.`);
  // O chamado da parte C deu erro no sistema: a frase dela (a peça ficou gravada).
  if(r?.chamado?.acao==='erro'&&r.chamado.texto)message(String(r.chamado.texto),true);
 }catch(e){
  m.enviando=false;m.confirmando=false;
  if(pvPainel===p){pvPainelDesenhar();pvLerSituacoes(p);}
  message(e?.message||'Não foi possível mudar a situação agora. Tente de novo.',true);
 }
}
function pvSituacoesHtml(p){
 if(p.estado==='carregando')return pvNota('Carregando…');
 if(p.estado==='erro')return pvNota('Não foi possível ler agora.');
 const mudar=pvPecasHtml(p)+pvMudarHtml(p);
 if(!p.trocas.length)return mudar+pvNota('Nenhuma troca de situação registrada.');
 const rows=p.trocas.map(t=>{
  const de=t.de?.nome?String(t.de.nome):'',para=String(t.para?.nome||pvDash),same=!!t.de&&t.para&&String(t.de.id)===String(t.para.id);
  const transicao=same?`<span class="pv-duas"><span${pvTip(para)}>${esc(para)}</span><span class="pv-cinza">só observação</span></span>`:`<span class="pv-duas"><span${pvTip(`${de||pvDash} →`)}>${esc(de||pvDash)} →</span><span${pvTip(para)}>${esc(para)}</span></span>`;
  const usuario=String(t.usuario||pvDash),obs=t.observacao?String(t.observacao):'';
  return `<tr><td>${pvDataHora(t.data,t.hora)}</td><td>${transicao}</td><td class="pv-uma"${pvTip(usuario)}>${esc(usuario)}</td><td class="pv-obs"${pvTip(obs)}>${obs?esc(obs):pvDash}</td></tr>`;
 }).join('');
 return `${mudar}<div class="pv-moldura"><table class="pv-tabela pv-tabela-situacoes"><colgroup><col class="pv-c78"><col class="pv-c186"><col class="pv-c96"><col></colgroup><thead><tr><th>Data e hora</th><th>Transição</th><th>Usuário</th><th>Observação</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

// ─── Status do pedido N (01/12/2026) ─────────────────────────────────────────────────────────────
// O que o Raio-X da Logística mostra do pedido, agora também aqui (a Logística segue igual, por enquanto
// as duas mostram): o status na plataforma aberto campo a campo, o envio (a localização virou coluna do
// Layout em 09/12/2026), a regra da aba Status e o chamado. Vem de GET /api/pedidos-venda/{numero}/logistica, que monta com o mesmo código
// da Logística. O painel Status só lê. No painel Envio, o "Atualizar status" (M-1096, 18/12/2026) consulta a plataforma
// do pedido agora, e o Suspender entrega (M-1035) pede a suspensão; atualizar a localização, editar o caso e as ações
// da regra continuam na Logística.
// Pedido sem caso na Logística (cancelado, cópia antiga, venda ainda sem número): só o que o ERP leu.
async function pvLerStatus(p){
 const n=pvNumeroDe(p.venda);
 if(!n){p.caso=null;p.estado='ok';if(pvPainel===p)pvPainelDesenhar();return;}
 try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(n)}/logistica`);if(!('caso' in d))throw new Error('formato');p.caso=d.caso&&typeof d.caso==='object'?d.caso:null;p.estado='ok';}
 catch(_){p.estado='erro';}
 if(pvPainel===p)pvPainelDesenhar();
}
const pvCopiarBotao=(texto,oque)=>`<button type="button" class="pv-copiar" data-copy="${esc(texto)}" title="Copiar ${esc(oque)}" aria-label="Copiar ${esc(oque)}">${icon('copy')}</button>`;
const PV_APROX='Data aproximada: a plataforma não informa a hora exata deste campo';
function pvStatusLinhasHtml(c){
 const linhas=Array.isArray(c.status_linhas)?c.status_linhas.filter(l=>l&&typeof l==='object'):[];
 if(!linhas.length)return pvCampo('Status',`<strong>${pvTexto(c.status)}</strong>${c.status?pvCopiarBotao(c.status,'a chave do status'):''}`);
 const rows=linhas.map(l=>`<div class="pv-status-linha"><span class="pv-status-quando"${l.aprox?` title="${esc(PV_APROX)}"`:''}><span class="pv-status-aprox">${l.aprox?'~':''}</span>${esc(l.quando||pvDash)}</span><span class="pv-status-oque"><span class="pv-cinza">${esc(l.rotulo||'')}:</span> ${pvTexto(l.valor)}</span></div>`).join('');
 return `<div class="pv-status-linhas">${rows}</div>${linhas.some(l=>l.aprox)?`<p class="pv-status-rodape">~ data aproximada: a plataforma não informa a hora exata deste campo.</p>`:''}`;
}
function pvStatusHtml(p){
 if(p.estado==='carregando')return pvNota('Carregando…');
 if(p.estado==='erro')return pvNota('Não foi possível ler agora.');
 const v=p.venda,c=p.caso,key=p.chave;
 const naConta=v.status_nome?pvCampo('Na conta',pvTexto(v.status_nome)):'';
 const previsao=pvCampo('Previsão de entrega',pvTexto(v.previsao_entrega));
 const situacaoNome=v.bling_situation!==null&&v.bling_situation!==undefined&&v.bling_situation!==''?String(pvNames()[String(v.bling_situation)]||v.bling_situation):'';
 if(!c){
  const rastreio=v.rastreio||'';
  return `<section class="pv-grupo"><h3 class="pv-grupo-titulo">Status na plataforma</h3>${naConta||pvCampo('Na conta',pvDash)}${pvNota('A Logística não acompanha este pedido: sem linha do tempo.')}</section>`
   +`<section class="pv-grupo"><h3 class="pv-grupo-titulo">Envio</h3>${pvCampo('Rastreio',rastreio?`<span class="pv-mono">${esc(rastreio)}</span>${pvCopiarBotao(rastreio,'o rastreio')}`:pvDash)}${previsao}</section>`
   +(situacaoNome?`<section class="pv-grupo"><h3 class="pv-grupo-titulo">Situação</h3>${pvCampo('Situação',esc(situacaoNome))}</section>`:'');
 }
 // Status na plataforma: a linha do tempo, a chave (a mesma da aba Status da Logística) e quando foi lido.
 const temLinhas=Array.isArray(c.status_linhas)&&c.status_linhas.some(l=>l&&typeof l==='object');
 const chave=c.status&&temLinhas?pvCampo('Chave',`<span>${esc(c.status)}</span>${pvCopiarBotao(c.status,'a chave do status')}`):'';
 const status=`<section class="pv-grupo"><h3 class="pv-grupo-titulo">Status na plataforma</h3>${pvStatusLinhasHtml(c)}${chave}${c.status_lido_em?pvCampo('Lido em',esc(c.status_lido_em)):''}${pvAtualizarStatusHtml(p,c)}</section>`;
 // Envio: a devolução (se houver pacote voltando), o rastreio e quando os Correios foram lidos. A
 // localização saiu daqui em 09/12/2026 (Marco): é a coluna Localização do Layout (pedidos2.js).
 const volta=c.volta&&typeof c.volta==='object'?c.volta:null,ida=volta?' (ida)':'';
 const voltaTexto=volta?[volta.rastreio,volta.localizacao].filter(Boolean).join(' — ')+(volta.em?` (${volta.em})`:''):'';
 const rastreio=c.rastreio||v.rastreio||'';
 const lido=c.correios?(c.localizacao_em?`Correios · lido em ${c.rastreio_lido_em||c.localizacao_em} · último movimento ${c.localizacao_em}`:'Sem leitura dos Correios ainda.'):'';
 const envio=`<section class="pv-grupo"><h3 class="pv-grupo-titulo">Envio</h3>`
  +(volta?pvCampo('Devolução',`<span${volta.grave?' class="pv-grave"':''}>${esc(voltaTexto)}</span>`):'')
  +pvCampo(`Rastreio${ida}`,rastreio?`<span class="pv-mono">${esc(rastreio)}</span>${pvCopiarBotao(rastreio,'o rastreio')}`:pvDash)
  +(lido?`<p class="pv-status-rodape">${esc(lido)}</p>`:'')
  +(c.servico_envio?pvCampo('Serviço de envio',esc(c.servico_envio)):'')
  +(c.postagem?pvCampo('Postagem',esc(c.postagem)):'')
  +(c.previsao_transportadora?pvCampo('Previsão da transportadora',esc(c.previsao_transportadora)):'')
  +(c.entregar_ate?pvCampo('Entregar até',esc(c.entregar_ate)):'')
  +previsao
  +(c.entregue_em?pvCampo('Entregue em',esc(c.entregue_em)):'')
  +pvSuspensaoHtml(p,c)
  +pcmLinhaHtml(p,c)
  +(c.problema?pvCampo('Problema',`<span class="pv-grave">${esc(c.problema)}</span>`):'')
  +'</section>';
 // Situação: a de agora, a divergência que a Logística viu e o que a regra da aba Status dela faria.
 const r=c.regra&&typeof c.regra==='object'?c.regra:{},resumo=Array.isArray(r.resumo)?r.resumo.filter(Boolean):[];
 const regra=!r.casou&&!r.resolvido&&c.status?'<strong class="pv-alerta">nenhuma</strong> — combinação nova; decidir na aba Status da Logística.':resumo.length?esc(resumo.join(' · ')):pvDash;
 const situacao=`<section class="pv-grupo"><h3 class="pv-grupo-titulo">Situação</h3>${pvCampo('Situação',pvTexto(situacaoNome||c.situacao))}${c.divergencia?pvCampo('Divergência',`<span class="pv-alerta">${esc(c.divergencia)}</span>`):''}${pvCampo('Regra da aba Status',`${regra}${r.monitorar?' <span class="pv-etiqueta-azul">monitorar</span>':''}`)}</section>`;
 const ch=c.chamado&&typeof c.chamado==='object'?c.chamado:null;
 // M-1098: sem chamado e com o "pode" do DaVinci, o grupo Chamado aparece no painel Envio com o "Abrir chamado no
 // Melhor Envio" (pcmGrupoHtml); a Origem do chamado do Melhor Envio sai com o nome dele (pcmOrigem).
 const chamado=ch?`<section class="pv-grupo"><h3 class="pv-grupo-titulo">Chamado</h3>${pvCampo('Protocolo',ch.protocolo?`<span class="pv-mono">${esc(ch.protocolo)}</span>${pvCopiarBotao(ch.protocolo,'o protocolo')}`:pvDash)}${ch.resolvido===null||ch.resolvido===undefined?'':pvCampo('Estado',ch.resolvido?'Encerrado':'Aberto')}${ch.origem?pvCampo('Origem',esc(pcmOrigem(ch.origem))):''}</section>`:pcmGrupoHtml(p,c);
 return status+envio+situacao+chamado;
}

// ─── Atualizar status (M-1096, 18/12/2026) ───────────────────────────────────────────────────────
// Aprovado pelo dono com as fotos da Logística ("Os demais botões estão aprovados para barra e painel"): o botão
// "Atualizar status" no fim do grupo Status na plataforma do painel "Envio do pedido", só para quem tem o Pedidos
// inteiro e com o caso de uma das 5 plataformas que a Logística consulta (a régua dela: Mercado Livre, Shopee, TikTok,
// Amazon e Temu). Não aparece no painel Status, sem caso, na consulta nem no Raio-X do Flex. Consulta a plataforma
// agora (POST /api/pedidos-venda/<pedido>/atualizar-status, M-1095); a cerca da equipe é do servidor. Deu certo: o
// painel fica com o caso relido, a coluna Status da lista se relê e o aviso diz se o status mudou.
const PV_ATUALIZAR_PLATAFORMAS=new Set(['mercado livre','mercadolivre','ml','shopee','tiktok','tik tok','tiktok shop','amazon','temu']);
const PV_ATUALIZAR_SEM_CONSULTA='A plataforma deste pedido não tem consulta de status.';
const PV_ATUALIZAR_RECUSA={logistica_sem_pedido:'O pedido não tem o número da plataforma.',logistica_sem_integracao:'Não achei a conta deste pedido nas integrações.',
 logistica_nao_ml:PV_ATUALIZAR_SEM_CONSULTA,logistica_nao_shopee:PV_ATUALIZAR_SEM_CONSULTA,logistica_nao_tiktok:PV_ATUALIZAR_SEM_CONSULTA,logistica_nao_amazon:PV_ATUALIZAR_SEM_CONSULTA,
 logistica_nao_temu:PV_ATUALIZAR_SEM_CONSULTA,plataforma_sem_atualizar:PV_ATUALIZAR_SEM_CONSULTA};
const pvAtualizarStatusPode=(p,c)=>p?.tipo==='envio'&&!pvConsulta()&&!!c&&typeof c==='object'&&PV_ATUALIZAR_PLATAFORMAS.has(String(c.plataforma||'').trim().toLowerCase())&&!!pvNumeroDe(p.venda);
function pvAtualizarStatusHtml(p,c){
 if(!pvAtualizarStatusPode(p,c))return '';
 return `<div class="pv-status-atualizar"><button type="button" class="pv-botao" data-pv-atualizar-status ${p.atualizando?'disabled':''}>${p.atualizando?'Consultando…':'Atualizar status'}</button></div>`;
}
function pvAtualizarStatusErro(r,d){
 const code=d?.detail?.code||'';
 if(PV_ATUALIZAR_RECUSA[code])return PV_ATUALIZAR_RECUSA[code];
 if(r?.status===401)return 'Sua sessão terminou. Entre de novo no DaVinci.';
 if(r?.status===403)return 'Sem permissão para atualizar este pedido.';
 if(r?.status===404)return 'A Logística não acompanha este pedido.';
 return 'Não foi possível consultar a plataforma agora. Tente de novo.';
}
async function pvAtualizarStatus(){
 const p=pvPainel,c=p?.caso;if(!pvAtualizarStatusPode(p,c)||p.atualizando)return;
 p.atualizando=true;pvPainelDesenhar();
 let r=null,d=null;
 try{r=await fetch(`/api/pedidos-venda/${encodeURIComponent(pvNumeroDe(p.venda))}/atualizar-status`,{method:'POST',credentials:'same-origin',headers:{Accept:'application/json'}});d=await r.json().catch(()=>null);}
 catch(_){r=null;d=null;}
 p.atualizando=false;
 if(!r?.ok||!d||typeof d!=='object'||!d.caso||typeof d.caso!=='object'){
  if(pvPainel===p)pvPainelDesenhar();
  message(pvAtualizarStatusErro(r,d),true);return;
 }
 p.caso=d.caso;
 if(pvPainel===p)pvPainelDesenhar();
 // A coluna Status da lista se relê (pedidos2.js: pvStatusEnsure).
 pvStatus={...pvStatus,key:''};if(pvOnList())pvRender();
 const antes=String(d.antes||''),depois=String(d.caso.status||'');
 message(antes!==depois?`Status atualizado: ${antes||pvDash} → ${depois||pvDash}`:`Status conferido agora: continua ${depois||pvDash}`);
}

// ─── Suspender entrega (M-1035, 17/12/2026) ──────────────────────────────────────────────────────
// A tela Logística vai sair do menu: o botão "Suspender entrega" (Melhor Envio) dela passa a existir também aqui, no
// grupo Envio do painel "Envio do pedido", com a mesma regra (o servidor diz se pode: `caso.suspensao.pode`, Amazon Envio
// próprio, rastreio dos Correios, antes da entrega, e quem lê tem a Logística "editar"). O DaVinci pede direto ao Melhor
// Envio (POST /api/pedidos-venda/<pedido>/suspender-entrega) ou, sem o acesso a ele, manda ao robô. Na consulta, nada.
const PV_SUSPENDER_RODAPE='Pede ao Melhor Envio para o pacote voltar quando chegar à agência. Só Amazon Envio próprio, Correios, antes da entrega.';
const PV_SUSPENDER_RECUSA={logistica_nao_envio_proprio:'Só pedido da Amazon de Envio próprio tem a entrega suspensa.',logistica_sem_rastreio_correios:'O pedido não tem rastreio dos Correios.',logistica_ja_entregue:'O pacote já foi entregue: não dá para suspender.',logistica_suspensao_ja_pedida:'A suspensão deste pedido já foi pedida.'};
const pvSuspensaoEdita=()=>erpPessoa?erpPessoa.logisticaEdita===true:true;
const pvSuspensaoPode=(p,c)=>p?.tipo==='envio'&&!pvConsulta()&&c?.suspensao?.pode===true&&pvSuspensaoEdita();
function pvSuspensaoHtml(p,c){
 const s=c?.suspensao;if(p.tipo!=='envio'||!s||typeof s!=='object')return '';
 const st=String(s.status||''),pode=pvSuspensaoPode(p,c);
 const valor=st==='solicitada'?`<span class="pv-suspensao is-ok">solicitada${s.em?` em ${esc(s.em)}`:''}${s.por?` · ${esc(s.por)}`:''}</span>`
  :st==='pendente'?`<span class="pv-suspensao pv-cinza">na fila do robô${s.em?` desde ${esc(String(s.em).replace(/^(\d{2}\/\d{2})\/\d{4}/,'$1'))}`:''}</span>`
  :st==='falhou'?`<span class="pv-suspensao pv-grave">falhou${s.motivo?`: ${esc(s.motivo)}`:''}</span>`:pvDash;
 const botao=pode?`<button type="button" class="pv-botao pv-suspender" data-pv-suspender>${st==='falhou'?'Tentar de novo':'Suspender entrega'}</button>`:'';
 return `<div data-pv-suspensao>${pvCampo('Suspensão',`${valor}${botao}`)}${pode?`<p class="pv-status-rodape">${esc(PV_SUSPENDER_RODAPE)}</p>`:''}</div>`;
}
function pvSuspenderAbrir(){
 const p=pvPainel,c=p?.caso;if(!pvSuspensaoPode(p,c)||document.getElementById('pv-suspender'))return;
 const n=pvNumeroDaVenda(p.venda)||pvNumeroDe(p.venda),rastreio=String(c.rastreio||p.venda.rastreio||'');
 const corpo=`<p class="pr-pergunta">Rastreio <span class="pv-mono">${esc(rastreio||pvDash)}</span> (Correios). O Melhor Envio pede aos Correios para o pacote voltar quando chegar à agência de destino.</p><p class="pme-nota">Motivo enviado: "Meu cliente desistiu da compra". No Melhor Envio não tem volta e o frete não é devolvido.</p>`;
 pmeJanela('pv-suspender',`Suspender a entrega do pedido ${esc(n)}?`,corpo,'Suspender entrega','danger',async()=>{
  let r;
  try{r=await fetch(`/api/pedidos-venda/${encodeURIComponent(pvNumeroDe(p.venda))}/suspender-entrega`,{method:'POST',credentials:'same-origin',headers:{Accept:'application/json'}});}
  catch(_){throw new Error('Sem resposta do DaVinci. Tente de novo.');}
  let d=null;try{d=await r.json();}catch(_){}
  if(!r.ok){
   const code=d?.detail?.code||'';
   throw new Error(PV_SUSPENDER_RECUSA[code]||(r.status===401?'Sua sessão terminou. Entre de novo no DaVinci.':r.status===403?'Sem a permissão Logística (editar) no DaVinci.':r.status===404?'A Logística não acompanha este pedido.':'Não foi possível pedir a suspensão agora. Tente de novo.'));
  }
  const st=String(d?.caso?.suspensao?.status||'');
  return async()=>{
   if(pvPainel===p){await pvLerStatus(p);}
   if(st==='solicitada')message('Suspensão pedida ao Melhor Envio.');
   else if(st==='falhou')message(`O Melhor Envio não aceitou a suspensão${d.caso.suspensao.motivo?`: ${d.caso.suspensao.motivo}`:'.'}`,true);
   else message('Suspensão enviada ao robô.');
  };
 });
}

// ─── Abrir chamado no Melhor Envio (M-1098, 18/12/2026) ──────────────────────────────────────────────────────────────
// A tela Logística vai sair do menu: o "Abrir chamado no Melhor Envio" dela passa a existir também no painel "Envio do
// pedido", em dois lugares que abrem a MESMA janela (pedidos2-chamado-me.js, pcmAbrir): a linha Chamado do grupo Envio,
// logo depois da Suspensão, e o grupo Chamado ("Protocolo —", o botão e o rodapé). Só com o "pode" do DaVinci
// (`caso.chamado_me.pode`: Amazon Envio próprio com o rastreio dos Correios, nenhum chamado no pedido e a Logística
// "editar" de quem lê), fora da consulta e nunca no painel Status. Com chamado, o grupo Chamado é o de sempre, sem botão.
const PCM_RODAPE='Abre o atendimento no Melhor Envio e o chamado na aba Chamados. Só Amazon Envio próprio, Correios.';
const PCM_ORIGENS={melhor_envio:'Melhor Envio'};
const pcmOrigem=o=>PCM_ORIGENS[o]||String(o);
const pcmPode=(p,c)=>p?.tipo==='envio'&&!pvConsulta()&&!!c&&typeof c==='object'&&!c.chamado&&c.chamado_me?.pode===true;
const pcmBotao=()=>`<button type="button" class="pv-botao pcm-botao" data-pcm-abrir>Abrir chamado no Melhor Envio</button>`;
const pcmLinhaHtml=(p,c)=>pcmPode(p,c)?`<div data-pv-chamado-me>${pvCampo('Chamado',`${pvDash}${pcmBotao()}`)}</div>`:'';
const pcmGrupoHtml=(p,c)=>pcmPode(p,c)?`<section class="pv-grupo" data-pcm-grupo><h3 class="pv-grupo-titulo">Chamado</h3>${pvCampo('Protocolo',`${pvDash}${pcmBotao()}`)}<p class="pv-status-rodape">${esc(PCM_RODAPE)}</p></section>`:'';

// ─── Envio do pedido N (03/12/2026) ──────────────────────────────────────────────────────────────
// Pedido do dono: "clico em flex ou no tipo do envio aparece as infos ali do lado ... de chamado, de
// status, tudo que tem no pedidos flex que é importante vai aparecer no lado ao clicar, igual os outros".
// Em cima, o tipo do envio e de onde ele veio. No pedido Flex, para quem vê o Flex e com o caso na lista
// do Flex: o Raio-X da vista Pedidos Flex (flex-pedidos.js: fpRaioCorpo) com os mesmos botões, que seguem
// pelas mesmas rotas do DaVinci e pedem a mesma confirmação (flex-pedidos-acoes.js); enquanto ele está
// aberto os casos são relidos de 30 em 30 s e a transportadora do Flex é consultada, como na vista. Nos
// outros envios, no Flex sem caso e para quem não vê o Flex: o que a Logística guarda do pedido (status,
// rastreio, situação e chamado), o mesmo do painel Status, com o "Atualizar status" (M-1096) e o Suspender entrega
// (M-1035).
function pvFlexNoPainel(){const p=pvPainel;return !!p&&p.tipo==='envio'&&p.flex===true&&pvOnList()&&typeof flexAcesso!=='undefined'&&flexAcesso.ok===true&&typeof fpRaioCorpo==='function';}
function pvFlexCaso(p){
 const n=pvNumeroDe(p.venda),m=String(p.venda.number||'');
 return fpRows.find(c=>n&&String(c.pedido_bling||'')===n)||fpRows.find(c=>m&&String(c.pedido_marketplace||'')===m)||null;
}
function pvLerEnvio(p){
 if(p.flex&&typeof flexAcessoEnsure==='function')flexAcessoEnsure().then(()=>{
  if(pvPainel!==p)return;
  if(pvFlexNoPainel()){fpEnsure();if(typeof fpTkEnsure==='function')fpTkEnsure();}
  pvPainelDesenhar();
 });
 if(p.me)pmeLer(p.me);
 // Na consulta, o que a Logística guarda do pedido (a rota de um pedido só) é do Pedidos inteiro.
 return pvConsulta()?null:pvLerStatus(p);
}
function pvEnvioHtml(p){
 const e=p.envio,origem=e.fonte==='cadastro'?'Pelo cadastro da conta: a plataforma não informa o envio deste pedido.':e.detalhe?`A plataforma informa "${e.detalhe}".`:'Informado pela plataforma.';
 const tipo=`<section class="pv-grupo" data-pv-envio-tipo><h3 class="pv-grupo-titulo">Tipo de envio</h3>${pvCampo('Envio',`<strong>${esc(e.nome)}</strong>`)}<p class="pv-status-rodape">${esc(origem)}</p></section>`;
 if(pvFlexNoPainel()){
  const c=pvFlexCaso(p);
  if(c)return `${tipo}<div class="fx-lado pv-raio" data-pv-raio="${esc(c.id)}">${fpRaioCorpo(c)}</div>`;
  if(!fpLido&&!fpErro)return tipo+pvNota('Carregando o Raio-X do Flex…');
 }
 // 14/12/2026 (dono: "precisamos fazer tudo na aba que abre em envio proprio"): no envio próprio, embaixo da Situação,
 // a etiqueta do Melhor Envio inteira (pedidos2-melhor-envio.js), com os botões da etapa no pé do painel.
 return tipo+(pvConsulta()?'':pvStatusHtml(p))+(p.me?pmeSecao(p.me):'');
}

// ─── Pedido N: o resumo (M-179) ──────────────────────────────────────────────────────────────────
async function pvLerResumo(p){
 const v=p.venda,n=pvNumeroDe(v);
 // 11/12/2026: quem só consulta (as três equipes de venda) lê o pedido pelo DaVinci, na cerca dela, sem o cliente e
 // sem os totais; o frete e a situação de agora são do Pedidos inteiro.
 const consulta=pvConsulta(),onde=`channel=${encodeURIComponent(v.channel)}&store=${encodeURIComponent(v.store_id)}&number=${encodeURIComponent(pvNumeroDaVenda(v))}`;
 const resumo=(async()=>{
  try{const r=consulta?await fetch(`/api/pedidos-consulta/resumo?${onde}`,{credentials:'same-origin',headers:{Accept:'application/json'}}):await fetch(`/api/erp-local/store-sales/resumo?${onde}`,{headers:{Accept:'application/json'}});const d=await r.json().catch(()=>null);if(!r.ok||!d||typeof d!=='object')throw new Error('resumo');p.resumo=d;p.resumoEstado='ok';}
  catch(_){p.resumoEstado='erro';}
  if(pvPainel===p)pvPainelDesenhar();
 })();
 // M-787: a ficha da venda (a mesma leitura da janela "Pedido de venda"): o cliente, o endereço de entrega, o frete
 // e o transporte. Quem só consulta não a lê (o painel das equipes não mostra o cliente).
 const detalhe=consulta?null:(async()=>{
  try{const r=await fetch(`/api/erp-local/store-sales/detail?${onde}`,{headers:{Accept:'application/json'}});const d=await r.json().catch(()=>null);if(!r.ok||!d||typeof d!=='object')throw new Error('detalhe');p.detalhe=d;p.detalheEstado='ok';}
  catch(_){p.detalhe=null;p.detalheEstado='erro';p.editar=null;}
  if(pvPainel===p)pvPainelDesenhar();
 })();
 if(!n){await Promise.all([resumo,detalhe]);return;}
 const frete=consulta?null:(async()=>{
  try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(n)}/frete`);p.frete=d.frete_plataforma??null;p.freteEstado='ok';}catch(_){p.freteEstado='erro';}
  if(pvPainel===p)pvPainelDesenhar();
 })();
 const alt=(async()=>{
  try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(n)}/alteracoes`);p.alt=pvAltDe(d);}
  catch(_){p.alt={estado:'erro',alteracoes:[],pode_alterar:false};}
  if(pvPainel===p)pvPainelDesenhar();
 })();
 // 30/11/2026: a situação de agora, para o resumo não dizer "Em aberto" de um pedido que o robô já levou
 // adiante (a frase de por que não dá para alterar já vinha certa; a Situação do grupo VENDA, não).
 const sit=consulta?null:(async()=>{
  try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(n)}/situacoes`);pvSituacaoDeAgora(p,d.situacao);}catch(_){return;}
  if(pvPainel===p)pvPainelDesenhar();
 })();
 const nota=consulta?null:pvLerNota(p,n);
 await Promise.all([resumo,detalhe,frete,alt,sit,nota]);
}
// M-1012 (17/12/2026, Prévia 177): a nota do pedido no DaVinci ("dd/mm - texto", a mais nova em cima), lida ao abrir a
// ficha, com a conta da venda (como o Cupom). Só aparece com linha: vazia, erro ou sem acesso (403) não mostram nada.
// Quem só consulta não a lê (a ficha da consulta não tem a aba Pedido inteira).
async function pvLerNota(p,n){
 try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(n)}/nota?loja=${encodeURIComponent(p.venda.store_id??'')}`);p.nota=Array.isArray(d.linhas)?d.linhas.filter(l=>typeof l==='string'&&l.trim()).map(l=>l.trim()):null;}
 catch(_){p.nota=null;return;}
 if(pvPainel===p&&p.nota?.length)pvPainelDesenhar();
}
const pvNotaDoPedidoHtml=p=>p.nota?.length?`<section class="pv-grupo" data-pv-nota-pedido><h3 class="pv-grupo-titulo">Nota do pedido</h3><p class="pv-nota-pedido">${esc(p.nota.join('\n'))}</p></section>`:'';
// A resposta das ALTERAÇÕES (GET, ou a das rotas que gravam): a lista, quem pode o quê e o estoque.
const pvAltDe=d=>({estado:'ok',alteracoes:Array.isArray(d.alteracoes)?d.alteracoes:[],pode_alterar:d.pode_alterar===true,motivo:d.motivo||null,aviso_nota:typeof d.aviso_nota==='string'&&d.aviso_nota.trim()?d.aviso_nota.trim():null,pode_incluir:d.pode_incluir===true,pode_tirar:d.pode_tirar===true,pode_tirar_o_unico:d.pode_tirar_o_unico===true,sem_produto:d.sem_produto===true,total_sem_produto:pvNum(d.total_sem_produto),produtos_sem_produto:pvNum(d.produtos_sem_produto),incluidos:Array.isArray(d.incluidos)?d.incluidos.map(String):[],estoque:d.estoque&&typeof d.estoque==='object'?d.estoque:null});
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
// 14/12/2026 (pedido 261211JGHN7BQP): a lista que chega já pode trazer as alterações (o resumo lê o pedido como ele
// está guardado), e reaplicar TODAS por cima apagava o produto: tirado o `x` incluído a 0,01 e depois trocado o vendido
// para `x`, o "tirado" de antes levava a linha vendida e o pedido aparecia sem produto. Só se aplica o que a lista
// ainda NÃO traz: das alterações (da mais antiga para a mais nova) acha-se até onde a lista já está de acordo — cada
// código mexido presente ou ausente conforme a ÚLTIMA alteração dele até ali — e aplica-se só o resto.
function pvJaNaLista(itens,alts){
 const chave=s=>String(s).toLowerCase(),tem=sku=>itens.some(i=>pvMesmo(i.sku,sku)),fica=new Map();let ate=0;
 alts.forEach((a,k)=>{
  if(a.tipo==='produto_trocado'){if(!a.sku_depois)return;if(a.sku_antes)fica.set(chave(a.sku_antes),false);fica.set(chave(a.sku_depois),true);}
  else if(a.tipo==='produto_incluido'){if(!a.sku_depois)return;fica.set(chave(a.sku_depois),true);}
  else if(a.tipo==='produto_removido'){if(!a.sku_antes)return;fica.set(chave(a.sku_antes),false);}
  else return;
  if([...fica].every(([sku,dentro])=>tem(sku)===dentro))ate=k+1;
 });
 return ate;
}
function pvProdutos(p){
 // 17/12/2026, o pedido fake: sem produto da venda no espelho do DaVinci, a lista do Estoque volta à venda da loja;
 // vale o espelho: da venda, nenhum produto — só os que o Incluir pôs depois (as alterações, por cima da lista vazia).
 const base=p.alt?.sem_produto===true?[]:Array.isArray(p.resumo?.produtos)?p.resumo.produtos:pvItems(p.venda).map(i=>({sku:i.sku,nome:i.nome,quantidade:i.quantidade,valor_total:null,kit:!!i.kit,componentes:Array.isArray(i.componentes)?i.componentes:[]}));
 const itens=base.map(i=>({...i,componentes:Array.isArray(i.componentes)?i.componentes.filter(c=>c&&typeof c==='object'):[]}));
 const alts=(p.alt?.alteracoes||[]).slice().reverse();
 for(const a of alts.slice(pvJaNaLista(itens,alts))){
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
// (tirar só passa o valor de uma linha para outra). 14/12/2026: o incluído que depois saiu sem ninguém receber o
// valor (tirado por aqui: `sku_recebe` vazio) deixa de somar; o que foi trocado segue somando com o código novo.
// 17/12/2026, o pedido fake (`sem_produto`): a lixeira deixou o pedido sem produto da venda. Os totais são os do
// espelho do DaVinci, o mesmo que o Faturamento soma: Produtos e Desconto = os incluídos por aqui depois (0 sem nenhum)
// e o total que ficou (o frete). Também depois de um Incluir no pedido vazio: nunca mais os da venda na loja.
function pvTotais(p){
 if(p.alt?.sem_produto===true){const v=(p.alt.produtos_sem_produto??0).toFixed(2),t={...(p.resumo?.totais||{}),produtos:v,desconto:v};if(p.alt.total_sem_produto!==null)t.total=p.alt.total_sem_produto.toFixed(2);return t;}
 const t={...(p.resumo?.totais||{})},chave=s=>String(s??'').toLowerCase(),de=new Map();
 let extra=0;
 for(const a of (p.alt?.alteracoes||[]).slice().reverse()){
  if(a.tipo==='produto_incluido'){const v=pvNum(a.valor)??0,k=chave(a.sku_depois);extra+=v;de.set(k,(de.get(k)??0)+v);}
  else if(a.tipo==='produto_trocado'&&a.sku_depois&&de.has(chave(a.sku_antes))){const v=de.get(chave(a.sku_antes));de.delete(chave(a.sku_antes));de.set(chave(a.sku_depois),(de.get(chave(a.sku_depois))??0)+v);}
  else if(a.tipo==='produto_removido'&&de.has(chave(a.sku_antes))){if(!a.sku_recebe)extra-=de.get(chave(a.sku_antes));de.delete(chave(a.sku_antes));}
 }
 extra=Math.round(extra*100)/100;
 if(!extra)return t;
 const somar=v=>(Math.round(((pvNum(v)??0)+extra)*100)/100).toFixed(2);
 if(pvNum(t.produtos)!==null)t.produtos=somar(t.produtos);
 if(pvNum(t.produtos)!==null)t.desconto=somar(t.desconto);
 return t;
}
const pvPodeAlterar=p=>!!pvNumeroDe(p.venda)&&!pvCopia(p.venda)&&p.alt?.estado==='ok'&&p.alt.pode_alterar===true;
const pvPodeIncluir=p=>pvPodeAlterar(p)&&p.alt.pode_incluir===true;
// A lixeira só com o resumo da conta lido: a pergunta diz o valor da linha (sem ele, "—"), e a lista
// que vem antes do resumo (a da tela) pode vir em outra ordem.
// O pedido fake (07/12/2026): com `pode_tirar_o_unico` a lixeira vale também para o único produto: ninguém recebe o
// valor e o pedido fica sem produto. 17/12/2026: a rota manda a chave sempre que a lixeira grava só no DaVinci (antes
// só com os pedidos no ERP próprio, e a lixeira do último produto nunca aparecia); o único é o da lista de agora
// (pvProdutos), com as alterações já feitas: o pedido de 3 produtos que ficou com 1 pelo DaVinci mostra a lixeira nele.
const pvPodeTirar=(p,itens)=>pvPodeAlterar(p)&&p.resumoEstado==='ok'&&((p.alt.pode_tirar===true&&itens.length>=2)||(p.alt.pode_tirar_o_unico===true&&itens.length===1));
// A linha da caixa aberta é achada pelo CÓDIGO guardado ao abrir (a lista muda quando o resumo chega).
const pvIndiceDe=(itens,sku)=>sku===undefined||sku===null?-1:itens.findIndex(i=>pvMesmo(i.sku,sku));
// O estoque do produto (M-190): {disponivel, falta} da rota; null = sem leitura (nada após o código).
function pvEstoqueDe(p,sku){
 const e=p.alt?.estoque;if(!e)return null;
 const k=Object.keys(e).find(x=>pvMesmo(x,sku)),v=k!==undefined?e[k]:null;
 return v&&typeof v.falta==='boolean'&&pvNum(v.disponivel)!==null?v:null;
}
const PV_LIXEIRA='<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/></svg>';
// Por que o "Alterar" não aparece agora (a frase vem da rota; 30/11/2026: a tela só escondia o botão).
const pvPorQueNaoAltera=p=>pvNumeroDe(p.venda)&&!pvCopia(p.venda)&&p.alt?.estado==='ok'&&p.alt.pode_alterar!==true&&p.alt.motivo?String(p.alt.motivo):'';
// Após o código (M-190), em quem pode alterar: "estoque N" (o disponível, negativo vira 0) ou "sem estoque" e,
// desde 11/12/2026, o "Alterar" em todo produto (sem leitura do saldo: só o "Alterar"). A lixeira (M-189)
// numa coluna de 28px à direita, com 2 ou mais produtos.
// A nota não segura mais a alteração (11/12/2026): a rota manda a frase (`aviso_nota`) e a tela só avisa.
const pvAvisoDaNota=p=>pvPodeAlterar(p)&&p.alt.aviso_nota?String(p.alt.aviso_nota):'';
const PV_DICA_COM_ESTOQUE='Estoque disponível deste produto.';
const PV_DICA_SEM_ESTOQUE='Sem estoque disponível para este pedido: dá para trocar por um produto com estoque.';
function pvEstoqueHtml(p,i,idx){
 if(!pvPodeAlterar(p))return '';
 const e=pvEstoqueDe(p,i.sku),sep='<span class="pv-sep"> · </span>';
 const estoque=!e?'':e.falta?`${sep}<span class="pv-estoque" data-pv-estoque title="${esc(PV_DICA_SEM_ESTOQUE)}">sem estoque</span>`:`${sep}<span class="pv-estoque" data-pv-estoque title="${esc(PV_DICA_COM_ESTOQUE)}">estoque ${esc(qty(Math.max(0,Number(e.disponivel))))}</span>`;
 return `${estoque}${sep}<button type="button" class="pv-alterar" data-pv-alterar="${idx}">Alterar</button>`;
}
function pvProdutosHtml(p){
 const itens=pvProdutos(p),lixeira=pvPodeTirar(p,itens),cols=lixeira?4:3,valor=v=>p.resumoEstado==='carregando'&&(v===null||v===undefined)?'…':pvMoney(v);
 const naTroca=pvIndiceDe(itens,p.trocar?.sku_antes),naLixeira=lixeira?pvIndiceDe(itens,p.tirar?.sku):-1;
 const rows=itens.map((i,idx)=>{
  const tirar=lixeira?`<td class="pv-lixeira-celula"><button type="button" class="pv-lixeira" data-pv-tirar="${idx}" title="Tirar do pedido" aria-label="Tirar ${esc(i.sku)} do pedido">${PV_LIXEIRA}</button></td>`:'';
  const own=`<tr class="pv-item"><td><span class="pv-item-nome"${pvTip(i.nome||i.sku)}>${esc(i.nome||i.sku||pvDash)}</span><span class="pv-item-sku"><span class="pv-mono">${esc(i.sku||pvDash)}</span>${pvEstoqueHtml(p,i,idx)}</span></td><td class="pv-right">${esc(i.quantidade||pvDash)}</td><td class="pv-right">${valor(i.valor_total)}</td>${tirar}</tr>`;
  const comps=(i.componentes||[]).map(c=>`<tr class="pv-comp"><td><span class="pv-item-nome"${pvTip(c.nome||c.sku)}>${esc(c.nome||c.sku||pvDash)}</span><span class="pv-item-sku"><span class="pv-mono">${esc(c.sku||pvDash)}</span></span></td><td class="pv-right">${esc(c.quantidade||pvDash)}</td><td class="pv-right">${pvDash}</td>${lixeira?'<td></td>':''}</tr>`).join('');
  return own+comps+(idx===naTroca?pvTrocarHtml(p,cols):'')+(idx===naLixeira?pvTirarHtml(p,itens,cols):'');
 }).join('')||`<tr><td colspan="3" class="pv-cinza">${pvDash}</td></tr>`;
 const porque=pvPorQueNaoAltera(p),nota=pvAvisoDaNota(p),incluir=p.incluir&&pvPodeIncluir(p)?pvIncluirHtml(p,cols):'';
 return `<div class="pv-moldura"><table class="pv-tabela pv-tabela-produtos"><colgroup><col><col class="pv-c44"><col class="pv-c96">${lixeira?'<col class="pv-c28">':''}</colgroup><thead><tr><th>Produto</th><th class="pv-right">Qtd</th><th class="pv-right">Valor total</th>${lixeira?'<th aria-label="Tirar"></th>':''}</tr></thead><tbody>${rows}${incluir}</tbody></table></div>${porque?`<p class="pv-painel-nota" data-pv-sem-alterar>${esc(porque)}</p>`:''}${nota?`<p class="pv-painel-nota" data-pv-aviso-nota>${esc(nota)}</p>`:''}`;
}
// M-787 (11/12/2026, prévia aprovada pelo dono com fotos): o clique no número do pedido abre aqui a ficha inteira da
// venda — o que antes se dividia entre este painel (Cliente, Venda, Produtos, Totais, Alterações) e a janela "Pedido
// de venda" de página inteira (store-sales.js, que continua no clique do Cliente). Desde a M-888, em
// abas (logo abaixo). Pedido: o botão "Alterar cliente e endereço", Dados do cliente, Endereço de entrega, Transportador,
// Detalhes da venda, Dados adicionais e (M-1012, só com linha) a Nota do pedido. Produto: Itens do pedido de venda (Alterar, Incluir e a lixeira de sempre),
// Totais e Alterações. Cupom: o brinde da oferta. Sem os botões "Rastreio" e "Imprimir etiqueta" (a etiqueta segue nas
// colunas da lista) e sem o número do sistema antigo. As partes da ficha vêm da
// leitura dela (p.detalhe): a caminho, "Carregando…"; se ela não achou a venda, "—", e o resto do painel fica normal.
function pvResumoHtml(p){
 const v=p.venda,n=pvNumeroDe(v);
 const aba=(id,html)=>`<div role="tabpanel" class="pv-aba-painel" id="pv-aba-painel-${id}" aria-labelledby="pv-aba-${id}" ${p.aba===id?'':'hidden'}>${html}</div>`;
 const situacao=v.bling_situation!==null&&v.bling_situation!==undefined&&v.bling_situation!==''?String(pvNames()[String(v.bling_situation)]||v.bling_situation):'';
 const grupo=(titulo,campos)=>`<section class="pv-grupo"><h3 class="pv-grupo-titulo">${esc(titulo)}</h3>${campos.join('')}</section>`;
 const itensTitulo=pvConsulta()?'Produtos':'Itens do pedido de venda';
 const titulo=pvPodeIncluir(p)?`<div class="pv-grupo-cabeca"><h3 class="pv-grupo-titulo">${itensTitulo}</h3><button type="button" class="pv-botao" data-pv-incluir ${p.incluir?.enviando?'disabled':''}>Incluir</button></div>`:`<h3 class="pv-grupo-titulo">${itensTitulo}</h3>`;
 const produtos=`<section class="pv-grupo" data-pv-itens>${titulo}${pvProdutosHtml(p)}</section>`;
 // 11/12/2026: o painel das equipes de venda (quem só consulta): a venda, os produtos e as alterações.
 // M-787: sem a linha do número do sistema (a coluna Número saiu, M-786).
 if(pvConsulta())return aba('pedido',grupo('Venda',[pvCampo('Data',esc(pvDay(v))),pvCampo('Situação',pvTexto(situacao)),pvCampo('Conta',`<span class="pv-conta">${storeMark(v.channel)}<span class="pv-conta-nome">${pvTexto(v.store)}</span></span>`),pvCampo('Marketplace',pvTexto(pvMarketplace(v))),pvCampo('Pedido marketplace',`<span class="pv-mono">${pvTexto(pvNumeroVisivel(v))}</span>`)]))+aba('produto',produtos+(n?pvAlteracoesHtml(p):''));
 const f=p.detalheEstado==='ok'&&p.detalhe?p.detalhe:null,b=f?.buyer||{},e=f?.recipient||{};
 const daFicha=valor=>p.detalheEstado==='carregando'?'Carregando…':pvTexto(valor);
 const dinheiro=valor=>valor===null||valor===undefined||valor===''?pvDash:pvMoney(valor);
 const cliente=grupo('Dados do cliente',[pvCampo('Cliente',pvTexto(b.name||p.resumo?.cliente?.nome||v.buyer)),pvCampo('CPF/CNPJ',daFicha(b.document)),pvCampo('Conta',pvTexto(v.store)),pvCampo('Situação na conta',daFicha(f?.status))]);
 // TOTAIS: com as alterações gravadas (pvProdutos e pvTotais); o Frete é o da venda (o da ficha).
 const itens=pvProdutos(p),t=pvTotais(p),carregando=p.resumoEstado==='carregando';
 const fretePlataforma=!n?pvDash:p.freteEstado==='carregando'?'Carregando…':p.freteEstado==='erro'?'Não foi possível ler agora.':pvMoney(p.frete);
 const totais=grupo('Totais',[pvCampo('Nº de itens',esc(qty(itens.length))),pvCampo('Soma das quantidades',esc(qty(itens.reduce((soma,i)=>soma+(pvNum(i.quantidade)??0),0)))),
  pvCampo('Total dos itens',carregando?'Carregando…':dinheiro(t.produtos)),pvCampo('Frete',p.detalheEstado==='carregando'?'Carregando…':dinheiro(f?.freight)),pvCampo('Frete da plataforma',fretePlataforma),
  pvCampo('Desconto',carregando?'Carregando…':dinheiro(t.desconto??f?.discount)),pvCampo('Total da venda',`<strong>${dinheiro(t.total??v.total)}</strong>`)]);
 const detalhes=grupo('Detalhes da venda',[pvCampo('Número do pedido',`<span class="pv-mono">${pvTexto(pvNumeroVisivel(v))}</span>`),pvCampo('Data da venda',esc(pvDay(v))),pvCampo('Número loja virtual',`<span class="pv-mono">${daFicha((f?.orders||[]).join(', '))}</span>`),pvCampo('Origem canal venda',pvTexto(pvMarketplace(v))),pvCampo('Situação',pvTexto(situacao))]);
 const transporte=grupo('Transportador',[pvCampo('Logística',daFicha(f?saleLogistica(f.fulfilled_by):'')),pvCampo('Serviço',pvTexto(plataformaDoCadastro(v.channel)?`Logística ${plataformaDoCadastro(v.channel)}`:''))]);
 const endereco=grupo('Endereço de entrega',[['Nome',e.name],['CEP',e.postal_code],['UF',e.state],['Cidade',e.city],['Bairro',e.district],['Endereço',e.street],['Número',e.number],['Complemento',e.complement],['Telefone',e.phone]].map(([rotulo,valor])=>pvCampo(rotulo,daFicha(valor))));
 const corrigido=(f?.edits||[]).map(x=>`${x.actor}, ${when(x.at)}: ${(x.fields||[]).join(', ')}`).join(' · ');
 const adicionais=grupo('Dados adicionais',[pvCampo('Comprador guardado em',daFicha(f?.captured_at?when(f.captured_at):'')),pvCampo('O que falta na leitura',daFicha(f?(f.missing||[]).join(', ')||'Nada':'')),...(corrigido?[pvCampo('Corrigido à mão',esc(corrigido))]:[])]);
 return aba('pedido',pvCompradorHtml(p)+cliente+endereco+transporte+detalhes+adicionais+pvNotaDoPedidoHtml(p))+aba('produto',produtos+totais+(n?pvAlteracoesHtml(p):''))+aba('cupom',pvCupomHtml(p));
}

// ─── As abas da ficha (M-888, 15/12/2026, prévia aprovada pelo dono) ─────────────────────────────
// "Pedido N" em três partes, entre o título e o corpo: Pedido (o cliente, a entrega e a venda), Produto (os itens, os
// totais e as alterações) e Cupom (o brinde da oferta). Abre sempre na Pedido; outro pedido volta para ela, e uma
// leitura que chega não muda a aba. Trocar de aba fecha a caixa aberta (como o Esc); enviando, não troca. Quem só
// consulta não tem a Cupom (a consulta não vê o total da venda).
const PV_ABAS=[['pedido','Pedido'],['produto','Produto'],['cupom','Cupom']];
const pvAbas=()=>PV_ABAS.filter(([id])=>id!=='cupom'||!pvConsulta());
function pvAbasHtml(p){
 return `<div class="pv-abas" role="tablist" aria-label="Partes do pedido">${pvAbas().map(([id,nome])=>`<button type="button" role="tab" id="pv-aba-${id}" aria-selected="${p.aba===id}" aria-controls="pv-aba-painel-${id}" data-pv-aba="${id}" data-pv-focus="aba-${id}">${nome}</button>`).join('')}</div>`;
}
function pvAbaTrocar(id){
 const p=pvPainel;if(!p||p.tipo!=='resumo'||p.aba===id||!pvAbas().some(a=>a[0]===id)||pvEnviando(p)||p.editar?.enviando)return;
 pvFecharCaixas(p);p.editar=null;p.aba=id;
 // O Cupom é lido na primeira vez que a aba abre; se a leitura falhou, ao abrir de novo.
 if(id==='cupom'&&(!p.cupom||p.cupom.estado==='erro'))pvLerCupom(p);
 pvPainelDesenhar({topo:true});
}
// A aba Cupom: o brinde da oferta do pedido não pago (Shopee e TikTok), só leitura: o mesmo bloco da aba Cupom do
// Atendimento, onde ficam o Adicionar e o Dispensar. Sem o número do sistema, "—", sem chamar a rota.
async function pvLerCupom(p){
 const n=pvNumeroDe(p.venda);if(!n){p.cupom={estado:'ok',dados:null};return;}
 p.cupom={estado:'carregando'};
 try{const d=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(n)}/cupom?loja=${encodeURIComponent(p.venda.store_id??'')}`);p.cupom={estado:'ok',dados:d.cupom&&typeof d.cupom==='object'?d.cupom:null};}
 catch(_){p.cupom={estado:'erro'};}
 if(pvPainel===p)pvPainelDesenhar();
}
const PV_CUPOM_CENTROS={celular:'Celular',eletro:'Eletro',mala:'Mala'};
const PV_CUPOM_SITUACOES={adicionado:'Adicionado',dispensado:'Dispensado',expirado:'Expirado',incerto:'Incerto'};
// O nome com o artigo, para a frase de quem não avisa o pedido aguardando pagamento.
const PV_CUPOM_QUEM={amazon:'A Amazon',ml:'O Mercado Livre',magalu:'O Magalu',carrefour:'O Carrefour',temu:'A Temu',aliexpress:'O AliExpress',shein:'A Shein',netshoes:'A Netshoes',site:'O site'};
const pvCupomReais=v=>Number(v).toLocaleString('pt-BR',{maximumFractionDigits:0});
// Abaixo da 1ª faixa vem só o `ate` (299 = "abaixo de R$ 300"); na última, só o `piso`.
function pvCupomFaixa(d){
 const piso=pvNum(d.piso),ate=pvNum(d.ate);
 if(piso===null)return ate===null?pvDash:`abaixo de R$ ${pvCupomReais(ate+1)}`;
 return `R$ ${pvCupomReais(piso)} ${ate===null?'em diante':`a ${pvCupomReais(ate)}`}`;
}
const pvCupomQuando=iso=>{const q=pvQuando(iso);return q?`${q.dia}/${q.ano}, ${q.hora}`:pvDash;};
function pvCupomHtml(p){
 const c=p.cupom;if(!c)return '';
 if(c.estado==='carregando')return pvNota('Carregando…');
 if(c.estado==='erro')return pvNota('Não foi possível ler agora.');
 const d=c.dados;if(!d)return pvNota(pvDash);
 const grupo=(titulo,corpo)=>`<section class="pv-grupo"><h3 class="pv-grupo-titulo">${esc(titulo)}</h3>${corpo}</section>`;
 const texto=typeof d.mensagem?.texto==='string'?d.mensagem.texto.trim():'';
 const brinde=grupo('Brinde do cupom',pvCampo('Centro de custo',pvTexto(PV_CUPOM_CENTROS[d.centro]||d.centro))+pvCampo('Total da venda',`<strong>${pvMoney(d.total)}</strong>`)+pvCampo('Faixa',esc(pvCupomFaixa(d)))+pvCampo('Brinde',esc(d.nome||'Sem brinde'))+(d.nome?pvCampo('Código',`<span class="pv-mono">${pvTexto(d.codigo)}</span>`):''));
 // Fora da Shopee e do TikTok a plataforma não avisa o pedido não pago: não há oferta nem brinde a acompanhar. AliExpress
 // e Shein entram no sistema antes de a loja receber (14/12): sem pagamento, a frase não diz que chegou pago.
 if(d.sem_oferta)return brinde+grupo('Oferta',pvCampo('Mensagem',pvDash)+pvNota(`${PV_CUPOM_QUEM[p.venda.channel]||'A plataforma'} não avisa pedido aguardando pagamento${d.pago?': este pedido já chegou pago':''}.`));
 const oferta=grupo('Oferta',pvCampo('Pedido criado',esc(pvCupomQuando(d.pedido_criado)))+pvCampo('Mensagem enviada',esc(pvCupomQuando(d.mensagem?.enviada_em)))+pvCampo('Aguardando pagamento',d.aguardando_pagamento?'Sim':'Não')+(texto?`<p class="pv-cupom-texto">${esc(texto)}</p>`:''));
 return brinde+oferta+grupo('Brinde no pedido',pvCampo('Situação',pvTexto(PV_CUPOM_SITUACOES[d.situacao]||d.situacao))+(d.mensagem&&d.nome?pvNota(`Se o cliente pagar depois da mensagem, o ${d.nome} entra sozinho no pedido (R$ 0,01) e aparece também em Produto e em Alterações.`):''));
}

// "Alterar cliente e endereço" (M-787: o mesmo da janela da venda, de 08/12/2026): o botão no alto do painel para quem
// pode corrigir (saleEditAllowed) e com a ficha lida; aberto, os campos do cliente e do endereço de entrega com o que a
// ficha tem. Salvar grava só na leitura do comprador que o ERP guarda (POST /api/erp-local/store-sales/comprador), a
// resposta já é a ficha nova e o painel relê o resto; nada vai à conta. O que a pessoa digita fica em p.editar: um
// redesenho do painel (uma leitura que chega) não apaga.
function pvCompradorHtml(p){
 const ed=p.editar;
 if(!ed)return saleEditAllowed()&&p.detalheEstado==='ok'&&p.detalhe?'<div class="pv-painel-acoes"><button type="button" class="pv-botao" data-pv-comprador title="Corrigir o cliente e o endereço de entrega desta venda. Fica guardado só aqui.">Alterar cliente e endereço</button></div>':'';
 const campo=(lado,[chave,rotulo])=>`<label class="pv-campo pv-campo-editar"><span class="pv-rotulo">${esc(rotulo)}</span><input type="text" class="pv-trocar-busca" data-pv-comprador-campo="${lado}.${chave}" data-pv-focus="comprador.${lado}.${chave}" value="${esc(ed[lado][chave])}" maxlength="120" autocomplete="off" ${ed.enviando?'disabled':''}></label>`;
 return `<section class="pv-grupo pv-comprador" data-pv-comprador-caixa><h3 class="pv-grupo-titulo">Alterar cliente e endereço</h3>${SALE_EDIT_FIELDS.buyer.map(x=>campo('buyer',x)).join('')}<h4 class="pv-grupo-sub">Endereço de entrega</h4>${SALE_EDIT_FIELDS.recipient.map(x=>campo('recipient',x)).join('')}<p class="pv-painel-nota">A correção fica guardada só no DaVinci: a etiqueta e a nota que a conta emite seguem com o dado da conta.</p><div class="pv-trocar-pe"><button type="button" class="pv-botao" data-pv-comprador-cancelar ${ed.enviando?'disabled':''}>Cancelar</button><button type="button" class="pv-botao is-primario" data-pv-comprador-salvar ${ed.enviando?'disabled':''}>${ed.enviando?'Salvando…':'Salvar'}</button></div></section>`;
}
function pvCompradorAbrir(){
 const p=pvPainel,d=p?.detalhe;if(!p||p.tipo!=='resumo'||!d||p.detalheEstado!=='ok'||!saleEditAllowed()||pvEnviando(p))return;
 pvFecharCaixas(p);
 p.editar={buyer:{},recipient:{},enviando:false};
 for(const lado of ['buyer','recipient'])for(const [chave] of SALE_EDIT_FIELDS[lado])p.editar[lado][chave]=String((d[lado]||{})[chave]??'');
 pvPainelDesenhar({topo:true});document.querySelector('#pv-painel [data-pv-comprador-campo]')?.focus();
}
async function pvCompradorSalvar(){
 const p=pvPainel,ed=p?.editar,d=p?.detalhe;if(!ed||ed.enviando||!d)return;
 ed.enviando=true;pvPainelDesenhar();
 let r,reply;
 try{r=await storePost('/api/erp-local/store-sales/comprador',{channel:d.channel,store:d.store_id,number:d.number,buyer:ed.buyer,recipient:ed.recipient});reply=await r.json();}
 catch(_){r=null;reply={};}
 if(!r?.ok||!reply||typeof reply!=='object'){ed.enviando=false;if(pvPainel===p)pvPainelDesenhar();message(reply?.message||'Não foi possível guardar agora. Nada mudou.',true);return;}
 const mudou=Array.isArray(reply.changed)&&reply.changed.length>0;
 p.detalhe=reply;p.detalheEstado='ok';p.editar=null;
 message(mudou?`Guardado: ${reply.changed.join(', ')}.${reply.missing?.length?' Ainda falta: '+reply.missing.join(', ')+'.':''}`:'Nada mudou.');
 if(pvPainel===p){pvPainelDesenhar();if(mudou)pvLerResumo(p);}
 // O nome do cliente na lista é o da leitura guardada: a lista é relida.
 if(mudou&&typeof pvRetry==='function')pvRetry();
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
 const item=pvProdutos(p)[idx];if(!item)return;
 if(p.trocar&&pvMesmo(p.trocar.sku_antes,item.sku)){pvFecharCaixas(p);pvPainelDesenhar();return;}
 pvFecharCaixas(p);actionKeysPrune();
 p.trocar={sku_antes:String(item.sku),quantidade:pvQtyNumber(item.quantidade)||1,q:'',escolhido:'',enviando:false,escopo:actionUuid(),busca:{estado:'vazio',itens:[],total:0},seq:0};
 pvPainelDesenhar();
 document.querySelector('#pv-painel [data-pv-trocar-q]')?.focus();
}
function pvTrocarCancelar(){const p=pvPainel;if(!p?.trocar||p.trocar.enviando)return;pvFecharCaixas(p);pvPainelDesenhar();}
// A busca com saldo (M-190), a mesma do "Trocar por" e do "Incluir": espera a pessoa parar de digitar e
// só a última resposta vale.
function pvBuscar(p,caixa,{quantidade,sem,incluir=false}){
 clearTimeout(caixa.timer);
 const q=caixa.q.trim(),seq=++caixa.seq;
 if(!q){caixa.busca={estado:'vazio',itens:[],total:0};caixa.escolhido='';return;}
 caixa.busca={...caixa.busca,estado:'carregando'};
 caixa.timer=setTimeout(async()=>{
  const params=new URLSearchParams({q,quantidade:String(quantidade)});for(const x of sem)params.append('sem',String(x));
  // 11/12/2026: a busca do Incluir vem pelo número do produto (o código sem o armazém), com o saldo do Estoque.
  if(incluir)params.set('incluir','1');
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
  message(`Produto trocado no pedido ${pvPedidoTexto(p.venda)||n}.`);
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
 return `<tr class="pv-trocar pv-incluir"><td colspan="${cols}"><div class="pv-trocar-caixa" data-idem-scope="${esc(t.escopo)}"><div class="pv-trocar-titulo">Incluir produto</div><input class="pv-trocar-busca" data-pv-incluir-q data-pv-focus="incluir-q" value="${esc(t.q)}" maxlength="120" placeholder="Nome ou código do produto..." aria-label="Nome ou código do produto" autocomplete="off" ${t.enviando?'disabled':''}><p class="pv-trocar-aviso">Entra com Qtd 1 e valor 0,01; o total da venda não muda.</p>${pvAchadosHtml(t,'data-pv-incluir-item')}<div class="pv-trocar-pe"><button type="button" class="pv-botao" data-pv-incluir-cancelar ${t.enviando?'disabled':''}>Cancelar</button><button type="button" class="pv-botao is-primario" data-pv-incluir-salvar ${t.escolhido&&!t.enviando?'':'disabled'}>${t.enviando?'Incluindo…':'Incluir'}</button></div></div></td></tr>`;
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
  message(r?.aviso||`Produto incluído no pedido ${pvPedidoTexto(p.venda)||n}.`,!!r?.aviso);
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
 if(p.tirar&&pvMesmo(p.tirar.sku,itens[idx].sku)){pvFecharCaixas(p);pvPainelDesenhar();return;}
 pvFecharCaixas(p);actionKeysPrune();
 p.tirar={sku:String(itens[idx].sku),enviando:false,escopo:actionUuid()};
 pvPainelDesenhar();
 // O foco no "Cancelar" (como no Mudar situação): dois Enter seguidos não tiram o produto.
 document.querySelector('#pv-painel [data-pv-tirar-cancelar]')?.focus();
}
function pvTirarCancelar(){const p=pvPainel;if(!p?.tirar||p.tirar.enviando)return;pvFecharCaixas(p);pvPainelDesenhar();}
// 11/12/2026: o valor do que sai vai para um produto VENDIDO que fica; o incluído por aqui (a 0,01) só recebe se não houver outro (e aí o servidor recusa, dizendo para usar o Alterar).
const pvQueFica=(itens,idx,p=pvPainel)=>{const inc=p?.alt?.incluidos||[];return itens.find((x,k)=>k!==idx&&!inc.some(c=>pvMesmo(c,x.sku)))||itens.find((_,k)=>k!==idx)||null;};
function pvTirarHtml(p,itens,cols){
 const t=p.tirar,k=pvIndiceDe(itens,t.sku),item=itens[k],fica=pvQueFica(itens,k,p);if(!item)return '';
 const total=pvMoney(pvTotais(p).total??p.venda.total);
 // 11/12/2026: o produto que o Incluir pôs pelo DaVinci sai sem passar valor para outro (entrou a 0,01 sem mexer no total).
 const incluido=(p.alt?.incluidos||[]).some(c=>pvMesmo(c,item.sku));
 const texto=incluido?`${item.nome||item.sku} (${item.sku}) sai do pedido. Ele foi incluído por aqui a 0,01: o total da venda continua ${total}.`:!fica?`${item.nome||item.sku} (${item.sku}) sai do pedido e o pedido fica sem produto: nada fica reservado nem sai do estoque por ele. O total da venda deixa de ser ${total} e a nota não sai sozinha.`:`${item.nome||item.sku} (${item.sku}) sai do pedido. O valor dele (${pvMoney(item.valor_total)}) passa para ${fica.nome||fica.sku}: o total da venda e a nota continuam ${total}.`;
 return `<tr class="pv-trocar pv-tirar"><td colspan="${cols}"><div class="pv-trocar-caixa" data-idem-scope="${esc(t.escopo)}"><div class="pv-trocar-titulo">Tirar este produto do pedido?</div><p class="pv-trocar-aviso">${esc(texto)}</p><div class="pv-trocar-pe"><button type="button" class="pv-botao" data-pv-tirar-cancelar ${t.enviando?'disabled':''}>Cancelar</button><button type="button" class="pv-botao is-primario" data-pv-tirar-confirmar data-pv-focus="tirar-confirmar" ${t.enviando?'disabled':''}>${t.enviando?'Tirando…':'Tirar'}</button></div></div></td></tr>`;
}
async function pvTirarSalvar(){
 const p=pvPainel,t=p?.tirar;if(!t||t.enviando)return;
 const itens=pvProdutos(p),k=pvIndiceDe(itens,t.sku),item=itens[k],fica=pvQueFica(itens,k,p);if(!item||!pvPodeTirar(p,itens))return;
 const n=pvNumeroDe(p.venda);
 t.enviando=true;pvPainelDesenhar();
 try{
  const r=await davinciPost(`/api/pedidos-venda/${encodeURIComponent(n)}/tirar-produto`,{sku:String(item.sku),sku_recebe:fica?String(fica.sku):''},{idempotent:true,scope:t.escopo});
  pvDepoisDeGravar(p,r);
  actionKeysDrop(t.escopo);p.tirar=null;
  if(pvPainel===p)pvPainelDesenhar();
  message(r?.aviso||`Produto tirado do pedido ${pvPedidoTexto(p.venda)||n}.`,!!r?.aviso);
 }catch(e){
  t.enviando=false;
  if(pvPainel===p)pvPainelDesenhar();
  message(e?.message||'Não foi possível alterar agora. Tente de novo.',true);
 }
}

// ─── Eventos ─────────────────────────────────────────────────────────────────────────────────────
document.addEventListener('click',e=>{
 const resumo=e.target.closest('[data-pv-resumo]');
 if(resumo&&pvOnList()){pvPainelAbrir('resumo',resumo.dataset.pvResumo,resumo);return;}
 const situacoes=e.target.closest('[data-pv-situacoes]');
 if(situacoes&&pvOnList()){pvPainelAbrir('situacoes',situacoes.dataset.pvSituacoes);return;}
 const status=e.target.closest('[data-pv-status]');
 if(status&&pvOnList()){pvPainelAbrir('status',status.dataset.pvStatus);return;}
 const envio=e.target.closest('[data-pv-envio]');
 if(envio&&pvOnList()){pvPainelAbrir('envio',envio.dataset.pvEnvio);return;}
 if(!pvPainel||!e.target.closest('#pv-painel'))return;
 if(e.target.closest('[data-pv-painel-fechar]')){pvPainelFechar({focus:true});return;}
 if(e.target.closest('[data-pv-suspender]')){pvSuspenderAbrir();return;}
 if(e.target.closest('[data-pv-atualizar-status]')){pvAtualizarStatus();return;}
 if(e.target.closest('[data-pcm-abrir]')){if(typeof pcmAbrir==='function')pcmAbrir();return;}
 const aba=e.target.closest('[data-pv-aba]');if(aba){pvAbaTrocar(aba.dataset.pvAba);return;}
 if(e.target.closest('[data-pv-comprador]')){pvCompradorAbrir();return;}
 if(e.target.closest('[data-pv-comprador-cancelar]')){if(pvPainel.editar&&!pvPainel.editar.enviando){pvPainel.editar=null;pvPainelDesenhar();}return;}
 if(e.target.closest('[data-pv-comprador-salvar]')){pvCompradorSalvar();return;}
 const alterar=e.target.closest('[data-pv-alterar]');if(alterar){pvTrocarAbrir(Number(alterar.dataset.pvAlterar));return;}
 if(e.target.closest('[data-pv-trocar-cancelar]')){pvTrocarCancelar();return;}
 if(e.target.closest('[data-pv-trocar-salvar]')){pvTrocarSalvar();return;}
 if(e.target.closest('[data-pv-incluir]')){pvIncluirAbrir();return;}
 if(e.target.closest('[data-pv-incluir-cancelar]')){pvIncluirCancelar();return;}
 if(e.target.closest('[data-pv-incluir-salvar]')){pvIncluirSalvar();return;}
 const tirar=e.target.closest('[data-pv-tirar]');if(tirar){pvTirarAbrir(Number(tirar.dataset.pvTirar));return;}
 if(e.target.closest('[data-pv-tirar-cancelar]')){pvTirarCancelar();return;}
 if(e.target.closest('[data-pv-tirar-confirmar]')){pvTirarSalvar();return;}
 const m=pvPainel.mudar;
 if(m&&e.target.closest('[data-pv-mudar-salvar]')){if(m.para&&!m.enviando&&pvMudarDestinoLivre(pvPainel))pvMudarPedir(pvPainel);return;}
 if(m&&e.target.closest('[data-pv-mudar-cancelar]')){if(!m.enviando){m.confirmando=false;pvPainelDesenhar();}return;}
 if(e.target.closest('[data-pv-mudar-confirmar]')){pvMudarConfirmar();}
});
document.addEventListener('change',e=>{
 const p=pvPainel;if(!p)return;
 const para=e.target.closest?.('#pv-painel [data-pv-mudar-para]');
 if(para){const m=p.mudar;if(m&&!m.enviando&&!m.confirmando){m.para=para.value;pvPainelDesenhar();}return;}
 // M-837: trocar a peça redesenha a Situação atual e os destinos (o destino escolhido sai).
 const peca=e.target.closest?.('#pv-painel [data-pv-mudar-peca]');
 if(peca){const m=p.mudar;if(m&&!m.enviando&&!m.confirmando){m.peca=peca.value;m.para='';pvPainelDesenhar();}return;}
 const item=e.target.closest?.('#pv-painel [data-pv-trocar-item]');
 if(item&&p.trocar&&!p.trocar.enviando){p.trocar.escolhido=item.checked?item.dataset.pvTrocarItem:'';pvPainelDesenhar();return;}
 const novo=e.target.closest?.('#pv-painel [data-pv-incluir-item]');
 if(novo&&p.incluir&&!p.incluir.enviando){p.incluir.escolhido=novo.checked?novo.dataset.pvIncluirItem:'';pvPainelDesenhar();}
});
document.addEventListener('input',e=>{
 const p=pvPainel;if(!p)return;
 const doComprador=e.target.closest?.('#pv-painel [data-pv-comprador-campo]');
 if(doComprador){const [lado,chave]=doComprador.dataset.pvCompradorCampo.split('.');if(p.editar?.[lado]&&chave in p.editar[lado])p.editar[lado][chave]=doComprador.value;return;}
 if(e.target.matches?.('#pv-painel [data-pv-mudar-obs]')){if(p.mudar)p.mudar.obs=e.target.value;return;}
 if(e.target.matches?.('#pv-painel [data-pv-trocar-q]')&&p.trocar){
  const t=p.trocar;t.q=e.target.value;
  pvBuscar(p,t,{quantidade:t.quantidade,sem:[t.sku_antes]});pvPainelDesenhar();return;
 }
 if(e.target.matches?.('#pv-painel [data-pv-incluir-q]')&&p.incluir){
  const t=p.incluir;t.q=e.target.value;
  pvBuscar(p,t,{quantidade:1,sem:pvProdutos(p).map(i=>i.sku),incluir:true});pvPainelDesenhar();
 }
});
document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.matches?.('#pv-painel [data-pv-trocar-q], #pv-painel [data-pv-incluir-q], #pv-painel [data-pv-mudar-obs]'))e.preventDefault();});
// O Enter num campo do "Alterar cliente e endereço" salva, como na janela da venda.
document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.matches?.('#pv-painel [data-pv-comprador-campo]')){e.preventDefault();pvCompradorSalvar();}});
