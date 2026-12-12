'use strict';
// M-30 (Produtos 2, 24/11/2026): no lugar do funil, uma barra só — Buscar | Estoque | Tags |
// Categoria | Situação — no visual e no jeito dos filtros Plataforma/Contas da Tabela de Preços:
// caixas de marcar, "Marcar todas · Limpar", "(N)" com filtro parcial e tudo marcado = sem filtro.
// Cada filtro guarda o que foi DESMARCADO; cada opção é uma fatia (todo produto cai em uma), então
// tudo marcado mostra a lista de antes: ativos e inativos, últimos incluídos primeiro, sem os
// excluídos. Tags e Categoria vêm de Cadastros › Produtos do DaVinci (M-29).
// M-40/M-41/M-45…M-47 (25/11/2026): a barra ganha, depois de Situação, Excel ▾, Atualizar e
// Configuração ▾ e, no fim, "Selecionar todos", a lixeira e "N produtos · N selecionados" (o que
// morava na linha de ferramentas e no painel da direita, que saíram da tela).
// M-115/M-116 (27/11/2026): Layout ▾ logo antes do Excel — escolhe as colunas e filtra por coluna.
// M-231 (02/12/2026): Incluir ▾ entre Configuração e "Selecionar todos" (só administrador); o "Abaixo do
// mínimo" saiu da lista (catalog.js). M-742 (10/12/2026): o item é "Novo produto" (o Copiar produto saiu).
// M-629 (07/12/2026): sai o botão Categoria da barra (Buscar | Estoque | Tags | Situação). A categoria do produto
// filtra só pelo "Filtrar" da coluna "Produto categoria" do Layout (chave 'category', p2LayoutOff.category, que já
// existia). O estado do botão antigo não existe mais: ninguém fica com um filtro de categoria escondido.
let catalogUnchecked={stock:new Set(),tag:new Set(),situation:new Set()},catalogMenu='';
const CATALOG_NONE='__sem';
const catalogFilterLabels={stock:'Estoque',tag:'Tags',situation:'Situação'};
// As listas oficiais moram no DaVinci (Cadastros › Produtos). O ERP abre no mesmo endereço, atrás do
// mesmo login, então a tela as lê direto da API principal com o cookie da pessoa (só leitura). Sem
// resposta (ERP aberto fora do DaVinci, API fora do ar), valem as listas iniciais do pedido.
// Lidas de novo a cada state novo (o de cada minuto no modo consulta e o Atualizar) e quando a
// pessoa volta ao quadro (foco): o quadro fica carregado enquanto ela anda pelo DaVinci, e a tag ou
// categoria cadastrada lá tem de aparecer aqui. Redesenha só se a lista mudou e ninguém digita.
const catalogListDefaults={categorias:['Acessórios','Celular','Celular Kit','Eletro','Eletro Kit','Insumos','Mala','Mala Kit'],tags_envio:['.cd','.ci','.pi','.ra','.sa','.sp']};
let catalogLists=null,catalogListsFor;
async function loadCatalogLists(){
 catalogListsFor=stateAt;
 let next;
 try{
  const r=await fetch('/api/produto-cadastros/listas',{credentials:'same-origin',headers:{Accept:'application/json'}});
  const d=r.ok?await r.json():null;
  if(d&&Array.isArray(d.categorias)&&Array.isArray(d.tags_envio))next={categorias:d.categorias.map(String),tags_envio:d.tags_envio.map(String),tags_produtos:d.tags_produtos};
 }catch(_){}
 if(!next||JSON.stringify(next)===JSON.stringify(catalogLists))return;
 p2TagsTrocam(next);
 // M-366: com o cadastro aberto, só a aba Envio e o Código (SKU) mudam com as tags; o digitado fica.
 if(editingProduct)productTagsChegaram();
 if(state&&page==='products'&&!editingProduct&&!document.activeElement?.matches?.('#catalog-search [name=query],[data-bar-menu-box] input,[data-bar-menu-box] select'))render();
}
// Uma leitura por estado lido: a lista e, desde a M-366, o cadastro chamam ao desenhar.
function catalogListsAgora(){
 if(catalogListsCedo)catalogListsFor=stateAt;
 catalogListsCedo=false;
 if(catalogListsFor!==stateAt)loadCatalogLists();
}
// M-363 (03/12/2026): a 1ª leitura da tela Estoque (app.js, refresh) pede as tags junto com o state, para a
// lista já nascer com uma linha por número: o 1º desenho espera por elas até 3 s. Sem resposta, cada código
// na sua linha até elas chegarem (o render acima). `catalogListsCedo`: essa leitura vale pela do 1º desenho.
const P2_TAGS_ESPERA=3000;
let catalogListsCedo=false;
function p2TagsAntes(){
 if(state||catalogLists||!stockNaTelaEstoque())return null;
 let fim;catalogListsCedo=true;
 return Promise.race([loadCatalogLists().then(()=>{if(!catalogLists)catalogListsCedo=false;}),new Promise(r=>{fim=setTimeout(r,P2_TAGS_ESPERA);})]).finally(()=>clearTimeout(fim));
}
window.addEventListener('focus',()=>{if(page==='products'&&productsView!=='movimentacao'&&productsView!=='conferencia'&&state)loadCatalogLists();}); // M-256: a aba Movimentação não lê /api/produto-* (07/12/2026, M-634: nem a Conferência)
// Em ordem alfabética; guardadas até a lista mudar (o filtro passa por milhares de produtos).
let catalogSorted={},catalogSortedFrom;
function catalogListOf(key){
 if(catalogSortedFrom!==catalogLists){catalogSorted={};catalogSortedFrom=catalogLists;}
 return catalogSorted[key]??=[...(catalogLists?.[key]??catalogListDefaults[key])].sort((a,b)=>a.localeCompare(b,'pt-BR'));
}
let catalogCategoryNames=new Map(),catalogCategoryFrom;
function catalogCategoryNamesOf(){
 if(catalogCategoryFrom!==state.categories){catalogCategoryFrom=state.categories;catalogCategoryNames=new Map((state.categories||[]).map(c=>[c.id,c.name]));}
 return catalogCategoryNames;
}
const productStatusOf=p=>p.details?.status||'active';
const hasComposition=p=>p.kind==='kit'||!!p.structure?.components?.length;
function productAvailable(p){const rows=(p.balances||[]).filter(b=>b.in_total!==false);return !rows.length||rows.some(b=>b.available===null)?null:rows.reduce((sum,b)=>sum+Number(b.available),0);}
// A tag de envio do SKU (a da lista Tag de envio em que o SKU, minúsculo, termina; se duas servirem,
// a mais longa) e a base (o SKU sem ela): z2819 → base z2819, sem tag. Mesma regra do filtro Tags e
// da conferência do servidor no Transferir (mesma numeração, tag diferente).
function skuTag(sku){const s=String(sku).toLowerCase();return catalogListOf('tags_envio').map(t=>String(t).toLowerCase()).filter(t=>t&&s.endsWith(t)).sort((a,b)=>b.length-a.length)[0]||'';}
function skuBase(sku){const s=String(sku).toLowerCase(),t=skuTag(s);return t?s.slice(0,-t.length):s;}
// M-139 (28/11/2026): as palavras do Estoque viraram Negativo / Positivo / Zerado (antes "Menor que
// zero", "Maior que zero", "Igual a zero") nos três lugares que usam esta lista: o botão Estoque da
// barra, o "Filtrar" da linha Estoque do Layout e a coluna Estoque do menu Excel. A ordem e as chaves
// (N, P, Z) continuam; "Zerado" segue com o serviço e o saldo desconhecido (a célula "—").
// M-371 (03/12/2026): no Estoque, uma caixa por linha do quadro (Geral e cada tag) e tipo: ".sp|Z"; Geral, "|Z".
const P2_TIPOS=[['N','Negativo'],['P','Positivo'],['Z','Zerado']],p2EstoqueLinhas=()=>[['','Geral'],...p2StockTags().map(t=>[t,t])];
function catalogFilterOptions(key){
 if(key==='stock')return p2EstoqueLinhas().flatMap(([l,nome])=>P2_TIPOS.map(([t,tipo])=>[`${l}|${t}`,`${nome}: ${tipo}`]));
 if(key==='situation')return [['active','Ativo'],['inactive','Inativo']];
 if(key==='tag')return [...catalogListOf('tags_envio').map(t=>[t,t]),[CATALOG_NONE,'Sem tag']];
 return [...catalogListOf('categorias').map(c=>[c,c]),[CATALOG_NONE,'Sem categoria']];
}
// A tag como está escrita em Cadastros (.DV), a da opção do filtro; as do product-number.js são minúsculas.
const p2TagNaLista=tag=>catalogListOf('tags_envio').find(t=>t.trim().toLowerCase()===tag);
// Em que fatia de cada filtro o produto cai (o Estoque é o quadro da M-371, p2EstoquePassa). Tag: o fim do SKU (dg105.sp e dg105.sp+a001.sp têm .sp); sem tag no
// código, a Tag de envio do cadastro (M-463, numeroTagGravada), senão Sem tag. Categoria:
// a que o produto já tem na base do ERP, pelo nome; nome fora da lista = Sem categoria.
function productFilterKeys(p,key,categoryNames){
 if(key==='situation')return [productStatusOf(p)];
 if(key==='tag'){const sku=String(p.sku).toLowerCase(),hits=catalogListOf('tags_envio').filter(t=>t&&sku.endsWith(t.toLowerCase()));return hits.length?hits:[p2TagNaLista(numeroTagGravada(sku))||CATALOG_NONE];}
 const name=String(categoryNames.get(p.category?.id)||'').toLowerCase(),hit=name&&catalogListOf('categorias').find(c=>c.toLowerCase()===name);
 return [hit||CATALOG_NONE];
}
// M-371 (03/12/2026): o quadro do Estoque (Layout, barra e Excel: um estado só, catalogUnchecked.stock). O que
// filtra agora: null = nada; [] = nada marcado (lista vazia); senão, as linhas com uma ou duas marcas,
// [tag ou '' (Geral), tipos marcados]. A de três marcas não filtra, nem a sem marca quando outra tem.
let p2EstoqueGuardado=null,p2EstoqueDe=[];
function p2EstoqueFiltro(){
 const off=catalogUnchecked.stock;
 if(p2EstoqueDe[0]!==off||p2EstoqueDe[1]!==catalogLists){
  p2EstoqueDe=[off,catalogLists];
  const marcas=p2EstoqueLinhas().map(([l])=>[l,P2_TIPOS.map(([t])=>t).filter(t=>!off.has(`${l}|${t}`))]),filtram=marcas.filter(([,m])=>m.length===1||m.length===2);
  p2EstoqueGuardado=filtram.length||marcas.every(([,m])=>!m.length)?filtram:null;
 }
 return p2EstoqueGuardado;
}
// O produto (o número inteiro) precisa passar em toda linha que filtra: Geral = o Total; tag = a célula dela (sem
// a tag, não passa); desconhecido = Zerado. Com tag filtrando, só passa o código da célula dela: é o que a linha
// da lista leva e o que a lixeira, o Alterar em massa, a troca da tag e o Excel alcançam.
function p2EstoquePassa(p){
 const filtro=p2EstoqueFiltro();if(!filtro)return true;
 const grupo=p2Grupo(p),tags=filtro.filter(([l])=>l),tipo=n=>n<0?'N':n>0?'P':'Z';
 if(!filtro.length||tags.length&&!tags.some(([l])=>grupo?.tags[l]?.sku===p.sku))return false;
 const saldos=grupo?numeroSaldos(grupo):{tags:{},total:{disponivel:productAvailable(p)}};
 return filtro.every(([l,tipos])=>{const s=l?saldos.tags[l]:saldos.total;return !!s&&tipos.includes(tipo(s.disponivel));});
}
// Mudou a lista de tags de Cadastros: a que chega entra marcada e a que sai leva o filtro dela (se só ela tinha
// marca, fica tudo marcado). Mudou o que filtra: página 1 e sem seleção, como numa troca feita pela pessoa.
function p2TagsTrocam(listas){
 const opcoes=()=>new Set(catalogFilterOptions('stock').map(([v])=>v)),filtro=()=>JSON.stringify(p2EstoqueFiltro()),havia=opcoes(),antes=filtro();
 catalogLists=listas;
 const ha=opcoes(),off=new Set([...catalogUnchecked.stock].filter(v=>havia.has(v)&&ha.has(v)));
 catalogUnchecked.stock=off.size===ha.size&&antes!=='[]'?new Set():off;
 if(filtro()!==antes){catalogOffset=0;productSelection.clear();}
}
function p2EstoqueQuadro(){
 const off=catalogUnchecked.stock;
 return `<div class="catalog-bar-menu-head"><button type="button" data-layout-filter-all="stock">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-layout-filter-none="stock">Limpar</button></div><div class="p2-estoque"><span></span>${P2_TIPOS.map(([,tipo])=>`<b>${tipo}</b>`).join('')}${p2EstoqueLinhas().map(([l,nome])=>`<span>${esc(nome)}</span>${P2_TIPOS.map(([t,tipo])=>`<label><input type="checkbox" data-layout-value="stock" value="${esc(l)}|${t}" aria-label="${esc(nome)}: ${tipo}" ${off.has(`${l}|${t}`)?'':'checked'}></label>`).join('')}`).join('')}</div>`;
}
// Passa nos filtros (fatias desmarcadas em `off`, por filtro) e no quadro do Estoque; o excluído nunca passa.
function productPassesSlices(p,off,categoryNames,keysOf=productFilterKeys){
 if(productStatusOf(p)==='deleted')return false;
 for(const key of Object.keys(off))if(key!=='stock'&&off[key].size&&!keysOf(p,key,categoryNames).some(k=>!off[key].has(k)))return false;
 return p2EstoquePassa(p);
}
// M-363: as fatias da lista e do Excel: o .cd de Tags traz também a mala e o eletro sem tag no código
// (product-number.js), que seguem nas fatias de antes.
function p2ListKeys(p,key,categoryNames){
 const keys=productFilterKeys(p,key,categoryNames),grupo=key==='tag'?p2Grupo(p):null;
 if(!grupo)return keys;
 const c=grupo.codigos.find(c=>c.sku===p.sku);
 return c.tag&&!c.escrita?[...keys,p2TagNaLista(c.tag)]:keys;
}
// M-116: e nos filtros por coluna do menu Layout (p2LayoutPasses), junto com a busca e a barra.
function productFilterMatches(p,categoryNames=catalogCategoryNamesOf()){return productPassesSlices(p,catalogUnchecked,categoryNames,p2ListKeys)&&p2LayoutPasses(p);}
function sortCatalog(rows){return [...rows].sort((a,b)=>(b.position||0)-(a.position||0));}
// M-363 (03/12/2026): a lista tem UMA linha por número do produto (a função única, product-number.js), no
// lugar do 1º código dela. A busca e os filtros continuam por código: a linha aparece se algum passa e leva só
// os que passaram (`codigos`), que são os únicos que a caixinha e os comandos em massa alcançam. Os números
// são do produto inteiro (`grupo`; `todos` = os códigos dele). `p` = o código principal (o 1º ativo da linha
// ou o 1º): o das outras colunas e o que a Descrição abre. Sem as tags de Cadastros, cada código na sua linha.
function p2Grupo(p){
 const n=produtosPorNumero();if(!n.tags.length)return null;
 const tem=g=>g?.codigos.some(c=>c.sku===p.sku),g=n.porCodigo.get(String(p.sku).trim().toLowerCase());
 return tem(g)?g:n.grupos.find(tem)||null;
}
function p2Linhas(matches=catalogMatches()){
 const linhas=[],porGrupo=new Map();
 for(const p of matches){
  const grupo=p2Grupo(p);let l=grupo&&porGrupo.get(grupo);
  if(!l){l={grupo,codigos:[]};linhas.push(l);if(grupo)porGrupo.set(grupo,l);}
  l.codigos.push(p);
 }
 for(const l of linhas){l.p=l.codigos.find(p=>productStatusOf(p)==='active')||l.codigos[0];l.todos=l.grupo?l.grupo.codigos.map(c=>c.sku):[l.p.sku];}
 return linhas;
}
// A página de 100 linhas; `p2Pagina` guarda a que está na tela (a caixinha, "Selecionar todos" e o quadro de
// estoque leem dela). As tags chegaram e as linhas diminuíram: a última página que existe.
let p2Pagina=[];
function p2PaginaDe(linhas){
 if(catalogOffset&&catalogOffset>=linhas.length)catalogOffset=Math.max(0,Math.ceil(linhas.length/100)-1)*100;
 return linhas.slice(catalogOffset,catalogOffset+100);
}
const p2PaginaCodigos=()=>p2Pagina.flatMap(l=>l.todos);
// Os códigos marcados que os comandos em massa alcançam: só os que passam AGORA na busca e nos filtros (em
// todas as páginas). O que um filtro ou a busca escondeu nunca vai, mesmo marcado antes.
function productSelected(matches=catalogMatches()){
 if(!productSelection.size)return [];
 const passou=new Set(matches.map(p=>p.sku));return [...productSelection].filter(sku=>passou.has(sku));
}
// "dg054.ci, dg054.sp" (A–Z); depois de 10, "e mais N".
function p2Codigos(skus){
 const s=[...skus].sort((a,b)=>a.localeCompare(b,'pt-BR',{numeric:true}));
 return s.slice(0,10).join(', ')+(s.length>10?` e mais ${qty(s.length-10)}`:'');
}
const lucide=(size,paths)=>`<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
const catalogBarIcons={search:'<svg class="catalog-bar-lupa" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>',down:lucide(12,'<path d="m6 9 6 6 6-6"/>'),
 download:lucide(16,'<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/>'),
 refresh:lucide(16,'<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>'),
 gear:lucide(16,'<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>'),
 plus:lucide(16,'<path d="M5 12h14"/><path d="M12 5v14"/>'),
 trash:lucide(16,'<path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/><line x1="10" x2="10" y1="11" y2="17"/><line x1="14" x2="14" y1="11" y2="17"/>')};
// M-371: "Estoque (1)" = quantas linhas do quadro filtram; com filtro, o botão fica cheio, como o Layout.
function catalogFilterLabel(key){
 if(key==='stock'){const filtro=p2EstoqueFiltro();return filtro?`${catalogFilterLabels.stock} (${filtro.length})`:catalogFilterLabels.stock;}
 const options=catalogFilterOptions(key),checked=options.filter(([v])=>!catalogUnchecked[key].has(v)).length;
 return checked<options.length?`${catalogFilterLabels[key]} (${checked})`:catalogFilterLabels[key];
}
function catalogFilterMenu(key){
 const off=catalogUnchecked[key],open=catalogMenu===key;
 const menu=open?`<div class="catalog-bar-menu" data-catalog-menu-box="${key}" role="group" aria-label="${catalogFilterLabels[key]}">${key==='stock'?p2EstoqueQuadro():`<div class="catalog-bar-menu-head"><button type="button" data-catalog-all="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-catalog-none="${key}">Limpar</button></div><div class="catalog-bar-options">${catalogFilterOptions(key).map(([v,t])=>`<label><input type="checkbox" data-catalog-option="${key}" value="${esc(v)}" ${off.has(v)?'':'checked'}>${esc(t)}</label>`).join('')}</div>`}</div>`:'';
 return `<div class="catalog-bar-filter"><button type="button" class="catalog-bar-button${key==='stock'&&p2EstoqueFiltro()?' is-filtered':''}" data-catalog-menu="${key}" aria-haspopup="true" aria-expanded="${open}">${esc(catalogFilterLabel(key))}${catalogBarIcons.down}</button>${menu}</div>`;
}
// Os botões novos não levam data-catalog-menu (esse marca só os quatro filtros): o menu aberto da
// barra é um só — o de um filtro (catalogMenu) ou o Excel/Configuração (productBarMenu).
let productBarMenu='';
const plural=(n,one,many)=>`${qty(n)} ${n===1?one:many}`;
function productFilterBar(matches=catalogMatches(),linhas=p2Linhas(matches)){
 catalogListsAgora();
 return `<form id="catalog-search" class="catalog-bar" role="search"><label class="catalog-bar-search">${catalogBarIcons.search}<input name="query" value="${esc(catalogQuery)}" placeholder="Buscar por SKU ou descrição..." aria-label="Buscar por SKU ou descrição" autocomplete="off"></label>${['stock','tag','situation'].map(catalogFilterMenu).join('')}${productLayoutMenu()}${productExcelMenu()}<button type="button" class="catalog-bar-button catalog-bar-primary" data-products-refresh title="Ler de novo os produtos e o estoque">${catalogBarIcons.refresh}Atualizar</button>${productConfigMenu(productSelected(matches))}${productIncludeMenu()}${productSelectionTools(linhas)}</form>`;
}
// "Selecionar todos" marca os da página (como a caixa da linha de ferramentas que saiu); a seleção
// vale entre páginas e o × da contagem tira tudo de uma vez.
// M-363: "produtos" e "selecionados" contam linhas (marcada inteira ou em parte).
function productSelectionTools(linhas){
 const rows=p2PaginaDe(linhas),marcado=p=>productSelection.has(p.sku),n=linhas.filter(l=>l.codigos.some(marcado)).length,all=rows.length>0&&rows.every(l=>l.codigos.every(marcado));
 return `<div class="catalog-bar-end"><label class="catalog-bar-check"><input type="checkbox" id="products-all" ${all?'checked':''}>Selecionar todos</label><button type="button" class="catalog-bar-button catalog-bar-icon" data-product-delete ${n?'':'disabled'} aria-label="Excluir selecionados" title="Excluir selecionados">${catalogBarIcons.trash}</button><span class="catalog-bar-count" data-product-count>${plural(linhas.length,'produto','produtos')} · ${plural(n,'selecionado','selecionados')}${productSelection.size?'<button type="button" data-product-selection-clear aria-label="Limpar seleção" title="Limpar seleção">×</button>':''}</span></div>`;
}
// Fechar sem redesenhar: o mesmo clique ainda segue para o que foi clicado fora da caixinha.
function closeCatalogMenu(){catalogMenu='';document.querySelector('[data-catalog-menu-box]')?.remove();document.querySelectorAll('[data-catalog-menu]').forEach(b=>b.setAttribute('aria-expanded','false'));}
// O menu aberto cabe na janela: preso pela direita do botão (CSS); se ainda passar de uma borda (barra
// quebrada numa tela estreita), desliza até ficar a 8px dela. Chamado depois de cada render.
// M-371 (03/12/2026): o do botão Estoque também (a grade dele não cabe à direita do botão no celular).
function fitBarMenu(){
 p2LayoutScrollBack();
 const box=document.querySelector('[data-bar-menu-box],[data-catalog-menu-box=stock]');if(!box)return;
 box.style.transform='';
 const r=box.getBoundingClientRect(),w=document.documentElement.clientWidth;if(!r.width||!w)return;
 let dx=0;if(r.right>w-8)dx=w-8-r.right;if(r.left+dx<8)dx=8-r.left;
 if(dx)box.style.transform=`translateX(${Math.round(dx)}px)`;
}
addEventListener('resize',fitBarMenu);
// Fechar o menu Configuração descarta a chave do preço guardada nele (abrir de novo = envio novo).
function closeProductBarMenu(){if(productBarMenu==='config')actionKeysDrop(bulkScope);productBarMenu='';document.querySelector('[data-bar-menu-box]')?.remove();document.querySelectorAll('[data-bar-menu]').forEach(b=>b.setAttribute('aria-expanded','false'));}
function catalogFilterChanged(focus){
 catalogOffset=0;productSelection.clear();render();
 if(focus)[...document.querySelectorAll(`[data-catalog-option="${focus[0]}"]`)].find(i=>i.value===focus[1])?.focus();
}

// M-41: Excel ▾ → "Baixar em Excel". A escolha não depende da busca nem dos filtros da tela: sai o que atende às
// colunas do menu ao mesmo tempo (dentro da coluna, qualquer opção), sem os excluídos. M-371: o Estoque é o quadro
// da lista (o mesmo estado). M-460 (04/12/2026): entra a Situação, que abre só com Ativo; as outras, tudo marcado.
// M-629: a coluna do menu (e a do arquivo) chama-se "Produto categoria", como a do Layout.
const excelColumns=[['category','Produto categoria'],['tag','Tag'],['stock','Estoque'],['situation','Situação']];
const excelInicio=()=>({category:new Set(),tag:new Set(),situation:new Set(['inactive'])});
let excelOnlySelected=false,excelOff=excelInicio();
function productExcelMenu(){
 const open=productBarMenu==='excel';
 const menu=open?`<div class="catalog-bar-menu catalog-bar-menu-wide" data-bar-menu-box="excel" role="group" aria-label="Baixar em Excel"><div class="catalog-bar-menu-title">Baixar em Excel</div><label class="catalog-bar-line"><input type="checkbox" data-excel-selected ${excelOnlySelected?'checked':''}>Só os itens selecionados (${qty(p2Linhas(excelMarcados()).length)})</label><p class="catalog-bar-note">Ou escolha o que baixar:</p><div class="catalog-bar-columns${excelOnlySelected?' is-off':''}">${excelColumns.map(([key,label])=>`<div class="catalog-bar-column" data-excel-column="${key}"><strong>${label}</strong>${key==='stock'?p2EstoqueQuadro():`<div class="catalog-bar-menu-head"><button type="button" data-excel-all="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-excel-none="${key}">Limpar</button></div><div class="catalog-bar-options">${catalogFilterOptions(key).map(([v,t])=>`<label><input type="checkbox" data-excel-option="${key}" value="${esc(v)}" ${excelOff[key].has(v)?'':'checked'}>${esc(t)}</label>`).join('')}</div>`}</div>`).join('')}</div><div class="catalog-bar-menu-foot"><span>Tudo marcado = lista inteira</span><button type="button" class="catalog-bar-button catalog-bar-primary" data-excel-download>Baixar</button></div></div>`:'';
 return `<div class="catalog-bar-filter" data-bar-menu-wrap><button type="button" class="catalog-bar-button" data-bar-menu="excel" aria-haspopup="true" aria-expanded="${open}">${catalogBarIcons.download}Excel${catalogBarIcons.down}</button>${menu}</div>`;
}
const excelMarcados=()=>state.products.filter(p=>productSelection.has(p.sku)&&productStatusOf(p)!=='deleted');
// M-460: uma linha por número, como a lista.
function excelLinhas(){
 const names=catalogCategoryNamesOf();
 return p2Linhas(sortCatalog(excelOnlySelected?excelMarcados():state.products.filter(p=>productPassesSlices(p,excelOff,names,p2ListKeys))));
}
// M-460: o Custo da lista; no composto, a soma das peças (a conta da aba Estrutura, p2PartFigures). Peça sem custo
// (o ERP guarda vazio ou zero): o do próprio kit.
function excelCusto(p){
 const pecas=p.kind==='kit'?(p.components||[]).map(c=>p2PartFigures(c.sku,c.quantity)):[];
 const soma=pecas.length&&pecas.every(f=>f.cost>0)?pecas.reduce((n,f)=>n+f.total,0):p.cost_price;
 const centavos=p2CostCents(soma);return centavos===null?'—':centavos/100;
}
// As tags do número, como nas colunas de estoque (com tag filtrando no Estoque, só as dos códigos que a linha leva);
// sem nenhuma, "—" (M-463).
function excelTags({grupo,codigos},names){
 const daLinha=p2EstoqueFiltro()?.some(([tag])=>tag);
 const tags=grupo?grupo.codigos.filter(c=>!daLinha||codigos.some(p=>p.sku===c.sku)).map(c=>c.tag):codigos.flatMap(p=>productFilterKeys(p,'tag',names));
 return [...new Set(tags)].filter(t=>t&&t!==CATALOG_NONE).sort().join(' ')||'—';
}
// M-487 (05/12/2026): todos os campos da ficha do produto, na ordem dos blocos dela, com o nome do bloco na linha de
// cima do cabeçalho. O campo por código é o do 1º código ativo do número (`l.p`). As colunas que já iam no arquivo
// (M-460) continuam com o mesmo valor; nas novas, vazio = "—".
const excelTexto=v=>String(v??'').trim();
// M-494 (05/12/2026): a regra de toda célula de dado, no fim da montagem (vale também para coluna nova e para as do
// DaVinci sem resposta): vazio, nulo ou só espaços sai "—"; o 0 continua 0.
const excelCelula=v=>v===null||v===undefined||(typeof v==='number'?!Number.isFinite(v):!xlsxText(v).trim())?'—':v;
// "20.000" → 20; vazio ou zero = "—".
const excelMedida=v=>{const n=p2Numero(v);return n>0?n:'—';};
// "2 b001.12 + 1 b001.18", na ordem da aba Estrutura (só o composto tem a aba).
function excelPecas(p){
 if(p.kind!=='kit')return '—';
 return p2StructureOrder(p.sku,productStructureOf(p).components||[]).map(c=>{const q=Number(p2Decimal(c.quantity));return `${Number.isFinite(q)?p2Casas(q,3):excelTexto(c.quantity)} ${c.sku}`;}).join(' + ')||'—';
}
// Estoque, Reservado e Disponível de cada tag e do Total (M-300: sem o lançamento provisório da tela): o simples, como a
// aba Envio do cadastro.
// 12/12/2026, Eduardo: o composto, como na lista (não como a aba Envio, que no kit segue com o saldo do servidor) —
// em cada tag, quantos kits as peças daquele armazém montam (numeroKitSaldos; Estoque = Disponível = esse número,
// Reservado 0) e o Total, a soma; onde a lista dá "—", as três colunas saem "—". Sem as tags de Cadastros (sem
// armazém para olhar), o composto segue "—".
function excelSaldos({grupo,p}){
 if(!grupo)return hasComposition(p)?{tags:{},total:null}:{tags:{},total:numeroSaldo(p)};
 if(!grupo.kit)return numeroSaldos(grupo);
 const k=numeroKitSaldos(grupo,productAvailable);
 return {tags:Object.fromEntries(Object.entries(k.tags).map(([t,v])=>[t,numeroKitTres(v)])),total:k.total===null?null:numeroKitTres(k.total)};
}
const EXCEL_ESQUERDA=new Set(['Descrição','Origem fiscal','DUIMP padrão','Peças','Descrição curta']);
// M-514 (06/12/2026): sem o bloco "Outros" (Modelo China e Cor China; Peças fecha o arquivo, sob "Estrutura") e o
// Produto modelo fabricante só com o gravado (vazio, "—"; antes, o modelo da China no lugar). Os dados da China
// continuam na busca e na Descrição.
// [bloco, [[título, largura, valor(x)]]]. x = {l, p, c (as células da lista), r (a resposta do DaVinci), names, saldos,
// descricoes}. `tags`: as do Cadastros, A–Z (com tag filtrando no Estoque, só ela).
// M-518/M-525 (06/12/2026): "Compras" (Sim/Não; kit "—") e "Vendas" (Sim/Não) logo depois de "Situação", os mesmos
// textos da coluna do Layout (p2CellsCompraVenda); sem resposta do DaVinci, vazias. A "Garantia meses", depois da
// carga inicial de Vendas (garantia_origem "produto"), é a digitada no produto ("—" sem ela).
// M-532 (06/12/2026): "Origem fiscal" logo depois do NCM, o texto do cadastro ("0 - Nacional, exceto as indicadas nos
// códigos 3, 4, 5 e 8"; origem_fiscal_texto do DaVinci); sem origem, "—" (só antes da carga); sem resposta, vazia.
function excelBlocos(tags){
 const tx=excelTexto,novo=(x,v)=>x.r?tx(v)||'—':'',contagem=(x,v)=>x.r?x.r.tem_linha?p2Count(v):'—':'';
 const tem=(x,k)=>!!x.r&&Object.hasOwn(x.r,k),campo=(x,k)=>tem(x,k)?tx(x.r[k])||'—':'';
 const medidas=P2_MEDIDAS.flatMap(([k,,real,anuncio])=>{const nome=k[0].toUpperCase()+k.slice(1),un=k==='peso'?'kg':'cm';return [[`${nome} real ${un}`,10,x=>excelMedida(x.p.details?.[real])],[`${nome} anúncio ${un}`,10,x=>x.r?excelMedida(x.r[anuncio]):'']];});
 const saldo=(nome,de)=>[['Estoque','estoque'],['Reservado','reservado'],['Disponível','disponivel']].map(([t,k])=>[`${nome} ${t}`,10,x=>de(x)?.[k]??'—']);
 return [
  ['Descrição',[['Código',22,x=>x.l.grupo?numeroEscrito(x.p.sku):x.p.sku],['Descrição',60,x=>p2DescriptionText(x.p)],['Composição',14,x=>x.c.composicao],['Produto modelo',20,x=>x.c.produto_modelo],['Produto modelo fabricante',20,x=>tem(x,'produto_modelo_fabricante')?tx(x.r.produto_modelo_fabricante)||'—':''],['Cor',14,x=>x.c.cor],['Formato',12,x=>x.c.formato],['Tags',24,x=>excelTags(x.l,x.names)],['Situação',10,x=>productStatusOf(x.p)==='inactive'?'Inativo':'Ativo'],['Compras',10,x=>x.c.compras],['Vendas',10,x=>x.c.vendas]]],
  ['Dimensões',medidas],
  ['Certificado',[['EAN',16,x=>campo(x,'ean_efetivo')],['Certificado',14,x=>x.c.certificado],['Modelo do certificado',22,x=>x.c.model],['Número do certificado',20,x=>x.c.number||(x.r?'—':'')],['Validade do certificado',12,x=>novo(x,x.r?.certificado_validade)],['Garantia meses',10,x=>!x.r?'':x.r.garantia_origem==='produto'?p2Numero(x.r.garantia_meses)??'—':x.r.tem_linha?p2Numero(x.r.garantia_meses)??0:'—']]],
  ['Venda',[['Centro de custo',16,x=>x.c.cost_center],['Produto categoria',18,x=>x.names.get(x.p.category?.id)||''],['Categoria de venda',18,x=>x.c.sale_category],['Condição',16,x=>x.c.condicao],['Custo',12,x=>excelCusto(x.p)],['Condição de venda',18,x=>x.c.special],['NCM',12,x=>campo(x,'ncm')],['Origem fiscal',40,x=>campo(x,'origem_fiscal_texto')],['DUIMP padrão',30,x=>tem(x,'duimp_padrao')?tx(x.r.duimp_padrao)||tx(x.r.duimp_herdada)||'—':'']]],
  ['Envio',[['Tag de envio',10,x=>x.p.kind==='kit'||x.p.kind==='service'?'—':numeroTagGravada(x.p.sku)||'—'],['Prioridade',10,x=>{const v=x.c.chaves.prioridade[0];return v===P2_SEM_PRIORIDADE?'':v;}],...tags.flatMap(t=>saldo(t,x=>x.saldos.tags[t]||(numeroZeraSemArmazem(x.l.grupo)?NUMERO_SALDO_ZERO:null))),...saldo('Total',x=>x.saldos.total)]],
  ['Especificações',[['Fotos',8,x=>contagem(x,x.r?.fotos_count)],['Vídeos',8,x=>contagem(x,x.r?.videos_count)],['Embalagem',10,x=>contagem(x,x.r?.embalagens_count)],['Fotos salvado',10,x=>tem(x,'fotos_salvado_count')?p2Count(x.r.fotos_salvado_count)||'—':''],['Fotos medidas',10,x=>!tem(x,'fotos_medidas_count')?'':x.p.kind==='service'?'—':p2Count(x.r.fotos_medidas_count)||'—'],['Vídeos medidas',10,x=>!tem(x,'videos_medidas_url')?'':x.p.kind!=='service'&&tx(x.r.videos_medidas_url)?'Sim':'—'],['Descrição curta',60,x=>x.descricoes?(x.descricoes[x.p.sku]||'—').slice(0,32767):'']]],
  ['Estrutura',[['Peças',30,x=>excelPecas(x.p)]]],
 ];
}
// M-487: a Descrição curta das linhas numa leitura só, na hora do Excel (o state leve não a traz). null = não deu.
async function excelDescricoes(skus){
 try{
  const r=await fetch('/api/erp-local/products/descricoes-curtas',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-ERP-Local':'1'},body:JSON.stringify({skus:[...new Set(skus)]})});
  const d=r.ok?await r.json():null;
  return d?.descricoes&&typeof d.descricoes==='object'?d.descricoes:null;
 }catch(_){return null;}
}
// M-647: the Excel description is exactly the text shown in the table; there is no duplicate name column.
let excelBaixando=false;
async function excelDownload(){
 if(excelBaixando)return;
 const linhas=excelLinhas();
 if(!linhas.length){message(excelOnlySelected?'Nenhum item marcado na lista.':'Nenhum produto atende a essa escolha.',true);return;}
 excelBaixando=true;
 try{
  const names=catalogCategoryNamesOf(),filtro=(p2EstoqueFiltro()||[]).map(([t])=>t).filter(Boolean);
  const blocos=excelBlocos(p2StockTags().filter(t=>!filtro.length||filtro.includes(t))),cols=blocos.flatMap(([,c])=>c),header=cols.map(([t])=>t);
  const descricoes=await excelDescricoes(linhas.map(l=>l.p.sku));
  // Com a lista do DaVinci com erro ou ainda chegando, as colunas dele saem com "—": o aviso diz.
  const davinci=p2Rules.state==='ok';
  const sheet=linhas.map(l=>{const x={l,p:l.p,c:p2CellsOf(l.p),r:p2Rules.produtos[l.p.sku],names,saldos:excelSaldos(l),descricoes};return cols.map(([,,valor])=>excelCelula(valor(x)));});
  xlsxDownload(`produtos-${localDay()}.xlsx`,xlsxWorkbook('Produtos',header,sheet,{widths:cols.map(([,w])=>w),money:[header.indexOf('Custo')],left:header.flatMap((t,i)=>EXCEL_ESQUERDA.has(t)?[i]:[]),grupos:blocos.map(([b,c])=>[b,c.length])}));
  closeProductBarMenu();
  const faltou=[davinci?'':'os campos do DaVinci',descricoes?'':'a Descrição curta'].filter(Boolean);
  message(`Planilha com ${plural(linhas.length,'produto','produtos')} baixada${faltou.length?`, sem ${faltou.join(' e sem ')} (não consegui ler agora)`:''}.`,faltou.length>0);
 }finally{excelBaixando=false;}
}

// M-113…M-116 (27/11/2026): as colunas da lista e o menu Layout ▾ (logo antes do Excel), no jeito
// do Layout da Tabela de Preços: uma caixa por coluna (marcada = aparece), "Marcar todas · Limpar"
// no alto (só para as colunas), a escolha lembrada neste navegador e, nas colunas de texto, o link
// "Filtrar" com o filtro daquela coluna logo abaixo. Seleção e Descrição aparecem sempre.
// Colunas na ordem do menu (a ordem da tabela depois da Descrição): chave, nome no menu, cabeçalho
// e largura (px; a mesma do .p2-col-<chave> do bling-layout.css). A Descrição fica com o resto, nunca
// menos de 280px: com muitas colunas a tabela rola para o lado dentro da moldura (p2ListSize).
// M-123 (28/11/2026): a coluna "Condição especial" passou a se chamar "Condição de venda" (no menu, no
// cabeçalho e no filtro). Só o texto: a chave (special), que guarda a escolha de cada pessoa neste
// navegador, a largura e a ordem continuam.
// M-127 (28/11/2026): entra "Condição" (chave condicao, 110px, desligada no padrão) no lugar de
// "Margem mínima", que sai do menu, da tabela e dos filtros (só da tela: o DaVinci continua com a
// margem; a escolha guardada com a chave min_margin é ignorada, como toda chave que não está aqui);
// "Foto" passa a se chamar "Fotos" (a chave photo continua). M-128: Fotos com 90px e Embalagem com 100px.
// M-200 (30/11/2026): a Condição (não a Condição de venda) vira a 1ª coluna, logo depois da Descrição, e
// vem ligada no padrão; as outras seguem na ordem de antes; o menu Layout segue a mesma ordem, com o
// "Filtrar" da Condição junto.
// Modelo da mala (30/11/2026): "Modelo" entra nas colunas do PADRÃO (quem nunca mexeu no Layout passa a
// vê-la; a escolha já guardada neste navegador continua valendo, ligada ou desligada) e fica com 130px no
// lugar de 90px: cabia "ABS" e "PP", e o modelo nosso da mala é mais comprido ("Brilho Listrada P1").
// Padrão hoje (M-200 + Modelo da mala): Condição, Cor, Código, Modelo, Custo e Estoque.
// M-212 (01/12/2026): "Modelo" vira "Modelo do certificado" (cabeçalho, Layout e Excel; a chave model não
// muda, então a escolha guardada continua valendo), com 156px para o nome caber numa linha, e mostra só o
// modelo do certificado ("—" sem ele; sem link). Entra "Produto modelo" (chave produto_modelo, 130px, a
// largura que a Modelo tinha, sem "Filtrar") logo antes da Cor: o Produto modelo do produto ("—" sem ele).
// Padrão novo: Condição, Produto modelo, Cor, Código, Modelo do certificado, Custo e Estoque.
// M-294 (02/12/2026): "Prioridade" (chave prioridade, 84px, com "Filtrar") logo depois da Tag de envio,
// desligada no padrão (fora do p2ListDefault: também para quem já guardou a escolha, que não tem a chave).
// M-363 (03/12/2026): a "Tag de envio" (chave tag) saiu: as tags ficam lado a lado em Estoque, com o Total
// (p2StockTags, abaixo). O 110px do Estoque é o dele sem as tags.
const p2ListColumns=[
 ['condicao','Condição','Condição',110],['produto_modelo','Produto modelo','Produto modelo',130],
 ['cor','Cor','Cor',90],['code','Código (SKU)','Código',130],['model','Modelo do certificado','Modelo do certificado',156],['number','Número','Número',130],
 // M-629 (07/12/2026): "Categoria" passa a "Produto categoria" (Layout, cabeçalho e Excel); a chave e os 120px
 // continuam (o título mede 114px), para não perder o Layout guardado no navegador.
 ['category','Produto categoria','Produto categoria',120],['sale_category','Categoria de venda','Categoria de venda',140],['prioridade','Prioridade','Prioridade',84],
 ['cost_center','Centro de custo','Centro de custo',110],['special','Condição de venda','Condição de venda',170],
 ['cost','Custo','Custo',110],['photo','Fotos','Fotos',90],['packaging','Embalagem','Embalagem',100],['stock','Estoque','Estoque',110],
 // M-229 (02/12/2026): depois de Estoque, em A–Z, desligadas no padrão (fora do p2ListDefault: também para
 // quem já guardou a escolha, que não tem essas chaves). Certificado (o tipo), Composição (o nome),
 // Dimensões (a Real), DUIMP (Sim/Não), Formato (Composto/Simples) e Garantia (meses).
 // M-518/M-525 (06/12/2026): + os interruptores Compras e Vendas do cadastro, no mesmo A–Z, desligadas no padrão,
 // com o "Filtrar" (Sim/Não).
 ['certificado','Certificado','Certificado',110],['composicao','Composição','Composição',110],['compras','Compras','Compras',90],
 ['dimensoes','Dimensões','Dimensões',190],['duimp','DUIMP','DUIMP',80],['formato','Formato','Formato',100],
 ['garantia','Garantia','Garantia',100],['vendas','Vendas','Vendas',90],
].map(([key,label,head,width])=>({key,label,head,width}));
// M-466 (04/12/2026): a ordem é a da pessoa (app.js, ordemLista), arrastando a linha no Layout; a de fábrica é esta.
// Estoque leva as tags, que só trocam entre si; caixinha, Descrição e o Total ficam parados.
const P2_ORDEM={attr:'data-layout-ordem',colunas:['erp.produtos2.colunas_ordem',()=>p2ListColumns],tags:['erp.produtos2.tags_ordem',()=>p2StockTags()],desenhar:foco=>{render();p2Refocus(foco);}};
const p2ListDefault=new Set(['condicao','produto_modelo','cor','code','model','cost','stock']),P2_CHECK_COL=32,P2_DESC_MIN=280;
// M-363: as colunas de dentro do Estoque — uma por tag de Cadastros (A–Z) e o Total, com as larguras do
// .p2-col-tag e do .p2-col-total. Sem as tags (DaVinci sem resposta): uma coluna só, a de antes.
const P2_TAG_COL=50,P2_TOTAL_COL=64,p2StockTags=()=>numeroTags();
// M-371 (03/12/2026): cada tag tem a caixinha dela no Layout, embaixo de Estoque. Neste navegador ficam só as
// ESCONDIDAS, em chave própria (a tag nova nasce visível). p2StockCols: as tags à vista e o Total, que não sai.
const P2_TAGS_KEY='erp.produtos2.tags_escondidas';
let p2TagsFora=null;
function p2TagsEscondidas(){
 if(!p2TagsFora){p2TagsFora=new Set();try{const s=JSON.parse(localStorage.getItem(P2_TAGS_KEY)||'[]');if(Array.isArray(s))p2TagsFora=new Set(s.map(String));}catch(_){}}
 return p2TagsFora;
}
function p2TagsSet(tags,shown){
 const fora=p2TagsEscondidas();for(const t of tags)shown?fora.delete(t):fora.add(t);
 try{localStorage.setItem(P2_TAGS_KEY,JSON.stringify([...fora]));}catch(_){}
}
const p2TagShown=t=>!p2TagsEscondidas().has(t),p2StockCols=()=>{const tags=ordemLista(P2_ORDEM,'tags');return tags.length?[...tags.filter(p2TagShown),'Total']:[];};
const p2ColumnWidth=c=>{const n=c.key==='stock'?p2StockCols().length:0;return n?(n-1)*P2_TAG_COL+P2_TOTAL_COL:c.width;};
// A coluna do código aberto no resumo está escondida? (product-stock.js, sideStockSync)
function p2TagSumiu(sku){
 const p=state?.products?.find(x=>x.sku===sku),tags=p&&p2Grupo(p)?.tags||{},tag=Object.keys(tags).find(t=>tags[t].sku===sku);
 return !!tag&&!p2TagShown(tag);
}
// O saldo de cada tag no Layout: a soma da coluna dela na base inteira (sem busca nem filtro), só produto simples;
// o desconhecido vale 0. Como as células: com o lançamento recente, e ao vivo (stockPaintSkus).
function p2TagSaldos(){
 const soma=Object.fromEntries(p2StockTags().map(t=>[t,0]));
 for(const g of produtosPorNumero().grupos)if(!g.kit)for(const [t,s] of Object.entries(numeroSaldos(g,p=>({disponivel:stockShownAvailable(p)})).tags))soma[t]+=Number(s.disponivel)||0;
 return soma;
}
function p2LayoutTags(){
 const saldos=p2TagSaldos();
 return ordemLista(P2_ORDEM,'tags').map(t=>`<div class="p2-layout-row p2-layout-tag">${ordemAlca(P2_ORDEM,t,'tags')}<label><input type="checkbox" data-layout-tag="${esc(t)}" ${p2TagShown(t)?'checked':''}>${esc(t)}</label><span data-layout-tag-saldo="${esc(t)}">${qty(saldos[t])}</span></div>`).join('');
}
// Guardado como {chave: true/false} das opções que existiam ao gravar: opção nova (ou nunca gravada)
// segue o padrão. Lido na primeira vez que a lista desenha; sem navegador que guarde, vale o padrão.
// Só grava quando a pessoa mexe no Layout (uma caixa de coluna, "Marcar todas" ou "Limpar"; p2ColumnSet)
// e aí grava todas as chaves que existiam NAQUELE DIA, também as que ela não tocou (com o padrão de
// então). M-200: quem gravou a escolha depois que a Condição entrou no Layout (M-127, 28/11/2026) tem a
// Condição gravada — desligada, se não ligou — e continua assim até ligar no Layout; quem gravou antes
// (entre a M-113 e a M-127, só no começo de 28/11) não tem a chave e passa a ver a Condição pelo padrão novo.
// M-212 (01/12/2026): quem guardou a escolha antes da "Produto modelo" (sem a chave produto_modelo) recebe
// ela pelo padrão novo, ligada — a regra de toda opção nova; com a Modelo ligada (a que mostrava o nome do
// modelo da mala, que agora fica na Produto modelo) é o que o pedido manda, e com a Modelo desligada o
// pedido não diz outra coisa. Vale só até a pessoa mexer no Layout: aí a chave nova é gravada com o resto
// e passa a valer a escolha dela.
// M-363: a escolha guardada da Tag de envio, que saiu do Layout, continua guardada como está.
const P2_COLUMNS_KEY='erp.produtos2.colunas',P2_COLUMNS_FORA=['tag'];
let p2ColumnChoice=null;
function p2ColumnShown(key){
 if(!p2ColumnChoice){p2ColumnChoice={};try{const saved=JSON.parse(localStorage.getItem(P2_COLUMNS_KEY)||'{}');if(saved&&typeof saved==='object')for(const key of [...p2ListColumns.map(c=>c.key),...P2_COLUMNS_FORA])if(typeof saved[key]==='boolean')p2ColumnChoice[key]=saved[key];}catch(_){}}
 return p2ColumnChoice[key]??p2ListDefault.has(key);
}
function p2ColumnSet(keys,shown){
 p2ColumnShown('');for(const key of keys)p2ColumnChoice[key]=shown;
 try{localStorage.setItem(P2_COLUMNS_KEY,JSON.stringify(Object.fromEntries([...p2ListColumns.map(c=>[c.key,p2ColumnShown(c.key)]),...P2_COLUMNS_FORA.filter(k=>k in p2ColumnChoice).map(k=>[k,p2ColumnChoice[k]])])));}catch(_){}
}
const p2VisibleColumns=()=>ordemLista(P2_ORDEM).filter(c=>p2ColumnShown(c.key));
// M-255 (02/12/2026): "Tabela de estoque", a caixinha no fim do Layout (depois de todas as colunas). Não é
// coluna: fica fora de p2ListColumns, do Excel e de erp.produtos2.colunas, "Marcar todas" e "Limpar" não
// mexem nela e ela não acende o Layout. Ligada, o quadro de estoque da direita fica sempre (como antes);
// desligada, ele só aparece com um produto aberto (product-stock.js). Guardada neste navegador, na chave
// própria ("1" ou "0"); sem escolha, valor inválido ou navegador que não guarda: desligada, e o que a
// pessoa escolher vale até recarregar a página.
const P2_SIDE_TABLE_KEY='erp.produtos2.tabela_estoque';
let p2SideTable=null;
function p2SideTableOn(){
 if(p2SideTable===null){p2SideTable=false;try{p2SideTable=localStorage.getItem(P2_SIDE_TABLE_KEY)==='1';}catch(_){}}
 return p2SideTable;
}
function p2SideTableSet(on){p2SideTable=!!on;try{localStorage.setItem(P2_SIDE_TABLE_KEY,on?'1':'0');}catch(_){}}
// Depois de cada desenho (app.js render): a largura mínima da tabela = seleção + a Descrição (280px ou o
// maior texto, M-658) + as colunas à vista. Pelo CSSOM (a política do ERP não aceita style="" no HTML).
// M-363: e o traço da caixinha de quem está marcado em parte (só existe como propriedade, não no HTML); e a
// moldura, que nasce de novo a cada desenho (o de cada minuto também), continua rolada até onde estava.
// M-658 (08/12/2026): a coluna da Descrição mostra o texto inteiro, numa linha só e sem "…" (a célula
// ganha .desc-inteira, bling-layout.css) e fica larga o bastante para o maior texto: a maior entre a
// largura de sempre (o `minimo` de cada tela) e a do maior texto + o recuo da célula (8px de cada lado).
// Passando da moldura, a tabela rola para o lado; as outras colunas ficam como estão. descLargura mede
// todos os textos de uma vez, numa caixa escondida que encolhe até o maior (.desc-medida, na letra da
// célula), e guarda a medida por tela enquanto os textos forem os mesmos (o desenho de cada minuto não
// mede de novo; produtos, Layout ou página diferentes medem). Sem tela para medir (o teste), estima pelo
// número de letras. Usam: Produtos (aqui), Produto x Anúncio, Anúncios › Nome do produto, Movimentação,
// Consulta e Pedidos › Produtos.
const DESC_RECUO=16,DESC_FOLGA=2,DESC_LETRA=6.5,descMedidas=new Map();
function descLargura(tela,textos,minimo){
 const vistos=new Set();let h=0,maior=0;
 for(const t of textos){const s=String(t??'');if(!s||vistos.has(s))continue;vistos.add(s);if(s.length>maior)maior=s.length;for(let i=0;i<s.length;i++)h=(h*31+s.charCodeAt(i))|0;}
 const chave=`${vistos.size}:${h}`;let m=descMedidas.get(tela);
 if(!m||m.chave!==chave){
  let px=0;
  if(vistos.size){
   const caixa=document.createElement('div');caixa.className='desc-medida';caixa.setAttribute('aria-hidden','true');
   for(const s of vistos){const linha=document.createElement('div');linha.textContent=s;caixa.append(linha);}
   document.body.append(caixa);px=caixa.getBoundingClientRect().width||maior*DESC_LETRA;caixa.remove();
  }
  m={chave,px:Math.ceil(px)};descMedidas.set(tela,m);
 }
 return Math.max(minimo,m.px?m.px+DESC_RECUO+DESC_FOLGA:0);
}
// A Descrição da lista de Produtos: todos os produtos da aba (não só os da busca, dos filtros ou da página
// de 100), com a descrição salva no cadastro (M-647).
function p2DescLargura(){
 return descLargura('produtos',state.products.map(p2DescriptionText),P2_DESC_MIN);
}
let p2FrameLeft=0;
document.addEventListener('scroll',e=>{const t=e.target;if(t&&t.nodeType===1&&t.matches('.p2-split-list>.p2-list-frame'))p2FrameLeft=t.scrollLeft;},true);
function p2ListSize(){
 const table=document.querySelector('.product-list table.p2-list');if(!table)return;
 table.style.minWidth=`${P2_CHECK_COL+p2DescLargura()+p2VisibleColumns().reduce((n,c)=>n+p2ColumnWidth(c),0)}px`;
 for(const i of table.querySelectorAll('[data-product-parcial]'))i.indeterminate=true;
 if(p2FrameLeft){const frame=table.parentElement;frame.scrollLeft=p2FrameLeft;p2FrameLeft=frame.scrollLeft;}
}
// M-363: as colunas e o cabeçalho da lista (catalog.js, ownProductsPage). Com as tags, dois andares de 24px:
// "Estoque" em cima delas e do Total; os outros títulos ocupam os dois.
const p2ListCols=columns=>columns.map(c=>{const n=c.key==='stock'?p2StockCols().length:0;return n?'<col class="p2-col-tag">'.repeat(n-1)+'<col class="p2-col-total">':`<col class="p2-col-${c.key}">`;}).join('');
function p2ListHead(columns){
 const saldos=columns.some(c=>c.key==='stock')?p2StockCols():[],dois=saldos.length?' rowspan="2"':'';
 const th=c=>`<th class="p2-num"${c.key==='stock'&&dois?` colspan="${saldos.length}"`:dois} data-column="${c.key}"${ordemTh(P2_ORDEM,c.key)}>${esc(c.head)}</th>`;
 const saldo=t=>`<th class="p2-num p2-saldo" data-stock-head="${esc(t.toLowerCase())}"${t==='Total'?'':ordemTh(P2_ORDEM,t,'tags')}>${esc(t)}</th>`;
 return `<thead><tr><th class="p2-check"${dois}></th><th${dois}>Descrição</th>${columns.map(th).join('')}</tr>${dois?`<tr>${saldos.map(saldo).join('')}</tr>`:''}</thead>`;
}
// Cor, Centro de custo, Categoria de venda, Condição, Condição de venda, Fotos e Embalagem moram no
// DaVinci (e, desde a M-142, Modelo e Número): POST /api/produto-regras/lista com TODOS os produtos
// da lista (todas as páginas) de uma vez, com a linha da Tabela de Preços e a categoria de cada um
// (as mesmas do GET do cadastro). Lido ao abrir a lista, no Atualizar, ao voltar do cadastro que
// gravou Cor/Condição/DUIMP/Centro/Condição de venda/Modelo/Certificado/Categoria de venda
// (M-229: também Composição, Produto modelo e as medidas do Anúncio; M-487, pelo Excel: EAN, NCM,
// Produto modelo fabricante e Vídeos medidas) (productRulesChanged, product-details.js) e quando a
// lista de produtos mudou (o state de cada minuto só relê se mudou o que vai na chamada). Sem resposta, sem permissão ou produto ignorado:
// as células ficam com "—".
let p2Rules={key:null,state:'',produtos:{},seq:0,stale:false},p2RulesSeen=null;
const P2_RULES_MAX=20000;
function p2RulesItems(){
 const out=[];
 for(const p of state?.products||[]){
  const sku=String(p.sku??'');if(!sku||sku.length>120||productStatusOf(p)==='deleted')continue;
  const item={sku},linha=String(p.price_table?.pricing_id??''),categoria=productCategoryName(p);
  if(linha&&linha.length<=64)item.linha=linha;
  if(categoria&&categoria.length<=120)item.categoria=categoria;
  out.push(item);
 }
 return out;
}
function p2RulesEnsure(){
 // M-255: o começo de cada desenho da lista Produtos (catalog.js, ownProductsPage): antes das linhas, o
 // quadro de estoque confere se continua aberto (product-stock.js), para a linha azul-clara e o contorno
 // já saírem certos. A aba Produto x Anúncio também chama esta função: lá não há quadro.
 if(productsView==='products')sideStockSync();
 if(typeof productRulesChanged!=='undefined'&&productRulesChanged){productRulesChanged=false;p2Rules.stale=true;}
 if(p2RulesSeen===state&&!p2Rules.stale)return;
 p2RulesSeen=state;
 const items=p2RulesItems(),key=JSON.stringify(items);
 if(key===p2Rules.key&&!p2Rules.stale)return;
 p2Rules.stale=false;p2Rules.key=key;
 const seq=++p2Rules.seq;p2Rules.state=p2Rules.state==='ok'?'ok':'loading';
 const chunks=[];for(let i=0;i<items.length;i+=P2_RULES_MAX)chunks.push(items.slice(i,i+P2_RULES_MAX));
 Promise.all(chunks.map(async produtos=>{
  const r=await fetch('/api/produto-regras/lista',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',Accept:'application/json'},body:JSON.stringify({produtos})});
  const d=r.ok?await r.json():null;if(!d||typeof d.produtos!=='object'||!d.produtos)throw new Error(String(r.status));
  return d.produtos;
 })).then(parts=>{if(seq===p2Rules.seq)p2Rules={...p2Rules,state:'ok',produtos:Object.assign({},...parts)};},
  ()=>{if(seq===p2Rules.seq)p2Rules={...p2Rules,state:'erro',produtos:{}};})
  .finally(()=>{
   if(seq!==p2Rules.seq||page!=='products'||editingProduct)return;
   // M-164: a aba Produto x Anúncio lê Cor, Categoria de venda e Condição daqui (produto-anuncio.js).
   if(productsView==='product_ads'){if(typeof pxaRulesArrived==='function')pxaRulesArrived();return;}
   if(productsView!=='products')return;
   // Quem digita na busca ou no número de um filtro não perde o que digita: o próximo desenho mostra.
   if(document.activeElement?.matches?.('#catalog-search [name=query],[data-bar-menu-box] input:not([type=checkbox]):not([type=radio])'))return;
   render();
  });
}
// O texto de cada célula (o mesmo que o cadastro do produto mostra), guardado por produto até mudar
// o state, a resposta do DaVinci, as listas de Cadastros › Produtos ou as categorias do ERP: os
// filtros e as opções deles passam pela lista inteira. Vazio = '' (o "(em branco)" dos filtros).
let p2CellsCache=new Map(),p2CellsFrom=[];
const p2CellsInputs=()=>[state?.products,p2Rules.produtos,catalogLists,state?.categories];
// 0,05 → 5 (o piso da Condição de venda: duas casas, sem a sobra de 0,05 × 100 = 5,000…01).
const p2Pct=frac=>Math.round(Number(frac)*10000)/100;
// M-128: uma quantidade de arquivos que o DaVinci contou (null, vazio, 0 ou outra coisa = nenhum).
const p2Count=v=>{if(v===null||v===undefined||v==='')return 0;const n=Number(v);return Number.isFinite(n)&&n>0?Math.floor(n):0;};
// Modelo da mala (30/11/2026): os dados da China que o DaVinci devolve com o produto (`china`: modelo,
// cor e fornecedor, da Importação — do próprio código ou herdados da família, como no kit), só quando
// dizem o modelo ou a cor. Senão null: celular, eletro e acessório ficam como sempre.
function p2ChinaOf(r){
 const c=r?.china;if(!c||typeof c!=='object')return null;
 const t=v=>String(v??'').trim(),china={modelo:t(c.modelo),cor:t(c.cor),fornecedor:t(c.fornecedor)};
 return china.modelo||china.cor?china:null;
}
// M-212: a cópia da Tabela de Preços do ERP (price_table) tem certificado = traz o nome ou o número dele.
const p2CopiaTemCertificado=t=>!!(t&&(String(t.certificate||'').trim()||String(t.certificate_number||'').trim()));
// M-229 (02/12/2026): as colunas e os filtros novos do Layout. Do DaVinci (POST /lista, M-228): Certificado
// (o tipo), Composição (o nome), DUIMP (duimp_tem), Garantia (garantia_meses) e as medidas do Anúncio; do
// ERP: Formato (kind) e as medidas Real (details, em texto: "20.000" = 20 cm). Sem resposta do DaVinci (ou
// sem o campo, ou duimp_tem null): célula vazia e "(em branco)" nas caixinhas — nunca "Não" nem "—".
// [chave, nome no filtro, Real (details), Anúncio (DaVinci)].
const P2_MEDIDAS=[['comprimento','Comprimento (cm)','length_cm','comprimento_anuncio_cm'],['largura','Largura (cm)','width_cm','largura_anuncio_cm'],['altura','Altura (cm)','height_cm','altura_anuncio_cm'],['peso','Peso (kg)','gross_weight_kg','peso_anuncio_kg']];
// Um número ("20.000", 0.5, 12) ou null (vazio ou outra coisa).
const p2Numero=v=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?null:Number(v);
// Até `casas` casas, com vírgula e sem milhar: 20 → "20"; 0.5 → "0,5"; 1.2345 → "1,235" (3 casas).
const p2Casas=(n,casas)=>String(Math.round(n*10**casas)/10**casas).replace('.',',');
// "20 × 15 × 8 cm · 0,5 kg": cm até 1 casa, kg até 3; a medida que falta (vazia ou zero) é "—"; sem
// peso, sem o kg; nada preenchido, "—".
function p2DimensoesTexto(m){
 const cm=['comprimento','largura','altura'].map(k=>m[k]>0?p2Casas(m[k],1):'—'),kg=m.peso>0?` · ${p2Casas(m.peso,3)} kg`:'';
 return cm.every(t=>t==='—')&&!kg?'—':`${cm.join(' × ')} cm${kg}`;
}
// Os textos das células novas e em que caixinha o produto cai (`chaves`; '' = "(em branco)"; o serviço
// não cai em Formato nenhum: só aparece com Composto e Simples marcadas). `garantiaMeses` e as medidas do
// `anuncio`: undefined = sem resposta (não passa nos filtros deles); null = vazia.
function p2CellsM229(p,r){
 const campo=k=>r&&Object.hasOwn(r,k)?r[k]:undefined,texto=v=>String(v??'').trim();
 const cert=campo('certificado'),comp=campo('composicao'),duimp=campo('duimp_tem'),garantia=campo('garantia_meses');
 const meses=garantia===undefined?undefined:p2Numero(garantia);
 const real=Object.fromEntries(P2_MEDIDAS.map(([k,,de])=>[k,p2Numero(p.details?.[de])]));
 const anuncio=Object.fromEntries(P2_MEDIDAS.map(([k,,,de])=>{const v=campo(de);return [k,v===undefined?undefined:p2Numero(v)];}));
 const formato=p.kind==='kit'?'Composto':p.kind==='service'?'—':'Simples',duimpTexto=duimp===true?'Sim':duimp===false?'Não':'';
 return {
  certificado:cert===undefined?'':texto(cert)||'—',composicao:comp===undefined?'':texto(comp)||'—',
  dimensoes:p2DimensoesTexto(real),duimp:duimpTexto,formato,
  garantia:meses===undefined?'':meses>0?`${p2Casas(meses,1)} ${meses===1?'mês':'meses'}`:'—',
  garantiaMeses:meses,real,anuncio,
  chaves:{certificado:[cert===undefined?'':texto(cert)?'Sim':'Não'],composicao:[comp===undefined?'':texto(comp)],duimp:[duimpTexto],formato:p.kind==='service'?[]:[formato]},
 };
}
// M-518/M-525/M-530 (06/12/2026): as células Compras e Vendas, do POST /lista (compras, vendas, compras_kit). Kit
// (Composto, código com "+" ou o DaVinci dizendo compras_kit): Compras "—" (só vale para Simples) e, no filtro, cai
// em "Não" (o kit nunca aparece na tela Compras). Sem resposta do DaVinci, ou DaVinci de antes (sem o campo): vazia
// e "(em branco)" no filtro, como a DUIMP.
function p2CellsCompraVenda(p,r){
 const tem=k=>!!r&&typeof r==='object'&&Object.hasOwn(r,k),kit=p.kind==='kit'||String(p.sku||'').includes('+')||!!r?.compras_kit;
 const compras=!tem('compras')?'':kit?'—':r.compras?'Sim':'Não',vendas=!tem('vendas')?'':r.vendas?'Sim':'Não';
 return {compras,vendas,chaves:{compras:[compras==='—'?'Não':compras],vendas:[vendas]}};
}
function p2CellsOf(p){
 const from=p2CellsInputs();
 if(from.some((v,i)=>v!==p2CellsFrom[i])){p2CellsCache=new Map();p2CellsFrom=from;}
 let c=p2CellsCache.get(p);if(c)return c;
 const r=p2Rules.produtos[p.sku],has=v=>v!==null&&v!==undefined&&v!==''&&Number.isFinite(Number(v));
 // M-127: as condições do produto (tipo "Condição" de Cadastros › Produtos), na ordem A–Z em que o
 // DaVinci devolve; sem nenhuma, a célula fica em branco (como a Cor). Nem o "condition" do ERP (o
 // novo/usado do Bling) nem a Condição de venda.
 const condicoes=(Array.isArray(r?.condicao_nomes)?r.condicao_nomes:[]).map(n=>String(n??'').trim()).filter(Boolean);
 c={
  cor:r?.cor?String(r.cor):'',
  // M-142 (28/11/2026): Modelo e Número como o cadastro mostra (modelo = o do certificado com número,
  // senão o digitado, senão o da linha; o número da certificação escolhida), já na resposta da
  // gravação. A cópia do ERP (price_table) só quando o DaVinci não respondeu pelo produto.
  // M-212 (01/12/2026): é o "Modelo do certificado" — o DaVinci já manda vazio sem certificado (M-210);
  // na reserva, a cópia do ERP só quando ela tem certificado (nunca o modelo da linha sem certificado).
  model:r?String(r.modelo??''):p2CopiaTemCertificado(p.price_table)?String(p.price_table.model||''):'',
  // M-212: o Produto modelo (o nome; vazio sem ele e na reserva).
  produto_modelo:r?String(r.produto_modelo??'').trim():'',
  // Modelo da mala: os dados da China (Excel, busca e o parêntese da Descrição) e o modelo da linha da
  // Tabela de Preços (ABS, PP…).
  china:p2ChinaOf(r),modeloLinha:String(r?.modelo_linha??'').trim(),
  number:r?String(r.certificado_numero??''):String(p.price_table?.certificate_number||''),
  category:productCategoryName(p)||'Sem categoria',
  // M-143: com linha, a da linha; sem linha, a guardada no produto (categoria_venda_origem "produto").
  sale_category:r?(r.categoria_venda?(r.categoria_venda_ativa===false?`${r.categoria_venda} (inativa)`:String(r.categoria_venda)):'—'):'',
  cost_center:r?String(r.centro_custo??r.centro_custo_herdado??'—'):'',
  condicao:condicoes.join(', '),condicoes,
  special:r?String(r.condicao_resumo||'—'):'',specialOn:!!r?.condicao_vigente,specialFloor:r&&has(r.condicao_piso)?p2Pct(r.condicao_piso):null,
  // M-128: as contagens da linha da Tabela de Preços (null = o DaVinci não respondeu: célula vazia).
  // M-529: `semPasta` = a linha não tem pasta de fotos no MEGA (fotos_pasta false; sem linha, também). Um
  // DaVinci de antes (sem o campo) nunca põe ninguém em "Sem pasta".
  midias:r?{fotos:p2Count(r.fotos_count),videos:p2Count(r.videos_count),embalagens:p2Count(r.embalagens_count),semPasta:r.fotos_pasta===false}:null,
  // M-229: Certificado, Composição, Dimensões, DUIMP, Formato e Garantia.
  ...p2CellsM229(p,r),
 };
 // M-518/M-525: Compras e Vendas (as chaves do filtro vão junto das da M-229).
 const cv=p2CellsCompraVenda(p,r);
 c={...c,compras:cv.compras,vendas:cv.vendas,chaves:{...c.chaves,...cv.chaves},
  // M-294: a Prioridade do número (".sp"; "—" sem ela, no kit, no inativo e no produto da própria tag).
  prioridade:p2PrioridadeCelula(r),
 };
 // M-363: a lista (a célula e o filtro) mostra a do número, também na linha da própria tag; M-460: e o Excel.
 c.chaves.prioridade=[p2PrioridadeDoNumero(p,c.prioridade)];
 // Título limpo (30/11/2026; product-title.js): a Descrição sem a cor e sem AVULSO/SALVADO quando a Cor
 // e a Condição do produto já guardam isso; sem resposta do DaVinci (cor e condições vazias), o nome
 // inteiro. M-200 (30/11/2026): sem selo de Condição ao lado do nome; a Condição é a coluna Condição.
 // `titulo` é o da lista com as colunas Cor, Modelo e Condição à vista e o do Excel (que leva sempre as
 // colunas Cor e Condição e os dados da China); os das outras combinações de colunas saem do
 // p2TituloOf (p2DescCell).
 // Modelo da mala (30/11/2026): com os dados da China, sai também do parêntese do fornecedor o que eles
 // já guardam ("(DT - DTLG014 - DT17)" some; "(OM - PPB810 - Black - Premium - …)" vira "(Premium - …)").
 c.titulos={};c.titulo=p2TituloOf(p,c,true,true,true);
 // O que a busca da barra acha além do nome: a Cor e as Condições, como escritas e sem acento; e, na
 // mala, o modelo e a cor da China e o fornecedor, como escritos e também sem espaço nem hífen (o campo
 // guarda "DT-LG014" e o título dizia "DTLG014": os dois acham, também no kit, que nunca teve isso no nome)
 // e com espaço ou hífen um no lugar do outro ("DT LG014", "AL-OB2058" para o campo "AL OB2058").
 const daChina=c.china?[c.china.modelo,c.china.cor,c.china.fornecedor].filter(Boolean):[];
 const achar=[c.cor,c.produto_modelo,r?.produto_modelo_fabricante,...condicoes,...daChina,...daChina.flatMap(v=>[tituloChave(v),v.replace(/[\s-]+/g,' '),v.replace(/[\s-]+/g,'-')])].filter(Boolean).join(' ').toLowerCase();
 c.busca=achar?`${achar} ${tituloNorm(achar)}`:'';
 p2CellsCache.set(p,c);return c;
}
// O título da lista conforme as colunas à vista, guardado por combinação: a cor só sai com a coluna Cor
// (comCor), AVULSO/SALVADO só saem com a coluna Condição (comCondicao, revisão da M-200) — sem a coluna,
// isso não apareceria em mais nenhum lugar da linha — e o que os dados da China guardam só sai do
// parêntese com a coluna Produto modelo (comModelo; M-212). M-456 (04/12/2026): o modelo e a cor da China
// não aparecem mais na linha (ficam no Excel); o parêntese continua saindo igual.
// M-515 (06/12/2026): com a coluna Produto modelo também vai a regra da mala (product-title.js): no Centro de
// custo Mala saem as palavras do Produto modelo e o parêntese do fabricante (fica a característica). O Excel
// e a Movimentação usam sempre essa; a busca continua no nome inteiro.
function p2TituloOf(p,c,comCor,comModelo,comCondicao){
 const k=(comCor?1:0)+(comModelo?2:0)+(comCondicao?4:0);
 const produto=comModelo?{modelo:c.produto_modelo,centro:c.cost_center,composto:p.kind==='kit'}:null;
 return c.titulos[k]??=tituloLimpo(p.name,comCor?c.cor:'',comCondicao?c.condicoes:[],comModelo?c.china:null,produto).texto;
}
// M-647: a descrição é o texto salvo, independente do Layout.
const p2DescriptionText=p=>String(p.name??'')||'—';
function p2DescCell(p,extra=''){
 const name=String(p.name??''),titulo=p2DescriptionText(p);
 return `<td class="desc-inteira"${titulo!==name?` title="${esc(name)}"`:''}><div class="p2-desc"><button type="button" class="p2-name" data-edit-product="${esc(p.sku)}" title="${esc(name)}">${esc(titulo)}</button>${extra}</div></td>`;
}
// A busca da barra (app.js, catalogMatches) acha também pela Cor e pela Condição: "preto" e "avulso"
// acham o produto mesmo com o título limpo (e mesmo que o título nunca tenha dito isso).
const p2SearchExtra=p=>p2CellsOf(p).busca;
// Custo como o Preço escrevia (vírgula e 2 casas); sem custo, "—" como o Preço sem preço.
const p2Cost=v=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?'—':brl(v).replace(/^R\$\s*/,'');
// M-363: o número de um código é o botão do quadro de estoque dele (contorno só nesta célula); sem código
// naquela tag, ou serviço, "—" sem clique. O Total soma o produto inteiro — o código fora das tags só aparece
// nele — e não abre nada. Os dois com o lançamento recente da tela (stockShownAvailable).
// 10/12/2026, Marco: o simples sem registro naquele armazém mostra 0 (numeroZeraSemArmazem), sem clique: não há
// código para abrir; o serviço segue "—". O composto não tem baixa nem saldo próprios ("os compostos não são dados
// baixa diretamente").
// 12/12/2026, Eduardo (no lugar do "—" sempre, de 10/12): em cada tag o composto mostra quantos kits as peças
// DAQUELE armazém montam (numeroKitSaldos, product-number.js: a peça com menos, dividida pela quantidade no kit,
// para baixo; o disponível da peça é o número que esta lista mostra para ela, com o lançamento recente). Peça sem
// registro, desconhecida, 0 ou negativa naquele armazém: "—", nunca 0. O Total é a soma das tags que deram número.
// O número do composto é o botão do quadro dele, com as peças (M-42): o código do kit naquela tag ou, sem ele, o
// principal da linha; o "—" é botão só onde o kit tem código (como antes). Sem as tags de Cadastros, "—".
const p2StockShown=p=>hasComposition(p)?'—':qty(stockShownAvailable(p));
const p2StockBotao=(p,texto)=>`<button type="button" class="p2-stock" data-stock-side="${esc(p.sku)}" title="Ver o estoque de ${esc(p.sku)}">${texto}</button>`;
function p2StockCell(p,saldo='',vazio='—'){
 const stock=!p?vazio:p.kind==='service'?'—':p2StockBotao(p,p2StockShown(p));
 return `<td class="p2-num p2-stock-cell${saldo}${p&&p.sku===sideStockSku?' is-open':''}">${stock}</td>`;
}
// A célula do composto numa tag: `kit` = numeroKitSaldos(grupo) já lido (uma vez por linha); `principal` = o código
// principal da linha, que vai em data-kit-de para o stockPaintSkus refazer a célula no lugar (com data-kit-tag).
const p2KitCodigo=(grupo,t,n,principal)=>grupo.tags[t]?.produto||(n===undefined?null:principal);
const p2KitConteudo=(grupo,t,kit,principal)=>{const n=kit.tags[t],p=p2KitCodigo(grupo,t,n,principal);return p?p2StockBotao(p,n===undefined?'—':qty(n)):'—';};
// O kit sem código na tag usa o mesmo código em mais de uma célula: o contorno fica só na tag clicada (a da lista
// guardada no clique, product-stock.js), como no simples (M-363). '' = não veio de uma célula de kit.
let p2KitTagAberta='';
const p2KitAberta=(sku,t)=>!!sku&&sku===sideStockSku&&(!p2KitTagAberta||p2KitTagAberta===t);
function p2KitCell(grupo,t,kit,principal){
 const n=kit.tags[t],p=p2KitCodigo(grupo,t,n,principal);
 return `<td class="p2-num p2-stock-cell p2-saldo${p2KitAberta(p?.sku,t)?' is-open':''}" data-kit-tag="${esc(t)}" data-kit-de="${esc(principal.sku)}">${p2KitConteudo(grupo,t,kit,principal)}</td>`;
}
const p2KitTotal=kit=>kit.total===null?'—':qty(kit.total);
const p2StockTotal=grupo=>grupo.kit?p2KitTotal(numeroKitSaldos(grupo,stockShownAvailable)):qty(numeroSaldos(grupo,p=>({disponivel:stockShownAvailable(p)})).total.disponivel);
// M-742 (10/12/2026): o 0 do armazém que o Simples ainda não abriu é o botão da Entrada nele (numeroAbreArmazem
// diz o código, dg200.ci; sem ele — mala e eletro fora do .cd, inativo, composto — o 0 fica sem clique).
const p2StockAbre=codigo=>`<button type="button" class="p2-stock p2-stock-abrir" data-stock-abrir="${esc(codigo)}" title="Lançar a entrada no ${esc(codigo)} (abre o armazém)">0</button>`;
function p2StockCells(linha){
 const {grupo,p}=linha;if(!grupo)return p2StockCell(p);
 if(grupo.kit){const kit=numeroKitSaldos(grupo,stockShownAvailable);return p2StockCols().slice(0,-1).map(t=>p2KitCell(grupo,t,kit,p)).join('')+`<td class="p2-num p2-saldo p2-total" data-stock-total="${esc(p.sku)}">${p2KitTotal(kit)}</td>`;}
 const vazio=numeroZeraSemArmazem(grupo)?'0':'—';
 return p2StockCols().slice(0,-1).map(t=>{const abre=grupo.tags[t]?'':numeroAbreArmazem(grupo,t);return p2StockCell(grupo.tags[t]?.produto,' p2-saldo',abre?p2StockAbre(abre):vazio);}).join('')+`<td class="p2-num p2-saldo p2-total" data-stock-total="${esc(p.sku)}">${p2StockTotal(grupo)}</td>`;
}
// Uma célula da lista: texto centralizado como o Código, em uma linha e sem clique (Fotos e Embalagem têm o
// selo da M-128). M-363: o código principal da linha, com o Código sem a tag; vazio, em toda coluna: "—".
function p2ListCell(column,linha){
 const key=column.key,p=linha.p,text=v=>{const t=v||'—';return `<td class="p2-num"${t!=='—'?` title="${esc(t)}"`:''}>${esc(t)}</td>`;};
 if(key==='code')return `<td class="p2-num">${esc(linha.grupo?numeroEscrito(p.sku):p.sku)}</td>`;
 if(key==='cost')return `<td class="p2-num">${p2Cost(p.cost_price)}</td>`;
 if(key==='stock')return p2StockCells(linha);
 const c=p2CellsOf(p);
 if(key==='prioridade')return text(c.chaves.prioridade[0]);
 if(key==='photo'||key==='packaging')return p2MidiaCell(key,p,c.midias);
 // M-212 e M-456: o Modelo do certificado e o Produto modelo (com ou sem dados da China) só como texto.
 return text(c[key]);
}
// M-128 (28/11/2026): Fotos e Embalagem com um selo curto no lugar de "Sim"/"Não" — "3 fotos" (só
// vídeos: "2 vídeos") e "3 arquivos" —, que abre a MESMA janela do quadro Fotos / Embalagem do cadastro
// (a moldura, erp-abrir-midias com a linha da Tabela de Preços e a aba). Sem arquivo (nenhum, pasta
// vazia ou produto sem linha): "—" em cinza, sem clique; a lista não envia nada (o envio continua
// pelo cadastro). A Embalagem decide pela contagem (o `embalagem` do DaVinci = "tem pasta" não muda).
// A lista só chega para quem pode ver a Tabela de Preços (a mesma permissão da janela). Fora da
// moldura (o ERP aberto direto em /erp) ou sem a linha: a contagem, sem clique e sem a dica.
const p2ListFrame=()=>document.body.classList.contains('embedded')&&window.parent!==window;
function p2MidiaCell(key,p,m){
 const photos=key==='photo',n=photos?m?.fotos||m?.videos:m?.embalagens;
 if(!n)return '<td class="p2-num p2-midia-col"><span class="p2-list-midia-none">—</span></td>';
 const label=photos?(m.fotos?plural(m.fotos,'foto','fotos'):plural(m.videos,'vídeo','vídeos')):plural(m.embalagens,'arquivo','arquivos');
 const tip=photos?`Abrir as fotos: ${label}${m.fotos&&m.videos?` e ${plural(m.videos,'vídeo','vídeos')}`:''}`:`Abrir a embalagem: ${label}`;
 const id=String(p.price_table?.pricing_id??'');
 const selo=id&&p2ListFrame()
  ?`<button type="button" class="p2-list-midia" data-p2-list-midia="${photos?'fotos':'embalagens'}" data-pricing-id="${esc(id)}" title="${esc(tip)}" aria-label="${esc(tip)}">${esc(label)}</button>`
  :`<span class="p2-list-midia">${esc(label)}</span>`;
 return `<td class="p2-num p2-midia-col">${selo}</td>`;
}
// O que a janela da moldura mudou numa linha (envio, recontagem, troca de pasta; aberta daqui ou do
// cadastro) chega como erp-midias: só da própria moldura. A lista troca as contagens dos produtos
// daquela linha, sem pedir a lista de novo ao DaVinci.
window.addEventListener('message',e=>{
 if(e.origin!==location.origin||window.parent===window||e.source!==window.parent)return;
 const m=e.data||{},id=String(m.pricing_id||'');
 if(m.tipo!=='erp-midias'||!id||!m.campos||typeof m.campos!=='object')return;
 const next={...p2Rules.produtos};let changed=false;
 for(const p of state?.products||[]){
  const r=next[p.sku];if(!r||String(p.price_table?.pricing_id??'')!==id)continue;
  const kept={...r};for(const k of ['fotos_count','videos_count','embalagens_count'])if(Object.hasOwn(m.campos,k))kept[k]=m.campos[k];
  // M-529: ligou a pasta (caminho ou link) = saiu de "Sem pasta"; desligou (os dois vazios) = entrou.
  const tem=k=>!!String(m.campos[k]??'').trim(),veio=k=>Object.hasOwn(m.campos,k);
  if(tem('fotos_path')||tem('fotos_url'))kept.fotos_pasta=true;else if(veio('fotos_path')&&veio('fotos_url'))kept.fotos_pasta=false;
  next[p.sku]=kept;changed=true;
 }
 if(!changed)return;
 p2Rules={...p2Rules,produtos:next};
 if(page!=='products'||editingProduct||productsView!=='products')return;
 if(document.activeElement?.matches?.('#catalog-search [name=query],[data-bar-menu-box] input:not([type=checkbox]):not([type=radio])'))return;
 render();
});
// M-487: o envio ou a recontagem de Fotos medidas e Fotos salvado (os quadros do produto, erp-midias-produto) troca a
// contagem dos códigos daquele produto (sku_base), sem pedir a lista de novo: só o Excel a lê, nada a redesenhar.
const P2_QUADRO_CONTAGEM={medidas:'fotos_medidas_count',salvado:'fotos_salvado_count'};
window.addEventListener('message',e=>{
 if(e.origin!==location.origin||window.parent===window||e.source!==window.parent)return;
 const m=e.data||{},chave=Object.hasOwn(P2_QUADRO_CONTAGEM,String(m.quadro))?P2_QUADRO_CONTAGEM[m.quadro]:'';
 if(m.tipo!=='erp-midias-produto'||!chave||!m.sku_base||!m.campos||typeof m.campos!=='object'||!Object.hasOwn(m.campos,'fotos_count'))return;
 const next={...p2Rules.produtos};let changed=false;
 for(const [sku,r] of Object.entries(next))if(r&&r.sku_base===m.sku_base&&Object.hasOwn(r,chave)){next[sku]={...r,[chave]:m.campos.fotos_count};changed=true;}
 if(changed)p2Rules={...p2Rules,produtos:next};
});

// M-116: filtros por coluna no menu Layout. Cor, Categoria, Categoria de venda, Tag de envio e Centro
// de custo: caixas com os textos da coluna na lista inteira (sem busca nem filtros), guardando o que
// foi DESMARCADO (tudo marcado = sem filtro; nada marcado = nenhum produto; '' = "(em branco)").
// Condição de venda: só quem tem condição vigente com piso ≥ o número ("sem piso" não tem número: não
// passa). Valem para a lista inteira, com a busca e a barra; não são gravados (zeram ao recarregar)
// e, como os da barra, continuam no Atualizar e na volta do cadastro.
// M-363 (03/12/2026): a Tag de envio saiu daqui (o filtro Tags da barra continua).
// M-127 (28/11/2026): Condição, como a Cor, mas com UMA caixa por condição (A–Z; nunca a combinação
// "Avulso, Salvado"), e o "(em branco)" de quem não tem nenhuma: passa quem tem pelo menos uma das
// marcadas. O filtro da Margem mínima saiu com a coluna.
// M-138 (28/11/2026): Fotos e Embalagem ganham caixas FIXAS (não saem do texto da célula: "3 fotos",
// "7 vídeos" e "—" não viram opção): "Com fotos" / "Sem fotos" e "Com embalagem" / "Sem embalagem",
// sempre as duas, e o "(em branco)" no fim só se houver produto sem resposta do DaVinci (midias null:
// a lista não chegou, deu erro ou falta a permissão). Com fotos = fotos_count > 0 (o vídeo NÃO conta:
// "7 vídeos" é "Sem fotos"); Com embalagem = embalagens_count > 0, o número do selo.
// M-139: Estoque com o MESMO filtro do botão Estoque da barra (P2_BAR_FILTERS): um estado só,
// catalogUnchecked.stock; marcar num lugar muda o outro, e o Layout acende também por ele. M-371: o quadro.
// M-140: Custo com "Igual a" / "Maior que" / "Menor que" (bolinhas, começa em "Igual a") e um valor
// em R$, comparado em centavos com o custo arredondado como a célula mostra; "maior" e "menor" não
// incluem o igual; custo vazio ("—") não passa.
// M-229 (02/12/2026): Produto modelo e Composição como a Cor (os nomes em uso, A–Z com número na ordem, e
// "(em branco)"; no Produto modelo, "Buscar modelo..." só esconde nomes); Certificado (Isento é Sim) e
// DUIMP com Sim/Não fixas e Formato com Composto/Simples fixas, como Fotos. Garantia e Dimensões têm estado
// próprio (P2_RANGE_FILTERS): "Maior que" / "Menor que" um número e "Sem garantia" / "Sem preenchimento".
// M-294 (02/12/2026): Prioridade com caixas (p2PrioridadeOptions / p2PrioridadeValores).
// M-518/M-525 (06/12/2026): Compras e Vendas com Sim/Não fixas, como a DUIMP (o kit cai em "Não" no Compras).
// M-529 (06/12/2026), item 5: o filtro Mídias da sub-aba Produtos da tela Vendas (Sem pasta / Sem fotos / Sem
// embalagem), que sai, vira estas caixas: Fotos ganha a 3ª caixa fixa, "Sem pasta" (a linha sem pasta de fotos no
// MEGA — sem o caminho e sem o link, a regra da sub-aba e do cadastro — e o produto sem linha). Quem cai nela não
// cai em "Sem fotos" (a sub-aba contava os dois no "Sem fotos": aqui são as caixas "Sem fotos" e "Sem pasta"
// marcadas). "Sem embalagem" continua a da M-138, a mesma da sub-aba (sem pasta, pasta vazia ou sem contagem).
const P2_CHECK_FILTERS=['cor','category','sale_category','cost_center','condicao','photo','packaging','produto_modelo','certificado','composicao','duimp','formato','prioridade','compras','vendas'],P2_NUMBER_FILTERS=['special','cost'],P2_BAR_FILTERS=['stock'];
const P2_MIDIA_FILTERS={photo:['Com fotos','Sem fotos','Sem pasta'],packaging:['Com embalagem','Sem embalagem']};
const P2_FIXED_FILTERS={certificado:['Sim','Não'],duimp:['Sim','Não'],formato:['Composto','Simples'],compras:['Sim','Não'],vendas:['Sim','Não']},P2_RANGE_FILTERS=['dimensoes','garantia'];
const P2_COST_OPS=[['eq','Igual a'],['gt','Maior que'],['lt','Menor que']];
let p2LayoutOff=Object.fromEntries(P2_CHECK_FILTERS.map(k=>[k,new Set()])),p2LayoutNumbers={special:'',cost:''},p2LayoutCostOp='eq';
let p2LayoutOpen=new Set(),p2LayoutVersion=0;
// M-229: Garantia começa com "Maior que" marcada e o campo vazio (sem filtro); "Sem garantia" desmarca as
// bolinhas e esvazia o campo. Dimensões: Real ou Anúncio e, por medida, nenhuma bolinha marcada.
let p2Garantia={op:'gt',valor:'',sem:false},p2Medidas={base:'real',...Object.fromEntries(P2_MEDIDAS.map(([k])=>[k,{op:'',valor:''}]))},p2ModeloBusca='';
// M-138: em que caixa de Fotos / Embalagem o produto cai ('' = sem dado: "(em branco)").
function p2MidiaKey(m,key){
 if(!m)return '';
 const [com,sem,semPasta]=P2_MIDIA_FILTERS[key];
 if(key==='photo'&&m.semPasta)return semPasta;
 return (key==='photo'?m.fotos:m.embalagens)>0?com:sem;
}
// As opções em que o produto cai num filtro de caixas: o texto da célula ou, na Condição, cada uma
// das condições dele ('' = nenhuma); em Fotos e Embalagem, a caixa fixa (M-138). M-229: Certificado,
// Composição, DUIMP e Formato pelas `chaves` (p2CellsM229); o Produto modelo pelo nome da célula.
const p2FilterKeysOf=(c,key)=>key==='condicao'?(c.condicoes.length?c.condicoes:['']):P2_MIDIA_FILTERS[key]?[p2MidiaKey(c.midias,key)]:Object.hasOwn(c.chaves,key)?c.chaves[key]:[c[key]];
const p2LayoutLabel=key=>p2ListColumns.find(c=>c.key===key)?.label||key;
// M-140: o valor do Custo em centavos. Só dois formatos ("R$" na frente é ignorado): com milhar
// ("1.000", "1.318", "1.000.000", "1.318,5") ou sem ("630", "630,5", "630.50"); "0" vale.
// Vazio ou outra coisa ("-5", "abc", "1e3", "1.0000") = sem filtro.
function p2CostTyped(text){
 const t=String(text||'').trim().replace(/^R\$\s*/i,'');
 const m=/^(\d{1,3}(?:\.\d{3})+)(?:,(\d{1,2}))?$/.exec(t)||/^(\d+)(?:[.,](\d{1,2}))?$/.exec(t);
 if(!m)return null;
 const cents=Number(m[1].replace(/\./g,''))*100+Number((m[2]||'').padEnd(2,'0'));
 return Number.isSafeInteger(cents)?cents:null;
}
// O custo do produto em centavos, arredondado como a célula mostra (o mesmo texto do p2Cost:
// 629,9950 → "630,00" → 63000); sem custo ("—") = null.
function p2CostCents(v){
 const t=p2Cost(v);if(t==='—')return null;
 const cents=Number(t.replace(/\D/g,''));return t.includes('-')?-cents:cents;
}
// "18", "18,5", "18.5", "18%" → número; vazio ou outra coisa = sem filtro. No Custo, os centavos (M-140).
function p2LayoutNumber(key){
 if(key==='cost')return p2CostTyped(p2LayoutNumbers.cost);
 const t=String(p2LayoutNumbers[key]||'').trim().replace(/%$/,'').trim().replace(',','.');
 if(!t)return null;const n=Number(t);return Number.isFinite(n)?n:null;
}
// M-229: o número da Garantia e de cada medida. Vírgula ou ponto = decimal (o ponto nunca é milhar, ao
// contrário do Custo): "20", "20,5", "20.5", "1.000" (= 1). Vazio, letra ou negativo = sem filtro, sem aviso.
function p2RangeNumber(text){const t=String(text??'').trim().replace(',','.');return /^(\d+\.?\d*|\.\d+)$/.test(t)?Number(t):null;}
// O que vale agora (null = sem filtro). Garantia: {op:'sem'} ou {op:'gt'|'lt', n}. Dimensões: Real ou Anúncio e
// as medidas com bolinha (e número, menos em "Sem preenchimento"), que valem juntas: {base, medidas:[[chave, op, n]]}.
function p2GarantiaPlan(){
 const g=p2Garantia;if(g.sem)return {op:'sem'};
 const n=p2RangeNumber(g.valor);return g.op&&n!==null?{op:g.op,n}:null;
}
function p2MedidasPlan(){
 const medidas=P2_MEDIDAS.map(([k])=>{const m=p2Medidas[k];if(m.op==='sem')return [k,'sem',null];const n=p2RangeNumber(m.valor);return m.op&&n!==null?[k,m.op,n]:null;}).filter(Boolean);
 return medidas.length?{base:p2Medidas.base,medidas}:null;
}
const p2RangePlan=key=>key==='garantia'?p2GarantiaPlan():p2MedidasPlan();
// Um valor (undefined = sem resposta do DaVinci: nunca passa). "Sem garantia" / "Sem preenchimento" = vazio ou
// zero; "Maior que" e "Menor que" não incluem o igual nem trazem vazio ou zero.
const p2RangePasses=(v,op,n)=>v!==undefined&&(op==='sem'?!(v>0):v>0&&(op==='gt'?v>n:v<n));
// Mudou a Garantia ou as Dimensões (bolinha, caixinha, Real/Anúncio): o que muda o filtro volta a lista à
// página 1 e limpa a seleção (p2LayoutChanged, como no Custo); o resto só redesenha o menu.
function p2RangeSet(key,mudar,focus){
 const antes=JSON.stringify(p2RangePlan(key));mudar();
 if(JSON.stringify(p2RangePlan(key))!==antes)p2LayoutChanged(focus);else{render();p2Refocus(focus);}
}
// O campo vale enquanto digita (250 ms depois da última tecla, como a Condição de venda e o Custo) e ao sair
// dele. Digitar sem bolinha marca "Maior que" (na Garantia, desmarca "Sem garantia").
let p2RangeTyping=0;
function p2RangeTyped(input,wait){
 clearTimeout(p2RangeTyping);const campo=input.dataset.layoutRange,typed=input.value,key=campo==='garantia'?'garantia':'dimensoes';
 const apply=()=>{
  const s=campo==='garantia'?p2Garantia:p2Medidas[campo];if(!s||s.valor===typed)return;
  const antes=JSON.stringify(p2RangePlan(key)),marca=!!typed.trim()&&(!s.op||(campo==='garantia'&&p2Garantia.sem)),focus=p2Sel('data-layout-range',campo);
  s.valor=typed;if(marca){s.op=s.op||'gt';if(campo==='garantia')p2Garantia.sem=false;}
  if(JSON.stringify(p2RangePlan(key))!==antes)p2LayoutChanged(focus);else if(marca){render();p2Refocus(focus);}
 };
 if(wait)p2RangeTyping=setTimeout(apply,wait);else apply();
}
// "Buscar modelo..." (Produto modelo): esconde os nomes que não têm o texto (sem diferenciar maiúscula nem
// acento); não mexe nas marcas, e "Marcar todas" / "Limpar" valem para todos. O "(em branco)" fica.
const p2BuscaEsconde=(v,q)=>!!q&&v!==''&&!tituloNorm(v).includes(q);
function p2BuscaApply(input){
 const q=tituloNorm(p2ModeloBusca);
 for(const i of input.closest('[data-layout-filter-box]')?.querySelectorAll('[data-layout-value]')||[])i.closest('label').hidden=p2BuscaEsconde(i.value,q);
}
// M-229 item 8: o redesenho (um filtro, uma coluna, a lista do DaVinci que chega) não volta o menu Layout nem
// a lista de caixinhas aberta ao topo: guardado ao desenhar o menu (productLayoutMenu, com o menu de antes
// ainda na tela) e devolvido depois do desenho (fitBarMenu).
// M-371: e os outros menus com o quadro do Estoque (o da barra e o Excel); só volta no mesmo menu.
let p2LayoutScroll=null;
const p2MenuRola=()=>document.querySelector('[data-bar-menu-box=layout],[data-bar-menu-box=excel],[data-catalog-menu-box=stock]');
function p2LayoutScrollKeep(){
 const box=p2MenuRola();
 p2LayoutScroll=box?{de:box.getAttribute('aria-label'),menu:box.scrollTop,valores:Object.fromEntries([...box.querySelectorAll('[data-layout-filter-box]')].map(f=>[f.dataset.layoutFilterBox,f.querySelector('.p2-layout-values')?.scrollTop||0]))}:null;
}
function p2LayoutScrollBack(){
 const s=p2LayoutScroll,box=s&&p2MenuRola();p2LayoutScroll=null;if(!box||box.getAttribute('aria-label')!==s.de)return;
 if(s.menu)box.scrollTop=s.menu;
 for(const f of box.querySelectorAll('[data-layout-filter-box]')){const v=f.querySelector('.p2-layout-values'),top=s.valores[f.dataset.layoutFilterBox];if(v&&top)v.scrollTop=top;}
}
// M-139: o filtro de caixas do Layout que mora na barra (Estoque) lê e grava o estado da barra.
const p2OffOf=key=>P2_BAR_FILTERS.includes(key)?catalogUnchecked[key]:p2LayoutOff[key];
function p2OffSet(key,off){if(P2_BAR_FILTERS.includes(key))catalogUnchecked[key]=off;else p2LayoutOff[key]=off;}
// Os valores de cada filtro de caixas, guardados até mudar o que muda as células (p2CellsInputs).
let p2ValuesCache={},p2ValuesFrom=[];
function p2FilterValues(key){
 const from=p2CellsInputs();
 if(from.some((v,i)=>v!==p2ValuesFrom[i])){p2ValuesCache={};p2ValuesFrom=from;}
 if(p2ValuesCache[key])return p2ValuesCache[key];
 const seen=new Set();let blank=false;
 for(const p of state?.products||[]){if(productStatusOf(p)==='deleted')continue;for(const v of p2FilterKeysOf(p2CellsOf(p),key))if(v==='')blank=true;else seen.add(v);}
 // M-138: as duas caixas fixas aparecem sempre (já em A–Z); "(em branco)" só se houver produto assim.
 // M-229: também Sim/Não (Certificado, DUIMP) e Composto/Simples (Formato), nesta ordem.
 const fixas=P2_MIDIA_FILTERS[key]||P2_FIXED_FILTERS[key];
 if(fixas)return p2ValuesCache[key]=[...fixas,...(blank?['']:[])];
 // M-229: Composição e Produto modelo em A–Z com o número na ordem (Kit 2 antes de Kit 10).
 const numeric=key==='composicao'||key==='produto_modelo';
 return p2ValuesCache[key]=[...[...seen].sort((a,b)=>a.localeCompare(b,'pt-BR',numeric?{numeric:true}:undefined)),...(blank?['']:[])];
}
// M-294 (02/12/2026): a célula Prioridade, pela prioridade_estoque que o POST /lista devolve em cada código
// (a do número; null no kit, no inativo e no produto da própria tag): ".sp", ou "—" sem ela. Sem resposta
// do DaVinci, ou DaVinci de antes (sem o campo): vazia — e "(em branco)" no filtro, como a DUIMP.
function p2PrioridadeCelula(r){
 if(!r||typeof r!=='object'||!Object.hasOwn(r,'prioridade_estoque'))return '';
 return p2PrioridadeTag(r.prioridade_estoque)||P2_SEM_PRIORIDADE;
}
// M-363: a do número — a tag que algum código dele traz; sem nenhuma, "—" se o DaVinci respondeu por algum.
function p2PrioridadeDoNumero(p,propria){
 const todas=(p2Grupo(p)?.codigos||[]).map(c=>p2PrioridadeCelula(p2Rules.produtos[c.sku]));
 return todas.find(t=>t&&t!==P2_SEM_PRIORIDADE)||todas.find(Boolean)||propria;
}
// O filtro: "Com prioridade" e, dentro (recuo de 26px), as tags de venda (as de Cadastros › Tag de envio
// que a prioridade aceita — .ci, .dv, .pi, .ra, .sa, .sp — e que algum produto da lista tem, mais alguma que a lista do
// DaVinci tenha devolvido), em A–Z; "Sem prioridade" (as linhas "—") sempre; "(em branco)" só se houver
// produto sem resposta. "Com prioridade" marca ou desmarca todas as tags e fica marcada com uma marcada.
const P2_PRIORIDADE_VENDA=['.ci','.dv','.pi','.ra','.sa','.sp'],P2_SEM_PRIORIDADE='—';
function p2PrioridadeOptions(){
 const vistos=p2FilterValues('prioridade');
 return p2ValuesCache.prioridade_opcoes??=(()=>{
  const venda=catalogListOf('tags_envio').map(t=>String(t).trim().toLowerCase()).filter(t=>P2_PRIORIDADE_VENDA.includes(t)),tags=new Set(vistos.filter(v=>v&&v!==P2_SEM_PRIORIDADE));
  for(const p of state?.products||[])if(productStatusOf(p)!=='deleted'){const t=p2TagOf(p.sku,venda);if(t)tags.add(t);}
  return [...[...tags].sort((a,b)=>a.localeCompare(b,'pt-BR')).map(t=>[t,t]),[P2_SEM_PRIORIDADE,'Sem prioridade'],...(vistos.includes('')?[['','(em branco)']]:[])];
 })();
}
const p2PrioridadeTags=options=>options.filter(([v])=>v&&v!==P2_SEM_PRIORIDADE);
function p2PrioridadeValores(off,options){
 const linha=([v,t],sub)=>`<label${sub?' class="p2-layout-sub"':''}><input type="checkbox" data-layout-value="prioridade" value="${esc(v)}" ${off.has(v)?'':'checked'}>${esc(t)}</label>`,tags=p2PrioridadeTags(options);
 return `<label><input type="checkbox" data-layout-prioridade-com ${tags.some(([v])=>!off.has(v))?'checked':''}>Com prioridade</label>${tags.map(o=>linha(o,true)).join('')}${options.filter(([v])=>!v||v===P2_SEM_PRIORIDADE).map(o=>linha(o,false)).join('')}`;
}
// As caixas de um filtro do Layout: [valor, texto]. No Estoque, as da barra (M-139). M-294: na Prioridade, as dela.
const p2FilterOptions=key=>P2_BAR_FILTERS.includes(key)?catalogFilterOptions(key):key==='prioridade'?p2PrioridadeOptions():p2FilterValues(key).map(v=>[v,v===''?'(em branco)':v]);
function p2FilterOn(key){
 if(P2_NUMBER_FILTERS.includes(key))return p2LayoutNumber(key)!==null;
 if(P2_RANGE_FILTERS.includes(key))return p2RangePlan(key)!==null;
 if(key==='stock')return p2EstoqueFiltro()!==null;
 const off=p2OffOf(key);return off.size>0&&p2FilterOptions(key).some(([v])=>off.has(v));
}
// M-139: o Estoque da barra também acende o Layout (Tags e Situação da barra, não). M-629: a Produto categoria
// filtra só no Layout e acende como as outras colunas.
const p2LayoutFiltered=()=>[...P2_CHECK_FILTERS,...P2_BAR_FILTERS,...P2_NUMBER_FILTERS,...P2_RANGE_FILTERS].some(p2FilterOn);
let p2Plan=null,p2PlanVersion=-1;
// O Estoque não entra aqui: ele passa por productPassesSlices com os outros filtros da barra.
function p2LayoutPasses(p){
 if(p2PlanVersion!==p2LayoutVersion){
  p2PlanVersion=p2LayoutVersion;
  const checks=P2_CHECK_FILTERS.filter(k=>p2LayoutOff[k].size).map(k=>[k,p2LayoutOff[k]]),special=p2LayoutNumber('special'),cost=p2LayoutNumber('cost');
  const garantia=p2GarantiaPlan(),medidas=p2MedidasPlan();
  p2Plan=checks.length||special!==null||cost!==null||garantia||medidas?{checks,special,cost,op:p2LayoutCostOp,garantia,medidas}:null;
 }
 if(!p2Plan)return true;
 const c=p2CellsOf(p);
 for(const [key,off] of p2Plan.checks)if(!p2FilterKeysOf(c,key).some(v=>!off.has(v)))return false;
 if(p2Plan.special!==null&&!(c.specialOn&&c.specialFloor!==null&&c.specialFloor>=p2Plan.special))return false;
 if(p2Plan.cost!==null){
  const cents=c.costCents===undefined?(c.costCents=p2CostCents(p.cost_price)):c.costCents;
  if(cents===null||(p2Plan.op==='gt'?!(cents>p2Plan.cost):p2Plan.op==='lt'?!(cents<p2Plan.cost):cents!==p2Plan.cost))return false;
 }
 // M-229: Garantia em meses e as medidas (Real do ERP ou Anúncio do DaVinci), todas juntas.
 if(p2Plan.garantia&&!p2RangePasses(c.garantiaMeses,p2Plan.garantia.op,p2Plan.garantia.n))return false;
 if(p2Plan.medidas){const m=p2Plan.medidas.base==='anuncio'?c.anuncio:c.real;for(const [k,op,n] of p2Plan.medidas.medidas)if(!p2RangePasses(m[k],op,n))return false;}
 return true;
}
// Filtro mudou: a lista inteira, de novo da primeira página (como os filtros da barra).
function p2LayoutChanged(focus){p2LayoutVersion++;catalogOffset=0;productSelection.clear();render();p2Refocus(focus);}
function p2Refocus(selector){
 if(!selector)return;
 const el=document.querySelector(selector);if(!el)return;
 el.focus();if(el.type==='text'||el.matches('[data-layout-number]'))el.setSelectionRange?.(el.value.length,el.value.length);
}
const p2Sel=(attr,key,value)=>`[${attr}="${key}"]${value===undefined?'':`[value="${String(value).replace(/["\\]/g,'\\$&')}"]`}`;
function p2FilterBox(key){
 const label=p2LayoutLabel(key),number=(text,unit='%')=>`<label class="p2-layout-number">${text?`<span>${text}</span>`:''}<input data-layout-number="${key}" value="${esc(p2LayoutNumbers[key])}" inputmode="decimal" maxlength="8" placeholder="0" autocomplete="off" aria-label="${esc(label)} em %"><span>${unit}</span></label>`;
 let body;
 if(key==='stock')body=p2EstoqueQuadro();
 else if(key==='special')body=number('margem a partir de');
 // M-140: as três bolinhas (uma escolha só, A–Z) e, numa linha, "R$" e o valor.
 else if(key==='cost')body=`<div class="p2-layout-ops" role="radiogroup" aria-label="Comparar o ${esc(label)}">${P2_COST_OPS.map(([v,t])=>`<label><input type="radio" name="p2-layout-custo" value="${v}" data-layout-cost-op ${p2LayoutCostOp===v?'checked':''}>${t}</label>`).join('')}</div><label class="p2-layout-number p2-layout-cost"><span>R$</span><input data-layout-number="cost" value="${esc(p2LayoutNumbers.cost)}" inputmode="decimal" maxlength="12" placeholder="0,00" autocomplete="off" aria-label="${esc(label)} em R$"></label>`;
 // M-229: Garantia — "Maior que" e "Menor que" lado a lado; embaixo, o campo e "meses"; embaixo, "Sem garantia".
 else if(key==='garantia'){
  const g=p2Garantia;
  body=`<div class="p2-layout-ops p2-layout-lado" role="radiogroup" aria-label="Comparar a ${esc(label)}">${P2_COST_OPS.slice(1).map(([v,t])=>`<label><input type="radio" name="p2-layout-garantia" value="${v}" data-layout-garantia-op ${g.op===v?'checked':''}>${t}</label>`).join('')}</div><label class="p2-layout-number"><input data-layout-range="garantia" value="${esc(g.valor)}" inputmode="decimal" maxlength="8" placeholder="0" autocomplete="off" aria-label="${esc(label)} em meses"><span>meses</span></label><label><input type="checkbox" data-layout-garantia-sem ${g.sem?'checked':''}>Sem garantia</label>`;
 }
 // M-229: Dimensões — "Real" ou "Anúncio" e, por medida, o campo à direita do nome e, embaixo, as bolinhas
 // (nenhuma marcada; clicar de novo desmarca). "Sem preenchimento" esvazia e trava o campo.
 else if(key==='dimensoes'){
  const base=`<div class="p2-layout-ops p2-layout-lado" role="radiogroup" aria-label="${esc(label)}: Real ou Anúncio">${[['real','Real'],['anuncio','Anúncio']].map(([v,t])=>`<label><input type="radio" name="p2-layout-medidas" value="${v}" data-layout-medidas-base ${p2Medidas.base===v?'checked':''}>${t}</label>`).join('')}</div>`;
  body=base+P2_MEDIDAS.map(([k,nome])=>{
   const m=p2Medidas[k],ops=[...P2_COST_OPS.slice(1),['sem','Sem preenchimento']];
   return `<div class="p2-layout-medida" data-layout-medida="${k}"><label class="p2-layout-number"><span>${esc(nome)}</span><input data-layout-range="${k}" value="${esc(m.valor)}" inputmode="decimal" maxlength="8" placeholder="0" autocomplete="off" aria-label="${esc(nome)}"${m.op==='sem'?' disabled':''}></label><div class="p2-layout-ops p2-layout-lado" role="radiogroup" aria-label="Comparar ${esc(nome)}">${ops.map(([v,t])=>`<label><input type="radio" name="p2-layout-medida-${k}" value="${v}" data-layout-medida-op="${k}" ${m.op===v?'checked':''}>${t}</label>`).join('')}</div></div>`;
  }).join('');
 }
 else{
  const off=p2OffOf(key),options=p2FilterOptions(key),q=key==='produto_modelo'?tituloNorm(p2ModeloBusca):'';
  // M-229: no Produto modelo, "Buscar modelo..." no alto (só esconde nomes).
  const busca=key==='produto_modelo'?`<label class="lst-menu-search p2-layout-busca">${catalogBarIcons.search}<input data-layout-busca="${key}" value="${esc(p2ModeloBusca)}" placeholder="Buscar modelo..." aria-label="Buscar modelo" autocomplete="off"></label>`:'';
  body=`${busca}<div class="catalog-bar-menu-head"><button type="button" data-layout-filter-all="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-layout-filter-none="${key}">Limpar</button></div><div class="p2-layout-values">${key==='prioridade'?p2PrioridadeValores(off,options):options.length?options.map(([v,t])=>`<label${p2BuscaEsconde(v,q)?' hidden':''}><input type="checkbox" data-layout-value="${key}" value="${esc(v)}" ${off.has(v)?'':'checked'}>${esc(t)}</label>`).join(''):'<p class="catalog-bar-note">Nenhum produto na lista.</p>'}</div>`;
 }
 return `<div class="p2-layout-filter" data-layout-filter-box="${key}" role="group" aria-label="Filtrar ${esc(label)}">${body}</div>`;
}
function productLayoutMenu(){
 const open=productBarMenu==='layout';
 p2LayoutScrollKeep();
 const row=c=>{
  const filter=P2_CHECK_FILTERS.includes(c.key)||P2_BAR_FILTERS.includes(c.key)||P2_NUMBER_FILTERS.includes(c.key)||P2_RANGE_FILTERS.includes(c.key),on=filter&&p2FilterOn(c.key),expanded=filter&&p2LayoutOpen.has(c.key);
  const link=filter?`<button type="button" class="p2-layout-link${on?' is-on':''}" data-layout-filter="${c.key}" aria-expanded="${expanded}" aria-label="${on?'Filtro ligado':'Filtrar'}: ${esc(c.label)}">${on?'Filtro ligado':'Filtrar'}</button>`:'';
  return `<div class="p2-layout-row" data-layout-row="${c.key}">${ordemAlca(P2_ORDEM,c.key)}<label><input type="checkbox" data-layout-column="${c.key}" ${p2ColumnShown(c.key)?'checked':''}>${esc(c.label)}</label>${link}</div>${c.key==='stock'?p2LayoutTags():''}${expanded?p2FilterBox(c.key):''}`;
 };
 // M-255: depois das colunas, um traço fino e a caixinha "Tabela de estoque", igual às das colunas, sem
 // "Filtrar" e com atributo próprio (não é data-layout-column).
 const sideTable=open?`<div class="p2-layout-extra"><div class="p2-layout-row"><label><input type="checkbox" data-layout-tabela-estoque ${p2SideTableOn()?'checked':''}>Tabela de estoque</label></div></div>`:'';
 const menu=open?`<div class="catalog-bar-menu p2-layout-menu" data-bar-menu-box="layout" role="group" aria-label="Layout"><div class="catalog-bar-menu-head"><button type="button" data-layout-all>Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-layout-none>Limpar</button>${ordemOriginal(P2_ORDEM)}</div><div class="p2-layout-options">${ordemLista(P2_ORDEM).map(row).join('')}</div>${sideTable}</div>`:'';
 return `<div class="catalog-bar-filter" data-bar-menu-wrap><button type="button" class="catalog-bar-button${p2LayoutFiltered()?' is-filtered':''}" data-bar-menu="layout" aria-haspopup="true" aria-expanded="${open}" title="Escolher as colunas que a lista mostra">Layout${catalogBarIcons.down}</button>${menu}</div>`;
}

// M-45/M-46/M-47: Configuração ▾ → "Alterar em massa" nos itens marcados. Abre sempre sem nada
// marcado (ninguém altera sem querer); só muda o que estiver marcado.
// Regra sem tag de armazém (10/12/2026): a linha "Tag" (M-46) saiu; ficam Categoria e Preço. O
// `tag` do bulkDefaults fica desligado e nada na tela o liga (a troca dormente está em bulkTag).
const bulkDefaults=()=>({category:{on:false,value:catalogListOf('categorias')[0]||''},tag:{on:false,value:catalogListOf('tags_envio')[0]||''},price:{on:false,action:'set',amount:'',mode:'value'}});
let bulkEdit=null,bulkBusy=false,bulkScope='';
// O botão Aplicar: "Aplicando…" enquanto envia (o menu continua aberto: repetir depois de ficar sem
// resposta é clicar de novo no MESMO menu, com a mesma chave do preço).
function bulkApplyLabel(n){return bulkBusy?'Aplicando…':n?`Aplicar ${n===1?'ao item':`aos ${qty(n)} itens`}`:'Aplicar';}
// M-363: conta códigos (cada linha marcada leva os dela) e diz quais são, antes do Aplicar. Vai só o que o
// menu mostrou e ainda passa nos filtros (o saldo ao vivo muda o filtro Estoque com o menu aberto).
// Depois de um envio sem resposta, ou que já gravou alguma parte, o MESMO menu fica com os códigos dele até
// fechar (`bulkEnvio`): repetir é mandar os mesmos, com a mesma chave do preço, ainda que o saldo ou a
// categoria nova os tenha tirado do filtro.
let bulkSkus=[],bulkEnvio=null;
const bulkPreso=()=>bulkEnvio?.scope===bulkScope?bulkEnvio.skus:null;
function bulkSelected(){const agora=new Set(productSelected());return bulkPreso()||bulkSkus.filter(sku=>agora.has(sku));}
function bulkApplyState(){const go=document.querySelector('[data-bulk-apply]'),n=go?bulkSelected().length:0;if(go){go.disabled=bulkBusy||!n;go.textContent=bulkApplyLabel(n);}}
function productConfigMenu(skus=productSelected()){
 skus=bulkSkus=bulkPreso()||skus;
 const open=productBarMenu==='config',n=skus.length,b=bulkEdit||=bulkDefaults();
 const select=(field,label,values,current)=>`<select data-bulk-field="${field}" aria-label="${label}">${values.map(([v,t])=>`<option value="${esc(v)}" ${v===current?'selected':''}>${esc(t)}</option>`).join('')}</select>`;
 const line=(key,label,fields)=>`<div class="catalog-bar-bulk"><label class="catalog-bar-line"><input type="checkbox" data-bulk-on="${key}" ${b[key].on?'checked':''}>${label}</label>${fields}</div>`;
 const menu=open?`<div class="catalog-bar-menu catalog-bar-config" data-bar-menu-box="config" data-idem-scope="${esc(bulkScope)}" role="group" aria-label="Alterar em massa"><div class="catalog-bar-menu-title">Alterar em massa</div><p class="catalog-bar-note" data-bulk-count>${n?plural(n,'item selecionado','itens selecionados'):'Selecione itens na lista'}</p>${n?`<p class="catalog-bar-note p2-bulk-codes" data-bulk-codes>${esc(p2Codigos(skus))}</p>`:''}${
  line('category','Categoria',select('category.value','Categoria nova',catalogListOf('categorias').map(c=>[c,c]),b.category.value))}${
  line('price','Preço',select('price.action','Ação no preço',[['set','Novo preço'],['increase','Acrescer'],['decrease','Descontar']],b.price.action)+`<input data-bulk-field="price.amount" value="${esc(b.price.amount)}" inputmode="decimal" placeholder="0,00" aria-label="Valor" autocomplete="off">`+select('price.mode','Tipo do valor',[['value','R$'],['percent','%']],b.price.action==='set'?'value':b.price.mode).replace('<select',`<select ${b.price.action==='set'?'disabled':''}`))
 }<p class="catalog-bar-note">Só muda o que estiver marcado. Vale para todos os itens selecionados.</p><div class="catalog-bar-menu-foot"><button type="button" class="catalog-bar-button catalog-bar-primary" data-bulk-apply ${n&&!bulkBusy?'':'disabled'}>${bulkApplyLabel(n)}</button></div>${p2MegaSecao()}</div>`:'';
 return `<div class="catalog-bar-filter" data-bar-menu-wrap><button type="button" class="catalog-bar-button" data-bar-menu="config" aria-haspopup="true" aria-expanded="${open}">${catalogBarIcons.gear}Configuração${catalogBarIcons.down}</button>${menu}</div>`;
}
// M-529 (06/12/2026), item 5: o MEGA da sub-aba Produtos da tela Vendas (que sai) mora no fim deste menu,
// depois de um traço fino: o selo (Verificando MEGA… / MEGA conectado / MEGA desconectado — Conectar / MEGA fora
// do ar), "Vincular pastas pelo nome…" (procura a pasta de cada produto sem pasta e mostra a prévia; só o "Ligar
// N produto(s)" da prévia grava) e "Recontar fotos e embalagens". As MESMAS rotas do DaVinci (/api/pricing/mega/
// status, login, sync e counts/refresh), com o login da pessoa (same-origin, o caminho que o cadastro já usa
// para /api/pricing/mega/products/{id}), e a MESMA permissão de antes: administrador ou "editar" de
// tabela_precos_produtos — lida do /api/auth/me (role e permissions, a regra do useCan da tela Vendas) na 1ª
// vez que o menu abre. Quem não tem não vê a seção; sem resposta do /me, ela fica escondida e a leitura volta
// na próxima abertura (o servidor confere a permissão de novo em cada rota). O selo é lido uma vez por
// abertura da tela (e de novo pelo próprio selo e pelo Vincular). Fotos e Embalagens de cada produto
// continuam abrindo no cadastro (product-details.js), pela pasta da linha.
const megaP2={pode:null,lendo:false,status:null,info:'',vinculando:false,contando:false,ligando:false,pastasMarca:'',pastasTexto:'',pastasLendo:false};
const p2MegaPodeDe=me=>!!me&&typeof me==='object'&&(me.role==='admin'||me.permissions?.tabela_precos_produtos?.edit===true);
function p2MegaSelo(){
 const s=megaP2.status;
 if(s==='conectado')return `<span class="p2-mega-selo is-ok" data-mega-selo="conectado"${megaP2.info?` title="${esc(`Conta: ${megaP2.info}`)}"`:''}><i aria-hidden="true"></i>MEGA conectado</span>`;
 if(s==='desconectado')return '<button type="button" class="p2-mega-selo is-ambar" data-mega-selo="desconectado" data-mega-conectar title="Entrar na conta MEGA (feito uma vez; a sessão fica salva no servidor)"><i aria-hidden="true"></i>MEGA desconectado — Conectar</button>';
 if(s==='fora')return `<button type="button" class="p2-mega-selo is-cinza" data-mega-selo="fora" data-mega-verificar title="${esc(`${megaP2.info||'O MEGA não respondeu'} — clique para verificar de novo`)}"><i aria-hidden="true"></i>MEGA fora do ar</button>`;
 return '<span class="p2-mega-selo is-ver" data-mega-selo="verificando" aria-busy="true">Verificando MEGA…</span>';
}
function p2MegaSecao(){
 if(megaP2.pode!==true)return '<div class="p2-mega" data-mega-box hidden></div>';
 const busy=on=>on?' disabled aria-busy="true"':'';
 return `<div class="p2-mega" data-mega-box role="group" aria-label="Fotos no MEGA"><div class="catalog-bar-menu-title">Fotos no MEGA</div><div class="p2-mega-status">${p2MegaSelo()}</div><button type="button" class="catalog-bar-item" data-mega-vincular title="Procura no MEGA uma pasta com o nome de cada produto sem pasta e mostra a prévia antes de gravar"${busy(megaP2.vinculando)}>${megaP2.vinculando?'Buscando pastas…':'Vincular pastas pelo nome…'}</button><button type="button" class="catalog-bar-item" data-mega-recontar title="Conta de novo as fotos, os vídeos e as embalagens de todas as pastas do MEGA"${busy(megaP2.contando)}>${megaP2.contando?'Recontando…':'Recontar fotos e embalagens'}</button></div>`;
}
// Só a seção muda (o resto do menu, com o que já foi marcado nele, fica).
function p2MegaRedesenha(){const box=document.querySelector('[data-bar-menu-box=config] [data-mega-box]');if(!box)return;box.outerHTML=p2MegaSecao();fitBarMenu();}
// A recusa em texto simples. "not logged" (o MEGA saiu da conta) = o selo volta a "desconectado".
function p2MegaErro(d,status){
 const det=d?.detail,msg=String((det&&typeof det==='object'?det.message:det)||'').trim();
 if(/not logged/i.test(msg)){megaP2.status='desconectado';return 'A conta MEGA não está conectada: clique em "MEGA desconectado — Conectar", no menu Configuração.';}
 if(status===401)return 'Entre de novo no DaVinci e tente outra vez.';
 if(status===403)return 'Você não tem permissão para mexer nas fotos do MEGA.';
 if(status===502||status===503)return msg?`O MEGA não respondeu: ${msg}`:'O MEGA não respondeu agora. Tente de novo.';
 if(status>=500)return 'O DaVinci não respondeu agora. Tente de novo.';
 return msg||'O DaVinci não aceitou agora. Tente de novo.';
}
async function p2MegaPede(url,body){
 const init=body===undefined?{credentials:'same-origin',headers:{Accept:'application/json'}}:{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',Accept:'application/json'},body:JSON.stringify(body)};
 let r;try{r=await fetch(url,init);}catch(_){throw new Error('Sem resposta do DaVinci. Tente de novo.');}
 let d=null;try{d=await r.json();}catch(_){}
 if(!r.ok)throw new Error(p2MegaErro(d,r.status));
 return d||{};
}
function p2MegaGuarda(st){
 if(!st?.available){megaP2.status='fora';megaP2.info=String(st?.error||'serviço do MEGA não está no ar');}
 else if(!st.logged_in){megaP2.status='desconectado';megaP2.info='';}
 else{megaP2.status='conectado';megaP2.info=String(st.email||'');}
 return megaP2.status;
}
async function p2MegaStatus(){
 megaP2.status='verificando';p2MegaRedesenha();
 try{p2MegaGuarda(await p2MegaPede('/api/pricing/mega/status'));}
 catch(e){megaP2.status='fora';megaP2.info=e.message;}
 p2MegaRedesenha();
}
async function p2MegaPermissao(){
 if(megaP2.lendo)return;
 megaP2.lendo=true;
 try{const r=await fetch('/api/auth/me',{credentials:'same-origin',headers:{Accept:'application/json'}});if(r.ok)megaP2.pode=p2MegaPodeDe(await r.json());}
 catch(_){/* sem resposta: escondida, lê de novo na próxima abertura */}
 finally{megaP2.lendo=false;}
 if(megaP2.pode===true&&megaP2.status===null)p2MegaStatus();else p2MegaRedesenha();
}
// Ao abrir o menu: a permissão (uma vez) e o selo (uma vez por abertura da tela).
function p2MegaAbrir(){
 if(megaP2.pode===null)p2MegaPermissao();
 else if(megaP2.pode===true&&megaP2.status===null)p2MegaStatus();
}
// Depois de ligar pastas ou recontar: a lista relê as contagens no DaVinci, e o cadastro também (a próxima
// abertura lê a linha de novo).
function p2MegaReler(){
 if(typeof productMediaData!=='undefined')for(const id in productMediaData)delete productMediaData[id];
 p2Rules.stale=true;
 if(page==='products'&&!editingProduct&&productsView==='products')render();
}
async function p2MegaVincular(){
 if(megaP2.vinculando)return;
 megaP2.vinculando=true;p2MegaRedesenha();
 try{
  const s=p2MegaGuarda(await p2MegaPede('/api/pricing/mega/status'));
  if(s==='fora'){message(`MEGA fora do ar: ${megaP2.info}`,true);return;}
  if(s==='desconectado'){p2MegaLogin(true);return;}
  await p2MegaPrevia();
 }catch(e){message(e.message,true);}
 finally{megaP2.vinculando=false;p2MegaRedesenha();}
}
async function p2MegaPrevia(){
 const rep=await p2MegaPede('/api/pricing/mega/sync',{dry_run:true,only_missing:true});
 closeProductBarMenu();p2MegaPreviaJanela(rep);
}
function p2MegaDetalhe(itens,titulo,linha){
 return Array.isArray(itens)&&itens.length?`<details><summary>${esc(titulo(itens.length))}</summary><ul>${itens.map(i=>`<li>${esc(linha(i))}</li>`).join('')}</ul></details>`:'';
}
function p2MegaPreviaJanela(rep){
 const n=v=>Math.max(0,Number(v)||0),ligar=n(rep.to_apply),novos=(Array.isArray(rep.matched)?rep.matched:[]).filter(m=>!m.has_url);
 const tabela=ligar&&novos.length?`<div class="p2-mega-tabela"><table><tbody>${novos.map(m=>`<tr><td class="p2-code">${esc(m.sku)}</td><td>${esc(m.name)}</td><td>${esc(m.folder)}</td></tr>`).join('')}</tbody></table></div>`:'';
 const corpo=`<div class="p2-mega-previa"><p class="p2-dialog-info" data-mega-resumo>${plural(n(rep.folders_total),'pasta no MEGA','pastas no MEGA')} · ${plural(n(rep.matched_total),'produto casou pelo nome','produtos casaram pelo nome')} · <strong>${qty(ligar)}</strong> ${ligar===1?'vai ser ligado':'vão ser ligados'} à pasta agora (quem já tem pasta não muda). Nada é gravado antes de você clicar em "Ligar".</p>${n(rep.folders_total)?'':'<p class="p2-tag-warning">A conta MEGA ainda está sem pastas: use "Criar pastas no MEGA" para montar a estrutura (marca → uma pasta por modelo) a partir dos seus produtos.</p>'}${tabela}${
  p2MegaDetalhe(rep.ambiguous,k=>`${plural(k,'produto','produtos')} com mais de uma pasta possível (escolha no cadastro do produto: Fotos › "Escolher pasta existente…")`,a=>`${a.name} → ${(a.candidates||[]).join(' | ')}`)}${
  p2MegaDetalhe(rep.unmatched_products,k=>`${plural(k,'produto','produtos')} sem pasta no MEGA`,u=>u.name)}${
  p2MegaDetalhe(rep.unmatched_folders,k=>`${plural(k,'pasta','pastas')} do MEGA sem produto`,f=>f)
 }<p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer">${megaP2.pode===true?'<button type="button" class="secondary" data-mega-pastas>Criar pastas no MEGA…</button>':''}<button type="button" class="secondary" data-dialog-close>Fechar</button><button type="button" data-mega-ligar${ligar?'':' disabled'}>Ligar ${plural(ligar,'produto','produtos')}</button></div></div>`;
 return openProductDialog('p2-mega-previa','Vincular pastas pelo nome — prévia',corpo);
}
async function p2MegaLigar(dialog){
 if(megaP2.ligando)return;
 const go=dialog.querySelector('[data-mega-ligar]'),erro=dialog.querySelector('.p2-dialog-error'),rotulo=go.textContent;
 megaP2.ligando=true;dialog.dataset.busy='1';dialog.querySelectorAll('button').forEach(b=>{b.disabled=true;});go.textContent='Ligando…';erro.hidden=true;
 try{
  const rep=await p2MegaPede('/api/pricing/mega/sync',{dry_run:false,only_missing:true});
  dialog.dataset.busy='';actionKeysDrop(dialog.dataset.idemScope);dialog.remove();
  const erros=Array.isArray(rep.errors)?rep.errors.length:0;
  message(`Pastas vinculadas: ${plural(Number(rep.applied)||0,'produto ligado','produtos ligados')} à pasta do MEGA.${erros?` ${plural(erros,'erro','erros')} ao gerar o link.`:''}`,erros>0);
  p2MegaReler();
  // Reconta em seguida, sem segurar nada (como a sub-aba fazia).
  p2MegaRecontar(true);
 }catch(e){dialog.dataset.busy='';dialog.querySelectorAll('button').forEach(b=>{b.disabled=false;});go.textContent=rotulo;erro.textContent=e.message;erro.hidden=false;}
 finally{megaP2.ligando=false;}
}
async function p2MegaRecontar(silencioso=false){
 if(megaP2.contando)return;
 megaP2.contando=true;p2MegaRedesenha();
 try{
  const rep=await p2MegaPede('/api/pricing/mega/counts/refresh',{});
  if(!silencioso)message(`Fotos e embalagens recontadas: ${plural(Number(rep.folders_counted)||0,'pasta contada','pastas contadas')}, ${plural(Number(rep.products_updated)||0,'produto atualizado','produtos atualizados')}.`);
  megaP2.contando=false;p2MegaReler();
 }catch(e){if(!silencioso)message(`Recontar fotos e embalagens: ${e.message}`,true);}
 finally{megaP2.contando=false;p2MegaRedesenha();}
}
// M-529 (fechamento): "Criar pastas no MEGA…", o botão que ficava na prévia do Vincular da sub-aba Produtos da tela
// Vendas (que saiu), no rodapé da mesma prévia daqui, com a MESMA permissão (a da seção: administrador ou "editar" de
// tabela_precos_produtos; a rota POST /api/pricing/mega/scaffold confere de novo) e o mesmo jeito: a janela com a
// pasta principal (o departamento) e os modelos, uma pasta por linha, sugeridos pelos nomes das linhas de Vendas
// sem link de fotos (a mesma limpeza de antes: corta tamanho/kit da mala e memória/cor do eletrônico, e tira o nome
// que é começo de outro). A pasta principal vinha da aba aberta (Celular, Malas ou Eletro); aqui, sem aba, vem
// preenchida quando todas essas linhas são de um departamento só, senão fica em branco para a pessoa digitar. O que
// foi digitado fica para a próxima abertura (só o vazio é preenchido de novo), como antes. "Criar N pastas" cria,
// avisa, relê a lista e mostra a prévia de novo.
const P2_MEGA_PASTA_POR_DEPT={celular:'Celular',mala:'Malas',eletro:'Eletro'};
function p2MegaSugerePastas(linhas){
 const out=[],seen=new Set();
 for(const p of linhas){
  if(!p||p.fotos_url)continue;
  let n=String(p.name||'').trim();if(!n)continue;
  if(/^uranyx\s/i.test(n)){n=n.split(/\s+-\s+/)[0].replace(/^uranyx\s+/i,'');n=n.replace(/\s+\d+\.\d+.*$/,'').replace(/\s*\(.*$/,'');}
  else if(/\b(mala|maleta)\b/i.test(n))n=n.replace(/\s+(mala|maleta)\b.*$/i,'');
  else n=n.split(/\s+-\s+/)[0].replace(/\s+\d+\.\d+.*$/,'');
  n=n.replace(/\s*\+\s*acess\w*.*$/i,'').trim();
  if(!n)continue;
  const key=n.toLowerCase();if(!seen.has(key)){seen.add(key);out.push(n);}
 }
 const norm=t=>t.toLowerCase().normalize('NFKD').replace(/[\u0300-\u036f]/g,'').replace(/[^a-z0-9]+/g,' ').trim();
 return out.filter(a=>!out.some(b=>b!==a&&norm(b).startsWith(norm(a)+' ')));
}
function p2MegaPastaDoDept(linhas){
 const depts=new Set(linhas.filter(p=>p&&!p.fotos_url&&String(p.name||'').trim()).map(p=>String(p.department||'')));
 return depts.size===1?P2_MEGA_PASTA_POR_DEPT[[...depts][0]]||'':'';
}
const p2MegaNomes=t=>String(t||'').split('\n').map(x=>x.trim()).filter(Boolean);
async function p2MegaPastas(botao){
 if(megaP2.pastasLendo)return;
 let erro='';
 if(!megaP2.pastasMarca.trim()||!megaP2.pastasTexto.trim()){
  megaP2.pastasLendo=true;const rotulo=botao?.textContent;if(botao){botao.disabled=true;botao.textContent='Lendo os produtos…';}
  try{
   const linhas=await p2MegaPede('/api/pricing/products');const lista=Array.isArray(linhas)?linhas:[];
   if(!megaP2.pastasMarca.trim())megaP2.pastasMarca=p2MegaPastaDoDept(lista);
   if(!megaP2.pastasTexto.trim())megaP2.pastasTexto=p2MegaSugerePastas(lista).join('\n');
  }catch(e){erro=`Não deu para sugerir os modelos: ${e.message} Digite um por linha.`;}
  finally{megaP2.pastasLendo=false;if(botao?.isConnected){botao.disabled=false;botao.textContent=rotulo;}}
 }
 p2MegaPastasJanela(erro);
}
function p2MegaPastasJanela(erro=''){
 const dialog=openProductDialog('p2-mega-pastas','Criar pastas no MEGA',`<form id="p2-mega-pastas-form" class="p2-mega-pastas"><p class="p2-dialog-info">Cria a pasta do departamento com uma subpasta por modelo (ex.: /Malas/M2 listrada, /Celular/Fossibot S7) e já preenche o link de fotos de todos os produtos daquele modelo. As fotos e vídeos podem ser adicionados depois — o link continua o mesmo.</p><label>Pasta principal (departamento)<input name="brand" placeholder="Celular" maxlength="200" autocomplete="off" value="${esc(megaP2.pastasMarca)}"></label><label><span data-mega-pastas-conta></span><textarea name="names" rows="12" spellcheck="false">${esc(megaP2.pastasTexto)}</textarea></label><p class="p2-dialog-error" role="alert"${erro?'':' hidden'}>${esc(erro)}</p><div class="form-footer"><button type="button" class="secondary" data-dialog-close>Cancelar</button><button data-mega-criar></button></div></form>`);
 const form=dialog.querySelector('form'),campo=k=>form.elements.namedItem(k),go=form.querySelector('[data-mega-criar]');
 const conta=()=>{
  const k=p2MegaNomes(campo('names').value).length;
  form.querySelector('[data-mega-pastas-conta]').textContent=`Modelos — uma pasta por linha (${qty(k)}); edite à vontade`;
  if(dialog.dataset.busy!=='1'){go.textContent=`Criar ${plural(k,'pasta','pastas')}`;go.disabled=!k||!campo('brand').value.trim();}
 };
 form.addEventListener('input',()=>{megaP2.pastasMarca=campo('brand').value;megaP2.pastasTexto=campo('names').value;conta();});
 conta();
 form.addEventListener('submit',async e=>{
  e.preventDefault();
  if(dialog.dataset.busy==='1')return;
  const brand=campo('brand').value.trim(),names=p2MegaNomes(campo('names').value);
  if(!brand||!names.length)return;
  form.querySelector('.p2-dialog-error').hidden=true;sideDialogBusy(form,true,'Criando pastas…');
  let rep;
  try{rep=await p2MegaPede('/api/pricing/mega/scaffold',{brand,names});}
  catch(err){if(form.isConnected){sideDialogBusy(form,false);conta();sideDialogError(form,err.message);}else message(`Criar pastas no MEGA: ${err.message}`,true);return;}
  sideDialogBusy(form,false);actionKeysDrop(dialog.dataset.idemScope);dialog.remove();
  const num=v=>Math.max(0,Number(v)||0),sem=Array.isArray(rep.unmatched_products)?rep.unmatched_products.length:0,erros=Array.isArray(rep.errors)?rep.errors:[];
  const partes=[`${plural(num(rep.folders_created),'pasta','pastas')} em ${rep.brand_path||brand}`,`${plural(num(rep.applied),'produto recebeu','produtos receberam')} o link`];
  if(sem)partes.push(`${plural(sem,'produto continua','produtos continuam')} sem pasta`);
  if(erros.length)message(`Estrutura criada com avisos: ${partes.join(', ')}. ${erros.slice(0,3).join('; ')}`,true);
  else message(`Estrutura criada no MEGA: ${partes.join(', ')}.`);
  p2MegaReler();
  // A prévia de novo, com as pastas novas (como a sub-aba fazia).
  megaP2.vinculando=true;
  try{await p2MegaPrevia();}catch(err){message(`Vincular pastas pelo nome: ${err.message}`,true);}
  finally{megaP2.vinculando=false;p2MegaRedesenha();}
 });
 return dialog;
}
// O login (feito uma vez; a sessão fica no servidor, a senha não é guardada). Aberto pelo selo ou pelo
// Vincular (`previa`: conectou, já busca as pastas e mostra a prévia).
function p2MegaLogin(previa){
 closeProductBarMenu();
 const dialog=openProductDialog('p2-mega-login','Conectar conta MEGA',`<form id="p2-mega-login-form" class="p2-mega-login"><p class="p2-dialog-info">Feito uma vez só: a sessão fica salva no servidor. A senha não é guardada.</p><label>E-mail do MEGA<input name="email" type="email" autocomplete="username" maxlength="200"></label><label>Senha do MEGA<input name="password" type="password" autocomplete="current-password" maxlength="200"></label><label>Código de 2 fatores (só se a conta tiver)<input name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="12"></label><p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer"><button type="button" class="secondary" data-dialog-close>Cancelar</button><button>Conectar</button></div></form>`);
 const form=dialog.querySelector('form'),campo=k=>form.elements.namedItem(k);
 form.addEventListener('submit',async e=>{
  e.preventDefault();
  if(dialog.dataset.busy==='1')return;
  const email=campo('email').value.trim(),password=campo('password').value,code=campo('code').value.trim();
  if(!email||!password){sideDialogError(form,'Informe o e-mail e a senha do MEGA.');return;}
  form.querySelector('.p2-dialog-error').hidden=true;sideDialogBusy(form,true,'Conectando…');
  let res;
  try{res=await p2MegaPede('/api/pricing/mega/login',{email,password,code:code||null});}
  catch(err){if(form.isConnected){sideDialogBusy(form,false);sideDialogError(form,err.message);}else message(err.message,true);return;}
  if(!res.ok){sideDialogBusy(form,false);sideDialogError(form,String(res.message||'')||'O login não deu certo: confira o e-mail e a senha.');return;}
  campo('password').value='';campo('code').value='';
  megaP2.status='conectado';megaP2.info=email;
  sideDialogBusy(form,false);actionKeysDrop(dialog.dataset.idemScope);dialog.remove();
  if(!previa){message('MEGA conectado.');return;}
  message('MEGA conectado. Buscando pastas de fotos…');
  megaP2.vinculando=true;
  try{await p2MegaPrevia();}catch(err){message(err.message,true);}
  finally{megaP2.vinculando=false;p2MegaRedesenha();}
 });
}
// M-529: a janela de fotos da moldura (ErpTelas, erp-mega-desconectado) achou a conta MEGA desconectada e manda clicar
// em "MEGA desconectado — Conectar" aqui: o selo, lido ao abrir a tela, passa a esse. Só da própria moldura.
// Nunca lido (ou lendo agora): nada — a leitura diz como está.
window.addEventListener('message',e=>{
 if(e.origin!==location.origin||window.parent===window||e.source!==window.parent||e.data?.tipo!=='erp-mega-desconectado')return;
 if(megaP2.status===null||megaP2.status==='verificando')return;
 megaP2.status='desconectado';megaP2.info='';p2MegaRedesenha();
});
// M-231 (02/12/2026): Incluir ▾ — "+" na frente e a setinha, como os outros botões da barra. O menu só
// mostra; abrir não grava nada. Só administrador: quem a tela sabe que não é (state.me, atrás da porta de
// acesso) vê o botão desligado com a dica; sem saber quem é, vale a recusa do servidor (403 na janela). Não é
// a "Entrada" do painel de estoque (product-stock.js).
// M-742 (10/12/2026): um item só, "Novo produto" (o cadastro em branco, openNovoProduto); o Copiar produto saiu.
const p2IncludeAllowed=()=>!state?.me||state.me.admin!==false;
function productIncludeMenu(){
 const allowed=p2IncludeAllowed(),open=allowed&&productBarMenu==='incluir',tip=allowed?'':' title="Só administrador"';
 const menu=open?`<div class="catalog-bar-menu catalog-bar-incluir" data-bar-menu-box="incluir" role="group" aria-label="Incluir produto"><div class="catalog-bar-menu-title">Incluir produto</div><button type="button" class="catalog-bar-item" data-novo-open>Novo produto</button><p class="catalog-bar-note">Pede os campos obrigatórios. Os kits do celular são criados sozinhos.</p></div>`:'';
 return `<div class="catalog-bar-filter" data-bar-menu-wrap${tip}><button type="button" class="catalog-bar-button" data-bar-menu="incluir" aria-haspopup="true" aria-expanded="${open}"${allowed?'':` disabled${tip}`}>${catalogBarIcons.plus}Incluir${catalogBarIcons.down}</button>${menu}</div>`;
}
// "800,00", "1.234,56", "12.5" → "800.00", "1234.56", "12.5"; null se não for número.
function bulkAmount(text){
 let v=String(text||'').trim().replace(/\s|R\$|%/g,'');
 if(v.includes(','))v=v.replace(/\./g,'').replace(',','.');else if(/^\d{1,3}(\.\d{3})+$/.test(v))v=v.replace(/\./g,'');
 return /^\d+(\.\d+)?$/.test(v)?v:null;
}
// Rotas do ERP liberadas no modo Consulta (state.consulta.writes). Com `once`, leva um
// operation_key do menu aberto (`scope`; regras em product-stock.js, actionKey): o mesmo envio
// repetido no mesmo menu, logo depois de ficar sem resposta, não aplica duas vezes.
async function erpPost(url,body,{once=false,scope=''}={}){
 const signature=JSON.stringify(['erp',url,body]),sent=once?{...body,operation_key:actionKey(signature,scope)}:body;
 let r;
 try{r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json','X-ERP-Local':'1'},body:JSON.stringify(sent)});}
 catch(_){throw actionError(once?actionUncertain:'Sem resposta do ERP. Repita o mesmo envio para conferir: nada é aplicado duas vezes.',once);}
 let d=null;try{d=await r.json();}catch(_){}
 if(once&&!actionKeyKeeps(r.status,d?.code))actionKeyDone(signature);
 if(r.ok)return d||{};
 const text=d?.message||(typeof d?.detail==='string'?d.detail:d?.detail?.message);
 if(d?.code==='idempotency_conflict')throw actionError(`${text||'Esse envio já foi usado com outros dados.'} Confira a lista; para aplicar de novo, feche e abra o menu.`,false);
 // `recusado` (M-363): resposta definitiva, nada gravado por este envio.
 if(text)throw Object.assign(actionError(text,false),{recusado:!actionKeyKeeps(r.status,d?.code)});
 throw once&&r.status>=500?actionError(actionUncertain,true):actionError('Não foi possível gravar agora.',false);
}
// Na ordem: Categoria (ERP), Preço (ERP, confirmado antes), Tag por último (DaVinci: prévia →
// confirmação → troca no Bling). Para no primeiro erro, dizendo o que já mudou.
// Desde 10/12/2026 a Tag não tem mais a linha no menu (b.tag.on fica falso) e a rota responde 410.
async function applyBulk(){
 if(bulkBusy)return;
 const skus=bulkSelected(),n=skus.length,b=bulkEdit||bulkDefaults();
 if(!n){message('Selecione itens na lista.',true);return;}
 if(!b.category.on&&!b.tag.on&&!b.price.on){message('Marque Categoria ou Preço.',true);return;}
 const amount=b.price.on?bulkAmount(b.price.amount):null;
 if(b.price.on&&amount===null){message('Informe o valor do preço (ex.: 800,00).',true);return;}
 if(b.price.on&&b.price.action!=='set'&&!(Number(amount)>0)){message('Para acrescer ou descontar, o valor precisa ser maior que zero.',true);return;}
 if(b.price.on&&n>1000){message('O preço aceita até 1.000 códigos por vez: marque menos itens.',true);return;}
 if(b.tag.on&&n>200){message('A troca de tag aceita até 200 códigos por vez: marque menos itens.',true);return;}
 const trocar=b.tag.on?bulkTagSkus(skus):{skus:[],aviso:''};
 if(trocar.aviso&&!trocar.skus.length&&!b.category.on&&!b.price.on){message(trocar.aviso,true);return;}
 if(b.price.on&&!confirm(`Alterar o preço de ${plural(n,'código','códigos')}: ${p2Codigos(skus)}?`))return;
 const scope=bulkScope,antes=bulkEnvio;bulkEnvio={scope,skus};bulkBusy=true;bulkApplyState();
 const done=[];let wrote=false,tagError=false;
 try{
  if(b.category.on){
   let changed=0;const skipped=[];
   for(let i=0;i<n;i+=1000){const r=await erpPost('/api/erp-local/catalog/bulk-category',{skus:skus.slice(i,i+1000),category:b.category.value});changed+=Number(r.changed||0);skipped.push(...(r.skipped||[]));wrote=true;}
   done.push(`Categoria alterada em ${plural(changed,'código','códigos')}`+(skipped.length?` (sem mudança: ${skipped.slice(0,5).map(s=>`${s.sku} — ${s.reason}`).join('; ')}${skipped.length>5?'…':''})`:''));
  }
  if(b.price.on){
   const r=await erpPost('/api/erp-local/catalog/bulk-price',{skus,action:b.price.action,mode:b.price.action==='set'?'value':b.price.mode,amount},{once:true,scope});wrote=true;
   // Repetição de um envio que já tinha sido aplicado (a resposta se perdeu): o ERP devolve o de
   // antes com replayed — nada mudou agora, e a tela não diz que alterou.
   done.push(r.replayed?`Esse preço já tinha sido aplicado (${plural(Number(r.changed||0),'código','códigos')}): nada foi alterado de novo`:`Preço alterado em ${plural(Number(r.changed||0),'código','códigos')}`);
  }
  bulkBusy=false;closeProductBarMenu();
  if(trocar.aviso){done.push(trocar.aviso);tagError=true;}
  if(done.length)message(done.join(' · '),tagError);
  if(wrote)await refresh().catch(()=>{});
  if(trocar.skus.length){
   const t=await bulkTag(trocar.skus,b.tag.value,trocar.aviso);
   if(t.refresh)await refresh().catch(()=>{});
   if(t.note){done.push(t.note);tagError=tagError||!!t.error;}
  }
  if(done.length)message(done.join(' · '),tagError);
 }catch(error){
  if(error.recusado&&!wrote)bulkEnvio=antes;
  // Sem resposta com o menu já fechado: a repetição sairia com outra chave, então não pede para repetir.
  const open=!!document.querySelector(`[data-bar-menu-box="config"][data-idem-scope="${scope}"]`);
  message([...done,error.uncertain&&!open?'Pode ter sido gravado (o menu foi fechado durante o envio): confira a lista antes de aplicar de novo.':error.message].join(' · '),true);
  if(wrote)refresh().catch(()=>{});
 }
 finally{bulkBusy=false;bulkApplyState();}
}
// M-46: a tag é o fim do código, então trocar a tag é trocar o código no Bling (rota do DaVinci).
// Sem entrada na tela desde 10/12/2026 (regra sem tag de armazém): /api/produtos/trocar-tag responde 410.
// Antes de gravar, a prévia do servidor: quantos mudam, quantos pulam e por quê; só com o OK.
// M-363: dois códigos marcados do mesmo número virariam o mesmo código novo: o número fica de fora, com o aviso.
function bulkTagSkus(skus){
 const por=new Map(),de=new Map((state?.products||[]).map(p=>[p.sku,p2Grupo(p)]));
 for(const sku of skus){const g=de.get(sku)||sku;por.set(g,[...(por.get(g)||[]),sku]);}
 const repetidos=[...por.values()].filter(l=>l.length>1),fora=new Set(repetidos.flat());
 return {skus:skus.filter(sku=>!fora.has(sku)),aviso:repetidos.length?`Mais de um código marcado: ${repetidos.map(l=>numeroEscrito(l[0])).sort((a,b)=>a.localeCompare(b,'pt-BR',{numeric:true})).join(', ')}. Filtre uma tag em Tags.`:''};
}
function tagDialogList(items,line){return `<ul class="p2-tag-list">${items.map(line).join('')}</ul>`;}
async function bulkTag(skus,tag,aviso=''){
 const previa=await davinciPost('/api/produtos/trocar-tag/previa',{skus,tag});
 const itens=previa.itens||[],change=Number(previa.alterar??itens.filter(i=>i.acao==='alterar').length),skip=Number(previa.pular??itens.length-change);
 const summary=`${qty(change)} ${change===1?'será alterado':'serão alterados'}, ${qty(skip)} ${skip===1?'será pulado':'serão pulados'}`;
 const list=tagDialogList(itens,i=>`<li class="${i.acao==='alterar'?'is-ok':'is-skip'}" data-tag-item="${esc(i.sku)}"><span class="p2-code">${esc(i.sku)}</span>${i.novo?` → <span class="p2-code">${esc(i.novo)}</span>`:''}${i.acao==='alterar'?'':` <em>pulado: ${esc(i.motivo||'')}</em>`}</li>`);
 const dialog=openProductDialog('p2-tag-dialog',`Trocar a tag para ${esc(tag)}`,`<div class="p2-tag-body"><p class="p2-tag-summary"><strong>${summary}</strong></p>${list}${aviso?`<p class="p2-tag-warning">${esc(aviso)}</p>`:''}<p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer"><button type="button" class="secondary" data-tag-cancel>${change?'Cancelar':'Fechar'}</button>${change?`<button type="button" data-tag-confirm>Trocar ${change===1?'1 código':`${qty(change)} códigos`}</button>`:''}</div></div>`);
 // Resolve {refresh, note, error}: refresh = a lista tem de ser relida; note = o resultado, quando a
 // janela sumiu antes de a resposta chegar (vai para a faixa de aviso).
 return new Promise(resolve=>{
  let settled=false;const finish=v=>{if(!settled){settled=true;resolve(v);}};
  const shown=()=>({refresh:dialog.dataset.done==='1'});
  // ESC: bloqueado enquanto troca (openProductDialog); fora disso, fecha — com o resultado na tela, relê.
  dialog.addEventListener('close',()=>{if(dialog.dataset.busy!=='1')finish(shown());});
  dialog.addEventListener('click',async e=>{
   if(e.target.closest('[data-tag-cancel],[data-tag-close]')){if(dialog.dataset.busy==='1')return;actionKeysDrop(dialog.dataset.idemScope);dialog.remove();finish(shown());return;}
   const go=e.target.closest('[data-tag-confirm]');if(!go||go.disabled||dialog.dataset.busy==='1')return;
   const cancel=dialog.querySelector('[data-tag-cancel]'),label=go.textContent,box=dialog.querySelector('.p2-dialog-error');
   dialog.dataset.busy='1';go.disabled=true;go.textContent='Trocando…';if(cancel)cancel.disabled=true;box.hidden=true;
   try{
    const r=await davinciPost('/api/produtos/trocar-tag',{skus,tag},{idempotent:true,scope:dialog.dataset.idemScope});
    const ok=Number(r.ok||0),skipped=Number(r.pulado||0),failed=Number(r.falhou||0),word={ok:'trocado',pulado:'pulado',falhou:'falhou'};
    dialog.dataset.busy='';dialog.dataset.done='1';
    if(!dialog.isConnected){
     const bad=(r.itens||[]).filter(i=>i.estado==='falhou');
     finish({refresh:true,error:failed>0,note:`Troca de tag: ${plural(ok,'alterado','alterados')} · ${plural(skipped,'pulado','pulados')} · ${qty(failed)} com falha`+(bad.length?` (${bad.slice(0,5).map(i=>`${i.sku}: ${i.motivo||'falhou'}`).join('; ')}${bad.length>5?'…':''})`:'')});
     return;
    }
    dialog.querySelector('h2').textContent='Resultado da troca de tag';
    dialog.querySelector('.p2-tag-body').innerHTML=`<p class="p2-tag-summary"><strong>${plural(ok,'alterado','alterados')} · ${plural(skipped,'pulado','pulados')} · ${qty(failed)} com falha</strong></p>${tagDialogList(r.itens||[],i=>`<li class="is-${esc(i.estado)}" data-tag-result="${esc(i.sku)}"><span class="p2-code">${esc(i.sku)}</span>${i.novo?` → <span class="p2-code">${esc(i.novo)}</span>`:''} — ${esc(word[i.estado]||i.estado)}${i.motivo?`: ${esc(i.motivo)}`:''}</li>`)}<p class="p2-tag-warning">${estoqueProprio()?'Os códigos já mudaram aqui, no Estoque. No Bling e no DaVinci nada muda.':'A lista da tela Estoque leva até ~1 hora para mostrar o código novo.'}</p><div class="form-footer"><button type="button" data-tag-close>Fechar</button></div>`;
   }catch(error){
    dialog.dataset.busy='';
    if(!dialog.isConnected){finish({refresh:true,error:true,note:error.uncertain?'Troca de tag: pode ter sido gravada (a janela foi fechada durante o envio): confira os códigos na lista antes de trocar de novo.':`Troca de tag: ${error.message}`});return;}
    go.disabled=false;go.textContent=label;if(cancel)cancel.disabled=false;box.textContent=error.message;box.hidden=false;
   }
  });
 });
}
// M-742 (10/12/2026): Incluir ▾ → "Novo produto" (o Copiar produto saiu: o armazém deixou de fazer parte do
// código). A janela é o cadastro em branco, com os mesmos rótulos e o " *" nos obrigatórios; até o Salvar nada
// é gravado em lugar nenhum. Ao abrir lê só as listas de Cadastros (GET /api/produtos-incluir/opcoes: cores,
// condições e, de cada centro de custo, as categorias dele); ao digitar o código pede a prévia
// (POST /api/produtos-incluir/previa: só o código e o Formato — as peças do Composto e o Custo somado; a
// resposta de um código antigo é ignorada, c.seq). O Formato vem do código: com "+" ou tamanhos em sequência
// (b200.12.24) é Composto, senão Simples. "Falta preencher: …" lista o que falta (Custo 0 e NCM sem 8 números
// contam) e o Salvar só liga sem faltar nada. Salvar é UM envio (POST /api/produtos-incluir) com
// Idempotency-Key: a chave segue o envio (product-stock.js) — a mesma ao repetir o MESMO cadastro nesta
// janela, então nada é criado duas vezes; sem resposta, os campos travam e o Salvar repete o mesmo envio.
// O servidor cria o produto pelo número (sem armazém) e, no celular, os kits sozinho.
const P2_NOVO_SEM_RESPOSTA='Não deu para confirmar. Tente de novo: nada é criado duas vezes.';
const P2_NOVO_SOMA='Soma das peças.';
const P2_NOVO_CAMPOS=['name','sku','cost_price','ncm','duimp_padrao','ean','length_cm','width_cm','height_cm','gross_weight_kg','cor_id','centro_custo_id','category','categoria_venda_id','condicao_id'];
let p2Novo=null,P2_NOVO_ESPERA=350; // ms sem digitar antes de pedir a prévia do código
// A regra do servidor (kits_composto_m531.pela_regra): "+" ou tamanhos em sequência.
const p2NovoComposto=sku=>sku.includes('+')||/\.\d+\.\d+/.test(sku);
const p2NovoKind=sku=>!sku?'':p2NovoComposto(sku)?'kit':'simple';
const p2NovoCentro=c=>(c.opcoes?.centros||[]).find(x=>x.id===c.campos.centro_custo_id)||null;
// "100,00", "1.234,56" e "12.5" → número; vazio ou outro texto → NaN.
function p2NovoNumero(text){const t=String(text??'').trim().replace(/\s|R\$/g,'');if(!t)return NaN;return Number(t.includes(',')?t.replace(/\./g,'').replace(',','.'):t);}
// O que falta, na ordem do cadastro. Composto: sem Custo (é a soma das peças), NCM e DUIMP padrão; o centro
// que dispensa (Insumos): sem Categoria de venda e sem DUIMP padrão.
function p2NovoFalta(c){
 const v=c.campos,kind=p2NovoKind(v.sku),composto=kind==='kit',centro=p2NovoCentro(c);
 const pede=[['Descrição',!v.name.trim()],['Cor',!v.cor_id],['Formato',!kind],['Código (SKU)',!v.sku],['Centro de custo',!centro],['Categoria',!v.category],
  ['Categoria de venda',centro?.pede_categoria_venda!==false&&!v.categoria_venda_id],['Condição',!v.condicao_id],['Custo',!composto&&!(p2NovoNumero(v.cost_price)>0)],
  ['NCM',!composto&&v.ncm.replace(/\D/g,'').length!==8],['DUIMP padrão',!composto&&centro?.pede_duimp!==false&&!v.duimp_padrao.trim()]];
 return pede.filter(([,falta])=>falta).map(([rotulo])=>rotulo);
}
// O envio: só o que foi preenchido (o servidor confere tudo de novo). Composto não manda Custo nem medidas.
function p2NovoCorpo(c){
 const v=c.campos,kind=p2NovoKind(v.sku),composto=kind==='kit',centro=p2NovoCentro(c);
 const corpo={sku:v.sku,kind,name:v.name.trim().replace(/\s+/g,' '),category:v.category,cor_id:v.cor_id,centro_custo_id:v.centro_custo_id,condicao_id:v.condicao_id};
 if(centro?.pede_categoria_venda!==false&&v.categoria_venda_id)corpo.categoria_venda_id=v.categoria_venda_id;
 if(v.ean.trim())corpo.ean=v.ean.trim();
 if(composto)return corpo;
 corpo.cost_price=String(p2NovoNumero(v.cost_price));corpo.ncm=v.ncm.replace(/\D/g,'');
 if(centro?.pede_duimp!==false&&v.duimp_padrao.trim())corpo.duimp_padrao=v.duimp_padrao.trim();
 for(const k of ['length_cm','width_cm','height_cm','gross_weight_kg']){const n=p2NovoNumero(v[k]);if(n>0)corpo[k]=String(n);}
 return corpo;
}
function p2NovoHtml(){
 const campo=(nome,rotulo,extra='')=>`<label data-novo-campo="${nome}"><span data-novo-rotulo="${nome}">${rotulo}</span><input name="${nome}" autocomplete="off" ${extra}></label>`;
 const menu=(nome,rotulo)=>`<label data-novo-campo="${nome}"><span data-novo-rotulo="${nome}">${rotulo}</span><select name="${nome}" disabled><option value="">…</option></select></label>`;
 const fixo=(rotulo,valor)=>`<label>${rotulo}<input value="${valor}" disabled></label>`;
 const grupo=(nome,titulo,inner,extra='')=>`<section class="p2-novo-grupo" data-novo-grupo="${nome}"${extra}><h3>${titulo}</h3><div class="p2-novo-campos">${inner}</div></section>`;
 return `<form id="p2-novo-form" class="p2-dialog-form p2-novo" novalidate><fieldset class="p2-novo-fields" data-novo-fields>`
  +grupo('descricao','DESCRIÇÃO',campo('name','Descrição *','maxlength="120" class="p2-novo-largo"')+menu('cor_id','Cor *')+`<label data-novo-campo="kind"><span>Formato *</span><input data-novo-formato value="—" disabled title="Vem do código: com + ou tamanhos em sequência é Composto."></label>`+campo('sku','Código (SKU) *','maxlength="100" placeholder="ex.: dg200" autocapitalize="off" spellcheck="false"')+fixo('Situação','Ativo')+fixo('Compras','Não')+fixo('Vendas','Sim')+`<p class="p2-novo-erro" data-novo-sku-erro role="alert" hidden></p><p class="p2-novo-nota" data-novo-sku-nota hidden></p>`)
  +grupo('venda','VENDA',menu('centro_custo_id','Centro de custo *')+menu('category','Categoria *')+menu('categoria_venda_id','Categoria de venda *')+menu('condicao_id','Condição *')+campo('cost_price','Custo (R$) *','inputmode="decimal" maxlength="20"'))
  +grupo('fiscal','FISCAL',campo('ncm','NCM *','inputmode="numeric" maxlength="10" placeholder="8 números"')+campo('duimp_padrao','DUIMP padrão *','maxlength="75" class="p2-novo-largo"'))
  +grupo('dimensoes','DIMENSÕES E EAN',campo('length_cm','Comprimento (cm)','inputmode="decimal" maxlength="12"')+campo('width_cm','Largura (cm)','inputmode="decimal" maxlength="12"')+campo('height_cm','Altura (cm)','inputmode="decimal" maxlength="12"')+campo('gross_weight_kg','Peso (kg)','inputmode="decimal" maxlength="12"')+campo('ean','EAN','inputmode="numeric" maxlength="14"'))
  +grupo('estrutura','ESTRUTURA','<div class="p2-novo-tabela" data-novo-estrutura></div>',' hidden')
  +grupo('envio','ENVIO','<div class="p2-novo-tabela" data-novo-envio></div>')
  +`</fieldset><p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer"><span class="p2-novo-falta" data-novo-falta></span><button type="button" class="secondary" data-novo-cancel>Cancelar</button><button type="button" data-novo-save disabled>Salvar</button></div></form>`;
}
function openNovoProduto(){
 const dialog=openProductDialog('p2-novo-dialog','Novo produto',p2NovoHtml());
 const c=p2Novo={dialog,campos:Object.fromEntries(P2_NOVO_CAMPOS.map(k=>[k,''])),opcoes:null,previa:null,previaErro:'',seq:0,timer:0,busy:false,travado:false};
 dialog.addEventListener('input',e=>{
  const nome=e.target.name;if(!P2_NOVO_CAMPOS.includes(nome)||c.busy)return;
  if(nome==='sku'){const limpo=e.target.value.toLowerCase().replace(/\s+/g,'');if(limpo!==e.target.value)e.target.value=limpo;c.campos.sku=limpo;p2NovoCodigo(c);}
  else c.campos[nome]=e.target.value;
  if(nome==='centro_custo_id')p2NovoCentroMudou(c);
  p2NovoDraw(c);
 });
 dialog.addEventListener('click',e=>{
  if(e.target.closest('[data-novo-cancel]')){if(c.busy)return;clearTimeout(c.timer);actionKeysDrop(dialog.dataset.idemScope);dialog.remove();if(p2Novo===c)p2Novo=null;return;}
  if(e.target.closest('[data-novo-save]'))p2NovoSalvar(c);
 });
 p2NovoDraw(c);p2NovoLer(c);
 dialog.querySelector('[name=name]')?.focus();
 return dialog;
}
function p2NovoErro(c,text){const box=c.dialog.querySelector('.p2-dialog-error');box.textContent=text;box.hidden=!text;}
const p2NovoOpcoes=(lista,marcada,vazio='Escolha')=>`<option value="">${vazio}</option>`+lista.map(([valor,rotulo])=>`<option value="${esc(valor)}"${valor===marcada?' selected':''}>${esc(rotulo)}</option>`).join('');
// As listas de Cadastros, lidas uma vez ao abrir (nada do produto, que ainda não existe).
async function p2NovoLer(c){
 try{
  const r=await fetch('/api/produtos-incluir/opcoes',{credentials:'same-origin',headers:{Accept:'application/json'}}),data=await r.json().catch(()=>null);
  if(!c.dialog.isConnected)return;
  if(!r.ok){p2NovoErro(c,data?.detail?.message||(r.status===403?'Só administrador pode fazer isso.':'Não consegui ler as listas de Cadastros agora. Feche e abra de novo.'));return;}
  c.opcoes={cores:data?.cores||[],condicoes:data?.condicoes||[],centros:(data?.centros||[]).map(x=>({...x,id:String(x.id)}))};
  p2NovoMenus(c);p2NovoDraw(c);
 }catch(_){if(c.dialog.isConnected)p2NovoErro(c,'Sem resposta do DaVinci. Feche e abra de novo.');}
}
// Os menus, refeitos só quando as listas mudam (o que a pessoa escolheu fica marcado).
function p2NovoMenus(c){
 const d=c.dialog,o=c.opcoes,v=c.campos,centro=p2NovoCentro(c),por=nome=>d.querySelector(`select[name=${nome}]`);
 const por_id=lista=>lista.map(x=>[String(x.id),String(x.nome)]);
 por('cor_id').innerHTML=p2NovoOpcoes(por_id(o.cores),v.cor_id);
 por('condicao_id').innerHTML=p2NovoOpcoes(por_id(o.condicoes),v.condicao_id);
 por('centro_custo_id').innerHTML=p2NovoOpcoes(por_id(o.centros),v.centro_custo_id);
 por('category').innerHTML=centro?p2NovoOpcoes(centro.categorias.map(n=>[String(n),String(n)]),v.category):'<option value="">Escolha o centro de custo</option>';
 const vende=centro&&centro.pede_categoria_venda!==false;
 por('categoria_venda_id').innerHTML=vende?p2NovoOpcoes(por_id(centro.categorias_venda),v.categoria_venda_id):`<option value="">${centro?'Este centro não usa':'Escolha o centro de custo'}</option>`;
}
// Trocou o centro: a Categoria passa a ser só as dele, com uma já marcada (a do nome do centro; senão a 1ª),
// e a Categoria de venda de outra tabela sai.
function p2NovoCentroMudou(c){
 const centro=p2NovoCentro(c),nomes=centro?.categorias||[];
 c.campos.category=nomes.find(n=>String(n).toLowerCase()===String(centro?.nome||'').toLowerCase())||nomes[0]||'';
 c.campos.categoria_venda_id='';
 if(c.opcoes)p2NovoMenus(c);
}
// Mudou o código: a prévia antiga não vale mais; a nova é pedida depois de a pessoa parar de digitar.
function p2NovoCodigo(c){
 const seq=c.seq+=1;c.previa=null;c.previaErro='';clearTimeout(c.timer);
 if(!c.campos.sku)return;
 c.timer=setTimeout(async()=>{
  try{
   const r=await davinciPost('/api/produtos-incluir/previa',{sku:c.campos.sku});
   if(seq!==c.seq||!c.dialog.isConnected)return;
   c.previa=r||{};
  }catch(error){if(seq!==c.seq||!c.dialog.isConnected)return;c.previaErro=error.message;}
  p2NovoDraw(c);
 },P2_NOVO_ESPERA);
}
// O que depende do que foi digitado, no lugar (sem refazer os campos: o cursor fica onde está).
function p2NovoDraw(c){
 const d=c.dialog,v=c.campos,kind=p2NovoKind(v.sku),composto=kind==='kit',centro=p2NovoCentro(c),falta=p2NovoFalta(c),parado=c.busy||c.travado;
 d.querySelector('[data-novo-fields]').disabled=parado;
 d.querySelector('[data-novo-formato]').value=kind==='kit'?'Composto':kind==='simple'?'Simples':'—';
 for(const s of d.querySelectorAll('select')){
  const nome=s.name,sem=!c.opcoes||(nome==='category'&&!centro)||(nome==='categoria_venda_id'&&(!centro||centro.pede_categoria_venda===false));
  s.disabled=sem;if(c.opcoes&&s.value!==v[nome])s.value=v[nome];
 }
 // O " *" segue a regra: Composto sem Custo próprio, NCM e DUIMP; o centro que dispensa, sem Categoria de venda e DUIMP.
 const rotulos={cost_price:['Custo (R$)',true],ncm:['NCM',!composto],duimp_padrao:['DUIMP padrão',!composto&&centro?.pede_duimp!==false],categoria_venda_id:['Categoria de venda',centro?.pede_categoria_venda!==false]};
 for(const [nome,[texto,obrigatorio]] of Object.entries(rotulos))d.querySelector(`[data-novo-rotulo=${nome}]`).textContent=texto+(obrigatorio?' *':'');
 const custo=d.querySelector('[name=cost_price]');
 custo.disabled=composto;custo.title=composto?P2_NOVO_SOMA:'';
 if(composto)custo.value=c.previa?.custo!=null&&c.previa.custo!==''?p2Cost(c.previa.custo):'';else if(custo.value!==v.cost_price)custo.value=v.cost_price;
 for(const nome of ['ncm','duimp_padrao'])d.querySelector(`[name=${nome}]`).disabled=composto||(nome==='duimp_padrao'&&centro?.pede_duimp===false);
 d.querySelector('[data-novo-grupo=dimensoes]').hidden=composto;
 const erro=d.querySelector('[data-novo-sku-erro]');erro.textContent=c.previaErro;erro.hidden=!c.previaErro;
 const nota=d.querySelector('[data-novo-sku-nota]'),volta=c.previa?.volta?`O ${c.previa.sku||v.sku} estava excluído: volta Ativo, com este cadastro e estoque 0.`:composto?'O Custo do Composto é a soma das peças.':'';
 nota.textContent=volta;nota.hidden=!volta;
 const pecas=composto&&Array.isArray(c.previa?.pecas)?c.previa.pecas:[];
 d.querySelector('[data-novo-grupo=estrutura]').hidden=!composto;
 d.querySelector('[data-novo-estrutura]').innerHTML=!composto?'':pecas.length?`<table><thead><tr><th>Código (SKU)</th><th>Componente</th><th class="num">Qtde</th><th class="num">Preço custo</th></tr></thead><tbody>${pecas.map(p=>`<tr data-novo-peca="${esc(p.sku)}"><td class="p2-code">${esc(p.sku)}</td><td>${esc(p.nome??'')}</td><td class="num">${qty(p.quantidade)}</td><td class="num">${p2Cost(p.custo)}</td></tr>`).join('')}</tbody></table>`:`<p class="p2-novo-nota">${c.previaErro?'':'As peças vêm do código.'}</p>`;
 const tags=numeroTags(),zero=composto?'—':'0';
 d.querySelector('[data-novo-envio]').innerHTML=tags.length?`<table><thead><tr>${[...tags,'Total'].map(t=>`<th class="num">${esc(t)}</th>`).join('')}</tr></thead><tbody><tr>${[...tags,''].map(()=>`<td class="num">${zero}</td>`).join('')}</tr></tbody></table><p class="p2-novo-nota">${composto?'O Composto não tem estoque próprio: o saldo é o das peças.':'Nasce sem armazém, com estoque 0. A 1ª Entrada (ou o Transferir) abre o armazém.'}</p>`:'';
 d.querySelector('[data-novo-falta]').textContent=falta.length?`Falta preencher: ${falta.join(', ')}.`:'';
 const salvar=d.querySelector('[data-novo-save]');
 salvar.disabled=c.busy||falta.length>0||!!c.previaErro;salvar.textContent=c.busy?'Salvando…':'Salvar';
 d.querySelector('[data-novo-cancel]').disabled=c.busy;
}
// "dg200 criado, com os Kits 1 a 8." / "b200.24 criado."
function p2NovoFeito(r){
 const kits=(r.kits||[]).map(k=>String(k?.nome||'')).filter(Boolean),numeros=kits.map(n=>/^kit (\d+)$/i.exec(n)?.[1]).map(Number);
 const seguidos=kits.length>1&&numeros.every((n,i)=>Number.isInteger(n)&&(i===0||n===numeros[i-1]+1));
 const com=!kits.length?'':kits.length===1?`, com o ${kits[0]}`:seguidos?`, com os Kits ${numeros[0]} a ${numeros[numeros.length-1]}`:`, com ${kits.length} kits`;
 return `${r.sku_abrir} criado${com}.`;
}
// Deu certo: fecha, relê a lista e abre o cadastro do produto novo com a faixa do pedido; se a lista ainda não
// o trouxe, a faixa pede para atualizar. Recusa: a frase do servidor em vermelho, na janela, e os campos
// continuam livres (mudar um campo é outro envio, com outra chave). Sem resposta: os campos travam e o Salvar
// repete o MESMO envio, com a mesma chave (o servidor continua de onde parou).
async function p2NovoSalvar(c){
 const d=c.dialog;if(c.busy||p2NovoFalta(c).length||c.previaErro)return;
 const body=c.envio||p2NovoCorpo(c);
 p2NovoErro(c,'');c.busy=true;d.dataset.busy='1';p2NovoDraw(c);
 try{
  const r=await davinciPost('/api/produtos-incluir',body,{idempotent:true,keepKey:true,scope:d.dataset.idemScope});
  c.busy=false;d.dataset.busy='';clearTimeout(c.timer);
  if(d.isConnected){actionKeysDrop(d.dataset.idemScope);d.remove();}
  if(p2Novo===c)p2Novo=null;
  const sku=String(r?.sku_abrir||body.sku),texto=p2NovoFeito({...r,sku_abrir:sku});
  try{await refresh();}catch(_){}
  if(state?.products?.some(p=>p.sku===sku)){productEditOpen(sku);message(texto);}
  else message(`${texto} Atualize para abrir o ${sku}.`);
 }catch(error){
  const semResposta=error.uncertain||error.message===P2_NOVO_SEM_RESPOSTA,text=semResposta?P2_NOVO_SEM_RESPOSTA:error.message;
  c.busy=false;d.dataset.busy='';
  if(!d.isConnected){message(text,true);return;}
  if(semResposta){c.travado=true;c.envio=body;}
  p2NovoErro(c,text);p2NovoDraw(c);
 }
}
function productBatchItems(skus){return skus.map(sku=>({sku,version:state.products.find(p=>p.sku===sku)?.details?.version||0}));}
// Cada janela aberta tem o seu escopo de chave (data-idem-scope): abrir outra ou fechar esta descarta
// a chave guardada. Enquanto envia (data-busy), o ESC não fecha.
function openProductDialog(id,label,body){
 document.getElementById(id)?.remove();actionKeysPrune();
 const dialog=document.createElement('dialog');dialog.id=id;dialog.className='product-supplier-dialog';dialog.setAttribute('role','dialog');dialog.setAttribute('aria-label',label);dialog.dataset.idemScope=actionUuid();dialog.innerHTML=`<h2>${label}</h2>${body}`;
 dialog.addEventListener('cancel',e=>{if(dialog.dataset.busy==='1')e.preventDefault();});
 dialog.addEventListener('close',()=>{actionKeysDrop(dialog.dataset.idemScope);dialog.remove();});document.body.append(dialog);
 if(dialog.showModal)dialog.showModal();else dialog.setAttribute('open','');return dialog;
}
document.addEventListener('click',async e=>{
 const menu=e.target.closest('[data-catalog-menu]');
 if(menu){productBarMenu='';catalogMenu=catalogMenu===menu.dataset.catalogMenu?'':menu.dataset.catalogMenu;render();return;}
 const barMenu=e.target.closest('[data-bar-menu]');
 if(barMenu){
  const key=barMenu.dataset.barMenu;catalogMenu='';
  if(productBarMenu===key)productBarMenu='';
  // Layout abre com os filtros recolhidos (os ligados continuam ligados).
  // M-229: e com a busca do Produto modelo vazia (ela só esconde nomes; os filtros continuam).
  else{productBarMenu=key;if(key==='excel'){excelOnlySelected=false;excelOff=excelInicio();}else if(key==='layout'){p2LayoutOpen=new Set();p2ModeloBusca='';}else if(key==='config'){bulkEdit=bulkDefaults();bulkScope=actionUuid();}}
  render();actionKeysPrune();
  // M-529: o MEGA no fim do menu (a permissão e o selo, lidos no DaVinci ao abrir).
  if(productBarMenu==='config')p2MegaAbrir();
  return;
 }
 // M-742: Incluir ▾ → "Novo produto" fecha o menu e abre o cadastro em branco (nada é gravado ao abrir).
 if(e.target.closest('[data-novo-open]')){closeProductBarMenu();openNovoProduto();return;}
 const all=e.target.closest('[data-catalog-all]');
 if(all){catalogUnchecked[all.dataset.catalogAll]=new Set();catalogFilterChanged();return;}
 const none=e.target.closest('[data-catalog-none]');
 if(none){catalogUnchecked[none.dataset.catalogNone]=new Set(catalogFilterOptions(none.dataset.catalogNone).map(([v])=>v));catalogFilterChanged();return;}
 if(catalogMenu&&!e.target.closest('.catalog-bar-filter'))closeCatalogMenu();
 if(productBarMenu&&!e.target.closest('[data-bar-menu-wrap]'))closeProductBarMenu();
 // M-128: o selo de Fotos / Embalagem da lista só pede à moldura a janela do cadastro (nada da linha:
 // nem o cadastro, nem a caixinha, nem o estoque).
 const midia=e.target.closest('[data-p2-list-midia]');
 if(midia){
  e.preventDefault();const aba=midia.dataset.p2ListMidia,id=midia.dataset.pricingId;
  if(p2ListFrame()&&id&&(aba==='fotos'||aba==='embalagens'))window.parent.postMessage({tipo:'erp-abrir-midias',pricing_id:id,aba},location.origin);
  return;
 }
 // Layout: os atalhos do alto ligam ou desligam todas as COLUNAS (não mexem nos filtros). M-371: e as das tags.
 const layoutAll=e.target.closest('[data-layout-all],[data-layout-none]');
 if(layoutAll){const todas=layoutAll.matches('[data-layout-all]');p2TagsSet(todas?[...p2TagsEscondidas()]:p2StockTags(),todas);p2ColumnSet(p2ListColumns.map(c=>c.key),layoutAll.matches('[data-layout-all]'));render();p2Refocus(layoutAll.matches('[data-layout-all]')?'[data-layout-all]':'[data-layout-none]');return;}
 // "Filtrar" abre o filtro logo abaixo da opção; de novo, recolhe (o filtro continua ligado).
 const layoutFilter=e.target.closest('[data-layout-filter]');
 if(layoutFilter){const key=layoutFilter.dataset.layoutFilter;if(p2LayoutOpen.has(key))p2LayoutOpen.delete(key);else p2LayoutOpen.add(key);render();p2Refocus(p2Sel('data-layout-filter',key));return;}
 // M-229: as bolinhas de cada medida das Dimensões: clicar na marcada desmarca (o clique, não o change, que
 // não vem quando a bolinha já estava marcada). "Sem preenchimento" esvazia e trava o campo.
 const medidaOp=e.target.closest('input[data-layout-medida-op]');
 if(medidaOp){
  const k=medidaOp.dataset.layoutMedidaOp,v=medidaOp.value,m=p2Medidas[k];if(!m)return;
  p2RangeSet('dimensoes',()=>{if(m.op===v)m.op='';else{m.op=v;if(v==='sem')m.valor='';}},p2Sel('data-layout-medida-op',k,v));return;
 }
 const valuesAll=e.target.closest('[data-layout-filter-all],[data-layout-filter-none]');
 if(valuesAll){const key=valuesAll.dataset.layoutFilterAll||valuesAll.dataset.layoutFilterNone,all=!!valuesAll.dataset.layoutFilterAll;p2OffSet(key,all?new Set():new Set(p2FilterOptions(key).map(([v])=>v)));p2LayoutChanged(p2Sel(all?'data-layout-filter-all':'data-layout-filter-none',key));return;}
 const excelAll=e.target.closest('[data-excel-all],[data-excel-none]');
 if(excelAll){const key=excelAll.dataset.excelAll||excelAll.dataset.excelNone;excelOff[key]=excelAll.dataset.excelAll?new Set():new Set(catalogFilterOptions(key).map(([v])=>v));document.querySelectorAll(`[data-excel-option="${key}"]`).forEach(i=>{i.checked=!excelOff[key].has(i.value);});return;}
 if(e.target.closest('[data-excel-download]')){excelDownload();return;}
 if(e.target.closest('[data-bulk-apply]')){applyBulk();return;}
 // Atualizar relê o state e, no próximo desenho, as colunas que moram no DaVinci (M-114 item 8).
 if(e.target.closest('[data-products-refresh]')){p2Rules.stale=true;refresh().catch(error=>message(error.message,true));return;}
 if(e.target.closest('[data-product-selection-clear]')){productSelection.clear();render();return;}
 if(e.target.closest('[data-product-delete]')){
  // M-619/M-625: a janela em passos (lixAbrir, no fim deste arquivo); o envio leva exatamente os da janela.
  const skus=productSelected();if(!skus.length)return;
  lixAbrir(skus);return;
 }
 if(lixClique(e))return;
 const close=e.target.closest('[data-dialog-close]');
 if(close){const dialog=close.closest('dialog');if(!dialog||dialog.dataset.busy==='1')return;actionKeysDrop(dialog.dataset.idemScope);dialog.remove();}
});
// M-529: os botões do MEGA (menu Configuração e a prévia). Depois do clique geral acima, que fecha o menu da barra
// num clique fora dele: aqui a seção é redesenhada, e o botão clicado, já fora da página, pareceria "fora".
document.addEventListener('click',e=>{
 const t=e.target.closest?.('[data-mega-vincular],[data-mega-recontar],[data-mega-conectar],[data-mega-verificar],[data-mega-ligar],[data-mega-pastas]');
 if(!t||t.disabled)return;
 if(t.matches('[data-mega-vincular]'))p2MegaVincular();
 else if(t.matches('[data-mega-recontar]'))p2MegaRecontar();
 else if(t.matches('[data-mega-pastas]'))p2MegaPastas(t);
 else if(t.matches('[data-mega-conectar]'))p2MegaLogin(false);
 else if(t.matches('[data-mega-verificar]'))p2MegaStatus();
 else{const dialog=t.closest('dialog');if(dialog)p2MegaLigar(dialog);}
});
document.addEventListener('change',e=>{
 const excel=e.target.closest('[data-excel-option]');
 if(excel){const off=excelOff[excel.dataset.excelOption];if(excel.checked)off.delete(excel.value);else off.add(excel.value);return;}
 if(e.target.matches('[data-excel-selected]')){excelOnlySelected=e.target.checked;e.target.closest('[data-bar-menu-box]')?.querySelector('.catalog-bar-columns')?.classList.toggle('is-off',excelOnlySelected);return;}
 const on=e.target.closest('[data-bulk-on]');
 if(on){(bulkEdit||=bulkDefaults())[on.dataset.bulkOn].on=on.checked;return;}
 const field=e.target.closest('[data-bulk-field]');
 if(field){bulkField(field);return;}
 // Layout: liga/desliga a coluna (lembrado neste navegador); a lista não muda de página.
 const column=e.target.closest('[data-layout-column]');
 if(column){p2ColumnSet([column.dataset.layoutColumn],column.checked);render();p2Refocus(p2Sel('data-layout-column',column.dataset.layoutColumn));return;}
 // M-371: a coluna de uma tag, embaixo de Estoque.
 const tag=e.target.closest('[data-layout-tag]');
 if(tag){p2TagsSet([tag.dataset.layoutTag],tag.checked);render();p2Refocus(p2Sel('data-layout-tag',tag.dataset.layoutTag));return;}
 // M-255: "Tabela de estoque" vale na hora, com o menu aberto (product-stock.js, sideStockTableChanged).
 if(e.target.matches('[data-layout-tabela-estoque]')){sideStockTableChanged(e.target.checked);p2Refocus('[data-layout-tabela-estoque]');return;}
 // M-294: "Com prioridade" marca (ou desmarca) todas as tags do filtro Prioridade.
 if(e.target.matches('[data-layout-prioridade-com]')){const off=new Set(p2OffOf('prioridade'));for(const [v] of p2PrioridadeTags(p2FilterOptions('prioridade'))){if(e.target.checked)off.delete(v);else off.add(v);}p2OffSet('prioridade',off);p2LayoutChanged('[data-layout-prioridade-com]');return;}
 const value=e.target.closest('[data-layout-value]');
 if(value){const key=value.dataset.layoutValue,off=new Set(p2OffOf(key));if(value.checked)off.delete(value.value);else off.add(value.value);p2OffSet(key,off);p2LayoutChanged(p2Sel('data-layout-value',key,value.value));return;}
 if(e.target.matches('[data-layout-number]')){p2LayoutNumberTyped(e.target,0);return;}
 // M-229: Garantia (bolinha, "Sem garantia" e o campo) e Dimensões (Real/Anúncio e os campos).
 if(e.target.matches('[data-layout-range]')){p2RangeTyped(e.target,0);return;}
 if(e.target.matches('[data-layout-garantia-op]')){const v=e.target.value;if(e.target.checked)p2RangeSet('garantia',()=>{p2Garantia.op=v;p2Garantia.sem=false;},`[data-layout-garantia-op][value="${v}"]`);return;}
 if(e.target.matches('[data-layout-garantia-sem]')){const sem=e.target.checked;p2RangeSet('garantia',()=>{p2Garantia=sem?{op:'',valor:'',sem:true}:{op:'gt',valor:'',sem:false};},'[data-layout-garantia-sem]');return;}
 if(e.target.matches('[data-layout-medidas-base]')){const v=e.target.value;if(e.target.checked)p2RangeSet('dimensoes',()=>{p2Medidas.base=v;},`[data-layout-medidas-base][value="${v}"]`);return;}
 // M-140: trocar a bolinha só mexe na lista (página 1, seleção limpa) com um valor válido na caixa.
 if(e.target.matches('[data-layout-cost-op]')){
  if(!e.target.checked||p2LayoutCostOp===e.target.value)return;
  p2LayoutCostOp=e.target.value;
  if(p2LayoutNumber('cost')!==null)p2LayoutChanged(`[data-layout-cost-op][value="${p2LayoutCostOp}"]`);
  return;
 }
 const option=e.target.closest('[data-catalog-option]');if(!option)return;
 const key=option.dataset.catalogOption,off=new Set(catalogUnchecked[key]);
 if(option.checked)off.delete(option.value);else off.add(option.value);
 catalogUnchecked[key]=off;catalogFilterChanged([key,option.value]);
});
// Guarda o que a pessoa escolhe no menu (um redesenho, como o de cada minuto, não perde nada).
// "Novo preço" é sempre em R$.
function bulkField(field){
 const [key,name]=field.dataset.bulkField.split('.'),b=bulkEdit||=bulkDefaults();
 b[key][name]=field.value;
 if(key==='price'&&name==='action'){const mode=field.closest('[data-bar-menu-box]')?.querySelector('[data-bulk-field="price.mode"]');if(b.price.action==='set'){b.price.mode='value';if(mode){mode.value='value';mode.disabled=true;}}else if(mode)mode.disabled=false;}
}
// Busca enquanto digita, como na Tabela de Preços; Enter continua valendo (app.js, catalog-search).
let catalogTyping=0;
// O número de um filtro do Layout vale enquanto digita (como a busca, 250 ms depois da última tecla)
// e na hora em que o campo perde o foco; o cursor volta para o mesmo campo depois do desenho.
let p2NumberTyping=0;
// M-140: no Custo só conta o valor LIDO — "630" → "630,00" (o mesmo valor) ou um inválido com o
// filtro já desligado guardam o texto sem voltar a página nem limpar a seleção.
function p2LayoutNumberTyped(input,wait){
 clearTimeout(p2NumberTyping);const key=input.dataset.layoutNumber,typed=input.value;
 const apply=()=>{
  if(p2LayoutNumbers[key]===typed)return;
  const before=p2LayoutNumber(key);p2LayoutNumbers[key]=typed;
  if(key==='cost'&&p2LayoutNumber(key)===before)return;
  p2LayoutChanged(p2Sel('data-layout-number',key));
 };
 if(wait)p2NumberTyping=setTimeout(apply,wait);else apply();
}
document.addEventListener('input',e=>{
 if(e.target.matches?.('[data-bulk-field]')){bulkField(e.target);return;}
 if(e.target.matches?.('[data-layout-number]')){p2LayoutNumberTyped(e.target,250);return;}
 if(e.target.matches?.('[data-layout-range]')){p2RangeTyped(e.target,250);return;}
 if(e.target.matches?.('[data-layout-busca]')){p2ModeloBusca=e.target.value;p2BuscaApply(e.target);return;}
 if(!e.target.matches?.('#catalog-search [name=query]'))return;
 clearTimeout(catalogTyping);const value=e.target.value;
 catalogTyping=setTimeout(()=>{
  if(catalogQuery===value)return;
  catalogQuery=value;catalogOffset=0;render();
  const box=document.querySelector('#catalog-search [name=query]');if(box){box.focus();box.setSelectionRange?.(value.length,value.length);}
 },250);
});
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'){if(catalogMenu)closeCatalogMenu();if(productBarMenu)closeProductBarMenu();}
 // Enter no valor do preço não envia a busca (o menu mora dentro do formulário da barra).
 if(e.key==='Enter'&&e.target.matches?.('[data-bar-menu-box] input'))e.preventDefault();
});
// M-619 + M-625 (08/12/2026): a lixeira "Excluir selecionados" em passos. Antes de tudo, as recusas (estoque e
// lote aberto da Compras: a rota da M-624); depois Vendas, Compras e Kits (só os que têm o que mostrar) e, sempre
// por último, Anúncios, o único com Excluir. Tudo lido na hora, só leitura: as prévias da M-617 (Vendas), da M-615
// (Compras) e da M-616 (Anúncios), já com os kits que saem junto. Nas tabelas o código vai sem a tag, como a lista
// (na recusa vai com a tag: dg115.ci e dg115.sp têm o mesmo nome); o product.delete e as rotas recebem com a tag.
// No Excluir: confere de novo, manda o product.delete (tudo ou nada) e pede ao DaVinci, na hora, o que o vigia de
// exclusões faria (Vendas, cópia e vínculos), para dizer o resultado.
const LIX_ROTAS={recusas:'/api/erp-local/produtos/recusas',vendas:'/api/pricing/previa-exclusao',compras:'/api/importacao/previa-exclusao',anuncios:'/api/vinculos/desfazer-por-produtos',depois:'/api/vinculos/depois-da-exclusao'};
const LIX_AVISO_LOTES='Não deu para conferir os lotes da Compras agora. Tente de novo.';
const LIX_NOMES={vendas:'Vendas',compras:'Compras',kits:'Kits',anuncios:'Anúncios'};
const LIX_SITUACOES={active:'Ativo',normal:'Ativo',paused:'Pausado',closed:'Encerrado',under_review:'Em revisão',reviewing:'Em revisão',inactive:'Inativo',unlist:'Não listado',incomplete:'Incompleto',banned:'Banido',deleted:'Excluído',seller_delete:'Excluído',shopee_delete:'Excluído'};
const LIX_DEPARTAMENTOS={celular:'Celular',mala:'Mala',eletro:'Eletro'};
let lix=null;
const lixChave=v=>String(v??'').trim().toLowerCase();
const lixOrdem=(a,b)=>String(a).localeCompare(String(b),'pt-BR',{numeric:true});
const lixVazio=v=>v===null||v===undefined||String(v).trim()===''?'—':esc(v);
const lixCodigo=sku=>esc(numeroEscrito(sku));
const lixMaiuscula=v=>{const t=String(v??'').trim();return t?t[0].toUpperCase()+t.slice(1):'';};
// Os kits que caem junto: o kit com um marcado como peça e o código com "+" cadastrado como Simples que contém
// o código de um marcado. Kit já marcado não entra (sai junto, sem passar pelo passo Kits).
function lixKits(skus){
 const marcados=new Set(skus.map(lixChave)),out=[];
 for(const p of state.products||[]){
  const chave=lixChave(p.sku);if(marcados.has(chave)||productStatusOf(p)==='deleted')continue;
  const pecas=p.kind==='kit'?(p.components||[]).map(c=>lixChave(c.sku)):chave.includes('+')?chave.split('+').map(t=>t.trim()):[];
  const de=[...new Set(pecas.filter(c=>marcados.has(c)))];
  if(de.length)out.push({produto:p,de});
 }
 return out.sort((a,b)=>a.produto.sku.split('+').length-b.produto.sku.split('+').length||lixOrdem(a.produto.sku,b.produto.sku));
}
async function lixPede(url,body,erp=false){
 let r;try{r=await fetch(url,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',Accept:'application/json',...(erp?{'X-ERP-Local':'1'}:{})},body:JSON.stringify(body)});}catch(_){throw new Error('');}
 let d=null;try{d=await r.json();}catch(_){}
 if(!r.ok)throw Object.assign(new Error(String(d?.message||d?.detail?.message||'')),{status:r.status});
 return d??{};
}
// Uma leitura inteira: {recusas} (nada mais é lido) ou {kits, vendas, compras, anuncios}.
async function lixLer(skus){
 const kits=lixKits(skus),todos=[...skus,...kits.map(k=>k.produto.sku)];
 let recusas;
 try{recusas=(await lixPede(LIX_ROTAS.recusas,{skus:todos},true)).recusas;}catch(e){throw new Error(e.message||LIX_AVISO_LOTES);}
 if(!Array.isArray(recusas))throw new Error(LIX_AVISO_LOTES);
 if(recusas.length)return {recusas};
 const parte=(rota,corpo,nome)=>lixPede(rota,corpo).catch(e=>{throw new Error(e.message||`Não deu para ler ${nome} agora. Tente de novo.`);});
 const [vendas,compras,anuncios]=await Promise.all([parte(LIX_ROTAS.vendas,{skus:todos},'a tabela de Vendas'),parte(LIX_ROTAS.compras,{skus:todos},'a tabela de Compras'),parte(LIX_ROTAS.anuncios,{skus:todos,simular:true},'os anúncios')]);
 return {kits,todos,vendas:lixVendas(vendas),saem:Array.isArray(vendas?.saem)?vendas.saem:[],compras:lixCompras(compras),anuncios:lixAnuncios(anuncios)};
}
function lixSemRepetir(linhas){const vistos=new Set();return linhas.filter(l=>{const k=JSON.stringify(l);if(vistos.has(k))return false;vistos.add(k);return true;});}
function lixVendas(d){
 return lixSemRepetir((Array.isArray(d?.linhas)?d.linhas:[]).map(l=>({id:String(l.linha?.id??''),descricao:l.linha?.descricao??'',departamento:LIX_DEPARTAMENTOS[lixChave(l.linha?.departamento)]||lixMaiuscula(l.linha?.departamento),codigo:numeroEscrito(l.codigo),categoria:l.linha?.categoria??'',texto:String(l.texto??'')})));
}
// M-625 item 4: produto com quantidade em lote aberto é recusado antes; a linha que fica por causa do lote de
// outro código do número "Continua com" ele.
function lixCompras(d){
 return lixSemRepetir((Array.isArray(d)?d:[]).map(l=>{
  const lote=/lote fechar/i.test(String(l.resultado??''))&&lixChave(l.codigo_compras)&&lixChave(l.codigo_compras)!==lixChave(l.codigo);
  return {nome:l.nome??'',codigo:numeroEscrito(l.codigo),estoque:l.estoque,vendas:l.vendas_30d,lotes:l.quantidade_em_lote,texto:lote?`Continua com ${l.codigo_compras}`:String(l.resultado??'')};
 }));
}
function lixAnuncios(d){
 // M-775 (Prévia 144): o Nome do cadastro Plataforma (M-756), pelo mesmo mapa da Anúncios (chrome.js); código fora
 // do cadastro continua com a primeira letra maiúscula.
 const nome=a=>plataformaDoCadastro(lixChave(a.plataforma))||lixMaiuscula(a.plataforma);
 return (Array.isArray(d?.anuncios)?d.anuncios:[]).map(a=>({id:String(a.vinculo_id??''),plataforma:nome(a),conta:a.conta??'',anuncio:a.anuncio??'',variacao:a.variacao??'',produto:String(a.codigo_produto??''),situacao:LIX_SITUACOES[lixChave(a.situacao_loja)]||(a.situacao_loja??''),acao:String(a.acao??''),depois:a.acao==='revincular'&&a.vai_para?numeroEscrito(a.vai_para):'Vincular'}))
  .sort((a,b)=>lixOrdem(a.plataforma,b.plataforma)||lixOrdem(a.conta,b.conta)||lixOrdem(a.anuncio,b.anuncio)||lixOrdem(a.variacao,b.variacao));
}
// O que o Excluir compara com a leitura da abertura (o que a janela mostrou): saldo e vendas do dia não contam.
const lixMarca=d=>JSON.stringify([d.kits.map(k=>k.produto.sku),d.vendas.map(l=>[l.id,l.codigo,l.texto]),d.compras.map(l=>[l.codigo,l.texto]),d.anuncios.map(a=>[a.id,a.acao,a.depois])]);
const lixPassos=d=>['vendas','compras','kits'].filter(k=>d[k].length).concat('anuncios');
function lixTabela(colunas,linhas){
 return `<div class="p2-lix-tabela"><table><thead><tr>${colunas.map(([t,num])=>`<th${num?' class="p2-num"':''}>${t}</th>`).join('')}</tr></thead><tbody>${linhas.map(l=>`<tr>${l.map((v,i)=>`<td${colunas[i][1]?' class="p2-num"':''}>${v}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}
const lixBotoes=(...b)=>`<div class="form-footer">${b.filter(Boolean).join('')}</div>`;
const LIX_CANCELAR='<button type="button" class="secondary" data-dialog-close>Cancelar</button>',LIX_VOLTAR='<button type="button" class="secondary" data-lix-voltar>Voltar</button>';
function lixKitsLinhas(d){
 const porCodigo=new Map();for(const a of d.anuncios)porCodigo.set(lixChave(a.produto),(porCodigo.get(lixChave(a.produto))||0)+1);
 return d.kits.map(({produto:p})=>{
  const pecas=p.kind==='kit'?(p.components||[]).map(c=>`${Number(c.quantity)===1?'':`${qty(c.quantity)}× `}${numeroEscrito(c.sku)}`):p.sku.split('+').map(t=>numeroEscrito(t.trim()));
  const custo=excelCusto(p);
  return [lixVazio(p.name),lixCodigo(p.sku),esc(pecas.join(' + ')),custo==='—'?'—':esc(p2Cost(custo)),qty(porCodigo.get(lixChave(p.sku))||0)];
 });
}
function lixCorpo(){
 const d=lix.dados,passos=lixPassos(d),passo=passos[lix.passo],primeiro=lix.passo===0;
 const cabeca=`<p class="p2-lix-passo">Passo ${lix.passo+1} de ${passos.length}: ${LIX_NOMES[passo]}</p>${lix.mudou?'<p class="p2-lix-nota" data-lix-mudou>Os dados mudaram desde que a janela abriu. Confira de novo.</p>':''}`;
 if(passo==='vendas')return `${cabeca}<p>Estes produtos serão excluídos da tabela de Vendas:</p>${lixTabela([['Descrição'],['Departamento'],['Código'],['Categoria de venda'],['O que acontece']],d.vendas.map(l=>[lixVazio(l.descricao),lixVazio(l.departamento),esc(l.codigo),lixVazio(l.categoria),lixVazio(l.texto)]))}<p class="p2-lix-nota">Quando a linha sai, ela sai inteira, com os preços dos kits. Documentos, movimentos e histórico são preservados.</p>${lixBotoes(LIX_CANCELAR,primeiro?'':LIX_VOLTAR,'<button type="button" data-lix-continuar>Continuar</button>')}`;
 if(passo==='compras')return `${cabeca}<p>Estes produtos serão excluídos da tabela de Compras:</p>${lixTabela([['Descrição'],['Código'],['Estoque',1],['Vendas 30 dias',1],['Lotes',1],['O que acontece']],d.compras.map(l=>[lixVazio(l.nome),esc(l.codigo),qty(l.estoque),qty(l.vendas),Number(l.lotes)?qty(l.lotes):'—',lixVazio(l.texto)]))}${lixBotoes(LIX_CANCELAR,primeiro?'':LIX_VOLTAR,'<button type="button" data-lix-continuar>Continuar</button>')}`;
 if(passo==='kits'){
  const n=d.kits.length;
  return `${cabeca}<p>Estes produtos serão excluídos dos kits:</p>${lixTabela([['Descrição'],['Código'],['Composição'],['Custo',1],['Anúncios vinculados',1]],lixKitsLinhas(d))}<p><strong>Deseja excluir os kits também?</strong></p><p class="p2-lix-nota">Sim: ${n===1?'o kit também é excluído, sai da tabela de Vendas e os anúncios dele perdem o vínculo':`os ${qty(n)} kits também são excluídos, saem da tabela de Vendas e os anúncios deles perdem o vínculo`}. Não: nada é excluído, porque o kit não pode ficar sem uma peça.</p>${lixBotoes(LIX_CANCELAR,primeiro?'':LIX_VOLTAR,'<button type="button" class="secondary" data-lix-nao>Não, manter os kits</button>','<button type="button" data-lix-sim>Sim, excluir os kits</button>')}`;
 }
 const n=d.anuncios.length,codigos=`<p class="p2-lix-codigos" data-lix-codigos>${plural(d.todos.length,'código será excluído','códigos serão excluídos')}: ${esc(p2Codigos(d.todos))}.</p>`;
 const lista=n?`<p>Estes anúncios perdem o vínculo, porque o produto não existe mais:</p>${lixTabela([['Plataforma'],['Conta'],['Anúncio'],['Anúncio variação'],['Código do produto hoje'],['Situação na loja'],['Depois']],d.anuncios.map(a=>[lixVazio(a.plataforma),lixVazio(a.conta),lixVazio(a.anuncio),lixVazio(a.variacao),lixCodigo(a.produto),lixVazio(a.situacao),esc(a.depois)]))}<p class="p2-lix-nota">${plural(n,'anúncio','anúncios')}. Antes de tirar o vínculo, o anúncio que tiver estoque recebe 0. Na aba Anúncios, o Código do produto deles passa a mostrar "Vincular", e o sistema não vincula de novo sozinho.</p>`:'<p>Nenhum anúncio perde o vínculo.</p>';
 return `${cabeca}${lista}${codigos}<p class="p2-dialog-error" role="alert" hidden></p>${lixBotoes(LIX_CANCELAR,primeiro?'':LIX_VOLTAR,'<button type="button" data-lix-excluir>Excluir</button>')}`;
}
// M-625 item 1: só a recusa, sem vermelho e sem outros botões (o Fechar do canto).
function lixRecusa(recusas){
 return `<p>Estes produtos não podem ser excluídos:</p>${lixTabela([['Descrição'],['Código'],['Motivo']],recusas.map(r=>[lixVazio(r.nome),lixVazio(r.sku),lixVazio(r.motivo)]))}<p class="p2-lix-nota">Nada foi excluído. Produto com estoque ou com quantidade num lote aberto da Compras não pode ser excluído. O produto do lote pode ser excluído depois que o lote fechar. Tire estes produtos da seleção para excluir os outros.</p>`;
}
function lixMostra(html,busy=false){
 const dialog=lix?.dialog;if(!dialog?.isConnected)return false;
 dialog.dataset.busy=busy?'1':'0';dialog.querySelector('[data-lix-corpo]').innerHTML=html;return true;
}
const lixTenta=texto=>`<p class="p2-lix-nota" role="status">${esc(texto)}</p>${lixBotoes('<button type="button" data-lix-de-novo>Tentar de novo</button>')}`;
async function lixCarrega(){
 const atual=lix;lixMostra('<p class="p2-lix-nota" role="status">Conferindo…</p>');
 let dados;try{dados=await lixLer(atual.skus);}catch(e){if(lix===atual)lixMostra(lixTenta(e.message||LIX_AVISO_LOTES));return;}
 if(lix!==atual)return;
 if(dados.recusas){lixMostra(lixRecusa(dados.recusas));return;}
 atual.dados=dados;atual.passo=0;lixMostra(lixCorpo());
}
function lixAbrir(skus){
 const dialog=openProductDialog('product-delete-dialog','Excluir selecionados','<button type="button" class="secondary p2-lix-fechar" data-dialog-close>Fechar</button><div class="p2-lix" data-lix-corpo></div>');
 lix={skus:[...skus],dialog,dados:null,passo:0,mudou:false};
 return lixCarrega();
}
// A faixa de aviso do alto, cinza (o "Não" do passo Kits): message() tira o cinza no aviso seguinte.
function lixAviso(texto){message(texto);notice.classList.add('is-cinza');}
function lixNao(){
 const d=lix.dados,porPeca=new Map();
 for(const k of d.kits)for(const c of k.de)porPeca.set(c,(porPeca.get(c)||0)+1);
 const escrito=c=>numeroEscrito(lix.skus.find(s=>lixChave(s)===c)||c);
 const frases=[...porPeca].sort((a,b)=>lixOrdem(a[0],b[0])).map(([c,n])=>`O ${escrito(c)} está em ${plural(n,'kit','kits')}.`);
 lix.dialog.remove();lix=null;
 lixAviso(`Nada foi excluído. ${[...new Set(frases)].join(' ')} Para excluir, escolha "Sim, excluir os kits" ou tire da seleção os produtos que estão em kits.`);
}
// O resultado, com o que cada parte fez de verdade (a rota "depois" do DaVinci); o que não deu, o sistema termina.
function lixResultado(d,depois){
 const nKits=d.kits.length+lix.skus.filter(s=>{const p=state.products?.find(x=>x.sku===s);return p?.kind==='kit'||s.includes('+');}).length,nProdutos=d.todos.length-nKits;
 const excluidos=[nProdutos?plural(nProdutos,'produto','produtos'):'',nKits?plural(nKits,'kit','kits'):''].filter(Boolean).join(' e ')+(d.todos.length===1?' excluído':' excluídos');
 const partes=[excluidos],v=depois?.partes?.vendas,a=depois?.partes?.vinculos,pendente=s=>!s||['erro','ocupado','mudou','erp_fora','parado'].includes(s);
 if(d.saem.length){
  const deps=[...new Set(d.saem.map(l=>LIX_DEPARTAMENTOS[lixChave(l.departamento)]||lixMaiuscula(l.departamento)).filter(Boolean))].sort(lixOrdem);
  partes.push(pendente(v?.situacao)?`${plural(d.saem.length,'linha ainda vai sair','linhas ainda vão sair')} da tabela de Vendas (o sistema termina em alguns minutos)`:`${plural(d.saem.length,'linha saiu','linhas saíram')} da tabela de Vendas${deps.length?` (${deps.join(', ')})`:''}`);
 }
 const sai=d.compras.filter(l=>/^sai/i.test(l.texto)).length;
 if(sai)partes.push(`${plural(sai,'produto saiu','produtos saíram')} da tabela de Compras`);
 if(d.anuncios.length){
  if(pendente(a?.situacao))partes.push(`${plural(d.anuncios.length,'anúncio ainda vai ficar','anúncios ainda vão ficar')} sem vínculo (o sistema termina em alguns minutos)`);
  else{
   const sem=Number(a.desfeitos)||0,outro=Number(a.revinculados)||0,falhou=Number(a.falharam)||0;
   if(sem)partes.push(`${plural(sem,'anúncio ficou','anúncios ficaram')} sem vínculo`);
   if(outro)partes.push(`${plural(outro,'anúncio passou','anúncios passaram')} para o produto do SKU da loja`);
   if(falhou)partes.push(`${plural(falhou,'anúncio continua vinculado','anúncios continuam vinculados')}: a loja não aceitou o estoque 0`);
  }
 }
 return partes.join(' · ')+'.';
}
async function lixExcluir(){
 const atual=lix;if(!atual?.dados||busy)return;
 const dialog=atual.dialog,erro=t=>{dialog.dataset.busy='0';dialog.querySelectorAll('.form-footer button').forEach(b=>{b.disabled=false;});const p=dialog.querySelector('.p2-dialog-error');if(p){p.textContent=t;p.hidden=false;}};
 dialog.dataset.busy='1';dialog.querySelectorAll('.form-footer button').forEach(b=>{b.disabled=true;});
 let novo;try{novo=await lixLer(atual.skus);}catch(e){if(lix===atual)lixMostra(lixTenta(e.message||LIX_AVISO_LOTES));return;}
 if(lix!==atual||!dialog.isConnected)return;
 if(novo.recusas){lixMostra(lixRecusa(novo.recusas));return;}
 if(lixMarca(novo)!==lixMarca(atual.dados)){atual.dados=novo;atual.passo=0;atual.mudou=true;lixMostra(lixCorpo());return;}
 const d=atual.dados;busy=true;content.classList.add('busy');
 try{
  const {response,result}=await commandSend('product.delete',{items:productBatchItems(d.todos)});
  if(!response.ok){if(result?.code==='product_conflict')await refresh().catch(()=>{});erro(result?.message||'Nada foi excluído. Confira e tente de novo.');return;}
  let depois=null;try{depois=await lixPede(LIX_ROTAS.depois,{skus:d.todos});}catch(_){}
  const texto=lixResultado(d,depois);
  productSelection.clear();await refresh().catch(()=>{});
  if(lix===atual&&!lixMostra(`<p class="p2-lix-resultado" role="status" data-lix-resultado>${esc(texto)}</p>`))message(texto);
 }catch(e){erro(e.message||'Sem resposta agora. Abra a lista de novo para conferir se os produtos foram excluídos.');}
 finally{busy=false;content.classList.remove('busy');}
}
// Os botões da janela (o Cancelar e o Fechar são o [data-dialog-close] de sempre).
function lixClique(e){
 if(!lix?.dialog?.isConnected||!e.target.closest?.('#product-delete-dialog'))return false;
 if(e.target.closest('[data-lix-de-novo]')){lixCarrega();return true;}
 if(!lix.dados||lix.dialog.dataset.busy==='1')return false;
 const ultimo=lixPassos(lix.dados).length-1;
 if(e.target.closest('[data-lix-continuar],[data-lix-sim]')){lix.passo=Math.min(ultimo,lix.passo+1);lixMostra(lixCorpo());return true;}
 if(e.target.closest('[data-lix-voltar]')){lix.passo=Math.max(0,lix.passo-1);lixMostra(lixCorpo());return true;}
 if(e.target.closest('[data-lix-nao]')){lixNao();return true;}
 if(e.target.closest('[data-lix-excluir]')){lixExcluir();return true;}
 return false;
}
// A aba Anúncios (e as abas da lista) mora em listings-tab.js desde a M-162 (29/11/2026).
