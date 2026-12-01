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
let catalogUnchecked={stock:new Set(),tag:new Set(),category:new Set(),situation:new Set()},catalogMenu='';
const CATALOG_NONE='__sem';
const catalogFilterLabels={stock:'Estoque',tag:'Tags',category:'Categoria',situation:'Situação'};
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
  if(d&&Array.isArray(d.categorias)&&Array.isArray(d.tags_envio))next={categorias:d.categorias.map(String),tags_envio:d.tags_envio.map(String)};
 }catch(_){}
 if(!next||JSON.stringify(next)===JSON.stringify(catalogLists))return;
 catalogLists=next;
 if(page==='products'&&!editingProduct&&!document.activeElement?.matches?.('#catalog-search [name=query],[data-bar-menu-box] input,[data-bar-menu-box] select'))render();
}
window.addEventListener('focus',()=>{if(page==='products'&&state)loadCatalogLists();});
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
// Tag de envio que a LISTA mostra (30/11/2026): os avulsos e salvados (códigos z criados pela
// Devolução: z2823, z2817.mala, zABS-01…) não têm tag no código e apareciam com "—". Agora:
//  1) o código termina numa tag da lista → a tag de verdade, como sempre (z2819.sa continua ".sa");
//  2) senão, a Condição do produto (a do DaVinci, condicao_nomes) tem Salvado → "salvado" (vale para
//     o "Avulso, Salvado": avulso salvado vai para salvado);
//  3) senão, tem Avulso → "avulso";
//  4) senão "—", como antes.
// O nome da condição é comparado sem acento e sem diferenciar maiúsculas (tituloNorm, product-title.js).
// "avulso" e "salvado" vão SEM ponto, para não parecer tag de código, e NÃO entram na lista oficial de
// tags. Nada é gravado e o código não muda: é só o que a coluna Tag de envio, o filtro dela no Layout, o
// filtro Tags da barra e o Excel escrevem. O "Alterar em massa › Tag", a caixa Tag de envio do cadastro
// e o Transferir continuam só com as tags reais (catalogListOf / p2TagOf / skuTag). Sem resposta do
// DaVinci não há condição: fica a tag real ou "—", e a lista se acerta quando a resposta chega.
// P2_TAG_CONDICOES na ordem em que valem (Salvado ganha do Avulso).
const P2_TAG_CONDICOES=['salvado','avulso'];
function p2TagCondicao(condicoesNomes){
 const nomes=new Set((Array.isArray(condicoesNomes)?condicoesNomes:[]).map(tituloNorm));
 return P2_TAG_CONDICOES.find(c=>nomes.has(c))||'';
}
// Função pura quando recebe `tags`; sem ela, usa a lista Tag de envio de Cadastros › Produtos.
function p2TagShown(sku,condicoesNomes,tags=catalogListOf('tags_envio')){return p2TagOf(sku,tags)||p2TagCondicao(condicoesNomes)||'—';}
// As opções a mais do filtro Tags (e da coluna Tag do menu Excel): "avulso" e "salvado", em A–Z, só
// quando há produto na lista (sem os excluídos) que cai nelas. Guardadas até mudar a lista de
// produtos, a resposta do DaVinci ou a lista de tags.
let catalogTagExtra=[],catalogTagExtraFrom=[];
function catalogTagExtras(){
 const from=[state?.products,p2Rules.produtos,catalogLists];
 if(from.some((v,i)=>v!==catalogTagExtraFrom[i])){
  catalogTagExtraFrom=from;
  const seen=new Set();
  for(const p of state?.products||[])if(productStatusOf(p)!=='deleted')for(const k of productFilterKeys(p,'tag'))seen.add(k);
  catalogTagExtra=[...P2_TAG_CONDICOES].sort().filter(c=>seen.has(c));
 }
 return catalogTagExtra;
}
// M-139 (28/11/2026): as palavras do Estoque viraram Negativo / Positivo / Zerado (antes "Menor que
// zero", "Maior que zero", "Igual a zero") nos três lugares que usam esta lista: o botão Estoque da
// barra, o "Filtrar" da linha Estoque do Layout e a coluna Estoque do menu Excel. A ordem e as chaves
// (N, P, Z) continuam; "Zerado" segue com o serviço e o saldo desconhecido (a célula "—").
function catalogFilterOptions(key){
 if(key==='stock')return [['N','Negativo'],['P','Positivo'],['Z','Zerado']];
 if(key==='situation')return [['active','Ativo'],['inactive','Inativo']];
 if(key==='tag'){const tags=catalogListOf('tags_envio');return [...tags.map(t=>[t,t]),...catalogTagExtras().filter(c=>!tags.includes(c)).map(c=>[c,c]),[CATALOG_NONE,'Sem tag']];}
 return [...catalogListOf('categorias').map(c=>[c,c]),[CATALOG_NONE,'Sem categoria']];
}
// Em que fatia de cada filtro o produto cai. Estoque: o número da coluna Estoque; sem número (—,
// como serviço) conta como zero. Tag: o fim do SKU (dg105.sp e dg105.sp+a001.sp têm .sp); sem tag no
// código, "salvado" ou "avulso" pela Condição do produto (p2TagCondicao), senão Sem tag. Categoria:
// a que o produto já tem na base do ERP, pelo nome; nome fora da lista = Sem categoria.
function productFilterKeys(p,key,categoryNames){
 if(key==='stock'){const stock=productAvailable(p);return [stock<0?'N':stock>0?'P':'Z'];}
 if(key==='situation')return [productStatusOf(p)];
 if(key==='tag'){const sku=String(p.sku).toLowerCase(),hits=catalogListOf('tags_envio').filter(t=>t&&sku.endsWith(t.toLowerCase()));return hits.length?hits:[p2TagCondicao(p2Rules.produtos[p.sku]?.condicao_nomes)||CATALOG_NONE];}
 const name=String(categoryNames.get(p.category?.id)||'').toLowerCase(),hit=name&&catalogListOf('categorias').find(c=>c.toLowerCase()===name);
 return [hit||CATALOG_NONE];
}
// Passa nos filtros (fatias desmarcadas em `off`, por filtro); o excluído nunca passa.
function productPassesSlices(p,off,categoryNames){
 if(productStatusOf(p)==='deleted')return false;
 for(const key of Object.keys(off))if(off[key].size&&!productFilterKeys(p,key,categoryNames).some(k=>!off[key].has(k)))return false;
 return true;
}
// M-116: e nos filtros por coluna do menu Layout (p2LayoutPasses), junto com a busca e a barra.
function productFilterMatches(p,categoryNames=catalogCategoryNamesOf()){return productPassesSlices(p,catalogUnchecked,categoryNames)&&p2LayoutPasses(p);}
function sortCatalog(rows){return [...rows].sort((a,b)=>(b.position||0)-(a.position||0));}
const lucide=(size,paths)=>`<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
const catalogBarIcons={search:'<svg class="catalog-bar-lupa" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>',down:lucide(12,'<path d="m6 9 6 6 6-6"/>'),
 download:lucide(16,'<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/>'),
 refresh:lucide(16,'<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>'),
 gear:lucide(16,'<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>'),
 trash:lucide(16,'<path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/><line x1="10" x2="10" y1="11" y2="17"/><line x1="14" x2="14" y1="11" y2="17"/>')};
function catalogFilterLabel(key){
 const options=catalogFilterOptions(key),checked=options.filter(([v])=>!catalogUnchecked[key].has(v)).length;
 return checked<options.length?`${catalogFilterLabels[key]} (${checked})`:catalogFilterLabels[key];
}
function catalogFilterMenu(key){
 const off=catalogUnchecked[key],open=catalogMenu===key;
 const menu=open?`<div class="catalog-bar-menu" data-catalog-menu-box="${key}" role="group" aria-label="${catalogFilterLabels[key]}"><div class="catalog-bar-menu-head"><button type="button" data-catalog-all="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-catalog-none="${key}">Limpar</button></div><div class="catalog-bar-options">${catalogFilterOptions(key).map(([v,t])=>`<label><input type="checkbox" data-catalog-option="${key}" value="${esc(v)}" ${off.has(v)?'':'checked'}>${esc(t)}</label>`).join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter"><button type="button" class="catalog-bar-button" data-catalog-menu="${key}" aria-haspopup="true" aria-expanded="${open}">${esc(catalogFilterLabel(key))}${catalogBarIcons.down}</button>${menu}</div>`;
}
// Os botões novos não levam data-catalog-menu (esse marca só os quatro filtros): o menu aberto da
// barra é um só — o de um filtro (catalogMenu) ou o Excel/Configuração (productBarMenu).
let productBarMenu='';
const plural=(n,one,many)=>`${qty(n)} ${n===1?one:many}`;
function productFilterBar(matches=catalogMatches()){
 if(catalogListsFor!==stateAt)loadCatalogLists();
 return `<form id="catalog-search" class="catalog-bar" role="search"><label class="catalog-bar-search">${catalogBarIcons.search}<input name="query" value="${esc(catalogQuery)}" placeholder="Buscar por SKU ou nome..." aria-label="Buscar por SKU ou nome" autocomplete="off"></label>${['stock','tag','category','situation'].map(catalogFilterMenu).join('')}${productLayoutMenu()}${productExcelMenu()}<button type="button" class="catalog-bar-button catalog-bar-primary" data-products-refresh title="Ler de novo os produtos e o estoque">${catalogBarIcons.refresh}Atualizar</button>${productConfigMenu()}${productSelectionTools(matches)}</form>`;
}
// "Selecionar todos" marca os da página (como a caixa da linha de ferramentas que saiu); a seleção
// vale entre páginas e o × da contagem tira tudo de uma vez.
function productSelectionTools(matches){
 const rows=matches.slice(catalogOffset,catalogOffset+100),n=productSelection.size,all=rows.length>0&&rows.every(p=>productSelection.has(p.sku));
 return `<div class="catalog-bar-end"><label class="catalog-bar-check"><input type="checkbox" id="products-all" ${all?'checked':''}>Selecionar todos</label><button type="button" class="catalog-bar-button catalog-bar-icon" data-product-delete ${n?'':'disabled'} aria-label="Excluir selecionados" title="Excluir selecionados">${catalogBarIcons.trash}</button><span class="catalog-bar-count" data-product-count>${plural(matches.length,'produto','produtos')} · ${plural(n,'selecionado','selecionados')}${n?'<button type="button" data-product-selection-clear aria-label="Limpar seleção" title="Limpar seleção">×</button>':''}</span></div>`;
}
// Fechar sem redesenhar: o mesmo clique ainda segue para o que foi clicado fora da caixinha.
function closeCatalogMenu(){catalogMenu='';document.querySelector('[data-catalog-menu-box]')?.remove();document.querySelectorAll('[data-catalog-menu]').forEach(b=>b.setAttribute('aria-expanded','false'));}
// O menu aberto cabe na janela: preso pela direita do botão (CSS); se ainda passar de uma borda (barra
// quebrada numa tela estreita), desliza até ficar a 8px dela. Chamado depois de cada render.
function fitBarMenu(){
 const box=document.querySelector('[data-bar-menu-box]');if(!box)return;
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

// M-41: Excel ▾ → "Baixar em Excel". Abre sempre com tudo marcado e "Só os itens selecionados"
// desmarcada; a escolha não depende dos filtros da tela. Tudo marcado = a lista inteira (sem os
// excluídos); senão, o que atende às três colunas ao mesmo tempo (dentro da coluna, qualquer opção).
const excelColumns=[['category','Categoria'],['tag','Tag'],['stock','Estoque']];
let excelOnlySelected=false,excelOff={category:new Set(),tag:new Set(),stock:new Set()};
function productExcelMenu(){
 const open=productBarMenu==='excel';
 const menu=open?`<div class="catalog-bar-menu catalog-bar-menu-wide" data-bar-menu-box="excel" role="group" aria-label="Baixar em Excel"><div class="catalog-bar-menu-title">Baixar em Excel</div><label class="catalog-bar-line"><input type="checkbox" data-excel-selected ${excelOnlySelected?'checked':''}>Só os itens selecionados (${qty(productSelection.size)})</label><p class="catalog-bar-note">Ou escolha o que baixar:</p><div class="catalog-bar-columns${excelOnlySelected?' is-off':''}">${excelColumns.map(([key,label])=>`<div class="catalog-bar-column" data-excel-column="${key}"><strong>${label}</strong><div class="catalog-bar-menu-head"><button type="button" data-excel-all="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-excel-none="${key}">Limpar</button></div><div class="catalog-bar-options">${catalogFilterOptions(key).map(([v,t])=>`<label><input type="checkbox" data-excel-option="${key}" value="${esc(v)}" ${excelOff[key].has(v)?'':'checked'}>${esc(t)}</label>`).join('')}</div></div>`).join('')}</div><div class="catalog-bar-menu-foot"><span>Tudo marcado = lista inteira</span><button type="button" class="catalog-bar-button catalog-bar-primary" data-excel-download>Baixar</button></div></div>`:'';
 return `<div class="catalog-bar-filter" data-bar-menu-wrap><button type="button" class="catalog-bar-button" data-bar-menu="excel" aria-haspopup="true" aria-expanded="${open}">${catalogBarIcons.download}Excel${catalogBarIcons.down}</button>${menu}</div>`;
}
function excelProducts(){
 const names=catalogCategoryNamesOf(),live=state.products.filter(p=>productStatusOf(p)!=='deleted');
 return sortCatalog(excelOnlySelected?live.filter(p=>productSelection.has(p.sku)):live.filter(p=>productPassesSlices(p,excelOff,names)));
}
// Colunas do pedido. Estoque = o número da coluna Estoque (serviço e saldo desconhecido: vazio);
// Tag pela regra do filtro Tags (sem tag no código: "salvado" ou "avulso" pela Condição, senão vazio);
// Categoria = o nome que o produto tem no ERP (vazio se nenhuma).
// Título limpo (30/11/2026): a Descrição sai limpa (sem a cor e sem AVULSO/SALVADO que os campos já
// guardam) e entram Cor e Condição (as da lista; vazias sem resposta do DaVinci), logo depois dela, e
// "Nome no Bling" (o nome inteiro) no fim. Como antes, as colunas do arquivo são sempre as mesmas: não
// dependem do Layout nem dos filtros da tela — por isso a Descrição do arquivo sai sem a cor mesmo com
// a coluna Cor desligada na tela (lá a cor fica no nome; aqui a coluna Cor vai sempre).
// Modelo da mala (30/11/2026): entram, DEPOIS de "Nome no Bling" (as dez colunas de antes não mudam de
// lugar), "Modelo" (o que a coluna Modelo da lista mostra: o nosso, na mala), "Modelo China" e "Cor China"
// (os da Importação, como estão guardados; vazios fora da mala). A Descrição sai também sem o que essas
// colunas já dizem do parêntese do fornecedor; o nome inteiro continua em "Nome no Bling".
// M-212 (01/12/2026): "Modelo" vira "Modelo do certificado" (o da coluna dela: só o do certificado) e, logo
// antes dela, entra "Produto modelo" (o nome do Produto modelo; vazio sem ele).
function excelDownload(){
 const rows=excelProducts();
 if(!rows.length){message(excelOnlySelected?'Nenhum item marcado na lista.':'Nenhum produto atende a essa escolha.',true);return;}
 const names=catalogCategoryNamesOf(),number=v=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?null:Number(v);
 const sheet=rows.map(p=>{const c=p2CellsOf(p);return [p.sku,c.titulo,c.cor,c.condicao,names.get(p.category?.id)||'',productFilterKeys(p,'tag',names).filter(t=>t!==CATALOG_NONE).join(' '),productStatusOf(p)==='inactive'?'Inativo':'Ativo',number(p.price),p.kind==='service'?null:number(productAvailable(p)),p.name,c.produto_modelo,c.model,c.china?.modelo||'',c.china?.cor||''];});
 xlsxDownload(`produtos-${localDay()}.xlsx`,xlsxWorkbook('Produtos',['Código','Descrição','Cor','Condição','Categoria','Tag','Situação','Preço','Estoque','Nome no Bling','Produto modelo','Modelo do certificado','Modelo China','Cor China'],sheet,{widths:[18,60,14,16,16,8,10,12,10,60,20,22,16,16],money:[7]}));
 closeProductBarMenu();message(`Planilha com ${plural(rows.length,'produto','produtos')} baixada.`);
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
// vem ligada no padrão; as outras seguem na ordem de antes. A ordem é sempre a desta lista, também para
// quem já guardou a sua escolha (o que fica guardado é só ligada/desligada de cada chave); o menu Layout
// segue a mesma ordem, com o "Filtrar" da Condição junto.
// Modelo da mala (30/11/2026): "Modelo" entra nas colunas do PADRÃO (quem nunca mexeu no Layout passa a
// vê-la; a escolha já guardada neste navegador continua valendo, ligada ou desligada) e fica com 130px no
// lugar de 90px: cabia "ABS" e "PP", e o modelo nosso da mala é mais comprido ("Brilho Listrada P1").
// Padrão hoje (M-200 + Modelo da mala): Condição, Cor, Código, Modelo, Custo e Estoque.
// M-212 (01/12/2026): "Modelo" vira "Modelo do certificado" (cabeçalho, Layout e Excel; a chave model não
// muda, então a escolha guardada continua valendo), com 156px para o nome caber numa linha, e mostra só o
// modelo do certificado ("—" sem ele; sem link). Entra "Produto modelo" (chave produto_modelo, 130px, a
// largura que a Modelo tinha, sem "Filtrar") logo antes da Cor: o Produto modelo do produto ("—" sem ele),
// com o link da China que era da Modelo. Padrão novo: Condição, Produto modelo, Cor, Código, Modelo do
// certificado, Custo e Estoque.
const p2ListColumns=[
 ['condicao','Condição','Condição',110],['produto_modelo','Produto modelo','Produto modelo',130],
 ['cor','Cor','Cor',90],['code','Código (SKU)','Código',130],['model','Modelo do certificado','Modelo do certificado',156],['number','Número','Número',130],
 ['category','Categoria','Categoria',120],['sale_category','Categoria de venda','Categoria de venda',140],['tag','Tag de envio','Tag de envio',90],
 ['cost_center','Centro de custo','Centro de custo',110],['special','Condição de venda','Condição de venda',170],
 ['cost','Custo','Custo',110],['photo','Fotos','Fotos',90],['packaging','Embalagem','Embalagem',100],['stock','Estoque','Estoque',110],
].map(([key,label,head,width])=>({key,label,head,width}));
const p2ListDefault=new Set(['condicao','produto_modelo','cor','code','model','cost','stock']),P2_CHECK_COL=32,P2_DESC_MIN=280;
// Guardado como {chave: true/false} das opções que existiam ao gravar: opção nova (ou nunca gravada)
// segue o padrão. Lido na primeira vez que a lista desenha; sem navegador que guarde, vale o padrão.
// Só grava quando a pessoa mexe no Layout (uma caixa de coluna, "Marcar todas" ou "Limpar"; p2ColumnSet)
// e aí grava todas as chaves que existiam NAQUELE DIA, também as que ela não tocou (com o padrão de
// então). M-200: quem gravou a escolha depois que a Condição entrou no Layout (M-127, 28/11/2026) tem a
// Condição gravada — desligada, se não ligou — e continua assim até ligar no Layout; quem gravou antes
// (entre a M-113 e a M-127, só no começo de 28/11) não tem a chave e passa a ver a Condição pelo padrão novo.
// M-212 (01/12/2026): quem guardou a escolha antes da "Produto modelo" (sem a chave produto_modelo) recebe
// ela como a Modelo estava guardada: com a Modelo ligada, ligada — é a Modelo que mostrava o nome do modelo
// da mala, que agora fica na Produto modelo —; com a Modelo desligada, desligada. Vale só até a pessoa
// mexer no Layout: aí a chave nova é gravada com o resto e passa a valer a escolha dela.
const P2_COLUMNS_KEY='erp.produtos2.colunas';
let p2ColumnChoice=null;
function p2ColumnShown(key){
 if(!p2ColumnChoice){p2ColumnChoice={};try{const saved=JSON.parse(localStorage.getItem(P2_COLUMNS_KEY)||'{}');if(saved&&typeof saved==='object'){for(const c of p2ListColumns)if(typeof saved[c.key]==='boolean')p2ColumnChoice[c.key]=saved[c.key];if(typeof saved.produto_modelo!=='boolean'&&typeof saved.model==='boolean')p2ColumnChoice.produto_modelo=saved.model;}}catch(_){}}
 return p2ColumnChoice[key]??p2ListDefault.has(key);
}
function p2ColumnSet(keys,shown){
 p2ColumnShown('');for(const key of keys)p2ColumnChoice[key]=shown;
 try{localStorage.setItem(P2_COLUMNS_KEY,JSON.stringify(Object.fromEntries(p2ListColumns.map(c=>[c.key,p2ColumnShown(c.key)]))));}catch(_){}
}
const p2VisibleColumns=()=>p2ListColumns.filter(c=>p2ColumnShown(c.key));
// Depois de cada desenho (app.js render): a largura mínima da tabela = seleção + 280px de Descrição +
// as colunas à vista. Pelo CSSOM (a política do ERP não aceita style="" no HTML).
function p2ListSize(){
 const table=document.querySelector('.product-list table.p2-list');if(!table)return;
 table.style.minWidth=`${P2_CHECK_COL+P2_DESC_MIN+p2VisibleColumns().reduce((n,c)=>n+c.width,0)}px`;
}
// Cor, Centro de custo, Categoria de venda, Condição, Condição de venda, Fotos e Embalagem moram no
// DaVinci (e, desde a M-142, Modelo e Número): POST /api/produto-regras/lista com TODOS os produtos
// da lista (todas as páginas) de uma vez, com a linha da Tabela de Preços e a categoria de cada um
// (as mesmas do GET do cadastro). Lido ao abrir a lista, no Atualizar, ao voltar do cadastro que
// gravou Cor/Condição/DUIMP/Centro/Condição de venda/Modelo/Certificado/Categoria de venda
// (productRulesChanged, product-details.js) e quando a lista de produtos mudou (o state de cada
// minuto só relê se mudou o que vai na chamada). Sem resposta, sem permissão ou produto ignorado:
// as células ficam vazias.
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
  // Modelo da mala: os dados da China (a caixinha da célula Modelo) e o modelo da linha da Tabela de
  // Preços (o que a coluna mostrava para a mala: ABS, PP… — "Linha da tabela" na caixinha).
  china:p2ChinaOf(r),modeloLinha:String(r?.modelo_linha??'').trim(),
  number:r?String(r.certificado_numero??''):String(p.price_table?.certificate_number||''),
  category:productCategoryName(p)||'Sem categoria',
  // M-143: com linha, a da linha; sem linha, a guardada no produto (categoria_venda_origem "produto").
  sale_category:r?(r.categoria_venda?(r.categoria_venda_ativa===false?`${r.categoria_venda} (inativa)`:String(r.categoria_venda)):'—'):'',
  // 30/11/2026: sem tag no código, "salvado" ou "avulso" pela Condição (p2TagShown); senão "—".
  tag:p2TagShown(p.sku,condicoes),
  cost_center:r?String(r.centro_custo??r.centro_custo_herdado??'—'):'',
  condicao:condicoes.join(', '),condicoes,
  special:r?String(r.condicao_resumo||'—'):'',specialOn:!!r?.condicao_vigente,specialFloor:r&&has(r.condicao_piso)?p2Pct(r.condicao_piso):null,
  // M-128: as contagens da linha da Tabela de Preços (null = o DaVinci não respondeu: célula vazia).
  midias:r?{fotos:p2Count(r.fotos_count),videos:p2Count(r.videos_count),embalagens:p2Count(r.embalagens_count)}:null,
 };
 // Título limpo (30/11/2026; product-title.js): a Descrição sem a cor e sem AVULSO/SALVADO quando a Cor
 // e a Condição do produto já guardam isso; sem resposta do DaVinci (cor e condições vazias), o nome
 // inteiro. M-200 (30/11/2026): sem selo de Condição ao lado do nome; a Condição é a coluna Condição.
 // `titulo` é o da lista com as colunas Cor, Modelo e Condição à vista e o do Excel (que leva sempre as
 // colunas Cor, Condição, Modelo China e Cor China); os das outras combinações de colunas saem do
 // p2TituloOf (p2DescCell).
 // Modelo da mala (30/11/2026): com os dados da China, sai também do parêntese do fornecedor o que eles
 // já guardam ("(DT - DTLG014 - DT17)" some; "(OM - PPB810 - Black - Premium - …)" vira "(Premium - …)").
 c.titulos={};c.titulo=p2TituloOf(p,c,true,true,true);
 // O que a busca da barra acha além do nome: a Cor e as Condições, como escritas e sem acento; e, na
 // mala, o modelo e a cor da China e o fornecedor, como escritos e também sem espaço nem hífen (o campo
 // guarda "DT-LG014" e o título dizia "DTLG014": os dois acham, também no kit, que nunca teve isso no nome)
 // e com espaço ou hífen um no lugar do outro ("DT LG014", "AL-OB2058" para o campo "AL OB2058").
 const daChina=c.china?[c.china.modelo,c.china.cor,c.china.fornecedor].filter(Boolean):[];
 const achar=[c.cor,...condicoes,...daChina,...daChina.flatMap(v=>[tituloChave(v),v.replace(/[\s-]+/g,' '),v.replace(/[\s-]+/g,'-')])].filter(Boolean).join(' ').toLowerCase();
 c.busca=achar?`${achar} ${tituloNorm(achar)}`:'';
 p2CellsCache.set(p,c);return c;
}
// O título da lista conforme as colunas à vista, guardado por combinação: a cor só sai com a coluna Cor
// (comCor), o que os dados da China guardam só sai do parêntese com a coluna Modelo (comModelo) — é na
// célula dela que a caixinha da China abre — e AVULSO/SALVADO só saem com a coluna Condição (comCondicao,
// revisão da M-200): sem a coluna, isso não apareceria em mais nenhum lugar da linha.
// M-212 (01/12/2026): a caixinha da China passou para a coluna Produto modelo: comModelo é ela à vista.
function p2TituloOf(p,c,comCor,comModelo,comCondicao){
 const k=(comCor?1:0)+(comModelo?2:0)+(comCondicao?4:0);
 return c.titulos[k]??=tituloLimpo(p.name,comCor?c.cor:'',comCondicao?c.condicoes:[],comModelo?c.china:null).texto;
}
// Título limpo: a célula Descrição da lista (catalog.js, ownProductsPage). O nome inteiro (o do Bling)
// continua na dica do nome e, quando a tela mostra outro texto, também na dica da célula.
// A cor só sai do título com a coluna Cor À VISTA: desligada no Layout (a escolha guardada neste
// navegador, ou o "Limpar"), a cor não apareceria em mais nenhum lugar da linha, então fica no nome,
// como no Bling. O AVULSO/SALVADO que a Condição já guarda sai do mesmo jeito, só com a coluna Condição
// À VISTA (M-200, 30/11/2026: saiu o selo Avulso / Salvado que ficava ao lado do nome e aparecia sempre;
// agora quem mostra a Condição é a coluna, a 1ª depois da Descrição e ligada no padrão — desligada, o
// AVULSO/SALVADO fica no nome, como no Bling e como no Produto x Anúncio, produto-anuncio.js pxaNameCell).
// Modelo da mala (30/11/2026): o mesmo vale para o parêntese do fornecedor — o modelo e a cor da China só
// saem dele com a coluna Modelo À VISTA (a caixinha deles abre na célula Modelo).
function p2DescCell(p,extra=''){
 const c=p2CellsOf(p),name=String(p.name??''),titulo=p2TituloOf(p,c,p2ColumnShown('cor'),p2ColumnShown('produto_modelo'),p2ColumnShown('condicao'));
 return `<td${titulo!==name?` title="${esc(name)}"`:''}><div class="p2-desc"><button type="button" class="p2-name" data-edit-product="${esc(p.sku)}" title="${esc(name)}">${esc(titulo)}</button>${extra}</div></td>`;
}
// A busca da barra (app.js, catalogMatches) acha também pela Cor e pela Condição: "preto" e "avulso"
// acham o produto mesmo com o título limpo (e mesmo que o título nunca tenha dito isso).
const p2SearchExtra=p=>p2CellsOf(p).busca;
// Custo como o Preço escrevia (vírgula e 2 casas); sem custo, "—" como o Preço sem preço.
const p2Cost=v=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?'—':brl(v).replace(/^R\$\s*/,'');
// Uma célula da lista: texto centralizado como o Código, em uma linha e sem clique (o Estoque
// continua o botão do painel de estoque, agora na letra das outras células; Fotos e Embalagem têm o
// selo da M-128).
function p2ListCell(column,p){
 const key=column.key,text=t=>`<td class="p2-num"${t&&t!=='—'?` title="${esc(t)}"`:''}>${esc(t)}</td>`;
 if(key==='code')return `<td class="p2-num">${esc(p.sku)}</td>`;
 if(key==='cost')return `<td class="p2-num">${p2Cost(p.cost_price)}</td>`;
 if(key==='stock'){
  const stock=p.kind==='service'?'—':`<button type="button" class="p2-stock" data-stock-side="${esc(p.sku)}" title="Ver o estoque de ${esc(p.sku)}">${qty(productAvailable(p))}</button>`;
  return `<td class="p2-num p2-stock-cell${p.sku===sideStockSku?' is-open':''}">${stock}</td>`;
 }
 const c=p2CellsOf(p);
 if(key==='photo'||key==='packaging')return p2MidiaCell(key,p,c.midias);
 // M-212: o Modelo do certificado só como texto ("—" sem ele); o link da China é do Produto modelo.
 if(key==='model')return text(c.model||'—');
 if(key==='produto_modelo')return c.china?p2ModelCell(p,c):text(c.produto_modelo||'—');
 return text(c[key]);
}
// Modelo da mala (30/11/2026): a coluna Modelo continua UMA só e mostra o modelo NOSSO (Lisa M2, Mista
// M5…: o Modelo do cadastro, que a carga preenche pelo nome). No produto com dados da China (a mala, e o
// kit, que herda da mala dele), o modelo é um link: o clique abre a caixinha com Modelo China, Cor China
// e Fornecedor (e "Linha da tabela", o modelo da linha da Tabela de Preços, quando é outro texto). Sem
// modelo, o link é o "—". Sem dados da China (celular, eletro, acessório), a célula é o texto de sempre.
// A caixinha é o menu da linha da aba Anúncios (.lst-pop, listings-tab.js): uma por vez, presa embaixo
// da célula (position:fixed, pelo CSSOM), role=dialog (o desenho de cada minuto do modo consulta espera
// ela fechar). Fecha no clique fora, no Esc (o foco volta ao modelo), quando o foco vai para outro
// controle da tela (o Tab), ao rolar, ao mudar a janela e em qualquer desenho novo da lista (ela mora
// dentro da lista e sai com ela). Só leitura.
// M-212 (01/12/2026): o link e a caixinha saem da coluna do certificado e passam para a "Produto modelo",
// com o nome do Produto modelo (sem ele, o link "—" e a caixinha com o título "Sem modelo"). O resto da
// caixinha não muda ("Linha da tabela" quando o modelo da linha é outro texto que o do título).
function p2ModelCell(p,c){
 const nome=c.produto_modelo,tip=`${nome?`${nome}: `:''}ver o modelo e a cor da China`;
 return `<td class="p2-num p2-modelo-cell"><button type="button" class="p2-link p2-modelo" data-p2-china="${esc(p.sku)}" aria-haspopup="dialog" aria-expanded="false" title="${esc(tip)}" aria-label="${esc(`Produto modelo ${nome||'—'}: ver o modelo e a cor da China`)}">${esc(nome||'—')}</button></td>`;
}
function p2ChinaPopHtml(p,c){
 const row=(label,key,value,code)=>`<dt>${label}</dt><dd data-p2-china-campo="${key}"${code&&value?` class="p2-china-code p2-china-${key}"`:''}>${esc(value||'—')}</dd>`;
 const linha=c.modeloLinha&&tituloNorm(c.modeloLinha)!==tituloNorm(c.produto_modelo)?row('Linha da tabela','linha',c.modeloLinha):'';
 return `<div class="lst-pop p2-china-pop" id="p2-china-pop" data-p2-china-pop="${esc(p.sku)}" role="dialog" aria-label="${esc(`Modelo e cor da China de ${p.sku}`)}"><div class="lst-pop-title p2-china-title" data-p2-china-campo="titulo">${esc(c.produto_modelo||'Sem modelo')}</div><dl class="p2-china-rows">${row('Modelo China','modelo',c.china.modelo,true)}${row('Cor China','cor',c.china.cor,true)}${row('Fornecedor','fornecedor',c.china.fornecedor)}${linha}</dl></div>`;
}
const p2ChinaButton=sku=>[...document.querySelectorAll('[data-p2-china]')].find(b=>b.dataset.p2China===sku);
// Fecha sem redesenhar (o clique de fora segue para onde foi). Devolve se havia caixinha aberta.
// `focus` (o Esc): o foco volta ao modelo — só quando ainda está nele, na caixinha ou em lugar nenhum;
// de quem já foi para outro controle o foco não é tirado.
function p2ChinaClose({focus=false}={}){
 const box=document.querySelector('[data-p2-china-pop]');if(!box)return false;
 const button=p2ChinaButton(box.dataset.p2ChinaPop),a=document.activeElement,aqui=!a||a===document.body||a===button||box.contains(a);
 box.remove();
 document.querySelectorAll('[data-p2-china][aria-expanded=true]').forEach(b=>{b.setAttribute('aria-expanded','false');b.removeAttribute('aria-controls');});
 if(focus&&aqui)button?.focus();
 return true;
}
function p2ChinaOpen(button){
 p2ChinaClose();
 const p=state?.products?.find(x=>x.sku===button.dataset.p2China),c=p&&p2CellsOf(p),list=button.closest('.product-list');
 if(!c?.china||!list)return;
 list.insertAdjacentHTML('beforeend',p2ChinaPopHtml(p,c));
 button.setAttribute('aria-expanded','true');button.setAttribute('aria-controls','p2-china-pop');
 const box=list.querySelector('[data-p2-china-pop]'),r=(button.closest('td')||button).getBoundingClientRect(),w=document.documentElement.clientWidth||window.innerWidth||0,h=document.documentElement.clientHeight||window.innerHeight||0;
 const pw=box.offsetWidth||256,ph=box.offsetHeight||0;
 let top=r.bottom+4;if(ph&&h&&top+ph>h-8&&r.top-4-ph>=8)top=r.top-4-ph;
 box.style.left=`${Math.round(Math.max(8,Math.min(r.left,w-pw-8)))}px`;box.style.top=`${Math.round(top)}px`;
}
addEventListener('resize',()=>p2ChinaClose());
// O foco que vai para outro controle (o Tab a partir do modelo) fecha a caixinha: ela não tem onde o foco
// parar e ficaria aberta por cima das linhas. O clique dentro dela não leva o foco a controle nenhum.
document.addEventListener('focusin',e=>{const t=e.target;if(!(t&&t.nodeType===1&&(t.closest('[data-p2-china-pop]')||t.matches('[data-p2-china][aria-expanded=true]'))))p2ChinaClose();});
// Rolar a lista ou a página fecha a caixinha (ela é fixa na janela: ficaria longe da célula).
document.addEventListener('scroll',e=>{const t=e.target;if(!(t&&t.nodeType===1&&t.closest('[data-p2-china-pop]')))p2ChinaClose();},true);
// M-128 (28/11/2026): Fotos e Embalagem com um selo curto no lugar de "Sim"/"Não" — "3 fotos" (só
// vídeos: "2 vídeos") e "3 arquivos" —, que abre a MESMA janela do quadro Fotos / Embalagem do cadastro
// (a moldura, erp-abrir-midias com a linha da Tabela de Preços e a aba). Sem arquivo (nenhum, pasta
// vazia ou produto sem linha): "—" em cinza, sem clique; a lista não envia nada (o envio continua
// pelo cadastro). A Embalagem decide pela contagem (o `embalagem` do DaVinci = "tem pasta" não muda).
// A lista só chega para quem pode ver a Tabela de Preços (a mesma permissão da janela). Fora da
// moldura (o ERP aberto direto em /erp) ou sem a linha: a contagem, sem clique e sem a dica.
const p2ListFrame=()=>document.body.classList.contains('embedded')&&window.parent!==window;
function p2MidiaCell(key,p,m){
 if(!m)return '<td class="p2-num p2-midia-col"></td>';
 const photos=key==='photo',n=photos?m.fotos||m.videos:m.embalagens;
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
  next[p.sku]=kept;changed=true;
 }
 if(!changed)return;
 p2Rules={...p2Rules,produtos:next};
 if(page!=='products'||editingProduct||productsView!=='products')return;
 if(document.activeElement?.matches?.('#catalog-search [name=query],[data-bar-menu-box] input:not([type=checkbox]):not([type=radio])'))return;
 render();
});

// M-116: filtros por coluna no menu Layout. Cor, Categoria, Categoria de venda, Tag de envio e Centro
// de custo: caixas com os textos da coluna na lista inteira (sem busca nem filtros), guardando o que
// foi DESMARCADO (tudo marcado = sem filtro; nada marcado = nenhum produto; '' = "(em branco)").
// Condição de venda: só quem tem condição vigente com piso ≥ o número ("sem piso" não tem número: não
// passa). Valem para a lista inteira, com a busca e a barra; não são gravados (zeram ao recarregar)
// e, como os da barra, continuam no Atualizar e na volta do cadastro.
// 30/11/2026: na Tag de envio as caixas são o que a célula mostra (p2TagShown): entram "avulso" e
// "salvado" quando há produto assim, e filtrar por elas vale como por uma tag.
// M-127 (28/11/2026): Condição, como a Cor, mas com UMA caixa por condição (A–Z; nunca a combinação
// "Avulso, Salvado"), e o "(em branco)" de quem não tem nenhuma: passa quem tem pelo menos uma das
// marcadas. O filtro da Margem mínima saiu com a coluna.
// M-138 (28/11/2026): Fotos e Embalagem ganham caixas FIXAS (não saem do texto da célula: "3 fotos",
// "7 vídeos" e "—" não viram opção): "Com fotos" / "Sem fotos" e "Com embalagem" / "Sem embalagem",
// sempre as duas, e o "(em branco)" no fim só se houver produto sem resposta do DaVinci (midias null:
// a lista não chegou, deu erro ou falta a permissão). Com fotos = fotos_count > 0 (o vídeo NÃO conta:
// "7 vídeos" é "Sem fotos"); Com embalagem = embalagens_count > 0, o número do selo.
// M-139: Estoque com o MESMO filtro do botão Estoque da barra (P2_BAR_FILTERS): um estado só,
// catalogUnchecked.stock; marcar num lugar muda o outro, e o Layout acende também por ele.
// M-140: Custo com "Igual a" / "Maior que" / "Menor que" (bolinhas, começa em "Igual a") e um valor
// em R$, comparado em centavos com o custo arredondado como a célula mostra; "maior" e "menor" não
// incluem o igual; custo vazio ("—") não passa.
const P2_CHECK_FILTERS=['cor','category','sale_category','tag','cost_center','condicao','photo','packaging'],P2_NUMBER_FILTERS=['special','cost'],P2_BAR_FILTERS=['stock'];
const P2_MIDIA_FILTERS={photo:['Com fotos','Sem fotos'],packaging:['Com embalagem','Sem embalagem']};
const P2_COST_OPS=[['eq','Igual a'],['gt','Maior que'],['lt','Menor que']];
let p2LayoutOff=Object.fromEntries(P2_CHECK_FILTERS.map(k=>[k,new Set()])),p2LayoutNumbers={special:'',cost:''},p2LayoutCostOp='eq';
let p2LayoutOpen=new Set(),p2LayoutVersion=0;
// M-138: em que caixa de Fotos / Embalagem o produto cai ('' = sem dado: "(em branco)").
function p2MidiaKey(m,key){
 if(!m)return '';
 const [com,sem]=P2_MIDIA_FILTERS[key];return (key==='photo'?m.fotos:m.embalagens)>0?com:sem;
}
// As opções em que o produto cai num filtro de caixas: o texto da célula ou, na Condição, cada uma
// das condições dele ('' = nenhuma); em Fotos e Embalagem, a caixa fixa (M-138).
const p2FilterKeysOf=(c,key)=>key==='condicao'?(c.condicoes.length?c.condicoes:['']):P2_MIDIA_FILTERS[key]?[p2MidiaKey(c.midias,key)]:[c[key]];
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
 if(P2_MIDIA_FILTERS[key])return p2ValuesCache[key]=[...P2_MIDIA_FILTERS[key],...(blank?['']:[])];
 return p2ValuesCache[key]=[...[...seen].sort((a,b)=>a.localeCompare(b,'pt-BR')),...(blank?['']:[])];
}
// As caixas de um filtro do Layout: [valor, texto]. No Estoque, as da barra (M-139).
const p2FilterOptions=key=>P2_BAR_FILTERS.includes(key)?catalogFilterOptions(key):p2FilterValues(key).map(v=>[v,v===''?'(em branco)':v]);
function p2FilterOn(key){
 if(P2_NUMBER_FILTERS.includes(key))return p2LayoutNumber(key)!==null;
 const off=p2OffOf(key);return off.size>0&&p2FilterOptions(key).some(([v])=>off.has(v));
}
// M-139: o Estoque da barra também acende o Layout (Tags, Categoria e Situação da barra, não).
const p2LayoutFiltered=()=>[...P2_CHECK_FILTERS,...P2_BAR_FILTERS,...P2_NUMBER_FILTERS].some(p2FilterOn);
let p2Plan=null,p2PlanVersion=-1;
// O Estoque não entra aqui: ele passa por productPassesSlices com os outros filtros da barra.
function p2LayoutPasses(p){
 if(p2PlanVersion!==p2LayoutVersion){
  p2PlanVersion=p2LayoutVersion;
  const checks=P2_CHECK_FILTERS.filter(k=>p2LayoutOff[k].size).map(k=>[k,p2LayoutOff[k]]),special=p2LayoutNumber('special'),cost=p2LayoutNumber('cost');
  p2Plan=checks.length||special!==null||cost!==null?{checks,special,cost,op:p2LayoutCostOp}:null;
 }
 if(!p2Plan)return true;
 const c=p2CellsOf(p);
 for(const [key,off] of p2Plan.checks)if(!p2FilterKeysOf(c,key).some(v=>!off.has(v)))return false;
 if(p2Plan.special!==null&&!(c.specialOn&&c.specialFloor!==null&&c.specialFloor>=p2Plan.special))return false;
 if(p2Plan.cost!==null){
  const cents=c.costCents===undefined?(c.costCents=p2CostCents(p.cost_price)):c.costCents;
  if(cents===null||(p2Plan.op==='gt'?!(cents>p2Plan.cost):p2Plan.op==='lt'?!(cents<p2Plan.cost):cents!==p2Plan.cost))return false;
 }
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
 if(key==='special')body=number('margem a partir de');
 // M-140: as três bolinhas (uma escolha só, A–Z) e, numa linha, "R$" e o valor.
 else if(key==='cost')body=`<div class="p2-layout-ops" role="radiogroup" aria-label="Comparar o ${esc(label)}">${P2_COST_OPS.map(([v,t])=>`<label><input type="radio" name="p2-layout-custo" value="${v}" data-layout-cost-op ${p2LayoutCostOp===v?'checked':''}>${t}</label>`).join('')}</div><label class="p2-layout-number p2-layout-cost"><span>R$</span><input data-layout-number="cost" value="${esc(p2LayoutNumbers.cost)}" inputmode="decimal" maxlength="12" placeholder="0,00" autocomplete="off" aria-label="${esc(label)} em R$"></label>`;
 else{
  const off=p2OffOf(key),options=p2FilterOptions(key);
  body=`<div class="catalog-bar-menu-head"><button type="button" data-layout-filter-all="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-layout-filter-none="${key}">Limpar</button></div><div class="p2-layout-values">${options.length?options.map(([v,t])=>`<label><input type="checkbox" data-layout-value="${key}" value="${esc(v)}" ${off.has(v)?'':'checked'}>${esc(t)}</label>`).join(''):'<p class="catalog-bar-note">Nenhum produto na lista.</p>'}</div>`;
 }
 return `<div class="p2-layout-filter" data-layout-filter-box="${key}" role="group" aria-label="Filtrar ${esc(label)}">${body}</div>`;
}
function productLayoutMenu(){
 const open=productBarMenu==='layout';
 const row=c=>{
  const filter=P2_CHECK_FILTERS.includes(c.key)||P2_BAR_FILTERS.includes(c.key)||P2_NUMBER_FILTERS.includes(c.key),on=filter&&p2FilterOn(c.key),expanded=filter&&p2LayoutOpen.has(c.key);
  const link=filter?`<button type="button" class="p2-layout-link${on?' is-on':''}" data-layout-filter="${c.key}" aria-expanded="${expanded}" aria-label="${on?'Filtro ligado':'Filtrar'}: ${esc(c.label)}">${on?'Filtro ligado':'Filtrar'}</button>`:'';
  return `<div class="p2-layout-row" data-layout-row="${c.key}"><label><input type="checkbox" data-layout-column="${c.key}" ${p2ColumnShown(c.key)?'checked':''}>${esc(c.label)}</label>${link}</div>${expanded?p2FilterBox(c.key):''}`;
 };
 const menu=open?`<div class="catalog-bar-menu p2-layout-menu" data-bar-menu-box="layout" role="group" aria-label="Layout"><div class="catalog-bar-menu-head"><button type="button" data-layout-all>Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-layout-none>Limpar</button></div><div class="p2-layout-options">${p2ListColumns.map(row).join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-bar-menu-wrap><button type="button" class="catalog-bar-button${p2LayoutFiltered()?' is-filtered':''}" data-bar-menu="layout" aria-haspopup="true" aria-expanded="${open}" title="Escolher as colunas que a lista mostra">Layout${catalogBarIcons.down}</button>${menu}</div>`;
}

// M-45/M-46/M-47: Configuração ▾ → "Alterar em massa" nos itens marcados. Abre sempre sem nada
// marcado (ninguém altera sem querer); só muda o que estiver marcado.
const bulkDefaults=()=>({category:{on:false,value:catalogListOf('categorias')[0]||''},tag:{on:false,value:catalogListOf('tags_envio')[0]||''},price:{on:false,action:'set',amount:'',mode:'value'}});
let bulkEdit=null,bulkBusy=false,bulkScope='';
// O botão Aplicar: "Aplicando…" enquanto envia (o menu continua aberto: repetir depois de ficar sem
// resposta é clicar de novo no MESMO menu, com a mesma chave do preço).
function bulkApplyLabel(n){return bulkBusy?'Aplicando…':n?`Aplicar ${n===1?'ao item':`aos ${qty(n)} itens`}`:'Aplicar';}
function bulkApplyState(){const go=document.querySelector('[data-bulk-apply]'),n=productSelection.size;if(go){go.disabled=bulkBusy||!n;go.textContent=bulkApplyLabel(n);}}
function productConfigMenu(){
 const open=productBarMenu==='config',n=productSelection.size,b=bulkEdit||=bulkDefaults();
 const select=(field,label,values,current)=>`<select data-bulk-field="${field}" aria-label="${label}">${values.map(([v,t])=>`<option value="${esc(v)}" ${v===current?'selected':''}>${esc(t)}</option>`).join('')}</select>`;
 const line=(key,label,fields)=>`<div class="catalog-bar-bulk"><label class="catalog-bar-line"><input type="checkbox" data-bulk-on="${key}" ${b[key].on?'checked':''}>${label}</label>${fields}</div>`;
 const menu=open?`<div class="catalog-bar-menu catalog-bar-config" data-bar-menu-box="config" data-idem-scope="${esc(bulkScope)}" role="group" aria-label="Alterar em massa"><div class="catalog-bar-menu-title">Alterar em massa</div><p class="catalog-bar-note" data-bulk-count>${n?plural(n,'item selecionado','itens selecionados'):'Selecione itens na lista'}</p>${
  line('category','Categoria',select('category.value','Categoria nova',catalogListOf('categorias').map(c=>[c,c]),b.category.value))}${
  line('tag','Tag',select('tag.value','Tag nova',catalogListOf('tags_envio').map(t=>[t,t]),b.tag.value))}${
  line('price','Preço',select('price.action','Ação no preço',[['set','Novo preço'],['increase','Acrescer'],['decrease','Descontar']],b.price.action)+`<input data-bulk-field="price.amount" value="${esc(b.price.amount)}" inputmode="decimal" placeholder="0,00" aria-label="Valor" autocomplete="off">`+select('price.mode','Tipo do valor',[['value','R$'],['percent','%']],b.price.action==='set'?'value':b.price.mode).replace('<select',`<select ${b.price.action==='set'?'disabled':''}`))
 }<p class="catalog-bar-note">Só muda o que estiver marcado. Vale para todos os itens selecionados.</p><div class="catalog-bar-menu-foot"><button type="button" class="catalog-bar-button catalog-bar-primary" data-bulk-apply ${n&&!bulkBusy?'':'disabled'}>${bulkApplyLabel(n)}</button></div></div>`:'';
 return `<div class="catalog-bar-filter" data-bar-menu-wrap><button type="button" class="catalog-bar-button" data-bar-menu="config" aria-haspopup="true" aria-expanded="${open}">${catalogBarIcons.gear}Configuração${catalogBarIcons.down}</button>${menu}</div>`;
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
 if(text)throw actionError(text,false);
 throw once&&r.status>=500?actionError(actionUncertain,true):actionError('Não foi possível gravar agora.',false);
}
// Na ordem: Categoria (ERP), Preço (ERP, confirmado antes), Tag por último (DaVinci: prévia →
// confirmação → troca no Bling). Para no primeiro erro, dizendo o que já mudou.
async function applyBulk(){
 if(bulkBusy)return;
 const skus=[...productSelection],n=skus.length,b=bulkEdit||bulkDefaults();
 if(!n){message('Selecione itens na lista.',true);return;}
 if(!b.category.on&&!b.tag.on&&!b.price.on){message('Marque Categoria, Tag ou Preço.',true);return;}
 const amount=b.price.on?bulkAmount(b.price.amount):null;
 if(b.price.on&&amount===null){message('Informe o valor do preço (ex.: 800,00).',true);return;}
 if(b.price.on&&b.price.action!=='set'&&!(Number(amount)>0)){message('Para acrescer ou descontar, o valor precisa ser maior que zero.',true);return;}
 if(b.price.on&&n>1000){message('O preço aceita até 1.000 produtos por vez: marque menos itens.',true);return;}
 if(b.tag.on&&n>200){message('A troca de tag aceita até 200 produtos por vez: marque menos itens.',true);return;}
 if(b.price.on&&!confirm(`Alterar o preço de ${plural(n,'produto','produtos')}?`))return;
 const scope=bulkScope;bulkBusy=true;bulkApplyState();
 const done=[];let wrote=false,tagError=false;
 try{
  if(b.category.on){
   let changed=0;const skipped=[];
   for(let i=0;i<n;i+=1000){const r=await erpPost('/api/erp-local/catalog/bulk-category',{skus:skus.slice(i,i+1000),category:b.category.value});changed+=Number(r.changed||0);skipped.push(...(r.skipped||[]));wrote=true;}
   done.push(`Categoria alterada em ${plural(changed,'produto','produtos')}`+(skipped.length?` (sem mudança: ${skipped.slice(0,5).map(s=>`${s.sku} — ${s.reason}`).join('; ')}${skipped.length>5?'…':''})`:''));
  }
  if(b.price.on){
   const r=await erpPost('/api/erp-local/catalog/bulk-price',{skus,action:b.price.action,mode:b.price.action==='set'?'value':b.price.mode,amount},{once:true,scope});wrote=true;
   // Repetição de um envio que já tinha sido aplicado (a resposta se perdeu): o ERP devolve o de
   // antes com replayed — nada mudou agora, e a tela não diz que alterou.
   done.push(r.replayed?`Esse preço já tinha sido aplicado (${plural(Number(r.changed||0),'produto','produtos')}): nada foi alterado de novo`:`Preço alterado em ${plural(Number(r.changed||0),'produto','produtos')}`);
  }
  bulkBusy=false;closeProductBarMenu();
  if(done.length)message(done.join(' · '));
  if(wrote)await refresh().catch(()=>{});
  if(b.tag.on){
   const t=await bulkTag(skus,b.tag.value);
   if(t.refresh)await refresh().catch(()=>{});
   if(t.note){done.push(t.note);tagError=!!t.error;}
  }
  if(done.length)message(done.join(' · '),tagError);
 }catch(error){
  // Sem resposta com o menu já fechado: a repetição sairia com outra chave, então não pede para repetir.
  const open=!!document.querySelector(`[data-bar-menu-box="config"][data-idem-scope="${scope}"]`);
  message([...done,error.uncertain&&!open?'Pode ter sido gravado (o menu foi fechado durante o envio): confira a lista antes de aplicar de novo.':error.message].join(' · '),true);
  if(wrote)refresh().catch(()=>{});
 }
 finally{bulkBusy=false;bulkApplyState();}
}
// M-46: a tag é o fim do código, então trocar a tag é trocar o código no Bling (rota do DaVinci).
// Antes de gravar, a prévia do servidor: quantos mudam, quantos pulam e por quê; só com o OK.
function tagDialogList(items,line){return `<ul class="p2-tag-list">${items.map(line).join('')}</ul>`;}
async function bulkTag(skus,tag){
 const previa=await davinciPost('/api/produtos/trocar-tag/previa',{skus,tag});
 const itens=previa.itens||[],change=Number(previa.alterar??itens.filter(i=>i.acao==='alterar').length),skip=Number(previa.pular??itens.length-change);
 const summary=`${qty(change)} ${change===1?'será alterado':'serão alterados'}, ${qty(skip)} ${skip===1?'será pulado':'serão pulados'}`;
 const list=tagDialogList(itens,i=>`<li class="${i.acao==='alterar'?'is-ok':'is-skip'}" data-tag-item="${esc(i.sku)}"><span class="p2-code">${esc(i.sku)}</span>${i.novo?` → <span class="p2-code">${esc(i.novo)}</span>`:''}${i.acao==='alterar'?'':` <em>pulado: ${esc(i.motivo||'')}</em>`}</li>`);
 const dialog=openProductDialog('p2-tag-dialog',`Trocar a tag para ${esc(tag)}`,`<div class="p2-tag-body"><p class="p2-tag-summary"><strong>${summary}</strong></p>${list}<p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer"><button type="button" class="secondary" data-tag-cancel>${change?'Cancelar':'Fechar'}</button>${change?`<button type="button" data-tag-confirm>Trocar ${change===1?'1 código':`${qty(change)} códigos`}</button>`:''}</div></div>`);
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
    dialog.querySelector('.p2-tag-body').innerHTML=`<p class="p2-tag-summary"><strong>${plural(ok,'alterado','alterados')} · ${plural(skipped,'pulado','pulados')} · ${qty(failed)} com falha</strong></p>${tagDialogList(r.itens||[],i=>`<li class="is-${esc(i.estado)}" data-tag-result="${esc(i.sku)}"><span class="p2-code">${esc(i.sku)}</span>${i.novo?` → <span class="p2-code">${esc(i.novo)}</span>`:''} — ${esc(word[i.estado]||i.estado)}${i.motivo?`: ${esc(i.motivo)}`:''}</li>`)}<p class="p2-tag-warning">A lista de Produtos 2 leva até ~1 hora para mostrar o código novo.</p><div class="form-footer"><button type="button" data-tag-close>Fechar</button></div>`;
   }catch(error){
    dialog.dataset.busy='';
    if(!dialog.isConnected){finish({refresh:true,error:true,note:error.uncertain?'Troca de tag: pode ter sido gravada (a janela foi fechada durante o envio): confira os códigos na lista antes de trocar de novo.':`Troca de tag: ${error.message}`});return;}
    go.disabled=false;go.textContent=label;if(cancel)cancel.disabled=false;box.textContent=error.message;box.hidden=false;
   }
  });
 });
}
function productBatchItems(skus=[...productSelection]){return skus.map(sku=>({sku,version:state.products.find(p=>p.sku===sku)?.details?.version||0}));}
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
  else{productBarMenu=key;if(key==='excel'){excelOnlySelected=false;excelOff={category:new Set(),tag:new Set(),stock:new Set()};}else if(key==='layout')p2LayoutOpen=new Set();else{bulkEdit=bulkDefaults();bulkScope=actionUuid();}}
  render();actionKeysPrune();return;
 }
 const all=e.target.closest('[data-catalog-all]');
 if(all){catalogUnchecked[all.dataset.catalogAll]=new Set();catalogFilterChanged();return;}
 const none=e.target.closest('[data-catalog-none]');
 if(none){catalogUnchecked[none.dataset.catalogNone]=new Set(catalogFilterOptions(none.dataset.catalogNone).map(([v])=>v));catalogFilterChanged();return;}
 if(catalogMenu&&!e.target.closest('.catalog-bar-filter'))closeCatalogMenu();
 if(productBarMenu&&!e.target.closest('[data-bar-menu-wrap]'))closeProductBarMenu();
 // Modelo da mala: o clique no modelo abre a caixinha da China (de novo no mesmo, fecha); fora dela, fecha.
 const china=e.target.closest('[data-p2-china]');
 if(china){e.preventDefault();if(china.getAttribute('aria-expanded')==='true')p2ChinaClose();else p2ChinaOpen(china);return;}
 if(!e.target.closest('[data-p2-china-pop]'))p2ChinaClose();
 // M-128: o selo de Fotos / Embalagem da lista só pede à moldura a janela do cadastro (nada da linha:
 // nem o cadastro, nem a caixinha, nem o estoque).
 const midia=e.target.closest('[data-p2-list-midia]');
 if(midia){
  e.preventDefault();const aba=midia.dataset.p2ListMidia,id=midia.dataset.pricingId;
  if(p2ListFrame()&&id&&(aba==='fotos'||aba==='embalagens'))window.parent.postMessage({tipo:'erp-abrir-midias',pricing_id:id,aba},location.origin);
  return;
 }
 // Layout: os atalhos do alto ligam ou desligam todas as COLUNAS (não mexem nos filtros).
 const layoutAll=e.target.closest('[data-layout-all],[data-layout-none]');
 if(layoutAll){p2ColumnSet(p2ListColumns.map(c=>c.key),layoutAll.matches('[data-layout-all]'));render();p2Refocus(layoutAll.matches('[data-layout-all]')?'[data-layout-all]':'[data-layout-none]');return;}
 // "Filtrar" abre o filtro logo abaixo da opção; de novo, recolhe (o filtro continua ligado).
 const layoutFilter=e.target.closest('[data-layout-filter]');
 if(layoutFilter){const key=layoutFilter.dataset.layoutFilter;if(p2LayoutOpen.has(key))p2LayoutOpen.delete(key);else p2LayoutOpen.add(key);render();p2Refocus(p2Sel('data-layout-filter',key));return;}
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
  const count=productSelection.size;if(!count)return;
  openProductDialog('product-delete-dialog','Excluir selecionados',`<form id="product-delete-form"><p>${count} produto${count>1?'s serão movidos':' será movido'} para Excluídos. Documentos, movimentos e histórico são preservados; produtos com estoque ou que compõem kits são recusados.</p><div class="form-footer"><button type="button" class="secondary" data-dialog-close>Cancelar</button><button>Excluir</button></div></form>`);return;
 }
 const close=e.target.closest('[data-dialog-close]');
 if(close){const dialog=close.closest('dialog');if(!dialog||dialog.dataset.busy==='1')return;actionKeysDrop(dialog.dataset.idemScope);dialog.remove();}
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
 const value=e.target.closest('[data-layout-value]');
 if(value){const key=value.dataset.layoutValue,off=new Set(p2OffOf(key));if(value.checked)off.delete(value.value);else off.add(value.value);p2OffSet(key,off);p2LayoutChanged(p2Sel('data-layout-value',key,value.value));return;}
 if(e.target.matches('[data-layout-number]')){p2LayoutNumberTyped(e.target,0);return;}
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
 if(!e.target.matches?.('#catalog-search [name=query]'))return;
 clearTimeout(catalogTyping);const value=e.target.value;
 catalogTyping=setTimeout(()=>{
  if(catalogQuery===value)return;
  catalogQuery=value;catalogOffset=0;render();
  const box=document.querySelector('#catalog-search [name=query]');if(box){box.focus();box.setSelectionRange?.(value.length,value.length);}
 },250);
});
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'){if(catalogMenu)closeCatalogMenu();if(productBarMenu)closeProductBarMenu();p2ChinaClose({focus:true});}
 // Enter no valor do preço não envia a busca (o menu mora dentro do formulário da barra).
 if(e.key==='Enter'&&e.target.matches?.('[data-bar-menu-box] input'))e.preventDefault();
});
document.addEventListener('submit',async e=>{
 if(e.target.getAttribute('id')==='product-delete-form'){e.preventDefault();e.target.closest('dialog').remove();if(await command('product.delete',{items:productBatchItems()}))productSelection.clear(),render();}
});
// A aba Anúncios (e as abas da lista) mora em listings-tab.js desde a M-162 (29/11/2026).
