'use strict';
// ─── Pedidos › subaba Logística (M-794) ──────────────────────────────────────────────────────────
// Pedido do dono em 11/12/2026 20:54 ("nova subaba Logística com as regras de status, no padrão da lista de Pedidos"):
// as regras da Logística › Status do DaVinci (apps/web/pages/logistica.vue, aba Status; rotas em routers/logistica.py)
// também aqui, entre o Gerente e a Manutenção (M-792). A lista vem inteira do DaVinci (GET /api/logistica/status; ~272
// regras); aqui ficam a busca, os filtros, o Layout, as páginas de 100 e a edição na própria célula. Desde a M-793 o
// DaVinci junta sozinho a regra gravada com a igual (o aviso vem em `avisos`) e recusa a que contradiz outra (409 com
// `detail.message`): depois de gravar, a lista é lida de novo (a regra pode ter sido juntada em outra ou sumido).
// Quem vê: o Pedidos inteiro, sempre; o Pedidos de consulta, quem tem a Logística "ver" nos grupos (nivel.js,
// erpPessoa.logistica); sem a Logística "editar" (erpPessoa.logisticaEdita), só leitura. Os atributos daqui são
// data-pl-*; nada do estado do Pedidos (pvMenu, pvPicks…).
const PL_ROTA='/api/logistica/status',PL_OPCOES='/api/logistica/opcoes',PL_PAGE=100;
const PL_VAZIO='Nenhuma regra com estes filtros.';
// As colunas, na ordem do dono; as 3 de mensagem não entram. `campo` é o da regra no DaVinci.
const plColunas=[['plataforma','Plataforma','plataforma'],['status_plataforma','Status plataforma','status_plataforma'],['situacao','Situação','status_atual'],['localizacao','Localização','localizacao_contem'],['nova','Nova situação','alterar_status_bling'],['monitorar','Monitorar','monitoramento'],['chamado','Chamado','abrir_chamado']].map(([key,label,campo])=>({key,label,campo}));
const PL_LARGURA={plataforma:150,status_plataforma:260,situacao:260,localizacao:200,nova:180,monitorar:96,chamado:96};
const PL_CAIXAS=new Set(['monitorar','chamado']);
// O nome do "vazio" de cada coluna (no filtro e na dica da célula).
const PL_SEM={plataforma:'Geral (sem plataforma)',status_plataforma:'Sem status plataforma',situacao:'Qualquer situação',localizacao:'Sem condição de Localização',nova:'Não altera a situação'};
// A mesma lista da Logística › Status (logistica.vue, STATUS_PLATAFORMA_*): as plataformas sem a Flex e, para quem vê o
// Flex, as duas do Flex. Um valor antigo fora da lista continua aparecendo.
const PL_PLATAFORMAS=['Mercado Livre','Shopee','Amazon','TikTok','Temu'],PL_PLATAFORMAS_FLEX=['Shopee Flex','Mercado Livre Flex'];
const PL_LOCALIZACAO_DICA='A regra só vale quando a Localização do pedido tem uma destas palavras (sem diferenciar maiúscula nem acento; separe por ";"). Vazio = sem condição.';

// ─── Estado ──────────────────────────────────────────────────────────────────────────────────────
let plEstado={estado:'',itens:[],erro:'',seq:0,opcoes:null};
let plMenu='',plOffset=0,plFrameLeft=0,plBusca='',plPicks=new Set(),plOcupados=new Set();
// A célula em edição: {id, coluna, valor (o que já foi digitado: um redesenho no meio não o perde), marcadas (a Situação)}.
let plEditando=null;
let plMarcados=Object.fromEntries(plColunas.map(c=>[c.key,new Set()]));
const plNaTela=()=>typeof pvNaTela==='function'&&pvNaTela()&&pvSubaba==='logistica';
// Com o /me lido (o ERP dentro do DaVinci): a Logística "editar" dos grupos (o administrador sempre; nivel.js). O ERP
// aberto sozinho não tem o /me: o DaVinci confere em cada gravação.
const plEdita=()=>erpPessoa?erpPessoa.logisticaEdita===true:true;
// "Shopee Flex" e "Mercado Livre Flex" para quem vê o Flex, como a Logística do DaVinci (o GET /api/flex/acesso responde
// 200). No Pedidos inteiro, o flexAcesso do flex-tab.js; na consulta (revisão da M-794), a mesma leitura feita aqui, só
// para quem edita a Logística (só a lista de Plataforma da gravação usa).
let plFlexConsulta=null;
const PL_MARCA_FLEX='X-DaVinci-Logistica-Plataformas';
const plNaConsulta=()=>typeof pvConsulta==='function'&&pvConsulta();
const plVeFlex=()=>plNaConsulta()?plFlexConsulta===true:typeof flexAcesso!=='undefined'&&flexAcesso.ok===true;
const plLista=v=>String(v||'').split(';').map(p=>p.trim()).filter(Boolean);
const plPlataforma=v=>{const p=String(v||'').trim();return [...PL_PLATAFORMAS,...PL_PLATAFORMAS_FLEX].find(o=>o.toLowerCase()===p.toLowerCase())||p;};
function plPlataformasPara(v){const base=plVeFlex()?[...PL_PLATAFORMAS,...PL_PLATAFORMAS_FLEX]:PL_PLATAFORMAS,p=plPlataforma(v);return p&&!base.includes(p)?[...base,p]:base;}
const plSituacoesBling=()=>Array.isArray(plEstado.opcoes?.status_bling_options)?plEstado.opcoes.status_bling_options:[];
// As situações da regra na grafia do catálogo do Bling (como a Logística › Status).
const plSituacoes=v=>plLista(v).map(p=>plSituacoesBling().find(b=>b.toLowerCase()===p.toLowerCase())||p);

// ─── Layout: colunas à vista, a ordem e os filtros da barra ──────────────────────────────────────
const PL_COLUNAS_KEY='erp.pedidos2.logistica.colunas',PL_FILTROS_KEY='erp.pedidos2.logistica.filtros';
const PL_FILTROS_FABRICA=['plataforma','status_plataforma'];
const PL_ORDEM={attr:'data-pl-ordem',colunas:['erp.pedidos2.logistica.colunas_ordem',()=>plColunas],desenhar:()=>plDesenhar()};
let plEscolha=null,plFiltrosLidos=null;
function plEscolhida(key){
 if(!plEscolha){plEscolha={};try{const s=JSON.parse(localStorage.getItem(PL_COLUNAS_KEY)||'{}');if(s&&typeof s==='object')for(const c of plColunas)if(typeof s[c.key]==='boolean')plEscolha[c.key]=s[c.key];}catch(_){}}
 return plEscolha[key]??true;
}
function plColunaMarca(keys,on){
 plEscolhida('');for(const k of keys)plEscolha[k]=on;
 try{localStorage.setItem(PL_COLUNAS_KEY,JSON.stringify(Object.fromEntries(plColunas.map(c=>[c.key,plEscolhida(c.key)]))));}catch(_){}
}
// As colunas com o filtro na barra ("Filtrar" no Layout); Plataforma e Status plataforma já vêm.
function plFiltros(){
 if(!plFiltrosLidos){
  let s=null;try{s=JSON.parse(localStorage.getItem(PL_FILTROS_KEY));}catch(_){}
  plFiltrosLidos=new Set(Array.isArray(s)?s.filter(k=>plColunas.some(c=>c.key===k)):PL_FILTROS_FABRICA);
 }
 return plFiltrosLidos;
}
function plFiltroNaBarra(key,on){
 const f=new Set(plFiltros());if(on)f.add(key);else{f.delete(key);plMarcados[key].clear();}
 plFiltrosLidos=f;try{localStorage.setItem(PL_FILTROS_KEY,JSON.stringify([...f]));}catch(_){}
}
const plVisiveis=()=>ordemLista(PL_ORDEM).filter(c=>plEscolhida(c.key));
const plLayoutMexido=()=>plColunas.some(c=>!plEscolhida(c.key));

// ─── Leitura e gravação ──────────────────────────────────────────────────────────────────────────
async function plPedir(method,url,body){
 let r;
 try{r=await fetch(url,{method,credentials:'same-origin',headers:{Accept:'application/json',...(body?{'Content-Type':'application/json'}:{})},...(body?{body:JSON.stringify(body)}:{})});}
 catch(_){throw new Error('Sem resposta do DaVinci. Tente de novo.');}
 let d=null;try{d=await r.json();}catch(_){}
 if(r.ok)return d||{};
 const detalhe=d&&typeof d.detail==='object'&&d.detail?d.detail:null;
 // M-793: o 409 da regra que contradiz outra traz o texto inteiro em detail.message.
 const texto=r.status===401?'Sua sessão terminou. Entre de novo no DaVinci.':r.status===403?(method==='GET'?'Sem a permissão Logística "ver" no DaVinci.':'Sem a permissão Logística "editar" no DaVinci.'):detalhe?.message||detalhe?.mensagem||davinciErrorText(d,r.status,false);
 throw Object.assign(new Error(texto),{detalhe,status:r.status});
}
function plEntrar(){plEstado={...plEstado,estado:''};plMenu='';plEditando=null;}
function plCarregar(forcar=false){
 if(!forcar&&plEstado.estado)return;
 const seq=plEstado.seq+1;plEstado={...plEstado,estado:'lendo',erro:'',seq};
 if(!plEstado.opcoes)plPedir('GET',PL_OPCOES).then(d=>{plEstado={...plEstado,opcoes:d};if(plNaTela())plDesenhar();}).catch(()=>{});
 if(!plNaConsulta()){if(typeof flexAcessoEnsure==='function')flexAcessoEnsure();}
 else if(plFlexConsulta===null&&plEdita()){
  plFlexConsulta=false;
  // A marca diz à cerca (nivel.js) que é a leitura desta lista: a leitura geral do Flex (flex-tab.js) continua barrada
  // na consulta, para o painel Envio e a Situação não acharem que a pessoa tem o Flex da lista de Pedidos.
  fetch('/api/flex/acesso',{credentials:'same-origin',headers:{Accept:'application/json',[PL_MARCA_FLEX]:'1'}}).then(r=>{plFlexConsulta=r.ok;if(r.ok&&plNaTela())plDesenhar();}).catch(()=>{});
 }
 plPedir('GET',PL_ROTA).then(d=>{
  if(seq!==plEstado.seq)return;
  plEstado={...plEstado,estado:'ok',itens:Array.isArray(d)?d:[]};
  const ids=new Set(plEstado.itens.map(i=>i.id));plPicks=new Set([...plPicks].filter(id=>ids.has(id)));
  if(plEditando&&!ids.has(plEditando.id))plEditando=null;
 }).catch(err=>{if(seq===plEstado.seq)plEstado={...plEstado,estado:'erro',erro:err?.message||'Não foi possível ler as regras agora.'};})
 .finally(()=>{if(seq===plEstado.seq&&plNaTela())plDesenhar();});
}
// O que a resposta da gravação disse (os avisos da M-793: "Situação X acrescentada na regra existente…").
const plAvisos=d=>(Array.isArray(d?.avisos)?d.avisos:[]).filter(Boolean).join(' ');
// Grava um campo da regra (a célula ou a caixinha) e lê a lista de novo; o 409 e o erro aparecem em vermelho.
// Com a regra ainda gravando, a próxima mudança dela espera e vai depois (revisão da M-794: a célula aberta e a caixinha
// da mesma linha no mesmo clique). `adiar`: o desenho espera o clique terminar (o clique que fechou a célula).
const plFila=new Map();
const plDesenharDepois=adiar=>{if(adiar)setTimeout(()=>{if(plNaTela())plDesenhar();},0);else plDesenhar();};
// A célula de uma regra que ainda grava abre quando a gravação termina (o clique não se perde).
let plAbrirDepois=null;
async function plGravar(id,corpo,adiar=false){
 if(plOcupados.has(id)){plFila.set(id,{...(plFila.get(id)||{}),...corpo});return;}
 plOcupados.add(id);plDesenharDepois(adiar);
 // A regra que ficou: a própria, ou a outra em que a M-793 juntou esta (`removidas` com o id desta).
 let ficou=id;
 try{
  const d=await plPedir('PATCH',`${PL_ROTA}/${encodeURIComponent(id)}`,corpo);const a=plAvisos(d);if(a)message(a);
  if(d?.id&&Array.isArray(d.removidas)&&d.removidas.map(String).includes(String(id)))ficou=String(d.id);
  // A regra gravada já aparece com o valor novo (revisão da M-794: sem isto, a célula voltava ao antigo até a
  // releitura chegar). Com junção (M-793: `removidas`), espera a releitura.
  if(d&&d.id===id&&!(Array.isArray(d.removidas)&&d.removidas.length)){const {avisos:_a,removidas:_r,...regra}=d;plEstado={...plEstado,itens:plEstado.itens.map(x=>x.id===id?{...x,...regra}:x)};}
 }
 catch(err){message(err?.message||'Não foi possível gravar agora.',true);}
 finally{
  plOcupados.delete(id);
  const depois=plFila.get(id);plFila.delete(id);
  if(depois){plGravar(ficou,depois);return;}
  const abrir=plAbrirDepois?.id===id?plAbrirDepois:null;if(abrir)plAbrirDepois=null;
  plCarregar(true);
  if(abrir&&ficou===id&&!plEditando&&plNaTela())plEditar(abrir.id,abrir.coluna);else plDesenhar();
 }
}

// ─── Busca, filtros e ordem ──────────────────────────────────────────────────────────────────────
// Os valores de cada coluna (a Situação e a Localização têm vários; vazio = '').
function plValores(i,k){
 if(k==='plataforma')return [plPlataforma(i.plataforma)];
 if(k==='status_plataforma')return [String(i.status_plataforma||'').trim()];
 if(k==='situacao'){const v=plSituacoes(i.status_atual);return v.length?v:[''];}
 if(k==='localizacao'){const v=plLista(i.localizacao_contem);return v.length?v:[''];}
 if(k==='nova')return [String(i.alterar_status_bling||'').trim()];
 return [(k==='monitorar'?i.monitoramento:i.abrir_chamado)===true?'sim':'nao'];
}
// A busca olha todas as colunas (colar o status copiado do pedido acha a regra).
const plTextoDe=i=>pvNorm(['plataforma','status_plataforma','situacao','localizacao','nova'].flatMap(k=>plValores(i,k)).filter(Boolean).join(' '));
function plPassa(i,fora=''){
 for(const k of plFiltros())if(k!==fora&&plMarcados[k].size&&!plValores(i,k).some(v=>plMarcados[k].has(v)))return false;
 const q=pvNorm(plBusca.trim());
 if(q){const t=plTextoDe(i);if(!q.split(/\s+/).every(p=>t.includes(p)))return false;}
 return true;
}
// Status plataforma A–Z, depois a Plataforma; a regra sem status por último.
const plOrdem=(a,b)=>(a.status_plataforma?0:1)-(b.status_plataforma?0:1)||pvAZ(a.status_plataforma||'',b.status_plataforma||'')||pvAZ(plPlataforma(a.plataforma),plPlataforma(b.plataforma));
const plFiltrados=()=>plEstado.itens.filter(i=>plPassa(i)).sort(plOrdem);
function plOpcoes(key){
 if(PL_CAIXAS.has(key))return [['sim','Ligado'],['nao','Desligado']];
 const vals=new Set(plEstado.itens.flatMap(i=>plValores(i,key)));
 return [...vals].sort((a,b)=>(a?0:1)-(b?0:1)||pvAZ(a,b)).map(v=>[v,v||PL_SEM[key]]);
}

// ─── Barra ───────────────────────────────────────────────────────────────────────────────────────
function plFiltro(c){
 const key=c.key,aberto=plMenu===key,marcadas=plMarcados[key],on=marcadas.size>0;
 let menu='';
 if(aberto){
  const corpo=plOpcoes(key).map(([v,t])=>`<label><input type="checkbox" data-pl-opcao="${key}" value="${esc(v)}" ${marcadas.has(v)?'checked':''}>${esc(t)}</label>`).join('');
  menu=`<div class="catalog-bar-menu lst-menu pv-menu" data-pl-menu-box="${key}" role="group" aria-label="${esc(c.label)}"><div class="catalog-bar-menu-head"><button type="button" data-pl-todas="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pl-nenhuma="${key}">Limpar</button></div><div class="catalog-bar-options">${corpo||'<p class="catalog-bar-note">Nenhuma regra.</p>'}</div></div>`;
 }
 return `<div class="catalog-bar-filter" data-pl-menu-wrap><button type="button" class="catalog-bar-button${on?' is-filtered':''}" data-pl-menu="${key}" aria-haspopup="true" aria-expanded="${aberto}">${esc(on?`${c.label} (${marcadas.size})`:c.label)}${catalogBarIcons.down}</button>${menu}</div>`;
}
function plLayoutMenu(){
 const aberto=plMenu==='layout';
 const linha=c=>{const on=plFiltros().has(c.key);return `<div class="p2-layout-row" data-pl-layout-linha="${c.key}">${ordemAlca(PL_ORDEM,c.key)}<label><input type="checkbox" data-pl-coluna="${c.key}" ${plEscolhida(c.key)?'checked':''}>${esc(c.label)}</label><button type="button" class="p2-layout-link${on?' is-on':''}" data-pl-filtrar="${c.key}" aria-pressed="${on}" aria-label="${on?'Filtro na barra':'Filtrar'}: ${esc(c.label)}" title="${on?'Tirar o filtro desta coluna da barra':'Pôr o filtro desta coluna na barra'}">${on?'Na barra':'Filtrar'}</button></div>`;};
 const menu=aberto?`<div class="catalog-bar-menu p2-layout-menu lst-menu pv-menu" data-pl-menu-box="layout" role="group" aria-label="Layout"><div class="catalog-bar-menu-head"><button type="button" data-pl-layout-todas>Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pl-layout-nenhuma>Limpar</button>${ordemOriginal(PL_ORDEM)}</div><div class="p2-layout-options">${ordemLista(PL_ORDEM).map(linha).join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-pl-menu-wrap><button type="button" class="catalog-bar-button${plLayoutMexido()?' is-filtered':''}" data-pl-menu="layout" aria-haspopup="true" aria-expanded="${aberto}" title="Escolher as colunas que a lista mostra e os filtros da barra">Layout${catalogBarIcons.down}</button>${menu}</div>`;
}
function plContagem(){
 if(plEstado.estado!=='ok'&&!plEstado.itens.length)return plEstado.estado==='erro'?plural(0,'regra','regras'):'Carregando…';
 const n=plPicks.size;
 return `${plural(plFiltrados().length,'regra','regras')} · ${plural(n,'selecionada','selecionadas')}${n?'<button type="button" data-pl-picks-limpar aria-label="Limpar seleção" title="Limpar seleção">×</button>':''}`;
}
function plBarra(){
 const filtros=ordemLista(PL_ORDEM).filter(c=>plFiltros().has(c.key)).map(plFiltro).join('');
 const n=plPicks.size,edita=plEdita();
 const excluir=edita&&n?`<button type="button" class="catalog-bar-button pl-excluir" data-pl-excluir title="Excluir as regras marcadas">${icon('trash')}Excluir (${qty(n)})</button>`:'';
 const incluir=edita?'<button type="button" class="catalog-bar-button catalog-bar-primary" data-pl-incluir title="Incluir uma regra de status">+ Incluir</button>':'';
 return `<form id="pl-bar" class="catalog-bar pv-bar pl-bar" role="search" data-pl-bar><label class="catalog-bar-search">${catalogBarIcons.search}<input name="query" data-pl-busca data-pl-focus="q" value="${esc(plBusca)}" maxlength="120" placeholder="Buscar status..." aria-label="Buscar regra de status" autocomplete="off"></label>${filtros}${plLayoutMenu()}${excluir}${incluir}<div class="catalog-bar-end"><span class="catalog-bar-count" data-pl-contagem>${plContagem()}</span></div></form>`;
}

// ─── Tabela ──────────────────────────────────────────────────────────────────────────────────────
const plEtiquetas=(lista,classe)=>`<span class="pl-etiquetas">${lista.map(v=>`<span class="pl-etiqueta ${classe}">${esc(v)}</span>`).join('')}</span>`;
// O editor da célula, como na Logística › Status: lista na Plataforma e na Nova situação, texto no Status plataforma e na
// Localização, as caixinhas das situações do Bling na Situação (com Gravar e Cancelar).
function plEditor(k,i){
 if(k==='plataforma'){const v=plPlataforma(i.plataforma);return `<select data-pl-editor="plataforma" aria-label="Plataforma"><option value="">Geral (todas)</option>${plPlataformasPara(i.plataforma).map(p=>`<option value="${esc(p)}" ${p===v?'selected':''}>${esc(p)}</option>`).join('')}</select>`;}
 if(k==='nova'){const v=String(i.alterar_status_bling||''),lista=plSituacoesBling(),todas=v&&!lista.includes(v)?[...lista,v]:lista;return `<select data-pl-editor="nova" aria-label="Nova situação"><option value="">— não altera —</option>${todas.map(o=>`<option value="${esc(o)}" ${o===v?'selected':''}>${esc(o)}</option>`).join('')}</select>`;}
 if(k==='situacao'){
  const marcadas=plEditando.marcadas,lista=[...new Set([...plSituacoesBling(),...marcadas])];
  const caixas=lista.length?lista.map(o=>`<label><input type="checkbox" data-pl-situacao="${esc(o)}" ${marcadas.has(o)?'checked':''}>${esc(o)}</label>`).join(''):'<p class="catalog-bar-note">Carregando as situações do pedido…</p>';
  return `<div class="pl-situacoes" data-pl-situacoes role="group" aria-label="Situação"><div class="pl-situacoes-lista">${caixas}</div><p class="pl-situacoes-nota">Nenhuma marcada = vale para qualquer situação.</p><div class="pl-situacoes-botoes"><button type="button" class="secondary" data-pl-situacao-cancelar>Cancelar</button><button type="button" data-pl-situacao-gravar>Gravar</button></div></div>`;
 }
 const v=plEditando.valor??(k==='status_plataforma'?i.status_plataforma:i.localizacao_contem);
 return `<input data-pl-editor="${k}" value="${esc(v||'')}" maxlength="500" autocomplete="off" aria-label="${k==='status_plataforma'?'Status plataforma':'Localização'}"${k==='localizacao'?' placeholder="ex.: apreendido; extraviado"':''}>`;
}
function plCelula(k,i){
 const ocupado=plOcupados.has(i.id),edita=plEdita()&&!ocupado;
 if(PL_CAIXAS.has(k)){
  const on=(k==='monitorar'?i.monitoramento:i.abrir_chamado)===true;
  return `<td class="pl-caixa"><input type="checkbox" data-pl-caixa="${k}" data-pl-id="${esc(i.id)}" ${on?'checked':''} ${edita?'':'disabled'} aria-label="${k==='monitorar'?'Monitorar':'Abrir chamado'}: ${esc(i.status_plataforma||'regra')}"></td>`;
 }
 const editando=plEditando&&plEditando.id===i.id&&plEditando.coluna===k;
 const abre=edita?` data-pl-editar="${k}" data-pl-id="${esc(i.id)}"`:'';
 if(editando)return `<td class="pl-editando">${plEditor(k,i)}</td>`;
 if(k==='situacao'){const v=plSituacoes(i.status_atual);return `<td${abre}${pvTip(v.length?'':PL_SEM.situacao)}>${v.length?plEtiquetas(v,'is-situacao'):pvDash}</td>`;}
 if(k==='localizacao'){const v=plLista(i.localizacao_contem);return `<td${abre}${pvTip(PL_LOCALIZACAO_DICA)}>${v.length?plEtiquetas(v,'is-localizacao'):pvDash}</td>`;}
 if(k==='nova'){const v=i.alterar_status_bling;return `<td${abre}${pvTip(v?'':PL_SEM.nova)}>${v?plEtiquetas([v],'is-nova'):pvDash}</td>`;}
 if(k==='plataforma'){const v=plPlataforma(i.plataforma);return `<td${abre}${pvTip(v?'':'Vale para todas as plataformas')}><span class="pv-linha">${esc(v||'Geral')}</span></td>`;}
 return `<td${abre}${pvTip(i.status_plataforma)}><span class="pv-linha">${esc(i.status_plataforma||pvDash)}</span></td>`;
}
function plLinha(i){
 return `<tr data-pl-linha="${esc(i.id)}"${plOcupados.has(i.id)?' class="is-gravando"':''}><td class="pv-pick"><input type="checkbox" data-pl-pick="${esc(i.id)}" ${plPicks.has(i.id)?'checked':''} aria-label="Marcar a regra ${esc(i.status_plataforma||'sem status')}"></td>${plVisiveis().map(c=>plCelula(c.key,i)).join('')}<td class="pv-resto" aria-hidden="true"></td></tr>`;
}
function plTabela(){
 const cols=plVisiveis(),lista=plFiltrados();
 if(plOffset>=lista.length)plOffset=Math.max(0,Math.floor((lista.length-1)/PL_PAGE)*PL_PAGE);
 const pagina=lista.slice(plOffset,plOffset+PL_PAGE),todos=pagina.length>0&&pagina.every(i=>plPicks.has(i.id));
 const head=`<th class="pv-pick"><input type="checkbox" data-pl-pick-todos ${todos?'checked':''} aria-label="Selecionar todas as regras desta página"></th>${cols.map(c=>`<th data-column="${c.key}"${ordemTh(PL_ORDEM,c.key)}>${esc(c.label)}</th>`).join('')}<th class="pv-resto" aria-hidden="true"></th>`;
 const vazio=plEstado.estado==='ok'||plEstado.itens.length?PL_VAZIO:plEstado.estado==='erro'?'':'Carregando as regras…';
 const corpo=pagina.length?pagina.map(plLinha).join(''):`<tr class="pv-vazio"><td colspan="${cols.length+2}">${esc(vazio)}</td></tr>`;
 const largura=34+cols.reduce((n,c)=>n+PL_LARGURA[c.key],0);
 return `<div class="p2-frame p2-list-frame pv-frame pl-frame" data-pl-frame><table class="p2-grid pv-grid pl-grid" data-pl-grid style="min-width:${largura}px;width:100%"><colgroup><col class="pv-col-pick">${cols.map(c=>`<col style="width:${PL_LARGURA[c.key]}px">`).join('')}<col class="pv-col-resto"></colgroup><thead><tr>${head}</tr></thead><tbody>${corpo}</tbody></table></div>`;
}
function plPaginador(){
 const total=plFiltrados().length,de=total?plOffset+1:0,ate=Math.min(plOffset+PL_PAGE,total);
 return `<div class="lst-pager pv-pager"><span>${qty(de)}–${qty(ate)} de ${qty(total)}</span><div><button type="button" class="lst-page" data-pl-pagina="-1" ${plOffset<=0?'disabled':''}>Anterior</button><button type="button" class="lst-page" data-pl-pagina="1" ${plOffset+PL_PAGE>=total?'disabled':''}>Próxima</button></div></div>`;
}
function plPagina(){
 plCarregar();
 const erro=plEstado.estado==='erro'?`<p class="lst-erro" role="alert">${esc(plEstado.erro)} <button type="button" class="lst-link" data-pl-reler>Tentar de novo</button></p>`:'';
 const consulta=pvConsulta();
 return `<section class="native-list pv-list pv-logistica${consulta?' pv-consulta':''}${plEstado.estado==='lendo'&&plEstado.itens.length?' is-loading':''}" data-pv-logistica>${!consulta&&pvOwnTab()?salesTabs():''}${pvSubabas()}${plBarra()}${erro}<div class="pv-split"><div class="pv-split-list">${plTabela()}${plPaginador()}</div></div></section>`;
}

// ─── Desenho ─────────────────────────────────────────────────────────────────────────────────────
const PL_FOCO_ATTRS=['data-pl-focus','data-pl-opcao','data-pl-coluna','data-pl-filtrar','data-pl-todas','data-pl-nenhuma','data-pl-menu','data-pl-pagina','data-pl-pick','data-pl-pick-todos','data-pl-layout-todas','data-pl-layout-nenhuma','data-pl-ordem-original','data-pl-incluir','data-pl-excluir','data-pl-caixa','data-pl-situacao'];
function plFocoDe(el){
 if(!el||el===document.body||!el.getAttribute||!el.closest?.('#content'))return '';
 const attr=PL_FOCO_ATTRS.find(a=>el.hasAttribute(a));if(!attr)return '';
 const extra=attr==='data-pl-opcao'?`[value="${pvSel(el.value)}"]`:attr==='data-pl-caixa'?`[data-pl-id="${pvSel(el.dataset.plId)}"]`:'';
 return `[${attr}="${pvSel(el.getAttribute(attr))}"]${extra}`;
}
function plDesenhar(foco){
 if(!plNaTela())return;
 const a=document.activeElement,seletor=foco||plFocoDe(a);let pos=null;
 if(!foco&&seletor&&a.dataset?.plFocus)try{pos=[a.selectionStart,a.selectionEnd];}catch(_){}
 const y=window.scrollY,rolagem=document.querySelector('[data-pl-menu-box="layout"]')?.scrollTop;
 pvRender();
 const box=document.querySelector('[data-pl-menu-box="layout"]');if(box&&rolagem)box.scrollTop=rolagem;
 if(window.scrollY!==y)try{window.scrollTo(0,y);}catch(_){}
 // A célula aberta para editar recebe o foco (o texto todo marcado).
 const ed=document.querySelector('[data-pl-editor]');
 if(ed&&!foco){ed.focus();try{if(plEditando?.valor===undefined)ed.select?.();else ed.setSelectionRange?.(ed.value.length,ed.value.length);}catch(_){}return;}
 if(!seletor)return;
 const el=document.querySelector(seletor);if(!el||el.disabled)return;
 el.focus();if(pos&&pos[0]!==null&&pos[0]!==undefined)try{el.setSelectionRange(pos[0],pos[1]);}catch(_){}
}
// Depois de cada desenho (pvAfterRender, com a subaba Logística aberta): a rolagem da moldura e o menu que passaria da
// janela volta para dentro.
function plDepois(){
 const frame=document.querySelector('[data-pl-frame]');if(frame&&plFrameLeft)frame.scrollLeft=plFrameLeft;
 const box=document.querySelector('[data-pl-menu-box]');
 if(box){box.style.transform='';const r=box.getBoundingClientRect(),w=document.documentElement.clientWidth;if(r.width&&w){let dx=0;if(r.right>w-8)dx=w-8-r.right;if(r.left+dx<8)dx=8-r.left;if(dx)box.style.transform=`translateX(${Math.round(dx)}px)`;}}
 plSituacoesNoLugar();
}
// O quadro da Situação (revisão da M-794): a moldura da tabela corta o que passa dela (overflow), então o quadro fica
// preso à JANELA (position:fixed), logo abaixo da célula — ou acima, quando embaixo não cabe (a última linha, a página
// com uma regra só) —, e sempre inteiro dentro da janela. Refeito a cada desenho e a cada rolagem.
function plSituacoesNoLugar(){
 const box=document.querySelector('[data-pl-situacoes]'),cel=box?.closest('td');if(!box||!cel)return;
 const c=cel.getBoundingClientRect(),bw=box.offsetWidth,bh=box.offsetHeight,W=document.documentElement.clientWidth,H=window.innerHeight;
 if(!bw||!bh||!W||!H)return;
 let top=c.bottom+2;if(top+bh>H-8)top=c.top-bh-2;top=Math.max(8,Math.min(top,H-8-bh));
 const left=Math.max(8,Math.min(c.left+c.width/2-bw/2,W-8-bw));
 Object.assign(box.style,{position:'fixed',top:`${Math.round(top)}px`,left:`${Math.round(left)}px`,marginLeft:'0',transform:''});
}
document.addEventListener('scroll',e=>{const t=e.target;if(t&&t.nodeType===1&&t.matches('[data-pl-frame]'))plFrameLeft=t.scrollLeft;if(document.querySelector('[data-pl-situacoes]'))plSituacoesNoLugar();},true);
window.addEventListener('resize',()=>{if(document.querySelector('[data-pl-situacoes]'))plSituacoesNoLugar();});

// ─── A edição da célula ──────────────────────────────────────────────────────────────────────────
function plEditar(id,coluna){
 const i=plEstado.itens.find(x=>x.id===id);if(!i||!plEdita())return;
 if(plOcupados.has(id)){plAbrirDepois={id,coluna};return;}
 plMenu='';plEditando={id,coluna,valor:undefined,marcadas:new Set(coluna==='situacao'?plSituacoes(i.status_atual):[])};
 plDesenhar();
}
function plCancelar(){if(!plEditando)return;const {id,coluna}=plEditando;plEditando=null;plDesenhar(`[data-pl-editar="${coluna}"][data-pl-id="${pvSel(id)}"]`);}
// Grava o que a célula aberta tem (nada mudou: só fecha). O valor vazio grava null (como a Logística › Status).
function plConfirmar(adiar=false){
 const e=plEditando;if(!e)return;
 const i=plEstado.itens.find(x=>x.id===e.id);plEditando=null;
 if(!i){plDesenharDepois(adiar);return;}
 const col=plColunas.find(c=>c.key===e.coluna);
 if(e.coluna==='situacao'){
  // Na ordem do catálogo do Bling (as fora dele, no fim), como a Logística › Status grava.
  const catalogo=plSituacoesBling(),nova=[...catalogo.filter(o=>e.marcadas.has(o)),...[...e.marcadas].filter(o=>!catalogo.includes(o))],antes=plSituacoes(i.status_atual);
  if(nova.length===antes.length&&nova.every(v=>antes.includes(v))){plDesenharDepois(adiar);return;}
  plGravar(i.id,{status_atual:nova},adiar);return;
 }
 const el=document.querySelector(`[data-pl-editor="${e.coluna}"]`);
 const v=String(el?.value??e.valor??'').trim(),antes=String((e.coluna==='plataforma'?plPlataforma(i.plataforma):i[col.campo])||'').trim();
 if(!el&&e.valor===undefined||v===antes){plDesenharDepois(adiar);return;}
 plGravar(i.id,{[col.campo]:v||null},adiar);
}

// ─── Janelas (Incluir e Excluir) ─────────────────────────────────────────────────────────────────
let plJanela=null;
function plJanelaAbrir(id,titulo,c){
 const d=openProductDialog(id,titulo,`<button type="button" class="pm-fin-x" data-pl-fechar aria-label="Fechar" title="Fechar">×</button><div class="pr-corpo pl-corpo" data-pl-corpo></div><p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer" data-pl-botoes></div>`);
 d.classList.add('pm-fin-dialog','pr-dialog','pl-dialog');d.tabIndex=-1;c.dialog=d;c.busy=false;plJanela=c;
 d.addEventListener('click',e=>{const t=e.target;if(c.busy)return;if(t.closest('[data-pl-fechar],[data-pl-cancelar]')){plJanelaFechar(c);return;}if(t.closest('[data-pl-ir]'))c.ir();});
 d.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();if(!c.busy)plJanelaFechar(c);}});
 d.addEventListener('cancel',e=>{e.preventDefault();if(!c.busy)plJanelaFechar(c);});
 plJanelaDesenhar(c);
 return d;
}
function plJanelaFechar(c){const d=c.dialog;if(plJanela===c)plJanela=null;if(d?.isConnected){actionKeysDrop(d.dataset.idemScope);d.remove();}}
function plJanelaErro(c,texto){const p=c.dialog.querySelector('.p2-dialog-error');if(!p)return;p.textContent=texto||'';p.hidden=!texto;}
function plJanelaDesenhar(c){
 const d=c.dialog;if(!d?.isConnected)return;
 if(c.desenhado!==true){d.querySelector('[data-pl-corpo]').innerHTML=c.corpo();c.desenhado=true;}
 d.querySelector('[data-pl-botoes]').innerHTML=c.botoes();d.querySelector('[data-pl-fechar]').disabled=c.busy;
 d.dataset.busy=c.busy?'1':'';
}
async function plJanelaEnviar(c,fazer){
 if(c.busy)return;
 c.busy=true;plJanelaErro(c,'');plJanelaDesenhar(c);
 try{await fazer();}
 catch(err){c.busy=false;if(c.dialog.isConnected){plJanelaErro(c,err?.message||'Não foi possível gravar agora.');plJanelaDesenhar(c);}else message(err?.message||'Não foi possível gravar agora.',true);return;}
 c.busy=false;if(c.dialog.isConnected)plJanelaDesenhar(c);
}
const plCampo=(rotulo,html,nota='')=>`<label class="pr-campo"><span>${rotulo}</span>${html}${nota?`<small>${esc(nota)}</small>`:''}</label>`;
// + Incluir: o formulário de regra nova da Logística › Status (sem as imagens), POST /api/logistica/status. A resposta
// pode ser a regra existente em que a nova foi juntada (M-793): a lista é lida de novo e o aviso aparece.
function plIncluirAbrir(){
 const situacoes=plSituacoesBling();
 const c={
  corpo(){return `${plCampo('Plataforma',`<select data-pl-novo="plataforma"><option value="">Geral (todas)</option>${plPlataformasPara('').map(p=>`<option value="${esc(p)}">${esc(p)}</option>`).join('')}</select>`)}${plCampo('Status plataforma *','<input data-pl-novo="status_plataforma" maxlength="500" autocomplete="off" placeholder="Cole o status copiado do pedido">')}<fieldset class="pr-bloco pl-novo-situacoes"><legend>Situação</legend>${situacoes.length?situacoes.map(o=>`<label><input type="checkbox" data-pl-novo-situacao value="${esc(o)}">${esc(o)}</label>`).join(''):'<p class="pr-nota">As situações do pedido ainda não chegaram.</p>'}<small>Nenhuma marcada = vale para qualquer situação.</small></fieldset>${plCampo('Localização','<input data-pl-novo="localizacao_contem" maxlength="500" autocomplete="off" placeholder="ex.: apreendido; extraviado">',PL_LOCALIZACAO_DICA)}${plCampo('Nova situação',`<select data-pl-novo="alterar_status_bling"><option value="">— não altera —</option>${situacoes.map(o=>`<option value="${esc(o)}">${esc(o)}</option>`).join('')}</select>`)}<div class="pl-novo-caixas"><label><input type="checkbox" data-pl-novo-caixa="monitoramento">Monitorar</label><label><input type="checkbox" data-pl-novo-caixa="abrir_chamado">Abrir chamado</label><label><input type="checkbox" data-pl-novo-caixa="abrir_reembolso">Abrir reembolso</label></div>${plCampo('Mensagem do chamado','<textarea data-pl-novo="mensagem_chamado" rows="2" maxlength="4000"></textarea>')}${plCampo('Mensagem no pedido','<textarea data-pl-novo="mensagem_bling" rows="2" maxlength="4000"></textarea>')}${plCampo('Mensagem Threema','<textarea data-pl-novo="mensagem_threema" rows="2" maxlength="4000"></textarea>')}`;},
  botoes(){return `<button type="button" class="secondary" data-pl-cancelar ${c.busy?'disabled':''}>Cancelar</button><button type="button" data-pl-ir ${c.busy?'disabled':''}>${c.busy?'Incluindo…':'Incluir'}</button>`;},
  ir(){
   const d=c.dialog,val=k=>String(d.querySelector(`[data-pl-novo="${k}"]`)?.value||'').trim();
   if(!val('status_plataforma')){plJanelaErro(c,'Digite o Status plataforma.');d.querySelector('[data-pl-novo="status_plataforma"]')?.focus();return;}
   const corpo={plataforma:val('plataforma')||null,status_plataforma:val('status_plataforma'),status_atual:[...d.querySelectorAll('[data-pl-novo-situacao]:checked')].map(x=>x.value),
    localizacao_contem:val('localizacao_contem')||null,alterar_status_bling:val('alterar_status_bling')||null,
    ...Object.fromEntries([...d.querySelectorAll('[data-pl-novo-caixa]')].map(x=>[x.dataset.plNovoCaixa,x.checked])),
    mensagem_chamado:val('mensagem_chamado')||null,mensagem_bling:val('mensagem_bling')||null,mensagem_threema:val('mensagem_threema')||null};
   plJanelaEnviar(c,async()=>{
    const r=await plPedir('POST',PL_ROTA,corpo);
    plJanelaFechar(c);message(plAvisos(r)||'Regra incluída.');plOffset=0;plCarregar(true);plDesenhar();
   });
  }};
 plJanelaAbrir('pl-incluir','Incluir regra de status',c);
 c.dialog.querySelector('[data-pl-novo="status_plataforma"]')?.focus();
}
// Excluir (N): as regras marcadas que a lista mostra, de uma vez (POST /api/logistica/status/excluir-varios, a mesma
// remoção da Logística › Status); a que não sai diz o motivo.
function plExcluirAbrir(){
 const marcadas=plEstado.itens.filter(i=>plPicks.has(i.id)&&plPassa(i)),ids=marcadas.map(i=>i.id);
 if(!ids.length){message('Marque as regras a excluir.',true);return;}
 const c={
  corpo(){return `<p class="pr-pergunta">Excluir ${plural(ids.length,'regra marcada','regras marcadas')}? ${ids.length===1?'Ela sai':'Elas saem'} da Logística › Status e ${ids.length===1?'deixa':'deixam'} de valer para os pedidos.</p><ul class="pl-excluir-lista">${marcadas.slice(0,8).map(i=>`<li>${esc([plPlataforma(i.plataforma)||'Geral',i.status_plataforma||pvDash].join(' · '))}</li>`).join('')}${marcadas.length>8?`<li>e mais ${qty(marcadas.length-8)}</li>`:''}</ul>`;},
  botoes(){return `<button type="button" class="secondary" data-pl-cancelar ${c.busy?'disabled':''}>Cancelar</button><button type="button" class="danger" data-pl-ir ${c.busy?'disabled':''}>${c.busy?'Excluindo…':'Excluir'}</button>`;},
  ir(){plJanelaEnviar(c,async()=>{
   const d=await plPedir('POST',`${PL_ROTA}/excluir-varios`,{ids});
   const fora=new Set((d.excluidos||[]).map(String)),recusados=Array.isArray(d.recusados)?d.recusados:[];
   for(const id of fora)plPicks.delete(id);
   plJanelaFechar(c);
   const motivos=[...new Set(recusados.map(r=>r.motivo).filter(Boolean))].join(' ');
   message(`${plural(fora.size,'regra excluída','regras excluídas')}${recusados.length?` · ${plural(recusados.length,'ficou','ficaram')}: ${motivos}`:''}`,recusados.length>0&&!fora.size);
   plCarregar(true);plDesenhar();
  });}};
 plJanelaAbrir('pl-excluir','Excluir regras de status',c);
}

// ─── Cliques, caixinhas e campos da subaba ───────────────────────────────────────────────────────
function plMudouFiltro(){plOffset=0;plDesenhar();}
document.addEventListener('submit',e=>{if(e.target?.matches?.('[data-pl-bar]'))e.preventDefault();});
document.addEventListener('click',e=>{
 if(!plNaTela())return;
 const t=e.target;
 if(t.closest('dialog'))return;
 // A Situação aberta: as caixinhas só marcam; Gravar grava; Cancelar (ou clicar fora) fecha sem gravar.
 if(plEditando?.coluna==='situacao'){
  if(t.closest('[data-pl-situacao-gravar]')){plConfirmar();return;}
  if(t.closest('[data-pl-situacao-cancelar]')||!t.closest('[data-pl-situacoes]')){plCancelar();if(!t.closest('[data-pl-editar],[data-pl-menu]'))return;}
  else return;
 }
 if(plEditando&&t.closest('[data-pl-editor]'))return;
 const fechou=!!plMenu&&!t.closest('[data-pl-menu-wrap]');
 if(fechou)plMenu='';
 const menu=t.closest('[data-pl-menu]');
 if(menu){const k=menu.dataset.plMenu;plMenu=plMenu===k?'':k;plDesenhar();return;}
 const todas=t.closest('[data-pl-todas]'),nenhuma=t.closest('[data-pl-nenhuma]');
 if(todas||nenhuma){const k=(todas||nenhuma).dataset[todas?'plTodas':'plNenhuma'];plMarcados[k].clear();if(todas)plOpcoes(k).forEach(([v])=>plMarcados[k].add(v));plMudouFiltro();return;}
 if(t.closest('[data-pl-layout-todas]')){plColunaMarca(plColunas.map(c=>c.key),true);plDesenhar('[data-pl-layout-todas]');return;}
 if(t.closest('[data-pl-layout-nenhuma]')){plColunaMarca(plColunas.map(c=>c.key),false);plDesenhar('[data-pl-layout-nenhuma]');return;}
 const filtrar=t.closest('[data-pl-filtrar]');
 if(filtrar){const k=filtrar.dataset.plFiltrar;plFiltroNaBarra(k,!plFiltros().has(k));plOffset=0;plDesenhar(`[data-pl-filtrar="${k}"]`);return;}
 const pagina=t.closest('[data-pl-pagina]');
 if(pagina&&!pagina.disabled){plOffset=Math.max(0,plOffset+Number(pagina.dataset.plPagina)*PL_PAGE);plDesenhar();return;}
 if(t.closest('[data-pl-picks-limpar]')){plPicks.clear();plDesenhar();return;}
 if(t.closest('[data-pl-reler]')){plCarregar(true);plDesenhar();return;}
 if(t.closest('[data-pl-incluir]')){if(fechou)plDesenhar();plIncluirAbrir();return;}
 if(t.closest('[data-pl-excluir]')){if(fechou)plDesenhar();plExcluirAbrir();return;}
 const editar=t.closest('[data-pl-editar]');
 if(editar){plEditar(editar.dataset.plId,editar.dataset.plEditar);return;}
 if(fechou)plDesenhar();
});
document.addEventListener('change',e=>{
 if(!plNaTela())return;
 const t=e.target;if(t.closest?.('dialog'))return;
 if(t.matches?.('[data-pl-opcao]')){const alvo=plMarcados[t.dataset.plOpcao];if(t.checked)alvo.add(t.value);else alvo.delete(t.value);plMudouFiltro();return;}
 if(t.matches?.('[data-pl-coluna]')){plColunaMarca([t.dataset.plColuna],t.checked);plDesenhar();return;}
 if(t.matches?.('[data-pl-pick]')){if(t.checked)plPicks.add(t.dataset.plPick);else plPicks.delete(t.dataset.plPick);plDesenhar();return;}
 if(t.matches?.('[data-pl-pick-todos]')){const pagina=plFiltrados().slice(plOffset,plOffset+PL_PAGE);for(const i of pagina){if(t.checked)plPicks.add(i.id);else plPicks.delete(i.id);}plDesenhar();return;}
 if(t.matches?.('[data-pl-situacao]')&&plEditando?.coluna==='situacao'){if(t.checked)plEditando.marcadas.add(t.dataset.plSituacao);else plEditando.marcadas.delete(t.dataset.plSituacao);return;}
 // A caixinha da Monitorar e da Chamado grava na hora.
 if(t.matches?.('[data-pl-caixa]')){const campo=t.dataset.plCaixa==='monitorar'?'monitoramento':'abrir_chamado';plGravar(t.dataset.plId,{[campo]:t.checked});return;}
 // As listas da célula gravam ao escolher.
 if(t.matches?.('select[data-pl-editor]'))plConfirmar();
});
// O texto da célula grava ao sair dela (e no Enter); Esc fecha sem gravar. Saindo com o mouse (o botão apertado), quem
// grava é o clique — o primeiro a ouvir (captura), antes da fileira de subabas, do menu e das caixinhas, e com o desenho
// adiado para o fim do clique, que vale inteiro (revisão da M-794) — ou, sem clique, o soltar do botão.
let plApertado=false;
const plCelulaAberta=()=>plNaTela()&&!!plEditando&&plEditando.coluna!=='situacao';
// O botão apertado DENTRO do campo (marcar o texto arrastando e soltar fora): o clique que vem disso não fecha a célula.
let plApertadoNoCampo=false;
// O "abrir depois" (plAbrirDepois) vale só até a próxima ação da pessoa: outro clique ou tecla cancela (não rouba o menu,
// a busca nem a janela que ela abriu enquanto a regra gravava).
document.addEventListener('pointerdown',e=>{plApertado=true;plAbrirDepois=null;plApertadoNoCampo=!!e.target?.closest?.('[data-pl-editor]');},true);
document.addEventListener('keydown',()=>{plAbrirDepois=null;},true);
document.addEventListener('pointercancel',()=>{plApertado=false;plApertadoNoCampo=false;},true);
document.addEventListener('click',e=>{
 if(!plCelulaAberta()||e.target?.closest?.('[data-pl-editor],dialog')||plApertadoNoCampo)return;
 plConfirmar(true);
},true);
document.addEventListener('pointerup',()=>{setTimeout(()=>{
 plApertado=false;plApertadoNoCampo=false;
 if(!plCelulaAberta())return;
 const ed=document.querySelector('[data-pl-editor]');if(ed&&document.activeElement!==ed)plConfirmar();
},0);},true);
document.addEventListener('focusout',e=>{
 const t=e.target;if(!plNaTela()||!t?.matches?.('[data-pl-editor]')||!plEditando||t.dataset.plEditor!==plEditando.coluna)return;
 setTimeout(()=>{if(!plApertado&&plEditando&&document.activeElement!==t&&t.isConnected)plConfirmar();},0);
});
document.addEventListener('input',e=>{
 if(!plNaTela())return;
 const t=e.target;
 if(t.matches?.('[data-pl-busca]')){plBusca=t.value;plOffset=0;plDesenhar();return;}
 if(t.matches?.('input[data-pl-editor]')&&plEditando&&t.dataset.plEditor===plEditando.coluna)plEditando.valor=t.value;
});
document.addEventListener('keydown',e=>{
 if(!plNaTela()||e.target.closest?.('dialog'))return;
 if(plEditando){
  if(e.key==='Escape'){e.preventDefault();plCancelar();return;}
  if(e.key==='Enter'&&e.target.matches?.('input[data-pl-editor]')){e.preventDefault();plConfirmar();return;}
  return;
 }
 if(e.key==='Escape'&&plMenu){const era=plMenu;plMenu='';plDesenhar(`[data-pl-menu="${era}"]`);}
});
