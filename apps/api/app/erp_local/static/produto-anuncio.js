'use strict';
// M-164 (Produtos 2, 29/11/2026): a aba "Produto x Anúncio", entre Anúncios e Produtos. Uma linha por
// produto: o SKU sem o lote de venda de cada peça (dg116.ci + dg116.sp → dg116; dg088.ci+a001.ci +
// dg088.sp+a001.sp → dg088+a001; kit em linha própria), só os que têm algum lote ativo. Em cada uma das
// plataformas (A–Z, mesmo sem conta), o Estoque da linha em cada conta com anúncio "Vinculado" de algum
// lote (cada lote uma vez, o número da lista de Produtos; se todos os anúncios da conta nesse produto têm
// estoque virtual, o maior virtual, até o Estoque). Nunca soma de anúncios.
// M-810 (Prévia 149, 12/12/2026): uma linha por produto. O cabeçalho tem duas linhas: na 1ª, cada
// plataforma à vista cobre uma coluna por conta à vista dela; na 2ª, o nome de cada conta (A–Z; o do
// Cadastros › Contas, M-809, que vem do ERP). Conta sem anúncio vinculado do produto: "—"; plataforma sem
// conta à vista: uma coluna só, com "—". As duas linhas grudam no alto ao rolar (a moldura rola por
// dentro) e a Descrição fica presa à esquerda. Sem o filtro Equipes (só nesta aba: a Anúncios continua
// com ele).
// As linhas vêm prontas do ERP, todas de uma vez (GET /api/erp-local/produto-anuncio, a cópia do
// DaVinci com o catálogo do ERP; contrato da leva §4): a tela filtra, ordena (A–Z por Nome, como vêm) e
// pagina. Cor, Categoria de venda e Condição vêm da MESMA fonte da lista de Produtos (POST
// /api/produto-regras/lista no DaVinci: p2RulesEnsure/p2CellsOf do product-list.js), pelo SKU do
// membro ativo de menor SKU (o que dá o nome à linha). A Categoria é a do ERP (vem na linha).
// A barra, o Layout, o Excel e o Atualizar são os da aba Anúncios (listings-tab.js: lstBar,
// lstLayoutMenu, lstPager, os cliques data-lst-… e atualizarBotao/atualizarFaixa/atualizarAoTerminar),
// com o estado desta aba em pxaTab. A aba só lê; o único pedido que muda alguma coisa é o do Atualizar
// (o mesmo da aba Anúncios).
// Título limpo (30/11/2026; product-title.js): a "Descrição" da linha aparece sem a cor e sem
// AVULSO/SALVADO quando a Cor e a Condição que a própria linha MOSTRA já guardam isso — a cor só sai
// com a coluna Cor à vista no Layout e AVULSO/SALVADO só com a coluna Condição à vista (aqui não há
// selo); o nome inteiro (o do Bling) fica na dica da célula. A busca e a ordem continuam pelo nome
// inteiro, e o Excel desta aba leva o nome inteiro (a Cor e a Condição só vão nele se estiverem à vista
// no Layout).

const PXA_PAGE=100,PXA_NOME_WIDTH=260,PXA_COLUMNS_KEY='erp.produtos2.produto_anuncio.colunas';
// Colunas do Layout, na ordem de fábrica, com a largura em px (a mesma do .pxa-col-… do
// bling-layout.css). "Descrição" (260px no mínimo; cresce até caber o nome, M-658) fica fora: é sempre a
// primeira e fica fixa ao rolar. M-810: Estoque 80px (era 90).
// M-775 (Prévia 144, 11/12/2026): as colunas de plataforma (uma por plataforma do cadastro Plataforma, M-756, A–Z
// pelo Nome, mesmo sem conta; e uma por código de conta fora do cadastro) são montadas por pxaPlataformasMontar a
// partir de pxaData.plataformas (GET /api/erp-local/produto-anuncio) ou, antes de ela chegar, do mapa do cadastro
// (chrome.js). Até 11/12 eram as 10 fixas de ANU_PLATFORMS, montadas quando o arquivo carregava.
const pxaColumns=[
 ...[['cor','Cor',100],['sku','Código do anúncio',160],['categoria','Categoria',140],['categoria_venda','Categoria de venda',140],['condicao','Condição',100],['estoque','Estoque',80]].map(([key,label,width])=>({key,label,width})),
];
// Todas abrem marcadas; a escolha fica neste navegador ({chave: true/false}), como na aba Anúncios.
// M-775: lê TUDO o que está guardado (também a coluna de uma plataforma que ainda não chegou) e, ao gravar, mantém
// o guardado das colunas que não estão montadas agora: o que a pessoa desmarcou não volta nem é apagado do navegador,
// chegue o cadastro antes ou depois.
let pxaColumnChoice=null;
function pxaColumnShown(key){
 if(!pxaColumnChoice){pxaColumnChoice={};try{const saved=JSON.parse(localStorage.getItem(PXA_COLUMNS_KEY)||'{}');if(saved&&typeof saved==='object'&&!Array.isArray(saved))for(const [k,v] of Object.entries(saved))if(typeof v==='boolean')pxaColumnChoice[k]=v;}catch(_){}}
 return pxaColumnChoice[key]??true;
}
function pxaColumnSet(keys,shown){
 pxaColumnShown('');for(const key of keys)pxaColumnChoice[key]=shown;
 try{localStorage.setItem(PXA_COLUMNS_KEY,JSON.stringify({...pxaColumnChoice,...Object.fromEntries(pxaColumns.map(c=>[c.key,pxaColumnShown(c.key)]))}));}catch(_){}
}
// M-467 (04/12/2026): a ordem da pessoa, como na aba Anúncios; a Descrição fica parada no começo.
// 11/12/2026: Cor, Categoria de venda e Condição vêm das regras do produto no DaVinci, que só o nível completo lê
// (product-list.js, p2Rules): fora dele essas três colunas não existem (nem no Layout).
const PXA_SO_COMPLETO=new Set(['cor','categoria_venda','condicao']);
const pxaColunasDaPessoa=()=>{pxaPlataformasMontar();return anuLeve()?pxaColumns.filter(c=>!PXA_SO_COMPLETO.has(c.key)):pxaColumns;};
const PXA_ORDEM={...ANU_ORDEM,colunas:['erp.produtos2.produto_anuncio.colunas_ordem',pxaColunasDaPessoa]};

// Filtros: cada um guarda o que foi DESMARCADO (tudo marcado = sem filtro; nada marcado = nenhuma
// linha). Plataforma e Contas são os botões da barra (M-810: sem Equipes); os outros, o "Filtrar" do Layout: Cor,
// Categoria, Categoria de venda e Condição (os textos da lista inteira, A–Z, e "(em branco)"), Estoque
// e, em cada plataforma com conta, Com / Sem anúncio vinculado. Não ficam guardados.
// M-775: os vinc_<código> das plataformas entram por pxaPlataformasMontar (com o Nome do cadastro).
const pxaFilterNames={plataforma:'Plataforma',conta:'Contas',cor:'Cor',categoria:'Categoria',categoria_venda:'Categoria de venda',condicao:'Condição',estoque:'Estoque'};
const PXA_TEXT_FILTERS=['cor','categoria','categoria_venda','condicao'];
const pxaOff=Object.fromEntries(Object.keys(pxaFilterNames).map(k=>[k,new Set()]));

let pxaData=null,pxaError='',pxaLoading=false,pxaFrom=null,pxaSeq=0,pxaQuery='',pxaOffset=0;
const pxaOnTab=()=>page==='products'&&!editingProduct&&productsView==='product_ads';
const pxaLow=v=>String(v??'').trim().toLowerCase();
const pxaNorm=v=>String(v??'').normalize('NFD').replace(/[̀-ͯ]/g,'').toLowerCase();
const pxaCmp=(a,b)=>a<b?-1:a>b?1:0;
// O nome de uma plataforma: o do cadastro (chrome.js) e, sem ele, o que o ERP mandou com as colunas e o código.
const pxaPlatformName=id=>anuPlataformaNome(id,(Array.isArray(pxaData?.plataformas)?pxaData.plataformas:[]).find(p=>String(p?.id)===String(id))?.nome);
// [[código, Nome]] das colunas de plataforma, A–Z pelo Nome: as do ERP (pxaData.plataformas: o cadastro e o código de
// conta fora dele) ou, antes de elas chegarem (ou se vierem vazias), as do cadastro.
function pxaPlataformas(){
 const doErp=Array.isArray(pxaData?.plataformas)?pxaData.plataformas.map(p=>String(p?.id??'')).filter(Boolean):null;
 const ids=doErp?.length?doErp:plataformasDoCadastro().map(p=>p.codigo);
 return [...new Set(ids)].map(id=>[id,pxaPlatformName(id)]).sort((a,b)=>a[1].localeCompare(b[1],'pt-BR')||pxaCmp(a[0],b[0]));
}
// Monta (só quando a lista muda) as colunas plat_<código>, depois das fixas, e os filtros vinc_<código> (pxaFilterNames,
// pxaOff). O marcado e a ordem guardados continuam valendo (pxaColumnShown, ordemLista): a coluna nova entra marcada e,
// para quem mexeu na ordem, logo depois da que vem antes dela.
let pxaPlataformasChave=null;
function pxaPlataformasMontar(){
 const plats=pxaPlataformas(),chave=JSON.stringify(plats);if(chave===pxaPlataformasChave)return;pxaPlataformasChave=chave;
 const fixas=pxaColumns.filter(c=>!c.plataforma);
 pxaColumns.splice(0,pxaColumns.length,...fixas,...plats.map(([id,label])=>({key:`plat_${id}`,label,width:140,plataforma:id})));
 for(const [id,label] of plats){pxaFilterNames[`vinc_${id}`]=label;if(!pxaOff[`vinc_${id}`])pxaOff[`vinc_${id}`]=new Set();}
}

// A lista: lida ao abrir a aba e de novo quando muda o state do ERP (o de cada minuto no modo
// consulta, o Atualizar do alto) — o Estoque acompanha a lista de Produtos — e no fim do Atualizar.
// M-300 item 4: e o Estoque sozinho, quando a rota leve do saldo traz um lote da linha (fim do arquivo).
function pxaEnsure(){if(anuLeveEsperando()||pxaFrom===anuEpoca()&&(pxaData||pxaLoading||pxaError))return;pxaLoad();}
async function pxaLoad(){
 pxaFrom=anuEpoca();const seq=++pxaSeq;pxaLoading=true;
 let d=null,error='';
 try{
  const r=await fetch(anuRota('produto-anuncio'),{headers:{Accept:'application/json'}});d=await r.json().catch(()=>null);
  if(!r.ok||!d||!Array.isArray(d.rows))throw new Error(d?.message||d?.detail?.message||(typeof d?.detail==='string'?d.detail:'')||'Não foi possível ler os produtos e anúncios.');
 }catch(e){error=e?.message||'Não foi possível ler os produtos e anúncios.';d=null;}
 if(seq!==pxaSeq)return;
 pxaLoading=false;pxaError=error;if(d){pxaData=d;erpPlataformasGuardar(d.plataformas_cadastro);}
 if(pxaOnTab())anuRender();
}
atualizarAoTerminar('produto_anuncio',()=>{pxaFrom=null;if(pxaOnTab())anuRender();});
// product-list.js chama quando chegam as colunas do DaVinci (Cor, Categoria de venda, Condição).
function pxaRulesArrived(){if(pxaOnTab())anuRender();}

// O SKU sem o lote de venda de cada peça (a mesma regra do ERP: listings.sku_base). .cd, .us e números
// (.20, .110, .2l) não são lote.
const PXA_LOTS=new Set(['ci','pi','ra','sa','sp']);
function pxaBase(sku){
 return String(sku??'').trim().toLowerCase().split('+').map(piece=>{
  piece=piece.trim();const dot=piece.lastIndexOf('.');
  return dot>0&&PXA_LOTS.has(piece.slice(dot+1))?piece.slice(0,dot):piece;
 }).filter(Boolean).join('+');
}
// O membro do nome de cada linha: o produto ativo de menor SKU com aquela base (como o ERP escolhe o
// nome). É por ele que a linha lê Cor, Categoria de venda e Condição.
let pxaMemberMap=new Map(),pxaMemberFrom;
function pxaMembers(){
 // 11/12/2026: fora do nível completo não há as regras do produto (Cor, Categoria de venda, Condição): sem membro.
 const produtos=anuLeve()?ERP_SEM_PRODUTOS:erpProdutos();
 if(pxaMemberFrom===produtos)return pxaMemberMap;
 pxaMemberFrom=produtos;pxaMemberMap=new Map();
 const active=produtos.filter(p=>p.kind!=='service'&&productStatusOf(p)==='active').sort((a,b)=>pxaCmp(String(a.sku),String(b.sku)));
 for(const p of active){const base=pxaBase(p.sku);if(base&&!pxaMemberMap.has(base))pxaMemberMap.set(base,p);}
 return pxaMemberMap;
}
// As linhas do ERP com os textos das colunas do DaVinci, guardadas até mudar a resposta do ERP ou o que
// muda as células da lista de Produtos (p2CellsInputs). Vazio = '' (o "(em branco)" dos filtros).
let pxaDerived=[],pxaDerivedFrom=[];
function pxaRows(){
 const from=[pxaData,...p2CellsInputs()];
 if(from.every((v,i)=>v===pxaDerivedFrom[i]))return pxaDerived;
 pxaDerivedFrom=from;
 const members=pxaMembers();
 pxaDerived=(pxaData?.rows||[]).map(r=>{
  const p=members.get(r.base)||null,c=p?p2CellsOf(p):null,condicoes=c?.condicoes||[],cor=String(c?.cor||'').trim();
  const lotes=Array.isArray(r.lotes)?r.lotes.map(String):[];
  return {...r,lotes,contas:r.contas&&typeof r.contas==='object'?r.contas:{},
   cor,categoria:String(r.categoria??'').trim(),categoria_venda:c&&c.sale_category!=='—'?String(c.sale_category||'').trim():'',
   condicoes,condicao:condicoes.join(', '),busca:pxaNorm([r.base,...lotes,r.nome].join(' '))};
 });
 return pxaDerived;
}
const pxaAccounts=()=>Array.isArray(pxaData?.contas)?pxaData.contas:[];
const pxaWithAccount=()=>new Set(pxaAccounts().map(a=>String(a.plataforma)));
// Contas, como na aba Anúncios: um nome por conta (sem diferenciar maiúscula), a grafia mais comum.
let pxaNamesList=[],pxaNamesFrom;
function pxaNames(){
 if(pxaNamesFrom===pxaData)return pxaNamesList;
 pxaNamesFrom=pxaData;
 const groups=new Map();
 for(const a of pxaAccounts()){const k=pxaLow(a.conta);if(!k)continue;const m=groups.get(k)||new Map();m.set(String(a.conta).trim(),(m.get(String(a.conta).trim())||0)+1);groups.set(k,m);}
 pxaNamesList=[...groups.values()].map(m=>[...m.entries()].sort((x,y)=>y[1]-x[1]||pxaCmp(x[0],y[0]))[0][0]).sort((a,b)=>a.localeCompare(b,'pt-BR'));
 return pxaNamesList;
}
const pxaSign=v=>{const n=anuNum(v);return n===null||n===0?'zerado':n<0?'negativo':'positivo';};
// Em que caixa de um filtro de texto a linha cai ('' = em branco); na Condição, cada uma das dela.
const pxaTextKeys=(r,key)=>key==='condicao'?(r.condicoes.length?r.condicoes:['']):[r[key]];
let pxaValues={},pxaValuesFrom;
function pxaTextOptions(key){
 const rows=pxaRows();if(pxaValuesFrom!==rows){pxaValues={};pxaValuesFrom=rows;}
 if(pxaValues[key])return pxaValues[key];
 const seen=new Set();let blank=false;
 for(const r of rows)for(const v of pxaTextKeys(r,key))if(v==='')blank=true;else seen.add(v);
 return pxaValues[key]=[...[...seen].sort((a,b)=>a.localeCompare(b,'pt-BR')).map(v=>[v,v]),...(blank?[['','(em branco)']]:[])];
}
function pxaOptions(key){
 if(key==='plataforma'){pxaPlataformasMontar();return pxaPlataformas();}
 if(key==='conta')return pxaNames().map(n=>[n,n]);
 if(key==='estoque')return ANU_STOCK;
 if(key.startsWith('vinc_'))return pxaWithAccount().has(key.slice(5))?[['com','Com anúncio vinculado'],['sem','Sem anúncio vinculado']]:[];
 return pxaTextOptions(key);
}

// As contas à vista: as que passam em Plataforma e Contas (M-810: o Equipes saiu desta aba; a cerca da
// equipe da pessoa continua no servidor). São as colunas das contas, as do Atualizar e as do Excel.
function pxaVisible(){
 const t=pxaTab,on=k=>lstFilterOn(t,k),plats=new Set(lstChecked(t,'plataforma')),names=new Set(lstChecked(t,'conta').map(pxaLow));
 return pxaAccounts().filter(a=>(!on('plataforma')||plats.has(String(a.plataforma)))&&(!on('conta')||names.has(pxaLow(a.conta))));
}
// Por plataforma, as contas à vista em A–Z (a ordem das colunas de conta na tela e no Excel).
function pxaByPlatform(visible){
 const out=new Map();
 for(const a of [...visible].sort((x,y)=>String(x.conta).localeCompare(String(y.conta),'pt-BR')||pxaCmp(String(x.integration_id),String(y.integration_id)))){const id=String(a.plataforma);if(!out.has(id))out.set(id,[]);out.get(id).push(a);}
 return out;
}
const pxaLines=(r,plataforma,byPlatform)=>(byPlatform.get(plataforma)||[]).filter(a=>r.contas[a.integration_id]).map(a=>({a,c:r.contas[a.integration_id]}));
// As colunas à vista: as marcadas no Layout, sem as plataformas desmarcadas em Plataforma.
function pxaShownColumns(){
 const platOn=lstFilterOn(pxaTab,'plataforma'),plats=new Set(lstChecked(pxaTab,'plataforma'));
 return ordemLista(PXA_ORDEM).filter(c=>pxaColumnShown(c.key)&&(!c.plataforma||!platOn||plats.has(c.plataforma)));
}
// A lista filtrada, na ordem do ERP (A–Z pela Descrição). Plataforma e Contas deixam só
// os produtos com anúncio vinculado numa conta à vista — quando eles tiram alguma conta: desmarcar só
// plataformas sem conta esconde a coluna e não muda as linhas.
function pxaMatches(visible=pxaVisible(),byPlatform=pxaByPlatform(visible)){
 const t=pxaTab,rows=pxaRows(),narrowed=visible.length<pxaAccounts().length,ids=new Set(visible.map(a=>String(a.integration_id)));
 const needle=pxaNorm(pxaQuery.trim());
 const checks=Object.keys(t.off).filter(k=>!['plataforma','conta'].includes(k)&&lstFilterOn(t,k)).map(k=>[k,t.off[k]]);
 return rows.filter(r=>{
  if(needle&&!r.busca.includes(needle))return false;
  if(narrowed&&!Object.keys(r.contas).some(id=>ids.has(id)))return false;
  for(const [key,off] of checks){
   const keys=key==='estoque'?[pxaSign(r.estoque)]:key.startsWith('vinc_')?[pxaLines(r,key.slice(5),byPlatform).length?'com':'sem']:pxaTextKeys(r,key);
   if(!keys.some(v=>!off.has(v)))return false;
  }
  return true;
 });
}

// Células: a grade da aba Anúncios (.lst-grid: centradas, códigos em letra de máquina, "…" com a dica,
// vazio "—"); a Descrição à esquerda e fixa ao rolar para o lado.
function pxaAccountTip(a,c){
 const n=Number(c.anuncios||0),parts=[`${String(a.conta).trim()} · ${pxaPlatformName(a.plataforma)}: ${plural(n,'anúncio vinculado','anúncios vinculados')}`];
 if(c.todos_virtual)parts.push(n===1?'com estoque virtual (vale o número dele, até o Estoque)':'todos com estoque virtual (vale o maior, até o Estoque)');
 return parts.join('; ')+'.';
}
// As colunas fixas. O Estoque leva data-column (o pxaPintar acha a célula por ele).
function pxaCell(col,r){
 switch(col.key){
  case 'sku':return `<td class="lst-code"${anuTip(r.lotes.length?`Lotes: ${r.lotes.join(', ')}`:'')}>${r.base?esc(r.base):ANU_DASH}</td>`;
  case 'estoque':{const n=anuNum(r.estoque),t=n===null?'':qty(n);return `<td data-column="estoque"${anuTip(t)}>${t?esc(t):ANU_DASH}</td>`;}
 }
 return anuText(r[col.key]);
}
// M-810: cada conta à vista é uma coluna de 72px; antes de cada plataforma, 16px de espaço no lugar da linha
// (a 1ª coluna dela tem 88px e o recuo .pxa-ini). Plataforma sem conta à vista: uma coluna só, com "—".
const PXA_CONTA_WIDTH=72,PXA_GRUPO_GAP=16;
const pxaGroup=(c,byPlatform)=>byPlatform.get(c.plataforma)||[];
const pxaSpan=(c,byPlatform)=>c.plataforma?Math.max(1,pxaGroup(c,byPlatform).length):1;
const pxaLargura=(c,byPlatform)=>c.plataforma?PXA_GRUPO_GAP+PXA_CONTA_WIDTH*pxaSpan(c,byPlatform):c.width;
// O número da conta (o do ERP: o Estoque da linha ou o maior virtual), com a dica; sem anúncio vinculado, "—".
function pxaContaCell(a,r,ini){
 const c=r.contas[a.integration_id],attrs=` class="pxa-n${ini?' pxa-ini':''}" data-pxa-conta="${esc(a.integration_id)}"`;
 if(!c)return `<td${attrs}>${ANU_DASH}</td>`;
 const n=anuNum(c.numero);
 return `<td${attrs} title="${esc(pxaAccountTip(a,c))}">${n===null?ANU_DASH:qty(n)}</td>`;
}
function pxaGroupCells(col,r,byPlatform){
 const contas=pxaGroup(col,byPlatform);
 return contas.length?contas.map((a,i)=>pxaContaCell(a,r,i===0)).join(''):`<td class="pxa-n pxa-ini pxa-sem-conta">${ANU_DASH}</td>`;
}
const pxaContaNome=a=>String(a.conta).trim();
// M-647: o mesmo texto salvo que Produtos, independente do Layout.
const pxaDescriptionText=r=>String(r.nome??'')||'—';
function pxaNameCell(r){
 const nome=String(r.nome??''),titulo=pxaDescriptionText(r);
 return `<td class="lst-name pxa-nome desc-inteira"${anuTip(nome)}>${esc(titulo)}</td>`;
}
// M-658: mantém o helper publicado e mede todos os produtos antes de filtrar/paginar. M-810: 260px é o mínimo.
function pxaNomeLargura(){
 return descLargura('pxa',pxaRows().map(pxaDescriptionText),PXA_NOME_WIDTH);
}
function pxaTable(rows,cols,byPlatform){
 // Sem nenhuma plataforma à vista, o cabeçalho tem uma linha só.
 const dois=cols.some(c=>c.plataforma),rs=dois?' rowspan="2"':'';
 const top=`<th class="lst-name pxa-nome" data-column="nome"${rs}>Descrição</th>${cols.map(c=>c.plataforma
  ?`<th class="pxa-grupo" data-column="${c.key}" colspan="${pxaSpan(c,byPlatform)}"${ordemTh(PXA_ORDEM,c.key)}>${esc(c.label)}</th>`
  :`<th data-column="${c.key}"${rs}${ordemTh(PXA_ORDEM,c.key)}>${esc(c.label)}</th>`).join('')}`;
 const contas=cols.filter(c=>c.plataforma).map(c=>{
  const g=pxaGroup(c,byPlatform);
  return g.length?g.map((a,i)=>`<th class="pxa-conta-th${i?'':' pxa-ini'}" data-pxa-conta="${esc(a.integration_id)}" title="${esc(`${pxaContaNome(a)} · ${pxaPlatformName(a.plataforma)}`)}">${esc(pxaContaNome(a))}</th>`).join('')
   :`<th class="pxa-conta-th pxa-ini pxa-sem-conta">${ANU_DASH}</th>`;
 }).join('');
 const width=1+cols.reduce((n,c)=>n+pxaSpan(c,byPlatform),0);
 const body=rows.map(r=>`<tr data-pxa-row="${esc(r.base)}">${pxaNameCell(r)}${cols.map(c=>c.plataforma?pxaGroupCells(c,r,byPlatform):pxaCell(c,r)).join('')}</tr>`).join('')
  ||empty(width,pxaLoading||!pxaData&&!pxaError?'Carregando os produtos…':'Nenhum produto nesta seleção.');
 const colgroup=`<col class="pxa-col-nome">${cols.map(c=>c.plataforma?Array.from({length:pxaSpan(c,byPlatform)},(_,i)=>`<col class="pxa-col-conta${i?'':' pxa-col-ini'}">`).join(''):`<col class="pxa-col-${c.key}">`).join('')}`;
 return `<div class="p2-frame p2-list-frame lst-frame pxa-frame" data-lst-frame><table class="p2-grid lst-grid pxa-grid"><colgroup>${colgroup}</colgroup><thead><tr>${top}</tr>${dois?`<tr class="pxa-contas">${contas}</tr>`:''}</thead><tbody>${body}</tbody></table></div>`;
}
// As contas à vista no formato do atualizarBotao (o contas_visiveis da aba Anúncios).
const pxaForAtualizar=visible=>visible.map(a=>({integration_id:a.integration_id,conta:a.conta,plataforma:a.plataforma,plataforma_nome:pxaPlatformName(a.plataforma),equipe:a.equipe??null}));
function productAdsPage(){
 anuLeveGarantir();pxaEnsure();if(!anuLeve())p2RulesEnsure();
 const visible=pxaVisible(),byPlatform=pxaByPlatform(visible),cols=pxaShownColumns(),matches=pxaData?pxaMatches(visible,byPlatform):[];
 // A lista encolheu (outra cópia, outro filtro) e a página passou do fim: a última que existe.
 if(pxaOffset>0&&pxaOffset>=matches.length)pxaOffset=matches.length?Math.floor((matches.length-1)/PXA_PAGE)*PXA_PAGE:0;
 const count=pxaData||pxaError?plural(matches.length,'produto','produtos'):'Carregando…';
 const aviso=pxaData?.copia?.aviso?`<p class="lst-aviso" role="note">${esc(pxaData.copia.aviso)}</p>`:'';
 const erro=pxaError?`<p class="lst-erro" role="alert">${esc(pxaError)} <button type="button" class="lst-link" data-lst-retry>Tentar de novo</button></p>`:'';
 return `<section class="native-list produto-anuncio-list">${lstBar(pxaTab,count,atualizarBotao('produto_anuncio',pxaForAtualizar(visible)))}${atualizarFaixa('produto_anuncio')}${aviso}${erro}${pxaTable(matches.slice(pxaOffset,pxaOffset+PXA_PAGE),cols,byPlatform)}${lstPager(pxaOffset,matches.length,PXA_PAGE)}</section>`;
}

// M-164 item 8: o Excel leva a lista inteira como está (busca, filtros e Layout): uma linha por produto
// e as colunas na ordem da tela (M-467); cada plataforma vira, no lugar dela, uma coluna por conta à vista
// (A–Z) com a quantidade; sem anúncio vinculado na conta, a célula fica vazia.
function pxaExcelValue(key,r){
 if(key==='sku')return r.base||'';
 if(key==='estoque')return anuNum(r.estoque);
 return r[key]||'';
}
function pxaExcel(){
 if(!pxaData){message(pxaError||'A lista ainda está carregando.',true);return;}
 const visible=pxaVisible(),byPlatform=pxaByPlatform(visible),matches=pxaMatches(visible,byPlatform);
 if(!matches.length){message('Nenhum produto nesta seleção.',true);return;}
 const cols=pxaShownColumns().flatMap(c=>c.plataforma?(byPlatform.get(c.plataforma)||[]).map(a=>({...c,conta:a.integration_id,label:`${String(a.conta).trim()} · ${pxaPlatformName(a.plataforma)}`})):c);
 const header=['Descrição',...cols.map(c=>c.label)];
 const rows=matches.map(r=>[r.nome||'',...cols.map(c=>c.conta?anuNum(r.contas[c.conta]?.numero):pxaExcelValue(c.key,r))]);
 const widths=[PXA_NOME_WIDTH,...cols.map(c=>c.width)].map(px=>Math.max(8,Math.round(px/7)));
 xlsxDownload(`produto-x-anuncio-${localDay()}.xlsx`,xlsxWorkbook('Produto x Anúncio',header,rows,{widths}));
 message(`Planilha com ${plural(matches.length,'produto','produtos')} baixada.`);
}

// M-810: a moldura rola por dentro (as duas linhas do cabeçalho grudam no alto): a altura é a que sobra da janela
// abaixo dela (menos a paginação), nunca menos de 320px. Cada desenho troca a tabela inteira: a rolagem para baixo
// volta para onde estava (como a para o lado, listings-tab.js lstFrameLeft); outra página, outra busca ou outro
// filtro voltam ao alto. A 2ª linha do cabeçalho gruda logo abaixo da 1ª (--pxa-cab1, a altura medida da 1ª).
const PXA_ALTURA_MIN=320;
let pxaFrameTop=0;
// O que fica embaixo do quadro até o fim da página, medido (a paginação com as margens dela, o espaço do fim da tela e,
// no ERP fora do DaVinci, o rodapé): o quadro cabe na janela sem a página rolar junto. De cada nível, só o que está
// desenhado embaixo dele (o que fica ao lado, solto ou escondido não conta).
function pxaAbaixo(frame){
 const px=v=>parseFloat(v)||0;let soma=0;
 for(let e=frame;e&&e.parentElement&&e.parentElement!==document.documentElement;e=e.parentElement){
  const fim=e.getBoundingClientRect().bottom;
  for(let s=e.nextElementSibling;s;s=s.nextElementSibling){const cs=getComputedStyle(s);if(cs.display!=='none'&&cs.position!=='absolute'&&cs.position!=='fixed'&&s.getBoundingClientRect().top>=fim-1)soma+=s.offsetHeight+px(cs.marginTop)+px(cs.marginBottom);}
  const p=e.parentElement,cs=getComputedStyle(p);soma+=px(cs.paddingBottom)+px(cs.borderBottomWidth)+(p===document.body?0:px(cs.marginBottom));
 }
 return soma;
}
function pxaAltura(table){
 pxaVigiar();
 // A moldura escondida dentro do DaVinci (outra tela do menu à vista) mede 0: fica a altura de antes.
 const frame=table.closest('[data-lst-frame]');if(!frame||!window.innerHeight)return;
 const first=table.tHead?.rows[0];if(first)table.style.setProperty('--pxa-cab1',`${Math.round(first.getBoundingClientRect().height)||24}px`);
 const top=frame.getBoundingClientRect().top+(window.scrollY||0);
 frame.style.maxHeight=`${Math.max(PXA_ALTURA_MIN,Math.floor(window.innerHeight-top-pxaAbaixo(frame)))}px`;
 if(pxaFrameTop)frame.scrollTop=pxaFrameTop;
}
document.addEventListener('scroll',e=>{const t=e.target;if(t&&t.nodeType===1&&t.matches('.pxa-frame[data-lst-frame]'))pxaFrameTop=t.scrollTop;},true);
addEventListener('resize',()=>{const t=pxaOnTab()&&document.querySelector('table.pxa-grid');if(t)pxaAltura(t);});
// A página mudou sem a aba ser redesenhada (o aviso do Excel aparece ou some acima do quadro, a faixa do Atualizar
// aparece ou some na barra, a moldura escondida volta a aparecer): a altura é medida de novo no quadro seguinte. Com a
// medida certa, a segunda volta não muda nada e para. O vigia começa no primeiro desenho da aba.
let pxaAlturaPedida=0,pxaVigia=null;
function pxaAlturaDeNovo(){
 if(pxaAlturaPedida)return;
 const medir=()=>{pxaAlturaPedida=0;const t=pxaOnTab()&&document.querySelector('table.pxa-grid');if(t)pxaAltura(t);};
 pxaAlturaPedida=typeof requestAnimationFrame==='function'?requestAnimationFrame(medir):setTimeout(medir,0);
}
function pxaVigiar(){
 if(pxaVigia||typeof ResizeObserver!=='function')return;
 pxaVigia=new ResizeObserver(pxaAlturaDeNovo);
 for(const id of ['notice','content']){const el=document.getElementById(id);if(el)pxaVigia.observe(el);}
}
// A aba no formato de lstT() (listings-tab.js): a barra, o Layout e os cliques são os da aba Anúncios.
const pxaTab={
 escopo:'produto_anuncio',barId:'produto-anuncio-bar',ordem:PXA_ORDEM,barFilters:['plataforma','conta'],get columns(){return ordemLista(PXA_ORDEM);},filterNames:pxaFilterNames,off:pxaOff,
 // O "Filtrar" do Layout: os textos, o Estoque e as plataformas com conta (sem conta: "—", sem filtro).
 get layoutFilters(){
  const out=Object.fromEntries([...PXA_TEXT_FILTERS,'estoque'].map(k=>[k,[k]]));
  pxaPlataformasMontar();
  for(const id of pxaWithAccount())if(pxaColumns.some(c=>c.plataforma===id))out[`plat_${id}`]=[`vinc_${id}`];
  return out;
 },
 options:pxaOptions,shown:pxaColumnShown,set:pxaColumnSet,
 query:()=>pxaQuery,search(value){pxaQuery=value;pxaOffset=0;pxaFrameTop=0;if(pxaOnTab())anuRender();},
 changed(){pxaOffset=0;pxaFrameTop=0;},page(step){pxaOffset=Math.max(0,pxaOffset+PXA_PAGE*step);pxaFrameTop=0;},
 excel:()=>pxaExcel(),excelBusy:()=>false,excelTitle:'Baixar a lista como está (Layout, filtros e busca): uma linha por produto e uma coluna por conta, com a quantidade',
 retry(){pxaFrom=null;pxaError='';},
 minWidth(){const byPlatform=pxaByPlatform(pxaVisible());return pxaNomeLargura()+pxaShownColumns().reduce((n,c)=>n+pxaLargura(c,byPlatform),0);},
 ajustar(table){const col=table.querySelector('col.pxa-col-nome');if(col)col.style.width=`${pxaNomeLargura()}px`;pxaAltura(table);},
};

// ─── M-300 item 4 (02/12/2026): o Estoque acompanha a rota leve do saldo ─────────────────────────────
// A rota leve (product-stock.js, stockChangesApply) avisa os SKUs que mudaram. O Estoque desta aba é a
// conta do ERP por linha (cada lote uma vez, o número da lista de Produtos) e, por conta, o número dela
// (o maior virtual até o Estoque): a tela não refaz essa conta. Com a aba à vista e algum lote (ou kit)
// de uma linha lida, relê GET /api/erp-local/produto-anuncio — no máximo uma vez a cada 15 s, como a
// Movimentação — e troca no lugar só o Estoque e o número de cada conta das linhas desses SKUs, sem
// redesenhar: foco, rolagem, seleção, menu, filtros e página ficam (a linha que sairia por um filtro do
// Estoque fica até o próximo desenho, como na lista de Produtos). Erro: fica o que estava, sem aviso.
// Fora da aba, a lista fica para ser lida inteira ao voltar (abrir a aba já é desenho).
const PXA_RELER_MS=15000;
let pxaRelidoEm=-Infinity,pxaRelerTimer=0,pxaRelerBases=new Set(),pxaRelerSeq=0;
function pxaBasesOf(skus){
 const rows=Array.isArray(pxaData?.rows)?pxaData.rows:[],have=new Set(rows.map(r=>r.base)),lots=new Map(),out=new Set();
 for(const r of rows)for(const l of Array.isArray(r.lotes)?r.lotes:[])lots.set(String(l).toLowerCase(),r.base);
 for(const sku of skus||[]){const k=String(sku).toLowerCase(),base=lots.get(k)??pxaBase(k);if(have.has(base))out.add(base);}
 return out;
}
function pxaSaldoMudou(skus){
 if(!pxaData)return;
 const bases=pxaBasesOf(skus);if(!bases.size)return;
 if(!pxaOnTab()){pxaFrom=null;return;}
 for(const b of bases)pxaRelerBases.add(b);
 if(!pxaRelerTimer)pxaRelerTimer=setTimeout(pxaReler,Math.max(0,pxaRelidoEm+PXA_RELER_MS-Date.now()));
}
async function pxaReler(){
 pxaRelerTimer=0;
 const bases=pxaRelerBases;pxaRelerBases=new Set();
 if(!pxaOnTab()){pxaFrom=null;return;}
 // Lendo a lista inteira agora: ela já traz o novo.
 if(!pxaData||pxaLoading)return;
 pxaRelidoEm=Date.now();
 const lido=pxaData,leitura=pxaSeq,seq=++pxaRelerSeq;
 let d=null;
 try{const r=await fetch(anuRota('produto-anuncio'),{headers:{Accept:'application/json'}});d=await r.json().catch(()=>null);if(!r.ok||!d||!Array.isArray(d.rows))d=null;}catch(_){d=null;}
 // Outra leitura (a lista inteira, o Atualizar) ou outra releitura depois desta: a resposta não vale.
 if(!d||seq!==pxaRelerSeq||leitura!==pxaSeq||pxaData!==lido)return;
 const novas=new Map(d.rows.map(r=>[r.base,r])),mudou=[];
 for(const r of lido.rows){
  const n=bases.has(r.base)?novas.get(r.base):null;if(!n)continue;
  let troca=false;
  if(anuNum(r.estoque)!==anuNum(n.estoque)){r.estoque=n.estoque;troca=true;}
  for(const [id,c] of Object.entries(r.contas&&typeof r.contas==='object'?r.contas:{})){
   const nc=n.contas?.[id];if(c&&nc&&anuNum(c.numero)!==anuNum(nc.numero)){c.numero=nc.numero;troca=true;}
  }
  if(troca)mudou.push(r);
 }
 if(!mudou.length)return;
 pxaDerivedFrom=[];// as linhas com os textos do DaVinci (filtros, Excel) refazem na próxima vez
 if(pxaOnTab())pxaPintar(mudou);
}
// As células Estoque e das contas destas linhas, refeitas no lugar (só as que mudaram). M-810: cada uma é achada
// pelo que ela é (data-column="estoque", data-pxa-conta="<integration_id>"), não pela posição do cabeçalho (que
// tem duas linhas e várias colunas por plataforma).
function pxaPintar(rows){
 const table=document.querySelector('table.pxa-grid');if(!table)return;
 const contas=new Map(pxaVisible().map(a=>[String(a.integration_id),a])),estoque=pxaColumns.find(c=>c.key==='estoque');
 const troca=(td,html)=>{const t=document.createElement('table');t.innerHTML=`<tbody><tr>${html}</tr></tbody>`;const novo=t.querySelector('td');if(novo&&novo.outerHTML!==td.outerHTML)td.replaceWith(novo);};
 for(const r of rows){
  const tr=table.querySelector(`tr[data-pxa-row="${anuSel(r.base)}"]`);if(!tr)continue;
  const linha={estoque:r.estoque,contas:r.contas&&typeof r.contas==='object'?r.contas:{}};
  const td=tr.querySelector(':scope>td[data-column="estoque"]');if(td&&estoque)troca(td,pxaCell(estoque,linha));
  for(const cell of tr.querySelectorAll(':scope>td[data-pxa-conta]')){
   const a=contas.get(cell.dataset.pxaConta);if(a)troca(cell,pxaContaCell(a,linha,cell.classList.contains('pxa-ini')));
  }
 }
}
