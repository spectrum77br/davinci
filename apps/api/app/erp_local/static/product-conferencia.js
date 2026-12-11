'use strict';
// 07/12/2026 (M-634): Estoque › aba "Conferência", logo depois de "Movimentação". Pedido do dono: "uma tabela igual a
// que está no Excel" — a Data nas linhas, os armazéns (as tags de envio) um ao lado do outro, em cada casa a quantidade
// de pedidos conferidos no dia e, no fim de cada coluna, o Total; filtros Data, Tags, Centro de custo, Layout, Excel e
// Atualizar.
//
// De onde vem: SÓ do DaVinci, com o cookie da pessoa (M-633). Nada é gravado.
//   GET /api/estoque/conferencia?de=AAAA-MM-DD&ate=AAAA-MM-DD[&centro=Mala&centro=…]
//     → {de, ate, tags: [...], centros: [...], dias: [{data, pedidos: {tag: [números]}}]}
// O servidor manda todos os dias do período e cada pedido uma vez por armazém (no primeiro dia em que valeu): a soma
// da coluna é o total dela sem repetir; o contador junta as colunas sem repetir o número.
//
// O molde é a aba Movimentação (product-movement.js): as mesmas classes visuais (catalog-bar…, p2-grid, p2-list,
// p2-layout…, lst-erro), o mesmo menu Data (periodoCaixinhas do app.js), o mesmo Layout (ordemLista/ordemAlca do
// app.js), o mesmo aviso de erro e o mesmo jeito de quem só tem acesso por tag (M-258: movSo, movTagFixa); os
// atributos (data-conf-…) e o estado são só daqui. Carrega depois do product-movement.js e antes do app.js: as funções
// do app.js só de dentro de funções.
const CONF_VIEW='conferencia',CONF_ERRO='Não foi possível ler a conferência.',CONF_SEM_ACESSO='Você não tem acesso à Conferência.';
const CONF_SEM_COLUNA='Nenhuma coluna à vista.',CONF_NENHUM_DIA='Nenhum dia corresponde aos filtros.',CONF_CARREGANDO='Carregando…';
// A Data abre em "Últimos 7 dias"; o Limpar e o desmarcar do atalho marcado voltam a ele.
const CONF_ATALHO='7';
// Cada coluna com pelo menos 96px (a tabela rola para o lado dentro da moldura).
const CONF_COL_MIN=96;
let confAtalho=CONF_ATALHO,confDe='',confAte='',confInvalida=false;
// A leitura: os dias (null = ainda não ou erro), as tags e os centros da resposta, o que foi lido, a chave pedida.
let confDias=null,confTags=[],confCentros=[],confLido=null,confChave=null,confSeq=0,confCarregando=false,confErro='';
let confMenu='',confNaTelaAntes=false,confFoco=null,confRolagem=[];
// Tags e Centro de custo: o que está MARCADO (nada marcado = todos, como o pedido manda).
let confTagsMarcadas=new Set(),confCentrosMarcados=new Set();
// O "Filtrar" de cada coluna do Layout ('data' e 't:<tag>'): o que foi DESMARCADO, como na Movimentação (tudo marcado =
// sem filtro; nada marcado = nenhuma linha). E os quadros dele abertos no menu.
const confOff=new Map(),confFiltrarAbertos=new Set();
// 11/12/2026 (dono: "a aba Conferência é só do administrador"): para quem entra por tag (movSo) a aba não existe —
// nunca está na tela, não lê, não redesenha e os cliques, as teclas e o relógio de cada minuto daqui não fazem nada.
const confNaTela=()=>typeof page!=='undefined'&&page==='products'&&!editingProduct&&productsView===CONF_VIEW&&!movSo();
const confAZ=(a,b)=>a.localeCompare(b,'pt-BR');

// ─── Layout (a escolha fica neste navegador, chaves próprias) ────────────────────────────────────
// A Data fica sempre à esquerda; os armazéns mudam de ordem entre si (app.js, ordemLista). Neste navegador ficam a
// Data ({data: true|false}), as tags ESCONDIDAS (a tag nova nasce à vista) e a ordem delas.
const CONF_COLUNAS_KEY='erp.produtos2.conferencia.colunas',CONF_TAGS_KEY='erp.produtos2.conferencia.tags_escondidas';
const CONF_ORDEM={attr:'data-conf-ordem',colunas:['erp.produtos2.conferencia.tags_ordem',()=>confTags],desenhar:()=>confRender()};
let confDataEscolha=null,confTagsFora=null;
function confDataVista(){
 if(confDataEscolha===null){confDataEscolha=true;try{const s=JSON.parse(localStorage.getItem(CONF_COLUNAS_KEY)||'{}');if(typeof s?.data==='boolean')confDataEscolha=s.data;}catch(_){}}
 return confDataEscolha;
}
function confDataMarcar(vista){confDataEscolha=vista;try{localStorage.setItem(CONF_COLUNAS_KEY,JSON.stringify({data:vista}));}catch(_){}}
function confTagsEscondidas(){
 if(!confTagsFora){confTagsFora=new Set();try{const s=JSON.parse(localStorage.getItem(CONF_TAGS_KEY)||'[]');if(Array.isArray(s))confTagsFora=new Set(s.map(String));}catch(_){}}
 return confTagsFora;
}
function confTagsMarcar(tags,vista){
 const fora=confTagsEscondidas();for(const t of tags)vista?fora.delete(t):fora.add(t);
 try{localStorage.setItem(CONF_TAGS_KEY,JSON.stringify([...fora]));}catch(_){}
}
// A coluna do armazém só aparece marcada na Tags (nada marcado = todas) E no Layout.
function confTagsVistas(){
 const marcadas=confTags.filter(t=>confTagsMarcadas.has(t)),botao=new Set(marcadas.length?marcadas:confTags);
 return ordemLista(CONF_ORDEM).filter(t=>botao.has(t)&&!confTagsEscondidas().has(t));
}

// ─── As linhas e os filtros ──────────────────────────────────────────────────────────────────────
const confConta=(d,t)=>d.pedidos[t]?.length||0;
const confChaveTag=t=>`t:${t}`;
const confTagDaChave=k=>k.startsWith('t:')?k.slice(2):null;
const confValor=(d,k)=>k==='data'?d.data:String(confConta(d,confTagDaChave(k)));
// As opções de cada "Filtrar", tiradas das linhas lidas: as datas (dd/mm/aaaa) e, nos armazéns, as quantidades
// (o zero é o "—" da tabela), em ordem.
function confOpcoes(k){
 if(!confDias)return [];
 if(k==='data')return confDias.map(d=>[d.data,dataDiaBr(d.data)]);
 const t=confTagDaChave(k);if(!confTags.includes(t))return [];
 return [...new Set(confDias.map(d=>confConta(d,t)))].sort((a,b)=>a-b).map(n=>[String(n),n?qty(n):MOV_TRACO]);
}
const confFiltroLigado=k=>{const off=confOff.get(k);return !!off?.size&&confOpcoes(k).some(([v])=>off.has(v));};
const confChavesFiltro=()=>['data',...confTags.map(confChaveTag)];
// As linhas que o "Filtrar" deixa. Como na Movimentação (M-387), a coluna escondida não desliga o filtro dela.
function confFiltradas(){
 if(!confDias)return [];
 const ligados=confChavesFiltro().filter(k=>confOff.get(k)?.size);
 return confDias.filter(d=>!ligados.some(k=>confOff.get(k).has(confValor(d,k))));
}
// "N dias · N pedidos conferidos": as linhas à vista e os números SEM REPETIR das casas à vista (o mesmo pedido em dois
// armazéns conta uma vez).
function confContaTexto(linhas,tags){
 const pedidos=new Set();
 for(const d of linhas)for(const t of tags)for(const n of d.pedidos[t]||[])pedidos.add(n);
 return `${plural(linhas.length,'dia','dias')} · ${plural(pedidos.size,'pedido conferido','pedidos conferidos')}`;
}

// ─── Leitura ─────────────────────────────────────────────────────────────────────────────────────
// A resposta da rota, conferida: sem a lista dos dias é erro (nunca uma tabela zerada). Tags e centros A–Z; os dias em
// ordem de data (a mais antiga em cima); cada casa com os números sem repetir.
function confResposta(d){
 if(!d||typeof d!=='object'||!Array.isArray(d.dias))return null;
 const lista=v=>[...new Set((Array.isArray(v)?v:[]).map(movTexto))].filter(Boolean);
 const tags=lista(d.tags).sort(confAZ),centros=lista(d.centros).sort(confAZ),dias=[];
 for(const x of d.dias){
  const data=movTexto(x?.data);if(!dataDiaExiste(data)||dias.some(o=>o.data===data))continue;
  const p=x?.pedidos&&typeof x.pedidos==='object'?x.pedidos:{};
  dias.push({data,pedidos:Object.fromEntries(tags.map(t=>[t,lista(p[t])]))});
 }
 dias.sort((a,b)=>a.data<b.data?-1:a.data>b.data?1:0);
 return {tags,centros,dias};
}
// Os centros que vão no ?centro=: os marcados que a rota conhece; nenhum, ou todos, = sem o filtro (todos, também o
// código sem Centro de custo).
function confCentrosDoFiltro(){const m=confCentros.filter(c=>confCentrosMarcados.has(c));return m.length===confCentros.length?[]:m;}
// O atalho marcado refaz De e Até pelo dia de agora (o dia vira).
function confRecalcula(){
 const p=confAtalho&&periodoDoAtalho(confAtalho);
 if(p&&(p.de!==confDe||p.ate!==confAte)){confDe=p.de;confAte=p.ate;}
}
// Chamado a cada desenho da aba: só lê quando o período ou o Centro de custo mudou (ou foi pedido de novo).
function confEnsure(){
 if(movSo())return; // só o administrador lê a rota (11/12/2026)
 confRecalcula();
 confInvalida=!movPeriodoValido(confDe,confAte);
 if(confInvalida){confSeq++;confChave=null;confCarregando=false;confDias=null;confLido=null;confErro='';return;}
 const centros=confCentrosDoFiltro(),chave=[confDe,confAte,...centros].join('|');
 if(chave!==confChave)confLer(confDe,confAte,centros,chave);
}
async function confLer(de,ate,centros,chave){
 // Enquanto lê, "Carregando…" no lugar da tabela; a resposta atrasada (outra Data, outro centro, Atualizar) é ignorada.
 confChave=chave;const seq=++confSeq;confCarregando=true;confErro='';confDias=null;
 let d=null,status=0;
 try{
  const p=new URLSearchParams({de,ate});for(const c of centros)p.append('centro',c);
  const r=await movLer(`/api/estoque/conferencia?${p}`);status=r.status;d=r.ok?await r.json().catch(()=>null):null;
 }catch(_){d=null;}
 if(seq!==confSeq)return;
 confCarregando=false;
 const semAcesso=movSemAcessoStatus(status),lido=semAcesso?null:confResposta(d);
 if(semAcesso)confSemAcesso();
 else if(lido){
  ({dias:confDias,tags:confTags,centros:confCentros}=lido);confLido={de,ate};confErro='';
  // O que saiu da resposta sai também do que está marcado.
  confTagsMarcadas=new Set([...confTagsMarcadas].filter(t=>confTags.includes(t)));
  confCentrosMarcados=new Set([...confCentrosMarcados].filter(c=>confCentros.includes(c)));
 }else{confDias=null;confLido=null;confErro=CONF_ERRO;}
 confRender();
}
// M-258: perdeu a tag, a permissão ou foi suspenso (401/403): só o aviso, sem "Tentar de novo" (não é falha).
function confSemAcesso(){confSeq++;confDias=null;confLido=null;confCarregando=false;confErro=CONF_SEM_ACESSO;}
// Atualizar: lê de novo com os mesmos filtros (com o atalho, De e Até do dia de agora).
function confAtualizar(){confRecalcula();confChave=null;confRender();}

// ─── Desenho ─────────────────────────────────────────────────────────────────────────────────────
const confCelula=n=>`<td class="p2-num">${n?qty(n):MOV_TRACO}</td>`;
const confAviso=texto=>`<div class="p2-frame p2-list-frame conf-frame" data-conf-frame><table class="p2-grid p2-list conf-grid"><tbody>${empty(1,texto)}</tbody></table></div>`;
// Cabeçalho de dois andares: "Data" ocupa os dois; "Pedidos conferidos" em cima dos armazéns. Uma linha por dia; no fim,
// a linha Total (as linhas à vista). Sem a Data, a linha Total fica só com os números.
function confTabela(linhas,tags){
 const data=confDataVista(),n=tags.length+(data?1:0);
 const soma=t=>linhas.reduce((s,d)=>s+confConta(d,t),0);
 const cabeca=`<thead><tr>${data?'<th class="conf-data" rowspan="2" data-column="data">Data</th>':''}<th class="p2-num" colspan="${tags.length}" data-column="pedidos">Pedidos conferidos</th></tr><tr>${tags.map(t=>`<th class="p2-num" data-conf-tag="${esc(t)}"${ordemTh(CONF_ORDEM,t)}>${esc(t)}</th>`).join('')}</tr></thead>`;
 const corpo=linhas.map(d=>`<tr data-conf-dia="${esc(d.data)}">${data?`<td class="conf-data">${esc(dataDiaBr(d.data))}</td>`:''}${tags.map(t=>confCelula(confConta(d,t))).join('')}</tr>`).join('')||empty(n,CONF_NENHUM_DIA);
 const total=`<tfoot><tr class="conf-total" data-conf-total>${data?'<td class="conf-data">Total</td>':''}${tags.map(t=>confCelula(soma(t))).join('')}</tr></tfoot>`;
 return `<div class="p2-frame p2-list-frame conf-frame" data-conf-frame><table class="p2-grid p2-list conf-grid" style="min-width:${n*CONF_COL_MIN}px"><colgroup>${data?'<col class="conf-col-data">':''}${'<col class="conf-col-tag">'.repeat(tags.length)}</colgroup>${cabeca}<tbody>${corpo}</tbody>${total}</table></div>`;
}
// Os menus da barra: Tags e Centro de custo (o que está marcado; nada = todos), com "Marcar todas · Limpar".
const CONF_MENUS={tag:'Tags',centro:'Centro de custo'};
const confMarcadas=k=>k==='tag'?confTagsMarcadas:confCentrosMarcados;
const confMarcaOpcoes=k=>k==='tag'?confTags:confCentros;
function confMarcaRotulo(k){const op=confMarcaOpcoes(k),n=op.filter(v=>confMarcadas(k).has(v)).length;return n&&n<op.length?`${CONF_MENUS[k]} (${n})`:CONF_MENUS[k];}
const confMarcaLigada=k=>confMarcaRotulo(k)!==CONF_MENUS[k];
const confTopo=(todas,limpar)=>`<div class="catalog-bar-menu-head"><button type="button" ${todas}>Marcar todas</button><span aria-hidden="true">·</span><button type="button" ${limpar}>Limpar</button></div>`;
function confMarcaMenu(k){
 // M-258: com uma tag só, "Tags: .pi", cinza, sem seta e travado, como na Movimentação.
 if(k==='tag'&&movTagFixa())return `<div class="catalog-bar-filter" data-conf-menu-wrap><button type="button" class="catalog-bar-button mov-tag-fixa" data-conf-tag-fixa disabled aria-disabled="true">Tags: ${esc(erpTagTexto(erpPessoa.tags[0]))}</button></div>`;
 const aberto=confMenu===k,caixas=confMarcaOpcoes(k).map(v=>`<label><input type="checkbox" data-conf-marca="${k}" value="${esc(v)}" ${confMarcadas(k).has(v)?'checked':''}>${esc(v)}</label>`).join('')||'<p class="catalog-bar-note">Nenhuma opção.</p>';
 const menu=aberto?`<div class="catalog-bar-menu" data-conf-menu-box="${k}" role="group" aria-label="${CONF_MENUS[k]}">${confTopo(`data-conf-marcar-todas="${k}"`,`data-conf-limpar="${k}"`)}<div class="catalog-bar-options">${caixas}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-conf-menu-wrap><button type="button" class="catalog-bar-button${confMarcaLigada(k)?' is-filtered':''}" data-conf-menu="${k}" aria-haspopup="true" aria-expanded="${aberto}">${esc(confMarcaRotulo(k))}${catalogBarIcons.down}</button>${menu}</div>`;
}
// Data (filtro sempre ligado): o menu da Movimentação — "Limpar"; Hoje / Últimos 7 dias / Últimos 30 dias; De e Até.
function confDataMenu(){
 const aberto=confMenu==='data';
 const linha=(k,rotulo,valor)=>`<label class="pv-data-linha"><span>${rotulo}</span><input type="date" data-conf-data="${k}" value="${esc(valor)}" aria-label="Data ${rotulo==='De'?'de':'até'}"></label>`;
 const menu=aberto?`<div class="catalog-bar-menu lst-menu mov-menu-data" data-conf-menu-box="data" role="group" aria-label="Data"><div class="catalog-bar-menu-head"><button type="button" data-conf-data-limpar>Limpar</button></div><div class="catalog-bar-options pv-data-atalhos">${periodoCaixinhas('data-conf-atalho',confAtalho)}</div><div class="pv-data">${linha('de','De',confDe)}${linha('ate','Até',confAte)}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-conf-menu-wrap><button type="button" class="catalog-bar-button is-filtered" data-conf-menu="data" aria-haspopup="true" aria-expanded="${aberto}">Data${catalogBarIcons.down}</button>${menu}</div>`;
}
// Layout: "Marcar todas · Limpar · Ordem original"; a Data e cada armazém com a caixinha e o "Filtrar" (as caixinhas
// dos valores daquela coluna, embaixo da linha).
function confLayoutMenu(){
 const aberto=confMenu==='layout',ligado=confChavesFiltro().some(confFiltroLigado);
 const linha=(k,rotulo,caixa,alca)=>{
  const on=confFiltroLigado(k),quadro=confFiltrarAbertos.has(k),texto=on?'Filtro ligado':'Filtrar',off=confOff.get(k)||new Set();
  const caixas=confOpcoes(k).map(([v,t])=>`<label><input type="checkbox" data-conf-opcao="${esc(k)}" value="${esc(v)}" ${off.has(v)?'':'checked'}>${esc(t)}</label>`).join('')||'<p class="catalog-bar-note">Nenhuma opção.</p>';
  const filtro=quadro?`<div class="p2-layout-filter" data-conf-filtrar-box="${esc(k)}" role="group" aria-label="Filtrar ${esc(rotulo)}">${confTopo(`data-conf-todas="${esc(k)}"`,`data-conf-nenhuma="${esc(k)}"`)}<div class="p2-layout-values" data-conf-rola="${esc(k)}">${caixas}</div></div>`:'';
  return `<div class="p2-layout-row" data-conf-coluna-row="${esc(k)}">${alca}<label>${caixa}${esc(rotulo)}</label><button type="button" class="p2-layout-link${on?' is-on':''}" data-conf-filtrar="${esc(k)}" aria-expanded="${quadro}" aria-label="${texto}: ${esc(rotulo)}">${texto}</button></div>${filtro}`;
 };
 const linhas=[linha('data','Data',`<input type="checkbox" data-conf-coluna="data" ${confDataVista()?'checked':''}>`,''),
  ...ordemLista(CONF_ORDEM).map(t=>linha(confChaveTag(t),t,`<input type="checkbox" data-conf-coluna-tag="${esc(t)}" ${confTagsEscondidas().has(t)?'':'checked'}>`,ordemAlca(CONF_ORDEM,t)))];
 const menu=aberto?`<div class="catalog-bar-menu p2-layout-menu lst-menu" data-conf-menu-box="layout" data-conf-rola="layout" role="group" aria-label="Layout"><div class="catalog-bar-menu-head"><button type="button" data-conf-colunas-todas>Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-conf-colunas-limpar>Limpar</button>${ordemOriginal(CONF_ORDEM)}</div><div class="p2-layout-options">${linhas.join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-conf-menu-wrap><button type="button" class="catalog-bar-button${ligado?' is-filtered':''}" data-conf-menu="layout" aria-haspopup="true" aria-expanded="${aberto}" title="Escolher as colunas que a tabela mostra">Layout${catalogBarIcons.down}</button>${menu}</div>`;
}
// A barra: Data | Tags | Centro de custo | Layout | Excel | Atualizar | contador.
function confBarra(linhas,tags){
 const conta=confDias?confContaTexto(linhas,tags):confCarregando?CONF_CARREGANDO:'';
 return `<div id="conferencia-bar" class="catalog-bar" role="group" aria-label="Conferência" data-conf-bar>${confDataMenu()}${confMarcaMenu('tag')}${confMarcaMenu('centro')}${confLayoutMenu()}<button type="button" class="catalog-bar-button" data-conf-excel ${confDias&&tags.length?'':'disabled'}>${catalogBarIcons.download}Excel</button><button type="button" class="catalog-bar-button catalog-bar-primary" data-conf-atualizar>${catalogBarIcons.refresh}Atualizar</button><div class="catalog-bar-end"><span class="catalog-bar-count" data-conf-count>${conta}</span></div></div>`;
}
// A aba (app.js products(): só o ERP inteiro, o do administrador; quem entra por tag não a tem desde 11/12/2026). Ao
// entrar: lê de novo, sem menu aberto.
function conferenciaPage(){
 confFoco=confFocoAgora();confRolagem=[...document.querySelectorAll('[data-conf-rola]')].map(el=>[el.dataset.confRola,el.scrollTop]);
 if(!confNaTelaAntes){confChave=null;confMenu='';confFiltrarAbertos.clear();}
 confEnsure();
 const tags=confTagsVistas(),linhas=confFiltradas();
 let corpo;
 if(confInvalida)corpo='<p class="lst-erro" role="alert" data-conf-confira>Confira De e Até.</p>';
 else if(confErro===CONF_SEM_ACESSO)corpo=`<p class="lst-erro" role="alert" data-conf-sem-acesso>${esc(confErro)}</p>`;
 else if(confErro)corpo=`<p class="lst-erro" role="alert" data-conf-erro>${esc(confErro)} <button type="button" class="lst-link" data-conf-retry>Tentar de novo</button></p>`;
 else if(!confDias)corpo=confAviso(CONF_CARREGANDO);
 else if(!tags.length)corpo=confAviso(CONF_SEM_COLUNA);
 else corpo=confTabela(linhas,tags);
 return `<section class="native-list mov-list conf-list" data-conf-tela>${confBarra(linhas,tags)}${corpo}</section>`;
}
function confRender(){if(confNaTela()&&(movSo()||typeof state!=='undefined'&&state))render();}

// Foco: guardado antes de cada desenho (a tela inteira é refeita) e devolvido depois — também no redesenho de cada
// minuto do modo consulta.
const CONF_FOCO=['data-conf-menu','data-conf-marca','data-conf-marcar-todas','data-conf-limpar','data-conf-coluna','data-conf-coluna-tag','data-conf-filtrar','data-conf-opcao','data-conf-todas','data-conf-nenhuma','data-conf-colunas-todas','data-conf-colunas-limpar','data-conf-ordem-original','data-conf-atalho','data-conf-data','data-conf-data-limpar','data-conf-excel','data-conf-atualizar','data-conf-retry'];
function confFocoAgora(){
 const el=document.activeElement;if(!el||el===document.body||!el.getAttribute)return null;
 const attr=CONF_FOCO.find(a=>el.hasAttribute(a));if(!attr)return null;
 return `[${attr}="${movSel(el.getAttribute(attr))}"]${['data-conf-marca','data-conf-opcao'].includes(attr)?`[value="${movSel(el.value)}"]`:''}`;
}
// O menu aberto dentro da janela.
function confMenuCabe(){
 const box=document.querySelector('[data-conf-menu-box]');if(!box)return;
 box.style.transform='';const r=box.getBoundingClientRect(),w=document.documentElement.clientWidth;if(r.width&&w){let dx=0;if(r.right>w-8)dx=w-8-r.right;if(r.left+dx<8)dx=8-r.left;if(dx)box.style.transform=`translateX(${Math.round(dx)}px)`;}
}
// Depois de cada desenho (app.js render; movSoRender): o menu dentro da janela, o foco e a rolagem do Layout e das
// caixinhas de um "Filtrar". Também marca se a aba está na tela (para saber quando a pessoa ENTRA nela).
function confAfterRender(){
 const naTela=confNaTela();confNaTelaAntes=naTela;
 if(!naTela){confFoco=null;return;}
 confMenuCabe();
 const sel=confFoco;confFoco=null;const el=sel&&document.querySelector(sel);if(el&&!el.disabled)el.focus();
 for(const el of document.querySelectorAll('[data-conf-rola]'))el.scrollTop=confRolagem.find(([k])=>k===el.dataset.confRola)?.[1]||0;
}

// ─── Excel: as linhas e as colunas à vista, com a linha Total no fim; o nome leva o período ───────
// Como o da Movimentação (M-389): número sai como número, e o "—", 0.
function confExcel(){
 const tags=confTagsVistas();if(!confDias||!confLido||!tags.length)return;
 const linhas=confFiltradas();if(!linhas.length){message(CONF_NENHUM_DIA,true);return;}
 const data=confDataVista(),soma=t=>linhas.reduce((s,d)=>s+confConta(d,t),0),comData=v=>data?[v]:[];
 const cabeca=[...comData('Data'),...tags];
 const corpo=[...linhas.map(d=>[...comData(dataDiaBr(d.data)),...tags.map(t=>confConta(d,t))]),[...comData('Total'),...tags.map(soma)]];
 const nome=`conferencia-${confLido.de}${confLido.ate!==confLido.de?`-a-${confLido.ate}`:''}.xlsx`;
 xlsxDownload(nome,xlsxWorkbook('Conferência',cabeca,corpo,{widths:[...comData(14),...tags.map(()=>12)],left:data?[0]:[]}));
 message(`Planilha com ${plural(linhas.length,'dia','dias')} baixada.`);
}

// ─── Cliques e campos (só com a aba na tela: nada daqui age nas outras abas, nem o delas aqui) ───
function confMenuFechar(){
 if(!confMenu)return;
 confMenu='';document.querySelector('[data-conf-menu-box]')?.remove();
 document.querySelectorAll('[data-conf-menu]').forEach(b=>b.setAttribute('aria-expanded','false'));
}
function confAtalhoMarcar(id){const p=periodoDoAtalho(id);confAtalho=id;confDe=p.de;confAte=p.ate;confRender();}
function confMarcaTrocar(k,marcadas){if(k==='tag')confTagsMarcadas=marcadas;else confCentrosMarcados=marcadas;confRender();}
document.addEventListener('click',e=>{
 if(!confNaTela())return;
 const t=e.target;if(!t?.closest)return;
 if(confMenu&&!t.closest('[data-conf-menu-wrap]'))confMenuFechar();
 const menu=t.closest('[data-conf-menu]');
 if(menu){const k=menu.dataset.confMenu;confMenu=confMenu===k?'':k;confFiltrarAbertos.clear();confRender();return;}
 const filtrar=t.closest('[data-conf-filtrar]');
 if(filtrar){const k=filtrar.dataset.confFiltrar;if(!confFiltrarAbertos.delete(k))confFiltrarAbertos.add(k);confRender();return;}
 const todas=t.closest('[data-conf-todas],[data-conf-nenhuma]');
 if(todas){const k=todas.dataset.confTodas??todas.dataset.confNenhuma;confOff.set(k,todas.hasAttribute('data-conf-todas')?new Set():new Set(confOpcoes(k).map(([v])=>v)));confRender();return;}
 const marca=t.closest('[data-conf-marcar-todas],[data-conf-limpar]');
 if(marca){const k=marca.dataset.confMarcarTodas??marca.dataset.confLimpar;confMarcaTrocar(k,new Set(marca.hasAttribute('data-conf-marcar-todas')?confMarcaOpcoes(k):[]));return;}
 const colunas=t.closest('[data-conf-colunas-todas],[data-conf-colunas-limpar]');
 if(colunas){const vista=colunas.hasAttribute('data-conf-colunas-todas');confDataMarcar(vista);confTagsMarcar(confTags,vista);confRender();return;}
 if(t.closest('[data-conf-data-limpar]')){confAtalhoMarcar(CONF_ATALHO);return;}
 if(t.closest('[data-conf-excel]')){confExcel();return;}
 if(t.closest('[data-conf-atualizar]')){confAtualizar();return;}
 if(t.closest('[data-conf-retry]')){confChave=null;confRender();}
});
document.addEventListener('change',e=>{
 if(!confNaTela())return;
 const t=e.target;if(!t?.closest)return;
 const opcao=t.closest('[data-conf-opcao]');
 if(opcao){const k=opcao.dataset.confOpcao,off=new Set(confOff.get(k));if(opcao.checked)off.delete(opcao.value);else off.add(opcao.value);confOff.set(k,off);confRender();return;}
 // Tags: só a tela (sem ler de novo); Centro de custo: lê de novo com o ?centro= (confEnsure).
 const marca=t.closest('[data-conf-marca]');
 if(marca){const k=marca.dataset.confMarca,marcadas=new Set(confMarcadas(k));if(marca.checked)marcadas.add(marca.value);else marcadas.delete(marca.value);confMarcaTrocar(k,marcadas);return;}
 if(t.closest('[data-conf-coluna]')){confDataMarcar(t.checked);confRender();return;}
 const colunaTag=t.closest('[data-conf-coluna-tag]');
 if(colunaTag){confTagsMarcar([colunaTag.dataset.confColunaTag],colunaTag.checked);confRender();return;}
 // Uma caixinha só: marcar outra troca; desmarcar a marcada volta a Últimos 7 dias.
 const atalho=t.closest('[data-conf-atalho]');
 if(atalho){confAtalhoMarcar(atalho.checked?atalho.dataset.confAtalho:CONF_ATALHO);return;}
 // Mexer em De ou Até desmarca a caixinha e vale o que foi digitado.
 const data=t.closest('[data-conf-data]');
 if(data){if(data.dataset.confData==='de')confDe=data.value;else confAte=data.value;confAtalho='';confRender();}
});
document.addEventListener('keydown',e=>{
 if(!confNaTela())return;
 if(e.key==='Escape'&&confMenu){const k=confMenu;confMenuFechar();document.querySelector(`[data-conf-menu="${k}"]`)?.focus();return;}
 if(e.key==='Enter'&&e.target?.matches?.('[data-conf-data]'))e.preventDefault();
});
// O dia virou com um atalho marcado: lê de novo, mesmo sem o redesenho de cada minuto do modo consulta.
setInterval(()=>{
 if(!confNaTela()||!confAtalho)return;
 const p=periodoDoAtalho(confAtalho);if(p.de!==confDe||p.ate!==confAte)confRender();
},60000);
