'use strict';
// Pedidos 2 › "Pedidos Flex" — AS AÇÕES (02/12/2026). O que na Logística (pages/logistica.vue, aba
// Flex) se faz por botão. Tudo pelas MESMAS rotas do DaVinci, com o login da pessoa; o que grava pede
// confirmação antes (uma janela desta tela, no lugar do confirm do navegador):
//   Atualizar (o motor)      POST /api/logistica/recarregar · GET /api/logistica/recarregar/{job}
//   Atualizar Tracken        GET /api/logistica/tracken/alvos · POST …/tracken/resultado · POST …/tracken/fim
//                            Quem consulta a transportadora é o NAVEGADOR (tracken.app.br recusa o servidor,
//                            que fica fora do Brasil): um pedido por vez, 13 s entre dois, pausa de 130 s
//                            se ela bloquear. Sozinho ao abrir a aba Flex (qualquer das duas vistas) e de 30
//                            em 30 min, com a tela à vista.
//   Atualizar localização    POST /api/logistica/{id}/atualizar-rastreio (só rastreio dos Correios; raro no Flex)
//   Não conseguiu entregar   GET e POST /api/logistica/{id}/flex-nao-entregue (os dois textos conferidos antes)
//   Aplicar situação         POST /api/logistica/{id}/alterar-status-bling/preview e …/alterar-status-bling
//   Mensagem no pedido       POST /api/logistica/{id}/mensagem-bling/preview e …/mensagem-bling
//   Avisar no Threema        POST /api/logistica/{id}/enviar-threema
//   Enviar chamado ao ML     POST /api/logistica/{id}/enviar-chamado
//   Editar / Ver caso        GET /api/logistica/opcoes · POST /api/logistica/sugestao · PATCH e DELETE /api/logistica/{id}
//   Excel                    POST /api/logistica/export.xlsx (as mesmas colunas e o mesmo nome de arquivo)
// Ficaram só na Logística, por não serem do Flex: "novo caso" (o caso criado à mão aparece na aba da
// plataforma, nunca na lista Flex) e "Informar" (a lista do painel inteiro pelo Threema, só admin).

let fpFazendo=new Set(),fpMotor=false,fpMotorEspera=10000,fpExcelando=false,fpOpcoes=null;
let fpTkLendo=false,fpTkProgresso='',fpTkIds=new Set(),fpTkUltima=0,fpTkLivreEm=0,fpTkFila=Promise.resolve(),fpTkTimer=null,fpTkParar=false,fpTkLeitura=null;
let fpTkEspaco=13000,fpTkPausa=130000,fpTkTempoMax=20000;
const FP_TK_URL='https://tracken.app.br/tracken/api/getconsulta/rastreio',FP_TK_INTERVALO=30*60000,FP_TK_RETOMAR=4*60000;
const fpDormir=ms=>new Promise(r=>setTimeout(r,ms));
// O texto do erro: o da tabela, o que a rota escreveu (`erro`), o código, o número da resposta.
const fpErroDe=(e,mapa={})=>{const c=fxCodigo(e);return (c&&mapa[c])||(e?.detail&&typeof e.detail==='object'&&!Array.isArray(e.detail)&&e.detail.erro)||fxErroTexto(e,mapa);};
// A linha que uma rota devolve entra no lugar da antiga; o que só a lista traz (transportadora, aviso do
// CEP, nome do cliente) fica o que já estava.
function fpTrocarLinha(novo){
 if(!novo||typeof novo!=='object'||!novo.id)return;
 const i=fpRows.findIndex(x=>x.id===novo.id);if(i<0)return;const c=fpRows[i];
 fpRows.splice(i,1,{...novo,tracken:novo.tracken??c.tracken,cep_divergente:novo.cep_divergente||c.cep_divergente,cliente_nome:novo.cliente_nome||c.cliente_nome});
}
async function fpFazer(chave,fn){
 if(fpFazendo.has(chave))return;
 fpFazendo.add(chave);fxRender();
 try{await fn();}finally{fpFazendo.delete(chave);if(flexOnTab())fxRender();}
}
function fpFecharJanela(d){if(!d||d.dataset.busy==='1')return;if(typeof d.close==='function'&&d.open)d.close();else d.remove();}

// ─── Atualizar: o motor ──────────────────────────────────────────────────────────────────────────
// Para quem pode agir, o "Atualizar" é o da Logística: relê as plataformas e aplica a situação pela
// regra, no painel todo. Quem só vê relê a lista.
async function fpMotorRodar(){
 if(!fxPodeAgir()){fpCarregarTudo();return;}
 if(fpMotor)return;
 const ok=await fxConfirmar('Atualizar os pedidos',['Vai reler na plataforma o status dos pedidos pendentes do painel da Logística (todas as abas, não só o Flex) e aplicar a mudança de situação dos que já têm regra definida.','Leva uns 2-3 minutos; a lista se atualiza sozinha.'],'Atualizar');
 if(!ok)return;
 fpMotor=true;fxRender();let job=null;
 try{const r=await fxApi('/api/logistica/recarregar',{method:'POST'});job=r?.job_id||null;fxAviso('Atualizando em segundo plano','Leva uns 2-3 minutos; a lista se atualiza sozinha.');}
 catch(e){fpMotor=false;fxAviso('Não foi possível atualizar',fpErroDe(e),true);if(flexOnTab())fxRender();return;}
 try{
  for(let i=0;i<60;i++){
   await fpDormir(fpMotorEspera);await fpCarregarTudo();
   if(!job){if(i>=23)break;continue;}
   let st;try{st=await fxApi(`/api/logistica/recarregar/${encodeURIComponent(job)}`);}catch(_){continue;}
   if(st?.status==='complete'){
    const r=st.resumo;
    if(r?.pulado_ja_rodando)fxAviso('Já tinha uma atualização em andamento','Aproveitei a que estava rodando — a lista continua se atualizando sozinha.');
    else if(r)fxAviso('Atualizado',[`${qty((r.enrich_updated||0)+(r.shopee_enrich_updated||0)+(r.tiktok_enrich_updated||0)+(r.amazon_enrich_updated||0))} pedidos com o status na plataforma atualizado`,`${qty(r.status_aplicados||0)} mudanças de situação aplicadas`,`${qty(r.cleanup||0)} pedidos finalizados removidos da lista`]);
    else fxAviso('Atualizado','Lista atualizada.');
    break;
   }
   if(st?.status==='failed'){fxAviso('A atualização falhou no servidor','Tente de novo; se repetir, avise.',true);break;}
   if(st?.status==='not_found'){fxAviso('Perdi o acompanhamento da atualização','O servidor reiniciou no meio. A lista continua se atualizando sozinha; se nada mudar, clique em Atualizar de novo.');break;}
  }
 }finally{fpMotor=false;if(flexOnTab())fxRender();}
}

// ─── A transportadora do Flex (TRACKen) ──────────────────────────────────────────────────────────
const fpSoDigitos=v=>String(v||'').replace(/\D/g,'');
// O CEP da etiqueta (o da entrega na loja) primeiro; depois o do pedido.
function fpTkCeps(a){const out=[];for(const c of [a.cep_entrega,a.cep]){const v=String(c||'').trim();if(v&&fpSoDigitos(v).length===8&&!out.some(x=>fpSoDigitos(x)===fpSoDigitos(v)))out.push(v);}return out;}
function fpTkCampos(a){const t=[];for(const [campo,v] of [['notafiscal',a.pedido],['pedidonf',a.rastreio],['pedidonf',a.pedido]]){const valor=String(v||'').trim();if(valor&&!t.some(([c,x])=>c===campo&&x===valor))t.push([campo,valor]);}return t;}
// Uma consulta por vez na página toda, com o espaço entre duas (o botão, o Raio-X e a leitura sozinha
// passam pela mesma fila).
function fpTkVez(){
 const vez=fpTkFila.then(async()=>{for(let falta=fpTkLivreEm-Date.now();falta>0;falta=fpTkLivreEm-Date.now())await fpDormir(falta);fpTkLivreEm=Date.now()+fpTkEspaco;});
 fpTkFila=vez;return vez;
}
// null = a transportadora não respondeu (bloqueio ou sem internet): nada é gravado por esta consulta.
async function fpTkConsultarUm(a){
 const ceps=fpTkCeps(a);if(!ceps.length)return {logistica_id:a.logistica_id,erro:'sem o CEP do cliente (nem no pedido nem na loja)'};
 const tentativas=fpTkCampos(a);if(!tentativas.length)return {logistica_id:a.logistica_id,erro:'pedido sem número da plataforma e sem rastreio'};
 for(const cep of ceps)for(const [campo,valor] of tentativas){
  const corpo={cpfcnpj:'',notafiscal:'',pedidonf:'',codpedido:'',cepdest:cep,[campo]:valor};
  await fpTkVez();if(fpTkParar)return null;
  const ctl=typeof AbortController==='function'?new AbortController():null,relogio=ctl?setTimeout(()=>ctl.abort(),fpTkTempoMax):null;
  let r,j;
  try{
   try{r=await fetch(FP_TK_URL,{method:'POST',headers:{'Content-Type':'text/plain;charset=UTF-8'},body:JSON.stringify(corpo),credentials:'omit',signal:ctl?.signal});}
   catch(_){fpTkLivreEm=Date.now()+fpTkPausa;return null;}
   if(r.status===429){fpTkLivreEm=Date.now()+fpTkPausa;return null;}
   if(!r.ok)return {logistica_id:a.logistica_id,erro:`o Tracken respondeu ${r.status}`};
   try{j=await r.json();}catch(_){return {logistica_id:a.logistica_id,erro:'resposta inesperada do Tracken'};}
  }finally{if(relogio)clearTimeout(relogio);}
  if(j?.success&&Array.isArray(j.list)&&j.list.length)return {logistica_id:a.logistica_id,lista:j.list.slice(0,20)};
  const msg=String(j?.error||'');
  if(j?.success||/nenhum registro/i.test(msg))continue;
  return {logistica_id:a.logistica_id,erro:msg.slice(0,250)||'resposta inesperada do Tracken'};
 }
 return {logistica_id:a.logistica_id,lista:[]};
}
// Bloqueou: espera a pausa e tenta o MESMO pedido mais uma vez.
async function fpTkLerUm(a){const x=await fpTkConsultarUm(a);if(x||fpTkParar)return x;return fpTkConsultarUm(a);}
function fpTkCodigo(){try{return crypto.randomUUID();}catch(_){return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;}}
const fpTkRotulo=()=>fpTkLendo?`Consultando ${fpTkProgresso||''}…`.replace(' …','…'):'Atualizar Tracken';
// O andamento muda a cada pedido: só o texto do botão, sem redesenhar a tela.
function fpTkPintar(){const b=document.querySelector('[data-fp-tracken-todos] [data-fp-tracken-rotulo]');if(b)b.textContent=fpTkRotulo();}
// `ids` = o "Atualizar" do Raio-X (um pedido, fora da vez do sistema); sem `ids` = todos os Flex, com
// a vez (uma tela por vez no sistema todo). `silencioso` = a leitura sozinha: sem aviso e só os não
// lidos há pouco.
async function fpTkConsultar(ids,silencioso=false){
 const raio=!!ids?.length;
 if(raio?ids.some(i=>fpTkIds.has(i)):fpTkLendo)return;
 if(raio)ids.forEach(i=>fpTkIds.add(i));else fpTkLendo=true;
 const leitura=raio?null:fpTkCodigo();if(leitura)fpTkLeitura=leitura;
 const gravar=x=>fxApi('/api/logistica/tracken/resultado',{method:'POST',body:{itens:[x],leitura}});
 if(flexOnTab())fxRender();
 try{
  const q=new URLSearchParams();
  if(raio)q.set('ids',ids.join(','));else{q.set('leitura',leitura);if(!silencioso)q.set('tudo','true');}
  const lidosDaRota=await fxApi(`/api/logistica/tracken/alvos?${q}`),alvos=Array.isArray(lidosDaRota)?lidosDaRota:[];
  const r={gravados:0,achados:0,avisados:0};let lidos=0,nao=0,erros=0,cortado=false;
  for(const [i,a] of alvos.entries()){
   if(fpTkParar)break;
   if(!raio){fpTkProgresso=`${i+1}/${alvos.length}`;fpTkPintar();}
   const x=await fpTkLerUm(a);
   if(!x){
    cortado=true;
    if(!fpTkParar)await gravar({logistica_id:a.logistica_id,erro:'o Tracken não respondeu (bloqueio por excesso de consultas ou sem internet)'}).catch(()=>{});
    break;
   }
   lidos++;if(x.lista&&!x.lista.length)nao++;if(x.erro)erros++;
   const g=await gravar(x);r.gravados+=g?.gravados||0;r.achados+=g?.achados||0;r.avisados+=g?.avisados||0;
  }
  // Cortada no meio: a leitura sozinha volta em poucos minutos, não só daqui a meia hora.
  if(!raio)fpTkUltima=cortado?Date.now()-FP_TK_INTERVALO+FP_TK_RETOMAR:Date.now();
  if(fpTkParar)return;
  if(lidos||cortado)await fpCarregar();
  if(!silencioso){
   const partes=[`${qty(r.achados)} na transportadora`];
   if(nao)partes.push(`${qty(nao)} ainda não está(ão) lá`);
   if(erros)partes.push(`${qty(erros)} com erro`);
   if(cortado){partes.push(`o Tracken parou de responder (bloqueio por excesso de consultas ou sem internet) — ${qty(alvos.length-lidos)} ficaram para a próxima leitura`);fxAviso(`Tracken: ${qty(lidos)} de ${qty(alvos.length)} pedido(s) Flex conferido(s)`,partes,true);}
   else fxAviso(`Tracken: ${qty(alvos.length)} pedido(s) Flex conferido(s)`,partes);
  }
  if(r.avisados)fxAviso(`Flex: ${qty(r.avisados)} pedido(s) com tentativa sem entrega`,'Chamado aberto e mensagem ao cliente enviada sozinho — veja o resultado na aba Chamados.');
 }catch(e){
  // Qualquer falha: a leitura sozinha só tenta de novo em alguns minutos (nunca em seguida).
  if(!raio)fpTkUltima=Date.now()-FP_TK_INTERVALO+FP_TK_RETOMAR;
  if(fxCodigo(e)==='tracken_outra_tela'){if(!silencioso)fxAviso('Tracken','Outra tela já está consultando a transportadora agora — os resultados aparecem aqui sozinhos em alguns minutos.');}
  else if(!silencioso)fxAviso('Tracken',fxErroTexto(e),true);
 }finally{
  if(leitura){fxApi('/api/logistica/tracken/fim',{method:'POST',body:{leitura}}).catch(()=>{});if(fpTkLeitura===leitura)fpTkLeitura=null;}
  if(raio)ids.forEach(i=>fpTkIds.delete(i));else{fpTkLendo=false;fpTkProgresso='';}
  if(flexOnTab())fxRender();
 }
}
// A leitura sozinha: com a aba Flex aberta (Pedidos ou Anúncios), ao abrir e de 30 em 30 min, só com a
// tela à vista. É chamada a cada desenho da aba: quem decide se lê é o relógio da última leitura.
function fpTkAuto(){
 if(!flexOnTab()||!flexAcesso.ok||fpTkLendo)return;
 if(typeof document!=='undefined'&&document.visibilityState&&document.visibilityState!=='visible')return;
 if(Date.now()-fpTkUltima<FP_TK_INTERVALO)return;
 fpTkConsultar(undefined,true);
}
function fpTkEnsure(){fpTkAuto();if(!fpTkTimer)fpTkTimer=setInterval(fpTkAuto,5*60000);}
// A página saindo (a pessoa foi para outra tela do DaVinci): a leitura para — o que já foi gravado fica —
// e a vez do sistema é devolvida na hora; se o aviso não chegar, ela cai sozinha em 6 minutos.
if(typeof window!=='undefined'){
 window.addEventListener('pagehide',()=>{
  fpTkParar=true;
  if(fpTkLeitura&&typeof navigator!=='undefined'&&navigator.sendBeacon)try{navigator.sendBeacon('/api/logistica/tracken/fim',new Blob([JSON.stringify({leitura:fpTkLeitura})],{type:'application/json'}));}catch(_){}
 });
 window.addEventListener('pageshow',()=>{fpTkParar=false;});
}

// ─── Não conseguiu entregar ──────────────────────────────────────────────────────────────────────
const FP_NE_ERROS={nao_e_flex:'Este pedido não é Flex do Mercado Livre ou da Shopee.',sem_texto_chamado:'Escreva o texto do chamado.',sem_texto_cliente:'Escreva a mensagem ao cliente (ou desmarque o envio).',texto_grande_demais:'Texto grande demais.',texto_cliente_ml_grande:'No Mercado Livre a mensagem ao cliente tem no máximo 350 letras.',texto_cliente_ml_caractere:'O Mercado Livre não aceita emoji e alguns símbolos na mensagem ao cliente.'};
// O Mercado Livre só aceita Latin-1: travessão, aspas curvas e reticências viram o parecido simples.
const FP_ML_TROCAS={'—':'-','–':'-','‒':'-','‑':'-','‐':'-','−':'-','“':'"','”':'"','„':'"','‘':"'",'’':"'",'‚':"'",'…':'...','•':'-','​':'',' ':' '};
const fpNormalizarMl=t=>[...String(t||'')].map(ch=>FP_ML_TROCAS[ch]??ch).join('');
const fpSoLatin1=t=>[...t].every(ch=>(ch.codePointAt(0)||0)<=0xff);
const fpPodeNaoEntregue=c=>fxPodeAgir()&&c.envio_flex===true&&(fpEhMl(c)||fpEhShopee(c))&&!!c.pedido_marketplace&&!c.tracken?.entregue_em;
function fpNeComo(p){
 if(p.chamado_acao==='acrescentado')return 'Este pedido já tem um chamado esperando a IA abrir no Mercado Livre: o texto abaixo entra no fim da abertura.';
 if(p.chamado_acao==='instrucao')return `Este pedido já tem o chamado deste botão: o texto abaixo vai como instrução para a IA de Chamado levar à ${p.plataforma_label} no mesmo atendimento (ou abrir, se ainda não abriu).`;
 return p.plataforma==='ml'?'O chamado entra na aba Chamados e a IA de Chamado abre no Mercado Livre pelo Fale conosco.':'O chamado entra na aba Chamados e vai com uma instrução para a IA de Chamado abrir na Shopee pelo Assistente do Vendedor.';
}
const FP_JANELA_FECHAR='<div class="form-footer"><button type="button" class="secondary" data-fp-janela-fechar>Fechar</button></div>';
async function fpAbrirNaoEntregue(id){
 const c=fpRows.find(x=>x.id===id);if(!c||!fpPodeNaoEntregue(c))return;
 const d=openProductDialog('fp-nao-entregue',`Não conseguiu entregar · ${fpNumeroHtml(c)}`,`<div class="fp-janela" data-fp-ne><p class="fx-nota">preparando os textos…</p>${FP_JANELA_FECHAR}</div>`);
 // O título leva o símbolo da loja (HTML): o nome da janela, em texto.
 d.setAttribute('aria-label',`Não conseguiu entregar · ${fpNumero(c)}`);
 d.addEventListener('click',e=>{if(e.target.closest('[data-fp-janela-fechar]'))fpFecharJanela(d);});
 const url=`/api/logistica/${encodeURIComponent(id)}/flex-nao-entregue`,caixa=d.querySelector('[data-fp-ne]');
 let p;
 try{p=await fxApi(url);}
 catch(e){if(d.isConnected)caixa.innerHTML=`<p class="lst-erro" role="alert">${esc(fpErroDe(e,FP_NE_ERROS))}</p>${FP_JANELA_FECHAR}`;return;}
 if(!d.isConnected||!p)return;
 const ml=p.plataforma==='ml',limite=Number(p.limite_cliente)||0,avisos=Array.isArray(p.avisos)?p.avisos:[];
 const tracken=p.motivo||p.tentativa_em?`<div><span class="fx-cinza-texto">Transportadora:</span> <strong class="fx-vermelho-texto">${esc(p.motivo||'tentativa sem entrega')}</strong>${p.tentativa_em?` · ${esc(fxDataHora(p.tentativa_em))}`:''}${p.tentativas>1?` · ${qty(p.tentativas)} tentativas`:''}</div>`:'<div class="fx-ambar-texto">A transportadora ainda não mostra tentativa sem entrega — confira o motivo e a hora no texto.</div>';
 caixa.innerHTML=`<div class="fp-janela-topo"><div><span class="fx-cinza-texto">${esc(c.conta||'—')} · ${esc(p.plataforma_label||'')} · cliente</span> <strong>${esc(p.cliente_nome||'sem nome no pedido')}</strong></div>${tracken}</div>`
  +(avisos.length?`<div class="fp-janela-aviso" data-fp-ne-avisos><strong>Já avisado antes:</strong>${avisos.map(a=>`<div>${esc(fxDataHora(a.em))} · ${esc(a.texto||'')}</div>`).join('')}</div>`:'')
  +`<label class="fp-janela-campo"><strong>Chamado na conta (${esc(p.plataforma_label||'')})</strong><small>${esc(fpNeComo(p))}</small><textarea data-fp-ne-chamado rows="5" aria-label="Texto do chamado"></textarea></label>`
  +`<label class="fp-janela-check"><input type="checkbox" data-fp-ne-mandar checked> <strong>Mandar mensagem ao cliente (${esc(p.canal_mensagem||'')})</strong></label>`
  +`<div class="fp-janela-campo" data-fp-ne-bloco><textarea data-fp-ne-cliente rows="5" aria-label="Mensagem ao cliente"></textarea><div class="fp-janela-pe"><small>${ml?'O Mercado Livre pode não deixar a conta puxar a conversa; se recusar, o chamado sai mesmo assim e a tela avisa para mandar à mão.':''}</small><span data-fp-ne-conta></span></div><p class="fx-vermelho-texto" data-fp-ne-cliente-erro hidden></p></div>`
  +'<p class="lst-erro" role="alert" data-fp-ne-erro hidden></p><div class="form-footer"><button type="button" class="secondary" data-fp-janela-fechar>Cancelar</button><button type="button" data-fp-ne-enviar></button></div>';
 const q=s=>caixa.querySelector(s),chamado=q('[data-fp-ne-chamado]'),cliente=q('[data-fp-ne-cliente]'),mandar=q('[data-fp-ne-mandar]'),enviar=q('[data-fp-ne-enviar]'),erro=q('[data-fp-ne-erro]'),erroCliente=q('[data-fp-ne-cliente-erro]');
 chamado.value=p.texto_chamado||'';cliente.value=p.texto_cliente||'';
 let enviando=false;
 const textoCliente=()=>ml?fpNormalizarMl(cliente.value).trim():cliente.value.trim();
 const defeito=()=>{
  if(!mandar.checked)return '';
  const t=textoCliente();
  if(!t)return 'Escreva a mensagem ao cliente (ou desmarque o envio).';
  if(limite&&t.length>limite)return `No Mercado Livre a mensagem tem no máximo ${limite} letras.`;
  if(ml&&!fpSoLatin1(t))return 'O Mercado Livre não aceita emoji e alguns símbolos.';
  return '';
 };
 const pintar=()=>{
  const def=defeito(),t=textoCliente();
  q('[data-fp-ne-bloco]').hidden=!mandar.checked;
  q('[data-fp-ne-conta]').textContent=limite?`${t.length}/${limite}`:`${t.length} letras`;
  erroCliente.hidden=!def;erroCliente.textContent=def;
  enviar.textContent=enviando?'Enviando…':mandar.checked?'Abrir chamado e mandar mensagem':'Abrir chamado';
  enviar.disabled=enviando||!chamado.value.trim()||!!def;
  for(const el of [chamado,cliente,mandar])el.disabled=enviando;
 };
 for(const el of [chamado,cliente])el.addEventListener('input',pintar);
 mandar.addEventListener('change',pintar);
 enviar.addEventListener('click',async()=>{
  if(enviando||!chamado.value.trim()||defeito())return;
  enviando=true;d.dataset.busy='1';erro.hidden=true;pintar();
  try{
   const r=await fxApi(url,{method:'POST',body:{texto_chamado:chamado.value,texto_cliente:mandar.checked?cliente.value:'',mandar_mensagem:mandar.checked}});
   fpTrocarLinha(r?.linha);d.dataset.busy='';fpFecharJanela(d);
   const titulo=r?.chamado_acao==='aberto'?'Chamado aberto na aba Chamados':'Chamado do pedido atualizado';
   if(r?.mensagem_status==='enviada')fxAviso(titulo,`Mensagem enviada ao cliente pelo ${p.canal_mensagem}.`);
   else if(r?.mensagem_status==='nao_pedida')fxAviso(titulo,'Sem mensagem ao cliente.');
   else if(r?.mensagem_status==='incerta')fxAviso(`${titulo} · mensagem sem confirmação`,r.mensagem_erro||'',true);
   else fxAviso(`${titulo} · a mensagem ao cliente NÃO saiu`,`${r?.mensagem_erro||''} — mande à mão.`,true);
   if(flexOnTab())fxRender();
  }catch(e){
   erro.textContent=fxCodigo(e)==='acabou_de_avisar'?`Este pedido acabou de ser avisado${e.detail?.em?` (${fxDataHora(e.detail.em)})`:''}. Confira na aba Chamados antes de mandar de novo — espere uns minutos.`:fpErroDe(e,FP_NE_ERROS);
   erro.hidden=false;
  }finally{enviando=false;d.dataset.busy='';if(d.isConnected)pintar();}
 });
 pintar();chamado.focus();
}

// ─── A regra da aba Status: situação, mensagem no pedido, Threema, chamado ao ML ─────────────────
const FP_ERRO_PEDIDO={logistica_sem_pedido_bling:'Linha sem número de pedido.',logistica_pedido_bling_nao_achado:'Pedido não encontrado.',logistica_sem_integracao_bling:'Integração não configurada.'};
const FP_ERRO_SITUACAO={...FP_ERRO_PEDIDO,logistica_sem_status_bling:'Sem regra na aba Status com "Nova situação" que case com o status na plataforma deste pedido.',logistica_status_bling_desconhecido:'A situação alvo não existe na lista de situações.',logistica_status_atual_divergente:'O pedido não está no "Status Atual" que a regra exige — a mudança não foi aplicada para não regredir.',logistica_promocao_sem_envio_confirmado:'A plataforma ainda não confirmou que o pacote saiu — não foi marcado como "Em andamento".',logistica_status_override_humano:'O sistema já levou este pedido a essa situação e alguém o tirou de lá — não reaplica enquanto o status na plataforma não mudar.'};
const FP_ERRO_MENSAGEM={...FP_ERRO_PEDIDO,logistica_sem_mensagem_bling:'Sem regra na aba Status com Mensagem no pedido que case com o status na plataforma deste pedido.'};
const FP_CHAMADO_ERROS={logistica_sem_mensagem_chamado:'Sem regra na aba Status que case com o status na plataforma deste pedido — cadastre a mensagem do chamado.',logistica_nao_ml:'Só pedidos do Mercado Livre.',logistica_sem_pedido:'Pedido sem número na plataforma.',logistica_sem_integracao:'Conta sem integração do Mercado Livre configurada.',logistica_sem_reclamacao:'Pedido sem reclamação aberta pelo comprador — só dá para abrir chamado no painel do Mercado Livre.',logistica_reclamacao_encerrada:'Reclamação já encerrada no Mercado Livre.',logistica_reclamacao_sem_acao:'O Mercado Livre não liberou falar com o mediador neste chamado.',
 encaminhado_ao_robo:'Encaminhado ao robô (aba Chamados, canal robô): no Mercado Livre pelo formulário de ajuda, na Shopee pelo Seller Center. O protocolo volta para cá quando abrir.',chamado_manual_na_aba:'Já existe chamado deste pedido registrado à mão na aba Chamados, ainda sem protocolo — preencha o nº lá e ele aparece aqui.',chamado_resolvido_na_aba:'O chamado deste pedido foi encerrado na aba Chamados sem protocolo — nada a abrir.',chamado_de_outra_origem:'Já existe chamado aberto deste pedido em outra aba (Devoluções/Vendas/Margem) — o robô não abre um segundo.',robo_sem_protocolo:'O robô disse que abriu, mas não trouxe o nº do chamado — confira na aba Chamados e preencha o protocolo.'};
const fpTemSituacaoPelaRegra=c=>(c.acao_resumo||[]).some(a=>String(a).startsWith('Status Bling'));
const fpTemAcao=(c,nome)=>(c.acao_resumo||[]).includes(nome);
// O nome da ação da regra como esta tela fala (a regra vem do DaVinci com o nome antigo).
const fpRegraTexto=a=>String(a).replace(/^Status Bling/,'Situação').replace(/^Mensagem Bling$/,'Mensagem no pedido');
function fpAplicarSituacao(id){
 const c=fpRows.find(x=>x.id===id);if(!c||!fxPodeAgir()||!c.pedido_bling)return;
 const url=`/api/logistica/${encodeURIComponent(id)}/alterar-status-bling`,feito=alvo=>{const l=fpRows.find(x=>x.id===id);if(l)l.status_bling=alvo;fxAviso('Situação alterada',`${fpNumero(c)} → ${alvo}`);};
 return fpFazer(`situacao:${id}`,async()=>{
  try{
   const prev=await fxApi(`${url}/preview`,{method:'POST'});
   if(prev.situacao_atual_nome)c.status_bling=prev.situacao_atual_nome;
   const atual=prev.situacao_atual_nome||'(desconhecida)';
   if(prev.ja_no_alvo){fxAviso('Nada a fazer',`Pedido já está em "${prev.situacao_alvo}".`);return;}
   if(prev.override_humano){
    if(!await fxConfirmar('Mudar mesmo assim?',[`O robô já tinha mudado este pedido para "${prev.situacao_alvo}" e depois alguém voltou para "${atual}".`,`${atual}  →  ${prev.situacao_alvo}`],'Mudar a situação'))return;
    await fxApi(`${url}?forcar=true`,{method:'POST'});feito(prev.situacao_alvo);return;
   }
   if(!prev.aplicavel){fxAviso('Fora do fluxo',`A regra é "${prev.situacao_de} → ${prev.situacao_alvo}", mas o pedido está em "${atual}". Nada a fazer.`);return;}
   if(!await fxConfirmar(`Pedido ${fpNumero(c)}: mudar a situação?`,['Vai mudar a situação do pedido:',`${prev.situacao_de||atual}  →  ${prev.situacao_alvo}`],'Mudar a situação'))return;
   await fxApi(url,{method:'POST'});feito(prev.situacao_alvo);
  }catch(e){fxAviso('Não foi possível alterar',fpErroDe(e,FP_ERRO_SITUACAO),true);}
 });
}
function fpAplicarMensagem(id){
 const c=fpRows.find(x=>x.id===id);if(!c||!fxPodeAgir()||!c.pedido_bling)return;
 const url=`/api/logistica/${encodeURIComponent(id)}/mensagem-bling`;
 return fpFazer(`mensagem:${id}`,async()=>{
  try{
   const prev=await fxApi(`${url}/preview`,{method:'POST'});
   if(!await fxConfirmar(`Pedido ${fpNumero(c)}: anotar a mensagem?`,['Vai anexar nas Observações do pedido (linha nova no topo, nada é sobrescrito):',String(prev?.observacoes_novo||'')],'Anotar no pedido'))return;
   await fxApi(url,{method:'POST'});fxAviso('Mensagem anotada no pedido',fpNumero(c));
  }catch(e){fxAviso('Não foi possível aplicar',fpErroDe(e,FP_ERRO_MENSAGEM),true);}
 });
}
function fpAvisarThreema(id){
 const c=fpRows.find(x=>x.id===id);if(!c||!fxPodeAgir()||!c.pedido_marketplace)return;
 return fpFazer(`threema:${id}`,async()=>{
  if(!await fxConfirmar('Avisar no Threema?',[`Enviar aviso Threema do pedido ${c.pedido_marketplace||c.pedido_bling||''} (conta ${c.conta||'—'} · ${c.plataforma||'—'})?`,'Vai para quem recebe a regra em Cadastros › Threema.'],'Enviar'))return;
  try{
   const r=await fxApi(`/api/logistica/${encodeURIComponent(id)}/enviar-threema`,{method:'POST'}),sent=r?.sent||[],failed=r?.failed||[];
   if(failed.length)fxAviso(`Enviado a ${sent.length}, falhou ${failed.length}`,failed.join(', '),true);
   else fxAviso('Mensagem Threema enviada',`${sent.length} destinatário(s)`);
   if(sent.length)await fpCarregar();
  }catch(e){fxAviso('Não foi possível enviar',(e?.detail&&typeof e.detail==='object'&&e.detail.message)||fpErroDe(e),true);}
 });
}
const fpPodeChamadoMl=c=>fxPodeAgir()&&fpEhMl(c)&&!!c.pedido_marketplace&&fpTemAcao(c,'Abrir chamado');
function fpEnviarChamadoMl(id){
 const c=fpRows.find(x=>x.id===id);if(!c||!fpPodeChamadoMl(c))return;
 return fpFazer(`chamado:${id}`,async()=>{
  if(!await fxConfirmar('Enviar o chamado ao Mercado Livre?',['Isto abre a mediação do Mercado Livre nesta reclamação (o ML entra como mediador — ação irreversível) e manda a mensagem da regra para o ML.'],'Enviar chamado'))return;
  try{fpTrocarLinha(await fxApi(`/api/logistica/${encodeURIComponent(id)}/enviar-chamado`,{method:'POST'}));fxAviso('Chamado enviado ao Mercado Livre',c.pedido_marketplace);}
  catch(e){fxAviso('Não foi possível enviar o chamado',fpErroDe(e,FP_CHAMADO_ERROS),true);}
 });
}
// Rastreio dos Correios (termina em BR): consulta agora pelo 17track. No Flex é raro — o pacote vai de motoboy.
function fpAtualizarLocalizacao(id){
 const c=fpRows.find(x=>x.id===id);if(!c||!fxPodeAgir()||!fpCorreios(c.rastreio))return;
 return fpFazer(`localizacao:${id}`,async()=>{
  try{
   const r=await fxApi(`/api/logistica/${encodeURIComponent(id)}/atualizar-rastreio`,{method:'POST'});fpTrocarLinha(r?.linha);
   switch(r?.resultado){
    case 'atualizado':fxAviso('Localização atualizada',r.linha?.localizacao||'');break;
    case 'consultando':fxAviso('Consultando os Correios','O 17track foi acionado agora. A linha atualiza sozinha em instantes.');break;
    case 'encerrado':fxAviso('Rastreio encerrado','O 17track já fechou este rastreio (entregue ou expirado); não virá leitura nova.');break;
    case 'sem_quota':fxAviso('Correios sem saldo no 17track','Os Correios pararam de atualizar: a conta do 17track está sem saldo. Para voltar ao normal é preciso comprar créditos em 17track.net (entrar na conta → Quota).',true);break;
    case 'recusado':fxAviso('O 17track recusou este número',r.detalhe||'Confira se o rastreio está certo.',true);break;
    case 'sem_rastreio_no_bling':fxAviso('Pedido ainda sem código','O pedido ainda não tem o código dos Correios.');break;
    default:fxAviso('17track fora do ar',r?.detalhe||'Tente de novo em instantes.',true);
   }
  }catch(e){
   if(fxCodigo(e)==='logistica_bling_erro')fxAviso('Sem resposta','Não deu para ler o pedido agora. Tente de novo em instantes.',true);
   else fxAviso('Não foi possível atualizar a localização',fpErroDe(e),true);
  }
 });
}
const fpEnvioBotoes=c=>fxPodeAgir()&&fpCorreios(c.rastreio)?`<div class="fp-botoes">${fpBotao('data-fp-localizacao',c.id,'Atualizar localização','Consultar os Correios agora pelo 17track (pode gastar 1 crédito)',{ocupado:fpFazendo.has(`localizacao:${c.id}`)})}</div>`:'';
// O que a aba Chamados diz do pedido quando a linha não tem protocolo.
function fpChamadoAbaTexto(c){
 if(c.chamado||!c.chamado_aba)return '';
 const t=c.chamado_aba,q=t.data?fpDia(t.data):(fxData(t.created_at)?.toLocaleDateString('pt-BR',{day:'2-digit',month:'2-digit'})||''),desde=q?` desde ${q}`:'';
 if(!t.resolvido){if(t.chamado)return `${t.chamado} (aba Chamados)`;return t.canal==='robo'?`pendente: robô abrindo${desde}`:`pendente: abrir chamado${desde} (aba Chamados)`;}
 return t.chamado?`${t.chamado} · encerrado na aba Chamados`:`encerrado na aba Chamados sem nº${desde}`;
}
// O robô tentou abrir o chamado e não conseguiu: o motivo (só enquanto a linha não tem protocolo).
function fpChamadoAutoAviso(c){
 if(c.chamado||!c.chamado_auto_erro)return '';
 return `${FP_CHAMADO_ERROS[c.chamado_auto_erro]||c.chamado_auto_erro}${c.chamado_auto_at?` (robô tentou ${fxDataHora(c.chamado_auto_at)})`:''}`;
}

// ─── Os botões que o Raio-X e a linha mostram ────────────────────────────────────────────────────
const fpBotao=(attr,id,texto,title,{ocupado=false,cls=''}={})=>`<button type="button" class="fx-botao${cls?` ${cls}`:''}" ${attr}="${esc(id)}" ${ocupado?'disabled':''} title="${esc(title)}">${esc(texto)}</button>`;
function fpRegraBotoes(c){
 if(!fxPodeAgir())return '';
 const b=[];
 if(c.pedido_bling&&fpTemSituacaoPelaRegra(c))b.push(fpBotao('data-fp-aplicar-situacao',c.id,'Aplicar situação','Muda a situação do pedido conforme a regra da aba Status (pede confirmação)',{ocupado:fpFazendo.has(`situacao:${c.id}`)}));
 if(c.pedido_bling&&fpTemAcao(c,'Mensagem Bling'))b.push(fpBotao('data-fp-aplicar-mensagem',c.id,'Mensagem no pedido','Anota a mensagem da regra nas Observações do pedido (pede confirmação)',{ocupado:fpFazendo.has(`mensagem:${c.id}`)}));
 if(c.pedido_marketplace&&fpTemAcao(c,'Mensagem Threema'))b.push(fpBotao('data-fp-threema',c.id,'Avisar no Threema','Envia o aviso Threema deste pedido, com pedido e conta (pede confirmação)',{ocupado:fpFazendo.has(`threema:${c.id}`)}));
 return b.length?`<div class="fp-botoes" data-fp-regra-botoes>${b.join('')}</div>`:'';
}
const FP_NE_NOTA='Automático: quando a transportadora registra tentativa sem entrega, o sistema já abre o chamado e avisa o cliente (com a aba Flex aberta). O botão é para mandar à mão.';
function fpTrackenBotoes(c){
 const lendo=fpTkIds.has(c.id);
 return `<div class="fp-botoes">${fpBotao('data-fp-tracken-um',c.id,lendo?'Consultando…':'Atualizar','Consulta agora o rastreio da transportadora do Flex deste pedido',{ocupado:lendo})}`
  +(fpPodeNaoEntregue(c)?fpBotao('data-fp-nao-entregue',c.id,'Não conseguiu entregar','Abre o chamado na conta avisando que a transportadora não conseguiu entregar e manda mensagem ao cliente — você confere os dois textos antes',{cls:c.tracken?.tentativas?'is-alerta':''}):'')
  +`</div>${fpPodeNaoEntregue(c)?`<p class="fx-nota">${esc(FP_NE_NOTA)}</p>`:''}`;
}
const fpNaoEntregouLinha=c=>fpPodeNaoEntregue(c)?`<button type="button" class="fp-nao-entregou${c.tracken?.tentativas?' is-alerta':''}" data-fp-nao-entregue="${esc(c.id)}" title="Não conseguiu entregar: abre o chamado na conta e manda mensagem ao cliente — você confere os dois textos antes">Não entregou</button>`:'';
function fpChamadoBotoes(c){
 const b=[];
 if(c.chamado_aba&&c.pedido_marketplace)b.push(`<a class="fx-botao" href="/chamados?search=${encodeURIComponent(c.pedido_marketplace)}" target="_blank" rel="noopener" title="Ver na aba Chamados (abre em nova guia)" data-fp-ver-chamados>Ver na aba Chamados</a>`);
 if(fpPodeChamadoMl(c))b.push(fpBotao('data-fp-chamado-ml',c.id,'Enviar chamado ao ML','Envia o chamado direto para o Mercado Livre (abre a mediação; pede confirmação)',{ocupado:fpFazendo.has(`chamado:${c.id}`)}));
 return b.length?`<div class="fp-botoes">${b.join('')}</div>`:'';
}
// Os botões da barra que são desta parte: a transportadora e o Excel.
function fpBarraAcoes(total){
 const caminhao=lucide(14,'<path d="M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2"/><path d="M15 18H9"/><path d="M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.624l-3.48-4.35A1 1 0 0 0 17.52 8H14"/><circle cx="17" cy="18" r="2"/><circle cx="7" cy="18" r="2"/>');
 return `<button type="button" class="catalog-bar-button" data-fp-tracken-todos ${fpTkLendo?'disabled':''} title="Consulta agora todos os pedidos Flex no rastreio da transportadora (TRACKen), um por vez — ela bloqueia quem consulta rápido, então leva uns minutos. Com o Flex aberto a tela já consulta sozinha de 30 em 30 min.">${caminhao}<span data-fp-tracken-rotulo>${esc(fpTkRotulo())}</span></button>`
  +`<button type="button" class="catalog-bar-button" data-fp-excel ${fpExcelando||fpLoading||!total?'disabled':''} title="Baixa em Excel os ${qty(total)} pedidos que estão aparecendo (todas as páginas, com os filtros da tela)">${catalogBarIcons.download}${fpExcelando?'Gerando…':'Excel'}</button>`;
}

// ─── Excel: as colunas e o nome do arquivo da aba Flex da Logística ──────────────────────────────
// M-1052: uma coluna de pedido só, a do nº na plataforma (sem ele, o nº de hoje); "Status Bling" é a Situação.
const fpEmLinhas=(...p)=>p.filter(Boolean).join('\n');
function fpExcelColunas(){
 return [['Data',c=>c.data,'data'],['Pedido Marketplace',c=>c.pedido_marketplace||c.pedido_bling],['Plataforma',c=>`${c.plataforma||''}${c.envio_flex?' · Flex':''}`],
  ['Produto',c=>fpEmLinhas(...(c.produtos||[]).map(p=>`${p.nome||'—'}${p.quantidade&&p.quantidade>1?` ×${p.quantidade}`:''}`))],['SKU',c=>fpEmLinhas(...(c.produtos||[]).map(p=>p.sku||'—'))],['Conta',c=>c.conta],['Cliente',c=>c.cliente_nome],['Status Plataforma',c=>fpChave(c)],
  ['Status desde',c=>{const linhas=(c.status_detalhe||[]).filter(l=>l.em&&fxData(l.em));if(!linhas.length)return '';const top=linhas.reduce((a,b)=>fxData(b.em).getTime()>fxData(a.em).getTime()?b:a);return `${top.fonte&&top.fonte!=='plataforma'?'~':''}${fxDataHora(top.em)}`;}],
  ['Rastreio',c=>c.rastreio],['Devolução (volta)',c=>c.volta_localizacao||c.volta_rastreio?fpVoltaTitulo(c):''],['Divergência',c=>c.divergencia],['Situação',c=>c.status_bling],['Chamado',c=>fpEmLinhas(fpChamadoAbaTexto(c)||c.chamado,fpChamadoAutoAviso(c))]];
}
async function fpBaixarExcel(){
 const linhas=fpFiltradas();if(fpExcelando||!linhas.length)return;
 fpExcelando=true;fxRender();
 try{
  const cols=fpExcelColunas(),hoje=new Date(),dia=`${hoje.getFullYear()}-${String(hoje.getMonth()+1).padStart(2,'0')}-${String(hoje.getDate()).padStart(2,'0')}`;
  const r=await fetch('/api/logistica/export.xlsx',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({aba:'Flex',colunas:cols.map(c=>({titulo:c[0],tipo:c[2]||'texto'})),linhas:linhas.map(l=>cols.map(c=>c[1](l)||null))})});
  if(!r.ok){let dt=null;try{dt=await r.json();}catch(_){}const e=new Error(String(r.status));e.status=r.status;e.detail=dt&&typeof dt==='object'?dt.detail:null;throw e;}
  const url=URL.createObjectURL(await r.blob()),a=document.createElement('a');a.href=url;a.download=`logistica_flex_${dia}.xlsx`;document.body.append(a);a.click();a.remove();URL.revokeObjectURL(url);
 }catch(e){fxAviso('Não foi possível gerar o Excel',fxErroTexto(e),true);}
 finally{fpExcelando=false;if(flexOnTab())fxRender();}
}

// ─── Editar caso ─────────────────────────────────────────────────────────────────────────────────
async function fpAbrirEditar(id){
 const c=fpRows.find(x=>x.id===id);if(!c)return;
 // Quem só vê abre o mesmo formulário para LER ("Ver caso"): campos travados, sem Salvar nem Remover.
 const le=!fxPodeAgir();
 // Sem as opções o formulário ainda funciona (as listas ficam só com o que o caso já tem).
 if(!fpOpcoes){try{fpOpcoes=await fxApi('/api/logistica/opcoes');}catch(_){fpOpcoes=null;}}
 if(!fpRows.some(x=>x.id===id))return;
 const op=fpOpcoes||{},ordem=Array.isArray(op.field_order)?op.field_order:[],meli=c.meli_status||{},temVolta=!!(c.volta_rastreio||c.volta_localizacao);
 const campo=(nome,rotulo,valor,extra='')=>`<label class="fp-janela-campo"><span>${esc(rotulo)}</span><input data-fp-ed="${nome}" value="${esc(valor||'')}" ${extra}></label>`;
 const lista=f=>{const ops=[...(op.field_options?.[f]||[])],v=meli[f]||'';if(v&&!ops.includes(v))ops.push(v);return `<label class="fp-janela-campo"><span>${esc(op.field_labels?.[f]||f)}</span><select data-fp-ed-status="${esc(f)}"><option value="">—</option>${ops.map(o=>`<option value="${esc(o)}" ${o===v?'selected':''}>${esc(o)}</option>`).join('')}</select></label>`;};
 const volta=temVolta?`<div class="fp-janela-aviso${c.volta_grave?' is-grave':''}" data-fp-ed-volta><strong>Devolução (pacote de volta)</strong><div>${esc(c.volta_localizacao||'sem movimentação ainda')}</div><small>${c.volta_rastreio?`Código da volta: ${esc(c.volta_rastreio)}`:''}${c.volta_localizacao_em?`${c.volta_rastreio?' · ':''}último evento em ${esc(fxDataHora(c.volta_localizacao_em))}`:''}</small>${c.volta_grave?'<small class="fx-vermelho-texto">Ocorrência grave: o produto pode estar perdido — veja a devolução na plataforma.</small>':''}</div>`:'';
 const d=openProductDialog('fp-editar',`${le?'Ver':'Editar'} caso · ${fpNumeroHtml(c)}`,`<div class="fp-janela fp-janela-larga" data-fp-ed-caixa><div class="fp-janela-grade">${campo('data','Data',c.data,'type="date"')}${campo('pedido_marketplace','Pedido na plataforma',c.pedido_marketplace)}${campo('plataforma','Plataforma',c.plataforma,'placeholder="ex: Mercado Livre"')}${campo('conta','Conta',c.conta)}${campo('rastreio',temVolta?'Rastreio (ida)':'Rastreio',c.rastreio,'placeholder="número de rastreio"')}${campo('localizacao',temVolta?'Localização (ida)':'Localização',c.localizacao,'placeholder="ex: em trânsito"')}${campo('chamado','Chamado',c.chamado,'placeholder="nº / referência do chamado"')}</div>${volta}`
  +(ordem.length?`<fieldset class="fp-janela-bloco"><legend>Status na plataforma</legend><div class="fp-janela-grade">${ordem.map(lista).join('')}</div></fieldset>`:'')
  +`<fieldset class="fp-janela-bloco"><legend>Situação</legend><div class="fp-candidatos" data-fp-ed-candidatos></div><label class="fp-janela-campo"><span>Situação (final)</span><input data-fp-ed="status_bling" list="fp-ed-situacoes" value="${esc(c.status_bling||'')}" placeholder="clique num candidato ou digite"><datalist id="fp-ed-situacoes">${(op.status_bling_options||[]).map(s=>`<option value="${esc(s)}"></option>`).join('')}</datalist></label></fieldset>`
  +`<label class="fp-janela-campo"><span>Observação</span><textarea data-fp-ed="observacao" rows="2">${esc(c.observacao||'')}</textarea></label><p class="lst-erro" role="alert" data-fp-ed-erro hidden></p>`
  +(le?FP_JANELA_FECHAR:'<div class="form-footer"><button type="button" class="secondary fp-remover" data-fp-ed-remover>Remover</button><button type="button" class="secondary" data-fp-janela-fechar>Cancelar</button><button type="button" data-fp-ed-salvar>Salvar</button></div>')+'</div>');
 d.setAttribute('aria-label',`${le?'Ver':'Editar'} caso · ${fpNumero(c)}`);
 const q=s=>d.querySelector(s),todos=s=>[...d.querySelectorAll(s)],situacao=q('[data-fp-ed="status_bling"]'),erro=q('[data-fp-ed-erro]'),salvar=q('[data-fp-ed-salvar]');
 const lerStatus=()=>{const m={};for(const s of todos('[data-fp-ed-status]')){const v=s.value.trim();if(v)m[s.dataset.fpEdStatus]=v;}return m;};
 let candidatos=[],seq=0,relogio=null,ocupado=false;
 const pintarCandidatos=()=>{q('[data-fp-ed-candidatos]').innerHTML=candidatos.length?candidatos.map(k=>`<button type="button" class="fp-candidato${situacao.value===k.status_bling?' is-on':''}" data-fp-ed-candidato="${esc(k.status_bling)}" ${le?'disabled':''}>${esc(k.status_bling)} <span class="fx-cinza-texto">(${qty(k.matches)})</span></button>`).join(''):`<span class="fx-nota">${ordem.length?'preencha o status na plataforma acima para ver os candidatos':'sem sugestão para este caso'}</span>`;};
 const sugerir=async()=>{
  const m=lerStatus(),meu=++seq;
  if(!Object.keys(m).length){candidatos=[];pintarCandidatos();return;}
  try{const r=await fxApi('/api/logistica/sugestao',{method:'POST',body:{meli_status:m}});if(meu===seq)candidatos=Array.isArray(r?.candidatos)?r.candidatos:[];}catch(_){if(meu===seq)candidatos=[];}
  if(meu===seq&&d.isConnected)pintarCandidatos();
 };
 const travar=v=>{ocupado=v;d.dataset.busy=v?'1':'';salvar.textContent=v?'salvando…':'Salvar';for(const el of todos('button,input,select,textarea'))el.disabled=v;};
 if(le)for(const el of todos('input,select,textarea'))el.disabled=true;
 const falhou=e=>{erro.textContent=fpErroDe(e);erro.hidden=false;};
 const texto=k=>{const v=q(`[data-fp-ed="${k}"]`).value.trim();return v||null;};
 d.addEventListener('change',e=>{if(e.target.matches?.('[data-fp-ed-status]')){if(relogio)clearTimeout(relogio);relogio=setTimeout(sugerir,250);}});
 situacao.addEventListener('input',pintarCandidatos);
 d.addEventListener('click',async e=>{
  if(e.target.closest('[data-fp-janela-fechar]')){fpFecharJanela(d);return;}
  if(le)return;
  const cand=e.target.closest('[data-fp-ed-candidato]');if(cand){situacao.value=cand.dataset.fpEdCandidato;pintarCandidatos();return;}
  if(e.target.closest('[data-fp-ed-salvar]')){
   if(ocupado)return;
   const corpo={data:q('[data-fp-ed="data"]').value||null,pedido_marketplace:texto('pedido_marketplace'),plataforma:texto('plataforma'),conta:texto('conta'),meli_status:lerStatus(),rastreio:texto('rastreio'),localizacao:texto('localizacao'),status_bling:texto('status_bling'),chamado:texto('chamado'),observacao:texto('observacao')};
   erro.hidden=true;travar(true);
   try{await fxApi(`/api/logistica/${encodeURIComponent(id)}`,{method:'PATCH',body:corpo});travar(false);fpFecharJanela(d);fxAviso('Caso salvo',fpNumero(c));fpCarregarTudo();}
   catch(err){travar(false);falhou(err);}
   return;
  }
  if(e.target.closest('[data-fp-ed-remover]')){
   if(ocupado||!await fxConfirmar('Remover este caso?',[`O pedido ${fpNumero(c)} sai do painel da Logística e desta lista.`],'Remover'))return;
   erro.hidden=true;travar(true);
   try{await fxApi(`/api/logistica/${encodeURIComponent(id)}`,{method:'DELETE'});travar(false);fpFecharJanela(d);if(fpRaio===id)fpRaio='';fxAviso('Caso removido',fpNumero(c));fpCarregarTudo();}
   catch(err){travar(false);falhou(err);}
  }
 });
 pintarCandidatos();sugerir();
}

document.addEventListener('click',e=>{
 if(!flexOnTab()||flexSubDe()!=='pedidos')return;
 const de=(attr,fn)=>{const b=e.target.closest(`[${attr}]`);if(!b)return false;if(!b.disabled)fn(b.getAttribute(attr));return true;};
 if(e.target.closest('[data-fp-motor]')){if(!e.target.closest('[data-fp-motor]').disabled)fpMotorRodar();return;}
 if(e.target.closest('[data-fp-tracken-todos]')){if(!fpTkLendo)fpTkConsultar();return;}
 if(e.target.closest('[data-fp-excel]')){if(!e.target.closest('[data-fp-excel]').disabled)fpBaixarExcel();return;}
 if(de('data-fp-tracken-um',id=>fpTkConsultar([id])))return;
 if(de('data-fp-nao-entregue',fpAbrirNaoEntregue))return;
 if(de('data-fp-aplicar-situacao',fpAplicarSituacao))return;
 if(de('data-fp-aplicar-mensagem',fpAplicarMensagem))return;
 if(de('data-fp-threema',fpAvisarThreema))return;
 if(de('data-fp-chamado-ml',fpEnviarChamadoMl))return;
 if(de('data-fp-localizacao',fpAtualizarLocalizacao))return;
 de('data-fp-editar',fpAbrirEditar);
});
