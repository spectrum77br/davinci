'use strict';
// Pedidos › a ampulheta e o caminhão ao lado do número do pedido (11/12/2026, Eduardo).
// Pedido do dono: "em controle de estoque tinha previsão em que o pessoal tinha a prévia do que era para enviar
// no dia (...) poderíamos colocar também, igual em pedidos de vendas do Bling, onde aparece a ampulheta, para
// quando está em previsão, o famoso buffering, e a previsão dos que é para liberar no dia de hoje que fica
// liberado".
//   AMPULHETA âmbar  = "Em previsão": o Mercado Livre ainda segura a etiqueta do pedido.
//   CAMINHÃO verde   = "Liberado para enviar": a plataforma já liberou.
// Quem decide é o DaVinci (apps/api/app/services/pedido_previsao.py, a regra inteira está lá): uma leitura
//   GET /api/pedidos-venda/previsao → {grupos:[{chave:'liberado',pedidos,numeros},{chave:'previsao',…}],
//                                      itens:{numero:{grupo,prazo}}, sem_icone, lido_em}
// já na cerca da pessoa, que serve para as três coisas da tela, de modo que os números sempre batem entre si:
//   1. o ícone ao lado do número do pedido, logo depois do botão de copiar (pvPrevIcone, chamado por pvRow), só para
//      pedido Em aberto com dado. Depois do copiar, e não entre ele e o número, porque o main (M-785, 11/12) deixa o
//      copiar colado no número e um embaixo do outro em todas as linhas: assim os ícones também ficam em fila;
//   2. os dois botões de ligar/desligar da barra, "Liberados (N)" e "Em previsão (N)" (pvPrevBotoes, chamado por
//      pvBar), com a contagem do servidor;
//   3. o filtro: com um botão ligado a lista leva os números do grupo no campo `numeros` (o que o ERP já aceita)
//      e a situação Em aberto (pvPrevNoCorpo, chamado por pvBody). Plataforma, Contas, Equipes, Data e os filtros
//      do Layout continuam valendo junto; a Situação marcada no menu não conta enquanto o botão estiver ligado, e
//      mexer nela desliga o botão (como o filtro Logística). A Data no "Dia do envio" (com De ou Até) mostra só pedidos
//      que já saíram, e os dos dois botões são Em aberto (ainda não saíram): juntos, a lista viria sempre vazia sem
//      dizer por quê. Então, enquanto a Data estiver no dia do envio, os dois botões ficam apagados (a dica diz por
//      quê, com o número) e o que estava ligado desliga; a Data no dia da compra, ou limpa, devolve os botões.
// Vale para o administrador, para quem consulta e para o armazém travado (os botões ficam na barra, fora do Layout).
// O ícone é o "Horário de corte" em forma de desenho: se o grupo da pessoa fechou essa coluna (Cadastros ›
// Usuários grupos), nada é lido nem desenhado (e o servidor também responde sem grupo nenhum).
// Se a rota falhar ou não existir (a API de antes), a tela fica como sempre foi: sem ícone, sem botão, sem aviso.
// Só com um botão LIGADO a falha aparece ("Tentar de novo"): nunca a lista inteira no lugar da filtrada.
// ABA PARADA: a leitura envelhece. Passados PV_PREV_VELHA_MS desde que chegou, ou virado o dia em Brasília, os
// ícones e os números somem até a próxima leitura (a ampulheta de ontem pode ser o caminhão de hoje). A tela lê de
// novo a cada desenho com a leitura de mais de PV_PREV_RELER_MS, a cada leitura do estado, no Atualizar, de 30 em
// 30 s com a aba à vista e quando a pessoa volta para a aba (visibilitychange).
// Este arquivo é carregado depois do pedidos2.js (index.html); lá ficam só os ganchos de uma linha, todos com
// `typeof … === 'function'`: sem este arquivo a tela segue igual.
const PV_PREV_ROTA='/api/pedidos-venda/previsao';
const PV_PREV_GRUPOS=[['liberado','Liberados'],['previsao','Em previsão']];
const PV_PREV_COLUNA='corte';
const PV_PREV_RELER_MS=60000,PV_PREV_VELHA_MS=180000;
const PV_PREV_ERRO='Não foi possível ler a previsão de envio agora.';
const PV_PREV_DICAS={
 liberado:'Pedidos Em aberto que a plataforma já liberou para enviar (o caminhão verde). Clique para ver só eles; clique de novo para voltar.',
 previsao:'Pedidos Em aberto que o Mercado Livre ainda segura: a etiqueta ainda não saiu (a ampulheta). Clique para ver só eles; clique de novo para voltar.'};
const PV_PREV_LIGADO=' Ligado: a lista mostra só os Em aberto deste grupo, junto com os outros filtros; mexer na Situação desliga.';
const PV_PREV_COM_ENVIO=' Apagado agora: a Data está no Dia do envio, que mostra só os pedidos que já saíram, e estes ainda estão Em aberto. Para usar, volte a Data para Dia da compra ou limpe a Data.';
// A Data está no "Dia do envio" com um período (pedidos2.js: pvPorEnvio)? Aí os botões não filtram.
const pvPrevComEnvio=()=>typeof pvPorEnvio==='function'&&pvPorEnvio();
const pvPrevSvg=paths=>`<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
const PV_PREV_ICONES={
 previsao:pvPrevSvg('<path d="M5 22h14"/><path d="M5 2h14"/><path d="M17 22v-4.172a2 2 0 0 0-.586-1.414L12 12l-4.414 4.414A2 2 0 0 0 7 17.828V22"/><path d="M7 2v4.172a2 2 0 0 0 .586 1.414L12 12l4.414-4.414A2 2 0 0 0 17 6.172V2"/>'),
 liberado:pvPrevSvg('<path d="M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2"/><path d="M15 18H9"/><path d="M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.624l-3.48-4.35A1 1 0 0 0 17.52 8H14"/><circle cx="17" cy="18" r="2"/><circle cx="7" cy="18" r="2"/>')};
// state: '' (nunca lida) | 'ok' | 'erro'. `de` = o estado (stateAt) da última leitura pedida; `pedidaEm` = quando
// ela foi pedida; `lidoEm` = a hora do servidor (lido_em) e `recebidaEm` = a hora deste navegador quando chegou.
let pvPrev={de:null,state:'',grupos:new Map(),itens:new Map(),semIcone:0,lidoEm:0,recebidaEm:0,pedidaEm:0,seq:0,lendo:false};
// O botão ligado: '' | 'liberado' | 'previsao'. Como os outros filtros, não fica guardado: zera ao recarregar.
let pvPrevFiltro='';
// O grupo da pessoa fechou o "Horário de corte": nem a rota é chamada.
const pvPrevFechada=()=>pvConsulta()&&pvDoGrupo().ocultas.has(PV_PREV_COLUNA);
const PV_PREV_DIA=new Intl.DateTimeFormat('pt-BR',{timeZone:'America/Sao_Paulo',day:'2-digit',month:'2-digit',year:'numeric'});
// A leitura envelheceu? O tempo passado é medido só no relógio deste navegador (da chegada até agora), e o dia é
// contado a partir da hora do SERVIDOR: um computador com o relógio errado não esconde nem segura nada à toa.
function pvPrevVelha(){
 if(pvPrev.state!=='ok')return false;
 const passou=Date.now()-pvPrev.recebidaEm;
 if(passou<0||passou>PV_PREV_VELHA_MS)return true;
 return PV_PREV_DIA.format(new Date(pvPrev.lidoEm))!==PV_PREV_DIA.format(new Date(pvPrev.lidoEm+passou));
}
// Dá para mostrar ícone e número agora?
const pvPrevVale=()=>pvPrev.state==='ok'&&!pvPrevFechada()&&!pvPrevVelha();
function pvPrevLer(d){
 if(!d||!Array.isArray(d.grupos)||!d.itens||typeof d.itens!=='object')throw new Error('formato');
 const lidoEm=Date.parse(d.lido_em);if(Number.isNaN(lidoEm))throw new Error('formato');
 const chaves=new Set(PV_PREV_GRUPOS.map(([k])=>k));
 const grupos=new Map(d.grupos.filter(g=>g&&chaves.has(g.chave)&&Array.isArray(g.numeros)).map(g=>[g.chave,{pedidos:Number(g.pedidos)||0,numeros:g.numeros.map(String)}]));
 const itens=new Map(Object.entries(d.itens).filter(([,i])=>i&&grupos.has(i.grupo)&&typeof i.prazo==='string').map(([n,i])=>[String(n),{grupo:i.grupo,prazo:i.prazo}]));
 return {grupos,itens,semIcone:Number(d.sem_icone)||0,lidoEm};
}
// O que a tela mostra da leitura, e o que estava desenhado da última vez (a barra é desenhada a cada desenho da
// lista): quando a leitura chega, a tela só é redesenhada se isso mudou.
let pvPrevDesenhado='';
const pvPrevRetrato=()=>pvPrevVale()?JSON.stringify([[...pvPrev.grupos].map(([k,g])=>[k,g.pedidos,g.numeros]),[...pvPrev.itens],pvPrev.semIcone]):pvPrev.state;
function pvPrevEnsure({force=false}={}){
 if(pvPrevFechada())return;
 const agora=Date.now();
 if(!force){
  // A leitura pedida ANTES do primeiro estado (a tela abre sem esperar por ele) vale para esse estado.
  if(pvPrev.de===null&&stateAt&&pvPrev.pedidaEm&&pvPrev.state!=='erro')pvPrev.de=stateAt;
  // Lê de novo: na 1ª vez, quando o estado foi relido (o Atualizar e o de cada minuto), e com a leitura pedida
  // há mais de um minuto (a tela de quem consulta não tem estado; lá o Atualizar e o minuto zeram `pedidaEm`).
  const recente=pvPrev.pedidaEm&&agora>=pvPrev.pedidaEm&&agora-pvPrev.pedidaEm<PV_PREV_RELER_MS;
  if(pvPrev.de===stateAt&&(pvPrev.lendo||recente))return;
 }
 const seq=++pvPrev.seq;
 pvPrev.de=stateAt;pvPrev.pedidaEm=agora;pvPrev.lendo=true;
 fetch(PV_PREV_ROTA,{credentials:'same-origin',cache:'no-store',headers:{Accept:'application/json'}})
  .then(r=>r.ok?r.json():Promise.reject(new Error(String(r.status))))
  .then(d=>{if(seq===pvPrev.seq)pvPrev={...pvPrev,...pvPrevLer(d),state:'ok',recebidaEm:Date.now(),lendo:false};})
  .catch(()=>{if(seq===pvPrev.seq)pvPrev={...pvPrev,state:'erro',grupos:new Map(),itens:new Map(),semIcone:0,lendo:false};})
  .finally(()=>{if(seq===pvPrev.seq)pvPrevChegou(pvPrevRetrato()!==pvPrevDesenhado);});
}
// A leitura chegou: a lista que esperava por ela (um botão ligado) sai, e a tela mostra o que mudou.
function pvPrevChegou(mudou){
 if(!pvOnList())return;
 if(pvPrevFiltro)loadStoreSales();
 if(mudou||pvPrevFiltro)pvRender();
}
// O Atualizar e a releitura de cada minuto de quem consulta (pvConsultaReler): a próxima leitura é nova.
function pvPrevReler(){pvPrev.pedidaEm=0;}
// ─── 1. O ícone ao lado do número ────────────────────────────────────────────────────────────────
// O pedido entra pelo número do sistema; sem ele (a venda ainda sem pedido) ou sem dado, nada. E só na linha que
// a própria lista mostra como Em aberto: a situação do DaVinci pode estar atrasada em relação à do ERP, e um
// caminhão ao lado de "Em andamento" seria ícone errado.
function pvPrevDe(s){
 if(!s?.bling_number||!pvPrevVale())return null;
 if(s.bling_situation!==undefined&&s.bling_situation!==null&&Number(s.bling_situation)!==6)return null;
 return pvPrev.itens.get(String(s.bling_number))||null;
}
function pvPrevDica(i){
 const q=pvQuando(i.prazo);if(!q)return '';
 return i.grupo==='previsao'?`Em previsão: despachar até ${q.dia}`:`Liberado para enviar: despachar até ${q.dia} ${q.hora}`;
}
function pvPrevIcone(s){
 const i=pvPrevDe(s),dica=i?pvPrevDica(i):'';if(!dica)return '';
 return `<span class="pv-prev pv-prev-${i.grupo}" data-pv-prev="${i.grupo}" role="img" aria-label="${esc(dica)}" title="${esc(dica)}">${PV_PREV_ICONES[i.grupo]}</span>`;
}
// ─── 2. Os dois botões da barra ──────────────────────────────────────────────────────────────────
// Só com a leitura boa. O botão LIGADO aparece sempre (sem número enquanto a leitura não vale), para a pessoa
// poder desligar.
function pvPrevBotoes(){
 if(pvPrevFechada())return '';
 pvPrevEnsure();pvPrevDesenhado=pvPrevRetrato();
 const envio=pvPrevComEnvio(),vale=pvPrevVale(),fora=vale&&pvPrev.semIcone>0?` Fora dos dois números: ${pvPrev.semIcone===1?'1 pedido Em aberto':`${qty(pvPrev.semIcone)} pedidos Em aberto`} sem ícone (sem prazo da plataforma, como Magalu e Temu; prazo vencido há mais de 2 dias; ou Mercado Livre com o prazo em dia futuro e sem a agenda do envio).`:'';
 return PV_PREV_GRUPOS.map(([chave,nome])=>{
  const g=pvPrev.state==='ok'?pvPrev.grupos.get(chave):null,ligado=pvPrevFiltro===chave&&!envio;
  if(!g&&!ligado)return '';
  return `<button type="button" class="catalog-bar-button pv-prev-botao${ligado?' is-filtered':''}" data-pv-prev-filtro="${chave}" aria-pressed="${ligado}"${envio?' disabled':''} title="${esc(PV_PREV_DICAS[chave]+(ligado?PV_PREV_LIGADO:'')+(envio?PV_PREV_COM_ENVIO:'')+fora)}"><span class="pv-prev pv-prev-${chave}" aria-hidden="true">${PV_PREV_ICONES[chave]}</span>${esc(nome)}${g&&vale?` (${qty(g.pedidos)})`:''}</button>`;
 }).join('');
}
// ─── 3. O filtro ─────────────────────────────────────────────────────────────────────────────────
// Antes de a lista ser pedida com um botão ligado: '' = pode pedir; 'espera' = a leitura está a caminho (ou
// envelheceu e foi pedida de novo); 'erro' = não deu para ler (a lista avisa, com "Tentar de novo").
function pvPrevEspera(){
 if(!pvPrevFiltro)return '';
 if(pvPrevFechada()||pvPrevComEnvio()){pvPrevSoltar();return '';}
 if(pvPrev.state==='ok'&&pvPrevVelha()&&!pvPrev.lendo)pvPrevEnsure({force:true});else pvPrevEnsure();
 if(pvPrev.lendo)return 'espera';
 if(pvPrev.state==='erro')return 'erro';
 return pvPrev.state==='ok'&&!pvPrevVelha()?'':'espera';
}
// No corpo da lista: só os pedidos do grupo ligado (cruzados com os números que a Logística, o Envio ou o Flex
// já puseram) e só os Em aberto. Grupo vazio ou leitura ruim = lista vazia, nunca a lista inteira. O
// `numeros_fora` do Envio "Agência" continua indo junto.
function pvPrevNoCorpo(b){
 if(pvPrevFiltro&&(pvPrevFechada()||pvPrevComEnvio()))pvPrevSoltar();
 if(!pvPrevFiltro)return b;
 const doGrupo=pvPrev.state==='ok'?pvPrev.grupos.get(pvPrevFiltro)?.numeros||[]:[];
 if(Array.isArray(b.numeros)){const so=new Set(doGrupo);b.numeros=b.numeros.filter(n=>so.has(n));}
 else b.numeros=[...doGrupo];
 b.situacoes=[6];
 return b;
}
function pvPrevAlternar(chave){
 if(!PV_PREV_GRUPOS.some(([k])=>k===chave)||pvPrevComEnvio()&&pvPrevFiltro!==chave)return;
 pvPrevFiltro=pvPrevFiltro===chave?'':chave;
 // Desligar com o aviso de erro da previsão na tela: o aviso sai junto.
 if(!pvPrevFiltro&&pvLoad.key==='previsao')pvLoad={...pvLoad,key:null,error:''};
 pvChanged();
}
// O foco fica no botão depois do desenho (a lista de pedidos2.js).
if(typeof PV_FOCUS_ATTRS!=='undefined'&&!PV_FOCUS_ATTRS.includes('data-pv-prev-filtro'))PV_FOCUS_ATTRS.push('data-pv-prev-filtro');
document.addEventListener('click',e=>{
 if(!pvOnList())return;
 const botao=e.target.closest?.('[data-pv-prev-filtro]');
 if(botao)pvPrevAlternar(botao.dataset.pvPrevFiltro);
});
// Com um botão ligado a lista mostra só Em aberto. Quem mexe no menu Situação quer a Situação que marcou: o botão
// desliga (como o filtro Logística). Na captura, antes de pedidos2.js montar o pedido da lista: uma leitura só.
function pvPrevSoltar(){if(pvPrevFiltro){pvPrevFiltro='';if(pvLoad.key==='previsao')pvLoad={...pvLoad,key:null,error:''};}}
document.addEventListener('change',e=>{if(pvOnList()&&e.target?.closest?.('[data-pv-option="situacao"]'))pvPrevSoltar();},true);
document.addEventListener('click',e=>{if(pvOnList()&&e.target?.closest?.('[data-pv-all="situacao"],[data-pv-none="situacao"]'))pvPrevSoltar();},true);
// ─── A aba parada ────────────────────────────────────────────────────────────────────────────────
// A leitura envelhecida some da tela na hora (sem esperar outro desenho) e é pedida de novo.
function pvPrevConferir(){
 if(!pvOnList()||document.hidden||pvPrevFechada())return;
 const velha=pvPrev.state==='ok'&&pvPrevVelha();
 if(velha&&!pvPrev.lendo)pvPrevEnsure({force:true});else pvPrevEnsure();
 if(velha){if(pvPrevFiltro)loadStoreSales();pvRender();}
}
setInterval(pvPrevConferir,30000);
document.addEventListener('visibilitychange',pvPrevConferir);
