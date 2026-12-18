'use strict';
// ─── Pedidos › subaba Devolução (M-868, 14/12/2026) ──────────────────────────────────────────────
// Prévia 154, parte B, aprovada pelo dono em 14/12/2026. Uma linha por PEÇA devolvida dos pedidos em Resolvido,
// Manutenção ou Problemas (lançamentos desde 01/06/2026), a devolução mais nova primeiro, 50 por página. A lista vem
// inteira do DaVinci (GET /api/pedidos-venda/devolucoes, routers/pedido_devolucoes.py, M-867: ~4 mil linhas em 14/12);
// aqui ficam os filtros, as páginas, o Excel (xlsx.js, no navegador) e a marca do Financeiro. O molde é a subaba
// Manutenção (pedidos2-manutencao.js); a janela "Devolução do pedido N" é OUTRA coisa (pedidos2-devolucao.js, pdv*).
// Quem vê (pvComDevolucao, pedidos2.js): o Pedidos inteiro e, desde a M-959 (16/12/2026), no modo consulta, quem tem a
// linha Devoluções dos grupos, só para ler (a lista vem na cerca da pessoa e sem o Financeiro).
// O FINANCEIRO é por PEDIDO, não por peça: marcar uma peça marca o pedido inteiro (as outras peças dele também, em
// outra página ou fora do filtro), pela chave {numero, bling_id} que o DaVinci manda (a do POST: o número do sistema se
// repete entre anos). A caixinha da esquerda é do Excel e não tem nada com a marca do Financeiro. A coluna e o botão só
// para administrador (`pode_financeiro` no alto da resposta); a janela é a do financeiro-lancar.js (finLancarAbrir, M-866): sem
// aquele arquivo, nem botão nem caixinha.
// Esta subaba não usa o estado do Pedidos (pvMenu, pvPicks…) nem o da Manutenção: os atributos dela são data-pdo-*.
// A BUSCA (17/12/2026, Eduardo: a thatcher "tem que achar pelo nome", "e a devolução também"): a caixa da esquerda, no
// molde da Pedidos, acha pelo número do sistema, pelo do marketplace, pelo nome do cliente (`cliente`, que o DaVinci manda
// só para isto: não é coluna e não vai no Excel), pelo código e pela descrição, sem acento nem maiúscula e por pedaço.
// Regra do dono: o que ela digitou tem que aparecer. Com texto, a busca olha a lista INTEIRA da pessoa (a cerca é a do
// DaVinci) e ignora Plataforma, Contas e Data; os botões ligados ficam como estão e, se veio peça fora deles, a nota cinza
// diz isso. Apagou o texto, os filtros voltam a valer.
// M-1004 (Prévia 179 parte B, 17/12/2026): as colunas Plataforma (o símbolo da Pedidos), Equipe e Centro de custo (os
// nomes que o DaVinci manda por peça, M-1003; a lista já vem na cerca de centro da pessoa: a tela não corta nada) e o
// botão Visualização: Expandida (uma linha por peça, de fábrica) ou Só o pedido principal (uma linha por pedido:
// pdoAgrupar). A escolha fica guardada neste navegador.
const PDO_ROTA='/api/pedidos-venda/devolucoes';
const PDO_PAGE=50;
const PDO_VAZIO='Nenhuma devolução com estes filtros.',PDO_VAZIO_BUSCA='Nenhuma devolução com esta busca.';
const PDO_BUSCA_MAX=300,PDO_FORA='Busca em todas as devoluções, fora dos filtros.';
const PDO_DICAS={
 finalizado:'Fechado sem conta a pagar: devoluções até 30/11/2026',
 espera_manutencao:'Paga depois de finalizar a manutenção',
 espera_chamado:'Paga depois que o chamado for encerrado'
};
const PDO_FIN_SEM_MARCA='Marque os pedidos na coluna Financeiro',PDO_FIN_COM_MARCA='Lançar uma conta a pagar com os pedidos marcados';
// As colunas do Layout (a caixinha e o Pedido marketplace ficam paradas, fora dele), na ordem da prévia. A Financeiro é
// a última e só existe para administrador (pdoColunas). As três da M-1004 começam marcadas, e a ordem guardada antes
// delas as recebe no lugar (ordemLista, app.js: depois da que vem antes na fábrica).
const PDO_COLUNAS=[['plataforma','Plataforma'],['descricao','Descrição'],['codigo','Código'],['equipe','Equipe'],['centro_custo','Centro de custo'],['custo','Custo'],['data','Data'],['financeiro','Financeiro']].map(([key,label])=>({key,label}));
// Larguras: caixinha 34; Pedido marketplace 214; Plataforma 84 (a .pv-col-plataforma da Pedidos); Código 120; Equipe 120;
// Centro de custo 130 (a .pv-col-centro_custo); Custo 96 (a .pv-col-total); Data 128 ("12/12/2026 19:16"); Financeiro
// 96. A Descrição leva o resto da lista, nunca menos que a maior da página (com o "+N peças"), inteira, numa linha só
// (descLargura): não cabendo, a tabela rola para o lado.
const PDO_PICK=34,PDO_PEDIDO=214,PDO_DESCRICAO_MIN=130;
const PDO_FIXAS={plataforma:84,codigo:120,equipe:120,centro_custo:130,custo:96,data:128,financeiro:96};
const PDO_COL={plataforma:'pv-col-plataforma',descricao:'pdo-col-descricao',codigo:'pdo-col-codigo',equipe:'pdo-col-equipe',centro_custo:'pv-col-centro_custo',custo:'pv-col-total',data:'pdo-col-data',financeiro:'pdo-col-financeiro'};

// ─── Estado ──────────────────────────────────────────────────────────────────────────────────────
let pdo={estado:'',itens:[],estoqueLido:true,admin:false,erro:'',seq:0};
let pdoMenu='',pdoContaBusca='',pdoOffset=0,pdoFrameLeft=0,pdoExcelOcupado=false;
let pdoPlat=new Set(),pdoContas=new Set(),pdoDataPor='devolucao',pdoDataDe='',pdoDataAte='',pdoDataAtalho='';
// A busca: `pdoBusca` é a que vale (250 ms depois da última tecla, ou na hora com Enter); `pdoBuscaDigitada` é o que está
// na caixa agora (um desenho no meio da digitação não o apaga).
let pdoBusca='',pdoBuscaDigitada='',pdoBuscaEspera=0;
// As duas marcas, separadas: pdoPicks = as peças do Excel (o id da linha); pdoMarcas = os PEDIDOS do Financeiro
// (a chave → {numero, bling_id}, como vão no POST).
let pdoPicks=new Set(),pdoMarcas=new Map();
const pdoNaTela=()=>pvNaTela()&&pvSubaba==='devolucao';
const pdoDia=dia=>{const m=/^(\d{4})-(\d{2})-(\d{2})/.exec(String(dia||''));return m?`${m[3]}/${m[2]}/${m[1]}`:'';};
// O dia e a hora de Brasília de um instante ISO. O DaVinci já manda na hora de Brasília; um instante em UTC (ou com
// outro fuso) é convertido: a devolução das 22h daqui nunca vira o dia seguinte.
const pdoRelogio=new Intl.DateTimeFormat('en-US',{timeZone:'America/Sao_Paulo',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
function pdoBrasilia(iso){
 const t=String(iso||''),m=/^(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2}))?/.exec(t);
 if(!m)return {dia:'',hora:''};
 if(m[2]&&/(Z|[+-]\d{2}:?\d{2})$/i.test(t)&&!/-03:?00$/.test(t)){
  const d=new Date(t);
  if(!Number.isNaN(d.getTime())){const p=Object.fromEntries(pdoRelogio.formatToParts(d).map(x=>[x.type,x.value]));return {dia:`${p.year}-${p.month}-${p.day}`,hora:`${p.hour}:${p.minute}`};}
 }
 return {dia:m[1],hora:m[2]||''};
}
// Como a busca compara: sem acento, em minúsculas e com os espaços seguidos (ou o espaço especial) virando um só ("JOÃO
// BRANDÃO" com dois espaços é achado por "joão brandão").
const pdoNormal=t=>pvNorm(t).replace(/\s+/g,' ');
// O que a tela usa de cada linha, calculado uma vez na leitura (são milhares: filtrar não pode refazer data nenhuma).
// `dia_devolucao` e `data_pedido` já vêm como o dia de Brasília (o contrato da M-867). `_busca`: o texto onde a busca
// procura, sem acento e em minúsculas, um campo separado do outro (o pedaço digitado não junta o fim de um com o começo
// do outro).
function pdoPreparar(i){
 const d=pdoBrasilia(i.data_devolucao);
 const busca=[i.pedido_bling,i.pedido_marketplace,i.cliente,i.codigo,i.descricao].filter(v=>v!==null&&v!==undefined&&v!=='').map(v=>pdoNormal(String(v))).join('\x00');
 return {...i,_chave:`${i.pedido_bling??''}|${i.bling_id??''}`,_dia:String(i.dia_devolucao||d.dia).slice(0,10),_data:d.dia?`${pdoDia(d.dia)}${d.hora?` ${d.hora}`:''}`:'',_ordem:`${d.dia} ${d.hora}`,_pedidoDia:String(i.data_pedido||'').slice(0,10),_busca:busca};
}
// A devolução mais nova primeiro (sem data no fim); no mesmo minuto, a ordem do DaVinci.
const pdoOrdenar=itens=>itens.map((i,n)=>[i,n]).sort(([a,na],[b,nb])=>a._ordem<b._ordem?1:a._ordem>b._ordem?-1:na-nb).map(([i])=>i);

// ─── Quem vê o Financeiro ────────────────────────────────────────────────────────────────────────
const pdoVeFinanceiro=()=>pdo.admin===true;
const pdoComJanela=()=>pdoVeFinanceiro()&&typeof finLancarAbrir==='function';
const pdoPode=i=>i.financeiro==='pode'&&i.pode_financeiro===true;
const pdoColunas=()=>pdoVeFinanceiro()?PDO_COLUNAS:PDO_COLUNAS.filter(c=>c.key!=='financeiro');

// ─── Layout: colunas à vista e a ordem (chaves próprias) ─────────────────────────────────────────
const PDO_COLUNAS_KEY='erp.pedidos2.devolucoes.colunas';
const PDO_ORDEM={attr:'data-pdo-ordem',colunas:['erp.pedidos2.devolucoes.colunas_ordem',()=>PDO_COLUNAS],desenhar:()=>pdoDesenhar()};
let pdoEscolha=null;
function pdoEscolhida(key){
 if(!pdoEscolha){pdoEscolha={};try{const s=JSON.parse(localStorage.getItem(PDO_COLUNAS_KEY)||'{}');if(s&&typeof s==='object')for(const c of PDO_COLUNAS)if(typeof s[c.key]==='boolean')pdoEscolha[c.key]=s[c.key];}catch(_){}}
 return pdoEscolha[key]??true;
}
function pdoColunaMarca(keys,on){
 pdoEscolhida('');for(const k of keys)pdoEscolha[k]=on;
 try{localStorage.setItem(PDO_COLUNAS_KEY,JSON.stringify(Object.fromEntries(PDO_COLUNAS.map(c=>[c.key,pdoEscolhida(c.key)]))));}catch(_){}
}
// A lista na ordem da pessoa, só com as colunas que ela pode ver.
const pdoNaOrdem=()=>{const pode=new Set(pdoColunas().map(c=>c.key));return ordemLista(PDO_ORDEM).filter(c=>pode.has(c.key));};
const pdoVisiveis=()=>pdoNaOrdem().filter(c=>pdoEscolhida(c.key));

// ─── Visualização (M-1004) ───────────────────────────────────────────────────────────────────────
// 'pecas' = Expandida (de fábrica); 'pedido' = Só o pedido principal. Guardada neste navegador; outro valor = Expandida.
const PDO_VISAO_KEY='erp.pedidos2.devolucoes.visao';
const PDO_VISOES=[['pecas','Expandida','uma linha por peça'],['pedido','Só o pedido principal','uma linha por pedido']];
let pdoVisao='pecas';
try{if(localStorage.getItem(PDO_VISAO_KEY)==='pedido')pdoVisao='pedido';}catch(_){}
const pdoPorPedido=()=>pdoVisao==='pedido';
function pdoVisaoMuda(v){pdoVisao=v==='pedido'?'pedido':'pecas';try{localStorage.setItem(PDO_VISAO_KEY,pdoVisao);}catch(_){}}
// O custo que conta (vazio, texto ou NaN = sem custo; 0 é custo).
const pdoCustoDe=i=>i.custo===null||i.custo===undefined||i.custo===''||!Number.isFinite(Number(i.custo))?null:Number(i.custo);
// Só o pedido principal: as peças de cada pedido (a chave numero + bling_id: o mesmo número com outro bling_id é outro
// pedido), na ordem da lista (o pedido fica onde está a devolução mais nova dele). A linha é a da peça principal, a de
// MAIOR custo (sem custo = a menor; no empate, a que vem antes na lista, a devolução mais nova); Plataforma, Equipe e
// Financeiro são do pedido (iguais em todas as peças); o Custo é a soma das que têm custo (nenhuma: "—"); o Centro de
// custo, os das peças sem repetir (A–Z, com " · "); a Data, a mais nova. A mesma função para a tela e o Excel; a tela a
// chama uma vez por filtro, leitura ou troca (pdoLista guarda), nunca a cada desenho.
function pdoAgrupar(linhas){
 const por=new Map();
 for(const i of linhas){const g=por.get(i._chave);if(g)g.push(i);else por.set(i._chave,[i]);}
 return [...por.values()].map(pecas=>{
  let principal=pecas[0];
  for(const p of pecas){const a=pdoCustoDe(p),b=pdoCustoDe(principal);if(a!==null&&(b===null||a>b))principal=p;}
  const custos=pecas.map(pdoCustoDe).filter(v=>v!==null),nova=pecas.reduce((m,p)=>p._ordem>m._ordem?p:m,pecas[0]);
  const centros=[...new Set(pecas.map(p=>p.centro_custo).filter(Boolean))].sort(pvAZ);
  return {...principal,_pecas:pecas,_mais:pecas.length-1,_codigos:[principal,...pecas.filter(p=>p!==principal)].map(p=>p.codigo||pvDash),
   custo:custos.length?Math.round(custos.reduce((n,v)=>n+v,0)*100)/100:null,custo_dica:pdoDicaSoma(pecas.length,custos.length,principal),
   centro_custo:centros.join(' · ')||null,_data:nova._data};
 });
}
// A dica do Custo da linha do pedido: diz quantas peças entraram na soma (nenhuma com custo: a dica da principal).
function pdoDicaSoma(n,comCusto,principal){
 if(n<2||!comCusto)return principal.custo_dica;
 return comCusto===n?`Soma do custo das ${n} peças`:`Soma do custo de ${comCusto} das ${n} peças (${n-comCusto===1?'a outra está':'as outras estão'} sem custo)`;
}
// As peças de uma linha da tela (a do pedido: todas as dele que passaram no filtro).
const pdoIdsDe=i=>i._pecas?i._pecas.map(p=>p.id):[i.id];
// "+1 peça", "+3 peças" (Descrição) e "+3" (Código): só com 2 peças ou mais.
const pdoMaisTexto=(i,curto)=>i._mais?`+${qty(i._mais)}${curto?'':i._mais===1?' peça':' peças'}`:'';

// ─── Leitura ─────────────────────────────────────────────────────────────────────────────────────
async function pdoPedir(url){
 let r;
 try{r=await fetch(url,{method:'GET',credentials:'same-origin',headers:{Accept:'application/json'}});}
 catch(_){throw new Error('Sem resposta do DaVinci. Tente de novo.');}
 let d=null;try{d=await r.json();}catch(_){}
 if(r.ok)return d||{};
 if(r.status===401)throw new Error('Sua sessão terminou. Entre de novo no DaVinci.');
 if(r.status===403)throw new Error('Você não tem acesso a esta ação.');
 throw new Error(davinciErrorText(d,r.status,false));
}
// Ao entrar na subaba (pelo botão dela ou pelo Voltar do navegador) a lista é lida de novo, porque a Devolução ou a
// Manutenção pode ter mudado um pedido; a de antes fica à vista até a nova chegar, e nenhum menu volta aberto.
function pdoEntrar(){pdo={...pdo,estado:''};pdoMenu='';}
window.addEventListener('popstate',pdoEntrar); // este arquivo vem antes do navigation.js: roda antes do desenho de lá
function pdoCarregar(forcar=false){
 if(!forcar&&pdo.estado)return;
 const seq=pdo.seq+1;pdo={...pdo,estado:'lendo',erro:'',seq};
 pdoPedir(PDO_ROTA).then(d=>{
  if(seq!==pdo.seq)return;
  const itens=pdoOrdenar((Array.isArray(d.itens)?d.itens:[]).map(pdoPreparar));
  pdo={...pdo,estado:'ok',itens,estoqueLido:d.estoque_lido!==false,admin:d.pode_financeiro===true};
  pdoMudou();
  const ids=new Set(itens.map(i=>i.id));pdoPicks=new Set([...pdoPicks].filter(id=>ids.has(id)));
  pdoMarcasConferir();pdoDataAtalhoRefaz();
 }).catch(err=>{if(seq===pdo.seq)pdo={...pdo,estado:'erro',erro:err?.message||'Não foi possível ler as devoluções agora.'};})
 .finally(()=>{if(seq===pdo.seq&&pdoNaTela())pdoDesenhar();});
}
// Depois de cada leitura, só continua marcado o pedido que ainda pode ser lançado (o que já tem conta, voltou a esperar
// ou saiu da lista perde a marca: a janela nunca leva um pedido que a coluna não deixaria marcar).
function pdoMarcasConferir(){
 if(!pdoMarcas.size)return;
 const podem=new Set(pdoVeFinanceiro()?pdo.itens.filter(pdoPode).map(i=>i._chave):[]);
 for(const k of [...pdoMarcas.keys()])if(!podem.has(k))pdoMarcas.delete(k);
}
function pdoDataAtalhoRefaz(){const p=pdoDataAtalho?periodoDoAtalho(pdoDataAtalho):null;if(p){pdoDataDe=p.de;pdoDataAte=p.ate;pdoMudou();}}

// ─── Filtros ─────────────────────────────────────────────────────────────────────────────────────
// Plataforma e Contas (nada marcado = todas) e Data: o dia da devolução (de fábrica) ou o do pedido, em Brasília. A
// lista filtrada e a contagem de pedidos ficam guardadas até um filtro ou a lista mudar (pdoMudou).
let pdoGuardada=null;
const pdoMudou=()=>{pdoGuardada=null;};
function pdoPassa(i){
 if(pdoPlat.size&&!pdoPlat.has(i.plataforma||''))return false;
 if(pdoContas.size&&!pdoContas.has(i.conta||''))return false;
 if(pdoDataDe||pdoDataAte){const d=pdoDataPor==='pedido'?i._pedidoDia:i._dia;if(!d||(pdoDataDe&&d<pdoDataDe)||(pdoDataAte&&d>pdoDataAte))return false;}
 return true;
}
// O texto da busca como ela procura ('' = sem busca: valem os filtros).
const pdoTermo=()=>pdoNormal(pdoBusca.trim());
// Com busca: a lista inteira da pessoa, sem os filtros da barra; `fora` = quantas das achadas os filtros ligados
// deixariam de fora (a nota cinza).
function pdoLista(){
 if(!pdoGuardada){
  const q=pdoTermo();
  const linhas=q?pdo.itens.filter(i=>i._busca.includes(q)):pdo.itens.filter(pdoPassa);
  pdoGuardada={linhas,pedidos:new Set(linhas.map(i=>i._chave)).size,fora:q?linhas.reduce((n,i)=>n+(pdoPassa(i)?0:1),0):0,grupos:pdoPorPedido()?pdoAgrupar(linhas):null};
 }
 return pdoGuardada;
}
// As peças que passaram (a contagem e o Excel); as linhas da tela (as peças ou, no pedido principal, os pedidos).
const pdoFiltrados=()=>pdoLista().linhas;
const pdoVistas=()=>{const l=pdoLista();return l.grupos||l.linhas;};
// As opções são as da lista; uma marcada que saiu dela (a releitura não trouxe mais a conta) continua no menu, para poder
// ser desmarcada. Com a busca de Contas, só as achadas, e o Marcar todas e o Limpar valem só para elas (como na Pedidos).
function pdoOpcoesBarra(key){
 const plat=key==='plataforma',vals=new Set([...pdo.itens.map(i=>(plat?i.plataforma:i.conta)||''),...(plat?pdoPlat:pdoContas)]);
 return [...vals].sort((a,b)=>(a?1:0)-(b?1:0)||pvAZ(a,b)).map(v=>[v,v||pvDash]);
}
function pdoOpcoesVista(key){
 const opcoes=pdoOpcoesBarra(key),q=key==='conta'?pvNorm(pdoContaBusca.trim()):'';
 return q?opcoes.filter(([,t])=>pvNorm(t).includes(q)):opcoes;
}

// ─── Barra ───────────────────────────────────────────────────────────────────────────────────────
const PDO_BARRA_NOMES={plataforma:'Plataforma',conta:'Contas'};
function pdoFiltroBarra(key){
 const aberto=pdoMenu===key,marcadas=key==='plataforma'?pdoPlat:pdoContas,nome=PDO_BARRA_NOMES[key],on=marcadas.size>0;
 let menu='';
 if(aberto){
  let busca='';const opcoes=pdoOpcoesVista(key);
  if(key==='conta')busca=`<label class="lst-menu-search">${catalogBarIcons.search}<input data-pdo-contas-q data-pdo-focus="contas-q" value="${esc(pdoContaBusca)}" placeholder="Buscar conta..." aria-label="Buscar conta" autocomplete="off"></label>`;
  const corpo=opcoes.map(([v,t])=>`<label><input type="checkbox" data-pdo-opcao="${key}" value="${esc(v)}" ${marcadas.has(v)?'checked':''}>${esc(t)}</label>`).join('')||`<p class="catalog-bar-note">${key==='conta'&&pdoContaBusca.trim()?'Nenhuma conta encontrada.':'Nada para filtrar ainda.'}</p>`;
  menu=`<div class="catalog-bar-menu lst-menu pv-menu" data-pdo-menu-box="${key}" role="group" aria-label="${nome}">${busca}<div class="catalog-bar-menu-head"><button type="button" data-pdo-todas="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pdo-nenhuma="${key}">Limpar</button></div><div class="catalog-bar-options">${corpo}</div></div>`;
 }
 return `<div class="catalog-bar-filter" data-pdo-menu-wrap><button type="button" class="catalog-bar-button${on?' is-filtered':''}" data-pdo-menu="${key}" aria-haspopup="true" aria-expanded="${aberto}">${esc(on?`${nome} (${marcadas.size})`:nome)}${catalogBarIcons.down}</button>${menu}</div>`;
}
// Data: no alto, o dia que ela filtra (Data do pedido | Data da devolução); depois Limpar, os atalhos
// (periodoCaixinhas, do app.js), De e Até. Com "Data do pedido" o botão diz isso; o Limpar não muda a escolha.
function pdoDataMenu(){
 const aberto=pdoMenu==='data',on=!!(pdoDataDe||pdoDataAte),pedido=pdoDataPor==='pedido';
 const por=(k,label,dica)=>`<label title="${dica}"><input type="radio" name="pdo-data-por" data-pdo-data-por="${k}"${pdoDataPor===k?' checked':''}>${label}</label>`;
 const dias=`<div class="catalog-bar-options pv-data-por" role="radiogroup" aria-label="Dia que a Data filtra">${por('pedido','Data do pedido','O dia em que a venda foi feita')}${por('devolucao','Data da devolução','O dia em que a devolução foi lançada')}</div>`;
 const linha=(k,label,valor)=>`<label class="pv-data-linha"><span>${label}</span><input type="date" data-pdo-data="${k}" data-pdo-focus="data-${k}" value="${esc(valor)}" aria-label="Data ${label==='De'?'de':'até'}"></label>`;
 const menu=aberto?`<div class="catalog-bar-menu lst-menu pv-menu pv-menu-data" data-pdo-menu-box="data" role="group" aria-label="Data">${dias}<div class="catalog-bar-menu-head"><button type="button" data-pdo-data-limpar>Limpar</button></div><div class="catalog-bar-options pv-data-atalhos">${periodoCaixinhas('data-pdo-data-atalho',pdoDataAtalho)}</div><div class="pv-data">${linha('de','De',pdoDataDe)}${linha('ate','Até',pdoDataAte)}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-pdo-menu-wrap><button type="button" class="catalog-bar-button${on?' is-filtered':''}" data-pdo-menu="data" aria-haspopup="true" aria-expanded="${aberto}" title="${pedido?'Dia do pedido':'Dia da devolução'}">${pedido?'Data do pedido':'Data'}${catalogBarIcons.down}</button>${menu}</div>`;
}
// Visualização: o botão diz a de agora (sem o realce de filtro: não tira nada da lista); o menu, as duas bolinhas.
function pdoVisaoMenu(){
 const aberto=pdoMenu==='visao';
 const op=([k,label,dica])=>`<label><input type="radio" name="pdo-visao" data-pdo-visao="${k}"${pdoVisao===k?' checked':''}><span>${label}</span><span class="pdo-visao-dica">${dica}</span></label>`;
 const menu=aberto?`<div class="catalog-bar-menu lst-menu pv-menu pdo-menu-visao" data-pdo-menu-box="visao" role="group" aria-label="Visualização"><div class="catalog-bar-menu-title">Visualização</div><div class="catalog-bar-options" role="radiogroup" aria-label="Visualização">${PDO_VISOES.map(op).join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-pdo-menu-wrap><button type="button" class="catalog-bar-button" data-pdo-menu="visao" aria-haspopup="true" aria-expanded="${aberto}" title="Uma linha por peça ou uma linha por pedido">Visualização: ${pdoPorPedido()?'Pedido principal':'Expandida'}${catalogBarIcons.down}</button>${menu}</div>`;
}
const pdoLayoutCheio=()=>pdoColunas().some(c=>!pdoEscolhida(c.key));
function pdoLayoutMenu(){
 const aberto=pdoMenu==='layout';
 const linha=c=>`<div class="p2-layout-row" data-pdo-layout-linha="${c.key}">${ordemAlca(PDO_ORDEM,c.key)}<label><input type="checkbox" data-pdo-coluna="${c.key}" ${pdoEscolhida(c.key)?'checked':''}>${esc(c.label)}</label></div>`;
 const menu=aberto?`<div class="catalog-bar-menu p2-layout-menu lst-menu pv-menu" data-pdo-menu-box="layout" role="group" aria-label="Layout"><div class="catalog-bar-menu-head"><button type="button" data-pdo-layout-todas>Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pdo-layout-nenhuma>Limpar</button>${ordemOriginal(PDO_ORDEM)}</div><div class="p2-layout-options">${pdoNaOrdem().map(linha).join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-pdo-menu-wrap><button type="button" class="catalog-bar-button${pdoLayoutCheio()?' is-filtered':''}" data-pdo-menu="layout" aria-haspopup="true" aria-expanded="${aberto}" title="Escolher as colunas que a lista mostra">Layout${catalogBarIcons.down}</button>${menu}</div>`;
}
// "N pedidos · N peças · N selecionados" (selecionados = as peças marcadas para o Excel; os pedidos do Financeiro são
// contados no botão dele).
function pdoContagem(){
 if(pdo.estado!=='ok'&&!pdo.itens.length)return pdo.estado==='erro'?plural(0,'pedido','pedidos'):'Carregando…';
 const l=pdoLista(),n=pdoPicks.size;
 return `${plural(l.pedidos,'pedido','pedidos')} · ${plural(l.linhas.length,'peça','peças')} · ${plural(n,'selecionado','selecionados')}${n?'<button type="button" data-pdo-picks-limpar aria-label="Limpar seleção" title="Limpar seleção">×</button>':''}`;
}
function pdoBotaoFinanceiro(){
 if(!pdoComJanela())return '';
 const n=pdoMarcas.size;
 return `<button type="button" class="catalog-bar-button${n?' is-filtered':''}" data-pdo-financeiro ${n?'':'disabled'} title="${n?PDO_FIN_COM_MARCA:PDO_FIN_SEM_MARCA}">${n?`Financeiro (${qty(n)})`:'Financeiro'}</button>`;
}
// A caixa de busca, no molde da Pedidos (pvBar, pedidos2.js).
function pdoBuscaCaixa(){
 return `<label class="catalog-bar-search">${catalogBarIcons.search}<input data-pdo-busca data-pdo-focus="busca" value="${esc(pdoBuscaDigitada)}" maxlength="${PDO_BUSCA_MAX}" placeholder="Buscar por número ou nome..." aria-label="Buscar por número ou nome" title="Número do pedido na plataforma (aceita também o número antigo), cliente, código ou produto" autocomplete="off"></label>`;
}
// A nota cinza: a busca trouxe peça que os filtros ligados deixariam de fora.
const pdoForaNota=()=>pdo.itens.length&&pdoLista().fora?`<p class="pv-fora-do-filtro" data-pdo-fora>${PDO_FORA}</p>`:'';
function pdoBarra(){
 const excel=`<button type="button" class="catalog-bar-button" data-pdo-excel ${pdoExcelOcupado?'disabled':''} title="Baixar os marcados ou, sem marcados, a lista filtrada, nas colunas do Layout">${catalogBarIcons.download}Excel</button>`;
 return `<div id="pdo-bar" class="catalog-bar pv-bar pdo-bar" role="search" data-pdo-bar>${pdoBuscaCaixa()}${pdoFiltroBarra('plataforma')}${pdoFiltroBarra('conta')}${pdoDataMenu()}${pdoVisaoMenu()}${pdoLayoutMenu()}${excel}<button type="button" class="catalog-bar-button catalog-bar-primary" data-pdo-atualizar title="Ler de novo as devoluções">${catalogBarIcons.refresh}Atualizar</button>${pdoBotaoFinanceiro()}<div class="catalog-bar-end"><span class="catalog-bar-count" data-pdo-contagem>${pdoContagem()}</span></div></div>`;
}

// ─── Tabela ──────────────────────────────────────────────────────────────────────────────────────
const pdoNumero=i=>i.pedido_marketplace||i.pedido_bling||'';
// Financeiro, pelo estado que o DaVinci manda do PEDIDO (todas as peças dele dizem o mesmo): pode = a caixinha; lançado
// = "dd/mm"; finalizado = "Finalizado"; as duas esperas = a caixinha apagada, com o porquê na dica.
function pdoFinanceiroCelula(i){
 const td=(dica,corpo)=>`<td class="pdo-financeiro"${pvTip(dica)}>${corpo}</td>`,caixas=pdoComJanela();
 if(i.financeiro==='lancado'){const dia=pdoDia(pdoBrasilia(i.financeiro_lancado_em).dia);return dia?td(`Lançada na Contas a pagar em ${dia}`,dia.slice(0,5)):td('Lançada na Contas a pagar',pvDash);}
 if(i.financeiro==='finalizado')return td(PDO_DICAS.finalizado,'Finalizado');
 if(!caixas)return td(PDO_DICAS[i.financeiro],pvDash);
 const rotulo=esc(`Financeiro do pedido ${pdoNumero(i)}`.trim());
 if(pdoPode(i))return td('',`<input type="checkbox" data-pdo-fin="${esc(i.id)}" ${pdoMarcas.has(i._chave)?'checked':''} aria-label="${rotulo}">`);
 if(PDO_DICAS[i.financeiro])return td(PDO_DICAS[i.financeiro],`<input type="checkbox" disabled title="${esc(PDO_DICAS[i.financeiro])}" aria-label="${rotulo}">`);
 return td('',pvDash);
}
// O chip cinza do pedido principal, ao lado do texto (nunca na célula do número).
const pdoComMais=(texto,mais)=>mais?`<span class="pdo-com-mais">${texto}<span class="pdo-mais">${esc(mais)}</span></span>`:texto;
function pdoCelula(k,i){
 if(k==='plataforma')return i.plataforma?`<td class="pv-plataforma"${pvTip(i.plataforma)}>${pvPlataformaMarca({plataforma:i.plataforma,channel:i.plataforma_codigo})}</td>`:`<td class="pv-plataforma">${pvDash}</td>`;
 if(k==='descricao')return `<td class="pdo-descricao desc-inteira">${pdoComMais(`<span class="pv-linha">${esc(i.descricao||pvDash)}</span>`,pdoMaisTexto(i))}</td>`;
 if(k==='codigo')return `<td class="pdo-codigo"${i._mais?pvTip(i._codigos.join(', ')):''}>${pdoComMais(`<span class="pv-mono">${esc(i.codigo||pvDash)}</span>`,pdoMaisTexto(i,true))}</td>`;
 if(k==='equipe')return `<td class="pdo-equipe"${pvTip(i.equipe)}>${esc(i.equipe||pvDash)}</td>`;
 if(k==='centro_custo')return `<td class="pdo-centro"${pvTip(i.centro_custo)}>${esc(i.centro_custo||pvDash)}</td>`;
 if(k==='custo')return `<td class="pv-right pdo-custo"${pvTip(i.custo_dica)}>${pvMoney(i.custo)}</td>`;
 if(k==='data')return `<td class="pdo-data">${esc(i._data||pvDash)}</td>`;
 return pdoFinanceiroCelula(i);
}
// M-1048 (Prévia 185): o nº do pedido na plataforma; sem ele, o nº que o pedido já tem (sem "No sistema"). Sem símbolo:
// a subaba tem a coluna Plataforma.
function pdoLinha(i,cols){
 const numero=i.pedido_marketplace||i.pedido_bling||'';
 // No pedido principal a caixinha é do pedido: marcada com todas as peças dele marcadas; clicar marca ou desmarca todas.
 const pick=i._pecas?`<td class="pv-pick"><input type="checkbox" data-pdo-pick-pedido="${esc(i._chave)}" ${pdoIdsDe(i).every(id=>pdoPicks.has(id))?'checked':''} aria-label="Marcar para o Excel as peças do pedido ${esc(pdoNumero(i))}"></td>`
  :`<td class="pv-pick"><input type="checkbox" data-pdo-pick="${esc(i.id)}" ${pdoPicks.has(i.id)?'checked':''} aria-label="Marcar para o Excel a peça do pedido ${esc(pdoNumero(i))}"></td>`;
 const copia=numero?`<button type="button" class="pv-copiar" data-copy="${esc(numero)}" title="Copiar o número do pedido" aria-label="Copiar o número do pedido ${esc(numero)}">${icon('copy')}</button>`:'';
 const pedido=`<td class="pv-numero"><span class="pv-pedido"><span class="pv-num pv-mono">${esc(numero||pvDash)}</span>${copia}</span></td>`;
 return `<tr data-pdo-linha="${esc(i.id)}">${pick}${pedido}${cols.map(c=>pdoCelula(c.key,i)).join('')}<td class="pv-resto" aria-hidden="true"></td></tr>`;
}
// A página à vista (acertada quando o filtro ou a leitura encurta a lista). No pedido principal, 50 pedidos.
function pdoPaginaAtual(){
 const lista=pdoVistas();
 if(pdoOffset>=lista.length)pdoOffset=Math.max(0,Math.floor((lista.length-1)/PDO_PAGE)*PDO_PAGE);
 return lista.slice(pdoOffset,pdoOffset+PDO_PAGE);
}
function pdoTabela(){
 const cols=pdoVisiveis(),pagina=pdoPaginaAtual(),todos=pagina.length>0&&pagina.every(i=>pdoIdsDe(i).every(id=>pdoPicks.has(id)));
 const classe={custo:'pv-right',financeiro:'pdo-financeiro'};
 const head=`<th class="pv-pick"><input type="checkbox" data-pdo-pick-todos ${todos?'checked':''} aria-label="Marcar para o Excel as peças ${pdoPorPedido()?'dos pedidos ':''}desta página"></th><th class="pv-numero">Pedido marketplace</th>${cols.map(c=>`<th data-column="${c.key}"${ordemTh(PDO_ORDEM,c.key)}${classe[c.key]?` class="${classe[c.key]}"`:''}>${esc(c.label)}</th>`).join('')}<th class="pv-resto" aria-hidden="true"></th>`;
 const vazio=pdo.estado==='ok'||pdo.itens.length?(pdoTermo()?PDO_VAZIO_BUSCA:PDO_VAZIO):pdo.estado==='erro'?'':'Carregando as devoluções…';
 const corpo=pagina.length?pagina.map(i=>pdoLinha(i,cols)).join(''):`<tr class="pv-vazio"><td colspan="${cols.length+3}">${esc(vazio)}</td></tr>`;
 return `<div class="p2-frame p2-list-frame pv-frame pdo-frame" data-pdo-frame><table class="p2-grid pv-grid pdo-grid" data-pdo-grid><colgroup><col class="pv-col-pick"><col class="pv-col-pedido_marketplace">${cols.map(c=>`<col class="${PDO_COL[c.key]}" data-pdo-col="${c.key}">`).join('')}<col class="pv-col-resto"></colgroup><thead><tr>${head}</tr></thead><tbody>${corpo}</tbody></table></div>`;
}
function pdoPaginador(){
 const total=pdoVistas().length,de=total?pdoOffset+1:0,ate=Math.min(pdoOffset+PDO_PAGE,total);
 return `<div class="lst-pager pv-pager"><span>${qty(de)}–${qty(ate)} de ${qty(total)}</span><div><button type="button" class="lst-page" data-pdo-pagina="-1" ${pdoOffset<=0?'disabled':''}>Anterior</button><button type="button" class="lst-page" data-pdo-pagina="1" ${pdoOffset+PDO_PAGE>=total?'disabled':''}>Próxima</button></div></div>`;
}
function pdoPagina(){
 pdoCarregar();
 const consulta=pvConsulta();
 const erro=pdo.estado==='erro'?`<p class="lst-erro" role="alert">${esc(pdo.erro)} <button type="button" class="lst-link" data-pdo-atualizar>Tentar de novo</button></p>`:'';
 const semEstoque=pdo.estado==='ok'&&!pdo.estoqueLido?'<p class="pv-fora-do-filtro" data-pdo-sem-estoque>Não foi possível ler o Estoque agora: o Custo fica "—" até o Atualizar.</p>':'';
 return `<section class="native-list pv-list pv-devolucoes${consulta?' pv-consulta':''}${pdo.estado==='lendo'&&pdo.itens.length?' is-loading':''}" data-pv-devolucoes>${!consulta&&pvOwnTab()?salesTabs():''}${pvSubabas()}${pdoBarra()}${erro}${semEstoque}${pdoForaNota()}<div class="pv-split"><div class="pv-split-list">${pdoTabela()}${pdoPaginador()}</div></div></section>`;
}

// ─── Desenho ─────────────────────────────────────────────────────────────────────────────────────
// Redesenha pela tela de sempre (pvRender), devolvendo o foco, o cursor e a rolagem da página, do Layout e da moldura.
const PDO_FOCO_ATTRS=['data-pdo-focus','data-pdo-opcao','data-pdo-coluna','data-pdo-todas','data-pdo-nenhuma','data-pdo-menu','data-pdo-pagina','data-pdo-pick','data-pdo-pick-todos','data-pdo-fin','data-pdo-financeiro','data-pdo-layout-todas','data-pdo-layout-nenhuma','data-pdo-ordem-original','data-pdo-excel','data-pdo-atualizar','data-pdo-data-limpar','data-pdo-data-atalho','data-pdo-data-por','data-pdo-visao','data-pdo-pick-pedido'];
function pdoFocoDe(el){
 if(!el||el===document.body||!el.getAttribute||!el.closest?.('#content'))return '';
 const attr=PDO_FOCO_ATTRS.find(a=>el.hasAttribute(a));if(!attr)return '';
 return `[${attr}="${pvSel(el.getAttribute(attr))}"]${attr==='data-pdo-opcao'?`[value="${pvSel(el.value)}"]`:''}`;
}
function pdoDesenhar(foco){
 if(!pdoNaTela())return;
 const a=document.activeElement,seletor=foco||pdoFocoDe(a);let pos=null;
 if(!foco&&seletor&&a.dataset?.pdoFocus)try{pos=[a.selectionStart,a.selectionEnd];}catch(_){}
 const y=window.scrollY,rolagens=['[data-pdo-menu-box="layout"]','[data-pdo-menu-box] .catalog-bar-options'].map(s=>[s,document.querySelector(s)?.scrollTop]);
 pvRender();
 for(const [s,top] of rolagens){const el=document.querySelector(s);if(el&&top)el.scrollTop=top;}
 if(window.scrollY!==y)try{window.scrollTo(0,y);}catch(_){}
 if(!seletor)return;
 const el=document.querySelector(seletor);if(!el||el.disabled)return;
 el.focus();if(pos&&pos[0]!==null&&pos[0]!==undefined)try{el.setSelectionRange(pos[0],pos[1]);}catch(_){}
}
// Só a lista, a contagem, a nota da busca e o que a data muda na barra. É o desenho do De/Até e da busca: o campo manda
// um `change` a cada número digitado (e a busca, a cada pausa), e recriar a barra no meio tiraria o cursor de dentro
// dele (não dava para digitar o ano).
function pdoDesenharLista(){
 const raiz=document.querySelector('[data-pv-devolucoes]'),lista=raiz?.querySelector('.pv-split-list');
 if(!lista){pdoDesenhar();return;}
 lista.innerHTML=pdoTabela()+pdoPaginador();raiz.querySelector('[data-pdo-contagem]').innerHTML=pdoContagem();
 raiz.querySelector('[data-pdo-fora]')?.remove();const nota=pdoForaNota();if(nota)raiz.querySelector('.pv-split')?.insertAdjacentHTML('beforebegin',nota);
 raiz.querySelector('[data-pdo-menu="data"]').classList.toggle('is-filtered',!!(pdoDataDe||pdoDataAte));
 raiz.querySelectorAll('[data-pdo-data-atalho]').forEach(c=>{c.checked=c.dataset.pdoDataAtalho===pdoDataAtalho;});
 pdoDepois();
}
// Depois de cada desenho (pvAfterRender chama com a subaba Devolução aberta).
function pdoDepois(){
 pdoLarguras();
 const frame=document.querySelector('[data-pdo-frame]');if(frame&&pdoFrameLeft)frame.scrollLeft=pdoFrameLeft;
 const box=document.querySelector('[data-pdo-menu-box]');
 if(box){box.style.transform='';const r=box.getBoundingClientRect(),w=document.documentElement.clientWidth;if(r.width&&w){let dx=0;if(r.right>w-8)dx=w-8-r.right;if(r.left+dx<8)dx=8-r.left;if(dx)box.style.transform=`translateX(${Math.round(dx)}px)`;}}
}
// As larguras (no começo do arquivo). `lista` = a largura de dentro da moldura.
function pdoLarguras(){
 const table=document.querySelector('table[data-pdo-grid]');if(!table)return;
 const vis=pdoVisiveis().map(c=>c.key),lista=table.closest('[data-pdo-frame]')?.clientWidth||0;
 const fixas=PDO_PICK+PDO_PEDIDO+vis.reduce((n,k)=>n+(PDO_FIXAS[k]||0),0);
 let descricao=0;
 if(vis.includes('descricao')){
  // Com o chip "+N peças": o texto + dois espaços largos (o vão e as bordas do chip) + o chip.
  const textos=[...table.querySelectorAll('td.pdo-descricao')].map(td=>{const t=td.querySelector('.pv-linha')?.textContent||'',m=td.querySelector('.pdo-mais')?.textContent||'';return m?`${t}\u2003\u2003${m}`:t;});
  descricao=Math.max(descLargura('pedidos-devolucoes',textos,PDO_DESCRICAO_MIN),lista-fixas);
  const col=table.querySelector('col[data-pdo-col=descricao]');if(col)col.style.width=`${descricao}px`;
 }
 table.style.minWidth=`${fixas+descricao}px`;table.style.width='100%';
 pvAlinharCopiar(table);
}
window.addEventListener('resize',()=>{if(pdoNaTela())pdoLarguras();});
document.addEventListener('scroll',e=>{const t=e.target;if(t&&t.nodeType===1&&t.matches('[data-pdo-frame]'))pdoFrameLeft=t.scrollLeft;},true);

// ─── Excel ───────────────────────────────────────────────────────────────────────────────────────
// Os marcados na caixinha da esquerda ou, sem marcados, a lista à vista (a filtrada ou a da busca, todas as páginas);
// nunca o nome do cliente (ele é só da busca). Pedido marketplace e as
// colunas do Layout, na ordem da tela. Vazio é célula vazia (sem "—"); Custo é número; o Financeiro, a data do
// lançamento, "Finalizado" ou vazio; a Plataforma, o nome. No pedido principal, as mesmas peças pelo pdoAgrupar: uma
// linha por pedido, como a tela (com o "+N peças" e o "+N").
function pdoExcel(){
 if(pdoExcelOcupado)return;
 const pecas=pdoPicks.size?pdo.itens.filter(i=>pdoPicks.has(i.id)):pdoFiltrados();
 if(!pecas.length){message(`Nada para baixar: nenhuma devolução com ${pdoTermo()?'esta busca':'estes filtros'}.`,true);return;}
 const linhas=pdoPorPedido()?(pdoPicks.size?pdoAgrupar(pecas):pdoVistas()):pecas;
 const cols=pdoVisiveis(),num=v=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?null:Number(v);
 const fin=i=>i.financeiro==='lancado'?pdoDia(pdoBrasilia(i.financeiro_lancado_em).dia)||null:i.financeiro==='finalizado'?'Finalizado':null;
 const comMais=(texto,mais)=>[texto,mais].filter(Boolean).join(' ')||null;
 const valor={plataforma:i=>i.plataforma||null,descricao:i=>comMais(i.descricao,pdoMaisTexto(i)),codigo:i=>comMais(i.codigo,pdoMaisTexto(i,true)),equipe:i=>i.equipe||null,centro_custo:i=>i.centro_custo||null,custo:i=>num(i.custo),data:i=>i._data||null,financeiro:fin};
 const larguras={plataforma:14,descricao:60,codigo:14,equipe:18,centro_custo:18,custo:12,data:18,financeiro:14};
 const cabeca=['Pedido marketplace',...cols.map(c=>c.label)],corpo=linhas.map(i=>[i.pedido_marketplace||i.pedido_bling||null,...cols.map(c=>valor[c.key](i))]);
 pdoExcelOcupado=true;
 try{
  xlsxDownload(`devolucoes-${localDay()}.xlsx`,xlsxWorkbook('Devolução',cabeca,corpo,{widths:[22,...cols.map(c=>larguras[c.key])],money:cols.flatMap((c,n)=>c.key==='custo'?[n+1]:[]),left:[0,...cols.flatMap((c,n)=>c.key==='descricao'?[n+1]:[])]}));
 }finally{pdoExcelOcupado=false;}
}

// ─── Financeiro ──────────────────────────────────────────────────────────────────────────────────
// Marcar uma peça marca o PEDIDO (a chave): as outras peças dele aparecem marcadas onde estiverem.
function pdoMarcar(id,on){
 const i=pdo.itens.find(x=>x.id===id);if(!i||!pdoPode(i))return;
 if(on)pdoMarcas.set(i._chave,{numero:i.pedido_bling,bling_id:i.bling_id});else pdoMarcas.delete(i._chave);
}
// A janela (financeiro-lancar.js): o corpo leva os pedidos marcados; a tabela, o total e a regra "Valor por pedido" são
// da prévia do DaVinci. Lançou: os pedidos já mostram a data que o DaVinci devolveu e a lista é relida. Recusou (um
// pedido já lançado, a situação mudou): a frase fica na janela e a lista é relida por baixo.
function pdoFinanceiro(){
 if(!pdoComJanela()||!pdoMarcas.size)return;
 const chaves=[...pdoMarcas.keys()],pedidos=chaves.map(k=>({...pdoMarcas.get(k)}));
 finLancarAbrir({
  tabela:'devolucao',
  subtitulo:`${plural(pedidos.length,'pedido','pedidos')} · uma conta a pagar com o total`,
  corpo:{pedidos},
  rotas:{previa:`${PDO_ROTA}/financeiro/previa`,lancar:`${PDO_ROTA}/financeiro`},
  regra:{titulo:'Regra da Devolução',campos:[{chave:'valor_pedido',rotulo:'Valor por pedido (R$)',tipo:'dinheiro'}]},
  // M-1048: a coluna Pedido com o símbolo da plataforma (a linha da prévia traz numero e bling_id, a chave da lista).
  colunas:[{chave:'pedido',rotulo:'Pedido',marca:l=>{const i=pdo.itens.find(x=>x._chave===`${l.numero??''}|${l.bling_id??''}`);return i&&i.plataforma_codigo?pvPlataformaMarca({channel:i.plataforma_codigo,plataforma:i.plataforma||''}):'';}},{chave:'pecas',rotulo:'Peças',tipo:'inteiro',direita:true},{chave:'descricao',rotulo:'Descrição'},{chave:'data',rotulo:'Data',tipo:'datahora'},{chave:'valor',rotulo:'Valor',tipo:'valor',direita:true}],
  mostrarCentro:false,
  nota:'Ao lançar: uma conta na Financeiro › Contas › Pagar, e a coluna Financeiro dos pedidos mostra a data.',
  aoLancar(r){
   const feitos=new Set(chaves);
   for(const k of chaves)pdoMarcas.delete(k);
   if(r?.lancado_em)for(const i of pdo.itens)if(feitos.has(i._chave))Object.assign(i,{financeiro:'lancado',financeiro_lancado_em:r.lancado_em,pode_financeiro:false});
   // A linha do Pedido principal é uma cópia da peça (pdoAgrupar): refazer o agrupamento para a data aparecer já.
   pdoMudou();pdoReler();
  },
  aoRecusar(){pdoReler();}
 });
}
function pdoReler(){pdoMenu='';pdoCarregar(true);pdoDesenhar();}
// A busca passa a valer: a lista volta para a página 1 (só ela é redesenhada; o cursor fica na caixa). Saiu da subaba
// antes dos 250 ms: vale do mesmo jeito, e a lista aparece certa na volta.
function pdoBuscaAplicar(valor){
 clearTimeout(pdoBuscaEspera);pdoBuscaDigitada=valor;
 const mudou=pdoNormal(valor.trim())!==pdoTermo();pdoBusca=valor;
 if(!mudou)return;
 pdoOffset=0;pdoMudou();if(pdoNaTela())pdoDesenharLista();
}

// ─── Cliques, caixinhas, campos e teclado ────────────────────────────────────────────────────────
// O atalho marcado (Hoje…) é refeito a cada mudança: a aba aberta de um dia para o outro não fica no dia de ontem.
function pdoMudouFiltro(desenho){pdoDataAtalhoRefaz();pdoOffset=0;pdoMudou();(desenho||pdoDesenhar)();}
// O menu sai da tela sem redesenhar nada: redesenhar no meio de um clique troca a caixinha clicada por outra, e a marca
// dela se perde (o navegador só manda o `change` para a que continua na página).
function pdoMenuFechar(){
 pdoMenu='';document.querySelector('[data-pdo-menu-box]')?.remove();
 document.querySelectorAll('[data-pdo-menu]').forEach(b=>b.setAttribute('aria-expanded','false'));
}
document.addEventListener('click',e=>{
 if(!pdoNaTela())return;
 const t=e.target;
 // Clique fora fecha o menu aberto, e o clique segue para onde foi.
 if(pdoMenu&&!t.closest('[data-pdo-menu-wrap]'))pdoMenuFechar();
 const menu=t.closest('[data-pdo-menu]');
 if(menu){const k=menu.dataset.pdoMenu;if(pdoMenu===k)pdoMenu='';else{pdoMenu=k;if(k==='conta')pdoContaBusca='';if(k==='data')pdoDataAtalhoRefaz();}pdoDesenhar();return;}
 const todas=t.closest('[data-pdo-todas]'),nenhuma=t.closest('[data-pdo-nenhuma]');
 if(todas||nenhuma){const k=(todas||nenhuma).dataset[todas?'pdoTodas':'pdoNenhuma'],alvo=k==='plataforma'?pdoPlat:pdoContas;for(const [v] of pdoOpcoesVista(k))if(todas)alvo.add(v);else alvo.delete(v);pdoMudouFiltro();return;}
 if(t.closest('[data-pdo-data-limpar]')){pdoDataDe='';pdoDataAte='';pdoDataAtalho='';pdoMudouFiltro();return;}
 if(t.closest('[data-pdo-layout-todas]')){pdoColunaMarca(pdoColunas().map(c=>c.key),true);pdoDesenhar('[data-pdo-layout-todas]');return;}
 if(t.closest('[data-pdo-layout-nenhuma]')){pdoColunaMarca(pdoColunas().map(c=>c.key),false);pdoDesenhar('[data-pdo-layout-nenhuma]');return;}
 const pagina=t.closest('[data-pdo-pagina]');
 if(pagina&&!pagina.disabled){pdoOffset=Math.max(0,pdoOffset+Number(pagina.dataset.pdoPagina)*PDO_PAGE);pdoDesenhar();return;}
 if(t.closest('[data-pdo-picks-limpar]')){pdoPicks.clear();pdoDesenhar();return;}
 if(t.closest('[data-pdo-excel]')){pdoExcel();return;}
 if(t.closest('[data-pdo-atualizar]')){pdoReler();return;}
 if(t.closest('[data-pdo-financeiro]'))pdoFinanceiro();
});
document.addEventListener('change',e=>{
 if(!pdoNaTela())return;
 const t=e.target;
 if(t.matches?.('[data-pdo-opcao]')){const alvo=t.dataset.pdoOpcao==='plataforma'?pdoPlat:pdoContas;if(t.checked)alvo.add(t.value);else alvo.delete(t.value);pdoMudouFiltro();return;}
 if(t.matches?.('[data-pdo-coluna]')){pdoColunaMarca([t.dataset.pdoColuna],t.checked);pdoDesenhar();return;}
 if(t.matches?.('[data-pdo-data-por]')){pdoDataPor=t.dataset.pdoDataPor==='pedido'?'pedido':'devolucao';pdoMudouFiltro();return;}
 if(t.matches?.('[data-pdo-data-atalho]')){pdoDataAtalho=t.checked?t.dataset.pdoDataAtalho:'';pdoDataDe='';pdoDataAte='';pdoMudouFiltro();return;}
 if(t.matches?.('[data-pdo-data]')){if(t.dataset.pdoData==='de')pdoDataDe=t.value;else pdoDataAte=t.value;pdoDataAtalho='';pdoMudouFiltro(pdoDesenharLista);return;}
 if(t.matches?.('[data-pdo-pick]')){if(t.checked)pdoPicks.add(t.dataset.pdoPick);else pdoPicks.delete(t.dataset.pdoPick);pdoDesenhar();return;}
 if(t.matches?.('[data-pdo-pick-pedido]')){const g=pdoVistas().find(i=>i._chave===t.dataset.pdoPickPedido);for(const id of g?pdoIdsDe(g):[]){if(t.checked)pdoPicks.add(id);else pdoPicks.delete(id);}pdoDesenhar();return;}
 if(t.matches?.('[data-pdo-pick-todos]')){for(const i of pdoPaginaAtual())for(const id of pdoIdsDe(i)){if(t.checked)pdoPicks.add(id);else pdoPicks.delete(id);}pdoDesenhar();return;}
 if(t.matches?.('[data-pdo-visao]')){pdoVisaoMuda(t.dataset.pdoVisao);pdoMudouFiltro();return;}
 if(t.matches?.('[data-pdo-fin]')&&pdoComJanela()){pdoMarcar(t.dataset.pdoFin,t.checked);pdoDesenhar();}
});
document.addEventListener('input',e=>{
 if(!pdoNaTela())return;
 if(e.target.matches?.('[data-pdo-contas-q]')){pdoContaBusca=e.target.value;pdoDesenhar();return;}
 // Busca enquanto digita: 250 ms depois da última tecla, como na Pedidos.
 if(e.target.matches?.('[data-pdo-busca]')){const valor=e.target.value;pdoBuscaDigitada=valor;clearTimeout(pdoBuscaEspera);pdoBuscaEspera=setTimeout(()=>pdoBuscaAplicar(valor),250);}
});
document.addEventListener('keydown',e=>{
 if(!pdoNaTela())return;
 if(e.key==='Escape'&&pdoMenu){const era=pdoMenu;pdoMenu='';pdoDesenhar(`[data-pdo-menu="${era}"]`);return;}
 if(e.key==='Enter'&&e.target.matches?.('[data-pdo-busca]')){e.preventDefault();pdoBuscaAplicar(e.target.value);return;}
 if(e.key==='Enter'&&e.target.matches?.('[data-pdo-menu-box] input'))e.preventDefault();
});
