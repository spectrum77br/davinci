'use strict';
// ─── Pedidos › painel "Envio do pedido": Abrir chamado no Melhor Envio (M-1098, 18/12/2026) ───────────────────────────
// Aprovado pelo dono em 18/12/2026 (fotos da Logística): "Os demais botões estão aprovados para barra e painel". A tela
// Logística vai sair do menu: a janela "Abrir chamado no Melhor Envio" dela (Amazon Envio próprio, Correios) passa a abrir
// também aqui. O botão fica no painel "Envio do pedido" (pedidos2-paineis.js: a linha Chamado do grupo Envio e o grupo
// Chamado), só quando o DaVinci diz que pode (`caso.chamado_me.pode`: a linha serve ao Melhor Envio, o pedido não tem
// chamado nenhum e a pessoa tem a Logística "editar"). Tudo vem do DaVinci, pelo número do pedido
// (routers/pedido_logistica.py, GET/POST /api/pedidos-venda/<pedido>/chamado-melhor-envio e GET …/consulta), que fala com o
// Melhor Envio e confere a regra de novo: os motivos e as travas (48 h depois da entrega, prazo do atraso) são os dele.
// Aberto, o chamado já entra na aba Chamados ligado ao pedido e a IA de Chamado acompanha as respostas. Os globais daqui
// têm o prefixo pcm; os atributos, data-pcm-*.
const PCM_DESCRICAO_MIN=10,PCM_DESCRICAO_MAX=2048,PCM_RECEBEDOR_MIN=6,PCM_RECEBEDOR_MAX=120;
const PCM_ANEXOS_MAX=10,PCM_ANEXO_MAX=3*1024*1024,PCM_ANEXO_TIPOS=['image/jpeg','image/png','image/gif','application/pdf'];
const PCM_TEXTO_ACAREACAO='Bom dia, o cliente entrou em contato e informa que não recebeu o produto. Pedimos a acareação da entrega junto aos Correios.';
// Os motivos que o Melhor Envio consulta antes (o que ele diz do envio decide se libera) e os que levam descrição.
const PCM_CONSULTA=['acareacao','atraso','comprovante'],PCM_ESCRITA=['acareacao','descricao','atraso'];
const PCM_SEM_RESPOSTA='Não foi possível agora. Tente de novo.';
const pcmRota=j=>`/api/pedidos-venda/${encodeURIComponent(pvNumeroDe(j.p.venda))}/chamado-melhor-envio`;
const pcmViva=j=>!!j.d?.isConnected;
const pcmMotivoAtual=j=>(j.dados?.motivos||[]).find(m=>m.slug===j.motivo)||null;
const pcmComo=j=>pcmMotivoAtual(j)?.como||null;

// As rotas do chamado: o erro é a frase do DaVinci (detail.mensagem, a do serviço) e, sem ela, a da Pedidos.
async function pcmPedir(url,options={}){
 let r;
 try{r=await fetch(url,{credentials:'same-origin',...options,headers:{Accept:'application/json'}});}
 catch(_){throw new Error(PCM_SEM_RESPOSTA);}
 let d=null;try{d=await r.json();}catch(_){}
 if(!r.ok){
  const frase=typeof d?.detail?.mensagem==='string'?d.detail.mensagem.trim():'';
  throw new Error(frase||(r.status===401?'Sua sessão terminou. Entre de novo no DaVinci.':r.status===404?'A Logística não acompanha este pedido.':r.status===403?'Sem permissão para abrir o chamado.':PCM_SEM_RESPOSTA));
 }
 if(!d||typeof d!=='object')throw new Error(PCM_SEM_RESPOSTA);
 return d;
}

// O que falta para o "Abrir chamado no Melhor Envio" (as regras do site do Melhor Envio; o DaVinci confere de novo).
function pcmFalta(j){
 const como=pcmComo(j);
 if(!j.dados||!como)return 'Escolha o motivo.';
 if(como==='site')return 'Esse motivo tem formulário próprio: abra pelo site do Melhor Envio.';
 if(PCM_CONSULTA.includes(como)){
  if(j.consultando||!j.consulta)return 'Consultando o Melhor Envio…';
  if(!j.consulta.liberado)return como==='atraso'?'O Melhor Envio só libera o chamado de atraso depois do prazo.':j.consulta.titulo||'O Melhor Envio não libera esse motivo agora.';
 }
 const d=j.descricao.trim();
 if(['acareacao','descricao'].includes(como)&&(d.length<PCM_DESCRICAO_MIN||d.length>PCM_DESCRICAO_MAX))return `A descrição precisa ter de ${PCM_DESCRICAO_MIN} a ${PCM_DESCRICAO_MAX} letras.`;
 if(como==='acareacao'){
  const r=j.recebedor.trim();
  if(r&&(r.length<PCM_RECEBEDOR_MIN||r.length>PCM_RECEBEDOR_MAX))return `O nome de quem recebeu precisa ter de ${PCM_RECEBEDOR_MIN} a ${PCM_RECEBEDOR_MAX} letras.`;
  const ruim=j.anexos.find(f=>!PCM_ANEXO_TIPOS.includes(f.type)||f.size>PCM_ANEXO_MAX);
  if(ruim)return `${ruim.name}: só jpg, png, gif ou pdf de até 3 MB.`;
 }
 return '';
}

// ─── O desenho da janela ─────────────────────────────────────────────────────────────────────────────────────────────
// a) a caixa cinza com o pedido (do painel: o caso que a Pedidos já leu), sem os produtos.
function pcmCaixaHtml(j){
 const c=j.p.caso||{},cinza=t=>`<span class="pcm-cinza">${t}</span>`;
 const entregue=c.entregue_em?`<div>${cinza('entregue')} ${esc(c.entregue_em)}</div>`:'';
 return `<div class="pcm-caixa" data-pcm-caixa><div>${cinza(`${esc(c.conta||pvDash)} · Amazon Envio próprio · pedido`)} <b class="pv-mono">${esc(j.n)}</b></div><div>${cinza('Correios')} <b class="pv-mono">${esc(c.rastreio||pvDash)}</b>${c.localizacao?cinza(` · ${esc(c.localizacao)}`):''}</div>${entregue}</div>`;
}
// d) o que o Melhor Envio diz do envio nesse motivo: azul quando libera, amarelo quando não; os detalhes em rótulo e valor.
function pcmConsultaHtml(j){
 if(j.consultando)return `<p class="pme-nota" data-pcm-consultando>Consultando o Melhor Envio…</p>`;
 const q=j.consulta,detalhes=Array.isArray(q?.detalhes)?q.detalhes.filter(x=>x&&(x.titulo||x.valor)):[];
 if(!q||!(q.titulo||detalhes.length))return '';
 const grade=detalhes.length?`<dl class="pcm-detalhes">${detalhes.map(x=>`<dt>${esc(x.titulo||'')}</dt><dd>${esc(x.valor||pvDash)}</dd>`).join('')}</dl>`:'';
 return `<div class="pcm-quadro${q.liberado?' is-azul':''}" data-pcm-consulta>${q.titulo?`<strong>${esc(q.titulo)}</strong>`:''}${q.texto?`<p>${esc(q.texto)}</p>`:''}${grade}</div>`;
}
// e) os campos de cada motivo (os limites e o texto pronto do Melhor Envio).
function pcmCamposHtml(j,como){
 const off=j.enviando?'disabled':'';
 if(como==='site')return `<div class="pcm-quadro" data-pcm-site>Esse motivo tem formulário próprio no Melhor Envio (campo a campo). <a href="${esc(j.dados.url_site||'')}" target="_blank" rel="noopener">Abrir pelo site do Melhor Envio</a> — depois ele entra sozinho na aba Chamados.</div>`;
 const recebedor=como==='acareacao'?`<label class="pr-campo"><span>Nome de quem recebeu o pedido</span><input type="text" data-pcm-recebedor value="${esc(j.recebedor)}" maxlength="${PCM_RECEBEDOR_MAX}" autocomplete="off" ${off}></label>`:'';
 const descricao=PCM_ESCRITA.includes(como)?`<label class="pr-campo"><span>${como==='atraso'?'Descrição (opcional)':'Descrição da ocorrência'}</span><textarea data-pcm-descricao rows="5" maxlength="${PCM_DESCRICAO_MAX}" ${off}>${esc(j.descricao)}</textarea><small class="pcm-conta" data-pcm-conta>${j.descricao.trim().length}/${PCM_DESCRICAO_MAX}</small></label>`:'';
 const anexos=como==='acareacao'?`<div class="pcm-anexar"><label class="pcm-anexar-botao">Anexar arquivo<input type="file" multiple accept="${PCM_ANEXO_TIPOS.join(',')}" data-pcm-arquivos hidden ${off}></label><small>opcional — print da conversa com o cliente, foto… (jpg, png, gif ou pdf, até 3 MB, no máximo ${PCM_ANEXOS_MAX})</small></div>${j.anexos.length?`<ul class="pcm-anexos" data-pcm-anexos>${j.anexos.map((f,k)=>`<li><span>${esc(f.name)}</span><button type="button" data-pcm-tirar="${k}" title="Tirar" aria-label="Tirar ${esc(f.name)}" ${off}>×</button></li>`).join('')}</ul>`:''}`:'';
 const comprovante=como==='comprovante'?`<p class="pme-nota">Pede ao Melhor Envio o comprovante de entrega deste envio (sem texto).</p>`:'';
 return recebedor+descricao+anexos+comprovante;
}
function pcmCorpoHtml(j){
 const caixa=pcmCaixaHtml(j);
 if(j.carregando)return `${caixa}<p class="pcm-buscando" data-pcm-buscando>Buscando o envio no Melhor Envio…</p>`;
 if(!j.dados)return caixa;
 const como=pcmComo(j),off=j.enviando?'disabled':'';
 const opcoes=j.dados.motivos.map(m=>`<option value="${esc(m.slug)}" ${m.slug===j.motivo?'selected':''}>${esc(m.nome||m.slug)}</option>`).join('');
 const motivo=`<label class="pr-campo"><span>O que houve com o envio?</span><small>Os motivos são os do Melhor Envio (a mesma lista do "Iniciar atendimento" no site deles).</small><select data-pcm-motivo ${off}><option value="" disabled ${j.motivo?'':'selected'}>Escolha o motivo</option>${opcoes}</select></label>`;
 // f) o que acontece depois de abrir (fora do endereço e da avaria, que vão pelo site).
 const depois=como&&como!=='site'?`<p class="pcm-depois" data-pcm-depois>O chamado entra na aba Chamados ligado ao pedido ${esc(j.n)}, o painel mostra o protocolo e a IA de Chamado acompanha as respostas do Melhor Envio.</p>`:'';
 return caixa+motivo+pcmConsultaHtml(j)+(como?pcmCamposHtml(j,como):'')+depois;
}
// g) o pé: o erro em vermelho, o que falta e os botões. Digitar só mexe aqui (o cursor fica onde está).
function pcmPe(j){
 const d=j.d;if(!pcmViva(j))return;
 const texto=j.recusa||j.erro,erro=d.querySelector('.p2-dialog-error');erro.textContent=texto;erro.hidden=!texto;
 const falta=pcmFalta(j),mostra=!!(j.dados&&falta&&j.motivo&&pcmComo(j)!=='site');
 const f=d.querySelector('[data-pcm-falta]');f.textContent=mostra?falta:'';f.hidden=!mostra;
 const ir=d.querySelector('[data-pcm-ir]');ir.hidden=!!j.recusa;ir.disabled=j.enviando||j.carregando||!!falta;ir.textContent=j.enviando?'Abrindo…':'Abrir chamado no Melhor Envio';
 d.querySelectorAll('[data-pcm-fechar]').forEach(b=>{b.disabled=j.enviando;});
 const conta=d.querySelector('[data-pcm-conta]');if(conta)conta.textContent=`${j.descricao.trim().length}/${PCM_DESCRICAO_MAX}`;
}
const PCM_FOCO=['data-pcm-motivo','data-pcm-recebedor','data-pcm-descricao'];
function pcmDesenhar(j){
 if(!pcmViva(j))return;
 const corpo=j.d.querySelector('[data-pcm-corpo]'),a=document.activeElement;
 const foco=a&&corpo.contains(a)?PCM_FOCO.find(x=>a.hasAttribute(x)):'';let pos=null;
 if(foco)try{pos=[a.selectionStart,a.selectionEnd];}catch(_){}
 corpo.innerHTML=pcmCorpoHtml(j);
 if(foco){const el=corpo.querySelector(`[${foco}]`);if(el&&!el.disabled){el.focus();if(pos&&pos[0]!==null)try{el.setSelectionRange(pos[0],pos[1]);}catch(_){}}}
 pcmPe(j);
}

// ─── Abrir, escolher o motivo e enviar ───────────────────────────────────────────────────────────────────────────────
function pcmFechar(j){if(j.enviando||j.d.dataset.busy==='1')return;if(j.d.isConnected){actionKeysDrop(j.d.dataset.idemScope);j.d.remove();}}
async function pcmAbrir(){
 const p=pvPainel,c=p?.caso;if(!pcmPode(p,c)||document.getElementById('pcm-janela'))return;
 const n=pvNumeroDaVenda(p.venda)||pvNumeroDe(p.venda);
 const j={p,n,d:null,carregando:true,dados:null,recusa:'',erro:'',motivo:'',consulta:null,consultando:false,recebedor:'Não informado',descricao:'',anexos:[],enviando:false};
 j.d=openProductDialog('pcm-janela',`Abrir chamado no Melhor Envio · ${esc(n)}`,`<button type="button" class="pm-fin-x" data-pcm-fechar aria-label="Fechar" title="Fechar">×</button><div class="pr-corpo pcm-corpo" data-pcm-corpo></div><p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer"><span class="pcm-falta" data-pcm-falta hidden></span><button type="button" class="secondary" data-pcm-fechar>Voltar</button><button type="button" data-pcm-ir>Abrir chamado no Melhor Envio</button></div>`);
 j.d.classList.add('pm-fin-dialog','pr-dialog','pme-dialog','pcm-dialog');
 j.d.addEventListener('click',e=>{
  if(e.target.closest('[data-pcm-fechar]')){pcmFechar(j);return;}
  if(j.enviando)return;
  const tirar=e.target.closest('[data-pcm-tirar]');if(tirar){j.anexos.splice(Number(tirar.dataset.pcmTirar),1);pcmDesenhar(j);return;}
  if(e.target.closest('[data-pcm-ir]'))pcmEnviar(j);
 });
 j.d.addEventListener('change',e=>{
  if(j.enviando)return;
  if(e.target.matches('[data-pcm-motivo]')){pcmMotivo(j,e.target.value);return;}
  if(e.target.matches('[data-pcm-arquivos]')){const novos=[...(e.target.files||[])];e.target.value='';j.anexos=[...j.anexos,...novos].slice(0,PCM_ANEXOS_MAX);pcmDesenhar(j);}
 });
 j.d.addEventListener('input',e=>{
  if(e.target.matches('[data-pcm-recebedor]')){j.recebedor=e.target.value;pcmPe(j);return;}
  if(e.target.matches('[data-pcm-descricao]')){j.descricao=e.target.value;pcmPe(j);}
 });
 // O Esc fica na janela: fecha só ela, nunca o painel de trás (pedidos2.js, pvPainelEsc). Com o foco fora dela (no body),
 // o pvPainelEsc se segura enquanto a #pcm-janela existe e o cancel do <dialog> fecha só a janela.
 j.d.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();pcmFechar(j);}});
 pcmDesenhar(j);
 try{const d=await pcmPedir(pcmRota(j));if(!Array.isArray(d.motivos))throw new Error(PCM_SEM_RESPOSTA);j.dados=d;}
 catch(err){j.recusa=err?.message||PCM_SEM_RESPOSTA;}
 j.carregando=false;pcmDesenhar(j);
}
async function pcmMotivo(j,slug){
 j.motivo=slug;j.consulta=null;j.erro='';
 const como=pcmComo(j);
 if(como==='acareacao'&&!j.descricao.trim())j.descricao=PCM_TEXTO_ACAREACAO;
 if(!slug||!PCM_CONSULTA.includes(como)){j.consultando=false;pcmDesenhar(j);return;}
 j.consultando=true;pcmDesenhar(j);
 let consulta=null,erro='';
 try{consulta=await pcmPedir(`${pcmRota(j)}/consulta?tipo=${encodeURIComponent(slug)}`);}
 catch(err){erro=err?.message||PCM_SEM_RESPOSTA;}
 if(j.motivo!==slug)return;
 j.consulta=consulta;j.erro=erro;j.consultando=false;pcmDesenhar(j);
}
async function pcmEnviar(j){
 const como=pcmComo(j);if(!como||j.enviando||j.carregando||j.recusa||pcmFalta(j))return;
 j.enviando=true;j.erro='';j.d.dataset.busy='1';pcmDesenhar(j);
 const corpo=new FormData();corpo.append('tipo',j.motivo);
 if(PCM_ESCRITA.includes(como)&&j.descricao.trim())corpo.append('descricao',j.descricao.trim());
 if(como==='acareacao'){if(j.recebedor.trim())corpo.append('recebedor',j.recebedor.trim());for(const f of j.anexos)corpo.append('files',f);}
 let d;
 try{d=await pcmPedir(pcmRota(j),{method:'POST',body:corpo});}
 catch(err){j.enviando=false;j.d.dataset.busy='';j.erro=err?.message||PCM_SEM_RESPOSTA;pcmDesenhar(j);return;}
 j.enviando=false;j.d.dataset.busy='';pcmFechar(j);
 // Certo: o painel relê o pedido (o protocolo aparece e os botões somem) e o aviso diz o atendimento.
 if(pvPainel===j.p)await pvLerStatus(j.p);
 const protocolo=String(d.chamado||'').trim();
 message(`Chamado ${protocolo?`${protocolo} `:''}aberto no Melhor Envio. Já está na aba Chamados; a IA de Chamado acompanha as respostas.`);
}
