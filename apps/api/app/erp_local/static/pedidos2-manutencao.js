'use strict';
// ─── Pedidos › subaba Manutenção (M-694 + M-703, 10/12/2026) ─────────────────────────────────────
// Prévia 130, Parte B, aprovada pelo dono em 09/12/2026, com a correção M-703 do mesmo dia ("Na manutenção
// você coloca um produto por linha"). Uma linha por lançamento da Devolução com condição Manutenção, com o
// técnico ou já de volta, sem o corte de 180 dias da subaba Pedidos. A lista vem inteira do DaVinci
// (GET /api/pedidos-venda/manutencao, routers/pedido_manutencao.py: ~60 lançamentos em 09/12): aqui ficam os
// filtros, a ordem (data da venda ↓), as páginas de 50 e o Excel (xlsx.js, montado no navegador).
// Técnico e Serviço gravam na peça (PATCH: o Pedidos inteiro e, desde 18/12/2026, a caixinha Editar da linha
// Manutenção dos grupos). M-838 (13/12/2026): o Serviço é de VÁRIOS, de
// todo o cadastro Serviços (Cadastros › Pedidos), cada um com o valor (até o máximo do cadastro); o Valor é a soma,
// não é digitado; gravar serviço não cria mais linha em Reembolsos. No modo consulta (a linha Manutenção dos grupos,
// pedidos_manutencao, M-1015; antes, o erp_pedidos) a lista é só leitura:
// sem caixinha, sem Excel, sem menu e sem campo. 18/12/2026: com a caixinha Editar da linha, o menu, os campos e o
// Finalizar abrem também na consulta (pmEdita); a caixinha e o Excel, não. O Finalizar (o botão na coluna Finalizado e a janela) é a M-695,
// na seção "Finalizar" no fim deste arquivo. Os cadastros de Técnico e Serviço (P-683) ainda não existem: os menus
// mostram o nome escrito no lançamento e o aviso de cadastro vazio (o DaVinci manda as listas, hoje vazias).
// Esta subaba não usa o estado do Pedidos (pvMenu, pvPicks, pvOff…): os atributos dela são data-pm-*.
const PM_ROTA='/api/pedidos-venda/manutencao';
const PM_PAGE=50,PM_VALOR_MAX=99999999.99;
const PM_VAZIO='Nenhum pedido em Manutenção com estes filtros.';
const PM_VALOR_ERRO='Digite só o número, por exemplo 150,00.';
const PM_TEC_VAZIO='Nenhum técnico cadastrado ainda. A lista vem do cadastro de técnicos.';
const PM_SERV_VAZIO='Nenhum serviço cadastrado ainda. A lista vem de Cadastros › Pedidos › Serviços.';
const pmForaDoCadastro=(nome,de)=>`"${nome}" está escrito na peça e ainda não está no cadastro de ${de}.`;
// M-838: o teto do serviço, a mesma frase do DaVinci ("Limpeza: máximo R$ 40,00").
const pmMaximoTexto=(nome,max)=>`${nome}: máximo R$ ${pvMoney(max)}`;
// M-838: os textos do Finalizar (a seção no fim do arquivo).
const PM_FIN_DICA='Escolher a condição (Novo, Salvado ou Sucata) e dar entrada no armazém escolhido';
const PM_FIN_TENTAR_DICA='A criação do z ou a entrada no estoque não terminou: abra o Finalizar e use Tentar de novo';
const PM_FIN_TITULO='Finalizar manutenção',PM_FIN_ARMAZEM='Escolha o armazém.',PM_FIN_CONDICAO='Escolha a condição.';
const PM_FIN_MSG='Finalizado.';
// A prévia sem a leitura do Estoque (estoque_lido=false): erro temporário; nada grava (o DaVinci recusa com 503
// estoque_fora), a janela oferece o Tentar de novo.
const PM_FIN_ESTOQUE_FORA='Não foi possível ler o Estoque agora: tente de novo em instantes.';
// As colunas do Layout (a caixinha e o Pedido marketplace ficam paradas, fora dele), na ordem da prévia.
// M-784 (11/12/2026): a coluna "Produto" passou a "Descrição" (a chave segue 'produto': o Layout salvo abre igual) e
// mostra a Descrição do produto no cadastro do Estoque, que o servidor acha pelo número do código (sem cadastro, o
// texto escrito na Devolução).
const PM_SERV_TRAVADO='Peça já finalizada: os serviços não mudam mais.';
// M-862 (14/12/2026): a coluna Data, logo depois do Pedido marketplace, é quando a peça ENTROU em Manutenção (dd/mm/aaaa
// hh:mm, horário de São Paulo); o filtro Data da barra e a ordem da lista seguem pelo dia da venda.
const pmColunas=[['entrada','Data'],['produto','Descrição'],['codigo','Código'],['custo','Custo'],['tecnico','Técnico'],['servico','Serviço'],['valor','Valor'],['finalizado','Finalizado'],['financeiro','Financeiro']].map(([key,label])=>({key,label}));
// M-866 (14/12/2026): a coluna Financeiro (a última) e o botão Financeiro são só do administrador (pode_financeiro no
// alto da resposta); para os outros e no modo consulta, nem o Layout nem o Excel têm a coluna.
const pmColunasAgora=()=>pmFinanceiro()?pmColunas:pmColunas.filter(c=>c.key!=='financeiro');
const PM_FINANCEIRO_DICA='Marque as peças finalizadas na coluna Financeiro';
const PM_FINANCEIRO_ESPERA='Só peça finalizada: o serviço ainda não foi feito';
const PM_DIREITA=new Set(['custo','valor']);
const PM_FILTRAVEIS=['produto','codigo','tecnico','servico','finalizado'];
// M-703 item 3 (troca o item 9 da M-694): caixinha 34; Pedido marketplace 214; Código 120; Custo e Valor 96
// (a .pv-col-total da Pedidos); Data 128 (M-862); Finalizado 88; Financeiro 96 (M-866, só administrador); Técnico 104 e Serviço 112, ou 11% e 12% da lista quando, com eles
// assim, o Produto ainda cabe com o maior nome: lista ≥ (fixas + maior nome) / 0,77 (≈ 1.510px com a Data). O
// Produto leva o resto, nunca menos que o maior nome (descLargura, a medida da coluna Produtos da Pedidos; mín.
// 130). Não cabe (1366 com o menu: lista 1.034px, tabela 1.376px): a tabela rola para o lado, sem espremer nem
// quebrar o nome. Refeitas ao mudar o tamanho da janela (pmLarguras no resize).
const PM_PICK=34,PM_PEDIDO=214,PM_PRODUTO_MIN=130;
const PM_FIXAS={entrada:128,codigo:120,custo:96,valor:96,finalizado:88,financeiro:96},PM_PX={tecnico:104,servico:112},PM_PCT={tecnico:.11,servico:.12};
const PM_COL={entrada:'pm-col-entrada',produto:'pm-col-produto',codigo:'pm-col-codigo',custo:'pv-col-total',tecnico:'pm-col-tecnico',servico:'pm-col-servico',valor:'pv-col-total',finalizado:'pm-col-finalizado',financeiro:'pm-col-financeiro'};

// ─── Estado ──────────────────────────────────────────────────────────────────────────────────────
let pm={estado:'',itens:[],tecnicos:[],servicos:[],estoqueLido:true,podeEditar:false,podeFinanceiro:false,erro:'',seq:0};
let pmMenu='',pmContaBusca='',pmOffset=0,pmFrameLeft=0;
let pmPlat=new Set(),pmContas=new Set(),pmDataDe='',pmDataAte='',pmDataAtalho='';
let pmOff=Object.fromEntries(PM_FILTRAVEIS.map(k=>[k,new Set()])),pmBusca={produto:'',codigo:''},pmLayoutAberto=new Set();
// As peças marcadas na coluna Financeiro: à parte da caixinha da esquerda (a do Excel).
let pmFinanceiroPicks=new Set();
let pmPicks=new Set(),pmGravando=new Set(),pmServ=null,pmExcelOcupado=false,pmRedesenhando=false,pmMenuEm=null;
const pmNaTela=()=>pvNaTela()&&pvSubaba==='manutencao';
const pmMarca=()=>!pvConsulta();
// 18/12/2026 (Eduardo: "O usuário thatcher não tem acesso para poder finalizar o produto"): grava quem o DaVinci diz
// (pode_editar: o Pedidos inteiro ou a caixinha Editar da linha Manutenção dos grupos); no modo consulta, só com a
// caixinha Editar no /me (nivel.js deixa sair o PATCH e o Finalizar). A caixinha da esquerda, o Excel e o Financeiro
// seguem fora da consulta.
const pmEdita=()=>pm.podeEditar&&(!pvConsulta()||erpPessoa?.manutencaoEdita===true);
const pmFinanceiro=()=>!pvConsulta()&&pm.podeFinanceiro;
const pmDia=iso=>{const m=/^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso||''));return m?`${m[3]}/${m[2]}/${m[1]}`:'';};

// ─── Layout: colunas à vista e a ordem (chave própria, não a da subaba Pedidos) ─────────────────
const PM_COLUNAS_KEY='erp.pedidos2.manutencao.colunas';
const PM_ORDEM={attr:'data-pm-ordem',colunas:['erp.pedidos2.manutencao.colunas_ordem',pmColunasAgora],desenhar:()=>pmDesenhar()};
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
function pmEntrar(){pm={...pm,estado:''};pmMenu='';pmServ=null;}
function pmCarregar(forcar=false){
 if(!forcar&&pm.estado)return;
 const seq=pm.seq+1;pm={...pm,estado:'lendo',erro:'',seq};
 pmPedir('GET',PM_ROTA).then(d=>{
  if(seq!==pm.seq)return;
  pm={...pm,estado:'ok',itens:Array.isArray(d.itens)?d.itens:[],tecnicos:Array.isArray(d.tecnicos)?d.tecnicos:[],servicos:Array.isArray(d.servicos)?d.servicos:[],estoqueLido:d.estoque_lido!==false,podeEditar:d.pode_editar===true,podeFinanceiro:d.pode_financeiro===true};
  pmAplicarFeitos();
  const ids=new Set(pm.itens.map(i=>i.id));pmPicks=new Set([...pmPicks].filter(id=>ids.has(id)));
  // A peça que não pode mais (lançada por outra pessoa, reaberta, apagada) sai da marca do Financeiro.
  const podem=new Set(pmFinanceiro()?pm.itens.filter(i=>i.pode_financeiro===true).map(i=>i.id):[]);pmFinanceiroPicks=new Set([...pmFinanceiroPicks].filter(id=>podem.has(id)));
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
 // Serviço (M-838): os da célula como estão (vários por vírgula), não os nomes soltos do cadastro.
 // Técnico, Serviço e Finalizado: "—" sempre primeiro; Finalizado, as datas da mais nova para a mais velha.
 if(['tecnico','servico','finalizado'].includes(key))vals.add('');
 const ordem=key==='finalizado'?(a,b)=>(a?1:0)-(b?1:0)||b.localeCompare(a):(a,b)=>(a?1:0)-(b?1:0)||pvAZ(a,b);
 // Código: o do DaVinci, sempre sem a tag de envio (dg023, dg023+a004), sem nota de armazém.
 return [...vals].sort(ordem).map(v=>({v,texto:v?(key==='finalizado'?pmDia(v):v):pvDash,nota:''}));
}
const pmFiltroLigado=key=>pmOff[key].size>0;
const pmLayoutCheio=()=>PM_FILTRAVEIS.some(pmFiltroLigado)||pmColunasAgora().some(c=>!pmEscolhida(c.key));
// Produto e Código: a busca (nome ou código sem a tag de envio) só escolhe quais caixinhas aparecem.
function pmOpcoesVisiveis(key){
 const todas=pmOpcoesLayout(key),q=PM_FILTRAVEIS.includes(key)&&key in pmBusca?pvNorm(pmBusca[key].trim()):'';
 if(!q)return todas;
 return todas.filter(o=>pvNorm(`${o.texto} ${o.nota} ${key==='produto'?pm.itens.filter(i=>(i.produto||'')===o.v).map(i=>i.codigo||'').join(' '):''}`).includes(q));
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
// O botão Financeiro (M-866), logo depois do Atualizar: desligado sem marca; com marcas, "Financeiro (3)" em destaque.
function pmFinanceiroBotao(){
 if(!pmFinanceiro())return '';
 const n=pmFinanceiroPicks.size;
 return `<button type="button" class="catalog-bar-button${n?' is-filtered':''}" data-pm-financeiro ${n?'':'disabled'} title="${n?'Lançar uma conta a pagar com as peças marcadas':PM_FINANCEIRO_DICA}">${n?`Financeiro (${qty(n)})`:'Financeiro'}</button>`;
}
function pmBarra(){
 const excel=pmMarca()?`<button type="button" class="catalog-bar-button" data-pm-excel ${pmExcelOcupado?'disabled':''} title="Baixar os marcados ou, sem marcados, a lista filtrada, nas colunas do Layout">${catalogBarIcons.download}Excel</button>`:'';
 return `<div id="pm-bar" class="catalog-bar pv-bar pm-bar" role="search" data-pm-bar>${pmFiltroBarra('plataforma')}${pmFiltroBarra('conta')}${pmDataMenu()}${pmLayoutMenu()}${excel}<button type="button" class="catalog-bar-button catalog-bar-primary" data-pm-atualizar title="Ler de novo a Manutenção">${catalogBarIcons.refresh}Atualizar</button>${pmFinanceiroBotao()}<div class="catalog-bar-end"><span class="catalog-bar-count" data-pm-contagem>${pmContagem()}</span></div></div>`;
}

// ─── Tabela ──────────────────────────────────────────────────────────────────────────────────────
// Técnico e Serviço: o nome inteiro em até 2 linhas na célula (M-703 item 5; o Serviço, os nomes por vírgula, M-838);
// clique abre o menu (pmMenuCelula).
function pmNomeCelula(k,i){
 const nome=k==='tecnico'?i.tecnico:i.servico,texto=`<span class="pm-nome-texto">${esc(nome||pvDash)}</span>`;
 if(!pmEdita())return `<td class="pm-nome"${pvTip(nome)}>${texto}</td>`;
 // M-838: a peça já finalizada (servicos_travados do servidor) não muda os serviços: o chamado já cobra por eles.
 if(k==='servico'&&i.servicos_travados===true)return `<td class="pm-nome"${pvTip(`${nome||pvDash}\n${PM_SERV_TRAVADO}`)}>${texto}</td>`;
 const qual=k==='tecnico'?'tec':'serv',aberto=pmMenu===`${qual}:${i.id}`;
 return `<td class="pm-nome"><button type="button" class="pm-celula" data-pm-abrir="${qual}" data-pm-id="${esc(i.id)}" aria-haspopup="true" aria-expanded="${aberto}" title="${k==='tecnico'?'Escolher o técnico':'Escolher os serviços e o valor de cada um'}">${texto}</button></td>`;
}
// Valor (M-838): a SOMA dos serviços da peça (o custo_manutencao), não é digitado; a dica mostra cada serviço com o
// valor e o máximo do cadastro ("Limpeza: R$ 30,00 · máx. R$ 40,00").
function pmServicosDica(i){
 return (Array.isArray(i.servicos)?i.servicos:[]).filter(x=>x&&x.nome).map(x=>`${x.nome}: R$ ${pvMoney(x.valor)}${x.maximo===null||x.maximo===undefined?'':` · máx. R$ ${pvMoney(x.maximo)}`}`).join('\n');
}
function pmValorCelula(i){return `<td class="pv-right pm-valor"${pvTip(pmServicosDica(i))}>${pvMoney(i.valor)}</td>`;}
// Finalizado (M-695): a data em que a peça voltou (M-862: só dd/mm na célula, "09/12"; a dica diz a data inteira: o resumo, "Resolvido em 09/12/2026. dg010 voltou Novo ao
// armazém pi"); pendente, o botão "Finalizar" de 24px (só quem grava, e só com pode_finalizar do DaVinci: não com
// a entrada em conferência); sem ele, "—". Finalizado aqui com a entrada ainda pendente (Resolvido e data só no fim):
// "—" com a dica do DaVinci ("Finalizado em 10/12/2026. A entrada no estoque está sendo conferida.").
function pmFinalizadoCelula(i){
 // M-838: o z ou a entrada não terminou: o botão abre a janela com o Tentar de novo.
 if(pmEdita()&&i.tentar_de_novo===true)return `<td class="pm-finalizado is-botao"${pvTip(i.finalizado_resumo)}><button type="button" class="pm-fin-botao" data-pm-finalizar="${esc(i.id)}" title="${esc(PM_FIN_TENTAR_DICA)}">Finalizar</button></td>`;
 if(i.finalizado)return `<td class="pm-finalizado"${pvTip(i.finalizado_resumo||`Finalizado em ${pmDia(i.finalizado)}`)}>${esc(pmDia(i.finalizado).slice(0,5))}</td>`;
 if(pmEdita()&&i.pode_finalizar===true)return `<td class="pm-finalizado is-botao"><button type="button" class="pm-fin-botao" data-pm-finalizar="${esc(i.id)}" title="${esc(PM_FIN_DICA)}">Finalizar</button></td>`;
 return `<td class="pm-finalizado"${pvTip(i.finalizado_resumo)}>${pvDash}</td>`;
}
// Financeiro (M-866): finalizada, a caixinha; não finalizada, a caixinha desligada com a dica; lançada, só o dia.
function pmFinanceiroCelula(i){
 const q=pvQuando(i.financeiro_lancado_em);
 if(q)return `<td class="pm-financeiro"${pvTip(`Lançada na Contas a pagar em ${q.dia}/${q.ano}`)}>${esc(q.dia)}</td>`;
 const pode=i.pode_financeiro===true;
 return `<td class="pm-financeiro"${pode?'':pvTip(PM_FINANCEIRO_ESPERA)}><input type="checkbox" data-pm-financeiro-pick="${esc(i.id)}" ${pode?'':'disabled'} ${pode&&pmFinanceiroPicks.has(i.id)?'checked':''} aria-label="Marcar a peça do pedido ${esc(i.pedido_marketplace||i.pedido_bling||'')} para o Financeiro"></td>`;
}
function pmCelula(k,i){
 if(k==='entrada')return `<td class="pm-entrada">${esc(pvDiaAnoHora(i.entrada)||pvDash)}</td>`;
 // Produto (M-703 item 1): um produto por linha, numa linha só, sem quebrar e sem "…" (como os Produtos da Pedidos).
 if(k==='produto')return `<td class="pm-produto desc-inteira"><span class="pv-linha">${esc(i.produto||pvDash)}</span></td>`;
 // Código: sempre sem a tag de envio (o DaVinci manda assim: dg053, dg023+a004), sem dica de armazém.
 if(k==='codigo')return `<td class="pm-codigo"><span class="pv-mono">${esc(i.codigo||pvDash)}</span></td>`;
 if(k==='custo')return `<td class="pv-right pm-custo"${pvTip(i.custo_dica)}>${pvMoney(i.custo)}</td>`;
 if(k==='tecnico'||k==='servico')return pmNomeCelula(k,i);
 if(k==='valor')return pmValorCelula(i);
 if(k==='financeiro')return pmFinanceiroCelula(i);
 return pmFinalizadoCelula(i);
}
// M-1048 (Prévia 185): o símbolo da plataforma antes do nº (a subaba não tem a coluna Plataforma); a peça do Estoque, sem.
const pmMarcaPlat=i=>!i.do_estoque&&i.plataforma_codigo?pvPlataformaMarca({channel:i.plataforma_codigo,plataforma:i.plataforma||''}):'';
// O nº do pedido na plataforma; sem ele, o nº que o pedido já tem (sem "No sistema"). A .pv-num segue filha direta da
// .pv-pedido (pvAlinharCopiar mede assim).
function pmLinha(i){
 const numero=i.do_estoque?'':(i.pedido_marketplace||i.pedido_bling||'');
 const pick=pmMarca()?`<td class="pv-pick"><input type="checkbox" data-pm-pick="${esc(i.id)}" ${pmPicks.has(i.id)?'checked':''} aria-label="Marcar o pedido ${esc(numero||i.pedido_bling||'')}"></td>`:'';
 const copia=numero?`<button type="button" class="pv-copiar" data-copy="${esc(numero)}" title="Copiar o número do pedido" aria-label="Copiar o número do pedido ${esc(numero)}">${icon('copy')}</button>`:'';
 const pedido=`<td class="pv-numero"><span class="pv-pedido">${pmMarcaPlat(i)}<span class="pv-num pv-mono"${pvTip(i.do_estoque?`Saiu do estoque, sem pedido${i.defeito?` · ${i.defeito}`:''}`:'')}>${esc(i.do_estoque?'Estoque':numero||pvDash)}</span>${copia}</span></td>`;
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
// O menu do Técnico (caixinhas de escolha única, 256px) ou do Serviço (M-838: vários, cada um com o valor) de uma
// linha. Fica fora da tabela (a célula corta o que passa dela) e é posto embaixo da célula no pmDepois; fecha ao
// clicar fora, no Esc e ao rolar (o Técnico também ao escolher; o Serviço no Gravar e no Cancelar). O nome escrito
// na peça que não está no cadastro vem marcado no alto, com a nota.
function pmMenuCelula(){
 const m=/^(tec|serv):(.+)$/.exec(pmMenu);if(!m||!pmEdita())return '';
 const [,qual,id]=m,i=pm.itens.find(x=>x.id===id);if(!i)return '';
 if(qual==='serv')return pmMenuServico(i);
 const atual=i.tecnico||'';
 const nomes=[...new Set(pm.tecnicos.map(String).filter(Boolean))].sort(pvAZ);
 const caixa=nome=>`<label><input type="checkbox" data-pm-escolha="tec" value="${esc(nome)}" ${nome===atual?'checked':''}>${esc(nome)}</label>`;
 const fora=atual&&!nomes.includes(atual)?`<div class="catalog-bar-options pm-menu-fora">${caixa(atual)}</div><p class="catalog-bar-note pm-menu-nota">${esc(pmForaDoCadastro(atual,'técnicos'))}</p>`:'';
 const lista=nomes.length?`<div class="catalog-bar-options">${nomes.map(caixa).join('')}</div>`:`<p class="catalog-bar-note pm-menu-vazio">${esc(PM_TEC_VAZIO)}</p>`;
 const titulo=`Técnico do pedido ${i.pedido_marketplace||i.pedido_bling||''}`.trim();
 return `<div class="catalog-bar-menu lst-menu pv-menu pm-menu-celula" data-pm-menu-box="tec" data-pm-celula-menu="${esc(id)}" role="group" aria-label="${esc(titulo)}">${fora}${lista}</div>`;
}
// Serviço (M-838): TODOS os serviços do cadastro (sem o filtro por centro de custo), A–Z, vários. Marcado, o serviço
// ganha o campo do valor ("0,00") e o máximo ao lado ("máx. 40,00"). Gravar manda a lista inteira (nada marcado =
// sem serviço); o valor tem de ser maior que zero e até o máximo ("Limpeza: máximo R$ 40,00", a mesma recusa do
// DaVinci). O que foi digitado fica em pmServ até gravar, cancelar ou fechar.
const pmServMaximo=nome=>{const s=pm.servicos.find(x=>String(x?.nome??'')===nome),v=s?.valor_maximo;return v===null||v===undefined||!Number.isFinite(Number(v))?null:Number(v);};
function pmServAbrir(i){
 const marcados=new Map();
 for(const x of (Array.isArray(i.servicos)?i.servicos:[]))if(x&&x.nome)marcados.set(String(x.nome),x.valor===null||x.valor===undefined?'':pvMoney(x.valor));
 pmServ={id:i.id,marcados,erro:''};
}
function pmMenuServico(i){
 if(!pmServ||pmServ.id!==i.id)pmServAbrir(i);
 const s=pmServ,gravando=pmGravando.has(i.id);
 const nomes=[...new Set(pm.servicos.map(x=>String(x?.nome??'')).filter(Boolean))].sort(pvAZ);
 const fora=[...s.marcados.keys()].filter(n=>!nomes.includes(n));
 const linha=nome=>{
  const on=s.marcados.has(nome),max=pmServMaximo(nome);
  const campo=on?`<input class="pm-serv-valor" data-pm-serv-valor="${esc(nome)}" inputmode="decimal" placeholder="0,00" value="${esc(s.marcados.get(nome)||'')}" maxlength="20" autocomplete="off" aria-label="Valor de ${esc(nome)}" ${gravando?'disabled':''}>`:'';
  return `<div class="pm-serv-linha"><label><input type="checkbox" data-pm-serv-marca="${esc(nome)}" ${on?'checked':''} ${gravando?'disabled':''}><span class="pm-serv-nome">${esc(nome)}</span></label>${campo}${max===null?'':`<small class="pm-serv-max">máx. ${esc(pvMoney(max))}</small>`}</div>`;
 };
 const notaFora=fora.length?`<p class="catalog-bar-note pm-menu-nota">${esc(fora.map(n=>pmForaDoCadastro(n,'serviços')).join(' '))}</p>`:'';
 const blocoFora=fora.length?`<div class="catalog-bar-options pm-menu-fora">${fora.map(linha).join('')}</div>${notaFora}`:'';
 const lista=nomes.length?`<div class="catalog-bar-options pm-serv-lista">${nomes.map(linha).join('')}</div>`:`<p class="catalog-bar-note pm-menu-vazio">${esc(PM_SERV_VAZIO)}</p>`;
 const erro=s.erro?`<p class="pm-serv-erro" role="alert" data-pm-serv-erro>${esc(s.erro)}</p>`:'';
 const botoes=`<div class="pm-serv-botoes"><button type="button" class="secondary" data-pm-serv-cancelar ${gravando?'disabled':''}>Cancelar</button><button type="button" data-pm-serv-gravar ${gravando?'disabled':''}>${gravando?'Gravando…':'Gravar'}</button></div>`;
 const titulo=`Serviços do pedido ${i.pedido_marketplace||i.pedido_bling||''}`.trim();
 return `<div class="catalog-bar-menu lst-menu pv-menu pm-menu-celula pm-menu-serv" data-pm-menu-box="serv" data-pm-celula-menu="${esc(i.id)}" role="group" aria-label="${esc(titulo)}">${blocoFora}${lista}${erro}${botoes}</div>`;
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
const PM_FOCO_ATTRS=['data-pm-focus','data-pm-opcao','data-pm-coluna','data-pm-layout-filtro','data-pm-todas','data-pm-nenhuma','data-pm-ltodas','data-pm-lnenhuma','data-pm-lvalor','data-pm-menu','data-pm-pagina','data-pm-pick','data-pm-pick-todos','data-pm-layout-todas','data-pm-layout-nenhuma','data-pm-ordem-original','data-pm-excel','data-pm-atualizar','data-pm-data-limpar','data-pm-data-atalho','data-pm-abrir','data-pm-serv-marca','data-pm-serv-valor','data-pm-serv-gravar','data-pm-finalizar','data-pm-financeiro-pick','data-pm-financeiro'];
function pmFocoDe(el){
 if(!el||el===document.body||!el.getAttribute||!el.closest?.('#content'))return '';
 const attr=PM_FOCO_ATTRS.find(a=>el.hasAttribute(a));if(!attr)return '';
 const valor=['data-pm-opcao','data-pm-lvalor'].includes(attr)?`[value="${pvSel(el.value)}"]`:attr==='data-pm-abrir'?`[data-pm-id="${pvSel(el.dataset.pmId)}"]`:'';
 return `[${attr}="${pvSel(el.getAttribute(attr))}"]${valor}`;
}
function pmDesenhar(foco){
 if(!pmNaTela())return;
 const a=document.activeElement,seletor=foco||pmFocoDe(a);let pos=null;
 if(!foco&&seletor&&(a.dataset?.pmFocus||a.dataset?.pmServValor!==undefined))try{pos=[a.selectionStart,a.selectionEnd];}catch(_){}
 const y=window.scrollY,rolagens=['[data-pm-menu-box="layout"]',...[...pmLayoutAberto].map(k=>`[data-pm-layout-box="${k}"] .p2-layout-values`)].map(s=>[s,document.querySelector(s)?.scrollTop]);
 pmRedesenhando=true;try{pvRender();}finally{pmRedesenhando=false;}
 for(const [s,top] of rolagens){const el=document.querySelector(s);if(el&&top)el.scrollTop=top;}
 if(window.scrollY!==y)try{window.scrollTo(0,y);}catch(_){}
 if(!seletor)return;
 const el=document.querySelector(seletor);if(!el||el.disabled)return;
 el.focus();if(pos&&pos[0]!==null&&pos[0]!==undefined)try{el.setSelectionRange(pos[0],pos[1]);}catch(_){}
}
// Depois de cada desenho (pvAfterRender chama com a subaba Manutenção aberta).
function pmDepois(){
 pmLarguras();
 const frame=document.querySelector('[data-pm-frame]');if(frame&&pmFrameLeft)frame.scrollLeft=pmFrameLeft;
 const box=document.querySelector('[data-pm-menu-box]:not([data-pm-celula-menu])');
 if(box){box.style.transform='';const r=box.getBoundingClientRect(),w=document.documentElement.clientWidth;if(r.width&&w){let dx=0;if(r.right>w-8)dx=w-8-r.right;if(r.left+dx<8)dx=8-r.left;if(dx)box.style.transform=`translateX(${Math.round(dx)}px)`;}}
 pmPorMenuCelula();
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
 pvAlinharCopiar(table);
}
window.addEventListener('resize',()=>{if(pmNaTela())pmLarguras();});
document.addEventListener('scroll',e=>{
 const t=e.target;if(t&&t.nodeType===1&&t.matches('[data-pm-frame]'))pmFrameLeft=t.scrollLeft;
 // Rolar a página ou a lista fecha o menu do Técnico/Serviço (rolar dentro dele, não).
 if(/^(tec|serv):/.test(pmMenu)&&pmNaTela()&&!(t&&t.nodeType===1&&t.closest('[data-pm-celula-menu]'))&&pmRolagem()!==pmMenuEm){pmMenu='';pmServ=null;pmDesenhar();}
},true);

// ─── Gravar (Técnico e Serviços) ─────────────────────────────────────────────────────────────────
// "150", "150,5", "1.250,50" e "150.5" valem; "abc" e "12.34.5", não. Em centavos.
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
// O que o DaVinci devolve do PATCH vale na linha (o Serviço por vírgula, a lista e a soma). Conferência no ar 14/12: o
// chamado da parte C deu erro no sistema (os serviços ficaram gravados) → a frase dela, em vermelho, como na janela.
const pmChamadoComErro=d=>d?.chamado?.acao==='erro'&&typeof d.chamado.texto==='string'&&d.chamado.texto.trim()!=='';
function pmGravouNaLinha(id,d){
 if(pmChamadoComErro(d))message(d.chamado.texto.trim(),true);
 const agora=pm.itens.find(x=>x.id===id);if(!agora)return;
 if('tecnico' in d)agora.tecnico=d.tecnico;
 if('servicos' in d)agora.servicos=Array.isArray(d.servicos)?d.servicos:[];
 if('servico' in d)agora.servico=d.servico;
 if('valor' in d)agora.valor=d.valor;
}
async function pmGravar(id,campos){
 const i=pm.itens.find(x=>x.id===id);if(!i)return;
 pmGravando.add(id);pmDesenhar();
 try{pmGravouNaLinha(id,await pmPedir('PATCH',`${PM_ROTA}/${encodeURIComponent(id)}`,campos));}
 catch(err){message(err?.message||'Não foi possível gravar agora.',true);}
 finally{pmGravando.delete(id);pmDesenhar();}
}
// Gravar do menu Serviço: confere cada marcado (valor > 0 e até o máximo) e manda a lista inteira; a recusa (aqui ou
// do DaVinci) fica no menu, com o que foi digitado.
async function pmServGravar(){
 const s=pmServ;if(!s||pmGravando.has(s.id))return;
 const lista=[];
 for(const [nome,texto] of s.marcados){
  const lido=pmValorLido(texto),max=pmServMaximo(nome),campo=`[data-pm-serv-valor="${pvSel(nome)}"]`;
  if(lido.vazio||lido.erro||!(lido.valor>0)){s.erro=`${nome}: ${PM_VALOR_ERRO}`;pmDesenhar(campo);return;}
  if(max!==null&&lido.valor>max){s.erro=pmMaximoTexto(nome,max);pmDesenhar(campo);return;}
  lista.push({nome,valor:lido.valor});
 }
 s.erro='';pmGravando.add(s.id);pmDesenhar();
 let volta='';
 try{
  pmGravouNaLinha(s.id,await pmPedir('PATCH',`${PM_ROTA}/${encodeURIComponent(s.id)}`,{servicos:lista}));
  if(pmServ===s){pmServ=null;if(pmMenu===`serv:${s.id}`){pmMenu='';volta=`[data-pm-abrir="serv"][data-pm-id="${pvSel(s.id)}"]`;}}
 }catch(err){
  const texto=err?.message||'Não foi possível gravar agora.';
  if(pmServ===s&&pmMenu===`serv:${s.id}`)s.erro=texto;else message(texto,true);
 }finally{pmGravando.delete(s.id);pmDesenhar(volta||undefined);}
}

// ─── Excel ───────────────────────────────────────────────────────────────────────────────────────
// Os marcados ou, sem marcados, a lista filtrada (todas as páginas); Pedido marketplace e as colunas do Layout, na
// ordem da tela. Vazio é célula vazia (sem "—"); Custo e Valor são número (1.234,56 no Excel). Data com a hora, como na
// tela (M-862); Finalizado e Financeiro com o ano (a planilha não tem a dica da célula).
function pmExcel(){
 if(!pmMarca()||pmExcelOcupado)return;
 const filtrados=pmFiltrados(),linhas=pmPicks.size?filtrados.filter(i=>pmPicks.has(i.id)).concat(pm.itens.filter(i=>pmPicks.has(i.id)&&!filtrados.includes(i))):filtrados;
 if(!linhas.length){message('Nada para baixar: nenhum pedido com estes filtros.',true);return;}
 const cols=pmVisiveis(),num=v=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?null:Number(v);
 const lancada=i=>{const q=pvQuando(i.financeiro_lancado_em);return q?`${q.dia}/${q.ano}`:null;};
 const valor=(k,i)=>k==='financeiro'?lancada(i):k==='entrada'?pvDiaAnoHora(i.entrada)||null:k==='custo'?num(i.custo):k==='valor'?num(i.valor):k==='finalizado'?pmDia(i.finalizado)||null:(k==='produto'?i.produto:k==='codigo'?i.codigo:k==='tecnico'?i.tecnico:i.servico)||null;
 const cabeca=['Pedido marketplace',...cols.map(c=>c.label)];
 const corpo=linhas.map(i=>[i.pedido_marketplace||(i.do_estoque?'Estoque':i.pedido_bling||null),...cols.map(c=>valor(c.key,i))]);
 const larguras={entrada:18,produto:60,codigo:14,custo:12,tecnico:18,servico:20,valor:12,finalizado:12,financeiro:12};
 pmExcelOcupado=true;
 try{
  xlsxDownload(`manutencao-${localDay()}.xlsx`,xlsxWorkbook('Manutenção',cabeca,corpo,{widths:[22,...cols.map(c=>larguras[c.key])],money:cabeca.flatMap((t,n)=>n&&PM_DIREITA.has(cols[n-1].key)?[n]:[]),left:[0,...cols.flatMap((c,n)=>['produto','tecnico','servico'].includes(c.key)?[n+1]:[])]}));
 }finally{pmExcelOcupado=false;}
}

// ─── Financeiro (M-866) ──────────────────────────────────────────────────────────────────────────
// A janela é a de financeiro-lancar.js; aqui vai o que é da Manutenção: as peças marcadas, as rotas, a regra e as
// colunas. O cálculo (dias, prazo, valor e total) vem do DaVinci. Lançou: as peças mostram a data, saem da marca e a
// lista é lida de novo. A peça que já não pode (409/404): a frase fica na janela e a lista é lida de novo por baixo.
function pmFinanceiroAbrir(){
 if(!pmFinanceiro()||!pmFinanceiroPicks.size)return;
 const ids=[...pmFinanceiroPicks];
 finLancarAbrir({
  tabela:'manutencao',corpo:{ids},rotas:{previa:`${PM_ROTA}/financeiro/previa`,lancar:`${PM_ROTA}/financeiro`},
  subtitulo:`${plural(ids.length,'peça finalizada','peças finalizadas')} · uma conta a pagar com o total`,
  regra:{titulo:'Regra da Manutenção',texto:'Da Data (entrada) até o Finalizado',campos:[{chave:'prazo_dias',rotulo:'Prazo (dias)',tipo:'inteiro'},{chave:'no_prazo',rotulo:'No prazo + R$',tipo:'dinheiro'},{chave:'fora_prazo',rotulo:'Fora do prazo − R$',tipo:'dinheiro'}]},
  // M-1048: a coluna Pedido com o símbolo da plataforma (a linha da prévia traz o id da peça).
  colunas:[{chave:'pedido',rotulo:'Pedido',marca:l=>{const i=pm.itens.find(x=>x.id===l.id);return i?pmMarcaPlat(i):'';}},{chave:'descricao',rotulo:'Descrição'},{chave:'tecnico',rotulo:'Técnico'},{chave:'entrada',rotulo:'Data',tipo:'datahora'},{chave:'finalizado',rotulo:'Finalizado',tipo:'data'},{chave:'dias',rotulo:'Dias',tipo:'inteiro'},{chave:'situacao',rotulo:'Situação'},{chave:'valor',rotulo:'Valor',tipo:'valor'}],
  mostrarCentro:true,nota:'Ao lançar: uma conta na Financeiro › Contas › Pagar, e a coluna Financeiro das peças mostra a data.',
  aoLancar:r=>{
   const feitas=new Set(ids);
   for(const i of pm.itens)if(feitas.has(i.id)&&r.lancado_em){i.financeiro_lancado_em=r.lancado_em;i.pode_financeiro=false;}
   for(const id of ids)pmFinanceiroPicks.delete(id);
   pmCarregar(true);pmDesenhar();
   message(`Conta a pagar lançada: ${finLancarDinheiro(r.total).texto} (${plural(ids.length,'peça','peças')}).`);
  },
  aoRecusar:()=>{pmCarregar(true);pmDesenhar();},
 });
}

// ─── Cliques, caixinhas, campos e teclado ────────────────────────────────────────────────────────
function pmMudouFiltro(){pmOffset=0;pmDesenhar();}
document.addEventListener('click',e=>{
 if(!pmNaTela())return;
 const t=e.target;
 // Clique fora fecha o menu aberto (da barra ou de uma célula): o clique segue para onde foi e, se não fizer mais
 // nada, a tela é desenhada sem o menu no fim.
 const fechou=!!pmMenu&&!t.closest('[data-pm-menu-wrap],[data-pm-celula-menu],[data-pm-abrir]');
 if(fechou){pmMenu='';pmServ=null;}
 const menu=t.closest('[data-pm-menu]');
 if(menu){const k=menu.dataset.pmMenu;if(pmMenu===k)pmMenu='';else{pmMenu=k;if(k==='layout')pmLayoutAberto=new Set();if(k==='conta')pmContaBusca='';}pmDesenhar();return;}
 const abrir=t.closest('[data-pm-abrir]');
 if(abrir&&pmEdita()){const k=`${abrir.dataset.pmAbrir}:${abrir.dataset.pmId}`;pmMenu=pmMenu===k?'':k;pmServ=null;pmDesenhar();return;}
 // M-838: o menu Serviço grava só no botão; Cancelar fecha sem gravar.
 if(t.closest('[data-pm-serv-gravar]')){pmServGravar();return;}
 if(t.closest('[data-pm-serv-cancelar]')){const id=pmServ?.id||pmMenu.split(':')[1]||'';pmMenu='';pmServ=null;pmDesenhar(id?`[data-pm-abrir="serv"][data-pm-id="${pvSel(id)}"]`:undefined);return;}
 const todas=t.closest('[data-pm-todas]'),nenhuma=t.closest('[data-pm-nenhuma]');
 if(todas||nenhuma){const k=(todas||nenhuma).dataset[todas?'pmTodas':'pmNenhuma'],alvo=k==='plataforma'?pmPlat:pmContas;alvo.clear();if(todas)pmOpcoesBarra(k).forEach(([v])=>alvo.add(v));pmMudouFiltro();return;}
 if(t.closest('[data-pm-data-limpar]')){pmDataDe='';pmDataAte='';pmDataAtalho='';pmMudouFiltro();return;}
 const lfiltro=t.closest('[data-pm-layout-filtro]');
 if(lfiltro){const k=lfiltro.dataset.pmLayoutFiltro;if(pmLayoutAberto.has(k))pmLayoutAberto.delete(k);else pmLayoutAberto.add(k);pmDesenhar(`[data-pm-layout-filtro="${k}"]`);return;}
 const ltodas=t.closest('[data-pm-ltodas]'),lnenhuma=t.closest('[data-pm-lnenhuma]');
 if(ltodas||lnenhuma){const k=(ltodas||lnenhuma).dataset[ltodas?'pmLtodas':'pmLnenhuma'];for(const o of pmOpcoesVisiveis(k)){if(ltodas)pmOff[k].delete(o.v);else pmOff[k].add(o.v);}pmMudouFiltro();return;}
 if(t.closest('[data-pm-layout-todas]')){pmColunaMarca(pmColunasAgora().map(c=>c.key),true);pmDesenhar('[data-pm-layout-todas]');return;}
 if(t.closest('[data-pm-layout-nenhuma]')){pmColunaMarca(pmColunasAgora().map(c=>c.key),false);pmDesenhar('[data-pm-layout-nenhuma]');return;}
 const pagina=t.closest('[data-pm-pagina]');
 if(pagina&&!pagina.disabled){pmOffset=Math.max(0,pmOffset+Number(pagina.dataset.pmPagina)*PM_PAGE);pmDesenhar();return;}
 if(t.closest('[data-pm-picks-limpar]')){pmPicks.clear();pmDesenhar();return;}
 if(t.closest('[data-pm-excel]')){pmExcel();return;}
 if(t.closest('[data-pm-atualizar]')){pmMenu='';pmServ=null;pmCarregar(true);pmDesenhar();return;}
 const financeiro=t.closest('[data-pm-financeiro]');
 if(financeiro&&!financeiro.disabled){if(fechou)pmDesenhar();pmFinanceiroAbrir();return;}
 const finalizar=t.closest('[data-pm-finalizar]');
 if(finalizar&&pmEdita()){if(fechou)pmDesenhar();pmFinAbrir(finalizar.dataset.pmFinalizar);return;}
 if(fechou)pmDesenhar();
});
document.addEventListener('change',e=>{
 if(!pmNaTela())return;
 const t=e.target;
 const escolha=t.closest?.('[data-pm-escolha]');
 if(escolha){
  // Técnico, escolha única: marcar um grava ele; desmarcar o marcado deixa "—". Fecha ao escolher.
  const id=pmMenu.split(':')[1];
  pmMenu='';if(id)pmGravar(id,{tecnico:escolha.checked?escolha.value:null});else pmDesenhar();return;
 }
 // Serviço (M-838): marcar abre o campo do valor (o foco vai nele); desmarcar tira o serviço da lista.
 const serv=t.closest?.('[data-pm-serv-marca]');
 if(serv&&pmServ){
  const nome=serv.dataset.pmServMarca;pmServ.erro='';
  if(serv.checked){if(!pmServ.marcados.has(nome))pmServ.marcados.set(nome,'');pmDesenhar(`[data-pm-serv-valor="${pvSel(nome)}"]`);}
  else{pmServ.marcados.delete(nome);pmDesenhar(`[data-pm-serv-marca="${pvSel(nome)}"]`);}
  return;
 }
 if(t.matches?.('[data-pm-opcao]')){const alvo=t.dataset.pmOpcao==='plataforma'?pmPlat:pmContas;if(t.checked)alvo.add(t.value);else alvo.delete(t.value);pmMudouFiltro();return;}
 if(t.matches?.('[data-pm-lvalor]')){const k=t.dataset.pmLvalor;if(t.checked)pmOff[k].delete(t.value);else pmOff[k].add(t.value);pmMudouFiltro();return;}
 if(t.matches?.('[data-pm-coluna]')){pmColunaMarca([t.dataset.pmColuna],t.checked);pmDesenhar();return;}
 if(t.matches?.('[data-pm-data-atalho]')){pmDataAtalho=t.checked?t.dataset.pmDataAtalho:'';if(pmDataAtalho)pmDataAtalhoRefaz();else{pmDataDe='';pmDataAte='';}pmMudouFiltro();return;}
 if(t.matches?.('[data-pm-data]')){if(t.dataset.pmData==='de')pmDataDe=t.value;else pmDataAte=t.value;pmDataAtalho='';pmMudouFiltro();return;}
 if(t.matches?.('[data-pm-financeiro-pick]')){if(t.checked)pmFinanceiroPicks.add(t.dataset.pmFinanceiroPick);else pmFinanceiroPicks.delete(t.dataset.pmFinanceiroPick);pmDesenhar();return;}
 if(t.matches?.('[data-pm-pick]')){if(t.checked)pmPicks.add(t.dataset.pmPick);else pmPicks.delete(t.dataset.pmPick);pmDesenhar();return;}
 if(t.matches?.('[data-pm-pick-todos]')){const pagina=pmFiltrados().slice(pmOffset,pmOffset+PM_PAGE);for(const i of pagina){if(t.checked)pmPicks.add(i.id);else pmPicks.delete(i.id);}pmDesenhar();}
});
document.addEventListener('input',e=>{
 if(!pmNaTela())return;
 const t=e.target;
 if(t.matches?.('[data-pm-contas-q]')){pmContaBusca=t.value;pmDesenhar();return;}
 if(t.matches?.('[data-pm-busca]')){pmBusca[t.dataset.pmBusca]=t.value;pmDesenhar();return;}
 if(t.matches?.('[data-pm-serv-valor]')&&pmServ){pmServ.marcados.set(t.dataset.pmServValor,t.value);}
});
document.addEventListener('keydown',e=>{
 if(!pmNaTela())return;
 // Enter no valor de um serviço grava a lista (como o botão Gravar).
 const campo=e.target.closest?.('[data-pm-serv-valor]');
 if(campo&&pmServ&&e.key==='Enter'){e.preventDefault();pmServ.marcados.set(campo.dataset.pmServValor,campo.value);pmServGravar();return;}
 if(e.key==='Escape'&&pmMenu){
  const era=pmMenu;pmMenu='';pmServ=null;
  const volta=/^(tec|serv):/.test(era)?`[data-pm-abrir="${era.split(':')[0]}"][data-pm-id="${pvSel(era.split(':')[1])}"]`:`[data-pm-menu="${era}"]`;
  pmDesenhar(volta);return;
 }
 if(e.key==='Enter'&&e.target.matches?.('[data-pm-menu-box] input'))e.preventDefault();
});

// ─── Finalizar (M-695; M-838, 13/12/2026; M-863, 14/12/2026) ──────────────────────────────────────
// O botão da coluna Finalizado abre a janela "Finalizar manutenção" no molde das janelas do ERP (openProductDialog):
// × no canto, "Pedido N", UMA linha (a peça: Descrição · Código sem tag · Quantidade · Armazém* · Condição*), o texto
// do que vai acontecer e as outras peças do pedido com a situação de cada uma. M-863: a Condição é obrigatória, uma só,
// e nada vem marcado: Novo (a peça volta ao próprio código, sem z), Salvado (um z novo, o próximo da sequência) ou
// Sucata (um z novo com "SUCATA" no fim do nome, sem exigência de preço na Vendas); a entrada da quantidade é no armazém
// escolhido, tudo só no DaVinci. Cada condição traz da prévia o texto, os armazéns dela (celular nunca cd; no Novo,
// também nunca dv; desde 18/12/2026 o Salvado e a Sucata do celular podem ir para o dv), o
// sugerido, os campos que faltam para o z e, quando não serve para a peça, o porquê (a caixinha fica desligada). A janela
// não decide código, armazém nem número de z: tudo vem da prévia do DaVinci (GET …/manutencao/{id}/finalizar).
// Finalizar (POST com Idempotency-Key): "Finalizando…", um envio só, Esc, ×, Cancelar e o fundo travados enquanto
// envia; a recusa fica na janela. Deu certo: fecha, o aviso do DaVinci na faixa ("Finalizado: z2845 criado. O pedido
// segue em Perdimento (a004).") e a data na célula. A criação do z ou a entrada não terminou: a janela fica aberta,
// relida, com o motivo e o botão "Tentar de novo" (a MESMA condição e o MESMO z, nada duplica); a coluna também abre a
// janela assim.
let pmFin=null;
const pmFeitos=new Map();
// Só a linha que a lista ainda traz como de antes do Finalizar (com o técnico, com o botão) recebe o que a janela
// gravou; o que o DaVinci já diz dela (a data, o Tentar de novo) vale.
function pmAplicarFeitos(){for(const i of pm.itens){const f=pmFeitos.get(i.id);if(f&&!i.finalizado&&!i.finalizado_resumo&&i.pode_finalizar===true&&i.tentar_de_novo!==true)Object.assign(i,f);}}
// A resposta do POST na linha: a data só com a entrada feita; sem ela, o Tentar de novo.
function pmFinFeito(id,r){
 const repetir=r.tentar_de_novo===true;
 const f={finalizado:r.finalizado||null,finalizado_resumo:r.resumo||null,pode_finalizar:repetir,tentar_de_novo:repetir,estoque_status:r.estoque_status??null};
 // M-866: finalizada agora, a peça já pode entrar na conta do Financeiro (sem esperar o Atualizar).
 if(pmFinanceiro())f.pode_financeiro=!repetir&&!!f.finalizado;
 pmFeitos.set(id,f);const i=pm.itens.find(x=>x.id===id);if(i)Object.assign(i,f);
}
const pmFinPonto=t=>{const s=String(t??'').trim();return !s||/[.!?]$/.test(s)?s:`${s}.`;};
const pmFinCondicoes=c=>(Array.isArray(c.previa?.condicoes)?c.previa.condicoes:[]).filter(x=>x&&x.condicao);
// A condição marcada (no Tentar de novo, a gravada); null = nenhuma ainda.
const pmFinCond=c=>pmFinCondicoes(c).find(x=>x.condicao===c.condicao)||null;
// Os armazéns da condição marcada; sem ela, os de todas (a pessoa pode marcar o armazém antes).
function pmFinArmazens(c){
 const cond=pmFinCond(c),vistos=new Map();
 for(const x of cond?[cond]:pmFinCondicoes(c))for(const a of Array.isArray(x.armazens)?x.armazens:[])if(a&&typeof a.armazem==='string'&&a.armazem&&!vistos.has(a.armazem))vistos.set(a.armazem,a);
 return [...vistos.values()].sort((a,b)=>a.armazem.localeCompare(b.armazem));
}
// O armazém já marcado: o da pessoa, enquanto a condição o aceita; senão o sugerido da condição (sem condição, o que
// todas sugerem).
function pmFinSugerir(c){
 const arms=pmFinArmazens(c),tem=v=>arms.some(a=>a.armazem===v);
 if(c.armTocado&&(c.armazem===null||tem(c.armazem)))return;
 const cond=pmFinCond(c),sug=cond?[cond.armazem]:[...new Set(pmFinCondicoes(c).filter(x=>!x.erro).map(x=>x.armazem))];
 c.armTocado=false;c.armazem=sug.length===1&&tem(sug[0])?sug[0]:null;
}
const pmFinFaltam=c=>{const f=pmFinCond(c)?.faltam;return Array.isArray(f)?f.filter(x=>x&&x.campo):[];};
const pmFinPreenchido=v=>v!==null&&v!==undefined&&String(v).trim()!=='';
// Uma opção de campo de lista: {id, nome} (ou valor/rótulo) ou o texto.
const pmFinOpcao=o=>o&&typeof o==='object'?{v:o.id??o.valor??o.value??o.nome??'',t:String(o.nome??o.rotulo??o.label??o.id??'')}:{v:o,t:String(o??'')};
// O Finalizar liga com a condição (que sirva para a peça), um armazém dela e os campos que faltam preenchidos; o Tentar
// de novo, sempre (a MESMA condição, o MESMO z e o MESMO armazém, gravados na peça).
function pmFinPronto(c){
 const p=c.previa;if(!p||c.busy||p.finalizado)return false;
 // O Tentar de novo não precisa da leitura do Estoque inteiro (o DaVinci repete o que gravou): fica ligado mesmo sem ela.
 if(p.tentar_de_novo===true)return true;
 if(p.estoque_lido===false)return false;
 const cond=pmFinCond(c);
 if(p.pode_finalizar!==true||!cond||cond.erro)return false;
 if(c.armazem===null||!pmFinArmazens(c).some(a=>a.armazem===c.armazem))return false;
 return pmFinFaltam(c).every(f=>pmFinPreenchido(c.campos[f.campo]));
}
// Armazém: as caixinhas (o nome, "pi"); no Tentar de novo, o gravado, sem escolha.
function pmFinArmazem(c){
 const p=c.previa;
 if(p.finalizado)return `<span data-pm-fin-texto>${esc(p.finalizado.armazem||pvDash)}</span>`;
 const arms=pmFinArmazens(c);
 if(p.tentar_de_novo===true)return `<span data-pm-fin-texto>${esc(arms[0]?.nome||pvDash)}</span>`;
 if(!arms.length)return `<span class="pm-fin-escolha" data-pm-fin-texto>Nenhum armazém ativo.</span>`;
 const trava=c.busy||p.pode_finalizar!==true;
 const caixas=arms.map(a=>`<label class="pm-fin-caixa"><input type="checkbox" data-pm-fin-arm value="${esc(a.armazem)}" ${c.armazem===a.armazem?'checked':''} ${trava?'disabled':''}>${esc(a.nome||a.armazem)}</label>`).join('');
 return `<div class="pm-fin-caixas" role="group" aria-label="Armazém">${caixas}</div>${c.armazem===null?`<span class="pm-fin-escolha" data-pm-fin-texto>${esc(PM_FIN_ARMAZEM)}</span>`:''}`;
}
// Condição (M-863): as 3 caixinhas, uma só marcada; a que não serve para a peça fica desligada (o porquê, embaixo). No
// Tentar de novo e na peça já finalizada, a gravada, sem escolha.
function pmFinCondicao(c){
 const p=c.previa;
 if(p.finalizado||p.tentar_de_novo===true)return `<span data-pm-fin-cond-texto>${esc((p.finalizado||p).condicao||pvDash)}</span>`;
 const conds=pmFinCondicoes(c);if(!conds.length)return `<span data-pm-fin-cond-texto>${esc(pvDash)}</span>`;
 const trava=c.busy||p.pode_finalizar!==true;
 const caixas=conds.map(x=>`<label class="pm-fin-caixa${x.erro?' is-off':''}"${x.erro?pvTip(x.erro):''}><input type="checkbox" data-pm-fin-cond value="${esc(x.condicao)}" ${c.condicao===x.condicao?'checked':''} ${trava||x.erro?'disabled':''}>${esc(x.condicao)}</label>`).join('');
 return `<div class="pm-fin-caixas" role="group" aria-label="Condição">${caixas}</div>${c.condicao===null&&conds.some(x=>!x.erro)?`<span class="pm-fin-escolha">${esc(PM_FIN_CONDICAO)}</span>`:''}`;
}
// Por que uma condição não serve para a peça: "Novo: O dg011 não tem cadastro no Estoque…"; o mesmo motivo em duas, uma
// linha só.
function pmFinPorques(c){
 const motivos=new Map();
 for(const x of pmFinCondicoes(c))if(x.erro)motivos.set(x.erro,[...(motivos.get(x.erro)||[]),x.condicao]);
 return [...motivos].map(([erro,quais])=>`${quais.join(' e ')}: ${pmFinPonto(erro)}`);
}
// Um campo que falta para o z (M-596): lista = caixinhas de escolha única; o resto, um campo de texto.
function pmFinCampo(c,f){
 const rotulo=String(f.rotulo||f.campo),atual=c.campos[f.campo];
 if(f.tipo==='lista'){
  const caixas=(Array.isArray(f.opcoes)?f.opcoes:[]).map(pmFinOpcao).map(o=>`<label class="pm-fin-caixa"><input type="checkbox" data-pm-fin-opcao="${esc(f.campo)}" value="${esc(String(o.v))}" ${pmFinPreenchido(atual)&&String(atual)===String(o.v)?'checked':''} ${c.busy?'disabled':''}>${esc(o.t)}</label>`).join('');
  return `<div class="pm-fin-campo" role="group" aria-label="${esc(rotulo)}"><span>${esc(rotulo)}</span><div class="pm-fin-caixas pm-fin-opcoes">${caixas||'<small>Nenhuma opção cadastrada.</small>'}</div></div>`;
 }
 return `<label class="pm-fin-campo"><span>${esc(rotulo)}</span><input data-pm-fin-campo="${esc(f.campo)}" value="${esc(atual??'')}" maxlength="120" autocomplete="off" ${c.busy?'disabled':''}></label>`;
}
// 18/12/2026 (Eduardo: "Quando ele colocar em salvado, geralmente volta para DV, que é o estoque dela, porque é um
// usado"): a nota do celular diz a regra da condição marcada (a lista de armazéns já vem dela, da prévia).
const PM_FIN_CEL_NOVO='Celular novo não vai para os armazéns cd e dv.',PM_FIN_CEL_Z='Celular salvado ou sucata não vai para o cd.';
const pmFinNotaCelular=cond=>cond?.condicao==='Novo'?PM_FIN_CEL_NOVO:cond?PM_FIN_CEL_Z:`${PM_FIN_CEL_NOVO} ${PM_FIN_CEL_Z}`;
function pmFinCorpo(c){
 const p=c.previa;
 if(!p)return c.estado==='erro'?'<p class="pm-fin-nota">Não foi possível ler a peça. <button type="button" class="lst-link" data-pm-fin-tentar>Tentar de novo</button></p>':'<p class="pm-fin-nota">Carregando…</p>';
 const feito=p.finalizado||null,repetir=p.tentar_de_novo===true;
 const linha=`<table class="pm-fin-tabela"><thead><tr><th>Descrição</th><th>Código</th><th class="pv-right">Quantidade</th><th>Armazém*</th><th>Condição*</th></tr></thead><tbody><tr><td class="pm-fin-produto">${esc(p.produto||pvDash)}</td><td class="pv-mono">${esc(p.codigo||pvDash)}</td><td class="pv-right">${esc(qty(Number(p.quantidade)||1))}</td><td class="pm-fin-volta" data-pm-fin-armazem>${pmFinArmazem(c)}</td><td class="pm-fin-condicao" data-pm-fin-condicao>${pmFinCondicao(c)}</td></tr></tbody></table>`;
 const notas=[],cond=pmFinCond(c);
 if(feito)notas.push(`<p class="pm-fin-feito" data-pm-fin-feito>${esc(`Já finalizado em ${pmDia(feito.em)}${feito.resumo?`: ${pmFinPonto(feito.resumo)}`:'.'}`)}</p>`);
 else if(p.estoque_lido===false&&p.tentar_de_novo!==true)notas.push(`<p class="pm-fin-aviso" data-pm-fin-estoque-fora>${esc(PM_FIN_ESTOQUE_FORA)} <button type="button" class="lst-link" data-pm-fin-tentar>Tentar de novo</button></p>`);
 // O texto da condição marcada (do DaVinci): "Volta para o dg009 · …", "Cria o z2845 · …"; no Tentar de novo, o motivo
 // de não ter terminado.
 if(!feito&&cond?.texto)notas.push(`<p class="pm-fin-nota" data-pm-fin-z>${esc(pmFinPonto(cond.texto))}</p>`);
 if(!feito&&!repetir&&cond?.aviso)notas.push(`<p class="pm-fin-aviso" data-pm-fin-cond-aviso>${esc(cond.aviso)}</p>`);
 if(!feito&&repetir)notas.push(`<p class="pm-fin-aviso" data-pm-fin-repetir>${esc(`${pmFinPonto(p.erro_entrada||'A entrada no estoque não terminou.')} Use Tentar de novo: ${cond?.condicao==='Novo'?`a mesma entrada no ${cond.codigo}, nada entra duas vezes.`:`o mesmo ${cond?.codigo||'z'}, nada é criado duas vezes.`}`)}</p>`);
 if(!feito&&!repetir&&p.estoque_lido!==false)for(const t of pmFinPorques(c))notas.push(`<p class="pm-fin-nota" data-pm-fin-cond-erro>${esc(t)}</p>`);
 if(!feito&&!repetir&&p.celular===true)notas.push(`<p class="pm-fin-nota" data-pm-fin-celular>${esc(pmFinNotaCelular(cond))}</p>`);
 // As outras peças do pedido com a situação de cada uma ("a003 Resolvido, a004 Perdimento").
 const outras=(Array.isArray(p.outras_pecas)?p.outras_pecas:[]).filter(o=>o&&o.codigo).map(o=>`${o.codigo} ${o.condicao||o.situacao||''}`.replace(/\s+/g,' ').trim());
 if(outras.length)notas.push(`<p class="pm-fin-nota" data-pm-fin-outras>${esc(`Outras peças do pedido: ${outras.join(', ')}.`)}</p>`);
 const faltam=!feito&&!repetir?pmFinFaltam(c):[];
 const campos=faltam.length?`<div class="pm-fin-faltam" data-pm-fin-faltam><p class="pm-fin-nota">${esc(`Para criar o ${cond?.codigo||'z'}, falta preencher:`)}</p><div class="pm-fin-campos">${faltam.map(f=>pmFinCampo(c,f)).join('')}</div></div>`:'';
 return linha+notas.join('')+campos;
}
function pmFinErro(c,texto){const box=c.dialog.querySelector('.p2-dialog-error');if(!box)return;box.textContent=texto||'';box.hidden=!texto;}
// O foco que o redesenho devolve: a caixinha ou o campo em que a pessoa estava.
function pmFinFocoDe(el){
 for(const attr of ['data-pm-fin-arm','data-pm-fin-cond','data-pm-fin-opcao'])if(el.hasAttribute?.(attr))return `[${attr}="${pvSel(el.getAttribute(attr))}"][value="${pvSel(el.value)}"]`;
 return el.hasAttribute?.('data-pm-fin-campo')?`[data-pm-fin-campo="${pvSel(el.dataset.pmFinCampo)}"]`:'';
}
function pmFinDesenhar(c,foco=''){
 const d=c.dialog;if(!d.isConnected)return;
 const a=document.activeElement,sel=foco||(a&&a!==d&&d.contains(a)?pmFinFocoDe(a):'');
 d.dataset.busy=c.busy?'1':'';
 // M-1049: o cabeçalho "Pedido N" é montado uma vez no pmFinAbrir (com o símbolo); a prévia não o troca mais.
 d.querySelector('[data-pm-fin-corpo]').innerHTML=pmFinCorpo(c);
 const ir=d.querySelector('[data-pm-fin-ir]'),repetir=c.previa?.tentar_de_novo===true;
 ir.textContent=c.busy?(repetir?'Tentando…':'Finalizando…'):(repetir?'Tentar de novo':'Finalizar');ir.disabled=!pmFinPronto(c);
 d.querySelector('[data-pm-fin-cancelar]').disabled=c.busy;d.querySelector('[data-pm-fin-fechar]').disabled=c.busy;
 // Enviando, o foco fica na janela (o Esc chega nela e é travado).
 if(c.busy){d.focus();return;}
 if(sel){const el=d.querySelector(sel);if(el&&!el.disabled)el.focus();}
}
function pmFinAbrir(id){
 const i=pm.itens.find(x=>x.id===id);if(!i||!pmEdita()||(i.finalizado&&i.tentar_de_novo!==true)||pmFin?.busy)return;
 if(pmMenu||pmServ){pmMenu='';pmServ=null;pmDesenhar();}
 const numero=i.pedido_marketplace||i.pedido_bling||'';
 // M-1049 (Prévia 185): "Pedido [símbolo] nº da plataforma" (sem ele, o nº que o pedido já tem), montado uma vez. Só o
 // número e o defeito passam pelo esc(); o símbolo entra cru.
 const cabeca=i.do_estoque?esc(`Do estoque${i.defeito?` · ${i.defeito}`:''}`):`Pedido ${pmMarcaPlat(i)}<span class="pv-mono">${esc(numero)}</span>`;
 const d=openProductDialog('pm-fin',PM_FIN_TITULO,`<button type="button" class="pm-fin-x" data-pm-fin-fechar aria-label="Fechar" title="Fechar">×</button><p class="pm-fin-pedido">${cabeca}</p><div class="pm-fin-corpo" data-pm-fin-corpo></div><p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer"><button type="button" class="secondary" data-pm-fin-cancelar>Cancelar</button><button type="button" data-pm-fin-ir disabled>Finalizar</button></div>`);
 d.classList.add('pm-fin-dialog');d.tabIndex=-1;
 const c=pmFin={id,dialog:d,previa:null,estado:'lendo',condicao:null,armazem:null,armTocado:false,campos:{},busy:false,seq:0};
 // O fundo: o aperto e o clique fora da caixa da janela (o clique no recuo dela, não).
 let fora=false;
 const noFundo=e=>{if(e.target!==d)return false;const r=d.getBoundingClientRect();return !(r.width>0&&e.clientX>=r.left&&e.clientX<=r.right&&e.clientY>=r.top&&e.clientY<=r.bottom);};
 d.addEventListener('mousedown',e=>{fora=noFundo(e);});
 d.addEventListener('click',e=>{
  const t=e.target,era=fora;fora=false;
  if(t.closest('[data-pm-fin-fechar],[data-pm-fin-cancelar]')){pmFinFechar(c);return;}
  if(t.closest('[data-pm-fin-ir]')){pmFinEnviar(c);return;}
  if(t.closest('[data-pm-fin-tentar]')){pmFinLer(c);return;}
  if(era&&noFundo(e))pmFinFechar(c);
 });
 d.addEventListener('change',e=>pmFinMudou(c,e.target));
 d.addEventListener('input',e=>{const campo=e.target.closest?.('[data-pm-fin-campo]');if(campo&&!c.busy){c.campos[campo.dataset.pmFinCampo]=campo.value;d.querySelector('[data-pm-fin-ir]').disabled=!pmFinPronto(c);}});
 d.addEventListener('keydown',e=>{
  if(e.key==='Escape'){e.preventDefault();e.stopPropagation();pmFinFechar(c);return;}
  if(e.key==='Enter'&&e.target.matches?.('[data-pm-fin-campo]'))e.preventDefault();
 });
 d.addEventListener('close',()=>{if(pmFin===c&&!c.busy)pmFin=null;});
 d.focus();
 pmFinLer(c);
}
// `aviso`: o texto que fica na janela depois de ler (o Tentar de novo que não terminou).
async function pmFinLer(c,aviso=''){
 const seq=++c.seq;c.previa=null;c.estado='lendo';pmFinErro(c,'');pmFinDesenhar(c);
 let p=null,erro='';
 try{p=await pmPedir('GET',`${PM_ROTA}/${encodeURIComponent(c.id)}/finalizar`);}catch(err){erro=err?.message||'Não foi possível ler a peça agora.';}
 if(seq!==c.seq||!c.dialog.isConnected)return;
 if(erro){c.estado='erro';pmFinErro(c,erro);pmFinDesenhar(c);return;}
 c.previa=p;c.estado='ok';
 // A condição: a gravada no Tentar de novo; senão a que a pessoa já tinha marcado, se ainda serve. E o armazém sugerido.
 if(p.tentar_de_novo===true)c.condicao=p.condicao||null;
 else if(pmFinCond(c)===null||pmFinCond(c).erro)c.condicao=null;
 pmFinSugerir(c);
 // Já finalizado (outra aba, outro computador): a lista é lida de novo (a data, ou o Tentar de novo).
 if(p.finalizado)pmCarregar(true);
 // No Tentar de novo, o aviso amarelo já diz o motivo (erro_entrada): a mensagem não repete em vermelho.
 if(aviso&&p.tentar_de_novo!==true)pmFinErro(c,aviso);
 pmFinDesenhar(c,p.tentar_de_novo===true?'[data-pm-fin-ir]':'[data-pm-fin-arm]:checked');
}
function pmFinMudou(c,t){
 if(c.busy||!c.previa||c.previa.finalizado||c.previa.tentar_de_novo===true)return;
 const arm=t.closest?.('[data-pm-fin-arm]'),cond=t.closest?.('[data-pm-fin-cond]'),opcao=t.closest?.('[data-pm-fin-opcao]');
 if(arm){c.armazem=t.checked?arm.value:null;c.armTocado=true;}
 else if(cond){c.condicao=t.checked?cond.value:null;pmFinErro(c,'');pmFinSugerir(c);}
 else if(opcao){
  const campo=opcao.dataset.pmFinOpcao,f=pmFinFaltam(c).find(x=>x.campo===campo),o=(Array.isArray(f?.opcoes)?f.opcoes:[]).map(pmFinOpcao).find(x=>String(x.v)===opcao.value);
  c.campos[campo]=t.checked&&o?o.v:'';
 }else return;
 pmFinDesenhar(c);
}
function pmFinFechar(c){
 if(c.busy)return;
 c.seq++;const d=c.dialog;
 if(d.isConnected){actionKeysDrop(d.dataset.idemScope);d.remove();}
 if(pmFin===c)pmFin=null;
 document.querySelector(`[data-pm-finalizar="${pvSel(c.id)}"]`)?.focus();
}
// O POST com a Idempotency-Key da janela (a mesma no reenvio do MESMO envio; só o 2xx a descarta). Sem resposta ou
// 5xx: "Pode ter sido gravado: repita o MESMO envio…". A recusa leva o código e os campos que faltam do DaVinci.
async function pmFinPost(id,body,scope){
 const url=`${PM_ROTA}/${encodeURIComponent(id)}/finalizar`,assinatura=davinciSignature(url,body);
 const headers={'Content-Type':'application/json',Accept:'application/json','Idempotency-Key':actionKey(assinatura,scope)};
 let r;
 try{r=await fetch(url,{method:'POST',credentials:'same-origin',headers,body:JSON.stringify(body)});}
 catch(_){throw actionError(actionUncertain,true);}
 let d=null;try{d=await r.json();}catch(_){}
 if(r.ok){actionKeyDone(assinatura);return d||{};}
 let texto;
 if(r.status===401)texto='Sua sessão terminou. Entre de novo no DaVinci.';
 else if(r.status===403)texto=d?.detail?.message||'Você não tem acesso a esta ação.';
 else texto=davinciErrorText(d,r.status,true);
 const erro=actionError(texto,texto===actionUncertain);erro.code=d?.detail?.code||'';erro.faltam=d?.detail?.faltam;throw erro;
}
async function pmFinEnviar(c){
 if(c.busy||!pmFinPronto(c))return;
 const d=c.dialog,repetir=c.previa?.tentar_de_novo===true;
 const body=repetir?{condicao:c.condicao,armazem:null,campos:{}}:{condicao:c.condicao,armazem:c.armazem,campos:Object.fromEntries(pmFinFaltam(c).map(f=>{const v=c.campos[f.campo];return [f.campo,typeof v==='string'?v.trim():v];}))};
 c.busy=true;pmFinErro(c,'');pmFinDesenhar(c);
 try{
  const r=await pmFinPost(c.id,body,d.dataset.idemScope);
  c.busy=false;d.dataset.busy='';
  pmFinFeito(c.id,r);
  pmDesenhar();
  if(r.tentar_de_novo===true&&d.isConnected){
   // O z ou a entrada não terminou: a janela fica, relida, com o motivo e o Tentar de novo.
   actionKeysDrop(d.dataset.idemScope);
   await pmFinLer(c,r.mensagem||'');
   return;
  }
  if(d.isConnected){actionKeysDrop(d.dataset.idemScope);d.remove();}
  if(pmFin===c)pmFin=null;
  // A frase do chamado com erro (parte C) já vem na mensagem: em vermelho.
  message(r.mensagem||PM_FIN_MSG,r.tentar_de_novo===true||pmChamadoComErro(r));
 }catch(err){
  c.busy=false;
  // Faltou campo para o z: o que o DaVinci pediu entra na janela, com as respostas de antes.
  if(err.code==='faltam_campos'&&Array.isArray(err.faltam)&&pmFinCond(c)){const tem=new Set(pmFinFaltam(c).map(f=>f.campo));pmFinCond(c).faltam=[...pmFinFaltam(c),...err.faltam.filter(f=>f&&f.campo&&!tem.has(f.campo))];}
  // Já finalizado ou fora da Manutenção (outra aba): a lista é lida de novo.
  if(['ja_finalizado','fora_da_manutencao'].includes(err.code))pmCarregar(true);
  if(!d.isConnected){d.dataset.busy='';message(err.message,true);return;}
  pmFinErro(c,err.message);pmFinDesenhar(c,'[data-pm-fin-ir]');
 }
}
