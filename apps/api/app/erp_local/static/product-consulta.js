'use strict';
// 05/12/2026 (dono, para o marrocos): Estoque › aba "Produtos" de quem não é administrador, só para
// consultar (permissão estoque_produtos, em Permissões). A mesma cara da lista Produtos, sem Custo, sem
// seleção, sem abrir o cadastro e sem mudar nada: produtos e kits, o estoque de cada tag de envio, o Total
// e as fotos, só das tags de estoque da pessoa (quem corta é o servidor).
//
// De onde vem: SÓ o GET /api/estoque/consulta do DaVinci (nada de /api/erp-local). Desenhada pelo
// movSoRender (product-movement.js), ao lado da Movimentação quando a pessoa tem as duas. As classes
// visuais são as da lista e as da Movimentação; os atributos (data-cons-…) e o estado são só daqui.
const CONS_VIEW='consulta',CONS_ERRO='Não foi possível ler os produtos.',CONS_SEM_ACESSO='Você não tem acesso aos produtos do Estoque.',CONS_PAGINA=100;
const CONS_COLUNAS=[['produto_modelo','Produto modelo',118],['cor','Cor',88],['condicao','Condição',88],['code','Código',104]];
// 09/12/2026: as colunas que os grupos da pessoa fecham (nivel.js, erpColunasDoGrupo; tabela estoque_produtos: as
// quatro acima, "estoque" — as tags e o Total — e "fotos"). A Descrição fica sempre; aqui não há Layout.
const consVe=k=>!erpColunasDoGrupo('estoque_produtos').ocultas.has(k);
const consColunas=()=>CONS_COLUNAS.filter(([k])=>consVe(k));
const CONS_FILTROS={estoque:'Estoque',tag:'Tags',categoria:'Categoria'};
// consRows: null = ainda não leu. consOff: o que foi DESMARCADO em cada filtro.
let consRows=null,consTags=[],consErro='',consSeq=0,consQuery='',consOffset=0,consMenu='';
const consOff=Object.fromEntries(Object.keys(CONS_FILTROS).map(k=>[k,new Set()]));
const consNaTela=()=>page==='products'&&productsView===CONS_VIEW;

async function consLer(){
 const seq=++consSeq;consErro='';let dados=null,status=0;
 try{const r=await fetch('/api/estoque/consulta',{credentials:'same-origin',headers:{Accept:'application/json'}});status=r.status;if(r.ok)dados=await r.json();}catch(_){dados=null;}
 if(seq!==consSeq)return;
 if(Array.isArray(dados?.data)){consRows=dados.data.sort(movOrdem);consTags=dados.tags_envio||[];}
 else{consRows=null;consErro=movSemAcessoStatus(status)?CONS_SEM_ACESSO:CONS_ERRO;}
 if(consNaTela()){consBarra();consLista();}
}

// Uma linha por produto: os códigos do mesmo número, como na lista Produtos; o kit, na linha dele.
function consJuntar(codigos){
 const grupos=new Map();
 for(const r of codigos){const k=`${r.kit}|${r.numero}`;if(grupos.has(k))grupos.get(k).push(r);else grupos.set(k,[r]);}
 return [...grupos].map(([chave,codigos])=>{
  const primeiro=k=>codigos.find(r=>r[k])?.[k]||'',{nome,descricao,numero}=codigos[0];
  // Um saldo que o ERP não sabe deixa o Total em "—", como na lista Produtos.
  const total=codigos.some(r=>r.disponivel===null)?null:codigos.reduce((n,r)=>n+r.disponivel,0);
  const condicao=[...new Set(codigos.flatMap(r=>(r.condicao||'').split(', ')))].filter(Boolean).sort((a,b)=>a.localeCompare(b,'pt-BR')).join(', ');
  return {chave,codigos,nome,descricao,total,condicao,code:movNumeroTexto({codigos,chave:numero}),produto_modelo:primeiro('produto_modelo'),cor:primeiro('cor'),midias:codigos.find(r=>r.linha)};
 });
}
const consFatia=(r,k)=>k==='tag'?r.tag_envio||MOV_SEM:r.categoria||MOV_SEM;
const consSinal=n=>n>0?'P':n<0?'N':'Z';
function consOpcoes(k){
 if(k==='estoque')return [['N','Negativo'],['P','Positivo'],['Z','Zerado']];
 const vistos=new Set((consRows||[]).map(r=>consFatia(r,k))),vazio=vistos.delete(MOV_SEM);
 return [...[...vistos].sort((a,b)=>a.localeCompare(b,'pt-BR')).map(v=>[v,v]),...(vazio?[[MOV_SEM,k==='tag'?'Sem tag':'Sem categoria']]:[])];
}
// Tags e Categoria olham cada código; a busca e o Estoque, a linha inteira. A busca: todas as palavras, em qualquer ordem.
function consFiltradas(){
 const palavras=consQuery.toLowerCase().split(/\s+/).filter(Boolean),off=consOff;
 const codigos=(consRows||[]).filter(r=>!off.tag.has(consFatia(r,'tag'))&&!off.categoria.has(consFatia(r,'categoria')));
 return consJuntar(codigos).filter(l=>!off.estoque.has(consSinal(l.total))&&l.codigos.some(r=>{const t=`${r.sku} ${r.numero} ${r.nome||''} ${r.produto_modelo||''} ${r.cor||''}`.toLowerCase();return palavras.every(p=>t.includes(p));}));
}

// ─── Desenho ─────────────────────────────────────────────────────────────────────────────────────
const consTagsVistas=()=>consTags.filter(t=>!consOff.tag.has(t));
function consFotos(l){
 const r=l.midias;if(!r)return '<td class="p2-num p2-midia-col"><span class="p2-list-midia-none">—</span></td>';
 const texto=r.fotos?plural(r.fotos,'foto','fotos'):plural(r.videos,'vídeo','vídeos'),dica=`Abrir as fotos: ${texto}${r.fotos&&r.videos?` e ${plural(r.videos,'vídeo','vídeos')}`:''}`;
 return `<td class="p2-num p2-midia-col"><button type="button" class="p2-list-midia" data-cons-fotos="${esc(r.linha)}" title="${esc(dica)}" aria-label="${esc(dica)}">${esc(texto)}</button></td>`;
}
function consLinha(l,tags){
 const tag=t=>{const r=l.codigos.find(r=>r.tag_envio===t);return r?`<td class="p2-num mov-fina" title="${esc(r.sku)}">${qty(r.disponivel)}</td>`:`<td class="p2-num mov-fina">${MOV_TRACO}</td>`;};
 return `<tr data-cons-row="${esc(l.codigos[0].sku)}"><td class="mov-desc desc-inteira"${l.nome?` title="${esc(l.nome)}"`:''}>${esc(l.descricao||l.nome||MOV_TRACO)}</td>${consColunas().map(([k,,w])=>movCelulaTexto(l[k],`p2-num${movFina({width:w})}`)).join('')}${consVe('estoque')?`${tags.map(tag).join('')}<td class="p2-num mov-fina mov-total">${qty(l.total)}</td>`:''}${consVe('fotos')?consFotos(l):''}</tr>`;
}
function consCorpo(linhas){
 if(consErro)return `<p class="lst-erro" role="alert" data-cons-erro>${esc(consErro)}${consErro===CONS_ERRO?' <button type="button" class="lst-link" data-cons-atualizar>Tentar de novo</button>':''}</p>`;
 if(consOffset>=linhas.length)consOffset=0;
 const estoque=consVe('estoque'),fotos=consVe('fotos'),cols=consColunas();
 const tags=estoque?consTagsVistas():[],pagina=linhas.slice(consOffset,consOffset+CONS_PAGINA),n=linhas.length;
 // M-658 (08/12/2026): a Descrição inteira, sem "…": os 240px de sempre ou a largura do maior texto de todos
 // os produtos lidos (não só os da busca, dos filtros ou da página); descLargura, product-list.js.
 const min=descLargura('consulta',(consRows||[]).map(r=>r.descricao||r.nome),MOV_DESC_MIN)+cols.reduce((s,[,,w])=>s+w,0)+(estoque?tags.length*MOV_TAG_COL+64:0)+(fotos?88:0);
 const alto=estoque?' rowspan="2"':''; // sem o Estoque (fechado pelo grupo), o cabeçalho tem um andar só
 const col=c=>`<col class="mov-col-${c}">`,th=([k,t,w])=>`<th class="p2-num${movFina({width:w})}"${alto} data-column="${k}">${t}</th>`;
 return `<div class="p2-frame p2-list-frame mov-frame"><table class="p2-grid p2-list mov-grid cons-grid" style="min-width:${min}px"><colgroup>${col('desc')}${cols.map(([k])=>col(k)).join('')}${estoque?col('tag').repeat(tags.length)+col('estoque'):''}${fotos?'<col class="cons-col-fotos">':''}</colgroup>
 <thead><tr><th class="mov-desc"${alto}>Descrição</th>${cols.map(th).join('')}${estoque?`<th class="p2-num mov-fina" colspan="${tags.length+1}" data-column="estoque">Estoque</th>`:''}${fotos?`<th class="p2-num"${alto} data-column="fotos">Fotos</th>`:''}</tr>${estoque?`<tr>${[...tags,'Total'].map(t=>`<th class="p2-num mov-fina">${esc(t)}</th>`).join('')}</tr>`:''}</thead>
 <tbody>${pagina.map(l=>consLinha(l,tags)).join('')||empty(cols.length+(estoque?tags.length+1:0)+(fotos?1:0)+1,consRows?'Nenhum produto corresponde à pesquisa.':'Carregando…')}</tbody></table></div>
 <div class="reference-pager p2-pager mov-pager"><span>${Math.min(consOffset+1,n)}–${Math.min(consOffset+CONS_PAGINA,n)} de ${n}</span><div><button type="button" class="action" data-cons-pagina="-1" ${consOffset?'':'disabled'}>Anterior</button><button type="button" class="action" data-cons-pagina="1" ${consOffset+CONS_PAGINA>=n?'disabled':''}>Próxima</button></div></div>`;
}
function consRotulo(k){const op=consOpcoes(k),on=op.filter(([v])=>!consOff[k].has(v)).length;return {ligado:on<op.length,texto:on<op.length?`${CONS_FILTROS[k]} (${on})`:CONS_FILTROS[k]};}
function consFiltro(k){
 const aberto=consMenu===k,{ligado,texto}=consRotulo(k);
 return `<div class="catalog-bar-filter" data-cons-menu-wrap><button type="button" class="catalog-bar-button${ligado?' is-filtered':''}" data-cons-menu="${k}" aria-haspopup="true" aria-expanded="${aberto}">${esc(texto)}${catalogBarIcons.down}</button>${aberto?consCaixa(k):''}</div>`;
}
function consCaixa(k){
 const off=consOff[k],op=consOpcoes(k);
 return `<div class="catalog-bar-menu" data-mov-menu-box="${k}" role="group" aria-label="${CONS_FILTROS[k]}"><div class="catalog-bar-menu-head"><button type="button" data-cons-todas="${k}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-cons-nenhuma="${k}">Limpar</button></div><div class="catalog-bar-options">${op.map(([v,t])=>`<label><input type="checkbox" data-cons-opcao="${k}" value="${esc(v)}" ${off.has(v)?'':'checked'}>${esc(t)}</label>`).join('')||'<p class="catalog-bar-note">Nenhuma opção.</p>'}</div></div>`;
}
const consConta=linhas=>consRows?plural(linhas.length,'produto','produtos'):consErro?'':'Carregando…';
function consultaPage(){
 const linhas=consFiltradas();
 return `<section class="native-list mov-list" data-cons-tela><form class="catalog-bar" role="search" data-cons-bar><label class="catalog-bar-search">${catalogBarIcons.search}<input name="query" data-cons-q value="${esc(consQuery)}" maxlength="300" placeholder="Buscar por SKU ou descrição..." aria-label="Buscar por SKU ou descrição" autocomplete="off"></label>${Object.keys(CONS_FILTROS).map(consFiltro).join('')}<button type="button" class="catalog-bar-button catalog-bar-primary" data-cons-atualizar>${catalogBarIcons.refresh}Atualizar</button><div class="catalog-bar-end"><span class="catalog-bar-count" data-cons-count>${consConta(linhas)}</span></div></form><div data-cons-corpo>${consCorpo(linhas)}</div></section>`;
}
function consNome(botao){
 const {ligado,texto}=consRotulo(botao.dataset.consMenu);
 botao.classList.toggle('is-filtered',ligado);botao.firstChild.textContent=texto;
}
// O nome de cada filtro e a caixinha aberta (ou nenhuma): os botões e a busca não são refeitos, nem perdem o foco.
function consBarra(){
 for(const botao of document.querySelectorAll('[data-cons-menu]')){
  const k=botao.dataset.consMenu,aberto=consMenu===k;consNome(botao);botao.setAttribute('aria-expanded',String(aberto));
  botao.parentElement.querySelector('[data-mov-menu-box]')?.remove();if(aberto)botao.insertAdjacentHTML('afterend',consCaixa(k));
 }
 movMenuCabe();
}
// A busca, as páginas e as caixinhas trocam só a lista: o cursor e a rolagem do menu ficam onde estão.
function consLista(){
 const linhas=consFiltradas(),corpo=document.querySelector('[data-cons-corpo]');if(!corpo)return;
 corpo.innerHTML=consCorpo(linhas);document.querySelector('[data-cons-count]').textContent=consConta(linhas);
}
// Ao entrar na aba: lê de novo (a lista de antes fica na tela até a nova chegar).
function consAbrir(){productsView=CONS_VIEW;consMenu='';consLer();render();}

// ─── Cliques e campos (só com esta aba na tela) ──────────────────────────────────────────────────
document.addEventListener('click',e=>{
 const t=e.target;if(!t?.closest)return;
 const aba=t.closest('[data-so-aba]');
 // M-718: a aba Gerente também (gerente.js). 11/12/2026: a Conferência saiu (só do administrador): qualquer outra aba
 // clicada é a Movimentação (movSoRender, product-movement.js). 11/12/2026: e as abas Anúncios e Produto x Anúncio
 // (listings-tab.js, produto-anuncio.js), de quem tem a permissão `produtos`.
 if(aba){if(typeof anuCloseAll==='function')anuCloseAll();if(aba.dataset.soAba===CONS_VIEW)consAbrir();else{const k=aba.dataset.soAba;productsView=['gerente','listings','product_ads'].includes(k)?k:'movimentacao';render();}return;}
 if(!consNaTela())return;
 const menu=t.closest('[data-cons-menu]')?.dataset.consMenu;
 if(menu){consMenu=consMenu===menu?'':menu;consBarra();return;}
 // Fora da caixinha aberta: ela fecha e o mesmo clique ainda segue para o que foi clicado.
 if(consMenu&&!t.closest('[data-cons-menu-wrap]')){consMenu='';consBarra();}
 const todas=t.closest('[data-cons-todas]')?.dataset.consTodas,nenhuma=t.closest('[data-cons-nenhuma]')?.dataset.consNenhuma;
 if(todas||nenhuma){
  const k=todas||nenhuma;consOff[k]=new Set(todas?[]:consOpcoes(k).map(([v])=>v));
  for(const i of document.querySelectorAll(`[data-cons-opcao="${k}"]`))i.checked=!!todas;
  consNome(document.querySelector(`[data-cons-menu="${k}"]`));consOffset=0;consLista();return;
 }
 const pagina=t.closest('[data-cons-pagina]');
 if(pagina){consOffset=Math.max(0,consOffset+CONS_PAGINA*Number(pagina.dataset.consPagina));consLista();return;}
 if(t.closest('[data-cons-atualizar]')){consRows=null;consLer();consBarra();consLista();return;}
 // As fotos abrem na moldura, a mesma janela da lista Produtos, só para ver (components/ErpTelas.vue).
 const fotos=t.closest('[data-cons-fotos]');
 if(fotos&&window.parent!==window)window.parent.postMessage({tipo:'erp-abrir-midias',pricing_id:fotos.dataset.consFotos,aba:'fotos'},location.origin);
});
document.addEventListener('change',e=>{
 const i=e.target;if(!i?.matches?.('[data-cons-opcao]'))return;
 const k=i.dataset.consOpcao;if(i.checked)consOff[k].delete(i.value);else consOff[k].add(i.value);
 consNome(document.querySelector(`[data-cons-menu="${k}"]`));consOffset=0;consLista();
});
document.addEventListener('input',e=>{if(e.target?.matches?.('[data-cons-q]')){consQuery=e.target.value;consOffset=0;consLista();}});
document.addEventListener('submit',e=>{if(e.target?.matches?.('[data-cons-bar]'))e.preventDefault();});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&consMenu&&consNaTela()){const k=consMenu;consMenu='';consBarra();document.querySelector(`[data-cons-menu="${k}"]`)?.focus();}});
