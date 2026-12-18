// M-866 (Prévia 153, 14/12/2026): a janela "Financeiro" das tabelas de Pedidos (a Manutenção e, na M-868, a Devolução):
// as linhas marcadas viram UMA conta a pagar em Financeiro › Contas. Só administrador (a rota confere também).
// Um uso só: finLancarAbrir({
//   tabela:'manutencao',                      a chave da regra (GET/PUT /api/financeiro/regras/{tabela})
//   subtitulo:'3 peças finalizadas · …',
//   corpo:{ids:[…]},                          vai igual na prévia e no lançar
//   rotas:{previa:'/api/…',lancar:'/api/…'},  o lançar acrescenta agente_id, vencimento e total (o que a pessoa viu)
//   regra:{titulo,texto,campos:[{chave,rotulo,tipo:'inteiro'|'dinheiro'}]},
//   colunas:[{chave,rotulo,tipo:'texto'|'data'|'datahora'|'inteiro'|'valor',direita}],
//   mostrarCentro:true,nota:'Ao lançar: …',
//   aoLancar(resposta),                       lançou, a janela já fechou
//   aoRecusar(erro)})                         a peça já não pode (409 menos total_mudou, ou 404): a janela fica, com a frase;
//                                             e ao fechar sem saber se gravou (sem resposta): quem abriu relê a lista
// Devolve o <dialog>. O total mostrado é sempre o da regra SALVA: com a regra mudada e não salva, o Lançar espera.
// M-1104 (18/12/2026): Fornecedor e Cliente viraram o Parceiro (Cadastros › Financeiro › Parceiro): a lista é a dos
// parceiros ATIVOS (GET /api/financeiro/parceiros?ativos=1, só o id e o nome, em A–Z) e os textos dizem "parceiro".
// O escolhido que não vier numa lista relida (ficou inativo) segue como opção, selecionado; a recusa, se houver, é a do
// servidor. Os nomes de dentro (c.fornecedores, data-fin-lancar-*) não mudam.
const FIN_LANCAR_FORNECEDORES='/api/financeiro/parceiros?ativos=1',FIN_LANCAR_REGRAS='/api/financeiro/regras';
const FIN_LANCAR_FUSO='America/Sao_Paulo';
let finLancarAberta=null;

const finLancarHoje=()=>new Date().toLocaleDateString('en-CA',{timeZone:FIN_LANCAR_FUSO});
// "+ R$ 10,00" em verde, "− R$ 10,00" em vermelho; zero sem sinal nem cor.
function finLancarDinheiro(v){
 const n=Number(v);if(v===null||v===undefined||v===''||!Number.isFinite(n))return {texto:'—',classe:''};
 const s=brl(Math.abs(n)).replace(/\s/g,' ');
 return n>0?{texto:`+ ${s}`,classe:'is-pos'}:n<0?{texto:`− ${s}`,classe:'is-neg'}:{texto:s,classe:''};
}
// A data com hora (ISO) é a de Brasília; 'aaaa-mm-dd' é o dia, como está.
function finLancarData(v,hora=false){
 const t=String(v||''),dia=/^(\d{4})-(\d{2})-(\d{2})$/.exec(t);
 if(dia)return `${dia[3]}/${dia[2]}/${dia[1]}`;
 const d=t?new Date(t):null;if(!d||Number.isNaN(d.getTime()))return '—';
 const data=d.toLocaleDateString('pt-BR',{timeZone:FIN_LANCAR_FUSO});
 return hora?`${data} ${d.toLocaleTimeString('pt-BR',{timeZone:FIN_LANCAR_FUSO,hour:'2-digit',minute:'2-digit'})}`:data;
}
// O que a pessoa digita na regra: "30", "10", "10,5", "1.234,56" ou "10.00". Não é número: null (nada é adivinhado).
function finLancarNumero(texto,tipo){
 const t=String(texto??'').trim().replace(/^R\$\s*/,'');
 if(tipo==='inteiro')return /^\d{1,6}$/.test(t)?Number(t):null;
 if(/^\d{1,3}(\.\d{3})+(,\d{1,2})?$/.test(t))return Number(t.replace(/\./g,'').replace(',','.'));
 return /^\d{1,9}([.,]\d{1,2})?$/.test(t)?Number(t.replace(',','.')):null;
}
const finLancarEscrito=(v,tipo)=>tipo==='inteiro'?String(v??''):Number.isFinite(Number(v))?Number(v).toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2}):'';

// Pedido ao DaVinci. Com `escopo` (o Lançar), a Idempotency-Key da janela: a mesma no reenvio do MESMO envio; só o 2xx
// a descarta. O erro leva a frase, o código e o status.
async function finLancarPedir(metodo,url,body,escopo=''){
 const assinatura=escopo?davinciSignature(url,body):'',headers={Accept:'application/json'};
 if(body!==undefined)headers['Content-Type']='application/json';
 if(escopo)headers['Idempotency-Key']=actionKey(assinatura,escopo);
 const opcoes={method:metodo,credentials:'same-origin',headers};if(body!==undefined)opcoes.body=JSON.stringify(body);
 let r;
 try{r=await fetch(url,opcoes);}
 catch(_){throw actionError(escopo?actionUncertain:'Sem resposta do DaVinci. Tente de novo.',!!escopo);}
 let d=null;try{d=await r.json();}catch(_){}
 if(r.ok){if(escopo)actionKeyDone(assinatura);return d;}
 const texto=r.status===401?'Sua sessão terminou. Entre de novo no DaVinci.':davinciErrorText(d,r.status,!!escopo);
 const erro=actionError(texto,texto===actionUncertain);erro.code=d?.detail?.code||'';erro.status=r.status;throw erro;
}

// ─── O que está na janela ────────────────────────────────────────────────────────────────────────
// A regra como está escrita agora: os valores (null = o campo não é número) e se difere da salva.
function finLancarRegraEscrita(c){
 const valores={};let mudou=false;
 for(const f of c.o.regra.campos){const v=finLancarNumero(c.textos[f.chave],f.tipo);valores[f.chave]=v;if(v===null||v!==Number(c.regra?.[f.chave]))mudou=true;}
 return {valores,mudou:!!c.regra&&mudou};
}
// O que falta para o Lançar ('' = pode). A frase fica no rodapé, à esquerda.
function finLancarFalta(c){
 if(c.busy||c.salvando||c.lendo)return 'lendo';
 if(!c.previa||!c.fornecedores)return 'leitura';
 if(finLancarRegraEscrita(c).mudou)return 'Salve a regra antes de lançar.';
 if(!c.fornecedores.length)return 'Nenhum parceiro ativo: inclua em Cadastros › Financeiro › Parceiro.';
 if(!c.agente)return 'Escolha o parceiro.';
 if(!/^\d{4}-\d{2}-\d{2}$/.test(c.vencimento))return 'Escolha o vencimento.';
 return '';
}
function finLancarCelula(col,linha){
 const v=linha?.[col.chave],dir=col.direita||['inteiro','valor'].includes(col.tipo)?' is-direita':'';
 if(col.tipo==='valor'){const x=finLancarDinheiro(v);return `<td class="fin-lancar-valor${dir} ${x.classe}">${esc(x.texto)}</td>`;}
 const vazio=v===null||v===undefined||v==='';
 const texto=vazio?'—':col.tipo==='data'||col.tipo==='datahora'?finLancarData(v,col.tipo==='datahora'):String(v);
 // M-1048: a coluna Pedido pode trazer o símbolo da plataforma (col.marca, da tela que abre a janela); sem ele, só o texto.
 const marca=col.chave==='pedido'&&typeof col.marca==='function'?(col.marca(linha)||''):'';
 // A data e o número do pedido não quebram no meio.
 return `<td class="${`${dir}${['data','datahora'].includes(col.tipo)?' is-data':''}${col.chave==='pedido'?' is-pedido':''}`.trim()}">${marca}${esc(texto)}</td>`;
}
function finLancarTabela(c){
 const cols=c.o.colunas;
 if(!c.previa)return c.lendo?'<p class="fin-lancar-nota">Carregando…</p>':'<button type="button" class="secondary fin-lancar-botao" data-fin-lancar-reler>Tentar de novo</button>';
 const linhas=Array.isArray(c.previa.linhas)?c.previa.linhas:[];
 return `<table class="fin-lancar-tabela"><thead><tr>${cols.map(k=>`<th scope="col" class="${k.direita||['inteiro','valor'].includes(k.tipo)?'is-direita':''}">${esc(k.rotulo)}</th>`).join('')}</tr></thead><tbody>${linhas.map(l=>`<tr>${cols.map(k=>finLancarCelula(k,l)).join('')}</tr>`).join('')}</tbody></table>`;
}
function finLancarErro(c,texto){const p=c.dialog.querySelector('.p2-dialog-error');if(!p)return;p.textContent=texto||'';p.hidden=!texto;if(texto)p.scrollIntoView?.({block:'nearest'});}
// Os campos são escritos uma vez (o que a pessoa digita não se perde); daqui para baixo só muda o que depende deles.
function finLancarDesenhar(c){
 const d=c.dialog;if(!d.isConnected)return;
 const q=s=>d.querySelector(s),trava=c.busy||c.salvando,falta=finLancarFalta(c),regra=finLancarRegraEscrita(c);
 d.dataset.busy=trava?'1':'';
 q('[data-fin-lancar-tabela]').innerHTML=finLancarTabela(c);
 const total=finLancarDinheiro(c.previa?.total),t=q('[data-fin-lancar-total]');t.textContent=total.texto;t.className=`fin-lancar-valor ${total.classe}`.trim();
 const centro=q('[data-fin-lancar-centro]');if(centro)centro.textContent=c.previa?.centro_custo||'—';
 q('[data-fin-lancar-agente]').disabled=trava||!c.fornecedores?.length;
 q('[data-fin-lancar-vencimento]').disabled=trava;
 d.querySelectorAll('[data-fin-lancar-regra]').forEach(i=>{i.disabled=trava||!c.regra;i.classList.toggle('is-invalido',!!c.regra&&regra.valores[i.dataset.finLancarRegra]===null);});
 const salvar=q('[data-fin-lancar-salvar]');salvar.disabled=trava||c.lendo||!regra.mudou||Object.values(regra.valores).includes(null);salvar.textContent=c.salvando?'Salvando…':'Salvar regra';
 q('[data-fin-lancar-salva]').hidden=!c.salva||regra.mudou;
 q('[data-fin-lancar-falta]').textContent=['lendo','leitura'].includes(falta)?'':falta;
 const ir=q('[data-fin-lancar-ir]');ir.disabled=!!falta;ir.textContent=c.busy?'Lançando…':'Lançar';
 q('[data-fin-lancar-cancelar]').disabled=trava;q('[data-fin-lancar-fechar]').disabled=trava;
 d.querySelectorAll('[data-fin-lancar-reler]').forEach(b=>{b.disabled=trava;});
 // Enviando, o foco fica na janela (o Esc chega nela e é travado).
 if(trava&&!d.contains(document.activeElement))d.focus();
}
function finLancarFornecedores(c){
 const s=c.dialog.querySelector('[data-fin-lancar-agente]');
 s.innerHTML=`<option value="">${c.fornecedores?'Escolha o parceiro':'Carregando…'}</option>${(c.fornecedores||[]).map(f=>`<option value="${esc(f.id)}">${esc(f.nome)}</option>`).join('')}`;
 s.value=c.agente;
}
// M-1104: a lista nova, em A–Z; o escolhido que não veio nela (ficou inativo) continua, com o nome de antes.
function finLancarComOEscolhido(c,lista){
 const nova=[...lista];
 if(c.agente&&!nova.some(f=>f.id===c.agente)){const antes=(c.fornecedores||[]).find(f=>f.id===c.agente);if(antes)nova.push(antes);}
 return nova.sort((a,b)=>String(a.nome).localeCompare(String(b.nome),'pt-BR'));
}
function finLancarEscreverRegra(c,regra){
 c.regra=regra;
 for(const f of c.o.regra.campos){c.textos[f.chave]=finLancarEscrito(regra?.[f.chave],f.tipo);const i=c.dialog.querySelector(`[data-fin-lancar-regra="${f.chave}"]`);if(i)i.value=c.textos[f.chave];}
}

// ─── Ler, salvar a regra e lançar ────────────────────────────────────────────────────────────────
// A prévia (as linhas, o total, o centro e a regra) e, na primeira vez, os fornecedores. `aviso` = a frase que fica na
// janela depois de reler. A regra que a pessoa está escrevendo só é trocada pela salva quando ela não mexeu.
async function finLancarLer(c,aviso=''){
 const seq=++c.seq;c.lendo=true;finLancarErro(c,aviso);finLancarDesenhar(c);
 const [previa,fornecedores]=await Promise.allSettled([finLancarPedir('POST',c.o.rotas.previa,c.o.corpo),c.fornecedores?Promise.resolve(c.fornecedores):finLancarPedir('GET',FIN_LANCAR_FORNECEDORES)]);
 if(seq!==c.seq||!c.dialog.isConnected)return;
 c.lendo=false;
 // O que a pessoa mudou na regra, mesmo durante a leitura, fica (e o Lançar espera o Salvar regra).
 const manter=finLancarRegraEscrita(c).mudou;
 if(!c.fornecedores&&fornecedores.status==='fulfilled'&&Array.isArray(fornecedores.value))c.fornecedores=finLancarComOEscolhido(c,fornecedores.value);
 finLancarFornecedores(c);
 const erro=previa.status==='rejected'?previa.reason:fornecedores.status==='rejected'?fornecedores.reason:null;
 c.previa=previa.status==='fulfilled'?previa.value:null;
 if(c.previa?.regra){if(manter)c.regra=c.previa.regra;else finLancarEscreverRegra(c,c.previa.regra);}
 if(erro)finLancarErro(c,erro.message||'Não foi possível ler agora.');
 // Sem a prévia ou sem os fornecedores, o Tentar de novo (o da tabela, ou o daqui) lê o que faltou.
 c.dialog.querySelector('[data-fin-lancar-reler-fornecedores]').hidden=!!c.fornecedores||!c.previa;
 finLancarDesenhar(c);
 if(previa.status==='rejected')finLancarRecusa(c,erro);
}
// A linha já não pode (outra pessoa lançou, reabriu ou apagou): quem abriu a janela relê a lista dele.
function finLancarRecusa(c,erro){if((erro?.status===409&&erro.code!=='total_mudou')||erro?.status===404)c.o.aoRecusar?.(erro);}
async function finLancarSalvar(c){
 if(c.busy||c.salvando||c.lendo||!c.regra)return;
 const r=finLancarRegraEscrita(c);if(!r.mudou||Object.values(r.valores).includes(null))return;
 c.salvando=true;c.salva=false;finLancarErro(c,'');finLancarDesenhar(c);
 let salva;
 try{salva=await finLancarPedir('PUT',`${FIN_LANCAR_REGRAS}/${encodeURIComponent(c.o.tabela)}`,r.valores);}
 catch(err){c.salvando=false;if(!c.dialog.isConnected){message(err.message,true);return;}finLancarErro(c,err.message);finLancarDesenhar(c);c.dialog.querySelector('[data-fin-lancar-salvar]').focus();return;}
 c.salvando=false;if(!c.dialog.isConnected)return;
 c.salva=true;finLancarEscreverRegra(c,salva?.regra||r.valores);
 await finLancarLer(c);
}
async function finLancarEnviar(c){
 if(finLancarFalta(c))return;
 const d=c.dialog,body={...c.o.corpo,agente_id:c.agente,vencimento:c.vencimento,total:c.previa.total};
 c.busy=true;finLancarErro(c,'');finLancarDesenhar(c);
 let resposta;
 try{resposta=await finLancarPedir('POST',c.o.rotas.lancar,body,d.dataset.idemScope);}
 catch(err){
  c.busy=false;
  if(!d.isConnected){message(err.message,true);finLancarRecusa(c,err);return;}
  // O total mudou entre a prévia e o Lançar (a regra ou as linhas): a janela mostra o de agora e espera o OK de novo.
  if(err.code==='total_mudou'){await finLancarLer(c,err.message);return;}
  if(err.uncertain)c.incerto=err;
  finLancarErro(c,err.message);finLancarDesenhar(c);d.querySelector('[data-fin-lancar-ir]').focus();
  finLancarRecusa(c,err);return;
 }
 c.busy=false;c.incerto=null;finLancarFechar(c);
 c.o.aoLancar?.(resposta||{});
}
function finLancarFechar(c){
 if(c.busy||c.salvando)return;
 c.seq++;const d=c.dialog;if(finLancarAberta===c)finLancarAberta=null;
 if(d.isConnected){d.dataset.busy='';actionKeysDrop(d.dataset.idemScope);d.remove();}
 // Fechou sem saber se gravou: quem abriu relê a lista (a peça lançada já mostra a data).
 if(c.incerto)c.o.aoRecusar?.(c.incerto);
}

// ─── Abrir ───────────────────────────────────────────────────────────────────────────────────────
function finLancarAbrir(o){
 if(finLancarAberta&&(finLancarAberta.busy||finLancarAberta.salvando)&&finLancarAberta.dialog.isConnected)return finLancarAberta.dialog;
 const campo=f=>`<label class="fin-lancar-campo"><span>${esc(f.rotulo)}</span><input data-fin-lancar-regra="${esc(f.chave)}" inputmode="${f.tipo==='inteiro'?'numeric':'decimal'}" maxlength="15" autocomplete="off" disabled></label>`;
 const d=openProductDialog('fin-lancar','Financeiro',`<button type="button" class="pm-fin-x" data-fin-lancar-fechar aria-label="Fechar" title="Fechar">×</button>
<p class="fin-lancar-sub">${esc(o.subtitulo||'')}</p>
<div class="fin-lancar-corpo">
 <div class="fin-lancar-topo">
  <div class="fin-lancar-campo"><span aria-hidden="true">Parceiro *</span><select data-fin-lancar-agente aria-label="Parceiro" disabled><option value="">Carregando…</option></select><button type="button" class="secondary fin-lancar-botao" data-fin-lancar-reler data-fin-lancar-reler-fornecedores hidden>Tentar de novo</button></div>
  <label class="fin-lancar-campo"><span>Vencimento *</span><input type="date" data-fin-lancar-vencimento value="${finLancarHoje()}"></label>
  ${o.mostrarCentro?'<div class="fin-lancar-campo"><span>Centro de custo</span><output data-fin-lancar-centro>—</output></div>':''}
 </div>
 <fieldset class="fin-lancar-regra"><legend>${esc(o.regra.titulo)}</legend>
  ${o.regra.texto?`<p class="fin-lancar-nota">${esc(o.regra.texto)}</p>`:''}
  <div class="fin-lancar-campos">${o.regra.campos.map(campo).join('')}<button type="button" class="secondary fin-lancar-botao" data-fin-lancar-salvar disabled>Salvar regra</button><span class="fin-lancar-salva" role="status" data-fin-lancar-salva hidden>Regra salva.</span></div>
 </fieldset>
 <div class="fin-lancar-rolagem" data-fin-lancar-tabela></div>
 <p class="fin-lancar-total"><span>Total da conta a pagar</span><strong class="fin-lancar-valor" data-fin-lancar-total>—</strong></p>
 ${o.nota?`<p class="fin-lancar-nota">${esc(o.nota)}</p>`:''}
</div>
<p class="p2-dialog-error" role="alert" hidden></p>
<div class="form-footer"><span class="fin-lancar-falta" role="status" data-fin-lancar-falta></span><button type="button" class="secondary" data-fin-lancar-cancelar>Cancelar</button><button type="button" data-fin-lancar-ir disabled>Lançar</button></div>`);
 d.classList.add('pm-fin-dialog','fin-lancar-dialog');d.tabIndex=-1;
 const c=finLancarAberta={o,dialog:d,previa:null,fornecedores:null,regra:null,textos:{},agente:'',vencimento:finLancarHoje(),lendo:false,salvando:false,salva:false,busy:false,incerto:null,seq:0};
 // O fundo: o aperto e o clique fora da caixa da janela (o clique no recuo dela, não).
 let fora=false;
 const noFundo=e=>{if(e.target!==d)return false;const r=d.getBoundingClientRect();return !(r.width>0&&e.clientX>=r.left&&e.clientX<=r.right&&e.clientY>=r.top&&e.clientY<=r.bottom);};
 d.addEventListener('mousedown',e=>{fora=noFundo(e);});
 d.addEventListener('click',e=>{
  const t=e.target,era=fora;fora=false;
  if(t.closest('[data-fin-lancar-fechar],[data-fin-lancar-cancelar]')){finLancarFechar(c);return;}
  if(t.closest('[data-fin-lancar-ir]')){finLancarEnviar(c);return;}
  if(t.closest('[data-fin-lancar-salvar]')){finLancarSalvar(c);return;}
  if(t.closest('[data-fin-lancar-reler]')){if(!c.lendo)finLancarLer(c);return;}
  // O 2º clique de um clique duplo no botão que abriu a janela cai no fundo: não fecha.
  if(era&&noFundo(e)&&e.detail<2)finLancarFechar(c);
 });
 const mudou=e=>{
  const t=e.target;
  if(t.matches('[data-fin-lancar-agente]'))c.agente=t.value;
  else if(t.matches('[data-fin-lancar-vencimento]'))c.vencimento=t.value;
  else if(t.matches('[data-fin-lancar-regra]')){c.textos[t.dataset.finLancarRegra]=t.value;c.salva=false;}
  else return;
  if(!c.busy&&!c.salvando)finLancarDesenhar(c);
 };
 d.addEventListener('input',mudou);d.addEventListener('change',mudou);
 // Enter na regra salva a regra; nos outros campos, nada (dinheiro só sai no botão Lançar). O Esc vem pelo teclado e
 // pelo `cancel` do navegador: fecha uma vez só, e nunca enviando.
 d.addEventListener('keydown',e=>{
  if(e.key==='Escape'){e.preventDefault();e.stopPropagation();finLancarFechar(c);return;}
  if(e.key==='Enter'&&e.target.matches?.('input')){e.preventDefault();if(e.target.matches('[data-fin-lancar-regra]'))finLancarSalvar(c);}
 });
 d.addEventListener('cancel',e=>{e.preventDefault();finLancarFechar(c);});
 d.focus();
 finLancarLer(c);
 return d;
}
