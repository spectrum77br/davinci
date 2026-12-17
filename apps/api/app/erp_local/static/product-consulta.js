'use strict';
// 05/12/2026 (dono, para o marrocos): Estoque › aba "Produtos" de quem não é administrador, só para
// consultar (permissão estoque_produtos, em Permissões). A mesma cara da lista Produtos, sem Custo, sem
// seleção, sem abrir o cadastro e sem mudar nada: produtos e kits, o estoque de cada tag de envio, o Total
// e as fotos, só das tags de estoque da pessoa (quem corta é o servidor).
//
// De onde vem: SÓ o GET /api/estoque/consulta do DaVinci (nada de /api/erp-local). Desenhada pelo
// movSoRender (product-movement.js), ao lado da Movimentação quando a pessoa tem as duas. As classes
// visuais são as da lista e as da Movimentação; os atributos (data-cons-…) e o estado são só daqui.
//
// 11/12/2026 (dono, para o pessoal de vendas: "em estoque ... eles possam abrir"; "o pessoal de vendas podem
// alterar"): clicar na Descrição abre a PÁGINA DO PRODUTO, com a cara da do administrador (as mesmas divisões
// DESCRIÇÃO, DIMENSÕES, CERTIFICADO e VENDA e a tabela das tags de envio), em página própria — a do administrador
// (product-details.js) não é reaproveitada: ela grava em cerca de 30 lugares e fala com o ERP. Vale a caixinha da
// tela "Estoque — aba Produtos" do grupo (Cadastros › Usuários grupos):
//   Ver    → a página só para olhar, com o Custo (R$) só para ler; sem Fiscal, fornecedor, Condição de venda e
//            Prioridade;
//   Editar → as caixas que o servidor lista em `campos` ficam abertas e ganham o Salvar: Descrição, Cor, Produto
//            modelo, Garantia, EAN e as medidas e o peso Reais. Código (SKU), Custo, Situação e o resto: só o
//            administrador.
// De onde vem: SÓ GET e PUT /api/estoque/consulta/produto (o servidor confere a caixinha, as tags de estoque da pessoa e
// a lista fechada de campos; fora das tags responde "Produto não encontrado").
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
 return `<tr data-cons-row="${esc(l.codigos[0].sku)}"><td class="mov-desc desc-inteira"${l.nome?` title="${esc(l.nome)}"`:''}><button type="button" class="p2-name" data-cons-abrir="${esc(l.codigos[0].sku)}">${esc(l.descricao||l.nome||MOV_TRACO)}</button></td>${consColunas().map(([k,,w])=>movCelulaTexto(l[k],`p2-num${movFina({width:w})}`)).join('')}${consVe('estoque')?`${tags.map(tag).join('')}<td class="p2-num mov-fina mov-total">${qty(l.total)}</td>`:''}${consVe('fotos')?consFotos(l):''}</tr>`;
}
function consCorpo(linhas){
 if(consErro)return `<p class="lst-erro" role="alert" data-cons-erro>${esc(consErro)}${consErro===CONS_ERRO?' <button type="button" class="lst-link" data-cons-atualizar>Tentar de novo</button>':''}</p>`;
 if(consOffset>=linhas.length)consOffset=0;
 const estoque=consVe('estoque'),fotos=consVe('fotos'),cols=consColunas();
 const tags=estoque?consTagsVistas():[],pagina=linhas.slice(consOffset,consOffset+CONS_PAGINA),n=linhas.length;
 // M-1020: a largura mínima (M-658: a Descrição inteira) vai pelo CSSOM depois do desenho (consMinimo): o style="" no HTML
 // a CSP style-src 'self' bloqueia, e a tabela ficava sem ela.
 const alto=estoque?' rowspan="2"':''; // sem o Estoque (fechado pelo grupo), o cabeçalho tem um andar só
 const col=c=>`<col class="mov-col-${c}">`,th=([k,t,w])=>`<th class="p2-num${movFina({width:w})}"${alto} data-column="${k}" title="${esc(t)}">${t}</th>`;
 return `<div class="p2-frame p2-list-frame mov-frame"><table class="p2-grid p2-list mov-grid cons-grid"><colgroup>${col('desc')}${cols.map(([k])=>col(k)).join('')}${estoque?col('tag').repeat(tags.length)+col('estoque'):''}${fotos?'<col class="cons-col-fotos">':''}</colgroup>
 <thead><tr><th class="mov-desc"${alto} title="Descrição">Descrição</th>${cols.map(th).join('')}${estoque?`<th class="p2-num mov-fina" colspan="${tags.length+1}" data-column="estoque" title="Estoque">Estoque</th>`:''}${fotos?`<th class="p2-num"${alto} data-column="fotos" title="Fotos">Fotos</th>`:''}</tr>${estoque?`<tr>${[...tags,'Total'].map(t=>`<th class="p2-num mov-fina" title="${esc(t)}">${esc(t)}</th>`).join('')}</tr>`:''}</thead>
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
 if(consProduto)return consProdutoPage();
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
 corpo.innerHTML=consCorpo(linhas);document.querySelector('[data-cons-count]').textContent=consConta(linhas);consMinimo();
}
// M-658 (08/12/2026): a Descrição inteira, sem "…": os 240px de sempre ou a largura do maior texto de todos os produtos lidos
// (não só os da busca, dos filtros ou da página); descLargura, product-list.js. M-1020: pelo CSSOM, depois do desenho, com as
// colunas pela letra real (movColunasPelaLetra, product-movement.js).
function consMinimo(){
 const table=document.querySelector('table.cons-grid');if(!table)return;
 const estoque=consVe('estoque'),fotos=consVe('fotos'),tags=estoque?consTagsVistas():[];
 const colunas=consColunas().map(([key,,width])=>({key,width}));
 table.style.minWidth=`${descLargura('consulta',(consRows||[]).map(r=>r.descricao||r.nome),MOV_DESC_MIN)+movColunasPelaLetra(table,colunas)+(estoque?tags.length*MOV_TAG_COL+64:0)+(fotos?88:0)}px`;
}
// Ao entrar na aba: lê de novo (a lista de antes fica na tela até a nova chegar).
function consAbrir(){productsView=CONS_VIEW;consMenu='';consProdutoFechar();consLer();render();}

// ─── 11/12/2026: a página do produto ─────────────────────────────────────────────────────────────
const CONS_PRODUTO_ROTA='/api/estoque/consulta/produto';
const CONS_NAO_ACHOU='Produto não encontrado.',CONS_PRODUTO_ERRO='Não foi possível ler o produto.',CONS_SALVO='Alterações salvas.';
const CONS_NAO_GRAVOU='Não foi possível salvar agora. Nada foi gravado.',CONS_SEM_SALVAR='Há alterações não salvas. Clique em Voltar de novo para sair sem salvar.';
const CONS_MEDIDAS=[['comprimento','Comprimento (cm)'],['largura','Largura (cm)'],['altura','Altura (cm)'],['peso','Peso (kg)']];
// As divisões da página do administrador (product-details.js, productHeadLayout), sem Compras, Vendas e Condição de venda.
const CONS_PRODUTO_LAYOUT=[
 [{grupo:'descricao',titulo:'DESCRIÇÃO',campos:['nome','composicao','produto_modelo','produto_modelo_fabricante','cor','formato','codigo','situacao']}],
 [{grupo:'dimensoes',titulo:'DIMENSÕES',campos:['comprimento','largura','altura','peso']},{grupo:'certificado',titulo:'CERTIFICADO',campos:['ean','certificado','modelo','numero','validade','garantia']}],
 [{grupo:'venda',titulo:'VENDA',campos:['centro_custo','categoria','categoria_venda','condicao','custo']}],
];
// consProduto: null = a lista. {sku, dados: a resposta do servidor (null = lendo), erro, digitado: {campo: texto} do que a
// pessoa mexeu (um redesenho não apaga), salvando, aviso, avisoErro, sair: já avisou das alterações não salvas}.
let consProduto=null,consProdutoSeq=0;
function consProdutoFechar(){consProdutoSeq++;consProduto=null;}
const consNumero=(v,casas)=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?'':Number(v).toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:casas,useGrouping:false});
// O que a caixa de cada campo que se altera mostra quando ninguém mexeu (o gravado).
function consGravado(d,k){
 if(k==='nome')return d.nome||'';
 if(k==='ean')return d.ean||'';
 if(k==='garantia_meses')return d.garantia_meses===null||d.garantia_meses===undefined?'':String(d.garantia_meses);
 if(k==='cor_id'||k==='produto_modelo_id')return d[k]||'';
 return consNumero(d.medidas?.[k],3);
}
const consEdita=(d,k)=>Array.isArray(d.campos)&&d.campos.includes(k);
const consNaCaixa=(d,k)=>consProduto?.digitado?.[k]??consGravado(d,k);
// Só o que mudou, como o servidor pede: texto; vazio na medida, na Garantia, na Cor e no Produto modelo = null (apaga).
function consProdutoMudou(){
 const d=consProduto?.dados,out={};if(!d)return out;
 for(const k of d.campos||[]){
  const novo=String(consNaCaixa(d,k)).trim();if(novo===consGravado(d,k).trim())continue;
  out[k]=k==='nome'||k==='ean'?novo:novo===''?null:novo;
 }
 return out;
}
async function consProdutoLer(sku){
 const seq=++consProdutoSeq;consProduto={sku,dados:null,erro:'',digitado:{},salvando:false,aviso:'',avisoErro:false,sair:false};
 if(consNaTela())render();
 let dados=null,status=0;
 try{const r=await fetch(`${CONS_PRODUTO_ROTA}?sku=${encodeURIComponent(sku)}`,{credentials:'same-origin',headers:{Accept:'application/json'}});status=r.status;if(r.ok)dados=await r.json();}catch(_){dados=null;}
 if(seq!==consProdutoSeq||!consProduto)return;
 if(dados&&typeof dados.sku==='string')consProduto.dados=dados;
 else consProduto.erro=status===404?CONS_NAO_ACHOU:movSemAcessoStatus(status)?CONS_SEM_ACESSO:CONS_PRODUTO_ERRO;
 if(consNaTela())render();
}
async function consProdutoSalvar(){
 const p=consProduto,d=p?.dados;if(!d||p.salvando)return;
 const mudou=consProdutoMudou();p.sair=false;
 if(!Object.keys(mudou).length){p.aviso='Nada mudou.';p.avisoErro=false;consProdutoAviso();return;}
 const seq=consProdutoSeq;p.salvando=true;p.aviso='Salvando…';p.avisoErro=false;consProdutoAviso();
 let resposta=null,status=0;
 try{
  const r=await fetch(CONS_PRODUTO_ROTA,{method:'PUT',credentials:'same-origin',headers:{'Content-Type':'application/json',Accept:'application/json'},body:JSON.stringify({sku:d.sku,versao:d.versao,...mudou})});
  status=r.status;resposta=await r.json().catch(()=>null);
 }catch(_){resposta=null;}
 if(seq!==consProdutoSeq||consProduto!==p)return;
 p.salvando=false;
 if(status===200&&resposta&&typeof resposta.sku==='string'){
  p.dados=resposta;p.digitado={};p.avisoErro=false;p.aviso=[CONS_SALVO,...(Array.isArray(resposta.avisos)?resposta.avisos:[])].join(' ');
  consLer(); // a lista (Descrição, Cor, Produto modelo) atrás da página
  if(consNaTela())render();
  return;
 }
 const frase=resposta?.detail?.message;
 p.avisoErro=true;p.aviso=typeof frase==='string'&&frase?frase:status===404?CONS_NAO_ACHOU:movSemAcessoStatus(status)?'Seu grupo só consulta os produtos. Nada foi gravado.':CONS_NAO_GRAVOU;
 consProdutoAviso();
}
// O aviso e o Salvar no lugar, sem redesenhar a página (as caixas e o foco ficam onde estão).
function consProdutoAviso(){
 const p=consProduto,el=document.querySelector('[data-cons-aviso]');if(!p||!el)return;
 el.textContent=p.aviso;el.classList.toggle('error',!!p.avisoErro);
 const salvar=document.querySelector('[data-cons-salvar]');if(salvar)salvar.disabled=!!p.salvando;
}
const consSoLer=(rotulo,valor)=>`<label>${rotulo}<input type="text" value="${esc(valor??'')}" disabled></label>`;
function consCampo(d,k,rotulo,{max=120,modo=''}={}){
 return `<label>${rotulo}<input type="text" data-cons-campo="${k}" value="${esc(consNaCaixa(d,k))}" maxlength="${max}" autocomplete="off"${modo?` inputmode="${modo}"`:''}${consEdita(d,k)?'':' disabled'}></label>`;
}
// Cor e Produto modelo: com o Editar, o menu com as opções que o servidor mandou (a gravada sempre entre elas).
function consMenuCampo(d,k,rotulo,nome,opcoes){
 if(!(k in d))return ''; // coluna fechada pelo grupo: o servidor nem manda
 if(!consEdita(d,k))return consSoLer(rotulo,nome);
 const lista=Array.isArray(opcoes)?opcoes.slice():[],atual=consNaCaixa(d,k);
 if(d[k]&&!lista.some(o=>o.id===d[k]))lista.unshift({id:d[k],nome:nome||d[k]});
 return `<label>${rotulo}<select data-cons-campo="${k}"><option value=""${atual?'':' selected'}>—</option>${lista.map(o=>`<option value="${esc(o.id)}"${o.id===atual?' selected':''}>${esc(o.nome)}</option>`).join('')}</select></label>`;
}
function consMedidaCelula(d,k,rotulo){
 return `<label>${rotulo}<span class="p2-medida-sub" aria-hidden="true"><span>Real</span><span>Anúncio</span></span><span class="p2-medida-par"><span class="p2-medida-caixa"><input type="text" data-cons-campo="${k}" value="${esc(consNaCaixa(d,k))}" maxlength="20" inputmode="decimal" autocomplete="off" aria-label="${rotulo} · Real"${consEdita(d,k)?'':' disabled'}></span><span class="p2-medida-caixa"><input type="text" value="${esc(consNumero(d.medidas_anuncio?.[k],3))}" aria-label="${rotulo} · Anúncio" disabled></span></span></label>`;
}
function consProdutoCelulas(d){
 return {
  nome:consCampo(d,'nome','Descrição'),
  composicao:consSoLer('Composição',d.composicao),
  produto_modelo:consMenuCampo(d,'produto_modelo_id','Produto modelo',d.produto_modelo,d.opcoes?.modelos),
  produto_modelo_fabricante:consSoLer('Produto modelo fabricante',d.produto_modelo_fabricante),
  cor:consMenuCampo(d,'cor_id','Cor',d.cor,d.opcoes?.cores),
  formato:consSoLer('Formato',d.kit?'Composto':'Simples'),
  codigo:consSoLer('Código (SKU)',d.sku),
  situacao:consSoLer('Situação',d.situacao),
  ...Object.fromEntries(CONS_MEDIDAS.map(([k,rotulo])=>[k,consMedidaCelula(d,k,rotulo)])),
  ean:consCampo(d,'ean','EAN',{max:20,modo:'numeric'}),
  certificado:consSoLer('Certificado',d.certificado),
  modelo:consSoLer('Modelo do certificado',d.modelo_certificado),
  numero:consSoLer('Número',d.certificado_numero),
  validade:consSoLer('Validade',d.certificado_validade),
  garantia:consCampo(d,'garantia_meses','Garantia (meses)',{max:3,modo:'numeric'}),
  centro_custo:consSoLer('Centro de custo',d.centro_custo),
  categoria:consSoLer('Categoria',d.categoria),
  categoria_venda:consSoLer('Categoria de venda',d.categoria_venda),
  condicao:'condicao' in d?consSoLer('Condição',d.condicao):'',
  custo:consSoLer('Custo (R$)',consNumero(d.custo,2)),
 };
}
// As tags de envio da pessoa: o código e o Disponível de cada uma e o Total só delas (com o Estoque fechado pelo grupo,
// só os códigos).
function consProdutoEnvio(d){
 const estoque='total' in d,codigos=Array.isArray(d.codigos)?d.codigos:[],manda=consMandaManutencao(d);
 const botao=c=>manda?`<td><button type="button" class="lst-link" data-cons-manutencao="${esc(c.sku)}" title="A peça sai do estoque e vai para Pedidos › Manutenção">Manutenção</button></td>`:'';
 return `<div class="p2-envio-moldura"><table class="p2-envio cons-envio"><thead><tr><th scope="col">Tag de envio</th><th scope="col">Código</th>${estoque?'<th scope="col">Disponível</th>':''}${manda?'<th scope="col">Manutenção</th>':''}</tr></thead><tbody>${codigos.map(c=>`<tr data-cons-codigo="${esc(c.sku)}"><td>${esc(c.tag_envio||MOV_TRACO)}</td><td>${esc(c.sku)}</td>${estoque?`<td>${qty(c.disponivel)}</td>`:''}${botao(c)}</tr>`).join('')}</tbody>${estoque?`<tfoot><tr><td>Total</td><td></td><td data-cons-total>${qty(d.total)}</td>${manda?'<td></td>':''}</tr></tfoot>`:''}</table></div>`;
}
// ─── 17/12/2026: o botão Manutenção (Eduardo: "preciso que aquele negocio de incluir na manutenção, nao fique so
// para admin") ─────────────────────────────────────────────────────────────────────────────────────────────────
// O mesmo do quadro do administrador (product-stock.js, openManutencaoDialog): a peça sai do Estoque e entra em
// Pedidos › Manutenção sem pedido, num envio só (POST /api/pedidos-venda/manutencao/do-estoque). Vale a caixinha do
// grupo: a linha Pedidos › Manutenção "editar" (o /me traz erp_manutencao_do_estoque); kit não tem estoque próprio.
// O servidor confere a caixinha e que o código está nas tags e nos centros de custo da pessoa. A chave do envio é a
// da janela: sem resposta, o mesmo envio repetido leva a mesma chave e a peça não sai duas vezes; depois de uma
// recusa (nada gravado) a janela troca de chave.
const CONS_MAN_ROTA='/api/pedidos-venda/manutencao/do-estoque',CONS_MAN_OK='A peça está em Pedidos › Manutenção.';
const CONS_MAN_SEM_RESPOSTA='Sem resposta do Estoque. Tente de novo sem mudar nada: a peça não sai duas vezes.';
const CONS_MAN_QTD='Quantidade precisa ser um número inteiro de 1 a 100.';
const consMandaManutencao=d=>typeof erpPessoa!=='undefined'&&erpPessoa?.manutencaoDoEstoque===true&&!!d&&!d.kit;
const consManChave=()=>globalThis.crypto?.randomUUID?.()||`cons-man-${Date.now()}-${Math.random().toString(36).slice(2)}`;
function consManutencaoAbrir(sku){
 const dialog=openProductDialog('cons-manutencao-dialog','Mandar para a manutenção',`<form id="cons-manutencao-form" class="p2-dialog-form" data-sku="${esc(sku)}" novalidate><p class="p2-dialog-info">${esc(sku)}</p><label>Quantidade<input name="quantidade" type="number" min="1" max="100" step="1" inputmode="numeric" value="1" required></label><label>Defeito<input name="observacao" maxlength="300" placeholder="ex.: rodinha quebrada"></label><p>A peça sai do estoque e aparece em Pedidos › Manutenção. Quando voltar do conserto, finalize por lá.</p><p class="p2-dialog-error" role="alert" hidden data-cons-man-erro></p><div class="form-footer"><button type="button" class="secondary" data-dialog-close>Cancelar</button><button data-cons-man-enviar>Mandar</button></div></form>`);
 dialog.dataset.consManChave=consManChave();
 dialog.querySelector('[name=observacao]')?.focus();
}
// Um envio por vez (também com a janela fechada no meio: o Chrome fecha o modal no 2º ESC mesmo com o cancel barrado).
let consManEnviando=false;
// O aviso no topo da página (a janela pode já ter fechado).
function consManAvisar(texto,erro){if(!consProduto)return;consProduto.aviso=texto;consProduto.avisoErro=erro;consProdutoAviso();}
// Relê a página para o Disponível, sem trocar a página: falhou, fica a de antes com o aviso; alteração não salva nas
// caixas, não relê (não se perde o digitado).
async function consManReler(){
 const p=consProduto;if(!p?.dados||Object.keys(consProdutoMudou()).length)return;
 const seq=consProdutoSeq;let dados=null;
 try{const r=await fetch(`${CONS_PRODUTO_ROTA}?sku=${encodeURIComponent(p.sku)}`,{credentials:'same-origin',headers:{Accept:'application/json'}});if(r.ok)dados=await r.json();}catch(_){dados=null;}
 if(seq!==consProdutoSeq||consProduto!==p||!dados||typeof dados.sku!=='string'||Object.keys(consProdutoMudou()).length)return;
 p.dados=dados;if(consNaTela())render();
}
async function consManutencaoEnviar(form){
 const dialog=form.closest('dialog');if(!dialog||dialog.dataset.busy==='1')return;
 const erro=form.querySelector('[data-cons-man-erro]'),botao=form.querySelector('[data-cons-man-enviar]');
 const mostra=t=>{if(erro){erro.textContent=t;erro.hidden=!t;}};
 if(consManEnviando){mostra('Aguarde: o envio anterior ainda não respondeu.');return;}
 const texto=String(form.elements.quantidade?.value??'').trim(),quantidade=Number(texto);
 if(!/^\d+$/.test(texto)||!Number.isInteger(quantidade)||quantidade<1||quantidade>100){mostra(CONS_MAN_QTD);return;}
 const observacao=String(form.elements.observacao?.value||'').trim()||null,sku=form.dataset.sku;
 consManEnviando=true;dialog.dataset.busy='1';if(botao){botao.disabled=true;botao.textContent='Mandando…';}mostra('');
 let status=0,resposta=null;
 try{
  const r=await fetch(CONS_MAN_ROTA,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',Accept:'application/json','Idempotency-Key':dialog.dataset.consManChave},body:JSON.stringify({sku,quantidade,observacao})});
  status=r.status;resposta=await r.json().catch(()=>null);
 }catch(_){status=0;}
 finally{consManEnviando=false;}
 const aberta=dialog.isConnected;
 dialog.dataset.busy='';if(botao){botao.disabled=false;botao.textContent='Mandar';}
 if(status===200){
  if(aberta){if(typeof dialog.close==='function'&&dialog.open)dialog.close();dialog.remove();}
  consManAvisar(typeof resposta?.texto==='string'&&resposta.texto?resposta.texto:CONS_MAN_OK,false);
  consLer(); // o Disponível da lista atrás da página
  await consManReler();
  return;
 }
 const frase=typeof resposta?.detail?.message==='string'?resposta.detail.message:'';
 const duvida=status===0||status>=500;
 // Sem resposta (ou o Estoque fora): a mesma chave no próximo Mandar. Recusa: nada foi gravado, chave nova (menos o
 // 409 da chave já usada, que pede fechar a janela).
 if(!duvida&&status!==409)dialog.dataset.consManChave=consManChave();
 const aviso=frase||(duvida?CONS_MAN_SEM_RESPOSTA:status===404?CONS_NAO_ACHOU:movSemAcessoStatus(status)?'Seu grupo não pode mandar peças para a manutenção.':'Não foi possível mandar. Nada foi gravado.');
 if(aberta){mostra(aviso);return;}
 // A janela fechou no meio do envio: a resposta vai para o topo da página. Na dúvida, a janela nova terá outra chave:
 // conferir antes de mandar de novo.
 consManAvisar(duvida?`${sku}: sem resposta do Estoque. Antes de mandar de novo, confira em Pedidos › Manutenção se a peça entrou.`:`${sku}: ${aviso}`,true);
}

function consProdutoPage(){
 const p=consProduto,d=p.dados,voltar='<button type="button" class="action" data-cons-voltar>Voltar</button>';
 if(!d)return `<section class="panel cons-produto" data-cons-produto="${esc(p.sku)}"><div class="cons-produto-topo">${voltar}<h2>Produto · ${esc(p.sku)}</h2></div>${p.erro?`<p class="lst-erro" role="alert" data-cons-produto-erro>${esc(p.erro)}${p.erro===CONS_PRODUTO_ERRO?' <button type="button" class="lst-link" data-cons-reler>Tentar de novo</button>':''}</p>`:'<p class="source-line">Abrindo…</p>'}</section>`;
 const cells=consProdutoCelulas(d),edita=Array.isArray(d.campos)&&d.campos.length>0;
 const head=CONS_PRODUTO_LAYOUT.map((row,i)=>`<div class="product-head-row" data-linha="${i+1}">${row.map(g=>productGroup(g.grupo,g.grupo==='dimensoes'&&d.kit?'DIMENSÕES · AUTOMÁTICO PELA ESTRUTURA':g.titulo,g.campos.map(c=>productCell(c,cells)).join(''))).join('')}</div>`).join('');
 return `<section class="panel cons-produto" data-cons-produto="${esc(d.sku)}"><div class="cons-produto-topo">${voltar}<h2>Produto · ${esc(d.sku)}</h2><span class="cons-produto-aviso${p.avisoErro?' error':''}" role="status" data-cons-aviso>${esc(p.aviso)}</span>${edita?`<button type="button" class="action primary" data-cons-salvar${p.salvando?' disabled':''}>Salvar</button>`:''}</div><form data-cons-form class="cons-produto-form${edita?'':' read-only'}" novalidate><div class="product-head">${head}</div><div class="reference-tabs" role="tablist" aria-label="Dados do produto"><button type="button" role="tab" aria-selected="true" class="active">Envio</button></div><section class="product-group" data-grupo="envio">${consProdutoEnvio(d)}</section></form></section>`;
}

// ─── Cliques e campos (só com esta aba na tela) ──────────────────────────────────────────────────
document.addEventListener('click',e=>{
 const t=e.target;if(!t?.closest)return;
 const aba=t.closest('[data-so-aba]');
 // M-718: a aba Gerente também (gerente.js). 11/12/2026: a Conferência saiu (só do administrador): qualquer outra aba
 // clicada é a Movimentação (movSoRender, product-movement.js). 11/12/2026: e as abas Anúncios e Produto x Anúncio
 // (listings-tab.js, produto-anuncio.js), de quem tem a permissão `produtos`.
 if(aba){if(typeof anuCloseAll==='function')anuCloseAll();if(aba.dataset.soAba===CONS_VIEW)consAbrir();else{consProdutoFechar();const k=aba.dataset.soAba;productsView=['gerente','listings','product_ads'].includes(k)?k:'movimentacao';render();}return;}
 if(!consNaTela())return;
 // 11/12/2026: a página do produto (abrir pela Descrição; Voltar; Salvar; Tentar de novo).
 const abrir=t.closest('[data-cons-abrir]');
 if(abrir){consMenu='';consProdutoLer(abrir.dataset.consAbrir);return;}
 if(consProduto){
  if(t.closest('[data-cons-voltar]')){
   if(!consProduto.sair&&!consProduto.salvando&&Object.keys(consProdutoMudou()).length){consProduto.sair=true;consProduto.aviso=CONS_SEM_SALVAR;consProduto.avisoErro=true;consProdutoAviso();return;}
   consProdutoFechar();render();return;
  }
  if(t.closest('[data-cons-salvar]')){consProdutoSalvar();return;}
  const manutencao=t.closest('[data-cons-manutencao]');
  if(manutencao){if(consMandaManutencao(consProduto.dados))consManutencaoAbrir(manutencao.dataset.consManutencao);return;}
  if(t.closest('[data-cons-reler]')){consProdutoLer(consProduto.sku);return;}
  return;
 }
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
 const campo=e.target?.closest?.('select[data-cons-campo]');
 if(campo&&consProduto?.dados){consProduto.digitado[campo.dataset.consCampo]=campo.value;consProduto.sair=false;return;}
 const i=e.target;if(!i?.matches?.('[data-cons-opcao]'))return;
 const k=i.dataset.consOpcao;if(i.checked)consOff[k].delete(i.value);else consOff[k].add(i.value);
 consNome(document.querySelector(`[data-cons-menu="${k}"]`));consOffset=0;consLista();
});
document.addEventListener('input',e=>{
 if(e.target?.matches?.('[data-cons-q]')){consQuery=e.target.value;consOffset=0;consLista();return;}
 // A página do produto: o digitado fica guardado (um redesenho não apaga) e o aviso de antes sai.
 const campo=e.target?.closest?.('[data-cons-campo]');
 if(campo&&consProduto?.dados&&!campo.disabled){consProduto.digitado[campo.dataset.consCampo]=campo.value;consProduto.sair=false;if(consProduto.aviso&&!consProduto.salvando){consProduto.aviso='';consProduto.avisoErro=false;consProdutoAviso();}}
});
document.addEventListener('submit',e=>{
 if(e.target?.matches?.('[data-cons-bar],[data-cons-form]'))e.preventDefault();
 else if(e.target?.id==='cons-manutencao-form'){e.preventDefault();consManutencaoEnviar(e.target);}
});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&consMenu&&consNaTela()){const k=consMenu;consMenu='';consBarra();document.querySelector(`[data-cons-menu="${k}"]`)?.focus();}});
