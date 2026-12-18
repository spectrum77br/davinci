'use strict';
// ─── Pedidos › subaba Reembolsos (M-748, M-750) e a janela "Reembolsos do pedido" (M-751) ────────
// Prévia 142, Partes C, E e F, aprovada pelo dono em 11/12/2026: "crie uma subaba reembolsos dentro de pedidos"
// com "Centro de custo, pedido, tipo do reembolso, valor, contas, observações"; "valor positivo gera contas a
// receber, negativo gera contas a pagar"; "coloque uma opçao para extornar contas"; "a coluna reembolso passa a
// somar todos os reembolsos dos pedidos". A lista vem inteira do DaVinci (GET /api/pedidos-venda/reembolsos,
// routers/pedido_reembolsos.py; ~1.600 linhas): aqui ficam a busca, os filtros, o Layout, as páginas de 100 e o
// Excel (xlsx.js, no navegador). A ordem é a do DaVinci (Data ↓). Para quem abre o Pedidos inteiro e, desde 11/12/2026,
// para as equipes de venda no Pedidos de consulta (prPode: elas incluem e estornam o novo; a conta e a lixeira, não).
// 15/12/2026: a subaba voltou a ser só do Pedidos inteiro (pedidos2.js: pvSubabaReembolsos); as equipes usam a janela.
// Os atributos daqui são data-pr-*; nada do estado do Pedidos (pvMenu, pvPicks…).
// M-833 (parte G, 13/12/2026: "Não existe mais tipo de reembolso. A situação gera um reembolso."): o "Tipo do
// reembolso" virou "Situação" em tudo (coluna e Layout, filtro com "—", busca, Excel, + Incluir, a janela do pedido,
// o Estornar e o Gerar conta). As opções vêm do DaVinci (`situacoes`: Entregue, Manutenção, Perdimento, Problemas,
// Resolvido); a tela acrescenta "— (sem situação)" (frete, acerto com o cliente), que vai como `situacao_id: null`.
// Linha sem situação aparece "—". Nada daqui lê mais o cadastro de tipos.
// 14/12/2026 (Marco, com a foto do campo aberto: "essa situação aqui não é pra estar aqui nessa parte de reembolso"):
// o campo "Situação *" SAIU do Incluir reembolso (o + Incluir da barra e o bloco da janela do pedido). A situação é a
// que GERA o reembolso (a regra do dono na M-833: "A situação gera um reembolso"): a linha que a pessoa inclui à mão
// vai sem situação (`situacao_id: null`, a chave continua no corpo: o DaVinci recusa o corpo antigo, sem ela) e
// aparece "—". A coluna, o filtro, a busca e o Excel continuam mostrando a Situação das linhas que a têm.
// 15/12/2026 (Eduardo: "hoje aparece um campo antes, para preencher o valor e observação e depois a informação que
// aparece no contas a pagar, preciso que coloque em uma tabela pro pessoal só, porque hoje eles não estão colocando as
// informações necessárias para ir para os contas a pagar"): o Incluir da janela do pedido virou UM formulário só
// (prForm): o valor, o vencimento, o motivo e quem recebe (CPF/CNPJ e PIX ou banco), tudo obrigatório, e o DaVinci grava
// o reembolso e a conta juntos. Não há mais o "Agora não". O + Incluir da subaba pede só o pedido e abre essa janela.
const PR_ROTA='/api/pedidos-venda/reembolsos',PR_PAGE=100;
const PR_VAZIO='Nenhum reembolso com estes filtros.';
const PR_VALOR_ERRO='Valor inválido. Use o formato 1.500,00 ou -50,00.';
// M-1104 (18/12/2026): Fornecedor e Cliente viraram o Parceiro (Cadastros › Financeiro › Parceiro): os textos dizem
// "parceiro"; a lista (/reembolsos/fornecedores) já vem sem papel e só com os ativos (M-1099). Os nomes de dentro
// (variáveis, data-*, fornecedor_novo) e as rotas não mudam.
const PR_AVISO_FORNECEDOR='Só chega em Contas › Pagar parceiro com dados de pagamento';
const PR_SOMA_DICA='Soma dos reembolsos do pedido (subaba Reembolsos)';
// As colunas (todas no Layout, na ordem do dono); Data e Conta vêm desmarcadas.
const prColunas=[['centro','Centro de custo'],['pedido','Pedido'],['situacao','Situação'],['valor','Valor'],['contas','Contas'],['observacoes','Observações'],['data','Data'],['conta','Conta']].map(([key,label])=>({key,label}));
const PR_DESLIGADAS=new Set(['data','conta']);
const PR_LARGURA={centro:150,pedido:214,situacao:150,valor:110,contas:110,observacoes:320,data:96,conta:180};
const PR_FILTROS={centro:['Centro de custo','Sem centro de custo'],situacao:['Situação',pvDash]};

// ─── Estado ──────────────────────────────────────────────────────────────────────────────────────
let pr={estado:'',itens:[],situacoes:[],erro:'',seq:0,pode:null};
// O que a pessoa pode (o DaVinci diz na lista e na janela do pedido; antes de ler, o nível da tela): `editar` inclui e
// estorna o reembolso novo; `conta` gera e estorna a conta e usa a lixeira (só quem abre o Pedidos inteiro; a resposta
// sem `pode_conta` é a do DaVinci de antes de 11/12, que só atendia o Pedidos inteiro).
const prPodeDe=d=>typeof d?.pode_editar==='boolean'?{editar:d.pode_editar,conta:typeof d.pode_conta==='boolean'?d.pode_conta:true}:null;
const prPode=()=>pr.pode||(typeof pvConsulta==='function'&&pvConsulta()?{editar:erpPessoa?.reembolsosEdita===true,conta:false}:{editar:true,conta:true});
let prMenu='',prOffset=0,prFrameLeft=0,prBusca='',prPicks=new Set(),prExcelOcupado=false;
let prMarcados={centro:new Set(),situacao:new Set()};
const prNaTela=()=>typeof pvNaTela==='function'&&pvNaTela()&&pvSubaba==='reembolsos';
const prDia=iso=>{const m=/^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso||''));return m?`${m[3]}/${m[2]}/${m[1]}`:'';};
const prNum=v=>Number(v).toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2});
const prTem=v=>v!==null&&v!==undefined&&v!==''&&Number.isFinite(Number(v));
// 1.234,56 com sinal: negativo vermelho, positivo verde; sem valor, "—".
const prValorHtml=v=>prTem(v)?`<span class="pr-valor ${Number(v)<0?'is-neg':'is-pos'}">${esc(prNum(v))}</span>`:pvDash;
// M-1050 (Prévia 185): a linha traz o NOME da plataforma (o do cadastro: "Mercado Livre", "TikTok Shop"), sem o código. O
// código vem do cadastro Plataforma (chrome.js); fora dele, o apelido de sempre ("mercadolivre" → ml, "tiktokshop" → tiktok).
const prCanal=nome=>{const n=pvNorm(nome);if(!n)return '';const p=plataformasDoCadastro().find(x=>pvNorm(x.nome)===n);if(p)return p.codigo;const c=erpPlataformaCodigo(nome);return c==='tiktokshop'?'tiktok':c;};
const prMarca=nome=>nome?pvPlataformaMarca({channel:prCanal(nome),plataforma:nome}):'';
const prObs=i=>[i.chamado?`Chamado ${i.chamado}`:'',i.observacoes||''].filter(Boolean).join(' · ');
const prHoje=()=>localDay();

// ─── Layout: colunas à vista e a ordem ───────────────────────────────────────────────────────────
const PR_COLUNAS_KEY='erp.pedidos2.reembolsos.colunas';
const PR_ORDEM={attr:'data-pr-ordem',colunas:['erp.pedidos2.reembolsos.colunas_ordem',()=>prColunas],desenhar:()=>prDesenhar()};
let prEscolha=null;
function prEscolhida(key){
 if(!prEscolha){prEscolha={};try{const s=JSON.parse(localStorage.getItem(PR_COLUNAS_KEY)||'{}');if(s&&typeof s==='object')for(const c of prColunas)if(typeof s[c.key]==='boolean')prEscolha[c.key]=s[c.key];}catch(_){}}
 return prEscolha[key]??!PR_DESLIGADAS.has(key);
}
function prColunaMarca(keys,on){
 prEscolhida('');for(const k of keys)prEscolha[k]=on;
 try{localStorage.setItem(PR_COLUNAS_KEY,JSON.stringify(Object.fromEntries(prColunas.map(c=>[c.key,prEscolhida(c.key)]))));}catch(_){}
}
const prVisiveis=()=>ordemLista(PR_ORDEM).filter(c=>prEscolhida(c.key));
const prLayoutCheio=()=>prColunas.some(c=>prEscolhida(c.key)===PR_DESLIGADAS.has(c.key));

// ─── Leitura ─────────────────────────────────────────────────────────────────────────────────────
// O erro leva o `detail` do DaVinci (a janela do Incluir precisa das opções de centro de custo da recusa).
// `escopo` (a janela aberta): o envio leva a chave dele (product-stock.js, actionKey). Se a resposta se perde, repetir o
// MESMO envio devolve o que já foi gravado, em vez de lançar a conta duas vezes.
// A chave do envio também fica na memória deste quadro: o quadro do Estoque, na mesma aba, limpa do sessionStorage as
// chaves das janelas que não são dele. `incerto`: o erro em que pode ter sido gravado (sem resposta ou 5xx).
const prChaves=new Map();
async function prPedir(method,url,body,escopo=''){
 let r;
 const assinatura=escopo?davinciSignature(url,body):'',guarda=`${escopo}|${assinatura}`;
 if(escopo&&!prChaves.has(guarda))prChaves.set(guarda,actionKey(assinatura,escopo));
 const chave=escopo?{'Idempotency-Key':prChaves.get(guarda)}:{};
 try{r=await fetch(url,{method,credentials:'same-origin',headers:{Accept:'application/json',...(body?{'Content-Type':'application/json'}:{}),...chave},...(body?{body:JSON.stringify(body)}:{})});}
 catch(_){throw Object.assign(new Error(escopo?actionUncertain:'Sem resposta do DaVinci. Tente de novo.'),{incerto:true});}
 let d=null;try{d=await r.json();}catch(_){}
 const detalhe=d&&typeof d.detail==='object'&&d.detail?d.detail:null;
 if(escopo&&!actionKeyKeeps(r.status,detalhe?.code)){prChaves.delete(guarda);actionKeyDone(assinatura);}
 if(r.ok)return d||{};
 const texto=r.status===401?'Sua sessão terminou. Entre de novo no DaVinci.':r.status===403?detalhe?.mensagem||'Você não tem acesso a esta ação.':detalhe?.mensagem||detalhe?.message||davinciErrorText(d,r.status,!!escopo);
 throw Object.assign(new Error(texto),{detalhe,status:r.status,incerto:r.status>=500});
}
function prEntrar(){pr={...pr,estado:''};prMenu='';}
function prCarregar(forcar=false){
 if(!forcar&&pr.estado)return;
 const seq=pr.seq+1;pr={...pr,estado:'lendo',erro:'',seq};
 prPedir('GET',PR_ROTA).then(d=>{
  if(seq!==pr.seq)return;
  pr={...pr,estado:'ok',itens:Array.isArray(d.itens)?d.itens:[],situacoes:Array.isArray(d.situacoes)?d.situacoes:[],pode:prPodeDe(d)};
  const ids=new Set(pr.itens.map(i=>i.id));prPicks=new Set([...prPicks].filter(id=>ids.has(id)));
 }).catch(err=>{if(seq===pr.seq)pr={...pr,estado:'erro',erro:err?.message||'Não foi possível ler os Reembolsos agora.'};})
 .finally(()=>{if(seq===pr.seq&&prNaTela())prDesenhar();});
}
function prTrocar(item){const n=pr.itens.findIndex(i=>i.id===item.id);if(n>=0)pr.itens[n]=item;else pr.itens.unshift(item);}

// ─── Busca e filtros ─────────────────────────────────────────────────────────────────────────────
// A busca olha tudo o que a linha mostra (o número antigo do sistema não entra: ele "não existe mais").
const prTextoDe=i=>pvNorm([i.centro,i.pedido,i.situacao,prTem(i.valor)?prNum(i.valor):'',i.contas,prObs(i),prDia(i.data),i.conta].filter(Boolean).join(' '));
const prValorDe=(i,k)=>String((k==='centro'?i.centro:i.situacao)||'');
function prPassa(i,fora=''){
 for(const k of ['centro','situacao'])if(k!==fora&&prMarcados[k].size&&!prMarcados[k].has(prValorDe(i,k)))return false;
 const q=pvNorm(prBusca.trim());
 if(q){const texto=prTextoDe(i);if(!q.split(/\s+/).every(p=>texto.includes(p)))return false;}
 return true;
}
const prFiltrados=()=>pr.itens.filter(i=>prPassa(i));
// As opções: as que existem nas linhas (a Situação, também as do DaVinci), A–Z, e por último "Sem …" / "—".
function prOpcoes(key){
 const vals=new Set(pr.itens.map(i=>prValorDe(i,key)));
 if(key==='situacao')pr.situacoes.forEach(t=>vals.add(String(t?.nome??'')));
 vals.add('');
 return [...vals].sort((a,b)=>(a?0:1)-(b?0:1)||pvAZ(a,b)).map(v=>[v,v||PR_FILTROS[key][1]]);
}

// ─── Barra ───────────────────────────────────────────────────────────────────────────────────────
function prFiltro(key){
 const aberto=prMenu===key,marcadas=prMarcados[key],nome=PR_FILTROS[key][0],on=marcadas.size>0;
 let menu='';
 if(aberto){
  const corpo=prOpcoes(key).map(([v,t])=>`<label><input type="checkbox" data-pr-opcao="${key}" value="${esc(v)}" ${marcadas.has(v)?'checked':''}>${esc(t)}</label>`).join('');
  menu=`<div class="catalog-bar-menu lst-menu pv-menu" data-pr-menu-box="${key}" role="group" aria-label="${nome}"><div class="catalog-bar-menu-head"><button type="button" data-pr-todas="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pr-nenhuma="${key}">Limpar</button></div><div class="catalog-bar-options">${corpo}</div></div>`;
 }
 return `<div class="catalog-bar-filter" data-pr-menu-wrap><button type="button" class="catalog-bar-button${on?' is-filtered':''}" data-pr-menu="${key}" aria-haspopup="true" aria-expanded="${aberto}">${esc(on?`${nome} (${marcadas.size})`:nome)}${catalogBarIcons.down}</button>${menu}</div>`;
}
function prLayoutMenu(){
 const aberto=prMenu==='layout';
 const linha=c=>`<div class="p2-layout-row" data-pr-layout-linha="${c.key}">${ordemAlca(PR_ORDEM,c.key)}<label><input type="checkbox" data-pr-coluna="${c.key}" ${prEscolhida(c.key)?'checked':''}>${esc(c.label)}</label></div>`;
 const menu=aberto?`<div class="catalog-bar-menu p2-layout-menu lst-menu pv-menu" data-pr-menu-box="layout" role="group" aria-label="Layout"><div class="catalog-bar-menu-head"><button type="button" data-pr-layout-todas>Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pr-layout-nenhuma>Limpar</button>${ordemOriginal(PR_ORDEM)}</div><div class="p2-layout-options">${ordemLista(PR_ORDEM).map(linha).join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-pr-menu-wrap><button type="button" class="catalog-bar-button${prLayoutCheio()?' is-filtered':''}" data-pr-menu="layout" aria-haspopup="true" aria-expanded="${aberto}" title="Escolher as colunas que a lista mostra">Layout${catalogBarIcons.down}</button>${menu}</div>`;
}
function prContagem(){
 if(pr.estado!=='ok'&&!pr.itens.length)return pr.estado==='erro'?plural(0,'reembolso','reembolsos'):'Carregando…';
 const n=prPicks.size;
 return `${plural(prFiltrados().length,'reembolso','reembolsos')} · ${plural(n,'selecionado','selecionados')}${n?'<button type="button" data-pr-picks-limpar aria-label="Limpar seleção" title="Limpar seleção">×</button>':''}`;
}
function prBarra(){
 const lixeira=`<button type="button" class="catalog-bar-button pr-lixeira" data-pr-lixeira ${prPicks.size?'':'disabled'} title="Excluir os reembolsos marcados (só os que mostram — ou Gerar conta)" aria-label="Excluir os reembolsos marcados">${icon('trash')}</button>`;
 return `<form id="pr-bar" class="catalog-bar pv-bar pr-bar" role="search" data-pr-bar><label class="catalog-bar-search">${catalogBarIcons.search}<input name="query" data-pr-busca data-pr-focus="q" value="${esc(prBusca)}" maxlength="120" placeholder="Buscar..." aria-label="Buscar reembolso" autocomplete="off"></label>${prFiltro('centro')}${prFiltro('situacao')}${prLayoutMenu()}<button type="button" class="catalog-bar-button" data-pr-excel ${prExcelOcupado?'disabled':''} title="Baixar os marcados ou, sem marcados, a lista filtrada, nas colunas do Layout">${catalogBarIcons.download}Excel</button><button type="button" class="catalog-bar-button" data-pr-atualizar title="Ler de novo os Reembolsos">${catalogBarIcons.refresh}Atualizar</button>${prPode().editar?'<button type="button" class="catalog-bar-button catalog-bar-primary" data-pr-incluir title="Incluir um reembolso">+ Incluir</button>':''}<div class="catalog-bar-end">${prPode().conta?lixeira:''}<span class="catalog-bar-count" data-pr-contagem>${prContagem()}</span></div></form>`;
}

// ─── Tabela ──────────────────────────────────────────────────────────────────────────────────────
// Pedido: o número do marketplace; a dica diz a conta e a data, e o clique abre "Reembolsos do pedido" (11/12/2026: é
// lá que se inclui, estorna e gera a conta). Pedido interno (sem marketplace): "—" com o motivo. M-1050: o símbolo da
// plataforma antes do nº (a subaba não tem a coluna Plataforma); o interno, sem.
function prPedidoCelula(i){
 const dia=prDia(i.data);
 if(!i.pedido)return `<td class="pv-numero"${pvTip(`Pedido interno (conta ${i.conta||pvDash}): o número antigo não tem pedido do marketplace${dia?` · ${dia}`:''}`)}>${pvDash}</td>`;
 const copia=`<button type="button" class="pv-copiar" data-copy="${esc(i.pedido)}" title="Copiar o número do pedido" aria-label="Copiar o número do pedido ${esc(i.pedido)}">${icon('copy')}</button>`;
 return `<td class="pv-numero"><span class="pv-pedido">${prMarca(i.plataforma)}<button type="button" class="pv-link pv-num pv-mono" data-pr-pedido="${esc(i.pedido)}"${pvTip([i.conta,dia,'clique para abrir os reembolsos do pedido'].filter(Boolean).join(' · '))}>${esc(i.pedido)}</button>${copia}</span></td>`;
}
// Contas: "Gerar conta" e "A pagar"/"A receber" abrem a janela do pedido já na etapa (pv-link): a conta é gerada e
// estornada só lá, no lugar em que o reembolso é incluído (Marco, 11/12/2026). O resto é só texto.
function prContasCelula(i){
 if(!prPode().conta){
  const dica=i.estado==='gerar'?'A conta ainda não foi gerada (quem gera é o administrador)':String(i.contas_dica||'').replace(/ · clique para estornar$/,'');
  return `<td class="pr-contas"${pvTip(dica)}>${esc(i.contas||pvDash)}</td>`;
 }
 if(i.estado==='gerar')return `<td class="pr-contas"><button type="button" class="pv-link" data-pr-gerar="${esc(i.id)}"${pvTip(i.contas_dica)}>${esc(i.contas)}</button></td>`;
 if(i.estado==='pagar'||i.estado==='receber')return `<td class="pr-contas"><button type="button" class="pv-link" data-pr-estornar="${esc(i.id)}"${pvTip(i.contas_dica)}>${esc(i.contas)}</button></td>`;
 return `<td class="pr-contas"${pvTip(i.contas_dica)}>${esc(i.contas||pvDash)}</td>`;
}
function prCelula(k,i){
 if(k==='pedido')return prPedidoCelula(i);
 if(k==='valor')return `<td class="pv-right">${prValorHtml(i.valor)}</td>`;
 if(k==='contas')return prContasCelula(i);
 if(k==='observacoes'){const t=prObs(i);return `<td class="pr-obs"${pvTip(t)}><span class="pv-linha">${esc(t||pvDash)}</span></td>`;}
 if(k==='data')return `<td>${esc(prDia(i.data)||pvDash)}</td>`;
 const t=k==='centro'?i.centro:k==='situacao'?i.situacao:i.conta;
 return `<td${pvTip(t)}><span class="pv-linha">${esc(t||pvDash)}</span></td>`;
}
function prLinha(i){
 return `<tr data-pr-linha="${esc(i.id)}"><td class="pv-pick"><input type="checkbox" data-pr-pick="${esc(i.id)}" ${prPicks.has(i.id)?'checked':''} aria-label="Marcar o reembolso do pedido ${esc(i.pedido||'interno')}"></td>${prVisiveis().map(c=>prCelula(c.key,i)).join('')}<td class="pv-resto" aria-hidden="true"></td></tr>`;
}
function prTabela(){
 const cols=prVisiveis(),lista=prFiltrados();
 if(prOffset>=lista.length)prOffset=Math.max(0,Math.floor((lista.length-1)/PR_PAGE)*PR_PAGE);
 const pagina=lista.slice(prOffset,prOffset+PR_PAGE),todos=pagina.length>0&&pagina.every(i=>prPicks.has(i.id));
 const head=`<th class="pv-pick"><input type="checkbox" data-pr-pick-todos ${todos?'checked':''} aria-label="Marcar os reembolsos desta página"></th>${cols.map(c=>`<th data-column="${c.key}"${ordemTh(PR_ORDEM,c.key)}${c.key==='valor'?' class="pv-right"':''}>${esc(c.label)}</th>`).join('')}<th class="pv-resto" aria-hidden="true"></th>`;
 const vazio=pr.estado==='ok'||pr.itens.length?PR_VAZIO:pr.estado==='erro'?'':'Carregando os Reembolsos…';
 const corpo=pagina.length?pagina.map(prLinha).join(''):`<tr class="pv-vazio"><td colspan="${cols.length+2}">${esc(vazio)}</td></tr>`;
 const largura=34+cols.reduce((n,c)=>n+PR_LARGURA[c.key],0);
 return `<div class="p2-frame p2-list-frame pv-frame pr-frame" data-pr-frame><table class="p2-grid pv-grid pr-grid" data-pr-grid style="min-width:${largura}px;width:100%"><colgroup><col class="pv-col-pick">${cols.map(c=>`<col style="width:${PR_LARGURA[c.key]}px">`).join('')}<col class="pv-col-resto"></colgroup><thead><tr>${head}</tr></thead><tbody>${corpo}</tbody></table></div>`;
}
function prPaginador(){
 const total=prFiltrados().length,de=total?prOffset+1:0,ate=Math.min(prOffset+PR_PAGE,total);
 return `<div class="lst-pager pv-pager"><span>${qty(de)}–${qty(ate)} de ${qty(total)}</span><div><button type="button" class="lst-page" data-pr-pagina="-1" ${prOffset<=0?'disabled':''}>Anterior</button><button type="button" class="lst-page" data-pr-pagina="1" ${prOffset+PR_PAGE>=total?'disabled':''}>Próxima</button></div></div>`;
}
function prPagina(){
 prCarregar();
 const erro=pr.estado==='erro'?`<p class="lst-erro" role="alert">${esc(pr.erro)} <button type="button" class="lst-link" data-pr-atualizar>Tentar de novo</button></p>`:'';
 const consulta=pvConsulta();
 return `<section class="native-list pv-list pv-reembolsos${consulta?' pv-consulta':''}${pr.estado==='lendo'&&pr.itens.length?' is-loading':''}" data-pv-reembolsos>${!consulta&&pvOwnTab()?salesTabs():''}${pvSubabas()}${prBarra()}${erro}<div class="pv-split"><div class="pv-split-list">${prTabela()}${prPaginador()}</div></div></section>`;
}

// ─── Desenho ─────────────────────────────────────────────────────────────────────────────────────
const PR_FOCO_ATTRS=['data-pr-focus','data-pr-opcao','data-pr-coluna','data-pr-todas','data-pr-nenhuma','data-pr-menu','data-pr-pagina','data-pr-pick','data-pr-pick-todos','data-pr-layout-todas','data-pr-layout-nenhuma','data-pr-ordem-original','data-pr-excel','data-pr-atualizar','data-pr-incluir','data-pr-lixeira','data-pr-gerar','data-pr-estornar'];
function prFocoDe(el){
 if(!el||el===document.body||!el.getAttribute||!el.closest?.('#content'))return '';
 const attr=PR_FOCO_ATTRS.find(a=>el.hasAttribute(a));if(!attr)return '';
 return `[${attr}="${pvSel(el.getAttribute(attr))}"]${attr==='data-pr-opcao'?`[value="${pvSel(el.value)}"]`:''}`;
}
function prDesenhar(foco){
 if(!prNaTela())return;
 const a=document.activeElement,seletor=foco||prFocoDe(a);let pos=null;
 if(!foco&&seletor&&a.dataset?.prFocus)try{pos=[a.selectionStart,a.selectionEnd];}catch(_){}
 const y=window.scrollY,rolagem=document.querySelector('[data-pr-menu-box="layout"]')?.scrollTop;
 pvRender();
 const box=document.querySelector('[data-pr-menu-box="layout"]');if(box&&rolagem)box.scrollTop=rolagem;
 if(window.scrollY!==y)try{window.scrollTo(0,y);}catch(_){}
 if(!seletor)return;
 const el=document.querySelector(seletor);if(!el||el.disabled)return;
 el.focus();if(pos&&pos[0]!==null&&pos[0]!==undefined)try{el.setSelectionRange(pos[0],pos[1]);}catch(_){}
}
// Depois de cada desenho (pvAfterRender chama com a subaba Reembolsos aberta): a rolagem da moldura e o menu que
// passaria da janela volta para dentro.
function prDepois(){
 const frame=document.querySelector('[data-pr-frame]');if(frame&&prFrameLeft)frame.scrollLeft=prFrameLeft;
 const box=document.querySelector('[data-pr-menu-box]');
 if(box){box.style.transform='';const r=box.getBoundingClientRect(),w=document.documentElement.clientWidth;if(r.width&&w){let dx=0;if(r.right>w-8)dx=w-8-r.right;if(r.left+dx<8)dx=8-r.left;if(dx)box.style.transform=`translateX(${Math.round(dx)}px)`;}}
}
document.addEventListener('scroll',e=>{const t=e.target;if(t&&t.nodeType===1&&t.matches('[data-pr-frame]'))prFrameLeft=t.scrollLeft;},true);

// ─── Excel ───────────────────────────────────────────────────────────────────────────────────────
// Os marcados ou, sem marcados, a lista filtrada (todas as páginas), nas colunas do Layout. Vazio é célula vazia;
// o Valor é número (1.234,56 no Excel).
function prExcel(){
 if(prExcelOcupado)return;
 const filtrados=prFiltrados(),linhas=prPicks.size?pr.itens.filter(i=>prPicks.has(i.id)):filtrados;
 if(!linhas.length){message('Nada para baixar: nenhum reembolso com estes filtros.',true);return;}
 const cols=prVisiveis();
 const valor=(k,i)=>k==='valor'?(prTem(i.valor)?Number(i.valor):null):k==='observacoes'?prObs(i)||null:k==='data'?prDia(i.data)||null:k==='contas'?(i.contas&&i.contas!==pvDash?i.contas:null):(k==='centro'?i.centro:k==='pedido'?i.pedido:k==='situacao'?i.situacao:i.conta)||null;
 const cabeca=cols.map(c=>c.label),corpo=linhas.map(i=>cols.map(c=>valor(c.key,i)));
 const larguras={centro:22,pedido:24,situacao:20,valor:14,contas:14,observacoes:60,data:12,conta:24};
 prExcelOcupado=true;
 try{xlsxDownload(`reembolsos-${localDay()}.xlsx`,xlsxWorkbook('Reembolsos',cabeca,corpo,{widths:cols.map(c=>larguras[c.key]),money:cols.flatMap((c,n)=>c.key==='valor'?[n]:[]),left:cols.flatMap((c,n)=>c.key==='valor'?[]:[n])}));}
 catch(err){message(err?.message||'Não foi possível montar a planilha.',true);}
 finally{prExcelOcupado=false;}
}

// ─── Janelas ─────────────────────────────────────────────────────────────────────────────────────
// No molde das janelas do ERP (openProductDialog, com o visual da "Finalizar manutenção"): × no canto, o corpo, a
// linha de erro e os botões. `c` guarda o estado; `prJanelaDesenhar` troca só o corpo. Enviando, nada fecha.
let prJanela=null;
function prJanelaAbrir(id,titulo,c,classe=''){
 const d=openProductDialog(id,titulo,`<button type="button" class="pm-fin-x" data-pr-fechar aria-label="Fechar" title="Fechar">×</button><div class="pr-corpo" data-pr-corpo></div><p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer" data-pr-botoes></div>`);
 d.classList.add('pm-fin-dialog','pr-dialog');if(classe)d.classList.add(classe);d.tabIndex=-1;
 c.dialog=d;c.busy=false;prJanela=c;
 d.addEventListener('click',e=>{const t=e.target;if(c.busy)return;if(t.closest('[data-pr-fechar],[data-pr-cancelar]')){prJanelaFechar(c);return;}c.clique?.(t);});
 d.addEventListener('input',e=>c.digitou?.(e.target));
 d.addEventListener('change',e=>c.mudou?.(e.target));
 // Esc: a pergunta aberta dentro da janela (o Estornar do pedido) volta para a lista em vez de fechar; enviando,
 // nada fecha. O `cancel` é o Esc que o navegador manda à janela modal: uma tecla, uma ação só.
 let escAgora=false;
 const esc=e=>{e.preventDefault();if(escAgora||c.busy)return;escAgora=true;setTimeout(()=>{escAgora=false;},0);if(!c.esc?.())prJanelaFechar(c);};
 d.addEventListener('keydown',e=>{
  if(e.key==='Escape'){e.stopPropagation();esc(e);return;}
  if(e.key==='Enter'&&e.target.matches?.('input')){e.preventDefault();if(!c.busy&&!e.repeat)c.enter?.();} // a tecla segurada não confirma o aviso
 });
 d.addEventListener('cancel',esc);
 prJanelaDesenhar(c);
 return d;
}
// Fecha como as outras janelas do ERP (a "Finalizar manutenção"): solta as chaves do envio e tira a janela.
function prJanelaFechar(c){
 const d=c.dialog;if(prJanela===c)prJanela=null;
 if(d?.isConnected){const escopo=d.dataset.idemScope;actionKeysDrop(escopo);for(const k of [...prChaves.keys()])if(k.startsWith(`${escopo}|`))prChaves.delete(k);d.remove();}
}
function prJanelaErro(c,texto){const p=c.dialog.querySelector('.p2-dialog-error');if(!p)return;p.textContent=texto||'';p.hidden=!texto;}
function prJanelaDesenhar(c,foco=''){
 const d=c.dialog;if(!d?.isConnected)return;
 const a=document.activeElement,sel=foco||(a&&d.contains(a)&&a.dataset?.prCampo?`[data-pr-campo="${a.dataset.prCampo}"]`:'');
 d.dataset.busy=c.busy?'1':'';
 d.querySelector('[data-pr-corpo]').innerHTML=c.corpo();
 d.querySelector('[data-pr-botoes]').innerHTML=c.botoes();
 d.querySelector('[data-pr-fechar]').disabled=c.busy;
 if(c.busy){d.focus();return;}
 if(sel){const el=d.querySelector(sel);if(el&&!el.disabled)el.focus();}
}
// Recusado o CPF ou o CNPJ: o cursor vai para ele, com o número todo marcado (digitar troca tudo), e o motivo à vista.
function prVaiAoDocumento(c,err){if(/^(cpf_invalido|cnpj_invalido|documento_repetido)$/.test(err?.detalhe?.code))prVaiAoCampo(c,c.dialog.querySelector('[data-pr-campo$="documento"]'));}
// Tudo marcado: digitar troca o que estava lá em vez de colar no começo. O aviso vermelho continua à vista.
function prVaiAoCampo(c,el){
 if(!el)return;
 el.focus();el.select?.();c.dialog.querySelector('.p2-dialog-error')?.scrollIntoView?.({block:'nearest'});
}
async function prJanelaEnviar(c,fazer){
 if(c.busy)return;
 c.busy=true;prJanelaErro(c,'');prJanelaDesenhar(c);
 try{await fazer();}
 catch(err){c.busy=false;if(c.dialog.isConnected){c.recusa?.(err);prJanelaErro(c,err?.message||'Não foi possível gravar agora.');prJanelaDesenhar(c);prVaiAoDocumento(c,err);}else message(err?.message||'Não foi possível gravar agora.',true);return;}
 c.busy=false;
 // A janela que fica aberta depois de gravar (a do pedido) volta a aceitar cliques.
 if(c.dialog.isConnected)prJanelaDesenhar(c);
}
const prCampo=(rotulo,html,nota='',classe='')=>`<label class="pr-campo${classe?` ${classe}`:''}"><span>${rotulo}</span>${html}${nota?`<small>${esc(nota)}</small>`:''}</label>`;
const prLido=(rotulo,texto)=>`<div class="pr-campo is-lido"><span>${rotulo}</span><output>${texto}</output></div>`;
const prSelect=(campo,opcoes,valor,vazio='')=>`<select data-pr-campo="${campo}">${vazio?`<option value="">${esc(vazio)}</option>`:''}${opcoes.map(o=>`<option value="${esc(o.id)}" ${o.id===valor?'selected':''}>${esc(o.nome)}</option>`).join('')}</select>`;
const prInput=(campo,valor,mais='')=>`<input data-pr-campo="${campo}" value="${esc(valor??'')}" autocomplete="off" ${mais}>`;

// + Incluir (M-748, item 4; 15/12/2026): pede só o Pedido e abre a janela dele, onde está o formulário inteiro.
// Da subaba (o Pedidos inteiro) ou do "+ Reembolso" da lista de Pedidos (as equipes): `aoMudar` relê quem abriu.
function prIncluirAbrir(aoMudar=prRecarregar){
 const c={f:{pedido:''},
  corpo(){return prCampo('Pedido *',prInput('pedido',c.f.pedido,'maxlength="60" placeholder="Número do pedido no marketplace"'));},
  botoes(){return `<button type="button" class="secondary" data-pr-cancelar ${c.busy?'disabled':''}>Cancelar</button><button type="button" data-pr-ir ${c.busy?'disabled':''}>${c.busy?'Procurando…':'Continuar'}</button>`;},
  digitou(t){if(t.dataset?.prCampo)c.f[t.dataset.prCampo]=t.value;},
  clique(t){if(t.closest('[data-pr-ir]'))c.enter();},
  enter(){
   const numero=c.f.pedido.trim();
   if(!numero){prJanelaErro(c,'Digite o número do pedido.');return;}
   prJanelaEnviar(c,async()=>{
    const d=await prLerPedido(numero);
    if(!c.dialog.isConnected)return;
    prJanelaFechar(c);prPedidoAbrir(numero,aoMudar,null,d);
   });
  }};
 prJanelaAbrir('pr-incluir','Incluir reembolso',c);
}
const prLerPedido=numero=>prPedir('GET',`${PR_ROTA}/pedido?numero=${encodeURIComponent(numero)}`);

// ─── O formulário único (15/12/2026) ─────────────────────────────────────────────────────────────
// O SINAL do Valor diz o lado (Eduardo, 15/12/2026, sobre o campo "O dinheiro": "esse aqui sai porque e so colocar - 50
// para pagar, e 50 quando e receber"). Com o menos, quem recebe e como pagar são obrigatórios; sem ele, é a plataforma
// do pedido que paga. O menos esquecido viraria conta a receber: embaixo do Valor a tela diz na hora o que vai acontecer
// e, com quem recebe preenchido, o valor sem o menos não é mandado. Quem tem a conta (o Pedidos inteiro) pode escolher
// um fornecedor do cadastro; a equipe digita, e o DaVinci reaproveita o CPF/CNPJ que já conhece. O Tipo (pessoa física
// ou jurídica) sai do tamanho do documento.
const prFormNovo=()=>({valor:'',vencimento:prHoje(),observacoes:'',centro_custo_id:'',agente:'',nome:'',documento:'',forma_pagamento:'pix',chave_pix:'',banco:'',agencia:'',conta:''});
const prTipoDoc=doc=>/^\d{0,11}$/.test(String(doc).replace(/[^0-9a-z]/gi,''))?'PF':'PJ';
const PR_FORMAS=[{id:'pix',nome:'PIX'},{id:'transferencia',nome:'Transferência'}];
// '' = ainda sem número; '-' = pagar; '+' = receber. Aceita "R$ -50", "- 50" e os traços que o celular troca pelo menos.
const PR_MENOS='[-−–—‐‑]';
const prValorLimpo=v=>String(v??'').replace(/r?\s*\$|\s/gi,'');
const prSinal=v=>{const s=prValorLimpo(v);return !/\d/.test(s)?'':new RegExp(`^${PR_MENOS}`).test(s)?'-':'+';};
// As palavras da coluna Contas ("Vai receber", em cima de "Quem recebe", parecia falar do cliente).
const PR_SINAL_DICA={'':'-50 para pagar · 50 para receber','-':'A pagar','+':'A receber'},PR_SINAL_CLASSE={'':'','-':'is-paga','+':'is-recebe'};
// O CPF do cliente do pedido já vem; o nome a pessoa digita (Eduardo, 15/12/2026: "deixa para colocar o nome, e o cpf já
// vem automático"), e os dois dá para trocar. Só o digitado pela pessoa conta como "quem recebe preenchido".
const prDoc=d=>/^\d{11}$/.test(d)?`${d.slice(0,3)}.${d.slice(3,6)}.${d.slice(6,9)}-${d.slice(9)}`:pvCnpj(d);
const prDocDoCliente=c=>{const d=c.d?.pedido?.documento_do_cliente;return d?prDoc(d):'';};
// Só com a parte de quem recebe toda vazia: o CPF do cliente não entra ao lado do nome, da chave ou do banco de outra pessoa. Na volta do
// Fornecedor, o nome e o CPF que a pessoa tinha digitado (`antes`) vêm primeiro.
const prPreencher=c=>{
 const f=c.f,a=f.antes;if(['agente','nome','documento','chave_pix','banco','agencia','conta'].some(k=>String(f[k]??'').trim()))return;
 Object.assign(f,a&&(a.nome||a.documento)?a:{documento:prDocDoCliente(c)});
};
// Só o que está à vista na Forma de agora: o banco digitado antes de trocar para PIX não prende quem quer receber.
const prTemQuem=c=>{const f=c.f,auto=prDocDoCliente(c);return ['agente','nome','documento',...(f.forma_pagamento==='pix'?['chave_pix']:['banco','agencia','conta'])].some(k=>{const v=String(f[k]??'').trim();return v&&!(k==='documento'&&v===auto);});};
// Um CPF ou CNPJ que fecha a conta (a chave PIX pode ser um).
const prDocVale=v=>{
 const d=String(v??'').replace(/[\s./-]/g,'');if(!/^(\d{11}|\d{14})$/.test(d)||/^(\d)\1+$/.test(d))return false;
 return [d.length-2,d.length-1].every(n=>{let s=0;for(let i=0;i<n;i++)s+=d[i]*(d.length===11?n+1-i:(n-1-i)%8+2);return s*10%11%10===+d[n];});
};
// O CPF é o do cliente do pedido e a chave PIX é o CPF de outra pessoa: a janela avisa uma vez por chave. '' = nada a avisar.
const prChaveDeOutro=c=>{
 const f=c.f,doc=prDocDoCliente(c),so=v=>String(v??'').replace(/\D/g,'');
 return doc&&!f.agente&&f.forma_pagamento==='pix'&&so(f.documento)===so(doc)&&prDocVale(f.chave_pix)&&so(f.chave_pix)!==so(doc)?so(f.chave_pix):'';
};
// "Clique em Incluir de novo": o outro clique só vale depois de dar tempo de ler (o duplo clique confirmava sem ver).
const PR_LER_AVISO=600;
const prAvisar=(c,texto)=>{c.avisoEm=Date.now();prJanelaErro(c,`${texto} Se é isso mesmo, clique em Incluir de novo.`);};
// O lado à vista: "quem recebe" fica enquanto não há valor e também quando já foi preenchido (nada some digitado).
const prLado=c=>prSinal(c.f.valor)==='+'&&!prTemQuem(c)?'receber':'pagar';
const prPagamentoDe=f=>({tipo_pessoa:prTipoDoc(f.documento),documento:f.documento.trim(),forma_pagamento:f.forma_pagamento,...(f.forma_pagamento==='pix'?{chave_pix:f.chave_pix.trim()}:{banco:f.banco.trim(),agencia:f.agencia.trim(),conta:f.conta.trim()})});
// O fornecedor do cadastro: com dados de pagamento, nada a digitar; sem eles, completa aqui.
const prEscolhidoNoForm=c=>c.f.agente?(c.fornecedores||[]).find(x=>x.id===c.f.agente)||null:null;
const prOpcoesFornecedor=(lista,agente)=>{
 const op=f=>`<option value="${esc(f.id)}" ${f.id===agente?'selected':''}>${esc(f.nome)}</option>`;
 const com=lista.filter(f=>f.com_dados_de_pagamento),sem=lista.filter(f=>!f.com_dados_de_pagamento);
 return `${com.length?`<optgroup label="Com dados de pagamento">${com.map(op).join('')}</optgroup>`:''}${sem.length?`<optgroup label="Sem dados de pagamento: completar">${sem.map(op).join('')}</optgroup>`:''}`;
};
const prOpcoesDoForm=c=>`<option value="">Digitar os dados de quem recebe</option>${prOpcoesFornecedor(c.fornecedores||[],c.f.agente)}`;
// Os campos que faltam, na ordem da tela: [campo, nome].
function prFormFalta(c,centros){
 const f=c.f,vazio=k=>!String(f[k]??'').trim(),falta=[];
 const pede=(k,nome)=>{if(vazio(k))falta.push([k,nome]);};
 if(!prSinal(f.valor))falta.push(['valor','Valor']);
 pede('vencimento','Vencimento');
 if(centros.length>1)pede('centro_custo_id','Centro de custo');
 pede('observacoes','Observações');
 if(prSinal(f.valor)==='+')return falta;
 const escolhido=prEscolhidoNoForm(c);
 if(escolhido?.com_dados_de_pagamento)return falta;
 if(!escolhido)pede('nome','Nome de quem recebe');
 pede('documento','CPF ou CNPJ');
 if(f.forma_pagamento==='pix')pede('chave_pix','Chave PIX');else{pede('banco','Banco');pede('agencia','Agência');pede('conta','Conta');}
 return falta;
}
function prFormHtml(c,conta){
 const f=c.f,centros=c.d.centros||[];
 const centro=centros.length>1?prCampo('Centro de custo *',prSelect('centro_custo_id',centros,f.centro_custo_id,'Escolha…')):prLido('Centro de custo',esc(centros[0]?.nome||pvDash));
 const reembolso=`<div class="pr-grade">${prCampo('Valor *',prInput('valor',f.valor,'maxlength="30" placeholder="-50,00"'),PR_SINAL_DICA[prSinal(f.valor)],PR_SINAL_CLASSE[prSinal(f.valor)])}${prCampo('Vencimento *',`<input type="date" data-pr-campo="vencimento" value="${esc(f.vencimento)}">`)}${centro}${prCampo('Observações *',prInput('observacoes',f.observacoes,'maxlength="1000" placeholder="O motivo do reembolso"'),'','is-3')}</div>`;
 return `<fieldset class="pr-bloco" data-pr-bloco="incluir" ${c.busy?'disabled':''}><legend>Incluir reembolso</legend>${reembolso}<div class="pr-lado" data-pr-lado="${prLado(c)}">${prLadoHtml(c,conta)}</div></fieldset>`;
}
// Embaixo do reembolso: quem recebe (pagar) ou de quem é a conta a receber.
function prLadoHtml(c,conta){
 if(prLado(c)==='receber'){
  const de=c.d.pedido?.recebe_de;
  return `<p class="pr-nota" data-pr-recebe>${de?`A conta vai para Contas › Receber, de ${esc(de)}.`:'A plataforma deste pedido não está em Cadastros › Financeiro › Parceiro: o reembolso entra sem conta a receber.'} Para pagar a alguém, ponha o menos no valor.</p>`;
 }
 const lista=conta?prCampo('Parceiro',`<select data-pr-campo="agente" data-pr-cadastro>${prOpcoesDoForm(c)}</select>`,'','is-3'):'';
 return `<p class="pr-grade-titulo">Quem recebe <small>vai para Contas › Pagar</small></p><div class="pr-grade">${lista}<div class="pr-quem" data-pr-quem>${prQuemHtml(c)}</div></div>`;
}
// Ao digitar o Valor: muda só a frase embaixo dele e, se o lado mudou, a parte de baixo. O campo em que a pessoa está
// digitando é sempre o mesmo. O aviso vermelho de antes sai quando o sinal muda (menos o do envio sem resposta).
function prValorMudou(c){
 const campo=c.dialog.querySelector('[data-pr-campo="valor"]')?.parentElement,s=prSinal(c.f.valor);
 if(campo&&campo.querySelector('small').textContent!==PR_SINAL_DICA[s]){
  campo.querySelector('small').textContent=PR_SINAL_DICA[s];campo.classList.toggle('is-paga',s==='-');campo.classList.toggle('is-recebe',s==='+');
  if(!c.incerto)prJanelaErro(c,'');
 }
 prLadoMudou(c);
}
// A parte de baixo no lado de agora; diz se trocou. Se o campo em uso sumiu com ela, o foco vai para o Valor.
function prLadoMudou(c){
 const el=c.dialog.querySelector('[data-pr-lado]'),lado=prLado(c);if(!el||el.dataset.prLado===lado)return false;
 const usava=el.contains(document.activeElement);
 el.dataset.prLado=lado;el.innerHTML=prLadoHtml(c,c.pode().conta);if(!c.incerto)prJanelaErro(c,'');
 if(usava)c.dialog.querySelector('[data-pr-campo="valor"]')?.focus();
 return true;
}
// Os campos que dependem do Fornecedor: ao trocar, só eles são redesenhados (o seletor fica no lugar, e digitar o nome
// nele continua achando o certo).
function prQuemHtml(c){
 const f=c.f,escolhido=prEscolhidoNoForm(c),pix=f.forma_pagamento==='pix';
 return escolhido?.com_dados_de_pagamento?'<p class="pr-nota is-3" data-pr-do-cadastro>Os dados de pagamento são os do cadastro.</p>'
   :`${escolhido?'':prCampo('Nome de quem recebe *',prInput('nome',f.nome,'maxlength="200"'),prDocDoCliente(c)?'O CPF é o do cliente do pedido. Se quem recebe é outra pessoa, troque.':'','is-2')}${prCampo('CPF ou CNPJ *',prInput('documento',f.documento,'maxlength="20"'))}${prCampo('Forma *',prSelect('forma_pagamento',PR_FORMAS,f.forma_pagamento))}${pix?prCampo('Chave PIX *',prInput('chave_pix',f.chave_pix,'maxlength="140"'),'',escolhido?'':'is-2'):`${prCampo('Banco *',prInput('banco',f.banco,'maxlength="80"'))}${prCampo('Agência *',prInput('agencia',f.agencia,'maxlength="20"'))}${prCampo('Conta *',prInput('conta',f.conta,'maxlength="30"'))}`}`;
}
const PR_PAGAMENTO_VAZIO={chave_pix:'',banco:'',agencia:'',conta:''};
// O que vai ao DaVinci; faltando algo, a janela diz tudo o que falta de uma vez e nada é mandado.
function prFormCorpo(c){
 if(Date.now()-(c.avisoEm||0)<PR_LER_AVISO)return null;
 const f=c.f,sinal=prSinal(f.valor),falta=prFormFalta(c,c.d.centros||[]);
 if(falta.length){prJanelaErro(c,`Falta preencher: ${falta.map(([,nome])=>nome).join(', ')}.`);c.dialog.querySelector(`[data-pr-campo="${falta[0][0]}"]`)?.focus();return null;}
 const valor=prValorLimpo(f.valor).replace(new RegExp(`^(${PR_MENOS}|\\+)`),'');
 if(sinal==='+'&&prTemQuem(c)){prJanelaErro(c,`O valor está sem o menos, mas quem recebe está preenchido. Para pagar, digite -${valor}. Para receber, apague os dados de quem recebe.`);c.dialog.querySelector('[data-pr-campo="valor"]')?.focus();return null;}
 // A tela ainda mostrava quem recebe (apagado agora): mostra primeiro para onde vai, e só manda no outro clique.
 if(prLadoMudou(c)){prAvisar(c,'Sem o menos, o valor é a receber.');return null;}
 const conta={vencimento:f.vencimento};
 if(sinal==='-'){
  const escolhido=prEscolhidoNoForm(c),chave=prChaveDeOutro(c);
  if(chave&&c.chaveConferida!==chave){c.chaveConferida=chave;prAvisar(c,'A chave PIX parece o CPF ou CNPJ de outra pessoa.');prVaiAoCampo(c,c.dialog.querySelector('[data-pr-campo="chave_pix"]'));return null;}
  if(escolhido)conta.agente_id=escolhido.id;else conta.fornecedor_novo=f.nome.trim();
  if(!escolhido?.com_dados_de_pagamento)conta.pagamento=prPagamentoDe(f);
 }
 return {pedido:c.numero,situacao_id:null,valor:sinal==='-'?`-${valor}`:valor,observacoes:f.observacoes.trim(),centro_custo_id:f.centro_custo_id||null,conta};
}
// A lista do cadastro (só de quem tem a conta), lida uma vez por janela: serve ao formulário e à etapa "Gerar conta".
function prLerFornecedores(c){
 c.lendoFornecedores??=prPedir('GET',`${PR_ROTA}/fornecedores`).then(d=>{c.fornecedores=prComOEscolhido(c,Array.isArray(d.fornecedores)?d.fornecedores:[]);}).catch(err=>{c.lendoFornecedores=null;c.fornecedores??=[];throw err;});
 return c.lendoFornecedores;
}
// M-1104: a lista relida traz só os parceiros ativos. O escolhido na janela (no Incluir e na etapa "Gerar conta") que não
// veio nela (ficou inativo) continua como opção, selecionado, com o que a janela já sabia dele; a recusa, se houver, é a
// do servidor ao gravar.
function prComOEscolhido(c,lista){
 const ids=new Set(lista.map(f=>f.id)),antes=c.fornecedores||[];
 const ficam=[c.f?.agente,c.gerar?.agente].filter((a,k,t)=>a&&a!=='novo'&&!ids.has(a)&&t.indexOf(a)===k).map(a=>antes.find(f=>f.id===a)).filter(Boolean);
 return ficam.length?[...lista,...ficam].sort((a,b)=>String(a.nome).localeCompare(String(b.nome),'pt-BR')):lista;
}

// Gerar conta (M-750, itens 2 a 4), como ETAPA da janela do pedido, para o reembolso que JÁ existe sem conta (os
// automáticos e os de antes de 15/12/2026): a conta é gerada (e estornada) só lá (Marco, 11/12/2026: "todo processo
// por ali"); o incluído agora já entra com a dele (prForm). Valor negativo: Contas › Pagar, com o Fornecedor (só o que tem dados de pagamento; sem eles, completa
// ali; ou um novo). Positivo: Contas › Receber, com a plataforma do pedido. `c` é a janela que hospeda a etapa.
function prGerarEtapa(c,i){
 const pagar=Number(i.valor)<0;
 const g={i,pagar,vencimento:prHoje(),agente:'',fornecedores:null,lendo:pagar,f:{nome:'',tipo_pessoa:'PJ',documento:'',forma_pagamento:'pix',chave_pix:'',banco:'',agencia:'',conta:''},
  escolhido(){return g.agente&&g.agente!=='novo'?(g.fornecedores||[]).find(f=>f.id===g.agente):null;},
  completar(){const f=g.escolhido();return g.agente==='novo'||!!(f&&!f.com_dados_de_pagamento);},
  corpo(){
   const cab=`<p class="pm-fin-pedido" data-pr-sub>Gerar conta a ${pagar?'pagar':'receber'}</p>`;
   const obs=`Reembolso ${i.situacao||pvDash} · pedido ${i.pedido||'interno'}${i.chamado?` · Chamado ${i.chamado}`:''}`;
   const lidos=`${prLido('Valor',`R$ ${esc(prNum(Math.abs(Number(i.valor))))}`)}${prLido('Centro de custo',esc(i.centro||pvDash))}${prLido('Observação',esc(obs))}`;
   const venc=prCampo('Vencimento *',`<input type="date" data-pr-campo="vencimento" value="${esc(g.vencimento)}">`);
   if(!pagar){
    const sem=!i.plataforma?'<p class="pr-aviso is-erro" role="alert">Este pedido não tem plataforma (Amazon, Mercado Livre, Shopee ou TikTok Shop): não gera conta a receber.</p>':'';
    return `${cab}${prLido('Cliente',esc(i.plataforma||pvDash))}${venc}${lidos}${sem}`;
   }
   if(g.lendo)return `${cab}<p class="pr-nota">Carregando os parceiros…</p>`;
   const lista=`<select data-pr-campo="agente"><option value="">Escolha…</option><option value="novo" ${g.agente==='novo'?'selected':''}>Incluir parceiro novo</option>${prOpcoesFornecedor(g.fornecedores,g.agente)}</select>`;
   return `${cab}${prCampo('Parceiro *',lista)}${venc}${lidos}<p class="pr-aviso">${esc(PR_AVISO_FORNECEDOR)}</p><div class="pr-quem" data-pr-quem>${g.bloco()}</div>`;
  },
  bloco(){
   if(!g.completar())return '';
   const f=g.escolhido(),pix=g.f.forma_pagamento==='pix';
   const titulo=g.agente==='novo'?'Incluir parceiro':`Dados de pagamento de ${esc(f.nome)}`;
   return `<fieldset class="pr-bloco" data-pr-bloco="pagamento"><legend>${titulo}</legend>${g.agente==='novo'?prCampo('Nome *',prInput('f.nome',g.f.nome,'maxlength="200"')):''}${prCampo('Tipo',prSelect('f.tipo_pessoa',[{id:'PJ',nome:'Pessoa jurídica'},{id:'PF',nome:'Pessoa física'}],g.f.tipo_pessoa))}${prCampo('CPF / CNPJ *',prInput('f.documento',g.f.documento,'maxlength="20"'))}${prCampo('Forma *',prSelect('f.forma_pagamento',PR_FORMAS,g.f.forma_pagamento))}${pix?prCampo('Chave PIX *',prInput('f.chave_pix',g.f.chave_pix,'maxlength="140"')):`${prCampo('Banco *',prInput('f.banco',g.f.banco,'maxlength="80"'))}${prCampo('Agência *',prInput('f.agencia',g.f.agencia,'maxlength="20"'))}${prCampo('Conta *',prInput('f.conta',g.f.conta,'maxlength="30"'))}`}</fieldset>`;
  },
  // "Voltar" leva à lista do pedido: o reembolso fica como "Gerar conta".
  botoes(){const travado=c.busy||g.lendo||(!pagar&&!i.plataforma);return `<button type="button" class="secondary" data-pr-voltar ${c.busy?'disabled':''}>Voltar</button><button type="button" data-pr-ir ${travado?'disabled':''}>${c.busy?'Gerando…':'Gerar conta'}</button>`;},
  por(t){const k=t.dataset?.prCampo;if(!k)return false;if(k.startsWith('f.'))g.f[k.slice(2)]=t.value;else if(k==='agente'||k==='vencimento')g[k]=t.value;else return false;return true;},
  digitou(t){g.por(t);},
  mudou(t){
   if(!g.por(t))return;
   const k=t.dataset.prCampo;
   if(k==='agente'){const f=g.escolhido();g.f={...g.f,...PR_PAGAMENTO_VAZIO,nome:'',tipo_pessoa:f?.tipo_pessoa||'PJ',documento:f?.documento||''};prJanelaErro(c,'');const quem=c.dialog.querySelector('[data-pr-quem]');if(quem)quem.innerHTML=g.bloco();}
   if(k==='f.forma_pagamento')prJanelaDesenhar(c,'[data-pr-campo="f.forma_pagamento"]');
  },
  // O que vai ao DaVinci; faltando algo, a janela diz e nada é mandado.
  pedido(){
   if(!g.vencimento){prJanelaErro(c,'Escolha o Vencimento.');return null;}
   const corpo={vencimento:g.vencimento};
   if(pagar){
    if(!g.agente){prJanelaErro(c,'Escolha o Parceiro.');return null;}
    if(g.agente==='novo'){if(!g.f.nome.trim()){prJanelaErro(c,'Digite o Nome do parceiro.');return null;}corpo.fornecedor_novo=g.f.nome.trim();}else corpo.agente_id=g.agente;
    if(g.completar()){
     const pix=g.f.forma_pagamento==='pix';
     if(!g.f.documento.trim()||(pix?!g.f.chave_pix.trim():!(g.f.banco.trim()&&g.f.agencia.trim()&&g.f.conta.trim()))){prJanelaErro(c,`${PR_AVISO_FORNECEDOR}: complete o CPF / CNPJ e a forma de pagamento.`);return null;}
     corpo.pagamento={tipo_pessoa:g.f.tipo_pessoa,documento:g.f.documento.trim(),forma_pagamento:g.f.forma_pagamento,...(pix?{chave_pix:g.f.chave_pix.trim()}:{banco:g.f.banco.trim(),agencia:g.f.agencia.trim(),conta:g.f.conta.trim()})};
    }
   }
   return corpo;
  }};
 if(pagar)prLerFornecedores(c).then(()=>{g.fornecedores=c.fornecedores;}).catch(err=>{g.fornecedores=[];if(c.gerar===g)prJanelaErro(c,err?.message||'Não foi possível ler os parceiros.');}).finally(()=>{g.lendo=false;if(c.gerar===g)prJanelaDesenhar(c,'[data-pr-campo="agente"]');});
 return g;
}
// A subaba só leva até a janela do pedido, já na etapa: gerar a conta (`gerar`) ou estornar a conta (`conta`).
// M-913: o Filtrar do Reembolso, no Pedidos, também lê de novo.
const prRecarregar=()=>{prCarregar(true);prDesenhar();if(typeof pvTodosVelho==='function')pvTodosVelho('reembolso');};
function prContaNoPedido(o){
 const i=pr.itens.find(x=>x.id===(o.gerar||o.conta));if(!i)return;
 prPedidoAbrir(i.pedido||i.pedido_interno||'',prRecarregar,{...o,item:i});
}

// A lixeira (M-748, item 5): tira as linhas marcadas "—" e "Gerar conta"; a com conta aberta e a Finalizada ficam,
// com o motivo de cada uma.
function prLixeiraAbrir(){
 const ids=pr.itens.filter(i=>prPicks.has(i.id)&&prPassa(i)).map(i=>i.id);
 if(!ids.length){message('Marque os reembolsos a excluir.',true);return;}
 const c={corpo(){return `<p class="pr-pergunta">Excluir ${plural(ids.length,'reembolso marcado','reembolsos marcados')}? Só saem os que mostram “—” ou “Gerar conta”: com conta aberta, estorne a conta antes; o Pago e o Finalizado não podem ser excluídos.</p>`;},
  botoes(){return `<button type="button" class="secondary" data-pr-cancelar ${c.busy?'disabled':''}>Cancelar</button><button type="button" data-pr-ir ${c.busy?'disabled':''}>${c.busy?'Excluindo…':'Excluir'}</button>`;},
  clique(t){if(t.closest('[data-pr-ir]'))prJanelaEnviar(c,async()=>{
   const d=await prPedir('POST',`${PR_ROTA}/excluir-varios`,{ids});
   const fora=new Set((d.excluidos||[]).map(String)),recusados=Array.isArray(d.recusados)?d.recusados:[];
   pr.itens=pr.itens.filter(i=>!fora.has(i.id));for(const id of fora)prPicks.delete(id);
   prJanelaFechar(c);
   const motivos=[...new Set(recusados.map(r=>r.motivo).filter(Boolean))].join(' ');
   message(`${plural(fora.size,'reembolso excluído','reembolsos excluídos')}${recusados.length?` · ${plural(recusados.length,'ficou','ficaram')}: ${motivos}`:''}`,recusados.length>0&&!fora.size);
   prDesenhar();
  });}};
 prJanelaAbrir('pr-lixeira','Excluir reembolsos',c);
}

// ─── A janela "Reembolsos do pedido <nº>" (M-751), aberta pela célula Reembolso da lista de Pedidos ───
// Lista (Situação | Valor | Contas | Observações | ação) com a linha Soma; embaixo, o formulário "Incluir reembolso",
// que já leva a conta (prForm). É aqui, e só aqui, que a conta é gerada e estornada (Marco, 11/12/2026): "Gerar conta"
// e "A pagar"/"A receber" da lista abrem a etapa de cada linha; a subaba Reembolsos abre esta janela já na etapa
// (`abrir`), e o + Incluir, com o pedido que ela acabou de ler (`dados`). O Estornar da última coluna APAGA o reembolso novo
// ainda sem conta. Esc numa etapa volta para a lista.
function prPedidoAbrir(numero,aoMudar,abrir=null,dados=null){
 const c={numero,d:null,lendo:true,erro:'',estornar:null,gerar:null,conta:null,feito:'',incerto:'',fornecedores:null,f:prFormNovo(),
  // O que a pessoa pode neste pedido: o DaVinci diz na resposta (as equipes de venda não têm a conta).
  pode(){return prPodeDe(c.d)||prPode();},
  item(id){return (c.d?.itens||[]).find(x=>x.id===id)||pr.itens.find(x=>x.id===id)||null;},
  acao(i){return i.estado==='gerar'&&c.pode().editar?`<button type="button" class="pm-fin-botao" data-pr-estornar-um="${esc(i.id)}">Estornar</button>`:i.estado==='finalizado'?'Pago':i.antigo?'Antigo':'';},
  contas(i){
   if(!c.pode().conta)return `<td${pvTip(i.estado==='gerar'?'A conta ainda não foi gerada (quem gera é o administrador)':String(i.contas_dica||'').replace(/ · clique para estornar$/,' · para corrigir, peça a um administrador'))}>${esc(i.contas||pvDash)}</td>`;
   if(i.estado==='gerar')return `<td><button type="button" class="pv-link" data-pr-gerar-um="${esc(i.id)}"${pvTip(i.contas_dica)}>${esc(i.contas)}</button></td>`;
   if(i.estado==='pagar'||i.estado==='receber')return `<td><button type="button" class="pv-link" data-pr-conta-um="${esc(i.id)}"${pvTip(i.contas_dica)}>${esc(i.contas)}</button></td>`;
   return `<td${pvTip(i.contas_dica)}>${esc(i.contas||pvDash)}</td>`;
  },
  // Abre a etapa de uma linha: gerar a conta (a linha "Gerar conta") ou estornar a conta (a com conta aberta).
  etapa(o){
   const i=o&&(c.item(o.gerar||o.conta)||o.item);if(!i||!c.pode().conta)return;
   if(o.gerar&&i.estado==='gerar')c.gerar=prGerarEtapa(c,i);
   else if(o.conta&&(i.estado==='pagar'||i.estado==='receber'))c.conta=i.id;
  },
  corpo(){
   if(c.lendo)return '<p class="pr-nota">Carregando os reembolsos do pedido…</p>';
   if(c.gerar)return c.gerar.corpo();
   if(c.conta){const i=c.item(c.conta);return `<p class="pr-pergunta">A conta de ${esc(i?.conta_de||pvDash)} sai de Contas › ${i?.estado==='receber'?'Receber':'Pagar'} e o reembolso volta para Gerar conta.</p>`;}
   const feito=c.feito?`<p class="pr-nota" data-pr-feito role="status">${esc(c.feito)}</p>`:'';
   // Gravou e só a releitura falhou: a janela diz que gravou, para ninguém lançar de novo.
   if(!c.d)return `${feito}<p class="pr-aviso is-erro" role="alert">${esc(c.feito?'Não consegui reler a lista agora: feche e abra de novo.':c.erro||'Não foi possível ler os reembolsos do pedido.')}</p>`;
   const itens=c.d.itens||[];
   if(c.estornar){
    const i=itens.find(x=>x.id===c.estornar),depois=itens.filter(x=>x.id!==c.estornar&&prTem(x.valor)).reduce((n,x)=>n+Number(x.valor),0),resta=itens.some(x=>x.id!==c.estornar&&prTem(x.valor));
    return `<p class="pr-pergunta">O reembolso ainda não foi pago: ele sai do pedido e da subaba Reembolsos. A soma da coluna Reembolso passa a ${resta?esc(prNum(depois)):pvDash}.</p><p class="pr-nota">${esc(i?.situacao||pvDash)} · ${i&&prTem(i.valor)?esc(prNum(i.valor)):pvDash}</p>`;
   }
   const p=c.pode(),pode=itens.some(i=>i.estado==='gerar'),comConta=itens.some(i=>i.estado==='pagar'||i.estado==='receber');
   const sub=!p.editar?(itens.length?plural(itens.length,'reembolso','reembolsos'):'Sem reembolso'):itens.length?`${plural(itens.length,'reembolso','reembolsos')} · ${pode?'o novo que não foi pago pode ser estornado':comConta?(p.conta?'para desfazer, estorne a conta antes':'para corrigir, peça a um administrador'):'nada a estornar (só os novos não pagos)'}`:'Sem reembolso: inclua abaixo';
   const linhas=itens.map(i=>`<tr><td>${esc(i.situacao||pvDash)}</td><td class="pv-right">${prValorHtml(i.valor)}</td>${c.contas(i)}<td>${esc(prObs(i)||pvDash)}</td><td>${c.acao(i)}</td></tr>`).join('');
   const tabela=itens.length?`<table class="pm-fin-tabela pr-tabela"><thead><tr><th>Situação</th><th class="pv-right">Valor</th><th>Contas</th><th>Observações</th><th></th></tr></thead><tbody>${linhas}</tbody><tfoot><tr><td>Soma</td><td class="pv-right">${prValorHtml(itens.some(i=>prTem(i.valor))?c.d.soma:null)}</td><td colspan="3"></td></tr></tfoot></table>`:'';
   return `<p class="pm-fin-pedido" data-pr-sub>${esc(sub)}</p>${feito}${tabela}${p.editar?prFormHtml(c,p.conta):''}`;
  },
  botoes(){
   const off=c.busy?'disabled':'';
   if(c.gerar)return c.gerar.botoes();
   if(c.conta||c.estornar)return `<button type="button" class="secondary" data-pr-voltar ${off}>Voltar</button><button type="button" data-pr-ir ${off}>${c.busy?'Estornando…':'Estornar'}</button>`;
   if(c.d&&!c.pode().editar)return `<button type="button" class="secondary" data-pr-cancelar ${off}>Fechar</button>`;
   return `<button type="button" class="secondary" data-pr-cancelar ${off}>Cancelar</button><button type="button" data-pr-ir ${c.busy||!c.d?'disabled':''}>${c.busy?'Incluindo…':'Incluir'}</button>`;
  },
  digitou(t){if(c.gerar){c.gerar.digitou(t);return;}const k=t.dataset?.prCampo;if(!k)return;c.f[k]=t.value;if(k==='valor')prValorMudou(c);},
  mudou(t){
   if(c.gerar){c.gerar.mudou(t);return;}
   const k=t.dataset?.prCampo;if(!k)return;
   if(k==='agente'&&!c.f.agente)c.f.antes={nome:c.f.nome,documento:c.f.documento};
   c.f[k]=t.value;
   if(k==='valor')prValorMudou(c);
   // O fornecedor sem dados de pagamento traz o documento do cadastro para completar. Trocar de pessoa apaga o resto: a
   // chave digitada para uma não pode ir no cadastro da outra.
   if(k==='agente'){
    Object.assign(c.f,PR_PAGAMENTO_VAZIO,{nome:'',documento:prEscolhidoNoForm(c)?.documento||''});prPreencher(c);if(!c.incerto)prJanelaErro(c,'');
    const quem=c.dialog.querySelector('[data-pr-quem]');if(quem)quem.innerHTML=prQuemHtml(c);
   }
   // Só os campos de quem recebe: a chave dá lugar ao banco (e volta), e o resto da janela não se mexe.
   if(k==='forma_pagamento'){
    if(!c.incerto)prJanelaErro(c,'');
    const quem=c.dialog.querySelector('[data-pr-quem]');if(quem){quem.innerHTML=prQuemHtml(c);quem.querySelector('[data-pr-campo="forma_pagamento"]')?.focus();}
   }else if(k!=='valor')prLadoMudou(c); // apagou quem recebe, com o valor sem o menos: é a receber
  },
  esc(){if(!c.estornar&&!c.gerar&&!c.conta)return false;c.estornar=null;c.gerar=null;c.conta=null;prJanelaErro(c,'');prJanelaDesenhar(c);return true;},
  async ler(lido=null){
   try{c.d=lido||await prLerPedido(c.numero);c.erro='';}
   catch(err){c.d=null;c.erro=err?.message||'';}
   c.lendo=false;prPreencher(c);
   // M-1050 (Prévia 185): o título com o símbolo + o nº da plataforma; o aria-label com o nome + o nº. O interno (sem
   // plataforma) fica "Reembolsos do pedido 305555", sem símbolo. A chave da leitura segue o c.numero.
   const titulo=c.dialog.querySelector('h2');
   if(titulo&&c.d){
    const pe=c.d.pedido||{},s={channel:prCanal(pe.plataforma),plataforma:pe.plataforma||'',number:pe.pedido||'',bling_number:pe.numero||c.numero};
    titulo.innerHTML=`Reembolsos do pedido ${pvPedidoHtml(s)}`;c.dialog.setAttribute('aria-label',`Reembolsos do pedido ${pvPedidoTexto(s)}`);
   }
   if(c.d&&c.pode().conta&&c.pode().editar)prLerFornecedores(c).then(()=>{
    // Só a lista: quem já está digitando não perde o lugar. Os campos de baixo mudam só se o escolhido mudou (ganhou os
    // dados de pagamento na etapa "Gerar conta", ou saiu do cadastro).
    const s=c.dialog.querySelector('[data-pr-cadastro]'),quem=c.dialog.querySelector('[data-pr-quem]');if(!s)return;
    const sumiu=!!c.f.agente&&!prEscolhidoNoForm(c);if(sumiu){c.f.agente='';prPreencher(c);}
    s.innerHTML=prOpcoesDoForm(c);
    if(quem&&(sumiu||!!quem.querySelector('[data-pr-do-cadastro]')!==!!prEscolhidoNoForm(c)?.com_dados_de_pagamento))quem.innerHTML=prQuemHtml(c);
   }).catch(()=>{});
  },
  // Sem saber se gravou: a lista do pedido e a tela de trás mostram o que está no DaVinci (se a leitura falhar, fica a de antes).
  async reler(){const d=await prLerPedido(c.numero).catch(()=>null);if(d)c.d=d;pr={...pr,estado:''};aoMudar?.();},
  async depois(){await c.ler();prJanelaDesenhar(c);pr={...pr,estado:''};aoMudar?.();},
  // A conta gerada ou estornada: a janela volta para a lista do pedido com o que foi feito escrito nela. Sem a
  // lista (o pedido que o DaVinci não achou, aberto pela subaba), fecha e o aviso fica na tela.
  async fim(texto){
   c.estornar=null;c.gerar=null;c.conta=null;message(texto);
   if(!c.d){prJanelaFechar(c);pr={...pr,estado:''};aoMudar?.();return;}
   c.feito=texto;c.lendoFornecedores=null;await c.depois();
  },
  clique(t){
   const g=t.closest('[data-pr-gerar-um]'),k=t.closest('[data-pr-conta-um]'),um=t.closest('[data-pr-estornar-um]');
   if(g||k||um){
    c.feito='';prJanelaErro(c,'');
    if(g)c.etapa({gerar:g.dataset.prGerarUm});else if(k)c.etapa({conta:k.dataset.prContaUm});else c.estornar=um.dataset.prEstornarUm;
    prJanelaDesenhar(c,g?'[data-pr-campo="vencimento"]':'[data-pr-voltar]');return;
   }
   if(t.closest('[data-pr-voltar]')){c.esc();return;}
   if(t.closest('[data-pr-ir]'))c.enter();
  },
  enter(){
   if(c.gerar){
    const g=c.gerar,corpo=g.pedido();if(!corpo)return;
    prJanelaEnviar(c,async()=>{const d=await prPedir('POST',`${PR_ROTA}/${encodeURIComponent(g.i.id)}/conta`,corpo);await c.fim(d.aviso||'Conta gerada.');});
    return;
   }
   if(c.conta){
    const id=c.conta;
    prJanelaEnviar(c,async()=>{await prPedir('DELETE',`${PR_ROTA}/${encodeURIComponent(id)}/conta`);await c.fim('Conta estornada: o reembolso voltou para “Gerar conta”.');});
    return;
   }
   if(!c.d||!c.pode().editar)return;
   if(c.estornar){
    const id=c.estornar;
    prJanelaEnviar(c,async()=>{await prPedir('DELETE',`${PR_ROTA}/${encodeURIComponent(id)}`);c.estornar=null;c.feito='Reembolso estornado.';await c.depois();});
    return;
   }
   const corpo=prFormCorpo(c);if(!corpo)return;
   const envio=JSON.stringify(corpo);
   prJanelaEnviar(c,async()=>{
    // O envio de antes ficou sem resposta e este já é outro: primeiro a lista de agora, para ninguém lançar dois.
    if(c.incerto&&c.incerto!==envio){c.incerto='';await c.reler();throw new Error('O envio anterior pode ter sido gravado: confira a lista acima. Se ele não está lá, clique em Incluir de novo.');}
    c.incerto='';
    let novo;
    try{novo=await prPedir('POST',PR_ROTA,corpo,c.dialog.dataset.idemScope);}
    catch(err){if(err.incerto){c.incerto=envio;await c.reler();}throw err;}
    // O reembolso e a conta entraram juntos: o formulário volta vazio e a janela diz o que foi feito.
    c.f=prFormNovo();c.feito=novo?.aviso||'Reembolso incluído.';c.lendoFornecedores=null;message(c.feito);
    await c.depois();c.dialog.scrollTop=0;
   });
  }};
 const d=prJanelaAbrir('pr-pedido',`Reembolsos do pedido ${esc(numero)}`,c,'pr-pedido-dialog');
 c.ler(dados).finally(()=>{c.etapa(abrir);prJanelaDesenhar(c,abrir||!dados?'':'[data-pr-campo="valor"]');});
 return d;
}

// ─── Cliques, caixinhas e campos da subaba ───────────────────────────────────────────────────────
function prMudouFiltro(){prOffset=0;prDesenhar();}
document.addEventListener('submit',e=>{if(e.target?.matches?.('[data-pr-bar]'))e.preventDefault();});
document.addEventListener('click',e=>{
 if(!prNaTela())return;
 const t=e.target;
 if(t.closest('dialog'))return;
 const fechou=!!prMenu&&!t.closest('[data-pr-menu-wrap]');
 if(fechou)prMenu='';
 const menu=t.closest('[data-pr-menu]');
 if(menu){const k=menu.dataset.prMenu;prMenu=prMenu===k?'':k;prDesenhar();return;}
 const todas=t.closest('[data-pr-todas]'),nenhuma=t.closest('[data-pr-nenhuma]');
 if(todas||nenhuma){const k=(todas||nenhuma).dataset[todas?'prTodas':'prNenhuma'];prMarcados[k].clear();if(todas)prOpcoes(k).forEach(([v])=>prMarcados[k].add(v));prMudouFiltro();return;}
 if(t.closest('[data-pr-layout-todas]')){prColunaMarca(prColunas.map(c=>c.key),true);prDesenhar('[data-pr-layout-todas]');return;}
 if(t.closest('[data-pr-layout-nenhuma]')){prColunaMarca(prColunas.map(c=>c.key),false);prDesenhar('[data-pr-layout-nenhuma]');return;}
 const pagina=t.closest('[data-pr-pagina]');
 if(pagina&&!pagina.disabled){prOffset=Math.max(0,prOffset+Number(pagina.dataset.prPagina)*PR_PAGE);prDesenhar();return;}
 if(t.closest('[data-pr-picks-limpar]')){prPicks.clear();prDesenhar();return;}
 if(t.closest('[data-pr-excel]')){prExcel();return;}
 if(t.closest('[data-pr-atualizar]')){prMenu='';prCarregar(true);prDesenhar();return;}
 if(t.closest('[data-pr-incluir]')){if(fechou)prDesenhar();prIncluirAbrir();return;}
 if(t.closest('[data-pr-lixeira]')){if(fechou)prDesenhar();prLixeiraAbrir();return;}
 const doPedido=t.closest('[data-pr-pedido]');
 if(doPedido){if(fechou)prDesenhar();prPedidoAbrir(doPedido.dataset.prPedido,prRecarregar);return;}
 // "Gerar conta" e "A pagar"/"A receber": a conta é gerada e estornada na janela do pedido.
 const gerar=t.closest('[data-pr-gerar]'),estornar=t.closest('[data-pr-estornar]');
 if(gerar||estornar){if(fechou)prDesenhar();prContaNoPedido(gerar?{gerar:gerar.dataset.prGerar}:{conta:estornar.dataset.prEstornar});return;}
 if(fechou)prDesenhar();
});
document.addEventListener('change',e=>{
 if(!prNaTela())return;
 const t=e.target;if(t.closest?.('dialog'))return;
 if(t.matches?.('[data-pr-opcao]')){const alvo=prMarcados[t.dataset.prOpcao];if(t.checked)alvo.add(t.value);else alvo.delete(t.value);prMudouFiltro();return;}
 if(t.matches?.('[data-pr-coluna]')){prColunaMarca([t.dataset.prColuna],t.checked);prDesenhar();return;}
 if(t.matches?.('[data-pr-pick]')){if(t.checked)prPicks.add(t.dataset.prPick);else prPicks.delete(t.dataset.prPick);prDesenhar();return;}
 if(t.matches?.('[data-pr-pick-todos]')){const pagina=prFiltrados().slice(prOffset,prOffset+PR_PAGE);for(const i of pagina){if(t.checked)prPicks.add(i.id);else prPicks.delete(i.id);}prDesenhar();}
});
document.addEventListener('input',e=>{
 if(!prNaTela())return;
 const t=e.target;
 if(t.matches?.('[data-pr-busca]')){prBusca=t.value;prOffset=0;prDesenhar();}
});
document.addEventListener('keydown',e=>{
 if(!prNaTela()||e.target.closest?.('dialog'))return;
 if(e.key==='Escape'&&prMenu){const era=prMenu;prMenu='';prDesenhar(`[data-pr-menu="${era}"]`);}
});
