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
//
// 14/12/2026 (M-871, Prévia 155): o Financeiro. O dono paga o estoque de terceiros pelos pedidos conferidos: a tabela
// ganha a coluna "Financeiro", sempre a ÚLTIMA (caixinha no dia com pedido por pagar; caixinha desligada no dia sem
// pedido; a data dd/mm no dia já lançado, com a data inteira na dica), e a barra, o botão "Financeiro" depois do
// Atualizar, que abre a janela com UMA conta a pagar por armazém (pedidos conferidos × valor de envio do armazém, do
// fornecedor da Tag de envio). A rota da M-870 diz o que já foi pago (`financeiro_ativo`; em cada dia, `financeiro`
// {tag: dia do lançamento} e `a_pagar` {tag: quantos faltam}); sem `financeiro_ativo` (servidor de antes), nada disto
// aparece. O dia vale pelas colunas À VISTA: o que a tabela mostra é o que a janela paga.
//   POST /api/estoque/conferencia/financeiro/previa {de, ate, dias, centros, tags} → {armazens: [{tag, fornecedor,
//     quantidade, valor_envio, valor}]}
//   PUT  /api/estoque/conferencia/financeiro/regra  {valores_envio: {tag: valor|null}}   ("Salvar regra")
//   POST /api/estoque/conferencia/financeiro/lancar {de, ate, dias, centros, tags, vencimento, valores_envio,
//     quantidades} → as contas em Financeiro › Contas (excluir a conta lá libera os dias)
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
// M-871: a rota já paga (financeiro_ativo)? Os dias com a caixinha do Financeiro marcada, e a janela aberta.
let confFinAtivo=false,confMarcados=new Set(),confFin=null;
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
// M-871: a coluna Financeiro fica na mesma chave ({data, financeiro: false} só quando foi escondida).
let confDataEscolha=null,confFinEscolha=true,confTagsFora=null;
function confDataVista(){
 if(confDataEscolha===null){confDataEscolha=true;try{const s=JSON.parse(localStorage.getItem(CONF_COLUNAS_KEY)||'{}');if(typeof s?.data==='boolean')confDataEscolha=s.data;if(s?.financeiro===false)confFinEscolha=false;}catch(_){}}
 return confDataEscolha;
}
function confColunaMarcar(k,vista){
 confDataVista();if(k==='financeiro')confFinEscolha=vista;else confDataEscolha=vista;
 try{localStorage.setItem(CONF_COLUNAS_KEY,JSON.stringify(confFinEscolha?{data:confDataEscolha}:{data:confDataEscolha,financeiro:false}));}catch(_){}
}
const confDataMarcar=vista=>confColunaMarcar('data',vista);
// A coluna Financeiro só existe com a rota que paga (M-870) e só aparece marcada no Layout.
function confFinVista(){confDataVista();return confFinAtivo&&confFinEscolha;}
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
const confValor=(d,k)=>k==='data'?d.data:k==='financeiro'?confFinValorDoDia(d):String(confConta(d,confTagDaChave(k)));
// As opções de cada "Filtrar", tiradas das linhas lidas: as datas (dd/mm/aaaa) e, nos armazéns, as quantidades
// (o zero é o "—" da tabela), em ordem.
function confOpcoes(k){
 if(!confDias)return [];
 if(k==='data')return confDias.map(d=>[d.data,dataDiaBr(d.data)]);
 // M-871: as datas de lançamento (a mais antiga em cima), depois "A pagar" e o "—" do dia sem pedido.
 if(k==='financeiro'){const ordem=v=>v==='pagar'?'~1':v||'~2';return confFinAtivo?[...new Set(confDias.map(confFinValorDoDia))].sort((a,b)=>ordem(a)<ordem(b)?-1:1).map(v=>[v,v==='pagar'?'A pagar':v?dataDiaBr(v):MOV_TRACO]):[];}
 const t=confTagDaChave(k);if(!confTags.includes(t))return [];
 return [...new Set(confDias.map(d=>confConta(d,t)))].sort((a,b)=>a-b).map(n=>[String(n),n?qty(n):MOV_TRACO]);
}
const confFiltroLigado=k=>{const off=confOff.get(k);return !!off?.size&&confOpcoes(k).some(([v])=>off.has(v));};
const confChavesFiltro=()=>['data',...confTags.map(confChaveTag),...(confFinAtivo?['financeiro']:[])];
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
 const tags=lista(d.tags).sort(confAZ),centros=lista(d.centros).sort(confAZ),dias=[],objeto=v=>v&&typeof v==='object'?v:{};
 for(const x of d.dias){
  const data=movTexto(x?.data);if(!dataDiaExiste(data)||dias.some(o=>o.data===data))continue;
  const p=objeto(x?.pedidos),f=objeto(x?.financeiro),a=objeto(x?.a_pagar);
  // M-871: por armazém, o dia do lançamento (dos pedidos pagos) e quantos pedidos do dia faltam pagar.
  dias.push({data,pedidos:Object.fromEntries(tags.map(t=>[t,lista(p[t])])),financeiro:Object.fromEntries(tags.map(t=>[t,movTexto(f[t])]).filter(([,v])=>dataDiaExiste(v))),a_pagar:Object.fromEntries(tags.map(t=>[t,Math.max(0,Math.trunc(Number(a[t])||0))]).filter(([,n])=>n))});
 }
 dias.sort((a,b)=>a.data<b.data?-1:a.data>b.data?1:0);
 return {tags,centros,dias,fin:d.financeiro_ativo===true};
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
  ({dias:confDias,tags:confTags,centros:confCentros,fin:confFinAtivo}=lido);confLido={de,ate,centros};confErro='';
  // M-871: a marca do dia que saiu do período sai junto.
  confMarcados=new Set([...confMarcados].filter(dia=>confDias.some(x=>x.data===dia)));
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

// ─── Financeiro (M-871): o dia na coluna ─────────────────────────────────────────────────────────
// Pelas colunas à vista: 'vazio' (nenhum pedido: caixinha desligada), 'pagar' (há pedido por pagar: caixinha) ou
// 'lancado' (todos pagos: `datas`, os dias em que a Conferência gerou o pagamento, o mais antigo primeiro).
function confFinDia(d,tags){
 const com=tags.filter(t=>confConta(d,t));
 if(!com.length)return {tipo:'vazio',datas:[]};
 if(com.some(t=>d.a_pagar[t]))return {tipo:'pagar',datas:[]};
 const datas=[...new Set(com.map(t=>d.financeiro[t]).filter(Boolean))].sort();
 return datas.length?{tipo:'lancado',datas}:{tipo:'vazio',datas:[]};
}
// O valor do dia para o "Filtrar" do Layout e para o Excel: a data do lançamento (a mais nova), 'pagar' ou ''.
function confFinValorDoDia(d){const s=confFinDia(d,confTagsVistas());return s.tipo==='lancado'?s.datas.at(-1):s.tipo==='pagar'?'pagar':'';}
const confFinCurta=dia=>dataDiaBr(dia).slice(0,5);
function confFinCelula(d,tags){
 const s=confFinDia(d,tags),rotulo=esc(`Financeiro de ${dataDiaBr(d.data)}`);
 if(s.tipo==='lancado')return `<td class="p2-num conf-fin" data-conf-fin="lancado"><span title="${esc(`Pagamento gerado em ${movListaE(s.datas.map(dataDiaBr))}`)}">${esc(confFinCurta(s.datas.at(-1)))}</span></td>`;
 if(s.tipo==='pagar')return `<td class="p2-num conf-fin" data-conf-fin="pagar"><input type="checkbox" data-conf-fin-dia="${esc(d.data)}" aria-label="${rotulo}" ${confMarcados.has(d.data)?'checked':''}></td>`;
 return `<td class="p2-num conf-fin" data-conf-fin="vazio"><input type="checkbox" aria-label="${rotulo}" title="Nenhum pedido conferido neste dia." disabled></td>`;
}
// Os dias marcados que a tabela mostra agora com pedido por pagar: o que o botão conta e a janela paga.
const confFinMarcados=(linhas,tags)=>confFinVista()?linhas.filter(d=>confMarcados.has(d.data)&&confFinDia(d,tags).tipo==='pagar').map(d=>d.data):[];

// ─── Desenho ─────────────────────────────────────────────────────────────────────────────────────
const confCelula=n=>`<td class="p2-num">${n?qty(n):MOV_TRACO}</td>`;
const confAviso=texto=>`<div class="p2-frame p2-list-frame conf-frame" data-conf-frame><table class="p2-grid p2-list conf-grid"><tbody>${empty(1,texto)}</tbody></table></div>`;
// Cabeçalho de dois andares: "Data" ocupa os dois; "Pedidos conferidos" em cima dos armazéns. Uma linha por dia; no fim,
// a linha Total (as linhas à vista). Sem a Data, a linha Total fica só com os números.
// M-871: a coluna "Financeiro" é sempre a última (ocupa os dois andares; vazia na linha Total).
function confTabela(linhas,tags){
 const data=confDataVista(),fin=confFinVista(),n=tags.length+(data?1:0)+(fin?1:0);
 const soma=t=>linhas.reduce((s,d)=>s+confConta(d,t),0);
 const cabeca=`<thead><tr>${data?'<th class="conf-data" rowspan="2" data-column="data">Data</th>':''}<th class="p2-num" colspan="${tags.length}" data-column="pedidos">Pedidos conferidos</th>${fin?'<th class="p2-num conf-fin" rowspan="2" data-column="financeiro">Financeiro</th>':''}</tr><tr>${tags.map(t=>`<th class="p2-num" data-conf-tag="${esc(t)}"${ordemTh(CONF_ORDEM,t)}>${esc(t)}</th>`).join('')}</tr></thead>`;
 const corpo=linhas.map(d=>`<tr data-conf-dia="${esc(d.data)}">${data?`<td class="conf-data">${esc(dataDiaBr(d.data))}</td>`:''}${tags.map(t=>confCelula(confConta(d,t))).join('')}${fin?confFinCelula(d,tags):''}</tr>`).join('')||empty(n,CONF_NENHUM_DIA);
 const total=`<tfoot><tr class="conf-total" data-conf-total>${data?'<td class="conf-data">Total</td>':''}${tags.map(t=>confCelula(soma(t))).join('')}${fin?'<td class="conf-fin"></td>':''}</tr></tfoot>`;
 return `<div class="p2-frame p2-list-frame conf-frame" data-conf-frame><table class="p2-grid p2-list conf-grid" style="min-width:${n*CONF_COL_MIN}px"><colgroup>${data?'<col class="conf-col-data">':''}${'<col class="conf-col-tag">'.repeat(tags.length)}${fin?'<col class="conf-col-fin">':''}</colgroup>${cabeca}<tbody>${corpo}</tbody>${total}</table></div>`;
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
  ...ordemLista(CONF_ORDEM).map(t=>linha(confChaveTag(t),t,`<input type="checkbox" data-conf-coluna-tag="${esc(t)}" ${confTagsEscondidas().has(t)?'':'checked'}>`,ordemAlca(CONF_ORDEM,t))),
  // M-871: a Financeiro, a última, sem alça (não muda de lugar).
  ...(confFinAtivo?[linha('financeiro','Financeiro',`<input type="checkbox" data-conf-coluna="financeiro" ${confFinVista()?'checked':''}>`,'')]:[])];
 const menu=aberto?`<div class="catalog-bar-menu p2-layout-menu lst-menu" data-conf-menu-box="layout" data-conf-rola="layout" role="group" aria-label="Layout"><div class="catalog-bar-menu-head"><button type="button" data-conf-colunas-todas>Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-conf-colunas-limpar>Limpar</button>${ordemOriginal(CONF_ORDEM)}</div><div class="p2-layout-options">${linhas.join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-conf-menu-wrap><button type="button" class="catalog-bar-button${ligado?' is-filtered':''}" data-conf-menu="layout" aria-haspopup="true" aria-expanded="${aberto}" title="Escolher as colunas que a tabela mostra">Layout${catalogBarIcons.down}</button>${menu}</div>`;
}
// A barra: Data | Tags | Centro de custo | Layout | Excel | Atualizar | Financeiro (M-871) | contador.
// O "Financeiro" mostra quantos dias estão marcados e fica desligado sem nenhum.
function confBarra(linhas,tags){
 const conta=confDias?confContaTexto(linhas,tags):confCarregando?CONF_CARREGANDO:'';
 const marcados=confDias&&tags.length?confFinMarcados(linhas,tags).length:0;
 const financeiro=confFinAtivo?`<button type="button" class="catalog-bar-button" data-conf-financeiro title="Gerar as contas a pagar dos dias marcados" ${marcados?'':'disabled'}>Financeiro${marcados?` (${qty(marcados)})`:''}</button>`:'';
 return `<div id="conferencia-bar" class="catalog-bar" role="group" aria-label="Conferência" data-conf-bar>${confDataMenu()}${confMarcaMenu('tag')}${confMarcaMenu('centro')}${confLayoutMenu()}<button type="button" class="catalog-bar-button" data-conf-excel ${confDias&&tags.length?'':'disabled'}>${catalogBarIcons.download}Excel</button><button type="button" class="catalog-bar-button catalog-bar-primary" data-conf-atualizar>${catalogBarIcons.refresh}Atualizar</button>${financeiro}<div class="catalog-bar-end"><span class="catalog-bar-count" data-conf-count>${conta}</span></div></div>`;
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
const CONF_FOCO=['data-conf-menu','data-conf-marca','data-conf-marcar-todas','data-conf-limpar','data-conf-coluna','data-conf-coluna-tag','data-conf-filtrar','data-conf-opcao','data-conf-todas','data-conf-nenhuma','data-conf-colunas-todas','data-conf-colunas-limpar','data-conf-ordem-original','data-conf-atalho','data-conf-data','data-conf-data-limpar','data-conf-excel','data-conf-atualizar','data-conf-retry','data-conf-fin-dia','data-conf-financeiro'];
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

// ─── A janela "Financeiro" (M-871), no visual da "Finalizar manutenção" (as classes pm-fin-* do bling-layout.css) ──
// Uma conta a pagar por armazém: Pedidos conferidos × Valor de envio. O valor de envio vem da regra guardada e pode ser
// trocado ali ("Salvar regra" guarda para a próxima vez). O Lançar só liga com o Vencimento, o fornecedor e o valor de
// envio de todos os armazéns; manda de volta as quantidades que a janela mostrou (mudou no servidor: recusa e relê).
const CONF_FIN_ROTA='/api/estoque/conferencia/financeiro',CONF_FIN_FALHA='Não foi possível falar com o Financeiro agora.';
async function confFinPedir(metodo,rota,corpo){
 const r=await fetch(`${CONF_FIN_ROTA}/${rota}`,{method:metodo,credentials:'same-origin',headers:{Accept:'application/json','Content-Type':'application/json'},body:JSON.stringify(corpo)});
 const d=await r.json().catch(()=>null);
 if(!r.ok){const err=new Error(movTexto(d?.detail?.message)||CONF_FIN_FALHA);err.status=r.status;throw err;}
 return d;
}
// O valor de envio digitado ("4,5", "4.50", "R$ 4,50"): o número (maior que zero, até 2 casas); '' vazio; null inválido.
function confFinValor(v){
 const s=movTexto(v).replace(/^R\$\s*/,'');if(!s)return '';
 if(!/^\d{1,5}([.,]\d{1,2})?$/.test(s))return null;
 const n=Number(s.replace(',','.'));return n>0?n:null;
}
const confFinTexto=n=>n===null||n===undefined||n===''||!Number.isFinite(Number(n))?'':Number(n).toFixed(2).replace('.',',');
const confFinArmazens=c=>c.estado==='ok'?c.previa.armazens:[];
const confFinPronto=c=>!c.busy&&dataDiaExiste(c.vencimento)&&confFinArmazens(c).length>0&&confFinArmazens(c).every(a=>a.fornecedor&&typeof confFinValor(c.valores[a.tag])==='number');
function confFinErro(c,texto){const box=c.dialog.querySelector('.p2-dialog-error');if(!box)return;box.textContent=texto||'';box.hidden=!texto;}
function confFinCorpo(c){
 if(c.estado==='lendo')return `<p class="pm-fin-nota" data-conf-fin-lendo>${CONF_CARREGANDO}</p>`;
 if(c.estado==='erro')return '<p class="pm-fin-nota"><button type="button" class="lst-link" data-conf-fin-tentar>Tentar de novo</button></p>';
 const arm=c.previa.armazens;
 if(!arm.length)return '<p class="pm-fin-nota" data-conf-fin-nada>Os pedidos destes dias já foram pagos.</p>';
 const sem=arm.filter(a=>!a.fornecedor).map(a=>a.tag);
 const linhas=arm.map(a=>`<tr data-conf-fin-arm="${esc(a.tag)}"><td>${esc(a.tag)}</td><td${a.fornecedor?'':' class="conf-fin-falta"'}>${a.fornecedor?esc(a.fornecedor):'— (cadastrar na Tag de envio)'}</td><td class="pv-right">${qty(a.quantidade)}</td><td class="pv-right"><input type="text" inputmode="decimal" class="conf-fin-envio" data-conf-fin-envio="${esc(a.tag)}" value="${esc(c.valores[a.tag]??'')}" placeholder="0,00" aria-label="Valor de envio de ${esc(a.tag)} (R$)"></td><td class="pv-right" data-conf-fin-valor></td></tr>`).join('');
 return `<div class="pm-fin-campos"><label class="pm-fin-campo">Vencimento*<input type="date" data-conf-fin-venc value="${esc(c.vencimento)}" required></label></div>`
  +`<p class="pm-fin-nota conf-fin-regra"><span><strong>Regra da Conferência:</strong> Valor de envio de cada armazém × pedidos conferidos</span><button type="button" class="pm-fin-botao" data-conf-fin-regra>Salvar regra</button><span class="conf-fin-regra-msg" data-conf-fin-regra-msg role="status"></span></p>`
  +`<table class="pm-fin-tabela conf-fin-tabela"><thead><tr><th>Armazém</th><th>Fornecedor</th><th class="pv-right">Pedidos conferidos</th><th class="pv-right">Valor de envio (R$)</th><th class="pv-right">Valor</th></tr></thead><tbody>${linhas}</tbody><tfoot><tr><td colspan="2" data-conf-fin-contas>${plural(arm.length,'conta a pagar','contas a pagar')}</td><td class="pv-right">${qty(arm.reduce((s,a)=>s+a.quantidade,0))}</td><td></td><td class="pv-right" data-conf-fin-total></td></tr></tfoot></table>`
  +(sem.length?`<p class="pm-fin-aviso" data-conf-fin-aviso>${esc(`Falta o fornecedor de ${movListaE(sem)}: escolha em Cadastros › Estoque › Tag de envio, coluna Fornecedor.`)}</p>`:'')
  +'<p class="pm-fin-nota" data-conf-fin-nota>Ao lançar: os dias recebem a data na coluna Financeiro e na Movimentação. Excluir a conta na Contas libera os dias.</p>';
}
// As contas e os botões, sem refazer a janela (o campo em que a pessoa digita continua com o foco).
function confFinAcertar(c){
 const d=c.dialog;if(!d.isConnected)return;
 d.dataset.busy=c.busy?'1':'';
 let total=0,completo=true;
 for(const a of confFinArmazens(c)){
  const v=confFinValor(c.valores[a.tag]),centavos=typeof v==='number'?Math.round(v*100)*a.quantidade:null,tr=d.querySelector(`[data-conf-fin-arm="${movSel(a.tag)}"]`);
  if(centavos===null)completo=false;else total+=centavos;
  if(tr){tr.querySelector('[data-conf-fin-valor]').textContent=centavos===null?MOV_TRACO:brl(centavos/100);tr.querySelector('[data-conf-fin-envio]').classList.toggle('is-invalido',v===null);}
 }
 const tot=d.querySelector('[data-conf-fin-total]');if(tot)tot.textContent=completo?brl(total/100):MOV_TRACO;
 const regra=d.querySelector('[data-conf-fin-regra]');if(regra)regra.disabled=!!c.busy||confFinArmazens(c).some(a=>confFinValor(c.valores[a.tag])===null);
 const msg=d.querySelector('[data-conf-fin-regra-msg]');if(msg)msg.textContent=c.regraMsg;
 const ir=d.querySelector('[data-conf-fin-lancar]');ir.textContent=c.busy==='lancar'?'Lançando…':'Lançar';ir.disabled=!confFinPronto(c);
 d.querySelector('[data-conf-fin-cancelar]').disabled=!!c.busy;d.querySelector('[data-conf-fin-fechar]').disabled=!!c.busy;
 for(const el of d.querySelectorAll('[data-conf-fin-envio],[data-conf-fin-venc]'))el.disabled=!!c.busy;
}
function confFinDesenhar(c){const d=c.dialog;if(!d.isConnected)return;d.querySelector('[data-conf-fin-corpo]').innerHTML=confFinCorpo(c);confFinAcertar(c);}
// Fecha como as outras janelas do ERP (solta as chaves do envio e tira a janela); enviando, nada fecha.
function confFinFechar(c){
 if(c.busy)return;
 const d=c.dialog;c.seq++;if(confFin===c)confFin=null;
 if(d?.isConnected){actionKeysDrop(d.dataset.idemScope);d.remove();}
}
// A prévia: o que o Lançar faria com os dias marcados. `aviso` fica na janela depois de ler (a recusa do Lançar).
async function confFinLer(c,aviso=''){
 const seq=++c.seq;c.previa=null;c.estado='lendo';confFinErro(c,aviso);confFinDesenhar(c);
 let p=null,erro='';
 try{p=await confFinPedir('POST','previa',c.filtro);}catch(err){erro=err?.message||CONF_FIN_FALHA;}
 if(seq!==c.seq||!c.dialog.isConnected)return;
 if(erro||!Array.isArray(p?.armazens)){c.estado='erro';confFinErro(c,erro||CONF_FIN_FALHA);confFinDesenhar(c);return;}
 c.previa={armazens:p.armazens.map(a=>({tag:movTexto(a?.tag),fornecedor:movTexto(a?.fornecedor),quantidade:Math.max(0,Math.trunc(Number(a?.quantidade)||0)),valor_envio:a?.valor_envio})).filter(a=>a.tag&&a.quantidade)};
 // O valor de envio da regra, no campo; o que a pessoa já digitou fica.
 for(const a of c.previa.armazens)if(c.valores[a.tag]===undefined)c.valores[a.tag]=confFinTexto(a.valor_envio);
 c.estado='ok';confFinDesenhar(c);
}
async function confFinSalvarRegra(c){
 const arm=confFinArmazens(c);if(c.busy||!arm.length||arm.some(a=>confFinValor(c.valores[a.tag])===null))return;
 c.busy='regra';c.regraMsg='Salvando…';confFinErro(c,'');confFinAcertar(c);
 try{await confFinPedir('PUT','regra',{valores_envio:Object.fromEntries(arm.map(a=>{const v=confFinValor(c.valores[a.tag]);return [a.tag,v===''?null:v];}))});c.regraMsg='Regra salva.';}
 catch(err){c.regraMsg='';confFinErro(c,err?.message||CONF_FIN_FALHA);}
 c.busy='';confFinAcertar(c);
}
async function confFinLancar(c){
 if(!confFinPronto(c))return;
 const arm=confFinArmazens(c);
 c.busy='lancar';confFinErro(c,'');confFinAcertar(c);
 let r=null,falha=null;
 try{r=await confFinPedir('POST','lancar',{...c.filtro,vencimento:c.vencimento,valores_envio:Object.fromEntries(arm.map(a=>[a.tag,confFinValor(c.valores[a.tag])])),quantidades:Object.fromEntries(arm.map(a=>[a.tag,a.quantidade]))});}
 catch(err){falha=err;}
 c.busy='';
 if(!c.dialog.isConnected)return;
 // Os pedidos mudaram ou já foram pagos (409): a janela relê e mostra o que há agora, com o aviso.
 if(falha){if(falha.status===409)confFinLer(c,falha.message);else{confFinErro(c,falha.message||CONF_FIN_FALHA);confFinAcertar(c);}return;}
 confFinFechar(c);confMarcados.clear();
 const n=Array.isArray(r?.contas)?r.contas.length:arm.length;
 message(`${plural(n,'conta a pagar lançada','contas a pagar lançadas')} em Financeiro › Contas.`);
 confAtualizar();
}
function confFinAbrir(){
 if(confFin?.dialog?.isConnected||!confLido||!confDias||!confFinVista())return;
 const tags=confTagsVistas(),dias=confFinMarcados(confFiltradas(),tags);if(!dias.length)return;
 if(confMenu)confMenuFechar();
 const periodo=dias.length>1?`${confFinCurta(dias[0])} a ${confFinCurta(dias.at(-1))}`:confFinCurta(dias[0]);
 const d=openProductDialog('conf-fin','Financeiro',`<button type="button" class="pm-fin-x" data-conf-fin-fechar aria-label="Fechar" title="Fechar">×</button><p class="pm-fin-pedido" data-conf-fin-sub>${esc(`${plural(dias.length,'dia marcado','dias marcados')} (${periodo}) · uma conta a pagar por armazém`)}</p><div class="pm-fin-corpo" data-conf-fin-corpo></div><p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer"><button type="button" class="secondary" data-conf-fin-cancelar>Cancelar</button><button type="button" data-conf-fin-lancar disabled>Lançar</button></div>`);
 d.classList.add('pm-fin-dialog','conf-fin-dialog');d.tabIndex=-1;
 const c=confFin={dialog:d,filtro:{de:confLido.de,ate:confLido.ate,dias,centros:confLido.centros||[],tags},previa:null,estado:'lendo',valores:{},vencimento:hojeBrasilia(),busy:'',seq:0,regraMsg:''};
 d.addEventListener('click',e=>{
  const t=e.target;if(c.busy||!t?.closest)return;
  if(t.closest('[data-conf-fin-fechar],[data-conf-fin-cancelar]')){confFinFechar(c);return;}
  if(t.closest('[data-conf-fin-lancar]')){confFinLancar(c);return;}
  if(t.closest('[data-conf-fin-regra]')){confFinSalvarRegra(c);return;}
  if(t.closest('[data-conf-fin-tentar]'))confFinLer(c);
 });
 d.addEventListener('input',e=>{const el=e.target.closest?.('[data-conf-fin-envio]');if(el&&!c.busy){c.valores[el.dataset.confFinEnvio]=el.value;c.regraMsg='';confFinAcertar(c);}});
 d.addEventListener('change',e=>{const el=e.target.closest?.('[data-conf-fin-venc]');if(el&&!c.busy){c.vencimento=el.value;confFinAcertar(c);}});
 // Esc fecha (enviando, não); o Enter num campo não envia nada.
 d.addEventListener('keydown',e=>{
  if(e.key==='Escape'){e.preventDefault();e.stopPropagation();confFinFechar(c);return;}
  if(e.key==='Enter'&&e.target.matches?.('input'))e.preventDefault();
 });
 d.addEventListener('cancel',e=>{e.preventDefault();confFinFechar(c);});
 d.addEventListener('close',()=>{if(confFin===c)confFin=null;});
 d.focus();
 confFinLer(c);
}

// ─── Excel: as linhas e as colunas à vista, com a linha Total no fim; o nome leva o período ───────
// Como o da Movimentação (M-389): número sai como número, e o "—", 0.
function confExcel(){
 const tags=confTagsVistas();if(!confDias||!confLido||!tags.length)return;
 const linhas=confFiltradas();if(!linhas.length){message(CONF_NENHUM_DIA,true);return;}
 const data=confDataVista(),soma=t=>linhas.reduce((s,d)=>s+confConta(d,t),0),comData=v=>data?[v]:[];
 // M-871: a Financeiro no fim — a data do lançamento (dd/mm/aaaa) ou "—"; vazia na linha Total.
 const fin=confFinVista(),comFin=v=>fin?[v]:[],finDe=d=>{const s=confFinDia(d,tags);return s.tipo==='lancado'?dataDiaBr(s.datas.at(-1)):MOV_TRACO;};
 const cabeca=[...comData('Data'),...tags,...comFin('Financeiro')];
 const corpo=[...linhas.map(d=>[...comData(dataDiaBr(d.data)),...tags.map(t=>confConta(d,t)),...(fin?[finDe(d)]:[])]),[...comData('Total'),...tags.map(soma),...comFin('')]];
 const nome=`conferencia-${confLido.de}${confLido.ate!==confLido.de?`-a-${confLido.ate}`:''}.xlsx`;
 xlsxDownload(nome,xlsxWorkbook('Conferência',cabeca,corpo,{widths:[...comData(14),...tags.map(()=>12),...comFin(14)],left:data?[0]:[]}));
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
 if(colunas){const vista=colunas.hasAttribute('data-conf-colunas-todas');confDataMarcar(vista);confTagsMarcar(confTags,vista);if(confFinAtivo)confColunaMarcar('financeiro',vista);confRender();return;}
 if(t.closest('[data-conf-financeiro]')){confFinAbrir();return;}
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
 const coluna=t.closest('[data-conf-coluna]');
 if(coluna){confColunaMarcar(coluna.dataset.confColuna,coluna.checked);confRender();return;}
 // M-871: a caixinha do dia na coluna Financeiro (só a tela: o botão conta os marcados).
 const finDia=t.closest('[data-conf-fin-dia]');
 if(finDia){if(finDia.checked)confMarcados.add(finDia.dataset.confFinDia);else confMarcados.delete(finDia.dataset.confFinDia);confRender();return;}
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
