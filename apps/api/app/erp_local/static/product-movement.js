'use strict';
// M-256 (02/12/2026): Estoque (antigo Produtos 2) › aba "Movimentação", depois de "Produtos". Pedido
// do dono: "Crie a opção Movimentação ao lado de Produtos" — só produtos simples, com Conferido, quem
// inseriu a entrada e todos os pedidos da saída. Aprovado na Prévia 72.
//
// De onde vem: SÓ do DaVinci, com o cookie da pessoa (contrato da M-253, itens 1–3):
//   GET /api/estoque/movimentacao?de=AAAA-MM-DD&ate=AAAA-MM-DD            → uma linha por SKU
//   GET /api/estoque/movimentacao/entradas?sku=&de=&ate=                   → quadro "Entradas"
//   GET /api/estoque/movimentacao/saidas?sku=&de=&ate=                     → quadro "Saídas"
//   POST /api/estoque/check?section=estoque&reference_id=SKU&reference_date=DIA&conferido=true|false
// Nada do state do ERP, nada de /api/erp-local nem de /api/produto-* (quem um dia entrar só por esta
// aba, pela tag — outro pedido —, não terá nada disso). Por isso a aba tem estado, cliques (data-mov-…)
// e redesenho próprios, como a Anúncios: as classes visuais são as da lista Produtos (catalog-bar…,
// p2-grid, p2-list, p2-layout…, p2-split, p2-side), os atributos não.
//
// A lista é lida ao entrar na aba, ao mudar a Data e no Atualizar (a resposta atrasada é ignorada). O
// redesenho de cada minuto do modo consulta não relê: só quando o dia vira com um atalho da Data
// marcado; e não perde o foco, o menu aberto nem o quadro. Busca, filtros, Layout, páginas e Excel
// trabalham sobre as linhas já lidas.
// M-300 (02/12/2026): e sozinha, quando a rota leve do saldo traz um SKU da lista (fim do arquivo).

// ─── Datas pelo dia de Brasília ──────────────────────────────────────────────────────────────────
// "Uma função só" com o Pedidos 2 (M-257, publicada antes): os atalhos Hoje / Últimos 7 dias / Últimos
// 30 dias e a conta dos dias são os do app.js — PERIODO_ATALHOS, hojeBrasilia() (o dia em
// America/Sao_Paulo em qualquer computador, nunca o localDay()), diasAntes(dia,n) (pela data, sem
// hora), periodoDoAtalho(chave) → {de,ate} e periodoCaixinhas(attr,marcado), dentro de um
// .catalog-bar-options.pv-data-atalhos (as caixinhas da barra, regra no bling-layout.css). Este arquivo
// carrega ANTES do app.js: só chamar essas funções de dentro de funções, nunca no topo daqui.
const DATA_DIA=/^\d{4}-\d{2}-\d{2}$/;
const dataDiaExiste=dia=>DATA_DIA.test(String(dia||''))&&diasAntes(dia,0)===dia;
// 'AAAA-MM-DD' → 'DD/MM/AAAA'.
const dataDiaBr=dia=>DATA_DIA.test(String(dia||''))?dia.split('-').reverse().join('/'):'';

// ─── Estado da aba (só na memória: zera ao recarregar, menos as colunas do Layout) ────────────────
const MOV_ERRO='Não foi possível ler a movimentação.',MOV_TRACO='—',MOV_PAGINA=100,MOV_DESC_MIN=220,MOV_SEM='__sem';
const MOV_DICA_DIAS='Escolha um dia para conferir';
// M-258: perdeu a tag, a permissão ou foi suspenso (o servidor responde 401/403): a lista some.
const MOV_SEM_ACESSO='Você não tem acesso à Movimentação.',MOV_SEM_EDITAR='Sem permissão para conferir';
const movSo=()=>typeof erpNivel!=='undefined'&&erpNivel==='movimentacao';
const movSemAcessoStatus=s=>s===401||s===403;
const MOV_SEM_ACESSO_CODIGOS=['not_active','no_stock_tag','tag_not_allowed'];
// A Data abre em "Hoje"; o atalho marcado refaz De e Até a cada leitura (o dia vira).
let movAtalho='hoje',movDe='',movAte='',movInvalida=false;
// A lista: as linhas lidas (null = ainda não), o período delas (movLido), a chave pedida, o erro.
let movRows=null,movLido=null,movChave=null,movSeq=0,movCarregando=false,movErro='';
let movQuery='',movOffset=0,movMenu='',movNaTelaAntes=false,movFoco=null,movFrameLeft=0;
// Filtros da barra: o que foi DESMARCADO (tudo marcado = sem filtro; nada marcado = nenhuma linha).
const movFiltroNomes={estoque:'Estoque',tag:'Tags',categoria:'Categoria',situacao:'Situação'};
let movOff={estoque:new Set(),tag:new Set(),categoria:new Set(),situacao:new Set()};
// O quadro da direita: {tipo:'entradas'|'saidas', sku, de, ate, linhas (null = lendo), erro}.
let movQuadro=null,movQuadroSeq=0;
// Os SKUs com o Conferido indo ao servidor (a caixinha fica travada).
const movConferindo=new Set();
const movNaTela=()=>typeof page!=='undefined'&&page==='products'&&!editingProduct&&productsView==='movimentacao';

// ─── Colunas e Layout (a escolha fica neste navegador, chave própria) ─────────────────────────────
// [chave, nome no Layout, cabeçalho, largura em px]. A Descrição fica sempre, à esquerda, com o resto
// (nunca menos de 220px; a tabela rola para o lado dentro da moldura).
const movColunas=[
 ['produto_modelo','Produto modelo','Produto modelo',140],['cor','Cor','Cor',110],['code','Código (SKU)','Código',150],
 ['entrada','Entrada','Entrada',90],['saida','Saída','Saída',90],['saldo','Saldo','Saldo',90],['reserva','Reserva','Reserva',90],
 ['conferido','Conferido','Conferido',100],
].map(([key,label,head,width])=>({key,label,head,width}));
const MOV_COLUNAS_KEY='erp.produtos2.movimentacao.colunas';
let movColunaEscolha=null;
function movColunaVista(key){
 if(!movColunaEscolha){movColunaEscolha={};try{const s=JSON.parse(localStorage.getItem(MOV_COLUNAS_KEY)||'{}');if(s&&typeof s==='object')for(const c of movColunas)if(typeof s[c.key]==='boolean')movColunaEscolha[c.key]=s[c.key];}catch(_){}}
 return movColunaEscolha[key]??true;
}
function movColunasMarcar(keys,vista){
 movColunaVista('');for(const k of keys)movColunaEscolha[k]=vista;
 try{localStorage.setItem(MOV_COLUNAS_KEY,JSON.stringify(Object.fromEntries(movColunas.map(c=>[c.key,movColunaVista(c.key)]))));}catch(_){}
}
const movColunasVisiveis=()=>movColunas.filter(c=>movColunaVista(c.key));

// ─── As linhas ───────────────────────────────────────────────────────────────────────────────────
const movTexto=v=>v===null||v===undefined?'':String(v).trim();
const movNum=v=>{const n=Number(v);return Number.isFinite(n)?n:0;};
// A resposta: a lista, ou um objeto com ela (o servidor é de outro pedido; aceita os dois jeitos).
function movListaDe(d,...nomes){
 if(Array.isArray(d))return d;
 for(const k of [...nomes,'data','rows','itens','linhas'])if(Array.isArray(d?.[k]))return d[k];
 return null;
}
function movLinha(r){
 return {sku:movTexto(r?.sku),nome:movTexto(r?.nome),descricao:movTexto(r?.descricao)||movTexto(r?.nome),produto_modelo:movTexto(r?.produto_modelo),
  cor:movTexto(r?.cor),categoria:movTexto(r?.categoria),situacao:movTexto(r?.situacao),tag:movTexto(r?.tag),
  entrada:Math.abs(movNum(r?.entrada)),saida:Math.abs(movNum(r?.saida)),saldo:movNum(r?.saldo),reserva:movNum(r?.reserva),conferido:r?.conferido===true};
}
// Por Código, com o número na ordem (b001.8 antes de b001.12).
const movOrdem=(a,b)=>a.sku.localeCompare(b.sku,'pt-BR',{numeric:true})||(a.sku<b.sku?-1:a.sku>b.sku?1:0);
const movLinhaDo=sku=>(movRows||[]).find(r=>r.sku===sku)||null;

// Filtros como os da lista Produtos, com as opções que as linhas têm. Estoque pelo Saldo.
function movOpcoes(key){
 if(key==='estoque')return [['N','Negativo'],['P','Positivo'],['Z','Zerado']];
 const vistos=new Set();let vazio=false;
 for(const r of movRows||[]){const v=r[key];if(v)vistos.add(v);else vazio=true;}
 const nenhum=key==='tag'?'Sem tag':key==='categoria'?'Sem categoria':'(em branco)';
 return [...[...vistos].sort((a,b)=>a.localeCompare(b,'pt-BR')).map(v=>[v,v]),...(vazio?[[MOV_SEM,nenhum]]:[])];
}
const movFatia=(r,key)=>key==='estoque'?(r.saldo<0?'N':r.saldo>0?'P':'Z'):r[key]||MOV_SEM;
function movFiltradas(){
 const q=movQuery.trim().toLowerCase(),ligados=Object.keys(movOff).filter(k=>movOff[k].size);
 return (movRows||[]).filter(r=>(!q||`${r.sku} ${r.nome} ${r.descricao}`.toLowerCase().includes(q))&&ligados.every(k=>!movOff[k].has(movFatia(r,k))));
}

// ─── Leitura ─────────────────────────────────────────────────────────────────────────────────────
const movLer=url=>fetch(url,{credentials:'same-origin',headers:{Accept:'application/json'}});
function movPeriodoValido(de,ate){return dataDiaExiste(de)&&dataDiaExiste(ate)&&de<=ate&&ate<=hojeBrasilia();}
// O atalho marcado refaz De e Até pelo dia de agora; se mudou (o dia virou), o quadro fecha.
function movRecalcula(){
 const p=movAtalho&&periodoDoAtalho(movAtalho);
 if(!p||p.de===movDe&&p.ate===movAte)return false;
 movDe=p.de;movAte=p.ate;movOffset=0;movQuadroFechar();return true;
}
// Chamado a cada desenho da aba: só lê quando o período mudou (ou foi pedido de novo).
function movEnsure(){
 movRecalcula();
 movInvalida=!movPeriodoValido(movDe,movAte);
 if(movInvalida){movSeq++;movChave=null;movCarregando=false;movRows=null;movLido=null;movErro='';movQuadroFechar();return;}
 const chave=`${movDe}|${movAte}`;
 if(chave===movChave)return;
 // Outro período: a lista de antes sai (não serve para conferir este); no Atualizar ela fica até a nova chegar.
 if(!movLido||movLido.de!==movDe||movLido.ate!==movAte){movRows=null;movLido=null;}
 movLerLista(movDe,movAte);
}
async function movLerLista(de,ate){
 movChave=`${de}|${ate}`;const seq=++movSeq;movCarregando=true;movErro='';
 let linhas=null,semAcesso=false;
 try{
  const r=await movLer(`/api/estoque/movimentacao?${new URLSearchParams({de,ate})}`),d=await r.json().catch(()=>null);
  linhas=r.ok?movListaDe(d,'produtos'):null;semAcesso=movSemAcessoStatus(r.status);
 }catch(_){linhas=null;}
 if(seq!==movSeq)return;
 movCarregando=false;
 if(semAcesso){movSemAcesso();movRender();return;}
 if(linhas){
  movRows=linhas.map(movLinha).filter(r=>r.sku).sort(movOrdem);movLido={de,ate};movErro='';
  const n=movFiltradas().length;if(movOffset>=n)movOffset=n?Math.floor((n-1)/MOV_PAGINA)*MOV_PAGINA:0;
 }else{movRows=null;movLido=null;movErro=MOV_ERRO;movQuadroFechar();}
 movRender();
}
// Atualizar: relê a lista e o quadro aberto (com o atalho, De e Até do dia de agora).
function movAtualizar(){
 movRecalcula();movChave=null;
 if(movQuadro&&movPeriodoValido(movDe,movAte))movQuadroLer();
 movRender();
}

// ─── Quadro da direita (Entradas / Saídas de um SKU), só leitura ──────────────────────────────────
function movQuadroFechar(){movQuadro=null;movQuadroSeq++;}
// M-258: sem acesso, a lista e o quadro saem e fica só o aviso (sem "Tentar de novo": não é falha).
function movSemAcesso(){movSeq++;movRows=null;movLido=null;movCarregando=false;movErro=MOV_SEM_ACESSO;movQuadroFechar();}
function movQuadroAbrir(tipo,sku){
 if(movQuadro&&movQuadro.tipo===tipo&&movQuadro.sku===sku){movQuadroFechar();movRender();return;}
 if(!movLido)return;
 movQuadro={tipo,sku,de:movLido.de,ate:movLido.ate,linhas:null,erro:''};
 movQuadroLer();movRender();
}
function movLancamento(l){
 return {data_hora:movTexto(l?.data_hora),quem:movTexto(l?.quem),quantidade:Math.abs(movNum(l?.quantidade)),observacao:movTexto(l?.observacao),pedido:movTexto(l?.pedido)};
}
async function movQuadroLer(){
 const q=movQuadro;if(!q)return;
 const seq=++movQuadroSeq;q.erro='';
 let linhas=null,semAcesso=false;
 try{
  const r=await movLer(`/api/estoque/movimentacao/${q.tipo}?${new URLSearchParams({sku:q.sku,de:q.de,ate:q.ate})}`),d=await r.json().catch(()=>null);
  linhas=r.ok?movListaDe(d,q.tipo):null;semAcesso=movSemAcessoStatus(r.status);
 }catch(_){linhas=null;}
 if(seq!==movQuadroSeq||movQuadro!==q)return;
 if(semAcesso){movSemAcesso();movRender();return;}
 // Mais novo primeiro (o servidor já manda assim; a ordem é conferida aqui).
 if(linhas){q.linhas=linhas.map(movLancamento).sort((a,b)=>(Date.parse(b.data_hora)||0)-(Date.parse(a.data_hora)||0));q.erro='';}
 else q.erro=MOV_ERRO;
 movRender();
}
const movCampo=tipo=>tipo==='entradas'?'entrada':'saida';
// O número sumiu da tela (linha fora da página, filtrada, zerada ou fora da lista nova, ou a coluna dele
// escondida no Layout): o quadro fecha.
function movQuadroConfere(pagina){
 const q=movQuadro;if(!q)return;
 const campo=movCampo(q.tipo);
 if(!movColunaVista(campo)||!pagina.some(r=>r.sku===q.sku&&r[campo]>0))movQuadroFechar();
}
const movPeriodoTexto=(de,ate)=>de===ate?dataDiaBr(de):`${dataDiaBr(de)} a ${dataDiaBr(ate)}`;
function movHora(v){const t=Date.parse(v||'');return Number.isFinite(t)?when(v).replace(',',''):MOV_TRACO;}
const movCelulaTexto=(t,cls='')=>`<td${cls?` class="${cls}"`:''}${t?` title="${esc(t)}"`:''}>${t?esc(t):MOV_TRACO}</td>`;
// Entradas: sem nome, "—" e "Ajuste automático" na Observação.
function movEntradaLinha(l){
 const obs=l.observacao||(l.quem?'':'Ajuste automático');
 return `<tr><td>${esc(movHora(l.data_hora))}</td>${movCelulaTexto(l.quem)}<td class="p2-num">${qty(l.quantidade)}</td>${movCelulaTexto(obs)}</tr>`;
}
// Saídas: o pedido com o "V" e o link do painel de hoje; sem pedido, "—" e o nome; sem nome também,
// "Ajuste automático" no Pedido.
// M-258: quem só tem a Movimentação vê o número, mas ele não abre a venda.
const movPedidoTexto=n=>`<span class="order-link mov-pedido-texto" aria-label="Pedido de venda ${esc(n)}"><span class="v-badge" aria-hidden="true">V</span>${esc(n)}</span>`;
function movSaidaLinha(l){
 const pedido=l.pedido?(movSo()?movPedidoTexto(l.pedido):orderLink(l.pedido)):l.quem?MOV_TRACO:'Ajuste automático';
 return `<tr><td>${esc(movHora(l.data_hora))}</td><td class="mov-pedido">${pedido}</td>${movCelulaTexto(l.quem)}<td class="p2-num">${qty(l.quantidade)}</td></tr>`;
}
function movQuadroHtml(){
 const q=movQuadro,entradas=q.tipo==='entradas',titulo=`${entradas?'Entradas':'Saídas'} · ${movPeriodoTexto(q.de,q.ate)}`;
 const total=q.linhas?q.linhas.reduce((n,l)=>n+l.quantidade,0):movLinhaDo(q.sku)?.[movCampo(q.tipo)]??0;
 const colunas=entradas?[['data','Data e hora'],['quem','Quem inseriu'],['qtd','Qtd'],['obs','Observação']]:[['data','Data e hora'],['pedido','Pedido'],['quem','Quem lançou'],['qtd','Qtd']];
 let corpo;
 if(q.erro)corpo=`<tr class="mov-quadro-erro"><td colspan="4"><p class="lst-erro" role="alert" data-mov-quadro-erro>${esc(q.erro)} <button type="button" class="lst-link" data-mov-quadro-retry>Tentar de novo</button></p></td></tr>`;
 else if(!q.linhas)corpo=empty(4,'Carregando os lançamentos…');
 else corpo=q.linhas.map(entradas?movEntradaLinha:movSaidaLinha).join('')||empty(4,'Nenhum lançamento para este produto.');
 return `<aside class="p2-side mov-side" aria-label="${esc(titulo)}" data-mov-quadro="${q.tipo}"><div class="p2-frame"><table class="p2-grid p2-list mov-quadro"><colgroup>${colunas.map(([k])=>`<col class="mov-q-${k}">`).join('')}</colgroup><thead><tr class="p2-row-head"><th colspan="4"><div class="mov-quadro-titulo"><span data-mov-quadro-titulo>${esc(titulo)}</span><span data-mov-quadro-total>Total ${qty(total)}</span></div></th></tr><tr>${colunas.map(([k,t])=>`<th${k==='qtd'?' class="p2-num"':''}>${t}</th>`).join('')}</tr></thead><tbody>${corpo}</tbody></table></div></aside>`;
}

// ─── Conferido (a mesma marca do Controle de Estoque) ────────────────────────────────────────────
// Só num dia: a caixinha grava o dia da lista; trava enquanto envia; recusada ou sem resposta, volta
// como estava e avisa. Com vários dias, só leitura (vale a marca mais nova do período).
async function movConferir(sku,marcar){
 const r=movLinhaDo(sku),lido=movLido;
 if(movSo()&&!erpPessoa?.editar){movRender();return;}
 if(!r||!lido||lido.de!==lido.ate||movConferindo.has(sku)){movRender();return;}
 const antes=r.conferido;r.conferido=marcar;movConferindo.add(sku);movRender();
 let erro='';
 try{
  const p=new URLSearchParams({section:'estoque',reference_id:sku,reference_date:lido.de,conferido:String(marcar)});
  const resp=await fetch(`/api/estoque/check?${p}`,{method:'POST',credentials:'same-origin',headers:{Accept:'application/json'}});
  if(!resp.ok){const d=await resp.json().catch(()=>null);erro=resp.status===403?'Sem permissão para conferir.':davinciErrorText(d,resp.status,false);
   // M-258 item 9: no nível só Movimentação, o ✓ também mostra que o acesso acabou (401; 403 de suspenso, sem tag ou
   // tag que não cobre mais o SKU). O 403 "forbidden" (sem "editar") continua só o aviso.
   if(movSo()&&(resp.status===401||resp.status===403&&MOV_SEM_ACESSO_CODIGOS.includes(d?.detail?.code))){movConferindo.delete(sku);movSemAcesso();movRender();return;}}
 }catch(_){erro='Sem resposta do DaVinci. Tente de novo.';}
 movConferindo.delete(sku);
 const atual=movLinhaDo(sku);
 if(erro){if(atual&&movLido===lido)atual.conferido=antes;message(erro,true);}
 else if(atual&&movLido&&movLido.de===lido.de&&movLido.ate===lido.ate)atual.conferido=marcar;
 movRender();
}

// ─── Desenho ─────────────────────────────────────────────────────────────────────────────────────
const movSel=v=>String(v).replace(/["\\]/g,'\\$&');
function movAbrirCelula(r,campo){
 const tipo=campo==='entrada'?'entradas':'saidas',n=r[campo],aberto=!!movQuadro&&movQuadro.tipo===tipo&&movQuadro.sku===r.sku;
 if(!n)return `<td class="p2-num">${MOV_TRACO}</td>`;
 return `<td class="p2-num mov-abrir-cell${aberto?' is-open':''}"><button type="button" class="p2-stock mov-abrir" data-mov-abrir="${esc(`${tipo}|${r.sku}`)}" aria-expanded="${aberto}">${qty(n)}</button></td>`;
}
function movConferidoCelula(r){
 // M-258: sem Controle de Estoque "editar", a caixinha mostra a marca e fica travada.
 const semEditar=movSo()&&!erpPessoa?.editar;
 const umDia=!!movLido&&movLido.de===movLido.ate,dica=semEditar?` title="${MOV_SEM_EDITAR}"`:umDia?'':` title="${MOV_DICA_DIAS}"`,trava=semEditar||!umDia||movConferindo.has(r.sku);
 return `<td class="p2-num mov-conferido"${dica}><input type="checkbox" data-mov-conferir="${esc(r.sku)}" aria-label="Conferido: ${esc(r.sku)}" ${r.conferido?'checked':''} ${trava?'disabled':''}${dica}></td>`;
}
function movCelula(c,r){
 switch(c.key){
  case 'produto_modelo':case 'cor':return movCelulaTexto(r[c.key],'p2-num');
  case 'code':return `<td class="p2-num">${esc(r.sku)}</td>`;
  case 'entrada':case 'saida':return movAbrirCelula(r,c.key);
  // Vazio e zero "—", menos o Saldo.
  case 'saldo':return `<td class="p2-num">${qty(r.saldo)}</td>`;
  case 'reserva':return `<td class="p2-num">${r.reserva?qty(r.reserva):MOV_TRACO}</td>`;
  case 'conferido':return movConferidoCelula(r);
 }
 return '<td></td>';
}
function movTabela(linhas,cols){
 const vazio=movCarregando&&!movRows?'Carregando…':'Nenhum produto corresponde à pesquisa.';
 const corpo=linhas.map(r=>`<tr data-mov-row="${esc(r.sku)}"${movQuadro?.sku===r.sku?' class="is-open"':''}><td class="mov-desc"${r.nome&&r.nome!==r.descricao?` title="${esc(r.nome)}"`:''}>${esc(r.descricao||MOV_TRACO)}</td>${cols.map(c=>movCelula(c,r)).join('')}</tr>`).join('')||empty(1+cols.length,vazio);
 return `<div class="p2-frame p2-list-frame mov-frame" data-mov-frame><table class="p2-grid p2-list mov-grid"><colgroup><col class="mov-col-desc">${cols.map(c=>`<col class="mov-col-${c.key}">`).join('')}</colgroup><thead><tr><th class="mov-desc">Descrição</th>${cols.map(c=>`<th class="p2-num" data-column="${c.key}">${esc(c.head)}</th>`).join('')}</tr></thead><tbody>${corpo}</tbody></table></div>`;
}
function movPaginas(n){
 return `<div class="reference-pager p2-pager mov-pager"><span>${Math.min(movOffset+1,n)}–${Math.min(movOffset+MOV_PAGINA,n)} de ${n}</span><div><button type="button" class="action" data-mov-pagina="-1" ${movOffset===0?'disabled':''}>Anterior</button><button type="button" class="action" data-mov-pagina="1" ${movOffset+MOV_PAGINA>=n?'disabled':''}>Próxima</button></div></div>`;
}
function movFiltroRotulo(key){const op=movOpcoes(key),on=op.filter(([v])=>!movOff[key].has(v)).length;return on<op.length?`${movFiltroNomes[key]} (${on})`:movFiltroNomes[key];}
function movFiltroMenu(key){
 // M-258: com uma tag só, "Tags: .pi" (ou "Tags: mala"), cinza, sem seta e travado; com duas ou mais, o menu.
 if(key==='tag'&&movSo()&&erpPessoa?.tags?.length===1)return `<div class="catalog-bar-filter" data-mov-menu-wrap><button type="button" class="catalog-bar-button mov-tag-fixa" data-mov-tag-fixa disabled aria-disabled="true">Tags: ${esc(erpTagTexto(erpPessoa.tags[0]))}</button></div>`;
 const aberto=movMenu===key,off=movOff[key],opcoes=movOpcoes(key);
 const menu=aberto?`<div class="catalog-bar-menu" data-mov-menu-box="${key}" role="group" aria-label="${movFiltroNomes[key]}"><div class="catalog-bar-menu-head"><button type="button" data-mov-todas="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-mov-nenhuma="${key}">Limpar</button></div><div class="catalog-bar-options">${opcoes.map(([v,t])=>`<label><input type="checkbox" data-mov-opcao="${key}" value="${esc(v)}" ${off.has(v)?'':'checked'}>${esc(t)}</label>`).join('')||'<p class="catalog-bar-note">Nenhuma opção.</p>'}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-mov-menu-wrap><button type="button" class="catalog-bar-button" data-mov-menu="${key}" aria-haspopup="true" aria-expanded="${aberto}">${esc(movFiltroRotulo(key))}${catalogBarIcons.down}</button>${menu}</div>`;
}
// Data (filtro sempre ligado): "Limpar"; Hoje / Últimos 7 dias / Últimos 30 dias; o traço; De e Até.
function movDataMenu(){
 const aberto=movMenu==='data';
 const linha=(k,rotulo,valor)=>`<label class="pv-data-linha"><span>${rotulo}</span><input type="date" data-mov-data="${k}" value="${esc(valor)}" aria-label="Data ${rotulo==='De'?'de':'até'}"></label>`;
 const menu=aberto?`<div class="catalog-bar-menu lst-menu mov-menu-data" data-mov-menu-box="data" role="group" aria-label="Data"><div class="catalog-bar-menu-head"><button type="button" data-mov-data-limpar>Limpar</button></div><div class="catalog-bar-options pv-data-atalhos">${periodoCaixinhas('data-mov-atalho',movAtalho)}</div><div class="pv-data">${linha('de','De',movDe)}${linha('ate','Até',movAte)}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-mov-menu-wrap><button type="button" class="catalog-bar-button is-filtered" data-mov-menu="data" aria-haspopup="true" aria-expanded="${aberto}">Data${catalogBarIcons.down}</button>${menu}</div>`;
}
// Layout: "Marcar todas · Limpar" e as 8 colunas do centro, sem "Filtrar".
function movLayoutMenu(){
 const aberto=movMenu==='layout';
 const linha=c=>`<div class="p2-layout-row" data-mov-coluna-row="${c.key}"><label><input type="checkbox" data-mov-coluna="${c.key}" ${movColunaVista(c.key)?'checked':''}>${esc(c.label)}</label></div>`;
 const menu=aberto?`<div class="catalog-bar-menu p2-layout-menu lst-menu" data-mov-menu-box="layout" role="group" aria-label="Layout"><div class="catalog-bar-menu-head"><button type="button" data-mov-colunas-todas>Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-mov-colunas-limpar>Limpar</button></div><div class="p2-layout-options">${movColunas.map(linha).join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-mov-menu-wrap><button type="button" class="catalog-bar-button" data-mov-menu="layout" aria-haspopup="true" aria-expanded="${aberto}" title="Escolher as colunas que a lista mostra">Layout${catalogBarIcons.down}</button>${menu}</div>`;
}
// A barra: Buscar | Estoque | Tags | Categoria | Situação | Data | Layout | Excel | Atualizar | contador.
function movBarra(filtradas){
 const conferidos=filtradas.filter(r=>r.conferido).length;
 const conta=movRows?`${plural(filtradas.length,'produto','produtos')} · ${plural(conferidos,'conferido','conferidos')}`:movCarregando?'Carregando…':'';
 return `<form id="movimentacao-bar" class="catalog-bar" role="search" data-mov-bar><label class="catalog-bar-search">${catalogBarIcons.search}<input name="query" data-mov-q value="${esc(movQuery)}" maxlength="300" placeholder="Buscar por SKU ou nome..." aria-label="Buscar por SKU ou nome" autocomplete="off"></label>${['estoque','tag','categoria','situacao'].map(movFiltroMenu).join('')}${movDataMenu()}${movLayoutMenu()}<button type="button" class="catalog-bar-button" data-mov-excel ${movRows?'':'disabled'}>${catalogBarIcons.download}Excel</button><button type="button" class="catalog-bar-button catalog-bar-primary" data-mov-atualizar>${catalogBarIcons.refresh}Atualizar</button><div class="catalog-bar-end"><span class="catalog-bar-count" data-mov-count>${conta}</span></div></form>`;
}
// A aba (app.js, products()). Ao entrar: lê de novo, sem menu nem quadro abertos.
function movimentacaoPage(){
 movFoco=movFocoAgora();
 if(!movNaTelaAntes){movChave=null;movMenu='';movQuadroFechar();}
 movEnsure();
 const cols=movColunasVisiveis(),filtradas=movFiltradas();
 if(movOffset>=filtradas.length)movOffset=filtradas.length?Math.floor((filtradas.length-1)/MOV_PAGINA)*MOV_PAGINA:0;
 const pagina=filtradas.slice(movOffset,movOffset+MOV_PAGINA);
 movQuadroConfere(pagina);
 let lista;
 if(movInvalida)lista='<p class="lst-erro" role="alert" data-mov-confira>Confira De e Até.</p>';
 else if(movErro===MOV_SEM_ACESSO)lista=`<p class="lst-erro" role="alert" data-mov-sem-acesso>${esc(movErro)}</p>`;
 else if(movErro)lista=`<p class="lst-erro" role="alert" data-mov-erro>${esc(movErro)} <button type="button" class="lst-link" data-mov-retry>Tentar de novo</button></p>`;
 else lista=movTabela(pagina,cols)+movPaginas(filtradas.length);
 const corpo=movQuadro?`<div class="p2-split mov-split"><div class="p2-split-list">${lista}</div>${movQuadroHtml()}</div>`:lista;
 return `<section class="native-list mov-list" data-mov-tela>${movBarra(filtradas)}${corpo}</section>`;
}
function movRender(){if(movNaTela()&&(movSo()||typeof state!=='undefined'&&state))render();}

// ─── M-258: só a aba Movimentação (nivel.js, app.js erpAbrir) ────────────────────────────────────
// Sem o state do ERP: a tela é sempre Estoque › Movimentação, já aberta, com uma aba só; endereço,
// Voltar e F5 não levam a outra (o render do app.js vem direto para cá; o menu e o cabeçalho do ERP
// ficam escondidos e sem clique, nivel.js).
function movSoAbrir(){
 page='products';productsView='movimentacao';editingProduct=null;
 document.body.classList.add('embedded','so-movimentacao');
 document.getElementById('abertura')?.remove();
 try{history.replaceState(null,'',`${location.pathname}${location.search}#products`);}catch(_){}
 render();
}
function movSoRender(){
 page='products';productsView='movimentacao';editingProduct=null;
 const b=document.body;b.dataset.screen='products';b.dataset.productsTab='movimentacao';b.dataset.productEditor='false';b.dataset.ordersView='';
 document.getElementById('title').textContent='Estoque';document.getElementById('subtitle').textContent='';
 content.innerHTML=`<div id="products-view-tabs" class="reference-tabs products-view-tabs" role="tablist" aria-label="Estoque"><button type="button" role="tab" aria-selected="true" class="active" data-mov-so-aba>Movimentação</button></div>${movimentacaoPage()}`;
 movAfterRender();
}

// Foco: guardado antes de cada desenho (a tela inteira é refeita) e devolvido depois — também no
// redesenho de cada minuto. Quem digita na busca não perde o texto nem o cursor.
const MOV_FOCO=['data-mov-q','data-mov-menu','data-mov-opcao','data-mov-todas','data-mov-nenhuma','data-mov-coluna','data-mov-colunas-todas','data-mov-colunas-limpar','data-mov-atalho','data-mov-data','data-mov-data-limpar','data-mov-excel','data-mov-atualizar','data-mov-pagina','data-mov-abrir','data-mov-conferir','data-mov-retry','data-mov-quadro-retry'];
function movFocoAgora(){
 const el=document.activeElement;if(!el||el===document.body||!el.getAttribute)return null;
 const attr=MOV_FOCO.find(a=>el.hasAttribute(a));if(!attr)return null;
 const sel=`[${attr}="${movSel(el.getAttribute(attr))}"]${attr==='data-mov-opcao'?`[value="${movSel(el.value)}"]`:''}`;
 let pos=null;if(attr==='data-mov-q')try{pos=[el.selectionStart,el.selectionEnd];}catch(_){}
 return {sel,pos,texto:attr==='data-mov-q'?el.value:null};
}
// Depois de cada desenho (app.js render): largura mínima da tabela, o menu dentro da janela, a rolagem
// da moldura e o foco. Também marca se a aba está na tela (para saber quando a pessoa ENTRA nela).
function movAfterRender(){
 const naTela=movNaTela();movNaTelaAntes=naTela;
 if(!naTela){movFoco=null;return;}
 const table=document.querySelector('table.mov-grid');
 if(table)table.style.minWidth=`${MOV_DESC_MIN+movColunasVisiveis().reduce((n,c)=>n+c.width,0)}px`;
 const frame=document.querySelector('[data-mov-frame]');if(frame&&movFrameLeft)frame.scrollLeft=movFrameLeft;
 const box=document.querySelector('[data-mov-menu-box]');
 if(box){box.style.transform='';const r=box.getBoundingClientRect(),w=document.documentElement.clientWidth;if(r.width&&w){let dx=0;if(r.right>w-8)dx=w-8-r.right;if(r.left+dx<8)dx=8-r.left;if(dx)box.style.transform=`translateX(${Math.round(dx)}px)`;}}
 const f=movFoco;movFoco=null;if(!f)return;
 const el=document.querySelector(f.sel);if(!el||el.disabled)return;
 if(f.texto!==null)el.value=f.texto;
 el.focus();if(f.pos&&f.pos[0]!==null&&f.pos[0]!==undefined)try{el.setSelectionRange(f.pos[0],f.pos[1]);}catch(_){}
}
document.addEventListener('scroll',e=>{const t=e.target;if(t&&t.nodeType===1&&t.matches('[data-mov-frame]'))movFrameLeft=t.scrollLeft;},true);

// ─── Excel: a lista filtrada, nas colunas à vista (a Descrição sempre) ──────────────────────────
function movExcel(){
 if(!movRows||!movLido)return;
 const linhas=movFiltradas(),cols=movColunasVisiveis();
 if(!linhas.length){message('Nenhum produto corresponde à pesquisa.',true);return;}
 const valor=(c,r)=>c.key==='code'?r.sku:c.key==='conferido'?(r.conferido?'Sim':'Não'):['entrada','saida','saldo','reserva'].includes(c.key)?r[c.key]:r[c.key]||'';
 const nome=`movimentacao-${movLido.de}${movLido.ate!==movLido.de?`-a-${movLido.ate}`:''}.xlsx`;
 xlsxDownload(nome,xlsxWorkbook('Movimentação',['Descrição',...cols.map(c=>c.head)],linhas.map(r=>[r.descricao,...cols.map(c=>valor(c,r))]),{widths:[60,...cols.map(c=>Math.max(8,Math.round(c.width/7)))]}));
 message(`Planilha com ${plural(linhas.length,'produto','produtos')} baixada.`);
}

// ─── Cliques e campos (só com a aba na tela: nada daqui age nas outras abas, nem o delas aqui) ───
function movMenuFechar(){
 if(!movMenu)return;
 movMenu='';document.querySelector('[data-mov-menu-box]')?.remove();
 document.querySelectorAll('[data-mov-menu]').forEach(b=>b.setAttribute('aria-expanded','false'));
}
function movFiltrou(){movOffset=0;movRender();}
// A Data mudou (atalho, Limpar, De ou Até): o quadro fecha e a lista volta à 1ª página; o desenho lê
// (ou diz "Confira De e Até.", sem ler).
function movDataMudou(){movQuadroFechar();movOffset=0;movRender();}
function movAtalhoMarcar(id){const p=periodoDoAtalho(id);movAtalho=id;movDe=p.de;movAte=p.ate;movDataMudou();}
document.addEventListener('click',e=>{
 if(!movNaTela())return;
 const t=e.target;if(!t?.closest)return;
 if(movMenu&&!t.closest('[data-mov-menu-wrap]'))movMenuFechar();
 const menu=t.closest('[data-mov-menu]');
 if(menu){const k=menu.dataset.movMenu;movMenu=movMenu===k?'':k;movRender();return;}
 const todas=t.closest('[data-mov-todas],[data-mov-nenhuma]');
 if(todas){const k=todas.dataset.movTodas||todas.dataset.movNenhuma;movOff[k]=todas.hasAttribute('data-mov-todas')?new Set():new Set(movOpcoes(k).map(([v])=>v));movFiltrou();return;}
 const colunas=t.closest('[data-mov-colunas-todas],[data-mov-colunas-limpar]');
 if(colunas){movColunasMarcar(movColunas.map(c=>c.key),colunas.hasAttribute('data-mov-colunas-todas'));movRender();return;}
 if(t.closest('[data-mov-data-limpar]')){movAtalhoMarcar('hoje');return;}
 const pagina=t.closest('[data-mov-pagina]');
 if(pagina){if(!pagina.disabled){movOffset=Math.max(0,movOffset+MOV_PAGINA*Number(pagina.dataset.movPagina));movRender();}return;}
 if(t.closest('[data-mov-excel]')){movExcel();return;}
 if(t.closest('[data-mov-atualizar]')){movAtualizar();return;}
 if(t.closest('[data-mov-retry]')){movChave=null;movRender();return;}
 if(t.closest('[data-mov-quadro-retry]')){if(movQuadro){movQuadro.erro='';movQuadro.linhas=null;movQuadroLer();movRender();}return;}
 const abrir=t.closest('[data-mov-abrir]');
 if(abrir){const v=abrir.dataset.movAbrir,i=v.indexOf('|');movQuadroAbrir(v.slice(0,i),v.slice(i+1));return;}
});
document.addEventListener('change',e=>{
 if(!movNaTela())return;
 const t=e.target;if(!t?.closest)return;
 const opcao=t.closest('[data-mov-opcao]');
 if(opcao){const k=opcao.dataset.movOpcao,off=new Set(movOff[k]);if(opcao.checked)off.delete(opcao.value);else off.add(opcao.value);movOff[k]=off;movFiltrou();return;}
 const coluna=t.closest('[data-mov-coluna]');
 if(coluna){movColunasMarcar([coluna.dataset.movColuna],coluna.checked);movRender();return;}
 // Uma caixinha só: marcar outra troca; desmarcar a marcada volta a Hoje.
 const atalho=t.closest('[data-mov-atalho]');
 if(atalho){movAtalhoMarcar(atalho.checked?atalho.dataset.movAtalho:'hoje');return;}
 // Mexer em De ou Até desmarca a caixinha e vale o que foi digitado.
 const data=t.closest('[data-mov-data]');
 if(data){if(data.dataset.movData==='de')movDe=data.value;else movAte=data.value;movAtalho='';movDataMudou();return;}
 const conferir=t.closest('[data-mov-conferir]');
 if(conferir){movConferir(conferir.dataset.movConferir,conferir.checked);return;}
});
let movDigitando=0;
document.addEventListener('input',e=>{
 if(!e.target?.matches?.('[data-mov-q]'))return;
 clearTimeout(movDigitando);const v=e.target.value;
 movDigitando=setTimeout(()=>{if(movQuery!==v&&movNaTela()){movQuery=v;movOffset=0;movRender();}},250);
});
document.addEventListener('submit',e=>{
 if(!e.target?.matches?.('form[data-mov-bar]'))return;
 e.preventDefault();clearTimeout(movDigitando);
 const v=e.target.querySelector('[data-mov-q]')?.value??'';
 if(movQuery!==v){movQuery=v;movOffset=0;movRender();}
});
document.addEventListener('keydown',e=>{
 if(!movNaTela())return;
 if(e.key==='Escape'&&movMenu){const k=movMenu;movMenuFechar();document.querySelector(`[data-mov-menu="${k}"]`)?.focus();return;}
 // Enter num campo de data não manda a busca (a Data mora dentro do formulário da barra).
 if(e.key==='Enter'&&e.target?.matches?.('[data-mov-data]'))e.preventDefault();
});
// O dia virou com um atalho marcado: relê, mesmo sem o redesenho de cada minuto do modo consulta.
setInterval(()=>{
 if(!movNaTela()||!movAtalho)return;
 const p=periodoDoAtalho(movAtalho);if(p.de!==movDe||p.ate!==movAte)movRender();
},60000);

// ─── M-300 item 5: a aba relê sozinha (troca de propósito o "só ao entrar, na Data e no Atualizar") ──
// A rota leve do saldo (product-stock.js, stockChangesApply: só roda com o state do ERP na tela, ou seja,
// para quem já lê o /api/erp-local) avisa os SKUs que mudaram. Com algum deles na lista, a aba relê a lista
// do período (GET /api/estoque/movimentacao) e, se o quadro aberto é de um deles, o quadro — no máximo uma
// vez a cada 15 s — e troca no lugar só Entrada, Saída, Saldo e Reserva das linhas (e as linhas do quadro),
// sem redesenhar: foco, rolagem, menu, filtros e página ficam. Erro: fica o que estava, sem aviso. Quem só
// tiver esta aba (M-258) não tem o state nem a rota leve: nada disto roda, como hoje.
const MOV_RELER_MS=15000,MOV_NUMEROS=['entrada','saida','saldo','reserva'];
let movRelidoEm=-Infinity,movRelerTimer=0,movRelerSkus=new Set(),movRelerSeq=0;
function movSaldoMudou(skus){
 if(!movNaTela()||!movRows||!movLido||movInvalida)return;
 const nossos=new Set(movRows.map(r=>r.sku.toLowerCase())),hit=(skus||[]).filter(s=>nossos.has(String(s).toLowerCase()));
 if(!hit.length)return;
 for(const s of hit)movRelerSkus.add(String(s).toLowerCase());
 if(!movRelerTimer)movRelerTimer=setTimeout(movReler,Math.max(0,movRelidoEm+MOV_RELER_MS-Date.now()));
}
async function movReler(){
 movRelerTimer=0;
 const skus=movRelerSkus;movRelerSkus=new Set();
 if(!movNaTela()||!movLido||movCarregando)return;
 movRelidoEm=Date.now();
 const lido=movLido,chave=movChave,seq=++movRelerSeq;
 let linhas=null;
 try{const r=await movLer(`/api/estoque/movimentacao?${new URLSearchParams({de:lido.de,ate:lido.ate})}`),d=await r.json().catch(()=>null);linhas=r.ok?movListaDe(d,'produtos'):null;}catch(_){linhas=null;}
 // Outro período, Atualizar ou outra releitura depois desta: a resposta não vale.
 if(seq!==movRelerSeq||movLido!==lido||movChave!==chave||!movNaTela())return;
 if(linhas){
  const novas=new Map(linhas.map(movLinha).filter(r=>r.sku).map(r=>[r.sku,r]));
  for(const r of movRows||[]){
   const n=novas.get(r.sku);if(!n||MOV_NUMEROS.every(k=>r[k]===n[k]))continue;
   for(const k of MOV_NUMEROS)r[k]=n[k];
   movPintarLinha(r);
  }
 }
 const q=movQuadro;if(q&&skus.has(q.sku.toLowerCase()))movQuadroReler(q);
}
// As células Entrada, Saída, Saldo e Reserva da linha à vista, refeitas no lugar (só as que mudaram).
function movPintarLinha(r){
 const tr=document.querySelector(`table.mov-grid tr[data-mov-row="${movSel(r.sku)}"]`);if(!tr)return;
 const heads=[...document.querySelectorAll('table.mov-grid thead th')];
 for(const c of movColunasVisiveis()){
  if(!MOV_NUMEROS.includes(c.key))continue;
  const td=tr.children[heads.findIndex(th=>th.dataset.column===c.key)];if(!td)continue;
  const t=document.createElement('table');t.innerHTML=`<tbody><tr>${movCelula(c,r)}</tr></tbody>`;
  const novo=t.querySelector('td');if(novo&&novo.outerHTML!==td.outerHTML)td.replaceWith(novo);
 }
}
async function movQuadroReler(q){
 // Ainda lendo (acabou de abrir): a leitura dele já traz o novo.
 if(!q.linhas)return;
 const seq=++movQuadroSeq;
 let linhas=null;
 try{const r=await movLer(`/api/estoque/movimentacao/${q.tipo}?${new URLSearchParams({sku:q.sku,de:q.de,ate:q.ate})}`),d=await r.json().catch(()=>null);linhas=r.ok?movListaDe(d,q.tipo):null;}catch(_){linhas=null;}
 if(seq!==movQuadroSeq||movQuadro!==q||!linhas)return;
 q.linhas=linhas.map(movLancamento).sort((a,b)=>(Date.parse(b.data_hora)||0)-(Date.parse(a.data_hora)||0));q.erro='';
 const aside=document.querySelector('[data-mov-quadro]');if(!aside||!movNaTela())return;
 const box=document.createElement('div');box.innerHTML=movQuadroHtml();const novo=box.firstElementChild;if(novo)aside.replaceWith(novo);
}
