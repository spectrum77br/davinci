'use strict';
// M-817 (12/12/2026, aprovado pelo dono com fotos): o filtro rápido "Corte ▾" da barra da Pedidos › Pedidos, no lugar
// dos botões "Liberados"/"Em previsão" de 11/12 (que saíram com a ampulheta e o caminhão). Fica depois de Situação/Envio
// e antes de Data, como os outros filtros da barra (Marcar todas · Limpar), e só para quem tem a coluna Corte aberta
// (pvColunaAberta: o grupo de Cadastros › Usuários grupos pode fechá-la). Não fica guardado: zera ao recarregar.
// Os dados vêm do DaVinci, já na cerca da pessoa (M-816, apps/api/app/services/pedido_cortes.py):
//   GET /api/pedidos-venda/cortes → {lido_em, hoje:'AAAA-MM-DD', dias:[{dia, pedidos, numeros}], sem_corte:{pedidos, numeros}}
// O Corte de cada pedido é o mesmo da coluna Corte (o "despachar até" da plataforma, contado no dia de Brasília); só
// entram os pedidos a enviar (Em aberto, Em digitação e Enviado Etiqueta). Só é lida quando a pessoa abre o menu ou com o
// filtro ligado (quem não usa o Corte não pede nada); aí, relida no Atualizar e a cada 60 s com a aba à vista
// (pvCorteConferir).
// O menu:
//   - "Tudo até o dia (inclui os atrasados)": um campo de data. Escolher a data marca todos os dias até ela, inclusive,
//     e os atrasados; o botão diz "Corte (até dd/mm)";
//   - "Ou por dia": "Atrasados (N)" (todos os dias antes de hoje juntos), "Hoje dd/mm (N)" (se houver), cada dia
//     seguinte como "Seg 14/12 (N)" e "Sem corte (N)". O botão diz "Corte (N)", com N caixinhas marcadas. Mexer numa
//     caixinha depois da data continua do que a data marcou.
//   Nada marcado = sem filtro.
// O filtro (pvCorteNoCorpo, chamado por pvBody): os números dos dias marcados vão no campo `numeros` da lista,
// cruzados com os que a Logística, o Envio ou o Flex já puseram; e a lista só traz os pedidos a enviar, JUNTO com a
// Situação marcada (os dois filtros somam, como os outros da barra: com a Situação de fábrica, Em aberto, só os Em
// aberto do dia). Nada casa = lista vazia, nunca a lista inteira. Leitura que falhou com o filtro ligado = aviso com
// "Tentar de novo". Com a Data no "Dia do envio" (pvPorEnvio: só pedidos que já saíram) o Corte fica apagado, com a
// dica do porquê, e o que estava marcado sai.
// Este arquivo é carregado depois do pedidos2.js (index.html); lá ficam só os ganchos, todos com
// `typeof … === 'function'`: sem este arquivo a barra fica sem o Corte e o resto segue igual.
const PV_CORTE_ROTA='/api/pedidos-venda/cortes';
const PV_CORTE_RELER_MS=60000,PV_CORTE_VELHA_MS=180000;
// A leitura que não volta em 20 s conta como falha (aviso com "Tentar de novo"), nunca uma lista esperando para sempre.
const PV_CORTE_LIMITE_MS=20000;
// As situações dos pedidos a enviar (a regra da rota): com o Corte ligado, a lista só traz estas.
const PV_CORTE_SITUACOES=[6,21,83965];
const PV_CORTE_ERRO='Não foi possível ler o Corte agora.';
const PV_CORTE_DICA='Pedidos a enviar (Em aberto, Em digitação e Enviado Etiqueta) pelo dia do Corte, o prazo de despacho da plataforma. Vale junto com a Situação e os outros filtros.';
const PV_CORTE_COM_ENVIO=' Apagado agora: a Data está no Dia do envio, que mostra só os pedidos que já saíram, e o Corte é dos que ainda não saíram. Para usar, volte a Data para Dia da compra ou limpe a Data.';
const PV_CORTE_NOTA='Só os pedidos a enviar (Em aberto, Em digitação e Enviado Etiqueta), junto com a Situação marcada e os outros filtros.';
const PV_CORTE_SEMANA=['Dom','Seg','Ter','Qua','Qui','Sex','Sáb'];
const PV_CORTE_DIA_RE=/^\d{4}-\d{2}-\d{2}$/;
// state: '' (nunca lida) | 'ok' | 'erro'. `pedidaEm` = quando a última leitura foi pedida (relógio deste navegador);
// `lidoEm` = a hora do servidor e `recebidaEm` = a deste navegador quando chegou.
let pvCorte={state:'',hoje:'',dias:[],semCorte:[],lidoEm:0,recebidaEm:0,pedidaEm:0,seq:0,lendo:false};
// O que está marcado: `pvCorteAte` (o campo de data, 'AAAA-MM-DD') OU `pvCorteMarcados` (as caixinhas: 'atrasados',
// 'sem' e o dia 'AAAA-MM-DD' de hoje em diante). Um ou outro.
let pvCorteAte='',pvCorteMarcados=new Set();
const pvCorteAberta=()=>pvColunaAberta('corte');
const pvCorteComEnvio=()=>typeof pvPorEnvio==='function'&&pvPorEnvio();
function pvCorteLigado(){return !!pvCorteAte||pvCorteMarcados.size>0;}
const PV_CORTE_DIA_BRT=new Intl.DateTimeFormat('en-CA',{timeZone:'America/Sao_Paulo',year:'numeric',month:'2-digit',day:'2-digit'});
const pvCorteDdMm=dia=>`${dia.slice(8,10)}/${dia.slice(5,7)}`;
const pvCorteSemana=dia=>PV_CORTE_SEMANA[new Date(`${dia}T12:00:00Z`).getUTCDay()];
// A leitura envelheceu? O tempo passado é medido no relógio deste navegador (da chegada até agora) e o dia, a partir
// da hora do SERVIDOR: um computador com o relógio errado não esconde nem segura nada à toa.
function pvCorteVelha(){
 if(pvCorte.state!=='ok')return false;
 const passou=Date.now()-pvCorte.recebidaEm;
 if(passou<0||passou>PV_CORTE_VELHA_MS)return true;
 return PV_CORTE_DIA_BRT.format(new Date(pvCorte.lidoEm+passou))!==pvCorte.hoje;
}
const pvCorteVale=()=>pvCorte.state==='ok'&&!pvCorteVelha();
function pvCorteLer(d){
 if(!d||!Array.isArray(d.dias)||!d.sem_corte||!Array.isArray(d.sem_corte.numeros)||!PV_CORTE_DIA_RE.test(String(d.hoje||'')))throw new Error('formato');
 const lidoEm=Date.parse(d.lido_em);if(Number.isNaN(lidoEm))throw new Error('formato');
 const dias=d.dias.filter(x=>x&&PV_CORTE_DIA_RE.test(String(x.dia||''))&&Array.isArray(x.numeros)).map(x=>({dia:String(x.dia),numeros:x.numeros.map(String)})).sort((a,b)=>a.dia<b.dia?-1:a.dia>b.dia?1:0);
 return {hoje:String(d.hoje),dias,semCorte:d.sem_corte.numeros.map(String),lidoEm};
}
// O dia marcado que passou (a aba ficou aberta na virada do dia) vira "Atrasados": os pedidos dele continuam lá.
function pvCorteArrumar(){
 if(pvCorte.state!=='ok')return;
 for(const k of [...pvCorteMarcados])if(PV_CORTE_DIA_RE.test(k)&&k<pvCorte.hoje){pvCorteMarcados.delete(k);pvCorteMarcados.add('atrasados');}
}
// O que a tela mostra da leitura: quando ela chega, a tela só é redesenhada se isso mudou.
let pvCorteDesenhado='';
const pvCorteRetrato=()=>pvCorteVale()?JSON.stringify([pvCorte.hoje,pvCorte.dias,pvCorte.semCorte]):pvCorte.state;
function pvCorteEnsure({force=false}={}){
 if(!pvCorteAberta())return;
 const agora=Date.now();
 if(!force&&(pvCorte.lendo||pvCorte.pedidaEm&&agora>=pvCorte.pedidaEm&&agora-pvCorte.pedidaEm<PV_CORTE_RELER_MS))return;
 const seq=++pvCorte.seq;
 pvCorte.pedidaEm=agora;pvCorte.lendo=true;
 const parar=typeof AbortController==='function'?new AbortController():null,limite=parar?setTimeout(()=>parar.abort(),PV_CORTE_LIMITE_MS):0;
 fetch(PV_CORTE_ROTA,{credentials:'same-origin',cache:'no-store',headers:{Accept:'application/json'},...(parar?{signal:parar.signal}:{})})
  .then(r=>r.ok?r.json():Promise.reject(new Error(String(r.status))))
  .then(d=>{if(seq===pvCorte.seq){pvCorte={...pvCorte,...pvCorteLer(d),state:'ok',recebidaEm:Date.now(),lendo:false};pvCorteArrumar();}})
  .catch(()=>{if(seq===pvCorte.seq)pvCorte={...pvCorte,state:'erro',hoje:'',dias:[],semCorte:[],lendo:false};})
  .finally(()=>{clearTimeout(limite);if(seq===pvCorte.seq)pvCorteChegou(pvCorteRetrato()!==pvCorteDesenhado);});
}
// A leitura chegou: a lista que esperava por ela (o filtro ligado) sai, e a tela mostra o que mudou.
function pvCorteChegou(mudou){
 if(!pvOnList())return;
 // A lista que esperava por esta leitura (esmaecida) é redesenhada também quando a leitura veio igual.
 const esperava=pvLoad.waiting;
 if(pvCorteLigado())loadStoreSales();
 if((mudou||esperava)&&(pvCorteLigado()||pvMenu==='corte'))pvRender();
}
// O Atualizar (e a releitura de cada minuto de quem consulta): a próxima leitura é nova, também com uma presa a caminho
// (a resposta dela, se ainda vier, é ignorada pelo `seq`).
function pvCorteReler(){pvCorte.pedidaEm=0;pvCorte.lendo=false;}
// ─── O menu da barra ─────────────────────────────────────────────────────────────────────────────
// [chave, texto] de cada caixinha, ou null sem a leitura boa.
// Um dia marcado que sumiu da leitura (os pedidos dele saíram) continua à vista, com (0), para a pessoa ver e desmarcar.
function pvCorteOpcoes(){
 if(!pvCorteVale())return null;
 const hoje=pvCorte.hoje,atrasados=pvCorte.dias.filter(x=>x.dia<hoje).reduce((n,x)=>n+x.numeros.length,0);
 const porDia=new Map(pvCorte.dias.filter(x=>x.dia>=hoje).map(x=>[x.dia,x.numeros.length]));
 if(!pvCorteAte)for(const k of pvCorteMarcados)if(PV_CORTE_DIA_RE.test(k)&&k>=hoje&&!porDia.has(k))porDia.set(k,0);
 return [['atrasados',`Atrasados (${qty(atrasados)})`],
  ...[...porDia].sort((a,b)=>a[0]<b[0]?-1:1).map(([dia,n])=>[dia,`${dia===hoje?'Hoje':pvCorteSemana(dia)} ${pvCorteDdMm(dia)} (${qty(n)})`]),
  ['sem',`Sem corte (${qty(pvCorte.semCorte.length)})`]];
}
// Marcada? Com a data: os atrasados e os dias até ela; sem a data, as caixinhas.
const pvCorteMarcada=k=>pvCorteAte?k==='atrasados'||PV_CORTE_DIA_RE.test(k)&&k<=pvCorteAte:pvCorteMarcados.has(k);
function pvCorteMenu(){
 if(!pvCorteAberta())return '';
 const open=pvMenu==='corte';
 if(open||pvCorteLigado())pvCorteEnsure();
 pvCorteDesenhado=pvCorteRetrato();
 const envio=pvCorteComEnvio(),on=pvCorteLigado()&&!envio;
 const nome=!on?'Corte':pvCorteAte?`Corte (até ${pvCorteDdMm(pvCorteAte)})`:`Corte (${pvCorteMarcados.size})`;
 let menu='';
 if(open&&!envio){
  const opcoes=pvCorteOpcoes();
  const caixas=opcoes?opcoes.map(([k,t])=>`<label><input type="checkbox" data-pv-corte-dia="${esc(k)}" ${pvCorteMarcada(k)?'checked':''}>${esc(t)}</label>`).join(''):`<p class="catalog-bar-note">${pvCorte.state==='erro'?'Não foi possível ler agora.':'Carregando…'}</p>`;
  menu=`<div class="catalog-bar-menu lst-menu pv-menu pv-menu-corte" data-pv-menu-box="corte" role="group" aria-label="Corte"><div class="catalog-bar-menu-head"><button type="button" data-pv-corte-todas>Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pv-corte-limpar>Limpar</button></div><div class="pv-menu-grupo">Tudo até o dia (inclui os atrasados)</div><label class="pv-data-linha pv-corte-ate"><span>Até</span><input type="date" data-pv-corte-ate value="${esc(pvCorteAte)}" aria-label="Tudo até o dia, com os atrasados"></label><div class="pv-menu-grupo">Ou por dia</div><div class="catalog-bar-options" data-pv-corte-dias>${caixas}</div><p class="catalog-bar-note pv-log-nota">${PV_CORTE_NOTA}</p></div>`;
 }
 return `<div class="catalog-bar-filter" data-pv-menu-wrap><button type="button" class="catalog-bar-button${on?' is-filtered':''}" data-pv-menu="corte" aria-haspopup="true" aria-expanded="${open&&!envio}"${envio?' disabled':''} title="${esc(PV_CORTE_DICA+(envio?PV_CORTE_COM_ENVIO:''))}">${esc(nome)}${catalogBarIcons.down}</button>${menu}</div>`;
}
// ─── O filtro ────────────────────────────────────────────────────────────────────────────────────
// Os números dos dias marcados (sem repetir), em ordem.
function pvCorteNumeros(){
 const hoje=pvCorte.hoje,out=[];
 for(const x of pvCorte.dias){
  const atrasado=x.dia<hoje;
  if(pvCorteAte?atrasado||x.dia<=pvCorteAte:pvCorteMarcados.has(atrasado?'atrasados':x.dia)||pvCorteMarcados.has(x.dia))out.push(...x.numeros);
 }
 if(!pvCorteAte&&pvCorteMarcados.has('sem'))out.push(...pvCorte.semCorte);
 return [...new Set(out)].sort();
}
// Antes de a lista ser pedida com o filtro ligado: '' = pode pedir; 'espera' = a leitura está a caminho (ou
// envelheceu e foi pedida de novo); 'erro' = não deu para ler (a lista avisa, com "Tentar de novo").
function pvCorteEspera(){
 if(!pvCorteLigado())return '';
 if(!pvCorteAberta()||pvCorteComEnvio()){pvCorteSoltar();return '';}
 if(pvCorte.state==='ok'&&pvCorteVelha()&&!pvCorte.lendo)pvCorteEnsure({force:true});else pvCorteEnsure();
 // A leitura em dia vale enquanto a de fundo (a de cada minuto, a do Atualizar) não chega: a lista não espera por ela;
 // se a nova mudar os números, pvCorteChegou pede a lista de novo.
 if(pvCorteVale())return '';
 if(pvCorte.lendo)return 'espera';
 return pvCorte.state==='erro'?'erro':'espera';
}
// No corpo da lista: só os pedidos dos dias marcados (cruzados com os números que a Logística, o Envio ou o Flex já
// puseram) e só os a enviar, junto com a Situação marcada. Leitura ruim ou nada em comum = lista vazia, nunca a lista
// inteira. O `numeros_fora` do Envio "Agência" continua indo junto.
function pvCorteNoCorpo(b){
 if(pvCorteLigado()&&(!pvCorteAberta()||pvCorteComEnvio()))pvCorteSoltar();
 if(!pvCorteLigado())return b;
 const doCorte=pvCorteVale()?pvCorteNumeros():[];
 if(Array.isArray(b.numeros)){const so=new Set(doCorte);b.numeros=b.numeros.filter(n=>so.has(n));}
 else b.numeros=doCorte;
 b.situacoes=Array.isArray(b.situacoes)?b.situacoes.filter(s=>PV_CORTE_SITUACOES.includes(Number(s))):[...PV_CORTE_SITUACOES];
 return b;
}
function pvCorteSoltar(){
 if(!pvCorteLigado())return;
 pvCorteAte='';pvCorteMarcados=new Set();
 if(pvLoad.key==='corte')pvLoad={...pvLoad,key:null,error:''};
}
// Desligar com o aviso de erro do Corte na tela: o aviso sai junto.
function pvCorteMudou(){
 if(!pvCorteLigado()&&pvLoad.key==='corte')pvLoad={...pvLoad,key:null,error:''};
 pvChanged();
}
// O foco fica no que a pessoa mexeu depois do desenho (a lista de pedidos2.js).
if(typeof PV_FOCUS_ATTRS!=='undefined')for(const a of ['data-pv-corte-dia','data-pv-corte-ate','data-pv-corte-todas','data-pv-corte-limpar'])if(!PV_FOCUS_ATTRS.includes(a))PV_FOCUS_ATTRS.push(a);
document.addEventListener('click',e=>{
 if(!pvOnList()||pvCorteComEnvio())return;
 if(e.target.closest?.('[data-pv-corte-todas]')){
  const opcoes=pvCorteOpcoes();if(!opcoes)return;
  pvCorteAte='';pvCorteMarcados=new Set(opcoes.map(([k])=>k));pvCorteMudou();return;
 }
 if(e.target.closest?.('[data-pv-corte-limpar]')){pvCorteAte='';pvCorteMarcados=new Set();pvCorteMudou();}
});
document.addEventListener('change',e=>{
 if(!pvOnList()||pvCorteComEnvio())return;
 const caixa=e.target.closest?.('[data-pv-corte-dia]');
 if(caixa){
  // Depois da data, a caixinha continua do que a data marcou (as que estão à vista).
  if(pvCorteAte){pvCorteMarcados=new Set((pvCorteOpcoes()||[]).map(([k])=>k).filter(pvCorteMarcada));pvCorteAte='';}
  const k=caixa.dataset.pvCorteDia;if(caixa.checked)pvCorteMarcados.add(k);else pvCorteMarcados.delete(k);
  pvCorteMudou();return;
 }
 const ate=e.target.closest?.('[data-pv-corte-ate]');
 if(ate){const v=String(ate.value||'');pvCorteAte=PV_CORTE_DIA_RE.test(v)?v:'';pvCorteMarcados=new Set();pvCorteMudou();}
});
// ─── A aba à vista ───────────────────────────────────────────────────────────────────────────────
// A cada 30 s (e quando a pessoa volta para a aba) a leitura de mais de um minuto é pedida de novo; a envelhecida
// some da tela na hora (sem esperar outro desenho).
function pvCorteConferir(){
 if(!pvOnList()||document.hidden||!pvCorteAberta()||!(pvCorteLigado()||pvMenu==='corte'))return;
 const velha=pvCorte.state==='ok'&&pvCorteVelha();
 if(velha&&!pvCorte.lendo)pvCorteEnsure({force:true});else pvCorteEnsure();
 if(velha&&(pvCorteLigado()||pvMenu==='corte')){if(pvCorteLigado())loadStoreSales();pvRender();}
}
setInterval(pvCorteConferir,30000);
document.addEventListener('visibilitychange',pvCorteConferir);
