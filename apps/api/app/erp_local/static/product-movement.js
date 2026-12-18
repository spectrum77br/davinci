'use strict';
// M-256 (02/12/2026): Estoque (antigo Produtos 2) › aba "Movimentação", depois de "Produtos". Pedido
// do dono: "Crie a opção Movimentação ao lado de Produtos" — só produtos simples, com Conferido, quem
// inseriu a entrada e todos os pedidos da saída. Aprovado na Prévia 72.
//
// De onde vem: SÓ do DaVinci, com o cookie da pessoa (contrato da M-253, itens 1–3):
//   GET /api/estoque/movimentacao?de=AAAA-MM-DD&ate=AAAA-MM-DD            → uma linha por SKU (a tela
//       junta pelo `numero` que vem em cada uma: M-383, uma linha por produto)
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
// M-300 (02/12/2026): e sozinha, quando a rota leve do saldo traz um SKU da lista (fim do arquivo). M-386: e
// depois de um Conferido.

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
const MOV_ERRO='Não foi possível ler a movimentação.',MOV_TRACO='—',MOV_PAGINA=100,MOV_DESC_MIN=240,MOV_SEM='__sem';
const MOV_DICA_DIAS='Escolha um dia para conferir',MOV_DICA_TAG='Clique na tag para conferir',MOV_DICA_ABRIR='Clique na tag para ver os lançamentos';
// M-258: perdeu a tag, a permissão ou foi suspenso (o servidor responde 401/403): a lista some.
const MOV_SEM_ACESSO='Você não tem acesso à Movimentação.',MOV_SEM_EDITAR='Sem permissão para conferir';
const movSo=()=>typeof erpNivel!=='undefined'&&erpNivel==='movimentacao';
const movSemAcessoStatus=s=>s===401||s===403;
// 12/12/2026 (Eduardo: "o pessoal dos armazéns não está conseguindo conferir"): um código recusado no Conferido
// (403 tag_not_allowed) é só daquele código — a lista fica, a caixinha volta e a linha avisa (movAvisos). A lista
// some só quando o acesso acabou de verdade: 401 (a sessão caiu), suspenso (not_active) ou sem tag (no_stock_tag).
const MOV_SEM_ACESSO_CODIGOS=['not_active','no_stock_tag'];
const MOV_AVISO='Não gravou',MOV_FORA_DA_TAG='Este código não é das suas tags: não foi conferido.';
// A Data abre em "Hoje"; o atalho marcado refaz De e Até a cada leitura (o dia vira).
let movAtalho='hoje',movDe='',movAte='',movInvalida=false;
// A lista: as linhas lidas (null = ainda não), o período delas (movLido), a chave pedida, o erro.
let movRows=null,movLido=null,movChave=null,movSeq=0,movCarregando=false,movErro='';
let movQuery='',movOffset=0,movMenu='',movNaTelaAntes=false,movFoco=null,movRolagem=[],movFrameLeft=0;
// Filtros da barra e do Layout: o que foi DESMARCADO (tudo marcado = sem filtro; nada marcado = nenhuma linha).
// M-627 (07/12/2026): o botão Categoria saiu da barra; o filtro dele (movOff.categoria) é o "Filtrar" da coluna
// Produto categoria.
const movFiltroNomes={estoque:'Estoque',tag:'Tags',situacao:'Situação'};
// M-387 (03/12/2026): o "Filtrar" de cada coluna do Layout e o filtro dele. O do Saldo é o do botão Estoque. M-388: o
// do Estoque é o do botão Tags. M-627: Centro de custo e Produto categoria.
const movFiltrar={cor:'cor',condicao:'condicao',centro_custo:'centro_custo',categoria:'categoria',estoque:'tag',entrada:'entrada',saida:'saida',saldo:'estoque',reserva:'reserva',conferido:'conferido'};
const movOff=Object.fromEntries([...new Set([...Object.keys(movFiltroNomes),...Object.values(movFiltrar)])].map(k=>[k,new Set()]));
// Os que olham cada código (os outros olham a linha) e os que são pelo sinal de um número da linha.
const MOV_POR_CODIGO=['tag','centro_custo','categoria','situacao'],MOV_SINAL={estoque:'saldo',entrada:'entrada',saida:'saida',reserva:'reserva'};
// Os "Filtrar" abertos no menu Layout (as colunas).
const movFiltrarAbertos=new Set();
// O quadro da direita: {tipo:'entradas'|'saidas', sku, de, ate, linhas (null = lendo), erro}.
let movQuadro=null,movQuadroSeq=0;
// Os SKUs com o Conferido indo ao servidor (a caixinha fica travada): sku → {dia, marcar}.
const movConferindo=new Map();
// M-385: as marcas feitas depois que a leitura da lista saiu (a resposta dela pode vir sem elas).
let movMarcas=new Map();
// 12/12/2026: o Conferido recusado ou sem resposta de cada código (sku → o motivo): a linha mostra "Não gravou" embaixo
// da caixinha até o próximo clique nela, o Atualizar ou outra Data.
const movAvisos=new Map();
// M-383 (03/12/2026): as tags de envio da resposta (A–Z) e as linhas da página que está na tela. M-386: e as da
// lista filtrada inteira (o contador).
let movTags=[],movPagina=[],movLista=[];
// M-384 (03/12/2026): a tag clicada de cada linha (número → '.sp'); sem ela, a linha mostra o total.
const movTagClicada=new Map();
const movNaTela=()=>typeof page!=='undefined'&&page==='products'&&!editingProduct&&productsView==='movimentacao';

// ─── Colunas e Layout (a escolha fica neste navegador, chave própria) ─────────────────────────────
// [chave, nome no Layout, cabeçalho, largura em px]. A Descrição fica sempre, à esquerda, com o resto
// (nunca menos de 240px; a tabela rola para o lado dentro da moldura). M-383: o Estoque são as tags de envio
// (50px cada) e o Total, o 64px dele. M-627 (07/12/2026): depois do Código, o Centro de custo e a categoria do
// produto. Quem já tinha colunas guardadas também as vê: a chave guarda todas as colunas (movColunasMarcar), então
// a que não está nela nunca foi vista e entra à vista; na ordem guardada, entra logo depois do Código (ordemLista).
// M-872 (14/12/2026): a última, depois de Conferido, a "Financeiro" — o dia em que a Conferência gerou o pagamento dos
// pedidos conferidos do código no período (services/conferencia_financeiro.py, pela rota desta lista).
const movColunas=[
 ['produto_modelo','Produto modelo','Produto modelo',118],['cor','Cor','Cor',88],['condicao','Condição','Condição',88],['code','Código (SKU)','Código',104],
 ['centro_custo','Centro de custo','Centro de custo',110],['categoria','Produto categoria','Produto categoria',110],
 ['estoque','Estoque','Estoque',64],['entrada','Entrada','Entrada',68],['saida','Saída','Saída',68],['saldo','Saldo','Saldo',68],['reserva','Reserva','Reserva',68],
 ['pedidos_enviados','Pedidos enviados','Pedidos enviados',80],['pedidos_conferidos','Pedidos conferidos','Pedidos conferidos',80],['conferido','Conferido','Conferido',80],
 ['financeiro','Financeiro','Financeiro',80],
].map(([key,label,head,width])=>({key,label,head,width}));
// M-468 (04/12/2026): a ordem é a da pessoa (app.js, ordemLista), arrastando a linha no Layout; a de fábrica é esta.
// Estoque leva as tags, que só trocam entre si; a Descrição e o Total ficam parados.
const MOV_ORDEM={attr:'data-mov-ordem',colunas:['erp.produtos2.movimentacao.colunas_ordem',()=>movColunas],tags:['erp.produtos2.movimentacao.tags_ordem',()=>movTags],desenhar:()=>movRender()};
const MOV_TAG_COL=50,movTagsNa=c=>c.key==='estoque'?movTagsVistas().length:0,movLargura=c=>c.width+movTagsNa(c)*MOV_TAG_COL;
// As colunas de menos de 90px têm 2px de recuo lateral.
const movFina=c=>c.width<90?' mov-fina':'';
const MOV_COLUNAS_KEY='erp.produtos2.movimentacao.colunas';
let movColunaEscolha=null;
// 09/12/2026: as colunas que os grupos da pessoa fecham (nivel.js, erpColunasDoGrupo; tabela estoque_movimentacao).
// A fechada some da lista, do Layout e do Excel; sem o Layout (tirado pelo grupo), valem as liberadas, na ordem de
// fábrica, e o que a pessoa escondeu ou reordenou neste navegador não conta (nem é apagado).
const movDoGrupo=()=>erpColunasDoGrupo('estoque_movimentacao');
const movOrdemDasColunas=()=>movDoGrupo().semLayout?movColunas:ordemLista(MOV_ORDEM);
const movColunaVista=key=>!movDoGrupo().ocultas.has(key)&&(movDoGrupo().semLayout||movColunaEscolhida(key));
// A escolha da própria pessoa (o que fica guardado neste navegador).
function movColunaEscolhida(key){
 if(!movColunaEscolha){movColunaEscolha={};try{const s=JSON.parse(localStorage.getItem(MOV_COLUNAS_KEY)||'{}');if(s&&typeof s==='object')for(const c of movColunas)if(typeof s[c.key]==='boolean')movColunaEscolha[c.key]=s[c.key];}catch(_){}}
 return movColunaEscolha[key]??true;
}
function movColunasMarcar(keys,vista){
 movColunaEscolhida('');for(const k of keys)movColunaEscolha[k]=vista;
 try{localStorage.setItem(MOV_COLUNAS_KEY,JSON.stringify(Object.fromEntries(movColunas.map(c=>[c.key,movColunaEscolhida(c.key)]))));}catch(_){}
}
const movColunasVisiveis=()=>movOrdemDasColunas().filter(c=>movColunaVista(c.key));
// M-388 (03/12/2026): cada tag de envio tem a caixinha dela no Layout, embaixo de Estoque. Neste navegador ficam só as
// ESCONDIDAS, em chave própria (a tag nova nasce à vista). A tag desmarcada no filtro também fica sem a coluna.
const MOV_TAGS_KEY='erp.produtos2.movimentacao.tags_escondidas';
let movTagsFora=null;
function movTagsEscondidas(){
 if(!movTagsFora){movTagsFora=new Set();try{const s=JSON.parse(localStorage.getItem(MOV_TAGS_KEY)||'[]');if(Array.isArray(s))movTagsFora=new Set(s.map(String));}catch(_){}}
 return movTagsFora;
}
function movTagsMarcar(tags,vista){
 const fora=movTagsEscondidas();for(const t of tags)vista?fora.delete(t):fora.add(t);
 try{localStorage.setItem(MOV_TAGS_KEY,JSON.stringify([...fora]));}catch(_){}
}
// Sem o Layout (tirado pelo grupo): todas as tags, na ordem de fábrica (a caixinha de cada uma fica no Layout).
const movTagsVistas=()=>(movDoGrupo().semLayout?movTags:ordemLista(MOV_ORDEM,'tags')).filter(t=>(movDoGrupo().semLayout||!movTagsEscondidas().has(t))&&!movOff.tag.has(t));

// ─── As linhas ───────────────────────────────────────────────────────────────────────────────────
const movTexto=v=>v===null||v===undefined?'':String(v).trim();
const movNum=v=>{const n=Number(v);return Number.isFinite(n)?n:0;};
// 18/12/2026: o Saldo e a Reserva que o servidor não sabe (null: o código que só o ERP tem, sem saldo no ERP) ficam
// null, nunca 0 (Number(null) é 0): a célula mostra "—" com a dica e a soma que o leva também fica null (movSomar).
const movNumOuNull=v=>v===null||v===undefined?null:movNum(v);
const movSomar=ns=>ns.some(n=>n===null)?null:ns.reduce((soma,n)=>soma+n,0);
const MOV_DESCONHECIDO='Saldo desconhecido: o ERP não sabe o saldo deste código.',MOV_DESCONHECIDO_SOMA='Algum produto da lista tem o saldo desconhecido.';
// A resposta: a lista, ou um objeto com ela (o servidor é de outro pedido; aceita os dois jeitos).
function movListaDe(d,...nomes){
 if(Array.isArray(d))return d;
 for(const k of [...nomes,'data','rows','itens','linhas'])if(Array.isArray(d?.[k]))return d[k];
 return null;
}
// M-386 (03/12/2026): os números de pedido das saídas do código. Resposta sem o campo: null, e a célula fica vazia
// (o "—" é só do zero).
const movPedidos=v=>Array.isArray(v)?[...new Set(v.map(movTexto))].filter(Boolean):null;
// M-872: os dias (AAAA-MM-DD, o mais antigo primeiro) em que a Conferência gerou o pagamento dos pedidos conferidos do
// código. Resposta sem o campo (servidor de antes): null, e a célula fica vazia (o "—" é de quem não tem pagamento).
const movFinanceiro=r=>Array.isArray(r?.financeiro_datas)?[...new Set(r.financeiro_datas.map(movTexto))].filter(dataDiaExiste).sort():r&&r.financeiro!==undefined?[movTexto(r.financeiro)].filter(dataDiaExiste):null;
// "a", "a e b", "a, b e c".
const movListaE=l=>l.length>1?`${l.slice(0,-1).join(', ')} e ${l.at(-1)}`:l[0]||'';
function movLinha(r){
 const sku=movTexto(r?.sku);
 return {sku,numero:movTexto(r?.numero)||sku,tag_envio:movTexto(r?.tag_envio),condicao:movTexto(r?.condicao),
  nome:movTexto(r?.nome),descricao:movTexto(r?.descricao)||movTexto(r?.nome),titulo_limpo:movTexto(r?.titulo_limpo)||movTexto(r?.descricao)||movTexto(r?.nome),produto_modelo:movTexto(r?.produto_modelo),
  produto_modelo_fabricante:movTexto(r?.produto_modelo_fabricante),cor:movTexto(r?.cor),categoria:movTexto(r?.categoria),centro_custo:movTexto(r?.centro_custo),situacao:movTexto(r?.situacao),
  entrada:Math.abs(movNum(r?.entrada)),saida:Math.abs(movNum(r?.saida)),saldo:movNumOuNull(r?.saldo),reserva:movNumOuNull(r?.reserva),
  pedidos_enviados:movPedidos(r?.pedidos_enviados),pedidos_conferidos:movPedidos(r?.pedidos_conferidos),conferido:r?.conferido===true,financeiro:movFinanceiro(r)};
}
// Por Código, com o número na ordem (b001.8 antes de b001.12).
const movOrdem=(a,b)=>a.sku.localeCompare(b.sku,'pt-BR',{numeric:true})||(a.sku<b.sku?-1:a.sku>b.sku?1:0);
const movLinhaDo=sku=>(movRows||[]).find(r=>r.sku===sku)||null;
// M-383: uma linha por produto — os códigos do mesmo `numero` (o servidor diz qual é; a tela não refaz a
// conta), no lugar do 1º deles. Sem as tags de envio, cada código na sua linha.
const movTagsDe=d=>Array.isArray(d?.tags_envio)?[...new Set(d.tags_envio.map(movTexto))].filter(Boolean).sort():[];
const movNumeroDe=r=>movTags.length?r.numero:r.sku;
function movProduto(chave,codigos){
 const primeiro=k=>codigos.find(r=>r[k])?.[k]||'',{nome,descricao}=codigos[0],n=codigos.filter(r=>r.conferido).length;
 const juntos=lista=>[...new Set(lista)].filter(Boolean).sort((a,b)=>a.localeCompare(b,'pt-BR')).join(', ');
 const condicao=juntos(codigos.flatMap(r=>r.condicao.split(',').map(movTexto)));
 const l={chave,codigos,nome,descricao,produto_modelo:primeiro('produto_modelo'),cor:primeiro('cor'),condicao,conferido:n===codigos.length,parcial:n>0&&n<codigos.length};
 // M-627: o Centro de custo e a categoria dos códigos da linha, sem repetir (A–Z), como a Condição.
 for(const k of ['centro_custo','categoria'])l[k]=juntos(codigos.map(r=>r[k]));
 // 18/12/2026: um código com o saldo desconhecido deixa o da linha desconhecido (null), como o Total da lista Produtos.
 for(const k of MOV_NUMEROS)l[k]=movSomar(codigos.map(r=>r[k]));
 // M-386: o pedido que saiu por duas tags do produto está uma vez só.
 for(const k of MOV_PEDIDOS)l[k]=codigos.every(r=>r[k])?[...new Set(codigos.flatMap(r=>r[k]))]:null;
 // M-872: os dias de pagamento dos códigos da linha, sem repetir.
 l.financeiro=codigos.every(r=>r.financeiro)?[...new Set(codigos.flatMap(r=>r.financeiro))].sort():null;
 return l;
}
// O Código da linha: o número, com as letras como o código as escreve.
const movNumeroTexto=l=>{const sku=l.codigos[0].sku;return sku.toLowerCase().startsWith(l.chave.toLowerCase())?sku.slice(0,l.chave.length):l.chave;};
// M-384: o código da tag clicada na linha (null = nenhuma). movCodigo: o código que a linha está mostrando,
// o da tag clicada ou o único dela; null = o total de vários códigos, que não abre o quadro nem confere.
function movClicado(l){const tag=movTagClicada.get(l.chave);return tag&&l.codigos.find(r=>r.tag_envio===tag)||null;}
const movCodigo=l=>movClicado(l)||(l.codigos.length===1?l.codigos[0]:null);
// Troca a tag da linha ('' = o total); o quadro aberto nela fecha.
function movTagTrocar(chave,tag){
 if((movTagClicada.get(chave)||'')===tag)return;
 if(tag)movTagClicada.set(chave,tag);else movTagClicada.delete(chave);
 const r=movQuadro&&movLinhaDo(movQuadro.sku);if(r&&movNumeroDe(r)===chave)movQuadroFechar();
}
// A coluna da tag saiu da tela (pelo Layout ou, M-388, pelo filtro por tag), ou a lista nova não tem mais aquele
// código: a linha volta ao total. O que outro filtro esconde não conta (a tag clicada volta com ele).
function movTagConfere(){
 const vistas=movColunaVista('estoque')?movTagsVistas():[];
 for(const [chave,tag] of movTagClicada)if(!vistas.includes(tag)||movRows&&!movRows.some(r=>r.tag_envio===tag&&movNumeroDe(r)===chave))movTagTrocar(chave,'');
}

// Filtros como os da lista Produtos, com as opções que as linhas têm; os de número, pelo sinal (Estoque pelo
// Saldo). M-387: Cor e Condição pelo texto da célula, na lista inteira (e nas linhas que Tags, Centro de custo,
// Categoria e Situação reduzem: o texto delas pode ser outro). M-388: Tags, só as tags de envio. M-627: Centro de
// custo e Produto categoria, pelo valor de cada código; o vazio de todos é "(em branco)".
function movOpcoes(key){
 if(key==='tag')return movTags.map(t=>[t,t]);
 if(MOV_SINAL[key])return [['N','Negativo'],['P','Positivo'],['Z','Zerado']];
 if(key==='conferido')return [['N','Não'],['S','Sim']];
 const vistos=new Set();let vazio=false;
 for(const r of MOV_POR_CODIGO.includes(key)?movRows||[]:[...movJuntar(movRows||[]),...movJuntar(movCodigosFiltrados())]){const v=r[key];if(v)vistos.add(v);else vazio=true;}
 return [...[...vistos].sort((a,b)=>a.localeCompare(b,'pt-BR')).map(v=>[v,v]),...(vazio?[[MOV_SEM,'(em branco)']]:[])];
}
// 18/12/2026: o saldo desconhecido (null) cai no Zerado, como nas listas Produtos ("Zerado" segue com o desconhecido).
function movFatia(r,key){
 if(key==='conferido')return r.conferido?'S':'N';
 const n=r[MOV_SINAL[key]];return n===undefined?r[key]||MOV_SEM:n<0?'N':n>0?'P':'Z';
}
// Ligado: alguma opção desmarcada.
const movFiltroLigado=key=>movOff[key].size>0&&movOpcoes(key).some(([v])=>movOff[key].has(v));
// M-385 (03/12/2026): Tags, Categoria e Situação olham cada código, e a linha leva só os que passam (M-627: e o
// Centro de custo). A busca (em qualquer código da linha, ou o número dela) e os outros filtros valem para a linha
// inteira, pelo total dela.
// M-388: com alguma tag de envio desmarcada, só os códigos das marcadas (o que só aparece no Total sai).
function movCodigosFiltrados(){
 const marcadas=movFiltroLigado('tag')?movTags.filter(t=>!movOff.tag.has(t)):null,ligados=MOV_POR_CODIGO.filter(k=>k!=='tag'&&movOff[k].size);
 return (movRows||[]).filter(r=>(!marcadas||marcadas.includes(r.tag_envio))&&!ligados.some(k=>movOff[k].has(movFatia(r,k))));
}
function movJuntar(codigos){
 const porNumero=new Map();
 for(const r of codigos){const chave=movNumeroDe(r),linha=porNumero.get(chave);if(linha)linha.push(r);else porNumero.set(chave,[r]);}
 return [...porNumero].map(([chave,daLinha])=>movProduto(chave,daLinha));
}
function movFiltradas(){
 const q=movQuery.trim().toLowerCase(),ligados=Object.keys(movOff).filter(k=>!MOV_POR_CODIGO.includes(k)&&movOff[k].size);
 // M-639: a Descrição à vista é o nome gravado (igual ao nome); a busca procura no título limpo de antes
 // (titulo_limpo, que o servidor manda à parte), no mesmo lugar, para achar tudo o que achava (item 4).
 const acha=l=>!q||l.chave.toLowerCase().includes(q)||l.codigos.some(r=>`${r.sku} ${r.nome} ${r.titulo_limpo} ${r.cor} ${r.produto_modelo} ${r.produto_modelo_fabricante}`.toLowerCase().includes(q));
 return movJuntar(movCodigosFiltrados()).filter(l=>acha(l)&&!ligados.some(k=>movOff[k].has(movFatia(l,k))));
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
 movChave=`${de}|${ate}`;const seq=++movSeq,marcas=movMarcas=new Map(movConferindo);movCarregando=true;movErro='';movAvisos.clear();
 let linhas=null,tags=[],semAcesso=false;
 try{
  const r=await movLer(`/api/estoque/movimentacao?${new URLSearchParams({de,ate})}`),d=await r.json().catch(()=>null);
  linhas=r.ok?movListaDe(d,'produtos'):null;tags=movTagsDe(d);semAcesso=movSemAcessoStatus(r.status);
 }catch(_){linhas=null;}
 if(seq!==movSeq)return;
 movCarregando=false;
 if(semAcesso){movSemAcesso();movRender();return;}
 if(linhas){
  movRows=linhas.map(movLinha).filter(r=>r.sku).sort(movOrdem);movTags=tags;movLido={de,ate};movErro='';
  // M-385: a marca em andamento (ou feita enquanto a lista vinha) não some com a resposta.
  for(const r of movRows){const m=marcas.get(r.sku);if(m&&m.dia===de&&de===ate)r.conferido=m.marcar;}
  if(marcas.size)movMarcaReler();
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
// M-1018: e a plataforma e o número do pedido nela (canal, numero_loja: M-1017), só nas saídas de venda achadas.
function movLancamento(l){
 return {data_hora:movTexto(l?.data_hora),quem:movTexto(l?.quem),quantidade:Math.abs(movNum(l?.quantidade)),observacao:movTexto(l?.observacao),pedido:movTexto(l?.pedido),canal:movTexto(l?.canal),numero_loja:movTexto(l?.numero_loja)};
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
// escondida no Layout; M-384: ou a linha não mostra mais aquele código): o quadro fecha.
function movQuadroConfere(pagina){
 const q=movQuadro;if(!q)return;
 const campo=movCampo(q.tipo);
 if(!movColunaVista(campo)||!pagina.some(l=>{const r=movCodigo(l);return r?.sku===q.sku&&r[campo]>0;}))movQuadroFechar();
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
// M-1018 (Prévia 178): com o número na plataforma, o símbolo dela + o número (pedidoMarca, product-stock.js), no texto e no
// link; sem ele, o "V" + nº do Bling de hoje. O clique continua pelo nº do Bling.
function movPedidoTexto(l){
 const marca=pedidoMarca(l),numero=marca?l.numero_loja:l.pedido;
 return `<span class="order-link mov-pedido-texto" aria-label="Pedido de venda ${esc(numero)}">${marca||`<span class="v-badge" aria-hidden="true">V</span>${esc(l.pedido)}`}</span>`;
}
function movSaidaLinha(l){
 const pedido=l.pedido?(movSo()?movPedidoTexto(l):orderLink(l.pedido,l)):l.quem?MOV_TRACO:'Ajuste automático';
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
// M-385: a marca é por código e paga estoque de terceiro — só grava no código que a linha está mostrando.
async function movConferir(sku,marcar){
 const r=movLinhaDo(sku),lido=movLido;
 if(movSo()&&!erpPessoa?.editar){movRender();return;}
 if(!r||!lido||lido.de!==lido.ate||movConferindo.has(sku)||!movPagina.some(l=>movCodigo(l)===r)){movRender();return;}
 const antes=r.conferido,marca={dia:lido.de,marcar},marcaAntes=movMarcas.get(sku);r.conferido=marcar;movConferindo.set(sku,marca);movMarcas.set(sku,marca);movAvisos.delete(sku);movMarcaReler();movRender();
 let erro='';
 try{
  const p=new URLSearchParams({section:'estoque',reference_id:sku,reference_date:lido.de,conferido:String(marcar)});
  const resp=await fetch(`/api/estoque/check?${p}`,{method:'POST',credentials:'same-origin',headers:{Accept:'application/json'}});
  if(!resp.ok){const d=await resp.json().catch(()=>null),codigo=d?.detail?.code;
   erro=resp.status===403?(codigo==='tag_not_allowed'?MOV_FORA_DA_TAG:'Sem permissão para conferir.'):davinciErrorText(d,resp.status,false);
   // M-258 item 9: no nível só Movimentação, o ✓ também mostra que o acesso acabou (401; 403 de suspenso ou sem tag).
   // 12/12/2026: o 403 tag_not_allowed (este código) e o "forbidden" (sem "editar") ficam só no aviso, na linha.
   if(movSo()&&(resp.status===401||resp.status===403&&MOV_SEM_ACESSO_CODIGOS.includes(codigo))){movConferindo.delete(sku);movSemAcesso();movRender();return;}}
 }catch(_){erro='Sem resposta do DaVinci. Tente de novo.';}
 movConferindo.delete(sku);
 const atual=movLinhaDo(sku),mesmoDia=movLido&&movLido.de===lido.de&&movLido.ate===lido.ate;
 // M-385: a recusada sai das marcas, e a de antes dela, que foi aceita, continua valendo. 12/12/2026: e a linha avisa.
 if(erro){if(marcaAntes)movMarcas.set(sku,marcaAntes);else movMarcas.delete(sku);if(atual&&mesmoDia){atual.conferido=antes;movAvisos.set(sku,erro);}message(erro,true);}
 else if(atual&&mesmoDia)atual.conferido=marcar;
 movRender();movMarcaReler();
}
// M-386: terminado o último Conferido (cliques seguidos, uma vez só), a lista é relida em silêncio (movReler), para
// os Pedidos conferidos e o contador acompanharem. Também depois da lista que já vinha quando o Conferido foi clicado.
const MOV_MARCA_MS=1000;
let movMarcaTimer=0;
function movMarcaReler(){clearTimeout(movMarcaTimer);if(!movConferindo.size)movMarcaTimer=setTimeout(movReler,MOV_MARCA_MS);}

// ─── Desenho ─────────────────────────────────────────────────────────────────────────────────────
const movSel=v=>String(v).replace(/["\\]/g,'\\$&');
function movAbrirCelula(l,campo,cls){
 const r=movCodigo(l),tipo=campo==='entrada'?'entradas':'saidas',n=(r||l)[campo];
 if(!n)return `<td class="${cls}">${MOV_TRACO}</td>`;
 // M-384: o total de vários códigos não abre o quadro (que é de um código só).
 if(!r)return `<td class="${cls}" title="${MOV_DICA_ABRIR}">${qty(n)}</td>`;
 const aberto=!!movQuadro&&movQuadro.tipo===tipo&&movQuadro.sku===r.sku;
 return `<td class="${cls} mov-abrir-cell${aberto?' is-open':''}"><button type="button" class="p2-stock mov-abrir" data-mov-abrir="${esc(`${tipo}|${r.sku}`)}" aria-expanded="${aberto}">${qty(n)}</button></td>`;
}
function movConferidoCelula(l,cls){
 // M-258: sem Controle de Estoque "editar", a caixinha mostra a marca e fica travada.
 const r=movCodigo(l),semEditar=movSo()&&!erpPessoa?.editar,umDia=!!movLido&&movLido.de===movLido.ate;
 const texto=semEditar?MOV_SEM_EDITAR:!umDia?MOV_DICA_DIAS:r?'':MOV_DICA_TAG,dica=texto?` title="${texto}"`:'';
 // M-385: a do total de vários códigos não leva código nenhum (data-mov-travada): mostra (tique, traço ou
 // vazia) e nunca grava. Sem disabled, para ficar na cor do tema; o clique nela não faz nada.
 const alvo=r?`data-mov-conferir="${esc(r.sku)}"`:`data-mov-travada="${esc(l.chave)}"${l.parcial?' data-mov-parcial':''}`;
 const trava=semEditar||!umDia||r&&movConferindo.has(r.sku)?'disabled':r?'':'aria-disabled="true"';
 // 12/12/2026: o Conferido que não gravou (recusado ou sem resposta) avisa na própria linha; o motivo fica no title.
 const recusa=(r?[r]:l.codigos).map(c=>movAvisos.get(c.sku)).find(Boolean);
 const aviso=recusa?` <span class="mov-aviso" data-mov-aviso="${esc(r?r.sku:l.chave)}" title="${esc(recusa)}">${MOV_AVISO}</span>`:'';
 return `<td class="${cls} mov-conferido"${dica}><input type="checkbox" ${alvo} aria-label="Conferido: ${esc(r?r.sku:movNumeroTexto(l))}" ${(r||l).conferido?'checked':''} ${trava}${dica}>${aviso}</td>`;
}
// M-383: o Disponível (Saldo − Reserva) do código de cada tag ("—" sem código) e a soma de todos os códigos
// da linha, também os fora das tags. M-384: o clique na tag mostra só ela na linha; no Total, volta.
// 18/12/2026: com o Saldo ou a Reserva desconhecidos, o Disponível também (null, "—"), nunca 0.
const movDisponivel=r=>r.saldo===null||r.reserva===null?null:r.saldo-r.reserva;
function movEstoqueCelulas(l){
 const clicado=movClicado(l);
 const tag=t=>{
  const r=l.codigos.find(r=>r.tag_envio===t);if(!r)return `<td class="p2-num mov-fina">${MOV_TRACO}</td>`;
  const dica=` title="${esc(r.sku)}"`;
  return `<td class="p2-num mov-fina${r===clicado?' is-clicada':''}"${dica}><button type="button" class="p2-stock" data-mov-tag="${esc(`${t}|${l.chave}`)}" aria-pressed="${r===clicado}"${dica}>${qty(movDisponivel(r))}</button></td>`;
 };
 return `${movTagsVistas().map(tag).join('')}<td class="p2-num mov-fina mov-total"><button type="button" class="p2-stock" data-mov-total="${esc(l.chave)}">${qty(movDisponivel(l))}</button></td>`;
}
function movCelula(c,l){
 const clicado=movClicado(l),r=clicado||l,cls=`p2-num${movFina(c)}`;
 switch(c.key){
  case 'produto_modelo':case 'cor':case 'condicao':case 'centro_custo':case 'categoria':return movCelulaTexto(l[c.key],cls);
  case 'code':return movCelulaTexto(clicado?clicado.sku:movNumeroTexto(l),cls);
  case 'estoque':return movEstoqueCelulas(l);
  case 'entrada':case 'saida':return movAbrirCelula(l,c.key,cls);
  // Vazio e zero "—", menos o Saldo (18/12/2026: no Saldo, o "—" é o desconhecido, com a dica).
  case 'saldo':return `<td class="${cls}"${r.saldo===null?` title="${MOV_DESCONHECIDO}"`:''}>${qty(r.saldo)}</td>`;
  case 'reserva':return `<td class="${cls}">${r.reserva?qty(r.reserva):MOV_TRACO}</td>`;
  case 'pedidos_enviados':case 'pedidos_conferidos':return `<td class="${cls}">${r[c.key]?r[c.key].length?qty(r[c.key].length):MOV_TRACO:''}</td>`;
  case 'conferido':return movConferidoCelula(l,cls);
  case 'financeiro':return movFinanceiroCelula(r.financeiro,cls);
 }
 return '<td></td>';
}
// M-872: a data dd/mm em que a Conferência gerou o pagamento (vários dias: o mais novo, todos na dica, por inteiro);
// sem pedido conferido pago no período, "—".
function movFinanceiroCelula(datas,cls){
 if(!datas)return `<td class="${cls}"></td>`;
 if(!datas.length)return `<td class="${cls}">${MOV_TRACO}</td>`;
 return `<td class="${cls} mov-financeiro" title="${esc(`Pagamento gerado em ${movListaE(datas.map(dataDiaBr))}`)}">${esc(dataDiaBr(datas.at(-1)).slice(0,5))}</td>`;
}
const movLinhaHtml=(l,cols)=>`<tr data-mov-row="${esc(l.chave)}"${movQuadro&&movCodigo(l)?.sku===movQuadro.sku?' class="is-open"':''}><td class="mov-desc desc-inteira"${l.nome&&l.nome!==l.descricao?` title="${esc(l.nome)}"`:''}>${esc(l.descricao||MOV_TRACO)}</td>${cols.map(c=>movCelula(c,l)).join('')}</tr>`;
// M-383: com o Estoque à vista, dois andares de 24px ("Estoque" em cima das tags e do Total); os outros
// títulos ocupam os dois.
function movCabeca(cols){
 // Sem o Layout (tirado pelo grupo da pessoa), a coluna não muda de lugar pelo cabeçalho.
 const dois=cols.some(c=>c.key==='estoque'),alto=dois?' rowspan="2"':'',arrasta=!movDoGrupo().semLayout;
 // M-1020: cada título com o nome inteiro na dica (o que não couber termina em "…", nunca passa para a vizinha).
 const th=c=>`<th class="p2-num${movFina(c)}"${c.key==='estoque'?` colspan="${movTagsNa(c)+1}"`:alto} data-column="${c.key}" title="${esc(c.head)}"${arrasta?ordemTh(MOV_ORDEM,c.key):''}>${esc(c.head)}</th>`;
 const saldo=t=>`<th class="p2-num mov-fina" data-mov-saldo="${esc(t)}" title="${esc(t)}"${t==='Total'||!arrasta?'':ordemTh(MOV_ORDEM,t,'tags')}>${esc(t)}</th>`;
 return `<thead><tr><th class="mov-desc"${alto} title="Descrição">Descrição</th>${cols.map(th).join('')}</tr>${dois?`<tr>${[...movTagsVistas(),'Total'].map(saldo).join('')}</tr>`:''}</thead>`;
}
// M-628 (07/12/2026): a linha de Total, a última da tabela, em todas as páginas: a lista filtrada inteira (a do contador,
// depois de busca, filtros e Data), sempre pelo total de cada linha (nunca a tag clicada, como o contador e o Excel).
// Uma célula por coluna à vista, na ordem do Layout; só as seis abaixo têm número, no formato das células (zero, "—"):
// Entrada e Saída somam o período, Saldo e Reserva os de agora, e Pedidos enviados e conferidos contam o pedido uma vez
// só (a conta do contador, não a soma da coluna). "Total dos N produtos" ocupa as colunas antes da 1ª das seis à vista;
// sem nenhuma delas à vista (ou sem a lista lida), não há linha de Total. Resposta sem os pedidos: vazia, como a célula.
const MOV_SOMAS=['entrada','saida','saldo','reserva','pedidos_enviados','pedidos_conferidos'];
function movSoma(linhas,cols){
 const i=cols.findIndex(c=>MOV_SOMAS.includes(c.key));if(!movRows||i<0)return '';
 const celulas=c=>1+movTagsNa(c),antes=cols.slice(0,i).reduce((n,c)=>n+celulas(c),1);
 const total=k=>!MOV_PEDIDOS.includes(k)?movSomar(linhas.map(l=>l[k])):linhas.every(l=>l[k])?new Set(linhas.flatMap(l=>l[k])).size:null;
 // 18/12/2026: Saldo ou Reserva com algum desconhecido na lista: "—" com a dica (nunca a soma dos outros como se fosse 0).
 const td=c=>{
  if(!MOV_SOMAS.includes(c.key))return '<td></td>'.repeat(celulas(c));
  const n=total(c.key);
  if(n===null&&!MOV_PEDIDOS.includes(c.key))return `<td data-mov-soma="${c.key}" title="${MOV_DESCONHECIDO_SOMA}">${MOV_TRACO}</td>`;
  return `<td data-mov-soma="${c.key}">${n===null?'':n?qty(n):MOV_TRACO}</td>`;
 };
 const texto=linhas.length===1?'Total de 1 produto':`Total dos ${qty(linhas.length)} produtos`;
 return `<tfoot data-mov-somas><tr><td class="mov-soma-texto" colspan="${antes}" data-mov-soma-texto>${texto}</td>${cols.slice(i).map(td).join('')}</tr></tfoot>`;
}
function movTabela(linhas,cols,todas){
 const vazio=movCarregando&&!movRows?'Carregando…':'Nenhum produto corresponde à pesquisa.';
 const corpo=linhas.map(l=>movLinhaHtml(l,cols)).join('')||empty(cols.reduce((n,c)=>n+1+movTagsNa(c),1),vazio);
 return `<div class="p2-frame p2-list-frame mov-frame" data-mov-frame><table class="p2-grid p2-list mov-grid"><colgroup><col class="mov-col-desc">${cols.map(c=>`${'<col class="mov-col-tag">'.repeat(movTagsNa(c))}<col class="mov-col-${c.key}">`).join('')}</colgroup>${movCabeca(cols)}<tbody>${corpo}</tbody>${movSoma(todas,cols)}</table></div>`;
}
function movPaginas(n){
 return `<div class="reference-pager p2-pager mov-pager"><span>${Math.min(movOffset+1,n)}–${Math.min(movOffset+MOV_PAGINA,n)} de ${n}</span><div><button type="button" class="action" data-mov-pagina="-1" ${movOffset===0?'disabled':''}>Anterior</button><button type="button" class="action" data-mov-pagina="1" ${movOffset+MOV_PAGINA>=n?'disabled':''}>Próxima</button></div></div>`;
}
function movFiltroRotulo(key){const op=movOpcoes(key),on=op.filter(([v])=>!movOff[key].has(v)).length;return on<op.length?`${movFiltroNomes[key]} (${on})`:movFiltroNomes[key];}
const movOpcoesTopo=key=>`<div class="catalog-bar-menu-head"><button type="button" data-mov-todas="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-mov-nenhuma="${key}">Limpar</button></div>`;
const movOpcoesCaixas=key=>movOpcoes(key).map(([v,t])=>`<label><input type="checkbox" data-mov-opcao="${key}" value="${esc(v)}" ${movOff[key].has(v)?'':'checked'}>${esc(t)}</label>`).join('')||'<p class="catalog-bar-note">Nenhuma opção.</p>';
// M-258: com uma tag só, "Tags: .pi" (ou "Tags: mala"), cinza, sem seta e travado (M-388: e sem o "Filtrar" do
// Estoque); com duas ou mais, o menu.
const movTagFixa=()=>movSo()&&erpPessoa?.tags?.length===1;
function movFiltroMenu(key){
 if(key==='tag'&&movTagFixa())return `<div class="catalog-bar-filter" data-mov-menu-wrap><button type="button" class="catalog-bar-button mov-tag-fixa" data-mov-tag-fixa disabled aria-disabled="true">Tags: ${esc(erpTagTexto(erpPessoa.tags[0]))}</button></div>`;
 const aberto=movMenu===key,menu=aberto?`<div class="catalog-bar-menu" data-mov-menu-box="${key}" role="group" aria-label="${movFiltroNomes[key]}">${movOpcoesTopo(key)}<div class="catalog-bar-options">${movOpcoesCaixas(key)}</div></div>`:'';
 // M-387: ligado, cheio na cor do tema.
 return `<div class="catalog-bar-filter" data-mov-menu-wrap><button type="button" class="catalog-bar-button${movFiltroLigado(key)?' is-filtered':''}" data-mov-menu="${key}" aria-haspopup="true" aria-expanded="${aberto}">${esc(movFiltroRotulo(key))}${catalogBarIcons.down}</button>${menu}</div>`;
}
// Data (filtro sempre ligado): "Limpar"; Hoje / Últimos 7 dias / Últimos 30 dias; o traço; De e Até.
function movDataMenu(){
 const aberto=movMenu==='data';
 const linha=(k,rotulo,valor)=>`<label class="pv-data-linha"><span>${rotulo}</span><input type="date" data-mov-data="${k}" value="${esc(valor)}" aria-label="Data ${rotulo==='De'?'de':'até'}"></label>`;
 const menu=aberto?`<div class="catalog-bar-menu lst-menu mov-menu-data" data-mov-menu-box="data" role="group" aria-label="Data"><div class="catalog-bar-menu-head"><button type="button" data-mov-data-limpar>Limpar</button></div><div class="catalog-bar-options pv-data-atalhos">${periodoCaixinhas('data-mov-atalho',movAtalho)}</div><div class="pv-data">${linha('de','De',movDe)}${linha('ate','Até',movAte)}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-mov-menu-wrap><button type="button" class="catalog-bar-button is-filtered" data-mov-menu="data" aria-haspopup="true" aria-expanded="${aberto}">Data${catalogBarIcons.down}</button>${menu}</div>`;
}
// Layout: "Marcar todas · Limpar · Ordem original" e as colunas do centro. M-387: o "Filtrar" abre, embaixo da linha,
// o quadro do filtro, como no Layout da lista Produtos; a coluna escondida não desliga o filtro dela.
// M-388: embaixo de Estoque, as tags de envio: a caixinha (só mostra ou esconde a coluna dela) e o saldo, a soma da
// coluna na lista inteira, sem busca nem filtro.
// 18/12/2026: um código da tag com o saldo desconhecido deixa o dela "—"; a tag sem código, 0.
const movTagSaldo=t=>movRows?qty(movSomar(movRows.filter(r=>r.tag_envio===t).map(movDisponivel))):'';
const movLayoutTags=()=>ordemLista(MOV_ORDEM,'tags').map(t=>`<div class="p2-layout-row p2-layout-tag">${ordemAlca(MOV_ORDEM,t,'tags')}<label><input type="checkbox" data-mov-coluna-tag="${esc(t)}" ${movTagsEscondidas().has(t)?'':'checked'}>${esc(t)}</label><span data-mov-tag-saldo="${esc(t)}">${movTagSaldo(t)}</span></div>`).join('');
function movLayoutMenu(){
 if(movDoGrupo().semLayout)return ''; // o grupo da pessoa tirou o Layout desta tabela
 const aberto=movMenu==='layout',ligado=Object.values(movFiltrar).some(movFiltroLigado);
 const linha=c=>{
  const k=c.key==='estoque'&&movTagFixa()?'':movFiltrar[c.key],on=!!k&&movFiltroLigado(k),quadro=!!k&&movFiltrarAbertos.has(c.key),texto=on?'Filtro ligado':'Filtrar';
  const link=k?`<button type="button" class="p2-layout-link${on?' is-on':''}" data-mov-filtrar="${c.key}" aria-expanded="${quadro}" aria-label="${texto}: ${esc(c.label)}">${texto}</button>`:'';
  return `<div class="p2-layout-row" data-mov-coluna-row="${c.key}">${ordemAlca(MOV_ORDEM,c.key)}<label><input type="checkbox" data-mov-coluna="${c.key}" ${movColunaVista(c.key)?'checked':''}>${esc(c.label)}</label>${link}</div>${c.key==='estoque'?movLayoutTags():''}${quadro?`<div class="p2-layout-filter" data-mov-filtrar-box="${c.key}" role="group" aria-label="Filtrar ${esc(c.label)}">${movOpcoesTopo(k)}<div class="p2-layout-values" data-mov-rola="${c.key}">${movOpcoesCaixas(k)}</div></div>`:''}`;
 };
 const menu=aberto?`<div class="catalog-bar-menu p2-layout-menu lst-menu" data-mov-menu-box="layout" data-mov-rola="layout" role="group" aria-label="Layout"><div class="catalog-bar-menu-head"><button type="button" data-mov-colunas-todas>Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-mov-colunas-limpar>Limpar</button>${ordemOriginal(MOV_ORDEM)}</div><div class="p2-layout-options">${ordemLista(MOV_ORDEM).filter(c=>!movDoGrupo().ocultas.has(c.key)).map(linha).join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-mov-menu-wrap><button type="button" class="catalog-bar-button${ligado?' is-filtered':''}" data-mov-menu="layout" aria-haspopup="true" aria-expanded="${aberto}" title="Escolher as colunas que a lista mostra">Layout${catalogBarIcons.down}</button>${menu}</div>`;
}
// O contador: a lista filtrada inteira, sempre pelo total da linha. M-386: o pedido que está em duas linhas conta uma vez.
function movConta(linhas){
 const pedidos=k=>new Set(linhas.flatMap(l=>l[k])).size;
 const conta=[plural(linhas.length,'produto','produtos'),plural(linhas.filter(l=>l.conferido).length,'conferido','conferidos')];
 if(linhas.every(l=>MOV_PEDIDOS.every(k=>l[k])))conta.push(plural(pedidos('pedidos_enviados'),'pedido enviado','pedidos enviados'),plural(pedidos('pedidos_conferidos'),'pedido conferido','pedidos conferidos'));
 return conta.join(' · ');
}
// A barra: Buscar | Estoque | Tags | Situação | Data | Layout | Excel | Atualizar | contador (M-627: sem a Categoria,
// que é o "Filtrar" da coluna Produto categoria).
function movBarra(filtradas){
 const conta=movRows?movConta(filtradas):movCarregando?'Carregando…':'';
 return `<form id="movimentacao-bar" class="catalog-bar" role="search" data-mov-bar><label class="catalog-bar-search">${catalogBarIcons.search}<input name="query" data-mov-q value="${esc(movQuery)}" maxlength="300" placeholder="Buscar por SKU ou descrição..." aria-label="Buscar por SKU ou descrição" autocomplete="off"></label>${Object.keys(movFiltroNomes).map(movFiltroMenu).join('')}${movDataMenu()}${movLayoutMenu()}<button type="button" class="catalog-bar-button" data-mov-excel ${movRows?'':'disabled'}>${catalogBarIcons.download}Excel</button><button type="button" class="catalog-bar-button catalog-bar-primary" data-mov-atualizar>${catalogBarIcons.refresh}Atualizar</button><div class="catalog-bar-end"><span class="catalog-bar-count" data-mov-count>${conta}</span></div></form>`;
}
// A aba (app.js, products()). Ao entrar: lê de novo, sem menu nem quadro abertos.
function movimentacaoPage(){
 movFoco=movFocoAgora();movRolagem=[...document.querySelectorAll('[data-mov-rola]')].map(el=>[el.dataset.movRola,el.scrollTop]);
 // M-1020: e a moldura volta para o começo (a Descrição à vista), sem a rolagem para o lado de antes.
 if(!movNaTelaAntes){movChave=null;movMenu='';movQuadroFechar();movFrameLeft=0;}
 movEnsure();movTagConfere();
 const cols=movColunasVisiveis(),filtradas=movLista=movFiltradas();
 if(movOffset>=filtradas.length)movOffset=filtradas.length?Math.floor((filtradas.length-1)/MOV_PAGINA)*MOV_PAGINA:0;
 const pagina=movPagina=filtradas.slice(movOffset,movOffset+MOV_PAGINA);
 movQuadroConfere(pagina);
 let lista;
 if(movInvalida)lista='<p class="lst-erro" role="alert" data-mov-confira>Confira De e Até.</p>';
 else if(movErro===MOV_SEM_ACESSO)lista=`<p class="lst-erro" role="alert" data-mov-sem-acesso>${esc(movErro)}</p>`;
 else if(movErro)lista=`<p class="lst-erro" role="alert" data-mov-erro>${esc(movErro)} <button type="button" class="lst-link" data-mov-retry>Tentar de novo</button></p>`;
 else lista=movTabela(pagina,cols,filtradas)+movPaginas(filtradas.length);
 // M-1018: o quadro das Saídas com até 490px (mov-split-saidas, product-movement.css); o das Entradas, os 400px de sempre.
 const corpo=movQuadro?`<div class="p2-split mov-split${movQuadro.tipo==='saidas'?' mov-split-saidas':''}"><div class="p2-split-list">${lista}</div>${movQuadroHtml()}</div>`:lista;
 return `<section class="native-list mov-list" data-mov-tela>${movBarra(filtradas)}${corpo}</section>`;
}
function movRender(){if(movNaTela()&&(movSo()||typeof state!=='undefined'&&state))render();}

// ─── M-258: só a aba Movimentação (nivel.js, app.js erpAbrir) ────────────────────────────────────
// Sem o state do ERP: a tela é sempre Estoque › Movimentação, já aberta, com uma aba só; endereço,
// Voltar e F5 não levam a outra (o render do app.js vem direto para cá; o menu e o cabeçalho do ERP
// ficam escondidos e sem clique, nivel.js).
function movSoAbrir(){
 document.body.classList.add('embedded','so-movimentacao');
 document.getElementById('abertura')?.remove();
 // 09/12/2026: quem tem o Pedidos de consulta (erp_pedidos) e veio por ele (#orders), ou não tem o Estoque, abre o
 // Pedidos (pedidos2.js, pvConsultaAbrir; se o arquivo ainda não rodou, assim que rodar).
 // 11/12/2026: quem tem as abas de anúncios (erp_anuncios) também tem o Estoque.
 const estoque=!!(erpPessoa?.produtos||erpPessoa?.movimentacao||erpPessoa?.anuncios);
 // M-959 (16/12/2026): também quem só tem a subaba Devolução da Pedidos. M-1015 (17/12/2026): ou só a Manutenção.
 if((erpPessoa?.pedidos||erpPessoa?.devolucao||erpPessoa?.manutencao)&&(!estoque||location.hash.slice(1).split('/')[0]==='orders')){
  if(typeof pvConsultaAbrir==='function')pvConsultaAbrir();else document.addEventListener('DOMContentLoaded',()=>pvConsultaAbrir(),{once:true});
  return;
 }
 // M-795 (11/12/2026): abre no Gerente para quem o vê; senão, na 1ª aba da fileira (movSoAbasLista, A–Z). Até 11/12:
 // Produtos, senão Movimentação, senão Anúncios. Eduardo 12/12/2026: o pessoal do estoque sem a caixinha "Estoque —
 // aba Gerente" do grupo fica só com a Movimentação e abre nela.
 page='products';productsView=movSoAbasLista()[0][0];editingProduct=null;
 // M-1114 (18/12/2026): o ?aba=anuncios do link antigo da Logística › Flex › Anúncios Flex abre os Anúncios de quem os
 // vê (listings-tab.js: anuAbrirAba confere e tira o ?aba= do endereço); quem não os vê fica na 1ª aba de sempre.
 if(typeof anuAbaPedida==='function'&&anuAbaPedida()&&!anuAbrirAba()){
  try{const q=new URLSearchParams(location.search);q.delete('aba');const qs=q.toString();history.replaceState(null,'',`${location.pathname}${qs?'?'+qs:''}#products`);}catch(_){}
 }
 try{history.replaceState(null,'',`${location.pathname}${location.search}#products`);}catch(_){}
 // M-795: a lista da Produtos de consulta só quando a tela abre nela (as outras abas não a usam; o clique nela lê).
 if(productsView===CONS_VIEW)consLer();
 render();
}
function movSoRender(){
 // 09/12/2026: no Pedidos de consulta, o desenho é o dele (pedidos2.js).
 if(page==='orders'&&typeof pvConsulta==='function'&&pvConsulta()){pvConsultaDesenhar();if(typeof gerenteAfterRender==='function')gerenteAfterRender();return;}
 // M-718 (10/12/2026): a aba Gerente, para quem a vê (gerente.js; Eduardo 12/12: a caixinha "Estoque — aba Gerente").
 const gerente=productsView==='gerente'&&movSoGerente();
 // 05/12/2026: com a permissão estoque_produtos, também a aba Produtos de consulta (product-consulta.js).
 // 11/12/2026: as abas Anúncios e Produto x Anúncio (listings-tab.js, produto-anuncio.js), para quem tem a permissão
 // `produtos` (erp_anuncios): as mesmas do completo, lendo pela API do DaVinci. Sem outra aba, é nelas que a tela abre.
 const anuncios=!gerente&&!!erpPessoa?.anuncios&&(MOV_SO_ANUNCIOS.includes(productsView)||!erpPessoa.produtos&&!erpPessoa.movimentacao)?(productsView==='product_ads'?'product_ads':'listings'):'';
 const consulta=!gerente&&!anuncios&&!!erpPessoa?.produtos&&(productsView===CONS_VIEW||!erpPessoa.movimentacao);
 // 11/12/2026 (dono: "a aba Conferência é só do administrador"): quem entra por tag não tem a Conferência. Qualquer
 // outra aba pedida (o clique, o endereço, um passo antigo do Voltar, o productsView que ficou de antes) cai na
 // Movimentação — também no redesenho de cada minuto, que passa por aqui.
 const vista=gerente?'gerente':anuncios||(consulta?CONS_VIEW:'movimentacao');
 page='products';productsView=vista;editingProduct=null;
 const b=document.body;b.dataset.screen='products';b.dataset.productsTab=consulta?'products':vista;b.dataset.productEditor='false';b.dataset.ordersView='';
 document.getElementById('title').textContent='Estoque';document.getElementById('subtitle').textContent='';
 content.innerHTML=`${movSoAbas()}${gerente?gerentePage():anuncios==='listings'?listingsPage():anuncios?productAdsPage():consulta?consultaPage():movimentacaoPage()}`;
 movAfterRender();if(consulta){consMinimo();movMenuCabe();}if(anuncios)anunciosAfterRender();
 if(typeof gerenteAfterRender==='function')gerenteAfterRender();
}
const MOV_SO_ANUNCIOS=['listings','product_ads'];
// M-718: a aba Gerente (gerente.js: gerenteAbaVisivel; Eduardo 12/12: no nível restrito, a caixinha do grupo). M-795:
// na frente.
const movSoGerente=()=>typeof gerenteAbaVisivel==='function'&&gerenteAbaVisivel();
// A fileira de abas. 11/12/2026: sem a Conferência (só do administrador, que vê as abas do ERP inteiro, listings-tab.js).
// M-795 (11/12/2026, regra do dono para toda tela com Gerente): Gerente | Anúncios | Movimentação | Produto x Anúncio |
// Produtos — o Gerente na frente e as demais em A–Z, cada uma com a permissão de antes. Até 11/12: Anúncios e Produto x
// Anúncio na frente e o Gerente por último.
function movSoAbasLista(){
 const abas=[...(erpPessoa?.anuncios?[['listings','Anúncios'],['product_ads','Produto x Anúncio']]:[]),...(erpPessoa?.produtos?[[CONS_VIEW,'Produtos']]:[]),...(erpPessoa?.movimentacao||!erpPessoa?.produtos&&!erpPessoa?.anuncios?[['movimentacao','Movimentação']]:[])].sort((a,b)=>a[1].localeCompare(b[1],'pt-BR'));
 return movSoGerente()?[['gerente','Gerente'],...abas]:abas;
}
function movSoAbas(){
 const abas=movSoAbasLista();
 const aba=([k,nome])=>`<button type="button" role="tab" aria-selected="${k===productsView}"${k===productsView?' class="active"':''} data-so-aba="${k}">${nome}</button>`;
 return `<div id="products-view-tabs" class="reference-tabs products-view-tabs" role="tablist" aria-label="Estoque">${abas.map(aba).join('')}</div>`;
}

// Foco: guardado antes de cada desenho (a tela inteira é refeita) e devolvido depois — também no
// redesenho de cada minuto. Quem digita na busca não perde o texto nem o cursor.
const MOV_FOCO=['data-mov-q','data-mov-menu','data-mov-opcao','data-mov-todas','data-mov-nenhuma','data-mov-coluna','data-mov-coluna-tag','data-mov-filtrar','data-mov-colunas-todas','data-mov-colunas-limpar','data-mov-ordem-original','data-mov-atalho','data-mov-data','data-mov-data-limpar','data-mov-excel','data-mov-atualizar','data-mov-pagina','data-mov-abrir','data-mov-tag','data-mov-total','data-mov-conferir','data-mov-travada','data-mov-retry','data-mov-quadro-retry'];
function movFocoAgora(){
 const el=document.activeElement;if(!el||el===document.body||!el.getAttribute)return null;
 const attr=MOV_FOCO.find(a=>el.hasAttribute(a));if(!attr)return null;
 const sel=`[${attr}="${movSel(el.getAttribute(attr))}"]${attr==='data-mov-opcao'?`[value="${movSel(el.value)}"]`:''}`;
 let pos=null;if(attr==='data-mov-q')try{pos=[el.selectionStart,el.selectionEnd];}catch(_){}
 return {sel,pos,texto:attr==='data-mov-q'?el.value:null};
}
// O menu aberto dentro da janela (também o da Produtos de consulta).
function movMenuCabe(){
 const box=document.querySelector('[data-mov-menu-box]');if(!box)return;
 box.style.transform='';const r=box.getBoundingClientRect(),w=document.documentElement.clientWidth;if(r.width&&w){let dx=0;if(r.right>w-8)dx=w-8-r.right;if(r.left+dx<8)dx=8-r.left;if(dx)box.style.transform=`translateX(${Math.round(dx)}px)`;}
}
// Depois de cada desenho (app.js render): largura mínima da tabela, o menu dentro da janela, a rolagem
// da moldura e o foco. Também marca se a aba está na tela (para saber quando a pessoa ENTRA nela).
function movAfterRender(){
 const naTela=movNaTela();movNaTelaAntes=naTela;
 if(!naTela){movFoco=null;return;}
 const table=document.querySelector('table.mov-grid');
 // M-658 (08/12/2026): a Descrição inteira, sem "…": os 240px de sempre ou a largura do maior texto de todos
 // os produtos lidos (não só os da busca, dos filtros ou da página); descLargura, product-list.js.
 // M-1020: cada coluna com a largura de fábrica ou a da maior palavra do título na letra que o navegador usa (zoom, letra
 // mínima), a maior das duas (movColunasPelaLetra).
 if(table)table.style.minWidth=`${descLargura('movimentacao',(movRows||[]).map(r=>r.descricao),MOV_DESC_MIN)+movColunasPelaLetra(table,movColunasVisiveis().map(c=>({key:c.key,width:c.width,extra:movTagsNa(c)*MOV_TAG_COL})))}px`;
 // M-385: o traço do Conferido só existe como propriedade, não no HTML.
 for(const i of document.querySelectorAll('[data-mov-parcial]'))i.indeterminate=true;
 // M-1020: a rolagem para o lado volta só se a tabela ainda passa da moldura; senão, fica no começo (e é esquecida).
 const frame=document.querySelector('[data-mov-frame]');if(frame){if(movFrameLeft&&frame.scrollWidth>frame.clientWidth)frame.scrollLeft=movFrameLeft;movFrameLeft=frame.scrollLeft;}
 movMenuCabe();
 const f=movFoco;movFoco=null;if(f)movFocoVolta(f);
 // M-387: o redesenho não volta ao topo o menu Layout nem as caixinhas de um "Filtrar".
 for(const el of document.querySelectorAll('[data-mov-rola]'))el.scrollTop=movRolagem.find(([k])=>k===el.dataset.movRola)?.[1]||0;
}
// M-1020 (17/12/2026): os títulos da .mov-grid (Movimentação e Produtos de consulta) nunca passam um por cima do outro. A
// largura de fábrica de cada coluna é para a letra de 11px; com a letra maior (zoom, letra mínima do navegador) a maior
// palavra do título, medida na letra que o <th> tem de verdade (canvas measureText, sem mexer no desenho), + os recuos + 4px
// vale quando passa dela. A largura vai em cada <col class="mov-col-…"> pelo CSSOM (a CSP não deixa style="" no HTML) e a
// soma volta para o min-width da tabela. Com a letra normal nada muda. Sem canvas (o jsdom dos testes), a de fábrica.
const movMedidas=new Map();
let movMedidor=null;
function movMedir(fonte,texto){
 const chave=`${fonte}\n${texto}`;
 if(movMedidas.has(chave))return movMedidas.get(chave);
 let px=0;
 try{
  if(!movMedidor){
   if(typeof OffscreenCanvas==='function')movMedidor=new OffscreenCanvas(1,1).getContext('2d');
   else if(typeof CanvasRenderingContext2D!=='undefined')movMedidor=document.createElement('canvas').getContext('2d');
  }
  if(movMedidor){movMedidor.font=fonte;px=Math.ceil(movMedidor.measureText(texto).width)||0;movMedidas.set(chave,px);}
 }catch(_){px=0;}
 return px;
}
function movPalavraPx(th){
 const cs=getComputedStyle(th),fonte=cs.font||[cs.fontStyle,cs.fontWeight,cs.fontSize,cs.fontFamily].filter(Boolean).join(' ');
 const maior=String(th.textContent||'').split(/\s+/).filter(Boolean).reduce((n,p)=>Math.max(n,movMedir(fonte,p)),0);
 return maior?maior+(parseFloat(cs.paddingLeft)||0)+(parseFloat(cs.paddingRight)||0)+4:0;
}
// [{key, width (a de fábrica), extra (o que a coluna leva junto: as tags do Estoque)}] → a soma das larguras.
function movColunasPelaLetra(table,colunas){
 let soma=0;
 for(const c of colunas){
  const th=c.key==='estoque'?null:table.querySelector(`thead th[data-column="${c.key}"]`),col=table.querySelector(`col.mov-col-${c.key}`);
  const w=th?Math.max(c.width,Math.ceil(movPalavraPx(th))):c.width;
  if(col&&th)col.style.width=w>c.width?`${w}px`:'';
  soma+=w+(c.extra||0);
 }
 return soma;
}
function movFocoVolta(f){
 const el=document.querySelector(f.sel);if(!el||el.disabled)return;
 if(f.texto!==null)el.value=f.texto;
 el.focus({preventScroll:true});if(f.pos&&f.pos[0]!==null&&f.pos[0]!==undefined)try{el.setSelectionRange(f.pos[0],f.pos[1]);}catch(_){}
}
document.addEventListener('scroll',e=>{const t=e.target;if(t&&t.nodeType===1&&t.matches('[data-mov-frame]'))movFrameLeft=t.scrollLeft;},true);

// ─── Excel: a lista filtrada, nas colunas à vista (a Descrição sempre) ──────────────────────────
// M-389 (03/12/2026): uma linha por produto, como a tela, sempre pelo total dela (nunca a tag clicada); cada tag de
// envio à vista é uma coluna. Número sai como número, e o "—" deles, 0.
function movExcelColunas(c){
 // M-872: a Financeiro sai com a data inteira (a mais nova) ou "—" (resposta sem o campo: vazia, como na tela).
 const valor=l=>c.key==='code'?movNumeroTexto(l):c.key==='conferido'?(l.conferido?'Sim':'Não'):c.key==='financeiro'?(l.financeiro?l.financeiro.length?dataDiaBr(l.financeiro.at(-1)):MOV_TRACO:''):MOV_PEDIDOS.includes(c.key)?l[c.key]?.length:l[c.key];
 if(c.key!=='estoque')return [{head:c.head,width:c.width,valor}];
 const tag=t=>({head:t,width:MOV_TAG_COL,valor:l=>{const r=l.codigos.find(r=>r.tag_envio===t);return r?movDisponivel(r):0;}});
 return [...movTagsVistas().map(tag),{head:'Total',width:c.width,valor:movDisponivel}];
}
function movExcel(){
 if(!movRows||!movLido)return;
 const linhas=movFiltradas(),cols=movColunasVisiveis().flatMap(movExcelColunas);
 if(!linhas.length){message('Nenhum produto corresponde à pesquisa.',true);return;}
 const nome=`movimentacao-${movLido.de}${movLido.ate!==movLido.de?`-a-${movLido.ate}`:''}.xlsx`;
 xlsxDownload(nome,xlsxWorkbook('Movimentação',['Descrição',...cols.map(c=>c.head)],linhas.map(l=>[l.descricao,...cols.map(c=>c.valor(l))]),{widths:[60,...cols.map(c=>Math.max(8,Math.round(c.width/7)))]}));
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
 if(menu){const k=menu.dataset.movMenu;movMenu=movMenu===k?'':k;movFiltrarAbertos.clear();movRender();return;}
 const filtrar=t.closest('[data-mov-filtrar]');
 if(filtrar){const k=filtrar.dataset.movFiltrar;if(!movFiltrarAbertos.delete(k))movFiltrarAbertos.add(k);movRender();return;}
 const todas=t.closest('[data-mov-todas],[data-mov-nenhuma]');
 if(todas){const k=todas.dataset.movTodas||todas.dataset.movNenhuma;movOff[k]=todas.hasAttribute('data-mov-todas')?new Set():new Set(movOpcoes(k).map(([v])=>v));movFiltrou();return;}
 const colunas=t.closest('[data-mov-colunas-todas],[data-mov-colunas-limpar]');
 if(colunas){const vista=colunas.hasAttribute('data-mov-colunas-todas');movColunasMarcar(movColunas.filter(c=>!movDoGrupo().ocultas.has(c.key)).map(c=>c.key),vista);movTagsMarcar(movTags,vista);movRender();return;}
 if(t.closest('[data-mov-data-limpar]')){movAtalhoMarcar('hoje');return;}
 const pagina=t.closest('[data-mov-pagina]');
 if(pagina){if(!pagina.disabled){movOffset=Math.max(0,movOffset+MOV_PAGINA*Number(pagina.dataset.movPagina));movRender();}return;}
 if(t.closest('[data-mov-excel]')){movExcel();return;}
 if(t.closest('[data-mov-atualizar]')){movAtualizar();return;}
 if(t.closest('[data-mov-retry]')){movChave=null;movRender();return;}
 if(t.closest('[data-mov-quadro-retry]')){if(movQuadro){movQuadro.erro='';movQuadro.linhas=null;movQuadroLer();movRender();}return;}
 // M-385: a caixinha do total de vários códigos não muda (nem com a barra de espaço).
 if(t.closest('[data-mov-travada]')){e.preventDefault();return;}
 // M-384: o número da tag mostra só ela na linha; de novo nela, ou no Total, volta ao total.
 const tag=t.closest('[data-mov-tag]');
 if(tag){const v=tag.dataset.movTag,i=v.indexOf('|'),chave=v.slice(i+1),qual=v.slice(0,i);movTagTrocar(chave,movTagClicada.get(chave)===qual?'':qual);movRender();return;}
 const total=t.closest('[data-mov-total]');
 if(total){movTagTrocar(total.dataset.movTotal,'');movRender();return;}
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
 const colunaTag=t.closest('[data-mov-coluna-tag]');
 if(colunaTag){movTagsMarcar([colunaTag.dataset.movColunaTag],colunaTag.checked);movRender();return;}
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
// sem redesenhar: foco, rolagem, menu, filtros e página ficam. M-384: na linha do produto, os números que ela
// está mostrando (o total ou a tag clicada), os das tags e o Total; a tag clicada fica. M-386: também os Pedidos
// enviados e conferidos e o contador; depois de um Conferido, é esta mesma releitura. Erro: fica o que estava,
// sem aviso. Quem só tiver esta aba (M-258) não tem o state nem a rota leve: só relê depois do Conferido. M-628: e a
// linha de Total, trocada inteira (ela não tem foco nem clique).
const MOV_RELER_MS=15000,MOV_NUMEROS=['entrada','saida','saldo','reserva'],MOV_PEDIDOS=['pedidos_enviados','pedidos_conferidos'],MOV_RELIDOS=[...MOV_NUMEROS,...MOV_PEDIDOS,'financeiro'];
let movRelidoEm=-Infinity,movRelerTimer=0,movRelerSkus=new Set(),movRelerIndo=new Set(),movRelerSeq=0;
function movSaldoMudou(skus){
 if(!movNaTela()||!movRows||!movLido||movInvalida)return;
 const nossos=new Set(movRows.map(r=>r.sku.toLowerCase())),hit=(skus||[]).filter(s=>nossos.has(String(s).toLowerCase()));
 if(!hit.length)return;
 for(const s of hit)movRelerSkus.add(String(s).toLowerCase());
 if(!movRelerTimer)movRelerTimer=setTimeout(movReler,Math.max(0,movRelidoEm+MOV_RELER_MS-Date.now()));
}
async function movReler(){
 clearTimeout(movRelerTimer);movRelerTimer=0;
 if(!movNaTela()||!movLido||movCarregando)return;
 // M-386: os SKUs da releitura ainda sem resposta vão com esta, que a descarta (o quadro aberto não fica velho).
 const skus=movRelerIndo=new Set([...movRelerIndo,...movRelerSkus]);movRelerSkus=new Set();
 movRelidoEm=Date.now();
 const lido=movLido,chave=movChave,seq=++movRelerSeq;
 let linhas=null;
 try{const r=await movLer(`/api/estoque/movimentacao?${new URLSearchParams({de:lido.de,ate:lido.ate})}`),d=await r.json().catch(()=>null);linhas=r.ok?movListaDe(d,'produtos'):null;}catch(_){linhas=null;}
 // Outro período, Atualizar ou outra releitura depois desta: a resposta não vale.
 if(seq!==movRelerSeq||movLido!==lido||movChave!==chave||!movNaTela())return;
 movRelerIndo=new Set();
 if(linhas){
  const novas=new Map(linhas.map(movLinha).filter(r=>r.sku).map(r=>[r.sku,r])),mudou=new Set();
  for(const r of movRows||[]){
   const n=novas.get(r.sku);if(!n||MOV_RELIDOS.every(k=>String(r[k])===String(n[k])))continue;
   for(const k of MOV_RELIDOS)r[k]=n[k];
   mudou.add(r);
  }
  for(const l of movPagina)if(l.codigos.some(r=>mudou.has(r)))movPintarLinha(movProduto(l.chave,l.codigos));
  const lista=movLista.map(l=>movProduto(l.chave,l.codigos)),conta=document.querySelector('[data-mov-count]');if(conta)conta.textContent=movConta(lista);
  const somas=document.querySelector('table.mov-grid>tfoot');
  if(somas){const t=document.createElement('table');t.innerHTML=movSoma(lista,movColunasVisiveis());const nova=t.querySelector('tfoot');if(nova&&nova.outerHTML!==somas.outerHTML)somas.replaceWith(nova);}
  // M-388: e o saldo das tags, com o Layout aberto.
  for(const s of document.querySelectorAll('[data-mov-tag-saldo]'))s.textContent=movTagSaldo(s.dataset.movTagSaldo);
 }
 const q=movQuadro;if(q&&skus.has(q.sku.toLowerCase()))movQuadroReler(q);
}
// As células da linha à vista refeitas no lugar: só as que mudaram, nunca a do Conferido (a marca em andamento
// fica); o número que tinha o foco o recebe de volta.
function movPintarLinha(l){
 const tr=document.querySelector(`table.mov-grid tr[data-mov-row="${movSel(l.chave)}"]`);if(!tr)return;
 const t=document.createElement('table');t.innerHTML=`<tbody>${movLinhaHtml(l,movColunasVisiveis())}</tbody>`;
 const novas=[...t.querySelectorAll('td')];
 [...tr.children].forEach((td,i)=>{
  const novo=novas[i];if(!novo||td.matches('.mov-conferido')||novo.outerHTML===td.outerHTML)return;
  const foco=td.contains(document.activeElement);td.replaceWith(novo);if(foco)novo.querySelector('button')?.focus({preventScroll:true});
 });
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
