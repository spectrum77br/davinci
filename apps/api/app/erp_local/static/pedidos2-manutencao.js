'use strict';
// ─── Pedidos › subaba Manutenção (M-694 + M-703, 10/12/2026) ─────────────────────────────────────
// Prévia 130, Parte B, aprovada pelo dono em 09/12/2026, com a correção M-703 do mesmo dia ("Na manutenção
// você coloca um produto por linha"). Uma linha por lançamento da Devolução com condição Manutenção, com o
// técnico ou já de volta, sem o corte de 92 dias da subaba Pedidos. A lista vem inteira do DaVinci
// (GET /api/pedidos-venda/manutencao, routers/pedido_manutencao.py: ~60 lançamentos em 09/12): aqui ficam os
// filtros, a ordem (data da venda ↓), as páginas de 50 e o Excel (xlsx.js, montado no navegador).
// Técnico, Serviço e Valor gravam no MESMO lançamento da Devolução (PATCH, só no Pedidos inteiro): os mesmos
// campos da Devolução e da coluna Reembolso. No modo consulta (erp_pedidos dos grupos) a lista é só leitura:
// sem caixinha, sem Excel, sem menu e sem campo. O Finalizar (a janela e o botão) é a M-695: ver
// pmFinalizadoCelula, o único lugar dele. Os cadastros de Técnico e Serviço (P-683) ainda não existem: os menus
// mostram o nome escrito no lançamento e o aviso de cadastro vazio (o DaVinci manda as listas, hoje vazias).
// Esta subaba não usa o estado do Pedidos (pvMenu, pvPicks, pvOff…): os atributos dela são data-pm-*.
const PM_ROTA='/api/pedidos-venda/manutencao';
const PM_PAGE=50,PM_VALOR_MAX=99999999.99;
const PM_VAZIO='Nenhum pedido em Manutenção com estes filtros.';
const PM_VALOR_ERRO='Digite só o número, por exemplo 150,00.';
const PM_VALOR_NAO_GRAVADO='Valor não gravado: digite só o número, por exemplo 150,00.';
const PM_TEC_VAZIO='Nenhum técnico cadastrado ainda. A lista vem do cadastro de técnicos.';
const PM_SERV_VAZIO='Nenhum serviço cadastrado ainda. A lista vem do cadastro de serviços.';
const pmServCentroVazio=centro=>`Nenhum serviço de ${centro} cadastrado ainda.`;
const pmForaDoCadastro=(nome,de)=>`"${nome}" está escrito no lançamento da Devolução e ainda não está no cadastro de ${de}.`;
// As colunas do Layout (a caixinha e o Pedido marketplace ficam paradas, fora dele), na ordem da prévia.
const pmColunas=[['produto','Produto'],['codigo','Código'],['custo','Custo'],['tecnico','Técnico'],['servico','Serviço'],['valor','Valor'],['finalizado','Finalizado']].map(([key,label])=>({key,label}));
const PM_DIREITA=new Set(['custo','valor']);
const PM_FILTRAVEIS=['produto','codigo','tecnico','servico','finalizado'];
// M-703 item 3 (troca o item 9 da M-694): caixinha 34; Pedido marketplace 214; Código 120; Custo e Valor 96
// (a .pv-col-total da Pedidos); Finalizado 88; Técnico 104 e Serviço 112, ou 11% e 12% da lista quando, com eles
// assim, o Produto ainda cabe com o maior nome: lista ≥ (fixas + maior nome) / 0,77 (≈ 1.340px em 09/12). O
// Produto leva o resto, nunca menos que o maior nome (descLargura, a medida da coluna Produtos da Pedidos; mín.
// 130). Não cabe (1366 com o menu: lista 1.034px, tabela 1.248px): a tabela rola para o lado, sem espremer nem
// quebrar o nome. Refeitas ao mudar o tamanho da janela (pmLarguras no resize).
const PM_PICK=34,PM_PEDIDO=214,PM_PRODUTO_MIN=130;
const PM_FIXAS={codigo:120,custo:96,valor:96,finalizado:88},PM_PX={tecnico:104,servico:112},PM_PCT={tecnico:.11,servico:.12};
const PM_COL={produto:'pm-col-produto',codigo:'pm-col-codigo',custo:'pv-col-total',tecnico:'pm-col-tecnico',servico:'pm-col-servico',valor:'pv-col-total',finalizado:'pm-col-finalizado'};

// ─── Estado ──────────────────────────────────────────────────────────────────────────────────────
let pm={estado:'',itens:[],tecnicos:[],servicos:[],estoqueLido:true,podeEditar:false,erro:'',seq:0};
let pmMenu='',pmContaBusca='',pmOffset=0,pmFrameLeft=0;
let pmPlat=new Set(),pmContas=new Set(),pmDataDe='',pmDataAte='',pmDataAtalho='';
let pmOff=Object.fromEntries(PM_FILTRAVEIS.map(k=>[k,new Set()])),pmBusca={produto:'',codigo:''},pmLayoutAberto=new Set();
let pmPicks=new Set(),pmGravando=new Set(),pmValor=null,pmExcelOcupado=false,pmRedesenhando=false,pmMenuEm=null;
const pmNaTela=()=>pvNaTela()&&pvSubaba==='manutencao';
const pmMarca=()=>!pvConsulta();
const pmEdita=()=>!pvConsulta()&&pm.podeEditar;
const pmDia=iso=>{const m=/^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso||''));return m?`${m[3]}/${m[2]}/${m[1]}`:'';};

// ─── Layout: colunas à vista e a ordem (chave própria, não a da subaba Pedidos) ─────────────────
const PM_COLUNAS_KEY='erp.pedidos2.manutencao.colunas';
const PM_ORDEM={attr:'data-pm-ordem',colunas:['erp.pedidos2.manutencao.colunas_ordem',()=>pmColunas],desenhar:()=>pmDesenhar()};
let pmEscolha=null;
function pmEscolhida(key){
 if(!pmEscolha){pmEscolha={};try{const s=JSON.parse(localStorage.getItem(PM_COLUNAS_KEY)||'{}');if(s&&typeof s==='object')for(const c of pmColunas)if(typeof s[c.key]==='boolean')pmEscolha[c.key]=s[c.key];}catch(_){}}
 return pmEscolha[key]??true;
}
function pmColunaMarca(keys,on){
 pmEscolhida('');for(const k of keys)pmEscolha[k]=on;
 try{localStorage.setItem(PM_COLUNAS_KEY,JSON.stringify(Object.fromEntries(pmColunas.map(c=>[c.key,pmEscolhida(c.key)]))));}catch(_){}
}
const pmVisiveis=()=>ordemLista(PM_ORDEM).filter(c=>pmEscolhida(c.key));

// ─── Leitura ─────────────────────────────────────────────────────────────────────────────────────
async function pmPedir(method,url,body){
 let r;
 try{r=await fetch(url,{method,credentials:'same-origin',headers:{Accept:'application/json',...(body?{'Content-Type':'application/json'}:{})},...(body?{body:JSON.stringify(body)}:{})});}
 catch(_){throw new Error('Sem resposta do DaVinci. Tente de novo.');}
 let d=null;try{d=await r.json();}catch(_){}
 if(r.ok)return d||{};
 if(r.status===401)throw new Error('Sua sessão terminou. Entre de novo no DaVinci.');
 if(r.status===403)throw new Error(d?.detail?.code==='no_stock_tag'?'Você não tem tag de estoque: peça a um administrador.':'Você não tem acesso a esta ação.');
 throw new Error(davinciErrorText(d,r.status,false));
}
// Ao entrar na subaba a lista é lida de novo (a Devolução pode ter mudado um lançamento); a de antes fica à vista
// até a nova chegar.
function pmEntrar(){pm={...pm,estado:''};pmMenu='';pmValor=null;}
function pmCarregar(forcar=false){
 if(!forcar&&pm.estado)return;
 const seq=pm.seq+1;pm={...pm,estado:'lendo',erro:'',seq};
 pmPedir('GET',PM_ROTA).then(d=>{
  if(seq!==pm.seq)return;
  pm={...pm,estado:'ok',itens:Array.isArray(d.itens)?d.itens:[],tecnicos:Array.isArray(d.tecnicos)?d.tecnicos:[],servicos:Array.isArray(d.servicos)?d.servicos:[],estoqueLido:d.estoque_lido!==false,podeEditar:d.pode_editar===true};
  const ids=new Set(pm.itens.map(i=>i.id));pmPicks=new Set([...pmPicks].filter(id=>ids.has(id)));
  pmDataAtalhoRefaz();
 }).catch(err=>{if(seq===pm.seq)pm={...pm,estado:'erro',erro:err?.message||'Não foi possível ler a Manutenção agora.'};})
 .finally(()=>{if(seq===pm.seq&&pmNaTela())pmDesenhar();});
}
function pmDataAtalhoRefaz(){const p=pmDataAtalho?periodoDoAtalho(pmDataAtalho):null;if(p){pmDataDe=p.de;pmDataAte=p.ate;}}

// ─── Filtros ─────────────────────────────────────────────────────────────────────────────────────
// Barra: Plataforma e Contas (nada marcado = todas; "(N)" = quantas marcadas) e Data (o dia da venda). Layout:
// Produto, Código, Técnico, Serviço e Finalizado, tudo marcado; desmarcar esconde. As opções de cada filtro do
// Layout vêm das linhas que passam pelos outros filtros (`fora` = o filtro que não conta).
const pmValorDe=(i,k)=>String((k==='produto'?i.produto:k==='codigo'?i.codigo:k==='tecnico'?i.tecnico:k==='servico'?i.servico:i.finalizado)??'');
function pmPassa(i,fora=''){
 if(fora!=='plataforma'&&pmPlat.size&&!pmPlat.has(i.plataforma||''))return false;
 if(fora!=='conta'&&pmContas.size&&!pmContas.has(i.conta||''))return false;
 if(fora!=='data'&&(pmDataDe||pmDataAte)){const d=i.data||'';if(!d||(pmDataDe&&d<pmDataDe)||(pmDataAte&&d>pmDataAte))return false;}
 for(const k of PM_FILTRAVEIS)if(k!==fora&&pmOff[k].size&&pmOff[k].has(pmValorDe(i,k)))return false;
 return true;
}
// A ordem: o dia da venda, a mais recente primeiro (sem data no fim); no mesmo dia, a do DaVinci (lançamento ↓).
function pmFiltrados(){
 const lista=pm.itens.filter(i=>pmPassa(i));
 return lista.map((i,n)=>[i,n]).sort(([a,na],[b,nb])=>(a.data?0:1)-(b.data?0:1)||String(b.data||'').localeCompare(String(a.data||''))||na-nb).map(([i])=>i);
}
function pmOpcoesBarra(key){
 const vals=new Set(pm.itens.map(i=>(key==='plataforma'?i.plataforma:i.conta)||''));
 return [...vals].sort((a,b)=>(a?1:0)-(b?1:0)||pvAZ(a,b)).map(v=>[v,v||pvDash]);
}
function pmOpcoesLayout(key){
 const linhas=pm.itens.filter(i=>pmPassa(i,key)),vals=new Set(linhas.map(i=>pmValorDe(i,key)));
 if(key==='tecnico')pm.tecnicos.forEach(n=>vals.add(String(n)));
 if(key==='servico')pm.servicos.forEach(s=>vals.add(String(s?.nome??'')));
 // Técnico, Serviço e Finalizado: "—" sempre primeiro; Finalizado, as datas da mais nova para a mais velha.
 if(['tecnico','servico','finalizado'].includes(key))vals.add('');
 const ordem=key==='finalizado'?(a,b)=>(a?1:0)-(b?1:0)||b.localeCompare(a):(a,b)=>(a?1:0)-(b?1:0)||pvAZ(a,b);
 return [...vals].sort(ordem).map(v=>{
  const texto=v?(key==='finalizado'?pmDia(v):v):pvDash;
  // Código: o do pedido, quando foi trocado pelo código sem a tag ("no pedido: dg023.ra").
  const doPedido=key==='codigo'&&v?[...new Set(linhas.filter(i=>i.codigo===v&&i.sku&&i.sku!==v).map(i=>i.sku))]:[];
  return {v,texto,nota:doPedido.length?`no pedido: ${doPedido.join(', ')}`:''};
 });
}
const pmFiltroLigado=key=>pmOff[key].size>0;
const pmLayoutCheio=()=>PM_FILTRAVEIS.some(pmFiltroLigado)||pmColunas.some(c=>!pmEscolhida(c.key));
// Produto e Código: a busca (nome ou código, também o do pedido) só escolhe quais caixinhas aparecem.
function pmOpcoesVisiveis(key){
 const todas=pmOpcoesLayout(key),q=PM_FILTRAVEIS.includes(key)&&key in pmBusca?pvNorm(pmBusca[key].trim()):'';
 if(!q)return todas;
 return todas.filter(o=>pvNorm(`${o.texto} ${o.nota} ${key==='produto'?pm.itens.filter(i=>(i.produto||'')===o.v).map(i=>`${i.codigo||''} ${i.sku||''}`).join(' '):''}`).includes(q));
}

// ─── Barra ───────────────────────────────────────────────────────────────────────────────────────
const PM_BARRA_NOMES={plataforma:'Plataforma',conta:'Contas'};
function pmFiltroBarra(key){
 const aberto=pmMenu===key,marcadas=key==='plataforma'?pmPlat:pmContas,nome=PM_BARRA_NOMES[key],on=marcadas.size>0;
 let menu='';
 if(aberto){
  let opcoes=pmOpcoesBarra(key),busca='';
  if(key==='conta'){
   busca=`<label class="lst-menu-search">${catalogBarIcons.search}<input data-pm-contas-q data-pm-focus="contas-q" value="${esc(pmContaBusca)}" placeholder="Buscar conta..." aria-label="Buscar conta" autocomplete="off"></label>`;
   const q=pvNorm(pmContaBusca.trim());if(q)opcoes=opcoes.filter(([,t])=>pvNorm(t).includes(q));
  }
  const corpo=opcoes.map(([v,t])=>`<label><input type="checkbox" data-pm-opcao="${key}" value="${esc(v)}" ${marcadas.has(v)?'checked':''}>${esc(t)}</label>`).join('')||`<p class="catalog-bar-note">${key==='conta'&&pmContaBusca.trim()?'Nenhuma conta encontrada.':'Nada para filtrar ainda.'}</p>`;
  menu=`<div class="catalog-bar-menu lst-menu pv-menu" data-pm-menu-box="${key}" role="group" aria-label="${nome}">${busca}<div class="catalog-bar-menu-head"><button type="button" data-pm-todas="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pm-nenhuma="${key}">Limpar</button></div><div class="catalog-bar-options">${corpo}</div></div>`;
 }
 return `<div class="catalog-bar-filter" data-pm-menu-wrap><button type="button" class="catalog-bar-button${on?' is-filtered':''}" data-pm-menu="${key}" aria-haspopup="true" aria-expanded="${aberto}">${esc(on?`${nome} (${marcadas.size})`:nome)}${catalogBarIcons.down}</button>${menu}</div>`;
}
// Data: Limpar, os atalhos (periodoCaixinhas, do app.js), De e Até; como a da Pedidos.
function pmDataMenu(){
 const aberto=pmMenu==='data',on=!!(pmDataDe||pmDataAte);
 const linha=(k,label,valor)=>`<label class="pv-data-linha"><span>${label}</span><input type="date" data-pm-data="${k}" data-pm-focus="data-${k}" value="${esc(valor)}" aria-label="Data ${label==='De'?'de':'até'}"></label>`;
 const menu=aberto?`<div class="catalog-bar-menu lst-menu pv-menu pv-menu-data" data-pm-menu-box="data" role="group" aria-label="Data"><div class="catalog-bar-menu-head"><button type="button" data-pm-data-limpar>Limpar</button></div><div class="catalog-bar-options pv-data-atalhos">${periodoCaixinhas('data-pm-data-atalho',pmDataAtalho)}</div><div class="pv-data">${linha('de','De',pmDataDe)}${linha('ate','Até',pmDataAte)}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-pm-menu-wrap><button type="button" class="catalog-bar-button${on?' is-filtered':''}" data-pm-menu="data" aria-haspopup="true" aria-expanded="${aberto}" title="Dia da venda">Data${catalogBarIcons.down}</button>${menu}</div>`;
}
function pmLayoutFiltro(key){
 const label=pmColunas.find(c=>c.key===key).label,opcoes=pmOpcoesVisiveis(key);
 const busca=key in pmBusca?`<label class="lst-menu-search pv-sku-busca">${catalogBarIcons.search}<input data-pm-busca="${key}" data-pm-focus="busca-${key}" value="${esc(pmBusca[key])}" placeholder="Nome ou código do produto..." aria-label="Buscar em ${esc(label)}" autocomplete="off"></label>`:'';
 const caixas=opcoes.map(o=>`<label class="${o.nota?'pv-sku-opcao':''}"><input type="checkbox" data-pm-lvalor="${key}" value="${esc(o.v)}" ${pmOff[key].has(o.v)?'':'checked'}>${o.nota?`<span class="pv-sku-textos"><span>${esc(o.texto)}</span><small class="pv-mono">${esc(o.nota)}</small></span>`:esc(o.texto)}</label>`).join('');
 return `<div class="p2-layout-filter" data-pm-layout-box="${key}" role="group" aria-label="Filtrar ${esc(label)}">${busca}<div class="catalog-bar-menu-head"><button type="button" data-pm-ltodas="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pm-lnenhuma="${key}">Limpar</button></div><div class="p2-layout-values">${caixas||'<p class="catalog-bar-note">Nada encontrado.</p>'}</div></div>`;
}
function pmLayoutMenu(){
 const aberto=pmMenu==='layout';
 const linha=c=>{
  const filtra=PM_FILTRAVEIS.includes(c.key),on=filtra&&pmFiltroLigado(c.key),expandido=filtra&&pmLayoutAberto.has(c.key);
  const link=filtra?`<button type="button" class="p2-layout-link${on?' is-on':''}" data-pm-layout-filtro="${c.key}" aria-expanded="${expandido}" aria-label="${on?'Filtro ligado':'Filtrar'}: ${esc(c.label)}">${on?'Filtro ligado':'Filtrar'}</button>`:'';
  return `<div class="p2-layout-row" data-pm-layout-linha="${c.key}">${ordemAlca(PM_ORDEM,c.key)}<label><input type="checkbox" data-pm-coluna="${c.key}" ${pmEscolhida(c.key)?'checked':''}>${esc(c.label)}</label>${link}</div>${expandido?pmLayoutFiltro(c.key):''}`;
 };
 const menu=aberto?`<div class="catalog-bar-menu p2-layout-menu lst-menu pv-menu" data-pm-menu-box="layout" role="group" aria-label="Layout"><div class="catalog-bar-menu-head"><button type="button" data-pm-layout-todas>Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pm-layout-nenhuma>Limpar</button>${ordemOriginal(PM_ORDEM)}</div><div class="p2-layout-options">${ordemLista(PM_ORDEM).map(linha).join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-pm-menu-wrap><button type="button" class="catalog-bar-button${pmLayoutCheio()?' is-filtered':''}" data-pm-menu="layout" aria-haspopup="true" aria-expanded="${aberto}" title="Escolher as colunas que a lista mostra">Layout${catalogBarIcons.down}</button>${menu}</div>`;
}
function pmContagem(){
 if(pm.estado!=='ok'&&!pm.itens.length)return pm.estado==='erro'?plural(0,'pedido','pedidos'):'Carregando…';
 const total=plural(pmFiltrados().length,'pedido','pedidos');
 if(!pmMarca())return total;
 const n=pmPicks.size;
 return `${total} · ${plural(n,'selecionado','selecionados')}${n?'<button type="button" data-pm-picks-limpar aria-label="Limpar seleção" title="Limpar seleção">×</button>':''}`;
}
function pmBarra(){
 const excel=pmMarca()?`<button type="button" class="catalog-bar-button" data-pm-excel ${pmExcelOcupado?'disabled':''} title="Baixar os marcados ou, sem marcados, a lista filtrada, nas colunas do Layout">${catalogBarIcons.download}Excel</button>`:'';
 return `<div id="pm-bar" class="catalog-bar pv-bar pm-bar" role="search" data-pm-bar>${pmFiltroBarra('plataforma')}${pmFiltroBarra('conta')}${pmDataMenu()}${pmLayoutMenu()}${excel}<button type="button" class="catalog-bar-button catalog-bar-primary" data-pm-atualizar title="Ler de novo a Manutenção">${catalogBarIcons.refresh}Atualizar</button><div class="catalog-bar-end"><span class="catalog-bar-count" data-pm-contagem>${pmContagem()}</span></div></div>`;
}

// ─── Tabela ──────────────────────────────────────────────────────────────────────────────────────
// Técnico e Serviço: o nome inteiro em até 2 linhas na célula (M-703 item 5); clique abre o menu (pmMenuCelula).
function pmNomeCelula(k,i){
 const nome=k==='tecnico'?i.tecnico:i.servico,texto=`<span class="pm-nome-texto">${esc(nome||pvDash)}</span>`;
 if(!pmEdita())return `<td class="pm-nome"${pvTip(nome)}>${texto}</td>`;
 const qual=k==='tecnico'?'tec':'serv',aberto=pmMenu===`${qual}:${i.id}`;
 return `<td class="pm-nome"><button type="button" class="pm-celula" data-pm-abrir="${qual}" data-pm-id="${esc(i.id)}" aria-haspopup="true" aria-expanded="${aberto}" title="${k==='tecnico'?'Escolher o técnico':'Escolher o serviço'}">${texto}</button></td>`;
}
// Valor: o custo_manutencao do lançamento. Clique abre o campo (24px, "0,00" apagado): Enter ou sair grava, Esc
// desiste, vazio apaga.
function pmValorCelula(i){
 if(pmValor&&pmValor.id===i.id&&pmEdita())return `<td class="pv-right pm-valor is-editando"><input class="pm-valor-campo" data-pm-valor-campo="${esc(i.id)}" data-pm-focus="valor" inputmode="decimal" placeholder="0,00" value="${esc(pmValor.texto)}" maxlength="20" autocomplete="off" aria-label="Valor do conserto"${pmValor.erro?` aria-invalid="true" title="${esc(PM_VALOR_ERRO)}"`:''}></td>`;
 if(!pmEdita())return `<td class="pv-right pm-valor">${pvMoney(i.valor)}</td>`;
 return `<td class="pv-right pm-valor"><button type="button" class="pm-celula" data-pm-valor="${esc(i.id)}" title="Digitar o valor do conserto">${pvMoney(i.valor)}</button></td>`;
}
// M-695 (Parte C) entra AQUI, e só aqui: o botão Finalizar no lugar do "—" da peça ainda com o técnico (e a
// janela dele). Hoje: a data em que a peça voltou (a "data de fechamento" da Devolução) ou "—".
function pmFinalizadoCelula(i){
 return `<td class="pm-finalizado">${i.finalizado?esc(pmDia(i.finalizado)):pvDash}</td>`;
}
function pmCelula(k,i){
 // Produto (M-703 item 1): um produto por linha, numa linha só, sem quebrar e sem "…" (como os Produtos da Pedidos).
 if(k==='produto')return `<td class="pm-produto desc-inteira"><span class="pv-linha">${esc(i.produto||pvDash)}</span></td>`;
 if(k==='codigo')return `<td class="pm-codigo"${pvTip(i.codigo_dica)}><span class="pv-mono">${esc(i.codigo||pvDash)}</span></td>`;
 if(k==='custo')return `<td class="pv-right pm-custo"${pvTip(i.custo_dica)}>${pvMoney(i.custo)}</td>`;
 if(k==='tecnico'||k==='servico')return pmNomeCelula(k,i);
 if(k==='valor')return pmValorCelula(i);
 return pmFinalizadoCelula(i);
}
function pmLinha(i){
 const numero=i.pedido_marketplace||'';
 const pick=pmMarca()?`<td class="pv-pick"><input type="checkbox" data-pm-pick="${esc(i.id)}" ${pmPicks.has(i.id)?'checked':''} aria-label="Marcar o pedido ${esc(numero||i.pedido_bling||'')}"></td>`:'';
 const copia=numero?`<button type="button" class="pv-copiar" data-copy="${esc(numero)}" title="Copiar o número do pedido" aria-label="Copiar o número do pedido ${esc(numero)}">${icon('copy')}</button>`:'';
 const pedido=`<td class="pv-numero"><span class="pv-pedido"><span class="pv-num pv-mono"${pvTip(i.pedido_bling?`No sistema: ${i.pedido_bling}`:'')}>${esc(numero||pvDash)}</span>${copia}</span></td>`;
 return `<tr data-pm-linha="${esc(i.id)}"${pmGravando.has(i.id)?' class="is-gravando"':''}>${pick}${pedido}${pmVisiveis().map(c=>pmCelula(c.key,i)).join('')}<td class="pv-resto" aria-hidden="true"></td></tr>`;
}
function pmTabela(){
 const cols=pmVisiveis(),marca=pmMarca(),lista=pmFiltrados();
 if(pmOffset>=lista.length)pmOffset=Math.max(0,Math.floor((lista.length-1)/PM_PAGE)*PM_PAGE);
 const pagina=lista.slice(pmOffset,pmOffset+PM_PAGE),todos=pagina.length>0&&pagina.every(i=>pmPicks.has(i.id));
 const head=`${marca?`<th class="pv-pick"><input type="checkbox" data-pm-pick-todos ${todos?'checked':''} aria-label="Marcar os pedidos desta página"></th>`:''}<th class="pv-numero">Pedido marketplace</th>${cols.map(c=>`<th data-column="${c.key}"${ordemTh(PM_ORDEM,c.key)}${PM_DIREITA.has(c.key)?' class="pv-right"':''}>${esc(c.label)}</th>`).join('')}<th class="pv-resto" aria-hidden="true"></th>`;
 const vazio=pm.estado==='ok'||pm.itens.length?PM_VAZIO:pm.estado==='erro'?'':'Carregando a Manutenção…';
 const corpo=pagina.length?pagina.map(pmLinha).join(''):`<tr class="pv-vazio"><td colspan="${cols.length+(marca?3:2)}">${esc(vazio)}</td></tr>`;
 return `<div class="p2-frame p2-list-frame pv-frame pm-frame" data-pm-frame><table class="p2-grid pv-grid pm-grid" data-pm-grid><colgroup>${marca?'<col class="pv-col-pick">':''}<col class="pv-col-pedido_marketplace">${cols.map(c=>`<col class="${PM_COL[c.key]}" data-pm-col="${c.key}">`).join('')}<col class="pv-col-resto"></colgroup><thead><tr>${head}</tr></thead><tbody>${corpo}</tbody></table></div>`;
}
function pmPaginador(){
 const total=pmFiltrados().length,de=total?pmOffset+1:0,ate=Math.min(pmOffset+PM_PAGE,total);
 return `<div class="lst-pager pv-pager"><span>${qty(de)}–${qty(ate)} de ${qty(total)}</span><div><button type="button" class="lst-page" data-pm-pagina="-1" ${pmOffset<=0?'disabled':''}>Anterior</button><button type="button" class="lst-page" data-pm-pagina="1" ${pmOffset+PM_PAGE>=total?'disabled':''}>Próxima</button></div></div>`;
}
// O menu do Técnico ou do Serviço de uma linha (256px, caixinhas de escolha única). Fica fora da tabela (a célula
// corta o que passa dela) e é posto embaixo da célula no pmDepois; fecha ao escolher, ao clicar fora, no Esc e ao
// rolar. O nome escrito no lançamento que não está no cadastro vem marcado no alto, com a nota.
function pmMenuCelula(){
 const m=/^(tec|serv):(.+)$/.exec(pmMenu);if(!m||!pmEdita())return '';
 const [,qual,id]=m,i=pm.itens.find(x=>x.id===id);if(!i)return '';
 const tec=qual==='tec',atual=(tec?i.tecnico:i.servico)||'';
 const nomes=tec?[...new Set(pm.tecnicos.map(String).filter(Boolean))].sort(pvAZ):pmServicosDoCentro(i.centro);
 const caixa=nome=>`<label><input type="checkbox" data-pm-escolha="${qual}" value="${esc(nome)}" ${nome===atual?'checked':''}>${esc(nome)}</label>`;
 const fora=atual&&!nomes.includes(atual)?`<div class="catalog-bar-options pm-menu-fora">${caixa(atual)}</div><p class="catalog-bar-note pm-menu-nota">${esc(pmForaDoCadastro(atual,tec?'técnicos':'serviços'))}</p>`:'';
 const vazio=tec?PM_TEC_VAZIO:pm.servicos.length&&i.centro?pmServCentroVazio(i.centro):PM_SERV_VAZIO;
 const lista=nomes.length?`<div class="catalog-bar-options">${nomes.map(caixa).join('')}</div>`:`<p class="catalog-bar-note pm-menu-vazio">${esc(vazio)}</p>`;
 const titulo=`${tec?'Técnico':'Serviço'} do pedido ${i.pedido_marketplace||i.pedido_bling||''}`.trim();
 return `<div class="catalog-bar-menu lst-menu pv-menu pm-menu-celula" data-pm-menu-box="${qual}" data-pm-celula-menu="${esc(id)}" role="group" aria-label="${esc(titulo)}">${fora}${lista}</div>`;
}
// Serviço: só os do centro de custo da peça (os sem centro valem para todos); peça sem centro: todos. A–Z.
function pmServicosDoCentro(centro){
 const alvo=pvNorm(centro||'');
 const nomes=pm.servicos.filter(s=>!alvo||!s?.centro||pvNorm(s.centro)===alvo).map(s=>String(s?.nome??'')).filter(Boolean);
 return [...new Set(nomes)].sort(pvAZ);
}
function pmPagina(){
 pmCarregar();
 const consulta=pvConsulta();
 const erro=pm.estado==='erro'?`<p class="lst-erro" role="alert">${esc(pm.erro)} <button type="button" class="lst-link" data-pm-atualizar>Tentar de novo</button></p>`:'';
 const semEstoque=pm.estado==='ok'&&!pm.estoqueLido?'<p class="pv-fora-do-filtro" data-pm-sem-estoque>Não foi possível ler o Estoque agora: o Custo fica "—" até o Atualizar.</p>':'';
 return `<section class="native-list pv-list pv-manutencao${consulta?' pv-consulta':''}${pmMarca()?'':' pv-sem-pick'}${pm.estado==='lendo'&&pm.itens.length?' is-loading':''}" data-pv-manutencao>${!consulta&&pvOwnTab()?salesTabs():''}${pvSubabas()}${pmBarra()}${erro}${semEstoque}<div class="pv-split"><div class="pv-split-list">${pmTabela()}${pmPaginador()}</div></div>${pmMenuCelula()}</section>`;
}

// ─── Desenho ─────────────────────────────────────────────────────────────────────────────────────
// Redesenha pela tela de sempre (pvRender), devolvendo o foco, o cursor, a rolagem da página e a da moldura.
const PM_FOCO_ATTRS=['data-pm-focus','data-pm-opcao','data-pm-coluna','data-pm-layout-filtro','data-pm-todas','data-pm-nenhuma','data-pm-ltodas','data-pm-lnenhuma','data-pm-lvalor','data-pm-menu','data-pm-pagina','data-pm-pick','data-pm-pick-todos','data-pm-layout-todas','data-pm-layout-nenhuma','data-pm-ordem-original','data-pm-excel','data-pm-atualizar','data-pm-data-limpar','data-pm-data-atalho','data-pm-abrir','data-pm-valor'];
function pmFocoDe(el){
 if(!el||el===document.body||!el.getAttribute||!el.closest?.('#content'))return '';
 const attr=PM_FOCO_ATTRS.find(a=>el.hasAttribute(a));if(!attr)return '';
 const valor=['data-pm-opcao','data-pm-lvalor'].includes(attr)?`[value="${pvSel(el.value)}"]`:attr==='data-pm-abrir'?`[data-pm-id="${pvSel(el.dataset.pmId)}"]`:'';
 return `[${attr}="${pvSel(el.getAttribute(attr))}"]${valor}`;
}
function pmDesenhar(foco){
 if(!pmNaTela())return;
 const a=document.activeElement,seletor=foco||pmFocoDe(a);let pos=null;
 if(!foco&&seletor&&a.dataset?.pmFocus&&a.dataset.pmFocus!=='valor')try{pos=[a.selectionStart,a.selectionEnd];}catch(_){}
 const y=window.scrollY,rolagens=['[data-pm-menu-box="layout"]',...[...pmLayoutAberto].map(k=>`[data-pm-layout-box="${k}"] .p2-layout-values`)].map(s=>[s,document.querySelector(s)?.scrollTop]);
 pmRedesenhando=true;try{pvRender();}finally{pmRedesenhando=false;}
 for(const [s,top] of rolagens){const el=document.querySelector(s);if(el&&top)el.scrollTop=top;}
 if(window.scrollY!==y)try{window.scrollTo(0,y);}catch(_){}
 if(!seletor)return;
 const el=document.querySelector(seletor);if(!el||el.disabled)return;
 if(seletor.includes('data-pm-focus="valor"'))return; // o campo do Valor pega o foco no pmDepois
 el.focus();if(pos&&pos[0]!==null&&pos[0]!==undefined)try{el.setSelectionRange(pos[0],pos[1]);}catch(_){}
}
// Depois de cada desenho (pvAfterRender chama com a subaba Manutenção aberta).
function pmDepois(){
 pmLarguras();
 const frame=document.querySelector('[data-pm-frame]');if(frame&&pmFrameLeft)frame.scrollLeft=pmFrameLeft;
 const box=document.querySelector('[data-pm-menu-box]:not([data-pm-celula-menu])');
 if(box){box.style.transform='';const r=box.getBoundingClientRect(),w=document.documentElement.clientWidth;if(r.width&&w){let dx=0;if(r.right>w-8)dx=w-8-r.right;if(r.left+dx<8)dx=8-r.left;if(dx)box.style.transform=`translateX(${Math.round(dx)}px)`;}}
 pmPorMenuCelula();
 if(pmValor?.focar){const campo=document.querySelector('[data-pm-valor-campo]');if(campo){pmValor.focar=false;campo.focus();try{campo.select();}catch(_){}}}
}
function pmPorMenuCelula(){
 const menu=document.querySelector('[data-pm-celula-menu]');if(!menu)return;
 const [qual,id]=pmMenu.split(':'),botao=document.querySelector(`[data-pm-abrir="${qual}"][data-pm-id="${pvSel(id)}"]`);
 const r=botao?.closest('td')?.getBoundingClientRect(),w=document.documentElement.clientWidth||window.innerWidth||0;
 if(!r)return;
 const largura=menu.getBoundingClientRect().width||256,left=Math.max(8,Math.min(r.left,(w||r.left+largura+8)-largura-8));
 menu.style.top=`${Math.round(r.bottom+4)}px`;menu.style.left=`${Math.round(left)}px`;
 pmMenuEm=pmRolagem();
}
// Onde a página e a lista estavam quando o menu da célula foi posto: rolou de verdade (não a rolagem que o
// redesenho devolve), o menu fecha.
function pmRolagem(){const f=document.querySelector('[data-pm-frame]');return `${window.scrollX||0}|${window.scrollY||0}|${f?.scrollLeft||0}|${f?.scrollTop||0}`;}
// As larguras (M-703 item 3, no começo do arquivo). `lista` = a largura de dentro da moldura.
function pmLarguras(){
 const table=document.querySelector('table[data-pm-grid]');if(!table)return;
 const frame=table.closest('[data-pm-frame]'),vis=pmVisiveis().map(c=>c.key),lista=frame?.clientWidth||0;
 const nomes=[...table.querySelectorAll('td.pm-produto>.pv-linha')].map(e=>e.textContent);
 const produtoMin=vis.includes('produto')?descLargura('pedidos-manutencao',nomes,PM_PRODUTO_MIN):0;
 const fixas=(pmMarca()?PM_PICK:0)+PM_PEDIDO+vis.filter(k=>k in PM_FIXAS).reduce((n,k)=>n+PM_FIXAS[k],0);
 const pct=vis.filter(k=>k in PM_PCT).reduce((n,k)=>n+PM_PCT[k],0);
 const porPct=pct>0&&lista>0&&lista>=(fixas+produtoMin)/(1-pct);
 const larg={};
 for(const k of vis)if(k in PM_PCT)larg[k]=porPct?Math.round(lista*PM_PCT[k]):PM_PX[k];
 const ocupadas=fixas+Object.values(larg).reduce((n,v)=>n+v,0);
 if(vis.includes('produto'))larg.produto=Math.max(produtoMin,lista-ocupadas);
 for(const col of table.querySelectorAll('col[data-pm-col]')){const k=col.dataset.pmCol;if(k in larg)col.style.width=`${larg[k]}px`;}
 table.style.minWidth=`${ocupadas+(larg.produto||0)}px`;table.style.width='100%';
 table.dataset.pmLarguras=porPct?'porcento':'px';
}
window.addEventListener('resize',()=>{if(pmNaTela())pmLarguras();});
document.addEventListener('scroll',e=>{
 const t=e.target;if(t&&t.nodeType===1&&t.matches('[data-pm-frame]'))pmFrameLeft=t.scrollLeft;
 // Rolar a página ou a lista fecha o menu do Técnico/Serviço (rolar dentro dele, não).
 if(/^(tec|serv):/.test(pmMenu)&&pmNaTela()&&!(t&&t.nodeType===1&&t.closest('[data-pm-celula-menu]'))&&pmRolagem()!==pmMenuEm){pmMenu='';pmDesenhar();}
},true);

// ─── Gravar (Técnico, Serviço e Valor) ───────────────────────────────────────────────────────────
// "150", "150,5", "1.250,50" e "150.5" valem; "abc" e "12.34.5", não. Vazio apaga. Em centavos.
function pmValorLido(texto){
 const t=String(texto??'').trim().replace(/^R\$\s*/,'');
 if(!t)return {vazio:true};
 let s;
 if(/^\d{1,3}(\.\d{3})+(,\d{1,2})?$/.test(t))s=t.replace(/\./g,'').replace(',','.');
 else if(/^\d+(,\d{1,2})?$/.test(t))s=t.replace(',','.');
 else if(/^\d+\.\d{1,2}$/.test(t))s=t;
 else return {erro:true};
 const v=Math.round(Number(s)*100)/100;
 return Number.isFinite(v)&&v<=PM_VALOR_MAX?{valor:v}:{erro:true};
}
async function pmGravar(id,campos){
 const i=pm.itens.find(x=>x.id===id);if(!i)return;
 pmGravando.add(id);pmDesenhar();
 try{
  const d=await pmPedir('PATCH',`${PM_ROTA}/${encodeURIComponent(id)}`,campos);
  const agora=pm.itens.find(x=>x.id===id);
  if(agora){if('tecnico' in d)agora.tecnico=d.tecnico;if('servico' in d)agora.servico=d.servico;if('valor' in d)agora.valor=d.valor;}
 }catch(err){message(err?.message||'Não foi possível gravar agora.',true);}
 finally{pmGravando.delete(id);pmDesenhar();}
}
// Fecha o campo do Valor. `como`: 'enter' (grava; inválido fica aberto com o aviso), 'sair' (grava; inválido
// volta ao que era, com o aviso) ou 'esc' (desiste).
function pmValorFechar(como){
 if(!pmValor)return;
 const {id,texto}=pmValor,i=pm.itens.find(x=>x.id===id);
 if(como==='esc'||!i){pmValor=null;pmDesenhar();return;}
 const lido=pmValorLido(texto);
 if(lido.erro){
  if(como==='enter'){pmValor={...pmValor,erro:true,focar:true};message(PM_VALOR_ERRO,true);pmDesenhar();return;}
  pmValor=null;message(PM_VALOR_NAO_GRAVADO,true);pmDesenhar();return;
 }
 pmValor=null;
 const novo=lido.vazio?null:lido.valor,velho=i.valor===null||i.valor===undefined?null:Number(i.valor);
 if(novo===velho){pmDesenhar();return;}
 pmGravar(id,{valor:novo});
}

// ─── Excel ───────────────────────────────────────────────────────────────────────────────────────
// Os marcados ou, sem marcados, a lista filtrada (todas as páginas); Pedido marketplace e as colunas do Layout, na
// ordem da tela. Vazio é célula vazia (sem "—"); Custo e Valor são número (1.234,56 no Excel).
function pmExcel(){
 if(!pmMarca()||pmExcelOcupado)return;
 const filtrados=pmFiltrados(),linhas=pmPicks.size?filtrados.filter(i=>pmPicks.has(i.id)).concat(pm.itens.filter(i=>pmPicks.has(i.id)&&!filtrados.includes(i))):filtrados;
 if(!linhas.length){message('Nada para baixar: nenhum pedido com estes filtros.',true);return;}
 const cols=pmVisiveis(),num=v=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?null:Number(v);
 const valor=(k,i)=>k==='custo'?num(i.custo):k==='valor'?num(i.valor):k==='finalizado'?pmDia(i.finalizado)||null:(k==='produto'?i.produto:k==='codigo'?i.codigo:k==='tecnico'?i.tecnico:i.servico)||null;
 const cabeca=['Pedido marketplace',...cols.map(c=>c.label)];
 const corpo=linhas.map(i=>[i.pedido_marketplace||null,...cols.map(c=>valor(c.key,i))]);
 const larguras={produto:60,codigo:14,custo:12,tecnico:18,servico:20,valor:12,finalizado:12};
 pmExcelOcupado=true;
 try{
  xlsxDownload(`manutencao-${localDay()}.xlsx`,xlsxWorkbook('Manutenção',cabeca,corpo,{widths:[22,...cols.map(c=>larguras[c.key])],money:cabeca.flatMap((t,n)=>n&&PM_DIREITA.has(cols[n-1].key)?[n]:[]),left:[0,...cols.flatMap((c,n)=>['produto','tecnico','servico'].includes(c.key)?[n+1]:[])]}));
 }finally{pmExcelOcupado=false;}
}

// ─── Cliques, caixinhas, campos e teclado ────────────────────────────────────────────────────────
function pmMudouFiltro(){pmOffset=0;pmDesenhar();}
document.addEventListener('click',e=>{
 if(!pmNaTela())return;
 const t=e.target;
 // Clique fora fecha o menu aberto (da barra ou de uma célula): o clique segue para onde foi e, se não fizer mais
 // nada, a tela é desenhada sem o menu no fim.
 const fechou=!!pmMenu&&!t.closest('[data-pm-menu-wrap],[data-pm-celula-menu],[data-pm-abrir]');
 if(fechou)pmMenu='';
 const menu=t.closest('[data-pm-menu]');
 if(menu){const k=menu.dataset.pmMenu;if(pmMenu===k)pmMenu='';else{pmMenu=k;if(k==='layout')pmLayoutAberto=new Set();if(k==='conta')pmContaBusca='';}pmDesenhar();return;}
 const abrir=t.closest('[data-pm-abrir]');
 if(abrir&&pmEdita()){const k=`${abrir.dataset.pmAbrir}:${abrir.dataset.pmId}`;pmMenu=pmMenu===k?'':k;pmValor=null;pmDesenhar();return;}
 const valor=t.closest('[data-pm-valor]');
 if(valor&&pmEdita()){const i=pm.itens.find(x=>x.id===valor.dataset.pmValor);if(!i)return;pmMenu='';pmValor={id:i.id,texto:i.valor===null||i.valor===undefined?'':pvMoney(i.valor),erro:false,focar:true};pmDesenhar();return;}
 const todas=t.closest('[data-pm-todas]'),nenhuma=t.closest('[data-pm-nenhuma]');
 if(todas||nenhuma){const k=(todas||nenhuma).dataset[todas?'pmTodas':'pmNenhuma'],alvo=k==='plataforma'?pmPlat:pmContas;alvo.clear();if(todas)pmOpcoesBarra(k).forEach(([v])=>alvo.add(v));pmMudouFiltro();return;}
 if(t.closest('[data-pm-data-limpar]')){pmDataDe='';pmDataAte='';pmDataAtalho='';pmMudouFiltro();return;}
 const lfiltro=t.closest('[data-pm-layout-filtro]');
 if(lfiltro){const k=lfiltro.dataset.pmLayoutFiltro;if(pmLayoutAberto.has(k))pmLayoutAberto.delete(k);else pmLayoutAberto.add(k);pmDesenhar(`[data-pm-layout-filtro="${k}"]`);return;}
 const ltodas=t.closest('[data-pm-ltodas]'),lnenhuma=t.closest('[data-pm-lnenhuma]');
 if(ltodas||lnenhuma){const k=(ltodas||lnenhuma).dataset[ltodas?'pmLtodas':'pmLnenhuma'];for(const o of pmOpcoesVisiveis(k)){if(ltodas)pmOff[k].delete(o.v);else pmOff[k].add(o.v);}pmMudouFiltro();return;}
 if(t.closest('[data-pm-layout-todas]')){pmColunaMarca(pmColunas.map(c=>c.key),true);pmDesenhar('[data-pm-layout-todas]');return;}
 if(t.closest('[data-pm-layout-nenhuma]')){pmColunaMarca(pmColunas.map(c=>c.key),false);pmDesenhar('[data-pm-layout-nenhuma]');return;}
 const pagina=t.closest('[data-pm-pagina]');
 if(pagina&&!pagina.disabled){pmOffset=Math.max(0,pmOffset+Number(pagina.dataset.pmPagina)*PM_PAGE);pmDesenhar();return;}
 if(t.closest('[data-pm-picks-limpar]')){pmPicks.clear();pmDesenhar();return;}
 if(t.closest('[data-pm-excel]')){pmExcel();return;}
 if(t.closest('[data-pm-atualizar]')){pmMenu='';pmValor=null;pmCarregar(true);pmDesenhar();return;}
 if(fechou)pmDesenhar();
});
document.addEventListener('change',e=>{
 if(!pmNaTela())return;
 const t=e.target;
 const escolha=t.closest?.('[data-pm-escolha]');
 if(escolha){
  // Escolha única: marcar um grava ele; desmarcar o marcado deixa "—". Fecha ao escolher.
  const id=pmMenu.split(':')[1],campo=escolha.dataset.pmEscolha==='tec'?'tecnico':'servico';
  pmMenu='';if(id)pmGravar(id,{[campo]:escolha.checked?escolha.value:null});else pmDesenhar();return;
 }
 if(t.matches?.('[data-pm-opcao]')){const alvo=t.dataset.pmOpcao==='plataforma'?pmPlat:pmContas;if(t.checked)alvo.add(t.value);else alvo.delete(t.value);pmMudouFiltro();return;}
 if(t.matches?.('[data-pm-lvalor]')){const k=t.dataset.pmLvalor;if(t.checked)pmOff[k].delete(t.value);else pmOff[k].add(t.value);pmMudouFiltro();return;}
 if(t.matches?.('[data-pm-coluna]')){pmColunaMarca([t.dataset.pmColuna],t.checked);pmDesenhar();return;}
 if(t.matches?.('[data-pm-data-atalho]')){pmDataAtalho=t.checked?t.dataset.pmDataAtalho:'';if(pmDataAtalho)pmDataAtalhoRefaz();else{pmDataDe='';pmDataAte='';}pmMudouFiltro();return;}
 if(t.matches?.('[data-pm-data]')){if(t.dataset.pmData==='de')pmDataDe=t.value;else pmDataAte=t.value;pmDataAtalho='';pmMudouFiltro();return;}
 if(t.matches?.('[data-pm-pick]')){if(t.checked)pmPicks.add(t.dataset.pmPick);else pmPicks.delete(t.dataset.pmPick);pmDesenhar();return;}
 if(t.matches?.('[data-pm-pick-todos]')){const pagina=pmFiltrados().slice(pmOffset,pmOffset+PM_PAGE);for(const i of pagina){if(t.checked)pmPicks.add(i.id);else pmPicks.delete(i.id);}pmDesenhar();}
});
document.addEventListener('input',e=>{
 if(!pmNaTela())return;
 const t=e.target;
 if(t.matches?.('[data-pm-contas-q]')){pmContaBusca=t.value;pmDesenhar();return;}
 if(t.matches?.('[data-pm-busca]')){pmBusca[t.dataset.pmBusca]=t.value;pmDesenhar();return;}
 if(t.matches?.('[data-pm-valor-campo]')&&pmValor){pmValor.texto=t.value;}
});
document.addEventListener('keydown',e=>{
 if(!pmNaTela())return;
 const campo=e.target.closest?.('[data-pm-valor-campo]');
 if(campo&&pmValor){
  if(e.key==='Enter'){e.preventDefault();pmValor.texto=campo.value;pmValorFechar('enter');}
  else if(e.key==='Escape'){e.preventDefault();e.stopPropagation();pmValorFechar('esc');}
  return;
 }
 if(e.key==='Escape'&&pmMenu){
  const era=pmMenu;pmMenu='';
  const volta=/^(tec|serv):/.test(era)?`[data-pm-abrir="${era.split(':')[0]}"][data-pm-id="${pvSel(era.split(':')[1])}"]`:`[data-pm-menu="${era}"]`;
  pmDesenhar(volta);return;
 }
 if(e.key==='Enter'&&e.target.matches?.('[data-pm-menu-box] input'))e.preventDefault();
});
// Sair do campo do Valor grava (o redesenho que tira o campo da tela não conta: pmValor já é outro).
document.addEventListener('focusout',e=>{
 const campo=e.target?.closest?.('[data-pm-valor-campo]');
 if(pmRedesenhando||!campo||!pmValor||pmValor.id!==campo.dataset.pmValorCampo||!campo.isConnected||!pmNaTela())return;
 pmValor.texto=campo.value;pmValorFechar('sair');
});
